"""The verify command: each flag of a run folder through the three checks, cheapest first, stopping at
the first step that rules a tier out; then the tier by rule and the verified card.

1. Corrections and version (a read of Crossref through the fetcher, and the corpus record).
2. The blind re-read, one call per flagged table, shared by its flags; code compares each flag's cells.
3. The innocent-explanation read, per flag: the first model, then the second for a flag it did not explain.

An unknown never counts in a flag's favour: a step that cannot be completed leaves its field None. A
record, a raw reply and a bundle are written once; a second run checks them and goes on.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ..batch import InputChanged, RunMismatch, _json_text, _read_outcome, _take_lock, _write_atomic
from ..card import TIER2_CANDIDATE_LINE, build_card, card_to_dict, notes_split_lines, render_card_html
from ..checks.base import CheckType, Flag, loosened_lines
from ..corpus.run import load_record
from ..corpus.sample import CorpusChanged
from ..evidence import EvidenceMismatch, Ledger, ensure_verification_bundle, verify_bundle
from ..gate import agree
from ..llm.budget import Budget, BudgetStop, prompt_bound, worst_case_nano
from ..llm.client import ImageBlock, Request, request_sha256
from ..llm.ledger import SAFE_ID, CallLedger, CallRecord
from ..llm.models import VerifyModels
from ..llm.prices import cost_nano
from ..model import CellKey, Role, Table, resolve_paren_roles, table_from_dict
from ..params import Params
from ..protocol import FrozenProtocol, ProtocolNotPosted
from ..reading.pages import CropsChanged, TableInput, _kept
from ..reading.paper import PaperNotAccepted, PaperNotInCorpus
from ..reading.reply import InvalidReply
from ..reading.transcribe import _ATTEMPTS, _ZERO, _error_text, _validate
from ..runner import TableOutcome, _flag_dict
from ..tier import Verification, assign_tier, is_tier2_candidate
from .corrections import CorrectionsResult, corrections_to_dict, lookup_corrections
from .explain import explanation_clears, parse_note_value
from .innocent import CLEARED, REJECTED, UNSPECIFIC, UNTESTED, counts, flag_block, innocent_fields, innocent_request, parse_innocent, verdict
from .paper_page import write_paper_pages
from .paper_text import paper_text_cut
from .reread import compare_reread, reread_request

# The kinds of the innocent read, in words that complete "the paper states ...".
KIND_WORDS = {
    "coefficients_transformed": "that the coefficients are printed on another scale",
    "other_statistic_in_parentheses": "that the values in parentheses are another statistic",
    "one_tailed_tests": "that the tests are one-tailed",
    "weights": "that the numbers are weighted",
    "rounding_or_truncation": "that the numbers were rounded or cut",
    "missing_data_or_subsample": "that some numbers rest on fewer or other cases",
    "other": "a reason under which the numbers can be right",
}
_VERSION_LINES = {
    "publishedVersion": "The PDF is the published version.",
    "acceptedVersion": "The PDF is the accepted manuscript, not the published version.",
    "submittedVersion": "The PDF is the submitted manuscript, not the published version.",
}
_COUNTED = ("ok", "invalid", "bound_exceeded")


@dataclass
class VerifySummary:
    flags: int
    verified_before: int
    stopped_by: dict[str, int]
    tiers: dict[str, int]
    calls: int
    spent_nano: int
    unreadable: dict[str, str]
    # A dry run: the calls still open and their worst case (an upper bound: corrections assumed to pass).
    planned_calls: int = 0
    worst_case_nano: int = 0
    # Tables held by the exception rule, listed by `run` (held_tables.json): those still to have their
    # table-level blind re-read, and the results of those that had it (item E8).
    held_tables_pending: list[str] = field(default_factory=list)
    held_tables_reread: dict[str, int] = field(default_factory=dict)


class VerifyStopped(Exception):
    """The run stopped before every flag was verified: why is "budget", "pause" or "error"."""

    def __init__(self, why: str, message: str):
        super().__init__(message)
        self.why = why
        self.summary: VerifySummary | None = None


@dataclass
class _Item:
    """One flag of an outcome file."""
    pair: str
    outcome_sha256: str
    outcome: dict
    flag: Flag


@dataclass
class _Ctx:
    run_dir: Path
    corpus_dir: Path
    tables_dir: Path
    client: object
    fetcher: object
    models: VerifyModels
    budget: Budget
    now: Callable[[], datetime]
    protocol: FrozenProtocol
    ledger: Ledger
    calls: CallLedger
    made: int = 0
    rows: list | None = None
    corrections: dict = field(default_factory=dict)
    papers: dict = field(default_factory=dict)
    params: Params = field(default_factory=Params)

    @property
    def vdir(self) -> Path:
        return self.run_dir / "verification"


# ---------------------------------------------------------------------------------------------
# Reading the run folder


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _check_run(run_dir: Path, protocol: FrozenProtocol) -> None:
    if protocol.public_url is None:
        raise ProtocolNotPosted("the frozen protocol has not been posted publicly")
    try:
        have = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RunMismatch("the run folder has no readable run record") from None
    if (not isinstance(have, dict) or have.get("protocol_sha256") != protocol.sha256
            or have.get("checker") != protocol.checker):
        raise RunMismatch("the run folder was written under another frozen record")


def _flag_of(d: dict, f: dict) -> Flag:
    flag = Flag(CheckType(f["check"]), d["paper_id"], d["table_id"],
                tuple(CellKey(r, c, Role(role)) for r, c, role in f["cells"]),
                f["arithmetic"], f["trace"], f["direction"], f["crosses_line"], tuple(f.get("loosened", ())))
    if _flag_dict(flag) != f:
        raise ValueError("a flag does not match its own fields")
    return flag


def _collect(run_dir: Path) -> tuple[list[_Item], dict[str, str]]:
    items: list[_Item] = []
    unreadable: dict[str, str] = {}
    folder = run_dir / "outcomes"
    paths = sorted(folder.glob("*.json")) if folder.is_dir() else []
    for p in paths:
        if p.name.startswith("."):
            continue
        pair = p.name[: -len(".json")]
        data = p.read_bytes()
        d = _read_outcome(p)
        if d is None:
            unreadable[pair] = "the outcome file cannot be read"
            continue
        try:
            flags = [_flag_of(d, f) for f in d["flags"]]
        except (KeyError, TypeError, ValueError):
            unreadable[pair] = "the outcome file's flags cannot be read"
            continue
        items += [_Item(pair, _sha(data), d, f) for f in flags]
    return items, unreadable


def _records(run_dir: Path, items: list[_Item]) -> dict[str, dict]:
    """The verification records on disk, each checked against the outcome file it was made from."""
    out: dict[str, dict] = {}
    folder = run_dir / "verification"
    if not folder.is_dir():
        return out
    by_id = {it.flag.flag_id: it for it in items}
    for p in sorted(folder.glob("*.json")):
        if p.name.startswith("."):
            continue
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
            fid, pair, digest = rec["flag_id"], rec["pair"], rec["outcome_sha256"]
        except (OSError, ValueError, KeyError, TypeError):
            raise EvidenceMismatch(f"{p.stem}: the verification record cannot be read") from None
        if fid != p.stem:
            raise EvidenceMismatch(f"{p.stem}: the verification record names another flag")
        try:
            now = _sha((run_dir / "outcomes" / f"{pair}.json").read_bytes())
        except (OSError, TypeError):
            raise InputChanged(f"{fid}: its outcome file is gone") from None
        if now != digest:
            raise InputChanged(f"{fid}: the outcome file changed after the flag was verified")
        it = by_id.get(fid)
        if it is None or it.pair != pair:
            raise InputChanged(f"{fid}: the flag is no longer in its outcome file")
        out[fid] = rec
    return out


@dataclass
class _TableData:
    agreed: Table          # the gate's agreed table, paren roles unresolved (for the re-read and the <flag> block)
    resolved: Table        # the table the checks ran on (for the card)
    outcome: TableOutcome  # enough of the outcome for assign_tier
    readings: tuple[Table, Table] | None = None   # the two transcripts, to test an explanation's note


def _table_data(ctx: _Ctx, group: list[_Item]) -> _TableData:
    """The table from the two transcripts in the flags' evidence bundles, each bundle checked first."""
    transcripts = None
    for it in group:
        fid = it.flag.flag_id
        row = ctx.ledger.get(fid)
        folder = ctx.run_dir / "evidence" / fid
        if row is None or not verify_bundle(folder, row.manifest_sha256):
            raise EvidenceMismatch(f"{fid}: the flag's evidence bundle does not verify")
        try:
            if json.loads((folder / "flag.json").read_text(encoding="utf-8")) != _flag_dict(it.flag):
                raise EvidenceMismatch(f"{fid}: the evidence bundle holds another flag")
            if transcripts is None:
                transcripts = tuple(table_from_dict(json.loads((folder / f"transcript_{s}.json").read_text(
                    encoding="utf-8"))) for s in "ab")
        except (OSError, ValueError):
            raise EvidenceMismatch(f"{fid}: the evidence bundle cannot be read") from None
    gate = agree(*transcripts)
    if gate.status != "ok" or gate.table is None:
        raise EvidenceMismatch(f"{group[0].pair}: the transcripts in the evidence do not agree")
    resolved = resolve_paren_roles(gate.table)
    d = group[0].outcome
    outcome = TableOutcome(d["paper_id"], d["table_id"], d["status"], [it.flag for it in group], [], [],
                           d.get("tested", 0), dict(d.get("skipped", {})), gate, resolved)
    for it in group:
        card = card_to_dict(build_card(it.flag, resolved, None, notes_fields=d["gate"].get("notes_fields") or ()))
        if json.loads((ctx.run_dir / "evidence" / it.flag.flag_id / "card.json").read_text(encoding="utf-8")) != card:
            raise EvidenceMismatch(f"{it.flag.flag_id}: the evidence bundle's card differs from the table")
    return _TableData(gate.table, resolved, outcome, transcripts)


# ---------------------------------------------------------------------------------------------
# One model call, bounded, priced, budget-stopped, ledgered, tried twice in all


def _bound_and_worst(req: Request) -> tuple[int, int]:
    texts = [b.text for b in req.content if not isinstance(b, ImageBlock)]
    texts.append(json.dumps(req.schema))
    images = [(b.width, b.height) for b in req.content if isinstance(b, ImageBlock)]
    bound = prompt_bound(req.system, texts, images)
    return bound, worst_case_nano(req.model, bound, req.max_tokens)


def _raw_path(ctx: _Ctx, name: str, step: str, attempt: int) -> Path:
    return ctx.vdir / "raw" / f"{name}.{step}.{attempt}.txt"


def _keep_raw(ctx: _Ctx, names: list[str], step: str, attempt: int, data: bytes | None) -> bytes | None:
    """Each flag's copy of a raw reply, written once. With data None, the kept copy (copied to the
    flags that lack it), or None when no flag holds it."""
    paths = [_raw_path(ctx, n, step, attempt) for n in names]
    if data is None:
        data = next((p.read_bytes() for p in paths if p.is_file()), None)
        if data is None:
            return None
    for p in paths:
        if not p.exists():
            _write_atomic(p, data.decode("utf-8"))
    return data


def _call(ctx: _Ctx, *, purpose: str, key: str, reader: str, step: str, req: Request, names: list[str], parse):
    """(the parsed reply or None, what was asked and what came back)."""
    bound, worst = _bound_and_worst(req)
    digest = request_sha256(req)
    info = {"model": req.model, "request_sha256": digest, "attempts": []}
    counted = [r for r in ctx.calls.rows() if r["purpose"] == purpose and r["pair_id"] == key
               and r["reader"] == reader and r["outcome"] in _COUNTED]
    for r in counted:
        if r["model"] != req.model or r["request_sha256"] != digest:
            raise InputChanged(f"{names[0] if names else key}: the {step} request changed after it was paid for")
    if any(r["outcome"] == "bound_exceeded" for r in counted):
        raise VerifyStopped("error", "prompt bound exceeded")
    for r in counted:
        data = _keep_raw(ctx, names, step, r["attempt"], None)
        if data is None:
            info["attempts"].append({"attempt": r["attempt"], "reason": "reply not kept"})
            continue
        owner = names[0] if names else key
        try:
            raw = json.loads(data.decode("utf-8"))
            model, stop_reason, text = raw["model"], raw["stop_reason"], raw["text"]
        except (ValueError, KeyError, TypeError):
            raise EvidenceMismatch(f"{owner}: a kept {step} reply cannot be read") from None
        if model != req.model:
            raise EvidenceMismatch(f"{owner}: a kept {step} reply is from another model")
        parsed, reason = parse(stop_reason, text)
        info["attempts"].append({"attempt": r["attempt"], "reason": reason})
        if parsed is not None:
            return parsed, info
    for attempt in range(len(counted) + 1, _ATTEMPTS + 1):
        spent = ctx.calls.spent_nano()
        if ctx.budget.paused(spent):
            raise VerifyStopped("pause", "paused at 80% of the budget (--past-pause continues)")
        try:
            ctx.budget.check_before(spent, worst)
        except BudgetStop as e:
            raise VerifyStopped("budget", str(e)) from None
        ctx.made += 1
        try:
            reply = ctx.client.send(req)
        except Exception as e:
            ctx.calls.record(CallRecord(purpose, req.model, key, reader, attempt, _ZERO, worst, True,
                                        f"error:{type(e).__name__}", digest))
            raise VerifyStopped("error", _error_text(e)) from None
        except BaseException as e:   # an interrupt: the call may have been paid for
            ctx.calls.record(CallRecord(purpose, req.model, key, reader, attempt, _ZERO, worst, True,
                                        f"error:{type(e).__name__}", digest))
            raise
        exceeded = reply.usage.prompt_tokens > bound
        parsed, reason = parse(reply.stop_reason, reply.text)
        outcome = "bound_exceeded" if exceeded else ("ok" if parsed is not None else "invalid")
        ctx.calls.record(CallRecord(purpose, req.model, key, reader, attempt, reply.usage,
                                    cost_nano(req.model, reply.usage), False, outcome, digest))
        _keep_raw(ctx, names, step, attempt, _json_text(
            {"model": req.model, "stop_reason": reply.stop_reason, "text": reply.text}).encode("utf-8"))
        if exceeded:
            raise VerifyStopped("error", "prompt bound exceeded")
        info["attempts"].append({"attempt": attempt, "reason": reason})
        if parsed is not None:
            return parsed, info
    return None, info


def _parse_innocent(stop_reason, text):
    if stop_reason != "end_turn":
        return None, f"not end_turn: {stop_reason}"
    if text is None:
        return None, "no text"
    try:
        return parse_innocent(text), None
    except InvalidReply as e:
        return None, "not valid JSON" if str(e).startswith("not valid JSON") else "does not fit the reply format"


# ---------------------------------------------------------------------------------------------
# The three steps


def _corrections(ctx: _Ctx, paper_id: str) -> tuple[CorrectionsResult, dict | None]:
    """The lookup for a paper (once per run), and its corpus record."""
    if paper_id not in ctx.corrections:
        if ctx.rows is None:
            ctx.rows = load_record(ctx.corpus_dir)
        row = next((r for r in ctx.rows if r["paper_id"] == paper_id), None)
        if row is None:
            checked = ctx.now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            res = CorrectionsResult(None, None, (), checked, "the paper is not in the corpus")
        else:
            res = lookup_corrections(row, ctx.fetcher, ctx.now())
        ctx.corrections[paper_id] = (res, row)
    return ctx.corrections[paper_id]


def _crops(tables_dir: Path, paper_id: str, table_id: str):
    """(parts as (png, width, height), None) from the tables folder, each crop checked against the
    checksum recorded when it was cut, as transcribe --tables reads them; or (None, reason)."""
    pair = f"{paper_id}.{table_id}"
    if not SAFE_ID.fullmatch(pair):
        return None, "the table's id is not a safe id"
    root = Path(tables_dir)
    try:
        region = json.loads((root / "regions" / f"{paper_id}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "no crop on disk"
    except (OSError, ValueError):
        return None, "the regions file cannot be read"
    parts = []
    try:
        entry = next((t for t in region["tables"] if t["pair_id"] == pair), None)
        if entry is None or entry["cut"] != "ok" or not entry["parts"]:
            return None, "no crop on disk"
        for k, part in enumerate(entry["parts"], 1):
            png = root / "crops" / f"{pair}.p{k}.png"
            if not png.is_file():
                return None, "no crop on disk"
            data = _kept(png, part["png_sha256"], png.name)
            parts.append((data, int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")))
    except CropsChanged:
        return None, "a crop changed after it was cut"
    except (KeyError, TypeError, AttributeError):
        return None, "the regions file cannot be read"
    return parts, None


def _reread(ctx: _Ctx, d: dict, names: list[str]) -> tuple[Table | None, dict]:
    parts, reason = _crops(ctx.tables_dir, d["paper_id"], d["table_id"])
    if parts is None:
        return None, {"model": None, "request_sha256": None, "attempts": [], "reason": reason}
    key = f"{d['paper_id']}.{d['table_id']}"
    page = TableInput(key, d["paper_id"], d["table_id"], (), (), None)
    table, info = _call(ctx, purpose="verify_reread", key=key, reader="r", step="reread",
                        req=reread_request(parts, ctx.models), names=names,
                        parse=lambda stop, text: _validate(stop, text, page)[:2])
    info["reason"] = None if table is not None else "two replies could not be read"
    return table, info


def _read_paper(corpus_dir: Path, paper_id: str, max_chars: int) -> tuple[tuple[str, bool] | None, str | None]:
    """((the paper's text up to its references, whether it was cut at max_chars), None), or (None, reason)."""
    try:
        return paper_text_cut(corpus_dir, paper_id, max_chars), None
    except PaperNotInCorpus:
        return None, "the paper is not in the corpus"
    except PaperNotAccepted:
        return None, "the paper was not accepted"
    except CorpusChanged:
        return None, "the paper's file changed after it was downloaded"
    except (OSError, ValueError):
        return None, "the paper's text cannot be read"


def _paper(ctx: _Ctx, paper_id: str) -> tuple[tuple[str, bool] | None, str | None]:
    if paper_id not in ctx.papers:
        ctx.papers[paper_id] = _read_paper(ctx.corpus_dir, paper_id, ctx.models.paper_max_chars)
    return ctx.papers[paper_id]


def _innocent(ctx: _Ctx, it: _Item, td: _TableData) -> dict:
    fid = it.flag.flag_id
    m = ctx.models
    got, reason = _paper(ctx, it.flag.paper_id)
    paper, cut = got if got is not None else (None, None)
    block = None
    if paper is not None:
        try:
            block = flag_block(it.flag, td.agreed)
        except ValueError:
            block, reason = None, "a flagged cell is not in the table"
    if paper is None or block is None:
        return {"models": [None, None], "request_sha256": {"first": None, "second": None}, "attempts": {},
                "paper_text_cut": cut, "paper_text_chars": None if paper is None else len(paper),
                "found": None, "hypothesis_quote": None, "record": None, "reason": reason}
    first, info1 = _call(ctx, purpose="verify_innocent", key=fid, reader="a", step="innocent_first",
                         req=innocent_request(paper, block, m.innocent_first, m), names=[fid], parse=_parse_innocent)
    def test(r) -> bool:
        a, b = td.readings
        return explanation_clears(it.flag, a, b, r.note_field, parse_note_value(r.note_field, r.note_value),
                                  ctx.params)

    second, info2 = None, None
    if not counts(verdict(first, test)):
        second, info2 = _call(ctx, purpose="verify_innocent", key=fid, reader="b", step="innocent_second",
                              req=innocent_request(paper, block, m.innocent_second, m), names=[fid],
                              parse=_parse_innocent)
    used = (m.innocent_first, m.innocent_second if info2 is not None else None)
    found, hyp, record = innocent_fields(first, second, paper, test=test, models=used)
    return {"models": list(used),
            "request_sha256": {"first": info1["request_sha256"], "second": info2 and info2["request_sha256"]},
            "attempts": {"first": info1["attempts"], "second": info2 and info2["attempts"]},
            "paper_text_cut": cut, "paper_text_chars": len(paper),
            "found": found, "hypothesis_quote": hyp, "record": record,
            "reason": None if found is not None else "a reply could not be read"}


# ---------------------------------------------------------------------------------------------
# The card's lines: each true as stated


_TESTED_LINES = {
    CLEARED: "Code set the note {field} to {value} and recomputed the table: no such flag remains.",
    UNTESTED: "No table note expresses this reason, so code could not test it; it counts, the paper's way.",
}
_SET_ASIDE_LINES = {
    REJECTED: "A reason given by {model} ({kind}) did not count: with the note {field} set to {value}, "
              "code still finds the numbers impossible.",
    UNSPECIFIC: "A reason given by {model} ({kind}) did not count: it named no note and value that code "
                "could test.",
}


def _words(text: str) -> str:
    return " ".join(text.split())


def card_lines(rec: dict) -> list[str]:
    c = rec["corrections"]
    date = c["checked_utc"][:10]
    lines: list[str] = []
    if c["correction_on_record"] is None:
        lines.append(f"Corrections lookup not completed: {c['reason']}.")
    elif c["correction_on_record"] is False:
        lines.append(f"Notices updating the paper on Crossref on {date}: none found.")
    else:
        if c["notices"]:
            types = list(dict.fromkeys(n["type"] or "type not recorded" for n in c["notices"]))
            lines.append(f"Notices updating the paper on Crossref on {date}: "
                         f"{len(c['notices'])} found ({', '.join(types)}).")
        if c.get("openalex_retracted"):
            lines.append("OpenAlex marks the paper as retracted.")
        if c.get("reason"):
            lines.append(f"Corrections lookup not completed: {c['reason']}.")
    lines.append(_VERSION_LINES.get(c.get("version"), "The PDF's version is not recorded.")
                 if c["published_version"] is not None else "The PDF's version is not recorded.")
    r = rec["reread"]
    if r is not None and r.get("matches") is True:
        lines.append("Blind re-read of the table: the flagged cells read the same.")
    elif r is not None and r.get("matches") is False:
        lines.append(f"Blind re-read of the table: {r['reason']}.")
    else:
        lines.append("Blind re-read not completed.")
    i = rec["innocent"]
    read = "Read of the paper's text up to its references"
    if i is not None and i.get("paper_text_cut"):
        read += f" (cut after the first {i['paper_text_chars']} characters of the text sent)"
    if i is None or i["found"] is None:
        lines.append(f"{read} not completed.")
    elif i["found"] is False:
        offered = any((i["record"].get(w) or {}).get("verdict") in (REJECTED, UNSPECIFIC) for w in ("first", "second"))
        found = "no stated reason that counts was found" if offered else "no stated reason found"
        lines.append(f"{read}: {found} under which these numbers can be right "
                     f"({i['models'][0]} and {i['models'][1]}).")
    else:
        e = i["record"][i["record"]["counted"]]
        kind, words = KIND_WORDS[e["reply"]["kind"]], _words(e["reply"]["words"])
        if e["words_found"]:
            lines.append(f"{read}: the reader gave a reason of the kind {kind}, in the paper's words: “{words}”.")
        else:
            lines.append(f"{read}: the reader reported {kind}, quoting words not found in the text read: "
                         f"“{words}”.")
        lines.append(_TESTED_LINES[e["verdict"]].format(field=e["reply"]["note_field"],
                                                        value=e["reply"]["note_value"]))
    if i is not None and i.get("record"):
        for which in ("first", "second"):
            e = i["record"].get(which)
            if e and e.get("verdict") in (REJECTED, UNSPECIFIC) and i["record"].get("counted") != which:
                lines.append(_SET_ASIDE_LINES[e["verdict"]].format(
                    model=e["model"], kind=KIND_WORDS[e["reply"]["kind"]], field=e["reply"]["note_field"],
                    value=e["reply"]["note_value"]))
    if rec["tier"] == 2:
        lines.append(f"Hypothesis tested, in the paper's words: “{_words(rec['verification']['hypothesis_quote'])}”.")
    return lines


# ---------------------------------------------------------------------------------------------
# The run


def _verify_table(ctx: _Ctx, group: list[_Item], td: _TableData, records: dict[str, dict]) -> None:
    todo = [it for it in group if it.flag.flag_id not in records]
    corr = {it.flag.flag_id: _corrections(ctx, it.flag.paper_id) for it in todo}
    passed = [it.flag.flag_id for it in todo
              if corr[it.flag.flag_id][0].correction_on_record is False and corr[it.flag.flag_id][0].published_version is True]
    reread_table, reread_info = (None, None)
    if passed:      # one call for the table, shared by its flags
        reread_table, reread_info = _reread(ctx, group[0].outcome, passed)
    for it in todo:
        fid = it.flag.flag_id
        res, row = corr[fid]
        cdict = {**corrections_to_dict(res), "version": row.get("version") if row else None,
                 "openalex_retracted": bool(row) and row.get("is_retracted") is True}
        reread = innocent = None
        stopped = "corrections"
        if fid in passed:
            stopped = "reread"
            matches, why = None, reread_info["reason"]
            if reread_table is not None:
                matches, why = compare_reread(td.agreed, reread_table, it.flag)
            reread = {**reread_info, "matches": matches, "reason": why}
            if matches is True:
                innocent = _innocent(ctx, it, td)
                stopped = "innocent" if innocent["found"] is not False else None
        v = Verification(reread_matches=reread["matches"] if reread else None,
                         innocent_explanation_found=innocent["found"] if innocent else None,
                         correction_on_record=res.correction_on_record, published_version=res.published_version,
                         hypothesis_quote=innocent["hypothesis_quote"] if innocent else None)
        tier = assign_tier(it.flag, td.outcome, v)
        candidate = is_tier2_candidate(it.flag, td.outcome, v, ctx.params)
        raw = sorted(p.name[len(fid) + 1:] for p in (ctx.vdir / "raw").glob(f"{fid}.*.txt"))
        rec = {"flag_id": fid, "paper_id": it.flag.paper_id, "table_id": it.flag.table_id, "pair": it.pair,
               "outcome_sha256": it.outcome_sha256, "checked_utc": res.checked_utc, "corrections": cdict,
               "reread": reread, "innocent": innocent, "verification": asdict(v), "stopped_by": stopped,
               "tier": tier, "raw": raw, "protocol_sha256": ctx.protocol.sha256,
               "checker_version": ctx.protocol.checker,
               "loosened": list(it.flag.loosened), "tier2_candidate": candidate}
        rec["lines"] = card_lines(rec)
        _write_atomic(ctx.vdir / f"{fid}.json", _json_text(rec))
        records[fid] = rec
        _finish(ctx, it, td, rec)


def _finish(ctx: _Ctx, it: _Item, td: _TableData, rec: dict) -> None:
    """The flag's verification bundle and ledger row (written once, or checked), and its verified card."""
    fid = it.flag.flag_id
    raw = {}
    for name in rec["raw"]:
        try:
            raw[name] = (ctx.vdir / "raw" / f"{fid}.{name}").read_bytes()
        except OSError:
            raise EvidenceMismatch(f"{fid}: a raw reply named in its record is missing") from None
    ensure_verification_bundle(ctx.run_dir / "evidence", ctx.ledger, fid, rec, raw, ctx.protocol,
                               ctx.protocol.checker)
    notes = notes_split_lines(it.outcome["gate"].get("notes_fields") or ())
    loose = loosened_lines(it.flag, ctx.params)
    cand = (TIER2_CANDIDATE_LINE,) if rec.get("tier2_candidate") else ()
    card = replace(build_card(it.flag, td.resolved, rec["tier"]), lines=notes + loose + tuple(rec["lines"]) + cand)
    out = ctx.run_dir / "verified"
    out.mkdir(exist_ok=True)
    _write_atomic(out / f"{fid}.json", _json_text(card_to_dict(card)))
    _write_atomic(out / f"{fid}.html", render_card_html(card) + "\n")


# ---------------------------------------------------------------------------------------------
# The dry run's plan: what is still to call, priced, reading only


def attempts_left(rows: list[dict], purpose: str, key: str, reader: str) -> int:
    """Attempts still open for one call: none once a reply passed, else two less those paid for."""
    mine = [r for r in rows if r["purpose"] == purpose and r["pair_id"] == key and r["reader"] == reader
            and r["outcome"] in _COUNTED]
    if any(r["outcome"] == "ok" for r in mine):
        return 0
    return max(0, _ATTEMPTS - len(mine))


def _agreed_read_only(run_dir: Path, group: list[_Item]) -> Table | None:
    """The gate's agreed table from the first flag's bundle, read without checking the bundle (the
    run checks it); None when it cannot be read or does not agree."""
    folder = run_dir / "evidence" / group[0].flag.flag_id
    try:
        a, b = (table_from_dict(json.loads((folder / f"transcript_{x}.json").read_text(encoding="utf-8")))
                for x in "ab")
    except (OSError, ValueError, KeyError, TypeError):
        return None
    gate = agree(a, b)
    return gate.table if gate.status == "ok" else None


def _plan(run_dir: Path, corpus_dir: Path, tables_dir: Path, models: VerifyModels, items: list[_Item],
          records: dict[str, dict], rows: list[dict]) -> tuple[int, int]:
    """(calls planned, worst case): each table with a flag not yet verified, its re-read; each such
    flag, both innocent reads. Every correction lookup is assumed to pass and every re-read to match,
    so the worst case is an upper bound. A call already answered is not planned; one tried once is
    priced at the attempt left. No Crossref read is made and nothing is written."""
    planned, worst = 0, 0

    def add(purpose: str, key: str, reader: str, req: Request) -> None:
        nonlocal planned, worst
        left = attempts_left(rows, purpose, key, reader)
        if left:
            planned += 1
            worst += left * _bound_and_worst(req)[1]

    groups: dict[str, list[_Item]] = {}
    for it in items:
        groups.setdefault(it.pair, []).append(it)
    papers: dict[str, tuple[str, bool] | None] = {}
    for group in groups.values():
        todo = [it for it in group if it.flag.flag_id not in records]
        if not todo:
            continue
        d = group[0].outcome
        parts, _ = _crops(tables_dir, d["paper_id"], d["table_id"])
        if parts is not None:
            add("verify_reread", f"{d['paper_id']}.{d['table_id']}", "r", reread_request(parts, models))
        agreed = _agreed_read_only(run_dir, group)
        for it in todo:
            pid = it.flag.paper_id
            if pid not in papers:
                papers[pid] = _read_paper(corpus_dir, pid, models.paper_max_chars)[0]
            if papers[pid] is None or agreed is None:
                continue
            try:
                block = flag_block(it.flag, agreed)
            except ValueError:
                continue
            fid, paper = it.flag.flag_id, papers[pid][0]
            add("verify_innocent", fid, "a", innocent_request(paper, block, models.innocent_first, models))
            add("verify_innocent", fid, "b", innocent_request(paper, block, models.innocent_second, models))
    return planned, worst


# ---------------------------------------------------------------------------------------------
# Tables held by rule 3 (draft amendment 1.3, item E8): one blind re-read each, as a table

HELD_MATCH = "re-read matches"
HELD_MISREAD = "misreading"
HELD_REVIEW = "held_review.json"


def _held_listed(run_dir: Path) -> list[dict]:
    """The held tables `run` listed, or none."""
    try:
        listed = json.loads((Path(run_dir) / "held_tables.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(listed, list):
        return []
    return [e for e in listed if isinstance(e, dict) and isinstance(e.get("pair"), str)
            and SAFE_ID.fullmatch(e["pair"])]


def _held_record_path(run_dir: Path, pair: str) -> Path:
    return Path(run_dir) / "verification" / "held" / f"{pair}.json"


def held_tables_pending(run_dir: Path) -> list[str]:
    """The pairs of the held tables that `run` listed and that have no table-level re-read record yet."""
    return [e["pair"] for e in _held_listed(run_dir) if not _held_record_path(run_dir, e["pair"]).is_file()]


def _held_table(run_dir: Path, pair: str) -> tuple[dict, str, Table, list[Flag]]:
    """(the outcome, its checksum, the gate's agreed table, the held flags) of a listed held table, from
    its outcome file and the two transcripts `run` kept, each checked against the outcome file."""
    path = run_dir / "outcomes" / f"{pair}.json"
    try:
        data = path.read_bytes()
    except OSError:
        raise InputChanged(f"{pair}: the outcome file of a held table is gone") from None
    d = _read_outcome(path)
    if d is None or d.get("status") != "exception":
        raise InputChanged(f"{pair}: the outcome file no longer holds the table")
    try:
        flags = [_flag_of(d, f) for f in d["held_flags"]]
        readings = []
        for side in "ab":
            raw = (run_dir / "held" / f"{pair}.{side}.json").read_bytes()
            if _sha(raw) != d["inputs_sha256"][side]:
                raise EvidenceMismatch(f"{pair}: a kept transcript of a held table differs from its outcome file")
            readings.append(table_from_dict(json.loads(raw.decode("utf-8"))))
    except (OSError, KeyError, TypeError, ValueError):
        raise EvidenceMismatch(f"{pair}: a held table's kept transcripts cannot be read") from None
    gate = agree(*readings)
    if gate.status != "ok" or gate.table is None:
        raise EvidenceMismatch(f"{pair}: the kept transcripts of a held table do not agree")
    return d, _sha(data), gate.table, flags


def _verify_held(ctx: _Ctx) -> None:
    """Each listed held table without a record: one blind re-read of the table (the request and model
    of a flag's re-read), and code compares the cells of every held flag, and only those. All alike:
    "re-read matches"; the flags stay held and the table goes on the owner's review list. Any differs:
    a misreading, recorded, and nothing goes forward. No crop: no call and no record; still pending."""
    for entry in _held_listed(ctx.run_dir):
        pair = entry["pair"]
        out = _held_record_path(ctx.run_dir, pair)
        if out.is_file():
            continue
        d, digest, agreed, flags = _held_table(ctx.run_dir, pair)
        parts, _ = _crops(ctx.tables_dir, d["paper_id"], d["table_id"])
        if parts is None:
            continue
        name = f"{pair}.held"
        table, info = _reread(ctx, d, [name])
        compared = []
        for f in flags:
            matches, why = (None, info["reason"]) if table is None else compare_reread(agreed, table, f)
            compared.append({"flag_id": f.flag_id, "matches": matches, "reason": why})
        if table is None:
            result = None
        elif all(c["matches"] for c in compared):
            result = HELD_MATCH
        else:
            result = HELD_MISREAD
        raw = sorted(p.name[len(name) + 1:] for p in (ctx.vdir / "raw").glob(f"{name}.*.txt"))
        rec = {"pair": pair, "paper_id": d["paper_id"], "table_id": d["table_id"], "outcome_sha256": digest,
               "held_flags": [f.flag_id for f in flags], "reread": info, "compared": compared,
               "result": result, "raw": raw, "protocol_sha256": ctx.protocol.sha256,
               "checker_version": ctx.protocol.checker}
        out.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(out, _json_text(rec))


def _held_result(run_dir: Path, pair: str) -> str:
    p = _held_record_path(run_dir, pair)
    if not p.is_file():
        return "not re-read"
    return json.loads(p.read_text(encoding="utf-8"))["result"] or "re-read unreadable"


def _write_held_review(run_dir: Path) -> None:
    """The owner's review list: every listed held table and where its re-read stands. A table marked
    "re-read matches" is the owner's to review; its flags stay held."""
    rows = [{"pair": e["pair"], "paper_id": e.get("paper_id"), "table_id": e.get("table_id"),
             "held_flags": e.get("held_flags"), "result": _held_result(run_dir, e["pair"])}
            for e in _held_listed(run_dir)]
    if rows:
        _write_atomic(Path(run_dir) / HELD_REVIEW, _json_text(rows))


def _held_counts(run_dir: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    for e in _held_listed(run_dir):
        r = _held_result(run_dir, e["pair"])
        if r != "not re-read":
            out[r] = out.get(r, 0) + 1
    return out


def _plan_held(run_dir: Path, tables_dir: Path, models: VerifyModels, rows: list[dict]) -> tuple[int, int]:
    """(calls planned, worst case) for the held tables still pending: one image re-read each, priced as
    a flag's re-read is, at the attempts left of two."""
    planned = worst = 0
    for e in _held_listed(run_dir):
        if _held_record_path(run_dir, e["pair"]).is_file():
            continue
        parts, _ = _crops(tables_dir, str(e.get("paper_id")), str(e.get("table_id")))
        if parts is None:
            continue
        left = attempts_left(rows, "verify_reread", f"{e['paper_id']}.{e['table_id']}", "r")
        if left:
            planned += 1
            worst += left * _bound_and_worst(reread_request(parts, models))[1]
    return planned, worst


def _summary(items, records, before, made, spent, unreadable, run_dir=None) -> VerifySummary:
    stopped: dict[str, int] = {}
    tiers: dict[str, int] = {}
    for it in items:
        rec = records.get(it.flag.flag_id)
        if rec is None:
            continue
        if rec["stopped_by"] is not None:
            stopped[rec["stopped_by"]] = stopped.get(rec["stopped_by"], 0) + 1
        t = "none" if rec["tier"] is None else str(rec["tier"])
        tiers[t] = tiers.get(t, 0) + 1
    s = VerifySummary(len(items), before, stopped, tiers, made, spent, unreadable)
    if run_dir is not None:
        s.held_tables_pending = held_tables_pending(run_dir)
        s.held_tables_reread = _held_counts(run_dir)
    return s


def verify_run(run_dir: Path, corpus_dir: Path, tables_dir: Path, client, fetcher, models: VerifyModels,
               budget: Budget, now: Callable[[], datetime], dry_run: bool = False, *,
               protocol: FrozenProtocol, params: Params = Params()) -> VerifySummary:
    """Every flag of a run folder through the checks. `protocol` is the posted frozen protocol the
    command checked (require_posted_protocol); the run folder must have been written under it."""
    run_dir = Path(run_dir)
    _check_run(run_dir, protocol)
    calls_path = run_dir / "verification" / "calls.sqlite"
    if dry_run:            # writes nothing, so it takes no lock
        items, unreadable = _collect(run_dir)
        records = _records(run_dir, items)
        rows = CallLedger.read_rows(calls_path) or []
        s = _summary(items, records, len(records), 0, sum(r["cost_nano"] for r in rows), unreadable, run_dir)
        s.planned_calls, s.worst_case_nano = _plan(run_dir, Path(corpus_dir), Path(tables_dir), models,
                                                   items, records, rows)
        held_calls, held_worst = _plan_held(run_dir, Path(tables_dir), models, rows)
        s.planned_calls += held_calls
        s.worst_case_nano += held_worst
        return s
    lock = _take_lock(run_dir)       # first: the records read below are then the only ones until the end
    try:
        items, unreadable = _collect(run_dir)
        records = _records(run_dir, items)
        before = len(records)
        (run_dir / "verification" / "raw").mkdir(parents=True, exist_ok=True)
        ctx = _Ctx(run_dir, Path(corpus_dir), Path(tables_dir), client, fetcher, models, budget, now, protocol,
                   Ledger(run_dir / "ledger.sqlite"), CallLedger(calls_path), params=params)
        groups: dict[str, list[_Item]] = {}
        for it in items:
            groups.setdefault(it.pair, []).append(it)
        try:
            for group in groups.values():
                td = _table_data(ctx, group)
                for it in group:            # verified before: the bundle and ledger row checked, the card written
                    if it.flag.flag_id in records:
                        _finish(ctx, it, td, records[it.flag.flag_id])
                if any(it.flag.flag_id not in records for it in group):
                    _verify_table(ctx, group, td, records)
            _verify_held(ctx)               # after the flags: one re-read per held table (item E8)
        except VerifyStopped as e:
            _write_held_review(run_dir)
            write_paper_pages(Path(tables_dir), run_dir)
            e.summary = _summary(items, records, before, ctx.made, ctx.calls.spent_nano(), unreadable, run_dir)
            raise
        _write_held_review(run_dir)
        write_paper_pages(Path(tables_dir), run_dir)
        return _summary(items, records, before, ctx.made, ctx.calls.spent_nano(), unreadable, run_dir)
    finally:
        lock.close()

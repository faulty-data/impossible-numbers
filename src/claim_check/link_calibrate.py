"""Item B6: Part B measured on made-up papers. Two paid readings of each, then the rule, then the known answers.

Every call is bounded before it is made, priced in the ledger, and stopped at the budget. An API error is entered at
the call's worst case and stops the run. A reply kept by an earlier run of the same folder is not paid for again.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from lead_tools.sources import find_quote, normalise
from table_check.llm.budget import Budget, BudgetStop, prompt_bound, worst_case_nano
from table_check.llm.client import Request, make_client, request_sha256
from table_check.llm.ledger import CallLedger, CallRecord
from table_check.llm.models import ReaderModels, load_models
from table_check.llm.prices import Usage, cost_nano, format_dollars

from .link_synth import KINDS, STYLES, make_papers
from .linking import SCHEMA, SYSTEM_1, SYSTEM_2, keep_claims, parse_reply, user_content
from .pairs import judge, pair_readings
from .settings import Settings
from .tables import read_tables

PURPOSE = "claim_linking"
MODELS_PROTOCOL = Path(__file__).resolve().parents[2] / "protocol" / "protocol.toml"
HONEST_KINDS = tuple(k for k in KINDS if k != "planted")
_ZERO = Usage(0, 0, 0, 0)


@dataclass(frozen=True)
class Call:
    paper_id: str
    reader: str                # "a" is reading 1, "b" reading 2
    request: Request
    bound: int                 # an upper bound on its prompt tokens
    worst_nano: int


class Stop(Exception):
    def __init__(self, why: str, message: str):
        super().__init__(message)
        self.why = why


def load_reader_models(path=MODELS_PROTOCOL) -> ReaderModels:
    return load_models(path)


def _request(paper, reader: str, models: ReaderModels, settings: Settings) -> Request:
    model, system = (models.reader_image, SYSTEM_1) if reader == "a" else (models.reader_text, SYSTEM_2)
    return Request(model, system, user_content(paper.text), SCHEMA, settings.linking.max_tokens, models.effort,
                   models.thinking)


def plan_calls(papers, models: ReaderModels, settings: Settings) -> list[Call]:
    """The two calls of each paper, in the order they are made, with the worst case of each."""
    out = []
    for paper in papers:
        for reader in "ab":
            req = _request(paper, reader, models, settings)
            bound = prompt_bound(req.system, [b.text for b in req.content] + [json.dumps(req.schema)], [])
            out.append(Call(paper.paper_id, reader, req, bound, worst_case_nano(req.model, bound, req.max_tokens)))
    return out


def worst_total(plan: list[Call]) -> int:
    return sum(c.worst_nano for c in plan)


def _raw_path(out, call: Call) -> Path:
    return Path(out) / "raw" / f"{call.paper_id}.{call.reader}.json"


def _kept_reply(out, call: Call) -> dict | None:
    if out is None or not _raw_path(out, call).is_file():
        return None
    try:
        kept = json.loads(_raw_path(out, call).read_text(encoding="utf-8"))
        digest, kept = kept["request_sha256"], {"text": kept["text"], "stop_reason": kept["stop_reason"]}
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop("error", "a kept reply cannot be read") from None
    if digest != request_sha256(call.request):
        raise Stop("error", "a kept reply answers another request")
    return kept


def _error_name(e: BaseException) -> str:
    status = getattr(e, "status_code", None)
    return type(e).__name__ + (f" {status}" if isinstance(status, int) else "")


def _send(client, call: Call, budget: Budget, ledger: CallLedger, out, made: list[Call]) -> dict:
    """One paid call: checked against the budget, priced, and its reply kept."""
    req, digest, spent = call.request, request_sha256(call.request), ledger.spent_nano()

    def record(usage, cost, is_bound, outcome):
        ledger.record(CallRecord(PURPOSE, req.model, call.paper_id, call.reader, 1, usage, cost, is_bound, outcome,
                                 digest))

    if budget.paused(spent):
        raise Stop("pause", "paused at 80% of the budget (--past-pause continues)")
    try:
        budget.check_before(spent, call.worst_nano)
    except BudgetStop as e:
        raise Stop("budget", str(e)) from None
    made.append(call)
    try:
        reply = client.send(req)
    except BaseException as e:             # an interrupt too: the call may have been paid for
        record(_ZERO, call.worst_nano, True, f"error:{type(e).__name__}")
        if not isinstance(e, Exception):
            raise
        raise Stop("error", _error_name(e)) from None
    exceeded = reply.usage.prompt_tokens > call.bound
    record(reply.usage, cost_nano(req.model, reply.usage), False,
           "bound_exceeded" if exceeded else "ok" if reply.text else "empty")
    kept = {"model": reply.model, "stop_reason": reply.stop_reason, "text": reply.text, "request_sha256": digest}
    if out is not None:
        path = _raw_path(out, call)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    if exceeded:
        raise Stop("error", "prompt bound exceeded")
    return kept


def _claims_of(reply: dict, counted: Counter) -> list[dict]:
    if reply["stop_reason"] != "end_turn":
        counted["reply did not end normally"] += 1
        return []
    return parse_reply(reply["text"], counted)


def apply_rule(replies: list[dict], claim_text: str, text: str, settings: Settings, tables=()) -> dict:
    """Items B2 to B4: what code keeps of two replies, pairs and decides, with everything left out counted by reason."""
    unread, dropped, kept = Counter(), Counter(), []
    for reply in replies:
        got, why = keep_claims(_claims_of(reply, unread), claim_text, text, settings)
        kept.append(got)
        dropped += why
    pairs, not_paired = pair_readings(*kept, settings)
    flags, not_flagged = [], Counter()
    for pair in pairs:
        flag, reason = judge(pair, settings, tables, text)
        if flag:
            flags.append(flag)
        else:
            not_flagged[reason] += 1
    return {"kept": [len(k) for k in kept], "pairs": len(pairs), "flags": flags, "replies_not_read": dict(unread),
            "dropped": dict(dropped), "not_paired": dict(not_paired), "pairs_not_flagged": dict(not_flagged)}


def _is_planted(flag: dict, paper) -> bool:
    """The flag is the planted sentence with the planted test: its quote holds the test, or is part of its passage."""
    if paper.planted_sentence is None or normalise(flag["sentence"]) != normalise(paper.planted_sentence):
        return False
    quote = flag["test_quote"]
    return find_quote(paper.planted_quote, quote) or find_quote(quote, paper.planted_passage)


def score_paper(paper, replies: list[dict], settings: Settings) -> dict:
    """What the rule makes of the two replies to one paper, beside its known answer."""
    got = apply_rule(replies, paper.claim_text, paper.text, settings, read_tables(paper.xml))
    got["flags"] = [f | {"is_planted": _is_planted(f, paper)} for f in got["flags"]]
    return {"paper_id": paper.paper_id, "kind": paper.kind, "style": paper.style} | got


def _kind_totals(scored: list[dict]) -> dict[str, dict]:
    out = {}
    for kind in KINDS:
        of = [s for s in scored if s["kind"] == kind]
        out[kind] = {"papers": len(of), "papers_with_a_flag": sum(bool(s["flags"]) for s in of),
                     "caught": sum(any(f["is_planted"] for f in s["flags"]) for s in of),
                     "other_flags": sum(not f["is_planted"] for s in of for f in s["flags"]),
                     "claims_kept": sum(sum(s["kept"]) for s in of), "pairs": sum(s["pairs"] for s in of)}
    return out


def gates(kinds: dict, max_flagged: int = 1, min_caught: int = 60) -> list[tuple[str, bool]]:
    """B6. A gate over no papers is not passed."""
    honest = sum(kinds[k]["papers"] for k in HONEST_KINDS)
    flagged = sum(kinds[k]["papers_with_a_flag"] for k in HONEST_KINDS)
    planted = kinds["planted"]
    return [
        (f"clean, owned and decoy papers with a flag, at most {max_flagged} in 100",
         honest > 0 and 100 * flagged <= max_flagged * honest),
        (f"planted papers caught, at least {min_caught} in 100",
         planted["papers"] > 0 and 100 * planted["caught"] >= min_caught * planted["papers"]),
    ]


def readings(client, calls: list[Call], budget: Budget, ledger: CallLedger, out, made: list[Call]) -> list[dict]:
    """The reply to each call, a kept one where there is one; every paid call is added to ``made``. Raises Stop."""
    replies = []
    for call in calls:
        reply = _kept_reply(out, call)
        if reply is None:
            reply = _send(client, call, budget, ledger, out, made)
        replies.append(reply)
    return replies


_COUNTED = ("replies_not_read", "dropped", "not_paired", "pairs_not_flagged")


def _total(scored: list[dict], name: str) -> dict:
    return dict(sum((Counter(s[name]) for s in scored), Counter()))


def run(client, papers, models: ReaderModels, settings: Settings, budget: Budget, ledger: CallLedger,
        out=None) -> dict:
    """Two readings of each paper, scored. With ``out`` every raw reply is kept in ``out/raw``. A stopped run scores
    the papers read twice, and passes no gate."""
    plan = plan_calls(papers, models, settings)
    scored, made, stopped, error = [], [], None, None
    try:
        for i, paper in enumerate(papers):
            replies = readings(client, plan[2 * i: 2 * i + 2], budget, ledger, out, made)
            scored.append(score_paper(paper, replies, settings))
    except Stop as e:
        stopped, error = e.why, str(e)
    kinds = _kind_totals(scored)
    held = gates(kinds, settings.linking.max_flagged_in_100, settings.linking.min_caught_in_100)
    complete = stopped is None

    return {
        "models": {"reading 1": models.reader_image, "reading 2": models.reader_text}, "effort": models.effort,
        "thinking": models.thinking, "max_tokens": settings.linking.max_tokens, "version": settings.version,
        "papers": len(papers), "papers_scored": len(scored), "complete": complete, "stopped": stopped, "error": error,
        "calls": len(made), "spent_nano": ledger.spent_nano(), "kinds": kinds,
        **{name: _total(scored, name) for name in _COUNTED},
        "gates": [{"gate": name, "passed": complete and ok} for name, ok in held],
        "passed": complete and all(ok for _, ok in held), "by_paper": scored,
    }


# ---------------------------------------------------------------- the command

def plan_text(plan: list[Call], models: ReaderModels, settings: Settings, what: str) -> str:
    lines = [what, f"calls: {len(plan)}"]
    for name, reader, model in (("reading 1", "a", models.reader_image), ("reading 2", "b", models.reader_text)):
        calls = [c for c in plan if c.reader == reader]
        lines.append(f"  {name}: {model}, {len(calls)} calls, worst case {format_dollars(worst_total(calls))}")
    lines += [f"effort {models.effort}, thinking {models.thinking}, at most {settings.linking.max_tokens} tokens a reply",
              f"dearest single call, worst case: {format_dollars(max((c.worst_nano for c in plan), default=0))}",
              f"worst case: {format_dollars(worst_total(plan))}"]
    return "\n".join(lines)


def report_text(r: dict) -> str:
    lines = [f"papers scored: {r['papers_scored']} of {r['papers']}; calls made: {r['calls']}; "
             f"spent: {format_dollars(r['spent_nano'])}"]
    for kind, k in r["kinds"].items():
        lines.append(f"  {kind}: " + ", ".join(f"{name.replace('_', ' ')} {n}" for name, n in k.items()))
    for name in ("replies_not_read", "dropped", "not_paired", "pairs_not_flagged"):
        counts = "; ".join(f"{why}: {n}" for why, n in sorted(r[name].items())) or "none"
        lines.append(f"{name.replace('_', ' ')}: {counts}")
    if r["stopped"]:
        lines.append(f"stopped ({r['stopped']}): {r['error']}")
    lines += [f"  {'PASS' if g['passed'] else 'FAIL'}  {g['gate']}" for g in r["gates"]]
    return "\n".join(lines)


def check_budget(plan: list[Call], budget: Budget, out: Path) -> None:
    """ValueError when the budget does not cover the worst case of the calls whose replies are not kept in ``out``."""
    left = [c for c in plan if not _raw_path(out, c).is_file()]
    spent = CallLedger.read_spent(out / "calls.sqlite") or 0
    if spent + worst_total(left) > budget.limit_nano:
        raise ValueError(f"the worst case is {format_dollars(worst_total(left))} with {format_dollars(spent)} spent, "
                         f"over the budget of {format_dollars(budget.limit_nano)}")


def calibrate_links(settings: Settings, budget: Budget, out: Path, models: ReaderModels, per_kind: int,
                    until_budget: bool = False, seed: int | None = None) -> dict:
    """The paid measurement, written to ``out``. Raises ValueError when the budget does not cover its worst case,
    unless ``until_budget``: then the run starts and stops before the first call whose own worst case would cross
    the budget (every call is checked so in ``_send``), and what was scored by then is reported as not complete."""
    seed = settings.linking.seed if seed is None else seed
    papers = make_papers(seed, per_kind)
    if not until_budget:
        check_budget(plan_calls(papers, models, settings), budget, out)
    client = make_client()
    out.mkdir(parents=True, exist_ok=True)
    r = run(client, papers, models, settings, budget, CallLedger(out / "calls.sqlite"), out=out)
    r |= {"seed": seed, "papers_per_kind": per_kind}
    (out / "results.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return r


# ---------------------------------------------------------------- the same replies under the rule as it now stands

CAUGHT = "caught"


def _is_whole(claim: dict, paper) -> bool:
    return isinstance(claim.get("sentence"), str) and find_quote(paper.planted_sentence, claim["sentence"])


def first_loss(paper, replies: list[dict], settings: Settings) -> str:
    """The first place where the planted sentence of a paper is lost, or CAUGHT."""
    kept = []
    for reader, reply in enumerate(replies, 1):
        listed = [c for c in _claims_of(reply, Counter()) if _is_whole(c, paper)]
        if not listed:
            return f"reader {reader} did not list it"
        got, why = keep_claims(listed, paper.claim_text, paper.text, settings)
        if not got:
            return f"reader {reader}: " + "; ".join(sorted(why))
        kept.append(got)
    pairs, not_paired = pair_readings(*kept, settings)
    if not pairs:
        return "not paired: " + "; ".join(sorted(not_paired))
    flag, reason = judge(pairs[0], settings, read_tables(paper.xml), paper.text)
    if flag is None:
        return "not flagged: " + reason
    return CAUGHT if _is_planted(flag, paper) else "flagged with another test"


def rescore(settings: Settings, folder: Path, models: ReaderModels, per_kind: int, seed: int | None = None) -> dict:
    """The kept replies of a run in ``folder``, scored by the rule as it now stands. No call is made. ValueError when a
    reply is missing, cannot be read, or answers another request than the one these papers and briefs make."""
    seed = settings.linking.seed if seed is None else seed
    papers = make_papers(seed, per_kind)
    plan, scored = plan_calls(papers, models, settings), []
    for i, paper in enumerate(papers):
        try:
            replies = [_kept_reply(folder, call) for call in plan[2 * i: 2 * i + 2]]
        except Stop as e:
            raise ValueError(f"{paper.paper_id}: {e}") from None
        if None in replies:
            raise ValueError(f"{paper.paper_id}: no kept reply of reading {replies.index(None) + 1}")
        scored.append(score_paper(paper, replies, settings))
        if paper.kind == "planted":
            scored[-1]["planted_sentence"] = first_loss(paper, replies, settings)
    kinds, by_style = _kind_totals(scored), {}
    for style in STYLES:
        of = [s for s in scored if s["style"] == style]
        lost = Counter(s["planted_sentence"] for s in of if s["kind"] == "planted")
        by_style[style] = {"planted": lost.total(), "caught": lost.pop(CAUGHT, 0), "lost": dict(lost),
                           "honest": sum(s["kind"] != "planted" for s in of),
                           "honest_with_a_flag": sum(s["kind"] != "planted" and bool(s["flags"]) for s in of)}
    held = gates(kinds, settings.linking.max_flagged_in_100, settings.linking.min_caught_in_100)
    return {
        "rescore": True, "calls": 0, "seed": seed, "papers_per_kind": per_kind, "version": settings.version,
        "papers": len(papers), "kinds": kinds, "by_style": by_style,
        **{name: _total(scored, name) for name in _COUNTED},
        "gates": [{"gate": name, "passed": ok} for name, ok in held], "passed": all(ok for _, ok in held),
        "by_paper": scored,
    }


def rescore_text(r: dict) -> str:
    lines = [f"re-score of kept replies, no call made: {r['papers']} papers, seed {r['seed']}",
             "not an independent measurement where a rule was changed after these replies were seen"]
    for kind, k in r["kinds"].items():
        lines.append(f"  {kind}: " + ", ".join(f"{name.replace('_', ' ')} {n}" for name, n in k.items()))
    for style, k in r["by_style"].items():
        lines.append(f"{style}: caught {k['caught']} of {k['planted']}; honest papers with a flag "
                     f"{k['honest_with_a_flag']} of {k['honest']}")
        lines += [f"    {n}  {why}" for why, n in sorted(k["lost"].items(), key=lambda x: (-x[1], x[0]))]
    lines += [f"  {'PASS' if g['passed'] else 'FAIL'}  {g['gate']}" for g in r["gates"]]
    return "\n".join(lines)


def write_rescore(r: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "rescore-results.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8",
                                              newline="\n")
    (out / "rescore-summary.txt").write_text(rescore_text(r) + "\n", encoding="utf-8", newline="\n")

"""Running the balance-table screen over a run's stored readings (protocol 2.0, section A, item 5).

Three steps, the first free:
1. Code finds the candidate tables: the two readings agree (the gate of version 1), the table has at least
   two arm columns with a group size, its caption places it as the study's baseline table (baseline.py; the
   caption is the one the cut found, in the tables folder's regions/), and the paper's text says "random"
   somewhere. Nothing is paid for.
2. One model call per candidate paper reads its design facts (design_reading.SYSTEM). The reply is kept
   on disk and in the calls ledger, under a hard budget; a paper already read is not read again.
3. Code checks each reply against the paper (parse_design) and screens each candidate table
   (screen.screen_table). The results are written one file per table, with a summary.

The paper's text is data, never an instruction.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from table_check.gate import agree
from table_check.llm.budget import Budget, BudgetStop, prompt_bound, worst_case_nano
from table_check.llm.client import Request, request_sha256
from table_check.llm.ledger import CallLedger, CallRecord
from table_check.llm.prices import Usage, cost_nano
from table_check.model import table_from_dict
from table_check.reading.paper import PaperNotAccepted, PaperNotInCorpus
from table_check.verify.paper_text import paper_text_cut

from .baseline import not_baseline_reason
from .design_reading import SYSTEM, parse_design, user_content
from .screen import BalanceDesign, BalanceResult, _find_arms, _table_sizes, screen_table

PURPOSE = "balance_design"
MODEL = "claude-haiku-5-5"
EFFORT = "medium"
THINKING = "adaptive"
MAX_TOKENS = 4000
PAPER_MAX_CHARS = 200000
_RANDOM = re.compile(r"\brandom(?:i[sz]ed|i[sz]ation|ly)\b", re.I)
_ZERO = Usage(0, 0, 0, 0)

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["randomized", "randomized_quote", "unit", "unit_quote", "allocation", "allocation_quote",
                 "stratified_on", "stratified_quote"],
    "properties": {
        "randomized": {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
        "randomized_quote": {"type": "string"},
        "unit": {"anyOf": [{"type": "string", "enum": ["individual", "cluster", "crossover"]}, {"type": "null"}]},
        "unit_quote": {"type": "string"},
        "allocation": {"anyOf": [{"type": "string", "enum": ["simple", "blocked", "stratified", "minimized"]},
                                 {"type": "null"}]},
        "allocation_quote": {"type": "string"},
        "stratified_on": {"type": "array", "items": {"type": "string"}},
        "stratified_quote": {"type": "string"},
    },
}


@dataclass
class Candidate:
    pair: str            # paper_id.table_id
    paper_id: str
    table: object        # the agreed Table


@dataclass
class BalanceSummary:
    tables: int = 0
    candidates: int = 0
    candidate_papers: int = 0
    designs_read_before: int = 0
    calls: int = 0
    spent_nano: int = 0
    worst_case_nano: int = 0
    screened: int = 0
    hits: int = 0
    strong_hits: int = 0
    skipped: dict = field(default_factory=dict)
    not_candidates: dict = field(default_factory=dict)
    stopped: str | None = None


def design_request(paper_text: str) -> Request:
    return Request(MODEL, SYSTEM, user_content(paper_text), SCHEMA, MAX_TOKENS, EFFORT, THINKING)


def _count(d: dict, k: str) -> None:
    d[k] = d.get(k, 0) + 1


def load_captions(tables_dir: Path | None) -> dict[str, str]:
    """pair id -> caption, from the cut's regions/ files; empty when there is no tables folder."""
    caps: dict[str, str] = {}
    if tables_dir is None or not (Path(tables_dir) / "regions").is_dir():
        return caps
    for f in sorted((Path(tables_dir) / "regions").glob("*.json")):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
            for t in rec.get("tables") or ():
                if isinstance(t, dict) and isinstance(t.get("pair_id"), str) and isinstance(t.get("caption"), str):
                    caps[t["pair_id"]] = t["caption"]
        except (OSError, ValueError, AttributeError):
            continue
    return caps


class NoCaptions(ValueError):
    """The tables folder is missing, has no regions/, or names none of the transcribed tables: without
    captions the baseline rule would screen nothing, so the run stops instead of saying nothing."""


def find_candidates(transcripts_dir: Path, corpus_dir: Path, s: BalanceSummary, tables_dir: Path | None, *,
                    baseline_rule: bool = True) -> tuple[list[Candidate], dict]:
    """The candidate tables, and each candidate paper's text (paper_id -> text).

    tables_dir is the cut's folder holding regions/ (pilot/<run>-tables). A table whose caption is missing is
    not the baseline table as far as code can tell, and is not screened; but a folder that is missing, has no
    regions/, or matches no transcribed table raises NoCaptions. baseline_rule=False is only for measuring
    the rule, and needs no folder."""
    texts: dict[str, str | None] = {}
    captions = load_captions(tables_dir)
    if baseline_rule:
        if tables_dir is None or not (Path(tables_dir) / "regions").is_dir():
            raise NoCaptions(f"no regions/ folder in the tables folder {tables_dir!s}")
        pairs = {f.name[: -len(".a.json")] for f in transcripts_dir.glob("*.a.json")}
        if pairs and not pairs & captions.keys():
            raise NoCaptions(f"no caption in {tables_dir!s} matches a transcribed table")
    out: list[Candidate] = []
    probe = BalanceDesign(randomized=True)
    for fa in sorted(transcripts_dir.glob("*.a.json")):
        pair = fa.name[: -len(".a.json")]
        fb = fa.with_name(pair + ".b.json")
        if not fb.exists():
            continue
        s.tables += 1
        try:
            a, b = (table_from_dict(json.loads(f.read_text(encoding="utf-8"))) for f in (fa, fb))
        except (OSError, ValueError, KeyError, TypeError):
            _count(s.not_candidates, "reading cannot be loaded")
            continue
        gate = agree(a, b)
        if gate.status != "ok" or gate.table is None:
            _count(s.not_candidates, "readings disagree")
            continue
        t = gate.table
        if len(_find_arms(t, probe, _table_sizes(t), [])) < 2:
            _count(s.not_candidates, "fewer than two arms with a group size")
            continue
        if baseline_rule:
            why = not_baseline_reason(captions.get(pair), t.cols())
            if why is not None:
                _count(s.not_candidates, why)
                continue
        pid = pair.split(".")[0]
        if pid not in texts:
            try:
                texts[pid] = paper_text_cut(corpus_dir, pid, PAPER_MAX_CHARS)[0]
            except (PaperNotInCorpus, PaperNotAccepted, OSError, ValueError):
                texts[pid] = None
        if texts[pid] is None:
            _count(s.not_candidates, "paper text cannot be read")
            continue
        if not _RANDOM.search(texts[pid]):
            _count(s.not_candidates, "paper never says random")
            continue
        out.append(Candidate(pair, pid, t))
    s.candidates = len(out)
    papers = {c.paper_id for c in out}
    s.candidate_papers = len(papers)
    return out, {p: texts[p] for p in papers}


def _read_design(out: Path, pid: str, text: str, client, calls: CallLedger, budget: Budget,
                 s: BalanceSummary) -> str | None:
    """The kept reply for this paper, reading it first if needed; None if the call gave nothing usable."""
    kept = out / "designs" / f"{pid}.json"
    if kept.exists():
        s.designs_read_before += 1
        return json.loads(kept.read_text(encoding="utf-8"))["text"]
    req = design_request(text)
    bound = prompt_bound(req.system, [b.text for b in req.content], [])
    worst = worst_case_nano(req.model, bound, req.max_tokens)
    digest = request_sha256(req)
    spent = calls.spent_nano()
    if budget.paused(spent):
        raise BudgetStop("paused at 80% of the budget (--past-pause continues)")
    budget.check_before(spent, worst)
    s.calls += 1
    try:
        reply = client.send(req)
    except Exception as e:
        calls.record(CallRecord(PURPOSE, req.model, pid, "r", 1, _ZERO, worst, True,
                                f"error:{type(e).__name__}", digest))
        raise
    calls.record(CallRecord(PURPOSE, req.model, pid, "r", 1, reply.usage, cost_nano(req.model, reply.usage),
                            False, "ok" if reply.text else "empty", digest))
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({"model": reply.model, "stop_reason": reply.stop_reason, "text": reply.text,
                                "request_sha256": digest}, ensure_ascii=False, indent=1),
                    encoding="utf-8", newline="\n")
    return reply.text


def result_to_dict(r: BalanceResult, design: BalanceDesign, dropped: tuple[str, ...]) -> dict:
    d = asdict(r)
    d["directions"] = sorted(r.directions)
    d["k"] = r.k
    d["design"] = asdict(design)
    d["design_facts_dropped"] = list(dropped)
    return d


def balance_run(transcripts_dir, corpus_dir, out_dir, client, budget: Budget, *, dry_run: bool,
                tables_dir) -> BalanceSummary:
    transcripts_dir, corpus_dir, out = Path(transcripts_dir), Path(corpus_dir), Path(out_dir)
    s = BalanceSummary()
    cands, texts = find_candidates(transcripts_dir, corpus_dir, s, None if tables_dir is None else Path(tables_dir))
    out.mkdir(parents=True, exist_ok=True)
    calls = CallLedger(out / "calls.sqlite")
    if dry_run:
        for pid, text in texts.items():
            if (out / "designs" / f"{pid}.json").exists():
                s.designs_read_before += 1
                continue
            req = design_request(text)
            s.worst_case_nano += worst_case_nano(req.model, prompt_bound(req.system, [b.text for b in req.content],
                                                                         []), req.max_tokens)
        s.spent_nano = calls.spent_nano()
        return s
    replies: dict[str, str | None] = {}
    try:
        for pid in sorted(texts):
            replies[pid] = _read_design(out, pid, texts[pid], client, calls, budget, s)
    except BudgetStop as e:
        s.stopped = str(e)
    for c in cands:
        if c.paper_id not in replies:
            continue
        design, dropped = parse_design(replies[c.paper_id] or "", texts[c.paper_id], c.table.rows())
        r = screen_table(c.table, design)
        (out / "tables").mkdir(exist_ok=True)
        (out / "tables" / f"{c.pair}.json").write_text(
            json.dumps(result_to_dict(r, design, dropped), ensure_ascii=False, indent=1, default=str),
            encoding="utf-8", newline="\n")
        if r.status == "skipped":
            _count(s.skipped, r.skip_reason or "skipped")
        else:
            s.screened += 1
            s.hits += len(r.hits)
            s.strong_hits += sum(h.strong for h in r.hits)
    s.spent_nano = calls.spent_nano()
    (out / "summary.json").write_text(json.dumps(asdict(s), indent=1), encoding="utf-8", newline="\n")
    return s

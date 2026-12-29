"""The rows of the report, from the facts read: pure code, no files."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from table_check.corpus.openalex import PARTS

from .read import BatchData, ProtocolInfo, ReportStop
from .stats import newcombe_difference, wilson

MIN_CHECKED = 200
BEFORE_NOTE = "declared after these papers were drawn"
AFTER_NOTE = "declared in advance"
POOL_LABEL = "All papers of the pool"
COUNT_KEYS = ("accepted", "checked", "not_read", "no_table_tested", "tables_tested", "flags", "tier1", "tier2",
              "no_tier", "tier2_candidates", "loosened", "removed_by_corrections", "stopped_corrections_other",
              "stopped_reread_no_match", "stopped_reread_unmade", "stopped_innocent", "not_yet_verified", "held_tables", "held_flags", "papers_with_flag")


def batch_period(batch: BatchData, info: ProtocolInfo) -> str | None:
    """Pool 2 only: "before" or "after" the posting of version 1.3. posted_on is a local date on the posting machine
    and the register stamp is UTC, so a batch counts as after only when its UTC draw date is at least two days later
    than posted_on (drawn date > posted_on + 1 day); otherwise before. Every batch is before when posted_on is empty."""
    if batch.pool != 2:
        return None
    if info.posted_on is None or batch.drawn_on is None:
        return "before"
    try:
        drawn = date.fromisoformat(batch.drawn_on)
        posted = date.fromisoformat(info.posted_on)
    except ValueError:
        raise ReportStop("a draw date or the posting date is not a date") from None
    return "after" if drawn > posted + timedelta(days=1) else "before"


def row_specs(pool: int, info: ProtocolInfo) -> list[dict]:
    specs = [{"kind": "pool", "label": POOL_LABEL, "topic": None, "period": None, "note": None}]
    if pool == 3:
        specs += [{"kind": "part", "label": f"Part: {p}", "topic": None, "period": None, "note": None} for p in PARTS]
    if pool == 1:
        return specs
    added = {n for n, _ in info.added}
    for name in info.topics:
        if pool == 2 and name in added:
            specs.append({"kind": "topic", "label": name, "topic": name, "period": "before", "note": BEFORE_NOTE})
            specs.append({"kind": "topic", "label": name, "topic": name, "period": "after", "note": AFTER_NOTE})
        else:
            specs.append({"kind": "topic", "label": name, "topic": name, "period": None, "note": None})
    return specs


def _member(spec: dict, batch: BatchData, paper, period: str | None) -> bool:
    if spec["kind"] == "pool":
        return True
    if spec["kind"] == "part":
        return f"Part: {paper.part}" == spec["label"]
    return spec["topic"] in paper.topics and (spec["period"] is None or spec["period"] == period)


def _row(spec: dict, items, z: float) -> dict:
    c = {k: 0 for k in COUNT_KEYS}
    by_rule: dict[str, int] = {}
    unknown_cut = False
    denominator = 0
    with_flag: list[str] = []
    left_out = 0
    unfinished = set()
    for batch, paper in items:
        c["accepted"] += 1
        c["checked"] += paper.checked
        c["tables_tested"] += paper.tables_tested
        c["held_tables"] += paper.held_tables
        c["held_flags"] += paper.held_flags
        if paper.not_read is None:
            unknown_cut = True
        elif paper.not_read and not paper.checked:
            c["not_read"] += 1
        if not batch.finished:
            unfinished.add(batch.name)
            c["not_yet_verified"] += sum(1 for f in paper.flags if not f.verified)
            left_out += sum(1 for f in paper.flags if f.verified)
            continue
        denominator += paper.checked
        counted = False
        for f in paper.flags:
            c["flags"] += 1
            c["tier1"] += f.tier == 1
            c["tier2"] += f.tier == 2
            c["no_tier"] += f.tier is None
            c["tier2_candidates"] += f.candidate
            c["removed_by_corrections"] += f.stopped_by == "corrections" and f.correction_on_record
            c["stopped_corrections_other"] += f.stopped_by == "corrections" and not f.correction_on_record
            c["stopped_reread_no_match"] += f.stopped_by == "reread" and f.reread_matches is False
            c["stopped_reread_unmade"] += f.stopped_by == "reread" and f.reread_matches is not False
            c["stopped_innocent"] += f.stopped_by == "innocent"
            if f.loosened:
                c["loosened"] += 1
                for rule in f.loosened:
                    by_rule[rule] = by_rule.get(rule, 0) + 1
            if f.tier in (1, 2) and f.stopped_by != "corrections":
                counted = True
        if paper.checked and counted:
            with_flag.append(paper.paper_id)
    if unknown_cut:
        c["not_read"] = None
        c["no_table_tested"] = c["accepted"] - c["checked"]
    else:
        c["no_table_tested"] = c["accepted"] - c["checked"] - c["not_read"]
    c["papers_with_flag"] = len(with_flag)
    w = wilson(len(with_flag), denominator, z)
    return {**spec, **c, "loosened_by_rule": dict(sorted(by_rule.items())),
            "flags_left_out": left_out, "batches_not_finished": sorted(unfinished),
            "checked_in_finished_batches": denominator,
            "rate": None if denominator == 0 else len(with_flag) / denominator,
            "interval": None if w is None else [w[0], w[1]],
            "paper_ids_with_flag": sorted(with_flag)}


@dataclass
class PoolData:
    pool: int
    batches: list[BatchData]
    rows: list[dict]
    member_sets: list[set]       # per row: the (batch index, paper id) pairs that checked and are in finished batches


def build_pool(pool: int, batches: list[BatchData], info: ProtocolInfo) -> PoolData:
    seen: set[str] = set()
    for b in batches:
        for p in b.papers:
            if p.paper_id in seen:
                raise ReportStop(f"pool {pool}: a paper is in more than one batch")
            seen.add(p.paper_id)
    rows, sets = [], []
    for spec in row_specs(pool, info):
        items = [(b, p) for b in batches for p in b.papers if _member(spec, b, p, batch_period(b, info))]
        rows.append(_row(spec, items, info.wilson_z))
        sets.append({p.paper_id for b, p in items if b.finished and p.checked})
    return PoolData(pool, batches, rows, sets)


def batch_summary(b: BatchData, index: int, info: ProtocolInfo) -> dict:
    return {"batch": f"{index}: {b.name}", "index": index, "name": b.name, "accepted": len(b.papers), "drawn_on": b.drawn_on,
            "period": batch_period(b, info), "stopped": b.stopped, "flags": b.flags_total,
            "flags_not_yet_verified": b.flags_unverified,
            "verification": "verification not finished" if b.flags_unverified else "finished",
            "run": "run not finished" if b.unreadable_tables else "run finished",
            "unreadable_tables": b.unreadable_tables, "run_protocol_sha256_12": b.run_protocol[:12],
            "cut_index_found": b.tables_known}


def alias_table(pd: PoolData) -> dict[str, int]:
    """The names a row can be asked for by --compare, in lower case, to its index."""
    out: dict[str, int] = {}
    for i, r in enumerate(pd.rows):
        names = [r["label"]]
        if r["kind"] == "part":
            names.append(r["label"].split(": ", 1)[1])
        if r["period"]:
            names = [f"{n} ({r['period']})" for n in names]
        for n in names:
            out.setdefault(n.lower(), i)
    return out


def resolve_row(spec: str, pools: dict[int, PoolData]) -> tuple[int, int]:
    pool_text, sep, label = spec.partition(":")
    if not sep or pool_text.strip() not in ("1", "2", "3", "4"):
        raise ReportStop(f"--compare {spec!r}: name a row as POOL:ROW, for example 3:priority")
    pool = int(pool_text)
    if pool not in pools:
        raise ReportStop(f"--compare {spec!r}: pool {pool} is not among the batches given")
    idx = alias_table(pools[pool]).get(label.strip().lower())
    if idx is None:
        raise ReportStop(f"--compare {spec!r}: no such row in pool {pool} (a pool 2 added topic needs '(before)' or '(after)')")
    return pool, idx


def compare(spec_a: str, spec_b: str, pools: dict[int, PoolData], z: float) -> dict:
    (pa, ia), (pb, ib) = resolve_row(spec_a, pools), resolve_row(spec_b, pools)
    if pa != pb:
        raise ReportStop("--compare: the two rows must be in one pool")
    pd = pools[pa]
    ra, rb = pd.rows[ia], pd.rows[ib]
    if ia == ib or ra["kind"] != rb["kind"] or ra["kind"] not in ("topic", "part"):
        raise ReportStop("--compare: name two different topic rows of one pool, or the two parts of pool 3; "
                         "a whole pool, or a topic against a part, is not compared")
    name = lambda r: r["label"] + (f" ({r['period']})" if r["period"] else "")
    out = {"pool": pa, "row_a": name(ra), "row_b": name(rb),
           "checked_a": ra["checked_in_finished_batches"], "checked_b": rb["checked_in_finished_batches"],
           "papers_with_flag_a": ra["papers_with_flag"], "papers_with_flag_b": rb["papers_with_flag"],
           "shared_papers": len(pd.member_sets[ia] & pd.member_sets[ib])}
    if min(out["checked_a"], out["checked_b"]) < MIN_CHECKED:
        return {**out, "compared": False}
    d, lo, hi = newcombe_difference(out["papers_with_flag_a"], out["checked_a"], out["papers_with_flag_b"],
                                    out["checked_b"], z)
    return {**out, "compared": True, "interval_a": ra["interval"], "interval_b": rb["interval"],
            "rate_a": ra["rate"], "rate_b": rb["rate"], "difference": d, "difference_interval": [lo, hi]}

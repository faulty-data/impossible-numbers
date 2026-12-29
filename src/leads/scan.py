"""Scan stored readings, run folders and corpus folders for leads, rank them, and write them out.

Reads only. Calls no model. Writes only into the output folder it is given.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from table_check.model import InvalidTable, Table, table_from_dict
from table_check.params import Params
from table_check.runner import run_table

from .families import Lead, one_reading, equal_spreads, face_value, last_digits, one_reader, recorded, repeated_lines

WEIGHTS = {"L3u": 0, "L1c": 4, "L1": 2, "L2held": 2, "L2split": 3, "L2aside": 1, "L3": 2, "L4a": 3, "L4b": 1, "L4c": 0}
KEY_BONUS = {"key": 3, "unknown": 1, "not_key": 0}
CROSS_BONUS = 3
PRIORITY_PER_TABLE = 3
PRIORITY_FAMILIES = frozenset({"L1c", "L1", "L3", "L2held", "L2split"})
SHARED_BONUS = 1


def score(lead: Lead, verdict: str = "unknown", shared: bool = False) -> int:
    return (WEIGHTS[lead.family] + (CROSS_BONUS if lead.crosses_line else 0) + KEY_BONUS.get(verdict, 0)
            + (SHARED_BONUS if shared else 0))


def _load(path: Path) -> Table | None:
    try:
        return table_from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, InvalidTable, KeyError, TypeError):
        return None


def pair_ids(pairs_dir: Path) -> list[str]:
    ids = set()
    for p in pairs_dir.iterdir():
        for suf in (".a.json", ".b.json"):
            if p.name.endswith(suf) and len(p.name) > len(suf):
                ids.add(p.name[:-len(suf)])
    return sorted(ids)


def table_leads(a: Table, b: Table, params: Params) -> tuple[str, list[Lead], list[Table]]:
    """The registered status of one pair, its leads, and the tables the paper-level families should see."""
    o = run_table(a, b, params)
    leads: list[Lead] = []
    registered = list(o.flags) + list(o.held_flags) + list(o.set_aside_flags) + [f for _, f in o.split_flags]
    reg_sigs = {(str(f.check), f.direction, frozenset((k.row, k.col, str(k.role)) for k in f.cells))
                for f in registered}
    g = o.gate
    lost = o.status in ("disagreed", "incoherent") or bool(g.disagreed or g.only_in_a or g.only_in_b
                                                          or g.dropped_with_position or g.repeated)
    if lost:
        # L1: flags either reading raises alone that the registered run could not raise.
        for lead in one_reader(a, b, params):
            if (lead.check, lead.direction, frozenset(c[:3] for c in lead.cells)) not in reg_sigs:
                leads.append(lead)
    if o.status in ("disagreed", "incoherent"):
        for x, name in ((a, "A"), (b, "B")):
            for f in face_value(x, params) + repeated_lines(x) + equal_spreads(x):
                f.reading = name
                leads.append(f)
        seen = []
    else:
        table = o.table or a
        flagged = {(k.row, k.col) for f in registered for k in f.cells}
        leads += recorded({**{"paper_id": a.paper_id, "table_id": a.table_id},
                           "held_flags": [_fd(f) for f in o.held_flags],
                           "set_aside_flags": [_fd(f) for f in o.set_aside_flags],
                           "split_flags": [{**_fd(f), "reading": r} for r, f in o.split_flags]}, table)
        leads += face_value(table, params, skip_cells=frozenset(flagged))
        leads += repeated_lines(table) + equal_spreads(table)
        seen = [table]
    return o.status, _dedupe(leads), seen or [a]


def _fd(f) -> dict:
    return {"check": str(f.check), "cells": [[k.row, k.col, str(getattr(k.role, "value", k.role))] for k in f.cells],
            "arithmetic": f.arithmetic, "direction": f.direction, "crosses_line": f.crosses_line}


def _dedupe(leads: list[Lead]) -> list[Lead]:
    out, seen = [], {}
    for lead in leads:
        k = (lead.family, lead.paper_id, lead.table_id, tuple(sorted(lead.cells)), lead.direction)
        if k in seen:
            if seen[k].reading != lead.reading:
                seen[k].reading = "AB"
            continue
        seen[k] = lead
        out.append(lead)
    return out


RISK_BONUS = 3


def scan(pairs_dirs: list[Path], params: Params, verdicts=None, progress=None, risk=None) -> dict:
    """Every lead in the pairs folders. `verdicts(paper_id, lead) -> (verdict, shared)` ranks against the paper's
    text; without it every lead is ranked as 'unknown'."""
    status = Counter()
    fam = Counter()
    leads: list[dict] = []
    by_paper: dict[str, list[Table]] = {}
    unreadable = one_only = 0
    for d in pairs_dirs:
        for i, pid in enumerate(pair_ids(d)):
            a, b = _load(d / f"{pid}.a.json"), _load(d / f"{pid}.b.json")
            src = d.parent.name if d.name == "transcripts" else d.name
            if a is None or b is None:
                unreadable += 1
                x = a or b
                if x is not None:            # one reading only: checked alone
                    one_only += 1
                    try:
                        for lead in one_reading(x, params, "A" if a is not None else "B"):
                            leads.append({**asdict(lead), "source": src})
                    except Exception:
                        status["error"] += 1
                continue
            try:
                st, ls, tabs = table_leads(a, b, params)
            except Exception as e:            # a table the code cannot run is counted, never silently lost
                status["error"] += 1
                leads.append({"family": "error", "paper_id": a.paper_id, "table_id": a.table_id,
                              "text": f"{type(e).__name__}", "score": -1, "source": src})
                continue
            status[st] += 1
            by_paper.setdefault(a.paper_id, []).extend(tabs)
            for lead in ls:
                leads.append({**asdict(lead), "source": src})
            if progress and i % 500 == 0:
                progress(f"{d.name}: {i} pairs")
    for pid, tabs in by_paper.items():
        for lead in last_digits(tabs):
            leads.append({**asdict(lead), "source": "*"})
    for ld in leads:
        if ld["family"] == "error":
            continue
        v, sh = verdicts(ld["paper_id"], ld) if verdicts else ("unknown", False)
        ld["verdict"], ld["shared_data"] = v, sh
        lead = Lead(**{k: ld[k] for k in ("family", "paper_id", "table_id", "cells", "text", "check", "direction",
                                           "crosses_line", "reading", "extra")})
        ld["risk"] = (risk or {}).get(ld["paper_id"], [])
        ld["score"] = score(lead, v, sh) + (RISK_BONUS if ld["risk"] else 0)
        ld["priority"] = v == "key" and ld["crosses_line"] and ld["family"] in PRIORITY_FAMILIES
        fam[ld["family"]] += 1
    leads.sort(key=lambda x: (-x["score"], x["paper_id"], x["table_id"], x["family"]))
    # One misread column can fill the priority list: at most PRIORITY_PER_TABLE priority leads a table, the rest
    # kept as leads with "priority_capped".
    per_table = Counter()
    for x in leads:
        if x.get("priority"):
            k = (x["paper_id"], x["table_id"])
            per_table[k] += 1
            if per_table[k] > PRIORITY_PER_TABLE:
                x["priority"], x["priority_capped"] = False, True
    return {"counts": {"tables_by_status": dict(status), "leads_by_family": dict(fam),
                       "priority": sum(1 for x in leads if x.get("priority")), "unreadable_pairs": unreadable, "one_reading_only": one_only,
                       "verdicts": dict(Counter(x.get("verdict") for x in leads if x["family"] != "error")),
                       "papers": len(by_paper),
                       "risk_papers_held": sorted(p for p in by_paper if p in (risk or {}))},
            "leads": leads}


def corpus_verdicts(corpus_dirs: list[Path]):
    """A ranker that reads each paper's text once from whichever corpus folder holds it."""
    from table_check.reading.context import paper_lines
    from table_check.reading.paper import open_paper, read_frames
    from table_check.verify.conclusions import key_sections, named
    from table_check.verify.shared_data import find_shared_data

    cache: dict = {}

    def get(pid):
        if pid not in cache:
            cache[pid] = None
            for d in corpus_dirs:
                try:
                    data, row = open_paper(d, pid)
                except Exception:
                    continue
                try:
                    lines = paper_lines(read_frames(data)[1], [])
                    sd = find_shared_data(lines, (row or {}).get("doi"))
                    cache[pid] = (key_sections(lines), bool(sd and sd.get("links")))
                    break
                except Exception:
                    continue
        return cache[pid]

    def verdict(pid, ld):
        got = get(pid)
        if got is None:
            return "unknown", False
        sections, shared = got
        cells = [(c[0], c[3]) for c in ld["cells"]]
        if not cells:
            return "not_key", shared
        return named(cells, *sections)["verdict"], shared

    return verdict


def write_report(result: dict, out_dir: Path, top: int = 60) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "leads.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    c = result["counts"]
    lines = ["# Leads (not findings: a list of what to look at first)", "",
             f"Papers: {c['papers']}. Tables by registered status: {c['tables_by_status']}.",
             f"Leads by family: {c['leads_by_family']}. Priority leads: {c['priority']}.", "",
             f"Papers held that are on the risk lists: {len(c.get('risk_papers_held', []))}: "
             f"{', '.join(c.get('risk_papers_held', []))}.", "",
             "| # | Score | Family | Paper | Table | Names the result | Crosses line | Data shared | Risk list | What the numbers do |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for i, ld in enumerate([x for x in result["leads"] if x["family"] != "error"][:top], 1):
        lines.append(f"| {i} | {ld['score']} | {ld['family']}{'/' + ld['reading'] if ld.get('reading') else ''} | "
                     f"{ld['paper_id']} | {ld['table_id']} | {ld['verdict']} | {'yes' if ld['crosses_line'] else ''} | "
                     f"{'yes' if ld['shared_data'] else ''} | {', '.join(ld.get('risk') or [])} | {ld['text'].replace('|', '/')} |")
    (out_dir / "leads.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

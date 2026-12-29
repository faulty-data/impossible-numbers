"""Scoring real tables against their answer keys.

Reads only: a calibration folder (keys), a tables folder (cuts, routes, context) and a transcripts
folder (the two readers' tables). It calls no model, uses no network and writes nothing. Every table
lost before reading is counted by reason, every alarm raised on a real table is listed, and no table
is given a word that says it is fine: a table the checks raised nothing on is reported as checked, no alarm raised.
A flag raised under one reading's notes only is no flag of the table, but it is listed with that reading, and a
table whose status is clean is then reported as checked, a flag under one reading's notes only.
"""
from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from ..gate import norm_label
from ..llm.ledger import CallLedger
from ..model import TableNotes, table_from_dict
from ..params import Params  # noqa: F401  (the type of the argument)
from ..parse import parse_printed, same_printed
from ..runner import run_table
from .keys import key_from_dict, key_tokens

KEY_FOUND_SHARE = 0.95
_SHARE = Fraction(str(KEY_FOUND_SHARE))
_DASHES = str.maketrans({"−": "-", "‒": "-", "–": "-", "—": "-"})
_MARKS = "*†‡§+ªºⁱⁿ"
_MARK_TABLE = {ord(c): None for c in _MARKS}
_MARK_TABLE.update({c: None for c in range(0x1D43, 0x1D5C)})
_MARK_TABLE.update({c: None for c in range(0x1D9C, 0x1DC0)})
_SPACE = re.compile(r"\s+")
_DIGIT = re.compile(r"[0-9]")
_NOTE_FIELDS = tuple(f.name for f in dataclasses.fields(TableNotes) if f.name != "quote")
_DIGITS = "0123456789"

# The sub-heads of the readers' prompt (reading/prompts.py, the paragraph that begins `col.`), in its order.
_SUBHEADS = ("b", "B", "Estimate", "Coef.", "SE", "S.E.", "t", "z", "p", "P value", "p-value", "Sig.", "95% CI",
             "CI low", "CI high",
             "Lower", "Upper", "Mean", "M", "SD", "Min", "Max", "Range", "N", "n", "%", "Percent", "Count")
_SUB_SET = frozenset(norm_label(x) for x in _SUBHEADS)
_CUT = re.compile(r"[()\[\]/,\u00b1]")

# Neutral words for the runner's statuses, and for a clean table with a flag raised under one reading's
# notes only (counted apart under its own code); the dict keeps the codes.
CLEAN_ONE_READING = "clean_one_reading_flag"
STATUS_WORDS = {
    "clean": "checked, no alarm raised",
    CLEAN_ONE_READING: "checked, a flag under one reading's notes only",
    "flags": "alarms raised",
    "exception": "many alarms, held for review",
    "disagreed": "the two readings did not agree",
    "incoherent": "did not hang together",
    "skipped_unexplained": "skipped, a convention is not explained",
    "untestable": "nothing to test",
}
OUTCOME_WORDS = {
    "scored": "scored", "key_differs": "key differs from the PDF text", "no_text_layer": "no text layer",
    "not_located": "not located", "not_routed": "not routed", "not_read": "not read",
    "key_unreadable": "key cannot be read",
}


def _zero_cells():
    return {"a": [0, 0], "b": [0, 0]}


def _zero_sources():
    return {"total": 0, "in_table": 0, "in_paper": 0, "not_found": 0}


@dataclass
class Stats:
    """What the readers did on one group of tables; the report's own fields are the scored group's."""
    cells: dict = field(default_factory=_zero_cells)
    both_right: int = 0
    extras: dict = field(default_factory=lambda: {"a": 0, "b": 0})
    agreed_not_in_key: int = 0
    notes: dict = field(default_factory=lambda: {"right": 0, "wrong": 0, "missed": 0})
    notes_tables: int = 0
    sources: dict = field(default_factory=_zero_sources)
    gate: dict = field(default_factory=dict)
    notes_split: int = 0            # tables whose two readings stated the notes differently (checked under both)
    split_flag_tables: int = 0      # tables with a flag raised under one reading's notes only


@dataclass
class RealReport:
    keys: int = 0
    key_unreadable: int = 0
    unreadable_tokens: int = 0
    not_located: int = 0
    not_located_by: dict = field(default_factory=lambda: {"not_found": 0, "not_cut": 0, "regions_unreadable": 0,
                                                          "paper_not_read": 0})
    not_routed: int = 0
    not_routed_by: dict = field(default_factory=lambda: {"other": 0, "unreadable": 0, "no_route": 0})
    routed_out_with_numbers: int = 0
    not_read: int = 0
    key_differs: int = 0
    no_text_layer: int = 0
    scored: int = 0
    cells: dict = field(default_factory=_zero_cells)
    both_right: int = 0
    extras: dict = field(default_factory=lambda: {"a": 0, "b": 0})
    agreed_not_in_key: int = 0
    notes: dict = field(default_factory=lambda: {"right": 0, "wrong": 0, "missed": 0})
    notes_tables: int = 0
    notes_keys: int = 0
    notes_unreadable: int = 0
    sources: dict = field(default_factory=_zero_sources)
    gate: dict = field(default_factory=dict)
    notes_split: int = 0
    split_flag_tables: int = 0
    other: dict = field(default_factory=lambda: {"no_text_layer": Stats(), "key_differs": Stats()})
    alarms: list = field(default_factory=list)
    spent_nano: int = 0
    ledgers_found: int = 0
    tables: list = field(default_factory=list)


def _squash(text: str) -> str:
    """Dashes as a hyphen, then all white space and the marker characters removed."""
    return _SPACE.sub("", text.translate(_DASHES)).translate(_MARK_TABLE)


def _prepare(text: str) -> str:
    """For the key check: dashes as a hyphen, marker characters removed, each run of white space one space."""
    return _SPACE.sub(" ", text.translate(_DASHES).translate(_MARK_TABLE))


@lru_cache(maxsize=None)
def _needle_pattern(needle: str):
    parts = []
    for i, ch in enumerate(needle):
        if i and not (ch in _DIGITS and needle[i - 1] in _DIGITS):
            parts.append(" ?")
        parts.append(re.escape(ch))
    left = r"(?<![0-9.\-])" if needle[0] in _DIGITS + ".-" else ""
    right = r"(?![0-9.])" if needle[-1] in _DIGITS + "." else ""
    return re.compile(left + "".join(parts) + right)


def _found_in(token_printed: str, prepared_text: str) -> bool:
    """The token occurs in the text (from `_prepare`): its characters in order, one space allowed between two
    of them unless both are digits. Each side is checked only when that end of the needle is a digit, a decimal
    point or (on the left) a hyphen: then the neighbour must not be a digit or decimal point (on the left also
    not a hyphen). So "0.15(0.20)" holds (0.20)."""
    needle = _squash(token_printed)
    if not needle:
        return False
    return _needle_pattern(needle).search(prepared_text) is not None


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _papers_not_read(tables_dir: Path) -> frozenset:
    """The papers the cut could not read, as cut-tables recorded them (none recorded: none known)."""
    try:
        ids = _read_json(tables_dir / "cut.json")["papers_not_read"]
        return frozenset(i for i in ids if isinstance(i, str))
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()


def _regions(tables_dir: Path, paper_id: str, cache: dict) -> dict | None:
    if paper_id not in cache:
        path = tables_dir / "regions" / f"{paper_id}.json"
        try:
            cache[paper_id] = ({t["pair_id"]: t for t in _read_json(path)["tables"]}
                               if path.is_file() else {})
        except (ValueError, KeyError, TypeError):
            cache[paper_id] = None      # damaged: not the same as no table found
    return cache[paper_id]


def _printed_ok(text: str):
    try:
        return parse_printed(text)
    except Exception:
        return None


def _is_subhead(text: str) -> bool:
    """A head that only names the kind of value: in the list, or made only of pieces that are."""
    if norm_label(text) in _SUB_SET:
        return True
    pieces = [norm_label(p) for p in _CUT.split(text) if p.strip()]
    return bool(pieces) and all(p in _SUB_SET or (p.endswith(".") and p[:-1] in _SUB_SET) for p in pieces)


def _mixed_heads(head) -> frozenset:
    """Normalized texts of the heads in head rows (first column left out) that have a sub-head among them."""
    out: set[str] = set()
    for row in head:
        cells = [c for c in row[1:] if c.strip()]
        if any(_is_subhead(c) for c in cells):
            out.update(norm_label(c) for c in cells)
    return frozenset(out)


@lru_cache(maxsize=None)
def _wanted_columns(column: tuple, mixed: frozenset) -> frozenset:
    wanted = {norm_label(x) for x in column} | {norm_label(" ".join(column))}
    wanted.add(norm_label(" / ".join(x for x in column if not _is_subhead(x))))
    wanted.add(norm_label(" / ".join(x for x in column if not _is_subhead(x) and norm_label(x) not in mixed)))
    return frozenset(wanted)


def _matches(cell, token, token_printed, mixed=frozenset()) -> bool:
    rows = {norm_label(token.row)}
    if token.section:
        rows.add(norm_label(f"{token.section}: {token.row}"))
    if norm_label(cell.row_label) not in rows:
        return False
    if token.column and norm_label(cell.col_label) not in _wanted_columns(tuple(token.column), mixed):
        return False
    if token_printed is None:
        return False
    cell_printed = _printed_ok(cell.raw)
    if cell_printed is None:
        return False
    try:
        return same_printed(cell_printed, token_printed)
    except Exception:
        return False


def _score_reader(table, tokens, printed, mixed=frozenset()):
    """(set of token indexes a one-to-one matching of cells to tokens reaches, cells holding a digit that match
    no token at all). One cell counts for at most one key number; the count does not depend on cell order."""
    edges = [[i for i, tok in enumerate(tokens) if _matches(cell, tok, printed[i], mixed)] for cell in table.cells]
    owner: dict[int, int] = {}              # token index -> cell index

    def augment(c, seen):
        for i in edges[c]:
            if i in seen:
                continue
            seen.add(i)
            if i not in owner or augment(owner[i], seen):
                owner[i] = c
                return True
        return False

    for c in range(len(edges)):
        augment(c, set())
    unmatched = [cell for cell, e in zip(table.cells, edges) if not e and _DIGIT.search(cell.raw)]
    return set(owner), unmatched


def _cell_id(cell):
    return (norm_label(cell.row_label), norm_label(cell.col_label), cell.role, cell.raw.strip())


def _notes_of(d: dict):
    return table_from_dict({"paper_id": "P", "table_id": "T1", "kind": "regression", "cells": [],
                            "notes": d, "sum_groups": []}).notes


def _note_value(notes, name):
    v = getattr(notes, name)
    if name == "binary_rows":
        return frozenset(norm_label(k) for k in v)
    if name == "integer_rows":
        return {norm_label(k): n for k, n in v.items()}
    return v


def _score_notes(stats, key_notes, reader_notes, default) -> None:
    for name in _NOTE_FIELDS:
        want, got, base = (_note_value(x, name) for x in (key_notes, reader_notes, default))
        if got == want:
            if want != base:
                stats.notes["right"] += 1
        elif got == base:
            stats.notes["missed"] += 1
        else:
            stats.notes["wrong"] += 1


def _score_sources(stats, path: Path, slices: str, context: str) -> None:
    if not path.is_file():
        return
    for entry in _read_json(path):
        words = _squash(str(entry["words"]))
        stats.sources["total"] += 1
        if words and words in slices:
            stats.sources["in_table"] += 1
        elif words and words in context:
            stats.sources["in_paper"] += 1
        else:
            stats.sources["not_found"] += 1


def _split_of(outcome) -> tuple[bool, list]:
    """Whether the two readings stated the notes differently, so the table was checked under each reading's
    notes, and the flags raised under one reading's notes only, as (reading, flag). An outcome that carries
    neither counts as neither."""
    gate = getattr(outcome, "gate", None)
    return getattr(gate, "notes_b", None) is not None, list(getattr(outcome, "split_flags", ()))


def _check_names(outcome) -> list[str]:
    def name(f):
        return str(getattr(f.check, "value", f.check))
    names = [name(f) for f in outcome.flags]
    names += [f"{name(f)} (held)" for f in outcome.held_flags]
    names += [f"{name(f)} (set aside)" for f in outcome.set_aside_flags]
    names += [f"{name(f)} (under reading {r}'s notes only)" for r, f in _split_of(outcome)[1]]
    if outcome.status == "incoherent":
        names += [f"incoherent: {p}" for p in outcome.problems]
    return sorted(names)


def score_real(cal_dir, tables_dir, transcripts_dir, params, skip_papers=frozenset()) -> RealReport:
    cal_dir, tables_dir, transcripts_dir = Path(cal_dir), Path(tables_dir), Path(transcripts_dir)
    report = RealReport()
    regions: dict = {}
    unread_papers = _papers_not_read(tables_dir)
    default_notes = _notes_of({})
    key_files = sorted((p for p in (cal_dir / "keys").glob("*.json") if not p.name.endswith(".notes.json")),
                       key=lambda p: p.name)
    key_files = [p for p in key_files if p.stem.split(".T", 1)[0] not in skip_papers]
    for key_path in key_files:
        pair = key_path.stem
        paper_id = pair.split(".T", 1)[0]
        entry = {"pair_id": pair, "outcome": "", "numbers": 0}
        report.tables.append(entry)
        report.keys += 1
        notes_path = cal_dir / "keys" / f"{pair}.notes.json"
        if notes_path.is_file():
            report.notes_keys += 1
        try:
            key_table = key_from_dict(_read_json(key_path))
            tokens = key_tokens(key_table)
            mixed = _mixed_heads(key_table.head)
        except Exception:
            entry["outcome"] = "key_unreadable"
            report.key_unreadable += 1
            continue
        entry["numbers"] = len(tokens)
        printed = [_printed_ok(t.printed) for t in tokens]
        report.unreadable_tokens += sum(1 for p in printed if p is None)
        paper_regions = _regions(tables_dir, paper_id, regions)
        region = None if paper_regions is None else paper_regions.get(pair)
        if region is None or region.get("cut") != "ok":
            why = ("regions_unreadable" if paper_regions is None
                   else "paper_not_read" if region is None and paper_id in unread_papers
                   else "not_found" if region is None else "not_cut")
            entry["outcome"], entry["why"] = "not_located", why
            report.not_located += 1
            report.not_located_by[why] += 1
            continue
        route_path = tables_dir / "routes" / f"{pair}.json"
        route = _read_json(route_path) if route_path.is_file() else None
        if route is None or route.get("forwarded") is not True:
            why = "no_route" if route is None else ("other" if route.get("kind") == "other" else "unreadable")
            entry["outcome"], entry["why"] = "not_routed", why
            report.not_routed += 1
            report.not_routed_by[why] += 1
            if len(tokens) >= 3:
                report.routed_out_with_numbers += 1
            continue
        path_a, path_b = transcripts_dir / f"{pair}.a.json", transcripts_dir / f"{pair}.b.json"
        if not (path_a.is_file() and path_b.is_file()):
            entry["outcome"] = "not_read"
            report.not_read += 1
            continue
        slice_texts = [(tables_dir / "crops" / f"{pair}.p{k}.txt").read_text(encoding="utf-8")
                       for k in range(1, len(region["parts"]) + 1)]
        slice_text = " ".join(slice_texts)
        slices = _squash(slice_text)
        spaced = _prepare(slice_text)
        if route.get("no_text_layer") is True:
            outcome_name, stats = "no_text_layer", report.other["no_text_layer"]
            report.no_text_layer += 1
        else:
            missing = sum(1 for t in tokens if not _found_in(t.printed, spaced))
            if not tokens or Fraction(len(tokens) - missing, len(tokens)) < _SHARE:
                outcome_name, stats = "key_differs", report.other["key_differs"]
                entry["missing"] = missing
                report.key_differs += 1
            else:
                outcome_name, stats = "scored", report
                report.scored += 1
        entry["outcome"] = outcome_name
        table_a, table_b = (table_from_dict(_read_json(p)) for p in (path_a, path_b))

        if outcome_name != "key_differs":
            hit_a, extra_a = _score_reader(table_a, tokens, printed, mixed)
            hit_b, extra_b = _score_reader(table_b, tokens, printed, mixed)
            entry["a"], entry["b"] = [len(hit_a), len(tokens)], [len(hit_b), len(tokens)]
            for x, hit, extra in (("a", hit_a, extra_a), ("b", hit_b, extra_b)):
                stats.cells[x][0] += len(hit)
                stats.cells[x][1] += len(tokens)
                stats.extras[x] += len(extra)
            stats.both_right += len(hit_a & hit_b)
            ids_b = {_cell_id(c) for c in table_b.cells}
            stats.agreed_not_in_key += sum(1 for c in extra_a if _cell_id(c) in ids_b)

        if notes_path.is_file():
            try:
                key_notes = _notes_of(_read_json(notes_path)["notes"])
            except Exception:
                report.notes_unreadable += 1
            else:
                stats.notes_tables += 1
                _score_notes(stats, key_notes, table_a.notes, default_notes)
                _score_notes(stats, key_notes, table_b.notes, default_notes)

        context_path = tables_dir / "context" / f"{paper_id}.txt"
        context = _squash(context_path.read_text(encoding="utf-8")) if context_path.is_file() else ""
        for x in "ab":
            _score_sources(stats, transcripts_dir / f"{pair}.{x}.sources.json", slices, context)

        outcome = run_table(table_a, table_b, params)
        entry["status"] = outcome.status
        split, alone = _split_of(outcome)
        stats.notes_split += split
        stats.split_flag_tables += bool(alone)
        code = CLEAN_ONE_READING if outcome.status == "clean" and alone else outcome.status
        stats.gate[code] = stats.gate.get(code, 0) + 1
        names = _check_names(outcome)
        if names:
            report.alarms.append((pair, names))

    seen: set = set()
    for folder in (tables_dir, transcripts_dir):
        path = folder / "calls.sqlite"
        resolved = path.resolve()
        if resolved in seen:
            continue
        rows = CallLedger.read_rows(path)
        if rows is None:
            continue
        seen.add(resolved)
        report.ledgers_found += 1
        report.spent_nano += sum(int(r["cost_nano"]) for r in rows)
    return report


def real_report_dict(r: RealReport) -> dict:
    out = dataclasses.asdict(r)
    out["alarms"] = [[pair, list(names)] for pair, names in r.alarms]
    return out


def _dollars(nano: int) -> str:
    cents, rest = divmod(nano, 10_000_000)
    cents += 1 if rest * 2 >= 10_000_000 else 0
    return f"${cents // 100}.{cents % 100:02d}"


def _gate_text(gate: dict) -> str:
    if not gate:
        return "no tables"
    return ", ".join(f"{STATUS_WORDS.get(k, k)} {v}" for k, v in sorted(gate.items()))


def _group_lines(label: str, tables: int, s) -> list[str]:
    a, b = s.cells["a"], s.cells["b"]
    of = f"of the {a[1]} key numbers in the {tables} {label} tables"
    return [
        f"Printed numbers read right, {of}: reader a {a[0]}, reader b {b[0]}, both {s.both_right}",
        f"Cells not in the key ({label} tables): reader a {s.extras['a']}, reader b {s.extras['b']}, "
        f"both agreed {s.agreed_not_in_key}",
        f"Notes ({label} tables) against {s.notes_tables} notes keys: right {s.notes['right']}, "
        f"wrong {s.notes['wrong']}, missed {s.notes['missed']}",
        f"Words stating notes ({label} tables): {s.sources['total']}; found in the table "
        f"{s.sources['in_table']}, in the paper {s.sources['in_paper']}, not found {s.sources['not_found']}",
        f"Checks ({label} tables): {_gate_text(s.gate)}",
        f"Tables whose two readings stated the notes differently ({label} tables, checked under both): "
        f"{s.notes_split}; with a flag under one reading's notes only: {s.split_flag_tables}",
    ]


def real_report_text(r: RealReport) -> str:
    total = sum(x["numbers"] for x in r.tables)
    by = {}
    for x in r.tables:
        by[x["outcome"]] = by.get(x["outcome"], 0) + x["numbers"]
    ntl, kd = r.other["no_text_layer"], r.other["key_differs"]
    lines = [
        f"Answer keys: {r.keys}; keys that cannot be read: {r.key_unreadable}; "
        f"key numbers whose printed form cannot be parsed: {r.unreadable_tokens}",
        f"Key numbers in the {r.keys - r.key_unreadable} keys that could be read: {total}; " + "; ".join(
            f"{OUTCOME_WORDS[k]} {by.get(k, 0)}" for k in OUTCOME_WORDS if k != "key_unreadable"),
        f"Key numbers: numbers unknown for {r.key_unreadable} keys that cannot be read",
        f"Not located {r.not_located} (not found {r.not_located_by['not_found']}, "
        f"not cut {r.not_located_by['not_cut']}, regions file cannot be read "
        f"{r.not_located_by['regions_unreadable']}, paper could not be read "
        f"{r.not_located_by.get('paper_not_read', 0)}); not routed {r.not_routed} "
        f"(router said other {r.not_routed_by['other']}, reply unreadable {r.not_routed_by['unreadable']}, "
        f"no route file {r.not_routed_by['no_route']}); not read {r.not_read}",
        f"Not routed with at least 3 key numbers: {r.routed_out_with_numbers}",
        f"Excluded because the key differs from the PDF text: {r.key_differs}",
        f"Read from a page with no text layer: {r.no_text_layer}",
        f"Scored tables: {r.scored}",
        f"Notes keys: {r.notes_keys} in all; {r.notes_tables} on scored tables; "
        f"{r.notes_unreadable} that cannot be read",
    ]
    lines += _group_lines("scored", r.scored, r)
    lines += _group_lines("no text layer", r.no_text_layer, ntl)
    lines.append(f"Excluded, key differs ({r.key_differs} tables): checks {_gate_text(kd.gate)}; "
                 f"notes {kd.notes['right']} right, {kd.notes['wrong']} wrong, {kd.notes['missed']} missed "
                 f"against {kd.notes_tables} notes keys; words stating notes {kd.sources['total']}: "
                 f"in the table {kd.sources['in_table']}, in the paper {kd.sources['in_paper']}, "
                 f"not found {kd.sources['not_found']}")
    lines.append(f"Cost: {_dollars(r.spent_nano)}" if r.ledgers_found else "Cost: no ledger found")
    if r.alarms:
        outcome = {x["pair_id"]: x["outcome"] for x in r.tables}
        lines.append("Alarms on read tables (flags, held flags, set-aside flags, flags under one reading's notes "
                     "only and incoherent tables), each to be reviewed:")
        lines += [f"  {pair} ({OUTCOME_WORDS.get(outcome.get(pair, ''), '')}): {', '.join(names)}"
                  for pair, names in r.alarms]
    else:
        lines.append("Alarms on read tables: none raised")
    return "\n".join(lines)

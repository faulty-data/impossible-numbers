"""What `python -m data_check check` says about one file: one dictionary, printed as plain lines or as JSON.

Every line states what the file holds. Nothing here says why, and nothing compares one file with another.
"""
from __future__ import annotations

import json
import os
from fractions import Fraction

from .check import check_file
from .grid import (FIXED_LAYOUT, REPORTED, S1_NOTE, S2_FIXED_NOTE, S2_NOTE, count_triples, find_averaged,
                   total_triples, triples_verdict)
from .reader import column_letters, read_file
from .relations import round_sig
from .setaside import file_set_aside

_TOO_MANY = {"copy": "copied columns", "relation": "multiples and shifts", "run": "repeated runs",
             "duplicate_rows": "repeated rows"}
_REASONS = {"format": "not an .xlsx, .csv, .tsv or .dta file", "not_a_workbook": "not an .xlsx workbook",
            "too_large": "larger than the size limit", "unpacks_too_large": "unpacks to more than the size limit",
            "unexpected_xml": "holds XML that is not read",
            "delimiter": "looks semicolon-separated; a .csv is read as comma-separated"}


def _why_unread(path: str, file_read) -> str:
    if not os.path.lexists(path):
        return "no such file"
    if os.path.islink(path) or not os.path.isfile(path):
        return "not a regular file"
    if file_read.skipped == "unreadable":
        if file_read.format == "xlsx":
            try:
                import openpyxl  # noqa: F401
            except ImportError:
                return '.xlsx support is not installed: pip install -e ".[data]"'
        return f"unreadable as .{file_read.format}" if file_read.format else "unreadable"
    return _REASONS.get(file_read.skipped, file_read.skipped.replace("_", " "))


def _one_line(text: str) -> str:
    return "".join(ch if ch.isprintable() else "?" for ch in text)


def _sheet(name: str) -> str:
    return f'sheet "{_one_line(name)}"'


def _cells(column: int, first: int, last: int) -> str:
    """The range of rows `first` to `last`, counted from 0, of one column."""
    return f"{column_letters(column)}{first + 1}:{column_letters(column)}{last + 1}"


def _series(s) -> str:
    return _cells(s.column, s.first_row, s.first_row + len(s.cells) - 1)


def _places(a_sheet: str, a: str, verb: str, b_sheet: str, b: str) -> str:
    """"sheet S: A verb B", naming the second sheet only when it differs."""
    return f"{_sheet(a_sheet)}: {a} {verb} {'' if a_sheet == b_sheet else _sheet(b_sheet) + ' '}{b}"


def _number_in(low, high) -> str:
    """The number with the fewest digits from low to high; every row agrees with it, to the rounding stored."""
    middle = (low + high) / 2  # never 0: a range that holds 0 is not a relation
    sign = "-" if middle < 0 else ""
    for digits in range(1, 16):
        value = round_sig(abs(middle), digits) * (-1 if sign else 1)
        if low <= value <= high:
            break
    return f"{float(value):.15g}"


def _match_text(match) -> str:
    item, rule = match.item, match.rule
    if rule == "copy":
        return (_places(item.a.sheet, _series(item.a), "equals", item.b.sheet, _series(item.b))
                + f", in {item.rows_matching} of {item.rows_compared} rows")
    if rule in ("multiple", "shift"):  # b = k × a, or b = a + c
        change = "times" if rule == "multiple" else "plus"
        return (_places(item.b.sheet, _series(item.b), "equals", item.a.sheet, _series(item.a))
                + f" {change} {_number_in(item.low, item.high)}, in {item.rows_matching} of {item.rows_compared} rows")
    if rule == "run":
        a = _cells(item.a.column, *item.rows_a)
        b = _cells(item.b.column, *item.rows_b)
        return _places(item.a.sheet, a, f"holds the same {item.length} values in a row as", item.b.sheet, b)
    rows = [str(r + 1) for r in item.rows]
    return (f"{_sheet(item.sheet)}: rows {', '.join(rows[:-1])} and {rows[-1]} hold the same values "
            f"in the {item.compared} compared columns")


def _averaged_text(found) -> str:
    unit = "columns" if found.exchanged else "rows"
    return (f"{_sheet(found.sheet)}: {found.column} equals the average of {_and(found.averaged)}, "
            f"in {found.matched} of {found.counted} {unit}")


def _and(parts) -> str:
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def read_report(path: str) -> dict:
    """Everything every rule has to say about one file, or why it could not be read."""
    name = _one_line(str(path))
    try:
        file_read = read_file(path)
        if file_read.skipped is not None:
            return {"file": name, "read": False, "reason": _why_unread(path, file_read)}
        return _report(name, path, file_read)
    except Exception as e:  # one file must not stop the others, and no traceback is printed
        return {"file": name, "read": False, "reason": f"it could not be checked: {type(e).__name__}"}


def _report(name: str, path: str, file_read) -> dict:
    checked = check_file(file_read, str(path))
    averaged = [find_averaged(sheet) for sheet in file_read.sheets]
    by_sheet = [count_triples(sheet) for sheet in file_read.sheets]
    counts = total_triples(by_sheet)
    verdict = triples_verdict(counts)
    params = verdict.params
    made_up = file_set_aside(str(path))  # the test the existing checks use

    def left_out(tallies):
        tallies = list(tallies)
        return {reason: sum(t.skipped[reason] for t in tallies) for reason in tallies[0].skipped} if tallies else {}

    return {
        "file": name,
        "read": True,
        "matches": [{"rule": m.rule, "outcome": m.outcome, "reason": m.reason, "text": _match_text(m)}
                    for m in checked.matches],
        "tested": {"columns": checked.eligible, "rows": sum(d.compared for d in checked.duplicates)},
        "too_many": list(checked.too_many),
        "averaged": {
            "results": [{"sheet": f.sheet, "column": f.column, "averaged": list(f.averaged), "matched": f.matched,
                         "counted": f.counted, "exchanged": f.exchanged, "chance": str(f.chance),
                         "text": _averaged_text(f)} for found in averaged for f in found],
            "note": S1_NOTE,
            "set_aside": made_up,
            "tested": sum(a.tally.tested for a in averaged),
            "tested_exchanged": sum(a.exchanged_tally.tested for a in averaged),
            "left_out": left_out(a.tally for a in averaged),
            "left_out_exchanged": left_out(a.exchanged_tally for a in averaged),
        },
        "evenly_spaced": {
            "outcome": verdict.outcome,
            "set_aside": made_up,
            "note": {REPORTED: S2_NOTE, FIXED_LAYOUT: S2_FIXED_NOTE}.get(verdict.outcome),
            "tested": verdict.totals.tested,  # without the groups of a fixed layout
            "even": verdict.totals.even,
            "middle": list(verdict.totals.middle),
            "fixed_layout_tested": sum(s.tested for s in verdict.fixed),
            "fixed_layout_even": sum(s.even for s in verdict.fixed),
            "all_tested": counts.tested,
            "all_even": counts.even,
            "all_middle": list(counts.middle),
            "sheets": [{"sheet": sheet.name, "tested": c.tested, "even": c.even}
                       for sheet, c in zip(file_read.sheets, by_sheet)],
            "thresholds": {"min_groups": params.min_groups, "min_share": str(Fraction(params.min_share)),
                           "position_share": str(Fraction(params.position_share)),
                           "min_even_in_slot": params.min_even_in_slot},
            "left_out": counts.skipped,
        },
    }


def json_line(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False) + "\n"


def _counted(left_out: dict) -> str:
    return ", ".join(f"{reason.replace('_', ' ')} {n}" for reason, n in left_out.items() if n) or "none"


def _percent(share) -> str:
    return f"{float(Fraction(share) * 100):.1f}%"


def _mark(reason) -> str:
    return f"[set aside: {reason.replace('_', ' ')}] " if reason else ""


def _too_big_line(averaged: dict) -> list:
    """The one line for the groups too wide or too large to compare, or none when there are none."""
    parts = []
    for reason in ("too_wide", "too_large"):
        for key, unit in (("left_out", "columns"), ("left_out_exchanged", "rows with rows and columns exchanged")):
            n = averaged[key].get(reason, 0)
            if n:
                parts.append(f"{reason.replace('_', ' ')} {n} {unit}")
    return [f"  averaged columns, left out: {', '.join(parts)}"] if parts else []


def _spaced_counts(spaced: dict, everything: bool) -> str:
    """The one line of counts for the evenly spaced groups of a file, with the thresholds in use."""
    tested, even = spaced["all_tested"], spaced["all_even"]
    line = f"  tested, evenly spaced groups: {tested} groups of three"
    if tested and (everything or not spaced["set_aside"]):
        first, second, third = spaced["all_middle"]
        line += (f", {even} evenly spaced ({_percent(Fraction(even, tested))}), middle value first {first}, "
                 f"second {second}, third {third}")
        if spaced["fixed_layout_tested"]:
            line += (f"; not counted toward the thresholds: {spaced['fixed_layout_tested']} groups, "
                     f"{spaced['fixed_layout_even']} evenly spaced")
        limits = spaced["thresholds"]
        line += (f"; thresholds: at least {limits['min_groups']} groups, at least {_percent(limits['min_share'])} "
                 f"evenly spaced, the middle value in one place in under {_percent(limits['position_share'])}, and a "
                 f"place in the layout judged on its own from {limits['min_even_in_slot']} evenly spaced")
    if spaced["set_aside"]:
        line += f"; results set aside: {spaced['set_aside'].replace('_', ' ')}"
    return line


def text_lines(report: dict, everything: bool) -> list:
    """The plain lines for a file that was read: its name, the results, then what each check tested."""
    lines = [report["file"]]
    for m in report["matches"]:
        if m["outcome"] == "flagged":
            lines.append(f"  {m['text']}")
        elif everything:
            reason = f": {m['reason'].replace('_', ' ')}" if m["reason"] else ""
            lines.append(f"  [{m['outcome'].replace('_', ' ')}{reason}] {m['text']}")
    averaged, spaced = report["averaged"], report["evenly_spaced"]
    if averaged["results"] and (everything or not averaged["set_aside"]):
        lines += [f"  {_mark(averaged['set_aside'])}{f['text']}" for f in averaged["results"]]
        lines.append(f"  note: {averaged['note']}")
    if spaced["outcome"] == REPORTED and (everything or not spaced["set_aside"]):
        lines += [f"  {_mark(spaced['set_aside'])}{_sheet(s['sheet'])}: {s['even']} evenly spaced groups of three"
                  for s in spaced["sheets"] if s["even"]]
        lines.append(f"  note: {spaced['note']}")

    columns, rows = report["tested"]["columns"], report["tested"]["rows"]
    lines += [f"  tested, copied columns: {columns} columns",
              f"  tested, multiples and shifts: {columns} columns",
              f"  tested, repeated runs: {columns} columns",
              f"  tested, repeated rows: {rows} rows",
              f"  tested, averaged columns: {averaged['tested']} columns, and {averaged['tested_exchanged']} rows "
              "with rows and columns exchanged"
              + (f"; results set aside: {averaged['set_aside'].replace('_', ' ')}" if averaged["set_aside"] else ""),
              _spaced_counts(spaced, everything)]
    lines += [f"  {_TOO_MANY[rule]}: too many matches, none is listed" for rule in report["too_many"]]

    if not everything:  # with --all the full counts below hold these
        lines += _too_big_line(averaged)
    else:
        lines.append(f"  averaged columns, left out: {_counted(averaged['left_out'])}")
        lines.append("  averaged columns with rows and columns exchanged, left out: "
                     + _counted(averaged["left_out_exchanged"]))
        lines.append(f"  evenly spaced groups: {spaced['tested']} groups of three tested, {spaced['even']} evenly "
                     f"spaced ({spaced['outcome']})")
        if spaced["fixed_layout_tested"]:
            lines.append(f"  evenly spaced groups, fixed layout: {spaced['fixed_layout_tested']} groups of three "
                         f"tested, {spaced['fixed_layout_even']} evenly spaced")
        if spaced["outcome"] == FIXED_LAYOUT:
            lines.append(f"  note: {spaced['note']}")
        lines.append(f"  evenly spaced groups, left out: {_counted(spaced['left_out'])}")
    return lines

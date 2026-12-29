"""One file through every rule built so far, with the count of everything not flagged (task D5)."""

from collections import Counter
from dataclasses import dataclass

from data_check.copies import find_copies
from data_check.dupes import RULE as DUPLICATE_RULE
from data_check.dupes import find_duplicates
from data_check.eligible import Params, why_not
from data_check.relations import find_relations
from data_check.runs import _Units, find_runs
from data_check.setaside import derived, file_set_aside, is_control, pair_set_aside, squeezed, tokens

_HEADING_REASONS = ("same_heading", "heading_within", "shared_control")


@dataclass(frozen=True)
class Match:
    rule: str
    item: object
    outcome: str
    reason: str | None


@dataclass(frozen=True)
class FileCheck:
    file_name: str
    format: str | None
    sha256: str
    skipped: str | None
    set_aside: str | None
    sheets: int
    series: int
    series_skipped: tuple
    eligible: int
    pairs: int
    pairs_set_aside: tuple | None
    pairs_derived: int | None
    too_many: tuple
    matches: tuple
    counts: tuple
    duplicates: tuple = ()  # rule 5: one summary for each sheet (task D7b)


def _same_series(a, b) -> bool:
    return a is b or (a.sheet, a.column, a.first_row) == (b.sheet, b.column, b.first_row)


def _label_heading(sheet, column: int, first_row: int):
    """The squeezed text of the cell directly above first_row in a column, or None when it holds no text."""
    if first_row < 1 or first_row - 1 >= len(sheet.grid):
        return None
    row = sheet.grid[first_row - 1]
    if column >= len(row) or row[column].kind != "text":
        return None
    return squeezed(row[column].text) or None


def copy_excused(file_read, copy, params: Params = Params(), units=None):
    """"same_units" when a copy lies in two sheets, a label column of each lists the same units row for row, as for
    a run, and no label column of one disagrees with a label column of the same heading in the other (task D6, rule
    C3); else None. A copy in one sheet is never excused this way. `units` may be shared by every copy of a file."""
    a, b = copy.a, copy.b
    if a.sheet == b.sheet or len(a.cells) != len(b.cells):
        return None
    position = {s.name: i for i, s in enumerate(file_read.sheets)}
    if a.sheet not in position or b.sheet not in position:
        return None
    pa, pb, length = position[a.sheet], position[b.sheet], len(a.cells)
    units = units if units is not None else _Units(file_read.sheets, params)
    if not units.same(pa, a.column, a.first_row, pb, b.column, b.first_row, length):
        return None
    agree = set(units.agreeing(pa, a.first_row, pb, b.first_row, length))
    sheet_a, sheet_b = file_read.sheets[pa], file_read.sheets[pb]
    headings_b = [(cy, _label_heading(sheet_b, cy, b.first_row))
                  for cy, _ in units.labels(pb, b.first_row, length) if cy != b.column]
    for cx, _ in units.labels(pa, a.first_row, length):
        hx = _label_heading(sheet_a, cx, a.first_row) if cx != a.column else None
        if hx is not None and any(hy == hx and (cx, cy) not in agree for cy, hy in headings_b):
            return None  # an id column of the same name lists other units: a shared age or count is not enough
    return "same_units"


def _outcome(rule, item, made_up, excused=None):
    excused = getattr(item, "excused", None) or excused
    if excused is not None:
        return "excused", excused
    if made_up:
        return "set_aside", "made_up_by_name"
    if not _same_series(item.a, item.b):
        reason = pair_set_aside(item.a.heading, item.b.heading)
        if reason is not None:
            return "set_aside", reason
    if rule in ("multiple", "shift") and (derived(item.a.heading) or derived(item.b.heading)):
        return "set_aside", "derived_by_name"
    return ("flagged" if item.flagged else "below_bar"), None


def _heading_counts(eligible):
    info = []
    for s in eligible:
        words = tokens(s.heading or "")
        info.append((squeezed(s.heading or ""), frozenset(words), is_control(words), derived(s.heading or "")))
    counts = Counter()
    left_derived = 0
    for i in range(len(info)):
        sq_i, set_i, ctl_i, der_i = info[i]
        for j in range(i + 1, len(info)):
            sq_j, set_j, ctl_j, der_j = info[j]
            if sq_i == sq_j:
                counts["same_heading"] += 1
            elif set_i <= set_j or set_j <= set_i:
                counts["heading_within"] += 1
            elif ctl_i and ctl_j:
                counts["shared_control"] += 1
            elif der_i or der_j:
                left_derived += 1
    return tuple((r, counts[r]) for r in _HEADING_REASONS if counts[r]), left_derived


def check_file(file_read, file_name, params=Params(), max_heading_pairs=2_000_000) -> FileCheck:
    made_up = file_set_aside(file_name)
    if file_read.skipped is not None:
        return FileCheck(file_name, file_read.format, file_read.sha256, file_read.skipped, made_up,
                         0, 0, (), 0, 0, (), 0, (), (), ())

    every = [s for sheet in file_read.sheets for s in sheet.series]
    reasons = Counter()
    eligible = []
    for s in every:
        reason = why_not(s, params)
        if reason is None:
            eligible.append(s)
        else:
            reasons[reason] += 1
    n = len(eligible)
    pairs = n * (n - 1) // 2

    if made_up is not None:
        pairs_set_aside = (("made_up_by_name", pairs),) if pairs else ()
        pairs_derived = 0
    elif pairs <= max_heading_pairs:
        pairs_set_aside, pairs_derived = _heading_counts(eligible)
    else:
        pairs_set_aside, pairs_derived = None, None

    copies = find_copies(file_read, params)
    relations = find_relations(file_read, params)
    runs = find_runs(file_read, params)
    duplicates = find_duplicates(file_read, file_name, params)
    too_many = tuple(name for name, report in (("copy", copies), ("relation", relations), ("run", runs),
                                               (DUPLICATE_RULE, duplicates)) if report.too_many)

    matches = []
    units = _Units(file_read.sheets, params)  # read once for every copy of the file
    for c in copies.copies:
        matches.append(Match("copy", c, *_outcome("copy", c, made_up, copy_excused(file_read, c, params, units))))
    for r in relations.relations:
        matches.append(Match(r.kind, r, *_outcome(r.kind, r, made_up)))
    for r in runs.runs:
        matches.append(Match("run", r, *_outcome("run", r, made_up)))
    for sheet in duplicates.sheets:  # rule 5 decides its own outcomes, set-asides included
        for g in sheet.groups:
            matches.append(Match(DUPLICATE_RULE, g, g.outcome, g.reason))
    tally = Counter((m.rule, m.outcome, m.reason or "") for m in matches)

    return FileCheck(file_name, file_read.format, file_read.sha256, None, made_up, len(file_read.sheets),
                     len(every), tuple(sorted(reasons.items())), n, pairs, pairs_set_aside, pairs_derived,
                     too_many, tuple(matches), tuple(sorted(tally.items())), duplicates.sheets)

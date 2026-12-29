"""Rule 5 (task D7b): records of one sheet that hold the same values in every compared column.

A record is one row of a sheet inside its record rows. Records are grouped by hashing what they hold, never by trying
every pair, and records of different sheets are never compared. What this module writes says what the file holds,
never why.

Where the build departs from the plan (D7 plan, rule 5), each the paper's way, each found by the calibration's honest
surveys or by reading the words closely:
- 5.1: a record in which one value fills more than half of its non-blank cells is not compared ("one_value_common");
  a row of text only, directly above where a series starts, is a heading, not a record ("heading").
- 5.3: a blank must match a blank but adds no information; a group above the bar with another compared record within
  max(2, m/10) of its m columns is below the bar ("near_records"), and so is one whose search ran out of budget
  ("near_not_settled").
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction

from .eligible import Params, is_axis, numbers
from .setaside import file_set_aside, tokens

ID_WORDS = frozenset("""id ids identifier case caseid caseno casenum respid respondent resp respnum record recno obs
obsno observation serial seq sequence row rowid rownum index idx idno uid pid hhid personid subject subjid participant
key""".split())

WEIGHT_WORDS = frozenset("freq frequency fweight fw fwt ncases count counts".split())

RULE = "duplicate_rows"

_FLOAT_MARGIN = 1e-6  # the rough sum of logarithms decides only when it is this far from the bar
_NEAR_BUDGET = 20_000_000  # cells compared, per sheet, in looking for near records; past it a group is not flagged


@dataclass(frozen=True)
class DuplicateGroup:
    sheet: str
    rows: tuple          # rows of the grid, counted from 0, in order
    compared: int        # the compared columns, m: the records are equal in all of them
    information: float   # I, for printing; the decision is `above_bar`, taken in whole numbers
    surprise: float      # I - log10(N(N-1)/2), for printing
    above_bar: bool
    near: bool | None    # another compared record within the near distance; None when not looked for or not settled
    outcome: str         # "flagged", "below_bar" or "set_aside"
    reason: str | None   # a set-aside reason; "near_records" or "near_not_settled" for a group above the bar


@dataclass(frozen=True)
class DuplicateSheet:
    sheet: str
    first_row: int | None   # the record rows, from the first row of the first series to the last row of the last
    last_row: int | None
    records: int
    columns: tuple          # the compared columns
    identifiers: tuple      # identifier columns: named as one, every value different; not compared
    axes: tuple             # axis columns; not compared
    compared: int           # N
    not_compared: tuple     # (reason, records), sorted by reason
    groups: tuple           # every group, unless there are more than Params.max_dup_groups
    group_count: int
    flagged: int
    duplicated: int         # D: records of flagged groups beyond the first of each
    share: Fraction | None  # D / N
    large: bool
    too_many: bool


@dataclass(frozen=True)
class DuplicateReport:
    sheets: tuple
    too_many: bool


# ------------------------------------------------------------------------------------------------ the bar

def passes_bar(n: int, counts, surprise_min: int) -> bool:
    """Whether sum over columns of log10(n / k) - log10(n(n-1)/2) >= surprise_min (rule 5.3).

    Decided from the sum of logarithms when it lies more than a millionth from the bar, and otherwise in whole
    numbers: 2 n^m >= 10^surprise_min n (n-1) prod k, which is the same inequality with every term multiplied out.
    """
    counts = tuple(counts)
    if n < 2:
        return False
    if any(k < 1 or k > n for k in counts):
        raise ValueError("each count is of records among the n compared")
    rough = sum(math.log10(n) - math.log10(k) for k in counts) - math.log10(n * (n - 1) / 2) - surprise_min
    if rough > _FLOAT_MARGIN:
        return True
    if rough < -_FLOAT_MARGIN:
        return False
    product = 1
    for k in counts:
        product *= k
    return 2 * n ** len(counts) >= 10 ** surprise_min * n * (n - 1) * product


# ------------------------------------------------------------------------------------------------ cells and columns

_BLANK_KEY = ("b",)


def _key(cell):
    """Cells with equal keys are equal as in rule 1: numbers numerically (Decimal equality and hashing are exact, so
    2.50 and 2.5 share a key), text exactly, blank equals blank. Formula and other cells are never compared."""
    kind = cell.kind
    if kind == "number":
        return ("n", cell.value)
    if kind == "text":
        return ("t", cell.text)
    if kind == "blank":
        return _BLANK_KEY
    return (kind,)


def _headings(sheet, lo: int, columns: int) -> list:
    """The heading of each column: the heading of its first series in the record rows, or else the text directly
    above the first record row."""
    out = [None] * columns
    for s in sorted(sheet.series, key=lambda s: s.first_row):
        if s.column < columns and out[s.column] is None and s.heading is not None and s.last_row >= lo:
            out[s.column] = s.heading
    if lo >= 1:
        above = sheet.grid[lo - 1]
        for c in range(columns):
            if out[c] is None and c < len(above) and above[c].kind == "text":
                out[c] = above[c].text
    return out


def _words(heading) -> frozenset:
    return frozenset(tokens(heading or ""))


def _all_different(grid, lo: int, hi: int, column: int) -> bool:
    seen = set()
    for r in range(lo, hi + 1):
        cell = grid[r][column]
        if cell.kind == "blank":
            continue
        key = _key(cell) if cell.kind in ("number", "text") else (cell.kind, cell.text)
        if key in seen:
            return False
        seen.add(key)
    return True


def near_distance(m: int, params: Params) -> int:
    """Records that differ from a group in at most this many of its m compared columns are near it."""
    return max(params.dup_near_min, math.floor(m * params.dup_near_share))


class _Near:
    """Finds whether any compared record, other than a group's own, differs from it in at most d columns.

    Built only when a sheet has a group to look at. The columns are dealt into d + 1 blocks: a record that differs in
    at most d columns agrees with the group in every column of at least one block, so only records that share a block
    with it are counted column by column (pigeonhole; each record is filed d + 1 times)."""

    def __init__(self, keys: dict, m: int, d: int, budget: int = _NEAR_BUDGET):
        self.keys, self.d, self.left = keys, d, budget
        self.blocks = [tuple(range(b, m, d + 1)) for b in range(d + 1)]
        self.index = [defaultdict(list) for _ in self.blocks]
        for r, key in keys.items():
            for b, columns in enumerate(self.blocks):
                self.index[b][tuple(key[c] for c in columns)].append(r)

    def any_near(self, rows):
        """True or False; None when the sheet's budget ran out first (not settled, so not flagged)."""
        key, own, d = self.keys[rows[0]], set(rows), self.d
        seen = set(own)
        for b, columns in enumerate(self.blocks):
            for r in self.index[b].get(tuple(key[c] for c in columns), ()):
                if r in seen:
                    continue
                seen.add(r)
                if self.left <= 0:
                    return None
                other, differ, looked = self.keys[r], 0, 0
                for x, y in zip(key, other):
                    looked += 1
                    if x != y:
                        differ += 1
                        if differ > d:
                            break
                self.left -= looked
                if differ <= d:
                    return True
        return False


# ------------------------------------------------------------------------------------------------ one sheet

def _sheet(sheet, made_up, params: Params) -> DuplicateSheet:
    grid = sheet.grid
    kept = [s for s in sheet.series if s.heading is not None and s.problem is None]
    width = len(grid[0]) if grid else 0
    if not kept or width == 0:
        return DuplicateSheet(sheet.name, None, None, 0, (), (), (), 0, (), (), 0, 0, 0, None, False, False)
    lo = min(s.first_row for s in kept)
    hi = max(s.last_row for s in kept)
    headings = _headings(sheet, lo, width)
    words = [_words(h) for h in headings]

    identifiers, repeated_ids = [], []
    for c in range(width):
        if words[c] & ID_WORDS:
            if _all_different(grid, lo, hi, c):
                identifiers.append(c)
            else:
                repeated_ids.append(c)
    axes = set()
    for s in sheet.series:
        if s.last_row >= lo and s.first_row <= hi and s.column < width:
            values = numbers(s)
            if len(values) >= params.n_min and is_axis(values):
                axes.add(s.column)
    left_out = set(identifiers) | axes
    columns = tuple(c for c in range(width) if c not in left_out)
    weighted = any(w & WEIGHT_WORDS for w in words)

    # a row of text only, directly above where a series starts, is a heading of the rows below it, not a record
    heading_rows = set()
    for s in sheet.series:
        r = s.first_row - 1
        if lo <= r <= hi and grid[r][s.column].kind == "text" and not any(c.kind == "number" for c in grid[r]):
            heading_rows.add(r)

    reasons = Counter()
    keys = {}
    for r in range(lo, hi + 1):
        if r in heading_rows:
            reasons["heading"] += 1
            continue
        row = grid[r]
        cells = [row[c] for c in columns]
        kinds = {cell.kind for cell in cells}
        if "formula" in kinds:
            reasons["formula"] += 1
            continue
        if "other" in kinds:
            reasons["other"] += 1
            continue
        key = tuple(_key(cell) for cell in cells)
        filled = [k for k in key if k != _BLANK_KEY]
        if len(filled) < params.dup_filled_min:
            reasons["few_filled"] += 1
            continue
        held = Counter(filled)
        if len(held) < params.dup_distinct_min:
            reasons["uniform"] += 1
            continue
        if Fraction(max(held.values()), len(filled)) > params.dup_mode_share_max:
            # added in the build (rule 5.1, the paper's way): a respondent who gave one answer to nearly everything,
            # with a few other cells such as screening answers or demographics beside it, is not compared either.
            # The calibration's honest surveys showed such records alike far more often than the bar allows for.
            reasons["one_value_common"] += 1
            continue
        keys[r] = key
    n = len(keys)

    buckets = defaultdict(list)
    for r, key in keys.items():
        buckets[key].append(r)
    found = sorted((rows for rows in buckets.values() if len(rows) >= 2), key=lambda rows: rows[0])

    per_column = [Counter() for _ in columns]
    if found:
        for key in keys.values():
            for i, k in enumerate(key):
                per_column[i][k] += 1

    # changed in review (rule 5.4): an identifier-named column with repeats names one unit twice only when every
    # repeated value of it sits on records that are copies of each other. A column such as school_id or a case/control
    # code repeats across different records: it is a grouping column, compared like any other, and sets nothing aside.
    same_identifier = False
    if found and repeated_ids:
        group_of = {r: i for i, rows in enumerate(found) for r in rows}
        for c in repeated_ids:
            seen = {}
            unit_id = True
            for r in keys:
                k = _key(grid[r][c])
                if k == _BLANK_KEY:
                    continue
                g = group_of.get(r, ("alone", r))
                if seen.setdefault(k, g) != g:
                    unit_id = False
                    break
            if unit_id:
                same_identifier = True
                break

    pairs_log = math.log10(n * (n - 1) / 2) if n >= 2 else 0.0
    groups = []
    flagged = duplicated = 0
    near_index = None
    for rows in found:
        key = keys[rows[0]]
        # changed in the build (rule 5.3, the paper's way): a blank cell must match a blank, but adds no information.
        # The plan counted blank as a value; in the calibration's honest surveys a whole block left blank after one
        # screening answer then added its blanks one by one as if each were a separate answer, and passed the bar.
        ks = [per_column[i][k] for i, k in enumerate(key) if k != _BLANK_KEY]
        information = sum(math.log10(n) - math.log10(k) for k in ks)
        above = passes_bar(n, ks, params.dup_surprise_min)
        if made_up is not None:
            outcome, reason = "set_aside", made_up
        elif weighted:
            outcome, reason = "set_aside", "expanded_by_weight"
        elif same_identifier:
            outcome, reason = "set_aside", "same_identifier"
        elif not above:
            outcome, reason = "below_bar", None
        else:
            outcome, reason = "flagged", None
        near = None
        if outcome == "flagged":
            # added in the build (rule 5.3, the paper's way): the bar takes the columns as independent. When other
            # records of the sheet come within a few columns of the group, the file itself shows that records much
            # alike are common there, and the bar's chance is not the file's: the group is below the bar. The
            # calibration's honest surveys (extreme answers on a scale with items worded both ways) showed this.
            if near_index is None:
                near_index = _Near(keys, len(columns), near_distance(len(columns), params))
            near = near_index.any_near(rows)
            if near is None:
                outcome, reason = "below_bar", "near_not_settled"
            elif near:
                outcome, reason = "below_bar", "near_records"
        if outcome == "flagged":
            flagged += 1
            duplicated += len(rows) - 1
        groups.append(DuplicateGroup(sheet.name, tuple(rows), len(columns), information, information - pairs_log, above,
                                     near, outcome, reason))

    share = Fraction(duplicated, n) if n else None
    large = share is not None and duplicated >= params.dup_large_min and share >= params.dup_large_share
    too_many = len(groups) > params.max_dup_groups
    return DuplicateSheet(sheet.name, lo, hi, hi - lo + 1, columns, tuple(identifiers), tuple(sorted(axes)), n,
                          tuple(sorted(reasons.items())), () if too_many else tuple(groups), len(groups), flagged,
                          duplicated, share, large, too_many)


def find_duplicates(file_read, file_name, params: Params = Params()) -> DuplicateReport:
    """Rule 5 for every sheet of a file read: its groups of records alike in every compared column, and its counts."""
    if file_read.skipped is not None:
        return DuplicateReport((), False)
    made_up = file_set_aside(file_name)
    sheets = tuple(_sheet(sheet, made_up, params) for sheet in file_read.sheets)
    return DuplicateReport(sheets, any(s.too_many for s in sheets))


# ------------------------------------------------------------------------------------------------ the sentence

def _rows_text(rows) -> str:
    shown = [str(r + 1) for r in rows]  # as a spreadsheet numbers its rows
    return f"rows {shown[0]} and {shown[1]}" if len(shown) == 2 else f"rows {', '.join(shown[:-1])} and {shown[-1]}"


def sentence(file_name, sheet: DuplicateSheet, group: DuplicateGroup) -> str:
    """Rule 5.7: what the file holds, from a template; the file is named without its folders."""
    name = re.split(r"[/\\]", str(file_name))[-1]
    m = group.compared
    d, n = sheet.duplicated, sheet.compared
    verb = "repeats" if d == 1 else "repeat"
    return (f"In {name}, sheet {sheet.sheet}, {_rows_text(group.rows)} hold the same values in all {m} compared "
            f"columns ({m} of {m}). {d} of {n} records {verb} another record exactly. This states what the published "
            "file holds. It says nothing about how the match came about.")

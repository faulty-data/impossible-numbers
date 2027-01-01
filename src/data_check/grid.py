"""Two checks on the cells of one sheet, rows and columns together.

`find_averaged` (rule S1): a column that equals the average of 2 or 3 other columns of its group.
`count_triples` and `triples_verdict` (rule S2): groups of three values in which one is the average of the other two.

Both read the grid of a `reader.Sheet`, compare exactly, and only state what is in the file. A cell that holds a
formula is not a number to the reader, so it is not a number here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from fractions import Fraction
from functools import lru_cache
from itertools import combinations
from math import comb, lcm

import numpy as np

from .cells import BLANK, Cell, decimal_places, number_cell
from .reader import Sheet, column_letters

_MIN_BLOCK_ROWS = 3
_MIN_BLOCK_CELLS = 2
_HEADER_REACH = 4
_MAX_DECIMALS = 6

_SUMMARY_WORDS = frozenset(
    "mean average avg sem se sd std median sum total ratio fold normalised normalized percent relative pooled fit "
    "predicted log delta difference change corrected ci upper lower low high min max error bound".split())
_S1_SUMMARY_WORDS = _SUMMARY_WORDS | frozenset("xmin xmax ymin ymax middle midpoint centre center".split())
_WORD = re.compile(r"[^\W\d_]+")  # a run of letters, so "SD_1" and "log2" hold the words "SD" and "log"


# ---------------------------------------------------------------------------------------------------------------
# blocks, headers and groups


@dataclass(frozen=True)
class _Block:
    first_row: int
    last_row: int
    columns: tuple  # the columns with a number in the block
    header_row: int | None
    headers: dict  # column: the cell in the header row
    labels: dict  # column: group label or None
    groups: tuple  # tuples of columns


def _is_number(cell: Cell) -> bool:
    return cell.kind == "number"


def _has_summary_word(text: str | None, words: frozenset = _SUMMARY_WORDS) -> bool:
    return text is not None and any(word.lower() in words for word in _WORD.findall(text))


def _text(cell: Cell) -> str | None:
    return cell.text if cell.kind == "text" else None


def _row_label(row: tuple) -> str | None:
    return next((cell.text for cell in row if cell.kind == "text"), None)


def _blocks(grid: tuple, for_averages: bool = False) -> list:
    """The blocks of a grid. `for_averages` (rule S1): a first row that is an axis is the header row, and a row of
    group names may stand directly above the numbers."""
    out = []
    start = None
    for r in range(len(grid) + 1):
        if r < len(grid) and sum(map(_is_number, grid[r])) >= _MIN_BLOCK_CELLS:
            if start is None:
                start = r
        elif start is not None:
            if r - start >= _MIN_BLOCK_ROWS:
                out.append(_block(grid, start, r - 1, for_averages, out[-1] if out else None))
            start = None
    return out


def _one_sequence(values: list) -> bool:
    """Three or more values in one constant step, not zero, from end to end."""
    exact = [Fraction(v) for v in values]
    return len(exact) >= 3 and exact[0] != exact[1] and len({b - a for a, b in zip(exact, exact[1:])}) == 1


def _all_equal_numbers(row: tuple) -> bool:
    """A row without text whose numbers, two or more, are all the same: not a header row."""
    values = [cell.value for cell in row if _is_number(cell)]
    return len(values) >= 2 and len(set(values)) == 1 and _row_label(row) is None


def _block(grid: tuple, first_row: int, last_row: int, for_averages: bool, above: _Block | None) -> _Block:
    """`above` is the block before this one: its rows are data, so they are never the header row of this one."""
    header_row = None
    inherited = False
    if for_averages and _one_sequence([cell.value for cell in grid[first_row] if _is_number(cell)]):
        header_row = first_row
        first_row += 1
    columns = tuple(c for c in range(len(grid[0]))
                    if any(_is_number(grid[r][c]) for r in range(first_row, last_row + 1)))
    for r in range(first_row - 1, max(first_row - 1 - _HEADER_REACH, -1), -1):
        if header_row is not None:
            break
        if above is not None and r <= above.last_row:
            inherited = above.columns == columns
            break
        if _all_equal_numbers(grid[r]):
            continue
        if 2 * sum(grid[r][c].kind in ("text", "number") for c in columns) >= len(columns):
            header_row = r
    if inherited and above.header_row is not None:
        return replace(above, first_row=first_row, last_row=last_row)
    headers = {c: BLANK if header_row is None else grid[header_row][c] for c in columns}
    if for_averages and header_row is None and first_row > 0:
        named = [c for c in columns if grid[first_row - 1][c].kind == "text"]
        if named and 2 * len(named) < len(columns):
            return _named_block(grid, first_row, last_row, columns, headers, named)
    if inherited:  # no header row above either, but perhaps group names
        return replace(above, first_row=first_row, last_row=last_row)
    label_row = grid[header_row - 1] if header_row else ()
    if not any(cell.kind == "text" for cell in label_row):
        return _Block(first_row, last_row, columns, header_row, headers, dict.fromkeys(columns), (columns,))
    labels = {}
    for c in columns:
        labels[c] = next((label_row[k].text for k in range(c, -1, -1) if label_row[k].kind == "text"), None)
    groups = []
    for c in columns:
        if groups and groups[-1][-1] == c - 1 and labels[c - 1] == labels[c]:
            groups[-1].append(c)
        else:
            groups.append([c])
    return _Block(first_row, last_row, columns, header_row, headers, labels, tuple(map(tuple, groups)))


def _named_block(grid, first_row, last_row, columns, headers, named) -> _Block:
    """A block without a header row whose group names stand directly above its first row."""
    groups = [tuple(c for c in columns if c < named[0])]
    for name, following in zip(named, (*named[1:], len(grid[0]))):
        groups.append(tuple(c for c in columns if name <= c < following))
    labels = {c: grid[first_row - 1][group[0]].text if group[0] in named else None
              for group in groups if group for c in group}
    return _Block(first_row, last_row, columns, None, headers, labels, tuple(filter(None, groups)))


# ---------------------------------------------------------------------------------------------------------------
# Rule S1


S1_NOTE = ("Averages that share their sources are reported. An unlabelled average column with its own sources is not. "
           "Read the legend and the methods.")
_S1_REASONS = ("labelled", "too_few_rows", "numeric_headers", "too_wide", "ordered_series",
               "separate_averages", "too_large", "running_numbers")
_S1_MIN_ROWS = 4
_S1_MIN_VALUES = 4
_S1_SPARE_COLUMNS = 2
_S1_MAX_COLUMNS = 24
_S1_MAX_CHANCE = Fraction(1, 10 ** 6)
_RELATIVE_FROM_DECIMALS = 12
_RELATIVE_TOLERANCE = Fraction(1, 10 ** 9)
_S1_MAX_WORK = 2_000_000_000  # see `_Work`


@dataclass(frozen=True)
class AveragedColumn:
    sheet: str
    column: str  # the range of T, such as "F2:F6"; one row when `exchanged`
    averaged: tuple  # the ranges of S
    matched: int
    counted: int
    exchanged: bool  # found with rows and columns exchanged
    chance: Fraction  # the chance product of the matching rows, times the choices of rows and columns (see `_chance`)


@dataclass
class AveragedTally:
    """Columns (rows, when exchanged) compared, and columns left out by reason.

    A column of a group of fewer than 5 columns (two to average and two more besides) is in neither.
    """
    tested: int = 0
    skipped: dict = field(default_factory=lambda: dict.fromkeys(_S1_REASONS, 0))


class AveragedColumns(list):
    """The AveragedColumn results of one sheet, with what was tested in each direction."""

    def __init__(self):
        super().__init__()
        self.tally = AveragedTally()
        self.exchanged_tally = AveragedTally()


def find_averaged(sheet: Sheet) -> AveragedColumns:
    out = AveragedColumns()
    work = _Work()
    for swapped, tally in ((False, out.tally), (True, out.exchanged_tally)):
        grid = tuple(zip(*sheet.grid)) if swapped else sheet.grid
        for block in _blocks(grid, for_averages=True):
            for group in block.groups:
                _averaged_in_group(sheet.name, grid, block, group, swapped, tally, out, work)
    return out


def _averaged_in_group(name, grid, block, group, swapped, tally, out, work) -> None:
    targets, running = [], []
    numbered = any(_numeric_header(block.headers[c]) for c in group)
    for c in group:
        if any(_has_summary_word(text, _S1_SUMMARY_WORDS) for text in (_text(block.headers[c]), block.labels[c])):
            tally.skipped["labelled"] += 1
        elif block.last_row - block.first_row + 1 < _S1_MIN_ROWS:
            tally.skipped["too_few_rows"] += 1
        elif numbered:
            tally.skipped["numeric_headers"] += 1
        elif len(group) > _S1_MAX_COLUMNS:
            tally.skipped["too_wide"] += 1
        elif len(group) >= 3 + _S1_SPARE_COLUMNS:
            targets.append(c)
    if not targets:
        return
    try:
        work.add(_PREPARE_STEPS * (block.last_row - block.first_row + 1) * len(group))
        if _ordered_series(grid, block, group):
            tally.skipped["ordered_series"] += len(targets)
            return
        usable = tuple(c for c in group if not _running_numbers(grid, block, c))
        running = [c for c in targets if c not in usable]
        targets = [c for c in targets if c in usable]
        rows_of, values, found_for = _all_passing(grid, block, usable, len(group), targets, work)
    except _TooMuchWork:
        tally.skipped["too_large"] += len(targets)
        tally.skipped["running_numbers"] += len(running)
        return
    tally.skipped["running_numbers"] += len(running)
    tally.tested += len(targets)
    marked = {c for c in group if _marked_source(_text(block.headers[c]))}
    passing = {}
    for t, found in found_for.items():
        if any(not marked.isdisjoint(p.chosen) for p in found):
            tally.tested -= 1
            tally.skipped["labelled"] += 1
        elif found:
            passing[t] = found
    linked = _linked(passing, {(t, u) for t in passing for u in passing if t != u and (
        _same(rows_of[t], values[u]) or _same(rows_of[u], values[t]))})
    for t in passing:
        if not linked[t]:
            tally.tested -= 1
            tally.skipped["separate_averages"] += 1
            continue
        best = max(linked[t], key=lambda p: (p.matched, -len(p.chosen)))  # the first of equals is the leftmost
        out.append(AveragedColumn(name, _range(block, t, swapped),
                                  tuple(_range(block, s, swapped) for s in best.chosen),
                                  best.matched, best.counted, swapped, best.chance))


@dataclass(frozen=True)
class _Passing:
    chosen: tuple  # S
    matched: int
    counted: int
    chance: Fraction


def _same(rows, other) -> bool:
    return all(other[r] is None or abs(other[r] * _UNIT - v) <= limit for r, v, limit in rows)


def _linked(passing: dict, same: set) -> dict:
    """For each passing T, its choices that are linked with a choice of another passing T."""
    plain = {(t, p.chosen): {c for c in p.chosen if c not in passing} for t, found in passing.items() for p in found}

    def joined(t1, s1, t2, s2):
        return bool(plain[t1, s1] & plain[t2, s2] or (t1 in s2 and plain[t2, s2]) or (t2 in s1 and plain[t1, s1]))
    return {t: [p for p in found if any(joined(t, p.chosen, other, q.chosen)
                                        for other in passing if other != t and (t, other) not in same
                                        for q in passing[other])]
            for t, found in passing.items()}


def _ordered_series(grid: tuple, block: _Block, group: tuple) -> bool:
    """In at least 80% of the rows the values rise or fall all the way, one cell left aside."""
    ordered = 0
    for r in range(block.first_row, block.last_row + 1):
        row = [grid[r][c].value for c in group if _is_number(grid[r][c])]
        ordered += len(row) >= 2 and (_rises(row) or _rises(row[::-1]))
    return 5 * ordered >= 4 * (block.last_row - block.first_row + 1)


def _running_numbers(grid: tuple, block: _Block, c: int) -> bool:
    """Three or more numbers, and all in one constant step that is not zero."""
    exact = [Fraction(grid[r][c].value) for r in range(block.first_row, block.last_row + 1) if _is_number(grid[r][c])]
    return len(exact) >= 3 and exact[0] != exact[1] and all(
        b - a == exact[1] - exact[0] for a, b in zip(exact[1:], exact[2:]))


def _rises(row: list) -> bool:
    """Every value is larger than the one before it, in the whole row or after one cell is left out."""
    def steady(values):
        return all(a < b for a, b in zip(values, values[1:]))
    fall = next((i for i in range(1, len(row)) if row[i] <= row[i - 1]), None)
    return fall is None or steady(row[:fall] + row[fall + 1:]) or steady(row[:fall - 1] + row[fall:])


def _numeric_header(cell: Cell) -> bool:
    return _is_number(cell) or (cell.kind == "text" and number_cell(cell.text) is not None)


@lru_cache(maxsize=None)
def _choices(place: int, width: int, whole: int) -> tuple:
    """Every S of 2 or 3 other members, by place among `width` usable ones: pairs, then threes, each from the left.

    `whole` is the size of the group with its running numbers, which rule 7 counts.

    Given twice: as tuples, and as one array of places for the pairs and one for the threes.
    """
    others = [c for c in range(width) if c != place]
    sizes = [size for size in (2, 3) if whole >= size + 1 + _S1_SPARE_COLUMNS and len(others) >= size]
    found = [list(combinations(others, size)) for size in sizes]
    return [chosen for some in found for chosen in some], [np.array(some).T for some in found]


_PERCENTAGE = re.compile(r"[0-9]\s*%")


def _marked_source(header: str | None) -> bool:
    """A summary word, or a percentage such as "2.5%"."""
    return _has_summary_word(header, _S1_SUMMARY_WORDS) or (
        header is not None and _PERCENTAGE.search(header) is not None)


class _TooMuchWork(Exception):
    pass


@dataclass
class _Work:
    """Counts the steps spent on one sheet, so that a sheet ends at the same place on every machine.

    The weights below are about the time each kind of work takes, in units of some 5 billionths of a second.
    """
    spent: int = 0

    def add(self, steps: int) -> None:
        self.spent += steps
        if self.spent > _S1_MAX_WORK:
            raise _TooMuchWork


_ARRAY_STEPS = 5  # for each row of a choice looked at in the arrays
_PREPARE_STEPS = 1000  # for each cell of a group
_COMPARE_STEPS = 150  # for each row of a choice compared exactly
_CHANCE_STEPS = 2000  # for each matching row whose chance is worked out
_UNIT = 2 * 10 ** 9  # makes half a unit and one part in 10**9 whole numbers
_ROOM = 2 ** 58  # array values stay below this, so a sum of a few fits in 64 bits
_ROWS_AT_ONCE = 64  # a few rows of every choice at a time stay in the fast memory of the processor


def _all_passing(grid, block, group, whole, targets, work) -> tuple:
    """(rows of each target, whole-number values of each column, passing choices of each target).

    `group` is without its running numbers; `whole` is its size with them.
    """
    if not targets:
        return {}, {}, {}
    columns = {c: [grid[r][c] for r in range(block.first_row, block.last_row + 1)] for c in group}
    scale = max(decimal_places(cell.value) for cells in columns.values() for cell in cells if _is_number(cell))
    values = {c: [int(Fraction(cell.value) * 10 ** scale) if _is_number(cell) else None for cell in cells]
              for c, cells in columns.items()}
    rows_of = {t: _target_rows(columns[t], values[t], scale) for t in targets}
    arrays = _Arrays(group, values)
    choices = {t: _choices(group.index(t), len(group), whole) for t in targets}
    tried = sum(len(chosen) for chosen, _ in choices.values())
    return rows_of, values, {
        t: _passing(rows_of[t], group.index(t), group, choices[t], values, arrays, tried, work) for t in targets}


def _target_rows(cells: list, target: list, scale: int) -> list:
    """(row, value, tolerance) of each number of T, as whole numbers of 10**-scale / _UNIT."""
    rows = []
    for r, cell in enumerate(cells):
        if _is_number(cell):
            decimals = decimal_places(cell.value)
            if decimals >= _RELATIVE_FROM_DECIMALS:
                limit = abs(target[r]) * int(_UNIT * _RELATIVE_TOLERANCE)
            else:
                limit = _UNIT // 2 * 10 ** (scale - decimals)
            rows.append((r, target[r] * _UNIT, limit))
    return rows


class _Arrays:
    """The values of a group as 64-bit whole numbers, each row divided by its own `shrink` and rounded down."""

    def __init__(self, group: tuple, values: dict):
        by_row = list(zip(*(values[c] for c in group)))
        self.shrink = [max((abs(v) for v in row if v is not None), default=0) * _UNIT // _ROOM + 1 for row in by_row]
        self.values = np.array([[0 if v is None else v * _UNIT // shrink for v, shrink in zip(values[c], self.shrink)]
                                for c in group], dtype=np.int64)
        present = np.array([[v is not None for v in values[c]] for c in group])
        self.present = None if present.all() else present


def _passing(rows, place, group, choices, values, arrays, tried, work) -> list:
    """The choices whose average equals T, each with its chance product at most the limit."""
    out = []
    if len({target for _, target, _ in rows}) < _S1_MIN_VALUES:
        return out
    chosen_places, by_size = choices
    for number in _worth_comparing(rows, place, by_size, arrays, work):
        chosen = tuple(group[c] for c in chosen_places[number])
        work.add(_COMPARE_STEPS * len(rows))
        result = _compare(rows, [values[s] for s in chosen], len(chosen))
        if result is None:
            continue
        matching, counted = result
        chance = _chance(matching, counted, tried, work)
        if chance <= _S1_MAX_CHANCE:
            out.append(_Passing(chosen, len(matching), counted, chance))
    return out


def _worth_comparing(rows, place, by_size, arrays, work) -> list:
    """For speed only: the numbers of the choices that the arrays cannot rule out; `_compare` decides on those.

    The arrays are rounded, so a row is taken as a match, or as one that does not count, whenever it could be.
    """
    where = np.array([r for r, _, _ in rows])
    limits = np.array([min(limit // arrays.shrink[r], 2 * _ROOM) for r, _, limit in rows], dtype=np.int64)
    kept = []
    start = 0
    for places in by_size:
        size = len(places)
        alive = np.arange(places.shape[1])
        matched, missed = np.zeros(len(alive), dtype=np.int64), np.zeros(len(alive), dtype=np.int64)
        low = 0
        while low < len(rows) and len(alive):
            part = where[low:low + _ROWS_AT_ONCE]
            work.add(_ARRAY_STEPS * len(alive) * len(part))
            limit = limits[low:low + _ROWS_AT_ONCE]
            block = arrays.values[:, part]
            sources = [block[p[alive]] for p in places]
            high_source, low_source = sources[0], sources[0]
            total = sources[0] - block[place]
            for source in sources[1:]:
                high_source, low_source = np.maximum(high_source, source), np.minimum(low_source, source)
                total += source - block[place]
            spread = high_source - low_source
            near = np.abs(total) <= size * (limit + 2)  # 1 for the rounding of the limit, 1 for the values
            may_count, counts = spread >= limit, spread > limit + 1
            if arrays.present is not None:
                shown = arrays.present[:, part]
                here = np.logical_and.reduce([shown[p[alive]] for p in places])
                may_count &= here
                counts &= here
            matched += np.count_nonzero(near & may_count, axis=1)
            missed += np.count_nonzero(counts & ~near, axis=1)
            keep = 5 * missed <= len(rows)
            if not keep.all():
                alive, matched, missed = alive[keep], matched[keep], missed[keep]
            low += _ROWS_AT_ONCE
        keep = (matched >= _S1_MIN_ROWS) & (matched >= 4 * missed)
        kept.extend((alive[keep] + start).tolist())
        start += places.shape[1]
    return kept


def _compare(rows, sources, size):
    """(the (limit, T and S) of each matching row, rows counted), or None.

    A row counts when T and every source hold a number and the sources are not all equal within the tolerance. None
    unless at least 4 rows and 4 of every 5 counted rows match, T has at least 4 different values in the counted rows,
    and no source is a copy of T.
    """
    matching = []
    missed = 0
    seen = set()
    copies = set(range(size))  # the sources equal to T, within the tolerance, in every row counted so far
    for r, target, limit in rows:
        found = [s[r] for s in sources]
        if None in found:
            continue
        found = [v * _UNIT for v in found]
        if max(found) - min(found) <= limit:
            continue
        seen.add(target)
        if copies:
            copies = {i for i in copies if abs(found[i] - target) <= limit}
        if abs(sum(found) - size * target) <= size * limit:
            matching.append((limit, (target, *found)))
        else:
            missed += 1
            if 5 * missed > len(rows):  # fewer than 4 of every 5, however many of the rows left match
                return None
    counted = len(matching) + missed
    if copies or len(matching) < _S1_MIN_ROWS or 5 * len(matching) < 4 * counted or (
            len(seen) < _S1_MIN_VALUES):
        return None
    return matching, counted


_CHANCE_FLOOR = 10 ** 100
_MAX_DENOMINATOR = 60
_MAX_MULTIPLE = 1000
_MULTIPLE_TOLERANCE = Fraction(1, 10 ** 7)


def _chance(matching: list, counted: int, tried: int, work) -> Fraction:
    """The chance product. Once it is below 1 in 10**100 the rows left, which only make it smaller, are left out."""
    above, below = comb(counted, len(matching)) * tried, 1
    for limit, cells in matching:
        work.add(_CHANCE_STEPS)
        row = max(min(Fraction(1), Fraction(2 * limit, max(cells) - min(cells))), _whole_multiples_chance(cells) or 0)
        above *= row.numerator
        below *= row.denominator
        if above * _CHANCE_FLOOR < below:
            break
    return Fraction(above, below)


def _whole_multiples_chance(cells) -> Fraction | None:
    """The chance of a matching row whose values are all small whole multiples of one unit, else None."""
    smallest = min((abs(v) for v in cells if v), default=None)
    if smallest is None:
        return None
    multiples = []
    for v in cells:
        ratio = Fraction(v, smallest)
        near = ratio.limit_denominator(_MAX_DENOMINATOR)
        if abs(ratio - near) > _MULTIPLE_TOLERANCE * abs(ratio):
            return None
        multiples.append(near)
    unit = lcm(*(m.denominator for m in multiples))
    multiples = [int(m * unit) for m in multiples]
    if max(map(abs, multiples)) > _MAX_MULTIPLE:
        return None
    return Fraction(1, max(1, max(multiples) - min(multiples)))


def _range(block: _Block, c: int, swapped: bool) -> str:
    if swapped:
        return f"{column_letters(block.first_row)}{c + 1}:{column_letters(block.last_row)}{c + 1}"
    return f"{column_letters(c)}{block.first_row + 1}:{column_letters(c)}{block.last_row + 1}"


# ---------------------------------------------------------------------------------------------------------------
# Rule S2


S2_NOTE = ("Values rebuilt from a mean and a spread also produce this. Compare with the plotted points and the legend.")
S2_FIXED_NOTE = "fixed layout: looks like a mean beside two other values"
REPORTED, NOT_REPORTED, FIXED_LAYOUT = "reported", "not reported", "fixed layout"
_S2_REASONS = ("whole_numbers", "one_decimal", "all_equal", "one_sequence", "step_too_small", "labelled",
               "header_row")
_RUN_LENGTHS = (3, 6, 9, 12, 15, 18)
_EVEN_UNITS = Fraction(3, 2)
_STEP_UNITS = 20


@dataclass(frozen=True)
class SlotCounts:
    """The groups of one block that share the same three columns, or, top to bottom, the same three rows."""
    sheet: str
    cells: str  # such as "A3:C12"
    tested: int
    even: int
    middle: tuple


@dataclass(frozen=True)
class TripleCounts:
    """Every group of a sheet or file, before `triples_verdict` leaves out the slots with a fixed layout."""
    tested: int
    even: int
    middle: tuple  # evenly spaced groups with the middle value first, second, third
    skipped: dict
    slots: tuple = ()  # SlotCounts of the slots with a tested group; a group outside any block is in none


@dataclass(frozen=True)
class TripleParams:
    """Shares are exact: give a Fraction or a Decimal, not a float."""
    min_groups: int = 20
    min_share: Fraction = Fraction(40, 100)
    position_share: Fraction = Fraction(90, 100)
    min_even_in_slot: int = 5  # a slot with fewer evenly spaced groups is not judged on its own


@dataclass(frozen=True)
class TripleVerdict:
    outcome: str  # REPORTED, NOT_REPORTED or FIXED_LAYOUT
    totals: TripleCounts  # what was judged: without the slots in `fixed`. The full counts are what was given
    fixed: tuple  # the slots noted as a fixed layout
    params: TripleParams


def count_triples(sheet: Sheet) -> TripleCounts:
    grid = sheet.grid
    blocks = _blocks(grid)
    block_of = {r: block for block in blocks for r in range(block.first_row, block.last_row + 1)}
    header_rows = {block.header_row for block in blocks}
    skipped = dict.fromkeys(_S2_REASONS, 0)
    places = []  # for each tested group where its middle value stands, or None when it is not evenly spaced
    slots: dict = {}  # the same by slot, named by its cells
    for positions, run in _groups_of_three(grid):
        values = [grid[r][c].value for r, c in positions]
        reason = _why_not_tested(grid, block_of, header_rows, positions, values, run)
        if reason is not None:
            skipped[reason] += 1
            continue
        places.append(_middle_of_even(values))
        first, last = positions[0], positions[-1]
        block = block_of.get(first[0])
        if block is None or block_of.get(last[0]) is not block:
            continue
        if run is None:
            cells = _cells(first[0], block.columns[0], last[0], block.columns[-1])
        else:
            cells = _cells(block.first_row, first[1], block.last_row, last[1])
        slots.setdefault((run is None, cells), []).append(places[-1])
    return TripleCounts(*_counted(places), skipped, tuple(
        SlotCounts(sheet.name, cells, *_counted(found)) for (_, cells), found in slots.items()))


def _cells(top: int, left: int, bottom: int, right: int) -> str:
    return f"{column_letters(left)}{top + 1}:{column_letters(right)}{bottom + 1}"


def _counted(places: list) -> tuple:
    """(groups tested, groups evenly spaced, the three position counts)."""
    middle = tuple(places.count(i) for i in range(3))
    return len(places), sum(middle), middle


def _groups_of_three(grid: tuple):
    """(three positions, the values of the horizontal run or None) for every group: side by side, then top to bottom."""
    taken = set()  # the cells of the side-by-side groups
    for r, row in enumerate(grid):
        for start, end in _number_runs(row):
            if end - start not in _RUN_LENGTHS:
                continue
            taken.update((r, c) for c in range(start, end))
            run = [cell.value for cell in row[start:end]]
            for c in range(start, end, 3):
                yield ((r, c), (r, c + 1), (r, c + 2)), run
    for c, column in enumerate(zip(*grid)):
        for start, end in _number_runs(column):
            positions = tuple((r, c) for r in range(start, end))
            if end - start == 3 and taken.isdisjoint(positions):
                yield positions, None


def _number_runs(cells: tuple) -> list:
    runs = []
    start = None
    for i, cell in enumerate((*cells, BLANK)):
        if _is_number(cell):
            if start is None:
                start = i
        elif start is not None:
            runs.append((start, i))
            start = None
    return runs


def _why_not_tested(grid, block_of, header_rows, positions, values, run) -> str | None:
    if all(Fraction(v).denominator == 1 for v in values):
        return "whole_numbers"
    if all(_decimals(v) < 2 for v in values):
        return "one_decimal"
    if len(set(values)) == 1:
        return "all_equal"
    if _one_sequence(values if run is None else run):
        return "one_sequence"
    if Fraction(max(values)) - Fraction(min(values)) < 2 * _STEP_UNITS * _unit(values):
        return "step_too_small"
    labels = [] if run is not None else [_text_above(grid, block_of, positions)]
    for r, c in positions:
        block = block_of.get(r)
        labels.append(_row_label(grid[r]))
        if block is not None:
            labels += [_text(block.headers[c]), block.labels[c]]
    if any(map(_has_summary_word, labels)):
        return "labelled"
    return "header_row" if any(r in header_rows for r, _ in positions) else None


def _text_above(grid, block_of, positions) -> str | None:
    """For a top-to-bottom group with a cell outside any block: the nearest text above it in its column, or None."""
    if all(r in block_of for r, _ in positions):
        return None
    first, c = positions[0]
    return next((grid[r][c].text for r in range(first - 1, max(first - 1 - _HEADER_REACH, -1), -1)
                 if grid[r][c].kind == "text"), None)


def _decimals(value) -> int:
    """Decimals of the shortest exact form: 3.0 has none and 1.10 has one, in every file type."""
    places = decimal_places(value)
    digits = value.as_tuple().digits
    while places and digits[-1] == 0 and len(digits) > 1:
        places, digits = places - 1, digits[:-1]
    return places if any(digits) else 0


def _unit(values: list) -> Fraction:
    """One unit of the last decimal of the coarsest value."""
    return Fraction(1, 10 ** min(_MAX_DECIMALS, *map(_decimals, values)))


def _middle_of_even(values: list) -> int | None:
    """Where the middle value in size stands (0, 1 or 2) when the group is evenly spaced, else None."""
    exact = [Fraction(v) for v in values]
    low, place, high = sorted(range(3), key=exact.__getitem__)
    gap = abs(exact[low] + exact[high] - 2 * exact[place])
    return place if gap <= _EVEN_UNITS * _unit(values) else None


def total_triples(counts) -> TripleCounts:
    """The counts of several sheets of one file added up."""
    counts = list(counts)
    return TripleCounts(sum(c.tested for c in counts), sum(c.even for c in counts),
                        tuple(sum(c.middle[i] for c in counts) for i in range(3)),
                        {reason: sum(c.skipped[reason] for c in counts) for reason in _S2_REASONS},
                        tuple(slot for c in counts for slot in c.slots))


def _fixed(counts, params: TripleParams) -> bool:
    return counts.even > 0 and Fraction(max(counts.middle), counts.even) >= Fraction(params.position_share)


def triples_verdict(file_totals: TripleCounts, params: TripleParams = TripleParams()) -> TripleVerdict:
    """The groups of each slot with a fixed layout leave the totals; what is left is judged as one file."""
    fixed = tuple(s for s in file_totals.slots if s.even >= params.min_even_in_slot and _fixed(s, params))
    totals = replace(file_totals, tested=file_totals.tested - sum(s.tested for s in fixed),
                     even=file_totals.even - sum(s.even for s in fixed),
                     middle=tuple(n - sum(s.middle[i] for s in fixed) for i, n in enumerate(file_totals.middle)),
                     slots=tuple(s for s in file_totals.slots if s not in fixed))
    enough = (totals.tested >= params.min_groups and totals.even > 0
              and Fraction(totals.even, totals.tested) >= Fraction(params.min_share))
    if enough and not _fixed(totals, params):
        outcome = REPORTED
    else:
        outcome = FIXED_LAYOUT if enough or fixed else NOT_REPORTED
    return TripleVerdict(outcome, totals, fixed, params)

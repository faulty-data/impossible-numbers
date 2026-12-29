"""Which series of a file are pairs, which pairs are copies (every compared row equal), and which copies carry
enough information to be flagged."""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from .eligible import Params, most_common_count, numbers, why_not

_FLOAT_MARGIN = 1  # the floating-point score decides only when it is more than this far from the bar


@dataclass(frozen=True)
class Copy:
    a: object
    b: object
    rows_matching: int
    rows_compared: int
    pairs: int
    score: float
    flagged: bool


@dataclass(frozen=True)
class CopyReport:
    eligible: tuple
    not_eligible: tuple
    pairs: int
    copies: tuple
    copies_total: int = 0   # every copy in the file, listed or not
    too_many: bool = False  # more copies than Params.max_copies: none is listed and the file gets no finding


def _value(cell):
    return cell.value if cell.kind == "number" else None


def compare(a, b, same_sheet: bool) -> tuple:
    """(rows matching, rows compared) of two series by rule 6.

    In one sheet the series are aligned by row number; across sheets from their first cell, and then they must have
    the same number of cells. A row is compared when at least one has a value there, and matches when both have a
    value and the two are numerically equal.

    The caller says whether the two are in one sheet; this function cannot know and does not check.
    """
    if same_sheet:
        by_row_a = {a.first_row + i: _value(c) for i, c in enumerate(a.cells)}
        by_row_b = {b.first_row + i: _value(c) for i, c in enumerate(b.cells)}
        rows = by_row_a.keys() | by_row_b.keys()
        pairs = ((by_row_a.get(r), by_row_b.get(r)) for r in rows)
    else:
        if len(a.cells) != len(b.cells):
            raise ValueError("series in different sheets are compared only when they have the same number of cells")
        pairs = ((_value(x), _value(y)) for x, y in zip(a.cells, b.cells))
    matching = compared = 0
    for x, y in pairs:
        if x is None and y is None:
            continue
        compared += 1
        if x is not None and y is not None and x == y:
            matching += 1
    return matching, compared


_MAX_EXACT_BITS = 1_000_000


def _score_float(n: int, q: Fraction, pairs: int) -> float:
    return n * (math.log10(q.denominator) - math.log10(q.numerator)) - math.log10(pairs)


def enough(n: int, q: Fraction, pairs: int, surprise_min: int) -> bool:
    """Whether n × log10(1/q) − log10(pairs) ≥ surprise_min, decided exactly (rule 11)."""
    for name, value in (("n", n), ("pairs", pairs), ("surprise_min", surprise_min)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a whole number, not negative")
    q = Fraction(q)
    if n == 0:
        return False
    if not 0 < q <= 1:
        raise ValueError("q must be a share above 0 and at most 1")
    if pairs < 1:
        raise ValueError("a copy is one of at least one pair")
    if q == 1:
        return False
    rough = _score_float(n, q, pairs)
    if rough - surprise_min > _FLOAT_MARGIN:
        return True
    if surprise_min - rough > _FLOAT_MARGIN:
        return False
    m, big_n = q.numerator, q.denominator
    if n * big_n.bit_length() > _MAX_EXACT_BITS:
        return False  # too large to settle in whole numbers this close to the bar: not flagged
    return big_n ** n >= 10 ** surprise_min * pairs * m ** n


def score(n: int, q: Fraction, pairs: int) -> float:
    """For printing only: the information score cut to two decimals. No decision reads it."""
    return math.floor(_score_float(n, Fraction(q), pairs) * 100) / 100


def _mode_share(series) -> Fraction:
    values = numbers(series)
    return Fraction(most_common_count(values), len(values))


def _same_sheet_key(series) -> tuple:
    return tuple((series.first_row + i, c.value) for i, c in enumerate(series.cells) if c.kind == "number")


def _across_key(series) -> tuple:
    return (len(series.cells),) + tuple((i, c.value) for i, c in enumerate(series.cells) if c.kind == "number")


def find_copies(file_read, params: Params = Params()) -> CopyReport:
    """Every copy among the series of a file that may be compared, with the file's pair count (rules 5 to 17)."""
    ordered = []  # (reading-order key, sheet position, series)
    for position, sheet in enumerate(file_read.sheets):
        for s in sheet.series:
            ordered.append(((position, s.column, s.first_row), position, s))
    ordered.sort(key=lambda item: item[0])

    eligible, not_eligible = [], []
    for key, position, s in ordered:
        reason = why_not(s, params)
        if reason is None:
            eligible.append((key, position, s))
        else:
            not_eligible.append((s, reason))

    # P by counting: every pair inside a sheet, and every pair across sheets of the same number of cells
    per_sheet = defaultdict(int)
    by_length = defaultdict(lambda: defaultdict(int))
    for _, position, s in eligible:
        per_sheet[position] += 1
        by_length[len(s.cells)][position] += 1
    pairs = sum(k * (k - 1) // 2 for k in per_sheet.values())
    for counts in by_length.values():
        total = sum(counts.values())
        pairs += (total * total - sum(c * c for c in counts.values())) // 2

    # copies by grouping series on what they hold, never by trying every pair.
    # Two series with the same key are equal in every compared row; compare() still confirms each one listed.
    same_groups = defaultdict(list)                          # (sheet, rows and values) -> series indexes
    across_groups = defaultdict(lambda: defaultdict(list))   # cells and values -> sheet -> series indexes
    for i, (_, position, s) in enumerate(eligible):
        same_groups[(position, _same_sheet_key(s))].append(i)
        across_groups[_across_key(s)][position].append(i)
    total = sum(len(g) * (len(g) - 1) // 2 for g in same_groups.values())
    for by_sheet in across_groups.values():
        sizes = [len(g) for g in by_sheet.values()]
        total += (sum(sizes) ** 2 - sum(k * k for k in sizes)) // 2
    if total > params.max_copies:
        return CopyReport(tuple(s for _, _, s in eligible), tuple(not_eligible), pairs, (), total, True)

    found = {}  # (index of a, index of b) -> same sheet
    for members in same_groups.values():
        for x in range(len(members)):
            for y in range(x + 1, len(members)):
                found[(members[x], members[y])] = True
    for by_sheet in across_groups.values():
        sheets = sorted(by_sheet)
        for u in range(len(sheets)):
            for v in range(u + 1, len(sheets)):
                for i in by_sheet[sheets[u]]:
                    for j in by_sheet[sheets[v]]:
                        found[(min(i, j), max(i, j))] = False

    shares = {}

    def share(i):
        if i not in shares:
            shares[i] = _mode_share(eligible[i][2])
        return shares[i]

    copies = []
    for (i, j), same in sorted(found.items()):
        a, b = eligible[i][2], eligible[j][2]
        matching, compared = compare(a, b, same_sheet=same)
        if compared == 0 or matching != compared:
            raise AssertionError("two series with one key do not match in every row")
        q = max(share(i), share(j))
        copies.append(Copy(a, b, matching, compared, pairs, score(compared, q, pairs),
                           enough(compared, q, pairs, params.surprise_min)))

    return CopyReport(tuple(s for _, _, s in eligible), tuple(not_eligible), pairs, tuple(copies), len(copies), False)

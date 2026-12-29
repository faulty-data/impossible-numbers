"""Rule 4: a run of consecutive values that appears again, in the same series or another, and is not a copy."""
from __future__ import annotations

import bisect
import operator
from array import array
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction

from . import copies as _copies
from .cells import number_cell, significant_digits
from .eligible import Params, is_axis, is_ordered, numbers, why_not


@dataclass(frozen=True)
class Run:
    a: object
    b: object
    start_a: int
    start_b: int
    length: int
    rows_a: tuple
    rows_b: tuple
    pair_matching: int | None
    pair_compared: int | None
    score: float
    excused: str | None
    flagged: bool


@dataclass(frozen=True)
class RunReport:
    places: int
    too_many: bool
    runs: tuple


def run_why_not(values, params: Params = Params()) -> str | None:
    """None when the values of a run are ordinary enough to compare, else the first reason, in the order of
    `eligible.why_not` (its tests that apply to values; the length is not tested here)."""
    values = tuple(values)
    n = len(values)
    if n == 0:
        raise ValueError("a run has at least one value")
    fine = sum(1 for v in values if significant_digits(v) >= params.fine_digits)
    if Fraction(fine, n) < params.fine_share:
        return "coarse"
    counts = Counter(values)
    if len(counts) < params.distinct_min:
        return "few_values"
    if Fraction(max(counts.values()), n) > params.mode_share_max:
        return "one_value_common"
    if is_axis(values):
        return "axis"
    if is_ordered(values, params.order_break_max):
        return "ordered"
    whole = sum(1 for v in values if v == v.to_integral_value())
    if Fraction(whole, n) > params.whole_share_max:
        return "whole_numbers"
    return None


# ---------------------------------------------------------------------------------------------------------------
# Rule 12: the same units listed again


def _entry(cell):
    """The entry of a cell in a label column: a number as its value (a Decimal), text or a date as ("text", text) or
    ("other", text), and None when the cell cannot be read: a blank, a formula, an other cell with no text, or text
    of spaces only. Text that is a plain number reads as that number ("01001" is 1001); other text is read without
    the spaces around it, with every run of spaces inside as one, and without regard to capitals."""
    kind = cell.kind
    if kind == "number":
        return cell.value
    if kind == "text":
        text = " ".join(cell.text.split())
        if not text:
            return None
        as_number = number_cell(text)
        return as_number.value if as_number is not None else ("text", text.casefold())
    if kind == "other" and cell.text:
        return ("other", cell.text)
    return None


def _is_label(entries, params: Params) -> bool:
    known = [e for e in entries if e is not None]
    if len(set(known)) < params.distinct_min:
        return False
    if any(isinstance(e, tuple) for e in known):
        return True
    return all(e == e.to_integral_value() for e in known) or is_ordered(known, params.order_break_max)


class _Units:
    """The label columns of some sheets over row ranges, each found once (rule 12)."""

    def __init__(self, sheets, params: Params, spend=lambda amount: None):
        self.sheets = sheets
        self.params = params
        self._spend = spend  # told how many cells and entries each new piece of work looks at
        self._columns = {}
        self._labels = {}
        self._index = {}
        self._agreeing = {}

    def _entries(self, position: int) -> list:
        if position not in self._columns:
            sheet = self.sheets[position]
            grid = sheet.grid
            width = max([sheet.columns] + [len(row) for row in grid])
            self._spend(width * len(grid))
            columns = [[None] * len(grid) for _ in range(width)]
            for r, row in enumerate(grid):
                for c, cell in enumerate(row):
                    columns[c][r] = _entry(cell)
            self._columns[position] = columns
        return self._columns[position]

    def labels(self, position: int, first_row: int, length: int) -> list:
        """[(column, entries)] for every label column of the sheet over rows first_row .. first_row + length - 1;
        a row beyond the sheet reads as a blank."""
        key = (position, first_row, length)
        if key not in self._labels:
            out = []
            columns = self._entries(position)
            self._spend(len(columns) * length)
            for c, column in enumerate(columns):
                entries = column[max(first_row, 0):first_row + length]
                if first_row < 0:
                    entries = [None] * min(-first_row, length) + entries
                entries = entries + [None] * (length - len(entries))
                if _is_label(entries, self.params):
                    out.append((c, tuple(entries)))
            self._labels[key] = out
        return self._labels[key]

    def _row_index(self, position: int, first_row: int, length: int):
        key = (position, first_row, length)
        if key not in self._index:
            by_row = [defaultdict(set) for _ in range(length)]
            unknown = [set() for _ in range(length)]
            ys = self.labels(position, first_row, length)
            self._spend((len(ys) + 1) * length)
            for y, (_, entries) in enumerate(ys):
                for k, e in enumerate(entries):
                    (unknown[k] if e is None else by_row[k][e]).add(y)
            self._index[key] = (by_row, unknown)
        return self._index[key]

    def agreeing(self, pos_a: int, row_a: int, pos_b: int, row_b: int, length: int) -> list:
        """[(column of a label column over the first range, column of a label column over the second range)] for
        every two that agree on every row where both can be read, those rows holding at least distinct_min
        different entries."""
        key = (pos_a, row_a, pos_b, row_b, length)
        if key not in self._agreeing:
            out = []
            xs = self.labels(pos_a, row_a, length)
            ys = self.labels(pos_b, row_b, length) if xs else []
            if ys:
                by_row, unknown = self._row_index(pos_b, row_b, length)
                none = frozenset()
                for column_x, x in xs:
                    self._spend(length)
                    candidates = None
                    for k, e in enumerate(x):
                        if e is None:
                            continue
                        here = by_row[k].get(e, none) | unknown[k]
                        candidates = here if candidates is None else candidates & here
                        if not candidates:
                            break
                    for y in sorted(candidates or ()):  # a label column has known entries, so candidates is a set
                        column_y, entries = ys[y]
                        self._spend(length)
                        agreed = {e for e, f in zip(x, entries) if e is not None and f is not None}
                        if len(agreed) >= self.params.distinct_min:
                            out.append((column_x, column_y))
            self._agreeing[key] = out
        return self._agreeing[key]

    def same(self, pos_a: int, column_a: int, row_a: int, pos_b: int, column_b: int, row_b: int, length: int) -> bool:
        if pos_a == pos_b and row_a == row_b:
            return False
        return any(x != column_a and y != column_b for x, y in self.agreeing(pos_a, row_a, pos_b, row_b, length))


def same_units(sheet_a, column_a, first_row_a, sheet_b, column_b, first_row_b, length,
               params: Params = Params()) -> bool:
    """True when a label column over the rows of one place and a label column over the rows of the other agree
    (rule 12). The rows are 0-based rows of `sheet.grid`. Two places on the same rows of one sheet are never
    excused."""
    sheets = [sheet_a] if sheet_a is sheet_b else [sheet_a, sheet_b]
    return _Units(sheets, params).same(0, column_a, first_row_a, len(sheets) - 1, column_b, first_row_b, length)


# ---------------------------------------------------------------------------------------------------------------
# Finding the runs


def _codes(series_list) -> list:
    """Each series as a list of whole numbers: equal values get equal codes, and every cell that is not a number
    gets a negative code of its own, so it matches nothing."""
    codes = {}
    other = -1
    out = []
    for s in series_list:
        row = []
        for c in s.cells:
            if c.kind == "number":
                row.append(codes.setdefault(c.value, len(codes)))
            else:
                row.append(other)
                other -= 1
        out.append(row)
    return out


def _searched(codes: list, m: int, need: int) -> bytearray:
    """1 at every position where `m` consecutive numbers begin that hold at least `need` different values."""
    flags = bytearray(len(codes))
    counts = Counter()
    consecutive = 0
    for p, v in enumerate(codes):
        if v < 0:
            counts.clear()
            consecutive = 0
            continue
        consecutive += 1
        counts[v] += 1
        if consecutive > m:
            old = codes[p - m]
            counts[old] -= 1
            if counts[old] == 0:
                del counts[old]
        if consecutive >= m and len(counts) >= need:
            flags[p - m + 1] = 1
    return flags


def _repeated_windows(codes: list, flags: list, m: int) -> list:
    """Groups of two or more searched windows with the same values: [[(series, position), ...], ...], members in
    reading order."""
    total = sum(sum(f) for f in flags)
    hashes = [array("q") for _ in codes]
    size = 1 << max(10, min(28, (16 * max(total, 1)).bit_length()))
    seen = bytearray(size >> 3)
    twice = bytearray(size >> 3)
    for i, (row, f) in enumerate(zip(codes, flags)):
        for p in range(len(row)):
            if f[p]:
                h = hash(tuple(row[p:p + m]))
                hashes[i].append(h)
                k = h & (size - 1)
                byte, bit = k >> 3, 1 << (k & 7)
                if seen[byte] & bit:
                    twice[byte] |= bit
                else:
                    seen[byte] |= bit
    del seen
    by_hash = defaultdict(list)
    for i, (row, f) in enumerate(zip(codes, flags)):
        h_iter = iter(hashes[i])
        for p in range(len(row)):
            if f[p]:
                h = next(h_iter)
                k = h & (size - 1)
                if twice[k >> 3] & (1 << (k & 7)):
                    by_hash[h].append((i, p))
    groups = []
    for members in by_hash.values():
        if len(members) < 2:
            continue
        exact = defaultdict(list)
        for i, p in members:
            exact[tuple(codes[i][p:p + m])].append((i, p))
        groups.extend(g for g in exact.values() if len(g) > 1)
    return groups


class _TooMany(Exception):
    pass


def find_runs(file_read, params: Params = Params(), max_window_pairs: int = 2_000_000,
              max_found: int = 100_000, max_work: int = 200_000_000) -> RunReport:
    """Every repeated run among the series of a file that may be compared (rules 4 to 20).

    `max_work` bounds the positions and cells looked at after the windows are grouped: walking runs, counting the
    rows of a pair, testing the values of a run and reading label columns."""
    m = params.run_min
    if isinstance(m, bool) or not isinstance(m, int) or m < 1:
        raise ValueError("run_min must be a whole number, at least 1")

    ordered = []  # (sheet position, series) in reading order
    for position, sheet in enumerate(file_read.sheets):
        for s in sheet.series:
            ordered.append(((position, s.column, s.first_row), position, s))
    ordered.sort(key=lambda item: item[0])
    eligible = [(position, s) for _, position, s in ordered if why_not(s, params) is None]

    total = sum(len(numbers(s)) for _, s in eligible)
    places = total * (total - 1) // 2

    codes = _codes([s for _, s in eligible])
    flags = [_searched(row, m, params.distinct_min) for row in codes]
    groups = _repeated_windows(codes, flags, m)

    # Rule 7: a pair whose previous cells match, and whose previous window is searched, is found from there.
    plan = []
    tried = 0
    for members in groups:
        parts = defaultdict(list)
        for n, (i, p) in enumerate(members):
            before = codes[i][p - 1] if p > 0 else -1
            parts[(before, flags[i][p - 1]) if before >= 0 else ("start", n)].append((i, p))
        k = len(members)
        skipped = sum(len(g) * (len(g) - 1) // 2 for key, g in parts.items() if key[0] != "start" and key[1])
        tried += k * (k - 1) // 2 - skipped
        plan.append(list(parts.items()))
    if tried > max_window_pairs:
        return RunReport(places, True, ())

    work = 0

    def spend(amount):
        nonlocal work
        work += amount
        if work > max_work:
            raise _TooMany

    def extend(i, a, j, b):
        """How many positions match, one for one, from position a of series i and position b of series j."""
        x, y = codes[i], codes[j]
        limit = min(len(x) - a, len(y) - b)
        n, step = 0, 64
        while True:  # in growing pieces while they match, then one by one
            if n + step <= limit and x[a + n:a + n + step] == y[b + n:b + n + step]:
                n += step
                step = min(2 * step, 1 << 16)
            elif step > 64:
                step //= 2
            else:
                break
        while n < limit and x[a + n] == y[b + n]:
            n += 1
        spend(n + 1)
        return n

    masks = [int("".join("1" if v >= 0 else "0" for v in reversed(row)) or "0", 2) for row in codes]
    totals = [mask.bit_count() for mask in masks]

    def pair_counts(i, j, same_sheet):
        """(rows matching, rows compared) of two series, as `copies.compare` counts them (rule 10): a row is
        compared when one of the two has a number there, and matches when both have the same number."""
        x, y = codes[i], codes[j]
        offset = eligible[j][1].first_row - eligible[i][1].first_row if same_sheet else 0
        low, high = max(0, offset), min(len(x), len(y) + offset)  # positions of i that have a row of j beside them
        if low >= high:
            return 0, totals[i] + totals[j]
        spend(high - low)
        width = (1 << (high - low)) - 1
        both = ((masks[i] >> low) & (masks[j] >> (low - offset)) & width).bit_count()
        matching = sum(map(operator.eq, x[low:high], y[low - offset:high - offset]))  # codes below 0 match nothing
        return matching, totals[i] + totals[j] - both

    positions = {}

    def where(i, code):
        if i not in positions:
            index = defaultdict(list)
            for p, v in enumerate(codes[i]):
                if v >= 0:
                    index[v].append(p)
            positions[i] = index
        return positions[i][code]

    repeats = {}

    def repeat(i, s, d):
        """How many positions of series i, from s, match the position d further on."""
        if (i, s, d) not in repeats:
            repeats[(i, s, d)] = extend(i, s, i, s + d)
        return repeats[(i, s, d)]

    counted = {}
    found = []  # (sort key, i, j, start_a, start_b, length, pair counts)

    def consider(i, sa, j, sb):
        x, y = codes[i], codes[j]
        back = 0
        while sa - back > 0 and sb - back > 0 and x[sa - back - 1] == y[sb - back - 1]:
            back += 1
            if flags[i][sa - back]:
                return  # an earlier searched window of the same run finds it
        spend(back)
        sa, sb = sa - back, sb - back
        counts = (None, None)
        if i == j:
            # Rule 8: the two places of one series may not overlap, and are not reported when the series repeats
            # over both places, and what lies between them, at a shorter distance p: when the positions from sa
            # match the positions p further on at least d + length - p times.
            d = sb - sa
            at = where(i, x[sa])
            low, high = bisect.bisect_right(at, sa), bisect.bisect_left(at, sb)
            for k in range(low, high):
                p = at[k] - sa
                r = repeat(i, sa, p)
                if r >= 2 * d - p or (d % p == 0 and r >= d - p):
                    return  # true whatever the length (for d a multiple of p, the repeat at d ends p before)
            length = min(repeat(i, sa, d), d)
            if length < m:
                return
            for k in range(low, high):
                p = at[k] - sa
                if repeat(i, sa, p) >= d + length - p:
                    return
        else:
            length = extend(i, sa, j, sb)
            pos_a, a = eligible[i]
            pos_b, b = eligible[j]
            if pos_a == pos_b:
                natural, same_sheet = a.first_row + sa == b.first_row + sb, True
            else:
                natural, same_sheet = len(a.cells) == len(b.cells) and sa == sb, False
            if natural:
                if (i, j) not in counted:
                    counted[(i, j)] = pair_counts(i, j, same_sheet)
                counts = counted[(i, j)]
                if counts[0] == counts[1]:
                    return  # rule 9: a copy is a copy, not a run
        found.append(((i, sa, j, sb), i, j, sa, sb, length, counts))
        if len(found) > max_found:
            raise _TooMany

    try:
        for parts in plan:
            for x, (key_x, members_x) in enumerate(parts):
                if key_x[0] == "start" or not key_x[1]:
                    for u in range(len(members_x)):
                        for v in range(u + 1, len(members_x)):
                            consider(*members_x[u], *members_x[v])
                for _, members_y in parts[x + 1:]:
                    for first in members_x:
                        for second in members_y:
                            consider(*min(first, second), *max(first, second))
    except _TooMany:
        return RunReport(places, True, ())
    found.sort(key=lambda item: item[0])

    shares = {}

    def share(i):
        if i not in shares:
            shares[i] = _copies._mode_share(eligible[i][1])
        return shares[i]

    lags = {}

    def lagged(i, j, delta):
        """Rule 19: moved by `delta` rows, the two series agree in at least half of the values of the shorter."""
        key = (i, j, delta)
        if key not in lags:
            spend(len(codes[i]) + len(codes[j]))
            a, b = eligible[i][1], eligible[j][1]
            by_row_a = {a.first_row + p: v for p, v in enumerate(codes[i]) if v >= 0}
            in_b = [(b.first_row + q - delta, v) for q, v in enumerate(codes[j]) if v >= 0]
            agree = sum(1 for r, v in in_b if by_row_a.get(r) == v)
            lags[key] = 2 * agree >= min(len(by_row_a), len(in_b))
        return lags[key]

    # The values of a run are tested once for each run of the same values as written ("1.5" and "1.50" differ).
    written = {}
    exact = [[written.setdefault(c.value.as_tuple(), len(written)) if c.kind == "number" else -1 for c in s.cells]
             for _, s in eligible]
    tested = {}

    def values_why_not(i, sa, length):
        key = tuple(exact[i][sa:sa + length])
        if key not in tested:
            spend(length)
            tested[key] = run_why_not([c.value for c in eligible[i][1].cells[sa:sa + length]], params)
        return tested[key]

    units = _Units(file_read.sheets, params, spend)
    runs = []
    try:
        for _, i, j, sa, sb, length, (pair_matching, pair_compared) in found:
            pos_a, a = eligible[i]
            pos_b, b = eligible[j]
            row_a, row_b = a.first_row + sa, b.first_row + sb
            excused = values_why_not(i, sa, length)
            delta = row_b - row_a
            if excused is None and i != j and pos_a == pos_b and 1 <= abs(delta) <= params.lag_max \
                    and lagged(i, j, delta):
                excused = "lag"
            if excused is None and units.same(pos_a, a.column, row_a, pos_b, b.column, row_b, length):
                excused = "same_units"
            q = max(share(i), share(j))
            enough = _copies.enough(length, q, places, params.surprise_min)
            runs.append(Run(a, b, sa, sb, length, (row_a, row_a + length - 1), (row_b, row_b + length - 1),
                            pair_matching, pair_compared, _copies.score(length, q, places), excused,
                            excused is None and enough))
    except _TooMany:
        return RunReport(places, True, ())
    if sum(1 for r in runs if r.flagged) > params.max_runs:
        return RunReport(places, True, ())  # rule 20: as for copies, a file with that many lists none
    return RunReport(places, False, tuple(runs))

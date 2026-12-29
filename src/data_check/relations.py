"""Rules 2 and 3: one column is a constant multiple of another, or a constant shift of another.

Every decision is exact (Fraction made from the stored Decimal). Nothing is a finding until calibration says so.
"""
from __future__ import annotations

import bisect
import math
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from .cells import significant_digits
from .eligible import Params, numbers, why_not

_ALLOWANCE_DIGITS = 15

_LENGTHS = ("2.54", "0.3048", "0.9144", "1.609344")  # inch, foot, yard, mile: also squared and cubed
_OTHER = ("0.45359237", "28.349523125", "3.785411784", "4.54609", "4.184", "4.1868", "0.40468564224", "3.6",
          "0.44704", "365.25", "365.2425", "52.1775", "30.4375", "30.436875", "0.133322", "6.894757", "9.80665",
          "101.325", "1.852", "0.514444")
# every entry is tried times each power of ten from -12 to 12, and as its reciprocal
CONVERSIONS = (tuple(Fraction(s) ** p for s in _LENGTHS for p in (1, 2, 3)) + tuple(Fraction(s) for s in _OTHER)
               + (Fraction(36525, 700),))
# short forms as people type them, and long forms as a spreadsheet function computes them
STATISTICAL = tuple(Fraction(s) for s in (
    "1.96", "1.959964", "3.92", "3.919928", "1.645", "1.644854", "3.29", "2.576", "2.575829", "5.152",
    "2.302585", "0.4342945", "0.6931472", "1.442695", "3.141593", "6.283185", "0.01745329", "57.29578", "3.321928",
    "1.959963984540054235524594430520551", "3.919927969080108471049188861041102",
    "1.644853626951472714863848907991632", "3.289707253902945429727697815983264",
    "2.575829303548900760966181315113509", "5.151658607097801521932362630227018",
    "3.290526731491925513628859288748463",
    "2.302585092994045684017991454684364", "0.4342944819032518276511289189166051",
    "0.6931471805599453094172321214581766", "1.442695040888963407359924681001892",
    "3.321928094887362347870319429489390",
    "3.141592653589793238462643383279503", "6.283185307179586476925286766559006",
    "0.01745329251994329576923690768488613", "57.29577951308232087679815481410517"))
SHIFTS = tuple(Fraction(s) for s in ("273.15", "459.67", "32"))
_TENS = tuple(Fraction(10) ** e for e in range(-12, 13))
WHOLE_MAX = 1_000_000  # one fixed count or denominator for every row
SIMPLE_FRACTIONS = tuple(sorted({Fraction(p, q) for p in range(1, 13) for q in range(1, 13)} - {Fraction(1)}))
ROUNDED_DIGITS = range(3, 16)  # a published factor as people type it: three to fifteen significant digits
RECIPROCAL_MAX = 400  # 1/n typed as a decimal (1/12 as 0.0833), for n up to 400


def round_sig(x, digits: int) -> Fraction:
    """x rounded to `digits` significant digits, half away from zero, exactly."""
    if isinstance(digits, bool) or not isinstance(digits, int) or digits < 1:
        raise ValueError("digits must be a whole number, at least 1")
    x = Fraction(x)
    if x <= 0:
        raise ValueError("x must be above zero")
    p = 0
    while Fraction(10) ** (p + 1) <= x:
        p += 1
    while Fraction(10) ** p > x:
        p -= 1
    unit = Fraction(10) ** (p - digits + 1)
    return math.floor(x / unit + Fraction(1, 2)) * unit


def round_sig_even(x, digits: int) -> Fraction:
    """x rounded to `digits` significant digits, half to even, exactly (as Python, R and many programs round). It
    differs from round_sig only at a tie."""
    r = round_sig(x, digits)
    x = Fraction(x)
    p = 0
    while Fraction(10) ** (p + 1) <= x:
        p += 1
    while Fraction(10) ** p > x:
        p -= 1
    unit = Fraction(10) ** (p - digits + 1)
    return r - unit if r - x == unit / 2 and (r / unit) % 2 == 1 else r


def _rounded(sources) -> tuple:
    return tuple(sorted({f(x, d) for c in sources for x in (c, 1 / c) for d in ROUNDED_DIGITS
                         for f in (round_sig, round_sig_even)}))


ROUNDED_CONVERSIONS = _rounded(CONVERSIONS)
ROUNDED_STATISTICAL = _rounded(STATISTICAL)
ROUNDED_SIMPLE = _rounded(SIMPLE_FRACTIONS)
ROUNDED_RECIPROCALS = _rounded(tuple(Fraction(1, n) for n in range(2, RECIPROCAL_MAX + 1)))


def _any_in(sorted_values, lo, hi) -> bool:
    i = bisect.bisect_left(sorted_values, lo)
    return i < len(sorted_values) and sorted_values[i] <= hi


@dataclass(frozen=True)
class Relation:
    kind: str
    a: object
    b: object
    rows_matching: int
    rows_compared: int
    low: Fraction
    high: Fraction
    excused: str | None
    flagged: bool


@dataclass(frozen=True)
class RelationReport:
    pairs: int
    too_many: bool
    relations: tuple


def half_unit(series) -> Fraction:
    """Half a unit in the finest digit stored anywhere in the series."""
    exponents = [c.value.as_tuple().exponent for c in series.cells if c.kind == "number"]
    if not exponents:
        raise ValueError("the series has no number")
    return Fraction(10) ** min(exponents) / 2


def stored_in_binary(series) -> bool:
    """True when any value of the series carries 15 or more significant digits: the mark of a column a program
    computed and stored as binary numbers. Every value of such a column gets the allowance, because a value that
    happens to print short was rounded in storage like its neighbours."""
    return any(significant_digits(c.value) >= _ALLOWANCE_DIGITS for c in series.cells if c.kind == "number")


def allowance(value: Decimal, binary: bool = False) -> Fraction:
    """The room binary storage needs: 2 units in the 15th significant digit of a value with 15 or more digits,
    or of any value of a column stored in binary."""
    if value == 0:
        return Fraction(0)
    if binary or significant_digits(value) >= _ALLOWANCE_DIGITS:
        return 2 * Fraction(10) ** (value.adjusted() - (_ALLOWANCE_DIGITS - 1))
    return Fraction(0)


def _rows(a, b, same_sheet: bool):
    """The (x, y) values of the rows where both series have a number, or None when the series do not line up
    or a row has a number in only one of them."""
    ca, cb = a.cells, b.cells
    if same_sheet:
        if a.first_row != b.first_row or len(ca) != len(cb):
            return None
    elif len(ca) != len(cb):
        raise ValueError("series in different sheets are compared only when they have the same number of cells")
    out = []
    for p, q in zip(ca, cb):
        pn, qn = p.kind == "number", q.kind == "number"
        if pn != qn:
            return None
        if pn:
            out.append((p.value, q.value))
    return out or None


def _multiple(rows, hb: Fraction, binary_b: bool = False):
    low = high = None
    for x, y in rows:
        h = max(hb, allowance(y, binary_b))
        fy = Fraction(y)
        if x == 0:
            if abs(fy) > h:
                return None
            continue
        fx = Fraction(x)
        u, v = (fy - h) / fx, (fy + h) / fx
        if u > v:
            u, v = v, u
        low = u if low is None or u > low else low
        high = v if high is None or v < high else high
        if low > high:
            return None
    if low is None or low <= 1 <= high or low <= 0 <= high:
        return None
    return low, high


def _shift(rows, binary_a: bool = False, binary_b: bool = False):
    low = high = None
    for x, y in rows:
        d = Fraction(y) - Fraction(x)
        s = allowance(x, binary_a) + allowance(y, binary_b)
        u, v = d - s, d + s
        low = u if low is None or u > low else low
        high = v if high is None or v < high else high
        if low > high:
            return None
    if low is None or low <= 0 <= high:
        return None
    return low, high


def multiple_range(a, b, same_sheet: bool):
    """(low, high) of k with b = k × a in every compared row, to the rounding of b; or None."""
    rows = _rows(a, b, same_sheet)
    return None if rows is None else _multiple(rows, half_unit(b), stored_in_binary(b))


def shift_range(a, b, same_sheet: bool):
    """(low, high) of c with b − a = c in every compared row; or None."""
    rows = _rows(a, b, same_sheet)
    return None if rows is None else _shift(rows, stored_in_binary(a), stored_in_binary(b))


def _whole_in(low: Fraction, high: Fraction, first: int, last: int) -> bool:
    return max(first, math.ceil(low)) <= min(last, math.floor(high))


def _size(low: Fraction, high: Fraction):
    return (-high, -low) if high < 0 else (low, high)


_CACHE: dict = {}  # per call of find_relations: what is worked out once for each series


def _stats(series):
    """The nonzero values of a series, their sum and their mean, as absolute exact numbers."""
    key = ("stats", id(series))
    if key in _CACHE:
        return _CACHE[key]
    out = _CACHE[key] = _stats_now(series)
    return out


def _stats_now(series):
    values = [Fraction(v) for v in numbers(series)]
    out = set(abs(v) for v in values if v != 0)
    total = sum(values, Fraction(0))
    if total != 0:
        out.add(abs(total))
    if values and total != 0:
        out.add(abs(total / len(values)))
    return out


def excuse_multiple(a, b, low: Fraction, high: Fraction):
    """The first reason, if any, why a constant multiple is ordinary."""
    lo, hi = _size(Fraction(low), Fraction(high))
    if lo <= 1 <= hi:
        return "sign"
    if _whole_in(lo, hi, 2, WHOLE_MAX) or _whole_in(1 / hi, 1 / lo, 2, WHOLE_MAX):
        return "whole_number"
    if _any_in(ROUNDED_RECIPROCALS, lo, hi) or _any_in(ROUNDED_RECIPROCALS, 1 / hi, 1 / lo):
        return "whole_number"
    if any(lo <= f <= hi for f in SIMPLE_FRACTIONS):
        return "simple_fraction"
    if _any_in(ROUNDED_SIMPLE, lo, hi) or _any_in(ROUNDED_SIMPLE, 1 / hi, 1 / lo):
        return "simple_fraction"
    e = -12
    while e <= 12:
        p = Fraction(10) ** e
        if e != 0 and lo <= p <= hi:
            return "power_of_ten"
        e += 1
    for c in CONVERSIONS:
        for ten in _TENS:  # lo/ten <= c <= hi/ten is the same test as lo <= c*ten <= hi
            if lo <= c * ten <= hi or lo <= ten / c <= hi:
                return "conversion"
    if any(_any_in(ROUNDED_CONVERSIONS, lo / ten, hi / ten) or _any_in(ROUNDED_CONVERSIONS, 1 / (hi * ten), 1 / (lo * ten))
           for ten in _TENS):
        return "conversion"
    if any(lo <= c <= hi or lo <= 1 / c <= hi for c in STATISTICAL):
        return "statistical"
    if _any_in(ROUNDED_STATISTICAL, lo, hi) or _any_in(ROUNDED_STATISTICAL, 1 / hi, 1 / lo):
        return "statistical"
    if _whole_in(lo * lo, hi * hi, 2, 100_000) or _whole_in(1 / (hi * hi), 1 / (lo * lo), 2, 100_000):
        return "root"
    scales = (Fraction(1), Fraction(100), Fraction(1, 100))
    sa, sb = _stats(a), _stats(b)
    for scale in scales:
        if any(lo <= scale / s <= hi for s in sa) or any(lo <= scale * s <= hi for s in sb):
            return "normalisation"
    return None


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _centres(series):
    key = ("centres", id(series))
    if key in _CACHE:
        return _CACHE[key]
    out = _CACHE[key] = _centres_now(series)
    return out


def _centres_now(series):
    values = [Fraction(v) for v in numbers(series)]
    if not values:
        return []
    return [sum(values, Fraction(0)) / len(values), _median(values), min(values), max(values), values[0], values[-1]]


def excuse_shift(a, b, low: Fraction, high: Fraction):
    """The first reason, if any, why a constant shift is ordinary."""
    low, high = Fraction(low), Fraction(high)
    if all(v == v.to_integral_value() for s in (a, b) for v in numbers(s)):
        return "whole_numbers"
    if math.ceil(low) <= math.floor(high):
        return "offset"
    if any(low <= c <= high or low <= -c <= high for c in SHIFTS):
        return "conversion"
    tol = half_unit(a) + half_unit(b)
    if any(low - tol <= -t <= high + tol for t in _centres(a)):
        return "centring"
    if any(low - tol <= t <= high + tol for t in _centres(b)):
        return "centring"
    # a centre typed to fewer places: the mean 28.87349 taken off as 28.87 or 28.9 (task D6, rule C4)
    if any(low - tol <= -r <= high + tol for t in _centres(a) for r in _to_places(t)):
        return "centring"
    if any(low - tol <= r <= high + tol for t in _centres(b) for r in _to_places(t)):
        return "centring"
    return None


def _to_places(t):
    """t rounded to 0 to 12 decimal places, half away from zero and half to even, exactly."""
    t = Fraction(t)
    sign = -1 if t < 0 else 1
    out = []
    for d in range(13):
        x = abs(t) * 10 ** d
        up = math.floor(x + Fraction(1, 2))
        out.append(sign * Fraction(up, 10 ** d))
        if x + Fraction(1, 2) == up and up % 2 == 1:  # a tie, and half to even goes the other way
            out.append(sign * Fraction(up - 1, 10 ** d))
    return out


def _pair_count(eligible) -> int:
    per_sheet = defaultdict(int)
    by_length = defaultdict(lambda: defaultdict(int))
    for _, position, s in eligible:
        per_sheet[position] += 1
        by_length[len(s.cells)][position] += 1
    pairs = sum(k * (k - 1) // 2 for k in per_sheet.values())
    for counts in by_length.values():
        total = sum(counts.values())
        pairs += (total * total - sum(c * c for c in counts.values())) // 2
    return pairs


def find_relations(file_read, params: Params = Params(), max_pairs_tried: int = 500_000) -> RelationReport:
    """Every constant multiple and constant shift among the series of a file that may be compared."""
    ordered = []
    for position, sheet in enumerate(file_read.sheets):
        for s in sheet.series:
            ordered.append(((position, s.column, s.first_row), position, s))
    ordered.sort(key=lambda item: item[0])
    eligible = [item for item in ordered if why_not(item[2], params) is None]
    pairs = _pair_count(eligible)
    if pairs > max_pairs_tried:
        return RelationReport(pairs, True, ())

    _CACHE.clear()
    try:
        return RelationReport(pairs, False, tuple(_try_pairs(eligible)))
    finally:
        _CACHE.clear()


def _try_pairs(eligible) -> list:
    # worked out once for each series: where its numbers are, the numbers, and its half unit
    prepared = []
    for _, position, s in eligible:
        mask = tuple(c.kind == "number" for c in s.cells)
        prepared.append((position, s, mask, [c.value for c in s.cells if c.kind == "number"], half_unit(s),
                         stored_in_binary(s)))
    relations = []
    for i in range(len(prepared)):
        pi, a, mask_a, va, ha, ba = prepared[i]
        for j in range(i + 1, len(prepared)):
            pj, b, mask_b, vb, hb, bb = prepared[j]
            if pi == pj:
                if a.first_row != b.first_row:
                    continue
            if mask_a != mask_b:  # different lengths, or a number beside a cell with none
                continue
            n = len(va)
            # zip() hands the rows over one at a time, so a pair is given up at the first row that empties the range
            forward = _multiple(zip(va, vb), hb, bb)  # b = k × a, to the rounding of b
            backward = _multiple(zip(vb, va), ha, ba)  # a = k × b, to the rounding of a
            if forward is not None and backward is not None:
                # both readings hold: the range covers both, as k for b = k × a, so that an excuse may use either
                got, src, res = (min(forward[0], 1 / backward[1]), max(forward[1], 1 / backward[0])), a, b
            elif forward is not None:
                got, src, res = forward, a, b
            else:
                got, src, res = backward, b, a
            if got is not None:
                reason = excuse_multiple(src, res, *got)
                relations.append(Relation("multiple", src, res, n, n, got[0], got[1], reason, reason is None))
            got = _shift(zip(va, vb), ba, bb)  # b - a = c holds exactly when a - b = -c does: one direction is enough
            if got is not None:
                reason = excuse_shift(a, b, *got)
                relations.append(Relation("shift", a, b, n, n, got[0], got[1], reason, reason is None))
    return relations

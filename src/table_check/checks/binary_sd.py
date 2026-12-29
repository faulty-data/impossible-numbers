"""Check 3: for a yes/no variable, the printed SD against the printed mean.

For a variable coded 0 or 1 the SD is fixed by the mean p: sqrt(p(1 - p)) by the
population formula, times sqrt(n/(n - 1)) by the sample formula. For a variable
that lies in [a, b] with mean m, sqrt((m - a)(b - m)) is an upper bound (Bhatia-Davis);
a printed minimum and maximum are read as rounded, so a and b are the outer ends of
their rounding ranges. An SD that fits only when read in percentage points beside a
proportion is skipped as a scale mismatch.

A flag is raised only when the printed SD cannot go with the printed mean under
every reading the table allows: across the full rounding range of both numbers,
with either formula, and with the most lenient sample size when n is not known.
Anything ambiguous is skipped and counted.

Limits are worked out exactly (fractions and integer square roots); floats are
used only for the eps comparison the rules prescribe, and a flag also needs the
exact comparison to agree, so floating-point error can only help the paper.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from ..model import Cell, CellKey, Role, Table
from ..params import Params
from ..parse import Interval, Printed, interval, parse_printed
from .base import (
    IMPUTED,
    LOOSE_BINARY,
    LOOSE_N,
    SCALE_MISMATCH,
    MEAN_OUTSIDE_01,
    MEAN_OUTSIDE_RANGE,
    MISSING_CELL,
    NOT_MEAN_SD,
    RANGE_UNCLEAR,
    N_UNKNOWN,
    NO_BOUNDED_EVIDENCE,
    PANEL_SD,
    PARENS_NOT_SD,
    WEIGHTED,
    CLOSING,
    CheckResult,
    CheckType,
    Flag,
    exact,
    iv_text,
    names_word,
    num_text,
)

_ZERO = Fraction(0)
_ONE = Fraction(1)
_HALF = Fraction(1, 2)
_LENIENT_N = 2          # unknown n: the largest correction sqrt(n/(n-1)) any sample size allows
_KIND_STRICT = "a variable coded 0 or 1"
_HUNDRED = Fraction(100)


# Sample size ------------------------------------------------------------------

def _whole(cell: Cell) -> int | None:
    """The cell as a count of people: a whole number of at least 1, else None.

    A thousands separator is allowed; decimals are allowed only when they are all
    zero. A printed bound, a percentage or a sign means it is not a plain count."""
    p = parse_printed(cell.raw)
    if p.value is None or p.bound is not None or p.is_percent or p.negative:
        return None
    if p.value != p.value.to_integral_value():
        return None
    n = int(p.value)
    return n if n >= 1 else None


_N_ROW = re.compile(
    r"^\s*n\b|observations|sample\s+size|number\s+of\s+cases|number\s+of\s+respondents|\bvalid\s+n\b",
    re.IGNORECASE)


def _is_n_row(label: str) -> bool:
    """A sample-size row: the label starts with N or n as a whole word, or names the sample size."""
    return bool(_N_ROW.search(label))


def _n_cells(table: Table, row: str, col: str) -> list[Cell]:
    """The N cells that decide the sample size under (a) or (b) of the rule; empty when neither applies."""
    same = table.get(row, col, Role.N)
    if same is not None:
        return [same]
    if table.notes.n_scope == "all_rows":
        return [c for c in table.cells
                if c.col_label == col and c.role == Role.N and _is_n_row(c.row_label)]
    return []


def sample_size_cell(table: Table, row: str, col: str) -> Cell | None:
    """The N cell used for the group at (row, col): the N cell at the same row and
    column, else (when the notes say the sample size applies to all rows) the N
    cell of a sample-size row in the same column. None when no N cell applies.

    An N cell in another column is never used: the column is the group. When the
    returned cell does not give a usable count, sample_size_for returns
    (None, False)."""
    cells = _n_cells(table, row, col)
    return cells[0] if cells else None


def sample_size_for(table: Table, row: str, col: str) -> tuple[int | None, bool]:
    """(n, exact) for the group at (row, col); (None, False) when it is not known.

    (a) An N cell at the same row and column. (b) Otherwise, when
    notes.n_scope == "all_rows", the N cells of sample-size rows in the same
    column, if every one reads as the same count. (c) Otherwise notes.n with
    scope "all_rows", but only when a single column of the table holds MEAN
    cells. (d) Otherwise unknown. An N cell found at (a) or (b) that gives no
    usable count, or (b) cells that disagree, mean the size is unknown."""
    cells = _n_cells(table, row, col)
    if cells:
        counts = {_whole(c) for c in cells}
        if len(counts) == 1 and None not in counts:
            return (counts.pop(), True)
        return (None, False)
    notes = table.notes
    if notes.n is not None and notes.n_scope == "all_rows":
        mean_cols = {c.col_label for c in table.cells if c.role == Role.MEAN}
        if len(mean_cols) == 1:
            return (notes.n, True)
    return (None, False)


def _shows_own_count(table: Table, row: str, col: str, hi: int) -> bool:
    """True when the table shows the count hi to be the row's own: it is printed in an N
    cell at the row itself, and another row of the same column that holds a mean (not a
    sample-size row) prints a different whole count in its N cell."""
    if table.get(row, col, Role.N) is None:
        return False
    for c in table.cells:
        if (c.role == Role.N and c.col_label == col and c.row_label != row
                and not _is_n_row(c.row_label)
                and table.get(c.row_label, col, Role.MEAN) is not None):
            other = _whole(c)
            if other is not None and other != hi:
                return True
    return False


def _allowance(params: Params) -> Fraction:
    """The missing-answer allowance as the exact decimal it is written as."""
    return Fraction(Decimal(repr(float(params.missing_allowance))))


def sample_size_range(table: Table, row: str, col: str, params: Params) -> tuple[int, int] | None:
    """(lo, hi): the sample sizes the row at (row, col) may rest on; None when
    sample_size_for gives no count.

    hi is that count. lo == hi when the table shows the count to be the row's own
    (see _shows_own_count). Otherwise some answers may be missing from the row, up to
    params.missing_allowance of the count: lo = max(1, hi - floor(hi * allowance)),
    worked out exactly."""
    n, _ = sample_size_for(table, row, col)
    if n is None:
        return None
    if _shows_own_count(table, row, col, n):
        return (n, n)
    return (max(1, n - math.floor(n * _allowance(params))), n)


def allowance_text(params: Params) -> str:
    """The allowance in percent, exactly as written: 0.10 gives "10"."""
    pct = _allowance(params) * 100
    return exact(pct)


# Loosened rule: a row whose label names a yes/no group is read as coded 0 or 1 when every SD printed in
# the row is small (no variable that lies between 0 and 1 has an SD above 0.5).
_BINARY_LABEL = re.compile(
    r"\b(?:female|male|women|men|woman|man|married|white|black|hispanic|latino|asian|employed|unemployed|"
    r"urban|rural|yes|dummy|binary|proportion|share|indicator|any)\b|\(\s*(?:0\s*/\s*1|1\s*=|yes\s*=)|=\s*1\b|\bbinary\b",
    re.IGNORECASE)


def label_says_binary(table: Table, row: str, params: Params) -> bool:
    """The loosened rule: the row's label names a yes/no group, and every SD printed in the row reads as
    a number of at most params.binary_from_row_label_max_sd, none of them a percentage."""
    if not params.binary_from_row_label or not _BINARY_LABEL.search(row):
        return False
    sds = [parse_printed(c.raw) for c in table.cells if c.row_label == row and c.role == Role.SD]
    limit = Decimal(repr(float(params.binary_from_row_label_max_sd)))
    return bool(sds) and all(p.value is not None and not p.is_percent and p.value <= limit for p in sds)


_PANEL = re.compile(r"\b(?:between|within)\b", re.IGNORECASE)

# Rule A (design note possible-values): labels under which a printed minimum and maximum, or
# a mean and SD pair, may not be what the rule needs.
_RANGE_WORDS = ("across", "among")
_NOT_MEAN_SD_WORDS = ("median", "iqr", "interquartile", "quartile", "quartiles", "percentile", "percentiles",
                      "se", "sem", "ci", "confidence")


def not_mean_sd(label: str) -> bool:
    """The label names a median, a quartile or percentile, a standard error or an interval: the pair may be
    a median with an interquartile range, or a mean with a standard error."""
    return names_word(label, *_NOT_MEAN_SD_WORDS) or "standard error" in label.lower()


# Exact square-root limits -------------------------------------------------------

def _sqrt_text(sq: Fraction, digits: int, upper: bool) -> str:
    """sqrt(sq) rounded outward to `digits` decimals, computed exactly."""
    scale = 10 ** (2 * digits)
    x = sq * scale
    if upper:
        target = -(-x.numerator // x.denominator)       # ceil(x)
        k = math.isqrt(target)
        if k * k < target:
            k += 1
    else:
        k = math.isqrt(x.numerator // x.denominator)     # floor(x)
    return str(Decimal(k).scaleb(-digits))


def _apart_sqrt(sq: Fraction, other: Fraction, upper: bool) -> str:
    """Like base.apart for the limit sqrt(sq), but exact: the limit rounded outward,
    with decimals added until the text stands strictly on the same side of
    `other` as the limit itself."""
    s = _sqrt_text(sq, 2, upper)
    for digits in range(2, 41):
        s = _sqrt_text(sq, digits, upper)
        d = Fraction(Decimal(s))
        if (d < other) if upper else (d > other):
            break
    return s


def _var_range(mean: Interval, a: Fraction, b: Fraction) -> tuple[Fraction, Fraction]:
    """Smallest and largest (m - a)(b - m) over m in the mean's range.

    The product is a downward parabola with its top at (a + b)/2: the largest value
    is there when the range contains it, otherwise at the end nearest to it; the
    smallest is at one of the ends. With a = 0 and b = 1 this is p(1 - p)."""
    ends = ((mean.lo - a) * (b - mean.lo), (mean.hi - a) * (b - mean.hi))
    c = (a + b) * _HALF
    hi = (c - a) * (b - c) if mean.contains(c) else max(ends)
    return min(ends), hi


# Reading cells ----------------------------------------------------------------

class _Skip(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


@dataclass(frozen=True)
class _Read:
    cell: Cell
    printed: Printed
    iv: Interval


def _read(cell: Cell, floor: Fraction | None = None) -> _Read:
    p = parse_printed(cell.raw)
    if p.bound is not None:        # "<.01" is not a value with a rounding range
        raise _Skip(MISSING_CELL)
    try:
        iv = interval(p, floor=floor)
    except ValueError:             # includes OutOfRange
        raise _Skip(MISSING_CELL) from None
    return _Read(cell, p, iv)


def _cell_line(name: str, r: _Read) -> str:
    return f"{name} printed {r.cell.raw.strip()!r}: value in {iv_text(r.iv)} after rounding."


def _is_zero(c: Cell | None) -> bool:
    p = parse_printed(c.raw) if c is not None else None
    return p is not None and p.value is not None and p.bound is None and not p.is_percent and p.value == 0


def _is_one(c: Cell | None) -> bool:
    p = parse_printed(c.raw) if c is not None else None
    return (p is not None and p.value is not None and p.bound is None and not p.is_percent
            and not p.negative and p.value == 1)


@dataclass(frozen=True)
class _MinMax:
    """Printed minimum 0 and maximum 1, read as rounded values: the variable lies
    in [a, b], the outer ends of their rounding ranges."""
    mins: tuple[_Read, ...]
    maxs: tuple[_Read, ...]
    a: Fraction
    b: Fraction


def _minmax_evidence(table: Table, row: str, col: str) -> _MinMax | None:
    """Printed minimum 0 and maximum 1 for the row: in the same column when that
    column prints either; otherwise every MIN in the row prints 0 and every MAX 1.
    When several are used, a and b are the outermost ends among them."""
    mn, mx = table.get(row, col, Role.MIN), table.get(row, col, Role.MAX)
    if mn is not None or mx is not None:
        mins, maxs = [mn], [mx]
    else:
        mins = [c for c in table.cells if c.row_label == row and c.role == Role.MIN]
        maxs = [c for c in table.cells if c.row_label == row and c.role == Role.MAX]
        if not mins or not maxs:
            return None
    if not (all(_is_zero(c) for c in mins) and all(_is_one(c) for c in maxs)):
        return None
    r_min = tuple(_Read(c, parse_printed(c.raw), interval(parse_printed(c.raw))) for c in mins)
    r_max = tuple(_Read(c, parse_printed(c.raw), interval(parse_printed(c.raw))) for c in maxs)
    return _MinMax(r_min, r_max, min(r.iv.lo for r in r_min), max(r.iv.hi for r in r_max))


# The check -------------------------------------------------------------------

def check_binary_sd(table: Table, params: Params) -> CheckResult:
    result = CheckResult(CheckType.BINARY_SD)
    pairs = list(dict.fromkeys(
        (c.row_label, c.col_label) for c in table.cells if c.role == Role.MEAN))
    for row, col in pairs:
        if table.get(row, col, Role.SD) is None:
            continue              # a mean without its SD is not part of this check
        try:
            _pair(table, params, result, row, col)
        except _Skip as s:
            result.skipped[s.reason] += 1
    return result


def _pair(table: Table, params: Params, result: CheckResult, row: str, col: str) -> None:
    notes = table.notes
    mean_cell, sd_cell = table.get(row, col, Role.MEAN), table.get(row, col, Role.SD)
    assert mean_cell is not None and sd_cell is not None

    # 1. Evidence, then the notes, then the cells.
    assumed = row not in notes.binary_rows and label_says_binary(table, row, params)
    strict = row in notes.binary_rows or assumed
    minmax = _minmax_evidence(table, row, col)
    if not strict and minmax is None:
        if params.sd_against_printed_range:
            _printed_range(table, params, result, row, col)
            return
        raise _Skip(NO_BOUNDED_EVIDENCE)
    if _PANEL.search(row) or _PANEL.search(col):
        raise _Skip(PANEL_SD)       # a between- or within-person SD, not the SD over all observations
    if notes.weighted is True:
        raise _Skip(WEIGHTED)
    if notes.imputed is True:
        raise _Skip(IMPUTED)
    mean = _read(mean_cell)
    sd = _read(sd_cell, floor=_ZERO)
    if notes.parens_hold is not None and sd.printed.bracket == "()":
        raise _Skip(PARENS_NOT_SD)  # the notes say values in parentheses are not SDs
    if mean.printed.is_percent or sd.printed.is_percent:
        raise _Skip(MEAN_OUTSIDE_01)
    if not (_ZERO <= mean.iv.lo and mean.iv.hi <= _ONE):
        raise _Skip(MEAN_OUTSIDE_01)

    # 2. Sample size: the upper limit is worked out at the smallest size the row may rest on.
    sz = _sample(table, params, row, col)
    n, n_cell, n_used, n_assumed = sz.n, sz.n_cell, sz.n_used, sz.n_assumed
    n_text, n_with = sz.n_text, sz.n_with
    loose = ((LOOSE_BINARY,) if assumed else ()) + ((LOOSE_N,) if n_assumed else ())

    eps = params.eps
    if strict:
        a, b, kind = _ZERO, _ONE, _KIND_STRICT
    else:
        assert minmax is not None
        a, b = minmax.a, minmax.b
        kind = f"a variable that lies between {exact(a)} and {exact(b)}"
    var_lo, var_hi = _var_range(mean.iv, a, b)
    upper_sq = var_hi * Fraction(n_used, n_used - 1)
    lower_sq = var_lo                # used only with strict evidence, where a = 0 and b = 1
    upper = math.sqrt(float(upper_sq))
    lower = math.sqrt(float(lower_sq))

    def too_large(iv: Interval) -> bool:
        return float(iv.lo) > upper + eps and iv.lo * iv.lo > upper_sq

    def below_lower(iv: Interval) -> bool:
        return strict and float(iv.hi) < lower - eps and iv.hi * iv.hi < lower_sq

    def too_small(iv: Interval) -> bool:      # a row read as 0/1 from its label is tested for too large only
        return below_lower(iv) and not assumed

    # 3a. Scale mismatch: an SD in percentage points beside a mean printed as a proportion.
    if too_large(sd.iv):
        sd100 = Interval(sd.iv.lo / _HUNDRED, sd.iv.hi / _HUNDRED)
        if not too_large(sd100) and not below_lower(sd100) and (strict or sd.iv.lo >= _ONE):
            raise _Skip(SCALE_MISMATCH)

    result.tested += 1
    cells: list[Cell] = [mean_cell, sd_cell] + ([n_cell] if n_cell is not None else [])
    keys: tuple[CellKey, ...] = tuple(c.key for c in cells)
    s_mean, s_sd = num_text(mean.printed), num_text(sd.printed)

    lines = [f"Row {row!r}, column {col!r}."]
    if assumed:
        lines.append(f"The row's label {row!r} names a yes/no group and every SD printed in the row is at most "
                     f"{params.binary_from_row_label_max_sd:g}, so the row is read as coded 0 or 1 "
                     "(a loosened rule); only an SD that is too large is tested.")
    if strict and not assumed:
        lines.append(f"The notes say the variable is coded 0 or 1: {notes.binary_rows[row]!r}.")
    if strict:
        lines.append("For a variable coded 0 or 1 the SD is fixed by the mean: with mean p it is "
                     "√(p(1 − p)) by the population formula and √(p(1 − p)) × √(n/(n − 1)) "
                     "by the sample formula.")
    else:
        assert minmax is not None
        for r in minmax.mins:
            lines.append(_cell_line("Minimum", r))
        for r in minmax.maxs:
            lines.append(_cell_line("Maximum", r))
        lines.append(f"The printed minimum and maximum are read as rounded values, so the variable "
                     f"lies between {exact(a)} and {exact(b)}.")
        lines.append(f"For a variable that lies between {exact(a)} and {exact(b)} with mean m, the SD "
                     f"is at most √((m − ({exact(a)}))({exact(b)} − m)) by the population formula and "
                     f"that times √(n/(n − 1)) by the sample formula.")
    lines += [_cell_line("Mean", mean), _cell_line("SD", sd)]
    lines += _n_lines(table, params, row, col, sz)

    def flag(direction: str, arithmetic: str, extra: str) -> None:
        trace = " ".join([*lines, extra, CLOSING])
        result.flags.append(Flag(CheckType.BINARY_SD, table.paper_id,
                                 table.table_id, keys, arithmetic, trace, direction, loosened=loose))

    # 3. Upper bound (Bhatia-Davis), either formula.
    if too_large(sd.iv):
        s_lo = exact(sd.iv.lo)
        s_b = _apart_sqrt(upper_sq, sd.iv.lo, True)
        arithmetic = (f"printed SD {s_sd} is at least {s_lo} after rounding; with a mean of "
                      f"{s_mean}{n_text}, the SD of {kind} is at most {s_b}.")
        extra = (f"Over the mean's range, the largest SD {kind} can have{n_with} is at most "
                 f"{s_b}; the printed SD is at least {s_lo}.")
        flag("over", arithmetic, extra)
        return

    # 4. Lower bound: strict 0/1 only, population formula.
    if too_small(sd.iv):
        s_hi = exact(sd.iv.hi)
        s_b = _apart_sqrt(lower_sq, sd.iv.hi, False)
        arithmetic = (f"printed SD {s_sd} is at most {s_hi} after rounding; with a mean of "
                      f"{s_mean}, the SD of {_KIND_STRICT} is at least {s_b}.")
        extra = (f"Over the mean's range, the smallest SD {_KIND_STRICT} can have, by the "
                 f"population formula (the smaller one), is at least {s_b}; the printed SD "
                 f"is at most {s_hi}.")
        flag("under", arithmetic, extra)


# Rule A: an SD against the printed minimum and maximum ---------------------------------------

def _printed_range(table: Table, params: Params, result: CheckResult, row: str, col: str) -> None:
    """Rule A of design note possible-values, for a pair with no 0/1 evidence: the SD of a
    variable that lies in [a, b] with mean m is at most √((m − a)(b − m)) × √(n/(n − 1)), a and b being the
    outer ends of the printed minimum's and maximum's rounding ranges. Only an SD that is too large is
    tested."""
    notes = table.notes
    mean_cell, sd_cell = table.get(row, col, Role.MEAN), table.get(row, col, Role.SD)
    min_cell, max_cell = table.get(row, col, Role.MIN), table.get(row, col, Role.MAX)
    assert mean_cell is not None and sd_cell is not None

    # 2 to 5. Evidence, the labels, then the notes, then the cells.
    if min_cell is None or max_cell is None:
        raise _Skip(NO_BOUNDED_EVIDENCE)
    if names_word(row, *_RANGE_WORDS) or names_word(col, *_RANGE_WORDS):
        raise _Skip(RANGE_UNCLEAR)  # a range of group means, not of the answers
    if _PANEL.search(row) or _PANEL.search(col):
        raise _Skip(PANEL_SD)
    if not_mean_sd(row) or not_mean_sd(col):
        raise _Skip(NOT_MEAN_SD)
    if notes.weighted is True:
        raise _Skip(WEIGHTED)
    if notes.imputed is True:
        raise _Skip(IMPUTED)
    mean = _read(mean_cell)
    sd = _read(sd_cell, floor=_ZERO)
    if notes.parens_hold is not None and sd.printed.bracket == "()":
        raise _Skip(PARENS_NOT_SD)
    if mean.printed.is_percent or sd.printed.is_percent:
        raise _Skip(MISSING_CELL)
    r_min, r_max = _read(min_cell), _read(max_cell)
    if r_min.printed.is_percent or r_max.printed.is_percent:
        raise _Skip(MISSING_CELL)

    # 6, 7. The range the variable lies in, and the largest (m − a)(b − m) over the mean's range.
    a, b = r_min.iv.lo, r_max.iv.hi
    if a > b:
        raise _Skip(MISSING_CELL)
    _, var_hi = _var_range(mean.iv, a, b)
    if var_hi <= 0:
        raise _Skip(MEAN_OUTSIDE_RANGE)

    # 8. Sample size, exactly as for 0/1 evidence.
    sz = _sample(table, params, row, col)
    n_used = sz.n_used
    loose = (LOOSE_N,) if sz.n_assumed else ()
    upper_sq = var_hi * Fraction(n_used, n_used - 1)
    upper = math.sqrt(float(upper_sq))
    eps = params.eps

    def too_large(iv: Interval) -> bool:
        return float(iv.lo) > upper + eps and iv.lo * iv.lo > upper_sq

    # 9. Scale mismatch: only for a range that lies within [−1/2, 3/2], an SD in percentage points.
    if too_large(sd.iv):
        sd100 = Interval(sd.iv.lo / _HUNDRED, sd.iv.hi / _HUNDRED)
        if a >= -_HALF and b <= 1 + _HALF and sd.iv.lo >= _ONE and not too_large(sd100):
            raise _Skip(SCALE_MISMATCH)

    # 10. The test: an SD that is too large.
    result.tested += 1
    if not too_large(sd.iv):
        return
    kind = f"a variable that lies between {exact(a)} and {exact(b)}"
    lines = [f"Row {row!r}, column {col!r}.",
             _cell_line("Minimum", r_min), _cell_line("Maximum", r_max),
             f"The printed minimum and maximum are read as rounded values, so the variable "
             f"lies between {exact(a)} and {exact(b)}.",
             f"For a variable that lies between {exact(a)} and {exact(b)} with mean m, the SD "
             f"is at most √((m − ({exact(a)}))({exact(b)} − m)) by the population formula and "
             f"that times √(n/(n − 1)) by the sample formula.",
             _cell_line("Mean", mean), _cell_line("SD", sd)]
    lines += _n_lines(table, params, row, col, sz)
    s_mean, s_sd = num_text(mean.printed), num_text(sd.printed)
    s_lo = exact(sd.iv.lo)
    s_b = _apart_sqrt(upper_sq, sd.iv.lo, True)
    arithmetic = (f"printed SD {s_sd} is at least {s_lo} after rounding; with a mean of "
                  f"{s_mean}{sz.n_text}, the SD of {kind} is at most {s_b}.")
    extra = (f"Over the mean's range, the largest SD {kind} can have{sz.n_with} is at most "
             f"{s_b}; the printed SD is at least {s_lo}.")
    cells: list[Cell] = [mean_cell, sd_cell, min_cell, max_cell] + ([sz.n_cell] if sz.n_cell is not None else [])
    keys = tuple(dict.fromkeys(c.key for c in cells))
    trace = " ".join([*lines, extra, CLOSING])
    result.flags.append(Flag(CheckType.BINARY_SD, table.paper_id, table.table_id, keys, arithmetic, trace,
                             "over", loosened=loose))


def _range_line(table: Table, row: str, col: str, lo: int, hi: int, params: Params) -> str:
    """Why the printed sample size is not taken as the row's own count, and the range tried."""
    if table.get(row, col, Role.N) is not None:
        why = ("No other row of this column prints a different N, so the table does not show "
               "the printed N to be this row's own count")
    else:
        why = "The table does not show this sample size to be the row's own count"
    return (f"{why}; up to {allowance_text(params)}% of the answers may be missing from a row, "
            f"so every sample size from {lo} to {hi} is allowed.")


@dataclass(frozen=True)
class _Size:
    """The sample size the limit is worked out at, and how the flag's text names it."""
    n: int | None
    n_cell: Cell | None
    n_lo: int | None
    ranged: bool
    n_used: int
    n_assumed: bool
    n_text: str
    n_with: str


def _sample(table: Table, params: Params, row: str, col: str) -> _Size:
    """The sample size for the pair at (row, col); raises _Skip(N_UNKNOWN) when an N cell applies but gives
    no usable count, or gives a count below 2."""
    n, _ = sample_size_for(table, row, col)
    n_cell = sample_size_cell(table, row, col)
    if (n_cell is not None and n is None) or (n is not None and n < 2):
        raise _Skip(N_UNKNOWN)
    rng_n = sample_size_range(table, row, col, params) if n is not None else None
    n_lo = rng_n[0] if rng_n is not None else None
    ranged = rng_n is not None and rng_n[0] < rng_n[1]
    n_used = max(n_lo, _LENIENT_N) if n_lo is not None else params.binary_unknown_n
    n_assumed = n is None and params.binary_unknown_n != _LENIENT_N
    if ranged:
        n_text = f" and n from {n_lo} to {n}"
        n_with = f" with n from {n_lo} to {n}"
    elif n_assumed:
        n_text = f" and an assumed n of {n_used}"
        n_with = f" with an assumed n of {n_used}"
    else:
        n_text = f" and n = {n}" if n is not None else " and any sample size"
        n_with = f" with n = {n}" if n is not None else " with any sample size"
    return _Size(n, n_cell, n_lo, ranged, n_used, n_assumed, n_text, n_with)


def _n_lines(table: Table, params: Params, row: str, col: str, sz: _Size) -> list[str]:
    """The trace's lines on the sample size."""
    n, n_cell, n_lo, n_used = sz.n, sz.n_cell, sz.n_lo, sz.n_used
    lines: list[str] = []
    if n_cell is not None:
        lines.append(f"N printed {n_cell.raw.strip()!r}: n = {n}.")
    elif n is not None:
        lines.append(f"The notes give n = {n} for all rows.")
    elif sz.n_assumed:
        lines.append(f"The sample size is not known; n = {n_used} is assumed (a loosened rule). "
                     "A smaller group would allow a larger SD.")
    else:
        lines.append("The sample size is not known; n = 2 is used, which allows the largest SD "
                     "of any sample size.")
    if sz.ranged:
        assert n_lo is not None and n is not None
        lines.append(_range_line(table, row, col, n_lo, n, params))
        if n_used == n_lo:
            lines.append(f"The largest SD is worked out at n = {n_used}, the smallest of these, "
                         f"which allows the largest SD.")
        else:
            lines.append(f"The largest SD is worked out at n = {n_used}, which allows the largest "
                         f"SD of any sample size.")
    return lines

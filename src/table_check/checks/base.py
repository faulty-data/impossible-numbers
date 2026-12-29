"""Shared primitives for every check: flags, results, ratio bounds, critical values
and the lenient-reading rule.

Every ambiguity goes the paper's way: helpers here return the reading or bound
that makes a flag least likely for the direction being tested.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from enum import StrEnum
from fractions import Fraction
from typing import Literal

from scipy import stats

from ..model import CellKey, Role, Table, TableNotes
from ..parse import Interval, Printed, interval, is_placeholder, parse_printed

# Skip reasons -------------------------------------------------------------
NO_CONVENTION = "no_convention"
TRANSFORMED = "transformed_coef"
ANCILLARY_ROW = "ancillary_row"
INFERENCE_OTHER = "inference_other"
MISSING_CELL = "missing_cell"
DIST_UNKNOWN_UNDER = "dist_unknown_under"
MARKER_NOT_IN_LEGEND = "marker_not_in_legend"
CI_METHOD = "ci_method_unstated"
WEIGHTED = "weighted"
NO_BOUNDED_EVIDENCE = "no_bounded_evidence"
NO_INTEGER_EVIDENCE = "no_integer_evidence"
N_UNKNOWN = "n_unknown"
GRIM_N_TOO_LARGE = "grim_n_too_large"
NO_BASE = "no_base"
MEAN_OUTSIDE_01 = "mean_outside_01"
SQUARED_STAT = "squared_statistic"
IMPUTED = "imputed"
SCALE_MISMATCH = "scale_mismatch"
SCALE_UNSTATED = "scale_unstated"
PANEL_SD = "panel_sd"
INTERVAL_LEVEL = "interval_level"
INTERVAL_ELSEWHERE = "interval_not_around_estimate"
PARENS_NOT_SD = "parens_not_sd"
NO_SUM_EVIDENCE = "no_sum_evidence"
# Rules A, B and C (draft section, design note possible-values).
RANGE_UNCLEAR = "range_unclear"
NOT_MEAN_SD = "not_mean_sd"
MEAN_OUTSIDE_RANGE = "mean_outside_range"
NOT_A_SHARE = "not_a_share"
BASE_UNCLEAR = "base_unclear"
PERCENT_N_TOO_LARGE = "percent_n_too_large"
SD_TOO_COARSE = "sd_too_coarse"
CONVENTION_REASONS = frozenset({NO_CONVENTION, CI_METHOD, NO_BASE, SCALE_UNSTATED})


# Loosened rules (draft section for protocol 1.3): the name a flag records, and the line its card shows.
LOOSE_WALD = "ci_method_read_as_wald"
LOOSE_UNDER = "understatement_reviewed"
LOOSE_LEGEND = "star_legend_assumed"
LOOSE_PARENS = "parens_all_readings"
LOOSE_BASE = "percent_base_both"
LOOSE_BINARY = "binary_from_row_label"
LOOSE_N = "binary_unknown_n"
LOOSE_PCT_COLUMN = "percent_alone_by_column"
LOOSE_PCT_N_HEAD = "percent_n_from_column_head"
LOOSENED = {
    LOOSE_WALD: "The interval's method is not stated; it was read as a Wald interval.",
    LOOSE_UNDER: "The result claims less significance than the numbers allow (an understatement). Version "
                 "1.2.1 set these aside; they are now checked like any other flag.",
    LOOSE_LEGEND: "The table prints stars but no legend; the legend * p < .10, ** p < .05, *** p < .01 was "
                  "assumed, and only stars beyond what the numbers allow are tested.",
    LOOSE_PARENS: "The notes do not say what the parentheses hold; the numbers fail when they are read as a "
                  "standard error, as a test statistic and as a p-value.",
    LOOSE_BASE: "The notes do not say whether percentages are of the row or of the column; the numbers fail "
                "under both.",
    LOOSE_BINARY: "The row's label names a yes/no group and every SD printed in the row is small, so the row "
                  "was read as coded 0 or 1; only an SD that is too large is tested.",
    LOOSE_N: "The group's sample size is not printed; a size of {n} was assumed.",
    LOOSE_PCT_COLUMN: "The notes do not say what the percentages are of; the row's percentages do not add to "
                      "100, so each was read as a share of its own column's group.",
    LOOSE_PCT_N_HEAD: "The notes do not say that every row rests on the group size printed for its column; "
                      "that size was used, allowing for missing answers.",
}


def loosened_lines(flag: "Flag", params=None) -> tuple[str, ...]:
    """One card line for each loosened rule the flag rests on, after a line that says so."""
    if not flag.loosened:
        return ()
    n = getattr(params, "binary_unknown_n", 30)
    return (("This flag rests on a loosened rule of the draft section for protocol 1.3; the blind re-read "
             "and the owner's check against the page decide it."),
            *(LOOSENED[name].format(n=n) for name in flag.loosened))


def with_loosened(flag: "Flag", *names: str) -> "Flag":
    """The flag with these loosened rules added to the ones it names, in a fixed order."""
    from dataclasses import replace as _replace
    have = set(flag.loosened) | set(names)
    return _replace(flag, loosened=tuple(n for n in LOOSENED if n in have))


class CheckType(StrEnum):
    STARS = "stars"
    TEST_STAT = "test_stat"
    BINARY_SD = "binary_sd"
    GRIM = "grim"
    COUNTS = "counts"


@dataclass(frozen=True)
class Flag:
    check: CheckType
    paper_id: str
    table_id: str
    cells: tuple[CellKey, ...]
    arithmetic: str
    trace: str
    direction: Literal["over", "under"] | None = None
    crosses_line: bool = False
    # The loosened rules (LOOSENED) this flag rests on; empty for a flag the 1.2.1 rules raise as well.
    loosened: tuple[str, ...] = ()

    @property
    def flag_id(self) -> str:
        """Stable id: depends on paper, table, check, the sorted cells and the
        direction only, never on the wording of arithmetic or trace."""
        cells = sorted((str(k.row), str(k.col), str(getattr(k.role, "value", k.role)))
                       for k in self.cells)
        check = getattr(self.check, "value", self.check)
        s = f"{self.paper_id}|{self.table_id}|{check}|{cells}|{self.direction}"
        return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


@dataclass
class CheckResult:
    check: CheckType
    flags: list[Flag] = field(default_factory=list)
    tested: int = 0
    skipped: Counter[str] = field(default_factory=Counter)


def abs_ratio_bounds(num: Interval, den: Interval) -> tuple[float, float]:
    """Bounds of |num| / den over every value in the two intervals.

    The denominator (a standard error) is clipped below at 0. If it can be 0
    the upper bound is infinite; if it can only be 0 the ratio is infinite
    unless the numerator can be 0 as well, in which case it is unbounded.
    """
    d_lo = max(den.lo, Fraction(0))
    d_hi = max(den.hi, Fraction(0))
    num_spans_zero = num.lo <= 0 <= num.hi
    if d_hi == 0:
        return (0.0, math.inf) if num_spans_zero else (math.inf, math.inf)
    n_min = Fraction(0) if num_spans_zero else min(abs(num.lo), abs(num.hi))
    n_max = max(abs(num.lo), abs(num.hi))
    lower = float(n_min / d_hi)
    upper = math.inf if d_lo == 0 else float(n_max / d_lo)
    return lower, upper


def crit(alpha: float, tails: int, df: float) -> float:
    """Critical value for a test at level alpha; df == inf means the normal."""
    if df == math.inf:
        return float(stats.norm.isf(alpha / tails))
    return float(stats.t.isf(alpha / tails, df))


def p_from_t(t: float, tails: int, df: float) -> float:
    """p-value for statistic t; df == inf means the normal. Capped at 1."""
    a = abs(t)
    sf = stats.norm.sf(a) if df == math.inf else stats.t.sf(a, df)
    return min(1.0, float(tails * sf))


@dataclass(frozen=True)
class Readings:
    """The lenient reading for each direction.

    Overstatement (more significance claimed than the numbers allow) uses the
    smallest critical value any allowed reading gives; understatement uses the
    largest. df_under None means understatement cannot be tested.
    """
    tails_over: int
    tails_under: int
    df_over: float
    df_under: float | None


def _df_for(notes: TableNotes, col: str) -> int | None:
    if col in notes.df:
        return notes.df[col]
    return notes.df.get("*")


def readings(notes: TableNotes, col: str) -> Readings:
    tails_over = 2 if notes.tails == 2 else 1
    tails_under = 1 if notes.tails == 1 else 2
    df = _df_for(notes, col)
    if notes.test_dist == "z":
        df_over, df_under = math.inf, math.inf
    elif notes.test_dist == "t":
        if df is not None:
            df_over, df_under = float(df), float(df)
        else:
            df_over, df_under = math.inf, None
    else:
        df_over = math.inf
        df_under = float(df) if df is not None else None
    return Readings(tails_over, tails_under, df_over, df_under)


_TRANSFORMED_SCALES = frozenset({"odds_ratio", "exp", "standardized"})
_HEADER_CS = re.compile(r"(?<![A-Za-z])(?:[AaCcUu]?(?:OR|HR|IRR|RRR|RR|PR)|SHR|AME|MEM)s?(?![A-Za-z])")
_HEADER_CI = re.compile(
    r"(?:odds|hazards?|rate|risk|prevalence|time)[\s-]*ratio"
    r"|relative[\s-]*(?:risk|odds|rate)"
    r"|(?<!log )(?<!log-)\bodds\b"
    r"|exp\s*\(|\bexp\.?\s*[bβ]\b|exponentiat|\be\s*\^"
    r"|(?<!un)(?<!non)(?<!non-)standardi[sz]ed"
    r"|\bstd\.?\s*(?:coef|b\b|beta|β|est)|\bstand\.\s*(?:coef|b\b|beta|β|est)"
    r"|\bbetas?\b|β|ß"
    r"|marginal\s+effect|\bdy\s*/\s*dx\b|\bmfx\b|elasticit"
    r"|percent(?:age)?\s+change|%\s*change|factor\s+change|discrete\s+change|change\s+in\s+prob|predicted\s+prob",
    re.IGNORECASE,
)


def is_transformed(notes: TableNotes, col_label: str) -> bool:
    if notes.coef_scale in _TRANSFORMED_SCALES:
        return True
    return bool(_HEADER_CS.search(col_label) or _HEADER_CI.search(col_label))


_ROW_ANCILLARY_CS = re.compile(r"\b(?:ICC|AIC|BIC)\b|^\s*(?:F|N|df)\b|(?<![A-Za-z])-?2\s*LL\b")
_ROW_ANCILLARY_CI = re.compile(
    r"varianc|\brandom\s+(?:effects?|intercepts?|slopes?|parts?|components?)\b|\b(?:sd|var|cov|corr)\s*\("
    r"|^\s*(?:sd|s\.d\.)(?![A-Za-z])|std\.?\s*dev|standard\s+deviation|\bresidual\b|\bintra-?class\b"
    r"|σ|τ|ρ|θ|λ|α|\bsigma|\btau(?:\b|\d|_)|\b(?:ath)?rho\b|\btheta\b|\blambda\b"
    r"|\b(?:ln\s*_?\s*)?alpha\b|\blnsig|dispersion"
    r"|\bcut\s*-?\s*(?:points?|offs?)?\s*\d|\bcut\s*-?\s*points?\b|/cut\d|^\s*thresholds?\b"
    r"|\bscale\s+parameter|\bshape\s+parameter|\bancillary"
    r"|\bR\s*[²2]\b|\bR-?squared\b|pseudo|log[\s-]*(?:pseudo[\s-]*)?likelihood|chi[\s-]*sq|chi\s*2|χ|\bwald\b|\bLR\b"
    r"|\bobservations?\b|\bsample\s+size\b"
    r"|indirect\s+effects?|\b(?:total|specific)\s+indirect\b|\bmediated\s+effects?|\bbootstrap",
    re.IGNORECASE,
)


def is_ancillary_row(row_label: str) -> bool:
    return bool(_ROW_ANCILLARY_CS.search(row_label) or _ROW_ANCILLARY_CI.search(row_label))


def scale_doubtful(table: Table, col: str) -> bool:
    """True when the scale is unstated and the column's coefficients could be exponentiated
    (odds, hazard or rate ratios): no coefficient with a minus sign, and at least three that are
    positive beyond rounding, counted in the column or, failing that, in the whole table."""
    if table.notes.coef_scale is not None:
        return False
    col_pos = table_pos = 0
    col_neg = table_neg = False
    for c in table.cells:
        if c.role != Role.COEF or is_placeholder(c.raw) or is_ancillary_row(c.row_label):
            continue
        p = parse_printed(c.raw)
        if p.bound:
            continue
        try:
            iv = interval(p)
        except ValueError:
            continue
        mine = c.col_label == col
        if p.negative:
            table_neg = True
            col_neg = col_neg or mine
        elif iv.lo > 0:
            table_pos += 1
            col_pos += mine
    if col_neg or col_pos == 0:
        return False
    return col_pos >= 3 or (table_pos >= 3 and not table_neg)


def names_word(label: str, *words: str) -> bool:
    """True when the label names one of the words: it appears in the label as a whole word, case ignored."""
    return any(re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", label, re.IGNORECASE)
               for w in words)


def significance_line(notes: TableNotes, params) -> float | None:
    if notes.significance_line is not None:
        return notes.significance_line
    default = params.default_significance_line
    if default in notes.star_legend.values():
        return default
    return None


def fmt(x) -> str:
    x = float(x)
    if math.isinf(x):
        return "infinity" if x > 0 else "-infinity"
    if abs(x) >= 0.1:
        return f"{x:.2f}"
    return f"{x:.4g}"


def fmt_bound(x: float, upper: bool, digits: int = 2) -> str:
    """A bound worked out from printed numbers, rounded outward so "at most" and "at least" stay true."""
    if math.isinf(x):
        return "infinity" if x > 0 else "-infinity"
    q = Decimal(1).scaleb(-digits)
    return str(Decimal(repr(float(x))).quantize(q, rounding=ROUND_CEILING if upper else ROUND_FLOOR))


def fmt_pair(bound: float, need: float, bound_is_upper: bool) -> tuple[str, str]:
    """The bound, rounded outward, and the value it is compared with, rounded to nearest with one more
    decimal. Decimals are added until the printed numbers stand in the same order as the real ones."""
    for extra in range(10):
        sb = fmt_bound(bound, bound_is_upper, 2 + extra)
        sn = f"{need:.{3 + extra}f}"
        if (Decimal(sb) < Decimal(sn)) if bound_is_upper else (Decimal(sb) > Decimal(sn)):
            break
    return sb, sn


# Shared wording --------------------------------------------------------------

CLOSING = "As printed, these numbers cannot all be correct."


def exact(x: Fraction) -> str:
    """Exact decimal text for a terminating fraction (every rounding bound is one)."""
    for k in range(0, 40):
        scaled = x * 10 ** k
        if scaled.denominator == 1:
            n = scaled.numerator
            sign = "-" if n < 0 else ""
            digits = str(abs(n)).rjust(k + 1, "0")
            if k == 0:
                return sign + digits
            return f"{sign}{digits[:-k]}.{digits[-k:]}"
    return fmt(x)


def iv_text(i: Interval) -> str:
    return f"[{exact(i.lo)}, {exact(i.hi)}]"


def num_text(p: Printed) -> str:
    """The printed number without brackets or markers (keeping a printed bound such as <)."""
    return f"{p.bound or ''}{p.value}"


def tails_text(tails: int) -> str:
    return "two-tailed" if tails == 2 else "one-tailed"


def dist_text(df: float) -> str:
    return "normal distribution" if df == math.inf else f"t distribution with {_fmt_df(df)} degrees of freedom"


def _fmt_df(df: float) -> str:
    return str(int(df)) if float(df).is_integer() else fmt(df)


def apart(bound: float, other: Fraction, bound_is_upper: bool) -> str:
    """The bound rounded outward, with decimals added until the rounded text stands
    strictly on the same side of `other` as the bound itself."""
    s = fmt_bound(bound, bound_is_upper)
    if math.isinf(bound):
        return s
    for digits in range(2, 17):
        s = fmt_bound(bound, bound_is_upper, digits)
        d = Fraction(Decimal(s))
        if (d < other) if bound_is_upper else (d > other):
            break
    return s

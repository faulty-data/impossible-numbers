"""Check 5: counts against percentages, and parts against totals.

1. Count against percentage. A percentage printed beside its count is the count
   divided by a denominator D. The table bounds D: at most the total of the sum
   group the count belongs to (along the stated base), else the N printed along
   that base, else the table's n for all rows; at least the sum of the group's
   parts when the categories cannot overlap and every part is shown, else at
   least the count itself (missing data can shrink the denominator to the valid
   answers). A flag is raised only when the percentage's whole rounding range
   misses every value count / D can take. Not tested when the notes say the
   percentages are weighted. When the notes say missing values were imputed, each
   whole-number count, total and N is read as a rounded average over the
   imputations (within one half of the printed number), and the rule is tested.
   With a stated row base and no total or N along the row, a count with no
   percentage beside it in a column whose whole label is Total (or All, Overall)
   is taken as the row's total when it equals the sum of the row's counts that
   have a percentage beside them; the lower end is then the count itself.

2. Parts against total. The parts of a sum group (counts or percentages) are
   added over their rounding ranges. An excess is flagged only when the table
   shows the categories cannot overlap; a shortfall only when it shows every
   category. A group with neither piece of evidence is not tested (counted as
   no_sum_evidence). With weighted or imputed data each count is read as rounded.

3. Counts rounded to a base. When the table's whole-number counts (at least three,
   one above zero) are all multiples of some g of 3 or more, the table is read as
   rounded to base g (to protect privacy, for example): each true count is a whole
   number within g - 1 of the printed one, and never below zero. Both rules then
   use these ranges wherever they use a count; percentages are read as before.

Every ambiguity goes the paper's way: anything unreadable or unexplained is
skipped and counted. All arithmetic is exact (fractions); no floats are used.
A bound worked out from counts is rounded outward, so every sentence is true.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from fractions import Fraction

from ..model import Cell, CellKey, Role, SumGroup, Table
from ..params import Params
from ..parse import Interval, Printed, interval, parse_printed
from .base import (
    BASE_UNCLEAR,
    CLOSING,
    IMPUTED,
    LOOSE_BASE,
    LOOSE_PCT_COLUMN,
    LOOSE_PCT_N_HEAD,
    LOOSENED,
    MISSING_CELL,
    N_UNKNOWN,
    NO_SUM_EVIDENCE,
    NO_BASE,
    NOT_A_SHARE,
    PERCENT_N_TOO_LARGE,
    WEIGHTED,
    CheckResult,
    CheckType,
    Flag,
    exact,
    iv_text,
    names_word,
    num_text,
    with_loosened,
)
from .binary_sd import _allowance, _is_n_row, _whole, allowance_text

_ZERO = Fraction(0)
_HUNDRED = Fraction(100)
_COUNT_ROLES = (Role.COUNT, Role.N)
_MISSING_LABEL = re.compile(
    r"missing|don['’]?t\s+know|do\s+not\s+know|refus|no\s+answer|no\s+response|non-?response|not\s+applicable"
    r"|unknown|not\s+(?:reported|stated|ascertained)|\b(?:DK|NA|N/A)\b"
    r"|not\s+(?:recorded|known|available|done|assessed)"
    r"|unavailable|declined|prefer\s+not"
    r"|not\s+(?:tested|measured|evaluable|evaluated|specified|collected|obtained|documented|determined)"
    r"|unclear|unspecified|indeterminate|no\s+data|no\s+information",
    re.IGNORECASE,
)


# Exact wording of worked-out bounds ------------------------------------------------

def _fixed(m: int, digits: int) -> str:
    sign = "-" if m < 0 else ""
    s = str(abs(m)).rjust(digits + 1, "0")
    return sign + (s if digits == 0 else f"{s[:-digits]}.{s[-digits:]}")


def _out(x: Fraction, upper: bool, digits: int = 2) -> str:
    """x rounded outward (up for an upper bound, down for a lower one), exactly."""
    scaled = x * 10 ** digits
    k = math.ceil(scaled) if upper else math.floor(scaled)
    return _fixed(k, digits)


def _apart(x: Fraction, other: Fraction, upper: bool) -> str:
    """x rounded outward, with decimals added until the text stands strictly on
    the same side of `other` as x itself."""
    s = _out(x, upper)
    for digits in range(2, 41):
        s = _out(x, upper, digits)
        d = Fraction(s)
        if (d < other) if upper else (d > other):
            break
    return s


# Reading cells ----------------------------------------------------------------------

class _Skip(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


@dataclass(frozen=True)
class _Read:
    cell: Cell
    printed: Printed
    iv: Interval

    @property
    def is_exact(self) -> bool:
        return self.iv.lo == self.iv.hi

    def value_text(self) -> str:
        """The value: the exact number, or its rounding range."""
        if self.is_exact:
            return exact(self.iv.lo)
        return f"value in {iv_text(self.iv)} after rounding"

    def line(self, name: str) -> str:
        where = f" (row {self.cell.row_label!r}, column {self.cell.col_label!r})"
        return f"{name} printed {self.cell.raw.strip()!r}{where}: {self.value_text()}."


def _read(cell: Cell | None, rounded: bool = False, base: int | None = None) -> _Read:
    """A count, N or percentage cell. Raises _Skip(MISSING_CELL) for a cell that is
    absent, cannot be read, is negative or carries a < or > bound. With `rounded`,
    a whole-number count is read as rounded (a rounded weighted count), not exact.
    With `base`, a whole-number count c is read as any whole number from
    max(0, c - (base - 1)) to c + (base - 1)."""
    if cell is None:
        raise _Skip(MISSING_CELL)
    p = parse_printed(cell.raw)
    if p.value is None or p.decimals is None or p.bound is not None or p.negative:
        raise _Skip(MISSING_CELL)
    if cell.role == Role.PERCENT:
        try:
            iv = interval(p, floor=_ZERO, ceiling=_HUNDRED)
        except ValueError:          # includes OutOfRange
            raise _Skip(MISSING_CELL) from None
        return _Read(cell, p, iv)
    if p.is_percent:                # a count printed with a percent sign
        raise _Skip(MISSING_CELL)
    if base is not None and p.value == p.value.to_integral_value():
        c = int(p.value)
        return _Read(cell, p, Interval(Fraction(max(0, c - (base - 1))), Fraction(c + base - 1)))
    if p.decimals == 0 and p.exponent == 0 and not rounded:
        v = Fraction(p.value)       # a whole number is exact
        return _Read(cell, p, Interval(v, v))
    try:
        iv = interval(p, floor=_ZERO)
    except ValueError:
        raise _Skip(MISSING_CELL) from None
    return _Read(cell, p, iv)


def _try_read(cell: Cell | None, base: int | None = None) -> _Read | None:
    try:
        return _read(cell, base=base)
    except _Skip:
        return None


def _whole_count(cell: Cell) -> int | None:
    """The cell as a whole-number count (zero included), else None."""
    p = parse_printed(cell.raw)
    if (p.value is None or p.bound is not None or p.is_percent or p.negative
            or p.value != p.value.to_integral_value()):
        return None
    return int(p.value)


def rounding_base(table: Table) -> int | None:
    """The base g the table's counts are rounded to, or None.

    Every COUNT or N cell that reads as a whole number (zero included) is taken. With
    at least three of them, at least one above zero, g is the greatest common divisor
    of those above zero; g is returned when it is 3 or more."""
    counts = [v for c in table.cells if c.role in _COUNT_ROLES
              if (v := _whole_count(c)) is not None]
    positive = [v for v in counts if v > 0]
    if len(counts) < 3 or not positive:
        return None
    g = math.gcd(*positive)
    return g if g >= 3 else None


def _base_line(base: int) -> str:
    return (f"All the table's whole-number counts are multiples of {base}, so they are read as "
            f"rounded to base {base}: each true count is a whole number within {base - 1} of "
            f"the printed one, and never below zero.")

# The whole label must name the total: Total, All, Overall, All patients, Total (n = 200).
# "Total cholesterol", "All-cause mortality", "Overall survival" and "Total events" are not totals.
_TOTAL_LABEL = re.compile(
    r"^\W*(?:total|all|overall)(?:\s+(?:participants|patients|subjects|individuals|cases|respondents|sample))?"
    r"\s*[,:]?\s*(?:\(?\s*n\s*=\s*[\d,]+\s*\)?)?\W*$", re.IGNORECASE)


# The check --------------------------------------------------------------------------

def check_counts(table: Table, params: Params) -> CheckResult:
    """Check 5. With the loosened rule, a table whose notes do not state the base of its percentages is
    also checked under a column base and under a row base, and a flag stands only when it holds under
    both. A table with such a flag is reported as checked under both bases: its flags are those both
    raise, and its relations tested are those tested under each. A table with none is reported exactly
    as under 1.2.1, its count-percentage relations skipped for `no_base`, so the medical protections
    (no test without a stated base) keep their skip reasons and their statuses."""
    out = _check_counts_by_base(table, params)
    if params.percent_of_whole_people:
        _lone_percentages(table, params, out)
    return out


def _check_counts_by_base(table: Table, params: Params) -> CheckResult:
    """Rules 1 to 3, with the both-bases reading of the loosened rule."""
    result = _check_counts(table, params)
    if not (params.percent_base_unstated_test_both and table.notes.percent_base is None):
        return result
    by_col = _check_counts(replace(table, notes=replace(table.notes, percent_base="column")), params)
    by_row = _check_counts(replace(table, notes=replace(table.notes, percent_base="row")), params)
    sig = lambda f: (f.direction, f.cells[0])  # noqa: E731
    under_row = {sig(f) for f in by_row.flags}
    have = {sig(f) for f in result.flags}       # raised without a base: they do not rest on the rule
    if not any(sig(f) in under_row and sig(f) not in have for f in by_col.flags):
        return result
    said = "The notes say percentages are of the column total."
    instead = ("The notes do not say whether percentages are of the row or of the column total; the arithmetic "
               "is shown under the column total, and the numbers fail under the row total too.")
    by_col.flags = [f if sig(f) in have else with_loosened(replace(f, trace=f.trace.replace(said, instead)), LOOSE_BASE)
                    for f in by_col.flags if sig(f) in under_row]
    by_col.tested = min(by_col.tested, by_row.tested)
    return by_col


def _check_counts(table: Table, params: Params) -> CheckResult:
    result = CheckResult(CheckType.COUNTS)
    base = rounding_base(table)
    pairs = list(dict.fromkeys(
        (c.row_label, c.col_label) for c in table.cells if c.role == Role.COUNT))
    for row, col in pairs:
        if table.get(row, col, Role.PERCENT) is None:
            continue              # a count without a percentage is not part of rule 1
        try:
            _count_vs_percent(table, result, row, col, base)
        except _Skip as s:
            result.skipped[s.reason] += 1
    for group in dict.fromkeys(table.sum_groups):
        if not (group.exhaustive or group.exclusive):
            result.skipped[NO_SUM_EVIDENCE] += 1     # no evidence: this relation is not tested
            continue
        try:
            _parts_vs_total(table, result, group, base)
        except _Skip as s:
            result.skipped[s.reason] += 1
    return result


# Rule 1 -----------------------------------------------------------------------------

def _along(base: str, row: str, col: str, k: CellKey) -> bool:
    return k.col == col if base == "column" else k.row == row


def _label(base: str, k: CellKey) -> str:
    """The label that names a part's category: its row for a column base, its column for a row base."""
    return k.row if base == "column" else k.col


def _count_vs_percent(table: Table, result: CheckResult, row: str, col: str,
                      rbase: int | None) -> None:
    notes = table.notes
    base = notes.percent_base
    if base is None:
        raise _Skip(NO_BASE)
    if notes.weighted is True:
        raise _Skip(WEIGHTED)
    imputed = notes.imputed is True

    def rd(cell: Cell | None) -> _Read:
        return _read(cell, rounded=imputed, base=rbase)

    def _try_rd(cell: Cell | None) -> _Read | None:
        try:
            return rd(cell)
        except _Skip:
            return None

    count = rd(table.get(row, col, Role.COUNT))
    pct = _read(table.get(row, col, Role.PERCENT))
    key = CellKey(row, col, Role.COUNT)

    lines = [f"Row {row!r}, column {col!r}.",
             f"The notes say percentages are of the {base} total."]
    if rbase is not None:
        lines.append(_base_line(rbase))
    if imputed:
        lines.append("The notes say missing values were imputed, so each count is read as a "
                     "rounded average over the imputations.")
    lines += [count.line("Count"), pct.line("Percentage")]
    used: list[Cell] = []

    # The groups that hold the count along the base, then every group above them.
    def along_groups(member: CellKey) -> list[SumGroup]:
        return [g for g in table.sum_groups
                if member in g.parts and g.total.role in _COUNT_ROLES
                and all(_along(base, row, col, k) for k in (*g.parts, g.total))
                and table.get(*g.total) is not None]

    inner = along_groups(key)
    chain: list[SumGroup] = []
    todo, seen = list(inner), set()
    while todo:
        g = todo.pop(0)
        if g in seen:
            continue
        seen.add(g)
        chain.append(g)
        todo.extend(along_groups(g.total))

    # Denominator, upper end: the largest any reading allows.
    highs: list[Fraction] = []
    for t_key in dict.fromkeys(g.total for g in chain):
        total = rd(table.get(*t_key))
        used.append(total.cell)
        lines.append(total.line("Total"))
        highs.append(total.iv.hi)
    for c in table.cells:
        if c.role == Role.N and _along(base, row, col, c.key) and c.key not in {u.key for u in used}:
            r = rd(c)
            used.append(r.cell)
            lines.append(r.line("N"))
            highs.append(r.iv.hi)
    if not highs and base == "row" and not imputed and rbase is None:
        # Row percentages with no total and no N along the row: a count standing alone in a column
        # whose whole label is Total (All, Overall), with no percentage beside it, is the row's
        # total when it equals the sum of the row's counts that have a percentage beside them
        # (two at least). Anything else is left as it was: no base.
        mates = [c for c in table.cells
                 if c.role == Role.COUNT and c.row_label == row
                 and table.get(c.row_label, c.col_label, Role.PERCENT) is not None]
        vals = [_whole_count(c) for c in mates]
        if len(mates) >= 2 and all(v is not None for v in vals):
            for c in table.cells:
                if (c.role == Role.COUNT and c.row_label == row and _TOTAL_LABEL.search(c.col_label)
                        and table.get(c.row_label, c.col_label, Role.PERCENT) is None
                        and _whole_count(c) == sum(v for v in vals if v is not None)):
                    r = rd(c)
                    used.append(r.cell)
                    lines.append(r.line("Total") + " It equals the sum of the row's counts, and the "
                                 "notes say percentages are of the row total.")
                    highs.append(r.iv.hi)
                    break
    if notes.n is not None and notes.n_scope == "all_rows":
        if rbase is None:
            lines.append(f"The notes give n = {notes.n} for all rows.")
            highs.append(Fraction(notes.n))
        else:
            lines.append(f"The notes give n = {notes.n} for all rows, read as rounded too: "
                         f"at most {notes.n + rbase - 1}.")
            highs.append(Fraction(notes.n + rbase - 1))
    if not highs:
        raise _Skip(NO_BASE)
    d_hi: Fraction | None = max(highs)
    lines.append(f"The denominator is at most {exact(d_hi)}, the largest of these.")

    # Denominator, lower end: from the innermost groups that hold the count.
    d_lo: Fraction | None = None
    parts_known = bool(inner)
    for g in inner:
        kept = [k for k in g.parts if k == key or not _MISSING_LABEL.search(_label(base, k))]
        left_out = [k for k in g.parts if k not in kept]
        parts = [_try_rd(table.get(*k)) if k.role == Role.COUNT else None for k in kept]
        if g.exclusive and all(p is not None for p in parts):
            s = sum((p.iv.lo for p in parts if p is not None), _ZERO)
            labels = ", ".join(f"{p.cell.row_label!r} {p.cell.raw.strip()}"
                               for p in parts if p is not None)
            how = "" if all(p is not None and p.is_exact for p in parts) else "at least "
            lines.append(f"The table shows these categories cannot overlap, and its parts "
                         f"({labels}) add up to {how}{exact(s)}.")
            if left_out:
                names = ", ".join(repr(_label(base, k)) for k in left_out)
                lines.append(f"Missing-answer categories ({names}) are left out of this sum, "
                             f"since percentages may be of valid answers only.")
            used.extend(p.cell for p in parts if p is not None and p.cell.key != key)
            d_lo = s if d_lo is None else min(d_lo, s)
        else:
            parts_known = False
    assert d_hi is not None
    if not parts_known:
        d_lo = None
    if d_lo is not None:
        if d_lo > d_hi:           # parts and total disagree: allow every value between them
            d_lo, d_hi = d_hi, d_lo
            lines.append(f"The parts and the total disagree, so any denominator between "
                         f"{exact(d_lo)} and {exact(d_hi)} is allowed.")
        else:
            lines.append(f"The denominator is at least {exact(d_lo)}, the sum of the parts.")
    else:
        lines.append("The denominator is at least the count itself.")
    if d_hi == 0 or count.iv.lo > d_hi:
        raise _Skip(NO_BASE)      # no denominator the table gives can hold this count
    if d_lo == 0:
        d_lo = None               # no upper limit can be worked out

    # The test.
    result.tested += 1
    lower = _HUNDRED * count.iv.lo / d_hi
    upper = _HUNDRED * count.iv.hi / d_lo if d_lo is not None else None
    too_small = pct.iv.hi < lower
    too_large = upper is not None and pct.iv.lo > upper
    if not (too_small or too_large):
        return

    s_pct = num_text(pct.printed) + "%"
    c_lo = exact(count.iv.lo) if count.is_exact else f"a count of at least {exact(count.iv.lo)}"
    c_hi = exact(count.iv.hi) if count.is_exact else f"a count of at most {exact(count.iv.hi)}"
    if too_large:
        assert upper is not None and d_lo is not None
        b = _apart(upper, pct.iv.lo, True)
        arithmetic = (f"{c_hi} out of at least {exact(d_lo)} is at most {b}%; "
                      f"printed {s_pct} is at least {exact(pct.iv.lo)}% after rounding.")
    else:
        b = _apart(lower, pct.iv.hi, False)
        arithmetic = (f"{c_lo} out of at most {exact(d_hi)} is at least {b}%; "
                      f"printed {s_pct} is at most {exact(pct.iv.hi)}% after rounding.")
    if upper is not None:
        lo_t = b if too_small else _out(lower, False)
        hi_t = b if too_large else _out(upper, True)
        lines.append(f"Over these ranges the count is between {lo_t}% and {hi_t}% of the "
                     f"denominator; the printed percentage lies in {iv_text(pct.iv)}.")
    else:
        lines.append(f"Over these ranges the count is at least {b}% of the denominator; "
                     f"the printed percentage lies in {iv_text(pct.iv)}.")
    lines.append(CLOSING)
    cells = [count.cell, pct.cell, *used]
    keys = tuple(dict.fromkeys(c.key for c in cells))
    result.flags.append(Flag(CheckType.COUNTS, table.paper_id, table.table_id, keys,
                             arithmetic, " ".join(lines), None))


# Rule 2 -----------------------------------------------------------------------------

def _parts_vs_total(table: Table, result: CheckResult, group: SumGroup,
                    g: int | None) -> None:
    keys = (*group.parts, group.total)
    roles = {k.role for k in keys}
    if not (roles <= set(_COUNT_ROLES) or roles == {Role.PERCENT}):
        return                    # not counts or percentages: not this check's relation
    weighted = table.notes.weighted is True
    imputed = table.notes.imputed is True
    is_pct = Role.PERCENT in roles
    g_used = None if is_pct else g
    rounded = weighted or imputed
    parts = [_read(table.get(*k), rounded=rounded, base=g_used) for k in group.parts]
    total = _read(table.get(*group.total), rounded=rounded, base=g_used)
    s = Interval(sum((p.iv.lo for p in parts), _ZERO), sum((p.iv.hi for p in parts), _ZERO))

    result.tested += 1
    excess = group.exclusive and s.lo > total.iv.hi
    short = group.exhaustive and s.hi < total.iv.lo
    if not (excess or short):
        return

    unit = "%" if is_pct else ""
    texts = [num_text(p.printed) + unit for p in parts]
    joined = texts[0] if len(texts) == 1 else f"{', '.join(texts[:-1])} and {texts[-1]}"
    all_exact = all(p.is_exact for p in parts)
    t_text = num_text(total.printed) + unit
    if excess:
        if all_exact:
            sum_part = f"the printed parts {' + '.join(texts)} = {exact(s.lo)}{unit}"
        else:
            sum_part = f"the printed parts {joined} add up to at least {exact(s.lo)}{unit} after rounding"
        if total.is_exact:
            tot_part = f"more than the printed total {t_text}"
        else:
            tot_part = f"the printed total {t_text} is at most {exact(total.iv.hi)}{unit} after rounding"
        evidence = ("The table shows the categories cannot overlap, so the parts cannot add up "
                    "to more than the total.")
    else:
        if all_exact:
            sum_part = f"the printed parts {' + '.join(texts)} = {exact(s.hi)}{unit}"
        else:
            sum_part = f"the printed parts {joined} add up to at most {exact(s.hi)}{unit} after rounding"
        if total.is_exact:
            tot_part = f"less than the printed total {t_text}"
        else:
            tot_part = f"the printed total {t_text} is at least {exact(total.iv.lo)}{unit} after rounding"
        evidence = ("The table shows every category, so the parts cannot add up to less "
                    "than the total.")
    joiner = ", " if total.is_exact else "; "
    arithmetic = f"{sum_part}{joiner}{tot_part}."

    lines = [f"Parts against total in {'percentages' if is_pct else 'counts'}."]
    if g_used is not None:
        lines.append(_base_line(g_used))
    elif weighted and not is_pct:
        lines.append("The notes say the data are weighted, so each count is read as a rounded "
                     "weighted count.")
    elif imputed and not is_pct:
        lines.append("The notes say missing values were imputed, so each count is read as a "
                     "rounded average over the imputations.")
    lines += [p.line("Part") for p in parts]
    lines.append(total.line("Total"))
    s_text = exact(s.lo) if s.lo == s.hi else f"between {exact(s.lo)} and {exact(s.hi)}"
    t_iv = (f"the total is {exact(total.iv.lo)}" if total.is_exact
            else f"the total lies in {iv_text(total.iv)}")
    over = "" if all_exact and total.is_exact else "Over their rounding ranges the parts add up to "
    lines.append(f"{over or 'The parts add up to '}{s_text}; {t_iv}.")
    lines.append(evidence)
    lines.append(CLOSING)
    cells = tuple(dict.fromkeys([*(p.cell.key for p in parts), total.cell.key]))
    result.flags.append(Flag(CheckType.COUNTS, table.paper_id, table.table_id, cells,
                             arithmetic, " ".join(lines), None))


# Rule B: a percentage that is no whole number of people ---------------------------------------
# (design note possible-values). A percentage printed without its count is 100 × k / D for a
# whole number k of the D people in its group.

_NOT_SHARE_ROLES = frozenset({Role.MEAN, Role.SD, Role.SE, Role.COEF, Role.T, Role.P, Role.CI_LOW,
                              Role.CI_HIGH, Role.PAREN})
_NOT_SHARE_WORDS = ("mean", "average", "median", "change", "rate", "rates", "score", "scores", "correct",
                    "accuracy", "time", "variance", "explained", "reduction", "increase", "decrease", "growth",
                    "ratio", "index", "per", "coefficient", "efficiency", "probability", "predicted", "adjusted",
                    "estimated", "weighted", "standardized", "standardised", "cumulative", "survival", "marginal")
_PART_WORDS = ("among", "subsample", "valid", "conditional", "only")
_PART_PHRASES = ("of those", "of whom", "of which", "if any")


def _not_a_share(table: Table, row: str, col: str) -> bool:
    """Item 13: the percentage may be a model's estimate, a rate or an average, not a share of people."""
    if table.kind == "regression":
        return True
    if any(table.get(row, col, role) is not None for role in _NOT_SHARE_ROLES):
        return True
    return names_word(row, *_NOT_SHARE_WORDS) or names_word(col, *_NOT_SHARE_WORDS)


def _lone(table: Table, row: str, col: str) -> bool:
    """Items 12 and 13: a percentage with no count beside it that may be a share of people."""
    return table.get(row, col, Role.COUNT) is None and not _not_a_share(table, row, col)


def _row_may_add_to_100(table: Table, row: str) -> tuple[bool, Interval | None]:
    """Item 16: (True, sum) when the row's lone percentages (two at least) can add up to 100 over their
    rounding ranges, or cannot all be read; (False, sum) when they cannot add up to 100."""
    cols = list(dict.fromkeys(c.col_label for c in table.cells
                              if c.role == Role.PERCENT and c.row_label == row and _lone(table, row, c.col_label)))
    if len(cols) < 2:
        return True, None
    reads = [_try_read(table.get(row, c, Role.PERCENT)) for c in cols]
    if any(r is None for r in reads):
        return True, None
    s = Interval(sum((r.iv.lo for r in reads if r is not None), _ZERO),
                 sum((r.iv.hi for r in reads if r is not None), _ZERO))
    return s.contains(_HUNDRED), s


def _pct_rounded(k: int, d: int, digits: int) -> str:
    """100 × k / d rounded to `digits` decimals; a value exactly halfway gives both results."""
    x = _HUNDRED * k / d
    scaled = x * 10 ** digits
    low = math.floor(scaled)
    rest = scaled - low
    if rest < Fraction(1, 2):
        return _fixed(low, digits)
    if rest > Fraction(1, 2):
        return _fixed(low + 1, digits)
    return f"{_fixed(low, digits)} or {_fixed(low + 1, digits)}"


def _lone_percentages(table: Table, params: Params, result: CheckResult) -> None:
    """Rule B, added to the result of rules 1 to 3. Reads the notes as printed."""
    keys = list(dict.fromkeys((c.row_label, c.col_label) for c in table.cells if c.role == Role.PERCENT))
    for row, col in keys:
        if table.get(row, col, Role.COUNT) is not None:
            continue              # a percentage with its count belongs to rule 1
        try:
            _lone_percentage(table, params, result, row, col)
        except _Skip as s:
            result.skipped[s.reason] += 1


def _lone_percentage(table: Table, params: Params, result: CheckResult, row: str, col: str) -> None:
    notes = table.notes
    loose: set[str] = set()

    # 13 to 15. What the percentage is, the notes, and whether it is of the whole group.
    if _not_a_share(table, row, col):
        raise _Skip(NOT_A_SHARE)
    if notes.weighted is True:
        raise _Skip(WEIGHTED)
    if notes.imputed is True:
        raise _Skip(IMPUTED)
    low = row.lower()
    if names_word(row, *_PART_WORDS) or any(ph in low for ph in _PART_PHRASES):
        raise _Skip(BASE_UNCLEAR)  # the percentage may be of a part of the group
    if rounding_base(table) is not None:
        raise _Skip(BASE_UNCLEAR)  # the group sizes are rounded

    # 16. The base.
    if notes.percent_base == "column":
        base_line = ("The notes say percentages are of the column total, so the percentage is a share of "
                     "its column's group.")
    elif notes.percent_base is None and params.percent_base_unstated_test_both:
        may, s = _row_may_add_to_100(table, row)
        if may or s is None:
            raise _Skip(NO_BASE)
        loose.add(LOOSE_PCT_COLUMN)
        base_line = (f"The notes do not say what the percentages are of. The row's percentages without a "
                     f"count add up to between {exact(s.lo)}% and {exact(s.hi)}% after rounding, not 100%, so "
                     f"each is read as a share of its own column's group (a loosened rule).")
    else:
        raise _Skip(NO_BASE)

    # 17. The percentage.
    pct = _read(table.get(row, col, Role.PERCENT))
    if pct.printed.exponent != 0:
        raise _Skip(MISSING_CELL)
    assert pct.printed.decimals is not None
    digits = pct.printed.decimals

    # 18. The group size.
    used: list[Cell] = []
    own = table.get(row, col, Role.N)
    heads = [c for c in table.cells if c.col_label == col and c.role == Role.N and _is_n_row(c.row_label)]
    if own is not None:
        n = _whole(own)
        if n is None:
            raise _Skip(N_UNKNOWN)
        used = [own]
        n_line = f"N printed {own.raw.strip()!r} at the same row and column: n = {n}."
    elif heads and (notes.n_scope == "all_rows"
                    or (notes.n_scope is None and params.percent_n_from_column_head)):
        sizes = {_whole(c) for c in heads}
        if len(sizes) != 1 or None in sizes:
            raise _Skip(N_UNKNOWN)
        n = sizes.pop()
        assert n is not None
        used = heads
        printed = ", ".join(f"{c.raw.strip()!r} (row {c.row_label!r})" for c in heads)
        if notes.n_scope == "all_rows":
            n_line = (f"N printed {printed} for the column, and the notes say the sample size applies to "
                      f"all rows: n = {n}.")
        else:
            loose.add(LOOSE_PCT_N_HEAD)
            n_line = (f"N printed {printed} for the column. The notes do not say that the sample size applies "
                      f"to all rows; the size printed for the column is used (a loosened rule): n = {n}.")
    elif (notes.n is not None and notes.n_scope == "all_rows"
          and not any(c.role == Role.N for c in table.cells)
          and len({c.col_label for c in table.cells if c.role == Role.PERCENT}) == 1):
        n = notes.n
        n_line = f"The notes give n = {n} for all rows, and only one column of the table prints percentages."
    else:
        raise _Skip(N_UNKNOWN)

    # 19, 20. The group sizes tried; too many people to tell percentages apart.
    d_lo = max(1, n - math.floor(n * _allowance(params)))
    if n >= 10 ** (digits + 2):
        raise _Skip(PERCENT_N_TOO_LARGE)

    # 21. The test.
    result.tested += 1
    lo, hi = pct.iv.lo, pct.iv.hi
    for d in range(d_lo, n + 1):
        if math.ceil(lo * d / _HUNDRED) <= math.floor(hi * d / _HUNDRED):
            return

    s_pct = num_text(pct.printed) + "%"
    out_of = f"out of {n}" if d_lo == n else f"out of any group size from {d_lo} to {n}"
    arithmetic = (f"no whole number of people {out_of} gives {s_pct}, which lies between {exact(lo)}% and "
                  f"{exact(hi)}% after rounding.")
    if d_lo < n:
        size_line = (f"Up to {allowance_text(params)}% of the answers may be missing, so every group size "
                     f"from {d_lo} to {n} is tried.")
    else:
        size_line = (f"Up to {allowance_text(params)}% of the answers may be missing; for {n} people that "
                     f"leaves only the group size {n}, which is tried.")
    k_below = math.floor(lo * n / _HUNDRED)
    near = (f"{k_below}/{n}, which rounds to {_pct_rounded(k_below, n, digits)}%, and {k_below + 1}/{n}, "
            f"which rounds to {_pct_rounded(k_below + 1, n, digits)}%")
    which = f"With {n} people" if d_lo == n else f"With {n} people, the largest size tried,"
    lines = [f"Row {row!r}, column {col!r}.", base_line, pct.line("Percentage"), n_line, size_line,
             "A share of a group of D people is 100 × k / D for a whole number k of them; for no group size "
             "tried does a whole k give a value within the printed percentage's rounding range.",
             f"{which} the nearest possible percentages are {near}.",
             CLOSING]
    cells = tuple(dict.fromkeys([pct.cell.key, *(c.key for c in used)]))
    result.flags.append(Flag(CheckType.COUNTS, table.paper_id, table.table_id, cells, arithmetic,
                             " ".join(lines), None, loosened=tuple(m for m in LOOSENED if m in loose)))

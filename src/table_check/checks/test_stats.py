"""Check 2: printed t statistics, p-values and confidence intervals against the
printed coefficient and standard error.

Three relations are tested for each (row, column):
1. the printed t against coefficient ÷ standard error;
2. the printed p against |t| (from coefficient and standard error, or else the printed t);
3. a printed confidence interval against the coefficient and standard error.

A flag is raised only when the printed numbers cannot all be correct under every
reading the table's notes allow, across the full rounding range of every printed
number. Anything ambiguous is skipped and counted.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from ..model import Cell, CellKey, Role, Table, resolve_paren_roles
from ..params import Params
from ..parse import Interval, Printed, interval, parse_printed
from .base import (
    ANCILLARY_ROW,
    CI_METHOD,
    DIST_UNKNOWN_UNDER,
    INFERENCE_OTHER,
    LOOSE_WALD,
    MISSING_CELL,
    SCALE_UNSTATED,
    SQUARED_STAT,
    TRANSFORMED,
    CheckResult,
    CLOSING,
    CheckType,
    Flag,
    abs_ratio_bounds,
    apart,
    crit,
    dist_text,
    exact,
    fmt_bound,
    fmt_pair,
    is_ancillary_row,
    is_transformed,
    iv_text,
    num_text,
    p_from_t,
    readings,
    scale_doubtful,
    significance_line,
    tails_text,
)

_ROLES = (Role.COEF, Role.T, Role.P, Role.CI_LOW, Role.CI_HIGH)
_ZERO = Fraction(0)
_ONE = Fraction(1)
_TWO = Fraction(2)
_CI_METHODS = ("wald", "normal", "t")


# Formatting helpers --------------------------------------------------------

def _abs_iv(i: Interval) -> tuple[Fraction, Fraction]:
    lo = _ZERO if i.lo <= 0 <= i.hi else min(abs(i.lo), abs(i.hi))
    return lo, max(abs(i.lo), abs(i.hi))


def _signed(p: Printed) -> str:
    """The printed number as written, with |...| when it is negative."""
    n = num_text(p)
    return f"|{n}|" if p.negative else n


def _after(p: Printed) -> str:
    """" after rounding" for a printed value; nothing for a printed bound such as <.001."""
    return "" if p.bound else " after rounding"


def _paren(p: Printed) -> str:
    """The printed number, bracketed when negative so it reads cleanly after a minus sign."""
    n = num_text(p)
    return f"({n})" if p.negative else n


def _pct(level: float) -> str:
    return f"{level * 100:.10g}%"


# Reading cells -------------------------------------------------------------

class _Unusable(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


@dataclass(frozen=True)
class _Read:
    cell: Cell
    printed: Printed
    iv: Interval


def _read(cell: Cell, floor: Fraction | None = None, ceiling: Fraction | None = None) -> _Read:
    p = parse_printed(cell.raw)
    try:
        iv = interval(p, floor=floor, ceiling=ceiling)
    except ValueError:  # includes OutOfRange
        raise _Unusable(MISSING_CELL) from None
    return _Read(cell, p, iv)


def _read_se(cell: Cell) -> _Read:
    r = _read(cell, floor=_ZERO)
    if r.iv.hi <= 0:
        raise _Unusable(MISSING_CELL)
    return r


@dataclass(frozen=True)
class _Src:
    """A source of |t|: coefficient and standard error, or a printed statistic."""
    cells: tuple[Cell, ...]
    t_lo: float
    t_hi: float
    text: str        # how |t| is formed, for the sentence
    lines: tuple[str, ...]


def _cell_line(name: str, r: _Read) -> str:
    return f"{name} printed {r.cell.raw.strip()!r}: value in {iv_text(r.iv)} after rounding."


def _coef_se_src(coef: _Read, se: _Read) -> _Src:
    t_lo, t_hi = abs_ratio_bounds(coef.iv, se.iv)
    return _Src((coef.cell, se.cell), t_lo, t_hi,
                f"{_signed(coef.printed)} ÷ {num_text(se.printed)}",
                (_cell_line("Coefficient", coef), _cell_line("Standard error", se),
                 f"|t| = |coefficient| ÷ standard error lies in "
                 f"[{fmt_bound(t_lo, False)}, {fmt_bound(t_hi, True)}]."))


def _t_src(t: _Read) -> _Src:
    lo, hi = _abs_iv(t.iv)
    return _Src((t.cell,), float(lo), float(hi), f"|{num_text(t.printed)}|",
                (_cell_line("Test statistic", t),
                 f"|t| lies in [{exact(lo)}, {exact(hi)}]."))


# The check ----------------------------------------------------------------

def check_test_stats(table: Table, params: Params) -> CheckResult:
    table = resolve_paren_roles(table)
    notes = table.notes
    result = CheckResult(CheckType.TEST_STAT)

    pairs = list(dict.fromkeys((c.row_label, c.col_label) for c in table.cells if c.role in _ROLES))
    if not pairs:
        return result
    if notes.inference not in (None, "wald"):
        result.skipped[INFERENCE_OTHER] += sum(
            1 for r, c in pairs
            if table.get(r, c, Role.COEF) is not None or table.get(r, c, Role.T) is not None)
        return result

    for row, col in pairs:
        if is_ancillary_row(row):
            result.skipped[ANCILLARY_ROW] += 1
            continue
        _Pair(table, params, result, row, col).run()
    return result


class _Pair:
    def __init__(self, table: Table, params: Params, result: CheckResult, row: str, col: str) -> None:
        self.table, self.params, self.result = table, params, result
        self.notes = table.notes
        self.row, self.col = row, col
        self.eps = params.eps
        self.rd = readings(self.notes, col)
        self.line = significance_line(self.notes, params)
        self.transformed = is_transformed(self.notes, col)
        self.doubtful = scale_doubtful(table, col)
        g = lambda role: table.get(row, col, role)  # noqa: E731
        self.coef, self.se, self.t, self.p = g(Role.COEF), g(Role.SE), g(Role.T), g(Role.P)
        self.ci_lo, self.ci_hi = g(Role.CI_LOW), g(Role.CI_HIGH)
        self.t_is_squared = False

    # -- helpers --
    def _where(self) -> str:
        return f"Row {self.row!r}, column {self.col!r}."

    def _flag(self, cells: tuple[Cell, ...], direction, crosses: bool, arithmetic: str,
              lines: list[str], loosened: tuple[str, ...] = ()) -> None:
        keys: tuple[CellKey, ...] = tuple(c.key for c in cells)
        trace = " ".join([self._where(), *lines, CLOSING])
        self.result.flags.append(Flag(CheckType.TEST_STAT, self.table.paper_id, self.table.table_id,
                                      keys, arithmetic, trace, direction, crosses, loosened))

    def _coef_se(self) -> tuple[_Read, _Read]:
        """Coefficient and standard error for a relation that needs |t| from them."""
        if self.transformed:
            raise _Unusable(TRANSFORMED)
        if self.doubtful:
            raise _Unusable(SCALE_UNSTATED)
        return _read(self.coef), _read_se(self.se)

    def run(self) -> None:
        self._rel_t()
        self._rel_p()
        self._rel_ci()

    # -- relation 1: t against coefficient / SE --
    def _rel_t(self) -> None:
        if self.coef is None or self.se is None or self.t is None:
            return
        try:
            coef, se = self._coef_se()
            t = _read(self.t)
        except _Unusable as u:
            self.result.skipped[u.reason] += 1
            return
        src = _coef_se_src(coef, se)
        pr_lo, pr_hi = _abs_iv(t.iv)
        self.result.tested += 1
        eps = self.eps
        if float(pr_lo) <= src.t_hi + eps and float(pr_hi) >= src.t_lo - eps:
            return
        # A squared statistic (Wald chi-square or F) is not a t.
        if float(pr_lo) <= src.t_hi ** 2 + eps and float(pr_hi) >= src.t_lo ** 2 - eps:
            self.result.tested -= 1
            self.result.skipped[SQUARED_STAT] += 1
            self.t_is_squared = True
            return
        cells = (self.coef, self.se, self.t)
        lines = [_cell_line("Coefficient", coef), _cell_line("Standard error", se),
                 _cell_line("Test statistic", t), src.lines[-1]]
        if pr_lo > src.t_hi:
            s_pr, s_b = exact(pr_lo), apart(src.t_hi, pr_lo, True)
            arithmetic = (f"printed |t| {num_text(t.printed)} is at least {s_pr} after rounding; "
                          f"{src.text} is at most {s_b} after rounding.")
            lines.append(f"The smallest |t| the printed statistic allows is {s_pr}; "
                         f"the largest the coefficient and standard error allow is {s_b}.")
            self._flag(cells, "over", False, arithmetic, lines)
        else:
            s_pr, s_b = exact(pr_hi), apart(src.t_lo, pr_hi, False)
            arithmetic = (f"printed |t| {num_text(t.printed)} is at most {s_pr} after rounding; "
                          f"{src.text} is at least {s_b} after rounding.")
            lines.append(f"The largest |t| the printed statistic allows is {s_pr}; "
                         f"the smallest the coefficient and standard error allow is {s_b}.")
            self._flag(cells, "under", False, arithmetic, lines)

    # -- relation 2: p against |t| --
    def _source(self) -> _Src | None:
        reason = None
        if self.coef is not None and self.se is not None:
            try:
                coef, se = self._coef_se()
                return _coef_se_src(coef, se)
            except _Unusable as u:
                reason = u.reason
        if self.t is not None and not self.t_is_squared:
            try:
                return _t_src(_read(self.t))
            except _Unusable as u:
                reason = u.reason
        if reason is not None:
            raise _Unusable(reason)
        return None

    def _rel_p(self) -> None:
        if self.p is None:
            return
        try:
            src = self._source()
            if src is None:
                return
            p = _read(self.p, floor=_ZERO, ceiling=_ONE)
        except _Unusable as u:
            self.result.skipped[u.reason] += 1
            return
        rd, eps, line = self.rd, self.eps, self.line
        p_lo, p_hi = float(p.iv.lo), float(p.iv.hi)
        cells = (*src.cells, self.p)
        base_lines = [*src.lines, _cell_line("p-value", p)]
        self.result.tested += 1

        # Overstatement: printed p smaller than any p the numbers allow.
        p_min = p_from_t(src.t_hi, rd.tails_over, rd.df_over)
        if p_hi < p_min - eps:
            reading = f"{tails_text(rd.tails_over)}, {dist_text(rd.df_over)}"
            s_t = fmt_bound(src.t_hi, True)
            s_p = apart(p_min, p.iv.hi, False)
            crosses = line is not None and p_hi < line - eps and p_min > line + eps
            arithmetic = (f"printed p {num_text(p.printed)} is at most {exact(p.iv.hi)}{_after(p.printed)}; "
                          f"{src.text} is at most {s_t} after rounding, which gives p of at least "
                          f"{s_p} ({reading}).")
            lines = base_lines + [
                f"Reading used, the most lenient the notes allow for this direction: {reading}.",
                f"The smallest p the printed numbers allow is {s_p}; the printed p is at most "
                f"{exact(p.iv.hi)}."]
            self._flag(cells, "over", crosses, arithmetic, lines)

        # Understatement: printed p larger than any p the numbers allow.
        if rd.df_under is None:
            self.result.skipped[DIST_UNKNOWN_UNDER] += 1
            return
        p_max = p_from_t(src.t_lo, rd.tails_under, rd.df_under)
        if p_lo > p_max + eps:
            reading = f"{tails_text(rd.tails_under)}, {dist_text(rd.df_under)}"
            s_t = fmt_bound(src.t_lo, False)
            s_p = apart(p_max, p.iv.lo, True)
            crosses = line is not None and p_lo > line + eps and p_max < line - eps
            arithmetic = (f"printed p {num_text(p.printed)} is at least {exact(p.iv.lo)}{_after(p.printed)}; "
                          f"{src.text} is at least {s_t} after rounding, which gives p of at most "
                          f"{s_p} ({reading}).")
            lines = base_lines + [
                f"Reading used, the most lenient the notes allow for this direction: {reading}.",
                f"The largest p the printed numbers allow is {s_p}; the printed p is at least "
                f"{exact(p.iv.lo)}."]
            self._flag(cells, "under", crosses, arithmetic, lines)

    # -- relation 3: confidence interval against coefficient / SE --
    def _ci_dfs(self) -> tuple[float, float | None]:
        """Degrees of freedom for the too-narrow and too-wide tests, the lenient one each way."""
        method = self.notes.ci_method
        if method == "normal":
            return math.inf, math.inf
        if method == "t":
            df = self.notes.df.get(self.col, self.notes.df.get("*"))
            return (math.inf, None) if df is None else (float(df), float(df))
        return self.rd.df_over, self.rd.df_under

    def _rel_ci(self) -> None:
        if None in (self.ci_lo, self.ci_hi, self.coef, self.se):
            return
        notes = self.notes
        method = notes.ci_method
        if method is None and self.params.assume_wald_ci:
            method = "wald"           # the protocol reads an unstated method as Wald
        if notes.ci_level is None or method not in _CI_METHODS:
            self.result.skipped[CI_METHOD] += 1
            return
        try:
            coef, se = self._coef_se()
            lo, hi = _read(self.ci_lo), _read(self.ci_hi)
        except _Unusable as u:
            self.result.skipped[u.reason] += 1
            return
        if hi.iv.hi < lo.iv.lo:   # the printed bounds are in the wrong order
            self.result.skipped[MISSING_CELL] += 1
            return
        self.result.tested += 1
        loose = (LOOSE_WALD,) if notes.ci_method is None else ()
        cells = (self.coef, self.se, self.ci_lo, self.ci_hi)
        level = notes.ci_level
        base_lines = [_cell_line("Coefficient", coef), _cell_line("Standard error", se),
                      _cell_line("Lower confidence limit", lo), _cell_line("Upper confidence limit", hi)]
        l_txt, u_txt = num_text(lo.printed), num_text(hi.printed)

        # (a) midpoint against the coefficient.
        mid = Interval((lo.iv.lo + hi.iv.lo) / _TWO, (lo.iv.hi + hi.iv.hi) / _TWO)
        if not mid.intersects(coef.iv):
            arithmetic = (f"the midpoint ({l_txt} + {u_txt}) ÷ 2 lies in {iv_text(mid)} after rounding; "
                          f"the printed coefficient {num_text(coef.printed)} lies in {iv_text(coef.iv)}.")
            lines = base_lines + [f"The midpoint of the interval lies in {iv_text(mid)}, which does not "
                                  f"meet the coefficient's range {iv_text(coef.iv)}."]
            self._flag(cells, None, False, arithmetic, lines, loose)

        # (b) half-width over the standard error.
        half = Interval(max((hi.iv.lo - lo.iv.hi) / _TWO, _ZERO), (hi.iv.hi - lo.iv.lo) / _TWO)
        r_lo, r_hi = abs_ratio_bounds(half, se.iv)
        hw_text = f"({u_txt} − {_paren(lo.printed)}) ÷ 2 ÷ {num_text(se.printed)}"
        ratio_line = (f"Half-width ÷ standard error lies in "
                      f"[{fmt_bound(r_lo, False)}, {fmt_bound(r_hi, True)}].")
        df_over, df_under = self._ci_dfs()
        eps = self.eps
        c = crit(1 - level, 2, df_over)
        if r_hi < c - eps:
            reading = dist_text(df_over)
            s_r, s_c = fmt_pair(r_hi, c, True)
            arithmetic = (f"{hw_text} is at most {s_r} after rounding; a {_pct(level)} interval "
                          f"({reading}) needs about {s_c}.")
            lines = base_lines + [
                ratio_line,
                f"Reading used, the most lenient the notes allow for this direction: {reading}.",
                f"A {_pct(level)} interval needs a half-width of about {s_c} standard errors; "
                f"the printed numbers allow at most {s_r}."]
            self._flag(cells, "over", False, arithmetic, lines, loose)
        if df_under is None:
            self.result.skipped[DIST_UNKNOWN_UNDER] += 1
            return
        c = crit(1 - level, 2, df_under)
        if r_lo > c + eps:
            reading = dist_text(df_under)
            s_r, s_c = fmt_pair(r_lo, c, False)
            arithmetic = (f"{hw_text} is at least {s_r} after rounding; a {_pct(level)} interval "
                          f"({reading}) needs about {s_c}.")
            lines = base_lines + [
                ratio_line,
                f"Reading used, the most lenient the notes allow for this direction: {reading}.",
                f"A {_pct(level)} interval needs a half-width of about {s_c} standard errors; "
                f"the printed numbers allow no less than {s_r}."]
            self._flag(cells, "under", False, arithmetic, lines, loose)

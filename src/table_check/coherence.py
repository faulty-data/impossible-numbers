"""Does a transcribed table hang together well enough to be tested at all?

Runs before any arithmetic check. When in doubt the table is called incoherent:
the cost is one untested table. Problems describe the transcription only.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from fractions import Fraction

from .checks.counts import check_counts
from .model import Cell, Role, Table
from .params import Params
from .parse import Interval, OutOfRange, interval, is_placeholder

_ORPHAN_ROLES = (Role.SE, Role.T, Role.P, Role.PAREN)
_ROLE_PHRASE = {
    Role.SE: "a standard error",
    Role.T: "a test statistic",
    Role.P: "a p-value",
    Role.PAREN: "a parenthesised value",
}
_MUST_READ = (Role.N, Role.COUNT, Role.PERCENT, Role.SE, Role.SD, Role.P)
_ZERO, _ONE, _HUNDRED = Fraction(0), Fraction(1), Fraction(100)


@dataclass
class Coherence:
    ok: bool
    problems: list[str] = field(default_factory=list)


def _where(c: Cell) -> str:
    return f"Row '{c.row_label}', column '{c.col_label}'"


def _iv(c: Cell, floor: Fraction | None = None, ceiling: Fraction | None = None) -> Interval | None:
    """Rounding interval of a cell, or None if it cannot be formed.
    Raises OutOfRange when the whole interval lies outside floor/ceiling."""
    p = c.printed
    if p.value is None or p.decimals is None:
        return None
    try:
        return interval(p, floor, ceiling)
    except OutOfRange:
        raise
    except ValueError:
        return None


def _line_up(table: Table, problems: list[str]) -> None:
    if table.kind == "regression":
        coefs = {(c.row_label, c.col_label) for c in table.cells if c.role == Role.COEF}
        for c in table.cells:
            if c.role in _ORPHAN_ROLES and (c.row_label, c.col_label) not in coefs:
                problems.append(f"{_where(c)}: {_ROLE_PHRASE[c.role]} has no coefficient beside it.")
    present = {c.key for c in table.cells}
    for c in table.cells:
        if c.role == Role.CI_LOW and (c.row_label, c.col_label, Role.CI_HIGH) not in present:
            problems.append(f"{_where(c)}: a lower confidence limit has no upper limit beside it.")
        elif c.role == Role.CI_HIGH and (c.row_label, c.col_label, Role.CI_LOW) not in present:
            problems.append(f"{_where(c)}: an upper confidence limit has no lower limit beside it.")


def _cell_range(c: Cell, problems: list[str]) -> None:
    p = c.printed
    where = _where(c)
    if c.role not in _MUST_READ:
        return
    if p.value is None:
        problems.append(f"{where}: the printed value {c.raw!r} cannot be read as a number.")
        return
    if c.role == Role.N:
        v = p.value
        if p.bound is not None or p.is_percent or v != v.to_integral_value() or v <= 0:
            problems.append(f"{where}: the sample size {c.raw!r} is not a positive whole number.")
    elif c.role == Role.COUNT:
        if p.value < 0:
            problems.append(f"{where}: the count {c.raw!r} is negative.")
    elif c.role == Role.PERCENT:
        try:
            _iv(c, _ZERO, _HUNDRED)
        except OutOfRange:
            problems.append(f"{where}: the percentage {c.raw!r} lies outside 0 to 100.")
    elif c.role in (Role.SE, Role.SD):
        name = "standard error" if c.role == Role.SE else "standard deviation"
        try:
            _iv(c, _ZERO)
        except OutOfRange:
            problems.append(f"{where}: the {name} {c.raw!r} is negative.")
    elif c.role == Role.P and p.bound is None:
        try:
            _iv(c, _ZERO, _ONE)
        except OutOfRange:
            problems.append(f"{where}: the p-value {c.raw!r} lies outside 0 to 1.")


def _ordered(low: Cell | None, high: Cell | None, what: str, problems: list[str]) -> None:
    """Report when `low` cannot be at or below `high` under any rounding."""
    if low is None or high is None:
        return
    if low.printed.bound or high.printed.bound:
        return
    a, b = _iv(low), _iv(high)
    if a is None or b is None:
        return
    if a.lo > b.hi:
        problems.append(f"{_where(high)}: {what} ({low.raw!r} against {high.raw!r}) are in the wrong order.")


def _orderings(table: Table, problems: list[str]) -> None:
    for row, col in dict.fromkeys((c.row_label, c.col_label) for c in table.cells):
        g = lambda role: table.get(row, col, role)
        _ordered(g(Role.CI_LOW), g(Role.CI_HIGH), "the confidence limits", problems)
        _ordered(g(Role.MIN), g(Role.MEAN), "the minimum and the mean", problems)
        _ordered(g(Role.MEAN), g(Role.MAX), "the mean and the maximum", problems)
        _ordered(g(Role.MIN), g(Role.MAX), "the minimum and the maximum", problems)


def hangs_together(table: Table, params: Params) -> Coherence:
    problems: list[str] = []
    # A placeholder cell is treated as absent: never unreadable, never an orphan,
    # never a partner for another cell.
    # So is a cell in a role that must read as a number whose text holds no digit
    # at all, such as "(k)": a suppressed value.
    table = replace(table, cells=tuple(
        c for c in table.cells
        if not is_placeholder(c.raw)
        and not (c.role in _MUST_READ and not any(ch in "0123456789" for ch in c.raw))))
    _line_up(table, problems)
    for c in table.cells:
        _cell_range(c, problems)
    _orderings(table, problems)
    # Coherence counts failures under the stated base only: reading an unstated base both ways is a
    # loosened rule of the checks, not a test of the transcription.
    flags = check_counts(table, replace(params, percent_base_unstated_test_both=False)).flags
    if len(flags) > params.coherence_max_relation_failures:
        k = flags[0].cells[0]
        problems.append(
            f"Row '{k.row}', column '{k.col}': {len(flags)} relations between counts, "
            f"percentages and totals failed, which is more than a single slip."
        )
    return Coherence(not problems, problems)

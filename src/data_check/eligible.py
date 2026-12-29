"""Which series may be compared: the values of a series, and the first reason, if any, to leave it out."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal, Inexact, InvalidOperation, Overflow, Underflow
from fractions import Fraction

from .cells import significant_digits


@dataclass(frozen=True)
class Params:
    n_min: int = 10
    distinct_min: int = 8
    mode_share_max: Fraction = Fraction(1, 4)
    fine_share: Fraction = Fraction(4, 5)
    fine_digits: int = 4
    surprise_min: int = 9
    order_break_max: Fraction = Fraction(1, 10)
    whole_share_max: Fraction = Fraction(1, 5)
    max_copies: int = 1000
    run_min: int = 10
    lag_max: int = 12
    max_runs: int = 1000
    # rule 5, duplicate records (task D7b)
    dup_filled_min: int = 6
    dup_distinct_min: int = 4
    dup_surprise_min: int = 12
    dup_large_min: int = 10
    dup_large_share: Fraction = Fraction(1, 20)
    max_dup_groups: int = 1000
    dup_mode_share_max: Fraction = Fraction(1, 2)  # added in the build: see dupes.py, rule 5.1 (4/5 tried in review: 3 of 600 honest surveys flagged)
    dup_near_min: int = 2                          # added in the build: see dupes.py, rule 5.3
    dup_near_share: Fraction = Fraction(1, 10)


# A stored value has at most 64 characters and an exponent of at most three digits, so every difference and sum
# taken below spans fewer than 2,500 digits: with this precision Decimal arithmetic here is exact, and the traps
# make sure of it.
_EXACT = Context(prec=5000, Emax=MAX_EMAX, Emin=MIN_EMIN, traps=[Inexact, InvalidOperation, Overflow, Underflow])

_ALLOWANCE_DIGITS = 15


def numbers(series) -> tuple:
    """The value of every number cell of the series, in row order; blanks and other cells are left out."""
    return tuple(c.value for c in series.cells if c.kind == "number")


def most_common_count(values) -> int:
    """How often the most common value occurs; values are equal when they are numerically equal."""
    if not values:
        return 0
    return max(Counter(values).values())


def _allowance(v: Decimal) -> Decimal:
    if significant_digits(v) >= _ALLOWANCE_DIGITS:
        return Decimal(2).scaleb(v.adjusted() - (_ALLOWANCE_DIGITS - 1), context=_EXACT)
    return Decimal(0)


def is_axis(values) -> bool:
    """True when the values rise or fall by one constant step (rule 4), allowing a hair for binary storage."""
    if len(values) < 2:
        return False
    allow = [_allowance(v) for v in values]
    steps = [_EXACT.subtract(values[i + 1], values[i]) for i in range(len(values) - 1)]
    slack = [_EXACT.add(allow[i], allow[i + 1]) for i in range(len(values) - 1)]
    d1, s1 = steps[0], slack[0]
    if not d1.copy_abs() > s1:  # copy_abs, not abs(): abs() rounds to the current context
        return False
    for d, s in zip(steps, slack):
        if _EXACT.subtract(d, d1).copy_abs() > _EXACT.add(s, s1):
            return False
    return True


def is_ordered(values, break_max: Fraction = Fraction(1, 10)) -> bool:
    """True when nearly every step from one row to the next goes the same way.

    Sampling times, depths, doses and sorted lists are ordered whatever their steps, and the same one is often
    set beside several outcomes. Measured values in the order they were taken rise about as often as they fall.
    Steps of zero are left out; of the rest, the rarer direction may make up at most `break_max`.
    """
    rises = sum(1 for a, b in zip(values, values[1:]) if b > a)
    falls = sum(1 for a, b in zip(values, values[1:]) if b < a)
    if rises + falls == 0:
        return False
    return Fraction(min(rises, falls), rises + falls) <= break_max


def why_not(series, params: Params = Params()) -> str | None:
    """None when the series may be compared, otherwise the first reason in the fixed order of rule 3."""
    if series.problem is not None:
        return series.problem
    values = numbers(series)
    n = len(values)
    if n < params.n_min or n == 0:
        return "too_short"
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

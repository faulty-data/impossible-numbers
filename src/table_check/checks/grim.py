"""Check 4: GRIM, the printed mean against the sample size.

A mean of whole-number answers from n people on a scale of k items is a whole-number
total divided by n·k, so it is a multiple of 1/(n·k). A printed mean whose whole
rounding range holds no such multiple cannot come from whole-number answers.

A flag is raised only when no reading the table allows makes the printed mean
possible: the notes must say the row holds whole-number answers, the data must be
neither weighted nor imputed, the sample size must be known, and the full (closed)
rounding range of the mean is used. Anything ambiguous is skipped and counted.
GRIM never guesses n, but a printed N is taken as the row's own count only when
the table shows it is; otherwise some answers may be missing from the row, and
the mean must be impossible at every sample size the protocol's allowance for
missing answers permits. A person on a scale of k items may have been scored on
the items answered, so the mean is a whole-number total divided by n times the
least common multiple of 1, ..., k.

All arithmetic is exact (fractions); no floats are used.
"""
from __future__ import annotations

import math
from fractions import Fraction

from ..model import Cell, CellKey, Role, Table
from ..params import Params
from ..parse import Interval, Printed, interval, parse_printed
from .base import (
    CLOSING,
    GRIM_N_TOO_LARGE,
    IMPUTED,
    MISSING_CELL,
    N_UNKNOWN,
    NO_INTEGER_EVIDENCE,
    NOT_MEAN_SD,
    PANEL_SD,
    PARENS_NOT_SD,
    SD_TOO_COARSE,
    WEIGHTED,
    CheckResult,
    CheckType,
    Flag,
    exact,
    iv_text,
    num_text,
)
from .binary_sd import _PANEL, allowance_text, not_mean_sd, sample_size_cell, sample_size_range

_HALF = Fraction(1, 2)


# Arithmetic ----------------------------------------------------------------------

def _totals(iv: Interval, steps: int) -> tuple[int, int]:
    """(smallest, largest) whole-number total whose mean lies in the closed range iv."""
    return math.ceil(iv.lo * steps), math.floor(iv.hi * steps)


def grim_consistent(mean: Printed, n: int, items: int = 1) -> bool:
    """True when some whole-number total divided by n·items lies in the closed
    rounding range of the printed mean."""
    if n < 1 or items < 1:
        raise ValueError("n and items must be at least 1")
    lo, hi = _totals(interval(mean), n * items)
    return lo <= hi


def _fixed(m: int, decimals: int) -> str:
    """The integer m read as a number with `decimals` decimals, as text."""
    sign = "-" if m < 0 else ""
    digits = str(abs(m)).rjust(decimals + 1, "0")
    if decimals == 0:
        return sign + digits
    return f"{sign}{digits[:-decimals]}.{digits[-decimals:]}"


def _rounded(x: Fraction, decimals: int) -> str:
    """x rounded to `decimals` decimals. A value exactly halfway rounds either way,
    so both results are given: "x1 or x2", the lower first."""
    scaled = x * 10 ** decimals
    low = math.floor(scaled)
    rest = scaled - low
    if rest < _HALF:
        return _fixed(low, decimals)
    if rest > _HALF:
        return _fixed(low + 1, decimals)
    return f"{_fixed(low, decimals)} or {_fixed(low + 1, decimals)}"


# Reading cells -------------------------------------------------------------------

class _Skip(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


# The check -----------------------------------------------------------------------

def check_grim(table: Table, params: Params) -> CheckResult:
    result = CheckResult(CheckType.GRIM)
    pairs = list(dict.fromkeys(
        (c.row_label, c.col_label) for c in table.cells if c.role == Role.MEAN))
    for row, col in pairs:
        try:
            _mean(table, params, result, row, col)
        except _Skip as s:
            result.skipped[s.reason] += 1
    return result


def _scores_text(k: int) -> str:
    """ "1, 2 or 3" for k = 3."""
    nums = [str(j) for j in range(1, k + 1)]
    return f"{', '.join(nums[:-1])} or {nums[-1]}"


def _near(iv: Interval, steps: int, d: int) -> str:
    """The two nearest possible means around a range that holds none."""
    t_lo, t_hi = _totals(iv, steps)
    a, b = t_hi, t_lo                    # a/steps lies below the range, b/steps above it
    return (f"{a}/{steps}, which rounds to {_rounded(Fraction(a, steps), d)}, and "
            f"{b}/{steps}, which rounds to {_rounded(Fraction(b, steps), d)}")


def _mean(table: Table, params: Params, result: CheckResult, row: str, col: str) -> None:
    notes = table.notes
    mean_cell = table.get(row, col, Role.MEAN)
    assert mean_cell is not None
    p = parse_printed(mean_cell.raw)

    # 1. Evidence that the answers are whole numbers, then the notes, then the cell.
    if row not in notes.integer_rows or p.is_percent:
        raise _Skip(NO_INTEGER_EVIDENCE)
    k = notes.integer_rows[row]
    if notes.weighted is True:
        raise _Skip(WEIGHTED)
    if notes.imputed is True:
        raise _Skip(IMPUTED)
    if p.value is None or p.decimals is None or p.bound is not None or p.exponent != 0:
        raise _Skip(MISSING_CELL)
    iv = interval(p)

    # 2. Sample size: the sizes the row may rest on, or not at all. GRIM never guesses n.
    n_range = sample_size_range(table, row, col, params)
    if n_range is None:
        raise _Skip(N_UNKNOWN)
    lo, hi = n_range
    n_cell = sample_size_cell(table, row, col)

    # 3. A person on a scale of k items may have been scored on the items answered, so a
    #    score is a whole number divided by 1, 2, ... or k: a multiple of 1/L.
    big_l = math.lcm(*range(1, k + 1))

    # Too many people for the printed decimals: every mean is possible (judged at hi).
    if hi * big_l >= 10 ** p.decimals:
        raise _Skip(GRIM_N_TOO_LARGE)

    # 4. The test: a flag only when the mean is impossible at every sample size allowed.
    result.tested += 1
    for m in range(lo, hi + 1):
        t_lo, t_hi = _totals(iv, m * big_l)
        if t_lo <= t_hi:
            if params.sd_of_whole_numbers and table.get(row, col, Role.SD) is not None:
                try:
                    _sd(table, result, row, col, mean_cell, p, iv, lo, hi, k, big_l, params)
                except _Skip as s:
                    result.skipped[s.reason] += 1
            return

    d = p.decimals
    s_mean = num_text(p)
    lines = [f"Row {row!r}, column {col!r}."]
    if k == 1:
        lines.append("The notes say this row averages one whole-number answer per person.")
    else:
        lines.append(f"The notes say this row averages {k} whole-number answers per person.")
    lines.append(f"Mean printed {mean_cell.raw.strip()!r}: value in {iv_text(iv)} after rounding.")

    if lo == hi:
        n = hi
        steps = n * big_l
        near = _near(iv, steps, d)
        arithmetic = (f"no whole-number total divided by {steps} rounds to {s_mean}; "
                      f"the nearest are {near}.")
        if n_cell is not None:
            lines.append(f"N printed {n_cell.raw.strip()!r}: n = {n}.")
        else:
            lines.append(f"The notes give n = {n} for all rows.")
        if k == 1:
            lines.append(f"A mean of whole-number answers from {n} people is a whole-number total "
                         f"divided by {steps}.")
        else:
            lines.append(f"A person who answered only some of the {k} items may have been given "
                         f"the average of those answered, so a person's score is a whole number "
                         f"divided by {_scores_text(k)}, and the mean over {n} people is a "
                         f"whole-number total divided by {n} × {big_l}, that is by {steps}.")
        lines.append(f"Multiplying the mean's range by {steps} gives "
                     f"[{exact(iv.lo * steps)}, {exact(iv.hi * steps)}], which holds no whole number.")
        lines.append(f"The nearest possible means are {near}.")
    else:
        by = "n" if k == 1 else f"n × {big_l}"
        arithmetic = (f"no whole-number total divided by {by} rounds to {s_mean} "
                      f"for any n from {lo} to {hi}.")
        if n_cell is not None:
            lines.append(f"N printed {n_cell.raw.strip()!r}.")
            why = ("No other row of this column prints a different N, so the table does not "
                   "show the printed N to be this row's own count")
        else:
            lines.append(f"The notes give n = {hi} for all rows.")
            why = "The table does not show this sample size to be the row's own count"
        lines.append(f"{why}; up to {allowance_text(params)}% of the answers may be missing "
                     f"from a row, so every sample size n from {lo} to {hi} is tried.")
        if k == 1:
            lines.append("A mean of whole-number answers from n people is a whole-number total "
                         "divided by n.")
        else:
            lines.append(f"A person who answered only some of the {k} items may have been given "
                         f"the average of those answered, so a person's score is a whole number "
                         f"divided by {_scores_text(k)}, and the mean over n people is a "
                         f"whole-number total divided by n × {big_l}.")
        for m in range(lo, hi + 1):
            steps = m * big_l
            by_m = f"{m}" if k == 1 else f"{m} × {big_l}, that is by {steps},"
            lines.append(f"With n = {m}, multiplying the mean's range by {by_m} gives "
                         f"[{exact(iv.lo * steps)}, {exact(iv.hi * steps)}], which holds no "
                         f"whole number; the nearest possible means are {_near(iv, steps, d)}.")
    lines.append(CLOSING)

    cells: list[Cell] = [mean_cell] + ([n_cell] if n_cell is not None else [])
    keys: tuple[CellKey, ...] = tuple(c.key for c in cells)
    result.flags.append(Flag(CheckType.GRIM, table.paper_id, table.table_id, keys,
                             arithmetic, " ".join(lines), None))


# Rule C: an SD that cannot go with its mean for whole-number answers --------------------------
# (design note possible-values). With each score times L a whole number y, n people with total
# T have a sum of squares Q that is a whole number with the parity of T (y² and y have the same parity), at
# least the sum of squares of the most even split of T over n people. The sample SD s gives
# Q = (n − 1) L² s² + T²/n and the population SD Q = n L² s² + T²/n.

def _sd_possible(t: int, n: int, c: int, big_l: int, s_lo: Fraction, s_hi: Fraction) -> bool:
    """True when a whole Q with Q >= the most even split's sum of squares, Q of the parity of t, and
    c L² s_lo² + t²/n <= Q <= c L² s_hi² + t²/n exists."""
    q, r = divmod(t, n)
    q_min = r * (q + 1) ** 2 + (n - r) * q * q
    centre = Fraction(t * t, n)
    lo = max(Fraction(q_min), c * big_l * big_l * s_lo * s_lo + centre)
    hi = c * big_l * big_l * s_hi * s_hi + centre
    first = math.ceil(lo)
    if (first - t) % 2:
        first += 1
    return first <= hi


def _sd(table: Table, result: CheckResult, row: str, col: str, mean_cell: Cell, p: Printed, iv: Interval,
        lo: int, hi: int, k: int, big_l: int, params: Params) -> None:
    notes = table.notes
    sd_cell = table.get(row, col, Role.SD)
    assert sd_cell is not None
    if _PANEL.search(row) or _PANEL.search(col):
        raise _Skip(PANEL_SD)
    if not_mean_sd(row) or not_mean_sd(col):
        raise _Skip(NOT_MEAN_SD)
    sp = parse_printed(sd_cell.raw)
    if notes.parens_hold is not None and sp.bracket == "()":
        raise _Skip(PARENS_NOT_SD)
    if sp.value is None or sp.decimals is None or sp.bound is not None or sp.is_percent or sp.exponent != 0:
        raise _Skip(MISSING_CELL)
    try:
        sd_iv = interval(sp, floor=Fraction(0))
    except ValueError:
        raise _Skip(MISSING_CELL) from None
    s_lo, s_hi = sd_iv.lo, sd_iv.hi
    if hi * big_l * big_l * (s_hi * s_hi - s_lo * s_lo) >= 2:
        raise _Skip(SD_TOO_COARSE)  # every SD is then possible

    result.tested += 1
    totals: list[tuple[int, int, int]] = []
    for m in range(lo, hi + 1):
        t_lo, t_hi = _totals(iv, m * big_l)
        if t_lo > t_hi:
            continue
        totals.append((m, t_lo, t_hi))
        for t in range(t_lo, t_hi + 1):
            for c in ((m - 1, m) if m >= 2 else (m,)):
                if _sd_possible(t, m, c, big_l, s_lo, s_hi):
                    return

    s_mean, s_sd = num_text(p), num_text(sp)
    n_cell = sample_size_cell(table, row, col)
    who = f"from {hi} people" if lo == hi else f"from any n from {lo} to {hi}"
    arithmetic = (f"no set of whole-number answers {who} has both the printed mean {s_mean} and the printed "
                  f"SD {s_sd}, by the sample formula or by the population formula.")
    lines = [f"Row {row!r}, column {col!r}."]
    if k == 1:
        lines.append("The notes say this row averages one whole-number answer per person.")
    else:
        lines.append(f"The notes say this row averages {k} whole-number answers per person; a person who "
                     f"answered only some of them may have been given the average of those answered, so "
                     f"each score times {big_l} is a whole number.")
    lines.append(f"Mean printed {mean_cell.raw.strip()!r}: value in {iv_text(iv)} after rounding.")
    lines.append(f"SD printed {sd_cell.raw.strip()!r}: value in {iv_text(sd_iv)} after rounding.")
    if n_cell is not None:
        lines.append(f"N printed {n_cell.raw.strip()!r}.")
    else:
        lines.append(f"The notes give n = {hi} for all rows.")
    if lo == hi:
        lines.append(f"The sample size tried is n = {hi}.")
    else:
        lines.append(f"Up to {allowance_text(params)}% of the answers may be missing from a row, so every "
                     f"sample size n from {lo} to {hi} is tried.")
    unit = "the total of the answers" if big_l == 1 else f"the total of the scores times {big_l}"
    for m, t_lo, t_hi in totals:
        which = f"T = {t_lo}" if t_lo == t_hi else f"every T from {t_lo} to {t_hi}"
        lines.append(f"With n = {m}, the mean allows {which}, T being {unit}.")
    by = "the answers" if big_l == 1 else f"the scores times {big_l}"
    lines.append(f"The sum of the squares of {by} is a whole number with the same parity as T, at least the "
                 f"sum of squares of the most even split of T over the n people, and equal to "
                 f"(n − 1) × {big_l * big_l} × s² + T²/n by the sample formula or n × {big_l * big_l} × s² + "
                 f"T²/n by the population formula; for no n, T and formula does such a whole number fit "
                 f"the SD's rounding range.")
    lines.append(CLOSING)
    cells: list[Cell] = [mean_cell, sd_cell] + ([n_cell] if n_cell is not None else [])
    keys: tuple[CellKey, ...] = tuple(c.key for c in cells)
    result.flags.append(Flag(CheckType.GRIM, table.paper_id, table.table_id, keys, arithmetic,
                             " ".join(lines), None))

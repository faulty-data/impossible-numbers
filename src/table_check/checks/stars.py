"""Check 1: significance stars against the printed coefficient and every partner the
table prints beside it (standard error, t or z statistic, p-value, confidence interval).

A flag is raised only when the printed stars cannot be right under every reading
the table's notes allow, across the full rounding range of every printed number.
Anything ambiguous is skipped and counted.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from fractions import Fraction

from ..model import Cell, CellKey, Role, Table, resolve_paren_roles
from ..params import Params
from ..parse import Interval, Printed, interval, norm_marker, parse_printed
from .base import (
    ANCILLARY_ROW,
    CI_METHOD,
    CLOSING,
    DIST_UNKNOWN_UNDER,
    INFERENCE_OTHER,
    INTERVAL_ELSEWHERE,
    INTERVAL_LEVEL,
    LOOSE_LEGEND,
    LOOSE_PARENS,
    LOOSE_WALD,
    MARKER_NOT_IN_LEGEND,
    MISSING_CELL,
    NO_CONVENTION,
    SCALE_UNSTATED,
    SQUARED_STAT,
    TRANSFORMED,
    CheckResult,
    CheckType,
    Flag,
    Readings,
    _df_for,
    abs_ratio_bounds,
    crit,
    dist_text,
    exact,
    fmt,
    fmt_bound,
    fmt_pair,
    is_ancillary_row,
    is_transformed,
    iv_text,
    num_text,
    readings,
    scale_doubtful,
    significance_line,
    tails_text,
    with_loosened,
)

_PARTNER_ROLES = (Role.SE, Role.T, Role.P)
_CI_ROLES = (Role.CI_LOW, Role.CI_HIGH)
_CI_METHODS = ("wald", "normal", "t")
_ZERO = Fraction(0)
_ONE = Fraction(1)
_TWO = Fraction(2)


# Formatting helpers --------------------------------------------------------

def _level(x: float) -> str:
    return f"{x:g}"


# The coefficient's claim and partner ----------------------------------------

@dataclass(frozen=True)
class _Claim:
    marker: str            # "" when no marker is printed
    level: float | None    # the claimed level; None when no marker
    stronger: float | None  # next stronger level (or the weakest level when no marker)


def _claim(marker: str, legend: dict[str, float]) -> _Claim:
    levels = sorted(set(legend.values()))
    if not marker:
        return _Claim("", None, levels[-1] if levels else None)
    level = legend[marker]
    smaller = [lv for lv in levels if lv < level]
    return _Claim(marker, level, smaller[-1] if smaller else None)


def _markers(coef: Printed, stars_cell: Cell | None, partners: list[Cell]) -> set[str]:
    found = set()
    if coef.marker:
        found.add(coef.marker)
    if stars_cell is not None:
        s = norm_marker("".join(stars_cell.raw.split()))
        if s:
            found.add(s)
    for c in partners:
        m = parse_printed(c.raw).marker
        if m:
            found.add(m)
    return found


def _read_partner(cell: Cell) -> Interval | None:
    """The partner's rounding range, or None when it cannot be used."""
    p = parse_printed(cell.raw)
    try:
        if cell.role == Role.SE:
            iv = interval(p, floor=_ZERO)
        elif cell.role == Role.T:
            iv = interval(p)
        else:
            iv = interval(p, floor=_ZERO, ceiling=_ONE)
    except ValueError:  # includes OutOfRange
        return None
    if cell.role == Role.SE and iv.hi <= 0:
        return None
    return iv


def _abs_bounds(i: Interval) -> tuple[float, float]:
    if i.lo <= 0 <= i.hi:
        lo = _ZERO
    else:
        lo = min(abs(i.lo), abs(i.hi))
    return float(lo), float(max(abs(i.lo), abs(i.hi)))


# The check ----------------------------------------------------------------

# The legend assumed for a table that prints stars but no legend: the most generous common one, so a
# claim of more significance than the numbers allow fails under it only if it fails under every legend in use.
ASSUMED_LEGEND = {"*": 0.10, "**": 0.05, "***": 0.01}
_PAREN_READINGS = ("se", "t", "p")


def check_stars(table: Table, params: Params) -> CheckResult:
    """Check 1. With the loosened rules: unexplained parentheses are read every way they can be read
    (a flag stands only when it holds under each), and a table with stars but no legend is read under
    ASSUMED_LEGEND, in the over direction only."""
    if (params.parens_unstated_test_all_readings and table.notes.parens_hold is None
            and any(c.role == Role.PAREN for c in table.cells)):
        return _all_paren_readings(table, params)
    return _with_legend(table, params)


def _all_paren_readings(table: Table, params: Params) -> CheckResult:
    runs = {h: _with_legend(replace(table, notes=replace(table.notes, parens_hold=h)), params)
            for h in _PAREN_READINGS}

    def sig(f: Flag) -> tuple:
        return (f.check, f.direction, f.cells[0].row, f.cells[0].col)

    sigs = {h: {sig(f) for f in r.flags} for h, r in runs.items()}
    res = runs["se"]
    kept = []
    for f in res.flags:
        s = sig(f)
        if s not in sigs["t"]:
            continue
        pc = table.get(s[2], s[3], Role.PAREN)
        p = parse_printed(pc.raw) if pc is not None else None
        p_impossible = p is not None and p.value is not None and (p.value > 1 or p.negative)
        if s in sigs["p"] or p_impossible:    # a p-value reading fails too, or cannot be made
            kept.append(with_loosened(_printed_cells(f, table), LOOSE_PARENS))
    res.flags = kept
    res.tested = min(r.tested for r in runs.values()) or res.tested
    return res


def _printed_cells(f: Flag, table: Table) -> Flag:
    """The flag with each cell named as the table prints it: a cell tested under one reading of the
    parentheses (as SE, t or p) is the printed parenthesised cell."""
    held = {(c.row_label, c.col_label, c.role) for c in table.cells}
    cells = tuple(k if (k.row, k.col, k.role) in held or (k.row, k.col, Role.PAREN) not in held
                  else k._replace(role=Role.PAREN) for k in f.cells)
    return replace(f, cells=cells)


def _with_legend(table: Table, params: Params) -> CheckResult:
    if (params.assumed_star_legend_when_unstated and not table.notes.star_legend
            and (any(parse_printed(c.raw).marker for c in table.cells)
                 or any(c.role == Role.STARS for c in table.cells))):
        res = _check_stars(replace(table, notes=replace(table.notes, star_legend=dict(ASSUMED_LEGEND))), params)
        res.flags = [with_loosened(f, LOOSE_LEGEND) for f in res.flags if f.direction != "under"]
        return res
    return _check_stars(table, params)


def _check_stars(table: Table, params: Params) -> CheckResult:
    table = resolve_paren_roles(table)
    notes = table.notes
    result = CheckResult(CheckType.STARS)
    coefs = [c for c in table.cells if c.role == Role.COEF]
    if not coefs:
        return result

    has_partner_cells = any(c.role in _PARTNER_ROLES + _CI_ROLES for c in table.cells)
    if not notes.star_legend or (notes.parens_hold in (None, "ci") and not has_partner_cells):
        result.skipped[NO_CONVENTION] += len(coefs)
        return result
    if notes.inference not in (None, "wald"):
        result.skipped[INFERENCE_OTHER] += len(coefs)
        return result

    line = significance_line(notes, params)
    eps = params.eps

    for coef_cell in coefs:
        row, col = coef_cell.row_label, coef_cell.col_label
        if is_ancillary_row(row):
            result.skipped[ANCILLARY_ROW] += 1
            continue

        partner_cells = [c for c in (table.get(row, col, r) for r in _PARTNER_ROLES) if c is not None]
        ci_cells = [c for c in (table.get(row, col, r) for r in _CI_ROLES) if c is not None]
        if not partner_cells and not ci_cells:
            result.skipped[MISSING_CELL] += 1
            continue
        coef = parse_printed(coef_cell.raw)
        try:
            coef_iv = interval(coef)
        except ValueError:  # includes OutOfRange
            result.skipped[MISSING_CELL] += 1
            continue
        part_ivs = {c.role: _read_partner(c) for c in partner_cells}
        if not ci_cells and all(iv is None for iv in part_ivs.values()):
            result.skipped[MISSING_CELL] += len(part_ivs)
            continue

        stars_cell = table.get(row, col, Role.STARS)
        markers = _markers(coef, stars_cell, partner_cells + ci_cells)
        if len(markers) > 1 or any(m not in notes.star_legend for m in markers):
            result.skipped[MARKER_NOT_IN_LEGEND] += 1
            continue
        claim = _claim(next(iter(markers), ""), notes.star_legend)
        rd = readings(notes, col)

        # Each relation writes its flags and skip reasons here; one flag is kept at the end.
        local = CheckResult(CheckType.STARS)
        tested = False
        se_ratio: tuple[float, float] | None = None

        for partner_cell in partner_cells:
            role = partner_cell.role
            part_iv = part_ivs[role]
            if part_iv is None:
                local.skipped[MISSING_CELL] += 1
                continue
            if role == Role.SE and is_transformed(notes, col):
                local.skipped[TRANSFORMED] += 1
                continue
            if role == Role.SE and scale_doubtful(table, col):
                local.skipped[SCALE_UNSTATED] += 1
                continue
            if role == Role.T and se_ratio is not None and _is_squared(part_iv, se_ratio, eps):
                local.skipped[SQUARED_STAT] += 1
                continue
            partner = parse_printed(partner_cell.raw)
            cells = tuple(c.key for c in (coef_cell, partner_cell, stars_cell) if c is not None)
            ctx = _Ctx(table, coef_cell, coef, coef_iv, partner_cell, partner, part_iv, claim, rd,
                       line, cells)
            if role == Role.P:
                tested |= _test_p(ctx, local, eps)
            elif _test_t(ctx, local, eps):
                tested = True
                if role == Role.SE:     # a tested standard error tells a t from its square
                    se_ratio = abs_ratio_bounds(coef_iv, part_iv)

        if ci_cells and claim.level is not None:
            tested |= _test_ci(table, params, coef_cell, coef, coef_iv, stars_cell, claim, rd,
                               line, local)

        result.skipped.update(local.skipped)
        kept = (next((f for f in local.flags if f.direction == "over"), None)
                or next((f for f in local.flags if f.direction == "under"), None))
        if kept is not None:
            result.flags.append(kept)
        if tested:
            result.tested += 1

    return result


def _is_squared(t_iv: Interval, ratio: tuple[float, float], eps: float) -> bool:
    """True when the printed statistic meets the square of |coefficient| ÷ standard error but not
    the ratio itself: a Wald chi-square or an F, not a t (the test check 2 makes)."""
    pr_lo, pr_hi = _abs_bounds(t_iv)
    t_lo, t_hi = ratio
    if pr_lo <= t_hi + eps and pr_hi >= t_lo - eps:
        return False
    return pr_lo <= t_hi ** 2 + eps and pr_hi >= t_lo ** 2 - eps


@dataclass(frozen=True)
class _Ctx:
    table: Table
    coef_cell: Cell
    coef: Printed
    coef_iv: Interval
    partner_cell: Cell
    partner: Printed
    part_iv: Interval
    claim: _Claim
    rd: Readings
    line: float | None
    cells: tuple[CellKey, ...]


def _flag(ctx: _Ctx, direction: str, crosses: bool, arithmetic: str, trace: str) -> Flag:
    return Flag(CheckType.STARS, ctx.table.paper_id, ctx.table.table_id, ctx.cells,
                arithmetic, trace, direction, crosses)  # type: ignore[arg-type]


def _values_trace(ctx: _Ctx) -> list[str]:
    role_name = {Role.SE: "Standard error", Role.T: "Test statistic", Role.P: "p-value"}
    lines = [
        f"Row {ctx.coef_cell.row_label!r}, column {ctx.coef_cell.col_label!r}.",
        f"Coefficient printed {ctx.coef_cell.raw.strip()!r}: value in {iv_text(ctx.coef_iv)} after rounding.",
        f"{role_name[ctx.partner_cell.role]} printed {ctx.partner_cell.raw.strip()!r}: "
        f"value in {iv_text(ctx.part_iv)} after rounding.",
    ]
    stars_cell = ctx.table.get(ctx.coef_cell.row_label, ctx.coef_cell.col_label, Role.STARS)
    if stars_cell is not None:
        lines.append(f"Stars cell printed {stars_cell.raw.strip()!r}.")
    legend = ", ".join(f"{m} p ≤ {_level(v)}" for m, v in
                       sorted(ctx.table.notes.star_legend.items(), key=lambda kv: -kv[1]))
    lines.append(f"Legend: {legend}.")
    return lines


def _ratio_text(ctx: _Ctx) -> str:
    if ctx.partner_cell.role == Role.SE:
        n = num_text(ctx.coef)
        if ctx.coef.negative:
            n = f"|{n}|"
        return f"{n} ÷ {num_text(ctx.partner)}"
    return f"|{num_text(ctx.partner)}|"


def _test_t(ctx: _Ctx, result: CheckResult, eps: float) -> bool:
    if ctx.partner_cell.role == Role.SE:
        t_lo, t_hi = abs_ratio_bounds(ctx.coef_iv, ctx.part_iv)
        bound_line = (f"|t| = |coefficient| ÷ standard error lies in "
                      f"[{fmt_bound(t_lo, False)}, {fmt_bound(t_hi, True)}].")
    else:
        t_lo, t_hi = _abs_bounds(ctx.part_iv)
        bound_line = f"|t| lies in [{fmt_bound(t_lo, False)}, {fmt_bound(t_hi, True)}]."
    rd, claim, line = ctx.rd, ctx.claim, ctx.line
    tested = False

    # Overstatement.
    if claim.level is not None:
        tested = True
        c = crit(claim.level, rd.tails_over, rd.df_over)
        if t_hi < c - eps:
            crosses = (line is not None and claim.level <= line
                       and t_hi < crit(line, rd.tails_over, rd.df_over) - eps)
            s_hi, s_c = fmt_pair(t_hi, c, True)
            reading = f"{tails_text(rd.tails_over)}, {dist_text(rd.df_over)}"
            arithmetic = (f"{_ratio_text(ctx)} is at most {s_hi} after rounding; "
                          f"{claim.marker} (p ≤ {_level(claim.level)}, {reading}) "
                          f"needs about {s_c}.")
            trace = " ".join(_values_trace(ctx) + [
                bound_line,
                f"Reading used, the most lenient the notes allow for this direction: {reading}.",
                f"{claim.marker} needs |t| of about {s_c} or more; the largest |t| the printed numbers allow is {s_hi}.",
                CLOSING,
            ])
            result.flags.append(_flag(ctx, "over", crosses, arithmetic, trace))

    # Understatement.
    if claim.stronger is not None:
        if rd.df_under is None:
            result.skipped[DIST_UNKNOWN_UNDER] += 1
        else:
            tested = True
            a2 = claim.stronger
            c = crit(a2, rd.tails_under, rd.df_under)
            if t_lo > c + eps:
                crosses = (line is not None and (claim.level is None or claim.level > line)
                           and t_lo > crit(line, rd.tails_under, rd.df_under) + eps)
                s_lo, s_c = fmt_pair(t_lo, c, False)
                reading = f"{tails_text(rd.tails_under)}, {dist_text(rd.df_under)}"
                what = (f"no marker claims p > {_level(a2)}" if not claim.marker
                        else f"{claim.marker} claims p > {_level(a2)}")
                arithmetic = (f"{_ratio_text(ctx)} is at least {s_lo} after rounding; "
                              f"{what} ({reading}), which needs |t| below about {s_c}.")
                trace = " ".join(_values_trace(ctx) + [
                    bound_line,
                    f"Reading used, the most lenient the notes allow for this direction: {reading}.",
                    f"p > {_level(a2)} needs |t| below about {s_c}; "
                    f"the smallest |t| the printed numbers allow is {s_lo}.",
                    CLOSING,
                ])
                result.flags.append(_flag(ctx, "under", crosses, arithmetic, trace))
    return tested


def _test_p(ctx: _Ctx, result: CheckResult, eps: float) -> bool:
    tails = ctx.table.notes.tails
    claim, line = ctx.claim, ctx.line
    p_lo, p_hi = float(ctx.part_iv.lo), float(ctx.part_iv.hi)
    p_num = num_text(ctx.partner)
    bound_line = f"p lies in [{exact(ctx.part_iv.lo)}, {exact(ctx.part_iv.hi)}]."

    def over_level(x: float) -> float:
        return x if tails == 2 else 2 * x

    def under_level(x: float) -> float:
        return x if tails == 1 else x / 2

    over_note = ("tests stated as two-tailed" if tails == 2 else
                 "the stars may be one-tailed while the printed p is two-tailed, so p may be up to "
                 "twice the level")
    under_note = ("tests stated as one-tailed" if tails == 1 else
                  "the stars may be two-tailed while the printed p is one-tailed, so p need only be "
                  "below half the level")
    tested = False

    if claim.level is not None:
        tested = True
        lim = over_level(claim.level)
        if p_lo > lim + eps:
            crosses = line is not None and claim.level <= line and p_lo > over_level(line) + eps
            arithmetic = (f"printed p {p_num} is at least {exact(ctx.part_iv.lo)} after rounding; "
                          f"{claim.marker} (p ≤ {_level(claim.level)}) allows p of at most "
                          f"{_level(lim)}.")
            trace = " ".join(_values_trace(ctx) + [
                bound_line,
                f"Reading used, the most lenient the notes allow for this direction: {over_note}.",
                f"{claim.marker} allows p of at most {_level(lim)}; the smallest p the printed "
                f"value allows is {exact(ctx.part_iv.lo)}.",
                CLOSING,
            ])
            result.flags.append(_flag(ctx, "over", crosses, arithmetic, trace))

    if claim.stronger is not None:
        tested = True
        a2 = claim.stronger
        lim = under_level(a2)
        if p_hi < lim - eps:
            crosses = (line is not None and (claim.level is None or claim.level > line)
                       and p_hi < under_level(line) - eps)
            what = (f"no marker claims p > {_level(a2)}" if not claim.marker
                    else f"{claim.marker} claims p > {_level(a2)}")
            arithmetic = (f"printed p {p_num} is at most {exact(ctx.part_iv.hi)} after rounding; "
                          f"{what}, which allows p no lower than {_level(lim)}.")
            trace = " ".join(_values_trace(ctx) + [
                bound_line,
                f"Reading used, the most lenient the notes allow for this direction: {under_note}.",
                f"The largest p the printed value allows is {exact(ctx.part_iv.hi)}, "
                f"below {_level(lim)}.",
                CLOSING,
            ])
            result.flags.append(_flag(ctx, "under", crosses, arithmetic, trace))
    return tested


# The interval relation --------------------------------------------------------

_METHOD_TEXT = {"wald": "Wald", "normal": "normal", "t": "t"}


def _pct(level: float) -> str:
    return f"{level * 100:.10g}%"


def _product(a: Interval, b: Interval) -> Interval:
    ends = [a.lo * b.lo, a.lo * b.hi, a.hi * b.lo, a.hi * b.hi]
    return Interval(min(ends), max(ends))


def _square(a: Interval) -> Interval:
    lo = _ZERO if a.lo <= 0 <= a.hi else min(a.lo * a.lo, a.hi * a.hi)
    return Interval(lo, max(a.lo * a.lo, a.hi * a.hi))


def _test_ci(table: Table, params: Params, coef_cell: Cell, coef: Printed, coef_iv: Interval,
             stars_cell: Cell | None, claim: _Claim, rd: Readings, line: float | None,
             result: CheckResult) -> bool:
    """Stars against a printed confidence interval, in the over direction only.

    Called only for a coefficient with a marker. Returns True when the relation was tested."""
    notes = table.notes
    row, col = coef_cell.row_label, coef_cell.col_label
    eps = params.eps
    lo_cell, hi_cell = table.get(row, col, Role.CI_LOW), table.get(row, col, Role.CI_HIGH)

    # Both limits present and readable, and not in the wrong order for certain.
    if lo_cell is None or hi_cell is None:
        result.skipped[MISSING_CELL] += 1
        return False
    lo_p, hi_p = parse_printed(lo_cell.raw), parse_printed(hi_cell.raw)
    if lo_p.bound is not None or hi_p.bound is not None:
        result.skipped[MISSING_CELL] += 1
        return False
    try:
        lo_iv, hi_iv = interval(lo_p), interval(hi_p)
    except ValueError:
        result.skipped[MISSING_CELL] += 1
        return False
    if lo_iv.lo > hi_iv.hi:
        result.skipped[MISSING_CELL] += 1
        return False

    # The level and the method.
    level = notes.ci_level
    if level is None:
        result.skipped[NO_CONVENTION] += 1
        return False
    method = notes.ci_method
    if method is None and params.assume_wald_ci:
        method = "wald"
    if method not in _CI_METHODS:
        result.skipped[CI_METHOD] += 1
        return False

    # The null value.
    scale = notes.coef_scale
    if scale in ("odds_ratio", "exp"):
        null = _ONE
        if not lo_iv.lo > 0:
            result.skipped[MISSING_CELL] += 1
            return False
        scale_text = f"coefficients stated as {'odds ratios' if scale == 'odds_ratio' else 'exponentiated'}"
    elif scale in ("linear", "standardized"):
        null = _ZERO
        scale_text = f"coefficients stated as {scale}"
    elif lo_iv.hi < 0:
        null = _ZERO
        scale_text = "scale not stated; the lower limit is below zero, which no ratio's interval reaches"
    elif is_transformed(notes, col) or scale_doubtful(table, col):
        result.skipped[SCALE_UNSTATED] += 1
        return False
    else:
        null = _ZERO
        scale_text = "scale not stated; read as raw coefficients"

    # The interval must be centred on the estimate.
    if null == _ONE:
        centred = _product(lo_iv, hi_iv).intersects(_square(coef_iv))
    else:
        centred = (lo_iv + hi_iv).intersects(Interval(_TWO * coef_iv.lo, _TWO * coef_iv.hi))
    if not centred:
        result.skipped[INTERVAL_ELSEWHERE] += 1
        return False

    # The star must be at least as strict as the interval.
    if method == "wald":
        df_ci: float | None = rd.df_over
    elif method == "normal":
        df_ci = math.inf
    else:
        df = _df_for(notes, col)
        df_ci = float(df) if df is not None else None
    assert claim.level is not None
    c_star = crit(claim.level, rd.tails_over, rd.df_over)
    if df_ci is None:
        result.skipped[INTERVAL_LEVEL] += 1
        return False
    c_ci = crit(1 - level, 2, df_ci)
    if c_star < c_ci - eps:
        result.skipped[INTERVAL_LEVEL] += 1
        return False

    # Tested: an over flag when the interval contains the null value for certain.
    if not (lo_iv.hi < null < hi_iv.lo):
        return True
    crosses = (line is not None and claim.level <= line
               and c_ci <= crit(line, rd.tails_over, rd.df_over) + eps)
    null_text = exact(null)
    pct = _pct(level)
    arithmetic = (f"the printed {pct} interval {num_text(lo_p)} to {num_text(hi_p)} contains "
                  f"{null_text}; {claim.marker} (p ≤ {_level(claim.level)}) needs it to exclude "
                  f"{null_text}.")
    star_reading = f"{tails_text(rd.tails_over)}, {dist_text(rd.df_over)}"
    legend = ", ".join(f"{m} p ≤ {_level(v)}" for m, v in
                       sorted(notes.star_legend.items(), key=lambda kv: -kv[1]))
    lines = [
        f"Row {row!r}, column {col!r}.",
        f"Coefficient printed {coef_cell.raw.strip()!r}: value in {iv_text(coef_iv)} after rounding.",
        f"Lower confidence limit printed {lo_cell.raw.strip()!r}: value in {iv_text(lo_iv)} after rounding.",
        f"Upper confidence limit printed {hi_cell.raw.strip()!r}: value in {iv_text(hi_iv)} after rounding.",
    ]
    if stars_cell is not None:
        lines.append(f"Stars cell printed {stars_cell.raw.strip()!r}.")
    lines += [
        f"Legend: {legend}.",
        f"Interval: {pct}, {_METHOD_TEXT[method]} method"
        + (" (the method is not stated; the protocol reads it as Wald)" if notes.ci_method is None else "")
        + f", {dist_text(df_ci)}.",
        f"Null value {null_text} ({scale_text}).",
        f"Reading used for the stars, the most lenient the notes allow for this direction: {star_reading}.",
        f"{claim.marker} needs |t| of about {c_star:.3f} or more; a {pct} interval ({dist_text(df_ci)}) "
        f"excludes {null_text} once |t| is about {c_ci:.3f} or more, so the starred estimate's interval "
        f"must exclude {null_text}.",
        f"The lower limit is at most {exact(lo_iv.hi)} and the upper limit at least {exact(hi_iv.lo)} "
        f"after rounding, so the printed interval contains {null_text}.",
        CLOSING,
    ]
    cells = tuple(c.key for c in (coef_cell, lo_cell, hi_cell, stars_cell) if c is not None)
    loose = (LOOSE_WALD,) if notes.ci_method is None else ()
    result.flags.append(Flag(CheckType.STARS, table.paper_id, table.table_id, cells, arithmetic,
                             " ".join(lines), "over", crosses, loose))
    return True

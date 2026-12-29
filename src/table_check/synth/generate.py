"""Synthetic tables made from simulated data, with copies that carry one planted error.

Every number in a clean table is worked out from simulated data and printed the way a
careful author would print it, so a clean table is correct by construction. A planted
copy changes exactly one printed cell, to a value that no reading the table's notes
allow can make correct, and records which cell it changed.

Table i of a suite is drawn from its own generator, numpy.random.default_rng([seed, i]),
so it does not depend on how many tables the suite holds. The saved truth files, not
the seed, are the record of a suite.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy import stats

from ..checks.base import CheckType, abs_ratio_bounds
from ..checks.grim import grim_consistent
from ..model import Cell, CellKey, Role, SumGroup, Table, TableNotes, table_from_dict, table_to_dict
from ..parse import MINUS_CHARS, interval, parse_printed

LAYOUTS = ("stacked", "side_by_side", "dash_minus", "tight_merged", "superscript_stars",
           "footnote_marks", "rotated")

PAPER_ID = "synthetic"
_KINDS = ("regression", "descriptive", "crosstab")
_PLANT_ORDER = (CheckType.STARS, CheckType.TEST_STAT, CheckType.BINARY_SD, CheckType.GRIM,
                CheckType.COUNTS)
_MAX_REDRAWS = 1000

_STAR_LEGEND = {"*": 0.05, "**": 0.01, "***": 0.001}
_FOOTNOTE_LEGEND = {"†": 0.05, "‡": 0.01, "§": 0.001}
_ZERO = Fraction(0)
_HALF = Fraction(1, 2)


@dataclass(frozen=True)
class PlantedError:
    check: CheckType
    cells: tuple[CellKey, ...]
    description: str


@dataclass(frozen=True)
class SynthTable:
    table: Table
    layout: str
    planted: PlantedError | None
    variant: str | None = None
    # The page as printed, for tables whose printed cells are not one cell per role: ("", col, head)
    # for each column head, then (row, col, text) for each printed body cell, in printing order.
    page: tuple[tuple[str, str, str], ...] = ()


# Printing ---------------------------------------------------------------------------

def _minus(layout: str) -> str:
    return {"dash_minus": "–", "stacked": "−"}.get(layout, "-")


def _fixed(m: int, d: int) -> str:
    sign = "-" if m < 0 else ""
    s = str(abs(m)).rjust(d + 1, "0")
    return sign + (s if d == 0 else f"{s[:-d]}.{s[-d:]}")


def _round_frac(q: Fraction, d: int) -> str:
    """A non-negative exact value rounded to d decimals (half up)."""
    return _fixed(math.floor(q * 10 ** d + _HALF), d)


def _round_sqrt(q: Fraction, d: int) -> str:
    """sqrt(q) for a non-negative exact q, rounded to d decimals (half up), exactly."""
    t = q * 10 ** (2 * d)
    j = math.isqrt(math.floor(4 * t))
    odd = j if j % 2 else j - 1          # the largest odd number at most sqrt(4t)
    return _fixed((odd + 1) // 2, d)


def _signed(x: float, d: int, minus: str) -> str:
    s = f"{x:.{d}f}"
    return minus + s[1:] if s.startswith("-") else s


def _replace_cell(table: Table, key: CellKey, raw: str) -> Table:
    cells = tuple(replace(c, raw=raw) if c.key == key else c for c in table.cells)
    return replace(table, cells=cells)


# Regression ------------------------------------------------------------------------

def _age(rng, n):
    return np.clip(np.rint(rng.normal(31, 10, n)), 16, 75)


def _arrests(rng, n):
    return rng.poisson(rng.uniform(1.0, 3.0), n).astype(float)


def _education(rng, n):
    return np.clip(np.rint(rng.normal(12, 2.5, n)), 6, 20)


def _index(rng, n):
    return rng.normal(0, 1, n)


def _hours(rng, n):
    return np.clip(np.rint(rng.normal(25, 12, n)), 0, 60)


_CONTINUOUS = (
    ("Age", _age),
    ("Prior arrests", _arrests),
    ("Years of education", _education),
    ("Neighborhood disadvantage", _index),
    ("Peer delinquency", _index),
    ("Hours worked per week", _hours),
)
_BINARY_PREDICTORS = ("Male", "Employed", "Married")


def _ols(y: np.ndarray, x: np.ndarray):
    n = len(y)
    X = np.column_stack([x, np.ones(n)])
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ b
    df = n - X.shape[1]
    s2 = float(resid @ resid) / df
    se = np.sqrt(s2 * np.diag(np.linalg.inv(X.T @ X)))
    return b, se, df


def _regression_quote(layout: str, legend: dict[str, float]) -> str:
    marks = ", ".join(f"{m} p < {str(v)[1:] if str(v).startswith('0') else v}"
                      for m, v in sorted(legend.items(), key=lambda kv: -kv[1]))
    if layout == "side_by_side":
        first = "Unstandardized OLS coefficients (b), standard errors (SE) and t statistics (t)."
    elif layout == "stacked":
        first = ("Unstandardized OLS coefficients, with standard errors in parentheses and "
                 "t statistics in brackets.")
    else:
        first = ("Unstandardized OLS coefficients, with standard errors in parentheses and "
                 "t statistics beside them.")
    return f"{first} {marks} (two-tailed t tests)."


def make_regression(rng: np.random.Generator, table_id: str, layout: str) -> Table:
    legend = _FOOTNOTE_LEGEND if layout == "footnote_marks" else _STAR_LEGEND
    minus = _minus(layout)
    levels = sorted(legend.items(), key=lambda kv: kv[1])  # strongest first
    while True:
        n = int(rng.integers(40, 401))
        k = int(rng.integers(3, 6))
        cont = [_CONTINUOUS[j] for j in rng.permutation(len(_CONTINUOUS))[: k - 1]]
        binary = _BINARY_PREDICTORS[int(rng.integers(len(_BINARY_PREDICTORS)))]
        share = float(rng.uniform(0.3, 0.7))
        preds = [(binary, lambda r, m: r.binomial(1, share, m).astype(float))] + cont
        preds = [preds[j] for j in rng.permutation(k)]
        names = [p[0] for p in preds]
        xs = np.column_stack([gen(rng, n) for _, gen in preds])
        sd_x = xs.std(axis=0, ddof=1)
        if np.any(sd_x == 0):
            continue
        sigma = float(rng.uniform(2.0, 8.0))
        beta = rng.uniform(-0.4, 0.4, k)
        neg, null = (int(j) for j in rng.choice(k, size=2, replace=False))
        beta[neg] = -float(rng.uniform(0.35, 0.6))
        beta[null] = 0.0
        coef = beta * sigma / sd_x
        y = float(rng.normal(10, 3)) + xs @ coef + rng.normal(0, sigma, n)

        # Model 1 holds the predictor with a negative effect and the one with none.
        order = [neg, null] + [j for j in rng.permutation(k) if j not in (neg, null)]
        n_models = min(int(rng.integers(2, 4)), k - 1)
        sizes = sorted({int(round(s)) for s in np.linspace(2, k, n_models)})
        if len(sizes) < n_models:
            sizes = list(range(k - n_models + 1, k + 1))
        cols = [f"Model {m + 1}" for m in range(len(sizes))]

        fits = {}
        ok = True
        for col, size in zip(cols, sizes):
            idx = order[:size]
            b, se, df = _ols(y, xs[:, idx])
            rows = [names[j] for j in idx] + ["Constant"]
            fits[col] = (rows, b, se, df)
            if round(float(b[0]), 3) > -0.001 or np.any(np.round(se, 3) < 0.001):
                ok = False
        if ok:
            break

    row_order = [names[j] for j in order] + ["Constant"]
    cells: list[Cell] = []
    df_notes: dict[str, int] = {}
    for col in cols:
        df_notes[col] = int(fits[col][3])
    for row in row_order:
        for col in cols:
            rows, b, se, df = fits[col]
            if row not in rows:
                continue
            j = rows.index(row)
            t = float(b[j] / se[j])
            p = float(2 * stats.t.sf(abs(t), df))
            marker = next((m for m, lvl in levels if p <= lvl), "")
            coef_raw = _signed(float(b[j]), 3, minus) + marker
            se_txt = f"{float(se[j]):.3f}"
            se_raw = se_txt if layout == "side_by_side" else f"({se_txt})"
            t_txt = _signed(t, 2, minus)
            t_raw = f"[{t_txt}]" if layout == "stacked" else t_txt
            cells += [Cell(row, col, Role.COEF, coef_raw), Cell(row, col, Role.SE, se_raw),
                      Cell(row, col, Role.T, t_raw)]
    notes = TableNotes(quote=_regression_quote(layout, legend), parens_hold="se",
                       star_legend=dict(legend), tails=2, df=df_notes, test_dist="t",
                       coef_scale="linear")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


# Descriptive ------------------------------------------------------------------------

_BINARY_ROWS = ("Male", "Employed", "Married", "Victimized in past year", "Lives with parents")
_ITEM_ROWS = ("Trust in police", "Fear of crime", "Neighborhood cohesion",
              "Perceived risk of arrest", "School attachment")
_BINARY_CODE = "coded 1 = yes, 0 = no"


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _describe(values: list[int]) -> tuple[str, str, str, str, str]:
    n = len(values)
    total = sum(values)
    mean = Fraction(total, n)
    var = Fraction(sum(v * v for v in values) * n - total * total, n * (n - 1))
    return (_round_frac(mean, 2), _round_sqrt(var, 2), str(min(values)), str(max(values)), str(n))


def make_descriptive(rng, table_id: str, layout: str) -> Table:
    binaries = [_BINARY_ROWS[j] for j in sorted(rng.choice(len(_BINARY_ROWS), 3, replace=False))]
    items = [_ITEM_ROWS[j] for j in sorted(rng.choice(len(_ITEM_ROWS), 3, replace=False))]
    data: dict[str, list[int]] = {}

    n = int(rng.integers(20, 96))
    data["Age"] = [int(v) for v in np.clip(np.rint(rng.normal(34, 12, n)), 18, 80)]
    for row in binaries:
        p = float(rng.uniform(0.15, 0.85))
        while True:
            n = int(rng.integers(20, 96))
            vals = [int(v) for v in rng.binomial(1, p, n)]
            if Fraction(5, 100) <= Fraction(sum(vals), n) <= Fraction(95, 100):
                break
        data[row] = vals
    for row in items:
        probs = rng.dirichlet(np.full(5, 2.0))
        n = int(rng.integers(20, 96))
        data[row] = [int(v) for v in rng.choice(np.arange(1, 6), size=n, p=probs)]

    cells: list[Cell] = []
    for row in ["Age", *binaries, *items]:
        mean, sd, lo, hi, n_txt = _describe(data[row])
        cells += [Cell(row, "All", Role.MEAN, mean), Cell(row, "All", Role.SD, sd),
                  Cell(row, "All", Role.MIN, lo), Cell(row, "All", Role.MAX, hi),
                  Cell(row, "All", Role.N, n_txt)]
    quote = (f"{_join(binaries)} are {_BINARY_CODE}; {_join(items)} are single items scored "
             f"from 1 to 5. N varies by item because of missing answers.")
    notes = TableNotes(quote=quote, binary_rows={r: _BINARY_CODE for r in binaries},
                       integer_rows={r: 1 for r in items})
    return Table(PAPER_ID, table_id, "descriptive", tuple(cells), notes)


# Crosstab ---------------------------------------------------------------------------

_CROSSTAB_SETS = (
    (("Violent", "Property", "Drug", "Public order"), ("Juvenile", "Adult")),
    (("Never", "Once", "Two or more times"), ("Male", "Female")),
    (("Dismissed", "Probation", "Jail", "Prison"), ("Urban", "Rural")),
    (("Released", "Probation", "Prison"), ("First offense", "Repeat offense")),
)


def make_crosstab(rng, table_id: str, layout: str) -> Table:
    cats, groups = _CROSSTAB_SETS[int(rng.integers(len(_CROSSTAB_SETS)))]
    cells: list[Cell] = []
    totals: dict[str, int] = {}
    counts: dict[tuple[str, str], int] = {}
    for g in groups:
        total = int(rng.integers(60, 401))
        probs = rng.dirichlet(np.full(len(cats), 3.0))
        draw = rng.multinomial(total, probs)
        totals[g] = total
        for c, v in zip(cats, draw):
            counts[(c, g)] = int(v)
    for c in cats:
        for g in groups:
            v = counts[(c, g)]
            cells += [Cell(c, g, Role.COUNT, str(v)),
                      Cell(c, g, Role.PERCENT, _round_frac(Fraction(100 * v, totals[g]), 1))]
    for g in groups:
        cells.append(Cell("Total", g, Role.COUNT, str(totals[g])))
    sums = tuple(SumGroup(tuple(CellKey(c, g, Role.COUNT) for c in cats),
                          CellKey("Total", g, Role.COUNT), exhaustive=True, exclusive=True)
                 for g in groups)
    quote = ("Cell entries are counts with column percentages (%). Percentages are of each "
             "column's total and may not add to 100 because of rounding.")
    notes = TableNotes(quote=quote, percent_base="column")
    return Table(PAPER_ID, table_id, "crosstab", tuple(cells), notes, sums)


# Planting ---------------------------------------------------------------------------

def _num(raw: str) -> tuple[str, str, str, str]:
    """Split a printed number into (open bracket, sign, digits, close bracket and marker)."""
    s = raw.strip()
    open_b = s[0] if s and s[0] in "([" else ""
    body = s[len(open_b):]
    sign = body[0] if body and body[0] in MINUS_CHARS else ""
    digits = body[len(sign):]
    end = len(digits)
    while end > 0 and not digits[end - 1].isdigit():
        end -= 1
    return open_b, sign, digits[:end], digits[end:]


def _plant_stars(table: Table, rng) -> tuple[Table, PlantedError]:
    legend = table.notes.star_legend
    if not legend:
        raise ValueError("the table has no star legend")
    strongest = min(legend.items(), key=lambda kv: kv[1])[0]
    cands = []
    for c in table.cells:
        if c.role != Role.COEF or c.marker:
            continue
        se = table.get(c.row_label, c.col_label, Role.SE)
        if se is None:
            continue
        _, t_hi = abs_ratio_bounds(interval(c.printed), interval(se.printed, floor=_ZERO))
        if t_hi < 1.5:
            cands.append(c)
    if not cands:
        raise ValueError("no coefficient has an upper bound on |t| below 1.5")
    c = cands[int(rng.integers(len(cands)))]
    new = c.raw + strongest
    desc = (f"Changed the coefficient of {c.row_label!r} in {c.col_label!r} from {c.raw!r} "
            f"to {new!r}.")
    return _replace_cell(table, c.key, new), PlantedError(CheckType.STARS, (c.key,), desc)


def _outside(v: Decimal, t_lo: float, t_hi: float, margin: float = 0.05) -> bool:
    lo, hi = float(v) - 0.005, float(v) + 0.005
    return lo > t_hi + margin or hi < t_lo - margin


def _plant_test_stat(table: Table, rng) -> tuple[Table, PlantedError]:
    cands = [c for c in table.cells if c.role == Role.T]
    for j in rng.permutation(len(cands)):
        c = cands[int(j)]
        coef = table.get(c.row_label, c.col_label, Role.COEF)
        se = table.get(c.row_label, c.col_label, Role.SE)
        if coef is None or se is None or c.value is None:
            continue
        t_lo, t_hi = abs_ratio_bounds(interval(coef.printed), interval(se.printed, floor=_ZERO))
        t_abs = abs(c.value)
        chosen = None
        for add in (1, 2):
            v = (t_abs * Decimal("1.5") + add).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if not _outside(v, t_lo, t_hi):
                break                   # inside the range coefficient ÷ SE allows
            if _outside(v, t_lo ** 2, t_hi ** 2):
                chosen = v
                break
        if chosen is None:
            continue
        open_b, sign, digits, tail = _num(c.raw)
        new = f"{open_b}{sign}{chosen}{tail}"
        desc = (f"Changed the test statistic of {c.row_label!r} in {c.col_label!r} from "
                f"{c.raw!r} to {new!r}.")
        return _replace_cell(table, c.key, new), PlantedError(CheckType.TEST_STAT, (c.key,), desc)
    raise ValueError("no test statistic can be changed to a value outside every reading")


def _plant_binary_sd(table: Table, rng) -> tuple[Table, PlantedError]:
    cands = []
    for row in table.notes.binary_rows:
        for col in table.cols():
            mean, sd, n = (table.get(row, col, r) for r in (Role.MEAN, Role.SD, Role.N))
            if mean is None or sd is None or n is None or mean.value is None or n.value is None:
                continue
            if Decimal("0.05") <= mean.value <= Decimal("0.95") and int(n.value) >= 2:
                cands.append((mean, sd, int(n.value)))
    if not cands:
        raise ValueError("no yes/no row has a mean between .05 and .95")
    mean, sd, n = cands[int(rng.integers(len(cands)))]
    iv = interval(mean.printed)
    ends = (iv.lo * (1 - iv.lo), iv.hi * (1 - iv.hi))
    var_hi = Fraction(1, 4) if iv.contains(_HALF) else max(ends)
    upper = math.sqrt(float(var_hi * Fraction(n, n - 1)))
    new = str(Decimal(repr(upper + 0.10)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    desc = (f"Changed the SD of {sd.row_label!r} in {sd.col_label!r} from {sd.raw!r} "
            f"to {new!r}.")
    return _replace_cell(table, sd.key, new), PlantedError(CheckType.BINARY_SD, (sd.key,), desc)


def _plant_grim(table: Table, rng) -> tuple[Table, PlantedError]:
    rows = list(table.notes.integer_rows)
    for j in rng.permutation(len(rows)):
        row = rows[int(j)]
        if table.notes.integer_rows[row] != 1:
            continue
        for col in table.cols():
            mean, n, lo, hi = (table.get(row, col, r) for r in (Role.MEAN, Role.N, Role.MIN, Role.MAX))
            if None in (mean, n, lo, hi) or None in (mean.value, n.value, lo.value, hi.value):
                continue
            d = mean.decimals
            step = Decimal(1).scaleb(-d)
            signs = (1, -1) if rng.integers(2) else (-1, 1)
            for k in range(1, 10 ** d):
                found = None
                for s in signs:
                    v = mean.value + s * k * step
                    if lo.value <= v <= hi.value and not grim_consistent(
                            parse_printed(str(v)), int(n.value)):
                        found = v
                        break
                if found is not None:
                    new = str(found)
                    desc = (f"Changed the mean of {row!r} in {col!r} from {mean.raw!r} "
                            f"to {new!r}.")
                    return (_replace_cell(table, mean.key, new),
                            PlantedError(CheckType.GRIM, (mean.key,), desc))
                if mean.value - k * step < lo.value and mean.value + k * step > hi.value:
                    break
    raise ValueError("no whole-number row has a mean that can be moved to an impossible value")


def _plant_counts(table: Table, rng) -> tuple[Table, PlantedError]:
    parts = [k for g in table.sum_groups for k in g.parts]
    cands = [table.get(k.row, k.col, Role.PERCENT) for k in parts]
    cands = [c for c in cands if c is not None and c.value is not None]
    if not cands:
        raise ValueError("no category prints a percentage")
    c = cands[int(rng.integers(len(cands)))]
    v = c.value + Decimal("3.0")
    if v > 100:
        v = c.value - Decimal("3.0")
    new = str(v.quantize(Decimal(1).scaleb(-c.decimals)))
    desc = (f"Changed the percentage of {c.row_label!r} in {c.col_label!r} from {c.raw!r} "
            f"to {new!r}.")
    return _replace_cell(table, c.key, new), PlantedError(CheckType.COUNTS, (c.key,), desc)


_PLANTERS = {
    CheckType.STARS: _plant_stars,
    CheckType.TEST_STAT: _plant_test_stat,
    CheckType.BINARY_SD: _plant_binary_sd,
    CheckType.GRIM: _plant_grim,
    CheckType.COUNTS: _plant_counts,
}
_MAKER_FOR_CHECK = {
    CheckType.STARS: make_regression,
    CheckType.TEST_STAT: make_regression,
    CheckType.BINARY_SD: make_descriptive,
    CheckType.GRIM: make_descriptive,
    CheckType.COUNTS: make_crosstab,
}
_MAKERS = {"regression": make_regression, "descriptive": make_descriptive,
           "crosstab": make_crosstab}


def plant(table: Table, check: CheckType, rng) -> tuple[Table, PlantedError]:
    """A copy of the table with one cell changed so the given check must catch it.
    Raises ValueError when the table holds nothing suitable for that check."""
    return _PLANTERS[CheckType(check)](table, rng)


# Suites -----------------------------------------------------------------------------

def generate_suite(seed: int, n_tables: int) -> list[SynthTable]:
    suite: list[SynthTable] = []
    for i in range(n_tables):
        rng = np.random.default_rng([seed, i])
        layout = LAYOUTS[i % len(LAYOUTS)]
        table_id = f"S{i:03d}"
        if i % 2 == 0:
            kind = _KINDS[(i // 2) % len(_KINDS)]
            suite.append(SynthTable(_MAKERS[kind](rng, table_id, layout), layout, None))
            continue
        check = _PLANT_ORDER[(i // 2) % len(_PLANT_ORDER)]
        for _ in range(_MAX_REDRAWS):
            table = _MAKER_FOR_CHECK[check](rng, table_id, layout)
            try:
                planted, err = plant(table, check, rng)
            except ValueError:
                continue
            suite.append(SynthTable(planted, layout, err))
            break
        else:
            raise RuntimeError(f"table {table_id}: no suitable table in {_MAX_REDRAWS} draws")
    return suite


def synth_to_dict(st: SynthTable) -> dict:
    planted = None
    if st.planted is not None:
        planted = {
            "check": st.planted.check.value,
            "cells": [[k.row, k.col, k.role.value] for k in st.planted.cells],
            "description": st.planted.description,
        }
    d = {"table": table_to_dict(st.table), "layout": st.layout, "variant": st.variant,
         "planted": planted}
    if st.page:
        d["page"] = [list(e) for e in st.page]
    return d


def synth_from_dict(d: dict) -> SynthTable:
    p = d.get("planted")
    planted = None
    if p is not None:
        planted = PlantedError(CheckType(p["check"]),
                               tuple(CellKey(r, c, Role(role)) for r, c, role in p["cells"]),
                               p["description"])
    page = tuple(tuple(e) for e in d.get("page", ()))
    return SynthTable(table_from_dict(d["table"]), d["layout"], planted, d.get("variant"), page)


def write_suite(suite: list[SynthTable], out_dir: Path) -> None:
    truth = Path(out_dir) / "truth"
    truth.mkdir(parents=True, exist_ok=True)
    for st in suite:
        text = json.dumps(synth_to_dict(st), ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        (truth / f"{st.table.table_id}.json").write_text(text, encoding="utf-8")

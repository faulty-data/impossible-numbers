"""Honest tables: correct tables reported in ways that make plain arithmetic look wrong.

Each variant simulates data, fits the model a careful paper would fit, and prints the
table the way that paper would print it: odds ratios, one-tailed tests, standardised
coefficients, bootstrap inference, weighted percentages, imputed data and so on. The
notes hold what a correct transcription of the table would hold, and nothing more, and
notes.quote says in a paper's words everything the other notes record. No check may
raise anything on these tables: a flag on one of them is a false alarm.

Table k of variant v (counting variants from 1) is drawn from its own generator,
numpy.random.default_rng([seed, v, k]).
"""
from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
from scipy import stats

from ..checks.base import is_ancillary_row
from ..checks.grim import grim_consistent
from ..model import Cell, CellKey, Role, SumGroup, Table, TableNotes
from ..parse import parse_printed
from .generate import (
    _BINARY_CODE,
    _BINARY_PREDICTORS,
    _BINARY_ROWS,
    _CONTINUOUS,
    _CROSSTAB_SETS,
    _ITEM_ROWS,
    _MAX_REDRAWS,
    _STAR_LEGEND,
    LAYOUTS,
    SynthTable,
    _join,
    _ols,
    _round_frac,
    _round_sqrt,
    _signed,
)

VARIANTS: tuple[str, ...] = (
    "odds_ratios_stated",
    "odds_ratios_unstated_nested",
    "odds_ratios_unstated_singles",
    "rate_ratios_in_header",
    "standardized_betas",
    "bootstrap_inference",
    "one_tailed",
    "normal_stars_small_sample",
    "t_in_parentheses",
    "confidence_intervals",
    "p_values_printed",
    "reference_rows_and_fit_block",
    "multi_response_crosstab",
    "crosstab_with_missing_row",
    "weighted_crosstab",
    "binary_as_percent",
    "multi_item_scales",
    "imputed_means",
    "shared_n_with_missing_answers",
    "prorated_scales",
    "panel_between_within",
    "rounded_counts",
    "odds_ratios_with_wald_intervals",
    "odds_ratios_with_intervals_method_unstated",
    "odds_ratios_with_z",
    "ten_percent_marker_with_interval",
    "one_tailed_stars_with_intervals",
)

PAPER_ID = "synthetic-honest"
_LEVELS = sorted(_STAR_LEGEND.items(), key=lambda kv: kv[1])     # strongest first
_LEGEND_TEXT = ", ".join(f"{m} p < {str(v)[1:]}" for m, v in sorted(_STAR_LEGEND.items(),
                                                                    key=lambda kv: -kv[1]))
_PRINTED_MIN = 0.0005          # a value below this prints as 0.000 at 3 decimals


class _Redraw(Exception):
    """The draw cannot be printed as the variant needs; draw again."""


def _redraw(maker, rng, *args):
    for _ in range(_MAX_REDRAWS):
        try:
            return maker(rng, *args)
        except _Redraw:
            continue
    raise RuntimeError(f"no suitable draw in {_MAX_REDRAWS} attempts")


# Printing ---------------------------------------------------------------------------

def _marker(p: float) -> str:
    return next((m for m, lvl in _LEVELS if p < lvl), "")


def _num(x: float, d: int = 3) -> str:
    s = _signed(float(x), d, "-")
    return s[1:] if s.startswith("-") and float(s) == 0 else s      # never "-0.000"


def _se(x: float) -> str:
    if x < _PRINTED_MIN:
        raise _Redraw
    return f"({x:.3f})"


def _p_text(p: float) -> str:
    return "<.001" if p < _PRINTED_MIN else f"{p:.3f}"


def _n_cells(cols: list[str], ns: dict[str, int]) -> list[Cell]:
    return [Cell("N", col, Role.N, str(ns[col])) for col in cols]


_FIT_ROWS = ("Variance: neighbourhood intercept", "R²", "Adjusted R²")


def _check_labels(table: Table) -> None:
    """Ordinary coefficient rows must not read as ancillary; the fit block must."""
    for row in dict.fromkeys(c.row_label for c in table.cells if c.role == Role.COEF):
        if is_ancillary_row(row) != (row in _FIT_ROWS):
            raise AssertionError(f"row label {row!r} is misread as ancillary or not")


# Data -------------------------------------------------------------------------------

def _predictors(rng, n: int, k: int) -> tuple[list[str], np.ndarray]:
    """k predictors as in generate.py: one yes/no predictor and k - 1 continuous ones."""
    cont = [_CONTINUOUS[j] for j in rng.permutation(len(_CONTINUOUS))[: k - 1]]
    binary = _BINARY_PREDICTORS[int(rng.integers(len(_BINARY_PREDICTORS)))]
    share = float(rng.uniform(0.3, 0.7))
    cols = [(binary, rng.binomial(1, share, n).astype(float))]
    cols += [(name, gen(rng, n)) for name, gen in cont]
    order = rng.permutation(k)
    names = [cols[int(j)][0] for j in order]
    xs = np.column_stack([cols[int(j)][1] for j in order])
    if np.any(xs.std(axis=0, ddof=1) == 0):
        raise _Redraw
    return names, xs


def _linear_predictor(rng, xs: np.ndarray, per_sd: tuple[float, float]) -> np.ndarray:
    """Effects drawn per standard deviation of each predictor, centred on the mean."""
    sd = xs.std(axis=0, ddof=1)
    u = rng.uniform(*per_sd, xs.shape[1]) * rng.choice([-1.0, 1.0], xs.shape[1])
    coef = u / sd
    return (xs - xs.mean(axis=0)) @ coef


def _irls(y: np.ndarray, x: np.ndarray, family: str):
    """Logistic or Poisson regression by iteratively reweighted least squares.
    Returns (b, se) with the constant last, or None when the fit does not converge."""
    X = np.column_stack([x, np.ones(len(y))])
    b = np.zeros(X.shape[1])
    if family == "poisson":
        b[-1] = math.log(max(float(y.mean()), 1e-3))
    for _ in range(100):
        eta = X @ b
        if family == "logit":
            mu = 1.0 / (1.0 + np.exp(-eta))
            w = mu * (1.0 - mu)
        else:
            mu = np.exp(eta)
            w = mu
        if not np.all(np.isfinite(w)) or np.any(w < 1e-12):
            return None
        z = eta + (y - mu) / w
        xtw = X.T * w
        try:
            new = np.linalg.solve(xtw @ X, xtw @ z)
        except np.linalg.LinAlgError:
            return None
        if not np.all(np.isfinite(new)):
            return None
        done = np.max(np.abs(new - b)) < 1e-10
        b = new
        if done:
            break
    else:
        return None
    eta = X @ b
    mu = 1.0 / (1.0 + np.exp(-eta)) if family == "logit" else np.exp(eta)
    w = mu * (1.0 - mu) if family == "logit" else mu
    cov = np.linalg.inv((X.T * w) @ X)
    se = np.sqrt(np.diag(cov))
    if not np.all(np.isfinite(se)):
        return None
    return b, se


def _wald_p(b: float, se: float) -> float:
    return float(2 * stats.norm.sf(abs(b / se)))


def _t_p(b: float, se: float, df: int, tails: int = 2) -> float:
    return float(tails * stats.t.sf(abs(b / se), df))


# Exponentiated coefficients (variants 1 to 4) ------------------------------------------

def _logit_data(rng, n: int, k: int):
    names, xs = _predictors(rng, n, k)
    eta = _linear_predictor(rng, xs, (0.05, 0.6))
    base = float(rng.uniform(-1.4, 0.4))          # prevalence between about .2 and .6
    y = rng.binomial(1, 1.0 / (1.0 + np.exp(-(base + eta)))).astype(float)
    return names, xs, y


def _ratio_cells(row: str, col: str, b: float, se: float) -> list[Cell]:
    """An exponentiated coefficient, the SE of the ratio (ratio × SE) and stars from the Wald z."""
    ratio = math.exp(b)
    if ratio < _PRINTED_MIN:
        raise _Redraw
    return [Cell(row, col, Role.COEF, _num(ratio) + _marker(_wald_p(b, se))),
            Cell(row, col, Role.SE, _se(ratio * se))]


def _fit(y, x, family):
    fit = _irls(y, x, family)
    if fit is None:
        raise _Redraw
    return fit


def _odds_ratios_stated(rng, table_id: str) -> Table:
    n = int(rng.integers(300, 1001))
    k = int(rng.integers(3, 6))
    names, xs, y = _logit_data(rng, n, k)
    b, se = _fit(y, xs, "logit")
    rows = names + ["Constant"]
    cells = [c for j, row in enumerate(rows) for c in _ratio_cells(row, "Model 1", b[j], se[j])]
    cells += _n_cells(["Model 1"], {"Model 1": n})
    quote = ("Odds ratios from logistic regression, with standard errors of the odds ratios in "
             f"parentheses. {_LEGEND_TEXT} (two-tailed Wald z tests).")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_STAR_LEGEND), tails=2,
                       test_dist="z", coef_scale="odds_ratio")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


def _odds_ratios_unstated_nested(rng, table_id: str) -> Table:
    n = int(rng.integers(300, 1001))
    names, xs, y = _logit_data(rng, n, 3)
    cols = {"Model 1": [0], "Model 2": [0, 1, 2]}
    fits = {col: _fit(y, xs[:, idx], "logit") for col, idx in cols.items()}
    cells: list[Cell] = []
    for j, row in enumerate(names):
        for col, idx in cols.items():
            if j in idx:
                b, se = fits[col]
                cells += _ratio_cells(row, col, b[idx.index(j)], se[idx.index(j)])
    for col in cols:
        b, se = fits[col]
        cells += _ratio_cells("Constant", col, b[-1], se[-1])
    cells += _n_cells(list(cols), {c: n for c in cols})
    quote = ("Logistic regression models; standard errors in parentheses. "
             f"{_LEGEND_TEXT} (two-tailed Wald z tests).")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_STAR_LEGEND), tails=2,
                       test_dist="z")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


def _odds_ratios_unstated_singles(rng, table_id: str) -> Table:
    n = int(rng.integers(300, 1001))
    names, xs, y = _logit_data(rng, n, 3)
    cols = [f"Model {j + 1}" for j in range(3)]
    cells: list[Cell] = []
    for j, (row, col) in enumerate(zip(names, cols)):
        b, se = _fit(y, xs[:, [j]], "logit")
        cells += _ratio_cells(row, col, b[0], se[0])
    cells += _n_cells(cols, {c: n for c in cols})
    quote = ("Three logistic regression models, each with one predictor; constants are not "
             f"shown. Standard errors in parentheses. {_LEGEND_TEXT} (two-tailed Wald z tests).")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_STAR_LEGEND), tails=2,
                       test_dist="z")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


def _rate_ratios_in_header(rng, table_id: str) -> Table:
    n = int(rng.integers(200, 801))
    k = int(rng.integers(3, 6))
    names, xs = _predictors(rng, n, k)
    eta = _linear_predictor(rng, xs, (0.05, 0.4))
    base = float(rng.uniform(0.0, 1.4))           # about 1 to 4 offences on average
    y = rng.poisson(np.exp(base + eta)).astype(float)
    b, se = _fit(y, xs, "poisson")
    rows = names + ["Constant"]
    cells = [c for j, row in enumerate(rows) for c in _ratio_cells(row, "IRR", b[j], se[j])]
    cells += _n_cells(["IRR"], {"IRR": n})
    quote = ("Poisson regression of the number of offences reported in the past year; standard "
             f"errors in parentheses. {_LEGEND_TEXT} (two-tailed Wald z tests).")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_STAR_LEGEND), tails=2,
                       test_dist="z")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


# OLS (variants 5 to 11) -----------------------------------------------------------------

def _ols_data(rng, n_lo: int, n_hi: int):
    n = int(rng.integers(n_lo, n_hi + 1))
    k = int(rng.integers(3, 6))
    names, xs = _predictors(rng, n, k)
    sigma = float(rng.uniform(2.0, 8.0))
    sd = xs.std(axis=0, ddof=1)
    u = rng.uniform(0.0, 0.5, k) * rng.choice([-1.0, 1.0], k)
    y = float(rng.normal(10, 3)) + xs @ (u * sigma / sd) + rng.normal(0, sigma, n)
    return n, names, xs, y


def _ols_models(rng, n, names, xs, y):
    """One model with every predictor, or two nested models; constant last in each."""
    k = len(names)
    if rng.integers(2):
        cols = {"Model 1": list(range(k))}
    else:
        cols = {"Model 1": list(range((k + 1) // 2)), "Model 2": list(range(k))}
    fits = {}
    for col, idx in cols.items():
        b, se, df = _ols(y, xs[:, idx])
        if np.any(np.abs(b) < _PRINTED_MIN) or np.any(se < _PRINTED_MIN):
            raise _Redraw
        fits[col] = ([names[j] for j in idx] + ["Constant"], b, se, int(df))
    return fits


def _ols_cells(fits, row_cells) -> list[Cell]:
    """Cells row by row; row_cells(row, col, b, se, df) gives the cells of one coefficient."""
    rows = list(dict.fromkeys(r for col in fits for r in fits[col][0] if r != "Constant"))
    cells: list[Cell] = []
    for row in rows + ["Constant"]:
        for col, (rws, b, se, df) in fits.items():
            if row in rws:
                j = rws.index(row)
                cells += row_cells(row, col, float(b[j]), float(se[j]), df)
    return cells


def _ols_notes(quote: str, fits, **kw) -> TableNotes:
    kw.setdefault("tails", 2)
    kw.setdefault("test_dist", "t")
    kw.setdefault("coef_scale", "linear")
    return TableNotes(quote=quote, parens_hold=kw.pop("parens_hold", "se"),
                      star_legend=dict(_STAR_LEGEND),
                      df={col: f[3] for col, f in fits.items()}, **kw)


def _ns(fits, n):
    return _n_cells(list(fits), {col: n for col in fits})


def _standardized_betas(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 60, 400)
    fits = _ols_models(rng, n, names, xs, y)
    sd_x = dict(zip(names, xs.std(axis=0, ddof=1)))
    sd_y = float(y.std(ddof=1))
    cells: list[Cell] = []
    for row in names:
        for col, (rws, b, se, df) in fits.items():
            if row in rws:
                j = rws.index(row)
                beta = float(b[j]) * sd_x[row] / sd_y
                cells += [Cell(row, col, Role.COEF, _num(beta) + _marker(_t_p(b[j], se[j], df))),
                          Cell(row, col, Role.SE, _se(float(se[j])))]
    cells += _ns(fits, n)
    quote = ("Standardized OLS coefficients (β), with the standard errors of the unstandardized "
             f"coefficients in parentheses. {_LEGEND_TEXT} (two-tailed t tests).")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_STAR_LEGEND), tails=2,
                       test_dist="t", df={col: f[3] for col, f in fits.items()},
                       coef_scale="standardized")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


def _bootstrap_inference(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 60, 400)
    fits = _ols_models(rng, n, names, xs, y)
    boot = {}
    draws = [rng.integers(0, n, n) for _ in range(200)]
    name_ix = {nm: j for j, nm in enumerate(names)}
    for col, (rws, b, se, df) in fits.items():
        idx = [name_ix[r] for r in rws[:-1]]
        bs = np.array([_ols(y[d], xs[d][:, idx])[0] for d in draws])
        boot[col] = bs

    def row_cells(row, col, b, se, df):
        bs = boot[col][:, fits[col][0].index(row)]
        marker = ""
        for m, lvl in _LEVELS:
            lo, hi = np.quantile(bs, [lvl / 2, 1 - lvl / 2])
            if lo > 0 or hi < 0:
                marker = m
                break
        return [Cell(row, col, Role.COEF, _num(b) + marker),
                Cell(row, col, Role.SE, _se(float(bs.std(ddof=1))))]

    cells = _ols_cells(fits, row_cells) + _ns(fits, n)
    quote = ("Unstandardized OLS coefficients, with bootstrap standard errors (200 resamples) in "
             f"parentheses. {_LEGEND_TEXT}: the bootstrap percentile interval at that level "
             "excludes zero.")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_STAR_LEGEND), tails=2,
                       coef_scale="linear", inference="bootstrap")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


def _plain(row, col, b, se, df, tails=2):
    return [Cell(row, col, Role.COEF, _num(b) + _marker(_t_p(b, se, df, tails))),
            Cell(row, col, Role.SE, _se(se))]


def _one_tailed(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 60, 400)
    fits = _ols_models(rng, n, names, xs, y)
    if not any(_marker(_t_p(b[j], se[j], df, 1)) != _marker(_t_p(b[j], se[j], df, 2))
               for _, b, se, df in fits.values() for j in range(len(b))):
        raise _Redraw
    cells = _ols_cells(fits, lambda r, c, b, se, df: _plain(r, c, b, se, df, tails=1))
    cells += _ns(fits, n)
    quote = ("Unstandardized OLS coefficients, with standard errors in parentheses. "
             f"{_LEGEND_TEXT} (one-tailed t tests).")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), _ols_notes(quote, fits, tails=1))


def _normal_stars_small_sample(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 25, 40)
    fits = _ols_models(rng, n, names, xs, y)
    if not any(_marker(_wald_p(b[j], se[j])) != _marker(_t_p(b[j], se[j], df))
               for _, b, se, df in fits.values() for j in range(len(b))):
        raise _Redraw

    def row_cells(row, col, b, se, df):
        return [Cell(row, col, Role.COEF, _num(b) + _marker(_wald_p(b, se))),
                Cell(row, col, Role.SE, _se(se))]

    cells = _ols_cells(fits, row_cells) + _ns(fits, n)
    quote = ("Unstandardized OLS coefficients, with standard errors in parentheses. "
             f"{_LEGEND_TEXT} (two-tailed tests).")
    return Table(PAPER_ID, table_id, "regression", tuple(cells),
                 _ols_notes(quote, fits, test_dist=None))


def _t_in_parentheses(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 60, 400)
    fits = _ols_models(rng, n, names, xs, y)

    def row_cells(row, col, b, se, df):
        return [Cell(row, col, Role.COEF, _num(b) + _marker(_t_p(b, se, df))),
                Cell(row, col, Role.PAREN, f"({_num(b / se, 2)})")]

    cells = _ols_cells(fits, row_cells) + _ns(fits, n)
    quote = ("Unstandardized OLS coefficients, with t statistics in parentheses. "
             f"{_LEGEND_TEXT} (two-tailed t tests).")
    return Table(PAPER_ID, table_id, "regression", tuple(cells),
                 _ols_notes(quote, fits, parens_hold="t"))


def _confidence_intervals(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 60, 400)
    fits = _ols_models(rng, n, names, xs, y)

    def row_cells(row, col, b, se, df):
        half = float(stats.t.isf(0.025, df)) * se
        return _plain(row, col, b, se, df) + [
            Cell(row, col, Role.CI_LOW, _num(b - half)), Cell(row, col, Role.CI_HIGH, _num(b + half))]

    cells = _ols_cells(fits, row_cells) + _ns(fits, n)
    quote = ("Unstandardized OLS coefficients, with standard errors in parentheses and 95% "
             f"confidence intervals from the t distribution. {_LEGEND_TEXT} (two-tailed t tests).")
    return Table(PAPER_ID, table_id, "regression", tuple(cells),
                 _ols_notes(quote, fits, ci_level=0.95, ci_method="t"))


def _p_values_printed(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 60, 400)
    fits = _ols_models(rng, n, names, xs, y)

    def row_cells(row, col, b, se, df):
        return _plain(row, col, b, se, df) + [Cell(row, col, Role.P, _p_text(_t_p(b, se, df)))]

    cells = _ols_cells(fits, row_cells) + _ns(fits, n)
    quote = ("Unstandardized OLS coefficients, with standard errors in parentheses and two-tailed "
             f"p-values from t tests. {_LEGEND_TEXT}.")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), _ols_notes(quote, fits))


# Random-intercept model with a reference row and a fit block (variant 12) ------------------

_TENURE = ("Owner", "Private renter", "Social renter")


def _reference_rows_and_fit_block(rng, table_id: str) -> Table:
    n_groups = int(rng.integers(50, 81))
    m = int(rng.integers(6, 13))
    n = n_groups * m
    group = np.repeat(np.arange(n_groups), m)
    cont = [_CONTINUOUS[j] for j in rng.permutation(len(_CONTINUOUS))[:2]]
    tenure = rng.choice(3, size=n, p=rng.dirichlet(np.full(3, 4.0)))
    if np.min(np.bincount(tenure, minlength=3)) < 5:
        raise _Redraw
    dummies = np.column_stack([(tenure == 1), (tenure == 2)]).astype(float)
    xc = np.column_stack([gen(rng, n) for _, gen in cont])
    if np.any(xc.std(axis=0, ddof=1) == 0):
        raise _Redraw
    x = np.column_stack([dummies, xc])
    names = list(_TENURE[1:]) + [c[0] for c in cont]
    sigma = float(rng.uniform(2.0, 8.0))
    tau = sigma * math.sqrt(float(rng.uniform(0.5, 1.0)))
    sd = x.std(axis=0, ddof=1)
    u = rng.uniform(0.0, 0.5, x.shape[1]) * rng.choice([-1.0, 1.0], x.shape[1])
    y = (float(rng.normal(10, 3)) + x @ (u * sigma / sd) + rng.normal(0, tau, n_groups)[group]
         + rng.normal(0, sigma, n))

    # Variance components by the ANOVA method on the OLS residuals.
    X = np.column_stack([x, np.ones(n)])
    b_ols, *_ = np.linalg.lstsq(X, y, rcond=None)
    r = y - X @ b_ols
    r_bar = r.reshape(n_groups, m).mean(axis=1)
    msw = float(((r - r_bar[group]) ** 2).sum()) / (n - n_groups)
    msb = m * float(((r_bar - r_bar.mean()) ** 2).sum()) / (n_groups - 1)
    tau2 = (msb - msw) / m
    tau2_se = math.sqrt(2.0 / m ** 2 * (msb ** 2 / (n_groups - 1) + msw ** 2 / (n - n_groups)))
    if tau2 <= 0 or tau2 < 4 * tau2_se:
        raise _Redraw

    # Feasible GLS: quasi-demeaning by neighbourhood.
    theta = 1.0 - math.sqrt(msw / (msw + m * tau2))
    def demean(a):
        means = a.reshape(n_groups, m, -1).mean(axis=1)
        return a - theta * means[group]
    Xs, ys = demean(X), demean(y[:, None])[:, 0]
    b, *_ = np.linalg.lstsq(Xs, ys, rcond=None)
    p = X.shape[1]
    df = n - p
    s2 = float(((ys - Xs @ b) ** 2).sum()) / df
    se = np.sqrt(s2 * np.diag(np.linalg.inv(Xs.T @ Xs)))
    if np.any(np.abs(b) < _PRINTED_MIN) or np.any(se < _PRINTED_MIN):
        raise _Redraw
    r2 = float(np.corrcoef(X @ b, y)[0, 1] ** 2)
    adj = 1 - (1 - r2) * (n - 1) / df

    col = "Model 1"
    cells = [Cell(_TENURE[0], col, Role.COEF, "Ref.")]
    for j, row in enumerate(names + ["Constant"]):
        cells += _plain(row, col, float(b[j]), float(se[j]), df)
    cells += [Cell("Variance: neighbourhood intercept", col, Role.COEF, _num(tau2)),
              Cell("Variance: neighbourhood intercept", col, Role.SE, _se(tau2_se)),
              Cell("R²", col, Role.COEF, _num(r2)),
              Cell("Adjusted R²", col, Role.COEF, _num(adj)),
              Cell("N", col, Role.N, str(n))]
    quote = (f"Linear regression with a random intercept for each of the {n_groups} "
             "neighbourhoods, estimated by feasible GLS with ANOVA estimates of the variance "
             "components. Unstandardized coefficients, with standard errors in parentheses; "
             f"owners are the reference category. {_LEGEND_TEXT} (two-tailed t tests). R² is "
             "the squared correlation of the fitted values with the outcome.")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_STAR_LEGEND), tails=2,
                       df={col: df}, test_dist="t", coef_scale="linear")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


# Crosstabs (variants 13 to 15) --------------------------------------------------------------

_MULTI_SETS = (
    (("Police could not do anything", "Fear of reprisal", "Private matter",
      "Not serious enough"), ("Violent victimization", "Property victimization")),
    (("Family", "Friends", "Police", "Victim services"), ("Female", "Male")),
    (("Housing", "Employment", "Substance use treatment", "Mental health care"),
     ("Parole", "Probation")),
)


def _multi_response_crosstab(rng, table_id: str) -> Table:
    cats, groups = _MULTI_SETS[int(rng.integers(len(_MULTI_SETS)))]
    cells: list[Cell] = []
    sums = []
    for g in groups:
        total = int(rng.integers(60, 401))
        probs = rng.uniform(0.15, 0.6, len(cats))
        answers = rng.random((total, len(cats))) < probs
        counts = answers.sum(axis=0)
        if counts.sum() <= total or np.any(counts == 0):
            raise _Redraw
        for c, v in zip(cats, counts):
            cells += [Cell(c, g, Role.COUNT, str(int(v))),
                      Cell(c, g, Role.PERCENT, _round_frac(Fraction(100 * int(v), total), 1))]
        cells.append(Cell("Total", g, Role.COUNT, str(total)))
        sums.append(SumGroup(tuple(CellKey(c, g, Role.COUNT) for c in cats),
                             CellKey("Total", g, Role.COUNT), exhaustive=False, exclusive=False))
    quote = ("Respondents could give more than one answer, so counts add up to more than the "
             "total and percentages to more than 100. Percentages are of all respondents in "
             "each column (the column total).")
    notes = TableNotes(quote=quote, percent_base="column")
    return Table(PAPER_ID, table_id, "crosstab", tuple(cells), notes, tuple(sums))


def _crosstab_with_missing_row(rng, table_id: str) -> Table:
    cats, groups = _CROSSTAB_SETS[int(rng.integers(len(_CROSSTAB_SETS)))]
    rows = list(cats) + ["Missing"]
    cells: list[Cell] = []
    sums = []
    for g in groups:
        total = int(rng.integers(60, 401))
        probs = np.append(rng.dirichlet(np.full(len(cats), 3.0)) * 0.9, 0.1)
        draw = [int(v) for v in rng.multinomial(total, probs)]
        valid = sum(draw[:-1])
        if draw[-1] == 0 or valid == 0:
            raise _Redraw
        for c, v in zip(cats, draw):
            cells += [Cell(c, g, Role.COUNT, str(v)),
                      Cell(c, g, Role.PERCENT, _round_frac(Fraction(100 * v, valid), 1))]
        cells.append(Cell("Missing", g, Role.COUNT, str(draw[-1])))
        cells.append(Cell("Total", g, Role.COUNT, str(total)))
        sums.append(SumGroup(tuple(CellKey(r, g, Role.COUNT) for r in rows),
                             CellKey("Total", g, Role.COUNT), exhaustive=True, exclusive=True))
    quote = ("Cell entries are counts with column percentages (%). Percentages are of valid "
             "answers in each column and leave out missing answers; the total counts everyone, "
             "including those with missing answers.")
    notes = TableNotes(quote=quote, percent_base="column")
    return Table(PAPER_ID, table_id, "crosstab", tuple(cells), notes, tuple(sums))


def _weighted_crosstab(rng, table_id: str) -> Table:
    cats, groups = _CROSSTAB_SETS[int(rng.integers(len(_CROSSTAB_SETS)))]
    cells: list[Cell] = []
    sums = []
    for g in groups:
        total = int(rng.integers(60, 401))
        cat = rng.choice(len(cats), size=total, p=rng.dirichlet(np.full(len(cats), 3.0)))
        w = rng.uniform(0.4, 2.5, total)
        w_all = Fraction(float(w.sum()))
        for j, c in enumerate(cats):
            v = int((cat == j).sum())
            pct = Fraction(float(w[cat == j].sum())) * 100 / w_all
            cells += [Cell(c, g, Role.COUNT, str(v)), Cell(c, g, Role.PERCENT, _round_frac(pct, 1))]
        cells.append(Cell("Total", g, Role.COUNT, str(total)))
        sums.append(SumGroup(tuple(CellKey(c, g, Role.COUNT) for c in cats),
                             CellKey("Total", g, Role.COUNT), exhaustive=True, exclusive=True))
    quote = ("Cell entries are unweighted counts with weighted column percentages (%). "
             "Percentages use the survey weights and are of each column's weighted total.")
    notes = TableNotes(quote=quote, percent_base="column", weighted=True)
    return Table(PAPER_ID, table_id, "crosstab", tuple(cells), notes, tuple(sums))


# Descriptive (variants 16 to 18) -------------------------------------------------------------

def _binary_as_percent(rng, table_id: str) -> Table:
    rows = [_BINARY_ROWS[j] for j in sorted(rng.choice(len(_BINARY_ROWS), 3, replace=False))]
    cells: list[Cell] = []
    for row in rows:
        p = float(rng.uniform(0.15, 0.85))
        n = int(rng.integers(20, 96))
        yes = int(rng.binomial(n, p))
        if not (Fraction(5, 100) <= Fraction(yes, n) <= Fraction(95, 100)):
            raise _Redraw
        var = Fraction(yes * n - yes * yes, n * (n - 1))        # sample variance of 0/1 values
        cells += [Cell(row, "All", Role.MEAN, _round_frac(Fraction(100 * yes, n), 1)),
                  Cell(row, "All", Role.SD, _round_sqrt(var * 10000, 1)),
                  Cell(row, "All", Role.N, str(n))]
    quote = (f"{_join(rows)} are yes/no variables ({_BINARY_CODE}) shown in percent: the mean is "
             "the percentage answering yes and the SD is in percentage points. N varies by item "
             "because of missing answers.")
    notes = TableNotes(quote=quote, binary_rows={r: _BINARY_CODE for r in rows})
    return Table(PAPER_ID, table_id, "descriptive", tuple(cells), notes)


def _multi_item_scales(rng, table_id: str) -> Table:
    rows = [_ITEM_ROWS[j] for j in sorted(rng.choice(len(_ITEM_ROWS), 3, replace=False))]
    item_counts = [int(v) for v in rng.integers(2, 4, len(rows))]
    if 2 not in item_counts:                 # a two-item scale keeps GRIM testing something
        item_counts[int(rng.integers(len(rows)))] = 2
    cells: list[Cell] = []
    ks: dict[str, int] = {}
    for row, k in zip(rows, item_counts):
        n = int(rng.integers(12, 31))
        probs = rng.dirichlet(np.full(5, 2.0))
        sums = [int(v) for v in rng.choice(np.arange(1, 6), size=(n, k), p=probs).sum(axis=1)]
        total = sum(sums)
        mean = Fraction(total, n * k)
        var = Fraction(n * sum(s * s for s in sums) - total * total, n * (n - 1) * k * k)
        cells += [Cell(row, "All", Role.MEAN, _round_frac(mean, 2)),
                  Cell(row, "All", Role.SD, _round_sqrt(var, 2)),
                  Cell(row, "All", Role.MIN, _round_frac(Fraction(min(sums), k), 2)),
                  Cell(row, "All", Role.MAX, _round_frac(Fraction(max(sums), k), 2)),
                  Cell(row, "All", Role.N, str(n))]
        ks[row] = k
    by_k = {k: [r for r in rows if ks[r] == k] for k in sorted(set(ks.values()))}
    parts = [f"{_join(rs)} {'is the average' if len(rs) == 1 else 'are averages'} of {k} items"
             for k, rs in by_k.items()]
    quote = (f"{'; '.join(parts)}, each item scored from 1 to 5. Scale scores are the mean of a "
             "respondent's items; only respondents who answered every item are included, so N "
             "varies by scale.")
    notes = TableNotes(quote=quote, integer_rows=ks)
    return Table(PAPER_ID, table_id, "descriptive", tuple(cells), notes)


def _imputed_means(rng, table_id: str) -> Table:
    rows = [_ITEM_ROWS[j] for j in sorted(rng.choice(len(_ITEM_ROWS), 3, replace=False))]
    cells: list[Cell] = []
    off_grid = False
    for row in rows:
        n = int(rng.integers(20, 96))
        n_imp = round(n / 5)
        obs = rng.choice(np.arange(1, 6), size=n - n_imp,
                         p=rng.dirichlet(np.full(5, 2.0))).astype(float)
        imp = np.empty(0)
        while len(imp) < n_imp:
            v = float(obs.mean()) + rng.normal(0, 0.8, n_imp)
            v = v[(v > 1) & (v < 5) & (v != np.round(v))]
            imp = np.append(imp, v)[:n_imp]
        vals = np.concatenate([obs, imp])
        mean_txt = _round_frac(Fraction(float(vals.mean())), 2)
        off_grid |= not grim_consistent(parse_printed(mean_txt), n)
        cells += [Cell(row, "All", Role.MEAN, mean_txt),
                  Cell(row, "All", Role.SD, _round_frac(Fraction(float(vals.std(ddof=1))), 2)),
                  Cell(row, "All", Role.MIN, _round_frac(Fraction(float(vals.min())), 2)),
                  Cell(row, "All", Role.MAX, _round_frac(Fraction(float(vals.max())), 2)),
                  Cell(row, "All", Role.N, str(n))]
    if not off_grid:
        raise _Redraw
    quote = (f"{_join(rows)} are single items scored from 1 to 5. About one answer in five was "
             "missing and was replaced by single imputation, so means, SDs and ranges are over "
             "all N respondents, imputed values included.")
    notes = TableNotes(quote=quote, integer_rows={r: 1 for r in rows}, imputed=True)
    return Table(PAPER_ID, table_id, "descriptive", tuple(cells), notes)


# A row may rest on fewer answers than the table suggests (variants 19 to 21) ------------------

def _shared_n_with_missing_answers(rng, table_id: str) -> Table:
    rows = [_ITEM_ROWS[j] for j in sorted(rng.choice(len(_ITEM_ROWS), 3, replace=False))]
    n = int(rng.integers(20, 61))
    most_missing = math.floor(Fraction(n) * Fraction(10, 100))
    cells: list[Cell] = []
    off_grid = False
    for row in rows:
        answered = n - int(rng.integers(0, most_missing + 1))
        probs = rng.dirichlet(np.full(5, 2.0))
        vals = [int(v) for v in rng.choice(np.arange(1, 6), size=answered, p=probs)]
        total = sum(vals)
        if answered < 2:
            raise _Redraw
        mean_txt = _round_frac(Fraction(total, answered), 2)
        var = Fraction(answered * sum(v * v for v in vals) - total * total,
                       answered * (answered - 1))
        off_grid |= not grim_consistent(parse_printed(mean_txt), n)
        cells += [Cell(row, "All", Role.MEAN, mean_txt),
                  Cell(row, "All", Role.SD, _round_sqrt(var, 2)),
                  Cell(row, "All", Role.N, str(n))]
    if not off_grid:
        raise _Redraw
    quote = (f"{_join(rows)} are single items scored from 1 to 5. N is the number of "
             "respondents in the sample.")
    notes = TableNotes(quote=quote, integer_rows={r: 1 for r in rows})
    return Table(PAPER_ID, table_id, "descriptive", tuple(cells), notes)


def _prorated_scales(rng, table_id: str) -> Table:
    rows = [_ITEM_ROWS[j] for j in sorted(rng.choice(len(_ITEM_ROWS), 3, replace=False))]
    ns = [int(v) for v in rng.choice(np.arange(8, 17), size=len(rows), replace=False)]
    cells: list[Cell] = []
    off_grid = False
    for row, n in zip(rows, ns):
        probs = rng.dirichlet(np.full(5, 2.0))
        items = rng.choice(np.arange(1, 6), size=(n, 3), p=probs)
        partial = rng.choice(n, size=int(rng.integers(1, 4)), replace=False)
        scores: list[Fraction] = []
        for i in range(n):
            answered = items[i, :2] if i in partial else items[i]   # two of the three items
            scores.append(Fraction(int(answered.sum()), len(answered)))
        total = sum(scores, Fraction(0))
        mean = total / n
        var = (n * sum(x * x for x in scores) - total * total) / (n * (n - 1))
        mean_txt = _round_frac(mean, 2)
        off_grid |= not grim_consistent(parse_printed(mean_txt), n, 3)
        cells += [Cell(row, "All", Role.MEAN, mean_txt),
                  Cell(row, "All", Role.SD, _round_sqrt(var, 2)),
                  Cell(row, "All", Role.N, str(n))]
    if not off_grid:
        raise _Redraw
    quote = (f"{_join(rows)} are averages of three items, each scored from 1 to 5. A respondent "
             "who answered two of a scale's three items is given the average of those two.")
    notes = TableNotes(quote=quote, integer_rows={r: 3 for r in rows})
    return Table(PAPER_ID, table_id, "descriptive", tuple(cells), notes)


_WAVES = 5


def _sd_too_small_for_01(mean_txt: str, sd_txt: str) -> bool:
    """True when the printed SD lies below the smallest SD a 0/1 variable with the printed
    mean can have (population formula, over the mean's rounding range)."""
    m = parse_printed(mean_txt)
    sd = parse_printed(sd_txt)
    half_m = Fraction(1, 2 * 10 ** m.decimals)
    half_s = Fraction(1, 2 * 10 ** sd.decimals)
    lo, hi = Fraction(m.value) - half_m, Fraction(m.value) + half_m
    var_lo = min(lo * (1 - lo), hi * (1 - hi))
    sd_hi = Fraction(sd.value) + half_s
    return sd_hi * sd_hi < var_lo


def _panel_between_within(rng, table_id: str) -> Table:
    rows = [_BINARY_ROWS[j] for j in sorted(rng.choice(len(_BINARY_ROWS), 2, replace=False))]
    n = int(rng.integers(50, 301))
    cells: list[Cell] = []
    below = False
    for row in rows:
        a, b = rng.uniform(0.5, 3.0, 2)
        propensity = rng.beta(a, b, n)
        x = rng.binomial(1, np.repeat(propensity[:, None], _WAVES, axis=1)).astype(float)
        mean = float(x.mean())
        if not (0.05 <= mean <= 0.95):
            raise _Redraw
        person = x.mean(axis=1)
        overall_sd = float(x.std(ddof=1))
        between_sd = float(person.std(ddof=1))
        within_sd = float((x - person[:, None] + mean).std(ddof=1))
        mean_txt = _round_frac(Fraction(mean), 2)
        sds = {"overall": overall_sd, "between": between_sd, "within": within_sd}
        for kind, sd in sds.items():
            sd_txt = _round_frac(Fraction(sd), 2)
            if kind != "overall":
                below |= _sd_too_small_for_01(mean_txt, sd_txt)
            label = f"{row} ({kind})"
            cells += [Cell(label, "All", Role.MEAN, mean_txt), Cell(label, "All", Role.SD, sd_txt)]
    if not below:
        raise _Redraw
    labels = list(dict.fromkeys(c.row_label for c in cells))
    quote = (f"{_join(rows)} are yes/no variables ({_BINARY_CODE}) observed for {n} people in "
             f"each of {_WAVES} waves. Each has three rows, all with the mean over every "
             "observation: overall gives the SD over all observations, between the SD of the "
             "people's own means, and within the SD of the deviations of each observation from "
             "the person's own mean.")
    notes = TableNotes(quote=quote, binary_rows={r: _BINARY_CODE for r in labels})
    return Table(PAPER_ID, table_id, "descriptive", tuple(cells), notes)


# Counts rounded to a base (variant 22) -----------------------------------------------------

def _round_to_base(rng, c: int, base: int, random: bool) -> int:
    """c rounded to a multiple of base: to the nearest (half up), or at random with chances
    that keep its expected value (down with chance (base - r)/base, up with chance r/base)."""
    r = c % base
    if r == 0:
        return c
    if random:
        return c - r + (base if rng.random() < r / base else 0)
    return c - r + (base if 2 * r >= base else 0)


def _rounded_counts(rng, table_id: str) -> Table:
    cats, groups = _CROSSTAB_SETS[int(rng.integers(len(_CROSSTAB_SETS)))]
    base, random = ((5, False), (10, False), (3, True))[int(rng.integers(3))]
    cells: list[Cell] = []
    sums = []
    off = False
    for g in groups:
        total = int(rng.integers(60, 401))
        draw = [int(v) for v in rng.multinomial(total, rng.dirichlet(np.full(len(cats), 3.0)))]
        shown = [_round_to_base(rng, v, base, random) for v in draw]
        shown_total = _round_to_base(rng, total, base, random)
        pcts = [_round_frac(Fraction(100 * v, total), 1) for v in draw]
        # Would some percentage be impossible if the printed counts were exact?
        d_lo, d_hi = sorted((sum(shown), shown_total))
        for c, pct in zip(shown, pcts):
            pv = Fraction(pct)
            lo_p, hi_p = pv - Fraction(1, 20), pv + Fraction(1, 20)
            if d_lo == 0 or hi_p < Fraction(100 * c, d_hi) or lo_p > Fraction(100 * c, d_lo):
                off = True
        for c, v, pct in zip(cats, shown, pcts):
            cells += [Cell(c, g, Role.COUNT, str(v)), Cell(c, g, Role.PERCENT, pct)]
        cells.append(Cell("Total", g, Role.COUNT, str(shown_total)))
        sums.append(SumGroup(tuple(CellKey(c, g, Role.COUNT) for c in cats),
                             CellKey("Total", g, Role.COUNT), exhaustive=True, exclusive=True))
    if not off:
        raise _Redraw
    how = (f"randomly rounded to a multiple of {base}" if random
           else f"rounded to the nearest multiple of {base}")
    quote = (f"Cell entries are counts with column percentages (%). To protect confidentiality, "
             f"all counts, totals included, are {how}; percentages are of each column's total "
             "and are calculated from the unrounded counts.")
    notes = TableNotes(quote=quote, percent_base="column")
    return Table(PAPER_ID, table_id, "crosstab", tuple(cells), notes, tuple(sums))


# Stars beside confidence intervals (variants 23 to 27) ----------------------------------------

_Z95 = float(stats.norm.isf(0.025))


def _limit(x: float) -> str:
    """A printed confidence limit; a limit that would print as zero is redrawn."""
    if abs(x) < _PRINTED_MIN:
        raise _Redraw
    return _num(x)


def _or_interval_table(rng, table_id: str, method_stated: bool) -> Table:
    n = int(rng.integers(300, 1001))
    k = int(rng.integers(3, 6))
    names, xs, y = _logit_data(rng, n, k)
    b, se = _fit(y, xs, "logit")
    rows = names + ["Constant"]
    cells: list[Cell] = []
    contains = excludes = False
    for j, row in enumerate(rows):
        bj, sj = float(b[j]), float(se[j])
        ratio, lo, hi = math.exp(bj), math.exp(bj - _Z95 * sj), math.exp(bj + _Z95 * sj)
        if ratio < _PRINTED_MIN:
            raise _Redraw
        contains |= lo < 1 < hi
        excludes |= not lo < 1 < hi
        cells += [Cell(row, "Model 1", Role.COEF, _num(ratio) + _marker(_wald_p(bj, sj))),
                  Cell(row, "Model 1", Role.CI_LOW, _limit(lo)),
                  Cell(row, "Model 1", Role.CI_HIGH, _limit(hi))]
    if not (contains and excludes):
        raise _Redraw
    cells += _n_cells(["Model 1"], {"Model 1": n})
    how = "95% Wald confidence intervals" if method_stated else "95% confidence intervals"
    quote = (f"Odds ratios from logistic regression, with {how} beside each odds ratio. "
             f"{_LEGEND_TEXT} (two-tailed Wald z tests).")
    notes = TableNotes(quote=quote, star_legend=dict(_STAR_LEGEND), tails=2, test_dist="z",
                       coef_scale="odds_ratio", ci_level=0.95,
                       ci_method="wald" if method_stated else None)
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


def _odds_ratios_with_wald_intervals(rng, table_id: str) -> Table:
    return _or_interval_table(rng, table_id, True)


def _odds_ratios_with_intervals_method_unstated(rng, table_id: str) -> Table:
    return _or_interval_table(rng, table_id, False)


def _odds_ratios_with_z(rng, table_id: str) -> Table:
    n = int(rng.integers(300, 1001))
    k = int(rng.integers(3, 6))
    names, xs, y = _logit_data(rng, n, k)
    b, se = _fit(y, xs, "logit")
    rows = names + ["Constant"]
    cells: list[Cell] = []
    for j, row in enumerate(rows):
        cells += _ratio_cells(row, "Model 1", float(b[j]), float(se[j]))
        cells.append(Cell(row, "Model 1", Role.T, _num(float(b[j] / se[j]), 2)))
    cells += _n_cells(["Model 1"], {"Model 1": n})
    quote = ("Odds ratios from logistic regression, with standard errors of the odds ratios in "
             "parentheses and the Wald z statistic of each log odds ratio. "
             f"{_LEGEND_TEXT} (two-tailed Wald z tests).")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_STAR_LEGEND), tails=2,
                       test_dist="z", coef_scale="odds_ratio")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


def _t_interval(b: float, se: float, df: int) -> tuple[float, float]:
    half = float(stats.t.isf(0.025, df)) * se
    return b - half, b + half


_LEGEND_10 = {"+": 0.10, **_STAR_LEGEND}


def _ten_percent_marker_with_interval(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 60, 400)
    fits = _ols_models(rng, n, names, xs, y)
    levels = sorted(_LEGEND_10.items(), key=lambda kv: kv[1])
    plus = False

    def row_cells(row, col, b, se, df):
        nonlocal plus
        p = _t_p(b, se, df)
        marker = next((m for m, lvl in levels if p < lvl), "")
        plus |= marker == "+"
        lo, hi = _t_interval(b, se, df)
        return [Cell(row, col, Role.COEF, _num(b) + marker), Cell(row, col, Role.SE, _se(se)),
                Cell(row, col, Role.CI_LOW, _limit(lo)), Cell(row, col, Role.CI_HIGH, _limit(hi))]

    cells = _ols_cells(fits, row_cells) + _ns(fits, n)
    if not plus:
        raise _Redraw
    quote = ("Unstandardized OLS coefficients, with standard errors in parentheses and 95% "
             "confidence intervals from the t distribution. + p < .10, "
             f"{_LEGEND_TEXT} (two-tailed t tests).")
    notes = TableNotes(quote=quote, parens_hold="se", star_legend=dict(_LEGEND_10), tails=2,
                       test_dist="t", df={col: f[3] for col, f in fits.items()},
                       coef_scale="linear", ci_level=0.95, ci_method="t")
    return Table(PAPER_ID, table_id, "regression", tuple(cells), notes)


def _one_tailed_stars_with_intervals(rng, table_id: str) -> Table:
    n, names, xs, y = _ols_data(rng, 60, 400)
    fits = _ols_models(rng, n, names, xs, y)
    starred_across_zero = False

    def row_cells(row, col, b, se, df):
        nonlocal starred_across_zero
        marker = _marker(_t_p(b, se, df, 1))
        lo, hi = _t_interval(b, se, df)
        starred_across_zero |= bool(marker) and lo < 0 < hi
        return [Cell(row, col, Role.COEF, _num(b) + marker), Cell(row, col, Role.SE, _se(se)),
                Cell(row, col, Role.CI_LOW, _limit(lo)), Cell(row, col, Role.CI_HIGH, _limit(hi))]

    cells = _ols_cells(fits, row_cells) + _ns(fits, n)
    if not starred_across_zero:
        raise _Redraw
    quote = ("Unstandardized OLS coefficients, with standard errors in parentheses and two-sided "
             f"95% confidence intervals from the t distribution. {_LEGEND_TEXT} (one-tailed t "
             "tests).")
    return Table(PAPER_ID, table_id, "regression", tuple(cells),
                 _ols_notes(quote, fits, tails=1, ci_level=0.95, ci_method="t"))


# Entry points -------------------------------------------------------------------------------

_MAKERS = dict(zip(VARIANTS, (
    _odds_ratios_stated, _odds_ratios_unstated_nested, _odds_ratios_unstated_singles,
    _rate_ratios_in_header, _standardized_betas, _bootstrap_inference, _one_tailed,
    _normal_stars_small_sample, _t_in_parentheses, _confidence_intervals, _p_values_printed,
    _reference_rows_and_fit_block, _multi_response_crosstab, _crosstab_with_missing_row,
    _weighted_crosstab, _binary_as_percent, _multi_item_scales, _imputed_means,
    _shared_n_with_missing_answers, _prorated_scales, _panel_between_within,
    _rounded_counts, _odds_ratios_with_wald_intervals, _odds_ratios_with_intervals_method_unstated,
    _odds_ratios_with_z, _ten_percent_marker_with_interval, _one_tailed_stars_with_intervals,
)))


def make_honest(rng: np.random.Generator, variant: str, table_id: str) -> Table:
    """One correct table of the given variant, drawn from rng."""
    table = _redraw(_MAKERS[variant], rng, table_id)
    _check_labels(table)
    return table


def generate_honest(seed: int, per_variant: int) -> list[SynthTable]:
    """per_variant tables of each variant, variant 1 first; table k of variant v is drawn
    from numpy.random.default_rng([seed, v, k])."""
    suite: list[SynthTable] = []
    for v, variant in enumerate(VARIANTS, start=1):
        for k in range(per_variant):
            rng = np.random.default_rng([seed, v, k])
            layout = LAYOUTS[(18 * k + v) % len(LAYOUTS)]
            table = make_honest(rng, variant, f"H{v:02d}-{k}")
            suite.append(SynthTable(table, layout, None, variant))
    return suite

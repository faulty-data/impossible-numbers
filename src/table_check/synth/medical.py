"""Made-up tables laid out the way medical papers print them: honest tables, honest tables that
today's checks flag, and tables with one planted error.

Plan: design note medical-layouts-known-answer.
"""
from __future__ import annotations

import html
import math
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import numpy as np
from scipy import stats

from ..checks.base import CheckType
from ..checks.binary_sd import sample_size_range
from ..checks.grim import grim_consistent
from ..model import Cell, CellKey, Role, SumGroup, Table, TableNotes
from ..params import Params
from ..parse import interval, parse_printed
from ..runner import run_table
from .generate import _MAX_REDRAWS, PlantedError, SynthTable, _ols, _round_frac, _round_sqrt
from .honest import _fit, _marker

PAPER_ID = "synthetic-honest"        # as honest.py; planted tables take "synthetic", as generate.py
LAYOUTS = ("header_n", "n_row")
_DASH = "–"
_LEGEND = {"*": 0.05, "**": 0.01, "***": 0.001}
_LEGEND_TEXT = "* p < 0.05, ** p < 0.01, *** p < 0.001"
_Z95 = float(stats.norm.isf(0.025))
_P = Params()


class _Redraw(Exception):
    pass


def _redraw(maker, rng, *args):
    for _ in range(_MAX_REDRAWS):
        try:
            return maker(rng, *args)
        except _Redraw:
            continue
    raise RuntimeError(f"no suitable draw in {_MAX_REDRAWS} attempts")


# Printing -------------------------------------------------------------------------

def _pct(c: int, d: int) -> str:
    return _round_frac(Fraction(100 * c, d), 1)


def _mean_sd(values: list[int], scale: int, d: int) -> tuple[str, str]:
    """Mean and sample SD of values given in units of 1/scale, rounded to d decimals."""
    n = len(values)
    total = sum(values)
    mean = Fraction(total, n * scale)
    var = Fraction(n * sum(v * v for v in values) - total * total, n * (n - 1) * scale * scale)
    m = _round_frac(abs(mean), d)
    return ("-" + m if mean < 0 and Fraction(m) != 0 else m), _round_sqrt(var, d)


def _num(x: float, d: int) -> str:
    s = f"{x:.{d}f}"
    return s[1:] if s.startswith("-") and float(s) == 0 else s


def _p_text(p: float) -> str:
    return "<0.001" if p < 0.001 else f"{p:.3f}"


class _Page:
    """Cells of the truth and the page as printed, built together."""

    def __init__(self, layout: str, arms: dict[str, int], head_extra: dict[str, str] | None = None):
        self.layout = layout
        self.arms = arms
        self.cols: dict[str, str] = {}
        for arm, n in arms.items():
            extra = (head_extra or {}).get(arm, "")
            self.cols[arm] = f"{arm} ({extra}n = {n})" if layout == "header_n" else arm
        self.cells: list[Cell] = []
        self.heads: dict[str, str] = {c: c for c in self.cols.values()}
        self.body: dict[tuple[str, str], str] = {}

    def col(self, arm: str) -> str:
        return self.cols[arm]

    def cell(self, row: str, col: str, role: Role, raw: str) -> None:
        self.cells.append(Cell(row, col, role, raw))

    def print_(self, row: str, col: str, text: str) -> None:
        self.body[(row, col)] = text

    def head(self, col: str, text: str) -> None:
        self.heads[col] = text

    def sizes(self) -> None:
        for arm, n in self.arms.items():
            self.cell("N", self.col(arm), Role.N, str(n))
            if self.layout == "n_row":
                self.print_("N", self.col(arm), str(n))

    def count_pct(self, row: str, arm: str, c: int, d: int, of: int | None = None) -> None:
        col = self.col(arm)
        pct = _pct(c, d)
        self.cell(row, col, Role.COUNT, str(c))
        if of is not None:
            self.cell(row, col, Role.N, str(of))
        self.cell(row, col, Role.PERCENT, f"({pct})")
        self.print_(row, col, f"{c}/{of} ({pct})" if of is not None else f"{c} ({pct})")

    def mean_sd(self, row: str, arm: str, values: list[int], scale: int, d: int, pm: bool) -> None:
        col = self.col(arm)
        m, s = _mean_sd(values, scale, d)
        self.cell(row, col, Role.MEAN, m)
        self.cell(row, col, Role.SD, s if pm else f"({s})")
        self.print_(row, col, f"{m} ± {s}" if pm else f"{m} ({s})")

    def p(self, row: str, raw: str, head: str = "P value") -> None:
        self.cell(row, "", Role.P, raw)
        self.print_(row, "", raw)
        self.heads.setdefault("", head)

    def page(self) -> tuple[tuple[str, str, str], ...]:
        cols = list(dict.fromkeys([*self.heads] + [c for (_, c) in self.body]))
        out = [("", c, self.heads.get(c, "")) for c in cols]
        out += [(r, c, t) for (r, c), t in self.body.items()]
        return tuple(out)


def _table(table_id: str, pg: _Page, notes: TableNotes, kind: str = "descriptive",
           sums=()) -> tuple[Table, tuple]:
    return Table(PAPER_ID, table_id, kind, tuple(pg.cells), notes, tuple(sums)), pg.page()


# Simulated people --------------------------------------------------------------------

_BINARY = (("Female", 0.35, 0.65), ("Current smoker", 0.10, 0.35), ("Diabetes", 0.10, 0.40),
           ("Hypertension", 0.30, 0.60), ("Prior myocardial infarction", 0.05, 0.20))


def _arm_sizes(rng, arms: tuple[str, ...], lo: int, hi: int) -> dict[str, int]:
    return {a: int(rng.integers(lo, hi + 1)) for a in arms}


def _age(rng, n):
    return [int(v) for v in np.clip(np.rint(rng.normal(58, 11, n)), 18, 90)]


def _bmi_tenths(rng, n):
    return [int(v) for v in np.clip(np.rint(rng.normal(280, 45, n)), 160, 500)]


def _sbp(rng, n):
    return [int(v) for v in np.clip(np.rint(rng.normal(135, 15, n)), 90, 210)]


def _binaries(rng, k: int):
    idx = sorted(int(j) for j in rng.choice(len(_BINARY), k, replace=False))
    return [(_BINARY[j][0], float(rng.uniform(_BINARY[j][1], _BINARY[j][2]))) for j in idx]


_BASE_QUOTE = "Data are mean (SD) or n (%). Percentages are of the participants in each group."
_PM_QUOTE = "Data are mean ± SD or n (%). Percentages are of the participants in each group."


def _baseline(rng, table_id: str, layout: str, arms=("Intervention", "Control"),
              pm: bool = False, p_column: bool = False, total: bool = False) -> tuple[Table, tuple]:
    sizes = _arm_sizes(rng, arms, 40, 250)
    if total:
        sizes["Total"] = sum(sizes.values())
    pg = _Page(layout, sizes)
    pg.sizes()
    data: dict[str, dict[str, list[int]]] = {a: {} for a in arms}
    bins = _binaries(rng, 3)
    for a in arms:
        n = sizes[a]
        data[a]["Age, years"] = _age(rng, n)
        data[a]["Body mass index, kg/m²"] = _bmi_tenths(rng, n)
        data[a]["Systolic blood pressure, mm Hg"] = _sbp(rng, n)
        for name, p in bins:
            data[a][name] = [int(v) for v in rng.binomial(1, p, n)]
    cols = list(arms) + (["Total"] if total else [])
    for row, scale in (("Age, years", 1), ("Body mass index, kg/m²", 10)):
        for a in cols:
            vals = sum((data[x][row] for x in arms), []) if a == "Total" else data[a][row]
            pg.mean_sd(row, a, vals, scale, 1, pm)
        if p_column:
            pg.p(row, _p_text(_anova_p([data[x][row] for x in arms])))
    for name, _ in bins:
        for a in cols:
            vals = sum((data[x][name] for x in arms), []) if a == "Total" else data[a][name]
            pg.count_pct(name, a, sum(vals), len(vals))
        if p_column:
            pg.p(name, _p_text(_chi2_p([data[x][name] for x in arms])))
    row = "Systolic blood pressure, mm Hg"
    for a in cols:
        vals = sum((data[x][row] for x in arms), []) if a == "Total" else data[a][row]
        pg.mean_sd(row, a, vals, 1, 1, pm)
    if p_column:
        pg.p(row, _p_text(_anova_p([data[x][row] for x in arms])))
    quote = _PM_QUOTE if pm else _BASE_QUOTE
    if p_column:
        quote += " P values are from tests appropriate to each variable."
    return _table(table_id, pg, TableNotes(quote=quote, percent_base="column"))


def _anova_p(groups) -> float:
    return float(stats.f_oneway(*[np.asarray(g, float) for g in groups]).pvalue)


def _chi2_p(groups) -> float:
    tab = np.array([[sum(g), len(g) - sum(g)] for g in groups])
    if np.any(tab.sum(axis=0) == 0):
        raise _Redraw
    return float(stats.chi2_contingency(tab, correction=False)[1])


# Honest variants ----------------------------------------------------------------------

def _baseline_two_arms(rng, tid, layout):
    return _baseline(rng, tid, layout)


def _baseline_plus_minus(rng, tid, layout):
    """mean ± SD, with yes/no rows printed as mean ± SD and coded 1 = yes, 0 = no."""
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 40, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    coded = {}
    for name, p in _binaries(rng, 3):
        label = f"{name} (1 = yes, 0 = no)"
        coded[label] = "coded 1 = yes, 0 = no"
        for a, n in sizes.items():
            vals = [int(v) for v in rng.binomial(1, p, n)]
            if not 0 < sum(vals) < n:
                raise _Redraw
            m, s = _mean_sd(vals, 1, 2)
            pg.cell(label, pg.col(a), Role.MEAN, m)
            pg.cell(label, pg.col(a), Role.SD, s)
            pg.print_(label, pg.col(a), f"{m} ± {s}")
    for a, n in sizes.items():
        pg.mean_sd("Age, years", a, _age(rng, n), 1, 1, True)
    quote = ("Data are mean ± SD. Yes/no variables are coded 1 = yes, 0 = no. All randomized "
             "participants had complete baseline data, so every row rests on all participants in "
             "its group.")
    notes = TableNotes(quote=quote, binary_rows=coded, n_scope="all_rows")
    return _table(tid, pg, notes)


def _median_iqr(values: list[int]) -> tuple[str, str, str]:
    a = np.asarray(values, float)
    q1, med, q3 = np.percentile(a, [25, 50, 75])
    return _num(med, 1), _num(q1, 1), _num(q3, 1)


def _medians_iqr(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 40, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    for a, n in sizes.items():
        stay = [int(v) for v in np.rint(rng.lognormal(1.6, 0.6, n))]
        med, q1, q3 = _median_iqr(stay)
        pg.print_("Length of stay, days, median (IQR)", pg.col(a), f"{med} ({q1}–{q3})")
        crp = [int(v) for v in np.rint(rng.lognormal(2.3, 0.9, n))]
        med2 = _num(float(np.median(crp)), 1)
        lo, hi = str(min(crp)), str(max(crp))
        pg.cell("C-reactive protein, mg/L, median [range]", pg.col(a), Role.MIN, lo)
        pg.cell("C-reactive protein, mg/L, median [range]", pg.col(a), Role.MAX, hi)
        pg.print_("C-reactive protein, mg/L, median [range]", pg.col(a), f"{med2} [{lo}–{hi}]")
    for name, p in _binaries(rng, 2):
        for a, n in sizes.items():
            pg.count_pct(name, a, int(rng.binomial(n, p)), n)
    quote = ("Data are median (IQR), median [range] or n (%). Percentages are of the participants "
             "in each group.")
    return _table(tid, pg, TableNotes(quote=quote, percent_base="column"))


def _se_and_ci_for_means(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 40, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    for a, n in sizes.items():
        col = pg.col(a)
        age = np.asarray(_age(rng, n), float)
        m, se = _num(age.mean(), 1), _num(age.std(ddof=1) / math.sqrt(n), 2)
        pg.cell("Age, years, mean (SE)", col, Role.MEAN, m)
        pg.cell("Age, years, mean (SE)", col, Role.SE, f"({se})")
        pg.print_("Age, years, mean (SE)", col, f"{m} ({se})")
        sbp = np.asarray(_sbp(rng, n), float)
        half = float(stats.t.isf(0.025, n - 1)) * sbp.std(ddof=1) / math.sqrt(n)
        m2, lo, hi = _num(sbp.mean(), 1), _num(sbp.mean() - half, 1), _num(sbp.mean() + half, 1)
        row = "Systolic blood pressure, mm Hg, mean (95% CI)"
        pg.cell(row, col, Role.MEAN, m2)
        pg.cell(row, col, Role.CI_LOW, lo)
        pg.cell(row, col, Role.CI_HIGH, hi)
        pg.print_(row, col, f"{m2} ({lo}–{hi})")
        fem = [int(v) for v in rng.binomial(1, 0.5, n)]
        fm = _num(sum(fem) / n, 2)
        fse = _num(math.sqrt((sum(fem) / n) * (1 - sum(fem) / n) / n), 2)
        row = "Female (1 = yes, 0 = no), mean (SE)"
        pg.cell(row, col, Role.MEAN, fm)
        pg.cell(row, col, Role.SE, f"({fse})")
        pg.print_(row, col, f"{fm} ({fse})")
    for name, p in _binaries(rng, 2):
        if name == "Female":
            continue
        for a, n in sizes.items():
            pg.count_pct(name, a, int(rng.binomial(n, p)), n)
    if not any(c.role == Role.PERCENT for c in pg.cells):
        raise _Redraw
    quote = ("Data are mean (SE), mean (95% CI) or n (%), as stated in each row. Female is coded "
             "1 = yes, 0 = no. Percentages are of the participants in each group.")
    notes = TableNotes(quote=quote, percent_base="column", ci_level=0.95,
                       binary_rows={"Female (1 = yes, 0 = no), mean (SE)": "coded 1 = yes, 0 = no"})
    return _table(tid, pg, notes)


def _weighted_rows(rng, tid, layout, standardized: bool):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 80, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    off = False
    for name, p in _binaries(rng, 3):
        for a, n in sizes.items():
            age = np.asarray(_age(rng, n), float)
            risk = 1 / (1 + np.exp(-(math.log(p / (1 - p)) + 0.06 * (age - 58))))
            y = rng.binomial(1, risk)
            if standardized:          # direct standardization over three age bands
                bands = np.digitize(age, [50, 65])
                std_w = np.array([0.45, 0.35, 0.20])
                rates = [y[bands == b].mean() if np.any(bands == b) else math.nan for b in range(3)]
                if any(math.isnan(r) for r in rates):
                    raise _Redraw
                pct = Fraction(float(sum(w * r for w, r in zip(std_w, rates)))) * 100
            else:                     # inverse-probability weights
                w = rng.uniform(0.5, 2.0, n)
                pct = Fraction(float((w * y).sum() / w.sum())) * 100
            c = int(y.sum())
            ptxt = _round_frac(pct, 1)
            off |= not (Fraction(100 * c, n) - Fraction(1, 20) <= Fraction(ptxt) <= Fraction(100 * c, n) + Fraction(1, 20))
            pg.cell(name, pg.col(a), Role.COUNT, str(c))
            pg.cell(name, pg.col(a), Role.PERCENT, f"({ptxt})")
            pg.print_(name, pg.col(a), f"{c} ({ptxt})")
    if not off:
        raise _Redraw
    if standardized:
        quote = ("Data are n (%). Counts are unweighted; percentages are directly age-standardized "
                 "(weights 0.45, 0.35 and 0.20 for ages under 50, 50 to 64 and 65 or over) and are of "
                 "the participants in each group.")
    else:
        quote = ("Data are n (%). Counts are unweighted; percentages are weighted by inverse "
                 "probability of treatment weights and are of the participants in each group.")
    return _table(tid, pg, TableNotes(quote=quote, percent_base="column", weighted=True), kind="crosstab")


def _weighted_percentages(rng, tid, layout):
    return _weighted_rows(rng, tid, layout, False)


def _standardized_percentages(rng, tid, layout):
    return _weighted_rows(rng, tid, layout, True)


def _denominators(rng, tid, layout, per_row: bool):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 40, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    shrunk = False
    for name, p in _binaries(rng, 4):
        for a, n in sizes.items():
            d = n - int(rng.binomial(n, 0.12))
            c = int(rng.binomial(d, p))
            shrunk |= d < n and c > 0
            pg.count_pct(name, a, c, d, of=d if per_row else None)
    if not shrunk:
        raise _Redraw
    if per_row:
        quote = "Data are n/N (%), where N is the number of participants with data on the item."
    else:
        quote = ("Data are n (%). Percentages are of the participants in each group with data on "
                 "the item; data were missing for up to 12% of participants.")
    # n/N (%) with an N of its own in each cell: percent_base stays unset.
    return _table(tid, pg, TableNotes(quote=quote, percent_base=None if per_row else "column"), kind="crosstab")


def _denominators_per_row(rng, tid, layout):
    return _denominators(rng, tid, layout, True)


def _denominators_in_footnote(rng, tid, layout):
    return _denominators(rng, tid, layout, False)


def _logit_trial(rng, n_by_arm: dict[str, int], base: float, effect: float):
    """Treatment, age and sex for each person, and a yes/no outcome; the adjusted log odds ratio
    of treatment with its SE, and the events per arm."""
    arms = list(n_by_arm)
    treat = np.concatenate([np.full(n_by_arm[a], 1.0 if j == 0 else 0.0) for j, a in enumerate(arms)])
    n = len(treat)
    age = rng.normal(0, 1, n)
    female = rng.binomial(1, 0.5, n).astype(float)
    eta = base + effect * treat + 0.3 * age + 0.2 * female
    y = rng.binomial(1, 1 / (1 + np.exp(-eta))).astype(float)
    b, se = _fit(y, np.column_stack([treat, age, female]), "logit")
    events, start = {}, 0
    for a in arms:
        events[a] = int(y[start:start + n_by_arm[a]].sum())
        start += n_by_arm[a]
    return float(b[0]), float(se[0]), events


_OR_COL = "Adjusted OR (95% CI)"
_OUTCOMES = ("Death or hospital admission", "Hospital admission", "Death from any cause",
             "Stroke", "Major bleeding", "Treatment failure")


def _ratio_table(rng, tid, layout, stars: bool, method_stated: bool):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 150, 400)
    pg = _Page(layout, sizes)
    pg.sizes()
    k = int(rng.integers(3, 6))
    names = [_OUTCOMES[j] for j in sorted(rng.choice(len(_OUTCOMES), k, replace=False))]
    contains = excludes = False
    # The heads are Intervention, Control, Adjusted OR (95% CI) and P value: the ratio's head is a group
    # head, and the P value column, right after it with no group head of its own, takes its col.
    pg.head(_OR_COL, _OR_COL)
    pg.head("P value", "P value")
    for name in names:
        b, se, ev = _logit_trial(rng, sizes, float(rng.uniform(-2.0, -0.5)), float(rng.uniform(-0.6, 0.3)))
        for a, n in sizes.items():
            if not 0 < ev[a] < n:
                raise _Redraw
            pg.count_pct(name, a, ev[a], n)
        or_, lo, hi = math.exp(b), math.exp(b - _Z95 * se), math.exp(b + _Z95 * se)
        p = float(2 * stats.norm.sf(abs(b / se)))
        lo_t, hi_t = _num(lo, 2), _num(hi, 2)
        if Fraction(lo_t) <= 0:
            raise _Redraw
        contains |= Fraction(lo_t) < 1 < Fraction(hi_t)
        excludes |= not Fraction(lo_t) < 1 < Fraction(hi_t)
        mark = _marker(p) if stars else ""
        coef = _num(or_, 2) + mark
        pg.cell(name, _OR_COL, Role.COEF, coef)
        pg.cell(name, _OR_COL, Role.CI_LOW, lo_t)
        pg.cell(name, _OR_COL, Role.CI_HIGH, hi_t)
        pg.print_(name, _OR_COL, f"{coef} ({lo_t}–{hi_t})")
        pg.cell(name, _OR_COL, Role.P, _p_text(p))
        pg.print_(name, "P value", _p_text(p))
    if stars and not (contains and excludes):
        raise _Redraw
    how = "95% Wald confidence intervals" if method_stated else "95% confidence intervals"
    quote = ("Events are n (%); percentages are of the participants in each group. Odds ratios "
             f"(intervention vs control) are adjusted for age and sex by logistic regression, with {how}"
             " in parentheses and two-sided Wald z tests.")
    if stars:
        quote += f" {_LEGEND_TEXT}."
    # The head Adjusted OR (95% CI) prints the pattern of its cells, so it states what the parentheses hold.
    notes = TableNotes(quote=quote, percent_base="column", parens_hold="ci", coef_scale="odds_ratio", ci_level=0.95,
                       ci_method="wald" if method_stated else None, tails=2, test_dist="z",
                       star_legend=dict(_LEGEND) if stars else {})
    return _table(tid, pg, notes, kind="regression")


def _adjusted_ratios(rng, tid, layout):
    return _ratio_table(rng, tid, layout, stars=False, method_stated=False)


def _adjusted_ratios_with_stars(rng, tid, layout):
    return _ratio_table(rng, tid, layout, stars=True, method_stated=True)


def _diff_table(rng, tid, layout, kind: str):
    """Continuous outcomes: mean (SD) per arm and the difference in means (intervention minus
    control) from linear regression on treatment and the baseline value, with its SE and p.
    kind: "adjusted_p" (Holm-adjusted p-values), "bounds" (p as <0.001 or NS) or "small"."""
    lo, hi = (12, 30) if kind == "small" else (60, 250)
    sizes = _arm_sizes(rng, ("Intervention", "Control"), lo, hi)
    pg = _Page(layout, sizes)
    pg.sizes()
    names = ["Systolic blood pressure, mm Hg", "Diastolic blood pressure, mm Hg", "Heart rate, beats/min",
             "Six-minute walk distance, m"]
    rows = []
    n = sum(sizes.values())
    treat = np.concatenate([np.ones(sizes["Intervention"]), np.zeros(sizes["Control"])])
    for name in names:
        base = rng.normal(100, 15, n)
        y = np.rint(base + float(rng.uniform(-8, 3)) * treat + rng.normal(0, 12, n))
        start = 0
        for a, m in sizes.items():
            pg.mean_sd(name, a, [int(v) for v in y[start:start + m]], 1, 1, False)
            start += m
        b, se, df = _ols(y, np.column_stack([treat, base]))
        p = float(2 * stats.t.sf(abs(b[0] / se[0]), df))
        rows.append((name, float(b[0]), float(se[0]), p, int(df)))
    if kind == "adjusted_p":
        order = sorted(range(len(rows)), key=lambda j: rows[j][3])
        adj, run = {}, 0.0
        for rank, j in enumerate(order):
            run = max(run, min(1.0, (len(rows) - rank) * rows[j][3]))
            adj[j] = run
    shown_ns = False
    for j, (name, b, se, p, df) in enumerate(rows):
        if abs(b) < 0.05 or se < 0.005:
            raise _Redraw
        pg.cell(name, "Adjusted difference", Role.COEF, _num(b, 1))
        pg.cell(name, "Adjusted difference", Role.SE, f"({_num(se, 2)})")
        pg.print_(name, "Adjusted difference / Estimate (SE)", f"{_num(b, 1)} ({_num(se, 2)})")
        if kind == "adjusted_p":
            ptxt = _p_text(adj[j])
        elif kind == "bounds" and p >= 0.05 and rng.integers(2):
            ptxt, shown_ns = "NS", True
        else:
            ptxt = _p_text(p)
        pg.cell(name, "Adjusted difference", Role.P, ptxt)
        pg.print_(name, "Adjusted difference / P value", ptxt)
    pg.head("Adjusted difference / Estimate (SE)", "Adjusted difference / Estimate (SE)")
    pg.head("Adjusted difference / P value", "Adjusted difference / P value")
    quote = ("Data are mean (SD). Differences in means (intervention minus control), on the scale of "
             "the outcome, are from linear regression adjusted for the baseline value, with standard "
             "errors in parentheses.")
    kw = dict(parens_hold="se", coef_scale="linear", tails=2)
    if kind == "adjusted_p":
        quote += " P values are two-sided and adjusted for four outcomes by Holm's method."
        kw["inference"] = "adjusted"
    elif kind == "bounds":
        df = rows[0][4]
        quote += (f" Two-sided P values are from t tests with {df} degrees of freedom; NS, not "
                  "significant (P ≥ 0.05).")
        kw.update(test_dist="t", df={"*": df}, significance_line=0.05)
    else:
        quote += " Two-sided P values are from t tests."
        kw.update(test_dist="t")
    if kind == "bounds" and not any(c.role == Role.P and c.raw.startswith("<") for c in pg.cells):
        raise _Redraw
    notes = TableNotes(quote=quote, **kw)
    return _table(tid, pg, notes, kind="regression")


def _adjusted_p_values(rng, tid, layout):
    return _diff_table(rng, tid, layout, "adjusted_p")


def _p_bounds(rng, tid, layout):
    return _diff_table(rng, tid, layout, "bounds")


def _small_trial_df_unstated(rng, tid, layout):
    return _diff_table(rng, tid, layout, "small")


def _nonparametric_p(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 40, 200)
    pg = _Page(layout, sizes)
    pg.sizes()
    stays = {}
    for a, n in sizes.items():
        stays[a] = [int(v) for v in np.rint(rng.lognormal(1.6, 0.6, n))]
        med, q1, q3 = _median_iqr(stays[a])
        pg.print_("Length of stay, days, median (IQR)", pg.col(a), f"{med} ({q1}–{q3})")
    pg.p("Length of stay, days, median (IQR)",
         _p_text(float(stats.mannwhitneyu(*stays.values()).pvalue)))
    for name, p in _binaries(rng, 3):
        cnt = {a: int(rng.binomial(n, p * 0.3)) for a, n in sizes.items()}
        for a, n in sizes.items():
            pg.count_pct(name, a, cnt[a], n)
        tab = [[cnt[a], sizes[a] - cnt[a]] for a in sizes]
        pg.p(name, _p_text(float(stats.fisher_exact(tab)[1])))
    quote = ("Data are median (IQR) or n (%). Percentages are of the participants in each group. "
             "P values are from the Mann–Whitney U test or Fisher's exact test.")
    return _table(tid, pg, TableNotes(quote=quote, percent_base="column"))


def _three_arms(rng, tid, layout):
    return _baseline(rng, tid, layout, arms=("Low dose", "High dose", "Placebo"), p_column=True,
                     total=True)


def _cluster_randomized(rng, tid, layout):
    k = {a: int(rng.integers(8, 16)) for a in ("Intervention", "Control")}
    sizes = {a: int(k[a] * rng.integers(30, 60)) for a in k}
    extra = {a: f"{k[a]} practices; " for a in k}
    pg = _Page(layout, sizes, head_extra=extra if layout == "header_n" else None)
    pg.sizes()
    if layout == "n_row":
        for a in k:
            pg.cell("Practices", pg.col(a), Role.COUNT, str(k[a]))
            pg.print_("Practices", pg.col(a), str(k[a]))
    for a in k:
        c = int(rng.integers(1, k[a]))
        pg.count_pct("Practices with a practice nurse", a, c, k[a])
    for name, p in _binaries(rng, 3):
        for a, n in sizes.items():
            pg.count_pct(name, a, int(rng.binomial(n, p)), n)
    quote = ("Cluster-randomized trial; practices were randomized. Data are n (%). Percentages are of "
             "the patients in each group, except for practices with a practice nurse, which is a "
             "percentage of practices.")
    # percent_base stays unset: one row is a percentage of practices, the others of patients.
    return _table(tid, pg, TableNotes(quote=quote), kind="crosstab")


def _crossover(rng, tid, layout):
    n = int(rng.integers(20, 80))
    sizes = {"Drug period": n, "Placebo period": n}
    pg = _Page(layout, sizes)
    pg.sizes()
    for name in ("Hypoglycaemia", "Headache", "Nausea"):
        for a in sizes:
            pg.count_pct(name, a, int(rng.binomial(n, float(rng.uniform(0.05, 0.4)))), n)
    quote = ("Crossover trial: each of the participants received both treatments. Data are the number "
             "of participants with at least one event in each period, n (%); percentages are of the "
             "participants in each period.")
    return _table(tid, pg, TableNotes(quote=quote, percent_base="column"), kind="crosstab")


def _imputed(rng, tid, layout, whole_counts: bool):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 40, 99)
    pg = _Page(layout, sizes)
    pg.sizes()
    off = False
    m_imp = 20
    for name, p in _binaries(rng, 3):
        for a, n in sizes.items():
            miss = int(rng.binomial(n, 0.15))
            obs = int(rng.binomial(n - miss, p))
            draws = [obs + int(rng.binomial(miss, p)) for _ in range(m_imp)]
            mean_c = Fraction(sum(draws), m_imp)
            pct = _round_frac(mean_c * 100 / n, 1)
            if whole_counts:
                ctxt = _round_frac(mean_c, 0)
                c = int(ctxt)
                lo, hi = Fraction(pct) - Fraction(1, 20), Fraction(pct) + Fraction(1, 20)
                off |= hi < Fraction(100 * c, n) or lo > 100
            else:
                ctxt = _round_frac(mean_c, 1)
            pg.cell(name, pg.col(a), Role.COUNT, ctxt)
            pg.cell(name, pg.col(a), Role.PERCENT, f"({pct})")
            pg.print_(name, pg.col(a), f"{ctxt} ({pct})")
    rows_i = {}
    for row in ("Pain score (0–10)", "Fatigue score (0–10)"):
        for a, n in sizes.items():
            obs = [int(v) for v in rng.integers(0, 11, n - int(rng.binomial(n, 0.15)))]
            vals = obs + list(rng.normal(np.mean(obs), 2.0, n - len(obs)))
            m = _round_frac(Fraction(float(np.mean(vals))), 2)
            s = _round_frac(Fraction(float(np.std(vals, ddof=1))), 2)
            pg.cell(row, pg.col(a), Role.MEAN, m)
            pg.cell(row, pg.col(a), Role.SD, f"({s})")
            pg.print_(row, pg.col(a), f"{m} ({s})")
        rows_i[row] = 1
    if whole_counts and not off:
        raise _Redraw
    how = "rounded to whole numbers" if whole_counts else "given to one decimal"
    quote = ("Missing values were replaced by multiple imputation (20 imputations). Data are n (%) "
             f"or mean (SD), averaged over the imputations; counts are {how}. Percentages are of the "
             "participants in each group. Pain and fatigue were scored from 0 to 10 in whole numbers.")
    notes = TableNotes(quote=quote, percent_base="column", imputed=True, integer_rows=rows_i)
    return _table(tid, pg, notes)


def _imputed_means_and_counts(rng, tid, layout):
    return _imputed(rng, tid, layout, False)


_AES = ("Headache", "Nausea", "Dizziness", "Fatigue", "Rash", "Diarrhoea")


def _ae_people(rng, sizes):
    """For each arm, the number of events of each type for each person."""
    k = int(rng.integers(3, 6))
    names = [_AES[j] for j in sorted(rng.choice(len(_AES), k, replace=False))]
    rates = {nm: float(rng.uniform(0.05, 0.35)) for nm in names}
    events = {a: {nm: rng.poisson(rates[nm], n) for nm in names} for a, n in sizes.items()}
    return names, events


def _ae_patients_and_events(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 60, 250)
    pg = _Page(layout, sizes)
    names, ev = _ae_people(rng, sizes)
    for a, n in sizes.items():
        for sub in ("Patients", "Events"):
            col = f"{pg.col(a)} / {sub}"
            pg.cell("N", col, Role.N, str(n))
            if layout == "n_row":
                pg.print_("N", col, str(n))
            pg.head(col, col)
    for nm in names + ["Any adverse event"]:
        for a, n in sizes.items():
            per = (sum(ev[a].values()) if nm == "Any adverse event" else ev[a][nm])
            pat, cnt = int((per > 0).sum()), int(per.sum())
            pc, ec = f"{pg.col(a)} / Patients", f"{pg.col(a)} / Events"
            pt = _pct(pat, n)
            pg.cell(nm, pc, Role.COUNT, str(pat))
            pg.cell(nm, pc, Role.PERCENT, f"({pt})")
            pg.print_(nm, pc, f"{pat} ({pt})")
            pg.cell(nm, ec, Role.COUNT, str(cnt))
            pg.print_(nm, ec, str(cnt))
    for col in list(pg.heads):
        if " / " not in col:
            del pg.heads[col]
    quote = ("Patients: number (%) of patients with at least one event; percentages are of the "
             "patients in each group. Events: number of events. A patient may have had more than one "
             "event.")
    return _table(tid, pg, TableNotes(quote=quote, percent_base="column"), kind="crosstab")


def _row_percentages(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 40, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    for name in ("Responders", "Partial responders", "Non-responders"):
        p = {a: float(rng.uniform(0.1, 0.5)) for a in sizes}
        cnt = {a: int(rng.binomial(n, p[a])) for a, n in sizes.items()}
        tot = sum(cnt.values())
        if tot == 0:
            raise _Redraw
        for a in sizes:
            pg.count_pct(name, a, cnt[a], tot)
        pg.cell(name, "Total", Role.N, str(tot))
        pg.print_(name, "Total", str(tot))
    pg.head("Total", "Total")
    quote = ("Data are n (%). Percentages are of the row total: the share of each row's participants "
             "who were in each group.")
    return _table(tid, pg, TableNotes(quote=quote, percent_base="row"), kind="crosstab")


def _mixed_percentages(rng, tid, layout):
    t, page = _row_percentages(rng, tid, layout)
    sizes = {c.col_label: int(c.raw) for c in t.cells if c.row_label == "N"}
    cells = list(t.cells)
    body = {(r, c): x for r, c, x in page if r}
    for name, p in _binaries(rng, 2):
        for col, n in sizes.items():
            c = int(rng.binomial(n, p))
            pt = _pct(c, n)
            cells += [Cell(name, col, Role.COUNT, str(c)), Cell(name, col, Role.PERCENT, f"({pt})")]
            body[(name, col)] = f"{c} ({pt})"
    quote = ("Data are n (%). For the response rows percentages are of the row total; for the other "
             "rows they are of the participants in each group.")
    heads = [e for e in page if not e[0]]
    page = tuple(heads + [(r, c, x) for (r, c), x in body.items()])
    return replace(t, cells=tuple(cells), notes=TableNotes(quote=quote)), page


def _change_from_baseline(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 20, 60)
    pg = _Page(layout, sizes)
    pg.sizes()
    rows = ("Pain score at baseline", "Pain score at week 6", "Change from baseline to week 6")
    n_diff = False
    for a, n in sizes.items():
        base = [int(v) for v in np.clip(np.rint(rng.normal(6.5, 1.6, n)), 0, 10)]
        keep = n - int(rng.binomial(n, 0.15))
        drop = float(rng.uniform(0.5, 2.5))
        wk6 = [int(v) for v in np.clip(np.rint(np.asarray(base[:keep]) - drop + rng.normal(0, 1.5, keep)), 0, 10)]
        change = [w - b for w, b in zip(wk6, base[:keep])]
        n_diff |= keep < n
        for row, vals in zip(rows, (base, wk6, change)):
            col = pg.col(a)
            m, s = _mean_sd(vals, 1, 2)
            pg.cell(row, col, Role.N, str(len(vals)))
            pg.cell(row, col, Role.MEAN, m)
            pg.cell(row, col, Role.SD, f"({s})")
            pg.print_(row, f"{col} / n", str(len(vals)))
            pg.print_(row, f"{col} / Mean (SD)", f"{m} ({s})")
    for a in sizes:
        del pg.heads[pg.col(a)]
        pg.head(f"{pg.col(a)} / n", f"{pg.col(a)} / n")
        pg.head(f"{pg.col(a)} / Mean (SD)", f"{pg.col(a)} / Mean (SD)")
    if layout == "n_row":
        for a in sizes:
            pg.body[("N", f"{pg.col(a)} / n")] = pg.body.pop(("N", pg.col(a)))
    quote = ("Pain was scored from 0 (none) to 10 (worst) in whole numbers. Data are the number of "
             "participants (n) and mean (SD); change is the week 6 score minus the baseline score, for "
             "participants with both.")
    notes = TableNotes(quote=quote, integer_rows={r: 1 for r in rows})
    return _table(tid, pg, notes)


def _km_percentages(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 80, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    for name in ("Death from any cause", "Hospital admission"):
        for a, n in sizes.items():
            t = rng.exponential(float(rng.uniform(2, 6)), n)
            cens = rng.uniform(0.5, 1.5, n)
            obs = np.minimum(t, cens)
            ev = (t <= cens) & (obs <= 1.0)
            # Kaplan–Meier estimate of the share with the event by year 1.
            s = 1.0
            for u in np.sort(np.unique(obs[ev])):
                at_risk = int((obs >= u).sum())
                d = int(((obs == u) & ev).sum())
                s *= 1 - d / at_risk
            c = int(ev.sum())
            pt = _round_frac(Fraction(1 - s) * 100, 1)
            pg.cell(name, pg.col(a), Role.COUNT, str(c))
            pg.cell(name, pg.col(a), Role.PERCENT, f"({pt})")
            pg.print_(name, pg.col(a), f"{c} ({pt})")
    quote = ("Data are the number of participants with an event in the first year, n (%); percentages "
             "are Kaplan–Meier estimates at one year.")
    return _table(tid, pg, TableNotes(quote=quote, weighted=True), kind="crosstab")


# Honest tables that today's checks flag -------------------------------------------------

def _ae_events_with_patient_percent(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 60, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    names, ev = _ae_people(rng, sizes)
    off = False
    for nm in names:
        for a, n in sizes.items():
            per = ev[a][nm]
            pat, cnt = int((per > 0).sum()), int(per.sum())
            pt = _pct(pat, n)
            off |= Fraction(pt) + Fraction(1, 20) < Fraction(100 * cnt, n)
            pg.cell(nm, pg.col(a), Role.COUNT, str(cnt))
            pg.cell(nm, pg.col(a), Role.PERCENT, f"({pt})")
            pg.print_(nm, pg.col(a), f"{cnt} ({pt})")
    if not off:
        raise _Redraw
    quote = ("Data are the number of events (percentage of patients with at least one event). "
             "Percentages are of the patients in each group.")
    # percent_base stays unset: the number beside each percentage is not the number it counts.
    return _table(tid, pg, TableNotes(quote=quote), kind="crosstab")


def _ae_total_row_unstated(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 60, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    names, ev = _ae_people(rng, sizes)
    sums, over = [], False
    for a, n in sizes.items():
        col = pg.col(a)
        pats = [int((ev[a][nm] > 0).sum()) for nm in names]
        anyp = int((sum(ev[a].values()) > 0).sum())
        over |= sum(pats) > anyp
        for nm, v in zip(names, pats):
            pg.cell(nm, col, Role.COUNT, str(v))
            pg.print_(nm, col, str(v))
        pg.cell("Total", col, Role.COUNT, str(anyp))
        pg.print_("Total", col, str(anyp))
        sums.append(SumGroup(tuple(CellKey(nm, col, Role.COUNT) for nm in names),
                             CellKey("Total", col, Role.COUNT), exhaustive=False, exclusive=False))
    if not over:
        raise _Redraw
    quote = "Number of patients with each adverse event; Total is the number of patients with any event."
    return _table(tid, pg, TableNotes(quote=quote), kind="crosstab", sums=sums)


def _imputed_whole_counts(rng, tid, layout):
    return _imputed(rng, tid, layout, True)


def _units_larger_than_group(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 20, 80)
    pg = _Page(layout, sizes)
    pg.sizes()
    off = False
    for name in ("Cataract progression", "Retinal detachment", "Raised eye pressure"):
        for a, n in sizes.items():
            eyes = 2 * n
            c = int(rng.binomial(eyes, float(rng.uniform(0.05, 0.4))))
            pt = _pct(c, eyes)
            off |= Fraction(pt) + Fraction(1, 20) < Fraction(100 * c, n)
            pg.cell(name, pg.col(a), Role.COUNT, str(c))
            pg.cell(name, pg.col(a), Role.PERCENT, f"({pt})")
            pg.print_(name, pg.col(a), f"{c} ({pt})")
    if not off:
        raise _Redraw
    quote = ("Both eyes of each patient were treated. Data are the number of eyes (%); percentages are "
             "of the eyes in each group.")
    # percent_base stays unset: the percentages are of eyes, the sample sizes count patients.
    return _table(tid, pg, TableNotes(quote=quote), kind="crosstab")


def _not_recorded_category(rng, tid, layout):
    sizes = _arm_sizes(rng, ("Intervention", "Control"), 60, 250)
    pg = _Page(layout, sizes)
    pg.sizes()
    cats = ("Never", "Former", "Current")
    sums = []
    for a, n in sizes.items():
        col = pg.col(a)
        draw = [int(v) for v in rng.multinomial(n, np.append(rng.dirichlet([3, 3, 3]) * 0.85, 0.15))]
        valid = sum(draw[:3])
        if draw[3] == 0 or valid == 0:
            raise _Redraw
        for cat, v in zip(cats, draw):
            pt = _pct(v, valid)
            pg.cell(cat, col, Role.COUNT, str(v))
            pg.cell(cat, col, Role.PERCENT, f"({pt})")
            pg.print_(cat, col, f"{v} ({pt})")
        pg.cell("Not recorded", col, Role.COUNT, str(draw[3]))
        pg.print_("Not recorded", col, str(draw[3]))
        pg.cell("Total", col, Role.COUNT, str(n))
        pg.print_("Total", col, str(n))
        sums.append(SumGroup(tuple(CellKey(r, col, Role.COUNT) for r in (*cats, "Not recorded")),
                             CellKey("Total", col, Role.COUNT), exhaustive=True, exclusive=True))
    quote = ("Smoking status, n (%). Percentages are of the participants in each group whose smoking "
             "status was recorded.")
    return _table(tid, pg, TableNotes(quote=quote, percent_base="column"), kind="crosstab", sums=sums)


VARIANTS: tuple[str, ...] = (
    "baseline_two_arms", "baseline_plus_minus", "medians_iqr", "se_and_ci_for_means",
    "weighted_percentages", "standardized_percentages", "denominators_per_row",
    "denominators_in_footnote", "adjusted_ratios", "adjusted_ratios_with_stars",
    "adjusted_p_values", "nonparametric_p", "p_bounds", "small_trial_df_unstated", "three_arms",
    "cluster_randomized", "crossover", "imputed_means_and_counts", "ae_patients_and_events",
    "row_percentages", "mixed_percentages", "change_from_baseline", "km_percentages",
    "ae_events_with_patient_percent", "ae_total_row_unstated", "imputed_whole_counts",
    "units_larger_than_group", "not_recorded_category",
)
# Honest medical variants that the checks flag; empty since the protections of
# design note medical-protections.
FLAGGED_TODAY: dict[str, CheckType] = {}
_MAKERS = {
    "baseline_two_arms": _baseline_two_arms, "baseline_plus_minus": _baseline_plus_minus,
    "medians_iqr": _medians_iqr, "se_and_ci_for_means": _se_and_ci_for_means,
    "weighted_percentages": _weighted_percentages, "standardized_percentages": _standardized_percentages,
    "denominators_per_row": _denominators_per_row, "denominators_in_footnote": _denominators_in_footnote,
    "adjusted_ratios": _adjusted_ratios, "adjusted_ratios_with_stars": _adjusted_ratios_with_stars,
    "adjusted_p_values": _adjusted_p_values, "nonparametric_p": _nonparametric_p, "p_bounds": _p_bounds,
    "small_trial_df_unstated": _small_trial_df_unstated, "three_arms": _three_arms,
    "cluster_randomized": _cluster_randomized, "crossover": _crossover,
    "imputed_means_and_counts": _imputed_means_and_counts, "ae_patients_and_events": _ae_patients_and_events,
    "row_percentages": _row_percentages, "mixed_percentages": _mixed_percentages,
    "change_from_baseline": _change_from_baseline, "km_percentages": _km_percentages,
    "ae_events_with_patient_percent": _ae_events_with_patient_percent,
    "ae_total_row_unstated": _ae_total_row_unstated, "imputed_whole_counts": _imputed_whole_counts,
    "units_larger_than_group": _units_larger_than_group, "not_recorded_category": _not_recorded_category,
}


def make_medical(rng, variant: str, table_id: str, layout: str) -> SynthTable:
    table, page = _redraw(_MAKERS[variant], rng, table_id, layout)
    return SynthTable(table, layout, None, variant, page)


# Planted errors -------------------------------------------------------------------------

PLANT_CHECKS = (CheckType.COUNTS, CheckType.GRIM, CheckType.BINARY_SD, CheckType.TEST_STAT,
                CheckType.STARS)
_BASE_FOR = {CheckType.COUNTS: _baseline_two_arms, CheckType.GRIM: _change_from_baseline,
             CheckType.BINARY_SD: _baseline_plus_minus, CheckType.TEST_STAT: _p_bounds,
             CheckType.STARS: _adjusted_ratios_with_stars}


def _swap(table: Table, page, key: CellKey, new: str):
    old = table.get(*key).raw
    cells = tuple(replace(c, raw=new) if c.key == key else c for c in table.cells)
    spots = [j for j, (r, c, t) in enumerate(page) if r == key.row and old in t]
    if not spots:
        raise _Redraw

    def distance(j: int) -> int:
        # The cell's own column first, then a sub-column of it ("Control / Mean (SD)" for
        # "Control"), then any other cell of the row that prints the old text.
        col = page[j][1]
        return 0 if col == key.col else 1 if col.startswith(key.col + " / ") else 2

    spots.sort(key=distance)
    j = spots[0]
    r, c, t = page[j]
    page = page[:j] + ((r, c, t.replace(old, new, 1)),) + page[j + 1:]
    return replace(table, cells=cells), page


def _plant_counts(rng, table, page):
    cands = []
    for c in table.cells:
        if c.role != Role.PERCENT:
            continue
        cnt = table.get(c.row_label, c.col_label, Role.COUNT)
        n_max = max(int(x.raw) for x in table.cells if x.role == Role.N and x.col_label == c.col_label)
        if Fraction(100 * int(cnt.raw), n_max) >= 5:
            cands.append(c)
    if not cands:
        raise _Redraw
    c = cands[int(rng.integers(len(cands)))]
    v = Fraction(c.raw.strip("()")) - 3
    return c.key, f"({_round_frac(v, 1)})"


def _plant_grim(rng, table, page):
    rows = list(table.notes.integer_rows)
    for j in rng.permutation(len(rows)):
        row = rows[int(j)]
        for col in table.cols():
            mean = table.get(row, col, Role.MEAN)
            if mean is None:
                continue
            lo, hi = sample_size_range(table, row, col, _P)
            if hi >= 100:
                continue
            p = parse_printed(mean.raw)
            for k in range(1, 100):
                for s in ((1, -1) if rng.integers(2) else (-1, 1)):
                    v = p.value + s * k * Decimal("0.01")
                    txt = f"{v:.2f}"
                    if not (Decimal(-10) <= v <= Decimal(10)):
                        continue
                    if all(not grim_consistent(parse_printed(txt), m) for m in range(lo, hi + 1)):
                        return mean.key, txt
    raise _Redraw


def _plant_binary_sd(rng, table, page):
    cands = [c for c in table.cells if c.role == Role.SD and c.row_label in table.notes.binary_rows]
    c = cands[int(rng.integers(len(cands)))]
    mean = table.get(c.row_label, c.col_label, Role.MEAN)
    lo, _ = sample_size_range(table, c.row_label, c.col_label, _P)
    iv = interval(parse_printed(mean.raw))
    var_hi = Fraction(1, 4) if iv.contains(Fraction(1, 2)) else max(iv.lo * (1 - iv.lo), iv.hi * (1 - iv.hi))
    upper = math.sqrt(float(var_hi * Fraction(lo, lo - 1)))
    return c.key, f"{upper + 0.10:.2f}"


def _plant_test_stat(rng, table, page):
    from ..checks.base import abs_ratio_bounds
    cands = []
    for c in table.cells:
        if c.role != Role.P or c.raw.startswith("<"):
            continue
        coef = table.get(c.row_label, c.col_label, Role.COEF)
        se = table.get(c.row_label, c.col_label, Role.SE)
        _, t_hi = abs_ratio_bounds(interval(parse_printed(coef.raw)),
                                   interval(parse_printed(se.raw), floor=Fraction(0)))
        if t_hi < 1.5:
            cands.append(c)
    if not cands:
        raise _Redraw
    c = cands[int(rng.integers(len(cands)))]
    return c.key, "0.001"


def _plant_stars(rng, table, page):
    cands = []
    for c in table.cells:
        if c.role != Role.COEF or parse_printed(c.raw).marker:
            continue
        lo = Fraction(table.get(c.row_label, c.col_label, Role.CI_LOW).raw)
        hi = Fraction(table.get(c.row_label, c.col_label, Role.CI_HIGH).raw)
        if lo + Fraction(1, 200) < 1 < hi - Fraction(1, 200):
            cands.append(c)
    if not cands:
        raise _Redraw
    c = cands[int(rng.integers(len(cands)))]
    return c.key, c.raw + "***"


_PLANTERS = {CheckType.COUNTS: _plant_counts, CheckType.GRIM: _plant_grim,
             CheckType.BINARY_SD: _plant_binary_sd, CheckType.TEST_STAT: _plant_test_stat,
             CheckType.STARS: _plant_stars}


def _planted(rng, check: CheckType, table_id: str, layout: str):
    table, page = _BASE_FOR[check](rng, table_id, layout)
    table = replace(table, paper_id="synthetic")
    key, new = _PLANTERS[check](rng, table, page)
    old = table.get(*key).raw
    table, page = _swap(table, page, key, new)
    o = run_table(table, table, _P)
    if o.status != "flags" or len(o.flags) != 1 or o.flags[0].check != check:
        raise _Redraw
    what = {Role.PERCENT: "percentage", Role.MEAN: "mean", Role.SD: "SD", Role.P: "p-value",
            Role.COEF: "odds ratio"}[key.role]
    desc = f"Changed the {what} of {key.row!r} in {key.col!r} from {old!r} to {new!r}."
    return table, page, PlantedError(check, (key,), desc)


def make_medical_planted(rng, check: CheckType, table_id: str, layout: str) -> SynthTable:
    table, page, err = _redraw(_planted, rng, CheckType(check), table_id, layout)
    return SynthTable(table, layout, err, None, page)


def generate_medical(seed: int, per_kind: int) -> list[SynthTable]:
    suite: list[SynthTable] = []
    names = list(VARIANTS) + list(FLAGGED_TODAY)
    for v, variant in enumerate(names, start=1):
        for k in range(per_kind):
            rng = np.random.default_rng([seed, 20_000 + v, k])
            suite.append(make_medical(rng, variant, f"M{v:02d}-{k}", LAYOUTS[(v + k) % 2]))
    for j, check in enumerate(PLANT_CHECKS, start=1):
        for k in range(per_kind):
            rng = np.random.default_rng([seed, 30_000 + j, k])
            suite.append(make_medical_planted(rng, check, f"MP{j}-{k}", LAYOUTS[(j + k) % 2]))
    return suite


# The page ---------------------------------------------------------------------------------

def render_page(st: SynthTable) -> str:
    from .render import _CSS
    heads = [(c, t) for r, c, t in st.page if not r]
    body: dict[str, dict[str, str]] = {}
    for r, c, t in st.page:
        if r:
            body.setdefault(r, {})[c] = t
    e = html.escape
    split = [t.split(" / ", 1) if " / " in t else [t] for _, t in heads]
    two = any(len(x) == 2 for x in split)
    if two:
        top, j = [], 0
        while j < len(split):
            if len(split[j]) == 1:
                top.append(f'<th rowspan="2">{e(split[j][0])}</th>')
                j += 1
                continue
            k = j
            while k < len(split) and len(split[k]) == 2 and split[k][0] == split[j][0]:
                k += 1
            top.append(f'<th class="hd" colspan="{k - j}">{e(split[j][0])}</th>')
            j = k
        sub = "".join(f"<th>{e(x[1])}</th>" for x in split if len(x) == 2)
        thead = (f'<tr><th class="lab last" rowspan="2"></th>{"".join(top)}</tr>\n<tr>{sub}</tr>')
    else:
        thead = '<tr><th class="lab last"></th>' + "".join(f"<th>{e(t)}</th>" for _, t in heads) + "</tr>"
    rows = "\n".join(f'<tr><th class="lab" scope="row">{e(r)}</th>'
                     + "".join(f"<td>{e(cs.get(c, ''))}</td>" for c, _ in heads) + "</tr>"
                     for r, cs in body.items())
    css = _CSS % {"page": "A4 portrait", "margin": "20mm 18mm", "base": "10.5pt", "small": "8.5pt",
                  "pad": "3px 9px", "rot_css": ""}
    title = f"Table {st.table.table_id}"
    quote = f'<p class="quote">{e(st.table.notes.quote)}</p>' if st.table.notes.quote else ""
    return (f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f'<title>{e(title)}</title>\n<style>{css}</style>\n</head>\n<body>\n'
            f'<p class="title">{e(title)}</p>\n<table>\n<thead>\n{thead}\n</thead>\n'
            f'<tbody>\n{rows}\n</tbody>\n</table>\n{quote}\n</body>\n</html>\n')

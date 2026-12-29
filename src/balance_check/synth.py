"""Made-up randomized studies for measuring the balance screen on known answers.

Plan: design note balance-screen, section 5. Each study is simulated person by
person, allocated by its own method, summarised, rounded and printed into the readers' table
model, so the screen sees exactly what it would see from a real page.

Honest sets have no planted problem: any hit on them is a false hit. Planted sets carry one
kind of baseline problem the method is known to catch.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import BalanceDesign, BalanceParams, screen_table
from .baseline import is_baseline_table
from table_check.model import Cell, CellKey, Role, SumGroup, Table, TableNotes

HONEST = ("plain", "linked", "multiarm", "stratified_named", "minimized_unnamed", "blocked",
          "unstated", "cluster", "se_labelled", "pairs", "categorical", "small", "large_coarse",
          "mixed")
PLANTED = ("copied", "made_up_close", "different_populations", "times_ten", "digit_slip",
           "se_as_sd")
EXPECTED = {
    "copied": "too_alike", "made_up_close": "too_alike", "se_as_sd": "too_unalike",
    "different_populations": "too_unalike", "times_ten": "one_far_out",
    "digit_slip": "one_far_out",
}


# Every made-up study's table is its baseline table, and its caption says so, as a printed one would.
CAPTION = "Table 1. Baseline characteristics of the participants by randomized arm"


@dataclass(frozen=True)
class Study:
    table: Table
    design: BalanceDesign
    kind: str
    caption: str = CAPTION


def _fmt(x: float, d: int) -> str:
    s = f"{x:.{d}f}"
    return s[1:] if s.startswith("-") and float(s) == 0 else s


def _decimals(sd: float, rng) -> int:
    # printed precision a tenth to a hundredth of the SD, as baseline tables usually print it
    base = max(0, min(2, math.ceil(-math.log10(sd / 10))))
    return int(min(2, base + rng.integers(0, 2)))


class _Builder:
    def __init__(self, arms: list[str], sizes: list[int], header_n: bool):
        self.arms, self.sizes = arms, sizes
        self.cells: list[Cell] = []
        self.sums: list[SumGroup] = []
        for a, n in zip(arms, sizes):
            self.cells.append(Cell("N", a, Role.N, str(n)))
        if header_n and len(arms) >= 2:
            self.cells.append(Cell("N", "Total", Role.N, str(sum(sizes))))

    def cont(self, label: str, means, sds, d: int, sd_d: int | None = None) -> None:
        sd_d = d if sd_d is None else sd_d
        for a, m, s in zip(self.arms, means, sds):
            self.cells.append(Cell(label, a, Role.MEAN, _fmt(m, d)))
            self.cells.append(Cell(label, a, Role.SD, f"({_fmt(s, sd_d)})"))

    def binary(self, label: str, counts) -> None:
        for a, c, n in zip(self.arms, counts, self.sizes):
            self.cells.append(Cell(label, a, Role.COUNT, str(int(c))))
            self.cells.append(Cell(label, a, Role.PERCENT, f"({_fmt(100 * c / n, 1)})"))

    def categorical(self, labels: list[str], table) -> None:
        for lab, row in zip(labels, table):
            self.binary(lab, row)
        for a in self.arms:
            self.sums.append(SumGroup(tuple(CellKey(l, a, Role.COUNT) for l in labels),
                                      CellKey("N", a, Role.N), exhaustive=True, exclusive=True))

    def table(self, notes=None) -> Table:
        return Table("synthetic-balance", "T1", "descriptive", tuple(self.cells),
                     notes or TableNotes(), tuple(self.sums))


def _people(rng, N: int, k: int, linked: bool):
    """k continuous traits for N people, with blocks of linked traits when asked."""
    C = np.eye(k)
    if linked:
        i = 0
        while i < k:
            b = int(rng.integers(2, 5))
            r = float(rng.uniform(0.5, 0.9))
            for x in range(i, min(i + b, k)):
                for y in range(i, min(i + b, k)):
                    if x != y:
                        C[x, y] = r
            i += b
    Z = rng.standard_normal((N, k)) @ np.linalg.cholesky(C).T
    scale = rng.choice([0.8, 2.5, 6.0, 12.0, 25.0, 60.0], size=k)
    loc = rng.uniform(5, 150, size=k)
    skew = rng.random(k) < 0.25
    X = np.where(skew[None, :], np.exp(Z * 0.4) * scale, Z * scale) + loc
    return X, scale


def _allocate(rng, N: int, arms: int, method: str, strata=None):
    if method == "simple":
        return rng.integers(0, arms, N)
    if method in ("blocked", "stratified", "minimized"):
        g = np.empty(N, dtype=int)
        keys = np.zeros(N, dtype=int) if strata is None or method == "blocked" else strata
        if method == "minimized":
            return _minimize(rng, arms, strata)
        for key in np.unique(keys):
            idx = np.flatnonzero(keys == key)
            out: list[int] = []
            while len(out) < len(idx):
                out.extend(rng.permutation(np.repeat(np.arange(arms), 2)))
            g[idx] = out[: len(idx)]
        return g
    raise ValueError(method)


def _minimize(rng, arms: int, factors: np.ndarray):
    """Pocock-Simon minimization on the columns of factors, with 0.8 chance of the best arm."""
    N = factors.shape[0]
    g = np.empty(N, dtype=int)
    tallies = [dict() for _ in range(factors.shape[1])]
    for i in range(N):
        score = np.zeros(arms)
        for j, t in enumerate(tallies):
            row = t.setdefault(factors[i, j], np.zeros(arms))
            for a in range(arms):
                trial = row.copy()
                trial[a] += 1
                score[a] += trial.max() - trial.min()
        best = np.flatnonzero(score == score.min())
        a = int(rng.choice(best)) if rng.random() < 0.8 else int(rng.integers(0, arms))
        g[i] = a
        for j, t in enumerate(tallies):
            t[factors[i, j]][a] += 1
    return g


def _study(rng, kind: str) -> Study:
    arms_n = int(rng.integers(3, 5)) if kind == "multiarm" else (
        int(rng.choice([2, 2, 2, 3])) if kind == "mixed" else 2)
    if kind == "small":
        per = int(rng.integers(10, 30))
    elif kind == "large_coarse":
        per = int(rng.integers(300, 1500))
    else:
        per = int(rng.integers(20, 500))
    N = per * arms_n
    k = int(rng.integers(3, 16))
    kb = int(rng.integers(1, 9))
    linked = kind in ("linked", "mixed", "stratified_named") or rng.random() < 0.3
    X, scale = _people(rng, N, k, linked)
    p_bin = rng.uniform(0.05, 0.7, size=kb)
    # yes/no traits linked to the first continuous trait for some rows
    B = (rng.random((N, kb)) < p_bin[None, :]).astype(int)
    for j in range(kb):
        if rng.random() < 0.3:
            B[:, j] = (X[:, 0] > np.quantile(X[:, 0], 1 - p_bin[j])).astype(int)

    design = BalanceDesign(randomized=True, unit="individual", allocation="simple")
    stratified_on: tuple[str, ...] = ()
    if kind in ("stratified_named", "minimized_unnamed") or (kind == "mixed" and rng.random() < 0.3):
        nf = int(rng.integers(1, 3))
        F = B[:, :nf] if kb >= nf else B[:, :1]
        method = "stratified" if kind != "minimized_unnamed" else "minimized"
        if method == "stratified":
            keys = np.zeros(N, dtype=int)
            for j in range(F.shape[1]):
                keys = keys * 2 + F[:, j]
            g = _allocate(rng, N, arms_n, "stratified", keys)
            stratified_on = tuple(f"Factor {j + 1}" for j in range(F.shape[1]))
        else:
            g = _minimize(rng, arms_n, F)
        design = BalanceDesign(randomized=True, unit="individual", allocation=method,
                               stratified_on=stratified_on if method == "stratified" else ())
    elif kind == "blocked":
        g = _allocate(rng, N, arms_n, "blocked")
        design = BalanceDesign(randomized=True, unit="individual", allocation="blocked")
    elif kind == "cluster":
        n_cl = int(rng.integers(8, 41))
        cl = rng.integers(0, n_cl, N)
        icc = float(rng.uniform(0.02, 0.2))
        X = X + (rng.standard_normal((n_cl, k)) * scale * math.sqrt(icc / (1 - icc)))[cl]
        g = rng.integers(0, arms_n, n_cl)[cl]
        design = BalanceDesign(randomized=True, unit="cluster", allocation="simple")
    else:
        g = _allocate(rng, N, arms_n, "simple")
        if kind == "unstated":
            design = BalanceDesign(randomized=True, unit=None, allocation=None)
    sizes = [int((g == a).sum()) for a in range(arms_n)]
    if min(sizes) < 3:
        return _study(rng, kind)
    arms = [f"Arm {chr(65 + a)}" for a in range(arms_n)]
    b = _Builder(arms, sizes, header_n=rng.random() < 0.5)

    se_rows = kind == "se_labelled"
    for v in range(k):
        means = [float(X[g == a, v].mean()) for a in range(arms_n)]
        sds = [float(X[g == a, v].std(ddof=1)) for a in range(arms_n)]
        d = _decimals(float(np.mean(sds)), rng)
        if kind == "large_coarse":
            d = max(0, d - 1)
        if se_rows:
            ses = [s / math.sqrt(n) for s, n in zip(sds, sizes)]
            b.cont(f"Trait {v + 1}, mean (SE)", means, ses, d, min(3, d + 1))
        else:
            b.cont(f"Trait {v + 1}", means, sds, d)
    for j in range(kb):
        label = f"Factor {j + 1}" if j < 2 else f"Condition {j + 1}"
        b.binary(label, [int(B[g == a, j].sum()) for a in range(arms_n)])
    if kind in ("pairs", "mixed"):
        male = [int(((g == a) & (B[:, 0] == 1)).sum()) for a in range(arms_n)]
        b.binary("Male", male)
        b.binary("Female", [n - c for n, c in zip(sizes, male)])
        w = [float(X[g == a, 0].mean()) for a in range(arms_n)]
        ws = [float(X[g == a, 0].std(ddof=1)) for a in range(arms_n)]
        b.cont("Weight, lb", [x * 2.20462 for x in w], [x * 2.20462 for x in ws], 1)
    if kind in ("categorical", "mixed"):
        cats = rng.choice(4, size=N, p=rng.dirichlet(np.ones(4) * 3))
        table = [[int(((g == a) & (cats == c)).sum()) for a in range(arms_n)] for c in range(4)]
        b.categorical([f"Group {c + 1}" for c in range(4)], table)
    return Study(b.table(), design, kind)


def _planted(rng, kind: str) -> Study:
    """Planted problems, built on a plain two-arm study."""
    per = int(rng.integers(30, 400))
    k = int(rng.integers(5, 16))
    kb = int(rng.integers(1, 6))
    sizes = [per + int(rng.integers(-5, 6)), per + int(rng.integers(-5, 6))]
    arms = ["Arm A", "Arm B"]
    b = _Builder(arms, sizes, header_n=False)
    locs = rng.uniform(5, 150, k)
    sds = rng.choice([0.8, 2.5, 6.0, 12.0, 25.0, 60.0], size=k)
    target = int(rng.integers(0, k))
    for v in range(k):
        se_m = [sds[v] / math.sqrt(n) for n in sizes]
        d = _decimals(sds[v], rng)
        if kind == "copied":
            ma = locs[v] + rng.normal(0, se_m[0])
            means = [ma, ma + rng.normal(0, 0.1 * se_m[1])]
            s = [sds[v] * rng.uniform(0.9, 1.1)] * 2
            s[1] = s[0] * rng.uniform(0.98, 1.02)
        elif kind == "made_up_close":
            c = locs[v]
            means = [c + rng.normal(0, 0.3 * se_m[0]), c + rng.normal(0, 0.3 * se_m[1])]
            s = [sds[v] * rng.uniform(0.85, 1.15) for _ in range(2)]
        elif kind == "different_populations":
            means = [locs[v] + rng.normal(0, se_m[0]),
                     locs[v] + 0.4 * sds[v] + rng.normal(0, se_m[1])]
            s = [sds[v] * rng.uniform(0.9, 1.1) for _ in range(2)]
        else:
            means = [locs[v] + rng.normal(0, se_m[0]), locs[v] + rng.normal(0, se_m[1])]
            s = [sds[v] * rng.uniform(0.9, 1.1) for _ in range(2)]
            if v == target and kind == "times_ten":
                means[1] *= 10
            if v == target and kind == "digit_slip":
                text = _fmt(means[1], d)
                digits = [i for i, ch in enumerate(text) if ch.isdigit()]
                pairs = [(i, j) for i, j in zip(digits, digits[1:]) if text[i] != text[j]]
                if pairs:
                    i, j = pairs[0]  # the leading pair: the slip most often reported
                    t = list(text)
                    t[i], t[j] = t[j], t[i]
                    means[1] = float("".join(t))
        if kind == "se_as_sd":
            s = [x / math.sqrt(n) for x, n in zip(s, sizes)]
            b.cont(f"Trait {v + 1}", means, s, d, min(3, d + 1))
        else:
            b.cont(f"Trait {v + 1}", means, s, d)
    for j in range(kb):
        p = rng.uniform(0.1, 0.6)
        if kind in ("copied", "made_up_close"):
            c0 = int(round(p * sizes[0]))
            counts = [c0, max(0, min(sizes[1], c0 + int(rng.integers(-1, 2))))]
        elif kind == "different_populations":
            counts = [int(rng.binomial(sizes[0], p)), int(rng.binomial(sizes[1], min(0.95, p + 0.15)))]
        else:
            counts = [int(rng.binomial(n, p)) for n in sizes]
        b.binary(f"Condition {j + 1}", counts)
    return Study(b.table(), BalanceDesign(randomized=True, unit="individual", allocation="simple"), kind)


def make(kind: str, rng) -> Study:
    return _planted(rng, kind) if kind in PLANTED else _study(rng, kind)


def measure(per_set: int = 1000, seed: int = 20261220, params: BalanceParams | None = None,
            kinds=HONEST + PLANTED) -> dict[str, dict]:
    """Hit rates per set: on honest sets every hit is false; on planted sets a hit is a catch."""
    params = params or BalanceParams()
    out: dict[str, dict] = {}
    for kind in kinds:
        rng = np.random.default_rng([seed, (HONEST + PLANTED).index(kind)])
        hits = expected = strong = screened = tested = 0
        holds = 0
        for _ in range(per_set):
            s = make(kind, rng)
            if not is_baseline_table(s.caption, s.table.cols()):
                raise ValueError(f"a made-up {kind} table is not placed as a baseline table")
            r = screen_table(s.table, s.design, params)
            screened += r.status == "screened"
            tested += r.k
            if r.hits:
                hits += 1
                strong += any(h.strong for h in r.hits)
                if kind in EXPECTED:
                    expected += any(h.kind == EXPECTED[kind] for h in r.hits)
                holds += any(h.holds_against_rounding for h in r.hits)
        out[kind] = {"n": per_set, "screened": screened, "hit": hits, "expected_kind": expected,
                     "strong": strong, "holds_against_rounding": holds,
                     "mean_variables": tested / max(1, screened)}
    return out

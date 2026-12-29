"""The balance screen of one baseline table. Plan: design note balance-screen."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from scipy import stats

from table_check.model import Role, Table
from .stats import (
    anova_u, means_box_extremes, u_binary_two, u_categorical, u_continuous_k,
    u_continuous_two, z_of,
)

Direction = Literal["too_alike", "too_unalike", "one_far_out"]
ALL_DIRECTIONS: frozenset[str] = frozenset({"too_alike", "too_unalike", "one_far_out"})
MAX_ARMS = 8


@dataclass(frozen=True)
class BalanceDesign:
    """The study's design facts, as read from its methods."""
    randomized: bool | None = None
    unit: Literal["individual", "cluster", "crossover"] | None = None
    allocation: Literal["simple", "blocked", "stratified", "minimized"] | None = None
    stratified_on: tuple[str, ...] = ()
    arms: tuple[str, ...] | None = None


@dataclass(frozen=True)
class BalanceParams:
    alpha: float = 0.001
    alpha_strong: float = 0.0001
    lam: float = 1.5
    min_variables: int = 3
    min_expected: float = 5.0
    max_rounding_share: float = 0.7

    def __post_init__(self) -> None:
        def num(v):
            return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
        if not (num(self.alpha) and 0 < self.alpha <= 0.05):
            raise ValueError(f"invalid value for alpha: {self.alpha!r}")
        if not (num(self.alpha_strong) and 0 < self.alpha_strong <= self.alpha):
            raise ValueError(f"invalid value for alpha_strong: {self.alpha_strong!r}")
        if not (num(self.lam) and self.lam >= 1):
            raise ValueError(f"invalid value for lam: {self.lam!r}")
        if not (isinstance(self.min_variables, int) and self.min_variables >= 2):
            raise ValueError(f"invalid value for min_variables: {self.min_variables!r}")
        if not (num(self.min_expected) and self.min_expected > 0):
            raise ValueError(f"invalid value for min_expected: {self.min_expected!r}")
        if not (num(self.max_rounding_share) and self.max_rounding_share > 0):
            raise ValueError(f"invalid value for max_rounding_share: {self.max_rounding_share!r}")


@dataclass(frozen=True)
class Variable:
    label: str
    kind: Literal["continuous", "binary", "categorical"]
    ns: tuple[int, ...]
    means: tuple[float, ...] = ()
    sds: tuple[float, ...] = ()
    step: float = 0.0           # rounding step of the means
    sd_step: float = 0.0        # rounding step of the SDs
    spread: Literal["sd", "se", "unstated"] = "sd"
    counts: tuple[tuple[int, ...], ...] = ()   # categories x arms
    u: float = float("nan")


@dataclass(frozen=True)
class BalanceHit:
    kind: Direction
    p: float
    strong: bool
    text: str
    row: str | None = None
    holds_against_rounding: bool = False
    normal_if_se: bool | None = None
    caveats: tuple[str, ...] = ()


@dataclass
class BalanceResult:
    status: Literal["screened", "skipped"]
    skip_reason: str | None = None
    arms: tuple[str, ...] = ()
    variables: list[Variable] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)
    directions: set[str] = field(default_factory=set)
    caveats: tuple[str, ...] = ()
    Z: float | None = None
    p_alike: float | None = None
    p_unalike: float | None = None
    hits: list[BalanceHit] = field(default_factory=list)

    @property
    def k(self) -> int:
        return len(self.variables)


_NOT_A_MEAN = re.compile(r"median|\biqr\b|interquartile|range|quartile|interval|\bci\b", re.I)
_SE_LABEL = re.compile(r"\bsem?\b|standard error", re.I)
_SD_LABEL = re.compile(r"\bsd\b|standard deviation|±|\+/-", re.I)
_TOTAL = re.compile(r"\btotal\b|\boverall\b|\ball\b|\bwhole sample\b|\bfull sample\b", re.I)
_HEAD_N = re.compile(r"\b[nN]\s*=\s*([0-9][0-9,]*)")


def _f(c) -> float | None:
    v = c.value if c is not None else None
    return float(v) if v is not None else None


def _step(c) -> float | None:
    d = c.decimals
    if d is None:
        return None
    return float(Decimal(1).scaleb(-d)) * float(Decimal(1).scaleb(c.printed.exponent))


def _table_sizes(t: Table) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for row in t.rows():
        cells = [c for c in t.cells if c.row_label == row]
        if cells and all(c.role == Role.N for c in cells):
            for c in cells:
                v = c.value
                if v is not None and v == int(v) and v > 0 and c.col_label not in sizes:
                    sizes[c.col_label] = int(v)
    for col in t.cols():
        if col not in sizes:
            m = _HEAD_N.search(col)
            if m and int(m.group(1).replace(",", "")) > 0:
                sizes[col] = int(m.group(1).replace(",", ""))
    return sizes


def _find_arms(t: Table, design: BalanceDesign, sizes: dict[str, int],
               skipped: list[tuple[str, str]]) -> tuple[str, ...]:
    if design.arms:
        return tuple(a for a in design.arms if a in t.cols())
    data_roles = {Role.MEAN, Role.COUNT, Role.PERCENT, Role.SD, Role.N}
    cols = [c for c in t.cols()
            if c.strip() and any(x.col_label == c and x.role in data_roles for x in t.cells)]
    for c in cols:
        if _TOTAL.search(c):
            skipped.append((c, "total column"))
    cols = [c for c in cols if not _TOTAL.search(c)]
    for c in cols:
        if c not in sizes:
            skipped.append((c, "column with no group size"))
    with_n = [c for c in cols if c in sizes]
    if len(with_n) >= 3:
        # an unnamed total: larger than every other column and within 10% of their sum
        for c in sorted(with_n, key=lambda c: -sizes[c]):
            others = [sizes[o] for o in with_n if o != c]
            if sizes[c] > max(others) and abs(sizes[c] - sum(others)) <= 0.1 * sum(others):
                with_n.remove(c)
                skipped.append((c, "total column"))
            break
    if len(with_n) > MAX_ARMS:
        skipped.append(("arms", f"more than {MAX_ARMS} arms"))
        return ()
    return tuple(with_n)


def _row_n(t: Table, row: str, arm: str, sizes: dict[str, int]) -> int | None:
    c = t.get(row, arm, Role.N)
    v = c.value if c is not None else None
    if v is not None and v == int(v) and v > 0:
        return int(v)
    return sizes.get(arm)


def _count_from_percent(pct_cell, n: int) -> int | None:
    p = _f(pct_cell)
    step = _step(pct_cell)
    if p is None or step is None:
        return None
    half = step / 2 + 1e-9
    found = [c for c in range(n + 1) if abs(100 * c / n - p) <= half]
    return found[0] if len(found) == 1 else None


def _extract(t: Table, design: BalanceDesign, arms: tuple[str, ...], sizes, res: BalanceResult,
             params: BalanceParams) -> list[Variable]:
    strat = {s.strip().lower() for s in design.stratified_on}
    size_rows = {r for r in t.rows()
                 if all(c.role == Role.N for c in t.cells if c.row_label == r)}
    grouped: dict[frozenset[str], None] = {}
    for g in t.sum_groups:
        rows = frozenset(k.row for k in g.parts if k.role == Role.COUNT and k.col in arms)
        if g.exhaustive and len(rows) >= 2:
            grouped[rows] = None
    in_group = {r for rows in grouped for r in rows}

    cont: list[Variable] = []
    binary: list[Variable] = []
    for row in t.rows():
        if row in size_rows or row in in_group:
            continue
        cells = [c for c in t.cells if c.row_label == row and c.col_label in arms]
        if not cells:
            continue
        roles = {c.role for c in cells}
        if _NOT_A_MEAN.search(row) or roles & {Role.MIN, Role.MAX}:
            res.skipped.append((row, "not a mean"))
            continue
        ns = [_row_n(t, row, a, sizes) for a in arms]
        if any(n is None for n in ns):
            res.skipped.append((row, "no group size"))
            continue
        means = [t.get(row, a, Role.MEAN) for a in arms]
        sds = [t.get(row, a, Role.SD) for a in arms]
        counts = [t.get(row, a, Role.COUNT) for a in arms]
        pcts = [t.get(row, a, Role.PERCENT) for a in arms]
        if all(m is not None and _f(m) is not None for m in means) and \
                all(s is not None and _f(s) is not None for s in sds):
            steps = {_step(m) for m in means}
            if None in steps:
                res.skipped.append((row, "decimals not readable"))
                continue
            if len(arms) == 2 and len(steps) > 1:
                res.skipped.append((row, "means printed to different decimals"))
                continue
            spread = "se" if _SE_LABEL.search(row) else ("sd" if _SD_LABEL.search(row) else "unstated")
            vals = [_f(s) for s in sds]
            sd_step = max(_step(s) or 0.0 for s in sds)
            if spread == "se":
                vals = [v * math.sqrt(n) for v, n in zip(vals, ns)]
                sd_step = sd_step * math.sqrt(max(ns))
            if any(v <= 0 for v in vals):
                res.skipped.append((row, "no spread"))
                continue
            cont.append(Variable(row, "continuous", tuple(ns), tuple(_f(m) for m in means),
                                 tuple(vals), max(steps), sd_step, spread))
            continue
        cs: list[int | None] = []
        for c, p, n in zip(counts, pcts, ns):
            v = _f(c)
            if v is not None and v == int(v):
                cs.append(int(v))
            elif p is not None:
                cs.append(_count_from_percent(p, n))
            else:
                cs.append(None)
        if all(c is not None for c in cs):
            if any(not 0 <= c <= n for c, n in zip(cs, ns)):
                res.skipped.append((row, "count above group size"))
                continue
            if all(c == 0 for c in cs) or all(c == n for c, n in zip(cs, ns)):
                res.skipped.append((row, "constant in every arm"))
                continue
            binary.append(Variable(row, "binary", tuple(ns),
                                   counts=(tuple(cs), tuple(n - c for c, n in zip(cs, ns)))))
            continue
        res.skipped.append((row, "incomplete row"))

    # Repeated variables: complementary yes/no rows, and continuous rows that are one multiple.
    # A row that repeats a stratification factor is that factor (rule R6), so it is not tested.
    def is_strat(label: str) -> bool:
        return label.strip().lower() in strat

    kept_b: list[Variable] = []
    strat_b: list[Variable] = []
    for v in binary:
        twin = next((w for w in kept_b + strat_b if w.ns == v.ns and
                     all(a + b == n for a, b, n in zip(v.counts[0], w.counts[0], v.ns))), None)
        same = next((w for w in kept_b + strat_b if w.ns == v.ns and w.counts == v.counts), None)
        if same is not None and (is_strat(v.label) or same in strat_b):
            twin = same  # a row identical to a stratification factor is that factor
        if is_strat(v.label) or (twin is not None and twin in strat_b):
            res.skipped.append((v.label, "allocation stratified on it"))
            strat_b.append(v)
            if twin is not None and twin in kept_b:
                kept_b.remove(twin)
                res.skipped.append((twin.label, "allocation stratified on it"))
        elif twin is not None:
            res.dropped.append((v.label, f"same variable as {twin.label}"))
        else:
            kept_b.append(v)
    kept_c: list[Variable] = []
    strat_c: list[Variable] = []
    for v in cont:
        twin = next((w for w in kept_c + strat_c if _multiple(w, v)), None)
        if is_strat(v.label) or (twin is not None and twin in strat_c):
            res.skipped.append((v.label, "allocation stratified on it"))
            strat_c.append(v)
            if twin is not None and twin in kept_c:
                kept_c.remove(twin)
                res.skipped.append((twin.label, "allocation stratified on it"))
        elif twin is not None:
            res.dropped.append((v.label, f"same variable as {twin.label}"))
        else:
            kept_c.append(v)

    cats: list[Variable] = []
    for rows in grouped:
        ordered = [r for r in t.rows() if r in rows]
        table: list[tuple[int, ...]] = []
        ok = True
        for r in ordered:
            vals = []
            for a in arms:
                c = _f(t.get(r, a, Role.COUNT))
                if c is None or c != int(c):
                    ok = False
                    break
                vals.append(int(c))
            if not ok:
                break
            table.append(tuple(vals))
        label = " / ".join(ordered)
        if any(is_strat(r) for r in ordered):
            res.skipped.append((label, "allocation stratified on it"))
            continue
        if not ok:
            res.skipped.append((label, "incomplete row"))
            continue
        cats.append(Variable(label, "categorical", tuple(sum(col) for col in zip(*table)),
                             counts=tuple(table)))
    return kept_c + kept_b + cats


def _multiple(a: Variable, b: Variable) -> bool:
    lo, hi = 0.0, math.inf
    pairs = [(x, y, a.step, b.step) for x, y in zip(a.means, b.means)]
    pairs += [(x, y, a.sd_step, b.sd_step) for x, y in zip(a.sds, b.sds)]
    for x, y, hx, hy in pairs:
        xl, xh, yl, yh = x - hx / 2, x + hx / 2, y - hy / 2, y + hy / 2
        if xl <= 0 or yl <= 0:
            return False
        lo, hi = max(lo, yl / xh), min(hi, yh / xl)
        if lo > hi:
            return False
    return not lo <= 1 <= hi  # identical rows are kept apart: one unit, two variables


def _u(v: Variable, params: BalanceParams) -> float | None:
    if v.kind == "continuous":
        if len(v.ns) == 2:
            return u_continuous_two(v.means[0], v.means[1], v.sds[0], v.sds[1],
                                    v.ns[0], v.ns[1], v.step, params.max_rounding_share)
        return u_continuous_k(v.means, v.sds, v.ns, v.step, params.max_rounding_share)
    if v.kind == "binary" and len(v.ns) == 2:
        return u_binary_two(v.counts[0][0], v.ns[0], v.counts[0][1], v.ns[1])
    return u_categorical(v.counts, params.min_expected)


def _bound_u(v: Variable, toward: Literal["apart", "together"]) -> float:
    """u with every number moved to the end of its rounding interval that weakens the hit."""
    if v.kind != "continuous":
        return v.u
    apart, together = means_box_extremes(v.means, v.step, v.ns)
    if toward == "apart":   # weakens a "too alike" hit
        sds = [max(s - v.sd_step / 2, 1e-12) for s in v.sds]
        u = anova_u(apart, sds, v.ns)
    else:                   # weakens a "too unalike" or "one far out" hit
        sds = [s + v.sd_step / 2 for s in v.sds]
        u = anova_u(together, sds, v.ns)
    return v.u if u is None else u


def _se_u(v: Variable, params: BalanceParams) -> float:
    if v.kind != "continuous" or v.spread == "se":
        return v.u
    sds = tuple(s * math.sqrt(n) for s, n in zip(v.sds, v.ns))
    w = Variable(v.label, v.kind, v.ns, v.means, sds, v.step, v.sd_step, "se")
    u = _u(w, params)
    return v.u if u is None else u


def _Z(us: list[float], lam: float) -> float:
    return sum(z_of(u) for u in us) / math.sqrt(lam * len(us))


def _one_in(p: float) -> str:
    """Largest round N with p < 1/N, so 'less likely than 1 in N' is exactly true."""
    if p < 1e-10:
        return "1 in 10,000,000,000"
    inv = 1 / p
    if inv < 1:
        return "1 in 1"
    e = int(math.floor(math.log10(inv)))
    lead = int(inv // 10 ** e)
    n = lead * 10 ** e
    if n >= inv:  # p exactly 1/n: step down
        n = (lead - 1) * 10 ** e if lead > 1 else 9 * 10 ** (e - 1)
    return f"1 in {max(int(n), 1):,}"


_PHRASE = {
    "too_alike": "the arms are closer together than random allocation makes them",
    "too_unalike": "the arms are further apart than random allocation makes them",
    "one_far_out": "one variable differs between the arms by more than random allocation allows",
}


def screen_table(t: Table, design: BalanceDesign, params: BalanceParams | None = None) -> BalanceResult:
    params = params or BalanceParams()
    if design.randomized is None:
        return BalanceResult("skipped", "randomization not stated")
    if design.randomized is not True:
        return BalanceResult("skipped", "not randomized")
    if design.unit == "crossover":
        return BalanceResult("skipped", "crossover")
    if t.notes.weighted or t.notes.imputed:
        return BalanceResult("skipped", "weighted or imputed")
    sizes = _table_sizes(t)
    col_skips: list[tuple[str, str]] = []
    arms = _find_arms(t, design, sizes, col_skips)
    if len(arms) < 2:
        return BalanceResult("skipped", "fewer than two arms", arms=arms, skipped=col_skips)
    res = BalanceResult("screened", arms=arms, skipped=col_skips)

    directions = set(ALL_DIRECTIONS)
    caveats: list[str] = []
    if design.unit == "cluster":
        directions = {"too_alike"}
    if design.unit is None:
        caveats.append("unit of allocation unstated")
    if design.allocation is None:
        caveats.append("allocation unstated")
    if design.allocation in ("stratified", "minimized"):
        if design.stratified_on:
            caveats.append(f"allocation {design.allocation} on named factors, which are not tested")
        else:
            directions.discard("too_alike")
    res.directions = directions

    tested: list[Variable] = []
    for v in _extract(t, design, arms, sizes, res, params):
        u = _u(v, params)
        if u is None:
            res.skipped.append((v.label, "not testable by its rule"))
            continue
        tested.append(Variable(v.label, v.kind, v.ns, v.means, v.sds, v.step, v.sd_step,
                               v.spread, v.counts, u))
    res.variables = tested
    if any(v.spread == "unstated" for v in tested):
        caveats.append("spread taken as SD; kind not stated in the row")
    res.caveats = tuple(caveats)
    if not tested:
        return res

    k = len(tested)
    us = [v.u for v in tested]
    res.Z = _Z(us, params.lam)
    res.p_alike = float(stats.norm.sf(res.Z))
    res.p_unalike = float(stats.norm.cdf(res.Z))
    cav = tuple(caveats)

    def hit(kind: str, p: float, holds: bool, row=None, normal_if_se=None) -> BalanceHit:
        what = (f"{k} variable{'s' if k != 1 else ''} tested" if row is None
                else f"table row {t.rows().index(row.split(' / ')[0]) + 1}")
        text = (f"The baseline values as printed are less likely than {_one_in(p)} under random "
                f"allocation: {_PHRASE[kind]} ({what}).")
        return BalanceHit(kind, p, p < params.alpha_strong, text, row, holds, normal_if_se, cav)

    if k >= params.min_variables:
        if "too_alike" in directions and res.p_alike < params.alpha:
            zb = _Z([_bound_u(v, "apart") for v in tested], params.lam)
            res.hits.append(hit("too_alike", res.p_alike,
                                float(stats.norm.sf(zb)) < params.alpha))
        if "too_unalike" in directions and res.p_unalike < params.alpha:
            zb = _Z([_bound_u(v, "together") for v in tested], params.lam)
            zse = _Z([_se_u(v, params) for v in tested], params.lam)
            res.hits.append(hit("too_unalike", res.p_unalike,
                                float(stats.norm.cdf(zb)) < params.alpha,
                                normal_if_se=float(stats.norm.cdf(zse)) >= params.alpha))
    if "one_far_out" in directions:
        worst = min(tested, key=lambda v: v.u)
        if worst.u < params.alpha / k:
            p = min(1.0, worst.u * k)
            holds = _bound_u(worst, "together") * k < params.alpha
            res.hits.append(hit("one_far_out", p, holds, row=worst.label,
                                normal_if_se=_se_u(worst, params) * k >= params.alpha
                                if worst.kind == "continuous" else None))
    return res

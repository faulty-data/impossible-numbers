"""One p-value per baseline variable, allowing for rounding of the printed numbers.

Plan: design note balance-screen, rule R5. Each function returns a number u in
[0, 1] that is spread evenly between 0 and 1 when the arms come from one population, or None
when the variable cannot be tested by the rule.
"""
from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from scipy import stats
from scipy.optimize import minimize_scalar

_TIE = 1e-7


def _clip(u: float) -> float:
    return min(1.0, max(0.0, float(u)))


def pooled_sd(sds: Sequence[float], ns: Sequence[int]) -> float:
    df = sum(ns) - len(ns)
    return math.sqrt(sum((n - 1) * s * s for s, n in zip(sds, ns)) / df)


def u_continuous_two(m1: float, m2: float, s1: float, s2: float, n1: int, n2: int,
                     h: float, max_rounding_share: float = 0.7) -> float | None:
    """Mid-p of the printed difference of two means on its rounding lattice of step h.

    Under random allocation the true difference D is se * T(df). Rounding each mean to step h
    puts the printed difference on the lattice j*h; a true difference between j*h and (j+1)*h
    lands on j*h or (j+1)*h with tent-shaped weights. u = P(|lattice| > |x|) + P(|lattice| = |x|) / 2.
    The tent weights hold when each mean's own standard error is at least about one step, so a
    variable whose step exceeds max_rounding_share times the smaller arm's SE of a mean is not tested.
    """
    df = n1 + n2 - 2
    if df < 2:
        return None
    sp = pooled_sd([s1, s2], [n1, n2])
    if not sp > 0:
        return None
    se = sp * math.sqrt(1 / n1 + 1 / n2)
    if h > max_rounding_share * sp / math.sqrt(max(n1, n2)):
        return None  # each mean's own spread is narrower than the step: the lattice model fails
    x = abs(m1 - m2)
    if h <= se * 1e-6:
        return _clip(2 * stats.t.sf(x / se, df))
    t = stats.t

    def sf(d: float) -> float:
        return float(t.sf(d / se, df))

    def moment(d: float) -> float:
        # antiderivative of d * f_D(d)
        z = d / se
        return -se * (df + z * z) / (df - 1) * float(t.pdf(z, df))

    def rising(a: float, b: float, j: int) -> float:
        # integral over [a, b] of (d/h - j) f_D(d)
        return (moment(b) - moment(a)) / h - j * (sf(a) - sf(b))

    J = int(round(x / h))
    upper = sf((J + 1) * h) + rising(J * h, (J + 1) * h, J)        # P(lattice > J h)
    if J == 0:
        at = 2 * ((sf(0.0) - sf(h)) - rising(0.0, h, 0))         # P(lattice = 0)
        return _clip(2 * upper + 0.5 * at)
    left = rising((J - 1) * h, J * h, J - 1)                        # weight d/h - (J-1)
    right = (sf(J * h) - sf((J + 1) * h)) - rising(J * h, (J + 1) * h, J)
    at_one_side = left + right                                       # P(lattice = J h)
    return _clip(2 * upper + at_one_side)


def u_continuous_k(means: Sequence[float], sds: Sequence[float], ns: Sequence[int], h: float,
                   max_rounding_share: float) -> float | None:
    """One-way analysis of variance over the rounding band of the printed means.

    F_lo and F_hi are the smallest and largest F for means anywhere within half a step of the
    printed ones. u = P(F > F_hi) + (P(F > F_lo) - P(F > F_hi)) / 2: the mid-p over the band,
    which is the ordinary p-value when the step is negligible and stays below 1 for tied means.
    """
    k, N = len(means), sum(ns)
    if k < 2 or N - k < 1:
        return None
    sp = pooled_sd(sds, ns)
    if not sp > 0:
        return None
    if h > max_rounding_share * min(sp / math.sqrt(n) for n in ns):
        return None
    apart, together = means_box_extremes(means, h, ns)
    u_hi, u_lo = anova_u(apart, sds, ns), anova_u(together, sds, ns)
    if u_hi is None or u_lo is None:
        return None
    return _clip(u_hi + 0.5 * (u_lo - u_hi))


def anova_u(means: Sequence[float], sds: Sequence[float], ns: Sequence[int]) -> float | None:
    """Plain one-way analysis of variance (no rounding); also the t-test for two arms."""
    k, N = len(means), sum(ns)
    sp = pooled_sd(sds, ns)
    if not sp > 0 or N - k < 1:
        return None
    grand = sum(mm * n for mm, n in zip(means, ns)) / N
    ssb = sum(n * (mm - grand) ** 2 for mm, n in zip(means, ns))
    return _clip(stats.f.sf(ssb / (k - 1) / (sp * sp), k - 1, N - k))


def means_box_extremes(means: Sequence[float], h: float, ns: Sequence[int]):
    """The means, each within half a step of its printed value, furthest apart and closest."""
    k = len(means)
    lo = [m - h / 2 for m in means]
    hi = [m + h / 2 for m in means]

    def ssb(ms):
        g = sum(x * n for x, n in zip(ms, ns)) / sum(ns)
        return sum(n * (x - g) ** 2 for x, n in zip(ms, ns))

    best = None
    for mask in range(1 << k):  # the furthest-apart point is a corner of the box
        ms = [hi[i] if mask >> i & 1 else lo[i] for i in range(k)]
        if best is None or ssb(ms) > ssb(best):
            best = ms

    def clipped(c):
        return [min(max(c, lo[i]), hi[i]) for i in range(k)]

    res = minimize_scalar(lambda c: sum(n * (x - c) ** 2 for x, n in zip(clipped(c), ns)),
                          bounds=(min(lo), max(hi)), method="bounded",
                          options={"xatol": h * 1e-9 + 1e-15})
    return best, clipped(float(res.x))


def u_binary_two(c1: int, n1: int, c2: int, n2: int) -> float:
    """Two-sided mid-p of Fisher's exact test, ordering tables by their probability."""
    dist = stats.hypergeom(n1 + n2, c1 + c2, n1)
    support = np.arange(max(0, c1 + c2 - n2), min(n1, c1 + c2) + 1)
    pmf = dist.pmf(support)
    p_obs = float(dist.pmf(c1))
    tie = np.abs(pmf - p_obs) <= _TIE * p_obs
    less = (pmf < p_obs) & ~tie
    return _clip(pmf[less].sum() + 0.5 * pmf[tie].sum())


def u_categorical(counts: Sequence[Sequence[int]], min_expected: float) -> float | None:
    """Pearson's chi-square on categories (rows) by arms (columns)."""
    a = np.array(counts, dtype=float)
    a = a[a.sum(axis=1) > 0]
    a = a[:, a.sum(axis=0) > 0]
    if a.shape[0] < 2 or a.shape[1] < 2:
        return None
    expected = np.outer(a.sum(axis=1), a.sum(axis=0)) / a.sum()
    if expected.min() < min_expected:
        return None
    chi2 = float(((a - expected) ** 2 / expected).sum())
    return _clip(stats.chi2.sf(chi2, (a.shape[0] - 1) * (a.shape[1] - 1)))


def z_of(u: float) -> float:
    """Normal score of u: large and positive when the arms are alike."""
    u = min(max(u, 1e-300), 1 - 1e-16)
    return float(stats.norm.ppf(u))

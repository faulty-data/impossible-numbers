"""Tail areas of the normal, t, F and chi-square distributions, standard library only.

The registered code takes these from scipy; the lead tools must also run where scipy is not installed."""
from __future__ import annotations

import math
from functools import lru_cache
from statistics import NormalDist

_INF = math.inf
_TINY = 1e-300
_EPS = 1e-16
_MAX_STEPS = 200_000


def _stirling_rest(x: float) -> float:
    """ln Gamma(x) minus its Stirling leading terms, for x of 10 or more."""
    y = 1.0 / (x * x)
    return (1 / 12 - y * (1 / 360 - y * (1 / 1260 - y * (1 / 1680 - y * (1 / 1188 - y * 691 / 360360))))) / x


def _log_beta(a: float, b: float) -> float:
    """ln B(a, b), without the loss of digits that three large lgamma values would give."""
    a, b = min(a, b), max(a, b)
    if b < 10:
        return math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    rest = _stirling_rest(b) - _stirling_rest(a + b)
    if a < 10:
        return math.lgamma(a) + a - a * math.log(a + b) - (b - 0.5) * math.log1p(a / b) + rest
    return (0.5 * math.log(2 * math.pi) - 0.5 * math.log(a) - a * math.log1p(b / a) - (b - 0.5) * math.log1p(a / b)
            + _stirling_rest(a) + rest)


def _fraction(a: float, b: float, x: float) -> float:
    """The continued fraction of the incomplete beta function (modified Lentz)."""
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > _TINY else _TINY)
    h = d
    for m in range(1, _MAX_STEPS):
        for num in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
                    -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1.0 + num * d
            d = 1.0 / (d if abs(d) > _TINY else _TINY)
            c = 1.0 + num / c
            c = c if abs(c) > _TINY else _TINY
            h *= c * d
        if abs(c * d - 1.0) < 4 * _EPS:
            return h
    raise ArithmeticError("the incomplete beta function did not settle")


@lru_cache(maxsize=4096)
def beta_inc(a: float, b: float, x: float, y: float) -> float:
    """The regularised incomplete beta function I_x(a, b). y is 1 - x, given apart so that neither loses digits."""
    if x <= 0:
        return 0.0
    if y <= 0:
        return 1.0
    log_x = math.log(x) if x < 0.5 else math.log1p(-y)
    log_y = math.log(y) if y < 0.5 else math.log1p(-x)
    front = math.exp(a * log_x + b * log_y - _log_beta(a, b))
    if x < (a + 1.0) / (a + b + 2.0):
        return min(1.0, front * _fraction(a, b, x) / a)
    return max(0.0, 1.0 - front * _fraction(b, a, y) / b)


def normal_sf(z: float) -> float:
    """P(Z > z)."""
    return 0.5 * math.erfc(z / math.sqrt(2))


def normal_isf(p: float) -> float:
    """The z with P(Z > z) = p; infinite at 0 and 1."""
    if p <= 0:
        return _INF
    if p >= 1:
        return -_INF
    return -NormalDist().inv_cdf(p)


def t_two_tailed(t: float, df: float) -> float:
    """P(|T| > |t|) on df degrees of freedom; df may be infinite."""
    if df <= 0:
        raise ValueError("df must be positive")
    t = abs(t)
    if t == 0:
        return 1.0
    if df == _INF:
        return 2 * normal_sf(t)
    r = t / math.sqrt(df)
    if r > 1e150:
        return 0.0
    return beta_inc(df / 2, 0.5, 1 / (1 + r * r), r * r / (1 + r * r))


def t_sf(t: float, df: float) -> float:
    """P(T > t)."""
    half = t_two_tailed(t, df) / 2
    return half if t >= 0 else 1 - half


def t_isf(p: float, df: float) -> float:
    """The t with P(T > t) = p, for p of at most one half, by halving."""
    if not 0 < p <= 0.5:
        raise ValueError("p must be above 0 and at most 0.5")
    lo, hi = 0.0, 1.0
    while t_sf(hi, df) > p:
        lo, hi = hi, hi * 2
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if t_sf(mid, df) > p else (lo, mid)
    return (lo + hi) / 2


def f_sf(f: float, df1: float, df2: float) -> float:
    """P(F > f) on df1 and df2 degrees of freedom."""
    if df1 <= 0 or df2 <= 0:
        raise ValueError("degrees of freedom must be positive")
    if f <= 0:
        return 1.0
    r = df1 * f / df2
    if r == _INF:
        return 0.0
    return beta_inc(df2 / 2, df1 / 2, 1 / (1 + r), r / (1 + r))


def two_by_two_given_margins(a: int, b: int, c: int, d: int, ratio: float) -> tuple[float, float]:
    """For the table a b | c d with its margins fixed and a true odds ratio: the mean of the first cell, and the chance
    that it is below a plus half the chance that it is a. The conditional estimate of the odds ratio puts the mean at
    a; the median-unbiased (mid-p) one puts that chance at one half."""
    row, column, rest = a + b, a + c, d - a     # for a first cell k the others are row - k, column - k and rest + k
    bottom, top = max(0, -rest), min(row, column)

    def up(k: int) -> float:
        """The weight of k + 1 over that of k."""
        return ratio * (row - k) * (column - k) / ((k + 1) * (rest + k + 1))

    low, high = bottom, top                     # the likeliest k: the first whose next weight is not above it
    while low < high:
        mid = (low + high) // 2
        low, high = (mid + 1, high) if up(mid) > 1 else (low, mid)
    mode, weights = low, {low: 1.0}
    for step in (1, -1):
        k, w = mode, 1.0
        while bottom <= k + step <= top and w > 1e-18:
            w = w * up(k) if step == 1 else w / up(k - 1)
            k += step
            weights[k] = w
    total = math.fsum(weights.values())
    below = math.fsum(w for k, w in weights.items() if k < a)
    return (a + math.fsum((k - a) * w for k, w in weights.items()) / total,
            (below + weights.get(a, 0.0) / 2) / total)


def chi2_sf(x: float, df: int) -> float:
    """P(chi-square > x) on a whole number of degrees of freedom."""
    if df != int(df) or df < 1:
        raise ValueError("df must be a whole number of 1 or more")
    if x <= 0:
        return 1.0
    if x == _INF:
        return 0.0
    h = x / 2
    k, total = (1, math.erfc(math.sqrt(h))) if df % 2 else (2, math.exp(-h))
    while k < df:
        total += math.exp(k / 2 * math.log(h) - h - math.lgamma(k / 2 + 1))
        k += 2
    return min(1.0, total)

"""Wilson intervals and Newcombe's interval for a difference of two rates."""
from __future__ import annotations

import math


def wilson(k: int, n: int, z: float) -> tuple[float, float] | None:
    """The Wilson score interval for k of n; None when n is 0."""
    if n <= 0:
        return None
    p = k / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def newcombe_difference(k1: int, n1: int, k2: int, n2: int, z: float) -> tuple[float, float, float]:
    """(difference of rate 1 and rate 2, lower, upper): Newcombe's hybrid score interval from the two Wilson intervals."""
    w1, w2 = wilson(k1, n1, z), wilson(k2, n2, z)
    if w1 is None or w2 is None:
        raise ValueError("both rows need at least one paper")
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = w1
    l2, u2 = w2
    d = p1 - p2
    return d, d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)

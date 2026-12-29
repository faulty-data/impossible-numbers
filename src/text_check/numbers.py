"""Printed values as intervals.

A printed number stands for every value that rounds to it or is cut (truncated) to it: for a value printed with
``d`` decimals and ``h = 0.5 * 10**-d`` the magnitude lies in ``[|x| - h, |x| + 2h)``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)")
_SCIENTIFIC = re.compile(r"([-+]?(?:\d+(?:\.\d*)?|\.\d+))[eE]([-+]?\d+)")


def _decimal(text: str) -> Decimal:
    text = text.strip()
    if not _NUMBER.fullmatch(text):
        raise ValueError(f"not a plain number: {text!r}")
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError(f"not a plain number: {text!r}") from None


def _half_unit(text: str) -> Decimal:
    """``h = 0.5 * 10**-d`` where ``d`` is the number of printed decimals."""
    text = text.strip().lstrip("+-")
    d = len(text.split(".", 1)[1]) if "." in text else 0
    return Decimal(5).scaleb(-(d + 1))


def _magnitude(text: str) -> tuple[Decimal, Decimal]:
    x = abs(_decimal(text))
    h = _half_unit(text)
    return x - h, x + 2 * h


def magnitude_interval(value: str) -> tuple[float, float]:
    """``[|x| - h, |x| + 2h)`` as ``(lo, hi)``; ``lo`` is not cut at zero here."""
    lo, hi = _magnitude(value)
    return float(lo), float(hi)


@dataclass(frozen=True)
class PInterval:
    lo: float
    hi: float
    lo_closed: bool
    hi_closed: bool

    def meets(self, lo: float, hi: float) -> bool:
        """True when this interval shares a point with the closed range ``[lo, hi]``."""
        if hi < self.lo or (hi == self.lo and not self.lo_closed):
            return False
        if lo > self.hi or (lo == self.hi and not self.hi_closed):
            return False
        return True

    def wholly_below(self, a: float) -> bool:
        return self.hi < a or (self.hi == a and not self.hi_closed)

    def wholly_at_or_above(self, a: float) -> bool:
        return self.lo >= a


_OPS = {"=": "=", "<": "<", "<=": "<=", ">": ">", ">=": ">=", "≤": "<=", "≥": ">=", "=<": "<=", "=>": ">="}


def p_value_interval(value: str) -> tuple[Decimal, Decimal]:
    """The interval ``[v - h, v + 2h)`` of a printed exact p, ``v`` plain (``.045``) or scientific (``4.5e-3``)."""
    m = _SCIENTIFIC.fullmatch(value.strip())
    if m:
        lo, hi = _magnitude(m.group(1))
        scale = int(m.group(2))
        return lo.scaleb(scale), hi.scaleb(scale)
    return _magnitude(value)


def p_value_point(value: str) -> Decimal:
    m = _SCIENTIFIC.fullmatch(value.strip())
    if m:
        return abs(_decimal(m.group(1))).scaleb(int(m.group(2)))
    return abs(_decimal(value))


def printed_p(op: str, value: str) -> PInterval:
    """The values a printed p can stand for (rule R3)."""
    if op not in _OPS:
        raise ValueError(f"unknown p operator: {op!r}")
    op = _OPS[op]
    if op == "=":
        lo, hi = p_value_interval(value)
        lo = max(lo, Decimal(0))
        if hi > 1:
            return PInterval(float(lo), 1.0, True, True)
        return PInterval(float(lo), float(hi), True, False)
    v = min(float(p_value_point(value)), 1.0)
    if op == "<":
        return PInterval(0.0, v, True, False)
    if op == "<=":
        return PInterval(0.0, v, True, True)
    if op == ">":
        return PInterval(v, 1.0, False, True)
    return PInterval(v, 1.0, True, True)

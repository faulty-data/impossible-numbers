"""Parse printed table strings into exact values and closed rounding intervals."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Literal

MINUS_CHARS = "-−‒–—﹣－"
_SPACED_MINUS = "-−–"  # a minus of these may stand apart from its number: "− 0.80"
CURRENCY_CHARS = "$£€¥"
ASTERISK_LIKE = "∗⁎＊✱"  # U+2217, U+204E, U+FF0A, U+2731: print as the star of a significance mark
MARKER_CHARS = "*†‡§¶#+" + ASTERISK_LIKE

_ASTERISK_MAP = {ord(c): "*" for c in ASTERISK_LIKE}
_SPACES = " \t\r\n   "
_SEPS = ",    "
_INT_GROUPED = re.compile(r"^[0-9]{1,3}(?:[" + _SEPS + r"][0-9]{3})+$")
_INT_PLAIN = re.compile(r"^[0-9]*$")
_NUMBER = re.compile(
    r"^(?P<int>[0-9" + _SEPS + r"]*)(?:\.(?P<frac>[0-9]*))?"
    r"(?:[eE](?P<exp>[+" + re.escape(MINUS_CHARS) + r"]?[0-9]+))?$"
)
_BOUND = re.compile(r"^(?:p\s*)?(<=|≤|>=|≥|<|>|=)?\s*", re.IGNORECASE)

Bound = Literal["<", "<=", ">", ">="]
Bracket = Literal["", "()", "[]"]


@dataclass(frozen=True)
class Printed:
    raw: str
    value: Decimal | None
    decimals: int | None
    exponent: int
    marker: str
    is_percent: bool
    bound: Bound | None
    bracket: Bracket
    negative: bool = False  # sign as printed (distinguishes "-0.00" from "0.00")


class OutOfRange(ValueError):
    """A printed value whose whole rounding interval lies outside the allowed range."""


@dataclass(frozen=True)
class Interval:
    lo: Fraction
    hi: Fraction

    def intersects(self, other: Interval) -> bool:
        return self.lo <= other.hi and other.lo <= self.hi

    def __add__(self, other: Interval) -> Interval:
        return Interval(self.lo + other.lo, self.hi + other.hi)

    def contains(self, x: Fraction) -> bool:
        return self.lo <= x <= self.hi


def _strip(s: str) -> str:
    return s.strip(_SPACES)


def norm_marker(s: str) -> str:
    """Map each asterisk look-alike to *; every other character stays."""
    return s.translate(_ASTERISK_MAP)


def _split_marker(s: str) -> tuple[str, str]:
    t = s.rstrip(_SPACES)
    i = len(t)
    while i > 0 and t[i - 1] in MARKER_CHARS:
        i -= 1
    return _strip(t[:i]), norm_marker(t[i:])


def parse_printed(raw: str) -> Printed:
    s = _strip(raw)
    body, marker = _split_marker(s)
    bracket: Bracket = ""
    if len(body) >= 2 and body[0] == "(" and body[-1] == ")":
        bracket, body = "()", _strip(body[1:-1])
    elif len(body) >= 2 and body[0] == "[" and body[-1] == "]":
        bracket, body = "[]", _strip(body[1:-1])
    if bracket and not marker:
        body, marker = _split_marker(body)

    m = _BOUND.match(body)
    op = m.group(1) if m else None
    body = body[m.end():] if m else body
    bound: Bound | None = None
    if op in ("<", "<=", ">", ">="):
        bound = op  # type: ignore[assignment]
    elif op == "≤":
        bound = "<="
    elif op == "≥":
        bound = ">="

    is_percent = body.endswith("%")
    if is_percent:
        body = _strip(body[:-1])

    def missing() -> Printed:
        return Printed(raw, None, None, 0, marker, is_percent, bound, bracket)

    negative = False
    if body and (body[0] in MINUS_CHARS or body[0] == "+"):
        negative = body[0] in MINUS_CHARS
        spaced = body[0] in _SPACED_MINUS
        body = body[1:]
        if spaced:
            body = body.lstrip(_SPACES)
    if len(body) >= 2 and body[0] in CURRENCY_CHARS and (body[1].isdigit() or body[1] == "."):
        body = body[1:]
    nm = _NUMBER.match(body)
    if not nm:
        return missing()
    int_part, frac, exp = nm.group("int"), nm.group("frac"), nm.group("exp")
    if int_part and not (_INT_PLAIN.match(int_part) or _INT_GROUPED.match(int_part)):
        return missing()
    int_digits = re.sub("[" + _SEPS + "]", "", int_part)
    frac = frac or ""
    if not int_digits and not frac:
        return missing()
    exponent = 0
    if exp:
        for c in MINUS_CHARS:
            exp = exp.replace(c, "-")
        exponent = int(exp)
    text = f"{'-' if negative else ''}{int_digits or '0'}"
    if frac:
        text += "." + frac
    if exponent:
        text += f"E{exponent}"
    return Printed(raw, Decimal(text), len(frac), exponent, marker, is_percent,
                   bound, bracket, negative)


def interval(p: Printed, floor: Fraction | None = None,
             ceiling: Fraction | None = None) -> Interval:
    if p.value is None or p.decimals is None:
        raise ValueError(f"cannot form an interval for unparsed value {p.raw!r}")
    v = Fraction(p.value)
    u = Fraction(5, 10 ** (p.decimals + 1)) * Fraction(10) ** p.exponent
    if p.bound in ("<", "<="):
        if floor is None:
            raise ValueError(f"bound {p.bound!r} needs a floor")
        lo, hi = floor, v
    elif p.bound in (">", ">="):
        if ceiling is None:
            raise ValueError(f"bound {p.bound!r} needs a ceiling")
        lo, hi = v, ceiling
    elif p.negative and v == 0:
        lo, hi = -u, Fraction(0)
    else:
        lo, hi = v - u, v + u
    if floor is not None and hi < floor:
        raise OutOfRange(f"{p.raw!r} lies wholly below the floor {floor}")
    if ceiling is not None and lo > ceiling:
        raise OutOfRange(f"{p.raw!r} lies wholly above the ceiling {ceiling}")
    if floor is not None:
        lo = max(lo, floor)
    if ceiling is not None:
        hi = min(hi, ceiling)
    return Interval(lo, hi)


def _norm_raw(raw: str) -> str:
    t = "".join(ch for ch in raw if ch not in _SPACES).casefold()
    for c in MINUS_CHARS:
        t = t.replace(c, "-")
    return t


def same_printed(a: Printed, b: Printed) -> bool:
    if a.value is None and b.value is None:
        return _norm_raw(a.raw) == _norm_raw(b.raw)
    return (a.value == b.value and a.decimals == b.decimals
            and a.exponent == b.exponent and a.marker == b.marker
            and a.is_percent == b.is_percent and a.bound == b.bound)


_PLACEHOLDER = re.compile(
    r"^[\s(\[]*(?:[-–—−‒―.·•]*|ref\.?|reference|referent|base(?:line)?|omitted|n\s*/\s*a|na|n\.?\s*s\.?|nil)[\s)\]]*$",
    re.IGNORECASE,
)


def is_placeholder(raw: str) -> bool:
    """A cell that prints nothing to report: blank, dashes, dots, Ref., n/a, ns."""
    return bool(_PLACEHOLDER.match(raw))

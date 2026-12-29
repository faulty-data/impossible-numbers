"""One cell of a data file, and the exact reading of numbers."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import Decimal

_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?")
_MAX_NUMBER_LENGTH = 64  # longer text is never read as a number
MAX_EXACT_INTEGER = 2 ** 53  # a workbook stores numbers as binary doubles; whole numbers beyond this lose digits
MAX_STORED_DIGITS = 17


@dataclass(frozen=True)
class Cell:
    kind: str  # "number", "text", "blank", "formula" or "other"
    text: str
    value: Decimal | None


BLANK = Cell("blank", "", None)


def number_cell(text: str) -> Cell | None:
    """A number cell, or None when the text is anything but a plain number."""
    stripped = text.strip(" \t")
    if len(stripped) > _MAX_NUMBER_LENGTH or _NUMBER.fullmatch(stripped) is None:
        return None
    try:
        return Cell("number", stripped, Decimal(stripped))
    except ArithmeticError:
        return None


def stored_number_cell(text: str) -> Cell:
    """The number a workbook's XML stores as `text`, or an "other" cell when a double cannot hold it exactly enough.

    Not a number in the plain grammar, more than 17 significant digits, or a whole number beyond 2**53: other.
    """
    plain = number_cell(text) if text == text.strip() else None
    if plain is None:
        return Cell("other", "", None)
    if len(plain.value.normalize().as_tuple().digits) > MAX_STORED_DIGITS:
        return Cell("other", "", None)
    if plain.value == plain.value.to_integral_value() and abs(plain.value) > MAX_EXACT_INTEGER:
        return Cell("other", "", None)
    try:
        return float_cell(float(text))
    except (ValueError, OverflowError):
        return Cell("other", "", None)


def float_cell(x: float) -> Cell:
    """A stored binary number as the shortest text that reads back to the same number."""
    if not math.isfinite(x):
        return Cell("other", "", None)
    if x == 0:
        return Cell("number", "0", Decimal(0))  # a stored negative zero reads as zero in both readers
    text = repr(x)
    if text.endswith(".0"):
        text = text[:-2]
    return Cell("number", text, Decimal(text))


def significant_digits(value: Decimal) -> int:
    if value == 0:
        return 0
    digits = value.as_tuple().digits  # counted from the stored digits: normalize() would round to the context
    end = len(digits)
    while end > 1 and digits[end - 1] == 0:
        end -= 1
    return end


def decimal_places(value: Decimal) -> int:
    return max(0, -int(value.as_tuple().exponent))

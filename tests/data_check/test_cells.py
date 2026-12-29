from decimal import Decimal

import pytest

from data_check.cells import BLANK, Cell, decimal_places, float_cell, number_cell, significant_digits


@pytest.mark.parametrize("text, value", [
    ("2.50", "2.50"), ("-0.0042", "-0.0042"), ("+3", "3"), (".5", "0.5"), ("7.", "7"), ("1.2e-3", "0.0012"),
    ("1E5", "1E+5"), ("  4.04  ", "4.04"), ("0", "0"),
])
def test_number_cell_reads_plain_numbers_exactly(text, value):
    cell = number_cell(text)
    assert cell.kind == "number" and cell.value == Decimal(value) and cell.text == text.strip()


@pytest.mark.parametrize("text", ["1,234", "0,59", "12%", "$5", "1 234", "", "   ", "NA", "nan", "inf", "-", "1e", "0x1F",
                                  "1_000", "٣", "1.2.3", "--1"])
def test_number_cell_never_guesses(text):
    assert number_cell(text) is None


def test_number_cell_keeps_the_digits_as_written():
    assert number_cell("2.50").value.as_tuple().exponent == -2
    assert decimal_places(number_cell("2.50").value) == 2 and significant_digits(number_cell("2.50").value) == 2


@pytest.mark.parametrize("x, text", [(4.168116, "4.168116"), (20.0, "20"), (0.1, "0.1"), (1e-7, "1e-07"),
                                     (-3.0, "-3"), (0.1 + 0.2, "0.30000000000000004"), (1e22, "1e+22")])
def test_float_cell_is_the_shortest_text_that_reads_back(x, text):
    cell = float_cell(x)
    assert cell.kind == "number" and cell.text == text and float(cell.value) == x


def test_float_cell_of_no_number_is_other():
    assert float_cell(float("nan")).kind == "other" and float_cell(float("inf")).kind == "other"
    assert float_cell(float("nan")).value is None


@pytest.mark.parametrize("text, digits, places", [
    ("2.472023", 7, 6), ("0.004200", 2, 6), ("1500", 2, 0), ("1532", 4, 0), ("0", 0, 0), ("0.00", 0, 2),
    ("1.234E+5", 4, 0), ("-12.5", 3, 1), ("1E+2", 1, 0), ("100.0", 1, 1),
])
def test_digits_and_places(text, digits, places):
    assert significant_digits(Decimal(text)) == digits and decimal_places(Decimal(text)) == places


def test_blank_and_equality():
    assert BLANK == Cell("blank", "", None)
    assert number_cell("2.5").value == number_cell("2.50").value          # numerically equal
    assert number_cell("2.5") != number_cell("2.50")                      # but not the same stored text

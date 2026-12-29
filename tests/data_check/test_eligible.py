from decimal import Decimal
from fractions import Fraction

import pytest

pytest.importorskip("openpyxl")

from data_check.eligible import Params, is_axis, numbers, why_not  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from tests.data_check.builders import wells, write_xlsx  # noqa: E402
from tests.data_check.tables import read_columns, series_of  # noqa: E402


def test_the_starting_values():
    p = Params()
    assert (p.n_min, p.distinct_min, p.fine_digits, p.surprise_min) == (10, 8, 4, 9)
    assert (p.mode_share_max, p.fine_share) == (Fraction(1, 4), Fraction(4, 5))


def test_twenty_different_fine_readings_are_eligible(tmp_path):
    assert why_not(series_of(tmp_path, wells(20))) is None


def test_numbers_are_the_stored_values_in_row_order_without_the_blanks(tmp_path):
    s = series_of(tmp_path, ["1.50", None, "2.25", "3"])
    assert numbers(s) == (Decimal("1.50"), Decimal("2.25"), Decimal("3"))


# E3

def test_nine_values_are_too_few_and_ten_are_enough(tmp_path):
    assert why_not(series_of(tmp_path, wells(9))) == "too_short"
    assert why_not(series_of(tmp_path, wells(10))) is None


def test_blank_rows_inside_a_series_are_not_counted(tmp_path):
    w = wells(9)
    assert why_not(series_of(tmp_path, w[:4] + [None, None, None] + w[4:])) == "too_short"


def test_the_length_can_be_set(tmp_path):
    assert why_not(series_of(tmp_path, wells(10)), Params(n_min=11)) == "too_short"


# E5

def test_two_digit_values_are_coarse(tmp_path):
    values = ["0.12", "0.47", "0.33", "0.91", "0.58", "0.26", "0.74", "0.05", "0.69", "0.81", "0.44", "0.17"]
    assert why_not(series_of(tmp_path, values)) == "coarse"


def test_answers_on_a_scale_of_one_to_five_are_coarse(tmp_path):
    assert why_not(series_of(tmp_path, [1 + (i * 7) % 5 for i in range(200)])) == "coarse"


def test_trailing_zeros_do_not_make_a_value_fine(tmp_path):
    values = [f"{2 + i}.{d}00000" for i, d in enumerate([1, 4, 7, 2, 5, 8, 3, 6, 9, 1, 4, 7])]
    assert why_not(series_of(tmp_path, values)) == "coarse"


def test_four_fifths_fine_is_enough_and_less_is_not(tmp_path):
    coarse = ["0.11", "0.12", "0.13", "0.14", "0.15"]
    assert why_not(series_of(tmp_path, wells(16) + coarse[:4])) is None        # 16 of 20
    assert why_not(series_of(tmp_path, wells(15) + coarse)) == "coarse"        # 15 of 20


def test_zero_has_no_significant_digits(tmp_path):
    assert why_not(series_of(tmp_path, wells(15) + ["0", "0.0", "0.000", "0", "0"])) == "coarse"


# E4

def test_one_value_thirty_times_has_too_few_values(tmp_path):
    assert why_not(series_of(tmp_path, ["4.168116"] * 30)) == "few_values"


def test_seven_different_values_are_too_few_and_eight_are_enough(tmp_path):
    assert why_not(series_of(tmp_path, wells(7) * 2)) == "few_values"
    assert why_not(series_of(tmp_path, wells(8) * 2)) is None


def test_a_value_filling_more_than_a_quarter_of_the_rows(tmp_path):
    assert why_not(series_of(tmp_path, wells(14) + ["3.141593"] * 6)) == "one_value_common"   # 6 of 20
    assert why_not(series_of(tmp_path, wells(15) + ["3.141593"] * 5)) is None                 # 5 of 20


def test_equal_numbers_written_differently_are_one_value(tmp_path):
    assert why_not(series_of(tmp_path, wells(14) + ["3.141593", "3.1415930", "03.141593", "3.141593", "3.141593e0",
                                                    "3.141593"])) == "one_value_common"


# E6

def test_years_are_an_axis(tmp_path):
    assert why_not(series_of(tmp_path, list(range(2001, 2021)))) == "axis"


def test_a_falling_constant_step_is_an_axis(tmp_path):
    values = [f"{1 + i / 10000:.4f}" for i in range(1, 21)]
    assert why_not(series_of(tmp_path, values)) == "axis"
    assert why_not(series_of(tmp_path, values[::-1])) == "axis"


def test_a_step_that_changes_once_is_not_an_axis(tmp_path):
    values = [f"{1 + i / 10000:.4f}" for i in range(1, 21)]
    values[10] = "1.00115"
    s = series_of(tmp_path, values)
    assert is_axis(numbers(s)) is False
    assert why_not(s) == "ordered"          # still rising all the way: see the ordered rule


def test_blanks_inside_an_axis_do_not_hide_it(tmp_path):
    values = [f"{1 + i / 10000:.4f}" for i in range(1, 21)]
    assert why_not(series_of(tmp_path, values[:5] + [None] + values[5:])) == "axis"


def test_an_axis_stored_as_binary_numbers_is_still_an_axis(tmp_path):
    # 1.2345 + k/10 as a workbook stores it: some values carry 17 digits and miss the exact step by a hair
    values = [f"{1.2345 + k / 10:.4f}" for k in range(20)]
    values[3] = "1.5345000000000002"
    values[9] = "2.1344999999999996"
    assert why_not(series_of(tmp_path, values)) == "axis"


def test_a_visible_departure_from_the_step_is_not_excused(tmp_path):
    values = [f"{1.2345 + k / 10:.4f}" for k in range(20)]
    values[3] = "1.5345000000001"       # 14 digits: no allowance
    assert is_axis(numbers(series_of(tmp_path, values))) is False
    values[3] = "1.5345000000000302"    # 17 digits, but off by more than the allowance
    assert is_axis(numbers(series_of(tmp_path, values))) is False


# ordered, and whole numbers (added after the build: see the task file)

def test_sampling_times_with_unequal_steps_are_ordered(tmp_path):
    times = ["0.2500", "0.5001", "1.0002", "2.0003", "4.0004", "8.0005", "12.0006", "24.0007", "48.0008", "72.0009",
             "96.0011", "120.0012"]
    assert why_not(series_of(tmp_path, times)) == "ordered"
    assert why_not(series_of(tmp_path, times[::-1])) == "ordered"


def test_a_sorted_column_with_ties_is_ordered(tmp_path):
    values = sorted(wells(18) + wells(2))
    assert why_not(series_of(tmp_path, values)) == "ordered"


def test_a_sorted_column_with_a_few_rows_out_of_place_is_still_ordered(tmp_path):
    values = sorted(wells(21))                       # 20 steps
    values[7], values[8] = values[8], values[7]      # 1 fall of 20
    assert why_not(series_of(tmp_path, values)) == "ordered"
    values[14], values[15] = values[15], values[14]  # 2 falls of 20: one in ten, still ordered
    assert why_not(series_of(tmp_path, values)) == "ordered"
    values[2], values[3] = values[3], values[2]      # 3 falls of 20
    assert why_not(series_of(tmp_path, values)) is None


def test_a_time_grid_repeated_for_a_few_subjects_is_ordered_and_for_many_is_not(tmp_path):
    grid = ["0.0833", "0.1667", "0.2501", "0.5002", "1.0003", "2.0004", "4.0005", "8.0006"]
    assert why_not(series_of(tmp_path, grid * 3)) == "ordered"     # 21 rises, 2 falls: under one in ten
    assert why_not(series_of(tmp_path, grid * 10)) is None         # 70 rises, 9 falls: over one in ten



def test_a_column_of_whole_numbers_is_not_compared(tmp_path):
    codes = [36061, 6037, 17031, 48201, 4013, 6073, 12086, 36047, 48113, 53033, 32003, 6059]
    assert why_not(series_of(tmp_path, codes)) == "whole_numbers"
    assert why_not(series_of(tmp_path, [f"{c}.0" for c in codes])) == "whole_numbers"
    assert why_not(series_of(tmp_path, codes[:11] + ["6059.5"])) == "whole_numbers"      # one stray decimal
    mixed = wells(20)
    for place, code in zip((1, 6, 11, 16), codes):                                       # 4 of 20 whole, spread out
        mixed[place] = code
    assert why_not(series_of(tmp_path, mixed)) is None
    mixed[0] = 77
    assert why_not(series_of(tmp_path, mixed)) == "whole_numbers"                        # 5 of 20


def test_a_sorted_column_of_whole_numbers_is_called_ordered(tmp_path):
    assert why_not(series_of(tmp_path, sorted([36061, 6037, 17031, 48201, 4013, 6073, 12086, 36047, 48113, 53033]))) \
        == "ordered"


def test_the_allowance_starts_at_fifteen_digits_and_is_two_units_of_the_fifteenth():
    from decimal import Decimal as D
    base = [D("1.2345") + k * D("0.1") for k in range(12)]
    def with_value(text):
        values = list(base)
        values[5] = D(text)
        return values
    assert is_axis(with_value("1.73450000000002")) is True      # 15 digits, off by 2 units of the 15th
    assert is_axis(with_value("1.73450000000003")) is False     # off by 3 units
    assert is_axis(with_value("1.7345000000002")) is False      # 14 digits: no allowance at all
    assert is_axis(base) is True


def test_extreme_values_are_handled_exactly(tmp_path):
    # the first three have one significant digit each; the long ones are counted in full, whatever the context
    odd = ["1e999", "1e-999", "-1e999", "9" * 60 + ".123", "1." + "3" * 60]
    assert why_not(series_of(tmp_path, odd + [str(v) for v in wells(10)])) is None        # 12 of 15 fine
    assert why_not(series_of(tmp_path, odd + [str(v) for v in wells(9)])) == "coarse"     # 11 of 14
    assert is_axis(numbers(series_of(tmp_path, ["1e999", "2e999", "3e999", "4e999"], heading="y"))) is True


# the order of the reasons, and what the reader already found

def test_the_first_reason_in_the_fixed_order_is_given(tmp_path):
    assert why_not(series_of(tmp_path, ["0.12", "0.47", "0.33"])) == "too_short"            # also coarse
    assert why_not(series_of(tmp_path, ["0.5"] * 12)) == "coarse"                            # also few values
    assert why_not(series_of(tmp_path, wells(3) * 4)) == "few_values"                        # also one value common
    assert why_not(series_of(tmp_path, list(range(1001, 1021)))) == "axis"


def test_a_problem_found_by_the_reader_comes_first(tmp_path):
    w = wells(12)
    rows = [["A", "B"]] + [[v, ("f", f"A{i + 2}", v)] for i, v in enumerate(w)]
    got = read_file(write_xlsx(tmp_path / "f.xlsx", [{"name": "S", "rows": rows}]))
    a, b = got.sheets[0].series
    assert why_not(a) is None
    assert why_not(b) == "formula"
    got = read_columns(tmp_path, {"A": w, "": w})
    assert [why_not(s) for s in got.sheets[0].series] == [None, "no_heading"]
    short = read_columns(tmp_path, {"A": w[:3], "": w[:3]}, name="s.csv")
    assert [why_not(s) for s in short.sheets[0].series] == ["too_short", "no_heading"]

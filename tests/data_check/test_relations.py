from decimal import Decimal
from fractions import Fraction

import pytest

pytest.importorskip("openpyxl")

from data_check.relations import find_relations, multiple_range, shift_range  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from tests.data_check.builders import wells, write_xlsx  # noqa: E402
from tests.data_check.tables import read_columns  # noqa: E402

D = Decimal


def big(n, seed=7):
    """n readings between 200 and 700 with seven significant digits, as text."""
    return [f"{v * 100:.4f}" for v in wells(n, seed)]


def times(values, k, places):
    return [f"{D(v) * D(k):.{places}f}" for v in values]


def plus(values, c, places=4):
    return [f"{D(v) + D(c):.{places}f}" for v in values]


def only(report):
    (r,) = report.relations
    return r


A176 = big(176)


# rule 2: T13 to T17

def test_a_column_that_is_one_number_times_another_is_a_multiple(tmp_path):
    report = find_relations(read_columns(tmp_path, {"mass": A176, "other": big(176, 3), "yield": times(A176, "0.59", 2)}))
    assert report.pairs == 3 and report.too_many is False
    r = only(report)
    assert (r.kind, r.a.heading, r.b.heading) == ("multiple", "mass", "yield")
    assert (r.rows_matching, r.rows_compared) == (176, 176)
    assert r.low <= Fraction("0.59") <= r.high
    assert r.high - r.low < Fraction(1, 20000)
    assert (r.excused, r.flagged) == (None, True)


def test_the_source_may_come_second_in_the_file(tmp_path):
    r = only(find_relations(read_columns(tmp_path, {"yield": times(A176, "0.59", 2), "mass": A176})))
    assert (r.a.heading, r.b.heading) == ("mass", "yield")
    assert r.flagged is True


def test_a_hundred_times_is_not_flagged(tmp_path):
    r = only(find_relations(read_columns(tmp_path, {"share": A176, "percent": times(A176, "100", 2)})))
    assert (r.kind, r.excused, r.flagged) == ("multiple", "whole_number", False)


@pytest.mark.parametrize("k, places, excused", [
    ("3", 4, "whole_number"), ("1000", 1, "whole_number"), ("0.25", 6, "whole_number"), ("-1", 4, "sign"),
    ("0.001", 7, "whole_number"), ("0.0001", 8, "whole_number"), ("0.00000001", 12, "power_of_ten"), ("2.54", 5, "conversion"), ("0.45359237", 6, "conversion"),
    ("2.2046226218", 5, "conversion"), ("1.96", 5, "statistical"), ("-0.59", 2, None), ("1001", 1, "whole_number"), ("1.5", 4, "simple_fraction"), ("1.8", 4, "simple_fraction"),
    ("0.75", 4, "simple_fraction"), ("6.894757", 6, "conversion"), ("0.0004", 8, "whole_number"), ("0.59", 2, None),
    ("1.37", 4, None),
    ("0.3937", 5, "conversion"),  # 1/2.54 = 0.393701 rounded to four digits (task D6, rule C1)
    ("0.3938", 5, None),      # close to 1/2.54 = 0.393701 but no rounding of it
])
def test_ordinary_constants_are_not_flagged(tmp_path, k, places, excused):
    r = only(find_relations(read_columns(tmp_path, {"x": A176, "y": times(A176, k, places)})))
    assert r.kind == "multiple"
    assert (r.excused, r.flagged) == (excused, excused is None)


def test_a_standard_error_beside_its_standard_deviation_is_not_flagged(tmp_path):
    sd = big(40)
    se = [f"{D(v) / D(30).sqrt():.5f}" for v in sd]          # n = 30 in every row
    r = only(find_relations(read_columns(tmp_path, {"sd": sd, "se": se})))
    assert (r.kind, r.excused, r.flagged) == ("multiple", "root", False)


def test_a_column_divided_by_its_own_largest_value_is_not_flagged(tmp_path):
    top = max(D(v) for v in A176)
    scaled = [f"{D(v) / top:.6f}" for v in A176]
    assert "1.000000" in scaled
    r = only(find_relations(read_columns(tmp_path, {"raw": A176, "scaled": scaled})))
    assert (r.excused, r.flagged) == ("normalisation", False)
    r = only(find_relations(read_columns(tmp_path, {"scaled": scaled, "raw": A176}, name="back.csv")))
    assert (r.excused, r.flagged) == ("normalisation", False)


def test_a_column_as_a_percentage_of_its_total_is_not_flagged(tmp_path):
    a = big(40)
    total = sum(D(v) for v in a)
    pct = [f"{D(v) / total * 100:.6f}" for v in a]
    r = only(find_relations(read_columns(tmp_path, {"count": a, "pct of all": pct})))
    assert (r.excused, r.flagged) == ("normalisation", False)


def test_a_column_divided_by_its_mean_is_not_flagged(tmp_path):
    a = big(40)
    mean = sum(D(v) for v in a) / 40
    rel = [f"{D(v) / mean:.7f}" for v in a]
    r = only(find_relations(read_columns(tmp_path, {"x": a, "x rel": rel})))
    assert (r.excused, r.flagged) == ("normalisation", False)


def test_one_row_off_by_one_unit_in_the_last_digit_is_no_multiple(tmp_path):
    b = times(A176, "0.59", 2)
    b[100] = f"{D(b[100]) + D('0.01'):.2f}"
    got = read_columns(tmp_path, {"mass": A176, "yield": b})
    assert find_relations(got).relations == ()
    x, y = got.sheets[0].series
    assert multiple_range(x, y, same_sheet=True) is None


def test_honest_noise_in_the_fourth_digit_is_no_multiple(tmp_path):
    noise = wells(176, seed=5)
    b = [f"{D(v) * D('0.59') * (1 + (D(str(e)) - 4) / 1000):.2f}" for v, e in zip(A176, noise)]
    assert find_relations(read_columns(tmp_path, {"mass": A176, "yield": b})).relations == ()


def test_the_range_of_k_is_the_overlap_of_every_row(tmp_path):
    got = read_columns(tmp_path, {"a": ["200.00", "400.00", "800.00"] + big(9), "b": ["118.0", "236.0", "472.0"] + times(big(9), "0.59", 1)})
    a, b = got.sheets[0].series
    low, high = multiple_range(a, b, same_sheet=True)
    assert low <= Fraction("0.59") <= high
    assert high <= Fraction("472.05") / 800 and low >= Fraction("471.95") / 800     # the tightest of the first three rows


def test_the_finest_digit_of_the_column_sets_the_rounding_for_every_row(tmp_path):
    # 0.59 x 200 = 118.00, which a workbook stores as 118: the row is still held to two decimals, not to whole numbers
    a = ["200.0000"] + big(11)
    b = ["118"] + times(big(11), "0.59", 2)
    got = read_columns(tmp_path, {"a": a, "b": b})
    x, y = got.sheets[0].series
    assert multiple_range(x, y, same_sheet=True) is not None
    b[0] = "118.3"                                    # within half a unit of a whole number, but not of two decimals
    got = read_columns(tmp_path, {"a": a, "b": b}, name="off.csv")
    x, y = got.sheets[0].series
    assert multiple_range(x, y, same_sheet=True) is None


def test_a_zero_in_the_source_needs_a_zero_in_the_other(tmp_path):
    a = ["0.0000"] + big(11)
    got = read_columns(tmp_path, {"a": a, "b": ["0.00"] + times(big(11), "0.59", 2)})
    x, y = got.sheets[0].series
    assert multiple_range(x, y, same_sheet=True) is not None
    got = read_columns(tmp_path, {"a": a, "b": ["0.01"] + times(big(11), "0.59", 2)}, name="off.csv")
    x, y = got.sheets[0].series
    assert multiple_range(x, y, same_sheet=True) is None


def test_a_copy_is_not_a_multiple_or_a_shift(tmp_path):
    got = read_columns(tmp_path, {"a": A176, "b": A176})
    assert find_relations(got).relations == ()
    rounded = [f"{D(v):.2f}" for v in A176]            # the same values to two decimals: k = 1 fits
    assert find_relations(read_columns(tmp_path, {"a": A176, "b": rounded}, name="r.csv")).relations == ()


def test_a_blank_beside_a_value_ends_any_relation(tmp_path):
    b = times(A176, "0.59", 2)
    b[50] = None
    assert find_relations(read_columns(tmp_path, {"label": ["r"] * 176, "mass": A176, "yield": b})).relations == ()
    a = list(A176)
    a[50] = None
    r = only(find_relations(read_columns(tmp_path, {"label": ["r"] * 176, "mass": a, "yield": b}, name="both.csv")))
    assert (r.rows_matching, r.rows_compared) == (175, 175)


def test_binary_storage_of_a_product_is_allowed_for(tmp_path):
    a = [float(v) for v in big(40)]
    b = [x * 0.59 for x in a]                         # as a spreadsheet computes and stores it: 15 to 17 digits
    assert any(len(repr(v).replace(".", "")) >= 16 for v in b)
    rows = [["mass", "yield"]] + [[x, y] for x, y in zip(a, b)]
    r = only(find_relations(read_file(write_xlsx(tmp_path / "w.xlsx", [{"name": "S", "rows": rows}]))))
    assert (r.kind, r.a.heading, r.flagged) == ("multiple", "mass", True)
    assert r.low <= Fraction("0.59") <= r.high


# rule 3: T18 to T22

A336 = [f"{v:.6f}" for v in wells(336)]


def test_a_column_that_is_another_plus_one_number_is_a_shift(tmp_path):
    report = find_relations(read_columns(tmp_path, {"before": A336, "after": plus(A336, "-0.0042", 6)}))
    r = only(report)
    assert (r.kind, r.a.heading, r.b.heading) == ("shift", "before", "after")
    assert (r.rows_matching, r.rows_compared) == (336, 336)
    assert (r.low, r.high) == (Fraction("-0.0042"), Fraction("-0.0042"))
    assert (r.excused, r.flagged) == (None, True)


def test_one_row_with_another_difference_is_no_shift(tmp_path):
    b = plus(A336, "-0.0042", 6)
    b[200] = f"{D(b[200]) + D('0.000001'):.6f}"
    got = read_columns(tmp_path, {"before": A336, "after": b})
    assert find_relations(got).relations == ()
    x, y = got.sheets[0].series
    assert shift_range(x, y, same_sheet=True) is None


def test_a_column_with_its_own_mean_taken_off_is_not_flagged(tmp_path):
    a = A336[:40]
    mean = sum(D(v) for v in a) / 40
    r = only(find_relations(read_columns(tmp_path, {"x": a, "x centred": plus(a, -mean, 6)})))
    assert (r.kind, r.excused, r.flagged) == ("shift", "centring", False)
    r = only(find_relations(read_columns(tmp_path, {"x centred": plus(a, -mean, 6), "x": a}, name="back.csv")))
    assert (r.excused, r.flagged) == ("centring", False)


@pytest.mark.parametrize("pick", ["first", "last", "min", "max", "median"])
def test_a_column_with_its_own_starting_value_or_extreme_taken_off_is_not_flagged(tmp_path, pick):
    a = A336[:41]
    values = sorted(D(v) for v in a)
    base = {"first": D(a[0]), "last": D(a[-1]), "min": values[0], "max": values[-1], "median": values[20]}[pick]
    r = only(find_relations(read_columns(tmp_path, {"x": a, "change": plus(a, -base, 6)})))
    assert (r.kind, r.excused, r.flagged) == ("shift", "centring", False)


def test_whole_number_columns_are_never_a_flagged_shift(tmp_path):
    # mostly-whole columns are not compared at all (rule E), so this pair is never reached
    years = [1987, 1962, 1990, 1975, 1981, 1969, 1993, 1958, 1977, 1984, 1966, 1971]
    report = find_relations(read_columns(tmp_path, {"born": years, "age": [2020 - y for y in years]}))
    assert report.relations == () and report.pairs == 0


@pytest.mark.parametrize("c, excused", [("1", "offset"), ("-100", "offset"), ("273.15", "conversion"),
                                        ("-273.15", "conversion"), ("0.5", None), ("-0.0042", None)])
def test_whole_offsets_and_temperature_scales_are_not_flagged(tmp_path, c, excused):
    a = A336[:60]
    r = only(find_relations(read_columns(tmp_path, {"x": a, "y": plus(a, c, 6)})))
    assert r.kind == "shift"
    assert (r.excused, r.flagged) == (excused, excused is None)


def test_binary_storage_of_a_sum_is_allowed_for(tmp_path):
    a = [float(v) for v in A336[:40]]
    b = [x - 0.0042 for x in a]
    assert any(len(repr(v).replace(".", "")) >= 16 for v in b)
    rows = [["before", "after"]] + [[x, y] for x, y in zip(a, b)]
    r = only(find_relations(read_file(write_xlsx(tmp_path / "w.xlsx", [{"name": "S", "rows": rows}]))))
    assert (r.kind, r.a.heading, r.flagged) == ("shift", "before", True)
    assert r.low <= Fraction("-0.0042") <= r.high
    assert r.high - r.low < Fraction(1, 10 ** 12)


# pairs, sheets, limits

def test_relations_are_found_across_sheets_of_equal_length(tmp_path):
    one = [["mass"]] + [[float(v)] for v in A176[:30]]
    two = [["note"], ["yield"]] + [[float(v)] for v in times(A176[:30], "0.59", 2)]
    got = read_file(write_xlsx(tmp_path / "w.xlsx", [{"name": "A", "rows": one}, {"name": "B", "rows": two}]))
    r = only(find_relations(got))
    assert (r.a.sheet, r.b.sheet, r.kind, r.flagged) == ("A", "B", "multiple", True)


def test_columns_that_start_on_different_rows_of_one_sheet_are_no_relation(tmp_path):
    b = [None] + times(A176[:30], "0.59", 2)
    got = read_columns(tmp_path, {"label": ["r"] * 31, "mass": A176[:30] + [None], "yield": b})
    assert find_relations(got).relations == ()


def test_too_many_pairs_are_not_tried(tmp_path):
    columns = {f"c{i}": big(12, seed=50 + i) for i in range(12)}
    columns["c11"] = times(columns["c0"], "0.59", 2)
    got = read_columns(tmp_path, columns)
    assert len(find_relations(got).relations) == 1
    report = find_relations(got, max_pairs_tried=65)
    assert (report.pairs, report.too_many, report.relations) == (66, True, ())
    assert find_relations(got, max_pairs_tried=66).too_many is False


def test_a_hundred_and_fifty_columns_are_tried_in_seconds(tmp_path):
    import time
    columns = {f"c{i}": big(100, seed=300 + i) for i in range(150)}
    columns["c149"] = times(columns["c5"], "0.59", 2)
    got = read_columns(tmp_path, columns)
    start = time.perf_counter()
    report = find_relations(got)
    assert time.perf_counter() - start < 5.0
    assert report.pairs == 150 * 149 // 2
    assert [(r.a.heading, r.b.heading, r.flagged) for r in report.relations] == [("c5", "c149", True)]


def test_a_skipped_file_has_no_relations(tmp_path):
    path = tmp_path / "x.dta"
    path.write_bytes(b"stata")
    report = find_relations(read_file(path))
    assert (report.pairs, report.too_many, report.relations) == (0, False, ())


# cases from the separate reviewer's reading of the change

def workbook_pair(tmp_path, a, b, name="w.xlsx"):
    rows = [["x", "y"]] + [[p, q] for p, q in zip(a, b)]
    return only(find_relations(read_file(write_xlsx(tmp_path / name, [{"name": "S", "rows": rows}]))))


@pytest.mark.parametrize("label, k, excused", [
    ("pi", 3.141592653589793, "statistical"), ("radians", 0.017453292519943295, "statistical"),
    ("degrees", 57.29577951308232, "statistical"), ("ln 10", 2.302585092994046, "statistical"),
    ("log10 e", 0.4342944819032518, "statistical"), ("1 / ln 2", 1.4426950408889634, "statistical"),
    ("z 95", 1.959963984540054, "statistical"), ("z 99", 2.5758293035489004, "statistical"),
    ("root 2", 1.4142135623730951, "root"), ("pounds", 0.45359237, "conversion"),
])
def test_a_constant_computed_by_a_spreadsheet_is_still_ordinary(tmp_path, label, k, excused):
    a = [float(v) for v in big(40)]
    r = workbook_pair(tmp_path, a, [x * k for x in a])
    assert (r.kind, r.excused, r.flagged) == ("multiple", excused, False)


@pytest.mark.parametrize("k, places", [("0.0254", 10), ("1609.344", 6), ("0.028349523125", 12), ("4046.8564224", 7),
                                       ("0.44704", 9), ("0.09290304", 10), ("6.4516", 8), ("16.387064", 8),
                                       ("2.589988110336", 10)])
def test_conversions_at_any_power_of_ten_and_of_areas_and_volumes_are_ordinary(tmp_path, k, places):
    r = only(find_relations(read_columns(tmp_path, {"x": A176[:60], "y": times(A176[:60], k, places)})))
    assert (r.kind, r.excused, r.flagged) == ("multiple", "conversion", False)


@pytest.mark.parametrize("k, places, excused", [
    ("0.000001", 12, "whole_number"), ("0.000000999999", 14, None),      # one in 1,000,001
   
    ("0.000000000001", 18, "power_of_ten"), ("0.0000000000001", 19, None),
    ("0.9166666666666667", 12, "simple_fraction"),       # 11/12
    ("1.0833333333333333", 12, None),                    # 13/12
    ("316.2277660168379", 10, "root"),                   # the square root of 100,000
    ("316.2293471517152", 10, None),                     # the square root of 100,001
])
def test_the_limits_of_the_ordinary_constants(tmp_path, k, places, excused):
    r = only(find_relations(read_columns(tmp_path, {"x": A176[:60], "y": times(A176[:60], k, places)})))
    assert r.kind == "multiple"
    assert (r.excused, r.flagged) == (excused, excused is None)


def test_negative_sources_and_negative_constants_keep_the_range_right(tmp_path):
    a = [f"{D(v) - 450:.4f}" for v in A176[:60]]             # about half the sources are negative
    assert any(v.startswith("-") for v in a) and any(not v.startswith("-") for v in a)
    for k in ("0.59", "-0.59"):
        got = read_columns(tmp_path, {"x": a, "y": times(a, k, 3)}, name=f"n{k}.csv")
        x, y = got.sheets[0].series
        low, high = multiple_range(x, y, same_sheet=True)
        assert low <= Fraction(k) <= high
        for p, q in zip(a, times(a, k, 3)):                    # both ends satisfy every row
            for end in (low, high):
                assert abs(end * Fraction(p) - Fraction(q)) <= Fraction(1, 2000)
        r = only(find_relations(got))
        assert (r.kind, r.excused) == ("multiple", None)


def test_the_room_for_binary_storage_is_two_units_of_the_fifteenth_digit_of_each_value(tmp_path):
    from data_check.relations import allowance
    assert allowance(D("1.23456789012345")) == Fraction(2, 10 ** 14)          # 15 digits
    assert allowance(D("1.2345678901234")) == 0                               # 14 digits
    assert allowance(D("123.456789012345678")) == Fraction(2, 10 ** 12)
    assert allowance(D("1.00000000000000000000000000000001")) == Fraction(2, 10 ** 14)    # counted in full
    assert allowance(D("1.50000000000000")) == 0                              # trailing zeros are not digits
    assert allowance(D("1.5"), True) == Fraction(2, 10 ** 14)                 # a short value of a binary column
    # a shift where only the source carries the long digits still gets its room
    a = ["4.16811600000000012", "4.66633299999999988"] + A336[2:40]
    b = plus(A336[:40], "-0.0042", 6)
    r = only(find_relations(read_columns(tmp_path, {"x": a, "y": b})))
    assert (r.kind, r.flagged) == ("shift", True)
    assert r.low <= Fraction("-0.0042") <= r.high
    a[0] = "4.16811600000004012"                                              # off by more than the room
    assert find_relations(read_columns(tmp_path, {"x": a, "y": b}, name="off.csv")).relations == ()


def test_the_other_scale_shifts_and_the_reverse_direction(tmp_path):
    a = A336[:60]
    for c in ("459.67", "-459.67", "32", "-32"):
        r = only(find_relations(read_columns(tmp_path, {"x": a, "y": plus(a, c, 6)}, name=f"s{c}.csv")))
        assert r.excused in ("conversion", "offset")
    r = only(find_relations(read_columns(tmp_path, {"y": plus(a, "459.67", 6), "x": a}, name="rev.csv")))
    assert (r.kind, r.a.heading, r.excused) == ("shift", "y", "conversion")
    assert (r.low, r.high) == (Fraction("-459.67"), Fraction("-459.67"))


def test_the_middle_of_an_even_number_of_values_is_a_centre(tmp_path):
    a = A336[:40]
    values = sorted(D(v) for v in a)
    middle = (values[19] + values[20]) / 2
    r = only(find_relations(read_columns(tmp_path, {"x": a, "y": plus(a, -middle, 7)})))
    assert (r.kind, r.excused) == ("shift", "centring")


def test_a_percentage_of_the_largest_value_in_reverse_is_ordinary(tmp_path):
    a = big(40)
    top = max(D(v) for v in a)
    pct = [f"{D(v) / top * 100:.6f}" for v in a]
    r = only(find_relations(read_columns(tmp_path, {"pct": pct, "raw": a})))
    assert (r.excused, r.flagged) == ("normalisation", False)


def test_long_columns_cost_little_when_nothing_is_related(tmp_path):
    import time
    import random
    rnd = random.Random(900)
    columns = {f"c{i}": [f"{rnd.uniform(200, 700):.4f}" for _ in range(2000)] for i in range(60)}
    got = read_columns(tmp_path, columns)
    start = time.perf_counter()
    report = find_relations(got)
    assert time.perf_counter() - start < 3.0
    assert report.pairs == 60 * 59 // 2 and report.relations == ()


def test_relations_come_in_reading_order(tmp_path):
    a = A176[:30]
    got = read_columns(tmp_path, {"p": a, "q": times(a, "0.59", 2), "r": plus(a, "-0.0042", 4), "s": times(a, "1.37", 3)})
    assert [(r.kind, r.a.heading, r.b.heading) for r in find_relations(got).relations] == [
        ("multiple", "p", "q"), ("shift", "p", "r"), ("multiple", "p", "s"), ("multiple", "s", "q")]

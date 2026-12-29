import datetime
import time
from decimal import Decimal

import pytest

pytest.importorskip("openpyxl")

from data_check.eligible import Params  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from data_check.runs import find_runs, run_why_not, same_units  # noqa: E402
from tests.data_check.builders import wells, write_xlsx  # noqa: E402
from tests.data_check.tables import read_columns  # noqa: E402

W1, W2 = wells(20), wells(20, seed=11)


def only(report):
    (r,) = report.runs
    return r


def book(tmp_path, sheets, name="b.xlsx"):
    return read_file(write_xlsx(tmp_path / name, sheets))


def fine(n, seed):
    """n readings with six significant digits, between 200 and 700, as text."""
    return [f"{v * 100:.4f}" for v in wells(n, seed)]


# T2: nineteen rows of twenty are a run of eleven, not a copy

def test_a_pair_equal_in_all_rows_but_one_has_a_repeated_run(tmp_path):
    w3 = list(W1)
    w3[11] = 9.123456
    report = find_runs(read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": w3}))
    assert report.places == 60 * 59 // 2 and report.too_many is False
    r = only(report)
    assert (r.a.heading, r.b.heading) == ("Well 1", "Well 3")
    assert (r.start_a, r.start_b, r.length) == (0, 0, 11)
    assert (r.rows_a, r.rows_b) == ((1, 11), (1, 11))
    assert (r.pair_matching, r.pair_compared) == (19, 20)       # what a card must also say
    assert r.score == 11.06       # 11 x log10(20) - log10(1770) = 14.3113 - 3.2480
    assert (r.excused, r.flagged) == (None, True)


# T23: a block of one column repeated lower in another

def planted(n=60, at=39, source=9, length=20):
    a = wells(n, seed=7)
    c = wells(n, seed=11)
    c[at:at + length] = a[source:source + length]
    return a, c


def test_a_block_repeated_lower_in_another_column_is_a_run(tmp_path):
    a, c = planted()
    report = find_runs(read_columns(tmp_path, {"A": a, "B": wells(60, seed=5), "C": c}))
    r = only(report)
    assert (r.a.heading, r.b.heading) == ("A", "C")
    assert (r.rows_a, r.rows_b, r.length) == ((10, 29), (40, 59), 20)
    assert (r.pair_matching, r.pair_compared) == (None, None)   # the two places are not on the same rows
    assert report.places == 180 * 179 // 2
    assert r.score == 31.35       # 20 x log10(60) - log10(16110) = 35.5630 - 4.2071
    assert (r.excused, r.flagged) == (None, True)


def test_a_run_is_reported_once_at_its_full_length(tmp_path):
    a, c = planted(length=25)
    report = find_runs(read_columns(tmp_path, {"A": a, "C": c}))
    assert [(r.length, r.start_a, r.start_b) for r in report.runs] == [(25, 9, 39)]


def test_the_run_ends_where_the_values_stop_matching(tmp_path):
    a, c = planted(at=40)          # the block fills the last 20 rows of C: there is no room to grow
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c})))
    assert (r.length, r.rows_b) == (20, (41, 60))
    a2, c2 = planted(at=30)
    c2[50] = a2[29]
    r = only(find_runs(read_columns(tmp_path, {"A": a2, "C": c2}, name="grow.csv")))
    assert (r.length, r.rows_a, r.rows_b) == (21, (10, 30), (31, 51))


# T26 and the shortest run

def test_nine_repeated_values_are_no_run_and_ten_are(tmp_path):
    a, c = planted(length=9)
    assert find_runs(read_columns(tmp_path, {"A": a, "C": c})).runs == ()
    a, c = planted(length=10)
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c}, name="ten.csv")))
    assert r.length == 10
    assert r.score == 13.92       # 10 x log10(60) - log10(7140) = 17.7815 - 3.8537
    assert r.flagged is True


def test_the_shortest_run_can_be_set(tmp_path):
    a, c = planted(length=10)
    got = read_columns(tmp_path, {"A": a, "C": c})
    assert find_runs(got, Params(run_min=11)).runs == ()


# T27, and series that may not be compared

def test_a_column_of_one_value_has_no_run(tmp_path):
    same = ["4.168116"] * 30
    assert find_runs(read_columns(tmp_path, {"A": same + [None] * 5, "C": [None] * 5 + same})).runs == ()


def test_only_series_that_may_be_compared_are_searched(tmp_path):
    a, c = planted()
    years = list(range(1950, 2010))
    got = read_columns(tmp_path, {"A": a, "Year": years, "C": c, "Year again": years})
    r = only(find_runs(got))
    assert (r.a.heading, r.b.heading) == ("A", "C")
    assert find_runs(got).places == 120 * 119 // 2


# rule 4.4: a copy is reported as a copy only

def test_a_copy_is_not_also_a_run(tmp_path):
    assert find_runs(read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1})).runs == ()


def test_a_copy_with_blank_rows_in_both_is_not_also_a_run(tmp_path):
    gap = W1[:8] + [None, None] + W1[8:] + wells(10, seed=99)
    got = read_columns(tmp_path, {"label": ["r"] * 32, "Well 1": gap, "Well 3": gap})
    assert find_runs(got).runs == ()


def test_a_copy_in_another_sheet_is_not_also_a_run(tmp_path):
    one = [["Well 1"]] + [[v] for v in W1]
    two = [["Plate 9"]] + [[v] for v in W1]
    assert find_runs(book(tmp_path, [{"name": "A", "rows": one}, {"name": "B", "rows": two}])).runs == ()


def test_the_same_values_one_row_lower_in_one_sheet_are_a_lag(tmp_path):
    got = read_columns(tmp_path, {"Well 1": W1 + [None], "Well 3": ["plate 2"] + W1})
    r = only(find_runs(got))
    assert (r.rows_a, r.rows_b, r.length) == ((1, 20), (2, 21), 20)
    assert (r.excused, r.flagged) == ("lag", False)        # changed after the review: rule 19


# blanks

def test_a_blank_ends_a_run(tmp_path):
    a, c = planted(length=20)
    c[39 + 12] = None
    got = read_columns(tmp_path, {"label": ["r"] * 60, "A": a, "C": c})
    r = only(find_runs(got))
    assert (r.rows_a, r.length) == ((10, 21), 12)


# one series repeating itself

def test_a_block_repeated_in_its_own_column_is_a_run(tmp_path):
    a = wells(60)
    a[40:55] = a[5:20]
    r = only(find_runs(read_columns(tmp_path, {"A": a})))
    assert r.a is r.b
    assert (r.rows_a, r.rows_b, r.length) == ((6, 20), (41, 55), 15)
    assert r.flagged is True


def test_the_two_places_of_a_run_in_one_column_never_overlap(tmp_path):
    block = wells(5, seed=3)
    a = wells(20) + block * 3 + wells(20, seed=4)
    assert find_runs(read_columns(tmp_path, {"A": a})).runs == ()       # each place would overlap the next


def test_a_block_of_twelve_three_times_is_one_run_of_twelve(tmp_path):
    block = wells(12, seed=3)
    a = wells(10) + block * 3 + wells(10, seed=4)
    report = find_runs(read_columns(tmp_path, {"A": a}))
    assert [(r.rows_a, r.rows_b, r.length) for r in report.runs] == [((11, 22), (23, 34), 12)]   # rule 8, changed


# rule 4.1: the run itself must be one that may be compared

def stretch(tmp_path, inner, name):
    a = wells(60)
    c = wells(60, seed=11)
    a[20:20 + len(inner)] = inner
    c[40:40 + len(inner)] = inner
    return find_runs(read_columns(tmp_path, {"A": a, "C": c}, name=name))


@pytest.mark.parametrize("inner, reason", [
    (["0.12", "0.47", "0.33", "0.91", "0.58", "0.26", "0.74", "0.05", "0.69", "0.81", "0.44", "0.17"], "coarse"),
    (wells(8, seed=3) + ["3.141593"] * 4, "one_value_common"),
    ([f"{2 + k * 0.1234:.4f}" for k in range(12)], "axis"),
    (sorted(wells(12, seed=3)), "ordered"),
    ([str(v) for v in (1001, 2002, 3003)] + wells(9, seed=3)[:9], "whole_numbers"),
])
def test_a_run_that_is_coarse_or_plain_is_counted_and_not_flagged(tmp_path, inner, reason):
    r = only(stretch(tmp_path, inner, f"{reason}.csv"))
    assert r.length == 12
    assert (r.excused, r.flagged) == (reason, False)


def test_run_reasons_come_in_a_fixed_order():
    D = Decimal
    assert run_why_not([D("0.5")] * 12) == "coarse"
    assert run_why_not([D(str(v)) for v in wells(5, seed=3)] * 2) == "few_values"
    assert run_why_not([D(str(v)) for v in wells(12, seed=3)]) is None


# rule 4.3, T24: a stacked panel

def panel(with_id=True):
    people = 50
    ids = [1001 + i for i in range(people)]
    income = [float(f"{v * 10000:.2f}") for v in wells(people, seed=21)]
    head = (["id"] if with_id else []) + ["wave", "baseline income", "outcome"]
    rows = [head]
    outcome = wells(2 * people, seed=22)
    for wave in (1, 2):
        for i in range(people):
            rows.append(([ids[i]] if with_id else []) + [wave, income[i], outcome[(wave - 1) * people + i]])
    return rows


def test_the_same_people_listed_again_for_a_second_wave_are_not_flagged(tmp_path):
    report = find_runs(book(tmp_path, [{"name": "Panel", "rows": panel()}]))
    r = only(report)
    assert (r.a.heading, r.rows_a, r.rows_b, r.length) == ("baseline income", (1, 50), (51, 100), 50)
    assert (r.excused, r.flagged) == ("same_units", False)


def test_without_an_identifier_the_same_repeat_is_flagged(tmp_path):
    r = only(find_runs(book(tmp_path, [{"name": "Panel", "rows": panel(with_id=False)}])))
    assert (r.length, r.excused, r.flagged) == (50, None, True)


def test_an_identifier_that_differs_between_the_places_excuses_nothing(tmp_path):
    rows = panel()
    for row in rows[51:]:
        row[0] += 1000                                  # wave 2 lists other people
    r = only(find_runs(book(tmp_path, [{"name": "Panel", "rows": rows}])))
    assert (r.excused, r.flagged) == (None, True)


@pytest.mark.parametrize("label", ["names", "dates", "codes"])
def test_names_dates_and_codes_are_labels_too(tmp_path, label):
    people = 20
    names = {"names": [f"P{i:03d}" for i in range(people)],
             "dates": [("date", 43831 + i) for i in range(people)],                # stored as dates
             "codes": [f"{i}.{i % 7}" for i in range(people)]}[label]          # ordered numbers that are not whole
    income = [f"{v * 10000:.2f}" for v in wells(people, seed=21)]
    rows = [[label, "income"]] + [[names[i], float(income[i])] for i in range(people)] * 2
    if label == "codes":
        rows = [[label, "income"]] + [[float(names[i]), float(income[i])] for i in range(people)] * 2
    r = only(find_runs(book(tmp_path, [{"name": "S", "rows": rows}])))
    assert (r.length, r.excused) == (20, "same_units")


def test_a_label_column_must_vary(tmp_path):
    people = 20
    income = [float(f"{v * 10000:.2f}") for v in wells(people, seed=21)]
    rows = [["group", "income"]] + [["treated", income[i]] for i in range(people)] * 2
    r = only(find_runs(book(tmp_path, [{"name": "S", "rows": rows}])))
    assert (r.excused, r.flagged) == (None, True)


def test_a_measured_column_repeated_with_it_excuses_nothing(tmp_path):
    a = wells(60)
    b = wells(60, seed=12)
    a[40:55] = a[5:20]
    b[40:55] = b[5:20]                                 # the whole row block was repeated
    report = find_runs(read_columns(tmp_path, {"A": a, "B": b}))
    assert [(r.a.heading, r.excused, r.flagged) for r in report.runs] == [("A", None, True), ("B", None, True)]


def test_the_same_rows_of_two_columns_never_call_on_labels(tmp_path):
    ids = list(range(1001, 1021))
    w3 = list(W1)
    w3[11] = 9.123456
    rows = [["id", "Well 1", "Well 3"]] + [[i, a, b] for i, a, b in zip(ids, W1, w3)]
    r = only(find_runs(book(tmp_path, [{"name": "S", "rows": rows}])))
    assert (r.length, r.excused, r.flagged) == (11, None, True)


# T25: monthly factors under each year

def seasonal(with_month=True):
    factors = [f"{v / 4:.6f}" for v in wells(12, seed=31)]
    other = wells(36, seed=32)
    head = ["year"] + (["month"] if with_month else []) + ["factor", "reading"]
    rows = [head]
    for y in range(3):
        for m in range(12):
            rows.append([2001 + y] + ([m + 1] if with_month else []) + [float(factors[m]), other[12 * y + m]])
    return rows


def test_monthly_factors_repeated_under_each_year_are_not_flagged(tmp_path):
    report = find_runs(book(tmp_path, [{"name": "S", "rows": seasonal()}]))
    assert [(r.rows_a, r.rows_b, r.length, r.excused) for r in report.runs] == [
        ((1, 12), (13, 24), 12, "same_units")]                 # rule 8, changed: the third year repeats the second


def test_without_a_month_column_the_repeats_are_flagged(tmp_path):
    report = find_runs(book(tmp_path, [{"name": "S", "rows": seasonal(with_month=False)}]))
    assert [(r.length, r.flagged) for r in report.runs] == [(12, True)]
    assert report.places == 72 * 71 // 2
    assert {r.score for r in report.runs} == {9.54}      # 12 x log10(12) - log10(2556) = 12.9502 - 3.4076


# enough information

def test_a_short_run_in_a_very_large_file_is_not_flagged(tmp_path):
    a, c = planted(length=10)
    columns = {"A": a, "C": c}
    columns.update({f"w{i}": wells(60, seed=100 + i) for i in range(598)})
    got = read_columns(tmp_path, columns)
    r = only(find_runs(got))
    assert r.length == 10
    assert r.score == 8.96        # 10 x log10(60) - log10(36000 x 35999 / 2) = 17.7815 - 8.8116
    assert (r.excused, r.flagged) == (None, False)
    a, c = planted(length=11)
    columns.update({"A": a, "C": c})
    r = only(find_runs(read_columns(tmp_path, columns, name="eleven.csv")))
    assert (r.length, r.score, r.flagged) == (11, 10.74, True)     # 19.5596 - 8.8116


@pytest.mark.parametrize("times, score, flagged", [(5, 9.09, True), (6, 8.14, False)])
def test_the_larger_share_of_the_two_series_is_used(tmp_path, times, score, flagged):
    a, c = planted(length=12)
    a[50:50 + times - 1] = [a[0]] * (times - 1)       # one value of A five or six times in sixty
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c})))
    assert r.score == score       # 12 x log10(12 or 10) - log10(7140): 12.9502 or 12 - 3.8537
    assert r.flagged is flagged


# across sheets

def test_a_run_across_sheets_of_different_length_is_found(tmp_path):
    a = wells(40)
    b = wells(70, seed=11)
    b[30:45] = a[5:20]
    one = [["A"]] + [[v] for v in a]
    two = [["note"], ["B"]] + [[v] for v in b]
    r = only(find_runs(book(tmp_path, [{"name": "One", "rows": one}, {"name": "Two", "rows": two}])))
    assert (r.a.sheet, r.b.sheet, r.rows_a, r.rows_b, r.length) == ("One", "Two", (6, 20), (32, 46), 15)
    assert (r.pair_matching, r.pair_compared) == (None, None)
    assert r.flagged is True


def test_a_partial_match_on_the_same_cells_of_two_sheets_gives_the_pair_counts(tmp_path):
    w3 = list(W1)
    w3[11] = 9.123456
    one = [["A"]] + [[v] for v in W1]
    two = [["B"]] + [[v] for v in w3]
    r = only(find_runs(book(tmp_path, [{"name": "One", "rows": one}, {"name": "Two", "rows": two}])))
    assert (r.length, r.pair_matching, r.pair_compared) == (11, 19, 20)


# limits, order, files that were skipped

def shared_block(columns=6):
    block = wells(12, seed=3)
    return {f"c{k}": wells(5, seed=70 + k) + block + wells(5, seed=80 + k) for k in range(columns)}


def test_too_many_window_pairs_are_not_tried(tmp_path):
    got = read_columns(tmp_path, shared_block())
    report = find_runs(got, max_window_pairs=14)        # changed (rule 17): only pairs that can begin a run count,
    assert (report.too_many, report.runs) == (True, ())  # here one for each pair of the six columns
    assert find_runs(got, max_window_pairs=15).too_many is False
    copy = read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1}, name="copy.csv")
    assert find_runs(copy, max_window_pairs=0).too_many is True   # a copy shares eleven windows but one pair begins
    assert find_runs(copy, max_window_pairs=1).too_many is False


def test_runs_come_in_reading_order(tmp_path):
    a = wells(60)
    b = wells(60, seed=12)
    c = wells(60, seed=13)
    b[40:52] = a[0:12]
    c[20:32] = a[30:42]
    a[45:57] = a[5:17]
    report = find_runs(read_columns(tmp_path, {"A": a, "B": b, "C": c}))
    assert [(r.a.heading, r.rows_a, r.b.heading, r.rows_b) for r in report.runs] == [
        ("A", (1, 12), "B", (41, 52)), ("A", (6, 17), "A", (46, 57)), ("A", (31, 42), "C", (21, 32))]


def test_two_hundred_columns_of_five_hundred_rows_are_searched_in_seconds(tmp_path):
    import random
    rnd = random.Random(1000)
    columns = {f"c{i}": [f"{rnd.uniform(200, 700):.4f}" for _ in range(500)] for i in range(200)}
    columns["c150"][200:230] = columns["c3"][100:130]
    got = read_columns(tmp_path, columns)
    start = time.perf_counter()
    report = find_runs(got)
    assert time.perf_counter() - start < 10.0
    assert [(r.a.heading, r.b.heading, r.length, r.flagged) for r in report.runs] == [("c3", "c150", 30, True)]


def test_a_skipped_file_has_no_runs(tmp_path):
    path = tmp_path / "x.dta"
    path.write_bytes(b"stata")
    assert find_runs(read_file(path)) == find_runs(read_file(path)).__class__(0, False, ())


# the reader keeps every cell of a sheet, and dates as dates

def test_a_sheet_keeps_its_cells(tmp_path):
    rows = [["name", "x"], ["a", 1.5], ["b", None], [None, 2.25]]
    got = book(tmp_path, [{"name": "S", "rows": rows}])
    grid = got.sheets[0].grid
    assert [[(c.kind, c.text) for c in row] for row in grid] == [
        [("text", "name"), ("text", "x")], [("text", "a"), ("number", "1.5")], [("text", "b"), ("blank", "")],
        [("blank", ""), ("number", "2.25")]]
    csv = read_columns(tmp_path, {"x": ["1.5", "2"]})
    assert [[c.text for c in row] for row in csv.sheets[0].grid] == [["x"], ["1.5"], ["2"]]


def test_a_date_written_by_the_library_keeps_its_value(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["when"])
    ws.append([datetime.datetime(2020, 1, 3, 4, 5)])
    ws.append([datetime.date(2021, 2, 1)])
    path = tmp_path / "d.xlsx"
    wb.save(path)
    grid = read_file(path).sheets[0].grid
    assert [(c.kind, c.text) for c in (grid[1][0], grid[2][0])] == [("other", "2020-01-03T04:05:00"),
                                                                    ("other", "2021-02-01T00:00:00")]


# ---------------------------------------------------------------------------------------------------------------
# After the review: rules 6, 8, 12 and 17 changed; rules 19 and 20 new


# rule 6: a search begins only at ten values in a row that hold at least eight different values

def test_a_repeat_with_fewer_than_eight_values_in_every_ten_is_not_searched(tmp_path):
    assert stretch(tmp_path, wells(6, seed=3) * 2, "six.csv").runs == ()


def test_a_long_stretch_of_one_value_neither_stops_the_search_nor_fills_the_report(tmp_path):
    import random
    rnd = random.Random(5)
    columns = {k: [f"{rnd.uniform(200, 700):.4f}" for _ in range(3000)] for k in "ABC"}
    columns["B"][1000:1700] = ["123.4567"] * 700       # 700 of 3,000: B may still be compared
    columns["C"][2000:2030] = columns["A"][500:530]
    report = find_runs(read_columns(tmp_path, columns), max_window_pairs=50_000)
    assert report.too_many is False                   # before the review: 238,395 window pairs in B alone
    assert [(r.a.heading, r.b.heading, r.length, r.flagged) for r in report.runs] == [("A", "C", 30, True)]


def test_a_run_that_begins_with_one_value_five_times_is_reported_from_its_first_value(tmp_path):
    a, c = wells(60, seed=7), wells(60, seed=11)
    block = ["3.333333"] * 5 + [str(v) for v in wells(15, seed=3)]
    a[20:40] = block
    c[30:50] = block
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c})))
    assert (r.rows_a, r.rows_b, r.length) == ((21, 40), (31, 50), 20)
    assert r.score == 17.72       # 20 x log10(12) - log10(7140) = 21.5836 - 3.8537 = 17.7299
    assert (r.excused, r.flagged) == (None, True)


def test_a_run_with_a_stretch_of_one_value_inside_is_reported_once(tmp_path):
    a, c = wells(60, seed=7), wells(60, seed=11)
    block = [str(v) for v in wells(12, seed=3)] + ["3.333333"] * 8 + [str(v) for v in wells(12, seed=4)]
    a[10:42] = block
    c[25:57] = block
    report = find_runs(read_columns(tmp_path, {"A": a, "C": c}))
    assert [(r.rows_a, r.rows_b, r.length) for r in report.runs] == [((11, 42), (26, 57), 32)]


def test_a_run_at_the_top_of_the_later_column_is_found(tmp_path):
    a = wells(60, seed=7)
    c = a[20:35] + wells(45, seed=11)
    c[-1] = a[19]                                      # the cell before the run in A is the last cell of C
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c})))
    assert (r.rows_a, r.rows_b, r.length) == ((21, 35), (1, 15), 15)


# rule 8: one series repeating itself is reported at its shortest distance

def test_a_block_in_three_separate_places_of_one_column_is_three_runs(tmp_path):
    block = wells(12, seed=3)
    a = wells(10) + block + wells(8, seed=4) + block + wells(8, seed=5) + block + wells(10, seed=6)
    report = find_runs(read_columns(tmp_path, {"A": a}))
    assert [(r.rows_a, r.rows_b) for r in report.runs] == [((11, 22), (31, 42)), ((11, 22), (51, 62)),
                                                           ((31, 42), (51, 62))]


def test_a_repeat_at_a_distance_that_is_no_whole_number_of_periods_is_reported(tmp_path):
    x = wells(12, seed=3)
    a = wells(10) + x + x + x[:6] + x + wells(10, seed=4)
    report = find_runs(read_columns(tmp_path, {"A": a}))
    assert [(r.rows_a, r.rows_b, r.length) for r in report.runs] == [
        ((11, 22), (23, 34), 12), ((11, 22), (41, 52), 12), ((23, 34), (41, 52), 12)]


def test_a_state_value_repeated_for_each_county_is_one_run_per_state(tmp_path):
    rows = [["county", "year", "state rate"]]
    for state in range(3):
        rate = wells(12, seed=60 + state)
        for county in range(4):
            rows.extend([100 * (state + 1) + county, 2001 + y, rate[y]] for y in range(12))
    report = find_runs(book(tmp_path, [{"name": "S", "rows": rows}]))
    assert [(r.rows_a, r.rows_b, r.length, r.excused) for r in report.runs] == [
        ((1, 12), (13, 24), 12, "same_units"), ((49, 60), (61, 72), 12, "same_units"),
        ((97, 108), (109, 120), 12, "same_units")]


# rule 19: a lagged or led column of one sheet

def lag_panel(fill, lead):
    rows = [["fips", "year", "rate", "rate next year" if lead else "rate last year"]]
    for unit in range(12):
        x = wells(15, seed=40 + unit)
        for t in range(15):
            if lead:
                other = x[t + 1] if t + 1 < 15 else fill
            else:
                other = x[t - 1] if t > 0 else fill
            rows.append([1001 + unit, 2000 + t, x[t], other])
    return rows


@pytest.mark.parametrize("fill, lead", [("NA", False), ("NA", True), (2.123456, False)])
def test_a_lagged_or_led_column_in_a_panel_is_not_flagged(tmp_path, fill, lead):
    report = find_runs(book(tmp_path, [{"name": "Panel", "rows": lag_panel(fill, lead)}]))
    assert len(report.runs) == 12
    assert {(r.length, abs(r.rows_b[0] - r.rows_a[0]), r.excused, r.flagged) for r in report.runs} == {
        (14, 1, "lag", False)}


@pytest.mark.parametrize("length, excused", [(15, None), (30, "lag")])
def test_a_block_one_row_lower_is_a_lag_only_when_it_is_half_the_column(tmp_path, length, excused):
    a, c = wells(60, seed=7), wells(60, seed=11)
    c[11:11 + length] = a[10:10 + length]
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c})))
    assert (r.rows_a, r.rows_b, r.length) == ((11, 10 + length), (12, 11 + length), length)
    assert (r.excused, r.flagged) == (excused, excused is None)


@pytest.mark.parametrize("shift, excused", [(12, "lag"), (13, None)])
def test_only_a_shift_of_up_to_twelve_rows_is_a_lag(tmp_path, shift, excused):
    a = wells(60, seed=7)
    c = wells(shift, seed=11) + a[:60 - shift]
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c})))
    assert (r.length, r.rows_b[0] - r.rows_a[0], r.excused, r.flagged) == (60 - shift, shift, excused,
                                                                            excused is None)


def test_a_shift_between_two_sheets_is_not_a_lag(tmp_path):
    a = wells(40)
    b = wells(1, seed=11) + a + wells(4, seed=12)
    one = [["A"]] + [[v] for v in a]
    two = [["B"]] + [[v] for v in b]
    r = only(find_runs(book(tmp_path, [{"name": "One", "rows": one}, {"name": "Two", "rows": two}])))
    assert (r.rows_a, r.rows_b, r.length, r.excused, r.flagged) == ((1, 40), (2, 41), 40, None, True)


# rule 12: identifiers written in another way

INCOME = [float(f"{v * 10000:.2f}") for v in wells(20, seed=21)]


def two_lists(ids_one, ids_two):
    """The same twenty incomes in two sheets; the second sheet has one more row, so the two are not a copy."""
    one = [["id", "income"]] + [[ids_one[i], INCOME[i]] for i in range(20)]
    two = [["id", "income"]] + [[ids_two[i], INCOME[i]] for i in range(20)] + [[9999, 5555.55]]
    return [{"name": "One", "rows": one}, {"name": "Two", "rows": two}]


NUMBERS = [1001 + i for i in range(20)]
CODES = [f"A{i:02d}" for i in range(20)]


def changed(ids, at, value):
    ids = list(ids)
    ids[at] = value
    return ids


@pytest.mark.parametrize("ids_one, ids_two, excused", [
    (NUMBERS, NUMBERS, "same_units"),
    (NUMBERS, [f"0{i}" for i in NUMBERS], "same_units"),          # text with a leading zero
    (CODES, [c + " " for c in CODES], "same_units"),              # a space after the code
    (NUMBERS, changed(NUMBERS, 5, None), "same_units"),           # one identifier left blank
    (NUMBERS, changed(NUMBERS, 5, ("f", "=A6", 1006.0)), "same_units"),   # one written as a formula
    (NUMBERS, changed(NUMBERS, 19, 2000), None),                  # the last unit differs
    (NUMBERS[:10] + [None] * 10, [None] * 5 + NUMBERS[5:], None),   # they agree in five units only
    (NUMBERS, [i + 1000 for i in NUMBERS], None),                 # other units
])
def test_identifiers_written_in_another_way_are_the_same_units(tmp_path, ids_one, ids_two, excused):
    r = only(find_runs(book(tmp_path, two_lists(ids_one, ids_two))))
    assert (r.length, r.excused, r.flagged) == (20, excused, excused is None)


def test_shuffled_whole_identifiers_are_labels(tmp_path):
    import random
    ids = list(NUMBERS)
    random.Random(3).shuffle(ids)
    r = only(find_runs(book(tmp_path, two_lists(ids, ids))))
    assert r.excused == "same_units"


def test_the_label_may_sit_in_another_column_in_each_sheet(tmp_path):
    one = [["income", "id"]] + [[INCOME[i], NUMBERS[i]] for i in range(20)]
    two = [["id", "note", "income"]] + [[NUMBERS[i], "x", INCOME[i]] for i in range(20)] + [[9999, "x", 5555.55]]
    r = only(find_runs(book(tmp_path, [{"name": "One", "rows": one}, {"name": "Two", "rows": two}])))
    assert r.excused == "same_units"


def test_same_units_never_uses_the_run_s_own_column_or_the_same_rows(tmp_path):
    rows = [["id", "income"]] + [[NUMBERS[i], INCOME[i]] for i in range(20)] * 2
    sheet = book(tmp_path, [{"name": "S", "rows": rows}]).sheets[0]
    assert same_units(sheet, 1, 1, sheet, 1, 21, 20) is True
    assert same_units(sheet, 0, 1, sheet, 0, 21, 20) is False     # the identifiers are the run's own column here
    assert same_units(sheet, 0, 1, sheet, 1, 21, 20) is False     # ... at the first place
    assert same_units(sheet, 1, 1, sheet, 0, 21, 20) is False     # ... at the second place
    assert same_units(sheet, 1, 1, sheet, 1, 1, 20) is False


@pytest.mark.parametrize("known, same", [(8, True), (7, False)])
def test_same_units_needs_eight_different_identifiers_that_can_be_read(tmp_path, known, same):
    rows = [["id", "income"]] + [[NUMBERS[i] if i < known else None, INCOME[i]] for i in range(20)] * 2
    sheet = book(tmp_path, [{"name": "S", "rows": rows}]).sheets[0]
    assert same_units(sheet, 1, 1, sheet, 1, 21, 20) is same


# the natural alignment across sheets, and the larger share

def test_across_sheets_only_the_same_position_in_series_of_one_length_is_natural(tmp_path):
    a = wells(40)
    b = wells(40, seed=11)
    b[20:35] = a[5:20]                                  # one length, other positions
    c = wells(50, seed=12)
    c[0:15] = a[0:15]                                   # one position, other lengths
    sheets = [{"name": "One", "rows": [["A"]] + [[v] for v in a]},
              {"name": "Two", "rows": [["B"]] + [[v] for v in b]},
              {"name": "Three", "rows": [["C"]] + [[v] for v in c]}]
    report = find_runs(book(tmp_path, sheets))
    assert [(r.b.sheet, r.rows_a, r.rows_b, r.pair_matching, r.pair_compared) for r in report.runs] == [
        ("Three", (1, 15), (1, 15), None, None), ("Two", (6, 20), (21, 35), None, None),
        ("Three", (21, 30), (6, 15), None, None)]            # B and C share ten values of A as well


@pytest.mark.parametrize("times, score, flagged", [(5, 9.09, True), (6, 8.14, False)])
def test_the_larger_share_may_be_the_second_series(tmp_path, times, score, flagged):
    a, c = planted(length=12)
    c[0:times - 1] = [c[55]] * (times - 1)            # one value of C five or six times in sixty
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c})))
    assert (r.score, r.flagged) == (score, flagged)


def test_run_reasons_take_their_limits_exactly():
    D = Decimal
    base = [D(str(v)) for v in wells(12, seed=3)]
    assert run_why_not(base[:10] + [base[0]] * 2) is None                 # one value 3 times in 12: a quarter
    assert run_why_not(base[:9] + [base[0]] * 3) == "one_value_common"    # 4 times in 12
    w = base[:8]
    assert run_why_not(w[:2] + [D(1001)] + w[2:5] + [D(2002)] + w[5:8]) is None              # 2 whole in 10
    assert run_why_not(w[:2] + [D(1001)] + w[2:4] + [D(2002)] + w[4:7] + [D(3003)]) == "whole_numbers"


# rule 20: the number of runs

def test_more_runs_than_the_limits_are_not_listed(tmp_path):
    got = read_columns(tmp_path, shared_block())
    report = find_runs(got)
    assert len(report.runs) == 15                     # the block of twelve in six columns: every pair of columns
    assert {(r.pair_matching, r.pair_compared, r.flagged) for r in report.runs} == {(12, 22, True)}
    none = report.__class__(report.places, True, ())
    assert find_runs(got, Params(max_runs=15)) == report
    assert find_runs(got, Params(max_runs=14)) == none          # more flagged runs than the limit, as for copies
    assert find_runs(got, max_found=15) == report
    assert find_runs(got, max_found=14) == none                 # more runs found than the limit of work


def test_runs_that_are_not_flagged_do_not_count_against_the_limit(tmp_path):
    report = find_runs(book(tmp_path, [{"name": "Panel", "rows": panel()}]), Params(max_runs=0))
    assert (report.too_many, [r.excused for r in report.runs]) == (False, ["same_units"])


def test_windows_that_share_a_hash_are_still_told_apart(tmp_path, monkeypatch):
    import data_check.runs as runs_module
    a, c = planted()
    got = read_columns(tmp_path, {"A": a, "B": wells(60, seed=5), "C": c})
    expected = find_runs(got)
    monkeypatch.setattr(runs_module, "hash", lambda values: 0, raising=False)
    assert find_runs(got) == expected


# after the second review

def test_a_column_that_repeats_every_nine_values_has_no_run(tmp_path):
    a = wells(10) + wells(9, seed=3) * 4 + wells(10, seed=4)
    assert find_runs(read_columns(tmp_path, {"A": a})).runs == ()       # rule 8: nothing at a distance under ten


def test_ten_values_with_exactly_eight_different_ones_are_searched(tmp_path):
    a, c = wells(60, seed=7), wells(60, seed=11)
    block = [str(v) for v in wells(8, seed=3)]
    block = block + block[:2]                          # ten values, eight different
    a[20:30] = block
    c[40:50] = block
    r = only(find_runs(read_columns(tmp_path, {"A": a, "C": c})))
    assert (r.rows_a, r.rows_b, r.length) == ((21, 30), (41, 50), 10)


def test_a_lag_is_decided_for_each_shift(tmp_path):
    a = wells(80, seed=7)
    c = wells(80, seed=11)
    c[2:62] = a[0:60]                                  # last year's values two rows lower: a lag
    c[65:80] = a[62:77]                                # and a block three rows lower
    report = find_runs(read_columns(tmp_path, {"A": a, "C": c}))
    assert [(r.length, r.rows_b[0] - r.rows_a[0], r.excused, r.flagged) for r in report.runs] == [
        (60, 2, "lag", False), (15, 3, None, True)]


def test_a_measured_column_with_one_whole_value_is_no_label(tmp_path):
    a = wells(60)
    b = wells(60, seed=12)
    b[8] = 300.0                                       # one whole value inside the repeated rows
    a[40:55] = a[5:20]
    b[40:55] = b[5:20]
    report = find_runs(read_columns(tmp_path, {"A": a, "B": b}))
    assert [(r.a.heading, r.excused, r.flagged) for r in report.runs] == [("A", None, True), ("B", None, True)]


@pytest.mark.parametrize("unreadable", [None, ("e", "#N/A"), ("b", 1)])
def test_cells_that_cannot_be_read_do_not_count_as_identifiers(tmp_path, unreadable):
    income = [float(f"{v * 10000:.2f}") for v in wells(12, seed=21)]
    ids = [1001 + i for i in range(7)] + [unreadable] * 5        # seven readable identifiers
    rows = [["id", "income"]] + [[ids[i], income[i]] for i in range(12)] * 2
    r = only(find_runs(book(tmp_path, [{"name": "S", "rows": rows}])))
    assert (r.length, r.excused, r.flagged) == (12, None, True)


def test_names_are_compared_without_regard_to_capitals_or_spaces(tmp_path):
    names = [f"Police Dept {chr(65 + i)}" for i in range(20)]
    shouted = [n.upper().replace(" ", "  ") for n in names]
    r = only(find_runs(book(tmp_path, two_lists(names, shouted))))
    assert r.excused == "same_units"
    renamed = changed(names, 7, "Sheriff Office H")
    r = only(find_runs(book(tmp_path, two_lists(names, renamed), )))
    assert (r.excused, r.flagged) == (None, True)        # a unit named otherwise in one row is not the same units


def test_too_much_walking_is_not_done(tmp_path):
    got = read_columns(tmp_path, shared_block())
    report = find_runs(got)
    assert find_runs(got, max_work=1_000_000) == report
    assert find_runs(got, max_work=100) == report.__class__(report.places, True, ())


def test_a_long_column_that_repeats_every_twelve_values_is_searched_in_seconds(tmp_path):
    block = [f"{v:.6f}" for v in wells(12, seed=3)]
    a = [f"{v:.6f}" for v in wells(10)] + block * 4000
    got = read_columns(tmp_path, {"A": a})
    start = time.perf_counter()
    report = find_runs(got)
    assert time.perf_counter() - start < 5.0           # before the second review: about a minute
    assert [(r.rows_a, r.rows_b, r.length) for r in report.runs] == [((11, 22), (23, 34), 12)]


def test_a_repeat_is_reported_when_a_shorter_distance_leaves_one_value_unexplained(tmp_path):
    v = wells(8, seed=3)
    x = v + v + v[:1] + wells(7, seed=4)              # 17 values that repeat every 8, then 7 others
    x = x + x[:17] + [v[1]]                            # the first 17 again, 24 on; then the value of position 9
    a = wells(10) + x + wells(10, seed=5)
    report = find_runs(read_columns(tmp_path, {"A": a}))
    assert [(r.rows_a, r.rows_b, r.length) for r in report.runs] == [((11, 27), (35, 51), 17),
                                                                     ((11, 20), (43, 52), 10)]
    # positions 32 to 41 repeat 0 to 9; the repeat at distance 24 explains all of it but the last value


def test_a_run_longer_than_sixty_four_values_ends_where_they_differ(tmp_path):
    a = wells(150, seed=7)
    c = wells(150, seed=11)
    c[40:103] = a[10:73]                               # 63 values
    c[104:124] = a[74:94]                              # one value different, then 20 more
    report = find_runs(read_columns(tmp_path, {"A": a, "C": c}))
    assert [(r.rows_a, r.length) for r in report.runs] == [((11, 73), 63), ((75, 94), 20)]


def test_blanks_in_both_places_end_the_run(tmp_path):
    a, c = wells(60, seed=7), wells(60, seed=11)
    block = wells(25, seed=3)
    block[12] = None
    a[5:30] = block
    c[30:55] = block
    got = read_columns(tmp_path, {"label": ["r"] * 60, "A": a, "C": c})
    report = find_runs(got)
    assert [(r.rows_a, r.rows_b, r.length) for r in report.runs] == [((6, 17), (31, 42), 12),
                                                                     ((19, 30), (44, 55), 12)]


def test_labels_are_read_over_the_length_of_each_run(tmp_path):
    ids = list(range(1, 41)) + list(range(1, 21)) + list(range(41, 53))
    a = wells(72, seed=7)
    b = wells(72, seed=11)
    c = wells(72, seed=13)
    a[40:60] = a[0:20]                                 # rows 1-20 again at 41-60: the same twenty units
    b[40:52] = b[0:12]                                 # rows 1-12 again at 41-52: the same twelve units
    c[60:72] = c[0:12]                                 # rows 1-12 again at 61-72: other units
    rows = [["id", "A", "B", "C"]] + [[ids[r], a[r], b[r], c[r]] for r in range(72)]
    report = find_runs(book(tmp_path, [{"name": "S", "rows": rows}]))
    assert [(r.a.heading, r.rows_a, r.length, r.excused) for r in report.runs] == [
        ("A", (1, 20), 20, "same_units"), ("B", (1, 12), 12, "same_units"), ("C", (1, 12), 12, None)]


def test_the_pair_counts_of_a_run_are_those_of_a_copy(tmp_path):
    # Second review: the pair counts are now counted from the codes of the values; they must still be the counts
    # that `copies.compare` gives, with blanks, text, and series of different lengths and first rows.
    import random

    from data_check import copies

    seen = set()
    for seed in range(30):
        rng = random.Random(seed)
        a = wells(40, seed=seed)
        b = [rng.choice([None, "n/a", v + 0.5]) if rng.random() < 0.3 else v + 0.25 for v in wells(40, seed=seed + 50)]
        lo = rng.randrange(0, 15)
        b[lo:lo + 15] = a[lo:lo + 15]                               # the same rows: a run with its pair counts
        for k in rng.sample(range(40), 4):
            a[k] = rng.choice([None, "n/a"])
        top = rng.randrange(0, 4)
        b = ["note"] * top + b[top:] + wells(rng.randrange(0, 6), seed=seed + 90)
        one = {"name": "One", "rows": [["A", "B"]] + [[x, y] for x, y in zip(a + [None] * 10, b)]}
        two = {"name": "Two", "rows": [["C"]] + [[x] for x in a[:lo] + [1.5] + a[lo + 1:]]}
        got = book(tmp_path, [one, two], name=f"p{seed}.xlsx")
        for r in find_runs(got, Params(surprise_min=0)).runs:
            if r.pair_compared is not None:
                same_sheet = r.a.sheet == r.b.sheet
                seen.add((seed, same_sheet))
                assert (r.pair_matching, r.pair_compared) == copies.compare(r.a, r.b, same_sheet)
    assert len(seen) >= 25 and {s for _, s in seen} == {True, False}   # 11 in one sheet (rows apart), 16 across


def test_reading_label_columns_counts_toward_the_limit(tmp_path):
    # Second review: the limit on work must also cover the label columns read to excuse a run (rule 12).
    sheets = two_lists(NUMBERS, NUMBERS)
    for sheet in sheets:
        sheet["rows"] = [row + [f"note {k}" if r == 0 else f"n{k}-{r}" for k in range(200)]
                         for r, row in enumerate(sheet["rows"])]
    got = book(tmp_path, sheets)
    report = find_runs(got)
    assert only(report).excused == "same_units"
    assert find_runs(got, max_work=1_000_000) == report
    assert find_runs(got, max_work=1_000) == report.__class__(report.places, True, ())  # the run itself is about 40


def test_label_columns_are_compared_over_the_length_of_each_run(tmp_path):
    # Second review: two runs that begin on the same rows of the same two sheets, one of twelve rows and one of
    # twenty. The identifiers agree on the first twelve rows only.
    a, b = wells(20, seed=7), wells(20, seed=11)
    c, d = wells(21, seed=13), wells(21, seed=17)
    c[:12], d[:20] = a[:12], b
    ids_two = NUMBERS[:12] + [i + 1000 for i in NUMBERS[12:]] + [9999]
    one = [["id", "A", "B"]] + [[NUMBERS[r], a[r], b[r]] for r in range(20)]
    two = [["id", "C", "D"]] + [[ids_two[r], c[r], d[r]] for r in range(21)]
    report = find_runs(book(tmp_path, [{"name": "One", "rows": one}, {"name": "Two", "rows": two}]))
    assert [(r.a.heading, r.b.heading, r.length, r.excused) for r in report.runs] == [
        ("A", "C", 12, "same_units"), ("B", "D", 20, None)]


def test_the_values_of_each_run_are_tested_over_its_whole_length(tmp_path):
    # Second review: the test of a run's values is kept for runs of the same values; a run that begins with the
    # values of a shorter one is tested again.
    x = wells(10, seed=3) + [float(v) for v in (4821, 1937, 6154, 2708, 9362, 3549, 7015, 5893, 8276, 1468)]
    a = wells(5, seed=21) + x + wells(25, seed=22)
    b = wells(12, seed=23) + x[:10] + wells(28, seed=24)
    c = wells(30, seed=25) + x + wells(0, seed=26)
    report = find_runs(read_columns(tmp_path, {"A": a, "B": b, "C": c}))
    assert [(r.a.heading, r.b.heading, r.length, r.excused) for r in report.runs] == [
        ("A", "B", 10, None), ("A", "C", 20, "whole_numbers"), ("B", "C", 10, None)]

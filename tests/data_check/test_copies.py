import time
from fractions import Fraction

import pytest

pytest.importorskip("openpyxl")

from data_check import reader  # noqa: E402
from data_check.copies import compare, enough, find_copies  # noqa: E402
from data_check.eligible import Params  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from tests.data_check.builders import wells, write_xlsx  # noqa: E402
from tests.data_check.tables import csv_file, read_columns  # noqa: E402

W1, W2 = wells(20), wells(20, seed=11)


def headings(report):
    return [(c.a.heading, c.b.heading) for c in report.copies]


# T1

def test_a_column_equal_to_another_in_every_row_is_a_copy(tmp_path):
    report = find_copies(read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1}))
    assert [s.heading for s in report.eligible] == ["Well 1", "Well 2", "Well 3"]
    assert report.not_eligible == ()
    assert report.pairs == 3
    (copy,) = report.copies
    assert (copy.a.heading, copy.b.heading) == ("Well 1", "Well 3")
    assert (copy.rows_matching, copy.rows_compared) == (20, 20)
    assert copy.pairs == 3
    assert copy.score == 25.54        # 20 x log10(20) - log10(3) = 25.5435, cut to two decimals
    assert copy.flagged is True


# T2, rule M

def test_nineteen_rows_of_twenty_are_not_a_copy(tmp_path):
    w3 = list(W1)
    w3[11] = 9.123456
    got = read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": w3})
    report = find_copies(got)
    assert report.copies == ()
    assert report.pairs == 3
    a, _, c = got.sheets[0].series
    assert compare(a, c, same_sheet=True) == (19, 20)


def test_a_value_beside_a_blank_is_a_row_that_does_not_match(tmp_path):
    w3 = list(W1)
    w3[11] = None
    got = read_columns(tmp_path, {"label": ["r"] * 20, "Well 1": W1, "Well 3": w3})
    assert find_copies(got).copies == ()
    a, c = got.sheets[0].series
    assert compare(a, c, same_sheet=True) == (19, 20)
    assert compare(c, a, same_sheet=True) == (19, 20)


def test_rows_blank_in_both_are_not_compared(tmp_path):
    gap = W1[:8] + [None, None] + W1[8:]
    got = read_columns(tmp_path, {"label": ["r"] * 22, "Well 1": gap, "Well 3": gap})
    (copy,) = find_copies(got).copies
    assert (copy.rows_matching, copy.rows_compared) == (20, 20)
    assert copy.flagged is True


def test_the_same_values_one_row_lower_in_the_same_sheet_are_not_a_copy(tmp_path):
    got = read_columns(tmp_path, {"label": ["r"] * 21, "Well 1": W1 + [None], "Well 3": [None] + W1})
    a, c = got.sheets[0].series
    assert (a.first_row, c.first_row) == (1, 2)
    assert find_copies(got).copies == ()
    assert compare(a, c, same_sheet=True) == (0, 21)


def test_equal_numbers_written_differently_match(tmp_path):
    other = [f"{v:.6f}0" for v in W1]
    other[0] = f"{W1[0]:.6f}e0"
    (copy,) = find_copies(read_columns(tmp_path, {"Well 1": W1, "Well 3": other})).copies
    assert (copy.rows_matching, copy.rows_compared) == (20, 20)


# T3, T7, T8, T5: nothing that is not eligible is ever compared

def test_identical_coarse_columns_are_not_compared(tmp_path):
    answers = [1 + (i * 7) % 5 for i in range(200)]
    report = find_copies(read_columns(tmp_path, {"q1": answers, "q2": answers}))
    assert report.copies == () and report.pairs == 0 and report.eligible == ()
    assert [(s.heading, why) for s, why in report.not_eligible] == [("q1", "coarse"), ("q2", "coarse")]


def test_nine_identical_rows_are_not_compared(tmp_path):
    report = find_copies(read_columns(tmp_path, {"a": W1[:9], "b": W1[:9]}))
    assert report.copies == () and report.pairs == 0
    assert [why for _, why in report.not_eligible] == ["too_short", "too_short"]


def test_identical_axes_are_not_compared(tmp_path):
    years = list(range(2001, 2021))
    report = find_copies(read_columns(tmp_path, {"Year": years, "Period": years}))
    assert report.copies == () and report.pairs == 0
    assert [why for _, why in report.not_eligible] == ["axis", "axis"]


# T6, T29, T30

def test_a_column_of_formulas_is_not_compared(tmp_path):
    rows = [["A", "B", "C"]] + [[v, u, ("f", f"A{i + 2}", v)] for i, (v, u) in enumerate(zip(W1, W2))]
    report = find_copies(read_file(write_xlsx(tmp_path / "f.xlsx", [{"name": "S", "rows": rows}])))
    assert report.copies == () and report.pairs == 1
    assert [(s.heading, why) for s, why in report.not_eligible] == [("C", "formula")]


def test_a_column_the_two_readers_disagree_on_is_not_compared(tmp_path, monkeypatch):
    path = csv_file(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1})
    split = reader._csv_split

    def one_cell_off(p, delimiter):
        sheets = split(p, delimiter)
        sheets[0].rows[5][2] = sheets[0].rows[6][2]
        return sheets

    monkeypatch.setattr(reader, "_csv_split", one_cell_off)
    report = find_copies(read_file(path))
    assert report.copies == () and report.pairs == 1
    assert [(s.heading, why) for s, why in report.not_eligible] == [("Well 3", "readers_disagree")]


def test_a_column_with_no_heading_is_not_compared(tmp_path):
    report = find_copies(read_columns(tmp_path, {"Well 1": W1, "": W1}))
    assert report.copies == () and report.pairs == 0
    assert [why for _, why in report.not_eligible] == ["no_heading"]


# rule 1.2: enough information (T9, T10)

FOUR_DIGITS = ["0.1234", "0.5678", "0.9012", "0.3456", "0.7891", "0.2345", "0.6789", "0.4321", "0.8765",
               "0.1357", "0.2468", "0.9753", "0.8642"]


def test_ten_matching_rows_with_one_value_twice_are_too_little(tmp_path):
    values = FOUR_DIGITS[:9] + [FOUR_DIGITS[0]]
    (copy,) = find_copies(read_columns(tmp_path, {"a": values, "b": values})).copies
    assert (copy.rows_matching, copy.rows_compared, copy.pairs) == (10, 10, 1)
    assert copy.score == 6.98         # 10 x log10(5) = 6.9897
    assert copy.flagged is False


def test_fourteen_matching_rows_with_one_value_twice_are_enough(tmp_path):
    values = FOUR_DIGITS + [FOUR_DIGITS[0]]
    (copy,) = find_copies(read_columns(tmp_path, {"a": values, "b": values})).copies
    assert (copy.rows_matching, copy.rows_compared, copy.pairs) == (14, 14, 1)
    assert copy.score == 11.83        # 14 x log10(7) = 11.8313
    assert copy.flagged is True


def test_the_bar_can_be_set(tmp_path):
    values = FOUR_DIGITS[:9] + [FOUR_DIGITS[0]]
    (copy,) = find_copies(read_columns(tmp_path, {"a": values, "b": values}), Params(surprise_min=6)).copies
    assert copy.flagged is True


@pytest.mark.parametrize("n, q, pairs, expected", [
    (9, Fraction(1, 10), 1, True),            # 10^9 against 10^9: the bar is met when equal
    (9, Fraction(1, 10), 2, False),
    (3, Fraction(1, 1000), 1, True),          # equal again, where floating point is not to be trusted
    (3, Fraction(1, 1000), 2, False),
    (10, Fraction(1, 5), 1, False),           # 9,765,625
    (14, Fraction(1, 7), 1, True),
    (13, Fraction(1, 5), 1, True),            # 1,220,703,125
    (13, Fraction(1, 5), 2, False),
    (20, Fraction(1, 20), 3, True),
    (30, Fraction(1, 2), 1, True),            # 1,073,741,824
    (29, Fraction(1, 2), 1, False),
    (30, Fraction(1, 2), 2, False),
    (1000, Fraction(1, 1), 1, False),         # one value only: no information however long
    (100000, Fraction(1, 50000), 10 ** 6, True),
    (18, Fraction(3, 10), 1, True),           # (10/3)^18 = 2.58e9
    (17, Fraction(3, 10), 1, False),          # (10/3)^17 = 7.7e8
    (11, Fraction(1, 30), 17714700, True),    # 30^11 = 10^9 x 17,714,700 exactly; floating point says 8.999999999999998
    (11, Fraction(1, 30), 17714701, False),
    (0, Fraction(1, 2), 1, False),
])
def test_enough_information_is_decided_exactly(n, q, pairs, expected):
    assert enough(n, q, pairs, 9) is expected


def test_enough_is_quick_for_long_columns():
    start = time.perf_counter()
    assert enough(1_000_000, Fraction(1, 999_983), 10 ** 9, 9) is True
    assert enough(1_000_000, Fraction(999_999, 1_000_000), 1, 9) is False
    assert time.perf_counter() - start < 2.0


def test_more_pairs_in_the_file_ask_for_more_information(tmp_path):
    values = FOUR_DIGITS[:10] + [FOUR_DIGITS[0]] * 2          # 12 rows, one value three times: q = 1/4
    alone = find_copies(read_columns(tmp_path, {"a": values, "b": values}, name="one.csv"))
    assert alone.copies[0].flagged is False                    # 4^12 = 16,777,216
    longer = FOUR_DIGITS + FOUR_DIGITS[:2]                     # 15 rows, two values twice: q = 2/15
    two = find_copies(read_columns(tmp_path, {"a": longer, "b": longer}, name="two.csv"))
    assert two.copies[0].flagged is True                       # 7.5^15 = 1.3e13 against 1e9
    extra = {f"w{i}": wells(15, seed=20 + i) for i in range(200)}
    many = find_copies(read_columns(tmp_path, dict({"a": longer, "b": longer}, **extra), name="many.csv"))
    assert many.pairs == 202 * 201 // 2                        # 20,301
    (copy,) = many.copies
    assert copy.flagged is False                               # 1.3e13 against 2.03e13
    assert copy.score == 8.81                                  # 13.1256 - 4.3075 = 8.8181


def test_a_third_column_raises_the_pair_count_and_lowers_the_score(tmp_path):
    values = FOUR_DIGITS + [FOUR_DIGITS[0]]
    report = find_copies(read_columns(tmp_path, {"a": values, "b": values, "c": wells(14)}))
    (copy,) = report.copies
    assert copy.pairs == 3
    assert copy.score == 11.35        # 11.8313 - log10(3) = 11.3542


# pairs across sheets, hidden sheets (T32)

def book(tmp_path, sheets, name="b.xlsx"):
    return read_file(write_xlsx(tmp_path / name, sheets))


def test_a_copy_in_another_sheet_is_found_when_the_lengths_agree(tmp_path):
    one = [["Well 1", "Well 2"]] + [[a, b] for a, b in zip(W1, W2)]
    two = [["notes"], ["more"], ["Plate 9"]] + [[a] for a in W1]
    report = find_copies(book(tmp_path, [{"name": "First", "rows": one}, {"name": "Second", "rows": two}]))
    assert report.pairs == 3
    (copy,) = report.copies
    assert (copy.a.sheet, copy.a.heading, copy.b.sheet, copy.b.heading) == ("First", "Well 1", "Second", "notes | more | Plate 9")
    assert (copy.a.first_row, copy.b.first_row) == (1, 3)
    assert (copy.rows_matching, copy.rows_compared) == (20, 20)
    assert copy.flagged is True


def test_columns_of_different_length_in_different_sheets_are_not_a_pair(tmp_path):
    one = [["Well 1"]] + [[a] for a in W1]
    two = [["Plate 9"]] + [[a] for a in W1[:19]]
    got = book(tmp_path, [{"name": "First", "rows": one}, {"name": "Second", "rows": two}])
    report = find_copies(got)
    assert report.pairs == 0 and report.copies == ()
    with pytest.raises(ValueError):
        compare(got.sheets[0].series[0], got.sheets[1].series[0], same_sheet=False)


def test_pairs_are_counted_within_sheets_and_across_sheets_of_equal_length(tmp_path):
    def sheet(name, seeds, n):
        cols = [wells(n, seed=s) for s in seeds]
        return {"name": name, "rows": [[f"c{s}" for s in seeds]] + [list(r) for r in zip(*cols)]}
    got = book(tmp_path, [sheet("A", [1, 2], 20), sheet("B", [3, 4], 20), sheet("C", [5, 6, 8], 15)])
    report = find_copies(got)
    assert len(report.eligible) == 7
    assert report.pairs == 1 + 1 + 3 + 4      # inside A, inside B, inside C, and the four pairs between A and B
    assert report.copies == ()


def test_a_copy_in_a_hidden_sheet_is_found_and_marked(tmp_path):
    rows = [["Well 1", "Well 2", "Well 3"]] + [[a, b, a] for a, b in zip(W1, W2)]
    report = find_copies(book(tmp_path, [{"name": "Seen", "rows": [["x"]]}, {"name": "Kept", "rows": rows, "state": "hidden"}]))
    (copy,) = report.copies
    assert copy.flagged is True
    assert (copy.a.hidden, copy.b.hidden) == (True, True)


# order, size, files that were skipped

def test_three_equal_columns_give_three_copies_in_reading_order(tmp_path):
    report = find_copies(read_columns(tmp_path, {"p": W1, "q": W2, "r": W1, "s": W1}))
    assert headings(report) == [("p", "r"), ("p", "s"), ("r", "s")]
    assert report.pairs == 6
    assert {c.score for c in report.copies} == {25.24}        # 26.0206 - log10(6) = 25.2424


def test_three_thousand_columns_are_compared_in_seconds(tmp_path):
    columns = {f"c{i}": wells(12, seed=1000 + i) for i in range(3000)}
    columns["c2999"] = columns["c17"]
    got = read_columns(tmp_path, columns)
    start = time.perf_counter()
    report = find_copies(got)
    assert time.perf_counter() - start < 5.0
    assert report.pairs == 3000 * 2999 // 2
    assert headings(report) == [("c17", "c2999")]


def test_a_skipped_file_has_nothing_to_compare(tmp_path):
    path = tmp_path / "x.dta"
    path.write_bytes(b"stata")
    report = find_copies(read_file(path))
    assert (report.eligible, report.not_eligible, report.pairs, report.copies) == ((), (), 0, ())


def test_finding_copies_changes_nothing_it_was_given(tmp_path):
    got = read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1})
    assert find_copies(got) == find_copies(got)
    assert got == read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1})


def test_identical_sampling_times_beside_two_outcomes_are_not_compared(tmp_path):
    times = ["0.2500", "0.5001", "1.0002", "2.0003", "4.0004", "8.0005", "12.0006", "24.0007", "48.0008", "72.0009",
             "96.0011", "120.0012"]
    report = find_copies(read_columns(tmp_path, {"t plasma": times, "plasma": wells(12), "t urine": times}))
    assert report.copies == () and report.pairs == 0
    assert [(s.heading, why) for s, why in report.not_eligible] == [("t plasma", "ordered"), ("t urine", "ordered")]


def test_an_identifier_repeated_in_two_sheets_is_not_compared(tmp_path):
    codes = [36061, 6037, 17031, 48201, 4013, 6073, 12086, 36047, 48113, 53033, 32003, 6059]
    one = [["county", "rate"]] + [[c, v] for c, v in zip(codes, wells(12))]
    two = [["county", "rate 2"]] + [[c, v] for c, v in zip(codes, wells(12, seed=3))]
    report = find_copies(book(tmp_path, [{"name": "A", "rows": one}, {"name": "B", "rows": two}]))
    assert report.copies == () and report.pairs == 1
    assert [why for _, why in report.not_eligible] == ["whole_numbers", "whole_numbers"]


# cases from the separate reviewer's reading of the change

@pytest.mark.parametrize("n, q, pairs, bar", [(-1, Fraction(1, 2), 1, 9), (5, Fraction(1, 2), 1, -1), (5, Fraction(1, 2), 1, 9.0),
                                              (5.0, Fraction(1, 2), 1, 9), (5, Fraction(1, 2), 0, 9), (5, Fraction(3, 2), 1, 9),
                                              (5, Fraction(0), 1, 9)])
def test_enough_refuses_what_is_not_a_count(n, q, pairs, bar):
    with pytest.raises(ValueError):
        enough(n, q, pairs, bar)


def test_enough_never_spends_long_near_the_bar():
    start = time.perf_counter()
    assert enough(1_000_000, Fraction(48000, 48001), 1, 9) in (True, False)
    assert enough(2_000_000, Fraction(99999, 100000), 1, 9) in (True, False)
    assert time.perf_counter() - start < 2.0


def test_blocks_in_one_column_are_pairs_but_never_copies_of_each_other(tmp_path):
    lines = []
    for block in range(3):
        lines.append("reading")
        lines.extend(str(v) for v in W1)
    from tests.data_check.builders import write_text
    got = read_file(write_text(tmp_path / "blocks.csv", "\n".join(lines) + "\n"))
    report = find_copies(got)
    assert len(report.eligible) == 3 and report.pairs == 3
    assert report.copies == () and report.copies_total == 0


def test_many_equal_blocks_in_one_column_cost_no_time(tmp_path):
    lines = []
    for block in range(4000):
        lines.append("reading")
        lines.extend(str(v) for v in W1[:12])
    from tests.data_check.builders import write_text
    got = read_file(write_text(tmp_path / "blocks.csv", "\n".join(lines) + "\n"))
    start = time.perf_counter()
    report = find_copies(got)
    assert time.perf_counter() - start < 3.0
    assert report.pairs == 4000 * 3999 // 2 and report.copies == ()


def test_a_file_with_more_than_a_thousand_copies_lists_none(tmp_path):
    few = find_copies(read_columns(tmp_path, {f"c{i}": W1 for i in range(45)}, name="few.csv"))
    assert (few.copies_total, len(few.copies), few.too_many) == (990, 990, False)
    start = time.perf_counter()
    many = find_copies(read_columns(tmp_path, {f"c{i}": W1 for i in range(1500)}, name="many.csv"))
    assert time.perf_counter() - start < 5.0
    assert (many.copies_total, many.copies, many.too_many) == (1500 * 1499 // 2, (), True)
    assert many.pairs == 1500 * 1499 // 2
    low = find_copies(read_columns(tmp_path, {"a": W1, "b": W1, "c": W1}, name="low.csv"), Params(max_copies=2))
    assert (low.copies_total, low.copies, low.too_many) == (3, (), True)
    at = find_copies(read_columns(tmp_path, {"a": W1, "b": W1, "c": W1}, name="low.csv"), Params(max_copies=3))
    assert (at.copies_total, len(at.copies), at.too_many) == (3, 3, False)


def test_equal_columns_in_three_sheets_pair_only_across_sheets_unless_rows_agree(tmp_path):
    def sheet(name, lead):
        return {"name": name, "rows": [["t"]] * lead + [["x", "y"]] + [[a, a] for a in W1]}
    report = find_copies(book(tmp_path, [sheet("A", 0), sheet("B", 2), sheet("C", 5)]))
    assert report.pairs == 15 and report.copies_total == 15     # six equal columns: every pair is a copy
    assert [(c.a.sheet, c.a.column, c.b.sheet, c.b.column) for c in report.copies][:5] == [
        ("A", 0, "A", 1), ("A", 0, "B", 0), ("A", 0, "B", 1), ("A", 0, "C", 0), ("A", 0, "C", 1)]


def test_blanks_at_the_ends_do_not_arise_and_blanks_inside_align_across_sheets(tmp_path):
    gap = W1[:8] + [None, None] + W1[8:]
    shifted = W1[:9] + [None, None] + W1[9:]
    def sheet(name, values):
        return {"name": name, "rows": [["label", "x"]] + [["r", v] for v in values]}
    got = book(tmp_path, [sheet("A", gap), sheet("B", gap), sheet("C", shifted)])
    report = find_copies(got)
    assert [(c.a.sheet, c.b.sheet, c.rows_matching, c.rows_compared) for c in report.copies] == [("A", "B", 20, 20)]
    a, c = got.sheets[0].series[0], got.sheets[2].series[0]
    assert compare(a, c, same_sheet=False) == (19, 21)

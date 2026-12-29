"""Task D7b: rule 5, duplicate records. Tests DR1 to DR16 of the D7 plan, numbers exact, and the cases the build added.

Data rows are numbered from 1 below one heading row, so record r is row r of the grid (the heading is row 0); a
sentence names the row as a spreadsheet shows it, r + 1.
"""
import math
import random
from decimal import Decimal
from fractions import Fraction

import pytest

pytest.importorskip("openpyxl")

from data_check.check import FileCheck, Match, check_file  # noqa: E402
from data_check.dupes import ID_WORDS, WEIGHT_WORDS, find_duplicates, passes_bar, sentence  # noqa: E402
from data_check.eligible import Params  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from data_check.synth import Formula, fine, write_text, write_xlsx  # noqa: E402

FORBIDDEN = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")


# ------------------------------------------------------------------------------------------------ the tables

def six_decimal(n_rows: int, n_columns: int, seed: int = 5) -> list:
    """n_columns columns of n_rows six-decimal values, every value of the table different."""
    values = fine(random.Random(seed), n_rows * n_columns, 1, 10, 6)
    return [values[c * n_rows:(c + 1) * n_rows] for c in range(n_columns)]


def dr1_columns(n_columns: int = 12, copies=((10, 40),), seed: int = 5) -> dict:
    """`id` 1-50 and n_columns six-decimal columns; for each (a, b), record b made equal to record a."""
    cols = six_decimal(50, n_columns, seed)
    for a, b in copies:
        for c in cols:
            c[b - 1] = c[a - 1]
    out = {"id": list(range(1, 51))}
    out.update({f"x{k + 1:02d}": cols[k] for k in range(n_columns)})
    return out


def rows_of(columns: dict) -> list:
    heads = list(columns)
    n = max(len(v) for v in columns.values())
    return [heads] + [[columns[h][r] if r < len(columns[h]) else None for h in heads] for r in range(n)]


def as_csv(tmp_path, columns: dict, name: str = "t.csv"):
    return read_file(write_text(tmp_path / name, rows_of(columns), ","))


def as_book(tmp_path, sheets: dict, name: str = "t.xlsx"):
    return read_file(write_xlsx(tmp_path / name, tuple({"name": s, "rows": rows_of(c)} for s, c in sheets.items())))


def only_sheet(report):
    (sheet,) = report.sheets
    return sheet


def groups_of(report):
    return [(g.rows, g.outcome, g.reason) for s in report.sheets for g in s.groups]


# ------------------------------------------------------------------------------------------------ the words

def test_the_lists_are_the_plans():
    assert ID_WORDS == frozenset("""id ids identifier case caseid caseno casenum respid respondent resp respnum record
        recno obs obsno observation serial seq sequence row rowid rownum index idx idno uid pid hhid personid subject
        subjid participant key""".split())
    assert WEIGHT_WORDS == frozenset("freq frequency fweight fw fwt ncases count counts".split())


def test_the_new_parameters_and_the_old_ones_unchanged():
    p = Params()
    assert (p.dup_filled_min, p.dup_distinct_min, p.dup_surprise_min, p.dup_large_min, p.dup_large_share,
            p.max_dup_groups, p.dup_mode_share_max) == (6, 4, 12, 10, Fraction(1, 20), 1000, Fraction(1, 2))
    assert (p.n_min, p.distinct_min, p.mode_share_max, p.fine_share, p.fine_digits, p.surprise_min, p.order_break_max,
            p.whole_share_max, p.max_copies, p.run_min, p.lag_max, p.max_runs) == (
        10, 8, Fraction(1, 4), Fraction(4, 5), 4, 9, Fraction(1, 10), Fraction(1, 5), 1000, 10, 12, 1000)


# ------------------------------------------------------------------------------------------------ DR1 to DR16

def test_dr1_one_record_repeated_in_twelve_fine_columns(tmp_path):
    rep = find_duplicates(as_csv(tmp_path, dr1_columns()), "t.csv")
    s = only_sheet(rep)
    assert (s.records, s.compared, s.not_compared) == (50, 50, ())
    assert s.identifiers == (0,) and s.columns == tuple(range(1, 13))
    (g,) = s.groups
    assert (g.rows, g.compared, g.outcome, g.reason, g.above_bar) == ((10, 40), 12, "flagged", None, True)
    assert abs(g.information - 12 * math.log10(25)) < 1e-9 and abs(g.information - 16.7753) < 5e-5
    assert abs(g.surprise - 13.6871) < 5e-5
    assert (s.group_count, s.flagged, s.duplicated, s.share, s.large, s.too_many) == (1, 1, 1, Fraction(1, 50),
                                                                                      False, False)
    assert rep.too_many is False


def test_dr2_one_cell_different_is_no_group(tmp_path):
    cols = dr1_columns()
    cols["x07"][39] = Decimal("7.777777")
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert (s.groups, s.group_count, s.duplicated) == ((), 0, 0)


def test_dr3_the_same_identifier_is_set_aside(tmp_path):
    cols = dr1_columns()
    cols["id"][39] = 10
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert s.identifiers == () and 0 in s.columns       # an id column with a value twice is compared
    (g,) = s.groups
    assert (g.rows, g.outcome, g.reason) == ((10, 40), "set_aside", "same_identifier")
    assert (s.flagged, s.duplicated, s.large) == (0, 0, False)


def test_dr4_seven_columns_are_below_the_bar(tmp_path):
    s = only_sheet(find_duplicates(as_csv(tmp_path, dr1_columns(7)), "t.csv"))
    (g,) = s.groups
    assert (g.rows, g.compared, g.outcome, g.above_bar) == ((10, 40), 7, "below_bar", False)
    assert abs(g.information - 9.7856) < 5e-5 and abs(g.surprise - 6.6974) < 5e-5
    assert (s.flagged, s.duplicated, s.share) == (0, 0, Fraction(0))


def test_dr5_records_that_give_one_answer_are_not_compared(tmp_path):
    rng = random.Random(3)
    items = {f"q{k + 1}": [rng.randint(1, 5) for _ in range(200)] for k in range(8)}
    for col in items.values():
        col[4] = col[8] = 3
    s = only_sheet(find_duplicates(as_csv(tmp_path, {"id": list(range(1, 201)), **items}), "t.csv"))
    left_out = dict(s.not_compared)
    assert set(left_out) <= {"uniform", "one_value_common"} and left_out["uniform"] >= 2
    assert all(5 not in g.rows and 9 not in g.rows for g in s.groups)   # alike, so compared they would be a group
    assert s.compared == 200 - sum(left_out.values())


def test_dr6_coarse_columns_never_flag(tmp_path):
    rng = random.Random(6)
    cols = {f"c{k + 1}": [rng.randint(1, 4) for _ in range(100)] for k in range(6)}
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert s.flagged == 0 and all(g.outcome == "below_bar" for g in s.groups)


def dr7_columns(seed: int = 7) -> dict:
    rng = random.Random(seed)
    age = [rng.randint(18, 80) for _ in range(500)]
    income = [int(float(f"{rng.randint(10000, 150000):.4g}")) for _ in range(500)]   # four significant digits
    items = [[rng.randint(1, 7) for _ in range(500)] for _ in range(18)]
    cols = {"id": list(range(1, 1001)), "age": age * 2, "income": income * 2}
    cols.update({f"item{k + 1:02d}": items[k] * 2 for k in range(18)})
    return cols


def test_dr7_five_hundred_records_listed_again(tmp_path):
    rep = find_duplicates(as_csv(tmp_path, dr7_columns()), "t.csv")
    s = only_sheet(rep)
    assert s.compared == 1000
    flagged = [g for g in s.groups if g.outcome == "flagged"]
    assert all(len(g.rows) == 2 and g.rows[1] == g.rows[0] + 500 for g in flagged)
    assert len(flagged) >= 495
    assert s.duplicated == len(flagged) and s.share == Fraction(len(flagged), 1000)
    assert s.large is True


def test_dr8_a_made_up_file_name(tmp_path):
    s = only_sheet(find_duplicates(as_csv(tmp_path, dr1_columns(), "simulated_data.csv"), "simulated_data.csv"))
    (g,) = s.groups
    assert (g.outcome, g.reason, g.above_bar) == ("set_aside", "made_up_by_name", True)
    assert s.duplicated == 0


def test_dr9_a_frequency_column(tmp_path):
    cols = dr1_columns()
    rng = random.Random(9)
    cols["freq"] = [rng.randint(1, 9) for _ in range(50)]
    cols["freq"][39] = cols["freq"][9]
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    (g,) = s.groups
    assert (g.rows, g.outcome, g.reason) == ((10, 40), "set_aside", "expanded_by_weight")


def test_dr10_a_formula_in_a_record(tmp_path):
    cols = dr1_columns()
    rows = rows_of(cols)
    rows[40][3] = Formula("D11", cols["x03"][9])
    got = read_file(write_xlsx(tmp_path / "t.xlsx", ({"name": "data", "rows": rows},)))
    s = only_sheet(find_duplicates(got, "t.xlsx"))
    assert s.not_compared == (("formula", 1),) and s.compared == 49
    assert s.groups == ()


def test_dr11_an_axis_is_not_compared(tmp_path):
    cols = dr1_columns()
    cols["obs"] = list(range(1, 51))
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert 13 in s.axes and 13 not in s.columns
    (g,) = s.groups
    assert (g.rows, g.compared, g.outcome) == ((10, 40), 12, "flagged")
    assert abs(g.surprise - 13.6871) < 5e-5


def test_dr11_an_axis_without_an_identifier_word(tmp_path):
    cols = dr1_columns()
    cols["line"] = list(range(101, 151))
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert s.axes == (0, 13) and [g.rows for g in s.groups] == [(10, 40)]


def test_dr12_a_text_column_is_compared(tmp_path):
    cols = dr1_columns()
    cols["town"] = [f"Town {k}" for k in range(50)]
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert 13 in s.columns and s.groups == ()
    cols["town"][39] = cols["town"][9]                 # the same text: compared exactly, and equal
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "u.csv"))
    assert [g.rows for g in s.groups] == [(10, 40)]


def test_dr13_three_records_alike(tmp_path):
    # as the plan states it, with twelve columns, a group of three is below the bar: each value is held by 3 of 50
    # records, I = 12 x log10(50/3) = 14.6622, minus log10(1225) = 11.5740 (the plan's D = 2 needs it flagged)
    s = only_sheet(find_duplicates(as_csv(tmp_path, dr1_columns(copies=((10, 25), (10, 40)))), "t.csv"))
    (g,) = s.groups
    assert (g.rows, g.outcome) == ((10, 25, 40), "below_bar")
    assert abs(g.surprise - (12 * math.log10(50 / 3) - math.log10(1225))) < 1e-9 and abs(g.surprise - 11.5740) < 5e-5
    assert s.duplicated == 0
    # with fourteen columns it is above the bar: one group of three, D = 2
    s = only_sheet(find_duplicates(as_csv(tmp_path, dr1_columns(14, copies=((10, 25), (10, 40)))), "u.csv"))
    (g,) = s.groups
    assert (g.rows, g.outcome) == ((10, 25, 40), "flagged")
    assert (s.flagged, s.duplicated, s.share, s.large) == (1, 2, Fraction(2, 50), False)


def test_dr14_five_filled_cells_are_too_few(tmp_path):
    cols = dr1_columns()
    for k in range(6, 13):
        cols[f"x{k:02d}"][9] = cols[f"x{k:02d}"][39] = None
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert s.not_compared == (("few_filled", 2),) and s.compared == 48 and s.groups == ()


def test_dr15_records_are_never_compared_across_sheets(tmp_path):
    base = dr1_columns(copies=())
    rep = find_duplicates(as_book(tmp_path, {"wave1": base, "wave2": base}), "t.xlsx")
    assert [s.sheet for s in rep.sheets] == ["wave1", "wave2"] and groups_of(rep) == []
    # with the repeated record of DR1 in both, each sheet has its own group and none spans the two
    rep = find_duplicates(as_book(tmp_path, {"wave1": dr1_columns(), "wave2": dr1_columns()}, "u.xlsx"), "u.xlsx")
    assert [(g.sheet, g.rows) for s in rep.sheets for g in s.groups] == [("wave1", (10, 40)), ("wave2", (10, 40))]


def test_dr16_sentences_say_what_the_file_holds(tmp_path):
    texts = []
    for cols in (dr1_columns(), dr7_columns(), dr1_columns(14, copies=((10, 25), (10, 40)))):
        path = write_text(tmp_path / "survey_2019.csv", rows_of(cols), ",")
        rep = find_duplicates(read_file(path), str(path))
        for s in rep.sheets:
            for g in s.groups:
                if g.outcome == "flagged":
                    texts.append(sentence(str(path), s, g))
    assert len(texts) >= 497
    for text in texts:
        assert not any(stem in text.lower() for stem in FORBIDDEN)
        assert str(tmp_path) not in text and "/" not in text and "\\" not in text
        assert text.startswith("In survey_2019.csv, sheet survey_2019.csv, rows ")
        assert text.endswith("This states what the published file holds. It says nothing about how the match came "
                             "about.")
    assert texts[0] == ("In survey_2019.csv, sheet survey_2019.csv, rows 11 and 41 hold the same values in all 12 "
                        "compared columns (12 of 12). 1 of 50 records repeats another record exactly. This states what "
                        "the published file holds. It says nothing about how the match came about.")
    assert texts[-1].startswith("In survey_2019.csv, sheet survey_2019.csv, rows 11, 26 and 41 hold the same values in "
                                "all 14 compared columns (14 of 14). 2 of 50 records repeat another record exactly.")


# ------------------------------------------------------------------------------------------------ the bar, exactly

def test_the_bar_is_decided_in_whole_numbers():
    # I - log10(N(N-1)/2) >= s  <=>  2 N^m >= 10^s N (N-1) prod k
    assert passes_bar(50, (2,) * 12, 12) is True
    assert passes_bar(50, (2,) * 7, 12) is False
    assert passes_bar(50, (3,) * 12, 12) is False
    # N = 10, k = 1 in every column: 2 * 10^14 >= 10^12 * 90 holds, 2 * 10^13 >= 10^12 * 90 does not
    assert passes_bar(10, (1,) * 14, 12) is True and passes_bar(10, (1,) * 13, 12) is False
    # N = 2: the two records hold every value, k = 2, and no number of columns is enough
    assert passes_bar(2, (2,) * 40, 12) is False
    # the first number of columns that passes, found by counting up, is the one the whole-number form names
    m = 1
    while not passes_bar(101, (1,) * m, 12):
        m += 1
    assert 2 * 101 ** m >= 10 ** 12 * 101 * 100 > 2 * 101 ** (m - 1)
    assert passes_bar(1, (), 12) is False and passes_bar(0, (), 12) is False


# ------------------------------------------------------------------------------------------------ the build's own cases

def test_numbers_are_equal_as_numbers_text_exactly(tmp_path):
    cols = dr1_columns()
    for k in range(1, 13):
        v = cols[f"x{k:02d}"][9]
        cols[f"x{k:02d}"][39] = str(v) + "00"           # 2.512345 and 2.51234500 are equal
    cols["label"] = ["a"] * 50
    cols["label"][39] = "A"                             # text is compared exactly
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert s.groups == ()
    cols["label"][39] = "a"
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "u.csv"))
    assert [g.rows for g in s.groups] == [(10, 40)]


def test_blank_equals_blank_and_adds_no_information(tmp_path):
    # changed in the build: the plan counted blank as a value; a blank must still match, but adds nothing to I
    cols = dr1_columns(14)
    cols["x14"][9] = cols["x14"][39] = None
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    (g,) = s.groups
    assert g.rows == (10, 40) and g.compared == 14
    assert abs(g.information - 13 * math.log10(25)) < 1e-9
    cols["x14"][39] = cols["x14"][8]                 # a blank and a value are not equal
    assert only_sheet(find_duplicates(as_csv(tmp_path, cols), "u.csv")).groups == ()


def test_a_block_left_blank_adds_nothing(tmp_path):
    # twelve fine columns alike, and ten columns blank in both: still I = 12 log10(25), flagged
    cols = dr1_columns()
    for k in range(10):
        cols[f"b{k}"] = [Decimal(1 + (r % 3)) for r in range(50)]
        cols[f"b{k}"][9] = cols[f"b{k}"][39] = None
    (g,) = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv")).groups
    assert g.compared == 22 and abs(g.information - 12 * math.log10(25)) < 1e-9 and g.outcome == "flagged"


def test_one_value_in_more_than_half_of_the_cells(tmp_path):
    # added in the build: a near-straight-liner with screening answers beside it has four values, and is not compared
    rows = {"id": list(range(1, 51))}
    rng = random.Random(4)
    for k in range(20):
        rows[f"q{k + 1:02d}"] = [rng.randint(1, 5) for _ in range(50)]
    for k in range(20):
        rows[f"q{k + 1:02d}"][9] = rows[f"q{k + 1:02d}"][39] = 4
    rows["q20"][9] = rows["q20"][39] = 5
    rows["s1"] = [rng.randint(1, 2) for _ in range(50)]
    rows["s2"] = [rng.randint(1, 3) for _ in range(50)]
    rows["s1"][9] = rows["s1"][39] = 1
    rows["s2"][9] = rows["s2"][39] = 2
    s = only_sheet(find_duplicates(as_csv(tmp_path, rows), "t.csv"))
    assert dict(s.not_compared)["one_value_common"] >= 2
    assert all(9 not in g.rows for g in s.groups)
    # a share at the limit exactly is compared: here 19 of 22 cells
    assert only_sheet(find_duplicates(as_csv(tmp_path, rows), "u.csv", Params(dup_mode_share_max=Fraction(19, 22)))
                      ).groups[0].rows == (10, 40)


def test_an_identifier_needs_its_word(tmp_path):
    cols = dr1_columns()
    cols["code"] = [f"C{k:03d}" for k in range(50)]     # all different, but not named as an identifier
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    assert 13 in s.columns and s.groups == ()
    cols["RespondentID"] = cols.pop("code")             # words "respondent", "id"
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "u.csv"))
    assert 13 in s.identifiers and [g.rows for g in s.groups] == [(10, 40)]


def test_the_other_cells_of_a_record(tmp_path):
    cols = dr1_columns()
    rows = rows_of(cols)
    got = read_file(write_text(tmp_path / "t.csv", rows, ","))
    assert only_sheet(find_duplicates(got, "t.csv")).not_compared == ()
    from tests.data_check.builders import write_xlsx as raw_xlsx   # it writes booleans; the synth writer refuses
    rows = [[float(v) if isinstance(v, Decimal) else v for v in r] for r in rows]
    rows[40][5] = ("b", 1)
    path = raw_xlsx(tmp_path / "o.xlsx", [{"name": "data", "rows": rows}])
    s = only_sheet(find_duplicates(read_file(path), "o.xlsx"))
    assert s.not_compared == (("other", 1),) and s.groups == ()


def test_records_span_the_series_rows_only(tmp_path):
    cols = dr1_columns()
    rows = [["A note above the table"], [None]] + rows_of(cols) + [[None], ["Source: a survey"]]
    got = read_file(write_text(tmp_path / "t.csv", rows, ","))
    s = only_sheet(find_duplicates(got, "t.csv"))
    assert (s.first_row, s.last_row, s.records) == (3, 52, 50)
    assert [g.rows for g in s.groups] == [(12, 42)]


def test_a_heading_row_inside_the_records_is_not_a_record(tmp_path):
    # two tables one below the other, each with its heading row: the two heading rows are alike, and are headings
    a, b = dr1_columns(copies=(), seed=5), dr1_columns(copies=(), seed=8)
    rows = rows_of(a) + [[None]] + rows_of(b)
    got = read_file(write_text(tmp_path / "t.csv", rows, ","))
    s = only_sheet(find_duplicates(got, "t.csv"))
    assert s.not_compared == (("few_filled", 1), ("heading", 1)) and s.groups == ()   # the blank row between, too


def test_a_sheet_without_records(tmp_path):
    got = read_file(write_text(tmp_path / "t.csv", [["a", "b"], ["x", "y"]], ","))
    s = only_sheet(find_duplicates(got, "t.csv"))
    assert (s.records, s.compared, s.groups, s.share, s.large) == (0, 0, (), None, False)


def test_large_needs_ten_records_and_one_in_twenty(tmp_path):
    rep = find_duplicates(as_csv(tmp_path, dr7_columns()), "t.csv")
    s = only_sheet(rep)
    assert s.large is True
    strict = Params(dup_large_min=s.duplicated + 1)
    assert only_sheet(find_duplicates(as_csv(tmp_path, dr7_columns(), "u.csv"), "u.csv", strict)).large is False
    strict = Params(dup_large_share=Fraction(s.duplicated + 1, 1000))
    assert only_sheet(find_duplicates(as_csv(tmp_path, dr7_columns(), "v.csv"), "v.csv", strict)).large is False


def test_too_many_groups_lists_none_and_keeps_the_counts(tmp_path):
    rep = find_duplicates(as_csv(tmp_path, dr7_columns()), "t.csv", Params(max_dup_groups=10))
    s = only_sheet(rep)
    assert rep.too_many is True and s.too_many is True and s.groups == ()
    assert s.group_count == 500 and s.flagged >= 495 and s.large is True


def test_a_skipped_file_has_no_sheet(tmp_path):
    got = read_file(write_text(tmp_path / "t.xlsx", ["not a workbook"], ","))
    assert got.skipped is not None
    rep = find_duplicates(got, "t.xlsx")
    assert rep.sheets == () and rep.too_many is False


# ------------------------------------------------------------------------------------------------ in check_file

def test_check_file_lists_one_match_per_group(tmp_path):
    cols = dr1_columns(copies=((10, 40), (3, 20)))
    check = check_file(as_csv(tmp_path, cols), "t.csv")
    dup = [m for m in check.matches if m.rule == "duplicate_rows"]
    assert [(m.item.rows, m.outcome, m.reason) for m in dup] == [((3, 20), "flagged", None),
                                                                 ((10, 40), "flagged", None)]
    assert check.matches[-2:] == tuple(dup)             # after every earlier rule
    assert (("duplicate_rows", "flagged", ""), 2) in check.counts
    (s,) = check.duplicates
    assert (s.sheet, s.compared, s.duplicated) == ("t.csv", 50, 2)


def test_check_file_outcomes_and_too_many(tmp_path):
    cols = dr1_columns(7)
    check = check_file(as_csv(tmp_path, cols), "t.csv")
    assert [(m.rule, m.outcome, m.reason) for m in check.matches] == [("duplicate_rows", "below_bar", None)]
    check = check_file(as_csv(tmp_path, dr1_columns(), "demo_data.csv"), "demo_data.csv")
    assert [(m.rule, m.outcome, m.reason) for m in check.matches] == [("duplicate_rows", "set_aside",
                                                                         "made_up_by_name")]
    check = check_file(as_csv(tmp_path, dr7_columns(), "u.csv"), "u.csv", Params(max_dup_groups=10))
    assert check.too_many == ("duplicate_rows",) and not any(m.rule == "duplicate_rows" for m in check.matches)


def test_a_skipped_file_keeps_its_old_check(tmp_path):
    got = read_file(write_text(tmp_path / "e.xlsx", ["not a workbook"], ","))
    check = check_file(got, "e.xlsx")
    assert check == FileCheck("e.xlsx", got.format, got.sha256, got.skipped, None, 0, 0, (), 0, 0, (), 0, (), (), ())
    assert check.duplicates == ()
    assert isinstance(Match("duplicate_rows", None, "flagged", None), Match)


# ------------------------------------------------------------------------------------------------ near records

def test_a_record_within_two_columns_puts_the_group_below_the_bar(tmp_path):
    # added in the build: with m = 14 compared columns, records differing in at most max(2, 14 // 10) = 2 are near
    from data_check.dupes import near_distance
    assert near_distance(12, Params()) == 2 and near_distance(40, Params()) == 4 and near_distance(95, Params()) == 9
    for differ, outcome in ((1, "below_bar"), (2, "below_bar"), (3, "flagged")):
        cols = dr1_columns(14)
        for k in range(1, 15 - differ):
            cols[f"x{k:02d}"][24] = cols[f"x{k:02d}"][9]       # record 25 holds record 10's values but in `differ`
        s = only_sheet(find_duplicates(as_csv(tmp_path, cols, f"n{differ}.csv"), "t.csv"))
        (g,) = s.groups
        assert (g.rows, g.above_bar, g.near, g.outcome) == ((10, 40), True, outcome == "below_bar", outcome)
        assert g.reason == ("near_records" if outcome == "below_bar" else None)
        assert s.flagged == (outcome == "flagged") and s.duplicated == (outcome == "flagged")


def test_near_records_are_looked_for_only_when_a_group_would_be_flagged(tmp_path):
    (g,) = only_sheet(find_duplicates(as_csv(tmp_path, dr1_columns(7)), "t.csv")).groups
    assert (g.outcome, g.near) == ("below_bar", None)
    (g,) = only_sheet(find_duplicates(as_csv(tmp_path, dr1_columns(), "sim_data.csv"), "sim_data.csv")).groups
    assert (g.outcome, g.near) == ("set_aside", None)


def test_near_records_found_by_blocks_agree_with_counting_every_record():
    from data_check.dupes import _Near
    rng = random.Random(12)
    for trial in range(200):
        m, d = rng.randint(3, 15), rng.randint(1, 4)
        keys = {r: tuple(rng.randint(0, 2) for _ in range(m)) for r in range(rng.randint(3, 40))}
        keys[100] = keys[0]
        near = _Near(keys, m, d)
        want = any(sum(a != b for a, b in zip(keys[0], k)) <= d for r, k in keys.items() if r not in (0, 100))
        assert near.any_near((0, 100)) is want


def test_near_records_not_settled_within_the_budget_are_not_flagged():
    from data_check.dupes import _Near
    keys = {r: (0, r + 10, r + 10, 3, r + 10, r + 10) for r in range(1, 100)}   # each shares columns 0 and 3
    keys[0] = keys[200] = (0, 1, 2, 3, 4, 5)
    assert _Near(keys, 6, 2).any_near((0, 200)) is False
    assert _Near(keys, 6, 2, budget=10).any_near((0, 200)) is None
    keys[300] = (0, 1, 2, 3, 9, 9)
    assert _Near(keys, 6, 2).any_near((0, 200)) is True


# review: an identifier-named column that repeats across different records is a grouping column

@pytest.mark.parametrize("name, values", [("school_id", [1 + i % 5 for i in range(50)]),
                                          ("case", [i % 2 for i in range(50)])])
def test_review_a_grouping_column_named_like_an_identifier_sets_nothing_aside(tmp_path, name, values):
    cols = dr1_columns()
    values = list(values)
    values[39] = values[9]                     # the repeated record keeps its school, as a copy would
    cols[name] = values
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    (g,) = s.groups
    assert (g.rows, g.outcome, g.reason) == ((10, 40), "flagged", None)


def test_review_dr3_with_a_grouping_column_beside_it_is_still_set_aside(tmp_path):
    cols = dr1_columns()
    cols["id"][39] = 10
    cols["school_id"] = [1 + i % 5 for i in range(50)]
    cols["school_id"][39] = cols["school_id"][9]
    s = only_sheet(find_duplicates(as_csv(tmp_path, cols), "t.csv"))
    (g,) = s.groups
    assert (g.outcome, g.reason) == ("set_aside", "same_identifier")

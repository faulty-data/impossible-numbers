from decimal import Decimal

import pytest

pytest.importorskip("openpyxl")

from data_check.check import FileCheck, Match, check_file  # noqa: E402
from data_check.eligible import Params  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from data_check.setaside import derived, file_set_aside, pair_set_aside, squeezed, tokens  # noqa: E402
from tests.data_check.builders import wells, write_text, write_xlsx  # noqa: E402
from tests.data_check.tables import read_columns  # noqa: E402

W1, W2, W3 = wells(20), wells(20, seed=11), wells(20, seed=13)


def book(tmp_path, sheets, name="b.xlsx"):
    return read_file(write_xlsx(tmp_path / name, sheets))


def sheet(name, columns):
    """{heading: [values]} as one sheet of a workbook, headings in the first row."""
    heads = list(columns)
    length = max(len(v) for v in columns.values())
    rows = [heads] + [[columns[h][r] if r < len(columns[h]) else None for h in heads] for r in range(length)]
    return {"name": name, "rows": rows}


def times(values, k):
    """Each value times k, exactly, as text with every digit of the product."""
    return [str(Decimal(str(v)) * Decimal(k)) for v in values]


def plus(values, c):
    return [str(Decimal(str(v)) + Decimal(c)) for v in values]


def outcomes(check):
    return [(m.rule, m.outcome, m.reason) for m in check.matches]


# words and headings

@pytest.mark.parametrize("text, expected", [
    ("Income ($k)", ("income", "$", "k")),
    ("ageW1", ("age", "w", "1")),
    ("Rate_per_100k", ("rate", "per", "100", "k")),
    ("Wild-type | Rep 2", ("wild", "type", "rep", "2")),
    ("USDollars", ("usdollars",)),                      # a run of capitals is not split
    ("１２ｋｇ", ("12", "kg")),                          # full-width characters read as plain ones
    ("Ölpreis €", ("ölpreis", "€")),
    ("—", ()),
    ("Straße", ("strasse",)),                            # case-folded, not only lower-cased (after the build)
    ("❶ageW1", ("❶age", "w", "1")),                      # every run of letters is split (after the review)
    ("¥100", ("¥", "100")),
])
def test_a_heading_is_read_as_words(text, expected):
    assert tokens(text) == expected


def test_a_heading_is_squeezed_without_case_spaces_or_punctuation():
    assert squeezed("Well 1") == squeezed("well-1") == squeezed(" WELL_1 ") == "well1"
    assert squeezed("Income (%)") == squeezed("income") == "income"


# S1 to S3: pairs set aside by their headings

@pytest.mark.parametrize("a, b, reason", [
    ("Well 1", "well_1", "same_heading"),
    ("Income ($)", "Income (€)", "same_heading"),           # the symbols are punctuation here
    ("age", "age_w1", "heading_within"),
    ("income", "Income K", "heading_within"),
    ("Total", "Total crime", "heading_within"),
    ("—", "Income", "heading_within"),                      # a heading with no word is inside every other
    ("Control", "Vehicle control", "heading_within"),       # the first reason that applies
    ("Control 1", "Placebo 2", "shared_control"),
    ("WT rep1", "wild-type rep2", "shared_control"),
    ("Motor vehicle theft 2019", "Motor vehicle theft 2020", "shared_control"),   # the list's cost in crime data
    ("Well 1", "Well 3", None),
    ("1990", "1991", None),
    ("Panel A | 2019", "Panel B | 2019", None),
    ("Baseline score", "Treated score", None),               # only one is a control
    ("Controlled substance arrests", "Drug arrests", None),  # "controlled" is not "control"
    ("Wild", "Type", None),                                  # wild type only as two words in a row
    ("Well 1", "1 well", "heading_within"),                  # the same words in another order (after the build)
    ("Wild horses", "Wild cats", None),                      # "wild" alone is no control (after the build)
    ("Ｗｅｌｌ １", "Well 1", "same_heading"),                 # full-width letters squeezed as plain (after the build)
    ("wild type", "Control 2", "shared_control"),            # (after the review)
])
def test_pairs_are_set_aside_by_their_headings(a, b, reason):
    assert pair_set_aside(a, b) == reason
    assert pair_set_aside(b, a) == reason


@pytest.mark.parametrize("heading", [
    "Rate per 100,000", "pct_female", "Income (%)", "log income", "z_score", "weight_kg", "Income ($)",
    "Normalized count", "Centered age", "Height (m)", "Index 2010=100", "Cost in USD", "Days absent", "Age (yrs)",
])
def test_a_heading_with_a_derived_word_or_a_unit_is_derived(heading):
    assert derived(heading) is True


@pytest.mark.parametrize("heading", ["Income", "Arrests 2019", "Well 1", "Controlled substance", "Burglary"])
def test_a_heading_without_one_is_not_derived(heading):
    assert derived(heading) is False


# S5: a file named as made-up data

@pytest.mark.parametrize("name", [
    "sim_results.csv", "simdata.xlsx", "Simulation2.csv", "simulated-panel.csv", "synthetic_wave1.xlsx",
    "example.xlsx", "Examples.csv", "toy_data.csv", "testdata.csv", "tests.csv", "TemplateFile.xlsx",
    "folder/demo.csv", "C:\\work\\Demo_set.xlsx",
    # after the review: ordinary words alone or before a word for data, and more names for made-up data
    "test_data.csv", "Demo_2019.csv", "testData.xlsx", "mock_data.csv", "fake_data.xlsx", "dummy-data.csv",
    "sample_data.csv", "synth_panel.csv", "synthetically_generated.csv", "montecarlo_draws.csv", "monte_carlo.csv",
    "Bootstrap_draws.csv", "toy_example.csv",
])
def test_a_file_named_as_made_up_data_is_set_aside(name):
    assert file_set_aside(name) == "made_up_by_name"


@pytest.mark.parametrize("name", [
    "demographics.csv", "protest_events.csv", "latest.csv", "contest.xlsx", "testimony_counts.csv",
    "similar_cases.csv", "simple.csv", "toyota.csv", "drug_testing.csv", "test/results.csv", "data.csv",
    # after the review: ordinary words inside a real name
    "State_Test_Scores.csv", "Drug_Test_Results.csv", "DNA test backlog.xlsx", "NCVS_Toy_Injuries.csv",
    "analysis_sample.csv", "TestScores.csv", "Mock trial verdicts.csv", "fake_news_shares.csv", "dummies.csv",
    "synthesis_table.csv", "test\\results.csv", "demo\\data_2020.csv",
    "simpanel.csv",                                       # a stem run into another word is not read (a known gap)
])
def test_other_file_names_are_not(name):
    assert file_set_aside(name) is None


# one file through every rule

def test_a_copy_between_two_columns_with_their_own_headings_is_flagged(tmp_path):
    got = read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1})
    check = check_file(got, "plate.csv")
    assert isinstance(check, FileCheck)
    assert (check.file_name, check.format, check.skipped, check.set_aside) == ("plate.csv", "csv", None, None)
    assert check.sha256 == got.sha256 and len(check.sha256) == 64
    assert (check.sheets, check.series, check.series_skipped, check.eligible, check.pairs) == (1, 3, (), 3, 3)
    assert (check.pairs_set_aside, check.pairs_derived, check.too_many) == ((), 0, ())
    (m,) = check.matches
    assert isinstance(m, Match)
    assert (m.rule, m.outcome, m.reason) == ("copy", "flagged", None)
    assert (m.item.a.heading, m.item.b.heading) == ("Well 1", "Well 3")
    assert check.counts == ((("copy", "flagged", ""), 1),)


def test_the_same_variable_in_two_sheets_is_set_aside(tmp_path):
    got = book(tmp_path, [sheet("2019", {"Income": W1, "Age": W2}), sheet("2020", {"Income": W1, "Age": W3})])
    check = check_file(got, "panel.xlsx")
    assert outcomes(check) == [("copy", "set_aside", "same_heading")]
    assert (check.sheets, check.pairs) == (2, 6)
    assert check.pairs_set_aside == (("same_heading", 2),)
    assert check.counts == ((("copy", "set_aside", "same_heading"), 1),)


@pytest.mark.parametrize("second, outcome", [
    ("age_w1", ("copy", "set_aside", "heading_within")),
    ("Placebo 2", ("copy", "set_aside", "shared_control")),
    ("Treated 2", ("copy", "flagged", None)),
])
def test_a_copy_is_set_aside_by_its_headings(tmp_path, second, outcome):
    first = "Control 1" if second != "age_w1" else "age"
    got = read_columns(tmp_path, {first: W1, "Other": W2, second: W1})
    assert outcomes(check_file(got, "t.csv")) == [outcome]


@pytest.mark.parametrize("first, second, outcome", [
    ("Arrests A", "Arrests B", ("multiple", "flagged", None)),
    ("Arrests", "Arrest rate", ("multiple", "set_aside", "derived_by_name")),    # S4: multiples and shifts only
    ("Arrests A", "Arrests B (kg)", ("multiple", "set_aside", "derived_by_name")),
    ("Arrests A", "Arrests", ("multiple", "set_aside", "heading_within")),
])
def test_a_multiple_is_set_aside_by_a_derived_heading(tmp_path, first, second, outcome):
    got = read_columns(tmp_path, {first: W1, second: times(W1, "1.37")})
    assert outcomes(check_file(got, "t.csv")) == [outcome]


def test_a_shift_is_set_aside_by_a_derived_heading(tmp_path):
    got = read_columns(tmp_path, {"Score A": W1, "Score B": plus(W1, "0.37"), "Score C adjusted": plus(W2, "0.41"),
                                  "Score D": W2})
    assert outcomes(check_file(got, "t.csv")) == [("shift", "flagged", None),
                                                  ("shift", "set_aside", "derived_by_name")]


def test_a_derived_heading_does_not_set_a_copy_aside(tmp_path):
    got = read_columns(tmp_path, {"Arrests": W1, "Other": W2, "Arrest rate": W1})
    assert outcomes(check_file(got, "t.csv")) == [("copy", "flagged", None)]


def test_an_excuse_of_the_rule_comes_before_a_heading(tmp_path):
    got = read_columns(tmp_path, {"Income": W1, "Income K": times(W1, "1000")})
    assert outcomes(check_file(got, "t.csv")) == [("multiple", "excused", "whole_number")]


def test_a_run_inside_one_column_is_not_set_aside_by_its_own_heading(tmp_path):
    a = wells(60, seed=7)
    a[40:55] = a[5:20]
    got = read_columns(tmp_path, {"Income": a, "Other": wells(60, seed=11)})
    assert outcomes(check_file(got, "t.csv")) == [("run", "flagged", None)]
    assert outcomes(check_file(got, "toy_data.csv")) == [("run", "set_aside", "made_up_by_name")]


def test_a_run_between_two_sheets_with_one_heading_is_set_aside(tmp_path):
    a, b = wells(40), wells(70, seed=11)
    b[30:45] = a[5:20]
    got = book(tmp_path, [sheet("One", {"Income": a}), sheet("Two", {"Income": b})])
    assert outcomes(check_file(got, "b.xlsx")) == [("run", "set_aside", "same_heading")]


def test_a_copy_without_enough_information_is_below_the_bar(tmp_path):
    got = read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1})
    assert outcomes(check_file(got, "t.csv", Params(surprise_min=1000))) == [("copy", "below_bar", None)]


def test_a_file_named_as_made_up_data_has_every_pair_set_aside(tmp_path):
    got = read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1})
    check = check_file(got, "sim_results.csv")
    assert check.set_aside == "made_up_by_name"
    assert outcomes(check) == [("copy", "set_aside", "made_up_by_name")]
    assert (check.pairs_set_aside, check.pairs_derived) == ((("made_up_by_name", 3),), 0)


def test_a_skipped_file_is_counted_with_its_reason(tmp_path):
    got = read_file(write_text(tmp_path / "e.xlsx", "not a workbook"))
    assert got.skipped == "not_a_workbook"
    check = check_file(got, "example.csv")
    assert check == FileCheck("example.csv", got.format, got.sha256, got.skipped, "made_up_by_name",
                              0, 0, (), 0, 0, (), 0, (), (), ())


def test_every_series_that_is_not_compared_is_counted_by_its_reason(tmp_path):
    got = read_columns(tmp_path, {
        "Year": list(range(1990, 2020)),                       # an axis
        "Score": [1, 2, 3, 4, 5] * 6,                         # coarse
        "Short": W1[:5],                                      # too short
        "": W2 + W1[:10],                                     # no heading
        "Well 1": W1 + W3[:10],
        "Well 2": W2 + W3[10:],
    })
    check = check_file(got, "t.csv")
    assert check.series == 6
    assert check.series_skipped == (("axis", 1), ("coarse", 1), ("no_heading", 1), ("too_short", 1))
    assert (check.eligible, check.pairs) == (2, 1)


def headed(tmp_path):
    return read_columns(tmp_path, {"Well 1": W1, "well_1": W2, "Well": W3, "Rate 2": wells(20, seed=17)})


def test_every_pair_set_aside_by_its_headings_is_counted(tmp_path):
    check = check_file(headed(tmp_path), "t.csv")
    assert check.pairs == 6
    assert check.pairs_set_aside == (("same_heading", 1), ("heading_within", 2))
    assert check.pairs_derived == 3          # the rest, all with "Rate 2": set aside for multiples and shifts only
    assert check.matches == ()


def test_heading_pairs_are_not_counted_past_a_limit(tmp_path):
    got = headed(tmp_path)
    assert check_file(got, "t.csv", max_heading_pairs=6).pairs_set_aside == (("same_heading", 1),
                                                                               ("heading_within", 2))
    check = check_file(got, "t.csv", max_heading_pairs=5)
    assert (check.pairs, check.pairs_set_aside, check.pairs_derived) == (6, None, None)


def test_a_rule_with_too_many_matches_is_recorded(tmp_path):
    got = read_columns(tmp_path, {"Well 1": W1, "Well 2": W2, "Well 3": W1})
    check = check_file(got, "t.csv", Params(max_copies=0))
    assert (check.too_many, check.matches, check.counts) == (("copy",), (), ())


def test_matches_come_copies_first_then_multiples_and_shifts_then_runs(tmp_path):
    a = wells(60, seed=7)
    c = wells(60, seed=11)
    c[39:59] = a[9:29]
    got = read_columns(tmp_path, {"A": a, "B": times(a, "1.37"), "C": c, "D": a, "E": plus(wells(60, seed=5), "0.37"),
                                  "F": wells(60, seed=5)})
    check = check_file(got, "t.csv")
    rules = [m.rule for m in check.matches]
    assert rules == sorted(rules, key=["copy", "multiple", "shift", "run"].index)
    assert set(rules) == {"copy", "multiple", "shift", "run"}
    assert sum(n for _, n in check.counts) == len(check.matches)
    assert list(check.counts) == sorted(check.counts)                    # sorted, not in the order found


# after the build: cases the planted faults showed were not yet tested

def test_an_excuse_of_the_rule_comes_before_a_made_up_file_name(tmp_path):
    got = read_columns(tmp_path, {"Income": W1, "Income K": times(W1, "1000")})
    assert outcomes(check_file(got, "sim.csv")) == [("multiple", "excused", "whole_number")]


def test_a_made_up_file_with_one_series_has_no_pair_to_set_aside(tmp_path):
    check = check_file(read_columns(tmp_path, {"Well 1": W1}), "demo.csv")
    assert (check.eligible, check.pairs, check.pairs_set_aside, check.pairs_derived) == (1, 0, (), 0)


def test_rules_with_too_many_matches_are_listed_in_a_fixed_order(tmp_path):
    a = wells(60, seed=7)
    a[40:55] = a[5:20]
    got = read_columns(tmp_path, {"Income": a, "Other": wells(60, seed=11), "Copy": a})
    check = check_file(got, "t.csv", Params(max_copies=0, max_runs=0))
    assert check.too_many == ("copy", "run")


def test_nothing_in_a_check_speaks_of_why(tmp_path):
    got = read_columns(tmp_path, {"Control 1": W1, "Placebo 2": W1, "Arrests": W2, "Arrest rate": times(W2, "1.37"),
                                  "Income": W3, "Income K": times(W3, "1000")})
    text = repr(check_file(got, "sim.csv")) + repr(check_file(got, "t.csv"))
    for stem in ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif"):
        assert stem not in text.lower()


# after the review

def test_the_word_lists_are_the_ones_the_protocol_prints():
    from data_check import setaside as s
    assert s.CONTROL_WORDS == frozenset("""control controls ctrl ctrls vehicle vehicles baseline baselines reference
        references untreated placebo placebos comparison comparisons sham shams mock mocks wt wildtype""".split())
    assert s.DERIVED_WORDS == frozenset("""norm normed normalised normalized normalisation normalization scaled
        rescaled relative percent percentage pct % per rate rates ratio ratios index indexed indices adjusted adj
        weighted centred centered demeaned corrected converted fold log logged ln std standardised standardized
        z""".split())
    assert s.UNIT_WORDS == frozenset("""$ € £ ¥ usd eur gbp dollar dollars cent cents k thousand thousands million
        millions mn bn billion billions g mg kg lb lbs pound pounds oz ounce ounces ton tons tonne tonnes m cm mm km
        mi mile miles ft foot feet inch inches yd yard yards meter meters metre metres sqft sqm acre acres hectare
        hectares ha l ml liter liters litre litres gal gallon gallons sec secs second seconds min mins minute minutes
        hr hrs hour hours day days wk wks week weeks mo mos month months yr yrs year years c f celsius fahrenheit
        kelvin mph kph kmh""".split())
    assert s.MADE_UP_PREFIXES == ("simulat", "synthetic", "montecarlo", "bootstrap")
    assert s.MADE_UP_STEMS == ("sim", "simul", "synth", "synthetic", "example", "template")
    assert s.MADE_UP_ORDINARY == ("test", "demo", "toy", "fake", "dummy", "mock", "sample")
    assert s.MADE_UP_ENDINGS == ("", "s", "data", "dat", "set", "sets", "file", "files", "run", "runs", "out",
                                 "output")


def test_pairs_of_controls_are_counted_and_derived_pairs_only_once(tmp_path):
    got = read_columns(tmp_path, {"Control 1": W1, "Placebo 2": W2, "Well 3": W3})
    check = check_file(got, "t.csv")
    assert (check.pairs_set_aside, check.pairs_derived) == ((("shared_control", 1),), 0)
    got = read_columns(tmp_path, {"Rate 1": W1, "rate_1": W2, "Well": W3}, name="r.csv")
    check = check_file(got, "t.csv")
    assert (check.pairs_set_aside, check.pairs_derived) == ((("same_heading", 1),), 2)   # not the set-aside pair
    check = check_file(read_columns(tmp_path, {"Well 1": W1, "1 well": W2}, name="w.csv"), "t.csv")
    assert check.pairs_set_aside == (("heading_within", 1),)                              # the same words, reordered


def test_a_made_up_file_name_comes_before_the_headings(tmp_path):
    got = book(tmp_path, [sheet("2019", {"Income": W1, "Age": W2}), sheet("2020", {"Income": W1, "Age": W3})])
    assert outcomes(check_file(got, "sim.xlsx")) == [("copy", "set_aside", "made_up_by_name")]


def test_a_run_between_two_blocks_of_one_column_with_one_heading_is_set_aside(tmp_path):
    a = wells(20, seed=7)
    b = wells(20, seed=11)
    b[3:18] = a[2:17]
    o1, o2 = wells(20, seed=13), wells(20, seed=17)
    rows = [["Income", "Other"]] + [[x, y] for x, y in zip(a, o1)] + [[None, None], ["Income", "Other"]] \
        + [[x, y] for x, y in zip(b, o2)]
    check = check_file(book(tmp_path, [{"name": "S", "rows": rows}]), "b.xlsx")
    (m,) = check.matches
    assert (m.rule, m.outcome, m.reason) == ("run", "set_aside", "same_heading")
    assert (m.item.a.column, m.item.b.column) == (0, 0) and m.item.a is not m.item.b


def test_a_derived_heading_does_not_set_a_run_aside(tmp_path):
    a, c = wells(60, seed=7), wells(60, seed=11)
    c[39:59] = a[9:29]
    got = read_columns(tmp_path, {"Arrests": a, "Other": wells(60, seed=5), "Arrest rate": c})
    assert outcomes(check_file(got, "t.csv")) == [("run", "flagged", None)]

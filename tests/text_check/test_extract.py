import pytest
from text_check.extract import extract

def one(s):
    got = extract(s, "body")
    assert len(got) == 1, got
    g = got[0]
    return (g.kind, g.df1, g.df2, g.stat, g.p_op, g.p_value)

@pytest.mark.parametrize("s,expected", [
    ("The groups differed, t(28) = 2.10, p = .045.", ("t", "28", None, "2.10", "=", ".045")),
    ("The groups differed (t[28] = -2.10, p = 0.045).", ("t", "28", None, "-2.10", "=", "0.045")),
    ("A main effect, F(2, 57) = 3.20, p = .048, was found.", ("F", "2", "57", "3.20", "=", ".048")),
    ("A main effect, F(2,57)=3.20; p<.05.", ("F", "2", "57", "3.20", "<", ".05")),
    ("Counts differed, χ2(1, N = 200) = 3.84, p = .05.", ("chi2", "1", None, "3.84", "=", ".05")),
    ("Counts differed, chi-square(3) = 12.40, p = .002.", ("chi2", "3", None, "12.40", "=", ".002")),
    ("They correlated, r(98) = .25, p = .01.", ("r", "98", None, ".25", "=", ".01")),
    ("The effect held (z = 2.33, p < .05).", ("z", None, None, "2.33", "<", ".05")),
    ("Welch's test gave t(27.4) = 2.05, p = .05.", ("t", "27.4", None, "2.05", "=", ".05")),
    ("It was large, t(200) = 12.40, P < 0.001.", ("t", "200", None, "12.40", "<", "0.001")),
    ("It was large, t(200) = 12.40, p-value = 4.5 x 10-3.", ("t", "200", None, "12.40", "=", "4.5e-3")),
    ("It was large, t(200) = 12.40, p ≤ .001.", ("t", "200", None, "12.40", "<=", ".001")),
])
def test_forms(s, expected):
    assert one(s) == expected

def test_unicode_forms():
    s = "The groups differed, t(28) = \u22122.10, p\u2009=\u00a0.045."
    assert one(s) == ("t", "28", None, "-2.10", "=", ".045")
    assert one("Counts differed, \u03c7\u00b2(1) = 3.84, p = .05.")[0] == "chi2"

def test_no_df_and_unparsed():
    assert one("They correlated, r = .25, p = .01.")[:2] == ("r", None)
    g = extract("No difference, t(28) = 0.40, p = ns.", "body")[0]
    assert (g.p_op, g.p_value) == (None, None)

def test_two_in_one_sentence():
    got = extract("Both held, t(28) = 2.10, p = .045, and F(1, 120) = 4.00, p = .048.", "body")
    assert [(g.kind, g.p_value) for g in got] == [("t", ".045"), ("F", ".048")]

def test_not_tests():
    for s in ("We used SPSS 28 (IBM, 2021).", "Table 2 (p. 14) shows the data.", "Participants (N = 120, 54% female).",
              "The t-test was used throughout.", "Model fit was good (RMSEA = .04, CFI = .97)."):
        assert extract(s, "body") == []

def test_sentence_kept():
    g = extract("Prior work exists (Smith et al., 2010). After Bonferroni correction, t(45) = 1.70, p = .03. Next.", "body")[0]
    assert g.sentence.startswith("After Bonferroni correction")


# Builder's own tests below.

from text_check.extract import normalise, sentences


def test_text_and_p_raw_as_printed():
    g = extract("The groups differed, t(28) = \u22122.10, p\u2009=\u00a0.045.", "body")[0]
    assert g.text == "t(28) = \u22122.10, p\u2009=\u00a0.045"
    assert g.p_raw == "p\u2009=\u00a0.045"


@pytest.mark.parametrize("s", ["χ²(2) = 7.10, p = .03.", "Chi-squared (2) = 7.10, p = .03.", "X2(2) = 7.10, p = .03.",
                               "chi square[2] = 7.10, p = .03.", "\u03c72 (2, N = 1,200) = 7.10, p = .03."])
def test_chi_spellings(s):
    assert one(s) == ("chi2", "2", None, "7.10", "=", ".03")


@pytest.mark.parametrize("p", ["4.5×10−3", "4.5 × 10^−3", "4.5·10-3", "4.5e-3", "4.5E−3"])
def test_scientific_forms(p):
    assert one(f"Large, t(200) = 12.40, p = {p}.")[4:] == ("=", "4.5e-3")


def test_hyphen_and_dash_variants_normalised():
    assert normalise("Games\u2013Howell post\u2010hoc") == "Games-Howell post-hoc"


def test_opening_bracket_does_not_pair():
    g = extract("A test, t(28) = 2.10 (p = .04).", "body")[0]
    assert (g.p_op, g.p_value) == (None, None)


def test_p_above_one_is_unparsed():
    g = extract("A test, t(28) = 2.10, p = 4.5 x 103.", "body")[0]
    assert g.p_value is None


def test_sentence_abbreviations():
    assert sentences("Prior work (Smith et al., 2010). After U.S. tests, e.g. this. Next one? Yes.") == [
        "Prior work (Smith et al., 2010).", "After U.S. tests, e.g. this.", "Next one?", "Yes."]


# Maintainer's amendment tests (after a report on the first version).

def test_mathml_invisible_operators_dropped():
    assert one("Groups differed, t\u2061(28) = 2.10, p\u2062=\u2062.045.") == ("t", "28", None, "2.10", "=", ".045")


def test_unreadable_power_is_not_the_mantissa():
    for s in ("It held, t(200) = 12.40, p = 0.22 x 10.", "It held, t(200) = 12.40, p = 0.22 × 10^(-2)."):
        g = extract(s, "body")[0]
        assert g.p_value is None


def test_divided_bound_not_read():
    for s in ("It held, t(30) = 2.30, p > .05/3.", "It held, t(30) = 2.30, p < .05 ÷ 3."):
        assert extract(s, "body")[0].p_value is None


def test_equals_then_bound_reads_as_bound():
    # Amendment C2.
    assert one("Counts, χ2(1, n = 1525) = 4.505, p = < 0.05.")[4:] == ("<", "0.05")
    assert one("It held, t(30) = 2.30, p =< .05.")[4:] == ("<=", ".05")


def test_thousands_separator_in_df():
    # Amendment D1.
    assert one("It held; t(30,404) = 3.10, p < 0.001, d = 0.03.") == ("t", "30404", None, "3.10", "<", "0.001")
    assert one("Group mattered, F(1, 30,394) = 10.20, p < 0.001.") == ("F", "1", "30394", "10.20", "<", "0.001")
    assert one("A main effect, F(30,394) = 3.20, p = .048.") == ("F", "30", "394", "3.20", "=", ".048")
    assert one("A main effect, F(2,57)=3.20; p<.05.") == ("F", "2", "57", "3.20", "<", ".05")


def test_chi2_and_r_df_with_comma_not_read_as_thousands():
    # Second review: "(1,305)" after chi2 or r means df 1 and N 305.
    for s in ("Counts, χ2(1,305) = 4.20, p = .04.", "It held, r(1,234) = .12, p = .50."):
        assert all(g.df1 != "1305" and g.df1 != "1234" for g in extract(s, "body"))
    assert one("It held, F(1,234) = 3.20, p = .07.")[:3] == ("F", "1", "234")

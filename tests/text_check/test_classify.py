import pytest
from text_check.recompute import Reported, classify

def R(kind, stat, df1=None, df2=None, op="=", v=".045", sentence="We found an effect."):
    return Reported(kind, df1, df2, stat, op, v, f"p {op} {v}", "", sentence, "body")

@pytest.mark.parametrize("r,status", [
    (R("t", "2.10", "28", v=".045"), "consistent"),
    (R("t", "2.10", "28", v=".044"), "consistent"),
    (R("F", "3.20", "2", "57", v=".048"), "consistent"),
    (R("chi2", "3.84", "1", v=".05"), "consistent"),
    (R("r", ".25", "98", v=".01"), "consistent"),
    (R("z", "2.33", op="<", v=".05"), "consistent"),
    (R("t", "1.20", "30", v=".24"), "consistent"),
    (R("t", "2.05", "27.4", v=".05"), "consistent"),
    (R("t", "1.20", "30", v=".34"), "inconsistent"),
    (R("chi2", "12.40", "3", v=".002"), "inconsistent"),
    (R("t", "2.50", "30", v=".000"), "inconsistent"),
    (R("t", "1.70", "45", v=".03"), "gross"),
    (R("t", "2.50", "30", v=".18"), "gross"),
    (R("t", "1.70", "45", op="<", v=".05"), "gross"),
    (R("F", "4.00", "1", "120", op=">", v=".05"), "gross"),
])
def test_status(r, status):
    assert classify(r, one_tailed_paper=False).status == status

def test_one_tailed_paper():
    r = R("t", "1.80", "40", v=".04")
    assert classify(r, one_tailed_paper=False).status == "gross"
    v = classify(r, one_tailed_paper=True)
    assert v.status == "consistent"

def test_tiny_p_consistent():
    assert classify(R("t", "12.40", "200", v=".000"), False).status == "consistent"
    assert classify(R("F", "85.10", "1", "300", op="<", v=".001"), False).status == "consistent"

def test_adjusted_words_skip():
    r = R("t", "1.70", "45", v=".03", sentence="After Bonferroni correction, t(45) = 1.70, p = .03.")
    v = classify(r, False)
    assert (v.status, v.reason) == ("skip", "adjusted")
    r = R("F", "4.00", "1", "120", op=">", v=".05", sentence="With the Greenhouse-Geisser correction, F(1, 120) = 4.00, p > .05.")
    assert classify(r, False).reason == "adjusted"

def test_skips():
    # Amendment C1: a t without df is tested over every df (plan test changed by the maintainer).
    assert classify(R("t", "2.10", None, v=".045"), False).status == "consistent"
    assert classify(R("r", ".25", None, v=".045"), False).reason == "no_df"
    assert classify(R("r", "1.20", "98"), False).reason == "malformed"
    assert classify(R("F", "2.0", "1.6", "40"), False).reason == "df_decimal_F"
    r = Reported("t", "28", None, "2.10", None, None, "p = ns", "", "x", "body")
    assert classify(r, False).reason == "p_unparsed"

def test_gross_sentence():
    r = Reported("t", "45", None, "1.70", "=", ".03", "p = .03", "t(45) = 1.70, p = .03", "s", "body")
    v = classify(r, False)
    assert v.sentence_out == ("As printed, t(45) = 1.70 gives a two-tailed p between 0.09415 and 0.09699; "
                              "the paper prints p = .03. These cannot both be correct.")
    for stem in ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif"):
        assert stem not in v.sentence_out.lower()


# Builder's own tests below.

from text_check.recompute import ADJUST_WORDS, _sig4


def test_adjust_words_exact_list():
    # Amended by the maintainer after the builder's list of ways a correct sentence could be flagged.
    assert ADJUST_WORDS == (
        "bonferroni", "holm", "hochberg", "sidak", "tukey", "scheff", "dunnett", "dunn's", "dunn test",
        "games-howell", "newman", "keuls", "lsd", "greenhouse", "huynh", "fdr", "benjamini", "false discovery",
        "q-value", "q value", "permutation", "bootstrap", "monte carlo", "yates", "continuity", "satterthwaite",
        "kenward", "sandwich", "clustered", "cluster-robust", "multiple comparison", "post hoc", "post-hoc",
        "mann-whitney", "mann whitney", "wilcoxon", "kruskal", "sphericity", "epsilon", "ε", "equivalence", "tost",
        "non-inferiority", "noninferiority", "superiority")


def test_sig4_outward():
    assert _sig4(0.0941549, False) == "0.09415"
    assert _sig4(0.0941549, True) == "0.09416"
    assert _sig4(0.0, False) == "0"
    assert _sig4(1.0, True) == "1.000"
    assert _sig4(1.23456e-7, False) == "1.234e-7"


def test_one_tailed_tails_used_and_gross_needs_both():
    v = classify(R("t", "1.80", "40", v=".04"), True)
    assert v.tails_used == "one-tailed"
    v = classify(R("t", "3.00", "40", v=".20"), True)
    assert (v.status, v.tails_used) == ("gross", "two-tailed or one-tailed")
    assert "two-tailed or one-tailed p" in v.sentence_out
    v = classify(R("F", "4.00", "1", "120", op=">", v=".05"), True)
    assert (v.status, v.tails_used) == ("gross", "upper-tail")


def test_skip_has_no_range():
    v = classify(R("r", ".25", None), False)  # amendment C1: t without df is now tested, so r stands in
    assert (v.computed, v.tails_used, v.sentence_out) == (None, "", "")


# Maintainer's amendment tests (after the builder's report).

def _S(sentence, kind="t", stat="1.70", df1="45", df2=None, op="=", v=".03"):
    return Reported(kind, df1, df2, stat, op, v, f"p {op} {v}", "", sentence, "body")


@pytest.mark.parametrize("sentence", [
    "With the Šidák correction, t(45) = 1.70, p = .03.",
    "With the Sidák correction, t(45) = 1.70, p = .03.",
    "Using Yates' continuity correction, t(45) = 1.70, p = .03.",
    "Welch's t-test gave t(45) = 1.70, p = .03.",
    "A Mann-Whitney test gave U = 45, z = 1.70, p = .03.",
    "The groups differed, U = 45, z = 1.70, p = .03.",
    "Exact p values are given: t(45) = 1.70, p = .03.",
    "With robust standard errors, t(45) = 1.70, p = .03.",
    "Corrected for multiple comparisons, t(45) = 1.70, p = .03.",
    "Dunn's test gave t(45) = 1.70, p = .03.",
])
def test_amended_adjustments_skip(sentence):
    assert classify(_S(sentence), False).reason == "adjusted"


@pytest.mark.parametrize("sentence", [
    "Adjusted for age and sex, t(45) = 1.70, p = .03.",
    "The uncorrected test gave t(45) = 1.70, p = .03.",
    "This was a robust effect, t(45) = 1.70, p = .03.",
    "Groups differed exactly as expected, t(45) = 1.70, p = .03.",
])
def test_amended_adjustments_still_tested(sentence):
    assert classify(_S(sentence), False).status == "gross"


def test_welch_with_decimal_df_still_tested():
    assert classify(_S("Welch's test gave t(27.4) = 2.05, p = .05.", stat="2.05", df1="27.4", v=".05"),
                    False).status == "consistent"


def test_r_with_n_as_df_goes_the_papers_way():
    # r(100) = .197: df 100 gives p about .0485, df 98 about .0494; printed .051 meets neither ... but a printed
    # p = .052 with r(100) = .195 meets df 98 only.
    from text_check.recompute import p_range
    lo98, hi98 = p_range("r", ".195", "98", None, 2)
    lo100, hi100 = p_range("r", ".195", "100", None, 2)
    assert hi100 < 0.0515 <= hi98 or lo98 > hi100
    v = classify(_S("They correlated, r(100) = .195, p = .052.", kind="r", stat=".195", df1="100", v=".052"), False)
    assert v.status in ("consistent", "inconsistent")
    assert v.status != "gross"


# Maintainer's tests after the separate review.

@pytest.mark.parametrize("sentence,kind,stat,df1,df2,v", [
    ("F(2, 40) = 3.50, p = .06 (corrected for sphericity).", "F", "3.50", "2", "40", ".06"),
    ("With correction for sphericity, F(2, 40) = 3.50, p = .06.", "F", "3.50", "2", "40", ".06"),
    ("F(2, 40) = 3.50, p = .06 (epsilon = .60).", "F", "3.50", "2", "40", ".06"),
    ("The equivalence test was significant, t(28) = 1.90, p = .03.", "t", "1.90", "28", None, ".03"),
    ("The TOST procedure gave t(28) = 1.90, p = .03.", "t", "1.90", "28", None, ".03"),
    ("Non-inferiority held, t(28) = 1.90, p = .03.", "t", "1.90", "28", None, ".03"),
    ("Welch's ANOVA, F(2, 40) = 3.50, p = .06.", "F", "3.50", "2", "40", ".06"),
])
def test_review_adjustments_skip(sentence, kind, stat, df1, df2, v):
    assert classify(_S(sentence, kind=kind, stat=stat, df1=df1, df2=df2, v=v), False).reason == "adjusted"


def test_upper_tail_article():
    r = Reported("F", "1", "120", "4.00", ">", ".05", "p > .05", "F(1, 120) = 4.00, p > .05", "s", "body")
    assert classify(r, False).sentence_out.startswith("As printed, F(1, 120) = 4.00 gives an upper-tail p between")


def test_t_without_df_over_every_df():
    # Amendment C1: t = 1.50 gives p >= .1336 for every df, so p = .03 cannot be; t = 3.02, p = .003 can.
    v = classify(Reported("t", None, None, "1.50", "=", ".03", "p = .03", "t = 1.50, p = .03", "s", "body"), False)
    assert v.status == "gross"
    assert v.sentence_out.startswith("As printed, t = 1.50 gives, for any degrees of freedom, a two-tailed p between 0.1310 and 0.3754")
    assert classify(R("t", "3.02", None, v=".003"), False).status == "consistent"
    assert classify(R("t", "10.00", None, op=">", v=".05"), False).status != "gross"  # df 1 gives p about .063
    assert classify(R("t", "20.00", None, op=">", v=".05"), False).status == "gross"  # df 1 gives p about .032


def test_lone_t_only_when_alone():
    # Amendment D2 (second review): the p after a t without df may belong to another test.
    def T(sentence, stat="1.10", v=".001"):
        return classify(Reported("t", None, None, stat, "=", v, f"p = {v}", "", sentence, "body"), False)
    assert T("Overall F(2, 40) = 9.10, p = .001; age t = 0.80; sex t = 1.10, p = .001.").reason == "no_df"
    assert T("At t = 0, p = .04 for the group difference.", stat="0", v=".04").reason == "no_df"
    assert T("The slope was steep, t = 2, p = .9.", stat="2", v=".9").reason == "no_df"
    assert T("The slope was flat (b = 0.12, t = 1.10, p = .001).").reason == "no_df"
    assert T("The slope was flat, t = 1.10, p = .001.").status == "gross"

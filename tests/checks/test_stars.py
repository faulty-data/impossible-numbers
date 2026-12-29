# tests/checks/test_stars.py
from table_check.model import Role
from table_check.params import Params
from table_check.checks.stars import check_stars
from tests.builders import reg1, tbl, STRICT, strict

L = {"*": 0.05, "**": 0.01, "***": 0.001}
def run(coef, paren, **kw):
    kw.setdefault("star_legend", L); kw.setdefault("parens_hold", "se")
    return check_stars(reg1(coef, paren, **kw), STRICT)

def test_rounding_rescues_one_star():          # naive 0.03/0.02 = 1.5; max 0.035/0.015 = 2.33 >= 1.96
    r = run("0.03*", "(0.02)", tails=2); assert r.flags == [] and r.tested == 1

def test_two_stars_impossible_across_rounding():  # 2.33 < 2.58
    f, = run("0.03**", "(0.02)", tails=2).flags
    assert f.direction == "over" and "2.34" in f.arithmetic and "2.576" in f.arithmetic and "about" in f.arithmetic
    assert "0.03" in f.trace and "0.02" in f.trace and not f.crosses_line   # 2.33 >= 1.96

def test_crosses_line():                          # max 0.015/0.015 = 1.0 < 1.96
    f, = run("0.01**", "(0.02)", tails=2).flags; assert f.crosses_line

def test_one_tailed_table_not_flagged():          # |t| in [1.59, 1.74]; one-tailed .05 needs 1.645
    assert run("0.30*", "(0.18)", tails=1).flags == []
def test_same_numbers_two_tailed_flagged():
    assert len(run("0.30*", "(0.18)", tails=2).flags) == 1
def test_tails_unstated_read_one_tailed():
    assert run("0.30*", "(0.18)", tails=None).flags == []

def test_unicode_minus():                         # |t| in [2.33, 2.68]
    assert run("−0.25**", "(0.10)", tails=2).flags == []
    assert len(run("−0.25***", "(0.10)", tails=2).flags) == 1

def test_small_sample_star_allowed():             # |t| in [2.20, 2.35]; t(10) needs 2.228
    assert run("0.50*", "(0.22)", tails=2, test_dist="t", df={"*": 10}).flags == []
def test_small_df_makes_star_impossible():        # |t| in [2.41, 2.59]; t(3) needs 3.18
    assert len(run("0.50*", "(0.20)", tails=2, test_dist="t", df={"*": 3}).flags) == 1
    assert run("0.50*", "(0.20)", tails=2).flags == []        # df not stated: normal, 1.96

def test_small_sample_missing_star_not_flagged(): # |t| in [2.02, 2.18] > 1.96, but t(8) needs 2.306
    assert run("0.42", "(0.20)", tails=2, test_dist="t", df={"*": 8}).flags == []
def test_missing_star_flagged_when_z_stated():
    f, = run("0.42", "(0.20)", tails=2, test_dist="z").flags
    assert f.direction == "under" and f.crosses_line
def test_understatement_needs_distribution():
    r = run("0.42", "(0.20)", tails=2)
    assert r.flags == [] and r.skipped["dist_unknown_under"] == 1

def test_zero_coefficient_with_stars():           # |b| <= 0.005, se >= 0.005: t <= 1
    assert len(run("0.00***", "(0.01)", tails=2).flags) == 1
def test_zero_se_never_overclaims():
    assert run("0.01***", "(0.00)", tails=2).flags == []

def test_odds_ratios_not_tested():
    r = run("1.50**", "(0.40)", tails=2, coef_scale="odds_ratio")
    assert r.flags == [] and r.skipped["transformed_coef"] == 1
    assert run("1.50**", "(0.40)", col="Model 1 (OR)", tails=2).skipped["transformed_coef"] == 1

def test_t_in_parentheses_tested_even_for_odds_ratios():   # t in [1.695, 1.705] < 2.58
    assert len(run("1.30**", "(1.70)", parens_hold="t", tails=2, coef_scale="odds_ratio").flags) == 1

def test_p_in_parentheses():
    assert run("0.30**", "(0.03)", parens_hold="p").flags[0].direction == "over"     # p >= .025 > .01
    assert run("0.30", "(0.003)", parens_hold="p").flags[0].direction == "under"     # p <= .0035 < .05

def test_p_and_stars_may_differ_in_tails():       # two-tailed p beside one-tailed stars, or the reverse
    assert run("0.30*", "(0.08)", parens_hold="p").flags == []                          # p >= .075, allowed up to 2 x .05
    assert run("0.30*", "(0.08)", parens_hold="p", tails=1).flags == []
    assert run("0.30*", "(0.08)", parens_hold="p", tails=2).flags[0].direction == "over"
    assert run("0.30*", "(0.12)", parens_hold="p").flags[0].direction == "over"        # p >= .115 > .10
    assert run("0.30", "(0.03)", parens_hold="p").flags == []                           # p <= .035, not below .05 / 2
    assert run("0.30", "(0.03)", parens_hold="p", tails=2).flags == []                  # the printed p may be one-tailed: .05 / 2
    assert run("0.30", "(0.01)", parens_hold="p", tails=2).flags[0].direction == "under"   # p <= .015 < .025
    assert run("0.30", "(0.03)", parens_hold="p", tails=1).flags[0].direction == "under"

def test_wording_rounds_outward():                # |t| >= 2.0243..., and no star needs |t| below 1.95996...
    f, = run("0.42", "(0.20)", tails=2, test_dist="z").flags
    assert "2.02" in f.arithmetic and "1.960" in f.arithmetic and "about" in f.arithmetic

def test_other_inference_not_tested():            # bootstrap, permutation, Bayesian or adjusted tests
    for kind in ("bootstrap", "permutation", "bayesian", "adjusted", "other"):
        r = run("0.03**", "(0.02)", tails=2, inference=kind)
        assert r.flags == [] and r.tested == 0 and r.skipped["inference_other"] == 1
    assert len(run("0.03**", "(0.02)", tails=2, inference="wald").flags) == 1

def test_ancillary_rows_not_tested():             # variance and dispersion terms are starred by other tests
    for row in ("Variance (intercept)", "lnalpha", "Random slope: age"):
        t = tbl("regression", [(row, "M1", Role.COEF, "0.15***"), (row, "M1", Role.PAREN, "(0.10)")],
                star_legend=L, parens_hold="se", tails=2)
        r = check_stars(t, STRICT)
        assert r.flags == [] and r.tested == 0 and r.skipped["ancillary_row"] == 1

def test_se_that_can_only_be_zero_is_skipped():   # a printed -0.00 is not a standard error to divide by
    r = run("0.25", "(-0.00)", tails=2, test_dist="z")
    assert r.flags == [] and r.tested == 0 and r.skipped["missing_cell"] == 1
    assert run("0.25", "(-0.02)", tails=2, test_dist="z").skipped["missing_cell"] == 1

def test_unexplained_convention_skipped():
    r = run("0.03**", "(0.02)", parens_hold=None); assert r.tested == 0 and r.skipped["no_convention"] == 1
    r = run("0.03**", "(0.02)", star_legend={}); assert r.tested == 0 and r.skipped["no_convention"] == 1

def test_plus_marker_for_ten_percent():           # |t| in [1.59, 1.74]; two-tailed .10 needs 1.645
    L10 = {"+": 0.10, **L}
    assert run("0.30+", "(0.18)", tails=2, star_legend=L10).flags == []
    assert run("0.30", "(0.18)", tails=2, test_dist="z", star_legend=L10).flags == []

def test_marker_not_in_legend_skipped():
    r = run("0.30§", "(0.18)", tails=2); assert r.flags == [] and r.skipped["marker_not_in_legend"] == 1

def test_separate_stars_column():
    t = tbl("regression", [("x", "M1", Role.COEF, "0.03"), ("x", "M1", Role.PAREN, "(0.02)"),
                           ("x", "M1", Role.STARS, "**")], star_legend=L, parens_hold="se", tails=2)
    assert len(check_stars(t, STRICT).flags) == 1


def test_all_positive_column_with_unstated_scale_is_not_tested():   # these could be odds ratios: 5.00 with SE 2.00 has z = 4.0 on the log scale
    rows = [("a", "5.00***", "(2.00)"), ("b", "1.50*", "(0.30)"), ("c", "2.20**", "(0.60)")]
    cells = [x for r, c, s in rows for x in ((r, "M1", Role.COEF, c), (r, "M1", Role.PAREN, s))]
    r = check_stars(tbl("regression", cells, star_legend=L, parens_hold="se", tails=2), STRICT)
    assert r.flags == [] and r.tested == 0 and r.skipped["scale_unstated"] == 3
    r = check_stars(tbl("regression", cells, star_legend=L, parens_hold="se", tails=2, coef_scale="linear"), STRICT)
    assert len(r.flags) == 1 and r.tested == 3                       # stated as raw coefficients: 5.00 / 2.00 is at most 2.51

def test_nested_odds_ratio_table_with_unstated_scale_is_not_tested():   # the first model has only two coefficients
    pair = lambda col, rows: [x for r, c, s in rows for x in ((r, col, Role.COEF, c), (r, col, Role.PAREN, s))]
    cells = pair("Model 1", [("Prior arrest", "5.00***", "(2.00)"), ("Constant", "0.20***", "(0.05)")]) + \
            pair("Model 2", [("Prior arrest", "4.60***", "(1.90)"), ("Male", "1.80*", "(0.50)"), ("Age", "0.97**", "(0.01)"), ("Constant", "0.25***", "(0.07)")])
    r = check_stars(tbl("regression", cells, star_legend=L, parens_hold="se", tails=2), STRICT)
    assert r.flags == [] and r.tested == 0 and r.skipped["scale_unstated"] == 6
from table_check.model import CellKey
STEMS = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")
TRIO = (Role.COEF, Role.CI_LOW, Role.CI_HIGH)
def many(cells, **kw):
    params = kw.pop("params", STRICT)
    kw.setdefault("star_legend", L)
    return check_stars(tbl("regression", [("x", "M1", role, raw) for role, raw in cells], **kw), params)
LIN = dict(parens_hold="se", tails=2, coef_scale="linear")
def test_stars_are_compared_with_a_printed_p_beside_a_standard_error():
    # 0.20 / 0.10 can just reach 1.96, so the standard error says nothing; but p = .060 cannot go with a star at .05
    r = many([(Role.COEF, "0.20*"), (Role.PAREN, "(0.10)"), (Role.P, ".060")], **LIN)
    f, = r.flags
    assert f.direction == "over" and CellKey("x", "M1", Role.P) in f.cells and r.tested == 1
    assert many([(Role.COEF, "0.20*"), (Role.PAREN, "(0.10)"), (Role.P, ".040")], **LIN).flags == []
def test_odds_ratios_are_tested_against_a_printed_z():
    OR = dict(parens_hold="se", tails=2, test_dist="z", coef_scale="odds_ratio")
    r = many([(Role.COEF, "1.45*"), (Role.PAREN, "(0.30)"), (Role.T, "1.80")], **OR)      # z of 1.80 cannot earn a star at .05
    f, = r.flags
    assert f.direction == "over" and CellKey("x", "M1", Role.T) in f.cells and r.tested == 1 and r.skipped["transformed_coef"] == 1
    assert many([(Role.COEF, "1.45*"), (Role.PAREN, "(0.30)"), (Role.T, "2.10")], **OR).flags == []
    r = many([(Role.COEF, "1.45*"), (Role.PAREN, "(0.30)")], **OR)
    assert r.flags == [] and r.tested == 0 and r.skipped["transformed_coef"] == 1
def test_one_flag_for_one_coefficient():
    Z = dict(LIN, test_dist="z")
    r = many([(Role.COEF, "0.03***"), (Role.PAREN, "(0.02)"), (Role.T, "1.50"), (Role.P, ".134")], **Z)   # all three relations fail
    f, = r.flags
    assert f.direction == "over" and {k.role for k in f.cells} == {Role.COEF, Role.SE} and r.tested == 1
    r = many([(Role.COEF, "0.50*"), (Role.PAREN, "(0.10)"), (Role.P, ".200")], **Z)   # too few stars for the SE, too many for the p
    f, = r.flags
    assert f.direction == "over" and CellKey("x", "M1", Role.P) in f.cells
def test_wald_chi_square_in_a_statistic_cell_is_not_read_as_t():
    # 0.25 / 0.10 lies in [2.33, 2.69]; 6.25 is its square, a Wald chi-square, and says nothing against one star
    r = many([(Role.COEF, "0.25*"), (Role.PAREN, "(0.10)"), (Role.T, "6.25")], **dict(LIN, test_dist="z"))
    assert r.flags == [] and r.tested == 1 and r.skipped["squared_statistic"] == 1
CI = dict(tails=2, ci_level=0.95, ci_method="wald")
def ci(coef, lo, hi, **kw): return many(list(zip(TRIO, (coef, lo, hi))), **kw)
def test_star_beside_an_interval_that_contains_zero():
    r = ci("0.20*", "-0.02", "0.42", coef_scale="linear", **CI)
    f, = r.flags
    assert f.direction == "over" and f.crosses_line and {k.role for k in f.cells} == set(TRIO) and r.tested == 1
    assert "contains 0" in f.arithmetic and "95%" in f.arithmetic and "cannot all be correct" in f.trace
    assert not any(s in (f.arithmetic + f.trace).lower() for s in STEMS)
    assert ci("0.20*", "0.02", "0.38", coef_scale="linear", **CI).flags == []
    assert ci("0.20*", "0.00", "0.40", coef_scale="linear", **CI).flags == []          # 0.00 may be just above zero
    r = ci("0.20", "-0.02", "0.42", coef_scale="linear", **CI)                          # no star, nothing claimed
    assert r.flags == [] and r.tested == 0 and not r.skipped
def test_star_beside_an_odds_ratio_interval_that_contains_one():
    OR = dict(CI, coef_scale="odds_ratio")
    f, = ci("1.45*", "0.95", "2.21", **OR).flags
    assert f.direction == "over" and "contains 1" in f.arithmetic
    assert ci("1.45*", "1.02", "2.06", **OR).flags == [] and ci("1.45*", "1.00", "2.10", **OR).flags == []
    assert len(ci("1.45*", "0.99", "2.12", **OR).flags) == 1
    r = ci("1.45*", "-0.10", "2.21", **OR); assert r.flags == [] and r.skipped["missing_cell"] == 1                 # no ratio has a limit below zero
    r = ci("3.00*", "0.20", "1.40", **OR); assert r.flags == [] and r.skipped["interval_not_around_estimate"] == 1  # an interval for something else
def test_an_unstated_scale_is_never_read_as_a_ratio():
    def col(label, rows): return check_stars(tbl("regression", [(row, label, role, raw) for row, trio in rows for role, raw in zip(TRIO, trio)], star_legend=L, **CI), STRICT)
    r = col("M1", [("x", ("1.45*", "0.95", "2.21"))])       # read against 0, and 0.95 to 2.21 is not centred on 1.45
    assert r.flags == [] and r.tested == 0 and r.skipped["interval_not_around_estimate"] == 1
    r = col("OR", [("x", ("1.45*", "0.95", "2.21"))])       # the label suggests odds ratios; the notes do not say so
    assert r.flags == [] and r.tested == 0 and r.skipped["scale_unstated"] == 1
    assert len(col("OR", [("x", ("0.20*", "-0.02", "0.42"))]).flags) == 1                 # a column for Oregon: the interval reaches below zero
    r = col("M1", [("a", ("1.45*", "0.95", "2.21")), ("b", ("1.30", "0.80", "2.11")), ("c", ("2.00*", "1.10", "3.64"))])
    assert r.flags == [] and r.tested == 0 and r.skipped["scale_unstated"] == 2           # three positive coefficients and no minus sign
    r = col("M1", [("a", ("0.20*", "-0.02", "0.42")), ("b", ("0.30*", "0.10", "0.50")), ("c", ("0.40*", "0.20", "0.60"))])
    assert len(r.flags) == 1 and r.tested == 1 and r.skipped["scale_unstated"] == 2       # only the interval below zero settles its own scale
def test_interval_relation_needs_a_stated_method_and_level():
    OR = dict(tails=2, ci_level=0.95, coef_scale="odds_ratio")
    r = ci("1.45*", "0.95", "2.21", **OR)
    assert r.flags == [] and r.tested == 0 and r.skipped["ci_method_unstated"] == 1
    assert len(ci("1.45*", "0.95", "2.21", params=strict(assume_wald_ci=True), **OR).flags) == 1
    r = ci("1.45*", "0.95", "2.21", ci_method="bootstrap", **OR); assert r.flags == [] and r.skipped["ci_method_unstated"] == 1
    r = ci("1.45*", "0.95", "2.21", params=strict(assume_wald_ci=True), ci_method="profile", **OR); assert r.flags == [] and r.skipped["ci_method_unstated"] == 1
    r = ci("1.45*", "0.95", "2.21", tails=2, ci_method="wald", coef_scale="odds_ratio"); assert r.flags == [] and r.skipped["no_convention"] == 1
def test_star_must_be_at_least_as_strict_as_the_interval():
    lin = dict(ci_level=0.95, coef_scale="linear")
    r = ci("0.20+", "-0.02", "0.42", star_legend={"+": .10, "*": .05}, tails=2, ci_method="wald", **lin)   # p < .10 says nothing about a 95% interval
    assert r.flags == [] and r.tested == 0 and r.skipped["interval_level"] == 1
    r = ci("0.20*", "-0.02", "0.42", ci_method="wald", **lin)                                               # tails not stated: the star may be one-tailed
    assert r.flags == [] and r.skipped["interval_level"] == 1
    f, = ci("0.20**", "-0.02", "0.42", ci_method="wald", **lin).flags                                       # one-tailed .01 still needs 2.33
    assert not f.crosses_line                                                                               # but one-tailed .05 needs only 1.645
    r = ci("0.20*", "-0.02", "0.42", tails=2, ci_method="t", df={"M1": 10}, **lin)                          # stars may be normal, the interval is t on 10 df
    assert r.flags == [] and r.skipped["interval_level"] == 1
    assert len(ci("0.20*", "-0.02", "0.42", tails=2, ci_method="t", df={"M1": 10}, test_dist="t", **lin).flags) == 1
    r = ci("0.20*", "-0.02", "0.42", tails=2, ci_method="t", **lin); assert r.flags == [] and r.skipped["interval_level"] == 1   # t interval, df unknown
    assert len(ci("0.20*", "-0.02", "0.42", tails=2, ci_method="normal", df={"M1": 10}, test_dist="t", **lin).flags) == 1        # t stars are stricter than a normal interval
def test_interval_and_standard_error_give_one_flag():
    r = many([(Role.COEF, "0.03***"), (Role.PAREN, "(0.02)"), (Role.CI_LOW, "-0.01"), (Role.CI_HIGH, "0.07")], test_dist="z", ci_level=0.95, ci_method="wald", **LIN)
    f, = r.flags
    assert {k.role for k in f.cells} == {Role.COEF, Role.SE} and r.tested == 1
    r = many([(Role.COEF, "0.25*"), (Role.PAREN, "(0.10)"), (Role.CI_LOW, "-0.02"), (Role.CI_HIGH, "0.52")], test_dist="z", ci_level=0.95, ci_method="wald", **LIN)
    f, = r.flags                                                                         # the standard error allows the star; the interval does not
    assert set(TRIO) <= {k.role for k in f.cells} and Role.SE not in {k.role for k in f.cells}
def test_exponentiated_coefficients_are_read_against_one():
    f, = ci("1.45*", "0.95", "2.21", coef_scale="exp", **CI).flags
    assert "contains 1" in f.arithmetic
def test_an_interval_that_just_reaches_the_estimate_is_still_centred():
    # 0.20 may be 0.205; -0.02 to 0.44 may be -0.015 to 0.425, whose middle is 0.205
    assert len(ci("0.20*", "-0.02", "0.44", coef_scale="linear", **CI).flags) == 1
    r = ci("0.20*", "-0.02", "0.45", coef_scale="linear", **CI)
    assert r.flags == [] and r.tested == 0 and r.skipped["interval_not_around_estimate"] == 1
def test_the_trace_says_when_the_method_was_assumed():
    kw = dict(tails=2, ci_level=0.95, coef_scale="linear")
    f, = ci("0.20*", "-0.02", "0.42", params=strict(assume_wald_ci=True), **kw).flags
    assert "the method is not stated; the protocol reads it as Wald" in f.trace
    f, = ci("0.20*", "-0.02", "0.42", ci_method="wald", **kw).flags
    assert "not stated" not in f.trace
def test_known_limit_a_chi_square_in_a_ratio_table_is_read_as_z():
    # With odds ratios the standard-error relation is not tested, so a Wald chi-square (the square of z) cannot be
    # told from z. Read as z it is too large, so it can never look like too many stars; it can look like too few,
    # and those flags are set aside.
    OR = dict(parens_hold="se", tails=2, test_dist="z", coef_scale="odds_ratio")
    for coef, chi in (("1.45", "3.24"), ("1.45*", "4.84"), ("1.45**", "7.29")):      # z = 1.80, 2.20 and 2.70, each starred correctly
        f, = many([(Role.COEF, coef), (Role.PAREN, "(0.30)"), (Role.T, chi)], **OR).flags
        assert f.direction == "under"
    assert many([(Role.COEF, "1.45***"), (Role.PAREN, "(0.30)"), (Role.T, "12.25")], **OR).flags == []   # z = 3.50

def test_lookalike_star_in_a_cell_is_the_legend_mark():
    r = run("0.25∗", "(0.10)", tails=2, star_legend={"*": 0.05})
    assert r.tested == 1 and r.skipped["marker_not_in_legend"] == 0 and r.flags == []

def test_lookalike_star_in_a_stars_cell_is_the_legend_mark():
    t = tbl("regression", [("x", "M1", Role.COEF, "0.03"), ("x", "M1", Role.PAREN, "(0.02)"),
                           ("x", "M1", Role.STARS, "∗∗")], star_legend=L, parens_hold="se", tails=2)
    r = check_stars(t, STRICT)
    assert r.skipped["marker_not_in_legend"] == 0 and len(r.flags) == 1

def test_end_to_end_lookalike_legend_runs_the_star_check():
    from table_check.model import table_from_dict
    d = {"paper_id": "P", "table_id": "T", "kind": "regression", "sum_groups": [],
         "cells": [["x", "M1", "coef", "0.25∗"], ["x", "M1", "paren", "(0.10)"]],
         "notes": {"quote": "q", "star_legend": {"∗": 0.05}, "parens_hold": "se", "tails": 2}}
    r = check_stars(table_from_dict(d), STRICT)
    assert r.tested == 1 and r.skipped["marker_not_in_legend"] == 0

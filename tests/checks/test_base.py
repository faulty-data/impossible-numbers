# tests/checks/test_base.py
import math, pytest
from fractions import Fraction as F
from table_check.parse import Interval
from table_check.model import TableNotes, CellKey, Role
from table_check.params import Params
from table_check.checks.base import *

I = lambda a, b: Interval(F(a), F(b))

def test_ratio_bounds():
    assert abs_ratio_bounds(I("0.025", "0.035"), I("0.015", "0.025")) == pytest.approx((1.0, 2.3333333))
    assert abs_ratio_bounds(I("-0.005", "0.005"), I("0.005", "0.015")) == pytest.approx((0.0, 1.0))
    assert abs_ratio_bounds(I("-0.255", "-0.245"), I("0.095", "0.105")) == pytest.approx((2.3333333, 2.6842105))
    assert abs_ratio_bounds(I("0.005", "0.015"), I("-0.005", "0.005"))[1] == math.inf

def test_crit_and_p():
    assert crit(0.05, 2, math.inf) == pytest.approx(1.959964, abs=1e-6)
    assert crit(0.05, 1, math.inf) == pytest.approx(1.644854, abs=1e-6)
    assert crit(0.01, 2, math.inf) == pytest.approx(2.575829, abs=1e-6)
    assert crit(0.05, 2, 10) == pytest.approx(2.228139, abs=1e-6)
    assert p_from_t(2.0, 2, math.inf) == pytest.approx(0.045500, abs=1e-6)
    assert p_from_t(2.0, 2, 20) == pytest.approx(0.059266, abs=1e-6)
    assert p_from_t(2.0, 1, math.inf) == pytest.approx(0.022750, abs=1e-6)

@pytest.mark.parametrize("kw,expected", [
    (dict(test_dist="z"), Readings(1, 2, math.inf, math.inf)),
    (dict(test_dist="t", df={"*": 10}, tails=2), Readings(2, 2, 10, 10)),
    (dict(test_dist="t"), Readings(1, 2, math.inf, None)),
    (dict(df={"M1": 30}), Readings(1, 2, math.inf, 30)),
    (dict(tails=1), Readings(1, 1, math.inf, None)),
])
def test_readings(kw, expected):
    assert readings(TableNotes(**kw), "M1") == expected

_TRANSFORMED_LABELS = ["Model 1 (OR)", "Odds ratios", "Exp(B)", "β", "Standardized", "AOR", "aOR", "ORs", "aHR", "IRR",
    "RR", "RRR", "SHR", "Betas", "Std. coef.", "Std. Est.", "Std. b", "Stand. coef.", "Odds-ratio", "Hazard ratios",
    "Rate ratio", "Incidence rate ratios", "Relative risk", "Marginal effects", "AME", "dy/dx", "exp(coef)", "Exp b",
    "e^b", "ß", "Semi-standardized", "% change in odds", "Odds", "OR [95% CI]", "Model 2: aOR (SE)",
    "Exponentiated coefficients", "Percent change", "Std. Beta", "Standardised b", "Elasticity"]
_RAW_LABELS = ["Model 1", "Work or school", "Unstandardized b", "Unstandardised coefficients", "Non-standardized",
    "Std. Err.", "Std. Error", "Std. Dev.", "Log odds", "Log-odds", "b", "B", "Coef.", "b (SE)", "Estimate", "OLS",
    "Probit", "Logit", "PROBIT", "FOR", "HRS", "Expected", "NAME", "Name", "Women", "Full model", "Model 2",
    "Experience", "Arrests", "ARRESTS", "Prior record", "Rate", "Risk score", "Ratio of men", "SE", "t", "Unstd. b",
    "M1"]

@pytest.mark.parametrize("label,expected",
    [(s, True) for s in _TRANSFORMED_LABELS] + [(s, False) for s in _RAW_LABELS])
def test_is_transformed_by_header(label, expected):
    assert is_transformed(TableNotes(), label) is expected

def test_matching_label_beats_a_linear_note():
    assert is_transformed(TableNotes(coef_scale="linear"), "AOR") is True
    assert is_transformed(TableNotes(coef_scale="linear"), "Model 1") is False

def test_significance_line():
    assert significance_line(TableNotes(star_legend={"*": .05, "**": .01}), Params()) == 0.05
    assert significance_line(TableNotes(star_legend={"+": .10}), Params()) is None
    assert significance_line(TableNotes(significance_line=0.10), Params()) == 0.10

def test_flag_id_stable_and_direction_sensitive():
    k = (CellKey("x", "M1", Role.COEF),)
    a = Flag(CheckType.STARS, "P1", "T1", k, "a", "t", "over")
    assert a.flag_id == Flag(CheckType.STARS, "P1", "T1", k, "other", "text", "over").flag_id
    assert len(a.flag_id) == 16 and a.flag_id != Flag(CheckType.STARS, "P1", "T1", k, "a", "t", "under").flag_id

_ANCILLARY_ROWS = ["Variance (intercept)", "Level-2 variance", "Intercept variance", "Random intercept", "Random effects",
    "Random slope: age", "sd(_cons)", "var(Residual)", "SD (intercept)", "Std. dev. of random intercept", "Residual",
    "ICC", "Intraclass correlation", "σ²", "τ00", "tau00", "Tau", "sigma_u", "Sigma", "rho", "Rho", "athrho", "lnsigma",
    "lnsig2u", "theta", "Lambda", "λ", "alpha", "Alpha", "lnalpha", "/lnalpha", "ln(alpha)", "Overdispersion",
    "Dispersion parameter (α)", "cut1", "/cut2", "Cut point 1", "Cutpoint 3", "Threshold 1", "Thresholds",
    "Scale parameter", "Shape parameter", "R²", "R2", "Adjusted R²", "R-squared", "Pseudo R2", "Nagelkerke R²",
    "Log likelihood", "Log pseudolikelihood", "-2 Log likelihood", "-2LL", "AIC", "BIC", "Chi-square",
    "Model chi-square", "chi2", "χ²", "Wald χ²", "LR test", "LR chi2", "F", "F-statistic", "N", "N (persons)",
    "Observations", "Number of observations", "Sample size", "df"]
_COEF_ROWS = ["Age", "Male", "Female", "Black", "Hispanic", "Prior arrests", "Number of prior arrests",
    "Self-control scale", "Low self-control", "Peer deviance", "Deviance", "Number of children", "Children",
    "Has children", "Residential stability", "Residential instability", "Concentrated disadvantage",
    "Violent crime rate", "Alcohol use", "Parental supervision", "Random drug testing", "Rhode Island",
    "Family structure", "Frequency of offending", "Friends' delinquency", "Northeast", "Nonwhite", "Constant",
    "Intercept", "Cut school", "Cut-off score", "Poverty threshold", "Education (years)", "Married", "Employed",
    "Urban", "South", "Sentence length (ln)", "Prior incarceration", "Gang member", "Strain",
    "Self-control x Opportunity", "Time", "Wave 2", "Collective efficacy", "Police contact", "Arrested",
    "Age squared", "Income (log)", "Inverse Mills ratio", "Lagged crime rate", "Residualized change", "Sdq score",
    "Alphabet knowledge", "Thetford", "Taught", "Scale of offending", "Shape of trajectory", "Variety score",
    "Varied offending", "Fear of crime", "Neighborhood disorder", "x", "y", "Treatment", "Treatment x Time"]

@pytest.mark.parametrize("label,expected",
    [(s, True) for s in _ANCILLARY_ROWS] + [(s, False) for s in _COEF_ROWS])
def test_is_ancillary_row(label, expected):
    assert is_ancillary_row(label) is expected

@pytest.mark.parametrize("label,expected", [("Indirect effect", True), ("Indirect effects", True),
    ("Indirect effect via anger", True), ("Total indirect effect", True), ("Total indirect", True),
    ("Specific indirect: strain to anger", True), ("Mediated effect", True), ("Bootstrap SE", True),
    ("Indirect victimization", False), ("Direct effect", False), ("Total effect", False),
    ("Mediator: anger", False), ("Indirect exposure to violence", False)])
def test_indirect_effect_rows_are_ancillary(label, expected):
    assert is_ancillary_row(label) is expected

def test_bounds_round_outward():
    assert fmt_bound(2.3333333, upper=True) == "2.34" and fmt_bound(2.3333333, upper=False) == "2.33"
    assert fmt_bound(2.0, upper=True) == "2.00" and fmt_bound(2.0, upper=False) == "2.00"
    assert fmt_bound(0.004, upper=True, digits=3) == "0.004"      # no drift from binary floats
    assert fmt_bound(0.3 / 0.1, upper=True) == "3.00"
    assert fmt_bound(math.inf, upper=True) == "infinity"

def test_pair_keeps_the_printed_order():
    assert fmt_pair(2.3333333, 2.5758293, True) == ("2.34", "2.576")
    assert fmt_pair(2.0243902, 1.9599640, False) == ("2.02", "1.960")
    assert fmt_pair(2.5712, 2.5758293, True) == ("2.572", "2.5758")       # 2.58 would not sit below 2.576
    assert fmt_pair(1.9601, 1.9599640, False) == ("1.9601", "1.95996")


def test_shared_wording_helpers():
    assert exact(F(1, 8)) == "0.125" and exact(F(-5, 2)) == "-2.5" and exact(F(3)) == "3"
    assert iv_text(Interval(F("0.025"), F("0.035"))) == "[0.025, 0.035]"
    assert tails_text(2) == "two-tailed" and tails_text(1) == "one-tailed"
    assert dist_text(math.inf) == "normal distribution" and dist_text(10) == "t distribution with 10 degrees of freedom"
    assert apart(2.6842105, F("3.095"), True) == "2.69" and apart(2.3333333, F("1.905"), False) == "2.33"
    assert apart(2.6842105, F("2.685"), True) == "2.6843"        # decimals are added until it sits below 2.685
    assert CLOSING == "As printed, these numbers cannot all be correct." and IMPUTED == "imputed"


def test_scale_doubtful():
    from tests.builders import tbl
    pos = lambda n, **kw: tbl("regression", [(f"x{i}", "M1", Role.COEF, "1.20") for i in range(n)], **kw)
    assert scale_doubtful(pos(3), "M1") and not scale_doubtful(pos(2), "M1")
    assert not scale_doubtful(pos(3, coef_scale="linear"), "M1")
    mixed = tbl("regression", [("a", "M1", Role.COEF, "1.20"), ("b", "M1", Role.COEF, "-0.40"), ("c", "M1", Role.COEF, "0.90")])
    assert not scale_doubtful(mixed, "M1")
    zero = tbl("regression", [("a", "M1", Role.COEF, "1.20"), ("b", "M1", Role.COEF, "0.00"), ("c", "M1", Role.COEF, "0.90")])
    assert not scale_doubtful(zero, "M1")                     # 0.00 may be below zero before rounding
    aux = tbl("regression", [("a", "M1", Role.COEF, "1.20"), ("b", "M1", Role.COEF, "0.90"), ("lnalpha", "M1", Role.COEF, "0.30"), ("c", "M1", Role.COEF, "—")])
    assert not scale_doubtful(aux, "M1")                      # only two ordinary, readable coefficients
    assert not scale_doubtful(pos(3), "M2")                   # another column
    assert SCALE_UNSTATED in CONVENTION_REASONS

def test_scale_doubt_is_table_wide():
    from tests.builders import tbl
    C = lambda r, c, v: (r, c, Role.COEF, v)
    nested = tbl("regression", [C("a", "M1", "5.00"), C("Constant", "M1", "0.20"), C("a", "M2", "4.60"), C("b", "M2", "1.80"), C("c", "M2", "0.97"), C("Constant", "M2", "0.25")])
    assert scale_doubtful(nested, "M1") and scale_doubtful(nested, "M2")       # no minus sign anywhere: these could all be odds ratios
    singles = tbl("regression", [C("a", "M1", "5.00"), C("b", "M2", "1.80"), C("c", "M3", "3.10")])
    assert scale_doubtful(singles, "M1")                                       # three one-predictor models
    linear = tbl("regression", [C("a", "M1", "0.50"), C("Constant", "M1", "1.20"), C("a", "M2", "0.48"), C("b", "M2", "-0.30"), C("Constant", "M2", "1.10")])
    assert not scale_doubtful(linear, "M1") and not scale_doubtful(linear, "M2")    # one negative coefficient settles it for the table
    mixed = tbl("regression", [C("a", "M1", "-0.50"), C("b", "M1", "0.20"), C("a", "M2", "4.60"), C("b", "M2", "1.80"), C("c", "M2", "0.97")])
    assert not scale_doubtful(mixed, "M1") and scale_doubtful(mixed, "M2")     # the column rule still holds on its own
    zero = tbl("regression", [C("a", "M1", "5.00"), C("b", "M1", "1.80"), C("c", "M1", "3.10"), C("d", "M1", "0.00")])
    assert scale_doubtful(zero, "M1")                                          # 0.00 may be a tiny odds ratio: it neither counts nor settles the scale
    tiny_neg = tbl("regression", [C("a", "M1", "5.00"), C("b", "M1", "1.80"), C("c", "M1", "3.10"), C("d", "M1", "-0.00")])
    assert not scale_doubtful(tiny_neg, "M1")                                  # a printed minus sign cannot belong to an odds ratio
    assert not scale_doubtful(tbl("regression", [C("a", "M1", "5.00"), C("b", "M2", "1.80")]), "M1")     # two coefficients in all: too few to doubt
    assert not scale_doubtful(tbl("regression", [C("a", "M1", "5.00"), C("b", "M2", "1.80"), C("c", "M3", "3.10")], coef_scale="linear"), "M1")
def test_interval_reasons():
    assert INTERVAL_LEVEL == "interval_level" and INTERVAL_ELSEWHERE == "interval_not_around_estimate"
    assert not {INTERVAL_LEVEL, INTERVAL_ELSEWHERE} & CONVENTION_REASONS

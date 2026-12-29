# tests/checks/test_test_stats.py
from table_check.model import Role
from table_check.params import Params
from table_check.checks.test_stats import check_test_stats
from tests.builders import tbl, STRICT, strict

def t(extra, **kw):   # coefficient 0.25, SE 0.10: |t| in [2.33, 2.68]
    cells = [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.PAREN, "(0.10)")]
    cells += [("x", "M1", role, raw) for role, raw in extra]
    kw.setdefault("parens_hold", "se")
    return check_test_stats(tbl("regression", cells, **kw), STRICT)

def test_printed_t_consistent():   assert t([(Role.T, "2.50")]).flags == []
def test_printed_t_negative_ok():  assert t([(Role.T, "−2.50")]).flags == []
def test_printed_t_inconsistent(): assert len(t([(Role.T, "3.10")]).flags) == 1

def test_p_too_small_two_tailed():   # smallest possible p = 0.0073 > .001
    assert t([(Role.P, "<.001")], tails=2).flags[0].direction == "over"
def test_p_too_small_tails_unstated():   # one-tailed smallest p = 0.0036 > .001
    assert len(t([(Role.P, "<.001")]).flags) == 1
def test_p_consistent():               # [.005, .015] meets [.0073, .0196]
    assert t([(Role.P, ".01")], tails=2, test_dist="z").flags == []
def test_p_too_large_with_z():         # largest possible p = 0.0196 < .025
    assert t([(Role.P, ".03")], tails=2, test_dist="z").flags[0].direction == "under"
def test_p_too_large_but_small_df_allows():   # t(10): largest p = 0.0418
    assert t([(Role.P, ".03")], tails=2, test_dist="t", df={"*": 10}).flags == []
def test_p_too_large_untestable_without_distribution():
    r = t([(Role.P, ".03")], tails=2); assert r.flags == [] and r.skipped["dist_unknown_under"] == 1

def test_t_and_p_without_se():         # |t| in [2.095, 2.105]: p >= 0.035 > .001
    tb = tbl("regression", [("x", "M1", Role.T, "2.10"), ("x", "M1", Role.P, "<.001")], tails=2)
    assert len(check_test_stats(tb, STRICT).flags) == 1

CI = dict(ci_level=0.95, ci_method="wald", tails=2)
def ci(lo, hi, **kw): return t([(Role.CI_LOW, lo), (Role.CI_HIGH, hi)], **{**CI, **kw})
def test_ci_consistent():   assert ci("0.05", "0.45").flags == []          # ratio [1.86, 2.16] holds 1.96
def test_ci_too_narrow():   assert len(ci("0.15", "0.35").flags) == 1      # ratio <= 1.11 < 1.96
def test_ci_too_wide_with_z(): assert len(ci("-0.05", "0.55", test_dist="z").flags) == 1   # ratio >= 2.81
def test_ci_too_wide_untestable_without_df(): assert ci("-0.05", "0.55").flags == []
def test_ci_off_centre():   assert len(ci("0.10", "0.50").flags) == 1      # midpoint [.295, .305] vs [.245, .255]
def test_ci_flag_directions():
    assert ci("0.15", "0.35").flags[0].direction == "over"                       # too narrow
    assert ci("-0.05", "0.55", test_dist="z").flags[0].direction == "under"      # too wide
    assert ci("0.10", "0.50").flags[0].direction is None                         # off centre

def test_printed_t_direction():        # computed |t| in [2.33, 2.68]
    assert t([(Role.T, "3.10")]).flags[0].direction == "over"
    assert t([(Role.T, "1.90")]).flags[0].direction == "under"

def test_wald_statistic_is_not_a_t():  # 6.25 is the square of 2.5: a Wald chi-square or an F
    r = t([(Role.T, "6.25")]); assert r.flags == [] and r.skipped["squared_statistic"] == 1
    r = t([(Role.T, "6.25"), (Role.P, ".01")], tails=2, test_dist="z")   # p is judged against 0.25 / 0.10, not against 6.25
    assert r.flags == [] and r.skipped["squared_statistic"] == 1

def _one(row, paren, extra, **kw):
    cells = [(row, "M1", Role.COEF, "0.25"), (row, "M1", Role.PAREN, paren)] + [(row, "M1", role, raw) for role, raw in extra]
    kw.setdefault("parens_hold", "se")
    return check_test_stats(tbl("regression", cells, **kw), STRICT)

def test_ancillary_rows_not_tested():  # variance and dispersion terms are tested in other ways
    r = _one("lnalpha", "(0.10)", [(Role.T, "3.10")])
    assert r.flags == [] and r.tested == 0 and r.skipped["ancillary_row"] == 1

def test_other_inference_not_tested():
    r = _one("x", "(0.10)", [(Role.T, "3.10")], inference="bootstrap")
    assert r.flags == [] and r.tested == 0 and r.skipped["inference_other"] == 1
    assert len(_one("x", "(0.10)", [(Role.T, "3.10")], inference="wald").flags) == 1

def test_se_that_can_only_be_zero_is_skipped():
    r = _one("x", "(-0.00)", [(Role.T, "3.10")])
    assert r.flags == [] and r.skipped["missing_cell"] == 1

def test_wording_is_exactly_true():    # the printed 3.10 is at least 3.095; the numbers allow at most 2.6842...
    f, = t([(Role.T, "3.10")]).flags
    assert "3.095" in f.arithmetic and "2.69" in f.arithmetic and "2.68 " not in f.arithmetic

def test_ci_method_unstated_skipped():
    r = t([(Role.CI_LOW, "0.15"), (Role.CI_HIGH, "0.35")], ci_level=0.95)
    assert r.flags == [] and r.skipped["ci_method_unstated"] == 1
def test_ci_odds_ratio_skipped():
    assert ci("0.15", "0.35", coef_scale="odds_ratio").skipped["transformed_coef"] == 1


def test_all_positive_column_with_unstated_scale_is_not_tested():
    cells = [(r, "M1", role, raw) for r, c in (("a", "5.00"), ("b", "1.50"), ("c", "2.20"))
             for role, raw in ((Role.COEF, c), (Role.PAREN, "(0.50)"), (Role.T, "1.00"))]
    r = check_test_stats(tbl("regression", cells, parens_hold="se"), STRICT)
    assert r.flags == [] and r.tested == 0 and r.skipped["scale_unstated"] == 3
    assert len(check_test_stats(tbl("regression", cells, parens_hold="se", coef_scale="linear"), STRICT).flags) == 3
def test_unstated_interval_method_is_read_as_wald_only_when_the_protocol_says_so():
    cells = [("x", "M1", Role.COEF, "0.50"), ("x", "M1", Role.PAREN, "(0.10)"), ("x", "M1", Role.CI_LOW, "0.30"), ("x", "M1", Role.CI_HIGH, "0.70")]
    t = tbl("regression", cells, parens_hold="se", ci_level=0.95, test_dist="z", coef_scale="linear")
    r = check_test_stats(t, STRICT)
    assert r.tested == 0 and r.skipped["ci_method_unstated"] == 1
    r = check_test_stats(t, strict(assume_wald_ci=True))
    assert r.tested == 1 and r.flags == [] and r.skipped.get("ci_method_unstated", 0) == 0

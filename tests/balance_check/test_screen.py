import pytest

from balance_check import BalanceDesign, BalanceParams, screen_table
from table_check.card import FORBIDDEN
from table_check.model import Cell, Role, TableNotes

from .helpers import baseline

RCT = BalanceDesign(randomized=True, unit="individual", allocation="simple")
ARMS = {"Control": 100, "Treatment": 100}


def _honest_cont():
    return [
        ("Age, years", [("45.2", "10.1"), ("46.0", "9.8")]),
        ("Height, cm", [("170.3", "8.2"), ("169.1", "8.0")]),
        ("Score", [("22.4", "5.1"), ("21.8", "5.6")]),
        ("Income", [("31.5", "12.0"), ("33.9", "11.2")]),
    ]


def test_honest_table_is_screened_without_a_hit():
    r = screen_table(baseline(ARMS, cont=_honest_cont(), binary=[("Smoker", [30, 34])]), RCT)
    assert r.status == "screened"
    assert r.k == 5
    assert r.hits == []


def test_male_female_rows_are_one_variable():
    t = baseline(ARMS, cont=_honest_cont(), binary=[("Male", [48, 52]), ("Female", [52, 48])])
    r = screen_table(t, RCT)
    assert r.k == 5
    assert ("Female", "same variable as Male") in r.dropped


def test_kg_and_lb_rows_are_one_variable():
    cont = _honest_cont() + [("Weight, kg", [("70.0", "10.0"), ("72.0", "11.0")]),
                             ("Weight, lb", [("154.3", "22.0"), ("158.7", "24.3")])]
    r = screen_table(baseline(ARMS, cont=cont), RCT)
    assert r.k == 5
    assert ("Weight, lb", "same variable as Weight, kg") in r.dropped


def test_named_stratification_factor_is_not_tested():
    d = BalanceDesign(randomized=True, unit="individual", allocation="stratified",
                      stratified_on=("Age, years",))
    r = screen_table(baseline(ARMS, cont=_honest_cont()), d)
    assert r.k == 3
    assert ("Age, years", "allocation stratified on it") in r.skipped
    assert "too_alike" in r.directions


def test_stratified_without_factors_turns_off_too_alike():
    d = BalanceDesign(randomized=True, unit="individual", allocation="minimized")
    r = screen_table(baseline(ARMS, cont=_honest_cont()), d)
    assert "too_alike" not in r.directions
    assert {"too_unalike", "one_far_out"} <= r.directions


def test_cluster_allocation_tests_only_too_alike():
    d = BalanceDesign(randomized=True, unit="cluster", allocation="simple")
    r = screen_table(baseline(ARMS, cont=_honest_cont()), d)
    assert r.directions == {"too_alike"}


@pytest.mark.parametrize("design,reason", [
    (BalanceDesign(randomized=False), "not randomized"),
    (BalanceDesign(randomized=None), "randomization not stated"),
    (BalanceDesign(randomized=True, unit="crossover"), "crossover"),
])
def test_studies_not_screened(design, reason):
    r = screen_table(baseline(ARMS, cont=_honest_cont()), design)
    assert r.status == "skipped" and r.skip_reason == reason


def test_median_row_and_weighted_table_are_skipped():
    cont = _honest_cont() + [("Days in hospital, median (IQR)", [("4", "3"), ("5", "3")])]
    r = screen_table(baseline(ARMS, cont=cont), RCT)
    assert ("Days in hospital, median (IQR)", "not a mean") in r.skipped
    r = screen_table(baseline(ARMS, cont=_honest_cont(), notes=TableNotes(weighted=True)), RCT)
    assert r.status == "skipped" and r.skip_reason == "weighted or imputed"


def test_se_labelled_spread_is_converted_to_sd():
    # SE 1.0 with n 100 is SD 10: means 50.0 vs 50.8 give the ordinary p of 0.572
    cont = [("Age, mean (SE)", [("50.0", "1.0"), ("50.8", "1.0")])]
    r = screen_table(baseline(ARMS, cont=cont), RCT)
    (v,) = r.variables
    assert v.u == pytest.approx(0.572, abs=0.01)


def test_total_and_p_value_columns_are_not_arms():
    extra = [Cell("Age, years", "Total", Role.MEAN, "45.6"), Cell("Age, years", "Total", Role.SD, "9.9"),
             Cell("Age, years", "", Role.P, "0.57")]
    r = screen_table(baseline(ARMS, cont=_honest_cont(), extra=extra, total=True), RCT)
    assert r.arms == ("Control", "Treatment")


def test_percent_only_row_used_when_count_is_unique():
    extra = [Cell("Smoker", "Control", Role.PERCENT, "30.0"), Cell("Smoker", "Treatment", Role.PERCENT, "34.0")]
    r = screen_table(baseline(ARMS, cont=_honest_cont(), extra=extra), RCT)
    assert r.k == 5


def _copied():
    rows = []
    for i in range(12):
        m = 20 + 3 * i
        rows.append((f"V{i}", [(f"{m:.1f}", "5.0"), (f"{m + 0.1 * ((-1) ** i) * (i % 2):.1f}", "5.1")]))
    return rows


def test_copied_arms_are_a_strong_too_alike_hit():
    r = screen_table(baseline({"A": 200, "B": 200}, cont=_copied()), RCT)
    kinds = {h.kind: h for h in r.hits}
    assert "too_alike" in kinds and kinds["too_alike"].strong


def test_arms_one_se_apart_on_every_variable_are_too_unalike():
    # SD 5, n 100 each: SE of the difference 0.707; difference 1.5 is about 2.1 SE
    rows = [(f"V{i}", [(f"{20 + i:.1f}", "5.0"), (f"{21.5 + i:.1f}", "5.0")]) for i in range(10)]
    r = screen_table(baseline(ARMS, cont=rows), RCT)
    assert "too_unalike" in {h.kind for h in r.hits}


def test_one_mean_times_ten_is_one_far_out():
    cont = _honest_cont() + [("Creatinine", [("0.90", "0.20"), ("9.00", "0.20")])]
    r = screen_table(baseline(ARMS, cont=cont), RCT)
    far = [h for h in r.hits if h.kind == "one_far_out"]
    assert far and far[0].row == "Creatinine"


def test_hit_against_rounding_and_if_se_fields():
    r = screen_table(baseline({"A": 200, "B": 200}, cont=_copied()), RCT)
    h = next(h for h in r.hits if h.kind == "too_alike")
    assert isinstance(h.holds_against_rounding, bool)
    assert h.normal_if_se is None
    assert "allocation unstated" not in h.caveats


def test_too_unalike_from_standard_errors_printed_as_sds_is_marked():
    # spreads 0.5 with n 100 look like SEs of an SD of 5: as SDs, 0.3 apart is about 4 SE
    rows = [(f"V{i}", [(f"{20 + i:.2f}", "0.50"), (f"{20.3 + i:.2f}", "0.50")]) for i in range(10)]
    r = screen_table(baseline(ARMS, cont=rows), RCT)
    h = next(h for h in r.hits if h.kind == "too_unalike")
    assert h.normal_if_se is True


def test_unstated_allocation_is_screened_with_a_caveat():
    d = BalanceDesign(randomized=True, unit=None, allocation=None)
    r = screen_table(baseline({"A": 200, "B": 200}, cont=_copied()), d)
    h = next(h for h in r.hits if h.kind == "too_alike")
    assert "allocation unstated" in h.caveats


def test_no_banned_words_in_hit_text():
    r = screen_table(baseline({"A": 200, "B": 200}, cont=_copied()), RCT)
    assert r.hits
    for h in r.hits:
        assert not any(s in h.text.lower() for s in FORBIDDEN)
        assert "under random allocation" in h.text


def test_params_reject_bad_values():
    with pytest.raises(ValueError):
        BalanceParams(alpha=0)
    with pytest.raises(ValueError):
        BalanceParams(lam=0.5)


def test_one_in_wording_is_exactly_true():
    from balance_check.screen import _one_in
    assert _one_in(0.00037) == "1 in 2,000"
    assert _one_in(0.001) == "1 in 900"
    assert _one_in(0.0) == "1 in 10,000,000,000"
    assert _one_in(1e-320) == "1 in 10,000,000,000"


def test_stratification_factor_in_a_category_group_or_as_a_complement_is_not_tested():
    from table_check.model import CellKey, SumGroup
    d = BalanceDesign(randomized=True, unit="individual", allocation="stratified",
                      stratified_on=("Male",))
    # as two complementary rows
    t = baseline(ARMS, cont=_honest_cont(), binary=[("Male", [48, 52]), ("Female", [52, 48])])
    r = screen_table(t, d)
    assert r.k == 4
    assert ("Male", "allocation stratified on it") in r.skipped
    assert ("Female", "allocation stratified on it") in r.skipped
    # the complement listed first
    t = baseline(ARMS, cont=_honest_cont(), binary=[("Female", [52, 48]), ("Male", [48, 52])])
    assert screen_table(t, d).k == 4
    # as a grouped category variable
    sums = [SumGroup((CellKey("Male", a, Role.COUNT), CellKey("Female", a, Role.COUNT)),
                     CellKey("N", a, Role.N), exhaustive=True) for a in ARMS]
    t = baseline(ARMS, cont=_honest_cont(), binary=[("Male", [48, 52]), ("Female", [52, 48])], sums=sums)
    r = screen_table(t, d)
    assert r.k == 4
    assert ("Male / Female", "allocation stratified on it") in r.skipped


def test_zero_or_negative_sizes_do_not_crash():
    for bad in ("0", "-5"):
        t = baseline({"A": 100, "B": 100}, cont=_honest_cont())
        cells = tuple(Cell(c.row_label, c.col_label, c.role, bad) if (c.row_label, c.col_label) == ("N", "B")
                      else c for c in t.cells)
        from dataclasses import replace
        r = screen_table(replace(t, cells=cells), RCT)
        assert r.status == "skipped" and r.skip_reason == "fewer than two arms"
        assert ("B", "column with no group size") in r.skipped


def test_unnamed_total_close_to_the_sum_is_not_an_arm():
    extra = [Cell("N", "Everyone", Role.N, "195")]
    for label, vals in _honest_cont():
        extra += [Cell(label, "Everyone", Role.MEAN, vals[0][0]), Cell(label, "Everyone", Role.SD, vals[0][1])]
    r = screen_table(baseline(ARMS, cont=_honest_cont(), extra=extra), RCT)
    assert r.arms == ("Control", "Treatment")
    assert ("Everyone", "total column") in r.skipped


def test_identical_rows_are_not_merged():
    cont = _honest_cont() + [("Score copy", [("22.4", "5.1"), ("21.8", "5.6")])]
    assert screen_table(baseline(ARMS, cont=cont), RCT).k == 5


def test_hit_text_names_the_row_by_number_not_its_label():
    cont = _honest_cont() + [("Intention-to-treat creatinine", [("0.90", "0.20"), ("9.00", "0.20")])]
    r = screen_table(baseline(ARMS, cont=cont), RCT)
    far = next(h for h in r.hits if h.kind == "one_far_out")
    assert far.row == "Intention-to-treat creatinine"
    assert "table row" in far.text
    assert not any(s in far.text.lower() for s in FORBIDDEN)


def test_constant_yes_no_row_is_skipped():
    r = screen_table(baseline(ARMS, cont=_honest_cont(), binary=[("Adult", [100, 100])]), RCT)
    assert ("Adult", "constant in every arm") in r.skipped


def test_row_identical_to_a_stratification_factor_is_not_tested():
    d = BalanceDesign(randomized=True, unit="individual", allocation="stratified",
                      stratified_on=("Site 1",))
    t = baseline(ARMS, cont=_honest_cont(), binary=[("Site 1", [40, 41]), ("Urban", [40, 41])])
    r = screen_table(t, d)
    assert r.k == 4
    assert ("Urban", "allocation stratified on it") in r.skipped
    # without stratification, identical rows stay two variables
    assert screen_table(t, RCT).k == 6

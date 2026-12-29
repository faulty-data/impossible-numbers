# tests/checks/test_possible_values.py
"""Rules A, B and C of design note possible-values."""
from dataclasses import replace

from table_check.card import FORBIDDEN
from table_check.checks.base import CLOSING, LOOSENED, CheckType
from table_check.checks.binary_sd import check_binary_sd
from table_check.checks.counts import check_counts
from table_check.checks.grim import check_grim
from table_check.model import CellKey, Role
from table_check.params import STRICT_1_2_1, Params
from tests.builders import STRICT, strict, tbl

P = Params()
EXACT_N = replace(P, missing_allowance=0.0)


def test_the_switches_are_on_by_default_and_off_in_1_2_1():
    for name in ("sd_against_printed_range", "percent_of_whole_people", "percent_n_from_column_head",
                 "sd_of_whole_numbers"):
        assert getattr(P, name) is True and STRICT_1_2_1[name] is False
    assert list(LOOSENED)[-2:] == ["percent_alone_by_column", "percent_n_from_column_head"]
    assert not any(stem in text.lower() for text in LOOSENED.values() for stem in FORBIDDEN)


# Rule A ---------------------------------------------------------------------------------------

def rng(mean, sd, mn, mx, n=None, row="Trust in police", col="All", params=P, **kw):
    cells = [(row, col, Role.MEAN, mean), (row, col, Role.SD, sd)]
    if mn is not None: cells.append((row, col, Role.MIN, mn))
    if mx is not None: cells.append((row, col, Role.MAX, mx))
    if n: cells.append((row, col, Role.N, n))
    return check_binary_sd(tbl("descriptive", cells, **kw), params)


def test_a_sd_too_large_for_the_printed_range():           # [0.5, 5.5], n assumed 30: limit 2.5349...
    r = rng("3.20", "2.60", "1", "5")
    f, = r.flags
    assert r.tested == 1 and f.check == CheckType.BINARY_SD and f.direction == "over"
    assert f.loosened == ("binary_unknown_n",)
    assert "between 0.5 and 5.5" in f.arithmetic and "is at most 2.54." in f.arithmetic
    assert f.trace.endswith(CLOSING)
    assert set(f.cells) == {CellKey("Trust in police", "All", role)
                            for role in (Role.MEAN, Role.SD, Role.MIN, Role.MAX)}


def test_a_sd_that_fits_is_tested_and_not_flagged():
    r = rng("3.20", "2.50", "1", "5")
    assert r.flags == [] and r.tested == 1


def test_a_unknown_n_without_the_loosened_size_uses_n_2():   # limit 3.5247...
    p = strict(sd_against_printed_range=True)
    assert rng("3.20", "3.50", "1", "5", params=p).flags == []
    f, = rng("3.20", "3.60", "1", "5", params=p).flags
    assert f.loosened == () and "any sample size" in f.arithmetic


def test_a_printed_n_with_the_allowance():                   # n from 180 to 200, [0.995, 5.005]: limit 1.7991...
    assert rng("2.10", "1.80", "1.00", "5.00", n="200").flags == []
    f, = rng("2.10", "1.81", "1.00", "5.00", n="200").flags
    assert CellKey("Trust in police", "All", Role.N) in f.cells and "180" in f.trace


def test_a_other_ranges():
    assert len(rng("34.6", "25.9", "18", "65", row="Age").flags) == 1      # limit 23.39...
    assert rng("34.6", "12.3", "18", "65", row="Age").flags == []
    assert rng("34.6", "23.4", "18", "65", row="Age").flags == []
    assert len(rng("34.6", "23.5", "18", "65", row="Age").flags) == 1
    assert rng("3.00", "0.20", "3", "3").flags == []                        # a constant read as [2.5, 3.5]: limit 0.508...
    assert len(rng("3.00", "0.60", "3", "3").flags) == 1


def test_a_off_under_1_2_1_and_no_evidence():
    r = rng("3.20", "2.60", "1", "5", params=STRICT)
    assert r.flags == [] and r.tested == 0 and r.skipped["no_bounded_evidence"] == 1
    for mn, mx in (("1", None), (None, "5"), (None, None)):
        r = rng("3.20", "2.60", mn, mx)
        assert r.flags == [] and r.tested == 0 and r.skipped["no_bounded_evidence"] == 1


def test_a_skips():
    def only(r, reason): return r.flags == [] and r.tested == 0 and dict(r.skipped) == {reason: 1}
    assert only(rng("5.90", "0.50", "1", "5"), "mean_outside_range")
    assert only(rng("3.20", "2.60", "1", "5", row="Age, median (IQR)"), "not_mean_sd")
    assert only(rng("3.20", "2.60", "1", "5", col="Mean (SE)"), "not_mean_sd")
    assert only(rng("3.20", "2.60", "1", "5", row="Class size (range across schools)"), "range_unclear")
    assert only(rng("3.20", "2.60", "1", "5", row="Trust (within)"), "panel_sd")
    assert only(rng("3.20", "2.60", "1", "5", weighted=True), "weighted")
    assert only(rng("3.20", "2.60", "1", "5", imputed=True), "imputed")
    assert only(rng("3.20", "2.60", "1", "<5"), "missing_cell")
    assert only(rng("3.20", "2.60", "5", "1"), "missing_cell")


def test_a_scale_excuse_only_between_0_and_1():
    r = rng(".45", "12.3", ".10", ".90")                    # 0.123 fits: an SD in percentage points
    assert r.flags == [] and r.skipped["scale_mismatch"] == 1
    assert len(rng(".45", ".52", ".10", ".90").flags) == 1  # limit 0.409...
    assert rng(".45", ".40", ".10", ".90").flags == []
    assert len(rng("3.20", "26.0", "1", "5").flags) == 1    # no excuse on a 1-to-5 scale


def test_a_leaves_the_0_1_evidence_as_it_was():
    cells = [("Female", "All", Role.MEAN, ".10"), ("Female", "All", Role.SD, ".40"), ("Female", "All", Role.N, "50"),
             ("Female", "All", Role.MIN, "0.00"), ("Female", "All", Role.MAX, "1.00")]
    t = tbl("descriptive", cells)
    a, b = check_binary_sd(t, P), check_binary_sd(t, replace(P, sd_against_printed_range=False))
    assert [f.arithmetic for f in a.flags] == [f.arithmetic for f in b.flags] and len(a.flags) == 1
    assert a.flags[0].cells == b.flags[0].cells


# Rule B ---------------------------------------------------------------------------------------

def pct(p, n="34", row="Rearrested", col="Treatment", base="column", scope="all_rows", params=P, extra=(),
        kind="crosstab", **kw):
    cells = [(row, col, Role.PERCENT, p)] + ([("N", col, Role.N, n)] if n else []) + list(extra)
    return check_counts(tbl(kind, cells, percent_base=base, n_scope=scope, **kw), params)


def test_b_no_whole_number_of_people():                      # 34 people, 31 to 34 answering: 8/34 is 23.5
    r = pct("23.4")
    f, = r.flags
    assert r.tested == 1 and f.check == CheckType.COUNTS and f.direction is None and f.loosened == ()
    assert f.cells == (CellKey("Rearrested", "Treatment", Role.PERCENT), CellKey("N", "Treatment", Role.N))
    assert "31 to 34" in f.arithmetic and f.trace.endswith(CLOSING)
    r = pct("23.5")
    assert r.flags == [] and r.tested == 1


def test_b_one_size_names_the_nearest_percentages():
    f, = pct("23.4", params=EXACT_N).flags
    assert "out of 34" in f.arithmetic and "20.6" in f.trace and "23.5" in f.trace


def test_b_whole_percentages_and_the_ends():
    assert pct("41").flags == [] and pct("41").tested == 1   # 13/32 and 14/34
    assert pct("0.0").flags == [] and pct("100").flags == []


def test_b_too_many_people_to_tell():
    r = pct("23.4", n="1200")
    assert r.flags == [] and r.tested == 0 and r.skipped["percent_n_too_large"] == 1
    r = pct("23.4", n="999")
    assert r.flags == [] and r.tested == 1


def test_b_group_size_from_the_column_head_when_the_scope_is_not_stated():
    f, = pct("23.4", scope=None).flags
    assert f.loosened == ("percent_n_from_column_head",)
    r = pct("23.4", scope=None, params=replace(P, percent_n_from_column_head=False))
    assert r.flags == [] and r.tested == 0 and r.skipped["n_unknown"] == 1


def test_b_other_group_sizes():
    own = [("Rearrested", "Treatment", Role.N, "45")]
    assert len(pct("51.3", n=None, extra=own).flags) == 1    # 41 to 45: 23/45 is 51.1
    assert pct("51.1", n=None, extra=own).flags == []
    r = check_counts(tbl("crosstab", [("Rearrested", "All", Role.PERCENT, "36.5")], percent_base="column",
                         n=30, n_scope="all_rows"), P)       # 27 to 30: 11/30 is 36.7
    f, = r.flags
    assert f.cells == (CellKey("Rearrested", "All", Role.PERCENT),)
    r = check_counts(tbl("crosstab", [("Rearrested", "All", Role.PERCENT, "36.7")], percent_base="column",
                         n=30, n_scope="all_rows"), P)
    assert r.flags == [] and r.tested == 1
    r = pct("23.4", n=None)
    assert r.flags == [] and r.skipped["n_unknown"] == 1
    r = pct("23.4", n="34.5")
    assert r.flags == [] and r.skipped["n_unknown"] == 1


def test_b_the_base():
    r = pct("23.4", base="row")
    assert r.flags == [] and r.tested == 0 and r.skipped["no_base"] == 1
    r = pct("23.4", base=None)                               # one lone percentage in the row
    assert r.flags == [] and r.tested == 0 and r.skipped["no_base"] == 1
    two = [("Rearrested", "Control", Role.PERCENT, "41.2"), ("N", "Control", Role.N, "34")]
    r = pct("23.4", base=None, extra=two)                    # 23.4 + 41.2 is not 100; 14/34 is 41.2
    f, = r.flags
    assert r.tested == 2 and f.loosened == ("percent_alone_by_column",)
    assert f.cells[0] == CellKey("Rearrested", "Treatment", Role.PERCENT)
    r = pct("23.4", base=None, extra=two, params=replace(P, percent_base_unstated_test_both=False))
    assert r.flags == [] and r.skipped["no_base"] == 2
    halves = [("Rearrested", "Control", Role.PERCENT, "52.0"), ("N", "Control", Role.N, "34")]
    r = pct("48.0", base=None, extra=halves)                 # adds to 100: may be shares of the row
    assert r.flags == [] and r.tested == 0 and r.skipped["no_base"] == 2


def test_b_a_percentage_with_its_count_stays_with_rule_1():
    extra = [("Rearrested", "Treatment", Role.COUNT, "8")]
    on, off = pct("23.4", extra=extra), pct("23.4", extra=extra, params=replace(P, percent_of_whole_people=False))
    assert len(on.flags) == len(off.flags) and on.tested == off.tested and dict(on.skipped) == dict(off.skipped)


def test_b_skips():
    def only(r, reason): return r.flags == [] and r.tested == 0 and dict(r.skipped) == {reason: 1}
    assert only(pct("23.4", row="Mean accuracy (%)"), "not_a_share")
    assert only(pct("23.4", row="Adjusted prevalence"), "not_a_share")
    assert only(pct("23.4", col="Predicted"), "not_a_share")
    assert only(pct("23.4", kind="regression"), "not_a_share")
    assert only(pct("23.4", extra=[("Rearrested", "Treatment", Role.SD, "4.1")]), "not_a_share")
    assert only(pct("23.4", row="Convicted, among those arrested"), "base_unclear")
    assert only(pct("23.4", row="Convicted (of those charged)"), "base_unclear")
    assert only(pct("23.4", weighted=True), "weighted")
    assert only(pct("23.4", imputed=True), "imputed")
    assert only(pct("<1"), "missing_cell")
    sizes = [("N", "B", Role.N, "45"), ("N", "C", Role.N, "60")]
    assert only(pct("23.4", n="30", extra=sizes), "base_unclear")            # sizes all multiples of 15


def test_b_off_under_1_2_1():
    r = pct("23.4", params=STRICT)
    assert r.flags == [] and r.tested == 0 and dict(r.skipped) == {}


# Rule C ---------------------------------------------------------------------------------------

def gm(mean, sd, n="18", k=1, row="Trust", col="All", params=P, **kw):
    cells = [(row, col, Role.MEAN, mean), (row, col, Role.N, n)]
    if sd is not None: cells.append((row, col, Role.SD, sd))
    kw.setdefault("integer_rows", {row: k})
    return check_grim(tbl("descriptive", cells, **kw), params)


def test_c_sd_that_no_whole_number_answers_give():           # n from 17 to 18; 62/18 is 3.44
    r = gm("3.44", "1.16")
    f, = r.flags
    assert r.tested == 2 and f.check == CheckType.GRIM and f.direction is None
    assert f.cells == (CellKey("Trust", "All", Role.MEAN), CellKey("Trust", "All", Role.SD),
                       CellKey("Trust", "All", Role.N))
    assert "17 to 18" in f.arithmetic and f.trace.endswith(CLOSING)
    for sd in ("1.18", "1.19", "1.22"):
        assert len(gm("3.44", sd).flags) == 1
    for sd in ("1.15", "1.17", "1.20", "1.21", "1.25"):
        r = gm("3.44", sd)
        assert r.flags == [] and r.tested == 2


def test_c_runs_only_after_grim_passes():
    r = gm("3.45", "1.20")                                   # no total over 17 or 18 people gives 3.45
    f, = r.flags
    assert r.tested == 1 and CellKey("Trust", "All", Role.SD) not in f.cells
    r = gm("3.44", None)
    assert r.flags == [] and r.tested == 1
    r = gm("3.44", "1.16", params=STRICT)
    assert r.flags == [] and r.tested == 1
    r = gm("3.44", "1.16", integer_rows={})
    assert r.flags == [] and r.tested == 0 and r.skipped["no_integer_evidence"] == 1


def test_c_zero_and_small_sds():
    assert gm("3.00", "0.00").flags == []                    # everyone answers 3
    assert len(gm("3.44", "0.00").flags) == 1                # a mean that is no whole number needs some spread
    assert len(gm("3.44", "0.40").flags) == 1                # below the most even split of 62 over 18 people
    assert gm("3.44", "0.50").flags == [] and gm("3.44", "0.51").flags == []


def test_c_either_formula():                                 # the answers 1, 2, 3, 4, 5
    assert gm("3.00", "1.58", n="5", params=EXACT_N).flags == []    # sample formula
    assert gm("3.00", "1.41", n="5", params=EXACT_N).flags == []    # population formula
    assert len(gm("3.00", "1.50", n="5", params=EXACT_N).flags) == 1


def test_c_two_item_scale():                                 # n from 9 to 10; a score is a whole number or a half
    for sd in ("1.00", "1.02", "1.04"):
        assert len(gm("3.25", sd, n="10", k=2).flags) == 1
    for sd in ("0.90", "0.95", "1.01", "1.03", "1.05", "1.10"):
        r = gm("3.25", sd, n="10", k=2)
        assert r.flags == [] and r.tested == 2


def test_c_skips():
    def skipped(r, reason): return r.flags == [] and r.tested == 1 and dict(r.skipped) == {reason: 1}
    assert skipped(gm("3.44", "1.2"), "sd_too_coarse")       # 18 x (1.25^2 - 1.15^2) = 4.32
    assert skipped(gm("3.44", "(1.16)", parens_hold="se"), "parens_not_sd")
    assert skipped(gm("3.44", "<1.16"), "missing_cell")
    assert skipped(gm("3.44", "1.16", col="Mean (SE)"), "not_mean_sd")
    r = gm("3.44", "1.16", row="Trust (within)")
    assert skipped(r, "panel_sd")

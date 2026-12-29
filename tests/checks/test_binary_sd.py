# tests/checks/test_binary_sd.py
from table_check.model import Role
from table_check.params import Params
from table_check.checks.binary_sd import check_binary_sd
from tests.builders import tbl, STRICT, strict

def run(mean, sd, n_cell=None, strict=True, minmax=False, params=STRICT, **kw):
    cells = [("Female", "All", Role.MEAN, mean), ("Female", "All", Role.SD, sd)]
    if n_cell: cells.append(("Female", "All", Role.N, n_cell))
    if minmax:
        lo, hi = ("0", "1") if minmax == "whole" else ("0.00", "1.00")
        cells += [("Female", "All", Role.MIN, lo), ("Female", "All", Role.MAX, hi)]
    if strict: kw["binary_rows"] = {"Female": "1 = female, 0 = male"}
    return check_binary_sd(tbl("descriptive", cells, **kw), params)

def test_sd_far_too_large():     assert run(".38", ".79", "100").flags[0].direction == "over"   # max 0.489
def test_sd_looks_large_but_fits():  assert run(".38", ".49", "100").flags == []   # .485 <= .489 via rounding and n/(n-1)
def test_small_n_correction():   assert run(".50", ".52", "10").flags == []        # max 0.527
def test_unknown_n_uses_n2():    assert run(".50", ".52").flags == []              # max 0.707
def test_unknown_n_still_bounded(): assert len(run(".50", ".75").flags) == 1
def test_high_mean():            assert len(run(".95", ".30", "40").flags) == 1    # max 0.231
def test_sd_too_small_strict():  assert run(".10", ".20", "50").flags[0].direction == "under"   # min 0.293
def test_sd_small_ok_for_proportion():   # only min/max evidence: lower bound not applied
    assert run(".10", ".20", "50", strict=False, minmax=True).flags == []
def test_minmax_upper_bound():   assert len(run(".10", ".40", "50", strict=False, minmax=True).flags) == 1   # max 0.318 in [-0.005, 1.005]
def test_whole_number_min_and_max_are_weak_evidence():   # "0" and "1" only show the range is within [-0.5, 1.5]: max 0.93
    r = run(".10", ".40", "50", strict=False, minmax="whole"); assert r.flags == [] and r.tested == 1
    assert len(run(".10", ".95", "50", strict=False, minmax="whole").flags) == 1
def test_minmax_wording_names_the_range_used():
    f, = run(".10", ".40", "50", strict=False, minmax=True).flags
    assert "between -0.005 and 1.005" in f.arithmetic and "is at most 0.32." in f.arithmetic
def test_sd_in_percentage_points_is_a_scale_mismatch():
    r = run(".38", "48.5", "100"); assert r.flags == [] and r.skipped["scale_mismatch"] == 1   # 0.485 fits a mean of .38
    assert len(run(".38", "79", "100").flags) == 1                                              # 0.79 does not
    r = run(".10", "30.5", "50", strict=False, minmax=True); assert r.flags == [] and r.skipped["scale_mismatch"] == 1
def test_no_evidence_skipped():
    r = run(".40", ".90", "100", strict=False); assert r.flags == [] and r.skipped["no_bounded_evidence"] == 1
def test_weighted_skipped():     assert run(".38", ".79", "100", weighted=True).skipped["weighted"] == 1
def test_sample_size_only_from_the_same_group():
    from table_check.checks.binary_sd import sample_size_for
    cells = [("Trust", "Men", Role.MEAN, "3.46"), ("Trust", "Total", Role.MEAN, "3.40"), ("Trust", "Total", Role.N, "40")]
    assert sample_size_for(tbl("descriptive", cells), "Trust", "Total") == (40, True)
    assert sample_size_for(tbl("descriptive", cells), "Trust", "Men") == (None, False)       # the Total's N is not the men's
    assert sample_size_for(tbl("descriptive", cells, n=40, n_scope="all_rows"), "Trust", "Men") == (None, False)   # one n, two groups
    one = tbl("descriptive", [("Trust", "All", Role.MEAN, "3.46")], n=40, n_scope="all_rows")
    assert sample_size_for(one, "Trust", "All") == (40, True)
    rows = [("Trust", "Men", Role.MEAN, "3.46"), ("Trust", "Women", Role.MEAN, "3.40"), ("N", "Men", Role.N, "13"), ("N", "Women", Role.N, "27")]
    assert sample_size_for(tbl("descriptive", rows), "Trust", "Men") == (None, False)                     # scope not stated
    assert sample_size_for(tbl("descriptive", rows, n_scope="all_rows"), "Trust", "Men") == (13, True)    # the column's own N row
    assert sample_size_for(tbl("descriptive", rows, n_scope="all_rows"), "Trust", "Women") == (27, True)
def test_imputed_skipped():      assert run(".38", ".79", "100", imputed=True).skipped["imputed"] == 1
def test_wording_is_exactly_true():
    f, = run(".38", ".79", "100", params=strict(missing_allowance=0.0)).flags          # the largest possible SD is 0.48904...
    assert "is at least 0.785" in f.arithmetic and "is at most 0.49." in f.arithmetic and "n = 100" in f.arithmetic
    f, = run(".10", ".20", "50").flags           # the smallest possible SD is 0.29321...
    assert "is at most 0.205" in f.arithmetic and "is at least 0.29." in f.arithmetic
    f, = run(".50", ".75").flags                 # n unknown: the limit for any sample size is 0.70710...
    assert "any sample size" in f.arithmetic and "is at most 0.71." in f.arithmetic
def test_table_n_needs_scope():  # .54 -> [.535, .545]; max is .527 with n = 10, .707 with n = 2
    assert len(run(".50", ".54", n=10, n_scope="all_rows").flags) == 1
    assert run(".50", ".54", n=10).flags == []      # scope not stated: n = 2
    assert run(".50", ".54").flags == []
def test_shared_n_uses_the_smallest_sample_the_allowance_permits():
    from table_check.checks.binary_sd import sample_size_range
    def shared(sd, **kw):                                              # mean .50, N = 10: the limit is 0.5271 with ten answers, 0.5304 with nine
        cells = [("Male", "All", Role.MEAN, ".50"), ("Male", "All", Role.SD, sd), ("Male", "All", Role.N, "10")]
        return check_binary_sd(tbl("descriptive", cells, binary_rows={"Male": "coded 1 = yes, 0 = no"}), strict(**kw))
    assert shared(".529").flags == [] and len(shared(".529", missing_allowance=0.0).flags) == 1
    f, = shared(".54").flags
    assert "from 9 to 10" in f.trace
    rows = [("A", "All", Role.MEAN, "3.10"), ("A", "All", Role.N, "40"), ("B", "All", Role.MEAN, "2.50"), ("B", "All", Role.N, "40"), ("C", "Men", Role.MEAN, "2.00"), ("C", "Men", Role.N, "23")]
    t = tbl("descriptive", rows)
    assert sample_size_range(t, "A", "All", STRICT) == (36, 40)      # both rows of the column print 40
    assert sample_size_range(t, "C", "Men", STRICT) == (21, 23)      # a single row: nothing to compare with
    assert sample_size_range(t, "A", "Men", STRICT) is None
    assert sample_size_range(t, "A", "All", strict(missing_allowance=0.0)) == (40, 40)
    own = tbl("descriptive", rows[:3] + [("B", "All", Role.N, "38")])
    assert sample_size_range(own, "A", "All", STRICT) == (40, 40) and sample_size_range(own, "B", "All", STRICT) == (38, 38)
def test_between_and_within_sds_are_not_tested():                      # mean .60 fixes the overall SD near .49; the other two are smaller by nature
    cells = [(r, "All", role, raw) for r, m, s in (("Employed (overall)", ".60", ".49"), ("Employed (between)", ".60", ".31"), ("Employed (within)", ".60", ".38"))
             for role, raw in ((Role.MEAN, m), (Role.SD, s))]
    r = check_binary_sd(tbl("descriptive", cells, binary_rows={c[0]: "coded 1 = yes, 0 = no" for c in cells}), STRICT)
    assert r.flags == [] and r.tested == 1 and r.skipped["panel_sd"] == 2

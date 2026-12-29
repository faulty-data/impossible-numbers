# tests/checks/test_grim.py
import pytest
from table_check.model import Role
from table_check.params import Params
from table_check.parse import parse_printed
from table_check.checks.grim import check_grim, grim_consistent
from tests.builders import tbl

@pytest.mark.parametrize("mean,n,k,ok", [
    ("5.19", 28, 1, False), ("5.18", 28, 1, True),   # 145/28 = 5.179, 146/28 = 5.214
    ("2.12", 8, 1, True), ("2.13", 8, 1, True),      # 17/8 = 2.125 rounds either way
    ("3.46", 40, 1, False), ("3.47", 40, 1, True),
    ("3.46", 30, 2, False), ("3.45", 30, 2, True),   # two-item scale: steps of 1/60
    ("2.5", 7, 1, False), ("2.4", 7, 1, True),       # 17/7 = 2.43, 18/7 = 2.57
])
def test_grim_consistent(mean, n, k, ok):
    assert grim_consistent(parse_printed(mean), n, k) is ok

def run(mean, n_cell=None, k=1, **kw):
    cells = [("Trust", "All", Role.MEAN, mean)] + ([("Trust", "All", Role.N, n_cell)] if n_cell else [])
    kw.setdefault("integer_rows", {"Trust": k})
    return check_grim(tbl("descriptive", cells, **kw), Params(missing_allowance=0.0))

def test_flag_and_trace():
    f, = run("5.19", "28").flags
    assert "5.18" in f.trace and "5.21" in f.trace
def test_large_n_skipped():   assert run("4.37", "150").skipped["grim_n_too_large"] == 1
def test_scale_items_count(): assert run("3.46", "40", k=3).skipped["grim_n_too_large"] == 1
def test_unknown_n_skipped(): assert run("3.46").skipped["n_unknown"] == 1
def test_table_n_with_scope(): assert len(run("3.46", None, n=40, n_scope="all_rows").flags) == 1
def test_table_n_without_scope_skipped(): assert run("3.46", None, n=40).skipped["n_unknown"] == 1
def test_not_integer_skipped(): assert run("3.46", "40", integer_rows={}).skipped["no_integer_evidence"] == 1
def test_another_groups_n_is_not_used():      # 45/13 rounds to 3.46; a Total N of 40 says nothing about the 13 men
    cells = [("Trust", "Men", Role.MEAN, "3.46"), ("Trust", "Total", Role.MEAN, "3.40"), ("Trust", "Total", Role.N, "40")]
    r = check_grim(tbl("descriptive", cells, integer_rows={"Trust": 1}), Params())
    assert r.flags == [] and r.skipped["n_unknown"] == 1 and r.tested == 1
def test_imputed_skipped():  assert run("3.46", "40", imputed=True).skipped["imputed"] == 1
def test_wording_is_exactly_true():
    f, = run("5.19", "28").flags
    assert "divided by 28 rounds to 5.19" in f.arithmetic and "145/28, which rounds to 5.18" in f.arithmetic and "=" not in f.arithmetic
def test_weighted_skipped():  assert run("3.46", "40", weighted=True).skipped["weighted"] == 1
def test_shared_n_allows_for_missing_answers():        # both rows print N = 28, so 26, 27 and 28 are all tried
    def two(mean, n_other="28", **kw):
        cells = [("Trust", "All", Role.MEAN, mean), ("Trust", "All", Role.N, "28"), ("Fear", "All", Role.MEAN, "3.00"), ("Fear", "All", Role.N, n_other)]
        return check_grim(tbl("descriptive", cells, integer_rows={"Trust": 1}), Params(**kw))
    assert two("5.19").flags == [] and two("5.19").tested == 1         # impossible at 28, but 135/26 rounds to 5.19
    f, = two("5.20").flags                                             # impossible at 26, at 27 and at 28
    assert "for any n from 26 to 28" in f.arithmetic and "=" not in f.arithmetic and "10%" in f.trace
    assert "135/26" in f.trace and "141/27" in f.trace and "146/28" in f.trace
    g, = two("5.19", n_other="31").flags                               # the other row prints 31: each N is its row's own count
    assert "divided by 28 rounds to 5.19" in g.arithmetic
    assert len(two("5.19", missing_allowance=0.0).flags) == 1          # no allowance: the printed N is taken as exact
def test_table_wide_n_allows_for_missing_answers():                    # one N for the table: 36 to 40 are tried
    one = lambda mean: check_grim(tbl("descriptive", [("Trust", "All", Role.MEAN, mean)], integer_rows={"Trust": 1}, n=40, n_scope="all_rows"), Params())
    assert one("3.46").flags == []                                     # 128/37 rounds to 3.46
    assert len(one("3.04").flags) == 1                                 # impossible at every size from 36 to 40
def test_scale_scores_may_average_the_items_answered():                # three items: a score may be a third, a half or a whole number
    def scale(mean):
        cells = [("Self-control", "All", Role.MEAN, mean), ("Self-control", "All", Role.N, "12"), ("Other", "All", Role.MEAN, "2.00"), ("Other", "All", Role.N, "9")]
        return check_grim(tbl("descriptive", cells, integer_rows={"Self-control": 3}), Params())
    assert scale("2.21").flags == []          # 159/72 rounds to 2.21, though no total over 36 does: possible when someone skipped an item
    f, = scale("2.20").flags                  # 158/72 rounds to 2.19 and 159/72 to 2.21: impossible even then
    assert "12 × 6" in f.trace and "divided by 72" in f.arithmetic

from table_check.model import Role, SumGroup, CellKey
from table_check.params import Params
from table_check.coherence import hangs_together
from tests.builders import tbl

def ok(kind, cells, **kw): return hangs_together(tbl(kind, cells, **kw), Params()).ok

def test_clean_regression():
    assert ok("regression", [("x1", "M1", Role.COEF, "0.2"), ("x1", "M1", Role.PAREN, "(0.1)")], parens_hold="se")

def test_shifted_rows_incoherent():
    cells = [(f"x{i}", "M1", Role.COEF, "0.2") for i in (1, 2, 3)] + [(f"x{i}", "M1", Role.PAREN, "(0.1)") for i in (2, 3, 4)]
    assert not ok("regression", cells, parens_hold="se")

def test_out_of_range_values():
    assert not ok("crosstab", [("A", "W", Role.PERCENT, "130.0")])
    assert not ok("descriptive", [("A", "W", Role.N, "12.5")])
    assert not ok("descriptive", [("A", "W", Role.SD, "−0.2")])
    assert not ok("regression", [("x", "M1", Role.COEF, "1"), ("x", "M1", Role.P, "1.20")])
    assert not ok("descriptive", [("A", "W", Role.MEAN, "5.6"), ("A", "W", Role.MIN, "1"), ("A", "W", Role.MAX, "5")])   # 5.55 > 5.5
    assert ok("descriptive", [("A", "W", Role.MEAN, "5.0"), ("A", "W", Role.MIN, "1"), ("A", "W", Role.MAX, "5")])

def test_placeholders_are_not_problems():      # a reference category printed as dashes is an empty cell, not a broken one
    cells = [("x1", "M1", Role.COEF, "0.2"), ("x1", "M1", Role.PAREN, "(0.1)"),
             ("x2 (ref.)", "M1", Role.COEF, "—"), ("x2 (ref.)", "M1", Role.PAREN, "—")]
    assert ok("regression", cells, parens_hold="se")
    assert ok("descriptive", [("A", "W", Role.MEAN, "0.4"), ("A", "W", Role.SD, "n/a"), ("A", "W", Role.N, "—")])
    assert not ok("regression", [("x1", "M1", Role.COEF, "—"), ("x1", "M1", Role.PAREN, "(0.1)")], parens_hold="se")   # a real SE beside an empty coefficient
    assert not ok("descriptive", [("A", "W", Role.SD, "abc1x")])                                                          # unreadable, and not a placeholder
def test_is_placeholder():
    from table_check.parse import is_placeholder
    for raw in ("—", "–", "-", "−", "", "  ", ".", "...", "Ref.", "(ref)", "Reference", "Baseline", "n/a", "NA", "ns", "n.s.", "omitted", "(.)", "[—]"):
        assert is_placeholder(raw), raw
    for raw in ("0", "-0.25", "0.25*", "(0.10)", "<.001", "abc", "12%", "–0.3", "*", ".5", "1.", "ns*", "0.0"):
        assert not is_placeholder(raw), raw
def _xtab(p1, p2):
    k = lambda r: CellKey(r, "W", Role.COUNT)
    cells = [("A", "W", Role.COUNT, "37"), ("A", "W", Role.PERCENT, p1), ("B", "W", Role.COUNT, "83"),
             ("B", "W", Role.PERCENT, p2), ("T", "W", Role.COUNT, "120")]
    return tbl("crosstab", cells, sum_groups=(SumGroup((k("A"), k("B")), k("T"), True, True),), percent_base="column")

def test_one_relation_failure_allowed():  assert hangs_together(_xtab("31.8", "69.2"), Params()).ok
def test_two_relation_failures_incoherent():  assert not hangs_together(_xtab("31.8", "60.2"), Params()).ok


def test_a_cell_without_a_digit_in_a_number_role_is_a_placeholder():
    for raw in ("(k)", "k", "suppressed", "*"):
        cells = [("A", "W", Role.COUNT, "37"), ("A", "W", Role.PERCENT, raw)]
        assert hangs_together(tbl("crosstab", cells, percent_base="column"), Params()).ok, raw
    assert not ok("descriptive", [("A", "W", Role.SD, "abc1x")])      # holds a digit, still unreadable
    assert not ok("descriptive", [("A", "W", Role.SD, "1 to 2")])

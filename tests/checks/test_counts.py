# tests/checks/test_counts.py
from table_check.model import Role, SumGroup, CellKey
from table_check.params import Params
from table_check.checks.counts import check_counts
from tests.builders import tbl

K = lambda r, role=Role.COUNT: CellKey(r, "Women", role)
def xtab(rows, total, exhaustive=True, pct_total=None, exclusive=True, **kw):
    cells = []
    for r, c, p in rows:
        cells.append((r, "Women", Role.COUNT, c))
        if p is not None: cells.append((r, "Women", Role.PERCENT, p))
    cells.append(("Total", "Women", Role.COUNT, total))
    groups = [SumGroup(tuple(K(r) for r, _, _ in rows), K("Total"), exhaustive, exclusive)]
    if pct_total:
        cells.append(("Total", "Women", Role.PERCENT, pct_total))
        groups.append(SumGroup(tuple(K(r, Role.PERCENT) for r, _, _ in rows), K("Total", Role.PERCENT), True, True))
    kw.setdefault("percent_base", "column")
    return check_counts(tbl("crosstab", cells, sum_groups=tuple(groups), **kw), Params())

def test_percent_matches():   assert xtab([("Emp", "37", "30.8"), ("Unemp", "83", "69.2")], "120").flags == []
def test_percent_mismatch():  assert len(xtab([("Emp", "37", "31.8"), ("Unemp", "83", "69.2")], "120").flags) == 1

def test_missing_data_denominator():   # parts 120, total 130: 37/D for D in [120, 130] = 28.46..30.83
    ok = xtab([("Emp", "37", "29.6"), ("Unemp", "83", None)], "130", exhaustive=False)
    assert ok.flags == []
    assert len(xtab([("Emp", "37", "31.8"), ("Unemp", "83", None)], "130", exhaustive=False).flags) == 1
    assert len(xtab([("Emp", "37", "27.9"), ("Unemp", "83", None)], "130", exhaustive=False).flags) == 1
    # categories that may overlap: the parts say nothing about the denominator, so 31.8% is possible again
    assert xtab([("Emp", "37", "31.8"), ("Unemp", "83", None)], "130", exhaustive=False, exclusive=False).flags == []

def test_parts_short_of_total():
    rows = [("A", "45", None), ("B", "67", None), ("C", "12", None)]   # 124
    assert len(xtab(rows, "125", exhaustive=True).flags) == 1
    assert xtab(rows, "125", exhaustive=False).flags == []
def test_parts_exceed_total_needs_exclusive_categories():
    rows = [("A", "45", None), ("B", "67", None), ("C", "14", None)]   # 126 against a total of 125
    assert len(xtab(rows, "125", exhaustive=False).flags) == 1
    assert xtab(rows, "125", exhaustive=False, exclusive=False).flags == []   # more than one answer allowed

def test_percent_sum_rounding_ok():    # 33.3 x 3 = [99.75, 100.05] meets 100.0
    rows = [("A", "1", "33.3"), ("B", "1", "33.3"), ("C", "1", "33.3")]
    assert xtab(rows, "3", pct_total="100.0").flags == []
def test_percent_sum_off():            # [98.75, 99.05] vs [99.95, 100.05]
    rows = [("A", "1", "33.3"), ("B", "1", "33.3"), ("C", "1", "32.3")]
    assert len(xtab(rows, "3", pct_total="100.0").flags) == 2   # the sum, and 1 of 3 is not 32.3%

def test_weighted_skips_percent_only():
    r = xtab([("Emp", "37", "31.8"), ("Unemp", "83", "69.2")], "123", weighted=True)
    assert r.skipped["weighted"] == 2 and len(r.flags) == 1     # parts at most 121 against a total of at least 122.5
    r = xtab([("Emp", "37", "31.8"), ("Unemp", "83", "69.2")], "121", weighted=True)
    assert r.skipped["weighted"] == 2 and r.flags == []         # weighted counts are rounded: 120 against 121 can be right
    assert len(xtab([("Emp", "37", None), ("Unemp", "83", None)], "121").flags) == 1   # unweighted counts are exact

def test_missing_answer_rows_may_be_outside_the_base():   # 37 of the 115 valid answers is 32.17%; of all 130 it is 28.46%
    rows = lambda pct: [("Emp", "37", pct), ("Unemp", "78", None), ("Missing", "15", None)]
    assert xtab(rows("32.2"), "130").flags == [] and xtab(rows("28.5"), "130").flags == []
    assert len(xtab(rows("33.0"), "130").flags) == 1 and len(xtab(rows("27.9"), "130").flags) == 1

def test_nested_groups_use_the_widest_base():   # 31 full-time women: 31% of all 100, or 60.8% of the 51 employed
    def nested(pct):
        cells = [("Full-time", "Women", Role.COUNT, "31"), ("Full-time", "Women", Role.PERCENT, pct),
                 ("Part-time", "Women", Role.COUNT, "20"), ("Employed", "Women", Role.COUNT, "51"),
                 ("Unemployed", "Women", Role.COUNT, "49"), ("Total", "Women", Role.COUNT, "100")]
        groups = (SumGroup((K("Full-time"), K("Part-time")), K("Employed"), True, True),
                  SumGroup((K("Employed"), K("Unemployed")), K("Total"), True, True))
        return check_counts(tbl("crosstab", cells, sum_groups=groups, percent_base="column"), Params())
    assert nested("31.0").flags == [] and nested("60.8").flags == [] and nested("45.0").flags == []
    assert len(nested("25.0").flags) == 1 and len(nested("65.0").flags) == 1
def test_no_base_skipped():
    assert xtab([("Emp", "37", "31.8"), ("Unemp", "83", "69.2")], "120", percent_base=None).skipped["no_base"] == 2
def test_thousands_separators():
    assert xtab([("A", "1,234", "50.0"), ("B", "1,234", "50.0")], "2,468").flags == []

def test_counts_rounded_to_a_base_are_read_as_rounded():
    from table_check.checks.counts import rounding_base
    # true counts 37 and 83 of 120 (30.8% and 69.2%), printed to the nearest 5 as 35, 85 and 120
    assert xtab([("Emp", "35", "30.8"), ("Unemp", "85", "69.2")], "120").flags == []
    f, = xtab([("Emp", "35", "45.0"), ("Unemp", "85", "69.2")], "120").flags       # 31 to 39 of 112 to 124 is 25.0% to 34.9%
    assert "multiples of 5" in f.trace
    assert len(xtab([("Emp", "35", "30.8"), ("Unemp", "86", "69.2")], "120").flags) >= 1   # 86 is no multiple of 5: the counts are exact
    K2 = lambda r: (r, "Women", Role.COUNT)
    assert rounding_base(tbl("crosstab", [(*K2("a"), "35"), (*K2("b"), "85"), (*K2("Total"), "120")])) == 5
    assert rounding_base(tbl("crosstab", [(*K2("a"), "36"), (*K2("b"), "84"), (*K2("Total"), "120")])) == 12
    assert rounding_base(tbl("crosstab", [(*K2("a"), "35"), (*K2("Total"), "120")])) is None            # two counts are too few
    assert rounding_base(tbl("crosstab", [(*K2("a"), "37"), (*K2("b"), "83"), (*K2("Total"), "120")])) is None
    assert rounding_base(tbl("crosstab", [(*K2("a"), "0"), (*K2("b"), "30"), (*K2("Total"), "30")])) == 30
    assert rounding_base(tbl("crosstab", [(*K2("a"), "4"), (*K2("b"), "6"), (*K2("Total"), "10")])) is None   # a common factor of 2 shows nothing

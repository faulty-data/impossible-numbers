# tests/test_runner.py
from table_check.model import SumGroup, CellKey
from table_check.model import Role
from table_check.params import Params
from table_check.runner import run_table
from tests.builders import tbl, STRICT

L = {"*": .05, "**": .01, "***": .001}
def reg(rows, **kw):
    cells = []
    for i, (c, s) in enumerate(rows):
        cells += [(f"x{i}", "M1", Role.COEF, c), (f"x{i}", "M1", Role.PAREN, s)]
    kw.setdefault("parens_hold", "se"); kw.setdefault("star_legend", L); kw.setdefault("tails", 2)
    kw.setdefault("coef_scale", "linear")      # stated as raw coefficients, so all-positive columns are still tested
    return tbl("regression", cells, **kw)

def go(t, u=None, params=None): return run_table(t, u or t, params or Params())
def go1(t, u=None): return go(t, u, STRICT)      # the 1.2.1 rules, every loosened rule off

def test_clean():  assert go(reg([("0.25**", "(0.10)")] * 1)).status == "clean"
def test_single_flag():
    o = go(reg([("0.03**", "(0.02)")] + [("0.25**", "(0.10)")] * 9)); assert o.status == "flags" and len(o.flags) == 1
def test_many_failures_held_as_exception():
    o = go(reg([("0.03***", "(0.02)")] * 1 + [("0.01***", "(0.02)"), ("0.02***", "(0.03)"), ("0.04***", "(0.05)")]))
    assert o.status == "exception" and o.flags == [] and len(o.held_flags) == 4
def test_two_of_two_is_exception():
    assert go(reg([("0.03**", "(0.02)"), ("0.01**", "(0.02)")])).status == "exception"
def test_two_of_ten_is_flags():
    o = go(reg([("0.03**", "(0.02)"), ("0.01**", "(0.02)")] + [("0.25**", "(0.10)")] * 8)); assert o.status == "flags"
def test_unexplained_table_counted():
    o = go1(reg([("0.03**", "(0.02)")], parens_hold=None, star_legend={})); assert o.status == "skipped_unexplained"
def test_missing_stars_set_aside_by_default():     # |t| in [2.02, 2.18] > 1.96 with z stated, no star printed
    t = reg([("0.42", "(0.20)")] * 4 + [("0.25**", "(0.10)")], test_dist="z")
    o = go1(t)
    assert o.status == "clean" and o.flags == [] and o.held_flags == [] and len(o.set_aside_flags) == 4
    from dataclasses import replace
    o2 = run_table(t, t, replace(STRICT, review_understated=True))
    assert o2.set_aside_flags == [] and o2.status == "exception" and len(o2.held_flags) == 4
def test_understated_p_values_set_aside_too():     # p printed as .03 where the numbers allow at most .02
    cells = [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.PAREN, "(0.10)"), ("x", "M1", Role.P, ".03")]
    o = go1(tbl("regression", cells, parens_hold="se", tails=2, test_dist="z"))
    assert o.status == "clean" and o.flags == [] and len(o.set_aside_flags) == 1 and o.set_aside_flags[0].direction == "under"
def test_other_checks_are_never_set_aside():       # a yes/no SD that is too small is a finding, not an understatement
    cells = [("Female", "All", Role.MEAN, ".10"), ("Female", "All", Role.SD, ".20"), ("Female", "All", Role.N, "50")]
    o = go(tbl("descriptive", cells, binary_rows={"Female": "1 = female, 0 = male"}))
    assert o.status == "flags" and len(o.flags) == 1 and o.set_aside_flags == []
def test_disagreement():
    assert go(reg([("0.03**", "(0.02)")]), reg([("0.03*", "(0.02)")])).status == "disagreed"
def test_incoherent():
    assert go(tbl("crosstab", [("A", "W", Role.PERCENT, "130.0")])).status == "incoherent"

def test_unlabelled_nested_odds_ratios_raise_nothing():      # no minus sign anywhere in the table, scale not stated
    pair = lambda col, rows: [x for r, c, s in rows for x in ((r, col, Role.COEF, c), (r, col, Role.PAREN, s))]
    cells = pair("Model 1", [("Prior arrest", "5.00***", "(2.00)"), ("Constant", "0.20***", "(0.05)")]) + \
            pair("Model 2", [("Prior arrest", "4.60***", "(1.90)"), ("Male", "1.80*", "(0.50)"), ("Age", "0.97**", "(0.01)"), ("Constant", "0.25***", "(0.07)")])
    o = go(tbl("regression", cells, star_legend=L, parens_hold="se", tails=2))
    assert o.status == "skipped_unexplained" and o.flags == [] and o.held_flags == [] and o.skipped["scale_unstated"] == 6
    o = go(tbl("regression", cells, star_legend=L, parens_hold="se", tails=2, coef_scale="linear"))
    assert o.status in ("flags", "exception")                 # stated as raw coefficients, the same numbers are tested


def test_a_suppressed_percentage_does_not_set_the_table_aside():
    k = lambda r: CellKey(r, "W", Role.COUNT)
    cells = [("A", "W", Role.COUNT, "37"), ("A", "W", Role.PERCENT, "(k)"),
             ("B", "W", Role.COUNT, "40"), ("B", "W", Role.PERCENT, "33.3"),
             ("C", "W", Role.COUNT, "43"), ("C", "W", Role.PERCENT, "35.8"),
             ("T", "W", Role.COUNT, "120")]
    t = tbl("crosstab", cells, percent_base="column",
            sum_groups=(SumGroup((k("A"), k("B"), k("C")), k("T"), True, True),))
    o = go(t)
    assert o.status != "incoherent"
    assert o.flags == [] and o.held_flags == [] and o.set_aside_flags == []
    assert o.status == "clean" and o.tested == 3     # the other rows are checked
    assert o.skipped == {"missing_cell": 1}           # the "(k)" cell is skipped, never tested


# --- Task 71: notes the two readings state differently ----------------------
import json
import pytest
from collections import Counter
from dataclasses import replace
import table_check.runner as runner
from table_check.checks import CHECKS
from table_check.checks.base import CheckType
from table_check.checks.stars import check_stars
from table_check.runner import outcome_to_dict
from table_check.tier import Verification, assign_tier

STEMS = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")
SPLIT_LINE = "The two readings state the notes differently ({}); this flag holds under the notes of each."

def split(t, **b_notes):
    """Reading A is t; reading B has the same cells, with these notes changed."""
    return t, replace(t, notes=replace(t.notes, **b_notes))

def paren_tbl(cells, hold, **kw):
    """A regression as a reader writes it: parenthesised cells keep the role paren."""
    t = tbl("regression", cells, star_legend=L, tails=2, coef_scale="linear", **kw)
    return replace(t, notes=replace(t.notes, parens_hold=hold))

CI = [("x", "M1", Role.COEF, "0.50***"), ("x", "M1", Role.PAREN, "(0.10)"),
      ("x", "M1", Role.CI_LOW, "0.45"), ("x", "M1", Role.CI_HIGH, "0.55")]   # far too narrow for a 95% Wald interval

def ci_table(**kw):
    return tbl("regression", CI, parens_hold="se", star_legend=L, tails=2, test_dist="z", coef_scale="linear",
               ci_level=0.95, **kw)

def test_bootstrap_stated_by_one_reading_leaves_no_flag():
    a = ci_table(ci_method="wald")
    assert [f.check for f in go(a).flags] == [CheckType.TEST_STAT]       # under A's notes the interval check flags
    o = go(*split(a, inference="bootstrap"))
    assert o.flags == [] and o.held_flags == [] and o.set_aside_flags == [] and o.split_unmatched == 1
    assert o.notes_fields == ["inference"]
    # the status from the rest: under B's notes nothing in this table can be tested
    assert o.status == "untestable" and o.tested == 0 and o.skipped == {"inference_other": 2}
    # where the rest is tested under both readings' notes, the table is checked without the flag
    o = run_table(*split(ci_table(), ci_method="bootstrap"), replace(Params(), assume_wald_ci=True))
    assert o.flags == [] and o.split_unmatched == 1 and o.notes_fields == ["ci_method"]
    assert o.status == "clean" and o.tested == 1 and o.skipped == {"ci_method_unstated": 2}

def test_a_flag_both_readings_raise_stands_with_a_line_and_its_id():
    t = reg([("0.03**", "(0.02)")] + [("0.25**", "(0.10)")] * 9)
    [g] = go(t).flags
    o = go(*split(t, significance_line=0.05, n=500))
    assert o.status == "flags" and o.split_unmatched == 0 and o.notes_fields == ["n", "significance_line"]
    assert o.tested == 10 and o.skipped == {"dist_unknown_under": 10}
    [f] = o.flags
    assert f.flag_id == g.flag_id
    assert (f.check, f.cells, f.direction, f.arithmetic, f.crosses_line) == (g.check, g.cells, g.direction, g.arithmetic, g.crosses_line)
    assert f.trace == g.trace + " " + SPLIT_LINE.format("n, significance_line")
    assert outcome_to_dict(o)["flags"][0]["trace"] == f.trace
    assert not any(s in SPLIT_LINE.lower() for s in STEMS)

def test_a_paren_cell_is_matched_by_position_with_its_role_aside():
    cells = [("x", "M1", Role.COEF, "0.03**"), ("x", "M1", Role.PAREN, "(0.02)")]
    o = go(*split(paren_tbl(cells, "se"), parens_hold="t"))     # (0.02) a standard error under A's notes, a t under B's
    [f] = o.flags
    assert [k.role for k in f.cells] == [Role.COEF, Role.SE] and o.split_unmatched == 0     # the A run's flag
    assert f.trace.endswith(SPLIT_LINE.format("parens_hold"))

def test_flags_are_matched_one_to_one_on_the_same_cells():
    # Two-tailed, the printed p is too small and the interval too narrow; one-tailed, only the interval fails.
    cells = [("x", "M1", Role.COEF, "0.20"), ("x", "M1", Role.PAREN, "(0.10)"), ("x", "M1", Role.P, ".02"),
             ("x", "M1", Role.CI_LOW, "0.15"), ("x", "M1", Role.CI_HIGH, "0.25")]
    a = tbl("regression", cells, parens_hold="se", tails=2, test_dist="z", coef_scale="linear", ci_level=0.95, ci_method="wald")
    o = go(a)
    assert o.status == "exception" and [[k.role for k in f.cells] for f in o.held_flags] == [
        [Role.COEF, Role.SE, Role.P], [Role.COEF, Role.SE, Role.CI_LOW, Role.CI_HIGH]]
    a, b = split(a, tails=1)
    for x, y in ((a, b), (b, a)):              # the two-tailed reading's notes alone make an exception (rule 3)
        o = go(x, y)
        assert o.status == "exception" and o.flags == []
        [f] = o.held_flags                                         # the one-tailed reading's one flag stands for one of two
        assert [k.role for k in f.cells] == [Role.COEF, Role.SE, Role.CI_LOW, Role.CI_HIGH] and o.split_unmatched == 1

def test_a_flag_on_another_relation_at_the_same_coefficient_does_not_stand():
    # Two-tailed with a 90% interval only the printed p fails; one-tailed with a 95% interval only the interval does.
    cells = [("x", "M1", Role.COEF, "0.20"), ("x", "M1", Role.PAREN, "(0.10)"), ("x", "M1", Role.P, ".02"),
             ("x", "M1", Role.CI_LOW, "0.04"), ("x", "M1", Role.CI_HIGH, "0.36")]
    t = tbl("regression", cells, tails=2, test_dist="z", coef_scale="linear", ci_level=0.90, ci_method="wald")
    a, b = split(replace(t, notes=replace(t.notes, parens_hold="se")), tails=1, ci_level=0.95)
    [fa], [fb] = go(a).flags, go(b).flags
    assert [k.role for k in fa.cells] == [Role.COEF, Role.SE, Role.P]
    assert [k.role for k in fb.cells] == [Role.COEF, Role.SE, Role.CI_LOW, Role.CI_HIGH]
    for o in (go(a, b), go(b, a)):
        assert o.flags == [] and o.held_flags == [] and o.set_aside_flags == [] and o.split_unmatched == 2
        assert o.status == "clean" and o.tested == 2 and o.notes_fields == ["tails", "ci_level"]

def test_a_standing_flag_crosses_the_line_only_when_it_does_under_both_readings_notes():
    a, b = split(reg([("0.036**", "(0.020)")], significance_line=0.05), tails=None)
    assert [f.crosses_line for f in go(a).flags] == [True]         # two-tailed: |t| at most 1.87, short of 1.96 for p < .05
    assert [f.crosses_line for f in go(b).flags] == [False]        # tails unstated, read one-tailed: about 1.64 is enough
    v = Verification(reread_matches=True, innocent_explanation_found=False, correction_on_record=False,
                     published_version=True, hypothesis_quote="H1: x raises y")
    ab, ba = go(a, b), go(b, a)
    [f], [g] = ab.flags, ba.flags
    assert f.crosses_line is False and g.crosses_line is False and f.flag_id == g.flag_id
    assert assign_tier(f, ab, v) == assign_tier(g, ba, v) == 1     # the same tier whichever reading is A

def exception_split(kind):
    """Two readings whose notes each make the table an exception alone (rule 3), on mostly different rows."""
    if kind == "legends":
        rows = ([("0.18*", "(0.10)")] * 3          # p in [.05, .10]: over A's legend (* .05), within B's (* .10)
                + [("0.30**", "(0.10)")] * 3       # p in [.001, .005]: within A's legend (** .01), over B's (** .001)
                + [("0.10**", "(0.10)")]           # p about .3: over both legends
                + [("0.60**", "(0.10)")] * 5)      # within both
        return split(reg(rows, star_legend={"*": .05, "**": .01}), star_legend={"*": .10, "**": .001})
    rows = ([("0.10**", "(3.00)")] * 3             # as standard errors the stars claim too much; as t values not
            + [("0.90**", "(0.30)")] * 3           # as t values the stars claim too much; as standard errors not
            + [("0.05**", "(0.50)")])              # too much either way
    cells = [x for i, (c, s) in enumerate(rows)
             for x in ((f"x{i}", "M1", Role.COEF, c), (f"x{i}", "M1", Role.PAREN, s))]
    return split(paren_tbl(cells, "se"), parens_hold="t")

@pytest.mark.parametrize("kind, fields", [("legends", "star_legend"), ("parens", "parens_hold")])
def test_a_table_either_reading_s_notes_hold_as_an_exception_is_an_exception(kind, fields):
    a, b = exception_split(kind)
    for t in (a, b):
        o = go(t)
        assert o.status == "exception" and len(o.held_flags) == 4
    for x, y in ((a, b), (b, a)):
        o = go(x, y)
        assert o.status == "exception" and o.flags == [] and o.set_aside_flags == [] and o.split_unmatched == 6
        [f] = o.held_flags                                         # the one flag both raise stands, and is held
        assert [k.row for k in f.cells] == ["x6", "x6"] and f.trace.endswith(SPLIT_LINE.format(fields))

def test_flags_raised_under_one_reading_s_notes_only_are_kept_with_their_reading():
    a, b = exception_split("legends")
    only = lambda t: [f for f in go(t).held_flags if f.cells[0].row != "x6"]      # each run's flags but the one both raise
    o = go(a, b)
    assert o.split_flags == [("A", f) for f in only(a)] + [("B", f) for f in only(b)] and o.split_unmatched == 6
    assert [(r, f.cells[0].row) for r, f in go(b, a).split_flags] == [
        ("A", "x3"), ("A", "x4"), ("A", "x5"), ("B", "x0"), ("B", "x1"), ("B", "x2")]   # named as run_table takes them
    d = outcome_to_dict(o)
    assert d["split_flags"] == [{**runner._flag_dict(f), "reading": r} for r, f in o.split_flags]
    assert json.loads(json.dumps(d)) == d
    assert go(a).split_flags == [] and outcome_to_dict(go(a))["split_flags"] == []      # equal notes: none

def test_tested_counts_for_each_check_only_what_both_readings_notes_test():
    # A's notes test the yes/no row (binary SD); B's notes test the integer row (GRIM): no check tests under both.
    cells = [("Male", "All", Role.MEAN, ".40"), ("Male", "All", Role.SD, ".49"), ("Male", "All", Role.N, "50"),
             ("Score", "All", Role.MEAN, "3.53"), ("Score", "All", Role.N, "25")]
    a, b = split(tbl("descriptive", cells, binary_rows={"Male": "1 = male, 0 = female"}),
                 binary_rows={}, integer_rows={"Score": 1})
    assert (go1(a).status, go1(a).tested) == ("clean", 1) and (go1(b).status, go1(b).tested) == ("flags", 1)
    for x, y in ((a, b), (b, a)):
        o = go1(x, y)
        assert o.tested == 0 and o.flags == [] and o.split_unmatched == 1
        assert o.status == "untestable" and o.skipped == {"no_integer_evidence": 2, "no_bounded_evidence": 1}

def test_parens_read_as_standard_errors_by_one_reading_only_leave_no_flag():
    cells = [("x", "M1", Role.COEF, "0.03**"), ("x", "M1", Role.PAREN, "(0.02)")]
    a = paren_tbl(cells, "se")
    assert len(go1(a).flags) == 1                                   # the stars check flags once (0.02) is a standard error
    o = go1(*split(a, parens_hold=None))
    assert o.flags == [] and o.held_flags == [] and o.set_aside_flags == [] and o.split_unmatched == 1
    assert o.status == "skipped_unexplained" and o.tested == 0
    assert o.skipped == {"dist_unknown_under": 1, "no_convention": 1}

def test_incoherent_under_either_reading_s_notes():
    cells = [("x", "M1", Role.COEF, "0.30"), ("x", "M1", Role.PAREN, "(-0.02)")]
    o = go(*split(paren_tbl(cells, "se"), parens_hold=None))
    assert o.status == "incoherent" and o.flags == [] and o.tested == 0 and o.split_unmatched == 0
    assert o.problems == ["Under reading A's notes: Row 'x', column 'M1': the standard error '(-0.02)' is negative."]
    o = go(*split(paren_tbl(cells, None), parens_hold="se"))
    assert o.status == "incoherent"
    assert o.problems == ["Under reading B's notes: Row 'x', column 'M1': the standard error '(-0.02)' is negative."]
    assert [c.role for c in o.table.cells] == [Role.COEF, Role.PAREN]     # the outcome's table is the A-notes run's
    assert not any(s in p.lower() for p in o.problems for s in STEMS)

def test_equal_notes_run_once_as_before(monkeypatch):
    calls = []
    real = runner.hangs_together
    monkeypatch.setattr(runner, "hangs_together", lambda t, p: calls.append("coherence") or real(t, p))
    for check, fn in list(CHECKS.items()):
        monkeypatch.setitem(CHECKS, check, (lambda c, fn: lambda t, p: calls.append(c) or fn(t, p))(check, fn))
    t = reg([("0.03**", "(0.02)")] + [("0.25**", "(0.10)")] * 9)
    u = replace(t, notes=replace(t.notes, quote="Other words for the same notes."))      # the quote is not compared
    o = run_table(t, u, Params())
    assert Counter(calls) == Counter(["coherence", *CheckType])
    assert o.gate.notes_b is None and o.notes_fields == [] and o.split_unmatched == 0
    assert (o.status, o.tested, o.skipped, o.held_flags, o.set_aside_flags) == ("flags", 10, {"dist_unknown_under": 10}, [], [])
    assert o.flags == check_stars(o.table, Params()).flags                # each flag as the check made it
    d = outcome_to_dict(o)
    assert d["split_unmatched"] == 0 and d["gate"]["notes_fields"] == []
    calls.clear()
    run_table(*split(t, n=500), Params())
    assert Counter(calls) == Counter(["coherence", *CheckType] * 2)        # split notes: once under each

def test_the_outcome_dict_writes_the_split_and_the_gate_s_pairs_and_repeats():
    extra = [("Age at marriage", "M1", Role.COEF, "1.00"), ("z", "M1", Role.COEF, "2.00")]
    a = tbl("regression", CI + extra + [("z", "M1", Role.COEF, "2.10")], parens_hold="se", star_legend=L, tails=2,
            test_dist="z", coef_scale="linear", ci_level=0.95, ci_method="wald")
    b = tbl("regression", CI + [("Age at marriageb", "M1", Role.COEF, "1.00"), extra[1]], parens_hold="se",
            star_legend=L, tails=2, test_dist="z", coef_scale="linear", ci_level=0.95, ci_method="wald",
            inference="bootstrap")
    d = outcome_to_dict(go(a, b))
    assert d["split_unmatched"] == 1 and d["gate"]["notes_fields"] == ["inference"]
    assert d["gate"]["pairs"] == [["row", "age at marriageb", "age at marriage", 3]]
    assert d["gate"]["repeated"] == [["z", "M1", "coef"]]
    assert json.loads(json.dumps(d)) == d

def test_b_s_notes_reach_the_labels_the_gate_paired():
    # B's notes name a paired row or column as the gate rewrote it, not as the agreed table prints it
    rows = lambda lab: [(lab, "All", Role.MEAN, ".10"), (lab, "All", Role.SD, ".20"), (lab, "All", Role.N, "50")]
    a = tbl("descriptive", rows("Age at marriage"), binary_rows={"Age at marriage": "1 = yes"})
    b = tbl("descriptive", rows("Age at marriageb"), binary_rows={"Age at marriageb": "1 = yes"}, n_scope="all_rows")
    o = go(a, b)
    assert o.gate.notes_b.binary_rows == {"age at marriage": "1 = yes"}
    assert [f.check for f in o.flags] == [CheckType.BINARY_SD] and o.split_unmatched == 0
    col = lambda lab, **kw: tbl("regression", [("x", lab, Role.COEF, "0.20"), ("x", lab, Role.PAREN, "(0.10)"),
                                               ("x", lab, Role.P, ".04")], parens_hold="se", tails=2, test_dist="t",
                                coef_scale="linear", **kw)
    o = go(col("Model 1 (OLS)", df={"Model 1 (OLS)": 10}), col("Model 1", df={"Model 1": 10}, n_scope="all_rows"))
    assert o.gate.notes_b.df == {"model 1 (ols)": 10}
    assert [f.check for f in o.flags] == [CheckType.TEST_STAT] and o.split_unmatched == 0   # p too small on t with 10 df


def test_a_run_over_a_cell_with_a_garbled_exponent_completes():      # "0.00E?00" once crashed gate.agree
    t = reg([("0.25**", "(0.10)"), ("0.00E?00", "(0.10)")])
    u = reg([("0.25**", "(0.10)"), ("0.00E?00", "(0.10)")])
    assert go(t, u).status in ("clean", "flags", "exception", "disagreement", "incoherent", "unexplained")
    assert go(t).status != "crash"

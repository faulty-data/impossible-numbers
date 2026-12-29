# tests/checks/test_loosening.py
"""The loosened rules of the draft section for protocol 1.3 (design note loosening-section-draft),
one block per item, on the cases the measurement used. Each rule is on in the repo protocol and off in
the 1.2.1 parameters (STRICT); each flag that rests on one names it, on its record and its card."""
import json
from dataclasses import replace

from table_check.card import TIER2_CANDIDATE_LINE, build_card, card_to_dict, render_card_html, FORBIDDEN
from table_check.checks.base import LOOSENED, loosened_lines
from table_check.checks.binary_sd import check_binary_sd
from table_check.checks.counts import check_counts
from table_check.checks.stars import ASSUMED_LEGEND, check_stars
from table_check.checks.test_stats import check_test_stats
from table_check.model import CellKey, Role, SumGroup
from table_check.params import STRICT_1_2_1, Params
from table_check.runner import _flag_dict, outcome_to_dict, run_table
from table_check.tier import Verification, assign_tier, is_tier2_candidate
from tests.builders import STRICT, reg1, strict, tbl

P = Params()
L = {"*": .05, "**": .01, "***": .001}


def test_every_loosened_rule_is_on_in_the_protocol_and_off_in_1_2_1():
    assert all(getattr(P, k) != v for k, v in STRICT_1_2_1.items())
    assert P.binary_from_row_label_max_sd == 0.6 and P.binary_unknown_n == 30
    assert set(LOOSENED) == {"ci_method_read_as_wald", "understatement_reviewed", "star_legend_assumed",
                             "parens_all_readings", "percent_base_both", "binary_from_row_label", "binary_unknown_n",
                             "percent_alone_by_column", "percent_n_from_column_head"}
    assert not any(stem in text.lower() for text in LOOSENED.values() for stem in FORBIDDEN)


# 1. An interval whose method is not stated is read as a Wald interval -----------------------------

def _ci(lo, hi, **kw):
    cells = [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.PAREN, "(0.10)"),
             ("x", "M1", Role.CI_LOW, lo), ("x", "M1", Role.CI_HIGH, hi)]
    return tbl("regression", cells, parens_hold="se", ci_level=0.95, **kw)


def test_1_unstated_interval_method_read_as_wald():
    f, = check_test_stats(_ci("0.15", "0.35"), P).flags        # half-width 0.10 is about one SE, not 1.96
    assert f.loosened == ("ci_method_read_as_wald",)
    r = check_test_stats(_ci("0.15", "0.35"), STRICT)
    assert r.flags == [] and r.skipped["ci_method_unstated"] == 1
    assert check_test_stats(_ci("0.05", "0.45"), P).flags == []                       # a Wald interval fits
    f, = check_test_stats(_ci("0.15", "0.35", ci_method="wald"), P).flags            # stated: no loosened rule
    assert f.loosened == ()
    r = check_test_stats(_ci("0.15", "0.35", ci_method="bootstrap"), P)              # another method: not tested
    assert r.flags == [] and r.skipped["ci_method_unstated"] == 1


# 2. Understatements are reviewed, not set aside -----------------------------------------------------

def test_2_understatement_reviewed():
    t = reg1("0.42", "(0.20)", parens_hold="se", star_legend={"*": .05, "**": .01}, tails=2, test_dist="z",
             coef_scale="linear")                                # |t| at least 2.02 and no star printed
    o = run_table(t, t, P)
    assert o.status == "flags" and o.set_aside_flags == []
    assert [(f.direction, f.loosened) for f in o.flags] == [("under", ("understatement_reviewed",))]
    o = run_table(t, t, STRICT)
    assert o.status == "clean" and o.flags == [] and len(o.set_aside_flags) == 1
    assert run_table(t, t, strict(review_understated=True)).flags[0].loosened == ("understatement_reviewed",)


# 3. Stars and no legend: the legend * .10, ** .05, *** .01 is assumed, over only ----------------------

def test_3_assumed_legend_tests_overclaims_only():
    assert ASSUMED_LEGEND == {"*": 0.10, "**": 0.05, "***": 0.01}
    f, = check_stars(reg1("0.01***", "(0.02)", parens_hold="se", tails=2), P).flags   # t at most 1.0
    assert f.direction == "over" and f.loosened == ("star_legend_assumed",)
    r = check_stars(reg1("0.01***", "(0.02)", parens_hold="se", tails=2), STRICT)
    assert r.flags == [] and r.skipped["no_convention"] == 1
    # the most generous common legend: ** at .05 needs 1.96, and 0.03/0.02 allows 2.33
    assert check_stars(reg1("0.03**", "(0.02)", parens_hold="se", tails=2), P).flags == []
    # a missing star is never flagged under an assumed legend
    t = tbl("regression", [("x", "M1", Role.COEF, "0.42"), ("x", "M1", Role.PAREN, "(0.20)"),
                           ("z", "M1", Role.COEF, "0.50*"), ("z", "M1", Role.PAREN, "(0.10)")],
            parens_hold="se", tails=2, test_dist="z")
    r = check_stars(t, P)
    assert r.flags == [] and r.tested == 2
    # no star printed anywhere: nothing is assumed
    assert check_stars(reg1("0.42", "(0.20)", parens_hold="se", tails=2, test_dist="z"), P).skipped["no_convention"] == 1


# 4. Parentheses not explained: tested as SE, as t and as p; a flag only if every reading fails -----

def test_4_unexplained_parens_flag_only_when_every_reading_fails():
    run = lambda c, p, params=P: check_stars(reg1(c, p, parens_hold=None, star_legend=L, tails=2), params)
    f, = run("0.01**", "(0.02)").flags            # SE: t at most 1.0; t = 0.02; p = 0.02 > .01
    assert f.loosened == ("parens_all_readings",) and f.direction == "over"
    assert run("0.001**", "(0.005)").flags == []  # fails as SE and as t, but p = 0.005 < .01 fits
    f, = run("0.01**", "(1.20)").flags            # a p-value cannot be 1.20, and both other readings fail
    assert f.loosened == ("parens_all_readings",)
    r = run("0.01**", "(0.02)", STRICT)
    assert r.flags == [] and r.skipped["no_convention"] == 1


def test_4_unexplained_parens_flag_names_the_printed_cells_so_its_card_can_be_built():
    # Version 1.3 named the parenthesised cell by the role of the reading it was tested under (SE),
    # which is not a role the table holds, so building the flag's card failed and stopped the batch.
    from table_check.card import build_card
    t = reg1("0.01**", "(0.02)", parens_hold=None, star_legend=L, tails=2)
    f, = check_stars(t, P).flags
    held = {(c.row_label, c.col_label, c.role) for c in t.cells}
    assert all((k.row, k.col, k.role) in held for k in f.cells)
    assert Role.PAREN in {k.role for k in f.cells}
    build_card(f, t, None, params=P)


def test_4_a_split_reading_matches_the_other_reading_s_flag_on_the_same_cell():
    # Reading A says the parentheses hold SEs; reading B does not say. Both flag the same printed cell,
    # so the flag stands, and it names the loosened rule B needed.
    from tests.test_runner import paren_tbl, split
    cells = [("x", "M1", Role.COEF, "0.03**"), ("x", "M1", Role.PAREN, "(0.02)")]
    a = paren_tbl(cells, "se")
    o = run_table(*split(a, parens_hold=None), P)
    assert len(o.flags) == 1 and o.split_unmatched == 0 and o.flags[0].loosened == ("parens_all_readings",)


# 5. Percent base not stated: a flag only if the count fails under both bases -------------------------

K = lambda r, c: CellKey(r, c, Role.COUNT)  # noqa: E731


def _xtab(pct, base=None):
    cells = [("A", "Women", Role.COUNT, "13"), ("A", "Women", Role.PERCENT, pct), ("A", "Men", Role.COUNT, "21"),
             ("A", "Total", Role.COUNT, "34"), ("B", "Women", Role.COUNT, "12"), ("B", "Men", Role.COUNT, "29"),
             ("B", "Total", Role.COUNT, "41"), ("Total", "Women", Role.COUNT, "25"),
             ("Total", "Men", Role.COUNT, "50"), ("Total", "Total", Role.COUNT, "75")]
    g = [SumGroup((K("A", c), K("B", c)), K("Total", c), True, True) for c in ("Women", "Men", "Total")]
    g += [SumGroup((K(r, "Women"), K(r, "Men")), K(r, "Total"), True, True) for r in ("A", "B", "Total")]
    return tbl("crosstab", cells, sum_groups=tuple(g), percent_base=base)


def test_5_unstated_base_flags_only_when_both_bases_fail():
    f, = check_counts(_xtab("90.0"), P).flags      # 13/25 = 52% and 13/34 = 38.2%: neither is 90%
    assert f.loosened == ("percent_base_both",) and "do not say whether percentages" in f.trace
    assert "The notes say percentages" not in f.trace
    for pct in ("52.0", "38.2"):                    # right under one base: not flagged, still counted as no_base
        r = check_counts(_xtab(pct), P)
        assert r.flags == [] and r.skipped["no_base"] == 1
    r = check_counts(_xtab("90.0"), STRICT)
    assert r.flags == [] and r.skipped["no_base"] == 1
    r = check_counts(_xtab("90.0"), P)               # flagged: reported as checked under both bases
    assert r.skipped.get("no_base", 0) == 0 and r.tested == check_counts(_xtab("90.0", "row"), P).tested
    f, = check_counts(_xtab("90.0", "column"), P).flags                               # stated: no loosened rule
    assert f.loosened == ()


# 6. A yes/no row named by its label, every SD in the row at most 0.6: tested for too large only -----

def _desc(row, mean, sd, n="100", extra=()):
    return tbl("descriptive", [(row, "All", Role.MEAN, mean), (row, "All", Role.SD, sd), (row, "All", Role.N, n),
                               *extra])


def test_6_binary_from_label_with_the_sd_guard():
    f, = check_binary_sd(_desc("Married", ".38", ".55"), P).flags     # the SD of a 0/1 mean .38 is at most 0.49
    assert f.direction == "over" and f.loosened == ("binary_from_row_label",)
    assert "names a yes/no group" in f.trace
    assert check_binary_sd(_desc("Married", ".38", ".55"), STRICT).skipped["no_bounded_evidence"] == 1
    assert check_binary_sd(_desc("Married", ".10", ".20", "50"), P).flags == []     # too small: not tested
    assert check_binary_sd(_desc("Income", ".38", ".55"), P).skipped["no_bounded_evidence"] == 1   # label
    assert check_binary_sd(_desc("Married", ".38", ".79"), P).skipped["no_bounded_evidence"] == 1  # SD guard
    other = (("Married", "Men", Role.MEAN, ".40"), ("Married", "Men", Role.SD, ".70"))             # one SD > 0.6
    assert check_binary_sd(_desc("Married", ".38", ".55", extra=other), P).flags == []
    assert check_binary_sd(_desc("Married", ".38", ".55"), replace(P, binary_from_row_label_max_sd=0.5)).flags == []


# 7. Sample size not printed: n = 30 is assumed --------------------------------------------------------

def _yesno(mean, sd):
    return tbl("descriptive", [("Female", "All", Role.MEAN, mean), ("Female", "All", Role.SD, sd)],
               binary_rows={"Female": "1 = female, 0 = male"})


def test_7_unknown_n_assumed_30():
    f, = check_binary_sd(_yesno(".50", ".52"), P).flags         # n = 30 allows at most 0.509; n = 2 allows 0.707
    assert f.loosened == ("binary_unknown_n",) and "an assumed n of 30" in f.arithmetic
    assert check_binary_sd(_yesno(".50", ".52"), STRICT).flags == []
    assert check_binary_sd(_yesno(".50", ".51"), P).flags == []
    assert check_binary_sd(_yesno(".50", ".52"), replace(P, binary_unknown_n=2)).flags == []


# Provenance: the record, the outcome file and the card ----------------------------------------------

def test_the_loosened_rules_are_on_the_record_and_the_card():
    t = _yesno(".50", ".52")
    o = run_table(t, t, P)
    f, = o.flags
    d = _flag_dict(f)
    assert d["loosened"] == ["binary_unknown_n"] and json.loads(json.dumps(outcome_to_dict(o)))["flags"][0] == d
    card = build_card(f, o.table, None, params=P)
    assert card.lines[0].startswith("This flag rests on a loosened rule") and "a size of 30" in card.lines[1]
    assert card.lines == loosened_lines(f, P) and card_to_dict(card)["lines"] == list(card.lines)
    assert "<li>The group" in render_card_html(card)
    # a flag of the 1.2.1 rules has no such field and no such line: its files are as before
    g, = run_table(_yesno(".50", ".75"), _yesno(".50", ".75"), STRICT).flags
    assert "loosened" not in _flag_dict(g) and build_card(g, o.table, None).lines == ()


# 9. Tier 2 candidate: a crossing without a hypothesis quote ------------------------------------------

GOOD = dict(reread_matches=True, innocent_explanation_found=False, correction_on_record=False, published_version=True)


def _flagged(coef):
    t = reg1(coef, "(0.02)", parens_hold="se", star_legend={"*": .05, "**": .01}, tails=2,
             quote="* p < .05, ** p < .01; SE in parentheses")
    o = run_table(t, t, P)
    return o, o.flags[0]


def test_9_tier2_candidate_on_a_crossing_alone():
    o, f = _flagged("0.01**")                                      # t at most 1.0: crosses .05
    v = Verification(**GOOD)
    assert assign_tier(f, o, v) == 1 and is_tier2_candidate(f, o, v, P)
    assert not is_tier2_candidate(f, o, v, STRICT)
    q = Verification(**GOOD, hypothesis_quote="H1: x raises y")
    assert assign_tier(f, o, q) == 2 and not is_tier2_candidate(f, o, q, P)    # Tier 2 proper still needs the quote
    o2, f2 = _flagged("0.03**")                                    # does not cross .05
    assert not is_tier2_candidate(f2, o2, v, P)
    assert not is_tier2_candidate(f, o, Verification(**{**GOOD, "reread_matches": None}), P)
    assert "outside reader" in TIER2_CANDIDATE_LINE and not any(s in TIER2_CANDIDATE_LINE.lower() for s in FORBIDDEN)


# 8. The tables held by the exception rule are listed for review -------------------------------------

def test_8_run_lists_held_tables_and_keeps_their_transcripts(tmp_path):
    import datetime as dt
    from table_check.batch import HELD_TABLES, run_batch
    from table_check.model import save_table
    from table_check.protocol import freeze_protocol
    from table_check.verify.run import held_tables_pending
    pairs = tmp_path / "pairs"; pairs.mkdir()
    one = replace(reg1("0.01**", "(0.02)", parens_hold="se", star_legend=L, tails=2), table_id="T1")
    held = replace(tbl("regression", [("x0", "M1", Role.COEF, "0.03***"), ("x0", "M1", Role.PAREN, "(0.02)"),
                                      ("x1", "M1", Role.COEF, "0.01***"), ("x1", "M1", Role.PAREN, "(0.02)")],
                       parens_hold="se", star_legend=L, tails=2, coef_scale="linear"), table_id="T2")
    for t in (one, held):
        save_table(t, pairs / f"{t.table_id}.a.json"); save_table(t, pairs / f"{t.table_id}.b.json")
    proto = tmp_path / "protocol.toml"; proto.write_text('[protocol]\nstatus = "final"\n[params]\n', encoding="utf-8")
    freeze_protocol(proto, tmp_path / "FROZEN.json", dt.date(2026, 12, 19))
    s = run_batch(pairs, tmp_path / "out", proto, tmp_path / "FROZEN.json")
    assert s.by_status == {"flags": 1, "exception": 1} and s.held_flags == 2
    listed = json.loads((tmp_path / "out" / HELD_TABLES).read_text(encoding="utf-8"))
    sha = {side: json.loads((tmp_path / "out" / "outcomes" / "T2.json").read_text(encoding="utf-8"))["inputs_sha256"][side]
           for side in "ab"}
    assert listed == [{"pair": "T2", "paper_id": "P1", "table_id": "T2", "held_flags": 2, "tested": 2,
                       "checks": ["stars"], "loosened": [], "inputs_sha256": sha}]
    for side in "ab":                                             # kept byte for byte for the table re-read
        assert (tmp_path / "out" / "held" / f"T2.{side}.json").read_bytes() == (pairs / f"T2.{side}.json").read_bytes()
    assert held_tables_pending(tmp_path / "out") == ["T2"]       # verify re-reads it (tests/verify/test_held.py)
    assert held_tables_pending(tmp_path / "nowhere") == []
    run_batch(pairs, tmp_path / "out", proto, tmp_path / "FROZEN.json")   # a resumed run lists the same tables
    assert json.loads((tmp_path / "out" / HELD_TABLES).read_text(encoding="utf-8")) == listed

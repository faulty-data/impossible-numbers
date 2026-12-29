# tests/test_gate.py
from dataclasses import replace
from table_check.model import Role, SumGroup, CellKey
from table_check.gate import agree
from tests.builders import tbl

def pair(raw_a, raw_b):
    return (tbl("regression", [("x", "M1", Role.COEF, raw_a)]), tbl("regression", [("x", "M1", Role.COEF, raw_b)]))

def test_identical_tables_pass():
    a = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.PAREN, "(0.10)")], parens_hold="se")
    g = agree(a, a); assert g.status == "ok" and g.agreed == 2 and g.survival == 1.0

def test_value_level_agreement():
    assert agree(*pair("−0.25", "-0.25")).agreed == 1
    assert agree(*pair("1,234", "1234")).agreed == 1
    assert agree(*pair("0.25", "0.250")).status == "no_agreement"
    assert agree(*pair("0.03**", "0.03*")).status == "no_agreement"

def test_partial_agreement_drops_cells():
    a = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("y", "M1", Role.COEF, "0.5"), ("z", "M1", Role.COEF, "1")])
    b = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("y", "M1", Role.COEF, "0.6")])
    g = agree(a, b)
    assert g.agreed == 1 and g.disagreed == [CellKey("y", "M1", Role.COEF)] and g.only_in_a == [CellKey("z", "M1", Role.COEF)]
    assert [c.row_label for c in g.table.cells] == ["x"]

def test_a_position_stands_or_falls_together():   # a coefficient the readings disagree on takes its standard error with it
    cells = lambda x: [("x", "M1", Role.COEF, x), ("x", "M1", Role.PAREN, "(0.10)"),
                       ("y", "M1", Role.COEF, "0.50"), ("y", "M1", Role.PAREN, "(0.20)")]
    g = agree(tbl("regression", cells("0.25"), parens_hold="se"), tbl("regression", cells("0.26"), parens_hold="se"))
    assert g.status == "ok" and g.agreed == 2 and [c.row_label for c in g.table.cells] == ["y", "y"]
    assert g.disagreed == [CellKey("x", "M1", Role.COEF)] and g.dropped_with_position == [CellKey("x", "M1", Role.SE)]
    assert g.agreed + len(g.disagreed) + len(g.only_in_a) + len(g.only_in_b) + len(g.dropped_with_position) == g.total_keys

def test_duplicate_keys_set_the_position_aside_not_the_table():
    cells = [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.COEF, "0.26"), ("y", "M1", Role.COEF, "1")]
    a = tbl("regression", cells)
    g = agree(a, a)
    assert g.status == "ok" and g.agreed == 1 and [c.row_label for c in g.table.cells] == ["y"]
    assert g.repeated == [CellKey("x", "M1", Role.COEF)]
    assert g.total_keys == 2 and g.status != "duplicate_keys"

def test_identity_and_notes():
    a, b = pair("1", "1")
    assert agree(a, replace(b, table_id="T2")).status == "identity_mismatch"
    g = agree(a, replace(b, notes=replace(b.notes, tails=1)))
    assert g.status == "ok" and g.notes_fields == ["tails"] and g.notes_b.tails == 1

def test_sum_group_needs_all_cells_agreed():
    sg = (SumGroup((CellKey("A", "W", Role.COUNT),), CellKey("T", "W", Role.COUNT), True),)
    a = tbl("crosstab", [("A", "W", Role.COUNT, "5"), ("T", "W", Role.COUNT, "5")], sum_groups=sg)
    b = tbl("crosstab", [("A", "W", Role.COUNT, "5"), ("T", "W", Role.COUNT, "6")], sum_groups=sg)
    assert agree(a, b).table.sum_groups == ()

def test_notes_compared_without_free_text():
    a, b = pair("1", "1")
    b2 = replace(b, notes=replace(b.notes, quote="Coefficients from model one, as printed."))
    g = agree(a, b2)
    assert g.status == "ok" and g.table.notes == a.notes
def test_binary_rows_compared_by_label_not_wording():
    cells = [("Male", "All", Role.MEAN, "0.40"), ("Male", "All", Role.SD, "0.49")]
    a = tbl("descriptive", cells, binary_rows={"Male": "coded 1 = yes, 0 = no"})
    b = tbl("descriptive", cells, binary_rows={" male ": "1 = male; 0 = female"})
    g = agree(a, b)
    assert g.status == "ok" and g.notes_b is None and g.notes_fields == []
    assert agree(a, tbl("descriptive", cells)).notes_fields == ["binary_rows"]
def test_labels_in_notes_normalised_values_compared():
    cells = [("Fear of crime", "All", Role.MEAN, "2.50"), ("Fear of crime", "All", Role.N, "40")]
    a = tbl("descriptive", cells, integer_rows={"Fear of crime": 1})
    g = agree(a, tbl("descriptive", cells, integer_rows={"fear  of  crime": 1}))
    assert g.status == "ok" and g.notes_fields == []
    assert agree(a, tbl("descriptive", cells, integer_rows={"Fear of crime": 3})).notes_fields == ["integer_rows"]
    r = [("x", "Model 1", Role.COEF, "0.25")]
    g = agree(tbl("regression", r, df={"Model 1": 120}), tbl("regression", r, df={"model 1": 120}))
    assert g.status == "ok" and g.notes_fields == []
    assert agree(tbl("regression", r, df={"Model 1": 120}), tbl("regression", r, df={"Model 1": 121})).notes_fields == ["df"]
    assert agree(tbl("regression", r, star_legend={"*": 0.05}), tbl("regression", r, star_legend={"*": 0.01})).notes_fields == ["star_legend"]

def _from(legend, raw):
    from table_check.model import table_from_dict
    return table_from_dict({"paper_id": "P1", "table_id": "T1", "kind": "regression", "sum_groups": [],
                            "cells": [["x", "M1", "coef", raw]], "notes": {"quote": "q", "star_legend": legend}})

def test_asterisk_lookalikes_agree_at_the_gate():
    g = agree(_from({"∗": 0.1}, "0.12∗"), _from({"*": 0.1}, "0.12*"))
    assert g.status == "ok" and g.agreed == 1


# --- Task 70: pairing the labels, and repeated keys -------------------------

def rows_tbl(labels, kind="descriptive", col="All", role=Role.MEAN, **kw):
    return tbl(kind, [(lab, col, role, str(i + 1)) for i, lab in enumerate(labels)], **kw)

def check_pair(label_a, label_b, step):
    g = agree(rows_tbl([label_a]), rows_tbl([label_b]))
    assert g.status == "ok" and g.agreed == 1, (label_a, label_b)
    assert [c.row_label for c in g.table.cells] == [label_a]          # A's label as A printed it
    assert [p[0::3] for p in g.pairs] == [("row", step)]
    return g

def test_step_2_typographic_form():
    g = check_pair("high = better", "high=better", 2)
    assert g.pairs == [("row", "high=better", "high = better", 2)]
    g = check_pair("victim\u2019s age", "victim's age", 2)
    assert g.pairs == [("row", "victim's age", "victim\u2019s age", 2)]
    check_pair("\u201cno\u201d", '"no"', 2)
    check_pair("a \u00d7 b", "a x b", 2)
    check_pair("in/out", "in\u2215out", 2)
    check_pair("victim\u00b4s", "victim's", 2)

def test_step_3_note_marker():
    g = check_pair("Age at marriage", "Age at marriageb", 3)
    assert g.pairs == [("row", "age at marriageb", "age at marriage", 3)]
    check_pair("Policy impact", "Policy impacta b", 3)
    check_pair("Income", "Income\u2020", 3)
    check_pair("Income\u2021\u00a7", "Income", 3)
    # too long a marker, a digit, a short stem: not a note marker (since amendment 1.4 such a lone leftover
    # label pairs only at step 6, in order, and its value decides)
    for x, y in (("Age at marriage", "Age at marriageabcd"), ("Age at marriage", "Age at marriage1"),
                 ("ab", "abc")):
        assert [p[3] for p in agree(rows_tbl([x]), rows_tbl([y])).pairs] == [6], (x, y)

def test_step_4_same_words_other_order():
    g = check_pair("(1) F", "F (1)", 4)
    assert g.pairs == [("row", "f (1)", "(1) f", 4)]
    check_pair("Outcome: child worried / wave 3 only as post",
               "wave 3 only as post / outcome: child worried", 4)

def test_step_5_start_or_end():
    g = check_pair("Age 15 n=156 M(SD)", "Age 15", 5)
    assert g.pairs == [("row", "age 15", "age 15 n=156 m(sd)", 5)]
    check_pair("Number of recidivists / Control", "Control", 5)
    check_pair("Control", "Number of recidivists / Control", 5)

def test_an_ambiguous_candidate_is_not_paired():
    a = rows_tbl(["Men"])
    b = rows_tbl(["Model 1 / Men", "Model 2 / Men"])
    g = agree(a, b)
    assert g.pairs == [] and g.status == "no_agreement"
    g = agree(b, a)                                    # an A label with two B candidates
    assert g.pairs == [] and g.status == "no_agreement"

def test_step_1_pairs_come_first():
    a = rows_tbl(["Men", "Model 1 / Men"])
    assert agree(a, a).pairs == []
    # "men" is already paired by step 1, so it is no candidate for "model 1 / men" under step 5
    g = agree(a, rows_tbl(["Men"]))
    assert g.pairs == [] and g.only_in_a == [CellKey("Model 1 / Men", "All", Role.MEAN)]

def test_rows_and_columns_are_paired_apart():
    a = tbl("descriptive", [("Age", "Age", Role.MEAN, "1")])
    b = tbl("descriptive", [("Agex", "Age", Role.MEAN, "1")])
    assert agree(a, b).pairs == [("row", "agex", "age", 3)]
    # a row label never pairs with a column label
    c = tbl("descriptive", [("Total", "Men", Role.MEAN, "1")])
    d = tbl("descriptive", [("Men", "Total", Role.MEAN, "1")])
    g = agree(c, d)
    assert g.pairs == [] and g.status == "no_agreement"

def test_column_labels_pair_too():
    a = tbl("regression", [("x", "Model 1 (OLS)", Role.COEF, "0.25")])
    b = tbl("regression", [("x", "Model 1", Role.COEF, "0.25")])
    g = agree(a, b)
    assert g.status == "ok" and g.pairs == [("col", "model 1", "model 1 (ols)", 5)]
    assert g.table.cells[0].col_label == "Model 1 (OLS)"

def test_an_empty_label_pairs_only_with_an_empty_label():
    g = agree(rows_tbl([""]), rows_tbl([""]))
    assert g.status == "ok" and g.pairs == []
    # since amendment 1.4 an empty label left over pairs at step 6 only, never at steps 2 to 5
    for other in ("x", "a b", "\u2019", "/", ":", " / "):
        g = agree(rows_tbl([""]), rows_tbl([other]))
        assert [p[3] for p in g.pairs] == [6], other
    assert [p[3] for p in agree(rows_tbl(["x"]), rows_tbl([""])).pairs] == [6]

def test_the_rewrite_reaches_binary_rows_df_and_sum_groups():
    cells = lambda lab: [(lab, "All", Role.MEAN, "0.40"), (lab, "All", Role.SD, "0.49")]
    a = tbl("descriptive", cells("Age at marriage"), binary_rows={"Age at marriage": "1 = yes"})
    b = tbl("descriptive", cells("Age at marriageb"), binary_rows={"Age at marriageb": "1 = yes"})
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 2 and g.pairs == [("row", "age at marriageb", "age at marriage", 3)]
    ai = tbl("descriptive", cells("Count"), integer_rows={"Count": 3})
    bi = tbl("descriptive", cells("Countb"), integer_rows={"Countb": 3})
    assert agree(ai, bi).status == "ok"
    ad = tbl("regression", [("x", "Model 1 (OLS)", Role.COEF, "0.25")], df={"Model 1 (OLS)": 10, "*": 5})
    bd = tbl("regression", [("x", "Model 1", Role.COEF, "0.25")], df={"Model 1": 10, "*": 5})
    assert agree(ad, bd).status == "ok"
    sa = (SumGroup((CellKey("Alpha", "W", Role.COUNT),), CellKey("T", "W", Role.COUNT), True),)
    sb = (SumGroup((CellKey("Alphab", "W", Role.COUNT),), CellKey("T", "W", Role.COUNT), True),)
    a = tbl("crosstab", [("Alpha", "W", Role.COUNT, "5"), ("T", "W", Role.COUNT, "5")], sum_groups=sa)
    b = tbl("crosstab", [("Alphab", "W", Role.COUNT, "5"), ("T", "W", Role.COUNT, "5")], sum_groups=sb)
    g = agree(a, b)
    assert g.status == "ok" and g.table.sum_groups == sa

def test_an_unpaired_binary_row_still_disagrees():
    cells = [("Male", "All", Role.MEAN, "0.40")]
    a = tbl("descriptive", cells, binary_rows={"Male": "1 = yes"})
    b = tbl("descriptive", cells, binary_rows={"Female": "1 = yes"})
    g = agree(a, b)
    assert g.status == "ok" and g.notes_fields == ["binary_rows"] and g.notes_b.binary_rows == {"Female": "1 = yes"}

def test_a_repeated_key_in_one_reading_sets_its_position_aside_in_both():
    a = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.PAREN, "(0.10)"),
                           ("y", "M1", Role.COEF, "0.50"), ("y", "M1", Role.COEF, "0.51"),
                           ("z", "M1", Role.COEF, "1.00")], parens_hold="se")
    b = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.PAREN, "(0.10)"),
                           ("y", "M1", Role.COEF, "0.50"), ("z", "M1", Role.COEF, "1.00")], parens_hold="se")
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 3
    assert [c.row_label for c in g.table.cells] == ["x", "x", "z"]
    assert g.repeated == [CellKey("y", "M1", Role.COEF)]
    assert g.only_in_a == [] and g.only_in_b == [] and g.disagreed == []

def test_repeats_in_both_readings_at_different_positions():
    a = tbl("regression", [("x", "M1", Role.COEF, "1"), ("x", "M1", Role.COEF, "2"), ("y", "M1", Role.COEF, "3"),
                           ("z", "M1", Role.COEF, "4")])
    b = tbl("regression", [("x", "M1", Role.COEF, "1"), ("y", "M1", Role.COEF, "3"), ("y", "M1", Role.COEF, "3"),
                           ("z", "M1", Role.COEF, "4")])
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 1 and [c.row_label for c in g.table.cells] == ["z"]
    assert g.repeated == [CellKey("x", "M1", Role.COEF), CellKey("y", "M1", Role.COEF)]

def test_a_repeat_at_a_position_removes_the_other_roles_there_too():
    a = tbl("descriptive", [("x", "All", Role.MEAN, "1"), ("x", "All", Role.MEAN, "2"), ("x", "All", Role.SD, "3")])
    b = tbl("descriptive", [("x", "All", Role.MEAN, "1"), ("x", "All", Role.SD, "3")])
    g = agree(a, b)
    assert g.status == "no_agreement" and g.total_keys == 2
    assert g.repeated == [CellKey("x", "All", Role.MEAN), CellKey("x", "All", Role.SD)]

def test_every_position_repeated_is_no_agreement():
    a = tbl("regression", [("x", "M1", Role.COEF, "1"), ("x", "M1", Role.COEF, "2")])
    g = agree(a, a)
    assert g.status == "no_agreement" and g.table is None and g.agreed == 0
    assert g.total_keys == 1 and g.repeated == [CellKey("x", "M1", Role.COEF)]

def test_a_key_repeated_in_b_alone_is_found():
    a = tbl("descriptive", [("Age", "All", Role.MEAN, "1"), ("Sex", "All", Role.MEAN, "2")])
    b = tbl("descriptive", [("Age", "All", Role.MEAN, "1"), ("Sex", "All", Role.MEAN, "2"),
                            ("Sex", "All", Role.MEAN, "3")])
    g = agree(a, b)
    assert g.agreed == 1 and g.repeated == [CellKey("Sex", "All", Role.MEAN)]

def test_the_counting_identity_on_a_mixed_case():
    a = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.PAREN, "(0.10)"),
                           ("y", "M1", Role.COEF, "0.50"), ("y", "M1", Role.PAREN, "(0.20)"),
                           ("r", "M1", Role.COEF, "1"), ("r", "M1", Role.COEF, "2"),
                           ("only a", "M1", Role.COEF, "7"), ("only a2", "M1", Role.COEF, "6"),   # two left over
                           ("w", "M1", Role.COEF, "0.9")], parens_hold="se")      # against one: no step 6 (1.4)
    b = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("x", "M1", Role.PAREN, "(0.10)"),
                           ("y", "M1", Role.COEF, "0.51"), ("y", "M1", Role.PAREN, "(0.20)"),
                           ("r", "M1", Role.COEF, "1"),
                           ("only b", "M1", Role.COEF, "8"),
                           ("w", "M1", Role.COEF, "0.9"), ("w", "M1", Role.PAREN, "(0.3)")], parens_hold="se")
    g = agree(a, b)
    assert g.status == "ok"
    n = g.agreed + len(g.disagreed) + len(g.only_in_a) + len(g.only_in_b) + len(g.dropped_with_position) + len(g.repeated)
    assert n == g.total_keys
    assert g.repeated == [CellKey("r", "M1", Role.COEF)]
    assert g.disagreed == [CellKey("y", "M1", Role.COEF)] and g.dropped_with_position == [CellKey("y", "M1", Role.SE), CellKey("w", "M1", Role.COEF)]


# --- Task 71: notes the two readings state differently ----------------------

def test_notes_that_differ_split_and_the_cells_are_compared_as_for_equal_notes():
    a = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("y", "M1", Role.COEF, "0.5")])
    b = tbl("regression", [("x", "M1", Role.COEF, "0.25"), ("y", "M1", Role.COEF, "0.6")],
            significance_line=0.1, tails=1)
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 1 and g.table.notes == a.notes        # the agreed table carries A's notes
    assert g.notes_b == b.notes and g.notes_fields == ["tails", "significance_line"]   # in TableNotes field order
    assert replace(g, notes_b=None, notes_fields=[]) == agree(a, replace(b, notes=a.notes))
    g = agree(a, replace(b, notes=replace(a.notes, quote="Other words for the same notes.")))
    assert g.notes_b is None and g.notes_fields == []

def test_notes_b_are_b_s_notes_after_the_rewrite():
    cells = lambda lab: [(lab, "All", Role.MEAN, "0.40"), (lab, "All", Role.SD, "0.49")]
    a = tbl("descriptive", cells("Age at marriage"), binary_rows={"Age at marriage": "1 = yes"})
    b = tbl("descriptive", cells("Age at marriageb"), binary_rows={"Age at marriageb": "1 = yes"}, n_scope="all_rows")
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 2 and g.notes_fields == ["n_scope"]
    assert g.notes_b.binary_rows == {"age at marriage": "1 = yes"} and g.notes_b.n_scope == "all_rows"

def test_cells_that_disagree_give_the_cell_status_whatever_the_notes():
    a = tbl("descriptive", [("Age at marriage", "All", Role.MEAN, "1"), ("Sex", "All", Role.MEAN, "2"),
                            ("Sex", "All", Role.MEAN, "3")])
    b = tbl("descriptive", [("Age at marriageb", "All", Role.MEAN, "5"), ("Sex", "All", Role.MEAN, "2")], weighted=True)
    g = agree(a, b)
    assert g.status == "no_agreement" and g.table is None
    assert g.disagreed == [CellKey("Age at marriage", "All", Role.MEAN)]
    assert g.pairs == [("row", "age at marriageb", "age at marriage", 3)]       # the pairings made are kept
    assert g.repeated == [CellKey("Sex", "All", Role.MEAN)]
    # the notes that differ are named all the same; B's notes are kept only when the cells agree
    assert g.notes_b is None and g.notes_fields == ["weighted"]
    assert replace(g, notes_fields=[]) == agree(a, replace(b, notes=a.notes))

def test_a_label_paired_at_an_earlier_step_is_no_candidate_at_a_later_one():
    # "Age at marriageb" pairs with "Age at marriage" at step 3 (a note marker); "Age at marriage (years)" would
    # pair with it at step 5 (the same first words) if it were still free. It is not: it stays apart.
    a = tbl("descriptive", [("Age at marriage", "All", Role.MEAN, "1"), ("Female", "All", Role.MEAN, "2")])
    b = tbl("descriptive", [("Age at marriageb", "All", Role.MEAN, "1"), ("Age at marriage (years)", "All", Role.MEAN, "3"),
                            ("Female", "All", Role.MEAN, "2")])
    g = agree(a, b)
    assert g.status == "ok" and g.pairs == [("row", "age at marriageb", "age at marriage", 3)]
    assert g.agreed == 2 and g.only_in_b == [CellKey("Age at marriage (years)", "All", Role.MEAN)] and g.repeated == []
    g = agree(b, a)                                    # the same with the readings the other way round
    assert g.status == "ok" and g.pairs == [("row", "age at marriage", "age at marriageb", 3)]
    assert g.agreed == 2 and g.only_in_a == [CellKey("Age at marriage (years)", "All", Role.MEAN)] and g.repeated == []


# --- Task 73: mathematical heads ---------------------------------------------

def test_delta_and_subscript_marks_pair_labels():
    cols_a = ["\u0394S_r", "\u0394S_r^comp"]
    cols_b = ["\u2206S_r", "\u2206S comp_r"]
    a = tbl("descriptive", [("All", c, Role.MEAN, str(i + 1)) for i, c in enumerate(cols_a)])
    b = tbl("descriptive", [("All", c, Role.MEAN, str(i + 1)) for i, c in enumerate(cols_b)])
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 2
    assert [p[0::3] for p in g.pairs] == [("col", 2), ("col", 4)]
    assert [c.col_label for c in g.table.cells] == cols_a

def test_underscore_alone_does_not_pair_different_words():
    g = agree(rows_tbl(["x_1"]), rows_tbl(["x_2"]))
    assert [p[3] for p in g.pairs] == [6]          # not at step 4 or 5; since amendment 1.4, in order at step 6


def test_align_labels_rewrites_b_onto_a_labels():
    from table_check.gate import align_labels
    a = tbl("regression", [("Age at marriage", "Model 1", Role.COEF, "0.1"), ("Sex", "Model 1", Role.COEF, "0.2")])
    b = tbl("regression", [("Age at marriageb", "MODEL 1", Role.COEF, "0.1"), ("Sex", "Model 1", Role.COEF, "0.3")])
    b2, pairs = align_labels(a, b)
    assert pairs == [("row", "age at marriageb", "age at marriage", 3)]
    assert [(c.row_label, c.col_label, c.raw) for c in b2.cells] == [
        ("age at marriage", "MODEL 1", "0.1"), ("Sex", "Model 1", "0.3")]
    assert agree(a, b).pairs == pairs


# A value one reading writes as "in parentheses", with its own note saying what the parentheses hold,
# and the other reading writes under that very role, is the same cell (medical retest.
from table_check.model import Cell, Table, TableNotes


def _raw(cells, **notes):
    notes.setdefault("quote", "Test note.")
    return Table("P1", "T1", "regression", tuple(Cell(r, c, role, raw) for r, c, role, raw in cells),
                 TableNotes(**notes), ())


def _diff(role, **notes):
    return _raw([("Pain", "Adjusted difference", Role.COEF, "-4.2"), ("Pain", "Adjusted difference", role, "(1.07)")],
                **notes)


def test_paren_with_its_own_note_pairs_with_the_named_role():
    for a, b in ((_diff(Role.PAREN, parens_hold="se"), _diff(Role.SE)),
                 (_diff(Role.SE), _diff(Role.PAREN, parens_hold="se")),
                 (_diff(Role.SE, parens_hold="se"), _diff(Role.PAREN, parens_hold="se"))):
        g = agree(a, b)
        assert g.status == "ok" and g.agreed == 2 and g.total_keys == 2
        assert {c.role for c in g.table.cells} == {Role.COEF, Role.SE}
    g = agree(_diff(Role.PAREN, parens_hold="t"), _diff(Role.T))
    assert g.agreed == 2 and {c.role for c in g.table.cells} == {Role.COEF, Role.T}


def test_paren_is_not_paired_against_another_role_or_without_a_note():
    # the note names t, the other reading says se: not the same cell
    assert agree(_diff(Role.PAREN, parens_hold="t"), _diff(Role.SE)).agreed == 0
    # no note in the reading that wrote "paren": nothing says what it holds
    assert agree(_diff(Role.PAREN), _diff(Role.SE, parens_hold="se")).agreed == 0
    # a confidence interval note names no single role
    assert agree(_diff(Role.PAREN, parens_hold="ci"), _diff(Role.SE)).agreed == 0
    # different numbers still disagree
    b = _raw([("Pain", "Adjusted difference", Role.COEF, "-4.2"), ("Pain", "Adjusted difference", Role.SE, "(1.70)")])
    assert agree(_diff(Role.PAREN, parens_hold="se"), b).agreed == 0


def test_two_paren_readings_are_left_as_they_were():
    g = agree(_diff(Role.PAREN, parens_hold="se"), _diff(Role.PAREN))
    assert g.agreed == 2 and g.notes_fields == ["parens_hold"]
    assert {c.role for c in g.table.cells} == {Role.COEF, Role.PAREN}


def test_paren_pairs_for_z_and_p_notes_too():
    assert agree(_diff(Role.PAREN, parens_hold="z"), _diff(Role.T)).agreed == 2
    assert agree(_diff(Role.PAREN, parens_hold="p"), _diff(Role.P)).agreed == 2


def test_a_reading_with_both_a_paren_cell_and_the_named_role_is_left_alone():
    P, C = "Pain", "Adjusted difference"
    a = _raw([(P, C, Role.COEF, "-4.2"), (P, C, Role.PAREN, "(1.07)"), (P, C, Role.SE, "1.07")], parens_hold="se")
    g = agree(a, _diff(Role.SE))
    assert Role.PAREN in {k.role for k in g.only_in_a} and not g.repeated

# tests/test_gate_1_4.py
"""Amendment 1.4, items R2 and R3: two readings of one table that name its kind differently, or label it
differently, are still compared cell by cell. Only the values decide."""
from dataclasses import replace
from table_check.model import Role, CellKey
from table_check.gate import agree
from tests.builders import tbl


# --- R2: the readings name the kind differently --------------------------------

def test_kinds_that_differ_no_longer_stop_the_comparison():
    a = tbl("descriptive", [("Age", "Mean", Role.MEAN, "34.2"), ("Age", "SD", Role.SD, "8.1")])
    b = replace(a, kind="crosstab")
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 2


def test_regression_wins_when_either_reading_says_regression():
    # the stricter reading: a regression table's standard errors must stand beside a coefficient
    a = tbl("descriptive", [("x", "M1", Role.COEF, "0.25")])
    g = agree(a, replace(a, kind="regression"))
    assert g.table.kind == "regression"
    g = agree(replace(a, kind="regression"), a)
    assert g.table.kind == "regression"


def test_other_identity_differences_still_stop_it():
    a = tbl("descriptive", [("Age", "Mean", Role.MEAN, "34.2")])
    assert agree(a, replace(a, table_id="T9", kind="crosstab")).status == "identity_mismatch"
    assert agree(a, replace(a, paper_id="P9")).status == "identity_mismatch"


def test_values_still_decide_when_kinds_differ():
    a = tbl("descriptive", [("Age", "Mean", Role.MEAN, "34.2")])
    b = tbl("crosstab", [("Age", "Mean", Role.MEAN, "34.3")])
    assert agree(a, b).status == "no_agreement"


# --- R3: labels left unpaired are paired in order ------------------------------

def cells(rows, cols, vals):
    return [(r, c, Role.MEAN, v) for (r, c), v in zip(((r, c) for r in rows for c in cols), vals)]


def test_an_empty_column_head_pairs_with_the_other_readings_only_unpaired_head():
    a = tbl("descriptive", cells(["x", "y"], ["Age-adjusted OR"], ["1.19", "1.18"]))
    b = tbl("descriptive", cells(["x", "y"], [""], ["1.19", "1.18"]))
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 2
    assert ("col", "", "age-adjusted or", 6) in g.pairs
    assert [c.col_label for c in g.table.cells] == ["Age-adjusted OR"] * 2       # A's labels as A printed them


def test_unpaired_rows_pair_in_order_of_first_appearance():
    a = tbl("descriptive", cells(["Rented/social", "Rented/private", "Owned"], ["All"], ["12", "30", "58"]))
    b = tbl("descriptive", cells(["Renteda/social", "Renteda/private", "Owned"], ["All"], ["12", "30", "58"]))
    g = agree(a, b)
    assert g.status == "ok" and g.agreed == 3
    assert [p[1:] for p in g.pairs if p[3] == 6] == [("renteda/social", "rented/social", 6),
                                                     ("renteda/private", "rented/private", 6)]


def test_no_order_pairing_when_the_unpaired_counts_differ():
    a = tbl("descriptive", cells(["p", "q", "Owned"], ["All"], ["12", "30", "58"]))
    b = tbl("descriptive", cells(["r", "Owned"], ["All"], ["12", "58"]))
    g = agree(a, b)
    assert g.agreed == 1 and not [p for p in g.pairs if p[3] == 6]


def test_a_wrong_order_pairing_is_caught_by_the_values():
    # B's two unpaired rows come in the other order: paired in order, their values disagree and both fall
    a = tbl("descriptive", cells(["Alpha", "Beta", "Owned"], ["All"], ["12", "30", "58"]))
    b = tbl("descriptive", cells(["Second", "First", "Owned"], ["All"], ["30", "12", "58"]))
    g = agree(a, b)
    assert g.agreed == 1 and [c.row_label for c in g.table.cells] == ["Owned"]
    assert len(g.disagreed) == 2


def test_order_pairing_comes_after_every_earlier_step():
    # "Model 1" pairs with its note-marked form at step 3; only the leftover pair is made at step 6
    a = tbl("descriptive", cells(["x"], ["Model 1", "Estimate"], ["1", "2"]))
    b = tbl("descriptive", cells(["x"], ["Model 1\u2020", ""], ["1", "2"]))
    g = agree(a, b)
    assert g.agreed == 2
    assert sorted(p[3] for p in g.pairs) == [3, 6]


def test_no_order_pairing_when_neither_dimension_is_anchored():
    # rows and columns both unshared: nothing ties the two readings' positions together
    a = tbl("descriptive", [("Total", "Men", Role.MEAN, "1")])
    b = tbl("descriptive", [("Men", "Total", Role.MEAN, "1")])
    g = agree(a, b)
    assert g.pairs == [] and g.status == "no_agreement"

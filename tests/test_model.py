from table_check.model import Role, Table, TableNotes, Cell, SumGroup, CellKey, resolve_paren_roles, table_to_dict, table_from_dict, save_table, load_table
from tests.builders import tbl, reg1

def test_cell_keeps_raw_and_parses():
    c = Cell("Age", "M1", Role.COEF, "−0.250**")
    assert c.raw == "−0.250**" and str(c.value) == "-0.250" and c.decimals == 3 and c.marker == "**"
    assert c.key == CellKey("Age", "M1", Role.COEF)

def test_resolve_parens_by_notes():
    assert reg1("0.3", "(0.1)", parens_hold="se").get("x", "M1", Role.SE) is not None
    assert reg1("0.3", "(1.7)", parens_hold="z").get("x", "M1", Role.T) is not None
    assert reg1("0.3", "(0.1)", parens_hold=None).get("x", "M1", Role.PAREN) is not None

def test_json_round_trip(tmp_path):
    t = tbl("crosstab", [("A", "W", Role.COUNT, "1,234"), ("Total", "W", Role.COUNT, "2,468")],
            sum_groups=(SumGroup((CellKey("A", "W", Role.COUNT),), CellKey("Total", "W", Role.COUNT), True),),
            star_legend={"†": 0.1}, df={"*": 40}, binary_rows={"A": "1 = yes"})
    save_table(t, tmp_path / "t.json")
    assert load_table(tmp_path / "t.json") == t
    assert table_from_dict(table_to_dict(t)) == t

def test_rows_cols_order():
    t = tbl("descriptive", [("b", "Mean", Role.MEAN, "1"), ("a", "Mean", Role.MEAN, "2"), ("a", "SD", Role.SD, "1")])
    assert t.rows() == ["b", "a"] and t.cols() == ["Mean", "SD"]

import copy, pytest
from table_check.model import InvalidTable

def _good():
    return table_to_dict(tbl("regression", [("x", "M1", Role.COEF, "0.3**"), ("x", "M1", Role.PAREN, "(0.1)")],
        parens_hold="se", star_legend={"*": .05, "**": .01}, tails=2, n=120, n_scope="all_rows", df={"*": 40},
        test_dist="t", coef_scale="linear", ci_level=0.95, ci_method="wald", inference="wald", imputed=False, weighted=False,
        significance_line=0.05, integer_rows={"x": 1}, percent_base="column"))

def test_valid_dict_loads_and_missing_keys_default():
    d = _good(); assert table_from_dict(d) == table_from_dict(copy.deepcopy(d))
    del d["notes"]["tails"]; del d["sum_groups"]
    t = table_from_dict(d); assert t.notes.tails is None and t.sum_groups == ()

@pytest.mark.parametrize("mutate", [
    lambda d: d["notes"].update(weightd=True),                 # misspelled key must not be dropped
    lambda d: d["notes"].update(coefscale="odds_ratio"),
    lambda d: d.update(extra=1),                               # unknown top-level key
    lambda d: d.update(kind="regresion"),
    lambda d: d["notes"].update(tails=3),
    lambda d: d["notes"].update(parens_hold="SE"),
    lambda d: d["notes"].update(test_dist="normal"),
    lambda d: d["notes"].update(coef_scale="log_odds"),
    lambda d: d["notes"].update(ci_method="exact"),
    lambda d: d["notes"].update(inference="percentile"),
    lambda d: d["notes"].update(n_scope="some_rows"),
    lambda d: d["notes"].update(percent_base="cell"),
    lambda d: d["notes"].update(star_legend={"*": 5}),         # a level must be a proportion, not a percent
    lambda d: d["notes"].update(star_legend={"*": 0}),
    lambda d: d["notes"].update(ci_level=95),
    lambda d: d["notes"].update(significance_line=1.0),
    lambda d: d["notes"].update(n=0),
    lambda d: d["notes"].update(n=12.5),
    lambda d: d["notes"].update(df={"*": 0}),
    lambda d: d["notes"].update(integer_rows={"x": 0}),
    lambda d: d["notes"].update(weighted="yes"),
    lambda d: d["notes"].update(imputed="yes"),
    lambda d: d["cells"][0].__setitem__(2, "coefficient"),
])
def test_strict_loading_rejects(mutate):
    d = _good(); mutate(d)
    with pytest.raises(InvalidTable): table_from_dict(d)


def test_sum_group_evidence_flags():
    g = SumGroup((CellKey("A", "W", Role.COUNT),), CellKey("Total", "W", Role.COUNT), exhaustive=True, exclusive=True)
    t = tbl("crosstab", [("A", "W", Role.COUNT, "5"), ("Total", "W", Role.COUNT, "9")], sum_groups=(g,))
    d = table_to_dict(t)
    assert d["sum_groups"][0]["exhaustive"] is True and d["sum_groups"][0]["exclusive"] is True
    assert table_from_dict(d) == t and resolve_paren_roles(t).sum_groups[0].exclusive is True
    del d["sum_groups"][0]["exhaustive"]; del d["sum_groups"][0]["exclusive"]
    back = table_from_dict(d).sum_groups[0]; assert back.exhaustive is False and back.exclusive is False
    for key, bad in (("exclusive", "yes"), ("exhaustive", 1), ("exclusve", True)):
        e = table_to_dict(t); e["sum_groups"][0][key] = bad
        with pytest.raises(InvalidTable): table_from_dict(e)

def _legend_table(legend):
    return table_from_dict({"paper_id": "P", "table_id": "T", "kind": "regression", "cells": [],
                            "notes": {"quote": "q", "star_legend": legend}, "sum_groups": []})

def test_star_legend_keys_are_normalised_and_equal_keys_merge():
    assert _legend_table({"∗": 0.05, "∗∗": 0.01}).notes.star_legend == {"*": 0.05, "**": 0.01}
    assert _legend_table({"∗": 0.05, "*": 0.05}).notes.star_legend == {"*": 0.05}
    assert _legend_table({"*": 0.05, "**": 0.01, "†": 0.1}).notes.star_legend == {"*": 0.05, "**": 0.01, "†": 0.1}

def test_star_legend_two_levels_for_one_marker_refused():
    with pytest.raises(InvalidTable, match="star_legend has two entries for one marker"):
        _legend_table({"∗": 0.05, "*": 0.01})

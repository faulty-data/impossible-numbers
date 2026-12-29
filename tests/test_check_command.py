"""The one-table command on the made-up example tables."""
import json
from pathlib import Path

from table_check.__main__ import main

EX = Path(__file__).resolve().parents[1] / "examples"


def test_the_planted_star_error_is_flagged(capsys):
    assert main(["check", str(EX / "regression-with-error.json")]) == 0
    out = capsys.readouterr().out
    assert "EXAMPLE T1: flags" in out and "FLAG: stars at Age" in out and "cannot all be correct" in out


def test_the_clean_table_is_clean(capsys):
    assert main(["check", str(EX / "regression-clean.json")]) == 0
    out = capsys.readouterr().out
    assert "EXAMPLE T2: clean" in out and "FLAG" not in out


def test_the_impossible_sd_of_a_yes_no_variable_is_flagged_as_json(capsys):
    assert main(["check", str(EX / "descriptive-with-error.json"), "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["status"] == "flags" and [f["check"] for f in d["flags"]] == ["binary_sd"]


def test_a_cell_the_two_typings_disagree_on_is_not_tested(tmp_path, capsys):
    a = json.loads((EX / "regression-with-error.json").read_text(encoding="utf-8"))
    a["cells"][0][3] = "0.310***"
    other = tmp_path / "second.json"
    other.write_text(json.dumps(a), encoding="utf-8")
    assert main(["check", str(EX / "regression-with-error.json"), str(other)]) == 0
    out = capsys.readouterr().out
    assert "FLAG" not in out and "relations tested: 1" in out and "typed once" not in out


def test_a_file_that_is_not_a_table_is_refused(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text('{"paper_id": "X"}', encoding="utf-8")
    assert main(["check", str(bad)]) == 2
    assert "InvalidTable" in capsys.readouterr().err


def test_the_odds_ratio_example_flags_only_the_planted_row(capsys):
    from table_check.__main__ import main
    assert main(["check", str(EX / "odds-ratio-with-error.json")]) == 0
    out = capsys.readouterr().out
    assert "FLAG" in out and "Female" in out and "Treatment /" not in out and "Age /" not in out


def test_a_cell_typed_as_a_number_is_refused_in_plain_words(tmp_path, capsys):
    import json
    from table_check.__main__ import main
    bad = {"paper_id": "E", "table_id": "T", "kind": "regression", "cells": [["X", "M1", "coef", 0.5]]}
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    assert main(["check", str(p)]) == 2
    assert "must be text in quotes" in capsys.readouterr().err
    bad = {"paper_id": "E", "table_id": "T", "kind": "regression", "cells": [], "notes": {"star_legend": ["*"]}}
    p.write_text(json.dumps(bad), encoding="utf-8")
    assert main(["check", str(p)]) == 2

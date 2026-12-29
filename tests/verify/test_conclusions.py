# tests/verify/test_conclusions.py
"""Amendment 1.4, item R4: the conclusion filter decides by code whether a flag's result is named in the
abstract or the conclusions."""
from table_check.verify.conclusions import distinctive, key_sections, named

PAPER = ["A title", "Abstract", "Victims who sought psychological help reported lower trust (b = -1.10).",
         "Income was unrelated to trust.", "Introduction", "Body text about many things.", "More body.",
         "Methods text.", "Results text.", "Discussion",
         "Seeking psychological help was linked to lower institutional trust.", "Limitations apply."]


def test_sections_are_found_by_their_headings():
    abstract, conclusion, found = key_sections(PAPER)
    assert found and "psychological help" in abstract and "Introduction" not in abstract
    assert conclusion.startswith("Seeking psychological") and "Limitations" in conclusion


def test_an_abstract_set_on_its_heading_line():
    lines = ["Abstract This study finds that tenure lowers turnover.", "Keywords: tenure", "Introduction"] + ["x"] * 6
    abstract, _, found = key_sections(lines)
    assert found and abstract.startswith("This study finds")


def test_summary_statistics_is_no_heading():
    lines = ["Summary statistics for the sample", "x", "y"]
    assert key_sections(lines) == ("", "", False)


def test_a_flag_on_a_named_result_is_key_by_words():
    abstract, conclusion, found = key_sections(PAPER)
    v = named([("Model 4: Psychological help", "-1.10*")], abstract, conclusion, found)
    assert v["verdict"] == "key"


def test_a_flag_whose_number_is_quoted_is_key_by_number():
    abstract, conclusion, found = key_sections(PAPER)
    v = named([("Row we cannot name", "\u22121.10**")], abstract, conclusion, found)
    assert v == {"verdict": "key", "by": "number", "match": "1.10"}


def test_a_constant_is_never_key():
    abstract, conclusion, found = key_sections(PAPER)
    assert distinctive("Constant") == [] and distinctive("Model 2: Intercept") == []
    assert named([("Constant", "2.31***")], abstract, conclusion, found)["verdict"] == "not_key"


def test_two_distinctive_words_must_appear_when_the_label_has_two():
    abstract, conclusion, found = key_sections(PAPER)
    assert named([("Psychological distress", "0.41")], abstract, conclusion, found)["verdict"] == "not_key"
    assert named([("Institutional trust in police", "0.41")], abstract, conclusion, found)["verdict"] == "key"


def test_a_constant_is_not_key_even_when_its_number_is_quoted():
    abstract, conclusion, found = key_sections(["Abstract", "The baseline was 2.315 in all.", "Introduction"])
    assert named([("Constant", "2.315***")], abstract, conclusion, found)["verdict"] == "not_key"


def test_short_numbers_point_at_nothing():
    abstract, conclusion, found = key_sections(["Abstract", "The effect was 1 and 0.5 and 0.15 and 12.", "Introduction"])
    assert named([("x", "0.5*"), ("y", "12"), ("z", "0.15")], abstract, conclusion, found)["verdict"] == "not_key"


def test_no_sections_found_goes_the_papers_way():
    assert named([("Constant", "2.31")], "", "", False)["verdict"] == "unknown"


def test_sort_run_orders_key_flags_first(tmp_path, monkeypatch):
    import json
    from table_check.verify import conclusions as C
    (tmp_path / "verified").mkdir()
    for fid, label in (("a", "Constant"), ("b", "Psychological help")):
        (tmp_path / "verified" / f"{fid}.json").write_text(json.dumps(
            {"flag_id": fid, "paper_id": "P1", "table_id": "T1", "tier": 1,
             "cells": [[f"{label} / M1 / coef", "1.234*"]]}), encoding="utf-8")
    monkeypatch.setattr("table_check.reading.paper.open_paper", lambda c, p: (b"", {}))
    monkeypatch.setattr("table_check.reading.paper.read_frames", lambda d: (None, []))
    monkeypatch.setattr("table_check.reading.context.paper_lines", lambda f, r: PAPER)
    out = C.sort_run(tmp_path, tmp_path)
    assert [f["flag_id"] for f in out["flags"]] == ["b", "a"]
    assert out["counts"] == {"key": 1, "not_key": 1, "unknown": 0}
    assert out["shared_data"]["P1"] == {"links": [], "statement": None}

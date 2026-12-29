# tests/calib/test_score.py
import json
import pytest
from table_check.calib.keys import KeyTable, key_to_dict
from table_check.calib.score import RealReport, real_report_dict, real_report_text, score_real
from table_check.corpus import write_json
from table_check.model import table_from_dict, table_to_dict
from table_check.params import Params
from table_check.reading.context import write_context
from table_check.reading.cut import cut_paper
from tests.reading.pdfmaker import corpus_with, sample_paper
from tests.reading.test_paper import needs_pdf
def table(rows, legend=None, quote=""):
    notes = {"quote": quote or ("* p < .05" if legend else ""), **({"star_legend": legend} if legend else {})}
    return table_from_dict({"paper_id": "W1", "table_id": "T1", "kind": "regression",
                            "cells": [[r, "Model 1", "coef", v] for r, v in rows], "notes": notes, "sum_groups": []})
def key(rows, head=(("", "Model 1"),)):
    return key_to_dict(KeyTable("Table 1", "Regression", "", head, tuple(rows)))
@pytest.fixture
def folders(tmp_path):
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    t, cal, tr = tmp_path / "t", tmp_path / "cal", tmp_path / "tr"
    cut_paper(tmp_path / "c", "W1", t)
    write_context(tmp_path / "c", "W1", t, 16000)
    for pair, kind in (("W1.T1", "regression"), ("W1.T2", "descriptive"), ("W1.T3", "other")):
        write_json(t / "routes" / f"{pair}.json", {"pair_id": pair, "kind": kind, "forwarded": kind != "other", "attempts": 1})
    write_json(cal / "keys" / "W1.T1.json", key([("Age", "0.183***")]))
    write_json(cal / "keys" / "W1.T2.json", key([("Age", "99.9")], head=(("", "Mean"),)))
    write_json(cal / "keys" / "W1.T3.json", key([("Age", "1.20")]))
    write_json(cal / "keys" / "W1.T9.json", key([("Age", "1.0")]))
    write_json(tr / "W1.T1.a.json", table_to_dict(table([("Age", "0.183***")])))
    write_json(tr / "W1.T1.b.json", table_to_dict(table([("Age", "0.188***"), ("Sex", "0.5")])))
    for pair in ("W1.T2",):
        for x in "ab":
            write_json(tr / f"{pair}.{x}.json", table_to_dict(table([("Age", "99.9")])))
    return cal, t, tr
@needs_pdf
def test_routing_and_location_losses_counted(folders):
    cal, t, tr = folders
    r = score_real(cal, t, tr, Params())
    assert (r.keys, r.not_located, r.not_routed, r.not_read, r.key_differs, r.scored) == (4, 1, 1, 0, 1, 1)
    assert [(x["pair_id"], x["outcome"], x["numbers"]) for x in r.tables] == [
        ("W1.T1", "scored", 1), ("W1.T2", "key_differs", 1), ("W1.T3", "not_routed", 1), ("W1.T9", "not_located", 1)]
    assert r.not_routed_by == {"other": 1, "unreadable": 0, "no_route": 0} and r.routed_out_with_numbers == 0
@needs_pdf
def test_cells_scored_against_the_key(folders):
    cal, t, tr = folders
    r = score_real(cal, t, tr, Params())
    assert r.cells == {"a": [1, 1], "b": [0, 1]} and r.both_right == 0
    assert r.extras == {"a": 0, "b": 2} and r.agreed_not_in_key == 0          # b's wrong Age and its Sex row
    assert r.gate == {"disagreed": 1} and r.alarms == []
@needs_pdf
def test_key_differs_from_pdf_text_excluded(folders):
    cal, t, tr = folders
    r = score_real(cal, t, tr, Params())
    assert next(x for x in r.tables if x["pair_id"] == "W1.T2") == {
        "pair_id": "W1.T2", "outcome": "key_differs", "numbers": 1, "missing": 1, "status": "skipped_unexplained"}
@needs_pdf
def test_notes_and_sources_scored(folders):
    cal, t, tr = folders
    write_json(cal / "keys" / "W1.T1.notes.json", {"notes": table_to_dict(table([], legend={"*": 0.05}))["notes"]})
    write_json(tr / "W1.T1.a.json", table_to_dict(table([("Age", "0.183***")], legend={"*": 0.05})))
    write_json(tr / "W1.T1.a.sources.json", [{"field": "star_legend", "where": "table", "words": "0.183***"},
                                             {"field": "star_legend", "where": "paper", "words": "age matters"},
                                             {"field": "star_legend", "where": "paper", "words": "not in this paper"}])
    r = score_real(cal, t, tr, Params())
    assert r.notes_tables == 1 and r.notes == {"right": 1, "wrong": 0, "missed": 1}
    assert r.sources == {"total": 3, "in_table": 1, "in_paper": 1, "not_found": 1}
@needs_pdf
def test_missing_transcript_is_not_read(folders):
    cal, t, tr = folders
    (tr / "W1.T1.b.json").unlink()
    r = score_real(cal, t, tr, Params())
    assert (r.not_read, r.scored) == (1, 0) and r.cells == {"a": [0, 0], "b": [0, 0]}
def test_empty_report():
    assert RealReport().keys == 0 and RealReport().spent_nano == 0
@needs_pdf
def test_key_matching_ignores_spaces_and_marks_and_allows_a_few_misses(folders):
    from table_check.calib.score import _squash
    cal, t, tr = folders
    assert _squash(" −0.183 *** ") == _squash("-0.183") == "-0.183"
    rows = [("Age", "0.183†")] + [(f"R{i}", "0.183") for i in range(19)] + [("Sex", "77.7")]   # 20 of 21 found
    write_json(cal / "keys" / "W1.T1.json", key(rows))
    r = score_real(cal, t, tr, Params())
    assert next(x for x in r.tables if x["pair_id"] == "W1.T1")["outcome"] == "scored"
    write_json(cal / "keys" / "W1.T1.json", key(rows[:5] + [("Sex", "77.7")]))                    # 5 of 6
    r = score_real(cal, t, tr, Params())
    assert next(x for x in r.tables if x["pair_id"] == "W1.T1")["outcome"] == "key_differs"
@needs_pdf
def test_routed_out_tables_with_numbers_are_counted(folders):
    cal, t, tr = folders
    write_json(cal / "keys" / "W1.T3.json", key([("Age", "1.20 (0.30) 0.05")]))
    r = score_real(cal, t, tr, Params())
    assert r.routed_out_with_numbers == 1
# ---- fix round 1
from types import SimpleNamespace
from table_check.calib.score import _found_in, _squash, real_report_dict, real_report_text
from table_check.llm.ledger import CallLedger, CallRecord
from table_check.llm.prices import Usage
def _stub_outcome(status, flags=(), held=(), aside=(), problems=()):
    return SimpleNamespace(status=status, flags=list(flags), held_flags=list(held), set_aside_flags=list(aside), problems=list(problems))
def _flag(name):
    return SimpleNamespace(check=name)
@needs_pdf
def test_exception_status_tables_are_listed_and_never_called_none(folders, monkeypatch):
    cal, t, tr = folders
    monkeypatch.setattr("table_check.calib.score.run_table", lambda a, b, p: _stub_outcome(
        "exception", held=[_flag("sum_check"), _flag("sum_check")], aside=[_flag("range_check")]))
    r = score_real(cal, t, tr, Params())
    names = ["range_check (set aside)", "sum_check (held)", "sum_check (held)"]
    assert r.alarms == [("W1.T1", names), ("W1.T2", names)]          # T2 is read too, though its key differs
    text = real_report_text(r)
    assert "W1.T1" in text and "none raised" not in text and "set aside" in text
@needs_pdf
def test_incoherent_tables_are_listed_with_their_problems(folders, monkeypatch):
    cal, t, tr = folders
    monkeypatch.setattr("table_check.calib.score.run_table", lambda a, b, p: _stub_outcome("incoherent", problems=["rows do not add"]))
    r = score_real(cal, t, tr, Params())
    assert r.alarms == [("W1.T1", ["incoherent: rows do not add"]), ("W1.T2", ["incoherent: rows do not add"])]
def test_the_text_never_says_clean_or_passed():
    text = real_report_text(RealReport(gate={"clean": 2, "exception": 1, "flags": 1, "disagreed": 1, "incoherent": 1,
                                             "untestable": 1, "skipped_unexplained": 1}))
    low = text.lower()
    assert "clean" not in low and "no errors" not in low and "passed" not in low
    assert "checked, no alarm raised 2" in text
    assert real_report_dict(RealReport(gate={"clean": 2}))["gate"] == {"clean": 2}
@needs_pdf
def test_a_note_set_where_the_key_leaves_the_default_is_wrong(folders):
    cal, t, tr = folders
    write_json(cal / "keys" / "W1.T1.notes.json", {"notes": table_to_dict(table([]))["notes"]})
    write_json(tr / "W1.T1.a.json", table_to_dict(table([("Age", "0.183***")], legend={"*": 0.05})))
    r = score_real(cal, t, tr, Params())
    assert r.notes == {"right": 0, "wrong": 1, "missed": 0} and r.notes_tables == 1 and r.notes_keys == 1
@needs_pdf
def test_no_text_layer_tables_have_their_own_outcome_and_are_scored_apart(folders):
    cal, t, tr = folders
    write_json(t / "routes" / "W1.T1.json", {"pair_id": "W1.T1", "kind": None, "forwarded": True, "attempts": 0, "no_text_layer": True})
    for k in t.glob("crops/W1.T1.p*.txt"):
        k.write_text("", encoding="utf-8")
    r = score_real(cal, t, tr, Params())
    assert next(x for x in r.tables if x["pair_id"] == "W1.T1") == {
        "pair_id": "W1.T1", "outcome": "no_text_layer", "numbers": 1, "a": [1, 1], "b": [0, 1], "status": "disagreed"}
    assert r.no_text_layer == 1 and r.scored == 0 and r.key_differs == 1
    assert r.cells == {"a": [0, 0], "b": [0, 0]}
    assert r.other["no_text_layer"].cells == {"a": [1, 1], "b": [0, 1]} and r.other["no_text_layer"].gate == {"disagreed": 1}
    assert "no text layer" in real_report_text(r).lower()
@needs_pdf
def test_not_located_reasons_split(folders):
    cal, t, tr = folders
    import json as _j
    p = t / "regions" / "W1.json"
    d = _j.loads(p.read_text(encoding="utf-8"))
    d["tables"][2]["cut"] = "cut_failed"
    write_json(p, d)
    write_json(cal / "keys" / "W1.T3.json", key([("Age", "1.20")]))
    r = score_real(cal, t, tr, Params())
    why = {x["pair_id"]: x.get("why") for x in r.tables if x["outcome"] == "not_located"}
    assert why == {"W1.T3": "not_cut", "W1.T9": "not_found"}
    assert r.not_located_by == {"not_found": 1, "not_cut": 1, "regions_unreadable": 0, "paper_not_read": 0} and r.not_located == 2
    assert "not cut" in real_report_text(r) and "not found" in real_report_text(r)
@needs_pdf
def test_a_key_that_cannot_be_read_is_counted_and_does_not_stop_the_report(folders):
    cal, t, tr = folders
    (cal / "keys" / "W1.T1.json").write_text("{not json", encoding="utf-8")
    write_json(cal / "keys" / "W1.T2.json", {"label": "x"})
    r = score_real(cal, t, tr, Params())
    assert r.key_unreadable == 2 and r.keys == 4
    assert next(x for x in r.tables if x["pair_id"] == "W1.T1") == {"pair_id": "W1.T1", "outcome": "key_unreadable", "numbers": 0}
    assert "cannot be read" in real_report_text(r)
@needs_pdf
def test_agreed_not_in_key_is_counted(folders):
    cal, t, tr = folders
    for x in "ab":
        write_json(tr / f"W1.T1.{x}.json", table_to_dict(table([("Age", "0.188***")])))
    r = score_real(cal, t, tr, Params())
    assert r.agreed_not_in_key == 1 and r.extras == {"a": 1, "b": 1} and r.cells == {"a": [0, 1], "b": [0, 1]}
@needs_pdf
def test_spent_from_real_ledgers_deduplicated(folders):
    cal, t, tr = folders
    rec = lambda n: CallRecord("route", "claude-haiku-5-5", "W1.T1", "r", 1, Usage(1, 1, 0, 0), n, False, "ok", "x")
    CallLedger(t / "calls.sqlite").record(rec(1500))
    CallLedger(tr / "calls.sqlite").record(rec(2500))
    r = score_real(cal, t, tr, Params())
    assert r.spent_nano == 4000 and r.ledgers_found == 2
    r2 = score_real(cal, t, t, Params())
    assert r2.spent_nano == 1500 and r2.ledgers_found == 1
    assert "no ledger found" in real_report_text(RealReport())
def test_found_only_where_not_beside_a_digit_or_point():
    assert not _found_in("12", _squash("0.1234")) and _found_in("12", _squash("( 12 )"))
    assert not _found_in("12", _squash("312")) and _found_in("12", _squash("1.5 x 12"))
    assert _found_in("0.183", _squash("x 0.183 ***"))
@needs_pdf
def test_text_labels_denominators_and_totals(folders):
    cal, t, tr = folders
    text = real_report_text(score_real(cal, t, tr, Params()))
    assert "of the 1 key numbers in the 1 scored tables" in text
    assert "Key numbers in the 4 keys that could be read: 4" in text and "numbers unknown for 0 keys that cannot be read" in text
# ---- fix round 2
@needs_pdf
def test_a_damaged_regions_file_is_named_as_such(folders):
    cal, t, tr = folders
    (t / "regions" / "W1.json").write_text("{bad", encoding="utf-8")
    r = score_real(cal, t, tr, Params())
    assert {x["pair_id"]: x["why"] for x in r.tables} == {
        "W1.T1": "regions_unreadable", "W1.T2": "regions_unreadable", "W1.T3": "regions_unreadable", "W1.T9": "regions_unreadable"}
    assert r.not_located_by == {"not_found": 0, "not_cut": 0, "regions_unreadable": 4, "paper_not_read": 0}
    assert "regions file cannot be read 4" in real_report_text(r)
@needs_pdf
def test_unknown_numbers_of_unreadable_keys_are_said(folders):
    cal, t, tr = folders
    (cal / "keys" / "W1.T1.json").write_text("{not json", encoding="utf-8")
    text = real_report_text(score_real(cal, t, tr, Params()))
    assert "in the 3 keys that could be read: 3" in text and "numbers unknown for 1 keys that cannot be read" in text
def test_a_match_right_after_a_minus_is_refused():
    assert not _found_in("0.5", _squash("-0.5")) and not _found_in("0.5", _squash("\u22120.5"))
    assert _found_in("-0.5", _squash("\u22120.5")) and _found_in("0.5", _squash("(0.5)"))

# ---- final fix wave
@needs_pdf
def test_each_scored_table_carries_its_gate_status_code(folders):
    cal, t, tr = folders
    r = score_real(cal, t, tr, Params())
    by = {x["pair_id"]: x for x in r.tables}
    assert by["W1.T1"]["status"] == "disagreed" and by["W1.T2"]["status"] == "skipped_unexplained"
    assert "status" not in by["W1.T3"] and "status" not in by["W1.T9"]            # lost before reading: no status
    assert real_report_dict(r)["tables"][0]["status"] == "disagreed"
    assert "clean" not in real_report_text(r).lower()
@needs_pdf
def test_keys_of_a_paper_the_cut_could_not_read_are_counted_as_such(folders):
    cal, t, tr = folders
    write_json(cal / "keys" / "W2.T1.json", key([("Age", "1.0")]))
    write_json(cal / "keys" / "W2.T2.json", key([("Age", "2.0")]))
    before = score_real(cal, t, tr, Params())
    assert before.not_located_by["not_found"] == 3 and before.not_located_by["paper_not_read"] == 0     # no cut.json: as before
    write_json(t / "cut.json", {"papers_not_read": ["W2"]})
    r = score_real(cal, t, tr, Params())
    assert r.not_located_by == {"not_found": 1, "not_cut": 0, "regions_unreadable": 0, "paper_not_read": 2}
    assert {x["pair_id"]: x["why"] for x in r.tables if x["pair_id"].startswith("W2")} == {
        "W2.T1": "paper_not_read", "W2.T2": "paper_not_read"}
    assert "paper could not be read 2" in real_report_text(r) and r.not_located == 3
def test_lookalike_legend_key_matches_plain_reading():
    from table_check.calib.score import _notes_of, _score_notes
    from collections import Counter
    class S: notes = Counter()
    key = _notes_of({"quote": "q", "star_legend": {"∗": 0.1}})
    reading = _notes_of({"quote": "q", "star_legend": {"*": 0.1}})
    stats = S(); stats.notes = Counter()
    _score_notes(stats, key, reading, _notes_of({}))
    assert stats.notes["right"] == 1 and stats.notes["wrong"] == 0 and stats.notes["missed"] == 0


# ---- Task 68: like with like
def _t68_found(needle, text):
    from table_check.calib.score import _found_in, _prepare
    return _found_in(needle, _prepare(text))


def test_found_in_holds_numbers_set_apart_by_white_space():
    line = "Engineering 14.5 14 88 17,777"
    for n in ("14.5", "14", "88", "17,777"):
        assert _t68_found(n, line)
    assert _t68_found("(0.20)", "( 0.20 )") and _t68_found("1.50***", "1.50 ***")
    assert _t68_found("-0.35", "\u22120.35") and _t68_found("17,777", "17, 777")
    assert _t68_found("(0.20)", "0.15(0.20)")


def test_found_in_refuses_run_together_and_neighbouring_digits():
    assert not _t68_found("1414", "14 14")
    for text in ("214", "14.5", "1414", "-14"):
        assert not _t68_found("14", text)
    assert _t68_found("14", "x 14") and _t68_found("14", "14") and _t68_found("14", "(14)")


def _tok(path, row="Age", section="", printed="1.0"):
    from table_check.calib.keys import KeyToken
    return KeyToken(section, row, tuple(path), printed)


def _cell(row, col, raw="1.0"):
    return SimpleNamespace(row_label=row, col_label=col, raw=raw)


def _m(path, col, mixed=frozenset(), row="Age", section="", label_row="Age"):
    from table_check.calib.score import _matches
    return _matches(_cell(label_row, col), _tok(path, row, section), _printed(), mixed)


def _printed():
    from table_check.calib.score import _printed_ok
    return _printed_ok("1.0")


def test_column_labels_follow_the_readers_rules():
    assert _m(("N",), "")
    assert _m(("Men", "Model 1", "b"), "Men / Model 1")
    assert _m(("Model 1", "SE"), "Model 1")
    assert _m(("Model 1", "b (SE)"), "Model 1")
    assert _m(("Mean/%",), "")
    assert _m(("Min.",), "")
    assert not _m(("Model 1", "b"), "Model 2") and not _m(("Model 1", "b"), "")
    assert _m(("Model 1", "b"), "Model 1") and _m((), "anything")


def test_mixed_head_rows_make_every_head_in_them_a_sub_head():
    from table_check.calib.score import _mixed_heads
    mixed = _mixed_heads((("Variable", "Odds Ratio", "SE", "P"),))
    assert _m(("Odds Ratio",), "", mixed) and not _m(("Odds Ratio",), "")
    assert _m(("Odds Ratio", "SE"), "", mixed)
    none = _mixed_heads((("Variable", "Model 1", "Model 2"),))
    assert none == frozenset() and not _m(("Model 1",), "", none) and _m(("Model 1",), "Model 1", none)


def test_row_labels_may_carry_the_section():
    assert _m(("Model 1",), "Model 1", row="Employed", section="Mother", label_row="Employed")
    assert _m(("Model 1",), "Model 1", row="Employed", section="Mother", label_row="Mother: Employed")
    assert not _m(("Model 1",), "Model 1", row="Employed", section="Mother", label_row="Father: Employed")
    assert not _m(("Model 1",), "Model 1", row="Employed", section="", label_row="Mother: Employed")


def test_sub_head_list_is_the_prompts():
    from table_check.calib.score import _SUBHEADS, _is_subhead
    from table_check.reading import prompts
    text = " ".join(prompts._TASK.split())
    start = text.index("only names the kind of value in its column: ") + len("only names the kind of value in its column: ")
    sentence = text[start:text.index(". A sub-head decides")]
    assert len(_SUBHEADS) == 28
    assert [e for e in sentence.split(", ")] == list(_SUBHEADS)
    for yes in ("b (SE)", "n (%)", "Mean/%", "M(SD)", "Min."):
        assert _is_subhead(yes)
    for no in ("Model 1", "Odds Ratio", "Unadjusted OR (95% CI)", "Age 15 n=156 M(SD)"):
        assert not _is_subhead(no)


@needs_pdf
def test_calibrate_real_compares_like_with_like(folders):
    cal, t, tr = folders
    (t / "crops" / "W1.T1.p1.txt").write_text("Table 1\nN\nAge 14 88 17\n", encoding="utf-8")
    (t / "crops" / "W1.T2.p1.txt").write_text("Table 2\nOdds Ratio SE P\nAge 1.50 0.20 0.03\n", encoding="utf-8")
    write_json(cal / "keys" / "W1.T1.json", key_to_dict(KeyTable("Table 1", "", "", (("", "N"),), (
        ("Age", "14"), ("Sex", "88"), ("Job", "17")))))
    write_json(cal / "keys" / "W1.T2.json", key_to_dict(KeyTable("Table 2", "", "", (("", "Odds Ratio", "SE", "P"),), (
        ("Age", "1.50", "0.20", "0.03"),))))

    def read(rows, pair):
        return table_from_dict({"paper_id": "W1", "table_id": pair.split(".")[1], "kind": "regression",
                                "cells": [[r, "", role, v] for r, role, v in rows], "notes": {"quote": ""},
                                "sum_groups": []})
    one = [("Age", "coef", "14"), ("Sex", "coef", "88"), ("Job", "coef", "17")]
    two = [("Age", "coef", "1.50"), ("Age", "coef", "0.20"), ("Age", "coef", "0.03")]
    for x in "ab":
        write_json(tr / f"W1.T1.{x}.json", table_to_dict(read(one, "W1.T1")))
        write_json(tr / f"W1.T2.{x}.json", table_to_dict(read(two, "W1.T2")))
    r = score_real(cal, t, tr, Params())
    by = {x["pair_id"]: x for x in r.tables}
    assert by["W1.T1"]["outcome"] == "scored" and by["W1.T2"]["outcome"] == "scored"
    assert by["W1.T1"]["a"] == [3, 3] and by["W1.T1"]["b"] == [3, 3]
    assert by["W1.T2"]["a"] == [3, 3] and by["W1.T2"]["b"] == [3, 3]
    assert r.key_differs == 0 and r.scored == 2


# ---- Task 68, fix round 1
def _reader(cells, tokens, mixed):
    from table_check.calib.score import _printed_ok, _score_reader
    table = SimpleNamespace(cells=cells)
    return _score_reader(table, tokens, [_printed_ok(t.printed) for t in tokens], mixed)


_SE_P = (_tok(("Odds Ratio", "SE"), printed="0.20"), _tok(("Odds Ratio", "P"), printed="0.20"))
_MIXED = frozenset({"odds ratio", "se", "p"})


def test_one_cell_counts_for_one_key_number():
    hit, extra = _reader([_cell("Age", "", "0.20")], list(_SE_P), _MIXED)
    assert len(hit) == 1 and extra == []
    hit, extra = _reader([_cell("Age", "", "0.20"), _cell("Age", "", "0.20")], list(_SE_P), _MIXED)
    assert hit == {0, 1} and extra == []


@pytest.mark.parametrize("swap", [False, True])
def test_the_count_does_not_depend_on_cell_order(swap):
    cells = [_cell("Age", "", "0.20"), _cell("Age", "SE", "0.20")]
    hit, extra = _reader(cells[::-1] if swap else cells, list(_SE_P), _MIXED)
    assert hit == {0, 1} and extra == []


def test_a_cell_that_loses_its_token_is_not_an_extra():
    hit, extra = _reader([_cell("Age", "", "0.20"), _cell("Age", "", "0.20"), _cell("Age", "", "0.20")],
                         list(_SE_P), _MIXED)
    assert len(hit) == 2 and extra == []


def test_a_reader_who_copies_the_sign_of_a_spaced_minus_in_the_key_is_credited():
    from table_check.calib.keys import key_tokens
    tokens = key_tokens(KeyTable("Table 1", "", "", (("", "Model 1"),), (("Age", "− 0.80**"),)))
    assert [t.printed for t in tokens] == ["−0.80**"]
    assert _reader([_cell("Age", "Model 1", "−0.80**")], tokens, frozenset()) == ({0}, [])
    assert _reader([_cell("Age", "Model 1", "0.80**")], tokens, frozenset())[0] == set()     # no sign: not credited


def test_plus_minus_cuts_a_head_and_the_first_column_is_the_stub():
    from table_check.calib.score import _is_subhead, _mixed_heads
    assert _is_subhead("Mean \u00b1 SD")
    mixed = _mixed_heads((("Mean", "Model 1", "Model 2"),))
    assert mixed == frozenset() and not _m(("Model 1",), "", mixed)


# ---- whole-branch review 3: flags raised under one reading's notes only
def _legend_reading(legend):
    """W1.T1 read with its standard error; |t| is about 2, so *** holds at .05 and not at .001."""
    return table_from_dict({"paper_id": "W1", "table_id": "T1", "kind": "regression",
                            "cells": [["Age", "Model 1", "coef", "0.183***"], ["Age", "Model 1", "paren", "(0.090)"]],
                            "notes": {"quote": "*** p < .05; standard errors in parentheses", "star_legend": legend,
                                      "parens_hold": "se", "tails": 2, "coef_scale": "linear"},
                            "sum_groups": []})


@needs_pdf
def test_a_flag_under_one_reading_s_notes_only_is_counted_listed_and_worded(folders):
    cal, t, tr = folders
    write_json(tr / "W1.T1.a.json", table_to_dict(_legend_reading({"***": 0.05})))
    write_json(tr / "W1.T1.b.json", table_to_dict(_legend_reading({"***": 0.001})))
    r = score_real(cal, t, tr, Params())
    assert next(x for x in r.tables if x["pair_id"] == "W1.T1")["status"] == "clean"
    assert (r.notes_split, r.split_flag_tables) == (1, 1) and r.gate == {"clean_one_reading_flag": 1}
    assert r.alarms == [("W1.T1", ["stars (under reading B's notes only)"])]
    text = real_report_text(r)
    assert ("Tables whose two readings stated the notes differently (scored tables, checked under both): 1; "
            "with a flag under one reading's notes only: 1") in text
    assert "Checks (scored tables): checked, a flag under one reading's notes only 1" in text
    assert "checked, no alarm raised" not in text
    assert "  W1.T1 (scored): stars (under reading B's notes only)" in text.splitlines()
    d = real_report_dict(r)
    assert d["alarms"] == [["W1.T1", ["stars (under reading B's notes only)"]]]
    assert (d["notes_split"], d["split_flag_tables"]) == (1, 1) and json.loads(json.dumps(d)) == d


def test_a_clean_table_with_a_flag_under_one_reading_s_notes_is_worded_apart():
    text = real_report_text(RealReport(gate={"clean": 2, "clean_one_reading_flag": 1}))
    assert "Checks (scored tables): checked, no alarm raised 2, checked, a flag under one reading's notes only 1" in text
    assert "clean" not in text.lower()
    assert ("Tables whose two readings stated the notes differently (scored tables, checked under both): 0; "
            "with a flag under one reading's notes only: 0") in text

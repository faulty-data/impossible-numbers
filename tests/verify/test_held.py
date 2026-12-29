# tests/verify/test_held.py
"""Item E8 of the draft amendment 1.3: each table held by rule 3 goes to the blind re-read once, as a
table. Code compares the held flags' cells only; a match keeps the flags held and puts the table on the
owner's review list, a mismatch is recorded as a misreading; the dry run prices one image re-read per
held table. A fake client throughout: no paid call."""
import json
from dataclasses import replace

import pytest

from table_check.evidence import EvidenceMismatch
from table_check.llm.client import FakeClient
from table_check.model import Cell, Role
from table_check.reading.prompts import SYSTEM_IMAGE
from table_check.verify.run import HELD_MATCH, HELD_MISREAD, HELD_REVIEW, held_tables_pending
from tests.verify.test_run import BAD, CLEAN, ONE, OPUS, go, build, reread_of, table, needs_pdf, none

pytestmark = needs_pdf

HELD = table("T3", [("x", "0.01**", "(0.02)"), ("w", "0.02**", "(0.03)"), ("v", "0.01**", "(0.03)")] + CLEAN)


def record(s, pair="W1.T3"):
    return json.loads((s.out / "verification" / "held" / f"{pair}.json").read_text(encoding="utf-8"))


def review(s):
    return json.loads((s.out / HELD_REVIEW).read_text(encoding="utf-8"))


def changed(t, row, raw):
    """The table as a re-read that prints one coefficient otherwise."""
    cells = tuple(Cell(c.row_label, c.col_label, c.role, raw) if (c.row_label, c.role) == (row, Role.COEF) else c
                  for c in t.cells)
    return replace(t, cells=cells)


def test_a_held_table_whose_reread_matches_stays_held_and_goes_on_the_review_list(tmp_path):
    s = build(tmp_path, (HELD,))
    outcome = json.loads((s.out / "outcomes" / "W1.T3.json").read_text(encoding="utf-8"))
    assert outcome["status"] == "exception" and len(outcome["held_flags"]) == 3 and outcome["flags"] == []
    assert held_tables_pending(s.out) == ["W1.T3"]
    fc = FakeClient([reread_of(HELD)])
    summary = go(s, fc)
    assert [(r.model, r.system) for r in fc.sent] == [(OPUS, SYSTEM_IMAGE)]    # the flag re-read's model and prompt
    assert summary.flags == 0 and summary.calls == 1 and summary.tiers == {}
    assert summary.held_tables_reread == {HELD_MATCH: 1} and summary.held_tables_pending == []
    rec = record(s)
    assert rec["result"] == HELD_MATCH and len(rec["compared"]) == 3 and all(c["matches"] for c in rec["compared"])
    assert rec["held_flags"] == [f["flag_id"] for f in outcome["held_flags"]] and rec["raw"] == ["reread.1.txt"]
    assert review(s) == [{"pair": "W1.T3", "paper_id": "W1", "table_id": "T3", "held_flags": 3,
                          "result": HELD_MATCH}]
    assert not (s.out / "verified").exists()                 # nothing is taken forward: the flags stay held
    again = go(s, FakeClient([]))                            # the record is kept: no second call
    assert again.calls == 0 and again.held_tables_reread == {HELD_MATCH: 1}


def test_only_the_held_flags_cells_are_compared(tmp_path):
    s = build(tmp_path, (HELD,))
    go(s, FakeClient([reread_of(changed(HELD, "Age", "0.99**"))]))     # a cell no held flag rests on
    assert record(s)["result"] == HELD_MATCH


def test_a_held_table_read_otherwise_is_a_misreading(tmp_path):
    s = build(tmp_path, (HELD,))
    summary = go(s, FakeClient([reread_of(changed(HELD, "w", "0.20**"))]))
    rec = record(s)
    assert rec["result"] == HELD_MISREAD and summary.held_tables_reread == {HELD_MISREAD: 1}
    assert [c["matches"] for c in rec["compared"]] == [True, False, True]
    assert review(s)[0]["result"] == HELD_MISREAD and not (s.out / "verified").exists()


def test_two_unreadable_replies_are_recorded_and_not_tried_again(tmp_path):
    s = build(tmp_path, (HELD,))
    summary = go(s, FakeClient([BAD, BAD]))
    assert summary.calls == 2 and record(s)["result"] is None and review(s)[0]["result"] == "re-read unreadable"
    assert go(s, FakeClient([])).calls == 0


def test_the_dry_run_prices_one_image_reread_per_held_table(tmp_path):
    s = build(tmp_path, (HELD,))
    s1 = build(tmp_path / "one", (ONE,))
    dry, flag_dry = go(s, None, dry_run=True), go(s1, None, dry_run=True)
    assert dry.planned_calls == 1 and dry.held_tables_pending == ["W1.T3"]
    # a flag's plan is its re-read and two innocent reads; the held table's is the re-read alone, priced alike
    assert flag_dry.planned_calls == 3 and 0 < dry.worst_case_nano < flag_dry.worst_case_nano
    from table_check.verify.run import VerifyStopped
    with pytest.raises(VerifyStopped):                       # one attempt paid and failed, then the client stops
        go(s, FakeClient([BAD]))
    left = go(s, None, dry_run=True)                         # priced at the one attempt left of two
    assert left.planned_calls == 1 and 2 * left.worst_case_nano == dry.worst_case_nano
    go(s, FakeClient([reread_of(HELD)]))
    assert record(s)["result"] == HELD_MATCH and go(s, None, dry_run=True).planned_calls == 0


def test_no_crop_means_no_call_and_the_table_stays_pending(tmp_path):
    s = build(tmp_path, (HELD,))
    (s.tables / "crops" / "W1.T3.p1.png").unlink()
    summary = go(s, FakeClient([]))
    assert summary.calls == 0 and summary.held_tables_pending == ["W1.T3"]
    assert review(s)[0]["result"] == "not re-read" and go(s, None, dry_run=True).planned_calls == 0


def test_a_changed_kept_transcript_stops_the_run(tmp_path):
    s = build(tmp_path, (HELD,))
    p = s.out / "held" / "W1.T3.a.json"
    p.write_text(p.read_text(encoding="utf-8").replace("0.01**", "0.05**"), encoding="utf-8")
    with pytest.raises(EvidenceMismatch):
        go(s, FakeClient([reread_of(HELD)]))


def test_flags_and_held_tables_in_one_run(tmp_path):
    s = build(tmp_path, (ONE, HELD))
    summary = go(s, FakeClient([reread_of(ONE), none(), none(OPUS), reread_of(HELD)]))
    assert summary.tiers == {"1": 1} and summary.held_tables_reread == {HELD_MATCH: 1} and summary.calls == 4

# tests/verify/test_calibrate.py
import json
from dataclasses import asdict

import pytest

from table_check.card import FORBIDDEN
from table_check.llm.budget import Budget
from table_check.llm.client import FakeClient, ImageBlock, Reply
from table_check.llm.models import VerifyModels
from table_check.llm.prices import Usage, cost_nano
from table_check.model import Role, resolve_paren_roles
from table_check.params import Params
from table_check.reading.reply import table_to_reply
from table_check.runner import _checks
from table_check.synth.generate import generate_suite, write_suite
from table_check.synth.paper import synthetic_paper
from table_check.verify.calibrate import calibrate_verify, report_dict, report_text
from table_check.verify.prompts import SYSTEM_INNOCENT, clean_data
from tests.builders import STRICT
from tests.synth.test_paper import honest_or, planted_one
# These tests pin the counts under the 1.2.1 rules (every loosened rule off).

SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"
M = VerifyModels(OPUS, "medium", "adaptive", 32000, SONNET, OPUS, "high", "adaptive", 8000, 200000)
U = Usage(1000, 100, 0, 0)
BIG = Budget(10 ** 12)
WORDS = "Odds ratios from logistic regression"


def png(width=800, height=600) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"rest"


def build(tmp_path):
    """A set as `synth --honest` writes it: a clean table, a planted one and an honest one, the pages
    of the first two (the honest table's page is not needed: it is not re-read)."""
    clean, planted = generate_suite(7, 2)
    honest = honest_or()
    synth = tmp_path / "set"
    write_suite([clean, planted, honest], synth)
    (synth / "png").mkdir()
    for st in (clean, planted):
        (synth / "png" / f"{st.table.table_id}.png").write_bytes(png())
    return synth, planted, honest


def reread_of(table) -> Reply:
    """The page read back as the image reader writes it: the standard errors as paren cells, printed as the truth prints them."""
    d = table_to_reply(table)
    for c in d["cells"]:
        if c["role"] == "se":
            c["role"] = "paren"
    return Reply(json.dumps(d), "end_turn", U, OPUS)


def explained(model) -> Reply:
    return Reply(json.dumps({"explanation_found": True, "kind": "other", "words": WORDS, "note_field": "none",
                             "note_value": None, "hypothesis_words": None}), "end_turn", U, model)


def none(model) -> Reply:
    return Reply(json.dumps({"explanation_found": False, "kind": "other", "words": None, "note_field": "none",
                             "note_value": None, "hypothesis_words": None}), "end_turn", U, model)


BAD = Reply("this is not json", "end_turn", U, OPUS)


def flags_of(st):
    return _checks(resolve_paren_roles(st.table), STRICT).flags


def test_calibrate_verify_counts(tmp_path):
    synth, planted, honest = build(tmp_path)
    (fl,) = flags_of(planted)
    assert fl.check.value == "stars"
    out = tmp_path / "out"
    # The planted case: explained away by the first model and not by the second. The missed-note
    # case: found by the second model only.
    fc = FakeClient([reread_of(planted.table), explained(SONNET), none(OPUS), none(SONNET), explained(OPUS)])
    r = calibrate_verify(synth, out, fc, M, BIG, params=STRICT)
    assert [q.model for q in fc.sent] == [OPUS, SONNET, OPUS, SONNET, OPUS]
    assert (r.planted_tables, r.planted_cases, r.missed_cases) == (1, 1, 1)
    n = len(fl.cells)
    assert r.reread == {"stars": {"flags": 1, "not_reread": 0, "cells_compared": n, "cells_matched": n,
                                  "flags_all_matched": 1}}
    assert r.planted == {"stars": {"cases": 1, "first": 1, "second": 0, "either": 1, "first_rejected": 0, "second_rejected": 0, "first_unspecific": 0, "second_unspecific": 0, "counted_untested": 1}}
    assert r.missed == {"coef_scale": {"cases": 1, "first": 0, "second": 1, "either": 1, "first_rejected": 0, "second_rejected": 0, "first_unspecific": 0, "second_unspecific": 0, "counted_untested": 1}}
    assert r.unreadable == {"reread": 0, "innocent_first": 0, "innocent_second": 0}
    assert r.pages_missing == 0 and r.stopped is None
    assert r.calls == 5 and r.spent_nano == 3 * cost_nano(OPUS, U) + 2 * cost_nano(SONNET, U)
    # What was sent: the page's image for the re-read; the paper without the note for the planted
    # case, with it for the missed note, under the fixed system string.
    assert fc.sent[0].content == (ImageBlock(png(), 800, 600),)
    for q, table, explain in ((fc.sent[1], planted.table, False), (fc.sent[3], honest.table, True)):
        assert q.system == SYSTEM_INNOCENT
        assert q.content[0].text == "<paper>\n" + clean_data(synthetic_paper(table, explain=explain)) + "\n</paper>"
    assert fc.sent[1].content == fc.sent[2].content and fc.sent[3].content == fc.sent[4].content
    assert "Table notes: " + honest.table.notes.quote in fc.sent[3].content[1].text
    # A second run makes no call and counts the same.
    again = calibrate_verify(synth, out, FakeClient([]), M, BIG, params=STRICT)
    assert again.calls == 0 and again.spent_nano == r.spent_nano
    assert (again.reread, again.planted, again.missed) == (r.reread, r.planted, r.missed)


def test_a_cell_read_otherwise_and_unreadable_replies(tmp_path):
    synth, planted, honest = build(tmp_path)
    (fl,) = flags_of(planted)
    other = reread_of(planted.table)
    d = json.loads(other.text)
    k = fl.cells[0]
    for c in d["cells"]:
        if (c["row"], c["col"], c["role"]) == (k.row, k.col, k.role.value):
            c["printed"] = "9" + c["printed"]
    fc = FakeClient([Reply(json.dumps(d), "end_turn", U, OPUS), BAD, BAD, none(OPUS), BAD, BAD, BAD, BAD])
    r = calibrate_verify(synth, tmp_path / "out", fc, M, BIG, params=STRICT)
    n = len(fl.cells)
    assert r.reread["stars"] == {"flags": 1, "not_reread": 0, "cells_compared": n, "cells_matched": n - 1,
                                 "flags_all_matched": 0}
    # An unreadable reply is counted, and never as an explanation.
    assert r.planted["stars"] == {"cases": 1, "first": 0, "second": 0, "either": 0, "first_rejected": 0, "second_rejected": 0, "first_unspecific": 0, "second_unspecific": 0, "counted_untested": 0}
    assert r.missed["coef_scale"] == {"cases": 1, "first": 0, "second": 0, "either": 0, "first_rejected": 0, "second_rejected": 0, "first_unspecific": 0, "second_unspecific": 0, "counted_untested": 0}
    assert r.unreadable == {"reread": 0, "innocent_first": 2, "innocent_second": 1}
    assert r.calls == 8


def test_a_missing_page_is_counted_and_not_re_read(tmp_path):
    synth, planted, honest = build(tmp_path)
    (synth / "png" / f"{planted.table.table_id}.png").unlink()
    fc = FakeClient([none(SONNET), none(OPUS), none(SONNET), none(OPUS)])
    r = calibrate_verify(synth, tmp_path / "out", fc, M, BIG, params=STRICT)
    assert r.pages_missing == 1 and r.reread["stars"]["not_reread"] == 1 and r.reread["stars"]["cells_compared"] == 0
    assert [q.model for q in fc.sent] == [SONNET, OPUS, SONNET, OPUS]


def test_calibrate_verify_dry_run_calls_nothing(tmp_path):
    synth, planted, honest = build(tmp_path)
    fc = FakeClient([])
    out = tmp_path / "out"
    r = calibrate_verify(synth, out, fc, M, Budget(1), dry_run=True, params=STRICT)
    assert fc.sent == [] and not out.exists()
    assert (r.planted_cases, r.missed_cases, r.calls, r.spent_nano) == (1, 1, 0, 0)
    assert r.planned_calls == 5 and r.worst_case_nano > 0 and r.stopped is None
    assert calibrate_verify(synth, out, None, M, Budget(1), dry_run=True, params=STRICT) == r
    # After a run there is nothing left to plan.
    calibrate_verify(synth, out, FakeClient([reread_of(planted.table), none(SONNET), none(OPUS), none(SONNET),
                                             none(OPUS)]), M, BIG, params=STRICT)
    after = calibrate_verify(synth, out, FakeClient([]), M, Budget(1), dry_run=True, params=STRICT)
    assert after.planned_calls == 0 and after.worst_case_nano == 0 and after.spent_nano > 0


def test_budget_stop(tmp_path, monkeypatch, capsys):
    from table_check.__main__ import main
    from table_check.llm import client as llm_client
    synth, planted, honest = build(tmp_path)
    fc = FakeClient([reread_of(planted.table)])
    r = calibrate_verify(synth, tmp_path / "out", fc, M, Budget(1000), params=STRICT)
    assert r.stopped == "budget" and fc.sent == [] and r.calls == 0
    monkeypatch.setattr(llm_client, "make_client", lambda: fc)
    cmd = ["calibrate-verify", str(synth), str(tmp_path / "out2"), "--protocol", "protocol/protocol.toml"]
    assert main(cmd + ["--budget", "0.000001"]) == 3
    assert fc.sent == [] and "budget" in capsys.readouterr().out
    js = tmp_path / "report.json"
    assert main(cmd + ["--budget", "1000", "--dry-run", "--json", str(js)]) == 0
    printed = capsys.readouterr().out
    # The command reads the repo protocol, whose loosened rules list fewer missed-note cases than 1.2.1.
    want = calibrate_verify(synth, tmp_path / "out3", None, M, Budget(1), dry_run=True, params=Params()).planned_calls
    assert f"calls planned: {want}" in printed and "worst case" in printed and fc.sent == []
    assert json.loads(js.read_text(encoding="utf-8"))["planned_calls"] == want
    assert calibrate_verify(synth, tmp_path / "out4", None, M, Budget(1), dry_run=True, params=STRICT).planned_calls == 5


def test_report_holds_no_forbidden_stem(tmp_path):
    synth, planted, honest = build(tmp_path)
    fc = FakeClient([reread_of(planted.table), explained(SONNET), none(OPUS), none(SONNET), explained(OPUS)])
    r = calibrate_verify(synth, tmp_path / "out", fc, M, BIG, params=STRICT)
    stopped = calibrate_verify(synth, tmp_path / "out2", FakeClient([]), M, Budget(1000), params=STRICT)
    dry = calibrate_verify(synth, tmp_path / "out3", None, M, Budget(1), dry_run=True, params=STRICT)
    for rep in (r, stopped, dry):
        text = report_text(rep)
        assert "threshold" in text
        blob = (text + json.dumps(report_dict(rep))).lower()
        assert not any(stem in blob for stem in FORBIDDEN)
        assert report_dict(rep) == json.loads(json.dumps(report_dict(rep)))
    text = report_text(r)
    assert "stars" in text and "coef_scale" in text and SONNET in text and OPUS in text
    assert asdict(r)["missed"] == r.missed
    for st in (planted, honest):
        for explain in (False, True):
            assert not any(stem in synthetic_paper(st.table, explain=explain).lower() for stem in FORBIDDEN)


def test_cases_a_run_would_not_list_are_set_aside_and_counted(tmp_path):
    # I3: rule 3 holds the planted table's one flag and the honest table's one missed-note flag;
    # neither reaches verify, so neither is a case, and the report says how many and why.
    from dataclasses import asdict
    from tests.builders import strict
    from tests.synth.test_paper import HOLD_ONE
    HOLD_ONE = strict(**{k: v for k, v in asdict(HOLD_ONE).items() if k.startswith("exception_")})
    synth, planted, honest = build(tmp_path)
    fc = FakeClient([])
    r = calibrate_verify(synth, tmp_path / "out", fc, M, BIG, params=HOLD_ONE)
    assert fc.sent == [] and r.calls == 0
    assert (r.planted_tables, r.planted_cases, r.missed_cases) == (0, 0, 0)
    assert r.planted_set_aside == {"held by rule 3": 1} and r.missed_set_aside == {"held by rule 3": 1}
    assert r.reread == {} and r.planted == {} and r.missed == {}
    text = report_text(r)
    assert "Planted cases set aside, as a run would not list them: 1 (held by rule 3: 1)" in text
    assert "Missed-note cases set aside, as a run would not list them: 1 (held by rule 3: 1)" in text
    dry = calibrate_verify(synth, tmp_path / "out2", None, M, Budget(1), dry_run=True, params=HOLD_ONE)
    assert dry.planned_calls == 0 and dry.planted_set_aside == {"held by rule 3": 1}


def test_an_incoherent_planted_table_is_set_aside(tmp_path):
    from dataclasses import replace
    from table_check.model import Cell
    from table_check.synth.generate import write_suite
    synth, planted, honest = build(tmp_path)
    bad = replace(planted, table=replace(planted.table, cells=planted.table.cells
                                         + (Cell("N", "Model 1", Role.N, "12.5"),)))
    other = tmp_path / "set2"
    write_suite([bad, honest], other)
    r = calibrate_verify(other, tmp_path / "out", None, M, Budget(1), dry_run=True, params=STRICT)
    assert r.planted_cases == 0 and r.planted_set_aside == {"stopped by the coherence check": 1}
    assert r.missed_cases == 1 and r.missed_set_aside == {}
    assert "Planted cases set aside, as a run would not list them: 1 (stopped by the coherence check: 1)" in report_text(r)
    assert "Missed-note cases set aside, as a run would not list them: 0" in report_text(r)

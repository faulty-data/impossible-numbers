# tests/reading/test_transcribe.py
import json, struct
import pytest
from table_check.calibrate import calibrate
from table_check.llm.budget import Budget
from table_check.llm.client import FakeClient, ImageBlock, Reply, TextBlock
from table_check.llm.ledger import CallLedger
from table_check.llm.models import ReaderModels
from table_check.llm.prices import Usage
from table_check.model import load_table
from table_check.params import Params
from table_check.reading import transcribe as tx
from table_check.reading.prompts import SYSTEM_IMAGE, SYSTEM_TEXT
from table_check.reading.reply import table_to_reply
from table_check.synth.generate import generate_suite, write_suite
MODELS = ReaderModels("claude-haiku-5-5", "claude-haiku-5-5", "low", "disabled", 1000)
USAGE = Usage(1000, 1000, 0, 0)                                   # 1000*100 + 1000*500 = 600_000 nano-dollars
def fake_png(w, h):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00"
@pytest.fixture
def pages(tmp_path, monkeypatch):
    suite = generate_suite(seed=7, n_tables=2)
    root = tmp_path / "synth"; write_suite(suite, root)
    for k in ("pdf", "png"): (root / k).mkdir()
    for s in suite:
        (root / "pdf" / f"{s.table.table_id}.pdf").write_bytes(b"%PDF-")
        (root / "png" / f"{s.table.table_id}.png").write_bytes(fake_png(1240, 1754))
    monkeypatch.setattr(tx, "page_text", lambda pdf: f"text of {pdf.stem}")
    monkeypatch.setattr(tx, "prompt_bound", lambda system, texts, images: 1000)   # worst case 1000*125 + 1000*500 = 625_000
    return suite, root, tmp_path / "out"
def ok(t): return Reply(json.dumps(table_to_reply(t), ensure_ascii=False), "end_turn", USAGE, "claude-haiku-5-5")
def test_happy_path(pages):
    suite, root, out = pages
    fc = FakeClient([ok(suite[0].table), ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)])
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert s.stopped is None and s.calls == 4 and s.written == {"a": 2, "b": 2} and s.spent_nano == 4 * 600_000
    for st in suite:
        for r in "ab":
            assert load_table(out / f"{st.table.table_id}.{r}.json") == st.table
    a, b = fc.sent[0], fc.sent[1]
    assert a.system == SYSTEM_IMAGE and isinstance(a.content[0], ImageBlock) and a.content[0].width == 1240
    assert b.system == SYSTEM_TEXT and b.content == (TextBlock("<page>\ntext of S000\n</page>"),)
    assert [r["outcome"] for r in CallLedger(out / "calls.sqlite").rows()] == ["ok"] * 4
    assert sorted(p.name for p in (out / "raw").iterdir())[0] == "S000.a.1.json"
    r = calibrate(root / "truth", out, Params())
    assert r.cell_accuracy["a"].rate == 1.0 and r.cell_accuracy["b"].rate == 1.0
def test_second_run_sends_nothing(pages):
    suite, root, out = pages
    tx.transcribe(root, out, FakeClient([ok(s.table) for s in suite for _ in "ab"]), MODELS, Budget(10**9))
    fc = FakeClient([])
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert fc.sent == [] and s.calls == 0 and s.skipped_existing == 4 and s.spent_nano == 4 * 600_000
def test_one_retry_after_an_invalid_reply(pages):
    suite, root, out = pages
    t = suite[0].table
    bad = Reply("not json", "end_turn", USAGE, "claude-haiku-5-5")
    cut = Reply(json.dumps(table_to_reply(t)), "max_tokens", USAGE, "claude-haiku-5-5")
    fc = FakeClient([bad, ok(t), cut, ok(t), ok(suite[1].table), ok(suite[1].table)])
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert s.written == {"a": 2, "b": 2} and s.calls == 6
    assert [r["outcome"] for r in CallLedger(out / "calls.sqlite").rows()][:4] == ["invalid", "ok", "invalid", "ok"]
    assert (out / "raw" / "S000.a.2.json").exists()
def test_two_invalid_replies_make_an_unreadable_marker(pages):
    suite, root, out = pages
    bad = Reply("not json", "end_turn", USAGE, "claude-haiku-5-5")
    fc = FakeClient([bad, bad] + [ok(suite[0].table)] + [ok(suite[1].table)] * 2)
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert s.unreadable == {"a": 1, "b": 0} and not (out / "S000.a.json").exists()
    marker = json.loads((out / "S000.a.unreadable.json").read_text(encoding="utf-8"))
    assert marker["reader"] == "a" and marker["attempts"] == 2 and len(marker["reasons"]) == 2
    assert tx.transcribe(root, out, FakeClient([]), MODELS, Budget(10**9)).calls == 0
def test_budget_stops_before_calling(pages):
    suite, root, out = pages
    fc = FakeClient([ok(suite[0].table)])
    s = tx.transcribe(root, out, fc, MODELS, Budget(624_999))
    assert s.stopped == "budget" and fc.sent == [] and CallLedger(out / "calls.sqlite").rows() == []
def test_pause_at_four_fifths_then_past_it(pages):
    suite, root, out = pages
    limit = 1_500_000                                             # one table costs 1_200_000, four fifths of the limit
    fc = FakeClient([ok(suite[0].table)] * 2 + [ok(suite[1].table)] * 2)
    s = tx.transcribe(root, out, fc, MODELS, Budget(limit))
    assert s.stopped == "pause" and s.calls == 2 and not (out / "S001.a.json").exists()
    s = tx.transcribe(root, out, fc, MODELS, Budget(limit, past_pause=True))
    assert s.stopped == "budget" and s.calls == 0                 # 1_200_000 + 625_000 would pass the limit
def test_api_error_recorded_at_its_bound(pages):
    suite, root, out = pages
    class OverloadedError(Exception):
        status_code = 529
    s = tx.transcribe(root, out, FakeClient([OverloadedError("busy")]), MODELS, Budget(10**9))
    assert s.stopped == "error" and s.error == "OverloadedError (HTTP 529)"
    [row] = CallLedger(out / "calls.sqlite").rows()
    assert row["outcome"] == "error:OverloadedError" and row["cost_nano"] == 625_000 and row["cost_is_bound"] == 1
def test_prompt_bound_exceeded_stops_the_run(pages, monkeypatch):
    suite, root, out = pages
    monkeypatch.setattr(tx, "prompt_bound", lambda system, texts, images: 999)
    s = tx.transcribe(root, out, FakeClient([ok(suite[0].table)]), MODELS, Budget(10**9))
    assert s.stopped == "error" and s.error == "prompt bound exceeded" and not (out / "S000.a.json").exists()
    assert [r["outcome"] for r in CallLedger(out / "calls.sqlite").rows()] == ["bound_exceeded"]
def test_dry_run_touches_nothing(pages):
    suite, root, out = pages
    fc = FakeClient([])
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9), dry_run=True)
    assert fc.sent == [] and s.planned_calls == 4 and s.worst_case_nano == 4 * 2 * 625_000 and not out.exists()
def test_command(pages, capsys):
    from table_check.__main__ import main
    suite, root, out = pages
    assert main(["transcribe", str(root), str(out), "--budget", "3", "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "calls planned: 4" in text and str(root) not in text
    assert "worst case: $2.580000" in text and "budget covers the worst case: yes" in text   # 4 readers x 2 attempts
    assert main(["transcribe", str(root), str(out), "--budget", "0.03", "--dry-run"]) == 0
    assert "budget covers the worst case: no" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["transcribe", str(root), str(out), "--dry-run"])            # --budget is required
def test_real_papers_need_a_posted_protocol(pages, tmp_path, capsys):
    from table_check.__main__ import main
    suite, root, out = pages
    p = root / "truth" / "S000.json"
    d = json.loads(p.read_text(encoding="utf-8")); d["table"]["paper_id"] = "P1"
    p.write_text(json.dumps(d), encoding="utf-8")
    assert main(["transcribe", str(root), str(out), "--budget", "1", "--dry-run",
                 "--record", str(tmp_path / "FROZEN.json")]) == 2
    assert "ProtocolNotFrozen" in capsys.readouterr().err
def test_resume_after_a_stop_makes_only_attempt_two(pages):
    suite, root, out = pages
    bad = Reply("not json", "end_turn", USAGE, "claude-haiku-5-5")
    s = tx.transcribe(root, out, FakeClient([bad]), MODELS, Budget(1_200_000))   # attempt 2 would not fit
    assert s.stopped == "budget" and s.calls == 1
    first = (out / "raw" / "S000.a.1.json").read_bytes()
    fc = FakeClient([ok(suite[0].table)] * 2 + [ok(suite[1].table)] * 2)
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert s.stopped is None and s.calls == 4 and s.written == {"a": 2, "b": 2}
    assert [r["attempt"] for r in CallLedger(out / "calls.sqlite").rows() if r["pair_id"] == "S000" and r["reader"] == "a"] == [1, 2]
    assert (out / "raw" / "S000.a.1.json").read_bytes() == first
def test_pause_holds_on_rerun_before_any_call(pages):
    suite, root, out = pages
    fc = FakeClient([ok(suite[0].table)] * 2 + [ok(suite[1].table)] * 2)
    assert tx.transcribe(root, out, fc, MODELS, Budget(1_500_000)).stopped == "pause"
    s = tx.transcribe(root, out, fc, MODELS, Budget(1_500_000))
    assert s.stopped == "pause" and s.calls == 0 and len(fc.sent) == 2
def test_bound_exceeded_holds_on_rerun(pages, monkeypatch):
    suite, root, out = pages
    monkeypatch.setattr(tx, "prompt_bound", lambda system, texts, images: 999)
    tx.transcribe(root, out, FakeClient([ok(suite[0].table)]), MODELS, Budget(10**9))
    fc = FakeClient([ok(suite[0].table)])
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert s.stopped == "error" and s.error == "prompt bound exceeded" and fc.sent == [] and s.calls == 0
    assert not (out / "S000.a.json").exists()
def test_attempts_counted_from_the_ledger_when_a_raw_file_is_lost(pages):
    suite, root, out = pages
    bad = Reply("not json", "end_turn", USAGE, "claude-haiku-5-5")
    tx.transcribe(root, out, FakeClient([bad]), MODELS, Budget(1_200_000))
    (out / "raw" / "S000.a.1.json").unlink()
    fc = FakeClient([bad] + [ok(suite[0].table)] + [ok(suite[1].table)] * 2)
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert s.unreadable["a"] == 1 and len(fc.sent) == 4
    assert [r["attempt"] for r in CallLedger(out / "calls.sqlite").rows() if r["reader"] == "a" and r["pair_id"] == "S000"] == [1, 2]
def test_marker_reasons_hold_no_reply_text(pages):
    suite, root, out = pages
    secret = Reply("SECRET-TEXT {", "end_turn", USAGE, "claude-haiku-5-5")
    tx.transcribe(root, out, FakeClient([secret, secret, ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)]),
                  MODELS, Budget(10**9))
    marker = (out / "S000.a.unreadable.json").read_text(encoding="utf-8")
    assert "SECRET" not in marker and json.loads(marker)["reasons"] == ["not valid JSON"] * 2
def test_model_change_on_resume_stops(pages):
    suite, root, out = pages
    bad = Reply("not json", "end_turn", USAGE, "claude-haiku-5-5")
    tx.transcribe(root, out, FakeClient([bad]), MODELS, Budget(1_200_000))
    other = ReaderModels("claude-sonnet-5-5", "claude-sonnet-5-5", "low", "disabled", 1000)
    fc = FakeClient([])
    s = tx.transcribe(root, out, fc, other, Budget(10**9))
    assert s.stopped == "error" and s.error == "reader model changed" and fc.sent == []
def test_no_pages_refused(tmp_path, capsys):
    from table_check.__main__ import main
    assert main(["transcribe", str(tmp_path / "none"), str(tmp_path / "out"), "--budget", "1"]) == 2
    assert "no pages found" in capsys.readouterr().err and not (tmp_path / "out").exists()
def test_pause_finishes_the_table_in_hand(pages):
    suite, root, out = pages
    big = Reply(json.dumps(table_to_reply(suite[0].table)), "end_turn", Usage(1000, 5000, 0, 0), "claude-haiku-5-5")
    limit = 3_250_000                                             # a alone costs 2_600_000, four fifths of the limit
    fc = FakeClient([big, ok(suite[0].table)])
    s = tx.transcribe(root, out, fc, MODELS, Budget(limit))
    assert s.stopped == "pause" and s.calls == 2 and (out / "S000.b.json").exists()
    fc = FakeClient([ok(suite[1].table)] * 2)
    s = tx.transcribe(root, out, fc, MODELS, Budget(limit))
    assert s.stopped == "pause" and s.calls == 0 and fc.sent == []
def test_a_crash_in_validation_is_an_invalid_reply(pages, monkeypatch):
    suite, root, out = pages
    def boom(text, paper_id, table_id): raise RuntimeError("SECRET")
    monkeypatch.setattr(tx, "parse_reply", boom)
    tx.transcribe(root, out, FakeClient([ok(suite[0].table)] * 8), MODELS, Budget(10**9))
    rows = CallLedger(out / "calls.sqlite").rows()
    assert [r["outcome"] for r in rows] == ["invalid"] * 8
    marker = json.loads((out / "S000.a.unreadable.json").read_text(encoding="utf-8"))
    assert marker["reasons"] == ["does not fit the reply format"] * 2
def test_an_interrupt_during_a_call_is_recorded_at_its_bound(pages):
    suite, root, out = pages
    with pytest.raises(KeyboardInterrupt):
        tx.transcribe(root, out, FakeClient([KeyboardInterrupt()]), MODELS, Budget(10**9))
    [row] = CallLedger(out / "calls.sqlite").rows()
    assert row["outcome"] == "error:KeyboardInterrupt" and row["cost_nano"] == 625_000 and row["cost_is_bound"] == 1
def test_request_change_on_resume_stops(pages, monkeypatch):
    suite, root, out = pages
    bad = Reply("not json", "end_turn", USAGE, "claude-haiku-5-5")
    tx.transcribe(root, out, FakeClient([ok(suite[0].table), bad]), MODELS, Budget(1_800_000))
    monkeypatch.setattr(tx, "page_text", lambda pdf: f"other text of {pdf.stem}")
    fc = FakeClient([ok(suite[0].table)])
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert s.stopped == "error" and s.error == "reader request changed" and fc.sent == []
def test_dry_run_counts_attempts_left_and_leaves_the_ledger_alone(pages):
    suite, root, out = pages
    bad = Reply("not json", "end_turn", USAGE, "claude-haiku-5-5")
    tx.transcribe(root, out, FakeClient([bad]), MODELS, Budget(1_200_000))
    led = out / "calls.sqlite"
    before = led.read_bytes()
    s = tx.transcribe(root, out, FakeClient([]), MODELS, Budget(10**9), dry_run=True)
    assert s.planned_calls == 4 and s.worst_case_nano == 7 * 625_000 and s.spent_nano == 600_000
    assert led.read_bytes() == before

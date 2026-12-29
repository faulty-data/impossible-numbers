# tests/reading/test_transcribe_batch.py: the --batch path of transcribe, all with fakes (no network)
import json, sqlite3
import pytest
from table_check.llm.budget import Budget
from table_check.llm.client import FakeBatchClient, FakeClient, Reply
from table_check.llm.ledger import CallLedger
from table_check.reading import transcribe as tx
from .test_transcribe import MODELS, USAGE, ok, pages   # noqa: F401  (pages is a fixture)

BAD = Reply("not json", "end_turn", USAGE, "claude-haiku-5-5")
HALF = 300_000                                                   # USAGE at the batch rate (600_000 / 2)


def run(root, out, bc, budget=10**9, past_pause=False, **kw):
    return tx.transcribe(root, out, bc, MODELS, Budget(budget, past_pause), batch=True, **kw)


def test_batched_run_writes_the_same_files_as_the_unbatched_run(pages, tmp_path):
    suite, root, out = pages
    replies = [ok(suite[0].table), ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)]
    tx.transcribe(root, tmp_path / "plain", FakeClient(list(replies)), MODELS, Budget(10**9))
    bc = FakeBatchClient([replies])
    s = run(root, out, bc)
    assert s.stopped is None and s.calls == 4 and s.written == {"a": 2, "b": 2} and s.batch_ids == ["fake-batch-1"]
    assert len(bc.submitted) == 1 and len(bc.submitted[0]) == 4
    for st in suite:
        for r in "ab":
            name = f"{st.table.table_id}.{r}.json"
            assert (out / name).read_bytes() == (tmp_path / "plain" / name).read_bytes()
    rows = CallLedger(out / "calls.sqlite").rows()
    assert [r["batch"] for r in rows] == [1] * 4 and [r["cost_nano"] for r in rows] == [HALF] * 4
    assert s.spent_nano == 4 * HALF and [r["attempt"] for r in rows] == [1] * 4
    assert all(r["outcome"] == "ok" and r["cost_is_bound"] == 0 for r in rows)
    assert (out / "raw" / "S000.a.1.json").exists()
    ids = [cid for cid, _ in bc.submitted[0]]
    assert all(__import__("re").fullmatch(r"[a-zA-Z0-9_-]{1,64}", i) for i in ids) and len(set(ids)) == 4


def test_unbatched_rows_have_batch_zero(pages):
    suite, root, out = pages
    tx.transcribe(root, out, FakeClient([ok(suite[0].table)] * 2 + [ok(suite[1].table)] * 2), MODELS, Budget(10**9))
    assert [r["batch"] for r in CallLedger(out / "calls.sqlite").rows()] == [0] * 4


def test_invalid_first_reply_goes_to_a_second_round_alone(pages):
    suite, root, out = pages
    bc = FakeBatchClient([[BAD, ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)],
                          [ok(suite[0].table)]])
    s = run(root, out, bc)
    assert s.written == {"a": 2, "b": 2} and s.calls == 5 and s.batch_ids == ["fake-batch-1", "fake-batch-2"]
    assert len(bc.submitted[1]) == 1
    cid, req = bc.submitted[1][0]
    assert req.system.startswith(tx.SYSTEM_IMAGE[:20])
    rows = [r for r in CallLedger(out / "calls.sqlite").rows() if r["pair_id"] == "S000" and r["reader"] == "a"]
    assert [(r["attempt"], r["outcome"]) for r in rows] == [(1, "invalid"), (2, "ok")]
    assert (out / "raw" / "S000.a.2.json").exists()
    state = json.loads((out / "batches.json").read_text(encoding="utf-8"))
    assert [b["id"] for b in state["batches"]] == ["fake-batch-1", "fake-batch-2"] and all(b["collected"] for b in state["batches"])


def test_two_invalid_replies_make_an_unreadable_marker(pages):
    suite, root, out = pages
    bc = FakeBatchClient([[BAD, ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)], [BAD]])
    s = run(root, out, bc)
    assert s.unreadable == {"a": 1, "b": 0} and not (out / "S000.a.json").exists()
    marker = json.loads((out / "S000.a.unreadable.json").read_text(encoding="utf-8"))
    assert marker["reader"] == "a" and marker["attempts"] == 2 and marker["reasons"] == ["not valid JSON"] * 2
    assert run(root, out, FakeBatchClient([])).calls == 0


def test_errored_entry_costs_nothing_and_counts_as_an_attempt(pages):
    suite, root, out = pages
    bc = FakeBatchClient([[ "errored", ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)],
                          ["expired"]])
    s = run(root, out, bc)
    rows = [r for r in CallLedger(out / "calls.sqlite").rows() if r["pair_id"] == "S000" and r["reader"] == "a"]
    assert [(r["attempt"], r["outcome"], r["cost_nano"], r["batch"]) for r in rows] == [
        (1, "error:batch-errored", 0, 1), (2, "error:batch-expired", 0, 1)]
    assert s.unreadable == {"a": 1, "b": 0} and s.spent_nano == 3 * HALF
    marker = json.loads((out / "S000.a.unreadable.json").read_text(encoding="utf-8"))
    assert marker["reasons"] == ["batch errored", "batch expired"]


def test_resume_collects_an_unfinished_batch_and_does_not_submit_again(pages):
    suite, root, out = pages
    first = FakeBatchClient([[ok(suite[0].table), ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)]],
                            collect_error=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        run(root, out, first)                                    # stopped while waiting
    state = json.loads((out / "batches.json").read_text(encoding="utf-8"))
    [b] = state["batches"]
    assert b["id"] == "fake-batch-1" and not b["collected"] and CallLedger(out / "calls.sqlite").rows() == []
    results = {cid: ok((suite[0] if m["pair_id"] == "S000" else suite[1]).table) for cid, m in b["items"].items()}
    second = FakeBatchClient([], known={"fake-batch-1": results})
    s = run(root, out, second)
    assert second.submitted == [] and s.calls == 0 and s.written == {"a": 2, "b": 2}
    assert s.batch_ids == ["fake-batch-1"] and s.spent_nano == 4 * HALF
    assert len(CallLedger(out / "calls.sqlite").rows()) == 4
    assert run(root, out, FakeBatchClient([])).calls == 0       # and a third run does nothing


def test_a_batch_whose_id_was_never_saved_is_not_resubmitted(pages):
    suite, root, out = pages
    out.mkdir(parents=True)
    (out / "batches.json").write_text(json.dumps({"batches": [{"id": None, "collected": False, "items": {}}]}),
                                      encoding="utf-8")
    bc = FakeBatchClient([])
    s = run(root, out, bc)
    assert s.stopped == "error" and "id" in s.error and bc.submitted == []


def test_budget_submits_only_what_fits_then_stops(pages):
    suite, root, out = pages
    worst = 312_500                                              # 625_000 at the batch rate
    bc = FakeBatchClient([[ok(suite[0].table), ok(suite[0].table)]])
    s = run(root, out, bc, budget=2 * worst + 100, past_pause=True)   # room for exactly two worst cases
    assert s.stopped == "budget" and s.calls == 2 and len(bc.submitted[0]) == 2
    assert [r["pair_id"] for r in CallLedger(out / "calls.sqlite").rows()] == ["S000", "S000"]
    assert (out / "S000.a.json").exists() and not (out / "S001.a.json").exists()


def test_budget_too_small_for_one_submits_nothing(pages):
    suite, root, out = pages
    bc = FakeBatchClient([])
    s = run(root, out, bc, budget=312_499, past_pause=True)
    assert s.stopped == "budget" and bc.submitted == [] and not (out / "batches.json").exists()


def test_pause_checked_before_a_round(pages):
    suite, root, out = pages
    from table_check.llm.ledger import CallRecord
    out.mkdir(parents=True)
    CallLedger(out / "calls.sqlite").record(CallRecord("router", "claude-haiku-5-5", "Z", "r", 1, USAGE, 2_400_000,
                                                       False, "ok", "x"))        # 80% of 3_000_000 is already spent
    bc = FakeBatchClient([[ok(suite[0].table)]])
    s = run(root, out, bc, budget=3_000_000)
    assert s.stopped == "pause" and bc.submitted == []
    s = run(root, out, bc, budget=3_000_000, past_pause=True)    # past the pause the budget stop still holds
    assert s.stopped == "budget" and len(bc.submitted) == 1 and len(bc.submitted[0]) == 1


def test_bound_exceeded_stops_the_run(pages, monkeypatch):
    suite, root, out = pages
    monkeypatch.setattr(tx, "prompt_bound", lambda system, texts, images: 10)
    s = run(root, out, FakeBatchClient([[ok(suite[0].table)] * 4]))
    assert s.stopped == "error" and s.error == "prompt bound exceeded"
    assert {r["outcome"] for r in CallLedger(out / "calls.sqlite").rows()} == {"bound_exceeded"}


def test_a_pilot_ledger_without_the_batch_column_still_works(pages):
    suite, root, out = pages
    out.mkdir(parents=True)
    con = sqlite3.connect(out / "calls.sqlite")
    con.execute("""CREATE TABLE calls (id INTEGER PRIMARY KEY, at_utc TEXT, purpose TEXT, model TEXT, pair_id TEXT,
        reader TEXT, attempt INTEGER, input_tokens INTEGER, output_tokens INTEGER, cache_write_tokens INTEGER,
        cache_read_tokens INTEGER, cost_nano INTEGER, cost_is_bound INTEGER, outcome TEXT, request_sha256 TEXT)""")
    con.execute("INSERT INTO calls (purpose, model, pair_id, reader, attempt, input_tokens, output_tokens, "
                "cache_write_tokens, cache_read_tokens, cost_nano, cost_is_bound, outcome, request_sha256) "
                "VALUES ('router','m','Z','r',1,1,1,0,0,777,0,'ok','x')")
    con.commit(); con.close()
    assert CallLedger.read_rows(out / "calls.sqlite")[0]["cost_nano"] == 777      # read-only path, old file
    s = run(root, out, FakeBatchClient([[ok(suite[0].table), ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)]]))
    rows = CallLedger(out / "calls.sqlite").rows()
    assert rows[0]["batch"] == 0 and rows[0]["cost_nano"] == 777 and [r["batch"] for r in rows[1:]] == [1] * 4
    assert s.spent_nano == 777 + 4 * HALF


def test_dry_run_with_batch_creates_nothing(pages):
    suite, root, out = pages
    s = tx.transcribe(root, out, None, MODELS, Budget(10**9), dry_run=True, batch=True)
    assert s.planned_calls == 4 and s.worst_case_nano == 4 * 2 * 312_500 and not out.exists()


def test_command_batch_dry_run(pages, capsys):
    from table_check.__main__ import main
    suite, root, out = pages
    assert main(["transcribe", str(root), str(out), "--budget", "3", "--dry-run", "--batch",
                 "--poll-seconds", "5"]) == 0
    text = capsys.readouterr().out
    assert "calls planned: 4" in text and "worst case: $1.290000" in text and not out.exists()


# ---- fix round 1 ----

def _http_error(cls, status):
    import httpx2 as httpx
    resp = httpx.Response(status, request=httpx.Request("POST", "http://x.invalid"))
    return cls("x", response=resp, body=None)


def test_a_definite_rejection_of_submit_drops_the_entry(pages):
    import anthropic
    suite, root, out = pages
    bc = FakeBatchClient([], submit_error=_http_error(anthropic.BadRequestError, 400))
    s = run(root, out, bc)
    assert s.stopped == "error" and "400" in s.error
    assert json.loads((out / "batches.json").read_text(encoding="utf-8"))["batches"] == []
    bc2 = FakeBatchClient([[ok(suite[0].table), ok(suite[0].table), ok(suite[1].table), ok(suite[1].table)]])
    assert run(root, out, bc2).stopped is None          # the next run may send


@pytest.mark.parametrize("make", [
    lambda a, h: a.APIConnectionError(request=h.Request("POST", "http://x.invalid")),
    lambda a, h: a.APITimeoutError(request=h.Request("POST", "http://x.invalid")),
    lambda a, h: _http_error(a.InternalServerError, 500),
    lambda a, h: _http_error(a.RateLimitError, 429),
])
def test_an_uncertain_submit_failure_keeps_the_entry_and_refuses_to_resend(pages, make):
    import anthropic, httpx2 as httpx
    suite, root, out = pages
    bc = FakeBatchClient([], submit_error=make(anthropic, httpx))
    s = run(root, out, bc)
    assert s.stopped == "error"
    [b] = json.loads((out / "batches.json").read_text(encoding="utf-8"))["batches"]
    assert b["id"] is None and not b["collected"]
    bc2 = FakeBatchClient([[ok(suite[0].table)] * 4])
    s2 = run(root, out, bc2)
    assert s2.stopped == "error" and "console" in s2.error and bc2.submitted == []


def test_an_exception_from_collect_ends_the_run_cleanly(pages):
    suite, root, out = pages
    bc = FakeBatchClient([[ok(suite[0].table)] * 4], collect_error=RuntimeError("boom"))
    s = run(root, out, bc)
    assert s.stopped == "error" and s.error == "RuntimeError"
    [b] = json.loads((out / "batches.json").read_text(encoding="utf-8"))["batches"]
    assert b["id"] == "fake-batch-1" and not b["collected"]      # a later run collects it


def test_raw_is_written_before_the_ledger_row(pages, monkeypatch):
    suite, root, out = pages
    order = []
    real = CallLedger.record
    monkeypatch.setattr(CallLedger, "record", lambda self, rec: (order.append(("row", rec.pair_id, rec.reader)), real(self, rec))[1])
    real_w = tx._write_atomic
    monkeypatch.setattr(tx, "_write_atomic", lambda p, t: (order.append(("file", p.name)), real_w(p, t))[1])
    run(root, out, FakeBatchClient([[ok(suite[0].table)] * 4]))
    assert order.index(("file", "S000.a.1.json")) < order.index(("row", "S000", "a"))


def test_a_lost_raw_file_is_rewritten_from_the_collected_result(pages):
    suite, root, out = pages
    bc = FakeBatchClient([[ok(suite[0].table)] * 2 + [ok(suite[1].table)] * 2], collect_error=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        run(root, out, bc)
    [b] = json.loads((out / "batches.json").read_text(encoding="utf-8"))["batches"]
    results = {cid: ok((suite[0] if m["pair_id"] == "S000" else suite[1]).table) for cid, m in b["items"].items()}
    # a run that recorded one row, then died before marking the batch collected, with its raw file lost
    m = next(m for m in b["items"].values() if m["pair_id"] == "S000" and m["reader"] == "a")
    from table_check.llm.ledger import CallRecord
    CallLedger(out / "calls.sqlite").record(CallRecord("transcribe", "claude-haiku-5-5", "S000", "a", 1, USAGE,
                                                       HALF, False, "ok", m["request_sha256"], True))
    (out / "raw").mkdir(exist_ok=True)
    s = run(root, out, FakeBatchClient([], known={"fake-batch-1": results}))
    assert s.stopped is None and (out / "raw" / "S000.a.1.json").exists() and (out / "S000.a.json").exists()
    assert len(CallLedger(out / "calls.sqlite").rows()) == 4


def test_a_missing_result_entry_is_a_failed_attempt(pages):
    suite, root, out = pages
    bc = FakeBatchClient([[ok(suite[0].table)] * 4], collect_error=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        run(root, out, bc)
    [b] = json.loads((out / "batches.json").read_text(encoding="utf-8"))["batches"]
    cids = list(b["items"])
    results = {cid: ok(suite[0].table) for cid in cids[1:]}       # the first entry never came back
    gone = b["items"][cids[0]]
    bc2 = FakeBatchClient([["errored"]], known={"fake-batch-1": results})
    run(root, out, bc2)
    rows = [r for r in CallLedger(out / "calls.sqlite").rows() if (r["pair_id"], r["reader"]) == (gone["pair_id"], gone["reader"])]
    assert rows[0]["outcome"] == "error:batch-missing" and rows[0]["cost_nano"] == 0 and rows[0]["attempt"] == 1


def _stale_state(out, bound):
    out.mkdir(parents=True, exist_ok=True)
    (out / "batches.json").write_text(json.dumps({"batches": [{"id": "old-1", "collected": False, "items": {
        "c0": {"pair_id": "S999", "reader": "a", "attempt": 1, "request_sha256": "x", "bound": bound}}}]}),
        encoding="utf-8")


def test_a_stale_pair_is_recorded_and_held_to_the_prompt_bound(pages):
    suite, root, out = pages
    _stale_state(out, 10)
    s = run(root, out, FakeBatchClient([], known={"old-1": {"c0": ok(suite[0].table)}}))
    assert s.stopped == "error" and s.error == "prompt bound exceeded"
    [r] = CallLedger(out / "calls.sqlite").rows()
    assert r["pair_id"] == "S999" and r["outcome"] == "bound_exceeded" and r["cost_nano"] == HALF


def test_a_stale_pair_within_the_bound_is_recorded_and_the_run_goes_on(pages):
    suite, root, out = pages
    _stale_state(out, 10**9)
    bc = FakeBatchClient([[ok(suite[0].table)] * 2 + [ok(suite[1].table)] * 2], known={"old-1": {"c0": ok(suite[0].table)}})
    s = run(root, out, bc)
    assert s.stopped is None and s.written == {"a": 2, "b": 2}
    assert CallLedger(out / "calls.sqlite").rows()[0]["outcome"] == "invalid"


def _stub_client(retrieve, results, sleeps):
    from types import SimpleNamespace as N
    from table_check.llm import client as c
    bc = c.AnthropicBatchClient.__new__(c.AnthropicBatchClient)
    bc._client = N(messages=N(batches=N(retrieve=retrieve, results=results)))
    bc._poll, bc._sleep, bc._say = 60, sleeps.append, lambda *_: None
    return bc


def _ended():
    from types import SimpleNamespace as N
    return N(processing_status="ended", request_counts=N(processing=0, succeeded=0, errored=0, canceled=0, expired=0))


def test_collect_retries_transient_errors_with_capped_backoff():
    import anthropic, httpx2 as httpx
    sleeps, calls = [], {"n": 0}
    def retrieve(i):
        calls["n"] += 1
        if calls["n"] <= 9:
            raise [anthropic.APIConnectionError(request=httpx.Request("POST", "http://x.invalid")),
                   _http_error(anthropic.InternalServerError, 503), _http_error(anthropic.RateLimitError, 429)][calls["n"] % 3]
        return _ended()
    bc = _stub_client(retrieve, lambda i: [], sleeps)
    assert bc.collect("b") == {} and calls["n"] == 10 and len(sleeps) == 9 and max(sleeps) <= 300
    assert sleeps == sorted(sleeps) and sleeps[-1] == 300


def test_collect_gives_up_after_ten_failures_in_a_row_and_stops_at_a_4xx():
    import anthropic, httpx2 as httpx
    sleeps = []
    bc = _stub_client(lambda i: (_ for _ in ()).throw(anthropic.APIConnectionError(request=httpx.Request("POST", "http://x.invalid"))),
                      lambda i: [], sleeps)
    with pytest.raises(anthropic.APIConnectionError):
        bc.collect("b")
    assert len(sleeps) == 9
    sleeps2 = []
    bc = _stub_client(lambda i: (_ for _ in ()).throw(_http_error(anthropic.NotFoundError, 404)), lambda i: [], sleeps2)
    with pytest.raises(anthropic.NotFoundError):
        bc.collect("b")
    assert sleeps2 == []


# ---- final review fixes ----

def test_a_round_stops_at_the_pause_line(pages):
    suite, root, out = pages
    bc = FakeBatchClient([[ok(suite[0].table), ok(suite[0].table), ok(suite[1].table)]])
    s = run(root, out, bc, budget=1_500_000)                     # the line is 1_200_000; three worst cases are 937_500
    assert s.stopped == "pause" and len(bc.submitted[0]) == 3 and s.calls == 3
    assert (out / "S000.a.json").exists() and (out / "S000.b.json").exists() and (out / "S001.a.json").exists()
    assert len(CallLedger(out / "calls.sqlite").rows()) == 3


def test_past_the_pause_a_round_goes_up_to_the_budget(pages, tmp_path):
    suite, root, out = pages
    bc = FakeBatchClient([[ok(suite[0].table)] * 2 + [ok(suite[1].table)] * 2])
    s = run(root, out, bc, budget=1_500_000, past_pause=True)
    assert s.stopped is None and len(bc.submitted[0]) == 4


def test_the_pause_line_can_leave_nothing_to_send(pages):
    suite, root, out = pages
    s = run(root, out, FakeBatchClient([]), budget=390_000)      # one worst case is 312_500; the line is 312_000
    assert s.stopped == "pause" and not (out / "batches.json").exists()


def _uncollected(pages):
    suite, root, out = pages
    with pytest.raises(KeyboardInterrupt):
        run(root, out, FakeBatchClient([[ok(suite[0].table)] * 4], collect_error=KeyboardInterrupt()))
    return suite, root, out


def test_an_unbatched_run_refuses_while_a_batch_is_uncollected(pages):
    suite, root, out = _uncollected(pages)
    fc = FakeClient([ok(suite[0].table)] * 4)
    with pytest.raises(tx.BatchNotCollected) as e:
        tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert "--batch" in str(e.value) and fc.sent == []


def test_an_unbatched_run_refuses_for_an_entry_with_no_id(pages):
    suite, root, out = pages
    out.mkdir(parents=True)
    (out / "batches.json").write_text(json.dumps({"batches": [{"id": None, "collected": False, "items": {}}]}), encoding="utf-8")
    with pytest.raises(tx.BatchNotCollected):
        tx.transcribe(root, out, FakeClient([]), MODELS, Budget(10**9))


def test_an_unbatched_run_goes_on_once_every_batch_is_collected(pages):
    suite, root, out = pages
    run(root, out, FakeBatchClient([[ok(suite[0].table)] * 2 + [ok(suite[1].table)] * 2]))
    fc = FakeClient([])
    s = tx.transcribe(root, out, fc, MODELS, Budget(10**9))
    assert s.stopped is None and s.calls == 0 and fc.sent == []


def test_a_batch_dry_run_counts_the_uncollected_batches(pages):
    suite, root, out = _uncollected(pages)
    before = {p.name: p.read_bytes() for p in out.iterdir() if p.is_file()}
    s = tx.transcribe(root, out, None, MODELS, Budget(10**9), dry_run=True, batch=True)
    assert s.uncollected_batches == 1 and s.planned_calls == 4
    assert s.worst_case_nano == 4 * 2 * 312_500                  # each reader: the sent item and one more attempt
    assert before == {p.name: p.read_bytes() for p in out.iterdir() if p.is_file()}
    s = tx.transcribe(root, tmp_path_none(out), None, MODELS, Budget(10**9), dry_run=True, batch=True)
    assert s.uncollected_batches == 0


def tmp_path_none(out):
    return out.parent / "nothing-here"


def test_the_command_says_how_many_batches_are_uncollected(pages, capsys):
    from table_check.__main__ import main
    suite, root, out = _uncollected(pages)
    assert main(["transcribe", str(root), str(out), "--budget", "3", "--dry-run", "--batch"]) == 0
    assert "uncollected batches: 1" in capsys.readouterr().out


def test_an_unbatched_dry_run_says_a_batch_is_uncollected(pages, capsys):
    from table_check.__main__ import main
    suite, root, out = _uncollected(pages)
    s = tx.transcribe(root, out, None, MODELS, Budget(10**9), dry_run=True)
    assert s.uncollected_batches == 1 and s.worst_case_nano == 4 * 2 * 625_000      # the plan itself is as before
    assert main(["transcribe", str(root), str(out), "--budget", "3", "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "uncollected batches: 1" in text and "will refuse" in text and "--batch" in text
    assert main(["transcribe", str(root), str(out), "--budget", "3", "--dry-run", "--batch"]) == 0
    assert "will refuse" not in capsys.readouterr().out

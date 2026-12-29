# tests/llm/test_ledger.py
from dataclasses import replace
import pytest
from table_check.llm.ledger import CallLedger, CallRecord
from table_check.llm.prices import Usage
REC = CallRecord(purpose="transcribe", model="claude-haiku-5-5", pair_id="S000", reader="a", attempt=1,
                 usage=Usage(10, 5, 0, 0), cost_nano=3500, cost_is_bound=False, outcome="ok",
                 request_sha256="0" * 64)
def test_records_sum_and_persist(tmp_path):
    p = tmp_path / "calls.sqlite"
    led = CallLedger(p)
    assert led.spent_nano() == 0 and CallLedger.read_spent(tmp_path / "none.sqlite") is None
    assert not (tmp_path / "none.sqlite").exists()
    led.record(REC); led.record(replace(REC, attempt=2, cost_nano=1500, outcome="invalid"))
    assert led.spent_nano() == 5000 and CallLedger(p).spent_nano() == 5000 and CallLedger.read_spent(p) == 5000
    rows = led.rows()
    assert [r["attempt"] for r in rows] == [1, 2] and rows[1]["outcome"] == "invalid"
    assert rows[0]["at_utc"].endswith("Z") and len(rows[0]["at_utc"]) == 20 and rows[0]["cost_is_bound"] == 0
def test_columns_hold_no_page_content(tmp_path):
    assert CallLedger(tmp_path / "c.sqlite").columns() == (
        "id", "at_utc", "purpose", "model", "pair_id", "reader", "attempt", "input_tokens", "output_tokens",
        "cache_write_tokens", "cache_read_tokens", "cost_nano", "cost_is_bound", "outcome", "request_sha256", "batch")
def test_unsafe_ids_refused(tmp_path):
    led = CallLedger(tmp_path / "c.sqlite")
    for bad in (replace(REC, pair_id="../S000"), replace(REC, pair_id="a b"), replace(REC, reader="c")):
        with pytest.raises(ValueError):
            led.record(bad)
    assert led.rows() == []
def test_no_connection_left_open(tmp_path):
    p = tmp_path / "c.sqlite"
    led = CallLedger(p); led.record(REC); led.spent_nano(); led.rows()
    p.unlink()                                               # fails on Windows if a handle is still open
    assert not p.exists()
@pytest.mark.parametrize("bad", [replace(REC, cost_nano=1.5), replace(REC, cost_nano=True), replace(REC, cost_nano="1"),
                                 replace(REC, usage=Usage(10.0, 5, 0, 0)), replace(REC, usage=Usage(10, None, 0, 0)),
                                 replace(REC, usage=Usage(10, 5, False, 0))])
def test_non_integer_money_and_counts_refused(tmp_path, bad):
    led = CallLedger(tmp_path / "c.sqlite")
    with pytest.raises(ValueError):
        led.record(bad)
    assert led.rows() == []
def test_read_only_reads(tmp_path):
    import sqlite3
    from contextlib import closing
    p = tmp_path / "with space" / "calls.sqlite"; p.parent.mkdir()
    CallLedger(p).record(REC)
    assert CallLedger.read_spent(p) == 3500 and [r["attempt"] for r in CallLedger.read_rows(p)] == [1]
    assert CallLedger.read_rows(tmp_path / "none.sqlite") is None and not (tmp_path / "none.sqlite").exists()
    other = tmp_path / "other.sqlite"
    with closing(sqlite3.connect(other)) as con:
        con.execute("CREATE TABLE t (x)"); con.commit()
    with pytest.raises(ValueError):
        CallLedger.read_spent(other)
    with closing(sqlite3.connect(other)) as con:
        assert [r[0] for r in con.execute("SELECT name FROM sqlite_master")] == ["t"]
    junk = tmp_path / "junk.sqlite"; junk.write_bytes(b"this is not a database file at all" * 10)
    for read in (CallLedger.read_spent, CallLedger.read_rows):
        with pytest.raises(ValueError) as e:
            read(junk)
        assert str(tmp_path) not in str(e.value)
    assert junk.read_bytes() == b"this is not a database file at all" * 10
def test_the_router_is_reader_r(tmp_path):
    led = CallLedger(tmp_path / "c.sqlite")
    led.record(replace(REC, purpose="route", reader="r"))
    assert [(r["purpose"], r["reader"]) for r in led.rows()] == [("route", "r")]
def test_batch_mark_and_old_ledgers(tmp_path):
    import sqlite3
    p = tmp_path / "old.sqlite"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, at_utc TEXT, purpose TEXT, model TEXT, pair_id TEXT, "
                "reader TEXT, attempt INTEGER, input_tokens INTEGER, output_tokens INTEGER, cache_write_tokens INTEGER, "
                "cache_read_tokens INTEGER, cost_nano INTEGER, cost_is_bound INTEGER, outcome TEXT, request_sha256 TEXT)")
    con.commit(); con.close()
    led = CallLedger(p)
    assert led.columns()[-1] == "batch"
    led.record(REC); led.record(replace(REC, attempt=2, batch=True))
    assert [r["batch"] for r in led.rows()] == [0, 1]

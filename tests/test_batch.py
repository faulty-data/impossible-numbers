# tests/test_batch.py
import datetime as dt, json, pytest
from dataclasses import replace
from table_check.model import save_table
from table_check.protocol import freeze_protocol, ProtocolNotFrozen
from table_check.batch import run_batch
from tests.builders import reg1
L = {"*": .05, "**": .01}
def table(tid, coef, se): return replace(reg1(coef, se, parens_hold="se", star_legend=L, tails=2), table_id=tid)
@pytest.fixture
def setup(tmp_path):
    pairs = tmp_path / "pairs"; pairs.mkdir()
    for t in (table("T1", "0.01**", "(0.02)"), table("T2", "0.25**", "(0.10)")):     # T1 is flagged, T2 is clean
        save_table(t, pairs / f"{t.table_id}.a.json"); save_table(t, pairs / f"{t.table_id}.b.json")
    proto = tmp_path / "protocol.toml"; proto.write_text('[protocol]\nstatus = "final"\n[params]\n', encoding="utf-8")
    return tmp_path, pairs, proto
def frozen(setup):
    tmp, pairs, proto = setup
    freeze_protocol(proto, tmp / "FROZEN.json", dt.date(2026, 12, 13))
    return tmp, pairs, proto, tmp / "FROZEN.json"
def test_refuses_without_frozen_protocol(setup):
    tmp, pairs, proto = setup
    with pytest.raises(ProtocolNotFrozen): run_batch(pairs, tmp / "out", proto, tmp / "FROZEN.json")
    assert not (tmp / "out").exists()
def test_runs_and_resumes(setup):
    tmp, pairs, proto, rec = frozen(setup)
    s = run_batch(pairs, tmp / "out", proto, rec)
    assert s.tables == 2 and s.flags == 1 and s.by_status == {"flags": 1, "clean": 1} and s.unreadable == {}
    assert len(list((tmp / "out" / "evidence").iterdir())) == 1
    assert len(list((tmp / "out" / "cards").glob("*.html"))) == 1
    again = run_batch(pairs, tmp / "out", proto, rec)
    assert again.resumed == 2                                      # and a resumed run reports the same totals
    assert (again.tables, again.flags, again.by_status, again.tested) == (s.tables, s.flags, s.by_status, s.tested)
    assert json.loads((tmp / "out" / "summary.json").read_text(encoding="utf-8"))["flags"] == 1
def test_real_papers_need_public_posting(setup):
    from table_check.protocol import ProtocolNotPosted, record_public_posting
    tmp, pairs, proto, rec = frozen(setup)
    with pytest.raises(ProtocolNotPosted): run_batch(pairs, tmp / "real", proto, rec, require_posted=True)
    assert not (tmp / "real").exists()
    record_public_posting(rec, "https://example.org/protocol", dt.date(2026, 12, 14))
    assert run_batch(pairs, tmp / "real", proto, rec, require_posted=True).tables == 2
def test_crash_before_the_outcome_file_loses_nothing(setup):
    from table_check.evidence import Ledger, audit_evidence
    tmp, pairs, proto, rec = frozen(setup)
    run_batch(pairs, tmp / "out", proto, rec)
    (tmp / "out" / "outcomes" / "T1.json").unlink()                # as if the run died after T1's bundle and before its outcome file
    s = run_batch(pairs, tmp / "out", proto, rec)
    assert s.resumed == 1 and s.tables == 2 and s.flags == 1
    led = Ledger(tmp / "out" / "ledger.sqlite")
    assert len(led.bundles()) == 1 and audit_evidence(tmp / "out" / "evidence", led) == []
def test_changed_input_under_a_finished_table_stops_the_run(setup):
    from table_check.batch import InputChanged
    tmp, pairs, proto, rec = frozen(setup)
    run_batch(pairs, tmp / "out", proto, rec)
    save_table(table("T2", "0.30**", "(0.10)"), pairs / "T2.a.json")
    with pytest.raises(InputChanged): run_batch(pairs, tmp / "out", proto, rec)
def test_unreadable_pairs_are_listed_and_tried_again(setup):
    tmp, pairs, proto, rec = frozen(setup)
    (pairs / "T3.a.json").write_text("{not json", encoding="utf-8")                   # a broken file with no second transcription
    save_table(table("T4", "0.25**", "(0.10)"), pairs / "T4.a.json")   # a second transcription that has not arrived yet
    s = run_batch(pairs, tmp / "out", proto, rec)
    assert s.tables == 2 and s.by_status == {"flags": 1, "clean": 1} and set(s.unreadable) == {"T3", "T4"}
    assert set(json.loads((tmp / "out" / "summary.json").read_text(encoding="utf-8"))["unreadable"]) == {"T3", "T4"}
    assert not (tmp / "out" / "outcomes" / "T3.json").exists() and not (tmp / "out" / "outcomes" / "T4.json").exists()
    save_table(table("T4", "0.25**", "(0.10)"), pairs / "T4.b.json")
    s = run_batch(pairs, tmp / "out", proto, rec)
    assert s.tables == 3 and s.resumed == 2 and s.by_status == {"flags": 1, "clean": 2} and set(s.unreadable) == {"T3"}
def test_output_folder_belongs_to_one_frozen_record(setup):
    from table_check.batch import RunMismatch
    tmp, pairs, proto, rec = frozen(setup)
    run_batch(pairs, tmp / "out", proto, rec)
    v2 = tmp / "protocol_v2.toml"; v2.write_text('[protocol]\nversion = "2"\nstatus = "final"\n[params]\n', encoding="utf-8")
    freeze_protocol(v2, tmp / "FROZEN_v2.json", dt.date(2026, 12, 14))
    with pytest.raises(RunMismatch): run_batch(pairs, tmp / "out", v2, tmp / "FROZEN_v2.json")
    written = "".join(p.read_text(encoding="utf-8") for p in (tmp / "out").rglob("*") if p.suffix in (".json", ".html"))
    assert str(tmp) not in written                                 # no folder name in anything the run wrote
def test_two_runs_cannot_share_a_folder_at_once(setup):
    import sqlite3
    from table_check.batch import RunInProgress
    tmp, pairs, proto, rec = frozen(setup)
    run_batch(pairs, tmp / "out", proto, rec)
    other = sqlite3.connect(tmp / "out" / "run.lock", timeout=0, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")                               # as another run would hold it
    with pytest.raises(RunInProgress): run_batch(pairs, tmp / "out", proto, rec)
    other.close()
    assert run_batch(pairs, tmp / "out", proto, rec).resumed == 2  # the lock goes with its holder: nothing to clean up
def test_commands(setup, capsys):
    from table_check.__main__ import main
    tmp, pairs, proto = setup
    rec = ["--protocol", str(proto), "--record", str(tmp / "FROZEN.json")]
    assert main(["run", str(pairs), str(tmp / "out"), *rec]) == 2  # not frozen yet: one line, no traceback
    assert "frozen" in capsys.readouterr().err and not (tmp / "out").exists()
    assert main(["freeze-protocol", *rec]) == 0
    assert main(["run", str(pairs), str(tmp / "out"), *rec]) == 0
    assert main(["audit", str(tmp / "out")]) == 0 and "evidence intact: 1 bundles" in capsys.readouterr().out
    assert main(["run", str(pairs), str(tmp / "real"), *rec, "--real-papers"]) == 2
    assert main(["record-posting", "https://example.org/protocol", "--record", str(tmp / "FROZEN.json")]) == 0
    assert main(["run", str(pairs), str(tmp / "real"), *rec, "--real-papers"]) == 0
    assert main(["fingerprint"]) == 0
def test_same_table_under_two_names_is_counted_once(setup):
    from table_check.evidence import Ledger
    tmp, pairs, proto, rec = frozen(setup)
    for side in "ab": save_table(table("T1", "0.01**", "(0.02)"), pairs / f"T1_copy.{side}.json")
    for _ in range(2):                                             # the first run, then a restart
        s = run_batch(pairs, tmp / "out", proto, rec)
        assert s.tables == 2 and s.flags == 1 and s.unreadable == {"T1_copy": "same paper and table as T1"}
        assert len(Ledger(tmp / "out" / "ledger.sqlite").bundles()) == 1
    assert not (tmp / "out" / "outcomes" / "T1_copy.json").exists()
def test_totals_must_agree_with_the_ledger(setup):
    from table_check.evidence import EvidenceMismatch
    tmp, pairs, proto, rec = frozen(setup)
    run_batch(pairs, tmp / "out", proto, rec)
    (tmp / "out" / "ledger.sqlite").unlink()                       # the ledger is gone, but an outcome file still lists a flag
    with pytest.raises(EvidenceMismatch): run_batch(pairs, tmp / "out", proto, rec)
def test_summary_counts_the_cells_both_transcriptions_agreed_on(setup):
    from table_check.model import Role
    from tests.builders import tbl
    tmp, pairs, proto, rec = frozen(setup)
    two = lambda x: replace(tbl("regression", [("x", "M1", Role.COEF, x), ("x", "M1", Role.PAREN, "(0.10)"), ("w", "M1", Role.COEF, "0.50**"), ("w", "M1", Role.PAREN, "(0.10)")],
                                parens_hold="se", star_legend=L, tails=2), table_id="T2")
    save_table(two("0.25**"), pairs / "T2.a.json"); save_table(two("0.26**"), pairs / "T2.b.json")   # one cell read differently
    for _ in range(2):
        s = run_batch(pairs, tmp / "out", proto, rec)              # that cell and its partner are dropped; the other row is tested
        assert (s.cells_total, s.cells_agreed) == (6, 4) and s.by_status == {"flags": 1, "clean": 1}
    assert json.loads((tmp / "out" / "summary.json").read_text(encoding="utf-8"))["cells_agreed"] == 4
def test_protocol_changed_while_it_was_being_read_is_refused(setup, monkeypatch):
    import table_check.batch as b
    tmp, pairs, proto, rec = frozen(setup)
    real = b.load_params
    def load_then_edit(path):
        params = real(path); proto.write_text(proto.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8"); return params
    monkeypatch.setattr(b, "load_params", load_then_edit)
    with pytest.raises(ProtocolNotFrozen): run_batch(pairs, tmp / "out", proto, rec)
    assert not (tmp / "out" / "outcomes").exists()
def test_missing_pairs_folder_is_one_line(setup, capsys):
    from table_check.__main__ import main
    tmp, pairs, proto, rec = frozen(setup)
    assert main(["run", str(tmp / "nowhere"), str(tmp / "out"), "--protocol", str(proto), "--record", str(rec)]) == 2
    err = capsys.readouterr().err
    assert "nowhere" in err and str(tmp) not in err and not (tmp / "out").exists()
    assert main(["run", str(pairs), str(tmp / "out"), "--protocol", str(proto), "--record", str(rec)]) == 0
    assert "cells: 4 of 4 agreed" in capsys.readouterr().out
def test_summary_counts_split_notes_and_flags_raised_under_one_reading_s_notes(setup, capsys):
    from table_check.__main__ import main
    tmp, pairs, proto, rec = frozen(setup)
    t = table("T3", "0.036**", "(0.020)")       # p of at least .06: within ** at .10 under one legend, past ** at .01 under the other
    save_table(replace(t, notes=replace(t.notes, star_legend={"**": .10})), pairs / "T3.a.json")
    save_table(t, pairs / "T3.b.json")
    for _ in range(2):                                             # the first run, then a resumed one
        s = run_batch(pairs, tmp / "out", proto, rec)
        assert (s.notes_split, s.split_flag_tables) == (1, 1)
        assert s.tables == 3 and s.flags == 1 and s.by_status == {"flags": 1, "clean": 2}
    d = json.loads((tmp / "out" / "summary.json").read_text(encoding="utf-8"))
    assert (d["notes_split"], d["split_flag_tables"]) == (1, 1)
    out = json.loads((tmp / "out" / "outcomes" / "T3.json").read_text(encoding="utf-8"))
    assert out["status"] == "clean" and [(f["reading"], f["check"]) for f in out["split_flags"]] == [("B", "stars")]
    assert main(["run", str(pairs), str(tmp / "out"), "--protocol", str(proto), "--record", str(rec)]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert "tables whose two readings stated the notes differently (checked under both): 1" in printed
    assert "tables with a flag under one reading's notes only: 1" in printed

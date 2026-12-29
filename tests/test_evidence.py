# tests/test_evidence.py
import os, sqlite3, stat, pytest
from table_check.params import Params
from table_check.runner import run_table
from table_check.card import build_card
from table_check.evidence import Ledger, write_bundle, verify_bundle, BundleExistsError, checker_fingerprint
from tests.builders import reg1

@pytest.fixture
def made(tmp_path):
    t = reg1("0.01**", "(0.02)", parens_hold="se", star_legend={"*": .05, "**": .01}, tails=2)
    o = run_table(t, t, Params()); f = o.flags[0]
    pdf = tmp_path / "paper.pdf"; pdf.write_bytes(b"%PDF-1.4 test")
    led = Ledger(tmp_path / "ledger.sqlite")
    rec = write_bundle(tmp_path / "ev", led, f, o, (t, t), build_card(f, o.table, None), {"paper.pdf": pdf}, None, checker_fingerprint())
    return tmp_path, led, rec, (f, o, t)

def test_bundle_written_and_verifies(made):
    tmp, led, rec, _ = made
    d = tmp / "ev" / rec.bundle_id
    assert (d / "files" / "paper.pdf").exists() and (d / "manifest.json").exists()
    assert verify_bundle(d) and not os.stat(d / "flag.json").st_mode & stat.S_IWUSR
    assert led.bundles() == [rec]

def test_never_overwritten(made):
    tmp, led, rec, (f, o, t) = made
    with pytest.raises(BundleExistsError):
        write_bundle(tmp / "ev", led, f, o, (t, t), build_card(f, o.table, None), {}, None, "v")

def test_tamper_detected(made):
    tmp, _, rec, _ = made
    p = tmp / "ev" / rec.bundle_id / "flag.json"
    os.chmod(p, 0o644); p.write_text("{}", encoding="utf-8")
    assert not verify_bundle(tmp / "ev" / rec.bundle_id)

def test_ledger_append_only(made):
    tmp, led, rec, _ = made
    con = sqlite3.connect(tmp / "ledger.sqlite")
    with pytest.raises(sqlite3.DatabaseError): con.execute("DELETE FROM bundles")
    with pytest.raises(sqlite3.DatabaseError): con.execute("UPDATE bundles SET paper_id='x'")

from table_check.evidence import ensure_bundle, read_bundle_record, audit_evidence, EvidenceMismatch

def _unlock(d):
    for dp, _, names in os.walk(d):
        os.chmod(dp, 0o755)
        for n in names: os.chmod(os.path.join(dp, n), 0o644)

def test_rewritten_manifest_is_caught_by_the_ledger(made):
    import hashlib, json
    tmp, led, rec, _ = made
    d = tmp / "ev" / rec.bundle_id
    assert verify_bundle(d, rec.manifest_sha256) and read_bundle_record(d) == rec and led.get(rec.bundle_id) == rec
    assert audit_evidence(tmp / "ev", led) == []
    _unlock(d); (d / "flag.json").write_text("{}", encoding="utf-8")
    m = json.loads((d / "manifest.json").read_text(encoding="utf-8")); m["flag.json"] = hashlib.sha256(b"{}").hexdigest()
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    assert verify_bundle(d)                                        # the bundle alone looks whole
    assert not verify_bundle(d, rec.manifest_sha256)               # the ledger's copy of the hash says otherwise
    assert len(audit_evidence(tmp / "ev", led)) == 1

def test_crash_after_the_move_is_repaired_on_the_next_run(made):
    tmp, _, rec, (f, o, t) = made
    card = build_card(f, o.table, None); files = {"paper.pdf": tmp / "paper.pdf"}
    led2 = Ledger(tmp / "ledger2.sqlite")                          # a ledger that never got the row
    assert led2.get(rec.bundle_id) is None and not (tmp / "ledger2.sqlite").exists()
    assert len(audit_evidence(tmp / "ev", led2)) == 1
    again, created = ensure_bundle(tmp / "ev", led2, f, o, (t, t), card, files, None, checker_fingerprint())
    assert not created and again == rec and led2.bundles() == [rec] and audit_evidence(tmp / "ev", led2) == []
    same, created = ensure_bundle(tmp / "ev", led2, f, o, (t, t), card, files, None, checker_fingerprint())
    assert not created and same == rec and led2.bundles() == [rec]            # doing it again changes nothing

def test_different_evidence_under_the_same_flag_stops(made):
    tmp, led, rec, (f, o, t) = made
    card = build_card(f, o.table, None)
    other = tmp / "other.pdf"; other.write_bytes(b"%PDF-1.4 another file")
    with pytest.raises(EvidenceMismatch):                          # another file under the same name
        ensure_bundle(tmp / "ev", led, f, o, (t, t), card, {"paper.pdf": other}, None, checker_fingerprint())
    with pytest.raises(EvidenceMismatch):                          # another checker version
        ensure_bundle(tmp / "ev", led, f, o, (t, t), card, {"paper.pdf": tmp / "paper.pdf"}, None, "0.0.0+other")
    with pytest.raises(EvidenceMismatch):                          # an attachment fewer
        ensure_bundle(tmp / "ev", led, f, o, (t, t), card, {}, None, checker_fingerprint())
    assert led.bundles() == [rec] and verify_bundle(tmp / "ev" / rec.bundle_id, rec.manifest_sha256)

def test_new_flag_is_written_once(tmp_path):
    t = reg1("0.01**", "(0.02)", parens_hold="se", star_legend={"*": .05, "**": .01}, tails=2)
    o = run_table(t, t, Params()); f = o.flags[0]; led = Ledger(tmp_path / "ledger.sqlite")
    rec, created = ensure_bundle(tmp_path / "ev", led, f, o, (t, t), build_card(f, o.table, None), {}, None, "v")
    assert created and led.bundles() == [rec] and audit_evidence(tmp_path / "ev", led) == []
    with pytest.raises(BundleExistsError):                         # the strict call refuses as soon as the ledger knows the flag
        write_bundle(tmp_path / "elsewhere", led, f, o, (t, t), build_card(f, o.table, None), {}, None, "v")
    assert not (tmp_path / "elsewhere").exists()

def test_missing_bundle_and_leftover_folder_are_reported(made):
    import shutil
    tmp, led, rec, (f, o, t) = made
    (tmp / "ev" / ".tmp-deadbeef").mkdir()
    assert len(audit_evidence(tmp / "ev", led)) == 1
    d = tmp / "ev" / rec.bundle_id; _unlock(d); shutil.rmtree(d)
    problems = audit_evidence(tmp / "ev", led)
    assert len(problems) == 2 and str(tmp) not in " ".join(problems)
    with pytest.raises(EvidenceMismatch):                          # the ledger lists evidence that is gone: stop, never rebuild quietly
        ensure_bundle(tmp / "ev", led, f, o, (t, t), build_card(f, o.table, None), {"paper.pdf": tmp / "paper.pdf"}, None, checker_fingerprint())
    assert not d.exists()

def test_leftover_locked_temporary_folder_is_cleared(tmp_path):
    t = reg1("0.01**", "(0.02)", parens_hold="se", star_legend={"*": .05, "**": .01}, tails=2)
    o = run_table(t, t, Params()); f = o.flags[0]
    stale = tmp_path / "ev" / f".tmp-{f.flag_id}"; (stale / "files").mkdir(parents=True)
    (stale / "files" / "x.bin").write_bytes(b"x")
    for p in (stale / "files" / "x.bin", stale / "files", stale): os.chmod(p, 0o444 if p.is_file() else 0o555)
    rec = write_bundle(tmp_path / "ev", Ledger(tmp_path / "l.sqlite"), f, o, (t, t), build_card(f, o.table, None), {}, None, "v")
    assert not stale.exists() and verify_bundle(tmp_path / "ev" / rec.bundle_id, rec.manifest_sha256)

def test_ledger_verifications_are_append_only(made):
    from table_check.evidence import (VerificationRecord, ensure_verification_bundle, write_verification_bundle)
    tmp, led, rec, (f, o, t) = made
    record = {"flag_id": f.flag_id, "tier": 1, "lines": ["The PDF is the published version."]}
    raw = {"reread.1.txt": b'{"text": "x"}\n'}
    v = write_verification_bundle(tmp / "ev", led, f.flag_id, record, raw, None, "v")
    assert isinstance(v, VerificationRecord) and (v.flag_id, v.tier, v.checker_version) == (f.flag_id, 1, "v")
    assert led.verifications() == [v] and led.bundles() == [rec]
    folder = tmp / "ev" / f"{f.flag_id}.verify"
    assert verify_bundle(folder, v.manifest_sha256) and (folder / "raw" / "reread.1.txt").read_bytes() == raw["reread.1.txt"]
    assert audit_evidence(tmp / "ev", led) == []
    with pytest.raises(BundleExistsError):
        write_verification_bundle(tmp / "ev", led, f.flag_id, record, raw, None, "v")
    assert ensure_verification_bundle(tmp / "ev", led, f.flag_id, record, raw, None, "v") == (v, False)
    with pytest.raises(EvidenceMismatch):                          # another record under the same flag
        ensure_verification_bundle(tmp / "ev", led, f.flag_id, {**record, "tier": 2}, raw, None, "v")
    con = sqlite3.connect(tmp / "ledger.sqlite")
    with pytest.raises(sqlite3.DatabaseError): con.execute("DELETE FROM verifications")
    with pytest.raises(sqlite3.DatabaseError): con.execute("UPDATE verifications SET tier=2")
    con.close()
    led2 = Ledger(tmp / "ledger2.sqlite")                          # a ledger that never got the row is repaired from the bundle
    assert ensure_verification_bundle(tmp / "ev", led2, f.flag_id, record, raw, None, "v") == (v, False)
    assert led2.verifications() == [v]

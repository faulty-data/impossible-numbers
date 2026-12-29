# tests/test_protocol.py
import datetime as dt, json, pytest
from pathlib import Path
from table_check.params import Params, load_params
from table_check.protocol import freeze_protocol, require_frozen_protocol, ProtocolNotFrozen

FINAL = '[protocol]\nversion = "1"\nstatus = "final"\n[params]\nexception_min_flags = 4\n'

def test_repo_protocol_loads_defaults():
    assert load_params(Path("protocol/protocol.toml")) == Params()

def test_unknown_param_rejected(tmp_path):
    p = tmp_path / "p.toml"; p.write_text("[params]\nbogus = 1\n", encoding="utf-8")
    with pytest.raises(ValueError): load_params(p)

@pytest.mark.parametrize("line", [
    'eps = -1.0', 'eps = 0.001', 'eps = "1e-9"',
    'exception_min_flags = "3"', 'exception_min_flags = 0', 'exception_min_flags = 1', 'exception_min_flags = 2.5',
    'exception_min_flags = 3.0', 'exception_min_flags = true',
    'exception_min_flags_for_share = 0', 'exception_min_flags_for_share = 4',      # above exception_min_flags (3)
    'exception_min_share = 0', 'exception_min_share = 1.5', 'exception_min_share = 50',
    'coherence_max_relation_failures = -1', 'coherence_max_relation_failures = 1.0',
    'default_significance_line = 5', 'default_significance_line = 0', 'default_significance_line = 1',
    'gate1_min_hit_rate = 80', 'gate1_min_hit_rate = 0',
    'wilson_z = -2.0', 'wilson_z = 0', 'wilson_z = inf', 'wilson_z = nan', 'wilson_z = 5.5',
    'review_understated = 1', 'review_understated = "false"',
    'missing_allowance = -0.1', 'missing_allowance = 0.6', 'missing_allowance = "0.1"',
    'assume_wald_ci = 1', 'assume_wald_ci = "true"',
    'assumed_star_legend_when_unstated = 1', 'parens_unstated_test_all_readings = "true"',
    'percent_base_unstated_test_both = 0', 'binary_from_row_label = 1', 'tier2_candidate_on_crossing = "yes"',
    'binary_from_row_label_max_sd = 0', 'binary_from_row_label_max_sd = 1.5', 'binary_from_row_label_max_sd = "0.6"',
    'binary_unknown_n = 1', 'binary_unknown_n = 30.0', 'binary_unknown_n = true',
])
def test_bad_param_values_rejected(tmp_path, line):
    p = tmp_path / "p.toml"; p.write_text("[params]\n" + line + "\n", encoding="utf-8")
    with pytest.raises(ValueError): load_params(p)

def test_good_param_values_accepted(tmp_path):
    from dataclasses import replace
    p = tmp_path / "p.toml"
    p.write_text("[params]\neps = 0\nexception_min_flags = 2\nexception_min_flags_for_share = 2\n"
                 "exception_min_share = 1\ngate1_min_hit_rate = 1.0\nreview_understated = true\n", encoding="utf-8")
    v = load_params(p)
    assert v.exception_min_flags == 2 and v.review_understated is True and v.eps == 0
    assert replace(Params(), review_understated=True).review_understated is True
    with pytest.raises(ValueError): replace(Params(), eps=-1e-9)
    with pytest.raises(ValueError): Params(exception_min_flags=2, exception_min_flags_for_share=3)

def test_draft_cannot_be_frozen(tmp_path):
    p = tmp_path / "protocol.toml"; p.write_text(FINAL.replace('"final"', '"DRAFT"'), encoding="utf-8")
    with pytest.raises(ValueError):
        freeze_protocol(p, tmp_path / "FROZEN.json", dt.date(2026, 12, 13))
    assert not (tmp_path / "FROZEN.json").exists()

def test_freeze_then_require(tmp_path):
    p = tmp_path / "protocol.toml"; p.write_text(FINAL, encoding="utf-8"); r = tmp_path / "FROZEN.json"
    fp = freeze_protocol(p, r, dt.date(2026, 12, 13))
    assert fp.frozen_on == "2026-12-13" and len(fp.sha256) == 64
    assert require_frozen_protocol(p, r) == fp
    assert load_params(p).exception_min_flags == 4
    with pytest.raises(ValueError): freeze_protocol(p, r, dt.date(2026, 12, 14))

def test_missing_record_refused(tmp_path):
    p = tmp_path / "protocol.toml"; p.write_text(FINAL, encoding="utf-8")
    with pytest.raises(ProtocolNotFrozen): require_frozen_protocol(p, tmp_path / "FROZEN.json")

def test_edited_protocol_refused(tmp_path):
    p = tmp_path / "protocol.toml"; p.write_text(FINAL, encoding="utf-8"); r = tmp_path / "FROZEN.json"
    freeze_protocol(p, r, dt.date(2026, 12, 13)); p.write_text(FINAL + "# edit\n", encoding="utf-8")
    with pytest.raises(ProtocolNotFrozen): require_frozen_protocol(p, r)

def test_posting_recorded_once_and_required(tmp_path):
    from table_check.protocol import record_public_posting, require_posted_protocol, ProtocolNotPosted
    p = tmp_path / "protocol.toml"; p.write_text(FINAL, encoding="utf-8"); r = tmp_path / "FROZEN.json"
    fp = freeze_protocol(p, r, dt.date(2026, 12, 13))
    assert fp.public_url is None
    with pytest.raises(ProtocolNotPosted): require_posted_protocol(p, r)
    with pytest.raises(ValueError): record_public_posting(r, "osf.io/abcde", dt.date(2026, 12, 14))
    posted = record_public_posting(r, "https://example.org/protocol", dt.date(2026, 12, 14))
    assert posted.sha256 == fp.sha256 and posted.frozen_on == fp.frozen_on and posted.posted_on == "2026-12-14"
    assert require_posted_protocol(p, r) == posted
    with pytest.raises(ValueError): record_public_posting(r, "https://example.org/other", dt.date(2026, 12, 15))

def test_record_pins_the_code_and_holds_no_folder_name(tmp_path, monkeypatch):
    import table_check.protocol as pr
    from table_check.fingerprint import checker_fingerprint
    from table_check.protocol import record_public_posting, require_posted_protocol
    p = tmp_path / "protocol.toml"; p.write_text(FINAL, encoding="utf-8"); r = tmp_path / "FROZEN.json"
    fp = freeze_protocol(p, r, dt.date(2026, 12, 13))
    assert fp.checker == checker_fingerprint() and fp.protocol_path == "protocol.toml"
    assert str(tmp_path) not in r.read_text(encoding="utf-8")                      # a record that is posted publicly must not carry a folder name
    posted = record_public_posting(r, "https://example.org/protocol", dt.date(2026, 12, 14))
    assert posted.checker == fp.checker and require_posted_protocol(p, r) == posted
    monkeypatch.setattr(pr, "checker_fingerprint", lambda: "0.1.0+000000000000")
    with pytest.raises(ProtocolNotFrozen): require_frozen_protocol(p, r)   # the code is no longer the code that was frozen
    with pytest.raises(ProtocolNotFrozen): require_posted_protocol(p, r)

def test_record_without_a_code_fingerprint_is_refused(tmp_path):
    import os
    p = tmp_path / "protocol.toml"; p.write_text(FINAL, encoding="utf-8"); r = tmp_path / "FROZEN.json"
    freeze_protocol(p, r, dt.date(2026, 12, 13))
    d = json.loads(r.read_text(encoding="utf-8")); del d["checker"]
    os.chmod(r, 0o644); r.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ProtocolNotFrozen): require_frozen_protocol(p, r)

def test_fingerprint_ignores_line_endings_and_sees_every_code_change(tmp_path):
    from table_check.fingerprint import fingerprint_of, checker_fingerprint
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.py").write_bytes(b"x = 1\ny = 2\n"); (tmp_path / "sub" / "b.py").write_bytes(b"z = 3\n")
    one = fingerprint_of(tmp_path)
    assert len(one) == 64 and checker_fingerprint().count("+") == 1
    (tmp_path / "a.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    assert fingerprint_of(tmp_path) == one                         # a Windows checkout of the same code
    (tmp_path / "notes.txt").write_text("not code", encoding="utf-8")
    assert fingerprint_of(tmp_path) == one
    (tmp_path / "sub" / "b.py").write_bytes(b"z = 4\n")
    assert fingerprint_of(tmp_path) != one
    (tmp_path / "sub" / "b.py").write_bytes(b"z = 3\n"); (tmp_path / "sub" / "c.py").write_bytes(b"")
    assert fingerprint_of(tmp_path) != one                         # a new file, even an empty one

def test_missing_allowance_default_and_limits():
    assert Params().missing_allowance == 0.10 and Params(missing_allowance=0).missing_allowance == 0 and Params(missing_allowance=0.5).missing_allowance == 0.5
def test_assume_wald_ci_is_on_by_default_and_can_be_turned_off(tmp_path):
    assert Params().assume_wald_ci is True and Params(assume_wald_ci=False).assume_wald_ci is False
    p = tmp_path / "p.toml"; p.write_text("[params]\nassume_wald_ci = false\n", encoding="utf-8")
    assert load_params(p).assume_wald_ci is False

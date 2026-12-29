# tests/test_main.py
import io, sys
from table_check.synth.generate import generate_suite, write_suite
def test_output_is_utf8_whatever_the_console(tmp_path, monkeypatch):
    from table_check.__main__ import main
    write_suite(generate_suite(seed=11, n_tables=20), tmp_path)
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    assert main(["calibrate", str(tmp_path / "truth"), "--perfect", "--protocol", "protocol/protocol.toml"]) == 0
    out.flush()
    assert "–".encode("utf-8") in raw.getvalue()             # the dash of "95% CI 0.xxx–0.yyy"

import json
import shutil
import tomllib
from datetime import date
from pathlib import Path

import pytest

import text_check.run as run_module
from table_check.protocol import record_public_posting
from text_check.extract import PAIRING_WINDOW
from text_check.jats import ONE_TAILED_WORDS
from text_check.recompute import ADJUST_WORDS
from text_check.run import ALPHA, freeze, run_folder

ROOT = Path(__file__).resolve().parents[2]
FIX = Path(__file__).parent / "fixtures"
GROSS = """<?xml version="1.0" encoding="UTF-8"?>
<article><front><article-meta><article-id pub-id-type="doi">10.5555/example.9</article-id></article-meta></front>
<body><sec><title>Results</title><p>The groups differed, t(45) = 1.70, p = .03.</p></sec></body></article>
"""


def _setup(tmp_path, posted=False, fixtures=("basic.xml", "tables.xml")):
    proto = tmp_path / "protocol" / "text_check.toml"
    proto.parent.mkdir()
    shutil.copy(ROOT / "protocol" / "text_check.toml", proto)
    record = tmp_path / "protocol" / "text_check.FROZEN.json"
    freeze(proto, record, date(2026, 12, 20))
    if posted:
        record_public_posting(record, "https://example.org/registration", date(2026, 12, 20))
    xml = tmp_path / "xml"
    xml.mkdir()
    for name in fixtures:
        shutil.copy(FIX / name, xml / name)
    return xml, proto, record


def _no_absolute_paths(out, tmp_path):
    for name in ("results.jsonl", "flags.jsonl", "summary.json"):
        text = (out / name).read_text(encoding="utf-8")
        assert str(tmp_path) not in text
        assert str(ROOT) not in text


def test_run_refuses_without_record(tmp_path):
    proto = tmp_path / "text_check.toml"
    shutil.copy(ROOT / "protocol" / "text_check.toml", proto)
    (tmp_path / "xml").mkdir()
    with pytest.raises(SystemExit):
        run_folder(tmp_path / "xml", tmp_path / "out", proto, tmp_path / "missing.json", real_papers=False)
    assert not (tmp_path / "out" / "results.jsonl").exists()


def test_run_refuses_when_code_changes(tmp_path, monkeypatch):
    xml, proto, record = _setup(tmp_path, posted=True)
    monkeypatch.setattr(run_module, "fingerprint_of", lambda pkg_dir: "0" * 64)
    with pytest.raises(SystemExit) as stop:
        run_folder(xml, tmp_path / "out", proto, record, real_papers=True)
    assert "code" in str(stop.value)
    assert not (tmp_path / "out" / "results.jsonl").exists()


def test_run_refuses_when_protocol_changes(tmp_path):
    xml, proto, record = _setup(tmp_path, posted=True)
    proto.write_text(proto.read_text(encoding="utf-8").replace("alpha = 0.05", "alpha = 0.10"), encoding="utf-8")
    with pytest.raises(SystemExit):
        run_folder(xml, tmp_path / "out", proto, record, real_papers=True)


def test_run_refuses_real_papers_unposted(tmp_path):
    xml, proto, record = _setup(tmp_path, posted=False)
    with pytest.raises(SystemExit) as stop:
        run_folder(xml, tmp_path / "out", proto, record, real_papers=True)
    assert "post" in str(stop.value)
    run_folder(xml, tmp_path / "out", proto, record, real_papers=False)
    assert (tmp_path / "out" / "summary.json").exists()


def test_run_writes_three_files(tmp_path):
    xml, proto, record = _setup(tmp_path, posted=True)
    out = tmp_path / "out"
    summary = run_folder(xml, out, proto, record, real_papers=True)
    on_disk = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert on_disk == summary
    assert summary["results"] == 4
    assert summary["by_status"]["gross"] == 0
    assert summary["papers_read"] == 2 and summary["papers_with_no_result"] == 0
    lines = (out / "results.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4
    first = json.loads(lines[0])
    for key in ("doi", "section", "in_abstract", "text", "sentence", "status", "reason", "computed", "tails_used"):
        assert key in first
    assert (out / "flags.jsonl").read_text(encoding="utf-8") == ""
    _no_absolute_paths(out, tmp_path)

    (xml / "gross.xml").write_text(GROSS, encoding="utf-8")
    out2 = tmp_path / "out2"
    summary = run_folder(xml, out2, proto, record, real_papers=True)
    flags = (out2 / "flags.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(flags) == 1
    flag = json.loads(flags[0])
    assert flag["doi"] == "10.5555/example.9"
    assert flag["sentence_out"].startswith("As printed, t(45) = 1.70 gives a two-tailed p between")
    assert len(flag["sha256"]) == 64
    assert summary["by_status"]["gross"] == 1 and summary["results"] == 5
    _no_absolute_paths(out2, tmp_path)


def test_run_counts_unreadable_and_empty_papers(tmp_path):
    xml, proto, record = _setup(tmp_path, posted=True, fixtures=("basic.xml",))
    (xml / "broken.xml").write_bytes(b"<article><body><p>unclosed")
    (xml / "empty.xml").write_bytes(b"<article><body><p>No tests here.</p></body></article>")
    summary = run_folder(xml, tmp_path / "out", proto, record, real_papers=True)
    assert summary["papers_read"] == 2
    assert summary["papers_unreadable"] == 1
    assert summary["papers_with_no_result"] == 1


def test_run_refuses_to_overwrite(tmp_path):
    xml, proto, record = _setup(tmp_path, posted=True)
    run_folder(xml, tmp_path / "out", proto, record, real_papers=True)
    with pytest.raises(SystemExit):
        run_folder(xml, tmp_path / "out", proto, record, real_papers=True)


def test_constants_match_protocol():
    table = tomllib.loads((ROOT / "protocol" / "text_check.toml").read_text(encoding="utf-8"))["text_check"]
    assert table["alpha"] == ALPHA == 0.05
    assert tuple(table["adjust_words"]) == ADJUST_WORDS
    from text_check.recompute import ADJUST_PATTERNS
    assert tuple(table["adjust_patterns"]) == ADJUST_PATTERNS
    assert tuple(table["one_tailed_words"]) == ONE_TAILED_WORDS
    assert table["pairing_window"] == PAIRING_WINDOW == 60


def test_output_has_no_flagged_stems(tmp_path):
    xml, proto, record = _setup(tmp_path, posted=True, fixtures=("basic.xml",))
    (xml / "gross.xml").write_text(GROSS, encoding="utf-8")
    run_folder(xml, tmp_path / "out", proto, record, real_papers=True)
    for name in ("results.jsonl", "flags.jsonl", "summary.json"):
        low = (tmp_path / "out" / name).read_text(encoding="utf-8").lower()
        for stem in ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif"):
            assert stem not in low


def test_command_line_run(tmp_path, capsys):
    from text_check.__main__ import main
    xml, proto, record = _setup(tmp_path, posted=True)
    assert main(["run", str(xml), str(tmp_path / "out"), "--protocol", str(proto), "--record", str(record)]) == 0
    assert '"results": 4' in capsys.readouterr().out
    assert main(["fingerprint"]) == 0
    assert len(capsys.readouterr().out.strip()) == 64


def test_workers_give_the_same_output(tmp_path):
    xml, proto, record = _setup(tmp_path, posted=True, fixtures=("basic.xml", "tables.xml", "sup.xml", "onetailed.xml"))
    (xml / "gross.xml").write_text(GROSS, encoding="utf-8")
    (xml / "broken.xml").write_bytes(b"<article><body><p>unclosed")
    one = run_folder(xml, tmp_path / "one", proto, record, real_papers=True, workers=1)
    two = run_folder(xml, tmp_path / "two", proto, record, real_papers=True, workers=2)
    assert one == two
    for name in ("results.jsonl", "flags.jsonl", "summary.json"):
        assert (tmp_path / "one" / name).read_text(encoding="utf-8") == (tmp_path / "two" / name).read_text(encoding="utf-8")

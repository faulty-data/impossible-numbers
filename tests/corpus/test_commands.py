# tests/corpus/test_commands.py
import ast, json, re
from pathlib import Path
import pytest
import table_check.corpus.fetch as fetch
from table_check.__main__ import main
from table_check.corpus.fetch import FETCH_ERROR_KINDS, FakeFetcher, FetchResult, HttpFetcher, make_fetcher
from table_check.corpus.licence import FINDINGS
from tests.corpus.fixtures import scripted_harvest, work, write_protocol
from table_check.card import FORBIDDEN as STEMS                    # the stems of the Global Constraints
def use(monkeypatch, fake):
    monkeypatch.setattr(fetch, "make_fetcher", lambda: fake)
    return fake
def prepared(tmp_path, monkeypatch, capsys):
    proto = write_protocol(tmp_path / "p", approved=True)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    use(monkeypatch, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})))
    assert main(["corpus-harvest", str(out), "--protocol", str(proto)]) == 0
    capsys.readouterr()
    return proto, rec, out, [str(out), "--protocol", str(proto), "--record", str(rec)]
def pdfs():
    return {f"https://example.org/pdf/W{i}.pdf": FetchResult(200, "application/pdf", b"%PDF-1", "example.org")
            for i in range(1, 7)}
def test_harvest_command(tmp_path, monkeypatch, capsys):
    proto = write_protocol(tmp_path / "p", approved=True)
    use(monkeypatch, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})))
    assert main(["corpus-harvest", str(tmp_path / "out"), "--protocol", str(proto)]) == 0
    assert capsys.readouterr().out == "journals: 2\nrequests: 2\ncandidates: 6\nunparsed: 0\n"
    assert main(["corpus-harvest", str(tmp_path / "out"), "--protocol", str(proto)]) == 2
    assert "HarvestExists" in capsys.readouterr().err
def test_sample_and_download_commands(tmp_path, monkeypatch, capsys):
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    assert main(["corpus-sample", *args]) == 2 and "ProtocolNotFrozen" in capsys.readouterr().err
    assert main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)]) == 0
    capsys.readouterr()
    assert main(["corpus-sample", *args]) == 0
    assert capsys.readouterr().out == "candidates: 6\neligible: 6\nsample size: 3\n"
    monkeypatch.setattr("table_check.corpus.run.pdf_text", lambda p: "Creative Commons Attribution 4.0")
    use(monkeypatch, FakeFetcher(pdfs()))
    assert main(["corpus-download", *args, "--max-downloads", "2"]) == 4
    text = capsys.readouterr().out
    assert "accepted: 2 of 3" in text and "stopped: limit" in text and str(tmp_path) not in text
    assert main(["corpus-download", *args, "--max-downloads", "5"]) == 0
    assert "accepted: 3 of 3" in capsys.readouterr().out
def test_sample_prints_ineligible_reasons(tmp_path, monkeypatch, capsys):
    proto = write_protocol(tmp_path / "p", approved=True)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    works = [work(1), work(2), work(3), work(4), work(5, retracted=True), work(6, pdf=False), work(7, pdf=False)]
    use(monkeypatch, FakeFetcher(scripted_harvest(proto, {"S10": works})))
    main(["corpus-harvest", str(out), "--protocol", str(proto)])
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    capsys.readouterr()
    assert main(["corpus-sample", str(out), "--protocol", str(proto), "--record", str(rec)]) == 0
    assert capsys.readouterr().out == ("candidates: 7\neligible: 4\nineligible no_pdf_url: 2\n"
                                       "ineligible retracted: 1\nsample size: 3\n")
def test_download_exhausted_returns_6(tmp_path, monkeypatch, capsys):
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    main(["corpus-sample", *args])
    monkeypatch.setattr("table_check.corpus.run.pdf_text", lambda p: "Creative Commons Attribution 4.0")
    gone = {u: FetchResult(404, None, b"", "example.org") for u in list(pdfs())[:4]}
    use(monkeypatch, FakeFetcher({**pdfs(), **gone}))
    capsys.readouterr()
    assert main(["corpus-download", *args, "--max-downloads", "10"]) == 6
    assert capsys.readouterr().out.endswith("stopped: exhausted\n")
def test_refusals_return_2(tmp_path, monkeypatch, capsys):
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    empty = tmp_path / "empty"; empty.mkdir()
    assert main(["corpus-verify", str(empty)]) == 2                              # no harvest.json
    assert "FileNotFoundError" in capsys.readouterr().err
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    assert main(["corpus-sample", str(empty), "--protocol", str(proto), "--record", str(rec)]) == 2
    assert "FileNotFoundError" in capsys.readouterr().err
    assert main(["corpus-download", str(out), "--protocol", str(proto), "--record", str(rec),
                 "--max-downloads", "1"]) == 2                                   # no sample.json yet
    assert "FileNotFoundError" in capsys.readouterr().err
    assert main(["corpus-sample", *args]) == 0
    assert main(["corpus-sample", *args]) == 2 and "SampleExists" in capsys.readouterr().err
    p = out / "sample.json"
    d = json.loads(p.read_text(encoding="utf-8")); d["protocol_sha256"] = "0" * 64
    p.write_text(json.dumps(d), encoding="utf-8")
    assert main(["corpus-download", *args, "--max-downloads", "1"]) == 2
    assert "SampleMismatch" in capsys.readouterr().err
def test_harvest_failed_and_list_not_approved_return_2(tmp_path, monkeypatch, capsys):
    proto = write_protocol(tmp_path / "p", approved=False)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    use(monkeypatch, FakeFetcher({}))                                            # every request: not_scripted
    assert main(["corpus-harvest", str(out), "--protocol", str(proto)]) == 2
    assert "HarvestFailed" in capsys.readouterr().err
    use(monkeypatch, FakeFetcher(scripted_harvest(proto, {"S10": [work(1)]})))
    main(["corpus-harvest", str(out), "--protocol", str(proto)])
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    capsys.readouterr()
    assert main(["corpus-sample", str(out), "--protocol", str(proto), "--record", str(rec)]) == 2
    assert "JournalsNotApproved" in capsys.readouterr().err
def test_run_in_progress_returns_2(tmp_path, monkeypatch, capsys):
    import sqlite3
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    main(["corpus-sample", *args])
    other = sqlite3.connect(out / "run.lock", timeout=0, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    capsys.readouterr()
    try:
        assert main(["corpus-download", *args, "--max-downloads", "1"]) == 2
        assert "RunInProgress" in capsys.readouterr().err
    finally:
        other.close()
def test_verify(tmp_path, monkeypatch, capsys):
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    main(["corpus-sample", *args])
    monkeypatch.setattr("table_check.corpus.run.pdf_text", lambda p: "Creative Commons Attribution 4.0")
    use(monkeypatch, FakeFetcher(pdfs()))
    main(["corpus-download", *args, "--max-downloads", "10"])
    capsys.readouterr()
    assert main(["corpus-verify", str(out)]) == 0
    assert capsys.readouterr().out == "corpus intact: 3 papers, 2 pages\n"
    pdf = sorted((out / "pdf").glob("*.pdf"))[0]
    pdf.write_bytes(b"%PDF-changed")
    with open(out / "candidates.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write("\n")
    (out / "licence" / f"{pdf.stem}.json").unlink()
    assert main(["corpus-verify", str(out)]) == 1
    text = capsys.readouterr().out
    assert f"{pdf.name}: checksum differs" in text and "candidates.jsonl: checksum differs" in text
    assert f"licence/{pdf.stem}.json: missing" in text and str(tmp_path) not in text
def test_max_downloads_is_required(tmp_path):
    with pytest.raises(SystemExit):
        main(["corpus-download", str(tmp_path)])
def test_make_fetcher_is_polite_and_offline():
    f = make_fetcher()
    assert isinstance(f, HttpFetcher) and f.pacer.interval_s == 2.0 and (f.timeout_s, f.deadline_s) == (60.0, 300.0)
def test_corpus_output_is_ignored_by_git():
    assert "/corpus_out/" in Path(".gitignore").read_text(encoding="utf-8").splitlines()
NET = re.compile(r"^\s*(?:import\s+(?:urllib\.request|socket|http\.client)\b|from\s+(?:urllib\.request|socket|http\.client)\b|"
                 r"from\s+urllib\s+import\s+.*\brequest\b|from\s+http\s+import\s+.*\bclient\b)", re.M)
def test_network_only_in_fetch():
    src = Path("src/table_check")
    found = sorted(p.relative_to(src).as_posix() for p in src.rglob("*.py") if NET.search(p.read_text(encoding="utf-8")))
    assert found == ["corpus/fetch.py"]
def printed_by_the_commands(tmp_path, monkeypatch, capsys):
    """Run the commands here, so the check does not depend on which tests ran before it."""
    texts = []
    def grab():
        o = capsys.readouterr(); texts.extend((o.out, o.err))
    proto = write_protocol(tmp_path / "p", approved=True)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    works = [work(i) for i in range(1, 7)] + [work(8, retracted=True), work(9, pdf=False)]
    use(monkeypatch, FakeFetcher(scripted_harvest(proto, {"S10": works})))
    args = [str(out), "--protocol", str(proto), "--record", str(rec)]
    main(["corpus-harvest", str(out), "--protocol", str(proto)]); grab()
    main(["corpus-harvest", str(out), "--protocol", str(proto)]); grab()          # refused
    main(["corpus-sample", *args]); grab()                                       # not frozen
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)]); grab()
    main(["corpus-sample", *args]); grab()
    main(["corpus-sample", *args]); grab()                                       # refused
    main(["corpus-download", *args, "--max-downloads", "0"]); grab()             # refused
    monkeypatch.setattr("table_check.corpus.run.pdf_text", lambda p: "Creative Commons Attribution 4.0")
    gone = {u: FetchResult(404, None, b"", "example.org") for u in list(pdfs())[:2]}
    bad = {"https://example.org/pdf/W3.pdf": FetchResult(200, "text/html", b"<html>", "example.org")}
    use(monkeypatch, FakeFetcher({**pdfs(), **gone, **bad}))
    main(["corpus-download", *args, "--max-downloads", "2"]); grab()
    main(["corpus-download", *args, "--max-downloads", "10"]); grab()
    main(["corpus-verify", str(out)]); grab()
    (out / "candidates.jsonl").write_bytes((out / "candidates.jsonl").read_bytes() + b"\n")
    main(["corpus-verify", str(out)]); grab()
    main(["corpus-sample", *args]); grab()                                       # candidates changed
    return texts
def test_no_motive_words_in_corpus_code(tmp_path, monkeypatch, capsys):
    printed = printed_by_the_commands(tmp_path, monkeypatch, capsys)
    texts = printed + list(FETCH_ERROR_KINDS) + list(FINDINGS) + ["ok", "http_404", "too_large", "not_pdf"]
    for path in sorted(Path("src/table_check/corpus").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                texts.append(node.value)
    hits = sorted({s for t in texts for s in STEMS if s in t.lower()})
    assert hits == [] and len([t for t in printed if t]) > 10
def test_a_stray_pdf_beside_a_failed_marker_is_not_the_record(tmp_path, monkeypatch, capsys):
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    main(["corpus-sample", *args])
    monkeypatch.setattr("table_check.corpus.run.pdf_text", lambda p: "Creative Commons Attribution 4.0")
    gone = {u: FetchResult(404, None, b"", "example.org") for u in list(pdfs())[:2]}
    use(monkeypatch, FakeFetcher({**pdfs(), **gone}))
    main(["corpus-download", *args, "--max-downloads", "10"])
    failed = [m for m in sorted((out / "downloads").glob("*.json"))
              if json.loads(m.read_text(encoding="utf-8"))["outcome"] != "ok"]
    assert failed
    (out / "pdf").mkdir(exist_ok=True)
    (out / "pdf" / f"{failed[0].stem}.pdf").write_bytes(b"%PDF-left behind")
    capsys.readouterr()
    assert main(["corpus-verify", str(out)]) == 0
    assert capsys.readouterr().out.startswith("corpus intact: ")
def test_changed_candidates_are_a_refusal(tmp_path, monkeypatch, capsys):
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    with open(out / "candidates.jsonl", "ab") as f:
        f.write(b"\n")
    capsys.readouterr()
    assert main(["corpus-sample", *args]) == 2
    assert "CorpusChanged" in capsys.readouterr().err
def test_max_downloads_below_one(tmp_path, monkeypatch, capsys):
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    assert main(["corpus-download", *args, "--max-downloads", "0"]) == 2
    assert capsys.readouterr().err == "--max-downloads must be at least 1\n"

def test_without_pdfplumber_download_returns_2(tmp_path, monkeypatch, capsys):
    import sys
    proto, rec, out, args = prepared(tmp_path, monkeypatch, capsys)
    main(["freeze-protocol", "--protocol", str(proto), "--record", str(rec)])
    main(["corpus-sample", *args])
    monkeypatch.setitem(sys.modules, "pdfplumber", None)
    fake = use(monkeypatch, FakeFetcher(pdfs()))
    capsys.readouterr()
    assert main(["corpus-download", *args, "--max-downloads", "10"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("PdfReaderMissing: ") and "pdfplumber" in err and str(tmp_path) not in err
    assert fake.requested == []
def test_an_os_error_from_a_corpus_command_returns_2(tmp_path, monkeypatch, capsys):
    proto = write_protocol(tmp_path / "p", approved=True)
    use(monkeypatch, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})))
    afile = tmp_path / "afile"; afile.write_text("x", encoding="utf-8")
    assert main(["corpus-harvest", str(afile), "--protocol", str(proto)]) == 2
    err = capsys.readouterr().err
    name = err.split(":", 1)[0]
    import builtins
    assert issubclass(getattr(builtins, name), OSError) and err.endswith("\n") and err.count("\n") == 1
def test_download_prints_the_hand_counts_and_refused_hosts_only_when_there_are_some(tmp_path, monkeypatch, capsys):
    from table_check.corpus.run import DownloadSummary
    given = {}
    monkeypatch.setattr("table_check.corpus.run.download_sample", lambda *a, **k: given["s"])
    monkeypatch.setattr("table_check.corpus.fetch.make_fetcher", lambda: None)
    args = ["corpus-download", str(tmp_path), "--protocol", "p.toml", "--record", "r.json", "--max-downloads", "5"]
    given["s"] = DownloadSummary(10, 4, 3, 3, None, {"ok": 3, "http_403": 1})
    assert main(args) == 0
    plain = capsys.readouterr().out
    assert "hand" not in plain and "refused" not in plain
    given["s"] = DownloadSummary(10, 9, 5, 3, None, {"hand_host": 2, "hand_pending": 1, "host_refused": 2, "ok": 4},
                                 hand_accepted=1, hand_pending=1, hand_not_requested=2,
                                 host_refused={"a.org": 1, "b.org": 1})
    assert main(args) == 0
    text = capsys.readouterr().out.split("\n")
    assert ("hand accepted: 1" in text and "hand pending: 1" in text and "hand not requested: 2" in text
            and "host refused a.org: 1" in text and "host refused b.org: 1" in text)
    given["s"] = DownloadSummary(10, 2, 0, 0, None, {"hand_pending": 2}, hand_pending=2)
    main(args)
    text = capsys.readouterr().out
    assert "hand pending: 2" in text and "hand accepted" not in text and "hand not requested" not in text

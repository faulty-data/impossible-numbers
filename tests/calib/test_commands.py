# tests/calib/test_commands.py
import ast, json
from pathlib import Path
import pytest
from table_check.__main__ import main
from table_check.calib.score import RealReport, real_report_dict, real_report_text
from table_check.corpus import calibration, fetch
from table_check.corpus.fetch import FakeFetcher
from tests.calib.test_build import setup  # noqa: F401  (a fixture)
from tests.calib.test_score import folders  # noqa: F401  (a fixture)
from tests.reading.pdfmaker import PROSE, corpus_with, make_pdf, sample_paper
from tests.reading.test_paper import needs_pdf
from tests.reading.test_transcribe_tables import _proto_with
STEMS = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")
@pytest.fixture
def listed(tmp_path, monkeypatch):
    """A protocol whose list holds W1, standing in for the repository's own protocol file."""
    proto = _proto_with(tmp_path, ["W1"])
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    return proto
@needs_pdf
def test_cut_tables_command(tmp_path, capsys):
    corpus_with(tmp_path / "c", {"W1": sample_paper(), "W2": make_pdf([{"lines": [(72, 72, PROSE, 10, 0)]}])})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    out = capsys.readouterr().out
    assert out.splitlines() == ["papers: 2", "tables found: 3", "not cut: 0"] and str(tmp_path) not in out
    assert sorted(p.name for p in (tmp_path / "t" / "context").iterdir()) == ["W1.txt", "W2.txt"]
    assert sorted(p.name for p in (tmp_path / "t" / "regions").iterdir()) == ["W1.json", "W2.json"]
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 2
    assert "TablesExist" in capsys.readouterr().err
@needs_pdf
def test_route_tables_command_dry_run(tmp_path, capsys, listed):
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    capsys.readouterr()
    assert main(["route-tables", str(tmp_path / "t"), "--budget", "1", "--dry-run", "--protocol", str(listed)]) == 0
    out = capsys.readouterr().out
    assert "tables: 3" in out and "tables planned: 3" in out and "budget covers the worst case: yes" in out
    assert "calls planned" not in out and "kind regression: 0" in out and str(tmp_path) not in out
    assert not (tmp_path / "t" / "calls.sqlite").exists()
    with pytest.raises(SystemExit):
        main(["route-tables", str(tmp_path / "t"), "--dry-run"])            # --budget is required
@needs_pdf
def test_route_tables_refuses_a_paper_not_on_the_list(tmp_path, capsys, listed):
    corpus_with(tmp_path / "c", {"W2": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    capsys.readouterr()
    assert main(["route-tables", str(tmp_path / "t"), "--budget", "1", "--dry-run", "--protocol", str(listed),
                 "--record", str(tmp_path / "FROZEN.json")]) == 2
    assert "ProtocolNotFrozen" in capsys.readouterr().err
def test_calibration_build_command(setup, monkeypatch, capsys, tmp_path):
    proto, h, pmc, out = setup
    monkeypatch.setattr(fetch, "make_fetcher", lambda: FakeFetcher(dict(pmc)))   # no key is scripted: every key fetch fails
    assert main(["calibration-build", str(h), str(out), "--protocol", str(proto), "--papers", "1",
                 "--max-list-requests", "5", "--max-requests", "10"]) == 6
    text = capsys.readouterr().out
    assert "papers PubMed Central holds: 5" in text and "pmcid present but not parsed: 0" in text
    assert "eligible: 4" in text and "keys tried: 4" in text and "accepted: 0 of 1" in text
    assert "list requests: 2" in text and "requests: 4" in text and "stopped: exhausted" in text
    assert str(tmp_path) not in text
    with pytest.raises(SystemExit):
        main(["calibration-build", str(h), str(out), "--papers", "1", "--max-requests", "10"])   # every count is required
    assert main(["calibration-build", str(h), str(tmp_path / "o2"), "--protocol", str(proto), "--papers", "0",
                 "--max-list-requests", "5", "--max-requests", "10"]) == 2
    assert "ValueError" in capsys.readouterr().err
def test_real_report_text_and_dict():
    # Adapted: the report text is Task 56's (reviewed), not the brief's line list; every property is kept.
    r = RealReport(keys=4, not_located=1, not_routed=1, not_routed_by={"other": 1, "unreadable": 0, "no_route": 0},
                   routed_out_with_numbers=1, key_differs=1, scored=1, cells={"a": [1, 1], "b": [0, 1]},
                   extras={"a": 0, "b": 2}, gate={"disagreed": 1}, alarms=[("W1.T1", ["ci_symmetry"])], spent_nano=1_500_000,
                   ledgers_found=1)
    text = real_report_text(r)
    assert text.splitlines()[0].startswith("Answer keys: 4;") and "Scored tables: 1" in text
    assert "Not routed with at least 3 key numbers: 1" in text and "router said other 1" in text
    assert "reader a 1, reader b 0" in text and "reader a 0, reader b 2" in text
    assert "the two readings did not agree 1" in text and "W1.T1" in text and "ci_symmetry" in text
    assert "Cost: $0.00" in text and "none raised" not in text
    assert "no ledger found" in real_report_text(RealReport()) and "none raised" in real_report_text(RealReport())
    d = real_report_dict(r)
    assert json.loads(json.dumps(d)) == d and d["alarms"] == [["W1.T1", ["ci_symmetry"]]] and d["keys"] == 4
    assert "clean" not in text.lower()
@needs_pdf
def test_calibrate_real_command(folders, tmp_path, capsys, listed):
    cal, t, tr = folders
    assert main(["calibrate-real", str(cal), str(t), str(tr), "--json", str(tmp_path / "real.json"),
                 "--protocol", str(listed)]) == 0
    text = capsys.readouterr().out
    assert "Answer keys: 4;" in text and "Scored tables: 1" in text and str(tmp_path) not in text
    d = json.loads((tmp_path / "real.json").read_text(encoding="utf-8"))
    assert d["scored"] == 1 and d["cells"] == {"a": [1, 1], "b": [0, 1]}
    assert main(["calibrate-real", str(cal), str(t), str(tr), "--record", str(tmp_path / "FROZEN.json")]) == 2
    assert "ProtocolNotFrozen" in capsys.readouterr().err          # the repository's list does not hold W1
def test_no_motive_words_in_the_new_code():
    texts = [real_report_text(RealReport())]
    for path in sorted(Path("src/table_check").rglob("*.py")):
        if path.name == "card.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                texts.append(node.value)
    assert sorted({s for t in texts for s in STEMS if s in t.lower()}) == []
def test_new_output_folders_are_ignored_by_git():
    lines = Path(".gitignore").read_text(encoding="utf-8").splitlines()
    assert "/tables_out/" in lines and "/calibration_out/" in lines
# ---- added by the builder (the key check, the help line, the exit code of a refused count)
@needs_pdf
def test_route_tables_refuses_without_the_key_and_routes_with_a_fake_client(tmp_path, capsys, listed, monkeypatch):
    from table_check.llm.client import FakeClient, Reply
    from table_check.llm.prices import Usage
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    capsys.readouterr()
    args = ["route-tables", str(tmp_path / "t"), "--budget", "1", "--protocol", str(listed)]
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert main(args) == 2
    assert "is not set" in capsys.readouterr().err and not (tmp_path / "t" / "calls.sqlite").exists()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder")          # presence only; the fake client never reads it
    says = lambda k: Reply(json.dumps({"kind": k}), "end_turn", Usage(1000, 10, 0, 0), "claude-haiku-5-5")
    monkeypatch.setattr("table_check.llm.client.make_client",
                        lambda: FakeClient([says("regression"), says("descriptive"), says("other")]))
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "calls: 3" in out and "kind other: 1" in out and "kind regression: 1" in out and str(tmp_path) not in out
    assert "placeholder" not in out
def test_calibration_build_help_names_the_shrink_rule(capsys):
    with pytest.raises(SystemExit):
        main(["calibration-build", "--help"])
    assert "a smaller --papers on a rerun shrinks the draft" in " ".join(capsys.readouterr().out.split())
# ---- fix round 1
@needs_pdf
def test_a_damaged_pdf_is_counted_and_the_cut_goes_on(tmp_path, capsys):
    corpus_with(tmp_path / "c", {"W1": sample_paper(), "W2": b"%PDF-1.4 this is not a pdf"})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 5
    cap = capsys.readouterr()
    assert cap.out.splitlines() == ["papers: 1", "tables found: 3", "not cut: 0", "papers not read: 1"]
    assert "Traceback" not in cap.err and str(tmp_path) not in cap.out
    t = tmp_path / "t"
    names = [p.name for d in ("crops", "regions", "context") for p in (t / d).iterdir()]
    assert not any(n.startswith("W2") for n in names) and "W1.json" in names and "W1.txt" in names
    assert main(["cut-tables", str(tmp_path / "c"), str(t)]) == 2          # the rerun refusal stays
def test_cut_corpus_lets_an_integrity_refusal_through(tmp_path):
    from table_check.corpus.sample import CorpusChanged
    from table_check.reading.cut import cut_corpus
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    (tmp_path / "c" / "pdf" / "W1.pdf").write_bytes(b"changed")
    with pytest.raises(CorpusChanged):
        cut_corpus(tmp_path / "c", tmp_path / "t", 16000)
def test_list_errors_exit_code_and_epilogs(setup, monkeypatch, capsys, tmp_path):
    from table_check.calib import build
    proto, h, pmc, out = setup
    monkeypatch.setattr(fetch, "make_fetcher", lambda: FakeFetcher({}))
    monkeypatch.setattr(build, "build_calibration", lambda *a, **k: build.BuildSummary(
        stopped="list_errors", errors=["a list page could not be used"]))
    assert main(["calibration-build", str(h), str(out), "--protocol", str(proto), "--papers", "1",
                 "--max-list-requests", "5", "--max-requests", "10"]) == 5
    text = capsys.readouterr().out
    assert "error: a list page could not be used" in text and "stopped: list_errors" in text
    for command, codes in (("cut-tables", "5"), ("route-tables", "3"), ("calibration-build", "5"), ("calibrate-real", "2")):
        with pytest.raises(SystemExit):
            main([command, "--help"])
        out_text = " ".join(capsys.readouterr().out.split())
        assert "exit codes" in out_text.lower() and f"{codes} " in out_text
def test_calibrate_real_without_keys_exits_2(tmp_path, capsys):
    (tmp_path / "cal").mkdir()
    assert main(["calibrate-real", str(tmp_path / "cal"), str(tmp_path / "t"), str(tmp_path / "tr")]) == 2
    assert "no answer keys found" in capsys.readouterr().err

# ---- final fix wave
@needs_pdf
def test_no_tables_found_still_says_what_was_not_read(tmp_path, capsys, listed):
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0          # nothing routed yet
    capsys.readouterr()
    assert main(["transcribe", str(tmp_path / "t"), str(tmp_path / "o"), "--tables", "--budget", "1", "--dry-run",
                 "--protocol", str(listed)]) == 2
    cap = capsys.readouterr()
    assert "not read: cut failed 0, routed out 0, not yet routed 3" in cap.out and "no tables found" in cap.err
    assert "Traceback" not in cap.err
@needs_pdf
@pytest.mark.parametrize("what", ["name", "unsafe", "label"])
def test_the_router_walk_checks_the_regions_file(tmp_path, capsys, monkeypatch, what):
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    capsys.readouterr()
    path = tmp_path / "t" / "regions" / "W1.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    if what == "name":
        path.unlink()
        path = path.with_name("W7.json")                           # a file name that is not its paper id
    elif what == "unsafe":
        d["tables"][1]["pair_id"] = "../x"
    else:
        d["tables"][1]["pair_id"] = "W1.T9"                        # safe, but not this paper and label
    path.write_text(json.dumps(d), encoding="utf-8")
    proto = _proto_with(tmp_path, ["W1", "W7"])
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    assert main(["route-tables", str(tmp_path / "t"), "--budget", "1", "--dry-run", "--protocol", str(proto)]) == 2
    err = capsys.readouterr().err
    assert ".json" in err and "Traceback" not in err and str(tmp_path) not in err and err.count("\n") == 1
# one withdrawn paper no longer stops a whole folder
@pytest.fixture
def listed_with_a_withdrawn_paper(tmp_path, monkeypatch):
    proto = _proto_with(tmp_path, ["W1", "W2"], withdrawn=("W2",))
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    return proto
@needs_pdf
def test_route_tables_leaves_a_withdrawn_paper_out_and_says_so(tmp_path, capsys, listed_with_a_withdrawn_paper):
    proto = listed_with_a_withdrawn_paper
    corpus_with(tmp_path / "c", {"W1": sample_paper(), "W2": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    capsys.readouterr()
    args = ["route-tables", str(tmp_path / "t"), "--budget", "1", "--dry-run", "--protocol", str(proto),
            "--record", str(tmp_path / "FROZEN.json")]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "tables: 3\n" in out and "left out (withdrawn): 1" in out and str(tmp_path) not in out
    corpus_with(tmp_path / "c3", {"W3": sample_paper()})                         # a paper not listed at all stays refused
    assert main(["cut-tables", str(tmp_path / "c3"), str(tmp_path / "t3")]) == 0
    capsys.readouterr()
    import shutil
    shutil.copy(tmp_path / "t3" / "regions" / "W3.json", tmp_path / "t" / "regions" / "W3.json")
    assert main(args) == 2
    assert "ProtocolNotFrozen" in capsys.readouterr().err
@needs_pdf
def test_route_tables_with_only_withdrawn_papers_finds_no_tables(tmp_path, capsys, listed_with_a_withdrawn_paper):
    corpus_with(tmp_path / "c", {"W2": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    capsys.readouterr()
    assert main(["route-tables", str(tmp_path / "t"), "--budget", "1", "--dry-run", "--protocol",
                 str(listed_with_a_withdrawn_paper)]) == 2
    cap = capsys.readouterr()
    assert "left out (withdrawn): 1" in cap.out and "no cut tables found" in cap.err
@needs_pdf
def test_transcribe_leaves_a_withdrawn_paper_out_and_says_so(tmp_path, capsys, listed_with_a_withdrawn_paper):
    from tests.reading.test_transcribe_tables import route
    proto = listed_with_a_withdrawn_paper
    corpus_with(tmp_path / "c", {"W1": sample_paper(), "W2": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    for pair, fwd in (("W1.T1", False), ("W1.T2", True), ("W1.T3", False), ("W2.T1", False), ("W2.T2", True), ("W2.T3", False)):
        route(tmp_path / "t", pair, fwd)
    capsys.readouterr()
    assert main(["transcribe", str(tmp_path / "t"), str(tmp_path / "o"), "--tables", "--budget", "1", "--dry-run",
                 "--protocol", str(proto), "--record", str(tmp_path / "FROZEN.json")]) == 0
    out = capsys.readouterr().out
    assert "tables: 1\n" in out and "left out (withdrawn): 1" in out and "routed out 2" in out
@needs_pdf
def test_transcribe_with_only_withdrawn_papers_says_no_tables(tmp_path, capsys, listed_with_a_withdrawn_paper):
    corpus_with(tmp_path / "c", {"W2": sample_paper()})
    assert main(["cut-tables", str(tmp_path / "c"), str(tmp_path / "t")]) == 0
    capsys.readouterr()
    assert main(["transcribe", str(tmp_path / "t"), str(tmp_path / "o"), "--tables", "--budget", "1", "--dry-run",
                 "--protocol", str(listed_with_a_withdrawn_paper)]) == 2
    cap = capsys.readouterr()
    assert "left out (withdrawn): 1" in cap.out and "no tables found" in cap.err
@needs_pdf
def test_calibrate_real_leaves_a_withdrawn_paper_out_and_says_so(folders, tmp_path, capsys, listed_with_a_withdrawn_paper):
    from table_check.corpus import write_json
    from tests.calib.test_score import key
    cal, t, tr = folders
    write_json(cal / "keys" / "W2.T1.json", key([("Age", "0.183***")]))
    assert main(["calibrate-real", str(cal), str(t), str(tr), "--protocol", str(listed_with_a_withdrawn_paper),
                 "--record", str(tmp_path / "FROZEN.json")]) == 0
    text = capsys.readouterr().out
    assert "Answer keys: 4;" in text and "left out (withdrawn): 1" in text
    write_json(cal / "keys" / "W3.T1.json", key([("Age", "0.183***")]))          # not listed at all: refused
    assert main(["calibrate-real", str(cal), str(t), str(tr), "--protocol", str(listed_with_a_withdrawn_paper),
                 "--record", str(tmp_path / "FROZEN.json")]) == 2
    assert "ProtocolNotFrozen" in capsys.readouterr().err
def test_calibrate_real_with_only_withdrawn_papers_finds_no_keys(tmp_path, capsys, listed_with_a_withdrawn_paper):
    from table_check.corpus import write_json
    from tests.calib.test_score import key
    write_json(tmp_path / "cal" / "keys" / "W2.T1.json", key([("Age", "1.0")]))
    assert main(["calibrate-real", str(tmp_path / "cal"), str(tmp_path / "t"), str(tmp_path / "tr"),
                 "--protocol", str(listed_with_a_withdrawn_paper)]) == 2
    cap = capsys.readouterr()
    assert "left out (withdrawn): 1" in cap.out and "no answer keys found" in cap.err

def test_calibration_build_prints_the_key_tables_left_out(setup, monkeypatch, capsys, tmp_path):
    from tests.calib.test_build import _answers
    proto, h, pmc, out = setup
    monkeypatch.setattr(fetch, "make_fetcher", lambda: FakeFetcher(_answers(pmc)))
    assert main(["calibration-build", str(h), str(out), "--protocol", str(proto), "--papers", "1",
                 "--max-list-requests", "5", "--max-requests", "20"]) == 0
    text = capsys.readouterr().out
    assert "answer-key tables: 2" in text and "key tables left out (oasis): 1" in text
    assert "(more_than_one_table)" not in text and str(tmp_path) not in text


def test_a_daytime_pubmed_central_request_is_a_one_line_refusal(tmp_path, capsys, monkeypatch):
    import table_check.__main__ as entry
    from table_check.corpus.fetch import OffHoursOnly

    def daytime(args):
        raise OffHoursOnly("PubMed Central is asked only outside 05:00 to 21:00 US Eastern on weekdays; run this again then")
    monkeypatch.setattr(entry, "_calibration_build", daytime)
    code = entry.main(["calibration-build", str(tmp_path / "h"), str(tmp_path / "o"), "--papers", "1",
                       "--max-list-requests", "1", "--max-requests", "1"])
    err = capsys.readouterr().err.strip().splitlines()
    assert code == 2 and len(err) == 1 and err[0].startswith("OffHoursOnly: PubMed Central")
def test_calibration_rekey_command(setup, capsys, tmp_path):
    from tests.calib.test_build import NOW, _answers, order
    from table_check.calib.build import build_calibration
    proto, h, pmc, out = setup
    build_calibration(h, proto, FakeFetcher(_answers(pmc)), out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    first = order()[0]
    (out / "keys" / f"{first}.T1.json").write_text("{}", encoding="utf-8")
    assert main(["calibration-rekey", str(out)]) == 0
    text = capsys.readouterr().out
    assert "papers: 2" in text and "answer-key tables: 4" in text and f"changed: {first}.T1" in text
    assert "added: none" in text and "removed: none" in text and "key tables left out (oasis): 2" in text
    assert str(tmp_path) not in text
    (out / "papers.jsonl").write_text("", encoding="utf-8")
    assert main(["calibration-rekey", str(out)]) == 2
    assert "ValueError" in capsys.readouterr().err
    assert main(["calibration-rekey", str(tmp_path / "nowhere")]) == 2

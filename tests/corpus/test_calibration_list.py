# tests/corpus/test_calibration_list.py
import datetime as dt, hashlib, json
import pytest
from table_check.corpus.calibration import (CalibrationChanged, CalibrationList, CalibrationPaper, calibration_ids,
                                            load_calibration_list)
from table_check.corpus.fetch import FakeFetcher
from table_check.corpus.harvest import harvest
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.run import download_sample
from table_check.corpus.sample import CorpusChanged, draw_sample, rank_key, sample_order
from table_check.protocol import freeze_protocol
from tests.corpus.fixtures import scripted_harvest, work, write_protocol
from tests.corpus.test_sample import NOW, cand
LIST = ('[calibration]\nstatus = "APPROVED"\nseed = "table-check-calibration-1"\n\n'
        '[[papers]]\npaper_id = "W2"\ndoi = "10.9999/w2"\npmcid = "PMC100"\nkey_source = "pmc-oai"\nwithdrawn = false\n\n'
        '[[papers]]\npaper_id = "W5"\ndoi = "10.9999/w5"\npmcid = ""\nkey_source = "hand"\nwithdrawn = true\n')
def pinned(folder, text=LIST, **kw):
    proto = write_protocol(folder, **kw)
    (folder / "calibration.toml").write_text(text, encoding="utf-8", newline="\n")
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with open(proto, "a", encoding="utf-8", newline="\n") as f:
        f.write(f'\n[calibration]\npapers = "calibration.toml"\npapers_sha256 = "{sha}"\n')
    return proto, sha
def test_load_the_list(tmp_path):
    proto, sha = pinned(tmp_path)
    assert load_calibration_list(proto) == CalibrationList("APPROVED", "table-check-calibration-1", (
        CalibrationPaper("W2", "10.9999/w2", "PMC100", "pmc-oai", False),
        CalibrationPaper("W5", "10.9999/w5", "", "hand", True)), sha)
    assert calibration_ids(proto) == frozenset({"W2", "W5"})                  # a withdrawn paper stays left out
def test_no_list_means_no_exclusion(tmp_path):
    assert load_calibration_list(write_protocol(tmp_path)) is None and calibration_ids(tmp_path / "protocol.toml") == frozenset()
def test_a_list_changed_after_pinning_is_refused(tmp_path):
    proto, _ = pinned(tmp_path)
    with open(tmp_path / "calibration.toml", "a", encoding="utf-8", newline="\n") as f:
        f.write("\n")
    with pytest.raises(CalibrationChanged, match="the calibration list changed after it was pinned"):
        load_calibration_list(proto)
@pytest.mark.parametrize("text", [
    LIST.replace('seed = "table-check-calibration-1"\n', ""),
    LIST.replace('status = "APPROVED"', 'status = "maybe"'),
    LIST.replace("withdrawn = true", 'withdrawn = "yes"'),
    LIST.replace("withdrawn = true\n", ""),
    LIST.replace('key_source = "hand"', 'key_source = "guess"'),
    LIST.replace('pmcid = "PMC100"', 'pmcid = "100"'),
    LIST.replace('paper_id = "W5"', 'paper_id = "W2"'),
    LIST.replace('paper_id = "W5"', 'paper_id = "../W5"'),
    LIST + 'extra = 1\n',
    LIST + '\n[other]\nx = 1\n',
])
def test_bad_lists_refused(tmp_path, text):
    proto, _ = pinned(tmp_path, text)
    with pytest.raises(ValueError):
        load_calibration_list(proto)
def test_a_list_outside_the_protocol_folder_is_refused(tmp_path):
    proto = write_protocol(tmp_path / "p")
    with open(proto, "a", encoding="utf-8", newline="\n") as f:
        f.write('\n[calibration]\npapers = "../calibration.toml"\npapers_sha256 = "0"\n')
    with pytest.raises(ValueError, match="beside the protocol"):
        load_calibration_list(proto)
def test_sample_order_leaves_calibration_papers_out(tmp_path):
    rules = load_corpus_rules(write_protocol(tmp_path))
    order, ineligible = sample_order([cand(1), cand(2), cand(3), cand(4), cand(5, retracted=True)], rules,
                                     frozenset({"W2", "W5"}))
    assert order == ["W4", "W1", "W3"] and ineligible == {"calibration": 2}
def test_draw_records_the_exclusion(tmp_path):
    proto, sha = pinned(tmp_path / "p", approved=True)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    summary = draw_sample(out, proto, rec, now=NOW)
    assert (summary.eligible, summary.ineligible) == (4, {"calibration": 2})
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    assert d["order"] == sorted(["W1", "W3", "W4", "W6"], key=lambda p: (rank_key("s1", p), p))
    assert (d["calibration_sha256"], d["calibration_papers"]) == (sha, 2)
def test_sample_without_a_list_records_none(tmp_path):
    proto = write_protocol(tmp_path / "p", approved=True)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 4)]})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    draw_sample(out, proto, rec, now=NOW)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    assert (d["calibration_sha256"], d["calibration_papers"]) == (None, 0)
def test_download_refuses_a_sample_drawn_with_another_list(tmp_path):
    proto, _ = pinned(tmp_path / "p", approved=True)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    draw_sample(out, proto, rec, now=NOW)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    d["calibration_sha256"] = None
    (out / "sample.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="another calibration list"):
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1)
def test_draw_refuses_a_list_not_yet_approved(tmp_path):
    from table_check.corpus.calibration import CalibrationNotApproved
    proto, _ = pinned(tmp_path / "p", LIST.replace('"APPROVED"', '"DRAFT"'), approved=True)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 4)]})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    with pytest.raises(CalibrationNotApproved):
        draw_sample(out, proto, rec, now=NOW)
    assert not (out / "sample.json").exists()
def test_the_exemption_needs_the_repository_file_and_a_paper_not_withdrawn(tmp_path, monkeypatch):
    from table_check.corpus import calibration
    from table_check.corpus.calibration import require_calibration_or_posted
    from table_check.protocol import ProtocolNotFrozen
    proto, _ = pinned(tmp_path / "p", LIST, approved=True)
    record = tmp_path / "p" / "FROZEN.json"
    with pytest.raises(ProtocolNotFrozen):                     # another protocol file: its list is not read
        require_calibration_or_posted({"W2"}, proto, record)
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    assert require_calibration_or_posted({"W2"}, proto, record).sha256 == load_calibration_list(proto).sha256
    for ids in ({"W5"}, {"W2", "W9"}):                         # withdrawn, or one paper not listed
        with pytest.raises(ProtocolNotFrozen):
            require_calibration_or_posted(ids, proto, record)
def test_download_refuses_an_order_that_includes_a_calibration_paper(tmp_path):
    proto, _ = pinned(tmp_path / "p", approved=True)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    draw_sample(out, proto, rec, now=NOW)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    assert "W2" not in d["order"]
    d["order"] = ["W2"] + d["order"]
    (out / "sample.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="does not follow"):
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1)


def test_the_repository_protocol_is_found_from_the_package_not_the_working_folder(tmp_path, monkeypatch):
    from pathlib import Path
    from table_check.corpus import calibration
    here = Path(__file__).resolve().parents[2] / "protocol" / "protocol.toml"
    assert calibration.REPOSITORY_PROTOCOL.is_absolute() and calibration.REPOSITORY_PROTOCOL == here
    monkeypatch.chdir(tmp_path)
    assert calibration.REPOSITORY_PROTOCOL == here


def test_a_scratch_folder_with_its_own_approved_list_gets_no_exemption(tmp_path, monkeypatch):
    from table_check.corpus.calibration import require_calibration_or_posted
    from table_check.protocol import ProtocolNotFrozen
    scratch = tmp_path / "scratch"
    pinned(scratch / "protocol", LIST.replace("W2", "W999"), approved=True)
    monkeypatch.chdir(scratch)
    with pytest.raises(ProtocolNotFrozen):                     # the relative name resolves into the scratch folder
        require_calibration_or_posted({"W999"}, "protocol/protocol.toml", scratch / "FROZEN.json")


def test_a_draft_list_gives_no_exemption(tmp_path, monkeypatch):
    from table_check.corpus import calibration
    from table_check.corpus.calibration import require_calibration_or_posted
    from table_check.protocol import ProtocolNotFrozen
    proto, _ = pinned(tmp_path / "p", LIST.replace('"APPROVED"', '"DRAFT"'), approved=True)
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    with pytest.raises(ProtocolNotFrozen):
        require_calibration_or_posted({"W2"}, proto, tmp_path / "p" / "FROZEN.json")

# tests/corpus/test_us_sample.py
import datetime as dt, hashlib, json
from pathlib import Path
import pytest
from table_check.__main__ import main
from table_check.corpus import run
from table_check.corpus.fetch import FakeFetcher
from table_check.corpus.harvest import harvest
from table_check.corpus.run import download_sample, load_record
from table_check.corpus.sample import CorpusChanged, SampleSummary, draw_sample, rank_key
from table_check.protocol import freeze_protocol
from tests.corpus.fixtures import scripted_harvest, work, write_protocol
from tests.corpus.test_run import CC_BY, pdfs, url
NOW = lambda: dt.datetime(2026, 12, 14, 7, 0, tzinfo=dt.timezone.utc)
TITLES = {2: "Gangs in Chicago", 5: "Police stops in Canada and Texas", 3: "Policing in Germany"}
ABSTRACTS = {6: {"Data": [0], "from": [1], "the": [2], "NCVS.": [3]}}
def us_protocol(folder, us_first="true"):
    proto = write_protocol(folder, approved=True, sample_size=3)
    text = Path("protocol/us_terms.toml").read_text(encoding="utf-8")
    (Path(folder) / "us_terms.toml").write_text(text, encoding="utf-8", newline="\n")
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with open(proto, "a", encoding="utf-8", newline="\n") as f:
        f.write(f'\n[us_priority]\nterms = "us_terms.toml"\nterms_sha256 = "{sha}"\nus_first = {us_first}\n')
    return proto, sha
def drawn(tmp_path, us_first="true", plain=False):
    proto, sha = (write_protocol(tmp_path / "p", approved=True, sample_size=3), None) if plain else us_protocol(tmp_path / "p", us_first)
    works = []
    for i in range(1, 7):
        w = work(i)
        w["display_name"] = TITLES.get(i, f"Paper {i}")
        w["abstract_inverted_index"] = ABSTRACTS.get(i)
        works.append(w)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": works})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    return proto, rec, out, sha
RANK = sorted([f"W{i}" for i in range(1, 7)], key=lambda p: (rank_key("s1", p), p))
US = [p for p in RANK if p in ("W2", "W5", "W6")]
def test_us_papers_first_each_part_in_rank_order(tmp_path):
    proto, rec, out, sha = drawn(tmp_path)
    s = draw_sample(out, proto, rec, now=NOW)
    assert s == SampleSummary(6, 6, {}, 3, {"us": 3, "not_us": 1, "unclear": 2})
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    assert d["order"] == US + [p for p in RANK if p not in US]
    screen = (out / "us_screen.jsonl").read_bytes()
    assert d["us_priority"] == {"us_first": True, "terms_version": "1", "terms_sha256": sha, "us": 3, "not_us": 1,
                                "unclear": 2, "screen_sha256": hashlib.sha256(screen).hexdigest()}
    rows = [json.loads(l) for l in screen.decode("utf-8").splitlines()]
    assert rows == [
        {"paper_id": "W1", "class": "unclear", "us": [], "other": []},
        {"paper_id": "W2", "class": "us", "us": ["Chicago"], "other": []},
        {"paper_id": "W3", "class": "not_us", "us": [], "other": ["Germany"]},
        {"paper_id": "W4", "class": "unclear", "us": [], "other": []},
        {"paper_id": "W5", "class": "us", "us": ["Texas"], "other": ["Canada"]},
        {"paper_id": "W6", "class": "us", "us": ["NCVS"], "other": []}]
def test_with_the_switch_off_the_order_is_the_rank_and_the_screen_still_recorded(tmp_path):
    proto, rec, out, _ = drawn(tmp_path, us_first="false")
    draw_sample(out, proto, rec, now=NOW)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    assert d["order"] == RANK and d["us_priority"]["us_first"] is False and d["us_priority"]["us"] == 3
def test_without_the_table_nothing_changes(tmp_path):
    proto, rec, out, _ = drawn(tmp_path, plain=True)
    assert draw_sample(out, proto, rec, now=NOW).us_counts is None
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    assert d["order"] == RANK and d["us_priority"] is None and not (out / "us_screen.jsonl").exists()
def test_the_download_follows_the_us_first_order(tmp_path, monkeypatch):
    proto, rec, out, _ = drawn(tmp_path)
    draw_sample(out, proto, rec, now=NOW)
    monkeypatch.setattr(run, "pdf_text", lambda data: CC_BY)
    order = json.loads((out / "sample.json").read_text(encoding="utf-8"))["order"]
    fake = FakeFetcher(pdfs(order))
    download_sample(out, proto, rec, fake, max_downloads=10, now=NOW)
    assert fake.requested[:3] == [url(p) for p in US] and [r["paper_id"] for r in load_record(out)] == US
def test_a_sample_drawn_with_another_word_list_is_refused(tmp_path):
    proto, rec, out, _ = drawn(tmp_path)
    draw_sample(out, proto, rec, now=NOW)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    d["us_priority"]["terms_sha256"] = "0" * 64
    (out / "sample.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="another US word list"):
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1, now=NOW)
def test_the_sample_command_prints_the_counts(tmp_path, capsys):
    proto, rec, out, _ = drawn(tmp_path)
    assert main(["corpus-sample", str(out), "--protocol", str(proto), "--record", str(rec)]) == 0
    text = capsys.readouterr().out
    assert "us: 3\nnot us: 1\nunclear: 2" in text and str(tmp_path) not in text
def test_a_us_paper_on_the_calibration_list_stays_out_of_order_and_screen(tmp_path):
    from tests.corpus.test_calibration_list import LIST
    proto, rec, out = tmp_path / "p" / "protocol.toml", tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    us_protocol(tmp_path / "p")
    (tmp_path / "p" / "calibration.toml").write_text(LIST, encoding="utf-8", newline="\n")
    sha = hashlib.sha256(LIST.encode("utf-8")).hexdigest()
    with open(proto, "a", encoding="utf-8", newline="\n") as f:
        f.write(f'\n[calibration]\npapers = "calibration.toml"\npapers_sha256 = "{sha}"\n')
    works = []
    for i in range(1, 7):
        w = work(i)
        w["display_name"] = TITLES.get(i, f"Paper {i}")
        w["abstract_inverted_index"] = ABSTRACTS.get(i)
        works.append(w)
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": works})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    draw_sample(out, proto, rec, now=NOW)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    ids = [json.loads(l)["paper_id"] for l in (out / "us_screen.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "W2" not in d["order"] and "W5" not in d["order"] and "W2" not in ids and "W5" not in ids
    assert d["order"][0] == "W6" and d["us_priority"]["us"] == 1
def test_a_sample_drawn_with_the_switch_off_still_downloads(tmp_path, monkeypatch):
    proto, rec, out, _ = drawn(tmp_path, us_first="false")
    draw_sample(out, proto, rec, now=NOW)
    monkeypatch.setattr(run, "pdf_text", lambda data: CC_BY)
    order = json.loads((out / "sample.json").read_text(encoding="utf-8"))["order"]
    download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert [r["paper_id"] for r in load_record(out)] == order[:3]
def test_a_sample_without_us_priority_under_a_protocol_with_it_is_refused(tmp_path):
    proto, rec, out, _ = drawn(tmp_path)
    draw_sample(out, proto, rec, now=NOW)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    del d["us_priority"]
    (out / "sample.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="another US word list"):
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1, now=NOW)
def test_a_us_priority_that_is_not_a_record_cannot_be_read(tmp_path):
    proto, rec, out, _ = drawn(tmp_path)
    draw_sample(out, proto, rec, now=NOW)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    d["us_priority"] = "x"
    (out / "sample.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="cannot be read"):
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1, now=NOW)
FIRST_PAGES = {"W2": "A study of gangs in Chicago, Illinois.", "W5": "Survey data from Ontario, Canada.",
               "W6": RuntimeError("not a PDF")}
def screened_download(tmp_path, monkeypatch):
    proto, rec, out, sha = drawn(tmp_path)
    draw_sample(out, proto, rec, now=NOW)
    monkeypatch.setattr(run, "pdf_text", lambda data: CC_BY)
    def first_pages(data, pages):
        assert pages == 2
        t = FIRST_PAGES.get(data.decode("ascii").split()[-1], "")
        if isinstance(t, Exception):
            raise t
        return t
    monkeypatch.setattr(run, "pdf_first_pages_text", first_pages)
    order = json.loads((out / "sample.json").read_text(encoding="utf-8"))["order"]
    download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    return proto, rec, out, sha, order
def test_the_pdf_screen_is_recorded_beside_the_metadata_class(tmp_path, monkeypatch):
    proto, rec, out, sha, order = screened_download(tmp_path, monkeypatch)
    c = json.loads((out / "corpus.json").read_text(encoding="utf-8"))
    assert c["us_screen_pdf"] == {"us->not_us": 1, "us->pdf_unreadable": 1, "us->us": 1}
    assert json.loads((out / "screen" / "W2.json").read_text(encoding="utf-8")) == {
        "paper_id": "W2", "pages": 2, "terms_sha256": sha, "class": "us", "us": ["Chicago", "Illinois"], "other": []}
    assert json.loads((out / "screen" / "W6.json").read_text(encoding="utf-8"))["class"] == "pdf_unreadable"
    assert [r["paper_id"] for r in load_record(out)] == US and all(r["accepted"] for r in load_record(out))
def test_the_pdf_screen_is_not_read_twice_and_a_foreign_one_is_refused(tmp_path, monkeypatch):
    proto, rec, out, sha, order = screened_download(tmp_path, monkeypatch)
    monkeypatch.setattr(run, "pdf_first_pages_text", lambda data, pages: pytest.fail("read again"))
    download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1, now=NOW)
    d = json.loads((out / "screen" / "W2.json").read_text(encoding="utf-8"))
    d["terms_sha256"] = "0" * 64
    (out / "screen" / "W2.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="not this paper's US screen"):
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1, now=NOW)
def test_without_the_table_no_pdf_screen(tmp_path, monkeypatch):
    proto, rec, out, _ = drawn(tmp_path, plain=True)
    draw_sample(out, proto, rec, now=NOW)
    monkeypatch.setattr(run, "pdf_text", lambda data: CC_BY)
    monkeypatch.setattr(run, "pdf_first_pages_text", lambda data, pages: pytest.fail("screened"))
    order = json.loads((out / "sample.json").read_text(encoding="utf-8"))["order"]
    download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert json.loads((out / "corpus.json").read_text(encoding="utf-8"))["us_screen_pdf"] is None
    assert not (out / "screen").exists()
def test_verify_checks_the_screens(tmp_path, monkeypatch):
    from table_check.corpus.run import verify_corpus
    proto, rec, out, sha, order = screened_download(tmp_path, monkeypatch)
    assert verify_corpus(out)[0] == []
    (out / "screen" / "W2.json").unlink()
    with open(out / "us_screen.jsonl", "a", encoding="utf-8") as f:
        f.write("\n")
    assert verify_corpus(out)[0] == ["us_screen.jsonl: checksum differs", "screen/W2.json: missing"]
def test_first_pages_text_reads_only_the_first_pages():
    from table_check.corpus.licence import pdf_first_pages_text
    from tests.reading.pdfmaker import make_pdf
    data = make_pdf([{"lines": [(72, 72, w, 12, 0)], "rotate": 0} for w in ("Ohio", "Texas", "Canada")])
    assert pdf_first_pages_text(data, 2).split() == ["Ohio", "Texas"]
    assert pdf_first_pages_text(data, 5).split() == ["Ohio", "Texas", "Canada"]

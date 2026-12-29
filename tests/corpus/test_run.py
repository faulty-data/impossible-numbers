# tests/corpus/test_run.py
import datetime as dt, hashlib, json
import pytest
from table_check.corpus import run
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.corpus.harvest import harvest
from table_check.batch import RunInProgress
from table_check.corpus.run import RECORD_FIELDS, SampleMismatch, download_sample, load_record
from table_check.corpus.sample import CorpusChanged, draw_sample
from table_check.protocol import ProtocolNotFrozen, freeze_protocol
from tests.corpus.fixtures import scripted_harvest, work, write_protocol
NOW = lambda: dt.datetime(2026, 12, 14, 8, 0, tzinfo=dt.timezone.utc)
CC_BY = "This article is licensed under a Creative Commons Attribution 4.0 International License."
def url(pid): return f"https://example.org/pdf/{pid}.pdf"
def pdf(pid): return FetchResult(200, "application/pdf", f"%PDF-1.7 {pid}".encode("ascii"), "example.org")
def pdfs(order, **special): return {url(p): special.get(p, pdf(p)) for p in order}
@pytest.fixture
def corpus(tmp_path, monkeypatch):
    proto = write_protocol(tmp_path / "p", approved=True, sample_size=3)
    rec, out = tmp_path / "p" / "FROZEN.json", tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    draw_sample(out, proto, rec, now=NOW)
    order = json.loads((out / "sample.json").read_text(encoding="utf-8"))["order"]
    texts = {}
    def fake_text(data):
        assert isinstance(data, bytes)                             # the file is read before the text is
        t = texts.get(data.decode("ascii").split()[-1], CC_BY)
        if isinstance(t, Exception):
            raise t
        return t
    monkeypatch.setattr(run, "pdf_text", fake_text)
    return proto, rec, out, order, texts
def test_happy_path(corpus):
    proto, rec, out, order, _ = corpus
    fake = FakeFetcher(pdfs(order))
    s = download_sample(out, proto, rec, fake, max_downloads=10, now=NOW)
    assert (s.sample_size, s.considered, s.accepted, s.requests, s.stopped) == (3, 3, 3, 3, None)
    assert fake.requested == [url(p) for p in order[:3]]
    rows = load_record(out)
    assert [r["paper_id"] for r in rows] == order[:3] and [r["rank"] for r in rows] == [1, 2, 3]
    for r in rows:
        assert r["accepted"] and r["outcome"] == "ok" and r["licence_finding"] == "confirmed" and r["licence_pdf"] == ["cc-by"]
        assert r["sha256"] == hashlib.sha256((out / r["file"]).read_bytes()).hexdigest()
def test_failures_are_replaced_by_the_next_paper(corpus):
    proto, rec, out, order, _ = corpus
    fake = FakeFetcher(pdfs(order, **{order[0]: FetchResult(403, None, b"", "example.org"),
                                      order[1]: FetchResult(200, "text/html", b"<html></html>", "example.org")}))
    s = download_sample(out, proto, rec, fake, max_downloads=10, now=NOW)
    assert (s.considered, s.accepted, s.requests) == (5, 3, 5) and s.by_outcome == {"http_403": 1, "not_pdf": 1, "ok": 3}
    rows = load_record(out)
    assert [(r["outcome"], r["accepted"], r["licence_finding"]) for r in rows[:2]] == [
        ("http_403", False, None), ("not_pdf", False, None)]
def test_licence_stated_differently_in_the_pdf(corpus):
    proto, rec, out, order, texts = corpus
    texts[order[0]] = "Licensed under CC BY-NC-ND 4.0."
    texts[order[1]] = "All rights reserved."
    s = download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    rows = load_record(out)
    assert (s.considered, s.accepted) == (4, 3)
    assert (rows[0]["licence_finding"], rows[0]["licence_pdf"], rows[0]["accepted"]) == ("pdf_differs", ["cc-by-nc-nd"], False)
    assert (rows[1]["licence_finding"], rows[1]["licence_pdf"], rows[1]["accepted"]) == ("pdf_silent", [], True)
def test_an_unreadable_pdf_is_decided_once(corpus):
    proto, rec, out, order, texts = corpus
    texts[order[0]] = ValueError("damaged file")
    s = download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert (s.considered, s.accepted, s.stopped) == (4, 3, None)
    row = load_record(out)[0]
    assert (row["outcome"], row["licence_finding"], row["licence_pdf"], row["accepted"]) == ("ok", "pdf_unreadable", [], False)
    assert json.loads((out / "licence" / f"{order[0]}.json").read_text(encoding="utf-8"))["licence_finding"] == "pdf_unreadable"
    del texts[order[0]]                                              # readable now, but already decided
    s = download_sample(out, proto, rec, FakeFetcher({}), max_downloads=10, now=NOW)
    assert (s.requests, s.accepted) == (0, 3) and load_record(out)[0]["licence_finding"] == "pdf_unreadable"
def test_one_run_at_a_time(corpus):
    import sqlite3
    proto, rec, out, order, _ = corpus
    other = sqlite3.connect(out / "run.lock", timeout=0, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")                               # as another run would hold it
    fake = FakeFetcher(pdfs(order))
    with pytest.raises(RunInProgress):
        download_sample(out, proto, rec, fake, max_downloads=10, now=NOW)
    other.close()
    assert fake.requested == []
    assert download_sample(out, proto, rec, fake, max_downloads=10, now=NOW).accepted == 3
def test_limit_then_resume(corpus):
    proto, rec, out, order, _ = corpus
    s = download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=2, now=NOW)
    assert (s.stopped, s.requests, s.accepted) == ("limit", 2, 2) and len(load_record(out)) == 2
    fake = FakeFetcher(pdfs(order))
    s = download_sample(out, proto, rec, fake, max_downloads=5, now=NOW)
    assert (s.stopped, s.requests, s.accepted, s.considered) == (None, 1, 3, 3) and fake.requested == [url(order[2])]
def test_exhausted(corpus):
    proto, rec, out, order, _ = corpus
    gone = {p: FetchResult(404, None, b"", "example.org") for p in order[:4]}
    s = download_sample(out, proto, rec, FakeFetcher(pdfs(order, **gone)), max_downloads=10, now=NOW)
    assert (s.stopped, s.considered, s.accepted) == ("exhausted", 6, 2)
def test_a_changed_pdf_is_refused(corpus):
    proto, rec, out, order, _ = corpus
    download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    (out / "pdf" / f"{order[0]}.pdf").write_bytes(b"%PDF-other")
    with pytest.raises(CorpusChanged) as e:
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=10, now=NOW)
    assert f"{order[0]}.pdf" in str(e.value) and str(out) not in str(e.value)
def test_needs_the_frozen_protocol_and_its_own_sample(corpus):
    proto, rec, out, order, _ = corpus
    with pytest.raises(ProtocolNotFrozen):
        download_sample(out, proto, out / "none.json", FakeFetcher({}), max_downloads=1, now=NOW)
    p = out / "sample.json"
    d = json.loads(p.read_text(encoding="utf-8")); d["protocol_sha256"] = "0" * 64
    p.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(SampleMismatch):
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1, now=NOW)
def test_the_record(corpus):
    proto, rec, out, order, _ = corpus
    download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert len(RECORD_FIELDS) == 26
    rows = load_record(out)
    assert all(set(r) == set(RECORD_FIELDS) for r in rows)
    assert rows[0]["retrieved_utc"] == "2026-12-14T08:00:00Z" and rows[0]["licence_source"] == "openalex:best_oa_location.license"
    c = json.loads((out / "corpus.json").read_text(encoding="utf-8"))
    import pdfplumber
    assert c == {"sample_sha256": hashlib.sha256((out / "sample.json").read_bytes()).hexdigest(), "sample_size": 3,
                 "considered": 3, "accepted": 3, "by_outcome": {"ok": 3}, "stopped": None,
                 "papers_sha256": hashlib.sha256((out / "papers.jsonl").read_bytes()).hexdigest(),
                 "pdf_text_reader": f"pdfplumber {pdfplumber.__version__}",
                 "us_screen_pdf": None, "hand": None, "host_refused": {},
                 "updated_utc": "2026-12-14T08:00:00Z"}
    for name in ("papers.jsonl", "corpus.json"):
        text = (out / name).read_text(encoding="utf-8")
        assert str(out) not in text and out.as_posix() not in text
def test_an_unread_variant_is_recorded_and_not_accepted(corpus):
    proto, rec, out, order, texts = corpus
    texts[order[0]] = "Licensed under CC BY-SA-ND 4.0."
    got = sorted(run.licences_in_text(texts[order[0]]))
    assert "unread-variant" in got
    download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    row = load_record(out)[0]
    assert (row["licence_pdf"], row["licence_finding"], row["accepted"]) == (got, "pdf_differs", False)
def test_a_bug_after_the_text_is_read_is_not_stored_as_unreadable(corpus, monkeypatch):
    proto, rec, out, order, _ = corpus
    def boom(text):
        raise RuntimeError("bug")
    monkeypatch.setattr(run, "licences_in_text", boom)
    with pytest.raises(RuntimeError):
        download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert not (out / "licence" / f"{order[0]}.json").exists()
def test_a_marker_without_an_outcome_is_refused(corpus):
    proto, rec, out, order, _ = corpus
    (out / "downloads").mkdir()
    (out / "downloads" / f"{order[0]}.json").write_text(json.dumps({"paper_id": order[0]}), encoding="utf-8")
    with pytest.raises(CorpusChanged) as e:
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=10, now=NOW)
    assert f"{order[0]}.json" in str(e.value) and str(out) not in str(e.value)
def test_a_marker_for_another_paper_is_refused(corpus):
    proto, rec, out, order, _ = corpus
    (out / "downloads").mkdir()
    (out / "downloads" / f"{order[0]}.json").write_text(
        json.dumps({"paper_id": order[1], "outcome": "http_404"}), encoding="utf-8")
    with pytest.raises(CorpusChanged):
        download_sample(out, proto, rec, FakeFetcher({}), max_downloads=10, now=NOW)
def test_a_malformed_sample_is_refused(corpus):
    proto, rec, out, order, _ = corpus
    p = out / "sample.json"
    good = json.loads(p.read_text(encoding="utf-8"))
    for key, bad in (("order", "abc"), ("order", [1, 2]), ("sample_size", True), ("sample_size", 0)):
        d = dict(good); d[key] = bad
        p.write_text(json.dumps(d), encoding="utf-8")
        with pytest.raises(CorpusChanged) as e:
            download_sample(out, proto, rec, FakeFetcher({}), max_downloads=1, now=NOW)
        assert "sample.json" in str(e.value)
def test_the_lock_is_released_after_an_exception(corpus, monkeypatch):
    proto, rec, out, order, _ = corpus
    def boom(*a, **k):
        raise RuntimeError("bug")
    with monkeypatch.context() as m:
        m.setattr(run, "download_one", boom)
        with pytest.raises(RuntimeError):
            download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW).accepted == 3
def test_max_downloads_must_be_a_real_int(corpus):
    proto, rec, out, order, _ = corpus
    for bad in (True, 0, 1.5):
        with pytest.raises(ValueError):
            download_sample(out, proto, rec, FakeFetcher({}), max_downloads=bad, now=NOW)

# --- final review: the PDF reader, the licence files, the sample and the record are checked
def test_without_pdfplumber_the_run_is_refused_before_any_request(corpus, monkeypatch):
    import sys
    proto, rec, out, order, _ = corpus
    monkeypatch.setitem(sys.modules, "pdfplumber", None)
    fake = FakeFetcher(pdfs(order))
    with pytest.raises(run.PdfReaderMissing) as e:
        download_sample(out, proto, rec, fake, max_downloads=10, now=NOW)
    assert "pdfplumber" in str(e.value) and str(out) not in str(e.value)
    assert fake.requested == [] and not (out / "downloads").exists() and not (out / "licence").exists()
def test_a_pdf_file_that_cannot_be_opened_is_not_recorded_as_unreadable(corpus, monkeypatch):
    proto, rec, out, order, _ = corpus
    real = run.download_one
    def and_lose_the_file(c, *a, **k):
        marker = real(c, *a, **k)
        (out / "pdf" / f"{c.paper_id}.pdf").unlink()
        return marker
    monkeypatch.setattr(run, "download_one", and_lose_the_file)
    with pytest.raises(OSError):
        download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert not (out / "licence" / f"{order[0]}.json").exists()
def test_pdf_text_reads_bytes_and_a_damaged_file_is_unreadable(corpus, monkeypatch):
    from table_check.corpus import licence
    proto, rec, out, order, _ = corpus
    with pytest.raises(Exception):
        licence.pdf_text(b"%PDF-1.7 not a real file")
    monkeypatch.setattr(run, "pdf_text", licence.pdf_text)          # the real reader, on the fake files
    download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=1, now=NOW)
    row = load_record(out)[0]
    assert (row["outcome"], row["licence_finding"], row["accepted"]) == ("ok", "pdf_unreadable", False)
@pytest.mark.parametrize("bad", [{"paper_id": "W999999", "licence_pdf": ["cc-by"], "licence_finding": "confirmed"},
                                 {"paper_id": None, "licence_pdf": ["cc-by"], "licence_finding": "confirmed"},
                                 {"licence_pdf": ["cc-by"], "licence_finding": "accepted"},
                                 {"licence_pdf": [1], "licence_finding": "confirmed"}])
def test_a_licence_file_for_another_paper_or_finding_is_refused(corpus, bad):
    proto, rec, out, order, _ = corpus
    (out / "licence").mkdir()
    d = {"paper_id": order[0], **bad}
    (out / "licence" / f"{order[0]}.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(CorpusChanged) as e:
        download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert f"{order[0]}.json" in str(e.value) and str(out) not in str(e.value)
@pytest.mark.parametrize("key", ["candidates_sha256", "sample_size", "order"])
def test_a_sample_that_does_not_follow_from_the_harvest_and_rules_is_refused(corpus, key):
    proto, rec, out, order, _ = corpus
    p = out / "sample.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d[key] = {"candidates_sha256": "0" * 64, "sample_size": 2, "order": list(reversed(order))}[key]
    p.write_text(json.dumps(d), encoding="utf-8")
    fake = FakeFetcher(pdfs(order))
    with pytest.raises(CorpusChanged) as e:
        download_sample(out, proto, rec, fake, max_downloads=10, now=NOW)
    assert "sample.json" in str(e.value) and fake.requested == []
def _downloaded(corpus):
    proto, rec, out, order, _ = corpus
    download_sample(out, proto, rec, FakeFetcher(pdfs(order)), max_downloads=10, now=NOW)
    assert run.verify_corpus(out)[0] == []
    return out, order
def _rewrite(out, change, keep_checksum=True):
    rows = load_record(out)
    change(rows)
    (out / "papers.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n")
    if keep_checksum:                                  # as if corpus.json had been edited to match
        c = json.loads((out / "corpus.json").read_text(encoding="utf-8"))
        c["papers_sha256"] = hashlib.sha256((out / "papers.jsonl").read_bytes()).hexdigest()
        (out / "corpus.json").write_text(json.dumps(c), encoding="utf-8")
def test_verify_checks_papers_jsonl_against_corpus_json(corpus):
    out, order = _downloaded(corpus)
    _rewrite(out, lambda rows: rows[0].update(title="Another title"), keep_checksum=False)
    problems = run.verify_corpus(out)[0]
    assert "papers.jsonl: checksum differs" in problems
    (out / "corpus.json").unlink()
    assert "corpus.json: missing" in run.verify_corpus(out)[0]
def test_verify_rederives_accepted(corpus):
    out, order = _downloaded(corpus)
    _rewrite(out, lambda rows: rows[0].update(accepted=False))
    assert run.verify_corpus(out)[0] == [f"papers.jsonl: {order[0]} accepted does not follow from its outcome and licence finding"]
def test_verify_rederives_the_licence_finding(corpus):
    out, order = _downloaded(corpus)
    _rewrite(out, lambda rows: rows[0].update(licence="cc-by-nc"))           # as the review's probe edited it
    problems = run.verify_corpus(out)[0]
    assert f"papers.jsonl: {order[0]} licence finding does not follow from the licences read" in problems
    assert f"papers.jsonl: {order[0]} differs from candidates.jsonl" in problems
def test_verify_compares_the_candidate_fields(corpus):
    out, order = _downloaded(corpus)
    _rewrite(out, lambda rows: rows[1].update(pdf_url="https://example.org/other.pdf"))
    assert run.verify_corpus(out)[0] == [f"papers.jsonl: {order[1]} differs from candidates.jsonl"]
def test_verify_compares_the_marker_and_licence_files(corpus):
    out, order = _downloaded(corpus)
    m = out / "downloads" / f"{order[0]}.json"
    d = json.loads(m.read_text(encoding="utf-8")); d["outcome"] = "http_404"
    m.write_text(json.dumps(d), encoding="utf-8")
    lic = out / "licence" / f"{order[1]}.json"
    d = json.loads(lic.read_text(encoding="utf-8")); d["licence_pdf"] = ["cc-by", "cc-by-nc"]
    lic.write_text(json.dumps(d), encoding="utf-8")
    lic2 = out / "licence" / f"{order[2]}.json"
    d = json.loads(lic2.read_text(encoding="utf-8")); d["licence_finding"] = "pdf_silent"
    lic2.write_text(json.dumps(d), encoding="utf-8")
    assert run.verify_corpus(out)[0] == [f"downloads/{order[0]}.json: differs from papers.jsonl",
                                         f"licence/{order[1]}.json: differs from papers.jsonl",
                                         f"licence/{order[2]}.json: differs from papers.jsonl"]

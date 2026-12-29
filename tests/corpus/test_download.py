# tests/corpus/test_download.py
import hashlib, json
from dataclasses import replace
from datetime import datetime, timezone
import pytest
from table_check.corpus.download import MAX_PDF_BYTES, download_one
from table_check.corpus.fetch import FakeFetcher, FetchError, FetchResult
from table_check.corpus.openalex import parse_work
from tests.corpus.fixtures import work
NOW = lambda: datetime(2026, 12, 14, 7, 30, tzinfo=timezone.utc)
C1 = parse_work(work(1), "S10")
URL = "https://example.org/pdf/W1.pdf"
def test_a_pdf_is_written_with_its_record(tmp_path):
    body = b"%PDF-1.7 paper one"
    m = download_one(C1, FakeFetcher({URL: FetchResult(200, "application/pdf", body, "example.org")}), tmp_path, now=NOW)
    assert m == {"paper_id": "W1", "source": "script", "url": URL, "retrieved_utc": "2026-12-14T07:30:00Z", "outcome": "ok",
                 "http_status": 200, "content_type": "application/pdf", "final_host": "example.org",
                 "bytes": 18, "sha256": hashlib.sha256(body).hexdigest(), "file": "pdf/W1.pdf"}
    assert (tmp_path / "pdf" / "W1.pdf").read_bytes() == body
    assert json.loads((tmp_path / "downloads" / "W1.json").read_text(encoding="utf-8")) == m
    assert MAX_PDF_BYTES == 50_000_000
@pytest.mark.parametrize("answer, outcome, status", [
    (FetchError("timeout"), "fetch_error:timeout", None),
    (FetchResult(403, None, b"", "example.org"), "http_403", 403),
    (FetchResult(200, "text/html", b"<html>checking your browser</html>", "example.org"), "not_pdf", 200),
    (FetchResult(200, "application/pdf", b"%PDF-1.7", "example.org", truncated=True), "too_large", 200),
])
def test_failures_write_a_record_and_no_pdf(tmp_path, answer, outcome, status):
    m = download_one(C1, FakeFetcher({URL: answer}), tmp_path, now=NOW)
    assert (m["outcome"], m["http_status"], m["file"], m["sha256"], m["bytes"]) == (outcome, status, None, None, None)
    assert not (tmp_path / "pdf" / "W1.pdf").exists() and (tmp_path / "downloads" / "W1.json").exists()
def test_the_record_holds_no_local_path(tmp_path):
    download_one(C1, FakeFetcher({URL: FetchResult(200, "application/pdf", b"%PDF-1", "example.org")}), tmp_path, now=NOW)
    text = (tmp_path / "downloads" / "W1.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text and tmp_path.as_posix() not in text
def test_unsafe_id_or_no_url_refused_before_any_request(tmp_path):
    fake = FakeFetcher({})
    with pytest.raises(ValueError):
        download_one(replace(C1, paper_id="../W1"), fake, tmp_path, now=NOW)
    with pytest.raises(ValueError):
        download_one(replace(C1, pdf_url=None), fake, tmp_path, now=NOW)
    assert fake.requested == []
CS = "https://examplejournal.biomedcentral.com"
NEW = "https://link.springer.com/content/pdf/10.1186/s00000-000-00000-4.pdf"
@pytest.mark.parametrize("path", ["/track/pdf/10.1186/s00000-000-00000-4", "/counter/pdf/10.1186/s00000-000-00000-4"])
def test_a_moved_journal_link_is_asked_at_the_new_address(tmp_path, path):
    listed = CS + path
    fake = FakeFetcher({NEW: FetchResult(200, "application/pdf", b"%PDF-1.7 moved", "link.springer.com")})
    m = download_one(replace(C1, pdf_url=listed), fake, tmp_path, now=NOW)
    assert fake.requested == [NEW]
    assert (m["outcome"], m["url"], m["listed_url"]) == ("ok", NEW, listed)
    assert json.loads((tmp_path / "downloads" / "W1.json").read_text(encoding="utf-8")) == m
def test_an_unmoved_link_has_no_listed_url(tmp_path):
    m = download_one(C1, FakeFetcher({URL: FetchResult(200, "application/pdf", b"%PDF-1", "example.org")}), tmp_path, now=NOW)
    assert "listed_url" not in m and m["url"] == URL
@pytest.mark.parametrize("link", [
    CS + "/track/pdf/10.1186/x/y",
    CS + "/track/pdf/10.1186/x?a=b",
    CS + "/track/pdf/10.1186/x#top",
    CS + "/track/pdf/10.1186/x?",
    CS + "/track/pdf/10.1186/",
    CS + "/track/pdf/10.1000/x",
    CS + "/track/pdf/10.1186/x/",
    CS + "/track/html/10.1186/x",
    CS + "/content/pdf/10.1186/x",
    CS + "/counter/pdf/10.1186/x/y.pdf",
    CS + "/track/pdf",
    "https://example.org/track/pdf/10.1186/x",
    "https://examplejournal.biomedcentral.com.example.org/track/pdf/10.1186/x",
    "https://link.springer.com/content/pdf/10.1186/x.pdf",
])
def test_nothing_else_is_rewritten(tmp_path, link):
    from table_check.corpus.download import request_url
    assert request_url(link) == link
    fake = FakeFetcher({link: FetchResult(404, None, b"", "example.org")})
    m = download_one(replace(C1, pdf_url=link), fake, tmp_path, now=NOW)
    assert fake.requested == [link] and m["url"] == link and "listed_url" not in m
def test_the_new_address_keeps_the_fetchers_rules(tmp_path):
    big = FetchResult(200, "application/pdf", b"%PDF-1.7", "link.springer.com", truncated=True)
    m = download_one(replace(C1, pdf_url=CS + "/track/pdf/10.1186/s00000-000-00000-4"),
                     FakeFetcher({NEW: big}), tmp_path, now=NOW)
    assert m["outcome"] == "too_large"
    html = FetchResult(200, "text/html", b"<html></html>", "link.springer.com")
    m = download_one(replace(C1, pdf_url=CS + "/track/pdf/10.1186/s00000-000-00000-4"),
                     FakeFetcher({NEW: html}), tmp_path, now=NOW)
    assert m["outcome"] == "not_pdf"

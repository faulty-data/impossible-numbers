# tests/calib/test_sources.py
import datetime as dt, hashlib, json
import pytest
from table_check.calib.sources import OAI_BASE, fetch_key, oai_url, parse_pmcid, pmc_works_url
from table_check.corpus.fetch import FakeFetcher, FetchError, FetchResult
from table_check.corpus.rules import load_corpus_rules
from tests.calib.test_keys import JATS
from tests.corpus.fixtures import write_protocol
NOW = lambda: dt.datetime(2026, 12, 14, 7, 0, tzinfo=dt.timezone.utc)
URL = OAI_BASE + "?verb=GetRecord&identifier=oai:pubmedcentral.nih.gov:100&metadataPrefix=pmc"
def oai(body): return FetchResult(200, "text/xml", body, "pmc.ncbi.nlm.nih.gov")
WRAPPED = (b'<?xml version="1.0" encoding="UTF-8"?><OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record>'
           b'<metadata>' + JATS.split(b"?>", 1)[1] + b'</metadata></record></GetRecord></OAI-PMH>')
def test_pmc_works_url(tmp_path):
    rules = load_corpus_rules(write_protocol(tmp_path))
    assert pmc_works_url("S10", rules, 1) == (
        "https://api.openalex.org/works?filter=primary_location.source.id:S10,from_publication_date:2000-01-01,"
        "type:article,best_oa_location.license:cc-by|cc-by-sa|cc-by-nd|cc-by-nc|cc-by-nc-sa|cc-by-nc-nd|public-domain,"
        "has_pmcid:true&select=id,doi,display_name,publication_date,type,language,is_retracted,is_paratext,"
        "primary_location,best_oa_location,abstract_inverted_index,ids&sort=publication_date:asc&per_page=100&page=1")
@pytest.mark.parametrize("value, pmcid", [
    ("https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1234567", "PMC1234567"),
    ("https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1234567/", "PMC1234567"),
    ("https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/", "PMC1234567"),
    ("https://pmc.ncbi.nlm.nih.gov/articles/1234567", "PMC1234567"),
    ("https://www.ncbi.nlm.nih.gov/pmc/articles/1234567", "PMC1234567"),
    ("PMC42", "PMC42"), ("42", "PMC42"), ("https://example.org/PMC1", None), ("PMC", None), ("", None), (None, None),
    (7, None)])
def test_parse_pmcid(value, pmcid):
    assert parse_pmcid({"ids": {"pmcid": value}}) == pmcid
def test_parse_pmcid_without_ids():
    assert parse_pmcid({}) is None and parse_pmcid({"ids": None}) is None and parse_pmcid("W1") is None
def test_oai_url():
    assert oai_url("PMC100") == URL
    with pytest.raises(ValueError):
        oai_url("100")
def test_fetch_key_ok(tmp_path):
    f = FakeFetcher({URL: oai(WRAPPED)})
    m = fetch_key("W1", "PMC100", f, tmp_path, now=NOW)
    assert m == {"paper_id": "W1", "pmcid": "PMC100", "url": URL, "retrieved_utc": "2026-12-14T07:00:00Z", "outcome": "ok",
                 "http_status": 200, "bytes": len(WRAPPED), "sha256": hashlib.sha256(WRAPPED).hexdigest(),
                 "licence_key": ["cc-by"], "tables": 2, "oasis_tables": 1, "more_than_one_table": 0}
    assert (tmp_path / "keys" / "raw" / "W1.xml").read_bytes() == WRAPPED
    assert json.loads((tmp_path / "keys" / "raw" / "W1.json").read_text(encoding="utf-8")) == m
    assert f.requested == [URL]
@pytest.mark.parametrize("answer, outcome", [
    (FetchResult(404, "text/html", b"", "pmc.ncbi.nlm.nih.gov"), "http_404"),
    (FetchError("robots"), "fetch_error:robots"),
    (oai(b'<OAI-PMH><error code="idDoesNotExist">No such record</error></OAI-PMH>'), "oai_error"),
    (oai(b"<OAI-PMH><GetRecord>"), "unreadable"),
    (oai(WRAPPED.replace(b'pub-id-type="pmcid"', b'pub-id-type="manuscript"')), "unreadable"),
    (oai(WRAPPED.replace(b"creativecommons.org/licenses/by/4.0/", b"example.org/terms/")
                .replace(b"Creative Commons Attribution 4.0 International License", b"publisher's terms")), "licence_not_cc"),
    (oai(b"<OAI-PMH><GetRecord><article><permissions><license xmlns:xlink='http://www.w3.org/1999/xlink' "
         b"xlink:href='https://creativecommons.org/licenses/by/4.0/'/></permissions></article></GetRecord></OAI-PMH>"), "no_tables"),
])
def test_fetch_key_failures_keep_no_xml(tmp_path, answer, outcome):
    m = fetch_key("W1", "PMC100", FakeFetcher({URL: answer}), tmp_path, now=NOW)
    assert m["outcome"] == outcome and not (tmp_path / "keys" / "raw" / "W1.xml").exists()
    assert (tmp_path / "keys" / "raw" / "W1.json").is_file()
def test_fetch_key_refuses_unsafe_ids(tmp_path):
    with pytest.raises(ValueError):
        fetch_key("../W1", "PMC100", FakeFetcher({}), tmp_path)

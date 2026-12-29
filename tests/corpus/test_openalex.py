# tests/corpus/test_openalex.py
import copy, json
from dataclasses import fields
import pytest
from table_check.corpus.openalex import (LICENCE_SOURCE, PER_PAGE, Candidate, InvalidWork, candidate_from_dict,
                                         candidate_to_dict, parse_work, works_url)
from table_check.corpus.rules import load_corpus_rules
from tests.corpus.fixtures import work, write_protocol
W1 = Candidate("W1", "10.9999/w1", "Paper 1", "2012-12-01", "S10", "Journal One", "cc-by",
               "openalex:best_oa_location.license", "publishedVersion", "https://example.org/pdf/W1.pdf",
               "https://doi.org/10.9999/w1", False, False, "en")
def test_works_url(tmp_path):
    rules = load_corpus_rules(write_protocol(tmp_path, licences=("cc-by",)))
    assert PER_PAGE == 100
    assert works_url("S10", rules, 2) == (                     # every CC code, whatever rules.licences holds
        "https://api.openalex.org/works?filter=primary_location.source.id:S10,"
        "from_publication_date:2000-01-01,type:article,"
        "best_oa_location.license:cc-by|cc-by-sa|cc-by-nd|cc-by-nc|cc-by-nc-sa|cc-by-nc-nd|public-domain"
        "&select=id,doi,display_name,publication_date,type,language,is_retracted,is_paratext,primary_location,"
        "best_oa_location,abstract_inverted_index&sort=publication_date:asc&per_page=100&page=2")
def test_parse_work():
    assert LICENCE_SOURCE == "openalex:best_oa_location.license"
    assert parse_work(work(1), "S10") == W1
def test_doi_lowercased_and_optional():
    w = work(1); w["doi"] = "https://doi.org/10.1186/ABC-1"
    assert parse_work(w, "S10").doi == "10.1186/abc-1"
    w["doi"] = None
    assert parse_work(w, "S10").doi is None
def test_round_trip():
    d = candidate_to_dict(W1)
    assert list(d) == [f.name for f in fields(Candidate)] and candidate_from_dict(d) == W1
    assert candidate_from_dict(json.loads(json.dumps(d))) == W1
    with pytest.raises(InvalidWork):
        candidate_from_dict({**d, "extra": 1})
    with pytest.raises(InvalidWork):
        candidate_from_dict({k: v for k, v in d.items() if k != "licence"})
    with pytest.raises(InvalidWork):
        candidate_from_dict({**d, "is_retracted": "false"})
def _with(change):
    w = copy.deepcopy(work(1)); change(w); return w
@pytest.mark.parametrize("w", [
    _with(lambda w: w.update(id="https://openalex.org/A1")),
    _with(lambda w: w["primary_location"]["source"].update(id="https://openalex.org/S11")),
    _with(lambda w: w["best_oa_location"].update(license="other-oa")),
    _with(lambda w: w["best_oa_location"].update(version="draft")),
    _with(lambda w: w.update(publication_date="2012-13-01")),
    _with(lambda w: w.update(doi="10.9999/w1")),
    _with(lambda w: w.update(is_retracted="no")),
    _with(lambda w: w.update(best_oa_location=None)),
    _with(lambda w: w.update(display_name=5)),
])
def test_invalid_works(w):
    with pytest.raises(InvalidWork):
        parse_work(w, "S10")
def test_a_trailing_newline_is_refused():
    with pytest.raises(InvalidWork, match="no valid id"):
        parse_work(_with(lambda w: w.update(id="https://openalex.org/W1\n")), "S10")
    with pytest.raises(InvalidWork, match="not written YYYY-MM-DD"):
        parse_work(_with(lambda w: w.update(publication_date="2012-12-01\n")), "S10")

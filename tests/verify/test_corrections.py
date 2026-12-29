# tests/verify/test_corrections.py
import json
from datetime import datetime, timezone
from pathlib import Path
import pytest
from table_check.card import FORBIDDEN
from table_check.corpus.fetch import FakeFetcher, FetchError, FetchResult
from table_check.verify.corrections import (CROSSREF_WORKS, CorrectionsResult, corrections_to_dict,
                                            lookup_corrections)

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "crossref"
NOW = datetime(2026, 12, 15, 13, 40, 0, 123, tzinfo=timezone.utc)


def _load(name):
    body = (FIX / f"{name}.json").read_bytes()
    return body, json.loads(body)["message"]["DOI"]


def _fetcher(doi, body, status=200):
    return FakeFetcher({CROSSREF_WORKS + doi: FetchResult(status, "application/json", body, "api.crossref.org")})


def _other(body):
    d = json.loads(body)
    d["message"]["DOI"] = "10.9999/other"
    return json.dumps(d).encode()


def _rec(doi, **kw):
    return {"doi": doi, "version": "publishedVersion", "is_retracted": False, **kw}


def test_a_notice_means_a_correction_is_on_record():
    body, doi = _load("updated")
    r = lookup_corrections(_rec(doi), _fetcher(doi, body), NOW)
    assert r.correction_on_record is True and r.reason is None
    assert r.checked_utc == "2026-12-15T13:40:00Z"
    assert r.notices == ({"doi": "10.5555/example.notice", "type": "correction", "source": "publisher",
                          "date": "2019-07-11"},)
    assert list(corrections_to_dict(r)["notices"][0]) == ["doi", "type", "source", "date"]


def test_no_notice_means_none_on_record():
    body, doi = _load("plain")
    r = lookup_corrections(_rec(doi), _fetcher(doi, body), NOW)
    assert r.correction_on_record is False and r.reason is None and r.notices == ()


def test_doi_forms_and_case_are_accepted():
    body, doi = _load("plain")
    f = _fetcher(doi.upper(), body)
    r = lookup_corrections(_rec("https://doi.org/" + doi.upper()), f, NOW)
    assert r.correction_on_record is False
    assert f.requested == [CROSSREF_WORKS + doi.upper()]
    f2 = _fetcher(doi, body)
    assert lookup_corrections(_rec(" doi:" + doi), f2, NOW).correction_on_record is False


def test_openalex_retracted_counts():
    body, doi = _load("plain")
    r = lookup_corrections(_rec(doi, is_retracted=True), _fetcher(doi, body), NOW)
    assert r.correction_on_record is True and r.notices == ()


def test_retracted_counts_even_when_lookup_fails():
    r = lookup_corrections(_rec("10.1/x", is_retracted=True), FakeFetcher({}), NOW)
    assert r.correction_on_record is True
    assert r.reason == "lookup failed: not_scripted"        # M3: the lookup's reason is kept
    r = lookup_corrections(_rec(None, is_retracted=True), FakeFetcher({}), NOW)
    assert r.correction_on_record is True and r.reason == "no DOI"
    body, doi = _load("plain")
    r = lookup_corrections(_rec(doi, is_retracted=True), _fetcher(doi, body), NOW)
    assert r.correction_on_record is True and r.reason is None


@pytest.mark.parametrize("case,reason", [
    ("nodoi", "no DOI"), ("404", "lookup failed: HTTP 404"), ("429", "lookup failed: HTTP 429"),
    ("503", "lookup failed: HTTP 503"), ("notjson", "reply not readable"),
    ("error", "lookup failed: timeout"), ("other", "reply names another DOI"),
    ("truncated", "reply not readable"), ("nomessage", "reply not readable")])
def test_unknown_lookups_leave_the_field_unknown(case, reason):
    body, doi = _load("plain")
    rec = _rec(doi)
    url = CROSSREF_WORKS + doi
    if case == "nodoi":
        rec["doi"] = None
        f = FakeFetcher({})
    elif case in ("404", "429", "503"):
        f = _fetcher(doi, b"secret text from the reply", int(case))
    elif case == "notjson":
        f = _fetcher(doi, b"not json")
    elif case == "error":
        f = FakeFetcher({url: FetchError("timeout")})
    elif case == "other":
        f = _fetcher(doi, _other(body))
    elif case == "truncated":
        f = FakeFetcher({url: FetchResult(200, None, body, None, truncated=True)})
    else:
        f = _fetcher(doi, b'{"status": "ok"}')
    r = lookup_corrections(rec, f, NOW)
    assert r.correction_on_record is None and r.reason == reason and r.notices == ()
    assert "secret" not in r.reason
    if case == "nodoi":
        assert f.requested == []


def test_versions():
    body, doi = _load("plain")
    for v, want in (("publishedVersion", True), ("acceptedVersion", False), ("submittedVersion", False),
                    (None, None), ("other", None)):
        rec = _rec(doi, version=v)
        assert lookup_corrections(rec, _fetcher(doi, body), NOW).published_version is want
    rec = _rec(doi); del rec["version"]
    assert lookup_corrections(rec, _fetcher(doi, body), NOW).published_version is None


def test_no_address_in_the_request():
    body, doi = _load("plain")
    f = _fetcher(doi, body)
    lookup_corrections(_rec(doi), f, NOW)
    assert len(f.requested) == 1
    assert "@" not in f.requested[0] and "mailto" not in f.requested[0].lower()
    assert f.requested[0].startswith(CROSSREF_WORKS)


def test_doi_is_quoted_keeping_slashes():
    f = FakeFetcher({})
    lookup_corrections(_rec("10.1/a b#c"), f, NOW)
    assert f.requested == [CROSSREF_WORKS + "10.1/a%20b%23c"]


def test_reasons_hold_no_forbidden_stem():
    body, doi = _load("plain")
    reasons = []
    for f, rec in ((FakeFetcher({}), _rec(None)), (FakeFetcher({}), _rec(doi)),
                   (_fetcher(doi, b"x", 404), _rec(doi)), (_fetcher(doi, b"x"), _rec(doi)),
                   (_fetcher(doi, _other(body)), _rec(doi))):
        reasons.append(lookup_corrections(rec, f, NOW).reason)
    norec = _rec(doi); del norec["is_retracted"]
    reasons.append(lookup_corrections(norec, _fetcher(doi, body), NOW).reason)
    assert reasons[-1] == "retraction mark not recorded"
    assert all(reasons)
    assert not [s for s in FORBIDDEN for r in reasons if s in r.lower()]


def test_result_is_frozen_and_dict_is_json():
    r = CorrectionsResult(None, None, (), "2026-12-15T13:40:00Z", "no DOI")
    with pytest.raises(Exception):
        r.reason = "x"
    assert json.loads(json.dumps(corrections_to_dict(r))) == {
        "correction_on_record": None, "published_version": None, "notices": [],
        "checked_utc": "2026-12-15T13:40:00Z", "reason": "no DOI"}


@pytest.mark.parametrize("mark", ["missing", None, "false", 0])
def test_retraction_mark_not_recorded_leaves_it_unknown(mark):
    body, doi = _load("plain")
    rec = _rec(doi)
    if mark == "missing":
        del rec["is_retracted"]
    else:
        rec["is_retracted"] = mark
    r = lookup_corrections(rec, _fetcher(doi, body), NOW)
    assert r.correction_on_record is None and r.reason == "retraction mark not recorded"


def test_retraction_mark_not_recorded_keeps_notices_and_is_true():
    body, doi = _load("updated")
    rec = _rec(doi); del rec["is_retracted"]
    r = lookup_corrections(rec, _fetcher(doi, body), NOW)
    assert r.correction_on_record is True and len(r.notices) == 1 and r.reason is None


def test_non_object_notice_is_kept_with_empty_fields():
    body, doi = _load("plain")
    d = json.loads(body)
    d["message"]["updated-by"] = ["junk"]
    r = lookup_corrections(_rec(doi), _fetcher(doi, json.dumps(d).encode()), NOW)
    assert r.correction_on_record is True
    assert r.notices == ({"doi": None, "type": None, "source": None, "date": None},)


def test_non_list_updated_by_is_not_readable():
    body, doi = _load("plain")
    d = json.loads(body)
    d["message"]["updated-by"] = {"DOI": "x"}
    r = lookup_corrections(_rec(doi), _fetcher(doi, json.dumps(d).encode()), NOW)
    assert r.correction_on_record is None and r.reason == "reply not readable"

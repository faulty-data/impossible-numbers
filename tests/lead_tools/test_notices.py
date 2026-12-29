"""Step E. Every reply here is made up; nothing uses the network."""
import ast
import json
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from lead_tools import notices
from lead_tools.notices import check_notices, http_fetch

DOI = "10.0000/example.1"
NOTICE = "10.0000/example.2"
NOW = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
WORK = "https://api.crossref.org/works/10.0000/example.1"
UPDATES = "https://api.crossref.org/works?filter=updates:10.0000/example.1&rows=20"
OPENALEX = "https://api.openalex.org/works/doi:10.0000/example.1"
ROOT = Path(__file__).resolve().parents[2]


def work(**message):
    return {"status": "ok", "message": {"DOI": DOI, **message}}


def updates(*items, total=None):
    return {"status": "ok", "message": {"total-results": len(items) if total is None else total,
                                        "items": list(items)}}


def openalex(retracted=False):
    return {"doi": "https://doi.org/" + DOI, "is_retracted": retracted}


def fetcher(replies=None, seen=None):
    table = {WORK: work(), UPDATES: updates(), OPENALEX: openalex()}
    table.update(replies or {})

    def fetch(url):
        if seen is not None:
            seen.append(url)
        reply = table[url]
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, tuple):
            return reply
        return 200, reply if isinstance(reply, str) else json.dumps(reply)

    return fetch


def result(**replies):
    urls = {"work": WORK, "updates": UPDATES, "openalex": OPENALEX}
    return check_notices(DOI, fetcher({urls[k]: v for k, v in replies.items()}), NOW)["result"]


def test_none_found_asks_all_three_and_gives_the_utc_time():
    seen = []
    later = NOW.astimezone(timezone(timedelta(hours=5)))
    assert check_notices(DOI, fetcher(seen=seen), later) == {"result": "none found",
                                                             "at": "2026-12-22T10:00:00+00:00"}
    assert seen == [WORK, UPDATES, OPENALEX]


def test_preprint_and_review_relations_are_not_notices():
    relation = {key: [{"id-type": "doi", "id": NOTICE}]
                for key in ("has-preprint", "is-preprint-of", "has-review", "references")}
    assert result(work=work(relation=relation)) == "none found"


@pytest.mark.parametrize("key", ["updated-by", "update-to"])
@pytest.mark.parametrize("kind", ["correction", "erratum", "retraction", "withdrawal", "expression_of_concern",
                                  "something_new"])
def test_update_fields_of_the_record_are_found(key, kind):
    assert result(work=work(**{key: [{"DOI": NOTICE, "type": kind}]})) == f"found: {kind} {NOTICE}"


@pytest.mark.parametrize("key", ["is-corrected-by", "is-retracted-by", "is-replaced-by", "never-heard-of"])
def test_other_relations_are_found(key):
    assert result(work=work(relation={key: [{"id": NOTICE}]})) == f"found: {key} {NOTICE}"


def test_a_work_that_updates_the_paper_is_found():
    item = {"DOI": NOTICE, "update-to": [{"DOI": DOI.upper(), "type": "erratum"},
                                         {"DOI": "10.0000/example.9", "type": "retraction"}]}
    assert result(updates=updates(item)) == f"found: erratum {NOTICE}"


def test_an_updating_work_with_no_readable_type_still_counts():
    assert result(updates=updates({"DOI": NOTICE})) == f"found: update {NOTICE}"


def test_openalex_retraction_is_found_and_findings_are_joined():
    assert result(openalex=openalex(True)) == f"found: retraction {DOI}"
    both = result(work=work(**{"updated-by": [{"DOI": NOTICE, "type": "correction"}]}), openalex=openalex(True))
    assert both == f"found: correction {NOTICE}; retraction {DOI}"


def test_the_same_notice_is_listed_once():
    seen = {"DOI": NOTICE, "type": "correction"}
    item = {"DOI": NOTICE, "update-to": [{"DOI": DOI, "type": "correction"}]}
    assert result(work=work(**{"updated-by": [seen]}), updates=updates(item)) == f"found: correction {NOTICE}"


@pytest.mark.parametrize("which,name", [("work", "Crossref record"), ("updates", "Crossref updates"),
                                        ("openalex", "OpenAlex")])
@pytest.mark.parametrize("bad", [(404, ""), (500, "{}"), "not json", "[]", {}, OSError("timed out")])
def test_a_failed_lookup_is_never_none_found(which, name, bad):
    out = result(**{which: bad})
    assert out.startswith("could not check: " + name)


def test_partial_or_wrong_replies_are_could_not_check():
    assert result(updates=updates(total=3)).startswith("could not check: Crossref updates")
    assert result(work={"message": {"DOI": "10.0000/other"}}).startswith("could not check: Crossref record")
    assert result(work=work(relation=[1])).startswith("could not check: Crossref record")
    assert result(work=work(**{"updated-by": "x"})).startswith("could not check: Crossref record")
    assert result(openalex={"is_retracted": None}).startswith("could not check: OpenAlex")
    assert result(openalex={"doi": "https://doi.org/10.0000/other", "is_retracted": False}).startswith(
        "could not check: OpenAlex")


def test_something_found_is_reported_even_when_another_lookup_fails():
    assert result(work=(500, ""), openalex=openalex(True)) == f"found: retraction {DOI}"


def test_the_doi_is_escaped_in_the_addresses():
    seen = []

    def fetch(url):
        seen.append(url)
        return 500, ""

    check_notices("10.0000/a b?c#d&e", fetch, NOW)
    assert all("10.0000/a%20b%3Fc%23d%26e" in url for url in seen)


class Reply:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return b'{"a": 1}'


def test_http_fetch_tries_twice_with_a_timeout_and_no_personal_detail(monkeypatch):
    calls = []

    def opened(request, timeout):
        calls.append((request.full_url, request.get_header("User-agent"), timeout))
        if len(calls) == 1:
            raise OSError("reset")
        return Reply()

    monkeypatch.setattr(notices.urllib.request, "urlopen", opened)
    assert http_fetch(WORK) == (200, '{"a": 1}')
    assert len(calls) == 2
    assert calls[0] == (WORK, notices.USER_AGENT, 20)
    assert "@" not in notices.USER_AGENT and "mailto" not in notices.USER_AGENT


def test_http_fetch_gives_up_after_two_tries(monkeypatch):
    calls = []

    def opened(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 503, "busy", None, None)

    monkeypatch.setattr(notices.urllib.request, "urlopen", opened)
    assert http_fetch(WORK) == (503, "")
    assert len(calls) == 2


def test_no_other_module_imports_network_code():
    forbidden = ("urllib.request", "socket", "http.client", "requests", "smtplib")
    for path in sorted((ROOT / "lead_tools").rglob("*.py")):
        if path.name == "notices.py":
            continue
        found = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)
                found.update(f"{node.module}.{a.name}" for a in node.names)
        assert not {m for m in found for f in forbidden if m == f or m.startswith(f + ".")}, path.name

"""python -m lead_tools notices DOI. Every reply is made up; nothing uses the network."""
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

from lead_tools.__main__ import main

DOI = "10.5555/made-up-1"
WORK = "https://api.crossref.org/works/10.5555/made-up-1"
UPDATES = "https://api.crossref.org/works?filter=updates:10.5555/made-up-1&rows=20"
NONE = "none listed at Crossref, which is not proof there is none\n"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def saved(name):
    return (HERE / "fixtures" / f"notices_{name}.json").read_text(encoding="utf-8")


def fetcher(record="record_clean", updates="updates_empty", seen=None):
    def fetch(url):
        if seen is not None:
            seen.append(url)
        reply = {WORK: record, UPDATES: updates}[url]
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, tuple):
            return reply
        return 200, saved(reply) if not reply.startswith("{") else reply

    return fetch


def run(capsys, **replies):
    code = main(["notices", DOI], fetch=fetcher(**replies))
    out, err = capsys.readouterr()
    return code, out, err


def test_none_listed_after_the_two_crossref_lookups(capsys):
    seen = []
    assert run(capsys, seen=seen) == (0, NONE, "")
    assert seen == [WORK, UPDATES]


def test_each_notice_once_with_type_date_and_doi(capsys):
    code, out, err = run(capsys, record="record_updated", updates="updates_found")
    assert (code, err) == (0, "")
    assert out.splitlines() == [
        "correction, 2021-03-04, notice 10.5555/made-up-2",
        "retraction, 2022-11-30, notice 10.5555/made-up-3",
        "expression_of_concern, 2022-01-09, notice 10.5555/made-up-4",
    ]


def test_a_notice_on_the_record_alone_is_found(capsys):
    assert run(capsys, record="record_updated") == (0, "correction, 2021-03-04, notice 10.5555/made-up-2\n", "")


def test_a_relation_with_no_date_is_reported_and_a_preprint_is_not(capsys):
    record = json.loads(saved("record_clean"))
    record["message"]["relation"] = {"has-preprint": [{"id": "10.5555/made-up-8"}],
                                     "has-correction": [{"id": "10.5555/made-up-9"}]}
    assert run(capsys, record=json.dumps(record))[1] == "has-correction, date not given, notice 10.5555/made-up-9\n"


def test_a_doi_that_is_itself_a_notice_says_so(capsys):
    record = json.loads(saved("record_clean"))
    record["message"]["update-to"] = [{"DOI": "10.5555/made-up-7", "type": "correction"}]
    assert run(capsys, record=json.dumps(record))[1] == (
        "this DOI is itself a notice: correction, date not given, of 10.5555/made-up-7\n")


@pytest.mark.parametrize("failure", [urllib.error.URLError("no route"), TimeoutError(), (500, ""), (200, "<html>")])
@pytest.mark.parametrize("which", ["record", "updates"])
def test_a_failed_lookup_is_one_line_and_exit_2_never_none_listed(capsys, failure, which):
    code, out, err = run(capsys, **{which: failure})
    assert (code, out) == (2, "")
    assert err.count("\n") == 1 and err.startswith("could not check: Crossref ") and "Traceback" not in err


def test_what_one_lookup_finds_is_shown_when_the_other_fails(capsys):
    code, out, err = run(capsys, record=TimeoutError(), updates="updates_found")
    assert code == 2 and len(out.splitlines()) == 3
    assert err == "could not check: Crossref record, TimeoutError\n"


def test_a_reply_cannot_add_lines(capsys):
    record = json.loads(saved("record_clean"))
    record["message"]["updated-by"] = [{"DOI": "10.5555/made-up-2\nnone", "type": "correction\x1b[2J"}]
    assert run(capsys, record=json.dumps(record))[1] == "correction [2J, date not given, notice 10.5555/made-up-2 none\n"


@pytest.mark.parametrize("argv", [[], ["notices"]])
def test_usage_is_exit_2(argv, capsys):
    assert main(argv, fetch=fetcher()) == 2


def test_output_is_utf8_on_a_console_that_is_not():
    code = ("import sys, json; from lead_tools.__main__ import main\n"
            "m = {'DOI': 'd', 'updated-by': [{'DOI': '10.5555/th\\u00e9', 'type': 'correction'}]}\n"
            "sys.exit(main(['notices', 'd'], fetch=lambda u: (200, json.dumps({'message': m} if '?' not in u\n"
            "         else {'message': {'items': [], 'total-results': 0}}))))")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                          env={**os.environ, "PYTHONIOENCODING": "ascii"})
    assert done.returncode == 0, done.stderr
    assert "10.5555/thé".encode("utf-8") in done.stdout

# tests/calib/test_build.py
import datetime as dt, json
import pytest
from table_check.calib.build import BuildSummary, build_calibration
from table_check.calib.sources import oai_url, pmc_works_url
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.corpus.harvest import harvest
from table_check.corpus.journals import load_journals
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.run import RECORD_FIELDS, load_record
from table_check.corpus.sample import rank_key
from tests.calib.test_sources import WRAPPED, oai
from tests.corpus.fixtures import page, scripted_harvest, work
from tests.corpus.test_calibration_list import pinned
NOW = lambda: dt.datetime(2026, 12, 14, 7, 0, tzinfo=dt.timezone.utc)
SEED = "table-check-calibration-1"
def with_pmcid(n):
    w = work(n); w["ids"] = {"openalex": w["id"], "pmcid": f"https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10{n}"}
    return w
PDF = lambda n: FetchResult(200, "application/pdf", b"%PDF-1.4 paper " + str(n).encode(), "example.org")
@pytest.fixture
def setup(tmp_path, monkeypatch):
    empty = '[calibration]\nstatus = "DRAFT"\nseed = "table-check-calibration-1"\n'
    proto, _ = pinned(tmp_path / "p", empty, approved=True)
    h = tmp_path / "h"
    harvest(proto, h, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})), now=NOW)
    rules = load_corpus_rules(proto)
    pmc = {pmc_works_url("S10", rules, 1): page(5, [with_pmcid(n) for n in (1, 2, 3, 4, 9)]),
           pmc_works_url("S11", rules, 1): page(0, [])}
    monkeypatch.setattr("table_check.corpus.run.pdf_text", lambda data: "Creative Commons Attribution 4.0")
    return proto, h, pmc, tmp_path / "cal"
def order():
    return sorted(["W1", "W2", "W3", "W4"], key=lambda p: (rank_key(SEED, p), p))
def test_build_happy(setup):
    proto, h, pmc, out = setup
    first, second, third, _ = order()
    answers = {**pmc, oai_url(f"PMC10{first[1:]}"): FetchResult(404, "text/html", b"", "pmc.ncbi.nlm.nih.gov"),
               oai_url(f"PMC10{second[1:]}"): oai(WRAPPED), oai_url(f"PMC10{third[1:]}"): oai(WRAPPED),
               f"https://example.org/pdf/{second}.pdf": PDF(2), f"https://example.org/pdf/{third}.pdf": PDF(3)}
    f = FakeFetcher(answers)
    s = build_calibration(h, proto, f, out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    assert s == BuildSummary(pmc_papers=5, pmcid_unparsed=0, eligible=4, carried=0, keys_tried=3, keys_ok=2, pdfs_tried=2,
                             accepted=2, key_tables=4, list_requests=2, requests=5, stopped=None, errors=[],
                             rejected={"key:http_404": 1}, key_losses={"oasis": 2})     # each key holds one OASIS table
    rows = load_record(out)
    assert [(r["rank"], r["paper_id"], r["accepted"]) for r in rows] == [(2, second, True), (3, third, True)]
    assert all(set(r) == set(RECORD_FIELDS) for r in rows)
    assert sorted(p.name for p in (out / "keys").glob("*.json")) == sorted(
        [f"{second}.T1.json", f"{second}.T2.json", f"{third}.T1.json", f"{third}.T2.json"])
    key = json.loads((out / "keys" / f"{second}.T1.json").read_text(encoding="utf-8"))
    assert key["label"] == "Table 1" and key["body"][0] == ["Age", "−0.183***", "(0.032)"]
    assert [json.loads(l) for l in (out / "pmc.jsonl").read_text(encoding="utf-8").splitlines()] == [
        {"paper_id": f"W{n}", "pmcid": f"PMC10{n}"} for n in (1, 2, 3, 4)]
    draft = (out / "calibration-draft.toml").read_text(encoding="utf-8")
    assert f'paper_id = "{second}"' in draft and f'paper_id = "{first}"' not in draft and 'status = "DRAFT"' in draft
    assert draft.index(f'paper_id = "{second}"') < draft.index(f'paper_id = "{third}"')     # in the seeded order
    assert draft.count("withdrawn = false") == 2
    assert str(out) not in (out / "pmc.json").read_text(encoding="utf-8")
def test_build_stops_at_the_request_limit_and_resumes(setup):
    proto, h, pmc, out = setup
    answers = {**pmc, **{oai_url(f"PMC10{p[1:]}"): oai(WRAPPED) for p in order()},
               **{f"https://example.org/pdf/{p}.pdf": PDF(p) for p in order()}}
    s = build_calibration(h, proto, FakeFetcher(answers), out, papers=2, max_list_requests=5, max_requests=1, now=NOW)
    assert (s.list_requests, s.requests, s.stopped, s.accepted) == (2, 1, "limit", 0)
    f = FakeFetcher(answers)
    s = build_calibration(h, proto, f, out, papers=2, max_list_requests=5, max_requests=10, now=NOW)
    assert (s.accepted, s.stopped) == (2, None)
    assert oai_url(f"PMC10{order()[0][1:]}") not in f.requested              # the key fetched before is reused
def test_a_pdf_under_another_licence_is_not_accepted(setup, monkeypatch):
    proto, h, pmc, out = setup
    monkeypatch.setattr("table_check.corpus.run.pdf_text", lambda data: "CC BY-NC 4.0")
    answers = {**pmc, **{oai_url(f"PMC10{p[1:]}"): oai(WRAPPED) for p in order()},
               **{f"https://example.org/pdf/{p}.pdf": PDF(p) for p in order()}}
    s = build_calibration(h, proto, FakeFetcher(answers), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert (s.accepted, s.stopped, s.key_tables) == (0, "exhausted", 0)
    assert [r["licence_finding"] for r in load_record(out)] == ["pdf_differs"] * 4
def test_build_needs_a_pinned_list(tmp_path):
    from tests.corpus.fixtures import write_protocol
    with pytest.raises(ValueError, match="pins no calibration list"):
        build_calibration(tmp_path, write_protocol(tmp_path / "p"), FakeFetcher({}), tmp_path / "o", 1, 1, 1)
@pytest.mark.parametrize("papers, pages, requests", [(0, 1, 1), (1, 0, 1), (1, 1, 0), (True, 1, 1), (1, False, 1)])
def test_build_counts_must_be_whole(tmp_path, papers, pages, requests):
    with pytest.raises(ValueError):
        build_calibration(tmp_path, tmp_path / "p.toml", FakeFetcher({}), tmp_path / "o", papers, pages, requests)
def test_the_list_pages_have_their_own_cap(setup):
    proto, h, pmc, out = setup
    s = build_calibration(h, proto, FakeFetcher(pmc), out, papers=1, max_list_requests=1, max_requests=20, now=NOW)
    assert (s.list_requests, s.requests, s.stopped, s.pmc_papers) == (1, 0, "list_limit", 5)
def test_a_pmcid_that_cannot_be_read_is_counted(setup):
    proto, h, pmc, out = setup
    rules = load_corpus_rules(proto)
    odd = with_pmcid(5); odd["ids"]["pmcid"] = "https://example.org/PMC105"
    pmc[pmc_works_url("S10", rules, 1)] = page(5, [with_pmcid(n) for n in (1, 2, 3, 4)] + [odd])
    s = build_calibration(h, proto, FakeFetcher(pmc), out, papers=1, max_list_requests=5, max_requests=1, now=NOW)
    assert (s.pmc_papers, s.pmcid_unparsed) == (4, 1)
    assert json.loads((out / "pmc.json").read_text(encoding="utf-8"))["pmcid_unparsed"] == 1
def test_the_list_is_carried_over_and_its_papers_not_chosen_again(tmp_path, setup):
    proto, h, pmc, out = setup
    first, second, third, fourth = order()
    listed = ('[calibration]\nstatus = "APPROVED"\nseed = "table-check-calibration-1"\n\n'
              f'[[papers]]\npaper_id = "{first}"\ndoi = "10.9999/x"\npmcid = "PMC10{first[1:]}"\n'
              'key_source = "pmc-oai"\nwithdrawn = true\n')
    proto, _ = pinned(tmp_path / "p2", listed, approved=True)
    answers = {**pmc, **{oai_url(f"PMC10{p[1:]}"): oai(WRAPPED) for p in order()},
               **{f"https://example.org/pdf/{p}.pdf": PDF(p) for p in order()}}
    f = FakeFetcher(answers)
    s = build_calibration(h, proto, f, out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert (s.carried, s.eligible, s.accepted) == (1, 3, 1)
    assert oai_url(f"PMC10{first[1:]}") not in f.requested
    draft = (out / "calibration-draft.toml").read_text(encoding="utf-8")
    assert draft.index(f'paper_id = "{first}"') < draft.index(f'paper_id = "{second}"')
    assert "withdrawn = true" in draft and draft.count("[[papers]]") == 2
def test_a_key_table_without_numbers_is_not_written(setup, monkeypatch):
    from table_check.calib import build
    proto, h, pmc, out = setup
    real = build.key_tokens
    monkeypatch.setattr(build, "key_tokens", lambda t: [] if t.label == "Table 2" else real(t))
    answers = {**pmc, **{oai_url(f"PMC10{p[1:]}"): oai(WRAPPED) for p in order()},
               **{f"https://example.org/pdf/{p}.pdf": PDF(p) for p in order()}}
    s = build_calibration(h, proto, FakeFetcher(answers), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert s.key_tables == 1 and sorted(p.name for p in (out / "keys").glob("*.json")) == [f"{order()[0]}.T1.json"]
def _answers(pmc):
    return {**pmc, **{oai_url(f"PMC10{p[1:]}"): oai(WRAPPED) for p in order()},
            **{f"https://example.org/pdf/{p}.pdf": PDF(p) for p in order()}}
def test_a_table_with_a_range_is_left_out_and_counted(setup, monkeypatch):
    from table_check.calib import build
    from table_check.calib.keys import KeyUnreadable
    proto, h, pmc, out = setup
    real = build.key_tokens
    def tokens(t):
        if t.label == "Table 2":
            raise KeyUnreadable("a cell has a range the key cannot read")
        return real(t)
    monkeypatch.setattr(build, "key_tokens", tokens)
    s = build_calibration(h, proto, FakeFetcher(_answers(pmc)), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert (s.accepted, s.key_tables, s.key_losses) == (1, 1, {"key_unreadable": 1, "oasis": 1})
    assert sorted(p.name for p in (out / "keys").glob("*.json")) == [f"{order()[0]}.T1.json"]
    assert json.loads((out / "pmc.json").read_text(encoding="utf-8"))["key_losses"] == {"key_unreadable": 1, "oasis": 1}
def test_a_paper_with_no_readable_table_is_not_accepted(setup, monkeypatch):
    from table_check.calib import build
    from table_check.calib.keys import KeyUnreadable
    proto, h, pmc, out = setup
    def tokens(t):
        raise KeyUnreadable("a cell has a range the key cannot read")
    monkeypatch.setattr(build, "key_tokens", tokens)
    s = build_calibration(h, proto, FakeFetcher(_answers(pmc)), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert (s.accepted, s.stopped, s.key_tables) == (0, "exhausted", 0)
    assert s.key_losses == {"key_unreadable": 8, "oasis": 4} and s.rejected == {"no_key_tables": 4}
    assert not list((out / "keys").glob("*.json")) and "paper_id" not in (out / "calibration-draft.toml").read_text(encoding="utf-8")
    assert [r["accepted"] for r in load_record(out)] == [False] * 4
def test_a_changed_key_xml_is_refused(setup):
    proto, h, pmc, out = setup
    answers = _answers(pmc)
    build_calibration(h, proto, FakeFetcher(answers), out, papers=1, max_list_requests=5, max_requests=2, now=NOW)
    (out / "keys" / "raw" / f"{order()[0]}.xml").write_bytes(WRAPPED + b" ")
    with pytest.raises(ValueError, match="keys/raw/"):
        build_calibration(h, proto, FakeFetcher(answers), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
def test_the_draft_is_a_valid_list(setup):
    import tomllib
    proto, h, pmc, out = setup
    build_calibration(h, proto, FakeFetcher(_answers(pmc)), out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    body = tomllib.loads((out / "calibration-draft.toml").read_text(encoding="utf-8"))
    assert body["calibration"] == {"status": "DRAFT", "seed": SEED}
    assert [p["paper_id"] for p in body["papers"]] == order()[:2]
    assert all(p["key_source"] == "pmc-oai" and p["withdrawn"] is False for p in body["papers"])
def _reject_lines(out):
    return [json.loads(l) for l in (out / "rejections.jsonl").read_text(encoding="utf-8").splitlines()]
def test_a_paper_whose_key_has_no_tables_written_is_not_accepted(setup, monkeypatch):
    from table_check.calib import build
    proto, h, pmc, out = setup
    monkeypatch.setattr(build, "key_tokens", lambda t: [])
    s = build_calibration(h, proto, FakeFetcher(_answers(pmc)), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert (s.accepted, s.stopped, s.key_tables, s.rejected) == (0, "exhausted", 0, {"no_key_tables": 4})
def test_every_rejection_has_a_reason(setup, monkeypatch):
    proto, h, pmc, out = setup
    a, b, c, d = order()
    other = WRAPPED.replace(b"creativecommons.org/licenses/by/4.0/", b"creativecommons.org/licenses/by-nc/4.0/") \
                   .replace(b"Creative Commons Attribution 4.0 International License", b"Creative Commons Attribution-NonCommercial 4.0 International License")
    answers = {**pmc, oai_url(f"PMC10{a[1:]}"): FetchResult(404, "text/html", b"", "pmc.ncbi.nlm.nih.gov"),
               oai_url(f"PMC10{b[1:]}"): oai(other), oai_url(f"PMC10{c[1:]}"): oai(WRAPPED), oai_url(f"PMC10{d[1:]}"): oai(WRAPPED),
               f"https://example.org/pdf/{c}.pdf": FetchResult(404, "text/html", b"", "example.org"),
               f"https://example.org/pdf/{d}.pdf": PDF(4)}
    monkeypatch.setattr("table_check.corpus.run.pdf_text", lambda data: "CC BY-NC 4.0")
    s = build_calibration(h, proto, FakeFetcher({**answers, f"https://example.org/pdf/{b}.pdf": PDF(2)}), out,
                          papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert s.rejected == {"key:http_404": 1, "download:http_404": 1, "licence:pdf_differs": 2}
    assert sorted(r["id"] for r in _reject_lines(out)) == sorted([a, b, c, d])
    assert sum(s.rejected.values()) == 4
def test_a_key_licence_that_differs_is_rejected_with_its_reason(setup):
    proto, h, pmc, out = setup
    other = WRAPPED.replace(b"creativecommons.org/licenses/by/4.0/", b"creativecommons.org/licenses/by-nc/4.0/") \
                   .replace(b"Creative Commons Attribution 4.0 International License", b"Creative Commons Attribution-NonCommercial 4.0 International License")
    answers = _answers(pmc)
    answers[oai_url(f"PMC10{order()[0][1:]}")] = oai(other)
    s = build_calibration(h, proto, FakeFetcher(answers), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert s.rejected == {"key_licence_differs": 1} and s.accepted == 1
    assert _reject_lines(out) == [{"id": order()[0], "reason": "key_licence_differs"}]
def _two_runs(setup):
    proto, h, pmc, out = setup
    a = _answers(pmc)
    s = build_calibration(h, proto, FakeFetcher(a), out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    assert s.accepted == 2
    snap = {n: (out / n).read_bytes() for n in ("calibration-draft.toml", "papers.jsonl")}
    return proto, h, pmc, out, a, snap
def test_a_failing_list_page_on_a_resumed_run_leaves_the_choice(setup):
    proto, h, pmc, out, a, snap = _two_runs(setup)
    (out / "raw" / "openalex" / "S10.p1.json").unlink()
    b = dict(a); b[pmc_works_url("S10", load_corpus_rules(proto), 1)] = FetchResult(503, "text/html", b"", "api.openalex.org")
    f = FakeFetcher(b)
    s = build_calibration(h, proto, f, out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    assert s.stopped == "list_errors" and s.errors == ["S10 page 1: http_503"] and s.requests == 0
    assert {n: (out / n).read_bytes() for n in snap} == snap
def test_a_list_cap_on_a_resumed_run_leaves_the_choice_and_counts_unparsed(setup):
    proto, h, pmc, out, a, snap = _two_runs(setup)
    for p in (out / "raw" / "openalex").glob("*.json"):
        p.unlink()
    s = build_calibration(h, proto, FakeFetcher(a), out, papers=2, max_list_requests=1, max_requests=20, now=NOW)
    assert s.stopped == "list_limit" and {n: (out / n).read_bytes() for n in snap} == snap
def test_a_second_clean_run_gives_the_same_draft(setup):
    proto, h, pmc, out, a, snap = _two_runs(setup)
    f = FakeFetcher(a)
    s = build_calibration(h, proto, f, out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    assert (s.accepted, s.list_requests, s.requests, f.requested) == (2, 0, 0, [])
    assert {n: (out / n).read_bytes() for n in snap} == snap
def test_the_unparsed_count_survives_the_list_cap(setup):
    proto, h, pmc, out = setup
    odd = with_pmcid(5); odd["ids"]["pmcid"] = "https://example.org/PMC105"
    pmc[pmc_works_url("S10", load_corpus_rules(proto), 1)] = page(5, [with_pmcid(n) for n in (1, 2, 3, 4)] + [odd])
    s = build_calibration(h, proto, FakeFetcher(pmc), out, papers=1, max_list_requests=1, max_requests=20, now=NOW)
    assert (s.stopped, s.pmcid_unparsed) == ("list_limit", 1)
def test_keys_of_papers_not_accepted_in_this_run_are_deleted(setup):
    proto, h, pmc, out = setup
    (out / "keys").mkdir(parents=True)
    (out / "keys" / "W99.T1.json").write_text("{}", encoding="utf-8")
    build_calibration(h, proto, FakeFetcher(_answers(pmc)), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert sorted(p.name for p in (out / "keys").glob("*.json")) == [f"{order()[0]}.T1.json", f"{order()[0]}.T2.json"]
def test_a_notes_key_survives_a_run_that_keeps_its_paper(setup):
    proto, h, pmc, out = setup
    a = _answers(pmc)
    build_calibration(h, proto, FakeFetcher(a), out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    note = out / "keys" / f"{order()[0]}.T1.notes.json"
    note.write_text("{}", encoding="utf-8")
    build_calibration(h, proto, FakeFetcher(a), out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    assert note.read_text(encoding="utf-8") == "{}"
def test_a_run_that_drops_a_notes_paper_refuses_and_deletes_nothing(setup):
    proto, h, pmc, out = setup
    a = _answers(pmc)
    build_calibration(h, proto, FakeFetcher(a), out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    second = order()[1]
    note = out / "keys" / f"{second}.T1.notes.json"
    note.write_text("{}", encoding="utf-8")
    before = sorted(p.name for p in (out / "keys").glob("*.json"))
    with pytest.raises(ValueError, match=f"{second}.T1.notes.json") as e:
        build_calibration(h, proto, FakeFetcher(a), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert str(out) not in str(e.value)
    assert sorted(p.name for p in (out / "keys").glob("*.json")) == before

# ---- final fix wave: every key table left out is counted by reason
_NUM_TABLE = '<table><tbody><tr><td>Age</td><td>0.12</td></tr></tbody></table>'
_OASIS_TABLE = ('<oasis:table xmlns:oasis="http://www.niso.org/standards/z39-96/ns/oasis-exchange/table"><oasis:tgroup cols="2">'
                '<oasis:tbody><oasis:row><oasis:entry>Age</oasis:entry><oasis:entry>0.12</oasis:entry></oasis:row></oasis:tbody>'
                '</oasis:tgroup></oasis:table>')
def _wrap(label, inner):
    return f'<table-wrap><label>{label}</label><caption><title>T</title></caption>{inner}</table-wrap>'
def _with_tables(*wraps):
    from tests.calib.test_keys import JATS
    xml = JATS.split(b"<body>")[0] + b"<body>" + "".join(wraps).encode("utf-8") + b"</body></article>"
    return (b'<?xml version="1.0" encoding="UTF-8"?><OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record>'
            b'<metadata>' + xml.split(b"?>", 1)[1] + b'</metadata></record></GetRecord></OAI-PMH>')
def _answers_with(pmc, body):
    return {**pmc, **{oai_url(f"PMC10{p[1:]}"): oai(body) for p in order()},
            **{f"https://example.org/pdf/{p}.pdf": PDF(p) for p in order()}}
def test_every_key_table_left_out_is_counted_by_reason(setup, tmp_path):
    proto, h, pmc, out = setup
    body = _with_tables(
        _wrap("Table 1", _NUM_TABLE), _wrap("TABLE 2", _NUM_TABLE), _wrap("Table III", _NUM_TABLE),
        _wrap("Supplementary Table 4", _NUM_TABLE),                                  # a label the cut cannot name
        _wrap("Table 5", '<table><tbody><tr><td>Sex</td><td>Yes</td></tr></tbody></table>'),   # no numbers
        _wrap("Table 6", _OASIS_TABLE), _wrap("Table 7", _NUM_TABLE + _NUM_TABLE),   # CALS; more than one table
        _wrap("Table 1", _NUM_TABLE))                                                 # a second Table 1
    s = build_calibration(h, proto, FakeFetcher(_answers_with(pmc, body)), out, papers=1, max_list_requests=5,
                          max_requests=20, now=NOW)
    first = order()[0]
    assert s.key_tables == 3 and sorted(p.name for p in (out / "keys").glob("*.json")) == [
        f"{first}.T1.json", f"{first}.T2.json", f"{first}.TIII.json"]
    want = {"duplicate_label": 1, "label_not_read": 1, "more_than_one_table": 1, "no_numbers": 1, "oasis": 1}
    assert s.key_losses == want
    assert json.loads((out / "pmc.json").read_text(encoding="utf-8"))["key_losses"] == want
def test_a_label_the_caption_finder_reads_is_read_by_the_key(setup):
    proto, h, pmc, out = setup
    body = _with_tables(_wrap("TABLE 1.", _NUM_TABLE), _wrap("Table IV", _NUM_TABLE), _wrap("Table A2", _NUM_TABLE),
                        _wrap("table 3", _NUM_TABLE))
    s = build_calibration(h, proto, FakeFetcher(_answers_with(pmc, body)), out, papers=1, max_list_requests=5,
                          max_requests=20, now=NOW)
    first = order()[0]
    assert sorted(p.name for p in (out / "keys").glob("*.json")) == [f"{first}.T1.json", f"{first}.TA2.json", f"{first}.TIV.json"]
    assert s.key_losses == {"label_not_read": 1}                                     # lower case "table" is not a caption
def test_a_rebuild_into_a_folder_whose_papers_are_on_the_approved_list_is_refused(setup, tmp_path):
    proto, h, pmc, out = setup
    answers = _answers(pmc)
    build_calibration(h, proto, FakeFetcher(answers), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    first = order()[0]
    before = {p.name: p.read_bytes() for p in (out / "keys").glob("*.json")}
    assert before
    listed = ('[calibration]\nstatus = "APPROVED"\nseed = "table-check-calibration-1"\n\n'
              f'[[papers]]\npaper_id = "{first}"\ndoi = "10.9999/x"\npmcid = "PMC10{first[1:]}"\n'
              'key_source = "pmc-oai"\nwithdrawn = false\n')
    approved, _ = pinned(tmp_path / "p2", listed, approved=True)
    with pytest.raises(ValueError, match="new folder") as e:
        build_calibration(h, approved, FakeFetcher(answers), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    assert str(out) not in str(e.value) and "\n" not in str(e.value)
    assert {p.name: p.read_bytes() for p in (out / "keys").glob("*.json")} == before
    s = build_calibration(h, approved, FakeFetcher(answers), tmp_path / "fresh", papers=1, max_list_requests=5,
                          max_requests=20, now=NOW)                                   # a new folder is fine
    assert s.carried == 1 and s.accepted == 1
def test_a_rebuild_under_a_draft_list_is_still_allowed(setup):
    proto, h, pmc, out = setup
    answers = _answers(pmc)
    build_calibration(h, proto, FakeFetcher(answers), out, papers=1, max_list_requests=5, max_requests=20, now=NOW)
    s = build_calibration(h, proto, FakeFetcher(answers), out, papers=2, max_list_requests=5, max_requests=20, now=NOW)
    assert s.accepted == 2

# ---- calibration-rekey: the keys of the accepted papers again, from the stored records, with no requests
def _built(setup, papers=2):
    proto, h, pmc, out = setup
    build_calibration(h, proto, FakeFetcher(_answers(pmc)), out, papers=papers, max_list_requests=5, max_requests=20, now=NOW)
    return out
def _files(out):
    return {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file() and p.name != "run.lock"}
def test_rekey_restores_adds_and_removes_keys_and_touches_nothing_else(setup):
    from table_check.calib.build import rekey_calibration
    out = _built(setup)
    first, second = order()[:2]
    keys = out / "keys"
    (keys / f"{first}.T1.notes.json").write_text("{}", encoding="utf-8")
    good = (keys / f"{first}.T1.json").read_bytes()
    (keys / f"{first}.T1.json").write_text("{}", encoding="utf-8")
    (keys / f"{second}.T2.json").unlink()
    (keys / f"{first}.T9.json").write_text("{}", encoding="utf-8")
    before = _files(out)
    s = rekey_calibration(out, now=NOW)
    after = _files(out)
    assert after["keys/" + f"{first}.T1.json"] == good and f"keys/{second}.T2.json" in after
    assert f"keys/{first}.T9.json" not in after
    assert (s.papers, s.key_tables) == (2, 4)
    assert (s.changed, s.added, s.removed) == ([f"{first}.T1"], [f"{second}.T2"], [f"{first}.T9"])
    for name in ("papers.jsonl", "rejections.jsonl", "calibration-draft.toml", "pmc.json", f"keys/{first}.T1.notes.json"):
        assert after[name] == before[name]
    assert {k: v for k, v in after.items() if k.startswith(("keys/raw/", "downloads/", "pdf/"))} == {
        k: v for k, v in before.items() if k.startswith(("keys/raw/", "downloads/", "pdf/"))}
    record = json.loads((out / "rekey.json").read_text(encoding="utf-8"))
    assert record["papers"] == 2 and record["key_tables"] == 4 and record["key_losses"] == {"oasis": 2}
    assert (record["changed"], record["added"], record["removed"]) == ([f"{first}.T1"], [f"{second}.T2"], [f"{first}.T9"])
    assert "updated_utc" in record and not (keys / "rekey.json").exists() and str(out) not in json.dumps(record)
    again = rekey_calibration(out, now=NOW)
    assert (again.changed, again.added, again.removed) == ([], [], [])
    assert {k: v for k, v in _files(out).items() if k != "rekey.json"} == {k: v for k, v in after.items() if k != "rekey.json"}
def test_rekey_makes_no_request(setup, monkeypatch):
    import socket
    from table_check.calib.build import rekey_calibration
    out = _built(setup)
    def refuse(*a, **k):
        raise RuntimeError("a network connection was opened")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    assert rekey_calibration(out, now=NOW).papers == 2
def test_rekey_refuses_a_notes_key_it_would_not_keep_and_writes_nothing(setup, monkeypatch):
    from table_check.calib import build
    out = _built(setup)
    first = order()[0]
    (out / "keys" / f"{first}.T2.notes.json").write_text("{}", encoding="utf-8")
    (out / "keys" / f"{first}.T1.json").write_text("{}", encoding="utf-8")
    real = build._key_tables
    monkeypatch.setattr(build, "_key_tables", lambda *a: real(*a)[:1] if a[1] == first else real(*a))
    before = _files(out)
    with pytest.raises(ValueError, match=f"{first}.T2.notes.json.*left as it was") as e:
        build.rekey_calibration(out, now=NOW)
    assert str(out) not in str(e.value) and _files(out) == before
def test_rekey_refuses_a_paper_with_no_table_now(setup, monkeypatch):
    from table_check.calib import build
    out = _built(setup)
    (out / "keys" / f"{order()[1]}.T1.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(build, "key_tokens", lambda t: [])
    before = _files(out)
    with pytest.raises(ValueError, match="no table.*left as it was"):
        build.rekey_calibration(out, now=NOW)
    assert _files(out) == before and not (out / "rekey.json").exists()
def test_rekey_refuses_a_stored_xml_changed_after_it_was_fetched(setup):
    from table_check.calib.build import rekey_calibration
    out = _built(setup)
    (out / "keys" / "raw" / f"{order()[1]}.xml").write_bytes(WRAPPED + b" ")
    before = _files(out)
    with pytest.raises(ValueError, match="keys/raw/.*left as it was"):
        rekey_calibration(out, now=NOW)
    assert _files(out) == before
def test_rekey_refuses_a_folder_with_no_accepted_paper(setup):
    from table_check.calib.build import rekey_calibration
    out = _built(setup)
    (out / "papers.jsonl").write_text("", encoding="utf-8")
    before = _files(out)
    with pytest.raises(ValueError, match="no accepted paper.*left as it was"):
        rekey_calibration(out, now=NOW)
    assert _files(out) == before
def test_rekey_refuses_while_another_run_holds_the_folder(setup):
    from table_check import batch
    from table_check.calib.build import rekey_calibration
    out = _built(setup)
    lock = batch._take_lock(out)
    try:
        before = _files(out)
        with pytest.raises(batch.RunInProgress):
            rekey_calibration(out, now=NOW)
        assert _files(out) == before
    finally:
        lock.close()

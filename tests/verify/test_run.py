# tests/verify/test_run.py
import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from table_check.batch import InputChanged, run_batch
from table_check.card import FORBIDDEN, TIER2_CANDIDATE_LINE
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.evidence import Ledger, audit_evidence, verify_bundle
from table_check.llm.budget import Budget
from table_check.llm.client import FakeClient, Reply
from table_check.llm.ledger import CallLedger
from table_check.llm.models import VerifyModels
from table_check.llm.prices import Usage
from table_check.model import Cell, Role, Table, TableNotes, save_table
from table_check.protocol import (FrozenProtocol, ProtocolNotPosted, freeze_protocol, record_public_posting,
                                  require_frozen_protocol)
from table_check.reading.prompts import SYSTEM_IMAGE
from table_check.reading.reply import table_to_reply
from table_check.verify.corrections import CROSSREF_WORKS
from table_check.verify.prompts import SYSTEM_INNOCENT
from table_check.verify.run import KIND_WORDS, VerifyStopped, verify_run
from tests.reading.pdfmaker import corpus_with, make_pdf
from tests.reading.test_paper import needs_pdf

pytestmark = needs_pdf

SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"
M = VerifyModels(OPUS, "medium", "adaptive", 32000, SONNET, OPUS, "high", "adaptive", 8000, 200000)
U = Usage(1000, 100, 0, 0)
NOW = dt.datetime(2026, 12, 15, 9, 30, tzinfo=dt.timezone.utc)
DOI = "10.9999/w1"
NOTE = "Standard errors in parentheses. * p < .05, ** p < .01"
CLEAN = [(n, "0.25**", "(0.05)") for n in ("Age", "Income", "Female", "Married", "Urban", "Employed")]
HYP = "We test the hypothesis that x raises y"
ONE_TAILED = "All tests are one-tailed."
PAPER = [(72, 72, HYP + ".", 10, 0), (72, 90, ONE_TAILED, 10, 0), (72, 108, "Ages were coded in years.", 10, 0)]
MODELS_TOML = """[models]
reader_image = "claude-sonnet-5-5"
reader_text = "claude-sonnet-5-5"
reader_effort = "medium"
reader_thinking = "adaptive"
reader_max_tokens = 32000
reread = "claude-opus-5-5"
reread_effort = "medium"
reread_thinking = "adaptive"
reread_max_tokens = 32000
innocent_first = "claude-sonnet-5-5"
innocent_second = "claude-opus-5-5"
innocent_effort = "high"
innocent_thinking = "adaptive"
innocent_max_tokens = 8000
paper_max_chars = 200000
"""
NONE_FOUND = ("Read of the paper's text up to its references: no stated reason found under which these numbers can be right "
              "(claude-sonnet-5-5 and claude-opus-5-5).")


def table(tid, rows):
    """A transcript whose parenthesised cells are left as printed (role paren): the run resolves them."""
    cells = []
    for r, coef, se in rows:
        cells += [Cell(r, "M1", Role.COEF, coef), Cell(r, "M1", Role.PAREN, se)]
    return Table("W1", tid, "regression", tuple(cells),
                 TableNotes(quote=NOTE, parens_hold="se", star_legend={"*": .05, "**": .01}, tails=2,
                            coef_scale="linear"), ())


ONE = table("T1", [("x", "0.01**", "(0.02)")] + CLEAN)                                # one flag
TWO = table("T2", [("x", "0.01**", "(0.02)"), ("w", "0.02**", "(0.03)")] + CLEAN)     # two flags


def png(tag: str) -> bytes:
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (600).to_bytes(4, "big") + (400).to_bytes(4, "big") + tag.encode()


@dataclass
class Setup:
    tmp: Path
    out: Path
    corpus: Path
    tables: Path
    proto: Path
    rec: Path
    protocol: FrozenProtocol


def build(tmp, specs=(ONE,), posted=True) -> Setup:
    pairs = tmp / "pairs"
    pairs.mkdir(parents=True)
    for t in specs:
        for side in "ab":
            save_table(t, pairs / f"W1.{t.table_id}.{side}.json")
    proto = tmp / "protocol.toml"
    proto.write_text('[protocol]\nstatus = "final"\n[params]\n' + MODELS_TOML, encoding="utf-8")
    rec = tmp / "FROZEN.json"
    freeze_protocol(proto, rec, dt.date(2026, 12, 13))
    if posted:
        record_public_posting(rec, "https://example.org/protocol", dt.date(2026, 12, 14))
    run_batch(pairs, tmp / "out", proto, rec, require_posted=posted)
    corpus_with(tmp / "c", {"W1": make_pdf([{"lines": PAPER}])})
    tables = tmp / "t"
    (tables / "crops").mkdir(parents=True)
    (tables / "regions").mkdir()
    entries = []
    for t in specs:
        pair = f"W1.{t.table_id}"
        data = png(pair)
        (tables / "crops" / f"{pair}.p1.png").write_bytes(data)
        entries.append({"pair_id": pair, "label": t.table_id[1:], "cut": "ok",
                        "parts": [{"png_sha256": hashlib.sha256(data).hexdigest()}]})
    (tables / "regions" / "W1.json").write_text(json.dumps({"paper_id": "W1", "tables": entries}), encoding="utf-8")
    return Setup(tmp, tmp / "out", tmp / "c", tables, proto, rec, require_frozen_protocol(proto, rec))


def crossref(notices=()):
    msg = {"DOI": DOI}
    if notices:
        msg["updated-by"] = list(notices)
    body = json.dumps({"message": msg}).encode()
    return FakeFetcher({CROSSREF_WORKS + DOI: FetchResult(200, "application/json", body, "api.crossref.org")})


def set_record(s: Setup, **kw):
    p = s.corpus / "papers.jsonl"
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line]
    rows = [{**r, **kw} for r in rows]
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def reread_of(t: Table) -> Reply:
    return Reply(json.dumps(table_to_reply(t)), "end_turn", U, OPUS)


def none(model=SONNET, hyp=None) -> Reply:
    return Reply(json.dumps({"explanation_found": False, "kind": "other", "words": None, "note_field": "none",
                             "note_value": None, "hypothesis_words": hyp}), "end_turn", U, model)


def found(words, kind="other", model=SONNET, field="none", value=None) -> Reply:
    return Reply(json.dumps({"explanation_found": True, "kind": kind, "words": words, "note_field": field,
                             "note_value": value, "hypothesis_words": None}), "end_turn", U, model)


BAD = Reply("this is not json", "end_turn", U, OPUS)


def go(s: Setup, client, fetcher=None, budget=10**12, dry_run=False, past_pause=False):
    return verify_run(s.out, s.corpus, s.tables, client, fetcher or crossref(), M, Budget(budget, past_pause),
                      lambda: NOW, dry_run, protocol=s.protocol)


def flag_ids(s: Setup, pair="W1.T1"):
    return [f["flag_id"] for f in json.loads((s.out / "outcomes" / f"{pair}.json").read_text(encoding="utf-8"))["flags"]]


def record(s: Setup, fid):
    return json.loads((s.out / "verification" / f"{fid}.json").read_text(encoding="utf-8"))


def card(s: Setup, fid):
    return json.loads((s.out / "verified" / f"{fid}.json").read_text(encoding="utf-8"))


def test_happy_path_reaches_tier_1(tmp_path):
    s = build(tmp_path)
    fc = FakeClient([reread_of(ONE), none(), none(OPUS)])
    summary = go(s, fc)
    [fid] = flag_ids(s)
    assert (summary.flags, summary.verified_before, summary.calls) == (1, 0, 3)
    assert summary.tiers == {"1": 1} and summary.stopped_by == {} and summary.unreadable == {}
    assert [(r.model, r.system) for r in fc.sent] == [(OPUS, SYSTEM_IMAGE), (SONNET, SYSTEM_INNOCENT),
                                                      (OPUS, SYSTEM_INNOCENT)]
    rec = record(s, fid)
    assert rec["tier"] == 1 and rec["stopped_by"] is None
    assert rec["verification"] == {"reread_matches": True, "innocent_explanation_found": False,
                                   "correction_on_record": False, "published_version": True, "hypothesis_quote": None}
    assert rec["reread"]["request_sha256"] and rec["innocent"]["request_sha256"]["first"]
    lines = ["Notices updating the paper on Crossref on 2026-12-15: none found.",
             "The PDF is the published version.",
             "Blind re-read of the table: the flagged cells read the same.",
             NONE_FOUND]
    c = card(s, fid)
    # The flag crosses the line and no hypothesis quote was found: a Tier 2 candidate (loosened rule), so
    # the card says so last; the record's own lines are the checks' lines.
    assert c["tier"] == 1 and c["lines"] == lines + [TIER2_CANDIDATE_LINE] and rec["lines"] == lines
    assert rec["tier2_candidate"] is True and rec["loosened"] == []
    html = (s.out / "verified" / f"{fid}.html").read_text(encoding="utf-8")
    assert all(f"<li>{line}</li>" in html for line in lines[:3])
    raw = sorted(p.name for p in (s.out / "verification" / "raw").iterdir())
    assert raw == sorted(f"{fid}.{step}.1.txt" for step in ("reread", "innocent_first", "innocent_second"))
    led = Ledger(s.out / "ledger.sqlite")
    [v] = led.verifications()
    assert (v.flag_id, v.tier, v.protocol_sha256) == (fid, 1, s.protocol.sha256)
    folder = s.out / "evidence" / f"{fid}.verify"
    assert verify_bundle(folder, v.manifest_sha256)
    assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()) == [
        "manifest.json", "meta.json", "raw/innocent_first.1.txt", "raw/innocent_second.1.txt", "raw/reread.1.txt",
        "record.json"]
    assert audit_evidence(s.out / "evidence", led) == []
    rows = CallLedger.read_rows(s.out / "verification" / "calls.sqlite")
    assert [(r["purpose"], r["pair_id"], r["reader"]) for r in rows] == [
        ("verify_reread", "W1.T1", "r"), ("verify_innocent", fid, "a"), ("verify_innocent", fid, "b")]
    assert summary.spent_nano == sum(r["cost_nano"] for r in rows) > 0
    written = "".join(p.read_text(encoding="utf-8") for p in s.out.rglob("*") if p.suffix in (".json", ".html", ".txt"))
    assert str(tmp_path) not in written


def test_tier_2_needs_a_quoted_hypothesis_and_the_line(tmp_path):
    s = build(tmp_path)
    go(s, FakeClient([reread_of(ONE), none(), none(OPUS, hyp=HYP)]))
    [fid] = flag_ids(s)
    c = card(s, fid)
    assert c["tier"] == 2 and record(s, fid)["verification"]["hypothesis_quote"] == HYP
    assert c["lines"][-1] == f"Hypothesis tested, in the paper's words: “{HYP}”."
    # A hypothesis the paper does not hold is dropped: tier 1 and no such line.
    t = build(tmp_path / "again")
    go(t, FakeClient([reread_of(ONE), none(), none(OPUS, hyp="We test whether the moon is cheese")]))
    c = card(t, fid)
    assert c["tier"] == 1 and not any(line.startswith("Hypothesis") for line in c["lines"])


def test_a_correction_stops_before_any_call(tmp_path):
    s = build(tmp_path)
    fc = FakeClient([])
    notice = {"DOI": "10.9999/w1.corr", "type": "correction", "source": "publisher",
              "updated": {"date-time": "2020-01-02T00:00:00Z"}}
    summary = go(s, fc, crossref([notice]))
    [fid] = flag_ids(s)
    assert fc.sent == [] and summary.calls == 0
    assert summary.stopped_by == {"corrections": 1} and summary.tiers == {"none": 1}
    rec = record(s, fid)
    assert rec["tier"] is None and rec["reread"] is None and rec["innocent"] is None
    assert rec["verification"]["correction_on_record"] is True and rec["verification"]["reread_matches"] is None
    assert card(s, fid)["lines"] == ["Notices updating the paper on Crossref on 2026-12-15: 1 found (correction).",
                                     "The PDF is the published version.", "Blind re-read not completed.",
                                     "Read of the paper's text up to its references not completed."]
    assert Ledger(s.out / "ledger.sqlite").verifications()[0].tier is None


def test_an_accepted_manuscript_stops_before_any_call(tmp_path):
    s = build(tmp_path)
    set_record(s, version="acceptedVersion")
    fc = FakeClient([])
    summary = go(s, fc)
    [fid] = flag_ids(s)
    assert fc.sent == [] and summary.stopped_by == {"corrections": 1}
    assert card(s, fid)["lines"][:2] == ["Notices updating the paper on Crossref on 2026-12-15: none found.",
                                         "The PDF is the accepted manuscript, not the published version."]
    assert record(s, fid)["verification"]["published_version"] is False


def test_unknown_lookup_leaves_the_flag_without_a_tier_and_never_says_none(tmp_path):
    s = build(tmp_path)
    fc = FakeClient([])
    go(s, fc, FakeFetcher({}))
    [fid] = flag_ids(s)
    lines = card(s, fid)["lines"]
    assert fc.sent == [] and lines[0] == "Corrections lookup not completed: lookup failed: not_scripted."
    assert not any("none found" in line for line in lines)


def test_one_reread_per_table_and_each_flag_judged_on_its_cells(tmp_path):
    s = build(tmp_path, (TWO,))
    other = table("T2", [("x", "0.01**", "(0.02)"), ("w", "0.03**", "(0.03)")] + CLEAN)   # w reads otherwise
    fc = FakeClient([reread_of(other), none(), none(OPUS)])
    summary = go(s, fc)
    assert sum(r.system == SYSTEM_IMAGE for r in fc.sent) == 1 and len(fc.sent) == 3
    by_row = {record(s, fid)["verification"]["reread_matches"]: fid for fid in flag_ids(s, "W1.T2")}
    assert set(by_row) == {True, False}
    assert record(s, by_row[True])["tier"] == 1
    lost = record(s, by_row[False])
    assert lost["tier"] is None and lost["stopped_by"] == "reread" and lost["innocent"] is None
    assert "Blind re-read of the table: cell w / M1 reads 0.03** in the re-read." in card(s, by_row[False])["lines"]
    assert summary.stopped_by == {"reread": 1} and summary.tiers == {"1": 1, "none": 1}
    # Each flag's bundle holds the table's one re-read reply.
    for fid in by_row.values():
        assert (s.out / "evidence" / f"{fid}.verify" / "raw" / "reread.1.txt").is_file()


def test_an_explanation_stops_the_flag(tmp_path):
    s = build(tmp_path)
    # t = 0.5: one-tailed tests do not earn two stars, so code rejects that reason (Sonnet); a statement
    # that the tests were bootstrapped takes the table out of the stars check, so code clears it (Opus).
    summary = go(s, FakeClient([reread_of(ONE), found(ONE_TAILED, "one_tailed_tests", SONNET, "tails", "1"),
                                found(ONE_TAILED, "other", OPUS, "inference", "bootstrap")]))
    [fid] = flag_ids(s)
    rec = record(s, fid)
    assert rec["tier"] is None and rec["verification"]["innocent_explanation_found"] is True
    assert summary.stopped_by == {"innocent": 1}
    assert rec["innocent"]["record"]["first"]["verdict"] == "rejected by code"
    assert rec["innocent"]["record"]["second"]["verdict"] == "cleared by code"
    lines = card(s, fid)["lines"]
    assert lines[-3].endswith(f"in the paper's words: “{ONE_TAILED}”.")
    assert lines[-2] == "Code set the note inference to bootstrap and recomputed the table: no such flag remains."
    assert lines[-1].startswith(f"A reason given by {SONNET} (that the tests are one-tailed) did not count: "
                                "with the note tails set to 1")
    # Words the paper does not hold still stop the flag, and the card says they were not found.
    t = build(tmp_path / "again")
    go(t, FakeClient([reread_of(ONE), found("Tests were one-tailed throughout.", "one_tailed_tests", SONNET,
                                            "inference", "bootstrap")]))
    assert record(t, fid)["tier"] is None
    assert card(t, fid)["lines"][-2] == ("Read of the paper's text up to its references: the reader reported that the tests "
                                         "are one-tailed, quoting words not found in the text read: “Tests were one-tailed throughout.”.")
    # A reason of a kind no note expresses, given with no note, counts untested.
    u = build(tmp_path / "untested")
    go(u, FakeClient([reread_of(ONE), found("The values were truncated.", "rounding_or_truncation")]))
    assert record(u, fid)["tier"] is None
    assert card(u, fid)["lines"][-1] == ("No table note expresses this reason, so code could not test it; "
                                         "it counts, the paper's way.")


def test_an_explanation_code_rejects_does_not_stop_the_flag(tmp_path):
    """Review: weights do not touch the stars check, so a reason that names them leaves the flag
    standing, and an explanation of a testable kind with no note does not count."""
    s = build(tmp_path)
    go(s, FakeClient([reread_of(ONE), found("Estimates are weighted.", "weights", SONNET, "weighted", "true"),
                      found("Some answers were missing.", "missing_data_or_subsample", OPUS)]))
    [fid] = flag_ids(s)
    rec = record(s, fid)
    assert rec["verification"]["innocent_explanation_found"] is False and rec["tier"] == 1
    assert rec["innocent"]["record"]["first"]["verdict"] == "rejected by code"
    assert rec["innocent"]["record"]["second"]["verdict"] == "not specific enough"
    lines = card(s, fid)["lines"]
    assert any(line.endswith(f"no stated reason that counts was found under which these numbers can be right "
                             f"({SONNET} and {OPUS}).") for line in lines)
    assert any(line.startswith(f"A reason given by {SONNET}") and "weighted set to true" in line for line in lines)
    assert any(line.startswith(f"A reason given by {OPUS}") and "named no note" in line for line in lines)


def test_sonnet_explains_so_opus_is_not_called(tmp_path):
    s = build(tmp_path)
    fc = FakeClient([reread_of(ONE), found(ONE_TAILED, "other", SONNET, "inference", "bootstrap")])
    summary = go(s, fc)
    assert [r.model for r in fc.sent] == [OPUS, SONNET] and summary.calls == 2
    [fid] = flag_ids(s)
    assert record(s, fid)["innocent"]["record"]["second"] is None


def test_unreadable_replies_leave_fields_unknown(tmp_path):
    s = build(tmp_path)
    fc = FakeClient([BAD, BAD])
    summary = go(s, fc)
    [fid] = flag_ids(s)
    rec = record(s, fid)
    assert len(fc.sent) == 2 and rec["verification"]["reread_matches"] is None and rec["stopped_by"] == "reread"
    assert [a["reason"] for a in rec["reread"]["attempts"]] == ["not valid JSON", "not valid JSON"]
    assert card(s, fid)["lines"][2] == "Blind re-read not completed." and summary.tiers == {"none": 1}
    # The innocent read unreadable twice, the second read finding nothing: unknown, not "none found".
    t = build(tmp_path / "again")
    fc = FakeClient([reread_of(ONE), BAD, BAD, none(OPUS)])
    go(t, fc)
    rec = record(t, fid)
    assert len(fc.sent) == 4 and rec["verification"]["innocent_explanation_found"] is None and rec["tier"] is None
    assert card(t, fid)["lines"][-1] == "Read of the paper's text up to its references not completed."


def test_a_missing_crop_or_paper_leaves_the_step_unknown(tmp_path):
    s = build(tmp_path)
    (s.tables / "crops" / "W1.T1.p1.png").unlink()
    fc = FakeClient([])
    go(s, fc)
    [fid] = flag_ids(s)
    rec = record(s, fid)
    assert fc.sent == [] and rec["verification"]["reread_matches"] is None
    assert rec["reread"]["reason"] == "no crop on disk"
    t = build(tmp_path / "again")
    (t.corpus / "papers.jsonl").write_text("", encoding="utf-8")       # the paper is not in the corpus
    go(t, FakeClient([]))
    assert card(t, fid)["lines"][:2] == ["Corrections lookup not completed: the paper is not in the corpus.",
                                         "The PDF's version is not recorded."]


def test_dry_run_calls_nothing_and_writes_nothing(tmp_path):
    s = build(tmp_path)
    before = sorted((p.relative_to(s.tmp).as_posix(), p.stat().st_mtime_ns) for p in s.tmp.rglob("*"))
    fc, fetcher = FakeClient([]), FakeFetcher({})
    summary = go(s, fc, fetcher, dry_run=True)
    assert fc.sent == [] and fetcher.requested == [] and summary.flags == 1 and summary.calls == 0
    assert sorted((p.relative_to(s.tmp).as_posix(), p.stat().st_mtime_ns) for p in s.tmp.rglob("*")) == before


def _command(s: Setup, *extra):
    return ["verify", str(s.out), str(s.corpus), str(s.tables), "--protocol", str(s.proto), "--record", str(s.rec),
            *extra]


def test_budget_stop_exits_3(tmp_path, monkeypatch, capsys):
    from table_check.__main__ import main
    from table_check.corpus import fetch
    from table_check.llm import client as llm_client
    s = build(tmp_path)
    fc = FakeClient([reread_of(ONE)])
    monkeypatch.setattr(llm_client, "make_client", lambda: fc)
    monkeypatch.setattr(fetch, "make_fetcher", lambda: crossref())
    assert main(_command(s, "--budget", "0.000001")) == 3
    assert fc.sent == [] and "budget" in capsys.readouterr().out
    assert not list((s.out / "verification").glob("*.json"))
    with pytest.raises(VerifyStopped) as e:
        go(s, FakeClient([]), budget=1000)
    assert e.value.why == "budget" and e.value.summary.flags == 1
    assert main(_command(s, "--budget", "1000", "--dry-run")) == 0     # a dry run calls nothing, so it is not stopped


def test_verify_resumes_and_refuses_changed_inputs(tmp_path):
    s = build(tmp_path, (TWO,))
    a, b = flag_ids(s, "W1.T2")
    # The first run stops (an error from the client) during b's second read.
    fc = FakeClient([reread_of(TWO), none(), none(OPUS), none()])
    with pytest.raises(VerifyStopped) as e:
        go(s, fc)
    assert e.value.why == "error" and len(fc.sent) == 5
    assert (s.out / "verification" / f"{a}.json").exists() and not (s.out / "verification" / f"{b}.json").exists()
    kept = (s.out / "verification" / f"{a}.json").read_bytes()
    # The second run makes only the call not yet made, and overwrites nothing.
    fc = FakeClient([none(OPUS)])
    summary = go(s, fc)
    assert [r.model for r in fc.sent] == [OPUS] and summary.calls == 1 and summary.verified_before == 1
    assert (s.out / "verification" / f"{a}.json").read_bytes() == kept
    assert summary.tiers == {"1": 2}
    # A third run has nothing to do.
    fc = FakeClient([])
    again = go(s, fc)
    assert fc.sent == [] and again.verified_before == 2 and again.tiers == {"1": 2}
    assert len(Ledger(s.out / "ledger.sqlite").verifications()) == 2
    # An outcome file changed under a record stops the command, naming the flag.
    p = s.out / "outcomes" / "W1.T2.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["problems"] = ["edited"]
    p.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(InputChanged, match=a):
        go(s, FakeClient([]))


def test_verify_refuses_without_a_posted_protocol(tmp_path, monkeypatch, capsys):
    from table_check.__main__ import main
    from table_check.corpus import fetch
    from table_check.llm import client as llm_client
    s = build(tmp_path, posted=False)
    fc = FakeClient([])
    monkeypatch.setattr(llm_client, "make_client", lambda: fc)
    monkeypatch.setattr(fetch, "make_fetcher", lambda: crossref())
    assert main(_command(s, "--budget", "5")) == 2
    assert "posted" in capsys.readouterr().err
    with pytest.raises(ProtocolNotPosted):
        go(s, fc)
    assert fc.sent == [] and not (s.out / "verification").exists()


def test_card_lines_hold_no_forbidden_stem(tmp_path):
    lines = list(KIND_WORDS.values())
    s = build(tmp_path)
    go(s, FakeClient([reread_of(ONE), none(), none(OPUS, hyp=HYP)]))
    [fid] = flag_ids(s)
    lines += card(s, fid)["lines"]
    t = build(tmp_path / "b")
    set_record(t, version="submittedVersion")
    go(t, FakeClient([]), FakeFetcher({}))
    lines += card(t, fid)["lines"]
    u = build(tmp_path / "c")
    go(u, FakeClient([BAD, BAD]))
    lines += card(u, fid)["lines"]
    text = " ".join(lines).lower()
    assert not any(stem in text for stem in FORBIDDEN)


def test_a_cut_text_is_named_on_the_card_and_in_the_record(tmp_path):
    from dataclasses import replace
    from table_check.verify.paper_text import paper_text_cut
    s = build(tmp_path)
    full, cut = paper_text_cut(s.corpus, "W1", 200000)
    assert not cut and full.endswith("Ages were coded in years.")
    [fid] = flag_ids(s)
    go(s, FakeClient([reread_of(ONE), none(), none(OPUS)]))
    rec = record(s, fid)
    assert rec["innocent"]["paper_text_cut"] is False and rec["innocent"]["paper_text_chars"] == len(full)
    assert card(s, fid)["lines"][-2:] == [NONE_FOUND, TIER2_CANDIDATE_LINE]
    t = build(tmp_path / "again")
    short, cut = paper_text_cut(t.corpus, "W1", 60)
    assert cut and len(short) <= 60
    verify_run(t.out, t.corpus, t.tables, FakeClient([reread_of(ONE), none(), none(OPUS)]), crossref(),
               replace(M, paper_max_chars=60), Budget(10**12), lambda: NOW, protocol=t.protocol)
    rec = record(t, fid)
    assert rec["innocent"]["paper_text_cut"] is True and rec["innocent"]["paper_text_chars"] == len(short)
    assert card(t, fid)["lines"][-2] == (
        f"Read of the paper's text up to its references (cut after the first {len(short)} characters of the text sent): "
        "no stated reason found "
        "under which these numbers can be right (claude-sonnet-5-5 and claude-opus-5-5).")


def test_pause_exits_4(tmp_path, monkeypatch):
    from table_check.__main__ import main
    from table_check.corpus import fetch
    from table_check.llm import client as llm_client
    from table_check.verify import run as vrun
    s = build(tmp_path)
    monkeypatch.setattr(llm_client, "make_client", lambda: FakeClient([]))
    monkeypatch.setattr(fetch, "make_fetcher", lambda: crossref())
    def paused(*a, **k):
        e = vrun.VerifyStopped("pause", "paused at 80% of the budget")
        e.summary = vrun.VerifySummary(1, 0, {}, {}, 0, 0, {})
        raise e
    monkeypatch.setattr(vrun, "verify_run", paused)
    assert main(_command(s, "--budget", "5")) == 4


def test_the_lock_is_taken_before_the_records_are_read(tmp_path):
    import sqlite3
    from table_check.batch import RunInProgress
    s = build(tmp_path)
    go(s, FakeClient([reread_of(ONE), none(), none(OPUS)]))
    p = s.out / "outcomes" / "W1.T1.json"
    p.write_text(p.read_text(encoding="utf-8") + " ", encoding="utf-8")      # a changed outcome under a record
    other = sqlite3.connect(s.out / "run.lock", timeout=0, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(RunInProgress):
            go(s, FakeClient([]))
    finally:
        other.close()
    with pytest.raises(InputChanged):
        go(s, FakeClient([]))


@pytest.mark.parametrize("edit", ["model", "corrupt"])
def test_a_kept_reply_of_another_model_or_unreadable_is_refused(tmp_path, edit):
    from table_check.evidence import EvidenceMismatch
    s = build(tmp_path)
    [fid] = flag_ids(s)
    with pytest.raises(VerifyStopped):
        go(s, FakeClient([reread_of(ONE), none()]))                       # stops at the second read
    raw = s.out / "verification" / "raw" / f"{fid}.innocent_first.1.txt"
    if edit == "model":
        d = json.loads(raw.read_text(encoding="utf-8")); d["model"] = OPUS
        raw.write_text(json.dumps(d), encoding="utf-8")
    else:
        raw.write_text("{not json", encoding="utf-8")
    fc = FakeClient([none(OPUS)])
    with pytest.raises(EvidenceMismatch, match=fid):
        go(s, fc)
    assert fc.sent == []


def test_verify_writes_the_paper_page(tmp_path):
    s = build(tmp_path)
    go(s, FakeClient([reread_of(ONE), none(), none(OPUS)]))
    page = json.loads((s.out / "papers" / "W1.json").read_text(encoding="utf-8"))
    assert [t["table_id"] for t in page["tables"]] == ["W1.T1"]
    [fid] = flag_ids(s)
    assert page["tables"][0]["flags"] == [{"flag_id": fid, "tier": "1"}]


def test_retracted_with_a_failed_lookup_keeps_the_reason_on_the_card(tmp_path):
    # M3: OpenAlex's retraction mark stops the flag; the lookup's failure is still said.
    s = build(tmp_path)
    set_record(s, is_retracted=True)
    fc = FakeClient([])
    go(s, fc, FakeFetcher({}))
    [fid] = flag_ids(s)
    rec = record(s, fid)
    assert fc.sent == [] and rec["verification"]["correction_on_record"] is True
    lines = card(s, fid)["lines"]
    assert lines[:2] == ["OpenAlex marks the paper as retracted.",
                         "Corrections lookup not completed: lookup failed: not_scripted."]
    assert not any("none found" in line for line in lines)


def _planned_worst(s: Setup, specs=(ONE,)) -> int:
    """Each pending table's re-read and each pending flag's two innocent reads, built here, priced at
    both attempts with run's own bound and worst-case helpers."""
    from table_check.gate import agree
    from table_check.verify.innocent import flag_block, innocent_request
    from table_check.verify.paper_text import paper_text_cut
    from table_check.verify.reread import reread_request
    from table_check.verify.run import _bound_and_worst, _collect, _crops
    items, _ = _collect(s.out)
    paper = paper_text_cut(s.corpus, "W1", M.paper_max_chars)[0]
    total = 0
    for t in specs:
        parts, _ = _crops(s.tables, "W1", t.table_id)
        total += 2 * _bound_and_worst(reread_request(parts, M))[1]
        agreed = agree(t, t).table
        for it in items:
            if it.flag.table_id == t.table_id:
                block = flag_block(it.flag, agreed)
                for model in (SONNET, OPUS):
                    total += 2 * _bound_and_worst(innocent_request(paper, block, model, M))[1]
    return total


def test_dry_run_prices_the_planned_calls(tmp_path, capsys):
    # I4: an upper bound: corrections assumed to pass, every re-read and both innocent reads planned.
    from table_check.__main__ import main
    s = build(tmp_path, (ONE, TWO))
    fc, fetcher = FakeClient([]), FakeFetcher({})
    summary = go(s, fc, fetcher, dry_run=True)
    assert fc.sent == [] and fetcher.requested == []
    assert summary.planned_calls == 2 + 3 * 2
    assert summary.worst_case_nano == _planned_worst(s, (ONE, TWO)) > 0
    assert main(_command(s, "--budget", "1000", "--dry-run")) == 0
    out = capsys.readouterr().out
    assert "calls planned: 8" in out and "budget covers the worst case: yes" in out and "worst case: $" in out
    assert main(_command(s, "--budget", "0.000001", "--dry-run")) == 0
    assert "budget covers the worst case: no" in capsys.readouterr().out
    assert not (s.out / "verification").exists()


def test_dry_run_after_a_run_plans_nothing(tmp_path):
    s = build(tmp_path)
    go(s, FakeClient([reread_of(ONE), none(), none(OPUS)]))
    after = go(s, FakeClient([]), FakeFetcher({}), dry_run=True)
    assert after.planned_calls == 0 and after.worst_case_nano == 0 and after.spent_nano > 0

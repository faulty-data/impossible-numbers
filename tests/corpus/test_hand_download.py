# tests/corpus/test_hand_download.py: the sample download with hand hosts, and a host that keeps refusing
import datetime as dt, hashlib, json
from types import SimpleNamespace
import pytest
from table_check.corpus import run
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.corpus.harvest import harvest
from table_check.corpus.run import download_sample, load_record, verify_corpus
from table_check.corpus.sample import CorpusChanged, draw_sample
from table_check.protocol import freeze_protocol
from tests.corpus.fixtures import scripted_harvest, work, write_protocol
NOW = lambda: dt.datetime(2026, 12, 14, 8, 0, tzinfo=dt.timezone.utc)
CC_BY = "This article is licensed under a Creative Commons Attribution 4.0 International License."
SKIPPED = ("hand_pending", "hand_host", "host_refused")
OLD_MARKER_KEYS = {"paper_id", "url", "retrieved_utc", "outcome", "http_status", "content_type", "final_host",
                   "bytes", "sha256", "file"}
GOLDEN_PAPERS_SHA = "178e950e02a8b87a8bbaa8249e93efcd586d75184dc4b568be712c4fd1d90f3c"   # papers.jsonl before Task 64


def build(tmp_path, monkeypatch, pattern, hand_papers=None, size=4, overrides=None, title_of=None):
    """A harvested, drawn sample whose k-th paper in the order sits on host '<pattern[k]>.org' ('h.org' is the hand host)."""
    n = len(pattern)
    p1 = write_protocol(tmp_path / "a", approved=True, sample_size=size)
    o1 = tmp_path / "o1"
    harvest(p1, o1, FakeFetcher(scripted_harvest(p1, {"S10": [work(i) for i in range(1, n + 1)]})), now=NOW)
    freeze_protocol(p1, tmp_path / "a" / "FROZEN.json", dt.date(2026, 12, 14))
    draw_sample(o1, p1, tmp_path / "a" / "FROZEN.json", now=NOW)
    order = json.loads((o1 / "sample.json").read_text(encoding="utf-8"))["order"]
    assert len(order) == n
    urls, works = {}, []
    for pos, pid in enumerate(order):
        w = work(int(pid[1:]))
        if title_of:
            w["display_name"] = title_of(pid)
        urls[pid] = (overrides or {}).get(pos) or f"https://{pattern[pos]}.org/pdf/{pid}.pdf"
        w["primary_location"]["pdf_url"] = w["best_oa_location"]["pdf_url"] = urls[pid]
        works.append(w)
    proto = write_protocol(tmp_path / "b", approved=True, sample_size=size)
    if hand_papers is not None:
        with open(proto, "a", encoding="utf-8", newline="\n") as f:
            f.write(f'\n[hand]\nhosts = ["h.org"]\npapers = {hand_papers}\n')
    rec, out = tmp_path / "b" / "FROZEN.json", tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": works})), now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    draw_sample(out, proto, rec, now=NOW)
    assert json.loads((out / "sample.json").read_text(encoding="utf-8"))["order"] == order
    texts = {}
    def fake_text(data):
        t = texts.get(data.decode("ascii").split()[-1], CC_BY)
        if isinstance(t, Exception):
            raise t
        return t
    monkeypatch.setattr(run, "pdf_text", fake_text)
    return SimpleNamespace(proto=proto, rec=rec, out=out, order=order, urls=urls, texts=texts)


def body(pid): return f"%PDF-1.7 {pid}".encode("ascii")
def good(pid): return FetchResult(200, "application/pdf", body(pid), "x.org")
def refuse(): return FetchResult(403, None, b"", "x.org")


def fetcher(b, answers=None):
    """Every paper's URL answers with its PDF, except the listed positions."""
    d = {b.urls[p]: good(p) for p in b.order}
    for pos, r in (answers or {}).items():
        d[b.urls[b.order[pos]]] = r
    return FakeFetcher(d)


def go(b, fake, limit=50):
    return download_sample(b.out, b.proto, b.rec, fake, max_downloads=limit, now=NOW)


def store_marker(b, pos, source="hand", pdf_bytes=None):
    """A marker and PDF as an earlier download (or the hand import) leaves them."""
    pid = b.order[pos]
    data = pdf_bytes if pdf_bytes is not None else body(pid)
    (b.out / "pdf").mkdir(parents=True, exist_ok=True)
    (b.out / "downloads").mkdir(parents=True, exist_ok=True)
    (b.out / "pdf" / f"{pid}.pdf").write_bytes(data)
    m = {"paper_id": pid, "url": None, "retrieved_utc": "2026-12-14T07:00:00Z", "outcome": "ok", "http_status": None,
         "content_type": None, "final_host": None, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
         "file": f"pdf/{pid}.pdf"}
    if source is not None:
        m["source"] = source
    (b.out / "downloads" / f"{pid}.json").write_text(json.dumps(m), encoding="utf-8")


def corpus_json(b): return json.loads((b.out / "corpus.json").read_text(encoding="utf-8"))
def marker(b, pos): return json.loads((b.out / "downloads" / f"{b.order[pos]}.json").read_text(encoding="utf-8"))
def has_marker(b, pos): return (b.out / "downloads" / f"{b.order[pos]}.json").exists()


def test_without_hand_rules_nothing_but_the_additions_changes(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "eeeeee", size=3)
    s = go(b, fetcher(b))
    assert (s.accepted, s.requests, s.stopped) == (3, 3, None)
    assert hashlib.sha256((b.out / "papers.jsonl").read_bytes()).hexdigest() == GOLDEN_PAPERS_SHA
    for pos in range(3):
        m = marker(b, pos)
        assert set(m) == OLD_MARKER_KEYS | {"source"} and m["source"] == "script"
    c = corpus_json(b)
    assert c["hand"] is None and c["host_refused"] == {}
    assert set(c) == {"sample_sha256", "sample_size", "considered", "accepted", "by_outcome", "stopped",
                      "papers_sha256", "pdf_text_reader", "us_screen_pdf", "updated_utc", "hand", "host_refused"}
    assert (s.hand_accepted, s.hand_pending, s.hand_not_requested, s.host_refused) == (0, 0, 0, {})


def test_a_folder_written_before_this_task_still_loads_verifies_and_resumes(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "eeeeee", size=3)
    go(b, fetcher(b), limit=2)
    for pos in range(2):                                     # markers as they were: no source
        m = marker(b, pos); del m["source"]
        (b.out / "downloads" / f"{b.order[pos]}.json").write_text(json.dumps(m), encoding="utf-8")
    c = corpus_json(b); del c["hand"], c["host_refused"]
    (b.out / "corpus.json").write_text(json.dumps(c), encoding="utf-8")
    assert len(load_record(b.out)) == 2 and verify_corpus(b.out)[0] == []
    fake = fetcher(b)
    s = go(b, fake)
    assert (s.accepted, s.requests, s.stopped) == (3, 1, None) and fake.requested == [b.urls[b.order[2]]]
    assert verify_corpus(b.out)[0] == []


def test_hand_papers_are_passed_over_and_the_loop_stops_at_the_scripted_quota(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "hehheeeeeeee", hand_papers=2)
    fake = fetcher(b)
    s = go(b, fake)
    rows = load_record(b.out)
    assert [r["outcome"] for r in rows] == ["hand_pending", "ok", "hand_pending", "hand_host", "ok"]
    assert fake.requested == [b.urls[b.order[1]], b.urls[b.order[4]]]
    for pos in (0, 2, 3):
        r = rows[pos]
        assert not has_marker(b, pos)
        assert all(r[k] is None for k in run._MARKER_FIELDS if k != "outcome")
        assert (r["licence_pdf"], r["licence_finding"], r["accepted"]) == (None, None, False)
        assert r["pdf_url"] == b.urls[b.order[pos]]
    assert (s.considered, s.accepted, s.requests, s.stopped) == (5, 2, 2, None)
    assert (s.hand_accepted, s.hand_pending, s.hand_not_requested) == (0, 2, 1)
    assert s.by_outcome == {"hand_host": 1, "hand_pending": 2, "ok": 2}
    c = corpus_json(b)
    assert c["hand"] == {"hosts": ["h.org"], "papers": 2, "accepted": 0, "pending": 2, "not_requested": 1}
    assert c["host_refused"] == {} and c["accepted"] == 2 and verify_corpus(b.out)[0] == []


def test_the_loop_goes_on_to_the_last_slot_without_asking_more_scripted_papers(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "eeeehehe" + "eeee", hand_papers=2)
    fake = fetcher(b)
    s = go(b, fake)
    assert fake.requested == [b.urls[b.order[p]] for p in (0, 1)]           # the quota of 2 is met at once
    assert [r["rank"] for r in load_record(b.out)] == [1, 2, 5, 7]          # papers 3, 4 and 6 are not considered
    assert (s.accepted, s.hand_pending, s.stopped) == (2, 2, None)


def test_the_order_ending_before_the_scripted_quota_is_exhausted(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "hebcd", hand_papers=2)                # one hand paper, four others, quota 2
    s = go(b, fetcher(b, {1: refuse(), 2: refuse(), 3: refuse()}))
    assert (s.stopped, s.accepted) == ("exhausted", 1)


@pytest.mark.parametrize("source", ["hand", None])
def test_a_stored_marker_for_a_slot_is_used_and_counts_as_a_hand_paper(tmp_path, monkeypatch, source):
    b = build(tmp_path, monkeypatch, "hheeee", hand_papers=2)
    store_marker(b, 0, source=source)
    fake = fetcher(b)
    s = go(b, fake)
    rows = load_record(b.out)
    assert [r["outcome"] for r in rows] == ["ok", "hand_pending", "ok", "ok"]
    assert rows[0]["accepted"] and rows[0]["licence_finding"] == "confirmed"
    assert fake.requested == [b.urls[b.order[p]] for p in (2, 3)]
    assert (s.accepted, s.hand_accepted, s.hand_pending) == (3, 1, 1)
    assert corpus_json(b)["hand"]["accepted"] == 1 and corpus_json(b)["hand"]["pending"] == 1
    assert verify_corpus(b.out)[0] == []


def test_a_changed_hand_pdf_is_refused_and_found_by_verify(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "hheeee", hand_papers=2)
    store_marker(b, 0)
    go(b, fetcher(b))
    assert verify_corpus(b.out)[0] == []
    (b.out / "pdf" / f"{b.order[0]}.pdf").write_bytes(b"%PDF-1.7 something else")
    assert f"pdf/{b.order[0]}.pdf: checksum differs" in verify_corpus(b.out)[0]
    with pytest.raises(CorpusChanged) as e:
        go(b, FakeFetcher({}))
    assert f"{b.order[0]}.pdf" in str(e.value)


def test_a_slot_whose_pdf_fails_the_licence_check_is_not_refilled(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "hheeeee", hand_papers=2)
    store_marker(b, 0)
    b.texts[b.order[0]] = "Licensed under CC BY-NC-ND 4.0."
    s = go(b, fetcher(b))
    assert (s.hand_accepted, s.hand_pending, s.accepted) == (0, 1, 2)
    assert [r["outcome"] for r in load_record(b.out)][:2] == ["ok", "hand_pending"]
    assert not load_record(b.out)[0]["accepted"]


def test_verify_accepts_every_kind_of_passed_over_row_and_refuses_one_that_is_accepted(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "rrrrhhheeeee", hand_papers=2)
    s = go(b, fetcher(b, {0: refuse(), 1: refuse(), 2: refuse()}))
    outcomes = [r["outcome"] for r in load_record(b.out)]
    assert outcomes == ["http_403"] * 3 + ["host_refused", "hand_pending", "hand_pending", "hand_host", "ok", "ok"]
    assert s.host_refused == {"r.org": 1} and corpus_json(b)["host_refused"] == {"r.org": 1}
    assert verify_corpus(b.out)[0] == []
    rows = load_record(b.out)
    rows[6]["accepted"] = True
    (b.out / "papers.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n")
    c = corpus_json(b); c["papers_sha256"] = hashlib.sha256((b.out / "papers.jsonl").read_bytes()).hexdigest()
    (b.out / "corpus.json").write_text(json.dumps(c), encoding="utf-8")
    problems = verify_corpus(b.out)[0]
    assert any(p.startswith(f"papers.jsonl: {b.order[6]} ") for p in problems)


@pytest.mark.parametrize("field", ["sha256", "licence_finding"])
def test_verify_refuses_a_passed_over_row_that_holds_a_record(tmp_path, monkeypatch, field):
    b = build(tmp_path, monkeypatch, "hheeee", hand_papers=2)
    go(b, fetcher(b))
    rows = load_record(b.out)
    rows[0][field] = "0" * 64 if field == "sha256" else "confirmed"
    (b.out / "papers.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n")
    c = corpus_json(b); c["papers_sha256"] = hashlib.sha256((b.out / "papers.jsonl").read_bytes()).hexdigest()
    (b.out / "corpus.json").write_text(json.dumps(c), encoding="utf-8")
    assert verify_corpus(b.out)[0] != []


def test_three_refusals_in_a_row_stop_asking_the_host_and_a_later_run_asks_again(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "rrrreeeeee")
    fake = fetcher(b, {0: refuse(), 1: refuse(), 2: refuse()})
    s = go(b, fake)
    assert [r["outcome"] for r in load_record(b.out)][:4] == ["http_403", "http_403", "http_403", "host_refused"]
    assert b.urls[b.order[3]] not in fake.requested and not has_marker(b, 3)
    assert s.host_refused == {"r.org": 1} and s.accepted == 4
    fake2 = fetcher(b)                                       # the host answers now; the stored refusals are not asked again
    s = go(b, fake2)
    assert fake2.requested == [b.urls[b.order[3]]] and has_marker(b, 3)
    assert load_record(b.out)[3]["outcome"] == "ok" and s.host_refused == {} and corpus_json(b)["host_refused"] == {}


def test_an_answer_between_refusals_resets_the_count(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "rrrrrreeeee")
    fake = fetcher(b, {0: refuse(), 1: refuse(), 3: refuse(), 4: refuse(), 5: refuse()})
    go(b, fake)
    outcomes = [r["outcome"] for r in load_record(b.out)]
    assert outcomes[:6] == ["http_403", "http_403", "ok", "http_403", "http_403", "http_403"]
    assert "host_refused" not in outcomes


@pytest.mark.parametrize("status", [401, 429])
def test_401_and_429_count_too(tmp_path, monkeypatch, status):
    b = build(tmp_path, monkeypatch, "rrrreeeeee")
    go(b, fetcher(b, {p: FetchResult(status, None, b"", "r.org") for p in range(3)}))
    assert load_record(b.out)[3]["outcome"] == "host_refused"


def test_another_outcome_resets_the_count(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "rrrrreeeeee")
    go(b, fetcher(b, {0: refuse(), 1: refuse(), 2: FetchResult(404, None, b"", "r.org"), 3: refuse(), 4: refuse()}))
    assert "host_refused" not in [r["outcome"] for r in load_record(b.out)]


def test_other_hosts_are_not_stopped_by_a_refusing_one(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "rrrsrr" + "eeeee")
    go(b, fetcher(b, {0: refuse(), 1: refuse(), 2: refuse()}))
    outcomes = [r["outcome"] for r in load_record(b.out)]
    assert outcomes[3] == "ok" and outcomes[4] == "host_refused"


def test_a_rewritten_journal_link_is_counted_under_the_new_host(tmp_path, monkeypatch):
    cs = "https://examplejournal.biomedcentral.com/track/pdf/10.1186/"
    over = {0: cs + "a", 1: cs + "b", 2: "https://link.springer.com/content/pdf/10.1186/c.pdf",
            3: cs + "d", 4: "https://www.link.springer.com/content/pdf/10.1186/e.pdf"}
    b = build(tmp_path, monkeypatch, "eeeeeeeeee", overrides=over)
    asked = {p: f"https://link.springer.com/content/pdf/10.1186/{x}.pdf" for p, x in zip(range(3), "abc")}
    fake = fetcher(b)
    fake.responses.update({asked[p]: refuse() for p in asked})
    s = go(b, fake)
    assert fake.requested[:3] == [asked[0], asked[1], asked[2]]
    assert not [u for u in fake.requested if "examplejournal" in u or "www." in u]
    rows = load_record(b.out)
    assert [r["outcome"] for r in rows[:5]] == ["http_403"] * 3 + ["host_refused"] * 2
    assert s.host_refused == {"link.springer.com": 2}
    assert marker(b, 0)["listed_url"] == over[0] and marker(b, 0)["url"] == asked[0]


def test_hand_pending_counts_every_slot_without_a_marker_even_when_the_limit_stops_the_run_early(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, "eeehhee", hand_papers=2)
    s = go(b, fetcher(b), limit=1)
    assert s.stopped == "limit" and s.hand_pending == 2
    assert corpus_json(b)["hand"]["pending"] == 2
    store_marker(b, [i for i, p in enumerate(b.order) if b.urls[p].startswith("https://h.org/")][0])
    s = go(b, fetcher(b), limit=1)
    assert s.hand_pending == 1 and corpus_json(b)["hand"]["pending"] == 1

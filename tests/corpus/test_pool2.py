# tests/corpus/test_pool2.py: the second pool (amendment 1.2): harvest by year slices, its order, and batches from it (no network)
import datetime as dt, hashlib, json
import pytest
from table_check.corpus import run
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.corpus.harvest import HarvestExists, HarvestFailed
from table_check.corpus.nextbatch import draw_batch
from table_check.corpus.openalex import Pool2Candidate, candidate_from_dict, candidate_to_dict, pool2_works_url
from table_check.corpus.pool2 import Pool2Summary, harvest_pool2, load_pool2, year_slices
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.run import check_drawn_sample, load_record, verify_corpus
from table_check.corpus.sample import CorpusChanged, draw_sample, read_candidates, sample_order
from table_check.protocol import freeze_protocol
from tests.corpus.fixtures import work, write_protocol

NOW = lambda: dt.datetime(2026, 12, 19, 8, 0, tzinfo=dt.timezone.utc)
CC_BY = "This article is licensed under a Creative Commons Attribution 4.0 International License."
PUB, SOC, LAW = "P1", "3312", "3308"
POOL_SEED = "p2-seed"


def sha(b): return hashlib.sha256(b).hexdigest()


def page(count, works):
    body = json.dumps({"meta": {"count": count, "per_page": 200}, "results": works}).encode()
    return FetchResult(200, "application/json", body, "api.openalex.org")


def w(n, source="S77"):
    return work(n, journal_id=source, journal_name="Some Journal")


def first_pool(tmp_path, ids=("W900", "W901")):
    d = tmp_path / "first"
    d.mkdir(parents=True, exist_ok=True)
    (d / "candidates.jsonl").write_bytes("".join(json.dumps({"paper_id": i}) + "\n" for i in ids).encode())
    return d, sha((d / "candidates.jsonl").read_bytes())


TOPICS = (("Gardening", ("garden", "pruning")), ("Mill", ("mill", "pre-dawn watering")))


def protocol(tmp_path, first_sha, name="p", hand=False, sample_size=3, subfields=((SOC, "Field A"), (LAW, "Field B")),
             topics=TOPICS):
    p = write_protocol(tmp_path / name, approved=True, sample_size=sample_size)
    subs = ", ".join(f'{{ id = "{i}", name = "{n}" }}' for i, n in subfields)
    extra = (f'\n[pool2]\nseed = "{POOL_SEED}"\nfirst_pool_candidates_sha256 = "{first_sha}"\n'
             f'publishers = [{{ id = "{PUB}", name = "Pub" }}]\nsubfields = [{subs}]\n')
    for tname, phrases in topics:
        extra += f'\n[[pool2.topic]]\nname = "{tname}"\nphrases = [' + ", ".join(f'"{x}"' for x in phrases) + "]\n"
    if hand:
        extra += '\n[hand]\nhosts = ["h.org"]\npapers = 2\n'
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(extra)
    return p


LAST_YEAR = 2026                                  # the year of NOW


def url(p, pub, sub, year, page_no=1):
    rules = load_corpus_rules(p)
    (_, a, b), = [x for x in year_slices(rules.from_date, LAST_YEAR) if x[0] == year]
    return pool2_works_url(pub, sub, a, b, rules, page_no)


def scripted(p, spec):
    """Every slice of every pair answers with no works, except the listed (subfield, year): a list of pages, each a
    list of works; the count is the number of works in all the pages."""
    out = {}
    for sub in (SOC, LAW):
        for year, *_ in year_slices(load_corpus_rules(p).from_date, LAST_YEAR):
            pages = spec.get((sub, year), [[]])
            total = sum(len(x) for x in pages)
            for n, works in enumerate(pages, start=1):
                out[url(p, PUB, sub, year, n)] = page(total, works)
    return out


def test_the_loader_reads_the_table_and_refuses_a_bad_one(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    pool = load_pool2(p)
    assert pool.seed == POOL_SEED and pool.publishers == ((PUB, "Pub"),) and pool.subfields[1] == (LAW, "Field B")
    assert load_pool2(write_protocol(tmp_path / "none")) is None
    bad = protocol(tmp_path, "abc", name="bad")
    with pytest.raises(ValueError, match="SHA-256"):
        load_pool2(bad)
    with pytest.raises(ValueError, match="repeats an id"):
        load_pool2(protocol(tmp_path, fs, name="dup", subfields=((SOC, "a"), (SOC, "b"))))


def test_the_query_has_the_first_pools_filters_select_and_sort_and_pages_by_number(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    u = url(p, PUB, SOC, 2000)
    assert "primary_location.source.host_organization_lineage:P1" in u and "primary_topic.subfield.id:3312" in u
    assert "from_publication_date:2000-01-01" in u and "to_publication_date:2000-12-31" in u
    assert "type:article" in u and "best_oa_location.license:cc-by|" in u
    assert "per_page=200" in u and "&page=1" in u and "sort=publication_date:asc" in u
    assert "cursor" not in u and "select=id,doi,display_name" in u
    assert "from_publication_date:2013-01-01" in url(p, PUB, SOC, 2013, 2) and "&page=2" in url(p, PUB, SOC, 2013, 2)


def test_year_slices_start_at_the_rules_date_and_end_in_the_harvest_year():
    assert year_slices("2000-01-01", 2002) == [(2000, "2000-01-01", "2000-12-31"), (2001, "2001-01-01", "2001-12-31"),
                                               (2002, "2002-01-01", "2002-12-31")]
    assert year_slices("2000-07-01", 2000) == [(2000, "2000-07-01", "2000-12-31")]


def test_paging_by_year_first_pool_exclusion_and_the_record(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    answers = scripted(p, {(SOC, 2012): [[w(1), w(2)], [w(3)]],               # a slice of two pages
                           (SOC, 2013): [[w(5)]],
                           (LAW, 2012): [[w(4), w(900), w(2)]]})              # W900 is in the first pool; W2 came from the first pair
    fk = FakeFetcher(answers)
    out = tmp_path / "out"
    s = harvest_pool2(p, out, first, fk, now=NOW)
    assert s == Pool2Summary(pairs=2, requests=2 * 27 + 1, candidates=5, unparsed=0, left_out_first_pool=1, duplicates=1)
    assert len(fk.requested) == 55                                          # one request per slice, one more for page 2
    assert fk.requested[:3] == [url(p, PUB, SOC, 2000), url(p, PUB, SOC, 2001), url(p, PUB, SOC, 2002)]
    assert url(p, PUB, SOC, 2012, 2) in fk.requested and url(p, PUB, SOC, 2012, 3) not in fk.requested
    cands, h = read_candidates(out)                                   # the existing reader and checksum check
    assert [c.paper_id for c in cands] == ["W1", "W2", "W3", "W4", "W5"]
    assert all(isinstance(c, Pool2Candidate) and c.journal_id == "S77" for c in cands)
    assert {c.paper_id: c.subfield_id for c in cands} == {"W1": SOC, "W2": SOC, "W3": SOC, "W4": LAW, "W5": SOC}
    assert h["pool"] == "pool2" and h["left_out_first_pool"] == 1 and h["duplicates"] == 1
    assert h["pool2"]["publishers"] == [{"id": PUB, "name": "Pub"}] and h["pool2"]["first_pool_candidates_sha256"] == fs
    assert h["per_pair"] == {
        "P1|3312": {"count": 4, "parsed": 4, "unparsed": 0, "left_out_first_pool": 0, "duplicates": 0},
        "P1|3308": {"count": 3, "parsed": 1, "unparsed": 0, "left_out_first_pool": 1, "duplicates": 1}}
    assert len(h["per_slice"]) == 54
    assert h["per_slice"]["P1|3312|2012"] == {"count": 3, "parsed": 3, "unparsed": 0, "left_out_first_pool": 0, "duplicates": 0}
    assert h["per_slice"]["P1|3308|2012"]["duplicates"] == 1 and h["per_slice"]["P1|3312|2001"]["count"] == 0
    assert h["by_subfield"] == {LAW: 1, SOC: 4}
    files = [r["file"] for r in h["requests"]]
    assert files[0] == "raw/openalex/P1.3312.2000.p1.json" and "raw/openalex/P1.3312.2012.p2.json" in files
    for r in h["requests"]:
        assert sha((out / r["file"]).read_bytes()) == r["sha256"]
    assert verify_corpus(out) == ([], 0, 55)
    with pytest.raises(HarvestExists):
        harvest_pool2(p, out, first, fk, now=NOW)


def test_a_work_returned_by_two_slices_is_kept_once_and_counted(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    fk = FakeFetcher(scripted(p, {(SOC, 2011): [[w(1)]], (SOC, 2012): [[w(1), w(2)]]}))
    s = harvest_pool2(p, tmp_path / "out", first, fk, now=NOW)
    assert (s.candidates, s.duplicates) == (2, 1)
    h = json.loads((tmp_path / "out" / "harvest.json").read_text(encoding="utf-8"))
    assert h["per_slice"]["P1|3312|2012"]["duplicates"] == 1 and h["per_slice"]["P1|3312|2011"]["parsed"] == 1


def test_more_than_ten_thousand_in_one_slice_is_refused_with_a_clear_message(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    answers = scripted(p, {})
    answers[url(p, PUB, SOC, 2010)] = page(10_001, [w(1)])
    fk = FakeFetcher(answers)
    with pytest.raises(HarvestFailed, match=r"3312\|2010 page 1: more than 10,000 works in one year"):
        harvest_pool2(p, tmp_path / "out", first, fk, now=NOW)
    assert fk.requested[-1] == url(p, PUB, SOC, 2010)                       # nothing was asked after it


def test_a_candidate_round_trips_with_its_subfield_and_a_first_pool_candidate_is_unchanged(tmp_path):
    c = Pool2Candidate("W1", None, "t", "2012-12-01", "S77", "J", "cc-by", "openalex:best_oa_location.license", None,
                       None, None, False, False, "en", None, "3312", ("Mill",))
    d = candidate_to_dict(c)
    assert d["subfield_id"] == "3312" and d["topics"] == ["Mill"] and candidate_from_dict(d) == c
    old = {k: v for k, v in d.items() if k not in ("subfield_id", "topics")}
    assert "subfield_id" not in candidate_to_dict(candidate_from_dict(old))
    with pytest.raises(Exception):
        candidate_from_dict({**d, "topics": "Mill"})


def _fails(tmp_path, spec, match, tweak=None):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    answers = scripted(p, spec)
    if tweak:
        tweak(p, answers)
    with pytest.raises(HarvestFailed, match=match):
        harvest_pool2(p, tmp_path / "out", first, FakeFetcher(answers), now=NOW)


def _page2(count):
    return lambda p, a: a.__setitem__(url(p, PUB, SOC, 2012, 2), page(count, [w(3)]))


def test_a_count_that_changes_while_paging_is_refused(tmp_path):
    _fails(tmp_path, {(SOC, 2012): [[w(1), w(2)], [w(3)]]}, "count changed", _page2(4))


def test_more_works_than_the_count_is_refused(tmp_path):
    _fails(tmp_path, {(SOC, 2012): [[w(1), w(2)], [w(3)]]}, "more works than the count",
           lambda p, a: a.__setitem__(url(p, PUB, SOC, 2012, 2), page(3, [w(3), w(4)])))


def test_a_work_seen_twice_in_one_query_is_refused(tmp_path):
    _fails(tmp_path, {(SOC, 2012): [[w(1), w(2)], [w(1)]]}, "came twice in one query")


def test_an_empty_page_with_works_to_come_is_refused(tmp_path):
    _fails(tmp_path, {(SOC, 2012): [[w(1), w(2)], [w(3)]]}, "an empty page",
           lambda p, a: a.__setitem__(url(p, PUB, SOC, 2012, 2), page(3, [])))


def test_a_page_the_fetcher_does_not_serve_is_refused(tmp_path):
    _fails(tmp_path, {(SOC, 2012): [[w(1), w(2)], [w(3)]]}, "not_scripted",
           lambda p, a: a.pop(url(p, PUB, SOC, 2012, 2)))


def test_a_first_pool_file_that_is_not_the_pinned_one_is_refused_before_any_request(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    (first / "candidates.jsonl").write_bytes(b'{"paper_id": "W1"}\n')
    fk = FakeFetcher({})
    with pytest.raises(HarvestFailed, match="not the one the protocol names"):
        harvest_pool2(p, tmp_path / "out", first, fk, now=NOW)
    assert fk.requested == [] and not (tmp_path / "out").exists()
    with pytest.raises(HarvestFailed, match="cannot be read"):
        harvest_pool2(p, tmp_path / "out", tmp_path / "nowhere", fk, now=NOW)


class World:
    pass


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A harvested, frozen and drawn pool 2 of 12 works; every PDF is served and states CC BY."""
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs, hand=True)
    soc = [w(i) for i in range(1, 9)]
    law = [w(i) for i in range(9, 13)]
    fk = FakeFetcher(scripted(p, {(SOC, 2012): [soc], (LAW, 2012): [law]}))
    out = tmp_path / "pool2"
    harvest_pool2(p, out, first, fk, now=NOW)
    rec = tmp_path / "p" / "FROZEN.json"
    freeze_protocol(p, rec, dt.date(2026, 12, 19))
    draw_sample(out, p, rec, now=NOW)
    monkeypatch.setattr(run, "pdf_text", lambda data: CC_BY)
    b = World()
    b.p, b.rec, b.out, b.tmp = p, rec, out, tmp_path
    b.order = json.loads((out / "sample.json").read_text(encoding="utf-8"))["order"]
    b.urls = {c.paper_id: c.pdf_url for c in read_candidates(out)[0]}
    return b


def serve(b, refuse=()):
    d = {}
    for pid, u in b.urls.items():
        d[u] = (FetchResult(403, None, b"", "x.org") if pid in refuse
                else FetchResult(200, "application/pdf", f"%PDF-1.7 {pid}".encode(), "x.org"))
    return FakeFetcher(d)


def batch(b, name, after, fk=None, size=3):
    fk = fk or serve(b)
    return draw_batch(b.out, b.tmp / name, [*after], size, b.p, b.rec, fk, 100, now=NOW), fk


def test_the_pool_2_order_is_the_existing_order_function_on_its_candidates(world):
    b = world
    cands, h = read_candidates(b.out)
    rules = load_corpus_rules(b.p)
    import dataclasses
    expect, _ = sample_order(cands, dataclasses.replace(rules, seed=POOL_SEED), frozenset())
    assert b.order == expect and sorted(b.order) == sorted(c.paper_id for c in cands)
    assert b.order != sample_order(cands, rules, frozenset())[0]           # the seed of [pool2] is what orders it
    s = json.loads((b.out / "sample.json").read_text(encoding="utf-8"))
    assert s["seed"] == POOL_SEED and s["eligible"] == 12
    check_drawn_sample(b.out, b.p, b.rec)                                   # accepted as drawn


def test_a_harvest_made_for_other_subfields_is_not_sampled(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    fk = FakeFetcher(scripted(p, {(SOC, 2012): [[w(1)]]}))
    out = tmp_path / "out"
    harvest_pool2(p, out, first, fk, now=NOW)
    q = protocol(tmp_path, fs, name="q", subfields=((SOC, "Field A"),))
    freeze_protocol(q, tmp_path / "q" / "FROZEN.json", dt.date(2026, 12, 19))
    with pytest.raises(CorpusChanged, match="other publishers or subfields"):
        draw_sample(out, q, tmp_path / "q" / "FROZEN.json", now=NOW)


def test_the_first_pool_2_batch_starts_at_rank_1_and_rows_carry_the_subfield(world):
    b = world
    s, fk = batch(b, "b1", [b.out])
    d = b.tmp / "b1"
    assert [r["rank"] for r in load_record(d)] == [1, 2, 3]
    assert (s.accepted, s.first_rank, s.last_rank, s.stopped) == (3, 1, 3, None)
    assert fk.requested == [b.urls[p] for p in b.order[:3]]
    by_id = {c.paper_id: c for c in read_candidates(b.out)[0]}
    for r in load_record(d):
        assert r["subfield_id"] == by_id[r["paper_id"]].subfield_id in (SOC, LAW)
    c = json.loads((d / "corpus.json").read_text(encoding="utf-8"))
    assert c["after"] == [] and c["batch_size"] == 3
    assert verify_corpus(d)[0] == []
    reg = [json.loads(l) for l in (b.out / "batches-drawn.jsonl").read_text(encoding="utf-8").split("\n") if l]
    assert [(e["folder"], e["index"]) for e in reg] == [("b1", 1)]


def test_the_second_pool_2_batch_follows_the_registry_chain(world):
    b = world
    batch(b, "b1", [b.out])
    s, fk = batch(b, "b2", [b.out, b.tmp / "b1"], serve(b, refuse=(b.order[3],)))
    d = b.tmp / "b2"
    assert [r["rank"] for r in load_record(d)] == [4, 5, 6, 7]
    assert [r["accepted"] for r in load_record(d)] == [False, True, True, True]
    sh = lambda path: sha(path.read_bytes())
    assert json.loads((d / "corpus.json").read_text(encoding="utf-8"))["after"] == [sh(b.tmp / "b1" / "corpus.json")]
    seen = [r["paper_id"] for f in (b.tmp / "b1", d) for r in load_record(f)]
    assert len(seen) == len(set(seen))
    batch(b, "b3", [b.out, b.tmp / "b1", d])
    assert [r["rank"] for r in load_record(b.tmp / "b3")][0] == 8
    with pytest.raises(CorpusChanged, match="not a chain|registry"):
        batch(b, "b4", [b.out, d])                                          # a batch left out of the chain
    with pytest.raises(CorpusChanged, match="not a chain|registry"):
        batch(b, "b5", [b.out])                                             # no earlier batch named


def test_a_pool_2_batch_runs_out_when_the_order_does(world):
    b = world
    s, _ = batch(b, "b1", [b.out], size=20)
    assert s.stopped == "exhausted" and s.accepted == 12 and s.last_rank == 12


def titled(n, title, abstract=None):
    x = w(n)
    x["display_name"] = title
    if abstract is not None:
        x["abstract_inverted_index"] = {word: [i] for i, word in enumerate(abstract.split())}
    return x


def test_phrase_matching_is_case_blind_whole_word_and_literal():
    from table_check.corpus.pool2 import tag_topics
    t = (("Gardening", ("garden", "wash-and-fold")), ("Mill", ("mill", "pre-dawn watering")),
         ("Bees", ("bee law",)))
    tag = lambda title, abstract=None: tag_topics(title, abstract, t)
    assert tag("Garden conditions") == ("Gardening",)                    # 'garden' matches 'Garden'
    assert tag("Miller and mill") == ("Mill",) and tag("Miller and Co") == ()   # whole words only
    assert tag("Gardeners") == () and tag("A garden-based study") == ("Gardening",)
    assert tag("On wash-and-fold") == ("Gardening",) and tag("wash and fold") == ()   # a hyphen matches literally
    assert tag("Pre-dawn watering", "and bee law") == ("Mill", "Bees")      # several topics, in the protocol's order
    assert tag("Pre dawn watering") == () and tag("Nothing here", "") == ()  # none
    assert tag("Plain title", "after MILL change") == ("Mill",)               # the abstract counts
    assert tag(None, None) == ()


def test_topics_are_tagged_from_title_and_abstract_and_carried_into_batch_rows(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    works = [titled(1, "Garden life"), titled(2, "Plots", "change of mill and pruning"), titled(3, "Miller"),
             titled(4, "Garden mill")]
    fk = FakeFetcher(scripted(p, {(SOC, 2012): [works]}))
    out = tmp_path / "out"
    harvest_pool2(p, out, first, fk, now=NOW)
    cands, h = read_candidates(out)
    assert {c.paper_id: c.topics for c in cands} == {
        "W1": ("Gardening",), "W2": ("Gardening", "Mill"), "W3": (), "W4": ("Gardening", "Mill")}
    assert h["by_topic"] == {"Gardening": 3, "Mill": 2} and h["tagged_on_title_only"] == 3
    assert json.loads((out / "candidates.jsonl").read_text(encoding="utf-8").split("\n")[1])["topics"] == [
        "Gardening", "Mill"]
    assert h["pool2"]["topics"][1] == {"name": "Mill", "phrases": ["mill", "pre-dawn watering"]}


def test_the_order_is_the_same_with_and_without_topics(tmp_path, monkeypatch):
    orders = []
    for name, topics in (("a", TOPICS), ("b", (("Other", ("zzz",)),))):
        first, fs = first_pool(tmp_path / name)
        p = protocol(tmp_path / name, fs, topics=topics)
        works = [titled(i, "Garden and mill" if i % 2 else "Plain") for i in range(1, 11)]
        fk = FakeFetcher(scripted(p, {(SOC, 2012): [works]}))
        out = tmp_path / name / "out"
        harvest_pool2(p, out, first, fk, now=NOW)
        rec = tmp_path / name / "p" / "FROZEN.json"
        freeze_protocol(p, rec, dt.date(2026, 12, 19))
        draw_sample(out, p, rec, now=NOW)
        s = json.loads((out / "sample.json").read_text(encoding="utf-8"))
        orders.append((s["order"], s["eligible"], s["ineligible"]))
    assert orders[0] == orders[1] and orders[0][1] == 10


def test_a_harvest_made_for_other_topics_is_not_sampled(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    harvest_pool2(p, tmp_path / "out", first, FakeFetcher(scripted(p, {})), now=NOW)
    q = protocol(tmp_path, fs, name="q", topics=(("Mill", ("mill",)),))
    freeze_protocol(q, tmp_path / "q" / "FROZEN.json", dt.date(2026, 12, 19))
    with pytest.raises(CorpusChanged, match="other publishers or subfields"):
        draw_sample(tmp_path / "out", q, tmp_path / "q" / "FROZEN.json", now=NOW)


def test_boundaries_follow_unicode_letters_and_whitespace_runs_are_one_space():
    from table_check.corpus.pool2 import tag_topics
    t = (("Mill", ("mill", "pre-dawn watering", "wash and fold")),)
    assert tag_topics("Mill\u00e9", None, t) == () and tag_topics("caf\u00e9mill", None, t) == ()
    assert tag_topics("(mill)", None, t) == ("Mill",)
    assert tag_topics("wash and\nfold", None, t) == ("Mill",)
    assert tag_topics("wash\u00a0and \t fold", None, t) == ("Mill",)
    assert tag_topics("pre-dawn\nwatering", None, t) == ("Mill",) and tag_topics("pre dawn watering", None, t) == ()


def test_a_row_needs_the_subfield_and_topics_together_or_neither(world, tmp_path):
    b = world
    batch(b, "b1", [b.out])
    f = b.tmp / "b1" / "papers.jsonl"
    lines = f.read_text(encoding="utf-8").split("\n")
    row = json.loads(lines[0]); del row["topics"]
    f.write_text("\n".join([json.dumps(row)] + lines[1:]), encoding="utf-8")
    with pytest.raises(ValueError, match="without the other"):
        load_record(b.tmp / "b1")


def test_a_pool_2_folder_with_a_download_record_is_not_a_first_after_folder(world):
    b = world
    (b.out / "corpus.json").write_text("{}", encoding="utf-8")
    with pytest.raises(CorpusChanged, match="batches only"):
        batch(b, "b1", [b.out])


def test_the_hand_list_refuses_a_pool_2_folder(world):
    from table_check.corpus.handlist import HandListError, make_hand_list
    with pytest.raises(HandListError, match="second pool"):
        make_hand_list(world.out, world.p)


def test_every_dash_is_one_hyphen_and_title_and_abstract_are_searched_apart():
    from table_check.corpus.pool2 import tag_topics
    t = (("Laundry", ("wash-and-fold",)), ("Housing", ("one-storey", "two\u2010storey")), ("Wash", ("wash and fold",)))
    assert tag_topics("On wash\u2010and\u2010fold", None, t) == ("Laundry",)
    assert tag_topics("A one\u2011storey house", None, t) == ("Housing",)
    assert tag_topics("Two-storey and one\u2013storey house", None, t) == ("Housing",)
    assert tag_topics("The wash", "and fold rule", t) == ()                   # no phrase across the join
    assert tag_topics("wash and fold", "x", t) == ("Wash",) and tag_topics("x", "wash and fold", t) == ("Wash",)


def _unsampled(tmp_path):
    first, fs = first_pool(tmp_path)
    p = protocol(tmp_path, fs)
    fk = FakeFetcher(scripted(p, {(SOC, 2012): [[w(1), w(2)]]}))
    out = tmp_path / "out"
    harvest_pool2(p, out, first, fk, now=NOW)
    rec = tmp_path / "p" / "FROZEN.json"
    freeze_protocol(p, rec, dt.date(2026, 12, 19))
    return first, p, rec, out


def test_sampling_rechecks_the_first_pool_file_and_that_no_candidate_is_in_it(tmp_path, monkeypatch):
    first, p, rec, out = _unsampled(tmp_path)
    import table_check.corpus.sample as sample_mod
    monkeypatch.setattr(sample_mod, "first_pool_ids", lambda folder, pool: frozenset({"W2"}))
    with pytest.raises(CorpusChanged, match="1 candidates of the second pool are in the first pool"):
        draw_sample(out, p, rec, now=NOW)
    monkeypatch.undo()
    (first / "candidates.jsonl").write_bytes(b'{"paper_id": "W5"}\n')
    with pytest.raises(CorpusChanged, match="not the one the protocol names"):
        draw_sample(out, p, rec, now=NOW)
    assert not (out / "sample.json").exists()


def test_sampling_needs_the_recorded_first_pool_folder(tmp_path):
    first, p, rec, out = _unsampled(tmp_path)
    h = json.loads((out / "harvest.json").read_text(encoding="utf-8"))
    assert "first_pool_dir" in h
    del h["first_pool_dir"]
    (out / "harvest.json").write_text(json.dumps(h), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="does not record the first pool"):
        draw_sample(out, p, rec, now=NOW)


def test_corpus_download_refuses_a_pool_2_folder(world):
    from table_check.corpus.run import download_sample
    with pytest.raises(CorpusChanged, match="batches only"):
        download_sample(world.out, world.p, world.rec, serve(world), 5, now=NOW)

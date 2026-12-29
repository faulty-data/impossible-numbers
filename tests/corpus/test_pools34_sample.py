# tests/corpus/test_pools34_sample.py: sampling and batches for the third and fourth pools (amendment 1.3 draft); no network
import dataclasses, datetime as dt, hashlib, json
from pathlib import Path
import pytest
from table_check.corpus import run
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.corpus.nextbatch import draw_batch
from table_check.corpus.pools34 import harvest_pool3, harvest_pool4
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.run import check_drawn_sample, download_sample, load_record, verify_corpus
from table_check.corpus.sample import CorpusChanged, draw_sample, read_candidates, sample_order, us_first, us_screens
from table_check.corpus.usdata import load_us_priority
from table_check.protocol import freeze_protocol
from tests.corpus.test_pools34 import EDU, SEED, earlier, protocol, scripted3, scripted4, third_pool, tw

NOW = lambda: dt.datetime(2026, 12, 19, 8, 0, tzinfo=dt.timezone.utc)
CC_BY = "This article is licensed under a Creative Commons Attribution 4.0 International License."
SEED4 = "p4-seed"
PRIORITY_IDS = (1, 2, 3)
COMPARISON_IDS = (11, 12, 13, 14, 15)
HAND = '\n[hand]\nhosts = ["h.org"]\npapers = 2\n'


def sha(b): return hashlib.sha256(b).hexdigest()


def prio(n, extra=""): return tw(n, f"Structural noise study {n} {extra}".strip())
def comp(n, extra=""): return tw(n, f"Sleep patterns study {n} {extra}".strip())


def append(p, text):
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)


def add_us_priority(p, us_first_on):
    text = Path("protocol/us_terms.toml").read_text(encoding="utf-8")
    (Path(p).parent / "us_terms.toml").write_text(text, encoding="utf-8", newline="\n")
    append(p, f'\n[us_priority]\nterms = "us_terms.toml"\nterms_sha256 = "{sha(text.encode())}"\n'
              f'us_first = {"true" if us_first_on else "false"}\n')


def default_works():
    return [prio(n) for n in PRIORITY_IDS] + [comp(n) for n in COMPARISON_IDS]


class World:
    pass


def finish(tmp_path, p, dirs, out, sample):
    rec = tmp_path / "p" / "FROZEN.json"
    freeze_protocol(p, rec, dt.date(2026, 12, 19))
    if sample:
        draw_sample(out, p, rec, now=NOW)
    b = World()
    b.p, b.rec, b.out, b.tmp, b.dirs = p, rec, out, tmp_path, dirs
    return b


def make3(tmp_path, works=None, us=None, edit=None, sample=True, hand=False):
    works = default_works() if works is None else works
    dirs, shas = earlier(tmp_path)
    dirs = dirs[:2]                                  # the third pool's earlier folders: the first and second pools
    p = protocol(tmp_path, shas, edit=edit)
    if us is not None:
        add_us_priority(p, us)
    if hand:
        append(p, HAND)
    out = tmp_path / "pool3"
    harvest_pool3(p, out, dirs, FakeFetcher(scripted3(p, {("sleep patterns", 2012): [works]})), now=NOW)
    return finish(tmp_path, p, dirs, out, sample)


def make4(tmp_path, works=None, sample=True, hand=False):
    works = [tw(n, f"Paper {n}") for n in range(1, 9)] if works is None else works
    dirs, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas)
    third_pool(tmp_path, p)
    if hand:
        append(p, HAND)
    out = tmp_path / "pool4"
    harvest_pool4(p, out, dirs, FakeFetcher(scripted4(p, {2012: [works]})), now=NOW)
    return finish(tmp_path, p, dirs, out, sample)


def sample_of(b): return json.loads((b.out / "sample.json").read_text(encoding="utf-8"))


def part_order(b, part, seed=SEED, us=False):
    """The order the second pool's rule gives one part alone."""
    cands, _ = read_candidates(b.out)
    rules = dataclasses.replace(load_corpus_rules(b.p), seed=seed)
    mine = [c for c in cands if c.part == part]
    order, _ = sample_order(mine, rules, frozenset())
    if us:
        order = us_first(order, us_screens(mine, order, load_us_priority(b.p)))
    return order


def alternate(a, c):
    out = []
    for i in range(max(len(a), len(c))):
        out += a[i:i + 1] + c[i:i + 1]
    return out


# a. the order of the third pool alternates the two parts

def test_pool3_order_alternates_priority_and_comparison_then_the_rest_of_the_longer_part(tmp_path):
    b = make3(tmp_path)
    s = sample_of(b)
    pri, com = part_order(b, "priority"), part_order(b, "comparison")
    assert sorted(pri) == ["W1", "W2", "W3"] and len(com) == 5
    assert s["order"] == [pri[0], com[0], pri[1], com[1], pri[2], com[2], com[3], com[4]]
    assert s["parts"] == {"priority": 3, "comparison": 5} and s["order_rule"] == "alternate"
    assert s["seed"] == SEED and s["eligible"] == 8
    check_drawn_sample(b.out, b.p, b.rec)                                   # accepted as drawn
    again = make3(tmp_path / "again")                                       # a fresh copy of the whole run
    assert sample_of(again)["order"] == s["order"]


# b. US first inside each part

def test_pool3_with_us_first_puts_us_papers_first_inside_each_part_and_still_alternates(tmp_path):
    works = [prio(1, "Texas"), prio(2), prio(3, "Ohio"), prio(4),
             comp(11), comp(12, "California"), comp(13), comp(14, "Chicago"), comp(15), comp(16, "Florida")]
    b = make3(tmp_path, works, us=True)
    s = sample_of(b)
    pri, com = part_order(b, "priority", us=True), part_order(b, "comparison", us=True)
    assert s["order"] == alternate(pri, com)
    assert set(pri[:2]) == {"W1", "W3"} and set(com[:3]) == {"W12", "W14", "W16"}
    assert pri != part_order(b, "priority") or com != part_order(b, "comparison")      # the US rule changed something
    assert s["us_priority"]["us"] == 5 and s["parts"] == {"priority": 4, "comparison": 6}
    check_drawn_sample(b.out, b.p, b.rec)


def test_pool3_with_us_first_off_orders_each_part_by_the_seed_alone(tmp_path):
    works = [prio(1, "Texas"), prio(2), comp(11), comp(12, "California"), comp(13)]
    b = make3(tmp_path, works, us=False)
    assert sample_of(b)["order"] == alternate(part_order(b, "priority"), part_order(b, "comparison"))


# c. one part empty

@pytest.mark.parametrize("which", ["priority", "comparison"])
def test_pool3_with_one_part_empty_is_the_other_parts_order(tmp_path, which):
    works = [prio(n) for n in PRIORITY_IDS] if which == "priority" else [comp(n) for n in COMPARISON_IDS]
    b = make3(tmp_path, works)
    s = sample_of(b)
    other = "comparison" if which == "priority" else "priority"
    assert s["order"] == part_order(b, which)
    assert s["parts"][other] == 0 and s["parts"][which] == len(works)


# d. the fourth pool is ordered as the second pool is

def test_pool4_order_is_the_second_pool_style_order_under_the_pool4_seed(tmp_path):
    b = make4(tmp_path)
    cands, _ = read_candidates(b.out)
    rules = load_corpus_rules(b.p)
    expect, _ = sample_order(cands, dataclasses.replace(rules, seed=SEED4), frozenset())
    s = sample_of(b)
    assert s["order"] == expect and s["seed"] == SEED4 and s["eligible"] == 8
    assert expect != sample_order(cands, rules, frozenset())[0]
    assert "parts" not in s and "order_rule" not in s
    check_drawn_sample(b.out, b.p, b.rec)


# e. the harvest record must be the protocol's table

def _other_protocol(b, name, **kw):
    _, shas = earlier(b.tmp / name)
    q = protocol(b.tmp, shas, name=name, **kw)
    freeze_protocol(q, b.tmp / name / "FROZEN.json", dt.date(2026, 12, 19))
    return q, b.tmp / name / "FROZEN.json"


def test_a_pool3_harvest_made_for_other_phrases_is_not_sampled(tmp_path):
    b = make3(tmp_path, sample=False)
    q, rec = _other_protocol(b, "q", edit=lambda t: t.replace("health access", "health justice", 1))
    with pytest.raises(CorpusChanged, match="pool3"):
        draw_sample(b.out, q, rec, now=NOW)
    assert not (b.out / "sample.json").exists()


def test_a_pool4_harvest_made_for_another_country_is_not_sampled(tmp_path):
    b = make4(tmp_path, sample=False)
    q, rec = _other_protocol(b, "q", edit=lambda t: t.replace('author_country = "US"', 'author_country = "CA"'))
    with pytest.raises(CorpusChanged, match="pool4"):
        draw_sample(b.out, q, rec, now=NOW)


@pytest.mark.parametrize("pool", ["pool3", "pool4"])
def test_a_protocol_without_the_table_is_refused(tmp_path, pool):
    b = (make3 if pool == "pool3" else make4)(tmp_path, sample=False)
    q, rec = _other_protocol(b, "q", **{pool: False})
    with pytest.raises(CorpusChanged, match=pool):
        draw_sample(b.out, q, rec, now=NOW)


def test_a_harvest_under_other_corpus_rules_is_not_sampled(tmp_path):
    b = make3(tmp_path, sample=False)
    h = json.loads((b.out / "harvest.json").read_text(encoding="utf-8"))
    h["from_date"] = "1999-01-01"
    (b.out / "harvest.json").write_text(json.dumps(h), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="other corpus rules"):
        draw_sample(b.out, b.p, b.rec, now=NOW)


# f. no candidate may be in an earlier pool

@pytest.mark.parametrize("pool", ["pool3", "pool4"])
def test_a_candidate_in_an_earlier_pool_is_refused_at_sampling(tmp_path, monkeypatch, pool):
    b = (make3 if pool == "pool3" else make4)(tmp_path, sample=False)
    import table_check.corpus.sample as sample_mod
    seen = []
    real = sample_mod.earlier_pool_ids

    def spy(dirs, shas):
        seen.append(([Path(d).resolve() for d in dirs], list(shas)))
        real(dirs, shas)                                                    # the real check passes first
        return frozenset({"W1"})
    monkeypatch.setattr(sample_mod, "earlier_pool_ids", spy)
    with pytest.raises(CorpusChanged, match="in an earlier pool"):
        draw_sample(b.out, b.p, b.rec, now=NOW)
    assert seen[0][0] == [d.resolve() for d in b.dirs[:2]] and len(seen[0][1]) == 2
    assert not (b.out / "sample.json").exists()


@pytest.mark.parametrize("pool", ["pool3", "pool4"])
def test_an_earlier_pool_with_the_wrong_checksum_or_missing_is_refused(tmp_path, pool):
    b = (make3 if pool == "pool3" else make4)(tmp_path, sample=False)
    (b.dirs[1] / "candidates.jsonl").write_bytes(b'{"paper_id": "W77"}\n')
    with pytest.raises(CorpusChanged, match="not the one the protocol names"):
        draw_sample(b.out, b.p, b.rec, now=NOW)
    (b.dirs[1] / "candidates.jsonl").unlink()
    with pytest.raises(CorpusChanged, match="cannot be read"):
        draw_sample(b.out, b.p, b.rec, now=NOW)
    assert not (b.out / "sample.json").exists()


def test_a_third_pool_folder_changed_after_the_pool4_harvest_is_refused_at_sampling(tmp_path):
    b = make4(tmp_path, sample=False)
    h = json.loads((b.out / "harvest.json").read_text(encoding="utf-8"))
    assert h["third_pool_candidates_sha256"] == sha((b.dirs[2] / "candidates.jsonl").read_bytes())
    third_pool(tmp_path, b.p, ids=("W903", "W1"))                    # a consistent pool3 harvest, but not the one used
    with pytest.raises(CorpusChanged, match="third pool.*fourth pool's harvest"):
        draw_sample(b.out, b.p, b.rec, now=NOW)
    third_pool(tmp_path, b.p)                                         # back as it was: accepted
    draw_sample(b.out, b.p, b.rec, now=NOW)
    (b.dirs[2] / "candidates.jsonl").write_bytes(b'{"paper_id": "W4"}\n')   # altered without its harvest.json
    (b.out / "sample.json").unlink()
    with pytest.raises(CorpusChanged, match="third pool.*harvest.json records"):
        draw_sample(b.out, b.p, b.rec, now=NOW)
    assert not (b.out / "sample.json").exists()


def test_a_harvest_that_does_not_record_its_earlier_folders_is_refused(tmp_path):
    b = make3(tmp_path, sample=False)
    h = json.loads((b.out / "harvest.json").read_text(encoding="utf-8"))
    del h["earlier_pool_dirs"]
    (b.out / "harvest.json").write_text(json.dumps(h), encoding="utf-8")
    with pytest.raises(CorpusChanged, match="earlier pools"):
        draw_sample(b.out, b.p, b.rec, now=NOW)


# g. eligibility is the same as for the other pools

def test_ineligible_papers_are_left_out_of_the_pool3_order_and_counted(tmp_path):
    bad_version = prio(2)
    for loc in ("primary_location", "best_oa_location"):
        bad_version[loc]["version"] = "submittedVersion"
    retracted = comp(12)
    retracted["is_retracted"] = True
    works = [prio(1), bad_version, comp(11), retracted, comp(13)]
    dirs, shas = earlier(tmp_path)
    dirs = dirs[:2]
    p = protocol(tmp_path, shas)
    cal = ('[calibration]\nstatus = "APPROVED"\nseed = "c"\n\n[[papers]]\npaper_id = "W13"\ndoi = ""\n'
           'pmcid = ""\nkey_source = "hand"\nwithdrawn = false\n')
    (tmp_path / "p" / "cal.toml").write_text(cal, encoding="utf-8", newline="\n")
    append(p, f'\n[calibration]\npapers = "cal.toml"\npapers_sha256 = "{sha(cal.encode())}"\n')
    out = tmp_path / "pool3"
    harvest_pool3(p, out, dirs, FakeFetcher(scripted3(p, {("sleep patterns", 2012): [works]})), now=NOW)
    b = finish(tmp_path, p, dirs, out, True)
    s = sample_of(b)
    assert s["order"] == ["W1", "W11"] and s["eligible"] == 2 and s["candidates"] == 5
    assert s["ineligible"] == {"version": 1, "retracted": 1, "calibration": 1}
    assert s["parts"] == {"priority": 1, "comparison": 1}                  # eligible papers per part


# h. batches only, and what a batch holds

def serve(b):
    cands, _ = read_candidates(b.out)
    return FakeFetcher({c.pdf_url: FetchResult(200, "application/pdf", f"%PDF-1.7 {c.paper_id}".encode(), "x.org")
                        for c in cands})


@pytest.fixture
def world3(tmp_path, monkeypatch):
    b = make3(tmp_path, hand=True)
    monkeypatch.setattr(run, "pdf_text", lambda data: CC_BY)
    b.order = sample_of(b)["order"]
    return b


def test_a_pool3_folder_refuses_a_pilot_download(world3):
    with pytest.raises(CorpusChanged, match="third pool.*batches only"):
        download_sample(world3.out, world3.p, world3.rec, serve(world3), 5, now=NOW)


def test_a_pool4_folder_refuses_a_pilot_download(tmp_path):
    b = make4(tmp_path)
    with pytest.raises(CorpusChanged, match="fourth pool.*batches only"):
        download_sample(b.out, b.p, b.rec, serve(b), 5, now=NOW)


def test_a_batch_takes_the_next_papers_of_the_recorded_order_and_counts_them_by_part(world3):
    b = world3
    fk = serve(b)
    s = draw_batch(b.out, b.tmp / "b1", [b.out], 3, b.p, b.rec, fk, 100, now=NOW)
    assert [r["rank"] for r in load_record(b.tmp / "b1")] == [1, 2, 3] and (s.first_rank, s.last_rank) == (1, 3)
    cands = {c.paper_id: c for c in read_candidates(b.out)[0]}
    assert fk.requested == [cands[p].pdf_url for p in b.order[:3]]
    for r in load_record(b.tmp / "b1"):
        assert r["part"] == cands[r["paper_id"]].part and r["subfield_id"] == cands[r["paper_id"]].subfield_id
        assert r["topics"] == list(cands[r["paper_id"]].topics)
    corpus = json.loads((b.tmp / "b1" / "corpus.json").read_text(encoding="utf-8"))
    want = {"priority": 2, "comparison": 1}                                  # ranks 1 to 3 are P, C, P
    assert corpus["by_part"] == {"considered": want, "accepted": want}
    assert verify_corpus(b.tmp / "b1")[0] == []
    draw_batch(b.out, b.tmp / "b2", [b.out, b.tmp / "b1"], 3, b.p, b.rec, serve(b), 100, now=NOW)
    assert [r["rank"] for r in load_record(b.tmp / "b2")] == [4, 5, 6]
    assert json.loads((b.tmp / "b2" / "corpus.json").read_text(encoding="utf-8"))["by_part"] == {
        "considered": {"priority": 1, "comparison": 2}, "accepted": {"priority": 1, "comparison": 2}}


def test_a_failed_download_is_considered_but_not_accepted_in_the_batch_count_by_part(world3):
    b = world3
    fk = serve(b)
    cands = {c.paper_id: c for c in read_candidates(b.out)[0]}
    assert cands[b.order[0]].part == "priority"
    fk.responses[cands[b.order[0]].pdf_url] = FetchResult(404, "text/html", b"gone", "x.org")      # rank 1 fails
    s = draw_batch(b.out, b.tmp / "b1", [b.out], 3, b.p, b.rec, fk, 100, now=NOW)
    rows = load_record(b.tmp / "b1")
    assert [r["rank"] for r in rows] == [1, 2, 3, 4] and not rows[0]["accepted"] and s.accepted == 3
    corpus = json.loads((b.tmp / "b1" / "corpus.json").read_text(encoding="utf-8"))
    assert corpus["by_part"] == {"considered": {"priority": 2, "comparison": 2}, "accepted": {"priority": 1, "comparison": 2}}
    assert verify_corpus(b.tmp / "b1")[0] == []


def test_a_rerun_of_the_same_batch_gives_the_same_record(world3):
    b = world3
    draw_batch(b.out, b.tmp / "b1", [b.out], 3, b.p, b.rec, serve(b), 100, now=NOW)
    first = (b.tmp / "b1" / "papers.jsonl").read_bytes()
    draw_batch(b.out, b.tmp / "b1", [b.out], 3, b.p, b.rec, serve(b), 100, now=NOW)
    assert (b.tmp / "b1" / "papers.jsonl").read_bytes() == first


def test_a_pool3_folder_with_a_download_record_is_not_a_first_after_folder(world3):
    (world3.out / "corpus.json").write_text("{}", encoding="utf-8")
    with pytest.raises(CorpusChanged, match="third pool.*batches only"):
        draw_batch(world3.out, world3.tmp / "b1", [world3.out], 3, world3.p, world3.rec, serve(world3), 100, now=NOW)


def test_a_pool4_batch_has_the_subfield_and_no_part(tmp_path, monkeypatch):
    b = make4(tmp_path, hand=True)
    monkeypatch.setattr(run, "pdf_text", lambda data: CC_BY)
    draw_batch(b.out, b.tmp / "b1", [b.out], 3, b.p, b.rec, serve(b), 100, now=NOW)
    rows = load_record(b.tmp / "b1")
    assert all(r["subfield_id"] == EDU and "part" not in r for r in rows)
    corpus = json.loads((b.tmp / "b1" / "corpus.json").read_text(encoding="utf-8"))
    assert "by_part" not in corpus and verify_corpus(b.tmp / "b1")[0] == []


def test_a_pool3_paper_without_a_subfield_is_drawn_and_verified(tmp_path, monkeypatch):
    works = [prio(1), tw(2, "Structural noise study 2", subfield=None), comp(11)]
    b = make3(tmp_path, works, hand=True)
    monkeypatch.setattr(run, "pdf_text", lambda data: CC_BY)
    draw_batch(b.out, b.tmp / "b1", [b.out], 3, b.p, b.rec, serve(b), 100, now=NOW)
    rows = {r["paper_id"]: r for r in load_record(b.tmp / "b1")}
    assert rows["W2"]["subfield_id"] is None and rows["W2"]["part"] == "priority"
    assert verify_corpus(b.tmp / "b1")[0] == []


def test_the_hand_list_refuses_a_pool3_folder(tmp_path):
    from table_check.corpus.handlist import HandListError, make_hand_list
    b = make3(tmp_path, hand=True)
    with pytest.raises(HandListError, match="third pool"):
        make_hand_list(b.out, b.p)


# i. the first and second pools are unchanged: their own test files (not edited) cover them

def test_a_pool3_order_is_not_the_plain_seeded_order_of_all_papers(tmp_path):
    b = make3(tmp_path)
    cands, _ = read_candidates(b.out)
    rules = dataclasses.replace(load_corpus_rules(b.p), seed=SEED)
    assert sample_of(b)["order"] != sample_order(cands, rules, frozenset())[0]


# the harvest commands of the command line

@pytest.mark.parametrize("n", ["3", "4"])
def test_the_command_line_harvests_a_later_pool_with_its_earlier_folders(tmp_path, monkeypatch, capsys, n):
    import table_check.corpus.pools34 as m
    from table_check.__main__ import main
    got = {}

    def fake(protocol, out, dirs, fetcher):
        got.update(protocol=protocol, out=out, dirs=dirs)
        return m.PoolSummary(queries=3, requests=81, candidates=5, unparsed=0, left_out_earlier_pools=2, duplicates=1,
                             dropped_no_exact_phrase=4)
    monkeypatch.setattr(m, f"harvest_pool{n}", fake)
    assert main([f"corpus-harvest-pool{n}", str(tmp_path / "o"), "--earlier-pool", "e1", "--earlier-pool", "e2",
                 "--protocol", "pp.toml"]) == 0
    assert got == {"protocol": Path("pp.toml"), "out": tmp_path / "o", "dirs": [Path("e1"), Path("e2")]}
    text = capsys.readouterr().out
    assert "candidates: 5" in text and "left out (earlier pools): 2" in text
    assert ("dropped (no exact phrase): 4" in text) == (n == "3")
    with pytest.raises(SystemExit):
        main([f"corpus-harvest-pool{n}", str(tmp_path / "o")])             # at least one earlier pool is needed

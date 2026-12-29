# tests/corpus/test_pools34.py: the third and fourth pools (amendment 1.3 draft): loaders, queries, harvest (no network)
import datetime as dt, hashlib, json, re
import pytest
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.corpus.harvest import HarvestExists, HarvestFailed
from table_check.corpus.openalex import (Pool2Candidate, Pool3Candidate, candidate_from_dict, candidate_to_dict,
                                         pool3_works_url, pool4_works_url)
from table_check.corpus.pool2 import load_pool2, year_slices
from table_check.corpus.pools34 import harvest_pool3, harvest_pool4, load_pool3, load_pool4
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.sample import read_candidates
from tests.corpus.fixtures import work, write_protocol

NOW = lambda: dt.datetime(2026, 12, 19, 8, 0, tzinfo=dt.timezone.utc)
LAST_YEAR = 2026
EDU, HEA = "3304", "2739"
PHRASES = ("sleep patterns", "health access", "structural noise")
PRIORITY = ("structural noise",)
TOPICS = (("Patterns", ("sleep patterns",)), ("Access", ("health access",)))
SEED = "p3-seed"


def sha(b): return hashlib.sha256(b).hexdigest()


def page(count, works):
    body = json.dumps({"meta": {"count": count, "per_page": 200}, "results": works}).encode()
    return FetchResult(200, "application/json", body, "api.openalex.org")


def tw(n, title=None, abstract=None, subfield=EDU):
    """A work with a given title and abstract (as OpenAlex's inverted index) and a primary topic."""
    o = work(n, journal_id="S77", journal_name="Some Journal")
    if title is not None:
        o["display_name"] = title
    if abstract is not None:
        idx = {}
        for pos, word in enumerate(abstract.split()):
            idx.setdefault(word, []).append(pos)
        o["abstract_inverted_index"] = idx
    if subfield is not None:
        o["primary_topic"] = {"id": "https://openalex.org/T1", "subfield": {"id": f"https://openalex.org/subfields/{subfield}"}}
    return o


def earlier(tmp_path, n=3):
    """n earlier pool folders; the first holds W900 and W901, the second W902, the third W903.
    Both tables name the first two; the third folder is overwritten by ``third_pool`` with a harvest of the third pool."""
    dirs, shas = [], []
    for i in range(n):
        d = tmp_path / f"earlier{i}"
        d.mkdir(parents=True, exist_ok=True)
        ids = ("W900", "W901") if i == 0 else (f"W{901 + i}",)
        (d / "candidates.jsonl").write_bytes("".join(json.dumps({"paper_id": x}) + "\n" for x in ids).encode())
        dirs.append(d)
        shas.append(sha((d / "candidates.jsonl").read_bytes()))
    return dirs, shas


def third_pool(tmp_path, p, ids=("W903",), name="earlier2"):
    """The folder the fourth pool takes as the third pool's: a pool3 harvest.json (the protocol's own record) and a
    candidates.jsonl of ``ids``, written by hand. Call it after ``protocol``, whose [pool3] table it needs."""
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps({"paper_id": x}) + "\n" for x in ids).encode()
    (d / "candidates.jsonl").write_bytes(data)
    (d / "harvest.json").write_text(json.dumps({"pool": "pool3", "pool3": load_pool3(p).record(),
                                                "candidates_sha256": sha(data)}), encoding="utf-8")
    return d


def toml_list(xs): return "[" + ", ".join(json.dumps(x) for x in xs) + "]"


def tables(shas, pool3=True, pool4=True, topics=True):
    t = ""
    if pool3:
        t += (f'\n[pool3]\nseed = "{SEED}"\nphrases = {toml_list(PHRASES)}\npriority_phrases = {toml_list(PRIORITY)}\n'
              f'earlier_pools_candidates_sha256 = {toml_list(shas[:2])}\n')
    if pool4:
        t += (f'\n[pool4]\nseed = "p4-seed"\nsubfields = [{{ id = "{EDU}", name = "Education" }}]\nauthor_country = "US"\n'
              f'earlier_pools_candidates_sha256 = {toml_list(shas[:2])}\n')
    if topics:
        for name, phrases in TOPICS:
            t += f'\n[[topic]]\nname = "{name}"\nphrases = {toml_list(phrases)}\n'
    return t


def protocol(tmp_path, shas, name="p", edit=None, **kw):
    p = write_protocol(tmp_path / name, approved=True)
    text = tables(shas, **kw)
    if edit:
        text = edit(text)
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


# ---- loaders

def test_the_loaders_read_the_tables(tmp_path):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas)
    r3, r4 = load_pool3(p), load_pool4(p)
    assert r3.seed == SEED and r3.phrases == PHRASES and r3.priority_phrases == PRIORITY
    assert r3.earlier_pools_candidates_sha256 == tuple(shas[:2]) and r4.earlier_pools_candidates_sha256 == tuple(shas[:2]) and r3.topics[0] == ("Patterns", ("sleep patterns",))
    assert r4.subfields == ((EDU, "Education"),) and r4.author_country == "US" and r4.topics == r3.topics
    assert r3.record()["phrases"] == list(PHRASES) and r4.record()["author_country"] == "US"
    assert r4.record()["topics"][1] == {"name": "Access", "phrases": ["health access"]}
    with pytest.raises(Exception):
        r3.seed = "x"                                                      # frozen


def test_an_absent_table_gives_none(tmp_path):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas, pool3=False, pool4=False, topics=False)
    assert load_pool3(p) is None and load_pool4(p) is None


def test_the_second_pools_loader_and_the_corpus_rules_still_read_a_protocol_with_the_new_tables(tmp_path):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas)                                           # has [pool3], [pool4], [[topic]], and no [pool2]
    assert load_pool2(p) is None and load_corpus_rules(p).sample_size == 3
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(f'\n[pool2]\nseed = "s"\nfirst_pool_candidates_sha256 = "{"a" * 64}"\n'
                'publishers = [{ id = "P1", name = "Pub" }]\nsubfields = [{ id = "3312", name = "Soc" }]\n'
                '\n[[pool2.topic]]\nname = "T"\nphrases = ["x"]\n')
    assert load_pool2(p).seed == "s" and load_pool3(p).seed == SEED


def _drop_line(prefix):
    return lambda text: "\n".join(l for l in text.split("\n") if not l.startswith(prefix))


@pytest.mark.parametrize("key", ["seed", "phrases", "priority_phrases", "earlier_pools_candidates_sha256"])
def test_a_missing_pool3_key_is_refused(tmp_path, key):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas, edit=_drop_line(key + " ") if key != "seed" else _drop_line("seed = \"p3"))
    with pytest.raises(ValueError, match="pool3"):
        load_pool3(p)


@pytest.mark.parametrize("key", ["seed", "subfields", "author_country", "earlier_pools_candidates_sha256"])
def test_a_missing_pool4_key_is_refused(tmp_path, key):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas, edit=_drop_line(key + " ") if key != "seed" else _drop_line('seed = "p4'))
    with pytest.raises(ValueError, match="pool4"):
        load_pool4(p)


def test_an_unknown_key_is_refused(tmp_path):
    _, shas = earlier(tmp_path)
    p3 = protocol(tmp_path, shas, name="a", edit=lambda t: t.replace('[pool3]\n', '[pool3]\nextra = 1\n'))
    p4 = protocol(tmp_path, shas, name="b", edit=lambda t: t.replace('[pool4]\n', '[pool4]\nextra = 1\n'))
    with pytest.raises(ValueError, match="pool3"):
        load_pool3(p3)
    with pytest.raises(ValueError, match="pool4"):
        load_pool4(p4)


def test_priority_phrases_must_be_phrases(tmp_path):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas, edit=lambda t: t.replace('priority_phrases = ["structural noise"]',
                                                          'priority_phrases = ["noise"]'))
    with pytest.raises(ValueError, match="priority"):
        load_pool3(p)


@pytest.mark.parametrize("bad", ['say "no"', "a, b", "a|b", "a:b", "a\\b", " lead", "", "health access"])
def test_a_bad_phrase_is_refused(tmp_path, bad):
    _, shas = earlier(tmp_path)
    phrases = list(PHRASES) + [bad]                                        # the last is a repeat in the final case
    p = protocol(tmp_path, shas, edit=lambda t: t.replace(f"phrases = {toml_list(PHRASES)}", f"phrases = {toml_list(phrases)}"))
    with pytest.raises(ValueError, match="pool3"):
        load_pool3(p)


def _set_shas(text, header, shas):
    """The checksum line of the table that starts at ``header``, replaced."""
    head, tail = text.split(header, 1)
    return head + header + re.sub(r"earlier_pools_candidates_sha256 = .*", "earlier_pools_candidates_sha256 = " + toml_list(shas),
                                  tail, count=1)


@pytest.mark.parametrize("n", [1, 3])
def test_pool3_needs_exactly_two_earlier_checksums(tmp_path, n):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas, edit=lambda t: _set_shas(t, "[pool3]", shas[:n]))
    with pytest.raises(ValueError, match=r"pool3.*exactly 2"):
        load_pool3(p)


@pytest.mark.parametrize("n", [1, 3])
def test_pool4_needs_exactly_two_earlier_checksums(tmp_path, n):
    _, shas = earlier(tmp_path, 4)
    p = protocol(tmp_path, shas, edit=lambda t: _set_shas(t, "[pool4]", shas[:n]))
    with pytest.raises(ValueError, match=r"pool4.*exactly 2"):
        load_pool4(p)
    assert load_pool3(p).earlier_pools_candidates_sha256 == tuple(shas[:2])


def test_empty_lists_and_bad_checksums_are_refused(tmp_path):
    _, shas = earlier(tmp_path)
    for name, old, new in (("a", f"phrases = {toml_list(PHRASES)}", "phrases = []"),
                           ("b", 'priority_phrases = ["structural noise"]', "priority_phrases = []"),
                           ("c", None, "earlier_pools_candidates_sha256 = []"),
                           ("d", None, 'earlier_pools_candidates_sha256 = ["ABC"]')):
        p = protocol(tmp_path, shas, name=name, edit=lambda t, o=old, n=new: (
            re.sub(r"earlier_pools_candidates_sha256 = .*", n, t) if o is None else t.replace(o, n)))
        with pytest.raises(ValueError, match="pool3"):
            load_pool3(p)
        with pytest.raises(ValueError, match="pool4"):
            load_pool4(p) if name in "cd" else (_ for _ in ()).throw(ValueError("pool4"))


@pytest.mark.parametrize("bad", ["us", "USA", "U", "U1", "ÜS"])
def test_a_bad_country_is_refused(tmp_path, bad):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas, edit=lambda t: t.replace('author_country = "US"', f'author_country = "{bad}"'))
    with pytest.raises(ValueError, match="pool4"):
        load_pool4(p)


def test_topics_are_needed_and_checked(tmp_path):
    _, shas = earlier(tmp_path)
    with pytest.raises(ValueError, match="topic"):
        load_pool3(protocol(tmp_path, shas, name="a", topics=False))
    with pytest.raises(ValueError, match="topic"):
        load_pool4(protocol(tmp_path, shas, name="b", edit=lambda t: t.replace('name = "Access"', 'name = "Patterns"')))


# ---- queries

BASE = "https://api.openalex.org/works?filter="
TAIL = ("type:article,best_oa_location.license:cc-by|cc-by-sa|cc-by-nd|cc-by-nc|cc-by-nc-sa|cc-by-nc-nd|public-domain"
        "&select=id,doi,display_name,publication_date,type,language,is_retracted,is_paratext,primary_location,"
        "best_oa_location,abstract_inverted_index")


def test_the_pool3_query_text_is_exact(tmp_path):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas)
    rules = load_corpus_rules(p)
    u = pool3_works_url("sleep patterns", "2012-01-01", "2012-12-31", rules, 2)
    assert u == (BASE + 'title_and_abstract.search:%22sleep%20patterns%22,from_publication_date:2012-01-01,'
                 'to_publication_date:2012-12-31,' + TAIL + ",primary_topic&sort=publication_date:asc&per_page=200&page=2")
    assert "cursor" not in u and "+" not in u.split("?")[1].replace("|", "").replace(",primary", "")
    u1 = pool3_works_url("COVID-19 & race", "2012-01-01", "2012-01-31", rules, 1)
    assert "title_and_abstract.search:%22COVID-19%20%26%20race%22," in u1


def test_the_pool4_query_text_is_exact(tmp_path):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas)
    rules = load_corpus_rules(p)
    u = pool4_works_url(EDU, "US", "2012-01-01", "2012-12-31", rules, 3)
    assert u == (BASE + 'primary_topic.subfield.id:3304,institutions.country_code:us,from_publication_date:2012-01-01,'
                 'to_publication_date:2012-12-31,' + TAIL + "&sort=publication_date:asc&per_page=200&page=3")
    assert "cursor" not in u


@pytest.mark.parametrize("bad", ['a"b', "a,b", "a|b", "a:b", "a\\b"])
def test_the_pool3_query_refuses_a_phrase_that_would_break_the_filter(tmp_path, bad):
    _, shas = earlier(tmp_path)
    rules = load_corpus_rules(protocol(tmp_path, shas))
    with pytest.raises(ValueError):
        pool3_works_url(bad, "2012-01-01", "2012-12-31", rules, 1)


# ---- harvest helpers

def slices(p):
    return [(y, a, b) for y, a, b in year_slices(load_corpus_rules(p).from_date, LAST_YEAR)]


def u3(p, phrase, year, page_no=1):
    rules = load_corpus_rules(p)
    (_, a, b), = [s for s in slices(p) if s[0] == year]
    return pool3_works_url(phrase, a, b, rules, page_no)


def u3m(p, phrase, year, month, page_no=1):
    import calendar
    rules = load_corpus_rules(p)
    last = calendar.monthrange(year, month)[1]
    return pool3_works_url(phrase, f"{year}-{month:02d}-01", f"{year}-{month:02d}-{last:02d}", rules, page_no)


def u4(p, year, page_no=1):
    rules = load_corpus_rules(p)
    (_, a, b), = [s for s in slices(p) if s[0] == year]
    return pool4_works_url(EDU, "US", a, b, rules, page_no)


def u4m(p, year, month, page_no=1):
    import calendar
    rules = load_corpus_rules(p)
    last = calendar.monthrange(year, month)[1]
    return pool4_works_url(EDU, "US", f"{year}-{month:02d}-01", f"{year}-{month:02d}-{last:02d}", rules, page_no)


def scripted3(p, spec):
    """Every phrase and year answers with no works, except spec[(phrase, year)]: a list of pages."""
    out = {}
    for ph in PHRASES:
        for year, *_ in slices(p):
            pages = spec.get((ph, year), [[]])
            total = sum(len(x) for x in pages)
            for n, works in enumerate(pages, start=1):
                out[u3(p, ph, year, n)] = page(total, works)
    return out


def scripted4(p, spec):
    out = {}
    for year, *_ in slices(p):
        pages = spec.get(year, [[]])
        total = sum(len(x) for x in pages)
        for n, works in enumerate(pages, start=1):
            out[u4(p, year, n)] = page(total, works)
    return out


def setup3(tmp_path, spec):
    """The third pool's protocol and its two earlier folders (the third folder exists too: tmp_path / "earlier2")."""
    dirs, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas)
    third_pool(tmp_path, p)
    return p, dirs[:2], FakeFetcher(scripted3(p, spec))


def three(tmp_path):
    return [tmp_path / f"earlier{i}" for i in range(3)]


def out_of(tmp_path):
    return tmp_path / "out"


# ---- pool 3

def test_a_work_without_an_exact_phrase_is_dropped_and_counted_and_a_variant_is_kept(tmp_path):
    spec = {("sleep patterns", 2012): [[tw(1, "Sleepily patterned outcomes in care"),
                                           tw(2, "Sleep  Patterns in the clinic"),
                                           tw(3, "Study", "We find SLEEP\u2013PATTERNS here"),     # en dash, not a space: no match
                                           tw(4, "Study", "Note that sleep\u00a0patterns persist"),
                                           tw(5, "Sleep patternsx run on")]]}
    p, dirs, fk = setup3(tmp_path, spec)
    s = harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    cands, h = read_candidates(out_of(tmp_path))
    assert [c.paper_id for c in cands] == ["W2", "W4"]
    assert h["totals"]["dropped_no_exact_phrase"] == 3 and h["totals"]["candidates"] == 2
    assert h["per_slice"]["sleep patterns|2012"]["dropped_no_exact_phrase"] == 3
    assert h["per_slice"]["sleep patterns|2012"]["count"] == 5
    assert s.candidates == 2 and s.dropped_no_exact_phrase == 3
    assert all(isinstance(c, Pool3Candidate) and c.pool_phrases == ("sleep patterns",) for c in cands)


def test_a_dash_variant_inside_a_phrase_is_kept(tmp_path):
    ph = ("sleep patterns", "health-access", "structural noise")
    import table_check.corpus.pools34 as m
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas, edit=lambda t: t.replace(toml_list(PHRASES), toml_list(ph)))
    answers = {}
    for phrase in ph:
        for year, *_ in slices(p):
            answers[pool3_works_url(phrase, *[x for x in slices(p) if x[0] == year][0][1:], load_corpus_rules(p), 1)] = \
                page(1 if (phrase, year) == ("health-access", 2012) else 0,
                     [tw(1, "On health\u2010access gaps")] if (phrase, year) == ("health-access", 2012) else [])
    dirs = [tmp_path / "earlier0", tmp_path / "earlier1"]
    harvest_pool3(p, out_of(tmp_path), dirs, FakeFetcher(answers), now=NOW)
    assert [c.paper_id for c in read_candidates(out_of(tmp_path))[0]] == ["W1"]


def test_a_work_from_two_queries_is_kept_once_with_both_phrases(tmp_path):
    w1 = tw(1, "Sleep patterns and health access", None)
    spec = {("sleep patterns", 2012): [[w1]], ("health access", 2012): [[w1]],
            ("sleep patterns", 2013): [[tw(7, "Sleep patterns only")]]}
    p, dirs, fk = setup3(tmp_path, spec)
    s = harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    cands, h = read_candidates(out_of(tmp_path))
    by = {c.paper_id: c for c in cands}
    assert s.duplicates == 1 and h["totals"]["duplicates"] == 1 and len(cands) == 2
    assert by["W1"].pool_phrases == ("sleep patterns", "health access")        # protocol order
    assert h["per_slice"]["health access|2012"]["duplicates"] == 1
    assert h["totals"]["by_phrase"] == {"sleep patterns": 2, "health access": 1, "structural noise": 0}


def test_part_is_priority_when_a_priority_phrase_is_in_the_title_or_the_abstract(tmp_path):
    spec = {("sleep patterns", 2012): [[tw(1, "Sleep patterns in care"),
                                           tw(2, "Sleep patterns", "A study of structural noise in care"),
                                           tw(3, "Structural noise and sleep patterns")]],
            ("health access", 2012): [[tw(4, "Health access", "nothing more")]]}
    p, dirs, fk = setup3(tmp_path, spec)
    harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    cands, h = read_candidates(out_of(tmp_path))
    assert {c.paper_id: c.part for c in cands} == {"W1": "comparison", "W2": "priority", "W3": "priority", "W4": "comparison"}
    assert h["totals"]["by_part"] == {"priority": 2, "comparison": 2}
    assert {c.paper_id: c.topics for c in cands}["W4"] == ("Access",)
    assert {c.paper_id: c.topics for c in cands}["W1"] == ("Patterns",)
    assert h["by_topic"] == {"Patterns": 3, "Access": 1}


def test_phrases_are_searched_in_the_title_and_abstract_alone_not_across_them(tmp_path):
    spec = {("sleep patterns", 2012): [[tw(1, "Study of sleep", "patterns in care")]]}
    p, dirs, fk = setup3(tmp_path, spec)
    harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    assert read_candidates(out_of(tmp_path))[0] == []


def test_the_subfield_comes_from_the_works_own_topic_or_is_none(tmp_path):
    spec = {("sleep patterns", 2012): [[tw(1, "Sleep patterns", subfield=HEA), tw(2, "Sleep patterns", subfield=None)]]}
    p, dirs, fk = setup3(tmp_path, spec)
    harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    cands, h = read_candidates(out_of(tmp_path))
    assert {c.paper_id: c.subfield_id for c in cands} == {"W1": HEA, "W2": None}
    assert h["by_subfield"] == {HEA: 1, "none": 1}
    rec = candidate_to_dict(cands[1])
    assert rec["subfield_id"] is None and rec["pool_phrases"] == ["sleep patterns"] and candidate_from_dict(rec) == cands[1]


def test_the_record_and_the_files_of_a_pool3_harvest(tmp_path):
    spec = {("sleep patterns", 2012): [[tw(1, "Sleep patterns"), tw(2, "Sleep patterns")]]}
    p, dirs, fk = setup3(tmp_path, spec)
    harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    h = json.loads((out_of(tmp_path) / "harvest.json").read_text(encoding="utf-8"))
    assert h["pool"] == "pool3" and h["pool3"]["phrases"] == list(PHRASES) and h["retrieved_utc"] == "2026-12-19T08:00:00Z"
    assert h["from_date"] == "2000-01-01" and h["work_type"] == "article" and "cc-by" in h["filter_licences"]
    assert len(h["requests"]) == 3 * 27 and len(fk.requested) == 81 and h["requests"][0]["url"] == fk.requested[0]
    for r in h["requests"]:
        assert sha((out_of(tmp_path) / r["file"]).read_bytes()) == r["sha256"]
    assert len({r["file"] for r in h["requests"]}) == len(h["requests"])
    assert h["by_licence"] == {"cc-by": 2} and h["by_version"] == {"publishedVersion": 2}
    assert h["abstracts"] == {"present": 0, "absent": 2, "unreadable": 0} and h["totals"]["unparsed"] == 0
    assert h["candidates_sha256"] == sha((out_of(tmp_path) / "candidates.jsonl").read_bytes())
    assert len(h["per_slice"]) == 81
    assert h["pool3"]["earlier_pools_candidates_sha256"] == [sha((d / "candidates.jsonl").read_bytes()) for d in dirs]


def test_a_second_harvest_into_the_same_folder_is_refused(tmp_path):
    p, dirs, fk = setup3(tmp_path, {})
    harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    with pytest.raises(HarvestExists):
        harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    p4dirs, shas = dirs, None
    fk4 = FakeFetcher(scripted4(p, {}))
    harvest_pool4(p, tmp_path / "out4", three(tmp_path), fk4, now=NOW)
    with pytest.raises(HarvestExists):
        harvest_pool4(p, tmp_path / "out4", three(tmp_path), fk4, now=NOW)


def test_earlier_pool_works_are_left_out_and_counted_in_both_pools(tmp_path):
    spec3 = {("sleep patterns", 2012): [[tw(900, "Sleep patterns"), tw(902, "Sleep patterns"),
                                            tw(1, "Sleep patterns")]]}
    p, dirs, fk = setup3(tmp_path, spec3)
    s = harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    cands, h = read_candidates(out_of(tmp_path))
    assert [c.paper_id for c in cands] == ["W1"] and s.left_out_earlier_pools == 2 and h["totals"]["left_out_earlier_pools"] == 2
    assert h["per_slice"]["sleep patterns|2012"]["left_out_earlier_pools"] == 2
    fk4 = FakeFetcher(scripted4(p, {2012: [[tw(901), tw(5)]]}))
    s4 = harvest_pool4(p, tmp_path / "out4", three(tmp_path), fk4, now=NOW)
    cands4, h4 = read_candidates(tmp_path / "out4")
    assert [c.paper_id for c in cands4] == ["W5"] and s4.left_out_earlier_pools == 1 and h4["totals"]["left_out_earlier_pools"] == 1


def _fresh4(tmp_path, spec=None):
    p, _, fk = setup3(tmp_path, spec or {})
    return p, three(tmp_path), FakeFetcher(scripted4(p, {}))


def _refused4(tmp_path, p, dirs, fk):
    with pytest.raises(HarvestFailed) as e:
        harvest_pool4(p, tmp_path / "out4", dirs, fk, now=NOW)
    assert fk.requested == [] and not (tmp_path / "out4").exists()
    return str(e.value)


def test_pool4_leaves_out_a_paper_that_is_in_the_third_pools_folder_and_records_its_checksum(tmp_path):
    p, dirs, fk = _fresh4(tmp_path)
    third_pool(tmp_path, p, ids=("W903", "W77"))
    fk = FakeFetcher(scripted4(p, {2012: [[tw(77), tw(5)]]}))
    s4 = harvest_pool4(p, tmp_path / "out4", dirs, fk, now=NOW)
    cands, h = read_candidates(tmp_path / "out4")
    assert [c.paper_id for c in cands] == ["W5"] and s4.left_out_earlier_pools == 1
    assert h["third_pool_candidates_sha256"] == sha((dirs[2] / "candidates.jsonl").read_bytes())
    assert len(h["earlier_pool_dirs"]) == 3 and h["pool4"]["earlier_pools_candidates_sha256"] == [sha((d / "candidates.jsonl").read_bytes()) for d in dirs[:2]]


def test_pool4_refuses_a_third_folder_that_is_a_pool2_harvest(tmp_path):
    p, dirs, fk = _fresh4(tmp_path)
    h = json.loads((dirs[2] / "harvest.json").read_text(encoding="utf-8"))
    h["pool"] = "pool2"
    (dirs[2] / "harvest.json").write_text(json.dumps(h), encoding="utf-8")
    assert "not a harvest of the third pool" in _refused4(tmp_path, p, dirs, fk)


def test_pool4_refuses_a_third_folder_whose_pool3_record_differs_from_the_protocols(tmp_path):
    p, dirs, fk = _fresh4(tmp_path)
    h = json.loads((dirs[2] / "harvest.json").read_text(encoding="utf-8"))
    h["pool3"]["phrases"] = h["pool3"]["phrases"][:-1]
    (dirs[2] / "harvest.json").write_text(json.dumps(h), encoding="utf-8")
    assert "other [pool3] rules" in _refused4(tmp_path, p, dirs, fk)


def test_pool4_refuses_a_third_folder_whose_candidates_changed_after_its_harvest(tmp_path):
    p, dirs, fk = _fresh4(tmp_path)
    (dirs[2] / "candidates.jsonl").write_bytes(b'{"paper_id": "W903"}\n{"paper_id": "W5"}\n')
    assert "not the one its harvest.json records" in _refused4(tmp_path, p, dirs, fk)


def test_pool4_refuses_a_third_folder_with_no_harvest_json_or_no_candidates(tmp_path):
    p, dirs, fk = _fresh4(tmp_path)
    (dirs[2] / "harvest.json").unlink()
    assert "harvest.json cannot be read" in _refused4(tmp_path, p, dirs, fk)
    third_pool(tmp_path, p)
    (dirs[2] / "candidates.jsonl").unlink()
    assert "candidates.jsonl cannot be read" in _refused4(tmp_path, p, dirs, fk)


def test_pool4_refuses_a_missing_third_folder_or_a_wrong_number_of_folders(tmp_path):
    p, dirs, fk = _fresh4(tmp_path)
    assert "harvest.json cannot be read" in _refused4(tmp_path, p, dirs[:2] + [tmp_path / "nowhere"], fk)
    assert "3 earlier folders" in _refused4(tmp_path, p, dirs[:2], fk)
    assert "3 earlier folders" in _refused4(tmp_path, p, dirs + [dirs[0]], fk)


def test_pool4_refuses_a_third_folder_when_the_protocol_has_no_pool3_table(tmp_path):
    p, dirs, fk = _fresh4(tmp_path)
    q = protocol(tmp_path, [sha((d / "candidates.jsonl").read_bytes()) for d in dirs], name="nop3", pool3=False)
    assert "no [pool3] table" in _refused4(tmp_path, q, dirs, fk)


def test_a_work_of_the_third_earlier_folder_is_left_out_of_pool4(tmp_path):
    p, _, _ = setup3(tmp_path, {})
    fk4 = FakeFetcher(scripted4(p, {2012: [[tw(903), tw(5)]]}))                  # W903 is the third folder's (the third pool's)
    s4 = harvest_pool4(p, tmp_path / "out4", three(tmp_path), fk4, now=NOW)
    cands, h = read_candidates(tmp_path / "out4")
    assert [c.paper_id for c in cands] == ["W5"] and s4.left_out_earlier_pools == 1
    assert h["totals"]["left_out_earlier_pools"] == 1 and len(h["earlier_pool_dirs"]) == 3


def test_a_work_with_an_unreadable_abstract_and_no_phrase_in_its_title_is_counted_apart(tmp_path):
    def unreadable(n, title):
        o = tw(n, title)
        o["abstract_inverted_index"] = {"sleep": [0, 1], "patterns": [1]}      # position 1 twice: unreadable
        return o
    spec = {("sleep patterns", 2012): [[unreadable(1, "A study of care"), unreadable(2, "Sleep patterns in care"),
                                           tw(3, "A study of care"), tw(4, "Sleep patterns")]]}
    p, dirs, fk = setup3(tmp_path, spec)
    s = harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    cands, h = read_candidates(out_of(tmp_path))
    assert [c.paper_id for c in cands] == ["W2", "W4"]
    assert h["totals"]["dropped_abstract_unreadable"] == 1 and h["totals"]["dropped_no_exact_phrase"] == 1
    e = h["per_slice"]["sleep patterns|2012"]
    assert e["dropped_abstract_unreadable"] == 1 and e["dropped_no_exact_phrase"] == 1
    assert s.dropped_abstract_unreadable == 1 and s.dropped_no_exact_phrase == 1 and s.candidates == 2


def test_the_relative_paths_are_worked_out_before_any_request_or_file(tmp_path, monkeypatch):
    import table_check.corpus.pools34 as m
    p, dirs, fk = setup3(tmp_path, {})

    def other_drive(*a, **k):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")
    monkeypatch.setattr(m.os.path, "relpath", other_drive)
    with pytest.raises(HarvestFailed, match="same drive"):
        harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    assert fk.requested == [] and not (out_of(tmp_path) / "candidates.jsonl").exists() and not out_of(tmp_path).exists()


def test_the_totals_count_distinct_works_and_the_slices_count_hits(tmp_path):
    earlier_work = tw(900, "Sleep patterns and health access")
    dropped_work = tw(8, "Nothing relevant")
    spec = {("sleep patterns", 2012): [[earlier_work, dropped_work, tw(1, "Sleep patterns")]],
            ("health access", 2012): [[earlier_work, dropped_work]]}
    p, dirs, fk = setup3(tmp_path, spec)
    s = harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    h = json.loads((out_of(tmp_path) / "harvest.json").read_text(encoding="utf-8"))
    assert h["totals"]["left_out_earlier_pools"] == 1 and h["totals"]["dropped_no_exact_phrase"] == 1
    for ph in ("sleep patterns", "health access"):
        assert h["per_slice"][f"{ph}|2012"]["left_out_earlier_pools"] == 1
        assert h["per_slice"][f"{ph}|2012"]["dropped_no_exact_phrase"] == 1
    assert s.left_out_earlier_pools == 1 and s.dropped_no_exact_phrase == 1 and s.duplicates == 0


@pytest.mark.parametrize("kind", ["sha", "fewer", "more", "unreadable"])
@pytest.mark.parametrize("pool", [3, 4])
def test_earlier_pool_checks_come_before_any_request(tmp_path, kind, pool):
    p, _, fk = setup3(tmp_path, {})
    dirs = three(tmp_path)[:2 if pool == 3 else 3]
    if kind == "sha":
        (dirs[1] / "candidates.jsonl").write_bytes(b'{"paper_id": "W1"}\n')
    elif kind == "fewer":
        dirs = dirs[:-1]
    elif kind == "more":
        dirs = dirs + [dirs[0]]
    else:
        dirs = [dirs[0], tmp_path / "nowhere"] + dirs[2:]
    fn = harvest_pool3 if pool == 3 else harvest_pool4
    with pytest.raises(HarvestFailed):
        fn(p, out_of(tmp_path), dirs, fk, now=NOW)
    assert fk.requested == [] and not out_of(tmp_path).exists()


def test_a_folder_order_that_does_not_match_the_protocol_is_refused(tmp_path):
    p, dirs, fk = setup3(tmp_path, {})
    with pytest.raises(HarvestFailed):
        harvest_pool3(p, out_of(tmp_path), dirs[::-1], fk, now=NOW)
    assert fk.requested == []


def test_a_year_over_ten_thousand_is_queried_by_month_in_pool3(tmp_path):
    ph = "sleep patterns"
    p, dirs, fk = setup3(tmp_path, {})
    fk.responses[u3(p, ph, 2012)] = page(10_001, [tw(1, "Sleep patterns")])      # its works are discarded
    for m in range(1, 13):
        fk.responses[u3m(p, ph, 2012, m)] = page(0, [])
    fk.responses[u3m(p, ph, 2012, 3)] = page(2, [tw(2, "Sleep patterns"), tw(3, "Sleep patterns")])
    s = harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    i = fk.requested.index(u3(p, ph, 2012))
    assert fk.requested[i + 1:i + 13] == [u3m(p, ph, 2012, m) for m in range(1, 13)]
    assert fk.requested[i + 13] == u3(p, ph, 2013)
    assert "to_publication_date:2012-02-29" in u3m(p, ph, 2012, 2)                 # 2012 is a leap year
    cands, h = read_candidates(out_of(tmp_path))
    assert [c.paper_id for c in cands] == ["W2", "W3"] and s.candidates == 2
    assert h["per_slice"]["sleep patterns|2012"]["split_by_month"] is True
    assert h["per_slice"]["sleep patterns|2012-03"]["parsed"] == 2
    files = [r["file"] for r in h["requests"]]
    assert len(set(files)) == len(files) and len(files) == 81 + 12


def test_a_month_over_ten_thousand_fails_in_pool3(tmp_path):
    ph = "sleep patterns"
    p, dirs, fk = setup3(tmp_path, {})
    fk.responses[u3(p, ph, 2012)] = page(10_001, [tw(1, "Sleep patterns")])
    for m in range(1, 13):
        fk.responses[u3m(p, ph, 2012, m)] = page(0, [])
    fk.responses[u3m(p, ph, 2012, 5)] = page(10_001, [tw(2, "Sleep patterns")])
    with pytest.raises(HarvestFailed, match="2012-05"):
        harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    assert fk.requested[-1] == u3m(p, ph, 2012, 5)


def test_the_first_year_is_split_from_the_rules_date(tmp_path):
    _, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas)
    text = p.read_text(encoding="utf-8").replace('from_date = "2000-01-01"', 'from_date = "2000-07-15"')
    p.write_text(text, encoding="utf-8", newline="\n")
    ph = "sleep patterns"
    dirs = [tmp_path / "earlier0", tmp_path / "earlier1"]
    ans = {}
    for phrase in PHRASES:
        for year, a, b in slices(p):
            ans[pool3_works_url(phrase, a, b, load_corpus_rules(p), 1)] = page(0, [])
    rules = load_corpus_rules(p)
    ans[pool3_works_url(ph, "2000-07-15", "2000-12-31", rules, 1)] = page(10_001, [])
    for m in range(7, 13):
        first = "2000-07-15" if m == 7 else f"2000-{m:02d}-01"
        last = {7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}[m]
        ans[pool3_works_url(ph, first, f"2000-{m:02d}-{last}", rules, 1)] = page(0, [])
    fk = FakeFetcher(ans)
    harvest_pool3(p, out_of(tmp_path), dirs, fk, now=NOW)
    assert pool3_works_url(ph, "2000-07-15", "2000-07-31", rules, 1) in fk.requested
    assert len([u for u in fk.requested if "2000-" in u.split("to_publication_date")[0].split("from_publication_date")[-1]
                and ph.replace(" ", "%20") in u]) == 7


# ---- pool 4

def setup4(tmp_path, spec):
    dirs, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas)
    third_pool(tmp_path, p)
    return p, dirs, FakeFetcher(scripted4(p, spec))


def test_pool4_candidates_carry_subfield_and_topics_and_the_query_has_the_country(tmp_path):
    spec = {2012: [[tw(1, "Health access in schools"), tw(2, "Plain paper")]], 2013: [[tw(3, "Sleep patterns")]]}
    p, dirs, fk = setup4(tmp_path, spec)
    s = harvest_pool4(p, out_of(tmp_path), dirs, fk, now=NOW)
    assert fk.requested[0] == u4(p, 2000) and "institutions.country_code:us" in fk.requested[0]
    assert "primary_topic.subfield.id:3304," in fk.requested[0] and len(fk.requested) == 27
    cands, h = read_candidates(out_of(tmp_path))
    assert [c.paper_id for c in cands] == ["W1", "W2", "W3"] and s.candidates == 3
    assert all(type(c) is Pool2Candidate and c.subfield_id == EDU for c in cands)
    assert {c.paper_id: c.topics for c in cands} == {"W1": ("Access",), "W2": (), "W3": ("Patterns",)}
    assert h["pool"] == "pool4" and h["pool4"]["author_country"] == "US" and h["by_subfield"] == {EDU: 3}
    assert h["by_topic"] == {"Patterns": 1, "Access": 1}
    assert h["totals"] == {"candidates": 3, "unparsed": 0, "left_out_earlier_pools": 0, "duplicates": 0}
    assert h["per_slice"]["3304|2012"] == {"count": 2, "parsed": 2, "unparsed": 0, "left_out_earlier_pools": 0, "duplicates": 0}


def test_pool4_splits_a_year_over_ten_thousand_by_month_and_fails_on_a_month(tmp_path):
    p, dirs, fk = setup4(tmp_path, {})
    fk.responses[u4(p, 2012)] = page(10_001, [tw(1, "x")])
    for m in range(1, 13):
        fk.responses[u4m(p, 2012, m)] = page(0, [])
    fk.responses[u4m(p, 2012, 12)] = page(1, [tw(2, "x")])
    harvest_pool4(p, out_of(tmp_path), dirs, fk, now=NOW)
    i = fk.requested.index(u4(p, 2012))
    assert fk.requested[i + 1:i + 13] == [u4m(p, 2012, m) for m in range(1, 13)] and fk.requested[i + 13] == u4(p, 2013)
    assert [c.paper_id for c in read_candidates(out_of(tmp_path))[0]] == ["W2"]
    fk.responses[u4m(p, 2012, 2)] = page(10_001, [])
    with pytest.raises(HarvestFailed, match="2012-02"):
        harvest_pool4(p, tmp_path / "out_b", dirs, fk, now=NOW)


def test_pool_integrity_checks_apply_to_both_pools(tmp_path):
    cases = [("count changed", lambda p, a: a.__setitem__(u4(p, 2012, 2), page(4, [tw(3)])), {2012: [[tw(1), tw(2)], [tw(3)]]}),
             ("more works than the count", lambda p, a: a.__setitem__(u4(p, 2012, 2), page(3, [tw(3), tw(4)])),
              {2012: [[tw(1), tw(2)], [tw(3)]]}),
             ("came twice in one query", lambda p, a: None, {2012: [[tw(1), tw(2)], [tw(1)]]}),
             ("an empty page", lambda p, a: a.__setitem__(u4(p, 2012, 2), page(3, [])), {2012: [[tw(1), tw(2)], [tw(3)]]})]
    for n, (match, tweak, spec) in enumerate(cases):
        dirs, shas = earlier(tmp_path)
        p = protocol(tmp_path, shas, name=f"p{n}")
        third_pool(tmp_path, p)
        answers = scripted4(p, spec)
        tweak(p, answers)
        with pytest.raises(HarvestFailed, match=match):
            harvest_pool4(p, tmp_path / f"o{n}", dirs, FakeFetcher(answers), now=NOW)
    # and the same in pool 3
    dirs, shas = earlier(tmp_path)
    dirs = dirs[:2]
    p = protocol(tmp_path, shas, name="q")
    answers = scripted3(p, {("sleep patterns", 2012): [[tw(1, "Sleep patterns"), tw(2, "Sleep patterns")], [tw(1, "Sleep patterns")]]})
    with pytest.raises(HarvestFailed, match="came twice in one query"):
        harvest_pool3(p, tmp_path / "oq", dirs, FakeFetcher(answers), now=NOW)
    answers = scripted3(p, {("sleep patterns", 2012): [[tw(1, "Sleep patterns"), tw(2, "Sleep patterns")], [tw(3, "Sleep patterns")]]})
    answers[u3(p, "sleep patterns", 2012, 2)] = page(4, [tw(3, "Sleep patterns")])
    with pytest.raises(HarvestFailed, match="count changed"):
        harvest_pool3(p, tmp_path / "or", dirs, FakeFetcher(answers), now=NOW)


def test_the_harvest_refuses_a_protocol_without_its_table(tmp_path):
    dirs, shas = earlier(tmp_path)
    p = protocol(tmp_path, shas, pool3=False)
    with pytest.raises(ValueError, match="pool3"):
        harvest_pool3(p, out_of(tmp_path), dirs, FakeFetcher({}), now=NOW)


def test_pool1_and_pool2_candidates_are_unchanged_by_the_new_class():
    c = Pool2Candidate("W1", None, "t", "2012-12-01", "S77", "J", "cc-by", "openalex:best_oa_location.license", None,
                       None, None, False, False, "en", None, "3312", ("Mill",))
    d = candidate_to_dict(c)
    assert "pool_phrases" not in d and type(candidate_from_dict(d)) is Pool2Candidate
    with pytest.raises(Exception):
        candidate_from_dict({**d, "pool_phrases": []})                       # a pool 2 record has no pool-3 field alone
    c3 = Pool3Candidate(*[getattr(c, f) for f in list(d)[:15]], "3312", ("Mill",), ("a",), "priority")
    with pytest.raises(Exception):
        candidate_from_dict({**candidate_to_dict(c3), "part": "other"})
    with pytest.raises(Exception):
        candidate_from_dict({**candidate_to_dict(c3), "pool_phrases": "a"})

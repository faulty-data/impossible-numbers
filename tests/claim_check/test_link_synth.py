import re
from collections import Counter

from claim_check.linking import find_test_quote, paper_texts
from claim_check.link_synth import HARD_STYLES, KINDS, STYLES, make_papers
from claim_check.pairs import Pair, decide_pair, judge
from claim_check.settings import load_settings
from lead_tools.sources import find_quote, normalise

S = load_settings()
PAPERS = make_papers(41, 40)


def null(quote):
    c = {"sentence": "x", "test_quote": quote, "test_where": "", "row_label": ""}
    return decide_pair(Pair("x", c, c), S) is not None


def test_counts_seed_and_ids():
    assert Counter(p.kind for p in PAPERS) == dict.fromkeys(KINDS, 40)
    assert PAPERS == make_papers(41, 40) != make_papers(42, 40)
    assert len({p.text for p in PAPERS}) == len({p.paper_id for p in PAPERS}) == 160
    for p in PAPERS:
        assert not any(k in p.paper_id + p.text.lower() for k in ("planted", "decoy", "synthetic", "made-up"))


def test_every_paper_has_its_parts():
    for p in PAPERS:
        assert p.xml.count("<table-wrap") - p.xml.count("<table-wrap-foot") == 2
        results = p.xml.split("<title>Results</title>")[1].split("</sec>")[0]
        assert results.count("<p>") >= 2 + p.xml.count("<fn>")
        assert "<title>Methods</title>" in p.xml and "<abstract>" in p.xml
        assert paper_texts(p.xml) == (p.claim_text, p.text)


def test_planted_sentence_and_quote_are_in_the_paper_and_every_style_is_planted():
    planted = [p for p in PAPERS if p.kind == "planted"]
    for p in planted:
        assert find_quote(p.planted_sentence, p.claim_text) and find_test_quote(p.planted_quote, p.text)
        assert null(p.planted_quote)
        assert p.planted_row_label == next(c.row_label for c in p.claims if not c.shows_effect)
        assert sum(not c.shows_effect for c in p.claims) == 1 and len(p.claims) >= 2
    assert {p.style for p in planted} == set(STYLES)
    assert len({re.sub(r"\W", "", p.planted_quote) for p in planted}) > 20


def test_no_other_paper_claims_what_its_own_test_does_not_show():
    for p in PAPERS:
        assert all(find_quote(c.sentence, p.claim_text) and find_test_quote(c.test_quote, p.text) for c in p.claims)
        if p.kind == "planted":
            continue
        assert p.planted_sentence is None and p.planted_quote is None
        assert p.claims and all(c.shows_effect and not null(c.test_quote) for c in p.claims)
        low = normalise(p.claim_text).lower()
        claimed = {c.outcome for c in p.claims}
        for outcome, quote in p.unshown:             # every outcome whose test shows no effect
            assert outcome not in claimed and null(quote) and find_test_quote(quote, p.text)
            assert (outcome in low) == (p.kind == "owned")
        assert bool(p.unshown) == (p.kind != "clean")
        if p.kind == "owned":
            assert find_quote(p.owned_sentence, p.claim_text)


def test_a_test_is_printed_once_and_its_numbers_are_its_own():
    for p in PAPERS:
        quotes = {c.outcome: c.test_quote for c in p.claims} | dict(p.unshown)
        numbers = [n for q in quotes.values() if (n := tuple(re.findall(r"\d*\.?\d+", q)))]
        assert len(numbers) == len(set(numbers))


# the harder papers

def of(style, kind=None):
    got = [p for p in PAPERS if p.style == style and kind in (None, p.kind)]
    assert got
    return got


def why_not(quote):
    c = {"sentence": "x", "test_quote": quote, "test_where": "", "row_label": ""}
    return judge(Pair("x", c, c), S)[1]


def test_every_style_is_in_every_kind_and_is_dealt_by_seed():
    assert set(HARD_STYLES) < set(STYLES) and len(HARD_STYLES) == 6
    assert all(Counter(p.style for p in PAPERS if p.kind == k) == dict.fromkeys(STYLES, 4) for k in KINDS)
    small = [{(p.kind, p.style) for p in make_papers(seed, 3)} for seed in (1, 2)]
    assert small[0] != small[1]


def test_row_labels_are_in_the_paper_and_empty_in_running_text():
    for p in PAPERS:
        for c in p.claims:
            assert (c.row_label == "") == (c.test_where == "Results")
            assert not c.row_label or find_quote(c.row_label, p.text)


def test_header_only_tables():
    for p in of("header only"):
        for c in p.claims:
            head, row = c.test_quote.split("\n")
            assert row.startswith(c.row_label) and not re.search(r"[A-Za-z=%(]", row[len(c.row_label):])
            assert why_not(row) == "test not readable"
            assert null(c.test_quote) is not c.shows_effect


def test_crude_and_adjusted():
    turned = 0
    for p in of("crude and adjusted"):
        assert "crude" in p.text.lower() and "adjusted" in p.text.lower()
        side = dict(p.beside)
        for c in p.claims:
            assert find_quote(side[c.outcome], p.text)
            turned += null(side[c.outcome]) is c.shows_effect
            if not c.shows_effect:
                assert not null(side[c.outcome])
    assert turned >= 16                                # at least one in each paper: the crude test says the opposite


def test_a_row_of_several_outcomes_with_both_marks():
    for p in of("several outcomes"):
        row, = [line for line in p.text.splitlines() if line.startswith("With ") and "**" in line]
        assert row.count("ns") == len(p.unshown) or p.kind == "clean"
        if p.kind != "clean":
            assert "ns" in row and why_not(row) == "a mark beside a star, a dagger or a p below a bound"
        assert all(find_quote(c.test_quote, row) and row.startswith(c.row_label) for c in p.claims)


def test_subgroup_rows():
    for p in of("subgroup rows"):
        side = p.beside
        assert all("all people" in c.row_label for c in p.claims) and len(side) >= 2 * len(p.claims)
        if p.kind == "planted":
            assert any(not null(q) for o, q in side if o == next(c.outcome for c in p.claims if not c.shows_effect))
        else:
            assert any(null(q) for o, q in side if o in {c.outcome for c in p.claims})


def test_heterogeneity():
    for p in of("heterogeneity"):
        side = dict(p.beside)
        for c in p.claims:
            assert "heterogeneity" in side[c.outcome] and why_not(side[c.outcome]) == "a test of something else"
            assert "heterogeneity" not in c.test_quote


def test_ties():
    for p in of("ties"):
        tied = [c for c in p.claims if re.search(r"(?<![\d.])1\.00(?!\d)|[pP] = 0?\.050?(?!\d)", c.test_quote)]
        assert tied and all(c.shows_effect and not null(c.test_quote) for c in tied)


def test_a_quarter_of_the_papers_are_long():
    for n in (1, 3, 10, 40):
        papers = make_papers(41, n)
        for kind in KINDS:
            of_kind = [p for p in papers if p.kind == kind]
            assert 4 * sum(len(p.text.split()) >= 2500 for p in of_kind) >= len(of_kind)
    assert len({p.style for p in PAPERS if len(p.text.split()) >= 2500}) >= 8

import pytest

from lead_tools.sources import check_sources, find_quote, normalise, xml_text
from tests.lead_tools.builders import lead

QUOTES = ["AOR 1.19; 95% CI 0.84–1.69", "p = .016", "Outcome A was significantly higher"]
BOTH = " | ".join(QUOTES)


def test_normalise_spaces():
    assert normalise("  a\u00a0 b\u2009c\u202f\n\td  ") == "a b c d"


def test_normalise_dashes_quotes_soft_hyphen_and_nfkc():
    assert normalise("\u22121 \u2013 \u2014 \u2010 \u2011") == "-1 - - - -"
    assert normalise("\u201ca\u201d \u2018b\u2019") == "\"a\" 'b'"
    assert normalise("signi\u00adficant \ufb01t") == "significant fit"


def test_find_quote_across_space_and_minus_variants():
    assert find_quote("d = -1.13", "so d\u00a0=\u00a0\u22121.13 here")


def test_find_quote_split_by_spaces_in_the_pdf_text():
    assert find_quote("0.84–1.69", "CI 0 . 8 4 – 1 . 6 9 )")


def test_short_quote_does_not_match_by_the_space_free_route():
    assert not find_quote("1.5", "1 . 5")
    assert find_quote("1.5", "was 1.5 here")


def test_find_quote_false_when_absent_or_empty():
    assert not find_quote("p = .016", "p = .16")
    assert not find_quote("", "anything")
    assert not find_quote("  ", "anything")


def test_xml_text_keeps_cells_apart_and_inline_markup_together():
    xml = ("<article><body><p><italic>p</italic> = .0<bold>16</bold>; x<sup>2</sup></p>"
           "<table-wrap><table><tr><th>Ratio</th><th>SE</th></tr><tr><td>1.19</td><td>0.80</td></tr></table>"
           "</table-wrap></body></article>")
    text = normalise(xml_text(xml))
    assert text == "p = .016; x2 Ratio SE 1.19 0.80"


@pytest.mark.parametrize("broken", ["<article><p>p = .016</p>", "<p>p&nbsp;= .016</q>"])
def test_xml_text_on_malformed_xml_still_returns_text(broken):
    assert find_quote("p = .016", xml_text(broken))


@pytest.mark.parametrize("bad", [None, "", "<<<", "<a>" * 5000 + "x" + "</a>" * 5000])
def test_xml_text_never_raises(bad):
    assert isinstance(xml_text(bad), str)


def test_check_sources_agree():
    assert check_sources(lead(), BOTH, BOTH) == {"result": "agree", "missing": []}


def test_check_sources_lists_every_miss():
    out = check_sources(lead(), BOTH, QUOTES[0])
    assert out == {"result": "sources-differ", "missing": [
        {"claim": 0, "quote": 1, "not_in": ["pdf"]},
        {"claim": "main_claim", "quote": 0, "not_in": ["pdf"]}]}


def test_check_sources_miss_in_both():
    out = check_sources(lead(main_claim=None), QUOTES[0], QUOTES[0])
    assert out["missing"] == [{"claim": 0, "quote": 1, "not_in": ["xml", "pdf"]}]


@pytest.mark.parametrize("xml,pdf", [(BOTH, None), (None, BOTH), (None, None)])
def test_check_sources_source_missing(xml, pdf):
    assert check_sources(lead(), xml, pdf) == {"result": "source-missing", "missing": []}


@pytest.mark.parametrize("bad", [{}, {"claims": []}, {"claims": [{"quotes": []}]}, {"claims": [None]},
                                 {"claims": [{"quotes": [3]}]}])
def test_check_sources_never_agrees_on_a_lead_with_nothing_to_check(bad):
    assert check_sources(bad, BOTH, BOTH)["result"] == "sources-differ"


def test_quote_is_not_found_inside_a_longer_number():
    assert not find_quote("1.19", "ratio 11.19 (0.84 to 1.69)")
    assert not find_quote("p = .016", "p = .0165")
    assert not find_quote("0.84", "10.84")
    assert find_quote("1.19", "AOR 1.19; 95% CI")
    assert find_quote("1.19", "was 1.19.")
    assert find_quote("p = .016", "(p = .016)")

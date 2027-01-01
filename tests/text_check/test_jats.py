from pathlib import Path
from text_check.jats import paper_text, results
F = Path(__file__).parent / "fixtures"

def test_abstract_and_body():
    p = paper_text((F / "basic.xml").read_bytes())
    assert p.doi == "10.5555/example.1"
    rs = results(p)
    assert [(r.kind, r.section, r.in_abstract) for r in rs] == [
        ("t", "abstract", True), ("t", "Results", True), ("F", "Results", False)]

def test_tables_and_captions_left_out():
    rs = results(paper_text((F / "tables.xml").read_bytes()))
    assert [r.stat for r in rs] == ["2.10"]

def test_jats_sup_and_entities():
    rs = results(paper_text((F / "sup.xml").read_bytes()))
    assert [(r.kind, r.df1, r.stat, r.p_op, r.p_value) for r in rs] == [
        ("chi2", "1", "3.84", "<", ".05"), ("t", "40", "5.10", "=", "4.5e-3")]

def test_one_tailed_flag():
    assert paper_text((F / "onetailed.xml").read_bytes()).one_tailed is True
    assert paper_text((F / "basic.xml").read_bytes()).one_tailed is False


# Further tests.

import pytest
from text_check.jats import element_text, parse_xml


def _doc(body: str, front: str = "", extra: str = "") -> bytes:
    return (f'<?xml version="1.0" encoding="UTF-8"?><article xmlns:mml="http://www.w3.org/1998/Math/MathML">'
            f'<front><article-meta><article-id pub-id-type="doi">10.1/x</article-id>{front}</article-meta></front>'
            f'<body>{body}</body>{extra}</article>').encode("utf-8")


def _found(xml: bytes):
    return [(r.kind, r.df1, r.df2, r.stat, r.p_op, r.p_value) for r in results(paper_text(xml))]


def test_mathml_inline_formula():
    p = ('<p>An effect, <inline-formula><mml:math><mml:mrow><mml:mi>F</mml:mi><mml:mo>(</mml:mo><mml:mn>1</mml:mn>'
         '<mml:mo>,</mml:mo>\n <mml:mn>120</mml:mn><mml:mo>)</mml:mo><mml:mo>=</mml:mo><mml:mn>4.00</mml:mn>'
         '</mml:mrow></mml:math></inline-formula>, <italic>p</italic> = .048.</p>')
    assert _found(_doc(p)) == [("F", "1", "120", "4.00", "=", ".048")]


def test_alternatives_prefer_mathml_and_skip_annotation():
    p = ('<p>Counts, <inline-formula><alternatives><inline-graphic xlink:href="x.gif" xmlns:xlink="http://www.w3.org/1999/xlink"/>'
         '<mml:math><mml:msup><mml:mi>χ</mml:mi><mml:mn>2</mml:mn></mml:msup>'
         '<mml:annotation encoding="tex">\\chi^2</mml:annotation></mml:math>'
         '<tex-math>\\chi^2</tex-math></alternatives></inline-formula>(1) = 3.84, p &lt; .05.</p>')
    assert _found(_doc(p)) == [("chi2", "1", None, "3.84", "<", ".05")]


def test_tex_only_formula():
    p = ('<p>Counts, <inline-formula><tex-math>\\documentclass{minimal}\\begin{document}$\\chi^{2}_{1} = 3.84$'
         '\\end{document}</tex-math></inline-formula>, p &lt; .05.</p>')
    assert _found(_doc(p)) == [("chi2", "1", None, "3.84", "<", ".05")]


def test_subscript_df():
    p = '<p>An effect, <italic>F</italic><sub>1,120</sub> = 4.00, <italic>P</italic> = 0.048, and <italic>t</italic><sub>28</sub> = 2.10, P = 0.045.</p>'
    assert _found(_doc(p)) == [("F", "1", "120", "4.00", "=", "0.048"), ("t", "28", None, "2.10", "=", "0.045")]
    p = '<p>Counts, χ<sup>2</sup><sub>1</sub> = 3.84, p &lt; .05.</p>'
    assert _found(_doc(p)) == [("chi2", "1", None, "3.84", "<", ".05")]


def test_named_entities_and_unbound_prefix():
    xml = ('<article><front><article-meta><article-id pub-id-type="doi">10.1/y</article-id></article-meta></front>'
           '<body><p>Groups differed, t(28)&nbsp;=&nbsp;&minus;2.10, p&thinsp;=&thinsp;.045, see <xlink:a/>.</p></body></article>').encode()
    assert _found(xml) == [("t", "28", None, "-2.10", "=", ".045")]


def test_external_entities_never_read(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("t(28) = 2.10, p = .045", encoding="utf-8")
    xml = (f'<?xml version="1.0"?><!DOCTYPE article [<!ENTITY x SYSTEM "file://{secret}">]>'
           '<article><body><p>Text &x; here.</p></body></article>').encode()
    assert _found(xml) == []
    with pytest.raises(ValueError):
        parse_xml(b'<?xml version="1.0"?><article><!ENTITY x "y"><body/></article>')


def test_sub_articles_back_and_boxes_left_out():
    extra = ('<back><app-group><app><p>t(10) = 9.99, p = .5</p></app></app-group></back>'
             '<sub-article><body><p>t(11) = 9.99, p = .5</p></body></sub-article>')
    body = ('<sec><title>Results</title><p>t(28) = 2.10, p = .045</p><boxed-text><p>t(12) = 9.99, p = .5</p></boxed-text>'
            '<supplementary-material><caption><p>t(13) = 9.99, p = .5</p></caption></supplementary-material>'
            '<disp-formula>t(14) = 9.99, p = .5</disp-formula>'
            '<p>See <fig><caption><p>t(15) = 9.99, p = .5</p></caption></fig> here.</p></sec>')
    assert [r.stat for r in results(paper_text(_doc(body, extra=extra)))] == ["2.10"]


def test_structured_and_skipped_abstracts():
    front = ('<abstract><sec><title>Results</title><p>Groups differed, t(28) = 2.10, p = .045.</p></sec></abstract>'
             '<abstract abstract-type="graphical"><p>t(30) = 9.99, p = .5</p></abstract>'
             '<abstract abstract-type="summary"><p>An effect, F(1, 120) = 4.00, p = .048.</p></abstract>')
    rs = results(paper_text(_doc('<sec><title>Study 1</title><p>Again t(28) = 2.10, p = .045.</p></sec>', front=front)))
    assert [(r.kind, r.section, r.in_abstract) for r in rs] == [
        ("t", "abstract", True), ("F", "abstract", True), ("t", "Study 1", True)]


def test_nested_sections_and_lists():
    body = ('<sec><title>Results</title><sec><title>Study 2</title><p>First.<list><list-item><p>An effect, '
            't(28) = 2.10, p = .045.</p></list-item></list></p></sec></sec>')
    rs = results(paper_text(_doc(body)))
    assert [(r.section, r.stat) for r in rs] == [("Study 2", "2.10")]


def test_one_tailed_variants():
    assert paper_text(_doc("<p>Tests were one\u2010sided.</p>")).one_tailed is True
    assert paper_text(_doc("<p>A directional test was used.</p>")).one_tailed is True
    assert paper_text(_doc("<p>Two-tailed tests.</p>")).one_tailed is False


def test_element_text_joins_sup():
    el = parse_xml(b"<p>p = 4.5 &#215; 10<sup>&#8722;3</sup></p>")
    assert element_text(el) == "p = 4.5 \u00d7 10\u22123"


def test_citation_superscript_dropped():
    xml = (b'<article><front><article-meta><article-id pub-id-type="doi">10.1/x</article-id></article-meta></front>'
           b'<body><sec><title>Results</title><p>It held, t(45) = 1.70, p = .09'
           b'<xref ref-type="bibr" rid="r1"><sup>12</sup></xref>.</p></sec></body></article>')
    rs = results(paper_text(xml))
    assert [(r.stat, r.p_value) for r in rs] == [("1.70", ".09")]


def test_more_one_tailed_words():
    for w in (b"1-tailed", b"unidirectional", b"one-tail", b"directional hypotheses"):
        xml = (b'<article><front><article-meta><article-id pub-id-type="doi">10.1/x</article-id></article-meta>'
               b'</front><body><sec><title>Methods</title><p>Tests were ' + w + b'.</p></sec></body></article>')
        assert paper_text(xml).one_tailed is True


def test_bare_superscript_marker_after_number_dropped():
    def one(par):
        xml = (b'<article><front><article-meta><article-id pub-id-type="doi">10.1/x</article-id></article-meta>'
               b'</front><body><sec><title>Results</title><p>' + par + b'</p></sec></body></article>')
        return [(r.kind, r.df1, r.p_value) for r in results(paper_text(xml))]
    assert one(b"It held, t(30) = 2.04, p = .03<sup>1</sup>, other.") == [("t", "30", ".03")]
    assert one(b"It held, t(30) = 2.04, p = .05<sup>2</sup>.") == [("t", "30", ".05")]
    assert one(b"It held, t(40) = 5.10, p = 4.5 &#215; 10<sup>&#8722;3</sup>.") == [("t", "40", "4.5e-3")]
    assert one(b"Counts, &#967;<sup>2</sup>(1) = 3.84, p &lt; .05.") == [("chi2", "1", ".05")]


# An abstract with no <p>: headings, sections and list items end a sentence.

from text_check.jats import read_paper
from text_check.recompute import classify

_SENTENCE = "Sleep was longer after tea, t(38) = 2.10, p = .04."


def _statuses(abstract: str, body: str = f"<p>{_SENTENCE}</p>"):
    paper = read_paper(_doc(body, front=f"<abstract>{abstract}</abstract>"))
    return [(r.section, classify(r, paper.one_tailed).status, classify(r, paper.one_tailed).reason)
            for r in results(paper)]


_BOTH_CONSISTENT = [("abstract", "consistent", ""), ("", "consistent", "")]


@pytest.mark.parametrize("abstract", [
    f"<sec><title>Corrected plant heights</title>{_SENTENCE}</sec>",
    f"<title>Corrected plant heights</title>{_SENTENCE}",
    f"<sec>Heights were corrected for pot size</sec><sec>{_SENTENCE}</sec>",
    f"<sec>{_SENTENCE[:-1]}</sec><sec>Heights were corrected for pot size</sec>",
    f"Heights were corrected for pot size<sec>{_SENTENCE}</sec>",
])
def test_abstract_without_p_does_not_glue_headings_and_sections(abstract):
    assert _statuses(abstract) == _BOTH_CONSISTENT


@pytest.mark.parametrize("abstract", [
    f"With Bonferroni correction, {_SENTENCE[0].lower()}{_SENTENCE[1:]}",
    f"<sec><title>Sleep</title>With Bonferroni correction, <italic>{_SENTENCE}</italic></sec>",
    f"<p>With Bonferroni correction, {_SENTENCE}</p>",
])
def test_adjustment_word_in_the_same_sentence_still_skips(abstract):
    assert _statuses(abstract)[0] == ("abstract", "skip", "adjusted")


@pytest.mark.parametrize("abstract", [
    "<p><list><list-item><p>Heights were corrected for pot size</p></list-item>"
    f"<list-item><p>{_SENTENCE}</p></list-item></list></p>",
    "<p>Two things were done<list><list-item><label>1</label><p>Heights were corrected for pot size</p></list-item>"
    f"<list-item><p>{_SENTENCE}</p></list-item></list></p>",
    f"<list><list-item>Heights were corrected for pot size</list-item><list-item>{_SENTENCE}</list-item></list>",
])
def test_list_items_in_an_abstract_are_separate_sentences(abstract):
    assert _statuses(abstract) == _BOTH_CONSISTENT


def test_headings_are_not_part_of_an_abstract_without_p():
    paper = read_paper(_doc("", front="<abstract><title>Abstract</title><sec><title>Aim</title>Tea and sleep</sec>"
                                      "<sec><title>Result</title>Longer <italic>sleep</italic>.</sec></abstract>"))
    assert paper.abstract == "Tea and sleep\nLonger sleep."


def test_an_abstract_of_plain_paragraphs_is_read_as_paper_text_reads_it():
    xml = _doc("<p>Tea.</p>", front="<abstract><sec><title>Aim</title><p>Sleep <sup>2</sup> and <italic>tea</italic>."
                                    "</p><p>Plants <xref ref-type='bibr'>3</xref>grew.</p></sec></abstract>")
    assert read_paper(xml) == paper_text(xml)

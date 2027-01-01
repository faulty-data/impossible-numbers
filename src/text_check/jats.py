"""JATS XML to the text Text Check reads (rule R9), and the one-tailed flag (rule R6).

Only the abstract and the body's paragraphs are read. Tables, figures, captions, table footnotes, boxed text,
supplementary material, references and back matter belong elsewhere and are left out. External entities are never
resolved: the DOCTYPE is removed before parsing, and named HTML entities are replaced by their characters.
"""
from __future__ import annotations

import html.entities
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace

from .extract import extract, normalise
from .recompute import Reported

ONE_TAILED_WORDS: tuple[str, ...] = (
    "one-tailed", "one tailed", "one-sided", "one sided", "directional test", "1-tailed", "1 tailed", "one-tail",
    "1-sided", "1 sided", "unidirectional", "directional hypothes",
)
# Citation and footnote markers: their text is dropped, so a superscript reference number never joins a p.
_DROPPED_XREF = {"bibr", "fn", "table-fn"}

SKIPPED_ABSTRACT_TYPES = ("graphical", "teaser", "toc")

# Elements whose text never counts, wherever they sit.
_LEFT_OUT = {
    "table-wrap", "table-wrap-group", "table", "fig", "fig-group", "caption", "table-wrap-foot", "boxed-text",
    "supplementary-material", "fn", "fn-group", "ref-list", "ref", "media", "graphic", "inline-graphic",
    "annotation", "annotation-xml", "object-id", "alt-text", "long-desc",
}
# Elements left out when they stand outside a paragraph.
_LEFT_OUT_OUTSIDE_P = {"disp-formula", "disp-formula-group", "title", "label"}
_BLOCK = {"p", "list", "list-item", "disp-quote", "sec", "title", "statement", "def-list", "def-item", "term",
          "def", "disp-formula", "break"}
_MATH = "math"
_DF_SUB = re.compile(r"\s*\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)?\s*")
_MARKER_SUP = re.compile(r"\s*[\d,\u2013\u2212\-*†‡§]+\s*")
_AFTER_NUMBER = re.compile(r"\d\s*$")
_POWER_BASE = re.compile(r"(?:^|[^\d.])10\s*$")
_KIND_BEFORE = re.compile(r"(?:^|[^\w])(?:t|F|r|χ2|χ²|Χ2|chi2|X2)\s*$")


def _local(tag) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].split(":")[-1]


# ---------------------------------------------------------------- parsing without entities

_DOCTYPE = re.compile(rb"<!DOCTYPE(?:[^\[>]|\[.*?\])*>", re.S | re.I)
_ENTITY = re.compile(rb"&([A-Za-z][A-Za-z0-9]*);")
_XML_ENTITIES = {b"lt", b"gt", b"amp", b"quot", b"apos"}


def _entity(m: re.Match) -> bytes:
    name = m.group(1)
    if name in _XML_ENTITIES:
        return m.group(0)
    cp = html.entities.name2codepoint.get(name.decode("ascii"))
    return b"&#%d;" % (cp if cp is not None else 0xFFFD)


def _declare_prefixes(xml: bytes) -> bytes:
    used = set(re.findall(rb"<\s*/?\s*([A-Za-z][\w.-]*):", xml)) | set(re.findall(rb"\s([A-Za-z][\w.-]*):[\w.-]+\s*=", xml))
    declared = set(re.findall(rb"xmlns:([A-Za-z][\w.-]*)\s*=", xml))
    missing = sorted(used - declared - {b"xml", b"xmlns"})
    if not missing:
        return xml
    m = re.search(rb"<([A-Za-z][\w.:-]*)", re.sub(rb"<\?.*?\?>|<!--.*?-->", lambda x: b" " * len(x.group(0)), xml, flags=re.S))
    if not m:
        return xml
    decl = b"".join(b' xmlns:%s="urn:text-check:%s"' % (p, p) for p in missing)
    return xml[: m.end()] + decl + xml[m.end():]


def parse_xml(xml: bytes) -> ET.Element:
    xml = _DOCTYPE.sub(b"", xml, count=1)
    if b"<!ENTITY" in xml:
        raise ValueError("entity declarations are not read")
    xml = _ENTITY.sub(_entity, xml)
    try:
        parser = ET.XMLParser()
        parser.feed(xml)
        return parser.close()
    except ET.ParseError as exc:
        if "unbound prefix" not in str(exc):
            raise ValueError(f"the XML could not be read: {exc}") from None
    try:
        parser = ET.XMLParser()
        parser.feed(_declare_prefixes(xml))
        return parser.close()
    except ET.ParseError as exc:
        raise ValueError(f"the XML could not be read: {exc}") from None


# ---------------------------------------------------------------- text of an element

_TEX_SYMBOLS = {
    r"\chi": "χ", r"\times": "×", r"\cdot": "·", r"\leqslant": "≤", r"\geqslant": "≥", r"\leq": "≤", r"\geq": "≥",
    r"\le": "≤", r"\ge": "≥", r"\lt": "<", r"\gt": ">", r"\eta": "η", r"\beta": "β", r"\alpha": "α",
    r"\minus": "-", r"\pm": "±", r"\%": "%",
}


def _tex_text(tex: str) -> str:
    """A small flattening of TeX, used only when a formula has no MathML form."""
    m = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", tex, re.S)
    if m:
        tex = m.group(1)
    tex = tex.replace("$", "")
    tex = re.sub(r"\\(?:left|right|big|Big|bigl|bigr)\b", "", tex)
    tex = re.sub(r"\\[,;:! ]|~", " ", tex)
    for k in sorted(_TEX_SYMBOLS, key=len, reverse=True):
        tex = re.sub(re.escape(k) + r"(?![A-Za-z])", _TEX_SYMBOLS[k], tex)
    tex = re.sub(r"_\{(" + _DF_SUB.pattern + r")\}", r"(\1)", tex)
    tex = re.sub(r"\\(?:mathrm|mathit|mathbf|text|textit|textrm|mbox|it|rm|bf|operatorname)\b", "", tex)
    tex = re.sub(r"\\[A-Za-z]+", "", tex)
    tex = tex.replace("^", "").replace("{", "").replace("}", "")
    return tex


class _Text:
    def __init__(self):
        self.parts: list[str] = []

    def add(self, s: str | None, math: bool = False):
        if not s:
            return
        if math and not s.strip():
            return
        self.parts.append(s.strip() if math else s)

    def tail(self, n: int = 12) -> str:
        out = ""
        for p in reversed(self.parts):
            out = p + out
            if len(out) >= n:
                break
        return out[-n:]


def _subscript(buf: _Text, sub: str):
    if _DF_SUB.fullmatch(sub) and _KIND_BEFORE.search(buf.tail()):
        buf.add("(" + sub.strip() + ")")
    else:
        buf.add(sub)


def _render(el: ET.Element, buf: _Text, math: bool, in_p: bool):
    tag = _local(el.tag)
    if tag in _LEFT_OUT:
        return
    if tag == "xref" and el.get("ref-type") in _DROPPED_XREF:
        return
    if tag == "sup":
        inner = _Text()
        inner.add(el.text, math)
        for c in el:
            _render(c, inner, math, in_p)
            inner.add(c.tail, math)
        sup = "".join(inner.parts)
        # A bare marker after a number (a reference or footnote number without an xref) is dropped, so it never
        # joins the number; a power of ten and the 2 of chi-square are kept.
        if _MARKER_SUP.fullmatch(sup) and _AFTER_NUMBER.search(buf.tail()) and not _POWER_BASE.search(buf.tail()):
            return
        buf.add(sup)
        return
    if tag == "tex-math":
        buf.add(_tex_text("".join(el.itertext())))
        return
    if tag == "alternatives":
        kids = [c for c in el if _local(c.tag) not in _LEFT_OUT]
        maths = [c for c in kids if _local(c.tag) == _MATH]
        chosen = maths[:1] or [c for c in kids if _local(c.tag) == "tex-math"][:1] or kids
        for c in chosen:
            _render(c, buf, math, in_p)
        return
    math = math or tag == _MATH
    block = tag in _BLOCK
    if block:
        buf.add(" ")
    if tag == "sub":
        inner = _Text()
        inner.add(el.text, math)
        for c in el:
            _render(c, inner, math, in_p)
            inner.add(c.tail, math)
        _subscript(buf, "".join(inner.parts))
        return
    if tag == "msub":
        kids = list(el)
        if kids:
            _render(kids[0], buf, True, in_p)
        for c in kids[1:]:
            inner = _Text()
            _render(c, inner, True, in_p)
            _subscript(buf, "".join(inner.parts))
        return
    if tag == "mspace":
        buf.add(" ")
        return
    buf.add(el.text, math)
    for c in el:
        _render(c, buf, math, in_p)
        buf.add(c.tail, math)
    if block:
        buf.add(" ")


def element_text(el: ET.Element) -> str:
    buf = _Text()
    _render(el, buf, _local(el.tag) == _MATH, True)
    return re.sub(r"\s+", " ", "".join(buf.parts)).strip()


# ---------------------------------------------------------------- the paper

@dataclass(frozen=True)
class PaperText:
    doi: str
    abstract: str
    body: tuple[tuple[str, str], ...]
    one_tailed: bool


def _paragraphs(el: ET.Element, title: str, out: list[tuple[str, str]]):
    tag = _local(el.tag)
    if tag in _LEFT_OUT or tag in _LEFT_OUT_OUTSIDE_P:
        return
    if tag == "sec":
        if _local(el.get("sec-type", "")) in ("supplementary-material", "supplementary"):
            return
        for c in el:
            if _local(c.tag) == "title":
                title = element_text(c)
                break
    if tag == "p":
        text = element_text(el)
        if text:
            out.append((title, text))
        return
    for c in el:
        _paragraphs(c, title, out)


def _children(el: ET.Element | None, name: str) -> list[ET.Element]:
    return [] if el is None else [c for c in el if _local(c.tag) == name]


def _article(root: ET.Element) -> ET.Element:
    if _local(root.tag) == "article":
        return root
    for el in root.iter():
        if _local(el.tag) == "article":
            return el
    return root


def has_one_tailed_words(text: str, words: tuple[str, ...] = ONE_TAILED_WORDS) -> bool:
    low = normalise(text).lower()
    return any(w in low for w in words)


def paper_text(xml: bytes, one_tailed_words: tuple[str, ...] = ONE_TAILED_WORDS) -> PaperText:
    article = _article(parse_xml(xml))
    front = (_children(article, "front") or [None])[0]
    meta = (_children(front, "article-meta") or [None])[0]
    doi = ""
    if front is not None:
        for el in front.iter():
            if _local(el.tag) == "article-id" and el.get("pub-id-type") == "doi":
                doi = "".join(el.itertext()).strip()
                break
    abstract_pars: list[str] = []
    for ab in _children(meta, "abstract"):
        if (ab.get("abstract-type") or "").strip().lower() in SKIPPED_ABSTRACT_TYPES:
            continue
        pars: list[tuple[str, str]] = []
        _paragraphs(ab, "abstract", pars)
        if pars:
            abstract_pars.extend(t for _, t in pars)
        else:
            text = element_text(ab)
            if text:
                abstract_pars.append(text)
    body: list[tuple[str, str]] = []
    for b in _children(article, "body"):
        _paragraphs(b, "", body)
    abstract = "\n".join(abstract_pars)
    one_tailed = has_one_tailed_words(abstract + "\n" + "\n".join(t for _, t in body), one_tailed_words)
    return PaperText(doi=doi, abstract=abstract, body=tuple(body), one_tailed=one_tailed)


# ---------------------------------------------------------------- the abstract, sentence by sentence
# paper_text glues an abstract without <p>, and a list inside a <p>, into one run of words, so that a word in a
# heading or in another item counts as part of a test's sentence. read_paper cuts them apart. (The functions above
# are also held word for word by claim_check, so this stands beside them.)

_ENDS_SENTENCE = {"sec", "list", "list-item"}
_DROPPED_HEADINGS = {"title", "label"}


def _pieces(el: ET.Element) -> list[str]:
    """The text of an element, cut at each section and list-item boundary; headings and labels are dropped."""
    out: list[str] = []
    buf = _Text()

    def cut():
        text = re.sub(r"\s+", " ", "".join(buf.parts)).strip()
        if text:
            out.append(text)
        buf.parts.clear()

    def walk(node):
        tag = _local(node.tag)
        if tag in _LEFT_OUT:
            return
        if tag in _DROPPED_HEADINGS:
            cut()
            return
        ends = tag in _ENDS_SENTENCE
        if not ends and not any(_local(d.tag) in _ENDS_SENTENCE | _DROPPED_HEADINGS for d in node.iter()):
            _render(node, buf, False, True)
            return
        if ends:
            cut()
        buf.add(node.text)
        for c in node:
            walk(c)
            buf.add(c.tail)
        if ends:
            cut()

    walk(el)
    cut()
    return out


def _abstract_elements(el: ET.Element) -> list[ET.Element]:
    """The <p> elements that _paragraphs reads."""
    tag = _local(el.tag)
    if tag in _LEFT_OUT or tag in _LEFT_OUT_OUTSIDE_P:
        return []
    if tag == "sec" and _local(el.get("sec-type", "")) in ("supplementary-material", "supplementary"):
        return []
    if tag == "p":
        return [el]
    return [p for c in el for p in _abstract_elements(c)]


def read_paper(xml: bytes, one_tailed_words: tuple[str, ...] = ONE_TAILED_WORDS) -> PaperText:
    """``paper_text``, with the abstract cut into the pieces a sentence cannot cross."""
    paper = paper_text(xml, one_tailed_words)
    meta = _article(parse_xml(xml))
    for name in ("front", "article-meta"):
        meta = (_children(meta, name) or [None])[0]
    pieces: list[str] = []
    for ab in _children(meta, "abstract"):
        if (ab.get("abstract-type") or "").strip().lower() not in SKIPPED_ABSTRACT_TYPES:
            pars = [p for p in _abstract_elements(ab) if element_text(p)]
            for el in pars or [ab]:
                pieces.extend(_pieces(el))
    return replace(paper, abstract="\n".join(pieces))


def _key(r: Reported) -> tuple:
    return (r.kind, r.df1, r.df2, r.stat, r.p_op, r.p_value)


def results(paper: PaperText) -> list[Reported]:
    """Every reported test in the abstract and the body paragraphs, abstract first (rule R9)."""
    out: list[Reported] = []
    for par in paper.abstract.split("\n"):
        if par.strip():
            out.extend(replace(r, in_abstract=True) for r in extract(par, "abstract"))
    keys = {_key(r) for r in out}
    for title, par in paper.body:
        for r in extract(par, title):
            out.append(replace(r, in_abstract=True) if _key(r) in keys else r)
    return out

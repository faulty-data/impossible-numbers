"""The licence a PDF states in its own text: a second, independent reading.

Plain pattern matching; it never guesses. Which findings are accepted is
decided elsewhere.
"""
from __future__ import annotations

import io
import re

URL = re.compile(
    r"creativecommons\.org/(?:licenses/(by(?:-nc)?(?:-sa|-nd)?)(?![a-z-])|publicdomain/(zero)/)", re.I
)
PHRASE = re.compile(
    r"creative commons attribution(?P<nc>[\s-]*non[\s-]*commercial)?"
    r"(?:[\s-]*(?P<sa>share[\s-]*alike)|[\s-]*(?P<nd>no[\s-]*deriv\w*))?",
    re.I,
)
SHORT = re.compile(r"\b(?P<cc>CC[ -]?BY)(?P<nc>[ -]+NC)?(?P<v>[ -]+(?:SA|ND))?\b", re.I)
# A short form in lower case counts only with an element or a version number after it ("cc by hand" is not one).
_VERSION_AFTER = re.compile(r"[ -]*v?[0-9]", re.I)
CC0 = re.compile(r"\bCC0\b")
# A licence element that continues a match the pattern did not take.
# A version number and punctuation may stand between the two.
_SEP = r"[\s,;:()./-]*"
CONTINUES = re.compile(
    _SEP + r"(?:v?[0-9]+(?:\.[0-9]+)*" + _SEP + r")?"
    r"(?:NC|ND|SA|non[ -]*commercial|no[ -]*deriv|share[ -]*alike)\b", re.I
)
# Wordings of each element anywhere in the text, read with spaces removed and in lower case.
_ELEMENTS = {
    "-nc": ("non-commercial", "noncommercial", "by-nc"),
    "-nd": ("no-deriv", "noderiv", "by-nd"),
    "-sa": ("share-alike", "sharealike", "by-sa"),
}
UNREAD = "unread-variant"

FINDINGS = ("confirmed", "pdf_silent", "pdf_differs", "pdf_unreadable")

_DASHES = re.compile("[\u2010-\u2015\u2212]")
_ZERO_WIDTH = re.compile("[\u200b-\u200d\u2060\ufeff]")
_SPACES = re.compile("[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")
_HYPHEN_BREAK = re.compile(r"-[ \t]*\r?\n[ \t]*")
_SENTENCE_END = re.compile(r"(?<=\.)\s+(?=[A-Z(])")
_CC0_MARK = re.compile(r"creativecommons\.org/publicdomain/zero|\bCC0\b|public domain dedication", re.I)
_ABOUT_DATA = re.compile(r"\bappl(?:y|ies)\s+to\s+(?:the\s+|all\s+)?data\b", re.I)


def _normalise(text: str) -> str:
    text = _DASHES.sub("-", text).replace("\u00ad", "")
    text = _ZERO_WIDTH.sub("", text)
    text = _SPACES.sub(" ", text)
    return _HYPHEN_BREAK.sub("-", text)


_IN_THIS_ARTICLE = re.compile(r"(?:made available )?in (?:this|the) (?:article|paper)", re.I)
_ARTICLE_WORD = re.compile(r"\b(?:article|paper|work|text|content)\b", re.I)


def _without_data_waivers(text: str) -> str:
    """Blank only the CC0 mark in a sentence that says the waiver applies to the data, keeping every other word.

    A sentence that also names the article (beyond "made available in this article") as an object is left as it is.
    """
    collapsed = re.sub(r"\s+", " ", text)
    out = []
    for sentence in _SENTENCE_END.split(collapsed):
        if _CC0_MARK.search(sentence) and _ABOUT_DATA.search(sentence):
            if not _ARTICLE_WORD.search(_IN_THIS_ARTICLE.sub(" ", sentence)):
                sentence = _CC0_MARK.sub(" ", sentence)
        out.append(sentence)
    return " ".join(out)


def licences_in_text(text: str) -> frozenset[str]:
    codes: set[str] = set()
    text = _without_data_waivers(_normalise(text))
    squeezed = re.sub(r"\s+", "", text)
    for m in URL.finditer(squeezed):
        codes.add("cc-" + m.group(1).lower() if m.group(1) else "public-domain")
    collapsed = re.sub(r"\s+", " ", text)
    for m in PHRASE.finditer(collapsed):
        codes.add("cc-by" + ("-nc" if m.group("nc") else "")
                  + ("-sa" if m.group("sa") else "") + ("-nd" if m.group("nd") else ""))
        if CONTINUES.match(collapsed, m.end()):
            codes.add(UNREAD)
    for m in SHORT.finditer(collapsed):
        if (not m.group("cc").isupper() and not m.group("nc") and not m.group("v")
                and not _VERSION_AFTER.match(collapsed, m.end())):
            continue
        nc = "-nc" if m.group("nc") else ""
        v = "-" + m.group("v")[-2:].lower() if m.group("v") else ""
        codes.add("cc-by" + nc + v)
        if CONTINUES.match(collapsed, m.end()):
            codes.add(UNREAD)
    if CC0.search(collapsed):
        codes.add("public-domain")
    lowered = squeezed.lower()
    for element, wordings in _ELEMENTS.items():
        if any(w in lowered for w in wordings) and not any(element in c for c in codes):
            codes.add(UNREAD)               # an element is stated that no code read here carries
    return frozenset(codes)


def licence_finding(openalex_code: str, pdf_codes: frozenset[str]) -> str:
    if not pdf_codes:
        return "pdf_silent"
    if set(pdf_codes) == {openalex_code}:
        return "confirmed"
    return "pdf_differs"


def pdf_text(data: bytes) -> str:
    """The text of a PDF already read from disk: any error raised here is one of reading the PDF itself."""
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join((page.extract_text() or "") for page in pdf.pages)


def pdf_first_pages_text(data: bytes, pages: int = 2) -> str:
    """The text of the first `pages` pages joined by line breaks (all of it when the PDF is shorter)."""
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join((page.extract_text() or "") for page in pdf.pages[:pages])

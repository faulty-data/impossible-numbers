"""Step A of the conveyor: is every quoted string in both the XML and the PDF text of the paper?"""
from __future__ import annotations

import html
import re
import unicodedata
import xml.etree.ElementTree as ET

_MAP = str.maketrans({
    **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d", "-"),
    **dict.fromkeys("\u2018\u2019\u201a\u201b", "'"),
    **dict.fromkeys("\u201c\u201d\u201e\u201f", '"'),
    "\u00ad": None,
})
# JATS elements that sit inside a run of text; every other element is parted from its neighbours by a space.
_INLINE = frozenset(("italic", "bold", "sup", "sub", "sc", "underline", "monospace", "xref", "named-content",
                     "styled-content", "ext-link", "uri", "email", "inline-formula"))


def normalise(text) -> str:
    """NFKC, plain hyphens and straight quotes, no soft hyphens, every run of white space as one space."""
    return " ".join(unicodedata.normalize("NFKC", text).translate(_MAP).split())


def xml_text(xml_string) -> str:
    """The text of a JATS XML document; tags are stripped by pattern when it does not parse. Never raises."""
    if not isinstance(xml_string, str):
        return ""
    try:
        root = ET.fromstring(xml_string)
    except Exception:
        def strip(tag):
            return "" if tag[1] in _INLINE else " "

        return html.unescape(re.sub(r"</?([A-Za-z!?][^\s/>]*)[^>]*>", strip, xml_string))
    return element_text(root)


def element_text(root) -> str:
    """The text of one parsed element, without what follows it."""
    out: list[str] = []
    todo: list = [root]                      # a stack, not recursion: deep nesting must not raise
    while todo:
        item = todo.pop()
        if isinstance(item, str):
            out.append(item)
            continue
        gap = "" if item.tag.rsplit("}", 1)[-1] in _INLINE else " "
        out.append(gap + (item.text or ""))
        todo.append(gap + ((item.tail or "") if item is not root else ""))
        for child in reversed(item):
            todo.append(child)
    return "".join(out)


def _bounded_in(q: str, t: str) -> bool:
    """True when q occurs in t and no occurrence is merely the inside of a longer number."""
    head = r"(?<![\d.,])" if q[0].isdigit() or q[0] == "." else ""
    tail = r"(?!\d)(?![.,]\d)" if q[-1].isdigit() else ""
    return re.search(head + re.escape(q) + tail, t) is not None


def find_quote(quote, text) -> bool:
    """True when the quote is in the text after normalising, or with all spaces removed if 6 characters or more.
    A quote that begins or ends with a digit must not be part of a longer number ("1.19" is not in "11.19")."""
    q, t = normalise(quote), normalise(text)
    if not q:
        return False
    if _bounded_in(q, t):
        return True
    squeezed = q.replace(" ", "")
    return len(squeezed) >= 6 and _bounded_in(squeezed, t.replace(" ", ""))


def _quotes(lead: dict):
    """Yield (claim, quote number, quote) for every claim and the main claim; None stands for an absent quote."""
    claims = lead.get("claims")
    for i, claim in enumerate(claims if isinstance(claims, list) else []):
        quotes = claim.get("quotes") if isinstance(claim, dict) else None
        if isinstance(quotes, list) and quotes:
            for j, quote in enumerate(quotes):
                yield i, j, quote
        else:
            yield i, None, None
    main = lead.get("main_claim")
    if main is not None:
        yield "main_claim", 0, main.get("quote") if isinstance(main, dict) else None


def check_sources(lead: dict, xml_text_str: str | None, pdf_text_str: str | None) -> dict:
    """Compare every quote with both texts. "agree" needs at least one claim and every quote in both."""
    if xml_text_str is None or pdf_text_str is None:
        return {"result": "source-missing", "missing": []}
    texts = (("xml", xml_text_str), ("pdf", pdf_text_str))
    missing = []
    for claim, number, quote in _quotes(lead):
        not_in = [name for name, text in texts if not (isinstance(quote, str) and find_quote(quote, text))]
        if not_in:
            missing.append({"claim": claim, "quote": number, "not_in": not_in})
    has_claims = isinstance(lead.get("claims"), list) and len(lead["claims"]) > 0
    return {"result": "agree" if has_claims and not missing else "sources-differ", "missing": missing}

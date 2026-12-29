"""Step F of the conveyor: does the main-claim sentence rest on a number of a claim that stands and is clean?

"linked" means two things found by code: the sentence is printed in the abstract, the article title or a section
headed "Conclusion..." of the XML, and it prints a number with the same digits as an input of a standing claim. When
the lead has claim_results, only its clean claims count: they stand and no consistent reading fits them.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from decimal import Decimal

from lead_tools.rules import COUNTS, RATIO_COUNTS
from lead_tools.schema import _NUMBER, number_in_quote
from lead_tools.sources import find_quote, xml_text

LINKED = "linked"
LINKED_UNCHECKED = "linked (recompute not run)"         # not the gate's passing string, on purpose
_NOT_OUTCOMES = ("level",)          # the 95 of "95% CI" is in most abstracts and ties a sentence to nothing


def check_main_claim(lead: dict, xml_string: str | None, standing) -> dict:
    """{"result": ...}. standing holds the positions of the claims that step B answered "stands", or is None when
    step B did not run; then every claim is used and a link does not count."""
    main = lead.get("main_claim")
    if not main:
        return _not("the lead has no main claim")
    places = _places(xml_string)
    if places is None:
        return _not("the XML is missing or does not parse")
    if not any(find_quote(main["quote"], text) for text in places):
        return _not("the sentence is not in the abstract, the title or a conclusion section")
    claims = [c for i, c in enumerate(lead["claims"]) if standing is None or i in standing]
    if not claims:
        return _not("no claim stands")
    if "claim_results" in lead:
        claims = [c for i, c in enumerate(lead["claims"])
                  if lead["claim_results"][i]["innocent"] == "clean" and (standing is None or i in standing)]
        if not claims:
            return _not("no claim that stands is clean")
    sentence = _printed_numbers(main["quote"])
    for claim in claims:
        for name, item in claim["inputs"].items():
            if name in _NOT_OUTCOMES or (claim.get("rule") == RATIO_COUNTS and name in COUNTS):
                continue                    # a count such as 30 is in many abstracts for another reason
            for number in _printed_numbers(claim["quotes"][item["quote"]]):
                # as_tuple tells 1.2 from 1.20
                if (number_in_quote(item["value"], f"{number:f}")
                        and any(number.as_tuple() == other.as_tuple() for other in sentence)):
                    return {"result": LINKED if standing is not None else LINKED_UNCHECKED}
    # Many abstracts name the factor and print no number. The sentence is then linked by the row's own label.
    if any(_names_the_row(main["quote"], (claim.get("where") or {}).get("row") or "") for claim in claims):
        return {"result": LINKED if standing is not None else LINKED_UNCHECKED}
    return _not("no number in the sentence has the printed digits of an input of a claim that stands, "
                "and the sentence names no such claim's row")


_PLAIN_WORDS = frozenset((
    "total", "score", "scores", "group", "groups", "years", "level", "levels", "model", "other", "others", "overall",
    "average", "value", "values", "status", "number", "factor", "factors", "index", "scale", "under", "above",
    "below", "between", "among", "with", "without", "yes", "none", "high", "higher", "low", "lower", "first",
    "second", "third", "reference", "variable", "variables", "outcome", "outcomes", "crude", "adjusted"))
_RANGE = re.compile(r"\d+(?:\.\d+)?\s*[-\u2010-\u2015\u2212]\s*\d+(?:\.\d+)?")
_WORD = re.compile(r"[^\W\d_][\w]*(?:-[\w]+)*")


def _names_the_row(sentence: str, row: str) -> bool:
    """The sentence prints a telling part of the row label: a range of numbers such as "51-60", or a word of five
    letters or more (or one that mixes letters and digits, such as a marker's name) that is not a plain table word.
    A word matches whole, in any case, with or without a final s."""
    low = _dashes(sentence).lower()
    for m in _RANGE.finditer(_dashes(row)):
        if re.search(r"(?<![\d.])" + re.escape(re.sub(r"\s+", "", m.group(0))) + r"(?![\d.])", re.sub(r"\s+", "", low)):
            return True
    for m in _WORD.finditer(row):
        word = m.group(0).lower()
        telling = len(word) >= 5 or any(ch.isdigit() for ch in word)
        if not telling or word in _PLAIN_WORDS:
            continue
        stem = word[:-1] if word.endswith("s") else word
        if re.search(r"(?<!\w)" + re.escape(stem) + r"s?(?!\w)", low):
            return True
    return False


def _dashes(text: str) -> str:
    return re.sub(r"[\u2010-\u2015\u2212]", "-", text)


def _not(reason: str) -> dict:
    return {"result": f"not linked by code: {reason}"}


def _printed_numbers(text: str) -> list[Decimal]:
    """Every whole number of the text with the decimals it is printed with, read as the lead validator reads it."""
    found = []
    for m in _NUMBER.finditer(text):
        if text[m.end():m.end() + 1] == "." and text[m.end() + 1:m.end() + 2].isdigit():
            continue                        # the front of a dotted label such as 1.19.3
        number = Decimal(m["num"].replace(",", ""))
        found.append(number.copy_negate() if m["sign"] else number)
    return found


def _places(xml_string: str | None) -> list[str] | None:
    """The text of each abstract, the article title and each conclusion section; None when the XML does not parse.
    Reviews and replies printed with the paper, and the titles in its reference list, are not the paper's."""
    try:
        root = ET.fromstring(xml_string)
    except Exception:
        return None
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    places, todo = [], [root]
    while todo:
        element = todo.pop()
        if element.tag in ("sub-article", "response", "ref-list"):
            continue
        if element.tag == "article-meta":
            places += element.findall("abstract") + element.findall("title-group/article-title")
        elif element.tag == "sec" and _is_conclusion(element):
            places.append(element)
        todo.extend(element)
    return [_text(e) for e in places]


def _text(element) -> str:
    element.tail = None
    return xml_text(ET.tostring(element, encoding="unicode"))


def _is_conclusion(section) -> bool:
    title = section.find("title")
    return title is not None and "".join(title.itertext()).strip().lower().startswith("conclusion")

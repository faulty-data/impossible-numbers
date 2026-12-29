"""Items A5 and A6: the flags of one abstract, and what was not tested, by reason."""
from __future__ import annotations

import re
from collections import Counter

from .borrowed import paper_text
from .decide import effect_word, hold_back_word, is_bayesian, why_no_effect
from .read import read_results
from .sentences import split_sentences
from .settings import Settings

SAYS = "The sentence states an effect; the result printed in it does not show one at the .05 level."

_DECLARATION = re.compile(r"^\s*<\?xml[^>]*\?>")
_P_MENTION = re.compile(r"(?<![A-Za-z])[pP](?![A-Za-z])")
_SIGNIFICANT = re.compile(r"(?<![A-Za-z])significan", re.I)
_OWN_P = re.compile(r"(?<![A-Za-z])[pP]c?(?:[- ]?values?)?\s*(?P<op>[<>=\u2264\u2265]|=\s*<)\s*(?P<v>0?\.\d+|\d(?:\.\d+)?)")


def _own_p_shows_effect(sentence: str, r, results) -> bool:
    """True when a p that is or may be at or below .05 is printed after the ratio and before the next result."""
    end = r.start + len(r.printed)
    nxt = min((x.start for x in results if x.kind == "ratio" and x.start > r.start), default=len(sentence))
    m = _OWN_P.search(sentence, end, min(nxt, end + 40))
    if not m:
        # Some papers print the p first: "(P=0.03, OR 0.98, 95% CI 0.96-1.01)".
        before = list(_OWN_P.finditer(sentence, max(0, r.start - 30), r.start))
        m = before[-1] if before else None
    if not m:
        return False
    op, v = m.group("op").replace(" ", ""), float(m.group("v"))
    if op in ("<", "=<", "\u2264"):
        return True
    return op == "=" and v <= 0.05


def _nothing(reason: str) -> dict:
    return {"flags": [], "tested": 0, "not_tested": {reason: 1}}


def _why_not_tested(sentence: str, read_any: bool, settings: Settings) -> str | None:
    if not read_any:
        return "no result read"
    if hold_back_word(sentence, settings):
        return "hold-back word"
    if not effect_word(sentence, settings):
        return "no effect word"
    return None


def check_abstract(text: str, settings: Settings) -> dict:
    """The flags of an abstract. ``tested`` counts sentences; ``not_tested`` counts sentences, or the single
    results of a sentence that states an effect, by reason."""
    if not isinstance(text, str) or not text.strip():
        return _nothing("no abstract")
    flags, tested, not_tested = [], 0, Counter()
    for sentence in split_sentences(text, settings):
        if len(sentence) > settings.max_sentence:
            not_tested["sentence too long"] += 1
            continue
        if is_bayesian(sentence, settings):
            not_tested["Bayesian words"] += 1
            continue
        results, skipped = read_results(sentence, settings)
        reason = _why_not_tested(sentence, bool(results or skipped), settings)
        if reason:
            not_tested[reason] += 1
            continue
        not_tested += skipped
        if not results:
            continue
        # A p-value is tested only when it is the one result of its sentence: beside another p or a ratio,
        # code cannot tell which result the sentence's claim is about.
        if len(_P_MENTION.findall(sentence)) != 1 or any(r.kind == "ratio" for r in results) or skipped:
            alone = [r for r in results if r.kind != "p"]
            if len(alone) < len(results):
                not_tested["p not alone in its sentence"] += len(results) - len(alone)
            results = alone
            if not results:
                continue
        # A ratio printed with its own p at or below .05 is not tested: its interval and its p disagree, which is
        # the table checks' business, and the sentence's claim may rest on the p.
        kept = [r for r in results if not (r.kind == "ratio" and why_no_effect(r, settings)
                                           and _own_p_shows_effect(sentence, r, results))]
        if len(kept) < len(results):
            not_tested["interval and its own p disagree"] += len(results) - len(kept)
        results = kept
        # Where a "significant" word stands between two results, the strength of the claim changes inside the
        # sentence ("more likely to have X (...) and significantly more likely to have Y (...)"): not tested.
        if len(results) > 1 and any(min(r.start for r in results) < m.start() < max(r.start for r in results)
                                    for m in _SIGNIFICANT.finditer(sentence)):
            not_tested["claim changes inside the sentence"] += 1
            continue
        if not results:
            continue
        tested += 1
        found = [{"printed": r.printed, "why": why} for r in results if (why := why_no_effect(r, settings))]
        if found:
            flags.append({"sentence": sentence, "says": SAYS, "results": found})
    return {"flags": flags, "tested": tested, "not_tested": dict(not_tested)}


def check_xml(xml_string: str | bytes, settings: Settings) -> dict:
    """The flags of the abstract of a JATS article."""
    try:
        if isinstance(xml_string, str):
            # The text is already decoded, so the encoding its declaration names no longer holds.
            xml_string = _DECLARATION.sub("", xml_string, count=1).encode("utf-8")
        abstract = paper_text(xml_string).abstract
    except (ValueError, LookupError, TypeError, RecursionError):
        return _nothing("XML not readable")
    return check_abstract(abstract, settings)

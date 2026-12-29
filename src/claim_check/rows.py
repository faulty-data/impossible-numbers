"""Rules B4f, B4g and B4i: which part of a quoted row is the claim's own test.

Each rule reads a form that is matched in full, and gives nothing for a quote that has anything more in it. Where code
cannot tell whose a p is, the quote is not read.
"""
from __future__ import annotations

import re

from .borrowed import normalise
from .decide import why_no_effect
from .read import _INTERVAL, Result, read_results
from .run import _P_MENTION
from .sentences import _MIDDLE_DOT, split_sentences
from .settings import Settings

_GAP = re.compile(r"[\s,;:)\].]*")


def characters(quote: str) -> str:
    """The quote in the characters Part A reads."""
    return normalise(_MIDDLE_DOT.sub(lambda m: (m.group(1) or "0") + ".", quote)).strip()


def without_legend(quote: str, settings: Settings) -> str:
    """B4i: the one row of a quote whose other lines only explain signs. The quote as it is when a second row is left,
    or when the row holds one of the signs that mean an effect."""
    lines = [x for x in quote.splitlines() if x.strip()]
    rows = [x for x in lines if not is_legend(x, settings)]
    if len(rows) != 1 or len(rows) == len(lines) or settings.linking.effect_sign_re.search(characters(rows[0])):
        return quote
    return rows[0]


def is_legend(line: str, settings: Settings) -> bool:
    return settings.linking.legend_line_re.fullmatch(characters(line)) is not None


def _with_own_p(s: str, ratio: Result, ps: list[Result]) -> tuple[Result | None, int]:
    """The p printed straight after a ratio, and where the two end with the marks that close them."""
    end = _GAP.match(s, ratio.start + len(ratio.printed)).end()
    own = next((p for p in ps if p.start == end), None)
    return own, end if own is None else _GAP.match(s, own.start + len(own.printed)).end()


def _clear(s: str, settings: Settings) -> bool:
    """No mark and no sign that means an effect: beside two results code cannot tell whose it is."""
    k = settings.linking
    return not (k.effect_sign_re.search(s) or k.mark_word_re.search(s))


def _ratios_and_ps(s: str, settings: Settings) -> tuple[list[Result], list[Result]] | None:
    """The ratios and p-values of a text in which every interval and every p could be read."""
    results, skipped = read_results(s, settings)
    ratios, ps = [r for r in results if r.kind == "ratio"], [r for r in results if r.kind == "p"]
    if skipped or len(_INTERVAL.findall(s)) != len(ratios) or len(_P_MENTION.findall(s)) != len(ps):
        return None
    return ratios, ps


def before_another_test(s: str, settings: Settings) -> str | None:
    """B4f: the part of a quote before a word of heterogeneity, when it is one ratio with its interval, and perhaps its
    own p, and ends there. What follows is never read as the row's own result, but it must hold no more than that
    other test; and where the ratio has no p of its own, a p there that is or may be at or below .05 could be the
    ratio's, so nothing is read."""
    k = settings.linking
    m = k.cut_before_re.search(s)
    if not m or not _clear(s, settings) or any(not k.cut_before_re.fullmatch(x.group(0))
                                               for x in k.other_test_re.finditer(s)):
        return None
    head, tail = s[: m.start()], s[m.start():]
    got = _ratios_and_ps(head, settings)
    if got is None or len(got[0]) != 1:
        return None
    (ratio,), ps = got
    own, end = _with_own_p(head, ratio, ps)
    if end != len(head) or len(ps) != (own is not None):
        return None
    if (any(x.search(tail) for x in (settings.ratio_re, settings.interval_name_re, _INTERVAL))
            or len(_P_MENTION.findall(tail)) > 1):
        return None
    if own is None and _P_MENTION.search(tail):
        others, _ = read_results(tail, settings)
        if len(others) != 1 or why_no_effect(others[0], settings) is None:
            return None
    return head


def may_rest_on_crude(paper_text: str, settings: Settings) -> bool:
    """Some sentence of the paper speaks of a crude result and of the primary one."""
    k = settings.linking
    return any(k.primary_re.search(x) and k.not_adjusted_re.search(x)
               for line in paper_text.splitlines() if k.not_adjusted_re.search(line)
               for x in split_sentences(line, settings))


def crude_and_adjusted(s: str, settings: Settings) -> tuple[Result, Result | None] | None:
    """B4g: the adjusted result, with its own p, of a quote that is one crude and one adjusted ratio, both named so
    straight before the ratio. None when there is anything else in the quote, or a p that could belong to either."""
    k = settings.linking
    if not _clear(s, settings) or k.other_test_re.search(s) or k.primary_re.search(s):
        return None
    got = _ratios_and_ps(s, settings)
    if got is None or len(got[0]) != 2:
        return None
    ratios, ps = got
    read, at = {}, None
    for r in ratios:
        name = k.crude_or_adjusted_re.search(s, 0, r.start)
        while name and _GAP.sub("", s[name.end(): r.start]):
            name = k.crude_or_adjusted_re.search(s, name.end(), r.start)
        start = name.start() if name else r.start
        kind = ("adjusted" if k.adjusted_name_re.match(r.printed) else
                None if name is None else "crude" if k.crude_re.fullmatch(name.group(0)) else "adjusted")
        if kind is None or kind in read or at is not None and start != at:
            return None
        own, at = _with_own_p(s, r, ps)
        read[kind] = (r, own)
    if at != len(s) or len(ps) != sum(own is not None for _, own in read.values()):
        return None
    ratio, own = read["adjusted"]
    crude_p = read["crude"][1]
    if own is None and crude_p and why_no_effect(crude_p, settings) is None:
        return None
    return ratio, own

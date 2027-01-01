"""Rule W1, one sentence at a time: text in, a list of result dicts out.

A sentence gives two percentages, A and B, and states a change of C%. The result is ``unclear_wording`` when C equals
the gap between A and B in points and does not equal the relative change, each printed number standing for its
rounding interval. All comparisons use exact fractions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

from text_check.extract import normalise, sentences

STATUSES = ("clear", "unclear_wording", "no_match", "not_tested")
MAX_BETWEEN = 25
MAX_PERCENTAGES = 3

# ---------------------------------------------------------------- what is not a value

_PERCENT_WORD = re.compile(r"\s*\b(?:percent|per cent)\b", re.I)
_BRACKET_WORDS = re.compile(r"\b(?:CI|confidence|interval)\b|\bp\s*[=<>]", re.I)
_CLOSING = {"(": ")", "[": "]"}
_CITATION = re.compile(r"\[[\d\s,;\u2013-]*\]")   # a reference mark: square brackets holding only numbers, or nothing


def _clear_away(s: str) -> str:
    """Remove each outermost bracket that holds an interval or a p value anywhere inside it, and reference marks."""
    ends = _bracket_ends(s)
    words = [m.span() for m in _BRACKET_WORDS.finditer(s)]
    out, i, w = [], 0, 0
    while i < len(s):
        end = ends.get(i)
        if end is not None:
            while w < len(words) and words[w][0] < i:
                w += 1
            if (w < len(words) and words[w][1] <= end) or _CITATION.fullmatch(s, i, end):
                i = end
                continue
        out.append(s[i])
        i += 1
    return re.sub(r" {2,}", " ", "".join(out))


def _bracket_ends(s: str) -> dict[int, int]:
    """Where each closed bracket ends, by where it opens; one pass. A bracket that does not close is left out."""
    ends, open_at = {}, []
    for i, ch in enumerate(s):
        if ch in _CLOSING:
            open_at.append(i)
        elif open_at and ch == _CLOSING[s[open_at[-1]]]:
            ends[open_at.pop()] = i + 1
    return ends


# ---------------------------------------------------------------- the unit is stated somewhere in the sentence

_POINTS_WORDS = (r"\bpercentage[\s-]points?\b|%[\s-]?points?\b|\bpoints\b|(?<![A-Za-z])pp\b|(?<![A-Za-z.])p\.p\.")
_POINTS_ANYWHERE = re.compile(_POINTS_WORDS, re.I)
_ABSOLUTE_ANYWHERE = re.compile(r"\babsolute\b", re.I)


def _stated_anywhere(whole: str) -> str | None:
    """Read from the whole sentence, the brackets that _clear_away removes included."""
    if _POINTS_ANYWHERE.search(whole):
        return "points_stated"
    return "absolute_stated" if _ABSOLUTE_ANYWHERE.search(whole) else None


# ---------------------------------------------------------------- the pair of percentages

# Not read: a number joined to a word or a sign, the tail of "1,5", a number behind <, >, ≤, ≥ or ~ (normalised
# text has single spaces), and a number longer than 15 characters.
_NUM = r"(?<![\w.\-<>=\u2264\u2265~\u223c])(?<![<>=\u2264\u2265~\u223c] )(?<!\d,)(?!(?:\d|[.,](?=\d)){16})(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d])"
_PCT = r"\s*%(?!-points?\b)(?!\s*(?:CI|confidence|credible|interval)\b)"
_NUMBER = re.compile(rf"(?P<num>{_NUM})(?P<pct>{_PCT})?", re.I)
_TO = re.compile(r"\s*\bto\s+", re.I)
_TO_AFTER_PERCENT = re.compile(r"\s*to\s+", re.I)
_VERSUS = re.compile(r"\s*(?:vs\.?|versus|compared with|compared to|than)\s+", re.I)
_IN_AND = re.compile(r"\s*in\b[^%]*\band\s+", re.I)      # no other percentage between, read or not
_IN = re.compile(r"\s*in\b", re.I)
_FROM = re.compile(r"\bfrom\s+$", re.I)


@dataclass(frozen=True)
class _Pair:
    a: str
    b: str
    start: int
    end: int
    a_start: int
    b_start: int
    moves: bool     # "A to B", with or without "from"


def _pairs_and_count(s: str) -> tuple[list[_Pair], int]:
    """Every pair, and how many percentages the sentence holds (an "A" whose sign is only on B is one of them)."""
    numbers = list(_NUMBER.finditer(s))
    pairs, percentages = [], {m.start() for m in numbers if m["pct"]}

    def add(a: re.Match, b: re.Match):
        before = _FROM.search(s[: a.start()])
        pairs.append(_Pair(a["num"], b["num"], before.start() if before else a.start(), b.end(), a.start(),
                           b.start(), _TO_AFTER_PERCENT.fullmatch(s, a.end(), b.start()) is not None))

    for a, b in zip(numbers, numbers[1:]):
        if b["pct"] and not a["pct"] and _TO.fullmatch(s[a.end(): b.start()]):
            percentages.add(a.start())
            add(a, b)
    values = [m for m in numbers if m["pct"]]
    for a, b in zip(values, values[1:]):
        between = s[a.end(): b.start()]
        if (_TO_AFTER_PERCENT.fullmatch(between) or _VERSUS.fullmatch(between)
                or (_IN_AND.fullmatch(between) and _IN.match(s, b.end()))):
            add(a, b)
    return pairs, len(percentages)


# ---------------------------------------------------------------- the change phrase

_DIFFERENCE = ("difference", "differed", "gap", "change")
_CHANGE = ("increase", "increased", "decrease", "decreased", "rose", "rise", "fell", "fall", "drop", "dropped",
           "decline", "declined", "reduction", "reduced", "gain", "growth", "grew", "improvement", "improved")
_VERBS = ("increased", "decreased", "rose", "fell", "dropped", "declined", "reduced", "grew", "improved", "differed")


def _any(words) -> str:
    return "(?:" + "|".join(words) + ")"


_POINTS = r"percentage points?\b|points?\b|pp\b|p\.p\.|%-points?\b"
_C = rf"(?P<num>{_NUM})(?:\s*(?P<points>{_POINTS})|{_PCT})"
_MARK = r"(?P<mark>absolute|relative|percentage-point)"
_WORD = rf"(?P<word>{_any(_CHANGE + _DIFFERENCE)})"
_PHRASES = tuple(re.compile(p, re.I) for p in (
    rf"\b(?:{_MARK}\s+)?\b{_WORD}\s+of\s+{_C}",
    rf"\b(?:a|an)\s+{_C}\s+(?:{_MARK}\s+)?{_WORD}\b",
    rf"\b{_WORD}\s+by\s+{_C}",
    rf"\b(?P<word>{_any(_VERBS)})\s+{_C}",
    rf"{_C}\s+(?P<word>higher|lower|more|less|fewer)\b",
))
_RATE_WORDS = re.compile(r"\b(?:each|per|every|year|yearly|annual|annually)\b", re.I)   # layout Z: a rate, not one change
_CHANGE_WORD = re.compile(rf"\b{_any(_CHANGE)}\b", re.I)      # layout X: something else changed before the comma
_STOP_WORDS = re.compile(r"\b(?:and|while|whereas|but|with|although|as|then)\b|;", re.I)


# Layout X, pair first: up to 25 characters, a comma, an optional article, the phrase, the end of the sentence.
_X_BETWEEN = re.compile(rf"(?P<near>\D{{0,{MAX_BETWEEN}}}),\s*(?:(?:a|an|the)\s+)?", re.I)
# Layout Y, phrase first: the phrase, " (" or ", ", the pair, an optional ")", the end of the sentence.
_Y_BETWEEN = re.compile(r"\s+\(\s*|\s*,\s+")
# Layout Z, phrase first: the phrase, "in", one to four words, "from A% to B%", the end of the sentence.
_Z_BETWEEN = re.compile(r"\s+in\s+(?P<words>(?:[^\W\d_]+(?:['\u2019-][^\W\d_]+)*\s+){1,4})", re.I)
_END = re.compile(r"\s*[.?!]*\s*")
_Y_END = re.compile(r"\s*\)?\s*[.?!]*\s*")
FITS, GOES_ON, NO_LAYOUT = 0, 1, 2      # GOES_ON: layout X or Z, but the sentence does not end there


def _layout(s: str, pair: _Pair, start: int, end: int) -> int:
    if start >= pair.end:
        m = _X_BETWEEN.fullmatch(s, pair.end, start)
        if not m or _STOP_WORDS.search(m["near"]) or _CHANGE_WORD.search(m["near"]):
            return NO_LAYOUT
        return FITS if _END.fullmatch(s, end) else GOES_ON
    if _Y_BETWEEN.fullmatch(s, end, pair.start) and _Y_END.fullmatch(s, pair.end):
        return FITS
    m = _Z_BETWEEN.fullmatch(s, end, pair.start)
    if m and pair.moves and pair.start < pair.a_start and not _STOP_WORDS.search(m["words"]) \
            and not _RATE_WORDS.search(m["words"]):   # "from" is there
        return FITS if _END.fullmatch(s, pair.end) else GOES_ON
    return NO_LAYOUT


@dataclass(frozen=True)
class _Change:
    c: str
    points: bool
    mark: str
    word: str
    c_end: int
    layout: int
    distance: int


def _change(s: str, pair: _Pair) -> _Change | None:
    """The change phrase to test. A number of the pair is never C. With several phrases: one in a fixed layout first,
    then one that states its unit, then the nearest."""
    found = []
    for pattern in _PHRASES:
        for m in pattern.finditer(s):
            if pair.start <= m.start("num") < pair.end:
                continue
            groups = m.groupdict()
            found.append(_Change(c=m["num"], points=bool(m["points"]), mark=(groups.get("mark") or "").lower(),
                                 word=(groups.get("word") or "").lower(), c_end=m.end("points") if m["points"] else
                                 s.index("%", m.end("num")) + 1, layout=_layout(s, pair, m.start(), m.end()),
                                 distance=max(m.start() - pair.end, pair.start - m.end())))
    return min(found, key=lambda c: (c.layout, not c.points, c.distance), default=None)


# ---------------------------------------------------------------- sentences that are not tested

_LEVEL_MAY_PRECEDE = ("in", "of", "among", "for", "at", "after", "during", "over", "respectively")
_WORD_AFTER = re.compile(r"\s*([^\W\d_]+)")
_CHANGE_BEFORE = re.compile(rf"\b(?:{_any(_CHANGE)}\s+(?:(?!from\b)[^\W\d_]+\s+)?|(?:up|down)\s+(?:by\s+)?)$", re.I)
_UP = ("rose", "rise", "increase", "increased", "gain", "growth", "grew", "higher", "more")
_DOWN = ("fell", "fall", "decrease", "decreased", "drop", "dropped", "decline", "declined", "reduction", "reduced",
         "lower", "less", "fewer")


def _next_words(s: str, end: int, count: int) -> list[str]:
    return [w.strip(".,;:()[]").lower() for w in s[end:].split()[:count]]


def _has_word_after(s: str, pair: _Pair) -> bool:
    after = _WORD_AFTER.match(s, pair.end)
    return after is not None and after[1].lower() not in _LEVEL_MAY_PRECEDE


def _pair_is_change(s: str, pair: _Pair) -> bool:
    """A change word directly before A or B, or with one word other than "from" between ("rose by 20%"), or
    "up", "down", "up by" or "down by" directly before ("went up by 5% to 25%")."""
    return any(_CHANGE_BEFORE.search(s[:start]) for start in (pair.a_start, pair.b_start))


def _value(printed: str) -> Fraction:
    return Fraction(printed.replace(",", ""))


def _half_unit(printed: str) -> Fraction:
    return Fraction(1, 2 * 10 ** len(printed.partition(".")[2]))


def _not_tested(s: str, pairs: list[_Pair], percentages: int, change: _Change | None) -> str | None:
    if len(pairs) > 1 or percentages > MAX_PERCENTAGES:
        return "several_percentages"
    pair = pairs[0]
    if "range" in _next_words(s, pair.end, 2) or (change and re.match(r"\s*of\b", s[change.c_end:], re.I)):
        return "range"
    if _has_word_after(s, pair):
        return "word_after_pair"
    if _pair_is_change(s, pair):
        return "pair_is_change"
    if change is None:
        return "no_change_stated"
    if change.layout == NO_LAYOUT:
        return "not_adjacent"
    if change.layout == GOES_ON:
        return "other_reference"
    if change.word in _DIFFERENCE:
        return "difference_word"
    if _value(pair.a) == 0 or _value(pair.b) == 0:
        return "zero_base"
    if pair.moves and ((change.word in _DOWN and _value(pair.b) > _value(pair.a))
                       or (change.word in _UP and _value(pair.b) < _value(pair.a))):
        return "direction"
    return None


# ---------------------------------------------------------------- arithmetic

Interval = tuple[Fraction, Fraction]


def _interval(printed: str) -> Interval:
    return _value(printed) - _half_unit(printed), _value(printed) + _half_unit(printed)


def _overlap(x: Interval, y: Interval) -> bool:
    return x[0] <= y[1] and y[0] <= x[1]


def _plain(x: Fraction) -> str:
    """An exact decimal without trailing zeros (every value here is a sum of printed decimals)."""
    for places in range(40):
        if (x * 10 ** places).denominator == 1:
            digits = str(int(x * 10 ** places)).rjust(places + 1, "0")
            return digits if places == 0 else f"{digits[:-places]}.{digits[-places:]}"
    raise ValueError("not a decimal")


def _arithmetic(a: str, b: str, c: str) -> tuple[bool, bool, dict]:
    """Whether C matches the gap, whether it matches a relative change, and the working for the output."""
    gap = abs(_value(a) - _value(b))
    slack = _half_unit(a) + _half_unit(b)
    g = (max(gap - slack, Fraction(0)), gap + slack)
    relative = [(g[0] / high * 100, g[1] / low * 100) for low, high in (_interval(a), _interval(b))]
    c_interval = _interval(c)
    working = {"gap": _plain(gap), "gap_interval": [float(x) for x in g],
               "relative_to_a": [float(round(x, 1)) for x in relative[0]],
               "relative_to_b": [float(round(x, 1)) for x in relative[1]]}
    return _overlap(c_interval, g), any(_overlap(c_interval, r) for r in relative), working


# ---------------------------------------------------------------- one sentence, one text

def check_sentence(sentence: str) -> dict | None:
    """The result for one sentence, or None when it holds no pair of percentages."""
    whole = _PERCENT_WORD.sub("%", normalise(sentence))
    s = _clear_away(whole)
    pairs, percentages = _pairs_and_count(s)
    if not pairs:
        return None
    pair, change = pairs[0], _change(s, pairs[0])
    stated = _stated_anywhere(whole)
    reason = None if stated else _not_tested(s, pairs, percentages, change)
    if reason:
        return {"status": "not_tested", "reason": reason, "sentence": sentence}
    line = {"status": "clear", "reason": stated or "points_stated", "sentence": sentence}
    if len(pairs) == 1 and change:
        line |= {"a": pair.a, "b": pair.b, "c": change.c, "c_unit": "points" if change.points else "%"}
    if stated or change.points:
        return line
    matches_gap, matches_relative, working = _arithmetic(pair.a, pair.b, change.c)
    if matches_relative:
        line["reason"] = "both" if matches_gap else "relative"
    elif matches_gap:
        line["status"], line["reason"] = "unclear_wording", "points_only"
        working["says_relative"] = change.mark == "relative"
    else:
        line["status"] = line["reason"] = "no_match"
    return {**line, **working}


def check_text(text: str) -> list[dict]:
    """One dict per sentence of a paragraph that holds a pair of percentages, in order."""
    return [r for r in map(check_sentence, sentences(text)) if r is not None]

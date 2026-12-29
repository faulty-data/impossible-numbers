"""Item A2: the results printed in one sentence, and a count by reason of those that cannot be tested."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from text_check.numbers import magnitude_interval, p_value_point

from .borrowed import _NUM, _P, _UNREAD_POWER, _op, _p_value
from .settings import Settings

NO_LEVEL = "no 95% level"
OUTSIDE = "estimate outside interval"
UNNAMED = "interval not of a named ratio"
LOW_BOUND = "p bound below .05"
UNREADABLE_P = "p not readable"

# A number that is not part of a word, a longer number, a negative number, a percentage or a decimal-comma number.
_BEFORE = r"(?<![\w.,-])(?<!- )"
_AFTER = r"(?![\d%])(?!\.\d)(?!\s*%)"
_ESTIMATE = re.compile(rf"(?<![\w.,-])(?P<n>{_NUM}){_AFTER}(?!-?[A-Za-z])")
_INTERVAL = re.compile(rf"{_BEFORE}(?P<low>{_NUM})(?P<join>\s*-\s*|\s+to\s+|\s*,\s*)(?P<high>{_NUM}){_AFTER}(?!,\d)")
_ONLY_MARKS = re.compile(r"[\s,;:=(\[]*")
_CLOSED = re.compile(r"\s*(?:[)\],;:.]|and\b|\d+\s*%|$)")
_OPEN_BRACKET = re.compile(r"[(\[]\s*$")
# Any two joined numbers straight after the name of an interval, only to count what is not read.
_ANY_INTERVAL = re.compile(rf"[^\d+-]{{0,20}}[-+]?\s?{_NUM}"
                           rf"(?:\s*-\s*|\s*[,;]\s*|\s+(?:to|and)\s+)[-+]?\s?{_NUM}{_AFTER}")


@dataclass(frozen=True)
class Result:
    kind: str                  # "ratio" or "p"
    printed: str
    start: int
    estimate: str = ""
    low: str = ""
    high: str = ""
    op: str = ""
    value: str = ""


def _comma_is_a_decimal(m: re.Match) -> bool:
    """``0,84`` is one number with a decimal comma, not the two numbers 0 and 84."""
    return m.group("join") == "," and not ("." in m.group("low") and "." in m.group("high"))


def _interval_after(s: str, end: int, stop: int, settings: Settings) -> re.Match | None:
    """The interval that belongs to the estimate ending at ``end``.

    The first one after the words "CI" or "confidence interval". Without those words, one that follows the estimate
    directly or opens a bracket and has no further word after it, so that "for ages 0 to 5" and "[0.5-2.5 cups]"
    are not taken for a confidence interval.
    """
    limit = min(end + settings.interval_window, stop)
    name = settings.interval_name_re.search(s, end, limit)
    for m in _INTERVAL.finditer(s, end, stop):
        if m.start() > limit:
            return None
        if _comma_is_a_decimal(m):
            continue
        if name and name.end() <= m.start():
            return m
        direct = _ONLY_MARKS.fullmatch(s, end, m.start()) or _OPEN_BRACKET.search(s[end: m.start()])
        if direct and _CLOSED.match(s, m.end()) and ("." in m.group("low") or "." in m.group("high")):
            return m
    return None


def _inside(estimate: str, low: str, high: str) -> bool:
    e, a, b = magnitude_interval(estimate), magnitude_interval(low), magnitude_interval(high)
    return e[1] > a[0] and e[0] < b[1]


def _level(s: str, m: re.Match, settings: Settings) -> float | None:
    """The level stated for the interval: the last one stated before it, or else the first one after it."""
    before = after = None
    for lv in settings.level_re.finditer(s):
        if lv.end() <= m.start():
            before = float(lv.group(1))
        elif after is None:
            after = float(lv.group(1))
    return before if before is not None else after


def _ratios(s: str, settings: Settings) -> tuple[list[Result], Counter, list[tuple[int, int]]]:
    results, skipped, spans = [], Counter(), []
    names = list(settings.ratio_re.finditer(s))
    for i, name in enumerate(names):
        stop = names[i + 1].start() if i + 1 < len(names) else len(s)
        read = []
        for e in _ESTIMATE.finditer(s, name.end(), stop):
            if e.start() - name.end() > settings.estimate_window:
                break
            m = _interval_after(s, e.end(), stop, settings)
            if m:
                read.append((e, m))
        if not read:
            continue
        # A number that is not the estimate may stand first ("per 10 units"): the first one inside its interval.
        e, m = next((x for x in read if _inside(x[0]["n"], x[1]["low"], x[1]["high"])), read[-1])
        spans.append((name.start(), m.end()))
        if _level(s, m, settings) != settings.interval_level:
            skipped[NO_LEVEL] += 1
        elif not _inside(e["n"], m["low"], m["high"]):
            skipped[OUTSIDE] += 1
        else:
            results.append(Result("ratio", s[name.start(): m.end()], name.start(), estimate=e["n"], low=m["low"],
                                  high=m["high"]))
    return results, skipped, spans


def _ps(s: str, settings: Settings) -> tuple[list[Result], Counter]:
    results, skipped = [], Counter()
    for m in _P.finditer(s):
        if m.start() and (s[m.start() - 1].isalnum() or s[m.start() - 1] in "_-'’."):
            continue                                   # the last letter of another word or name
        op = _op(m.group("op"))
        try:
            value = _p_value(m)
            low_bound = value is not None and op in (">", ">=") and float(p_value_point(value)) < settings.alpha
        except ArithmeticError:
            value = None
        if value is None or _UNREAD_POWER.match(s, m.end()):
            skipped[UNREADABLE_P] += 1
        elif low_bound:
            skipped[LOW_BOUND] += 1
        else:
            results.append(Result("p", m.group(0).strip(), m.start(), op=op, value=value))
    return results, skipped


def read_results(sentence: str, settings: Settings) -> tuple[list[Result], Counter]:
    """Every ratio with a 95% interval and every p, in order; the others counted by reason. The sentence is one of
    ``split_sentences``, so its characters are normalised."""
    results, skipped, spans = _ratios(sentence, settings)
    ps, skipped_ps = _ps(sentence, settings)
    skipped += skipped_ps
    for name in settings.interval_name_re.finditer(sentence):
        m = _ANY_INTERVAL.match(sentence, name.end())
        if m and not any(a < m.end() and m.start() < b for a, b in spans):
            skipped[UNNAMED] += 1
    return sorted(results + ps, key=lambda r: r.start), skipped

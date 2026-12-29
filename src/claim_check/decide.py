"""Items A3 and A4: whether a printed result shows no effect, and whether a sentence states one.

A printed number stands for every value that rounds to it or is cut to it; a tie goes to the paper.
"""
from __future__ import annotations

from text_check.numbers import magnitude_interval, printed_p

from .read import Result
from .settings import Settings


def why_no_effect(r: Result, settings: Settings) -> str | None:
    """Why the result shows no effect, or None when it shows one or could."""
    if r.kind == "ratio":
        low_end = magnitude_interval(r.low)[1]         # the printed limit stands for values below this one
        high_start = magnitude_interval(r.high)[0]
        if low_end <= 1 and high_start > 1:
            return f"the 95% interval runs from {r.low}, below 1, to {r.high}, above 1"
        return None
    p = printed_p(r.op, r.value)
    if p.lo > settings.alpha or (p.lo == settings.alpha and not p.lo_closed):
        return f"every value the printed p can stand for is above {settings.alpha}"
    return None


def effect_word(sentence: str, settings: Settings) -> str | None:
    m = settings.effect_re.search(sentence)
    return m.group(0) if m else None


def hold_back_word(sentence: str, settings: Settings) -> str | None:
    m = settings.hold_back_re.search(sentence)
    return m.group(0) if m else None


def is_bayesian(sentence: str, settings: Settings) -> bool:
    return settings.bayesian_re.search(sentence) is not None

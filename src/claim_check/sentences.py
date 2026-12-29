"""Item A1: an abstract split into sentences.

A sentence ends at ``.``, ``?`` or ``!`` before a space and a capital, an opening bracket or a digit. It does not
end inside a closed pair of brackets, after an abbreviation, or between two digits.
"""
from __future__ import annotations

import re

from .borrowed import normalise
from .settings import Settings

_MIDDLE_DOT = re.compile(r"(?<![\d.·•])(\d*)[·‧∙⋅•](?=\d)")
_ABBREVIATED_NAME = re.compile(r"(?:[A-Za-z]\.){2,}")
_OPENING = "([{\"'“‘"


def _inside_brackets(s: str) -> list[bool]:
    """For each character, whether it lies in a bracket pair that is both opened and closed."""
    inside = [False] * len(s)
    opened: list[int] = []
    for i, c in enumerate(s):
        if c in "([":
            opened.append(i)
        elif c in ")]" and opened:
            a = opened.pop()
            if not opened or not inside[a]:
                inside[a:i] = [True] * (i - a)
    return inside


def _ends(s: str, i: int, settings: Settings) -> bool:
    k = i + 1
    while k < len(s) and s[k] == " ":
        k += 1
    if k == len(s):
        return False
    if k == i + 1:
        # A full stop with no space after it ends a sentence only where two sentences were plainly run together:
        # a word of four letters or more, or a closing bracket, then a capitalised word ("group.This study").
        before = re.search(r"(?:[a-z]{4,}|[)\]])$", s[:i])
        return s[i] == "." and before is not None and re.match(r"[A-Z][a-z]{2,}", s[k:]) is not None
    after = s[k]
    if not (after.isupper() or after in _OPENING or (after.isdigit() and not s[i - 1:i].isdigit())):
        return False
    if s[i] != ".":
        return True
    token = s[s.rfind(" ", 0, i) + 1: i + 1].lstrip(_OPENING)
    return token.lower() not in settings.abbreviations and not _ABBREVIATED_NAME.fullmatch(token)


def split_sentences(text: str, settings: Settings) -> list[str]:
    """The sentences of ``text`` in normalised characters, without the labels of a structured abstract."""
    out = []
    for paragraph in text.split("\n"):
        s = normalise(_MIDDLE_DOT.sub(lambda m: (m.group(1) or "0") + ".", paragraph)).strip()
        inside, start = _inside_brackets(s), 0
        stops = [i for i, c in enumerate(s) if c in ".?!" and not inside[i] and _ends(s, i, settings)]
        for stop in stops + [len(s) - 1]:
            sentence = s[start: stop + 1].strip()
            start = stop + 1
            while m := settings.label_re.match(sentence):
                sentence = sentence[m.end():]
            if sentence:
                out.append(sentence)
    return out

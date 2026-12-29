"""The US screen: a pinned word list read by code, never by a model.

A paper's title and abstract are matched against the word list of ``protocol/us_terms.toml``; the paper is
classed ``us``, ``not_us`` or ``unclear``. The class only orders the pilot sample (US papers first); it never
removes a paper. The list's checksum is pinned in the protocol under ``[us_priority]``.
"""
from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

CLASSES = ("us", "not_us", "unclear")

_MASKED = " \u00a6 "
_SPACES = re.compile("[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")
_APOSTROPHES = re.compile("[\u2018\u2019\u201b\u02bc\u2032]")
_DASHES = re.compile("[\u2010-\u2015\u2212]")
_TABLES = {"list", "us", "other", "masks", "us_unless"}


class UsTermsChanged(ValueError):
    """The word list differs from the checksum pinned in the protocol."""


@dataclass(frozen=True)
class UsTerms:
    version: str
    us: tuple[str, ...]
    other: tuple[str, ...]
    masks: tuple[str, ...]
    unless: tuple[tuple[str, tuple[str, ...]], ...]
    sha256: str


@dataclass(frozen=True)
class UsPriority:
    us_first: bool
    terms: UsTerms


@dataclass(frozen=True)
class Screen:
    cls: str
    us: tuple[str, ...]
    other: tuple[str, ...]


def _words(value, where: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{where} must be a list of words")
    for w in value:
        if not isinstance(w, str) or not w or w != w.strip():
            raise ValueError(f"{where} must hold non-empty words with no leading or trailing space")
    if len(set(value)) != len(value):
        raise ValueError(f"{where} must not repeat a word")
    return tuple(value)


def _terms_table(data: dict, name: str) -> tuple[str, ...]:
    table = data[name]
    if not isinstance(table, dict) or set(table) != {"terms"}:
        raise ValueError(f"'{name}' must have exactly the key 'terms'")
    return _words(table["terms"], f"'{name}.terms'")


def load_us_terms(path: str | Path) -> UsTerms:
    raw = Path(path).read_bytes().replace(b"\r\n", b"\n")
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"US word list is not valid TOML: {exc}") from None
    if set(data) - _TABLES or not {"list", "us", "other", "masks"} <= set(data):
        raise ValueError("US word list must have the tables list, us, other, masks and us_unless")
    head = data["list"]
    if not isinstance(head, dict) or set(head) != {"version"}:
        raise ValueError("'list' must have exactly the key 'version'")
    if not isinstance(head["version"], str) or not head["version"]:
        raise ValueError("'list.version' must be a non-empty string")
    us, other, masks = (_terms_table(data, n) for n in ("us", "other", "masks"))
    both = sorted(set(us) & set(other))
    if both:
        raise ValueError("a word is in both 'us' and 'other': " + ", ".join(both))
    entries = data.get("us_unless", [])
    if not isinstance(entries, list):
        raise ValueError("'us_unless' must be a list of tables")
    unless, seen = [], set()
    for e in entries:
        if not isinstance(e, dict) or set(e) != {"term", "unless"}:
            raise ValueError("each 'us_unless' entry must have exactly the keys 'term' and 'unless'")
        term = e["term"]
        if not isinstance(term, str) or term not in us:
            raise ValueError("an 'us_unless' term must be a word of 'us'")
        if term in seen:
            raise ValueError(f"'us_unless' names {term!r} twice")
        seen.add(term)
        unless.append((term, _words(e["unless"], f"'us_unless' words of {term!r}")))
    return UsTerms(head["version"], us, other, masks, tuple(unless), hashlib.sha256(raw).hexdigest())


def load_us_priority(protocol_path: str | Path) -> UsPriority | None:
    protocol_path = Path(protocol_path)
    try:
        data = tomllib.loads(protocol_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None
    if "us_priority" not in data:
        return None
    table = data["us_priority"]
    if not isinstance(table, dict) or set(table) != {"terms", "terms_sha256", "us_first"}:
        raise ValueError("'us_priority' must have exactly the keys terms, terms_sha256 and us_first")
    name, pinned, us_first = table["terms"], table["terms_sha256"], table["us_first"]
    if not isinstance(us_first, bool):
        raise ValueError("'us_priority.us_first' must be true or false")
    if (not isinstance(name, str) or not name.endswith(".toml") or "/" in name or "\\" in name
            or name.startswith(".")):
        raise ValueError("'us_priority.terms' must be a bare .toml file name beside the protocol")
    if not isinstance(pinned, str):
        raise ValueError("'us_priority.terms_sha256' must be a string")
    terms = load_us_terms(protocol_path.parent / name)
    if terms.sha256 != pinned:
        raise UsTermsChanged("the US word list changed after it was pinned")
    return UsPriority(us_first, terms)


def _pattern(term: str, any_case: bool) -> re.Pattern:
    flags = re.IGNORECASE if any_case and term != term.upper() else 0
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", flags)


def _found(terms, text: str, any_case: bool) -> list[str]:
    return sorted(t for t in terms if _pattern(t, any_case).search(text))


def screen_text(text: str, terms: UsTerms) -> Screen:
    text = " ".join(_DASHES.sub("-", _APOSTROPHES.sub("'", _SPACES.sub(" ", text or ""))).split())
    any_case = not any(ch.islower() for ch in text)
    for m in sorted(terms.masks, key=len, reverse=True):
        text = _pattern(m, any_case).sub(_MASKED, text)
    blocked = {t for t, unless in terms.unless if _found(unless, text, any_case)}
    us = tuple(t for t in _found(terms.us, text, any_case) if t not in blocked)
    other = tuple(_found(terms.other, text, any_case))
    return Screen("us" if us else "not_us" if other else "unclear", us, other)


def screen_paper(title, abstract, terms: UsTerms) -> Screen:
    return screen_text((title or "") + "\n" + (abstract or ""), terms)

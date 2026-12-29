"""Hosts that refuse scripted downloads, and how many of their papers are downloaded by hand.

The protocol's ``[hand]`` table names the hosts and the quota. The scripted download passes over papers on these
hosts; the first ``papers`` of them in the sample's order are downloaded by hand. This module only reads the
table and answers questions about it; it makes no network request.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from table_check.corpus.fetch import _plain_host_name
from table_check.corpus.rules import load_corpus_rules


@dataclass(frozen=True)
class HandRules:
    hosts: frozenset[str]
    papers: int


def _check_hosts(hosts) -> frozenset[str]:
    if not isinstance(hosts, list) or not hosts:
        raise ValueError("'hand.hosts' must be a non-empty list of host names")
    for h in hosts:
        if not isinstance(h, str) or not h:
            raise ValueError("'hand.hosts' must hold only non-empty strings")
        if h != h.lower():
            raise ValueError(f"'hand.hosts' must be lower case: {h!r}")
        if h.endswith("."):
            raise ValueError(f"'hand.hosts' must not end with a dot: {h!r}")
        if h.startswith("www."):
            raise ValueError(f"'hand.hosts' must not start with 'www.': {h!r}")
        if not _plain_host_name(h):
            raise ValueError(f"'hand.hosts' must hold plain host names: {h!r}")
    if len(set(hosts)) != len(hosts):
        raise ValueError("'hand.hosts' must not repeat a host")
    return frozenset(hosts)


def load_hand_rules(protocol_path: str | Path) -> HandRules | None:
    protocol_path = Path(protocol_path)
    try:
        data = tomllib.loads(protocol_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None
    if "hand" not in data:
        return None
    table = data["hand"]
    if not isinstance(table, dict) or set(table) != {"hosts", "papers"}:
        raise ValueError("'hand' must have exactly the keys hosts and papers")
    hosts = _check_hosts(table["hosts"])
    papers = table["papers"]
    size = load_corpus_rules(protocol_path).sample_size
    if not isinstance(papers, int) or isinstance(papers, bool) or not 0 <= papers < size:
        raise ValueError(f"'hand.papers' must be a whole number from 0 to below the sample size ({size})")
    return HandRules(hosts, papers)


def host_of(url: str | None) -> str | None:
    """The lower-case host of an http or https URL, without its port, one trailing dot and one leading ``www.``."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    host = host.lower()
    if host.endswith("."):
        host = host[:-1]
    return host[4:] if host.startswith("www.") else host


def on_hand_host(candidate, rules: HandRules) -> bool:
    return host_of(candidate.pdf_url) in rules.hosts


def hand_slots(order, by_id, rules: HandRules) -> list[str]:
    """The first ``rules.papers`` paper ids in ``order`` that sit on a hand host, in order."""
    slots: list[str] = []
    for paper_id in order:
        if len(slots) >= rules.papers:
            break
        if on_hand_host(by_id[paper_id], rules):
            slots.append(paper_id)
    return slots

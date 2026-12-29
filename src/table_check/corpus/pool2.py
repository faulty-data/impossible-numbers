"""The second pool (amendment 1.2): works chosen by publisher and subfield instead of by journal.

The protocol's ``[pool2]`` table names the publishers and subfields by their OpenAlex ids. The harvest asks one
query per (publisher, subfield, publication year), paged by page number, because a pair can hold over 10,000
works and a query returns at most 10,000. It
leaves out every work of the first pool's harvest. All network access is through the fetcher of ``corpus/fetch.py``."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import unicodedata
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from table_check.corpus import utc_stamp, write_bytes_atomic, write_json, write_jsonl
from table_check.corpus.harvest import HarvestExists, HarvestFailed, _read_page
from table_check.corpus.openalex import InvalidWork, candidate_to_dict, parse_work, MAX_RESULTS, pool2_works_url, read_abstract
from table_check.corpus.rules import CC_LICENCES, load_corpus_rules
from table_check.gate import _DASHES  # every Unicode hyphen, dash and minus, as the gate uses

_PUBLISHER = re.compile(r"P[1-9][0-9]*")
_SUBFIELD = re.compile(r"[1-9][0-9]{3}")
_SHA = re.compile(r"[0-9a-f]{64}")
_SEED = re.compile(r"[A-Za-z0-9._-]{1,64}")
_KEYS = {"seed", "first_pool_candidates_sha256", "publishers", "subfields", "topic"}
POOL_NAME = "pool2"


@dataclass(frozen=True)
class Pool2Rules:
    seed: str
    first_pool_candidates_sha256: str
    publishers: tuple[tuple[str, str], ...]      # (OpenAlex id, name)
    subfields: tuple[tuple[str, str], ...]
    topics: tuple[tuple[str, tuple[str, ...]], ...] = ()      # (name, phrases)

    def record(self) -> dict:
        """What a harvest writes about the pool it was made for, and what the sample checks it against."""
        return {"seed": self.seed, "first_pool_candidates_sha256": self.first_pool_candidates_sha256,
                "publishers": [{"id": i, "name": n} for i, n in self.publishers],
                "subfields": [{"id": i, "name": n} for i, n in self.subfields],
                "topics": [{"name": n, "phrases": list(ph)} for n, ph in self.topics]}


def _named_ids(table: dict, key: str, pattern: re.Pattern) -> tuple[tuple[str, str], ...]:
    items = table[key]
    if not isinstance(items, list) or not items:
        raise ValueError(f"pool2.{key} must be a non-empty list")
    out = []
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"id", "name"} or not isinstance(item["id"], str)
                or not pattern.fullmatch(item["id"]) or not isinstance(item["name"], str) or not item["name"]):
            raise ValueError(f"pool2.{key} must hold tables with an OpenAlex id and a name")
        out.append((item["id"], item["name"]))
    if len({i for i, _ in out}) != len(out):
        raise ValueError(f"pool2.{key} repeats an id")
    return tuple(out)


def _topics(table: dict) -> tuple[tuple[str, tuple[str, ...]], ...]:
    items = table["topic"]
    if not isinstance(items, list) or not items:
        raise ValueError("pool2.topic must be a non-empty list of tables")
    out = []
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"name", "phrases"} or not isinstance(item["name"], str)
                or not item["name"] or not isinstance(item["phrases"], list) or not item["phrases"]
                or not all(isinstance(p, str) and p.strip() == p and p for p in item["phrases"])):
            raise ValueError("pool2.topic must hold tables with a name and a non-empty list of phrases")
        out.append((item["name"], tuple(item["phrases"])))
    if len({n for n, _ in out}) != len(out):
        raise ValueError("pool2.topic repeats a name")
    return tuple(out)


def normalise(text: str) -> str:
    """NFKC, every dash written as a plain hyphen, and every run of whitespace as one space."""
    return " ".join(_DASHES.sub("-", unicodedata.normalize("NFKC", text)).split())


def phrase_pattern(phrase: str) -> re.Pattern:
    """A phrase as a case-blind pattern with a word boundary at both ends; every other character, a space or a
    hyphen included, must match as written (after the same normalisation as the text)."""
    return re.compile(r"(?<!\w)" + re.escape(normalise(phrase)) + r"(?!\w)", re.IGNORECASE)


def tag_topics(title, abstract, topics) -> tuple[str, ...]:
    """The names of the topics, in the protocol's order, that have a phrase in the title or in the abstract (the
    title alone when there is no abstract). Tagging never affects eligibility or order."""
    texts = [normalise(t) for t in (title, abstract) if t]       # each is searched alone: no phrase spans the two
    return tuple(name for name, phrases in topics
                 if any(phrase_pattern(p).search(t) for p in phrases for t in texts))


def load_pool2(protocol_path) -> Pool2Rules | None:
    """The protocol's [pool2] table, or None when it has none."""
    try:
        data = tomllib.loads(Path(protocol_path).read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None
    if "pool2" not in data:
        return None
    table = data["pool2"]
    if not isinstance(table, dict) or set(table) != _KEYS:
        raise ValueError("'pool2' must have exactly the keys " + ", ".join(sorted(_KEYS)))
    if not isinstance(table["seed"], str) or not _SEED.fullmatch(table["seed"]):
        raise ValueError("pool2.seed must be 1 to 64 letters, digits, '.', '_' or '-'")
    sha = table["first_pool_candidates_sha256"]
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise ValueError("pool2.first_pool_candidates_sha256 must be a lower-case SHA-256 checksum")
    return Pool2Rules(table["seed"], sha, _named_ids(table, "publishers", _PUBLISHER),
                      _named_ids(table, "subfields", _SUBFIELD), _topics(table))


@dataclass(frozen=True)
class Pool2Summary:
    pairs: int
    requests: int
    candidates: int
    unparsed: int
    left_out_first_pool: int
    duplicates: int


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def first_pool_ids(first_pool_dir, pool2: Pool2Rules) -> frozenset[str]:
    """The paper ids of the first pool's candidates.jsonl, after its checksum is checked against the protocol."""
    try:
        data = (Path(first_pool_dir) / "candidates.jsonl").read_bytes()
    except OSError:
        raise HarvestFailed("the first pool's candidates.jsonl cannot be read") from None
    if hashlib.sha256(data).hexdigest() != pool2.first_pool_candidates_sha256:
        raise HarvestFailed("the first pool's candidates.jsonl is not the one the protocol names")
    try:
        return frozenset(json.loads(line)["paper_id"] for line in data.decode("utf-8").split("\n") if line)
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        raise HarvestFailed("the first pool's candidates.jsonl cannot be read") from None


def year_slices(from_date: str, last_year: int) -> list[tuple[int, str, str]]:
    """One slice per publication year, from the year of ``from_date`` (which starts the first slice) to
    ``last_year``: (year, first day, last day)."""
    first = int(from_date[:4])
    return [(y, from_date if y == first else f"{y}-01-01", f"{y}-12-31") for y in range(first, last_year + 1)]


def harvest_pool2(protocol_path, out_dir, first_pool_dir, fetcher, now=_utc_now) -> Pool2Summary:
    rules = load_corpus_rules(protocol_path)
    pool2 = load_pool2(protocol_path)
    if pool2 is None:
        raise ValueError("the protocol has no [pool2] table")
    first_ids = first_pool_ids(first_pool_dir, pool2)          # before any request
    out = Path(out_dir)
    if (out / "candidates.jsonl").exists() or (out / "harvest.json").exists():
        raise HarvestExists("this folder already holds a harvest")
    retrieved = utc_stamp(now())
    out.mkdir(parents=True, exist_ok=True)

    requests: list[dict] = []
    per_pair: dict[str, dict] = {}
    unparsed: list[dict] = []
    candidates: dict[str, object] = {}
    abstracts = {"present": 0, "absent": 0, "unreadable": 0}
    left_out = duplicates = 0
    per_slice: dict[str, dict] = {}
    for pub_id, _ in pool2.publishers:
        for sub_id, _ in pool2.subfields:
            pair = f"{pub_id}|{sub_id}"
            per_pair[pair] = {"count": 0, "parsed": 0, "unparsed": 0, "left_out_first_pool": 0, "duplicates": 0}
            for year, from_date, to_date in year_slices(rules.from_date, int(retrieved[:4])):
                key = f"{pair}|{year}"
                seen: set[str] = set()
                total = None
                read = parsed = bad = left = dup = 0
                p = 0
                while True:
                    p += 1
                    label = f"{key} page {p}"
                    url = pool2_works_url(pub_id, sub_id, from_date, to_date, rules, p)
                    body, count, results = _read_page(fetcher, url, label)
                    if total is None:
                        if count > MAX_RESULTS:
                            raise HarvestFailed(f"{label}: more than 10,000 works in one year of one pair; "
                                                "the year must be cut finer before this harvest can be made")
                        total = count
                    elif count != total:
                        raise HarvestFailed(f"{label}: count changed while paging")
                    rel = f"raw/openalex/{pub_id}.{sub_id}.{year}.p{p}.json"
                    write_bytes_atomic(out / rel, body)
                    requests.append({"url": url, "file": rel, "sha256": hashlib.sha256(body).hexdigest(),
                                     "bytes": len(body)})
                    if total > 0 and not results:
                        raise HarvestFailed(f"{label}: an empty page while works are still to come")
                    for obj in results:
                        raw_id = obj.get("id") if isinstance(obj, dict) else None
                        if isinstance(raw_id, str):
                            if raw_id in seen:
                                raise HarvestFailed(f"{label}: a work came twice in one query")
                            seen.add(raw_id)
                        read += 1
                        if read > total:
                            raise HarvestFailed(f"{label}: more works than the count")
                        try:
                            c = parse_work(obj, None, sub_id)
                            c = dataclasses.replace(c, topics=tag_topics(c.title, c.abstract, pool2.topics))
                        except InvalidWork as e:
                            bad += 1
                            unparsed.append({"slice": key, "page": p, "reason": str(e)})
                            continue
                        if c.paper_id in first_ids:
                            left += 1
                        elif c.paper_id in candidates:
                            dup += 1                    # kept from the first slice that returned it
                        else:
                            candidates[c.paper_id] = c
                            abstracts[read_abstract(obj)[1]] += 1
                            parsed += 1
                    if read >= total:
                        break
                per_slice[key] = {"count": total, "parsed": parsed, "unparsed": bad,
                                  "left_out_first_pool": left, "duplicates": dup}
                for k, v in (("count", total), ("parsed", parsed), ("unparsed", bad),
                             ("left_out_first_pool", left), ("duplicates", dup)):
                    per_pair[pair][k] += v
                left_out += left
                duplicates += dup

    ordered = sorted(candidates.values(), key=lambda c: str(c.paper_id))
    write_jsonl(out / "candidates.jsonl", (candidate_to_dict(c) for c in ordered))
    cand_bytes = (out / "candidates.jsonl").read_bytes()
    by_licence: dict[str, int] = {}
    by_version: dict[str, int] = {}
    by_subfield: dict[str, int] = {}
    by_topic: dict[str, int] = {name: 0 for name, _ in pool2.topics}
    for c in ordered:
        for t in c.topics:
            by_topic[t] += 1
        by_licence[c.licence] = by_licence.get(c.licence, 0) + 1
        key = c.version if c.version is not None else "none"
        by_version[key] = by_version.get(key, 0) + 1
        by_subfield[c.subfield_id] = by_subfield.get(c.subfield_id, 0) + 1
    write_json(out / "harvest.json", {
        "pool": POOL_NAME,
        "pool2": pool2.record(),
        "first_pool_dir": os.path.relpath(Path(first_pool_dir).resolve(), out.resolve()).replace(os.sep, "/"),
        "retrieved_utc": retrieved,
        "from_date": rules.from_date,
        "work_type": rules.work_type,
        "filter_licences": list(CC_LICENCES),
        "requests": requests,
        "per_pair": per_pair,
        "per_slice": per_slice,
        "left_out_first_pool": left_out,
        "duplicates": duplicates,
        "unparsed": unparsed,
        "by_licence": by_licence,
        "by_version": by_version,
        "by_subfield": dict(sorted(by_subfield.items())),
        "by_topic": by_topic,
        "tagged_on_title_only": sum(1 for c in ordered if c.abstract is None),
        "abstracts": abstracts,
        "candidates": len(ordered),
        "candidates_sha256": hashlib.sha256(cand_bytes).hexdigest(),
    })
    return Pool2Summary(len(per_pair), len(requests), len(ordered), len(unparsed), left_out, duplicates)

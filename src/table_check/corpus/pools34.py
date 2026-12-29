"""The third and fourth pools (amendment 1.3 draft): loaders for the protocol's [pool3] and [pool4] tables, and
their harvests.

The third pool is drawn by subject phrases, from any publisher: one query per phrase per slice, and code keeps a
work only if one of the exact phrases is in its title or abstract (OpenAlex matches word stems). The fourth pool is
drawn by subfield, from any publisher, with at least one author at an institution of one country. Both leave out
every work of the earlier pools. A slice is a year; a year that OpenAlex says holds over 10,000 works is queried
month by month instead. All network access is through the fetcher of ``corpus/fetch.py``."""
from __future__ import annotations

import calendar
import hashlib
import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from table_check.corpus import utc_stamp, write_bytes_atomic, write_json, write_jsonl
from table_check.corpus.harvest import HarvestExists, HarvestFailed, _read_page, _utc_now
from table_check.corpus.openalex import (
    MAX_RESULTS, InvalidWork, Pool3Candidate, candidate_to_dict, parse_work, pool3_works_url, pool4_works_url,
    read_abstract,
)
from table_check.corpus.pool2 import (
    _SEED, _SHA, _SUBFIELD, _named_ids, _topics, normalise, phrase_pattern, tag_topics, year_slices,
)
from table_check.corpus.rules import CC_LICENCES, load_corpus_rules

_COUNTRY = re.compile(r"[A-Z]{2}")
_SUBFIELD_URL = re.compile(r"https://openalex\.org/subfields/([1-9][0-9]{3})")
_FORBIDDEN = '"|,:\\'
_KEYS3 = {"seed", "phrases", "priority_phrases", "earlier_pools_candidates_sha256"}
_KEYS4 = {"seed", "subfields", "author_country", "earlier_pools_candidates_sha256"}


@dataclass(frozen=True)
class Pool3Rules:
    seed: str
    phrases: tuple[str, ...]
    priority_phrases: tuple[str, ...]
    earlier_pools_candidates_sha256: tuple[str, ...]
    topics: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def record(self) -> dict:
        return {"seed": self.seed, "phrases": list(self.phrases), "priority_phrases": list(self.priority_phrases),
                "earlier_pools_candidates_sha256": list(self.earlier_pools_candidates_sha256),
                "topics": [{"name": n, "phrases": list(ph)} for n, ph in self.topics]}


@dataclass(frozen=True)
class Pool4Rules:
    seed: str
    subfields: tuple[tuple[str, str], ...]
    author_country: str
    earlier_pools_candidates_sha256: tuple[str, ...]
    topics: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def record(self) -> dict:
        return {"seed": self.seed, "subfields": [{"id": i, "name": n} for i, n in self.subfields],
                "author_country": self.author_country,
                "earlier_pools_candidates_sha256": list(self.earlier_pools_candidates_sha256),
                "topics": [{"name": n, "phrases": list(ph)} for n, ph in self.topics]}


def _read_toml(protocol_path) -> dict:
    try:
        return tomllib.loads(Path(protocol_path).read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None


def _table(data: dict, name: str, keys: set, n_earlier: int) -> dict | None:
    if name not in data:
        return None
    table = data[name]
    if not isinstance(table, dict) or set(table) != keys:
        raise ValueError(f"'{name}' must have exactly the keys " + ", ".join(sorted(keys)))
    if not isinstance(table["seed"], str) or not _SEED.fullmatch(table["seed"]):
        raise ValueError(f"{name}.seed must be 1 to 64 letters, digits, '.', '_' or '-'")
    shas = table["earlier_pools_candidates_sha256"]
    if (not isinstance(shas, list) or len(shas) != n_earlier
            or not all(isinstance(s, str) and _SHA.fullmatch(s) for s in shas)):
        raise ValueError(f"{name}.earlier_pools_candidates_sha256 must be a list of exactly {n_earlier} "
                         "lower-case SHA-256 checksums")
    return table


def _phrase_list(table: dict, name: str, key: str) -> tuple[str, ...]:
    items = table[key]
    if not isinstance(items, list) or not items:
        raise ValueError(f"{name}.{key} must be a non-empty list")
    for p in items:
        if not isinstance(p, str) or not p or p.strip() != p:
            raise ValueError(f"{name}.{key} must hold non-empty strings with no space at either end")
        if any(ch in p for ch in _FORBIDDEN):
            raise ValueError(f"{name}.{key} holds a phrase with a double quote, comma, pipe, colon or backslash: {p!r}")
    if len({normalise(p).lower() for p in items}) != len(items):
        raise ValueError(f"{name}.{key} repeats a phrase")
    return tuple(items)


def _top_topics(data: dict, name: str):
    if "topic" not in data:
        raise ValueError(f"the protocol has {name} but no top-level [[topic]] list")
    try:
        return _topics({"topic": data["topic"]})
    except ValueError as exc:
        raise ValueError(str(exc).replace("pool2.topic", "topic")) from None


def load_pool3(protocol_path) -> Pool3Rules | None:
    """The protocol's [pool3] table, or None when it has none. The topics are the top-level [[topic]] list."""
    data = _read_toml(protocol_path)
    table = _table(data, "pool3", _KEYS3, 2)
    if table is None:
        return None
    phrases = _phrase_list(table, "pool3", "phrases")
    priority = _phrase_list(table, "pool3", "priority_phrases")
    if not set(priority) <= set(phrases):
        raise ValueError("pool3.priority_phrases holds a phrase that is not in pool3.phrases")
    return Pool3Rules(table["seed"], phrases, priority, tuple(table["earlier_pools_candidates_sha256"]),
                      _top_topics(data, "[pool3]"))


def load_pool4(protocol_path) -> Pool4Rules | None:
    """The protocol's [pool4] table, or None when it has none."""
    data = _read_toml(protocol_path)
    table = _table(data, "pool4", _KEYS4, 2)
    if table is None:
        return None
    country = table["author_country"]
    if not isinstance(country, str) or not (country.isascii() and _COUNTRY.fullmatch(country)):
        raise ValueError("pool4.author_country must be two upper-case ASCII letters")
    return Pool4Rules(table["seed"], _pool4_subfields(table), country,
                      tuple(table["earlier_pools_candidates_sha256"]), _top_topics(data, "[pool4]"))


def _pool4_subfields(table: dict):
    try:
        return _named_ids(table, "subfields", _SUBFIELD)
    except ValueError as exc:
        raise ValueError(str(exc).replace("pool2.", "pool4.")) from None


@dataclass(frozen=True)
class PoolSummary:
    queries: int
    requests: int
    candidates: int
    unparsed: int
    left_out_earlier_pools: int
    duplicates: int
    dropped_no_exact_phrase: int = 0
    dropped_abstract_unreadable: int = 0


def earlier_pool_ids(earlier_pool_dirs, shas) -> frozenset[str]:
    """The paper ids of the earlier pools' candidates.jsonl files, after each one's checksum is checked against the
    protocol's list (same order, same number)."""
    dirs = list(earlier_pool_dirs)
    if len(dirs) != len(shas):
        raise HarvestFailed(f"the protocol names {len(shas)} earlier pools and {len(dirs)} folders were given")
    ids: set[str] = set()
    for n, (d, want) in enumerate(zip(dirs, shas), start=1):
        try:
            data = (Path(d) / "candidates.jsonl").read_bytes()
        except OSError:
            raise HarvestFailed(f"earlier pool {n}: candidates.jsonl cannot be read") from None
        if hashlib.sha256(data).hexdigest() != want:
            raise HarvestFailed(f"earlier pool {n}: candidates.jsonl is not the one the protocol names")
        try:
            ids.update(json.loads(line)["paper_id"] for line in data.decode("utf-8").split("\n") if line)
        except (UnicodeDecodeError, ValueError, KeyError, TypeError):
            raise HarvestFailed(f"earlier pool {n}: candidates.jsonl cannot be read") from None
    return frozenset(ids)


def third_pool_ids(third_dir, protocol_path) -> tuple[frozenset[str], str]:
    """The paper ids and the candidates checksum of the third pool's folder, after checking that it is a harvest of
    the third pool made under this protocol: harvest.json readable, ``"pool": "pool3"``, its [pool3] record equal to the
    protocol's, and candidates.jsonl the file whose checksum harvest.json records. The third pool is harvested after
    the protocol is frozen, so the protocol cannot pin its checksum."""
    d = Path(third_dir)
    try:
        h = json.loads((d / "harvest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise HarvestFailed("third pool: harvest.json cannot be read") from None
    if not isinstance(h, dict) or h.get("pool") != "pool3":
        raise HarvestFailed("third pool: harvest.json is not a harvest of the third pool")
    rules = load_pool3(protocol_path)
    if rules is None:
        raise HarvestFailed("third pool: the protocol has no [pool3] table")
    if h.get("pool3") != rules.record():
        raise HarvestFailed("third pool: its harvest was made under other [pool3] rules than the protocol's")
    try:
        data = (d / "candidates.jsonl").read_bytes()
    except OSError:
        raise HarvestFailed("third pool: candidates.jsonl cannot be read") from None
    digest = hashlib.sha256(data).hexdigest()
    if not isinstance(h.get("candidates_sha256"), str) or digest != h["candidates_sha256"]:
        raise HarvestFailed("third pool: candidates.jsonl is not the one its harvest.json records")
    try:
        ids = frozenset(json.loads(line)["paper_id"] for line in data.decode("utf-8").split("\n") if line)
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        raise HarvestFailed("third pool: candidates.jsonl cannot be read") from None
    return ids, digest


def month_slices(start: str, last_day_of_year: str) -> list[tuple[str, str, str]]:
    """The months of the year slice that starts at ``start`` and ends at ``last_day_of_year``:
    (YYYY-MM, first day, last day). The first month starts at ``start``, which may be after the 1st."""
    year, first_month = int(start[:4]), int(start[5:7])
    out = []
    for m in range(first_month, 13):
        first = start if m == first_month else f"{year}-{m:02d}-01"
        out.append((f"{year}-{m:02d}", first, f"{year}-{m:02d}-{calendar.monthrange(year, m)[1]:02d}"))
    assert out[-1][2] == last_day_of_year
    return out


def _subfield_of(obj) -> str | None:
    topic = obj.get("primary_topic") if isinstance(obj, dict) else None
    sub = topic.get("subfield") if isinstance(topic, dict) else None
    raw = sub.get("id") if isinstance(sub, dict) else None
    match = _SUBFIELD_URL.fullmatch(raw) if isinstance(raw, str) else None
    return match.group(1) if match else None


def _harvest(pool: str, protocol_path, out_dir, earlier_pool_dirs, fetcher, now) -> PoolSummary:
    rules = load_corpus_rules(protocol_path)
    pool_rules = (load_pool3 if pool == "pool3" else load_pool4)(protocol_path)
    if pool_rules is None:
        raise ValueError(f"the protocol has no [{pool}] table")
    earlier_pool_dirs = list(earlier_pool_dirs)
    third_sha = None
    if pool == "pool4":                                     # first, second, third pool; the third is not pinned
        if len(earlier_pool_dirs) != 3:
            raise HarvestFailed(f"the fourth pool needs 3 earlier folders (first, second, third pool); {len(earlier_pool_dirs)} given")
        earlier_ids = earlier_pool_ids(earlier_pool_dirs[:2], pool_rules.earlier_pools_candidates_sha256)
        third_ids, third_sha = third_pool_ids(earlier_pool_dirs[2], protocol_path)
        earlier_ids = earlier_ids | third_ids
    else:
        earlier_ids = earlier_pool_ids(earlier_pool_dirs, pool_rules.earlier_pools_candidates_sha256)   # before any request
    out = Path(out_dir)
    try:                                                    # before any request, file or folder
        earlier_rel = [os.path.relpath(Path(d).resolve(), out.resolve()).replace(os.sep, "/") for d in earlier_pool_dirs]
    except ValueError:
        raise HarvestFailed("an earlier pool's folder must be on the same drive as the output folder") from None
    if (out / "candidates.jsonl").exists() or (out / "harvest.json").exists():
        raise HarvestExists("this folder already holds a harvest")
    retrieved = utc_stamp(now())
    out.mkdir(parents=True, exist_ok=True)

    if pool == "pool3":
        patterns = [(ph, phrase_pattern(ph)) for ph in pool_rules.phrases]
        priority = set(pool_rules.priority_phrases)
        queries = [(ph, f"q{i:02d}", (lambda a, b, pg, ph=ph: pool3_works_url(ph, a, b, rules, pg)))
                   for i, ph in enumerate(pool_rules.phrases, start=1)]
    else:
        sub_ids = [i for i, _ in pool_rules.subfields]
        queries = [(sid, f"s{sid}", (lambda a, b, pg, sid=sid: pool4_works_url(sid, pool_rules.author_country, a, b, rules, pg)))
                   for sid in sub_ids]

    requests: list[dict] = []
    per_slice: dict[str, dict] = {}
    unparsed: list[dict] = []
    candidates: dict[str, object] = {}
    abstracts = {"present": 0, "absent": 0, "unreadable": 0}
    totals = {"duplicates": 0}
    distinct: dict[str, set[str]] = {"left_out": set(), "dropped": set(), "unreadable": set()}   # by work, not by hit

    def read_slice(qkey, fname, slice_name, url_of, can_split):
        """Every page of one slice: (count, [(page, work)]); None when a year reports over 10,000 works and may be split."""
        seen: set[str] = set()
        total = None
        read = 0
        works: list = []
        p = 0
        while True:
            p += 1
            label = f"{qkey}|{slice_name} page {p}"
            url = url_of(p)
            body, count, results = _read_page(fetcher, url, label)
            rel = f"raw/openalex/{pool}.{fname}.{slice_name}.p{p}.json"
            write_bytes_atomic(out / rel, body)
            requests.append({"url": url, "file": rel, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)})
            if total is None:
                if count > MAX_RESULTS:
                    if can_split:
                        return count, None
                    raise HarvestFailed(f"{label}: more than 10,000 works in one month; this harvest cannot be made")
                total = count
            elif count != total:
                raise HarvestFailed(f"{label}: count changed while paging")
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
                works.append((p, obj))
            if read >= total:
                return total, works

    def consume(qkey, slice_name, count, works):
        parsed = bad = left = dup = dropped = unreadable = 0
        for p, obj in works:
            try:
                if pool == "pool3":
                    base = parse_work(obj, None, "")
                else:
                    base = parse_work(obj, None, qkey)
            except InvalidWork as e:
                bad += 1
                unparsed.append({"slice": f"{qkey}|{slice_name}", "page": p, "reason": str(e)})
                continue
            fields = {f: getattr(base, f) for f in base.__dataclass_fields__}
            fields["topics"] = tag_topics(base.title, base.abstract, pool_rules.topics)
            if pool == "pool3":
                texts = [normalise(t) for t in (base.title, base.abstract) if t]     # each searched alone
                found = tuple(ph for ph, pat in patterns if any(pat.search(t) for t in texts))
                if not found:
                    if read_abstract(obj)[1] == "unreadable":
                        unreadable += 1
                        distinct["unreadable"].add(base.paper_id)
                    else:
                        dropped += 1
                        distinct["dropped"].add(base.paper_id)
                    continue
                fields["subfield_id"] = _subfield_of(obj)
                cand = Pool3Candidate(**fields, pool_phrases=found,
                                      part="priority" if priority & set(found) else "comparison")
            else:
                cand = type(base)(**fields)
            if cand.paper_id in earlier_ids:
                left += 1
                distinct["left_out"].add(cand.paper_id)
            elif cand.paper_id in candidates:
                dup += 1                                    # kept from the first query that returned it
            else:
                candidates[cand.paper_id] = cand
                abstracts[read_abstract(obj)[1]] += 1
                parsed += 1
        entry = {"count": count, "parsed": parsed, "unparsed": bad, "left_out_earlier_pools": left, "duplicates": dup}
        if pool == "pool3":
            entry["dropped_no_exact_phrase"] = dropped
            entry["dropped_abstract_unreadable"] = unreadable
        per_slice[f"{qkey}|{slice_name}"] = entry
        totals["duplicates"] += dup

    for qkey, fname, url_fn in queries:
        for year, from_date, to_date in year_slices(rules.from_date, int(retrieved[:4])):
            count, works = read_slice(qkey, fname, str(year), lambda pg: url_fn(from_date, to_date, pg), True)
            if works is not None:
                consume(qkey, str(year), count, works)
                continue
            # The year's first page said over 10,000: its results are discarded, and the year is read by month.
            per_slice[f"{qkey}|{year}"] = {"count": count, "split_by_month": True, "parsed": 0, "unparsed": 0,
                                           "left_out_earlier_pools": 0, "duplicates": 0,
                                           **({"dropped_no_exact_phrase": 0, "dropped_abstract_unreadable": 0}
                                              if pool == "pool3" else {})}
            for name, first, last in month_slices(from_date, to_date):
                mcount, mworks = read_slice(qkey, fname, name, lambda pg, a=first, b=last: url_fn(a, b, pg), False)
                consume(qkey, name, mcount, mworks)

    ordered = sorted(candidates.values(), key=lambda c: str(c.paper_id))
    write_jsonl(out / "candidates.jsonl", (candidate_to_dict(c) for c in ordered))
    cand_bytes = (out / "candidates.jsonl").read_bytes()
    by_licence: dict[str, int] = {}
    by_version: dict[str, int] = {}
    by_subfield: dict[str, int] = {}
    by_topic: dict[str, int] = {name: 0 for name, _ in pool_rules.topics}
    for c in ordered:
        for t in c.topics:
            by_topic[t] += 1
        by_licence[c.licence] = by_licence.get(c.licence, 0) + 1
        key = c.version if c.version is not None else "none"
        by_version[key] = by_version.get(key, 0) + 1
        sub = c.subfield_id if c.subfield_id is not None else "none"
        by_subfield[sub] = by_subfield.get(sub, 0) + 1
    totals_out = {"candidates": len(ordered), "unparsed": len(unparsed), "left_out_earlier_pools": len(distinct["left_out"]),
                  "duplicates": totals["duplicates"]}
    if pool == "pool3":
        totals_out["dropped_no_exact_phrase"] = len(distinct["dropped"])
        totals_out["dropped_abstract_unreadable"] = len(distinct["unreadable"])
        totals_out["by_part"] = {part: sum(1 for c in ordered if c.part == part) for part in ("priority", "comparison")}
        totals_out["by_phrase"] = {ph: sum(1 for c in ordered if ph in c.pool_phrases) for ph in pool_rules.phrases}
    write_json(out / "harvest.json", {
        "pool": pool,
        pool: pool_rules.record(),
        "earlier_pool_dirs": earlier_rel,
        **({"third_pool_candidates_sha256": third_sha} if pool == "pool4" else {}),
        "retrieved_utc": retrieved,
        "from_date": rules.from_date,
        "work_type": rules.work_type,
        "filter_licences": list(CC_LICENCES),
        "requests": requests,
        "per_slice": per_slice,
        "totals": totals_out,
        "unparsed": unparsed,
        "by_licence": by_licence,
        "by_version": by_version,
        "by_subfield": dict(sorted(by_subfield.items())),
        "by_topic": by_topic,
        "abstracts": abstracts,
        "candidates": len(ordered),
        "candidates_sha256": hashlib.sha256(cand_bytes).hexdigest(),
    })
    return PoolSummary(len(queries), len(requests), len(ordered), len(unparsed), len(distinct["left_out"]),
                       totals["duplicates"], len(distinct["dropped"]), len(distinct["unreadable"]))


def harvest_pool3(protocol_path, out_dir, earlier_pool_dirs, fetcher, now=_utc_now) -> PoolSummary:
    return _harvest("pool3", protocol_path, out_dir, earlier_pool_dirs, fetcher, now)


def harvest_pool4(protocol_path, out_dir, earlier_pool_dirs, fetcher, now=_utc_now) -> PoolSummary:
    return _harvest("pool4", protocol_path, out_dir, earlier_pool_dirs, fetcher, now)

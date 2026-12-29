"""The harvest: every OpenAlex reply kept byte for byte, reduced to one sorted file of candidates."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from table_check.corpus import utc_stamp, write_bytes_atomic, write_json, write_jsonl
from table_check.corpus.fetch import FetchError
from table_check.corpus.journals import load_journals
from table_check.corpus.openalex import (
    MAX_RESULTS, InvalidWork, candidate_to_dict, parse_work, read_abstract, works_url,
)
from table_check.corpus.rules import CC_LICENCES, load_corpus_rules

PAGE_MAX_BYTES = 20_000_000


class HarvestFailed(Exception):
    pass


class HarvestExists(Exception):
    pass


@dataclass(frozen=True)
class HarvestSummary:
    journals: int
    requests: int
    candidates: int
    unparsed: int


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _read_page(fetcher, url: str, label: str):
    def fail(why: str) -> HarvestFailed:
        return HarvestFailed(f"{label}: {why}")

    try:
        reply = fetcher.get(url, max_bytes=PAGE_MAX_BYTES)
    except FetchError as e:
        raise fail(e.kind) from None
    if reply.status != 200:
        raise fail(f"HTTP {reply.status}")
    if reply.truncated:
        raise fail("reply too large")
    try:
        data = json.loads(reply.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise fail("not an OpenAlex list") from None
    meta = data.get("meta") if isinstance(data, dict) else None
    count = meta.get("count") if isinstance(meta, dict) else None
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count < 0 or not isinstance(results, list):
        raise fail("not an OpenAlex list")
    return reply.body, count, results


def harvest(protocol_path, out_dir, fetcher, now=_utc_now) -> HarvestSummary:
    rules = load_corpus_rules(protocol_path)
    jl = load_journals(rules.journals_path)
    out = Path(out_dir)
    if (out / "candidates.jsonl").exists() or (out / "harvest.json").exists():
        raise HarvestExists("this folder already holds a harvest")
    retrieved = utc_stamp(now())
    out.mkdir(parents=True, exist_ok=True)

    requests: list[dict] = []
    per_journal: dict[str, dict] = {}
    unparsed: list[dict] = []
    candidates = []
    abstracts = {"present": 0, "absent": 0, "unreadable": 0}
    for journal in jl.journals:
        jid = journal.openalex_id
        seen: set[str] = set()
        total = None
        read = parsed = bad = 0
        p = 0
        while True:
            p += 1
            label = f"{jid} page {p}"
            url = works_url(jid, rules, p)
            body, count, results = _read_page(fetcher, url, label)
            if total is None:
                if count > MAX_RESULTS:
                    raise HarvestFailed(f"{label}: more than 10,000 works")
                total = count
            elif count != total:
                raise HarvestFailed(f"{label}: count changed while paging")
            rel = f"raw/openalex/{jid}.p{p}.json"
            write_bytes_atomic(out / rel, body)
            requests.append({"url": url, "file": rel, "sha256": hashlib.sha256(body).hexdigest(),
                             "bytes": len(body)})
            if total > 0 and not results:
                raise HarvestFailed(f"{label}: count changed while paging")
            for obj in results:
                raw_id = obj.get("id") if isinstance(obj, dict) else None
                if isinstance(raw_id, str):
                    if raw_id in seen:
                        raise HarvestFailed(f"{label}: count changed while paging")
                    seen.add(raw_id)
                read += 1
                if read > total:
                    raise HarvestFailed(f"{label}: count changed while paging")
                try:
                    candidates.append(parse_work(obj, jid))
                    abstracts[read_abstract(obj)[1]] += 1
                    parsed += 1
                except InvalidWork as e:
                    bad += 1
                    unparsed.append({"journal_id": jid, "page": p, "reason": str(e)})
            if read >= total:
                break
        per_journal[jid] = {"count": total, "parsed": parsed, "unparsed": bad}

    candidates.sort(key=lambda c: str(c.paper_id))
    write_jsonl(out / "candidates.jsonl", (candidate_to_dict(c) for c in candidates))
    cand_bytes = (out / "candidates.jsonl").read_bytes()
    by_licence: dict[str, int] = {}
    by_version: dict[str, int] = {}
    for c in candidates:
        by_licence[c.licence] = by_licence.get(c.licence, 0) + 1
        key = c.version if c.version is not None else "none"
        by_version[key] = by_version.get(key, 0) + 1
    write_json(out / "harvest.json", {
        "retrieved_utc": retrieved,
        "journals_file": Path(rules.journals_path).name,
        "journals_sha256": rules.journals_sha256,
        "journals_version": jl.version,
        "journals_status": jl.status,
        "from_date": rules.from_date,
        "work_type": rules.work_type,
        "filter_licences": list(CC_LICENCES),
        "requests": requests,
        "per_journal": per_journal,
        "unparsed": unparsed,
        "by_licence": by_licence,
        "by_version": by_version,
        "abstracts": abstracts,
        "candidates": len(candidates),
        "candidates_sha256": hashlib.sha256(cand_bytes).hexdigest(),
    })
    return HarvestSummary(len(jl.journals), len(requests), len(candidates), len(unparsed))

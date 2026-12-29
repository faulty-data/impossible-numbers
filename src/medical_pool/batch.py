"""Draw one batch of pool 5: walk the part's order after the last rank of the batches before, download each PDF
from PubMed Central's article datasets on Amazon S3 (a route PubMed Central names for automated retrieval), and
accept a paper when PubMed Central lists it as open access under a Creative Commons licence and not retracted,
and the licence statement in its PDF agrees (table_check's licence reading, unchanged). The batch folder gets the
same papers.jsonl and corpus.json as every other batch."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import time
import urllib.request
from pathlib import Path

from cited_order.common import FOLDER
from table_check.corpus import utc_stamp, write_json, write_jsonl
from table_check.corpus.download import download_one
from table_check.corpus.fetch import make_fetcher
from table_check.corpus.nextbatch import _register_lock
from table_check.corpus.run import _ACCEPTING, _CANDIDATE_FIELDS, _MARKER_FIELDS, _licence_of, _pdf_text_reader

from .harvest import UA
from .sample import read

S3 = "https://pmc-oa-opendata.s3.amazonaws.com"
BATCH_SIZE = 500                       # the registered size of a batch (protocol 2.0, item 14)
_CC = {"CC BY", "CC BY-SA", "CC BY-ND", "CC BY-NC", "CC BY-NC-SA", "CC BY-NC-ND", "CC0"}


def _utc():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


def _get(url):
    for i in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return e.code, b""
            time.sleep(5 * (i + 1))
        except Exception:
            time.sleep(5 * (i + 1))
    return None, b""


def pmc_record(pmcid: str):
    """The latest version's metadata in PMC's article datasets, or (None, reason)."""
    st, body = _get(f"{S3}/?list-type=2&prefix={pmcid}.&delimiter=/")
    if st != 200:
        return None, f"list_{st}"
    vers = sorted(int(v) for v in re.findall(rf"<Prefix>{pmcid}\.(\d+)/</Prefix>", body.decode("utf-8")))
    if not vers:
        return None, "not_in_pmc_datasets"
    v = vers[-1]
    st, body = _get(f"{S3}/{pmcid}.{v}/{pmcid}.{v}.json")
    if st != 200:
        return None, f"meta_{st}"
    return json.loads(body), None


def _registry(harvest_dir: Path) -> list[dict]:
    p = harvest_dir / "batches-drawn.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").split("\n") if l.strip()] if p.exists() else []


def draw_batch(harvest_dir, batch_dir, size: int = BATCH_SIZE, fetcher=None, order=None, note=None,
               max_downloads=None) -> dict:
    """One draw at a time for a harvest folder: an exclusive lock there is held from the first read of the register
    to the last write, and another draw is refused meanwhile. The register says "drawing" for a folder until its
    batch is finished; while it does, only that folder is drawn (run it again).

    ``order``, when given, is the list of ids to walk (or a function returning it, called under the lock) instead of
    the sample's order after the last rank of the batches before; the caller leaves out the ids already tried, and a
    row's rank stays its place in the sample. ``note`` is added to corpus.json. ``max_downloads`` stops the walk
    before one more download than that, and leaves the folder unfinished."""
    with _register_lock(Path(harvest_dir)):
        return _draw(harvest_dir, batch_dir, size, fetcher, order, note, max_downloads)


def _draw(harvest_dir, batch_dir, size, fetcher, order, note, max_downloads) -> dict:
    hd, out = Path(harvest_dir), Path(batch_dir)
    sample_bytes = (hd / "sample.json").read_bytes()
    sample = json.loads(sample_bytes)
    cands, h = read(hd)
    if sample["candidates_sha256"] != h["candidates_sha256"]:
        raise ValueError("sample.json is not of this harvest")
    by_id = {c.paper_id: c for c in cands}
    reg = _registry(hd)
    here = str(out.resolve())
    before = [e for e in reg if e["path"] != here]
    if order is None and (hd / FOLDER / f"order-pool5-{h.get('part')}.json").exists():
        raise ValueError("this part has a record of its cited order; draw its batches with python -m cited_order batch")
    if order is None and any(e.get("cited") for e in reg):
        raise ValueError("a batch of this part was drawn in cited order; the last rank no longer says what was tried")
    for e in before:
        if e.get("state") == "drawing":
            raise ValueError(f"the batch folder {Path(e['path']).name} is not finished; run it again first")
    top = max([e["last_rank"] for e in before if e.get("last_rank")] or [0])
    cited = {"cited": True} if order is not None else {}
    listed = order() if callable(order) else order
    fetcher = fetcher or make_fetcher()
    reader = _pdf_text_reader()
    mine = next((e for e in reg if e["path"] == here), {"path": here, "first_rank": None, "last_rank": None,
                                                        "accepted": 0})
    write_jsonl(hd / "batches-drawn.jsonl", before + [{**mine, **cited, "state": "drawing"}])
    out.mkdir(parents=True, exist_ok=True)
    for name in ("harvest.json", "candidates.jsonl", "sample.json"):
        (out / name).write_bytes((hd / name).read_bytes())
    rows, accepted, by_outcome = [], 0, {}
    requests, limited = 0, False
    if listed is None:
        walk = list(enumerate(sample["order"], start=1))[top:]
    else:
        rank_of = {p: i for i, p in enumerate(sample["order"], start=1)}
        walk = [(rank_of[p], p) for p in listed]
    for rank, pid in walk:
        c = by_id[pid]
        mpath = out / "downloads" / f"{pid}.json"
        pmc = None
        if mpath.exists():
            marker = json.loads(mpath.read_text(encoding="utf-8"))
            c = dataclasses.replace(c, pdf_url=marker.get("url") or c.pdf_url)
        else:
            meta, why = pmc_record(pid)
            if meta is None:
                marker = {"paper_id": pid, "outcome": why, "url": None}
            elif not meta.get("is_pmc_openaccess") or meta.get("license_code") not in _CC:
                marker = {"paper_id": pid, "outcome": "pmc_not_cc_open_access", "url": None}
            elif meta.get("is_retracted"):
                marker = {"paper_id": pid, "outcome": "pmc_retracted", "url": None}
            elif not (meta.get("pdf_url") or "").startswith("s3://pmc-oa-opendata/"):
                marker = {"paper_id": pid, "outcome": "pmc_no_pdf", "url": None}
            else:
                key = meta["pdf_url"].split("?", 1)[0].removeprefix("s3://pmc-oa-opendata/")
                c = dataclasses.replace(c, pdf_url=f"{S3}/{key}")
                if max_downloads is not None and requests >= max_downloads:
                    limited = True
                    break
                requests += 1
                marker = download_one(c, fetcher, out, _utc)
            if marker.get("outcome") != "ok":
                marker.setdefault("retrieved_utc", utc_stamp(_utc()))
                write_json(mpath, marker)
        codes = finding = None
        if marker.get("outcome") == "ok":
            codes, finding = _licence_of(out, c)
        ok = finding in _ACCEPTING
        accepted += ok
        row = {"rank": rank, "paper_id": pid}
        row.update({k: getattr(c, k) for k in _CANDIDATE_FIELDS})
        row.update({k: marker.get(k) for k in _MARKER_FIELDS})
        row.update(licence_pdf=codes, licence_finding=finding, accepted=ok)
        rows.append(row)
        by_outcome[row["outcome"]] = by_outcome.get(row["outcome"], 0) + 1
        if len(rows) % 50 == 0:
            print(f"considered {len(rows)}, accepted {accepted}", flush=True)
        if accepted >= size:
            break
    write_jsonl(out / "papers.jsonl", rows)
    rec = {"pool": "pool5", "part": h["part"], "sample_sha256": hashlib.sha256(sample_bytes).hexdigest(),
           "considered": len(rows), "accepted": accepted, "by_outcome": dict(sorted(by_outcome.items())),
           "stopped": "limit" if limited else None if accepted >= size else "exhausted",
           "papers_sha256": hashlib.sha256((out / "papers.jsonl").read_bytes()).hexdigest(),
           "pdf_text_reader": reader, "batch_size": size, "first_rank": rows[0]["rank"] if rows else None,
           "last_rank": rows[-1]["rank"] if rows else None, "updated_utc": utc_stamp(_utc()), **(note or {})}
    write_json(out / "corpus.json", rec)
    write_jsonl(hd / "batches-drawn.jsonl", before + [{"path": here, "first_rank": rec["first_rank"],
                                                        "last_rank": rec["last_rank"], "accepted": accepted, **cited,
                                                        **({"state": "drawing"} if limited else {})}])
    return {k: v for k, v in rec.items() if k not in ("papers_sha256",)}

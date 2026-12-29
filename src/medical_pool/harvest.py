"""Harvest pool 5 from Europe PMC: one query per part, every page by cursor, written as table_check candidates."""
from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

from table_check.corpus import utc_stamp, write_json, write_jsonl
from table_check.corpus.calibration import load_calibration_list

SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
BASE = ('IN_EPMC:y AND OPEN_ACCESS:y AND LICENSE:cc* AND FIRST_PDATE:[2000-01-01 TO 2026-12-31] '
        'AND KW:"Humans" NOT PUB_TYPE:"review"')
PARTS = {"part1": BASE + ' AND PUB_TYPE:"randomized controlled trial"',
         "part2": BASE + ' NOT PUB_TYPE:"randomized controlled trial"'}
LICENCES = {"cc by": "cc-by", "cc by-sa": "cc-by-sa", "cc by-nd": "cc-by-nd", "cc by-nc": "cc-by-nc",
            "cc by-nc-sa": "cc-by-nc-sa", "cc by-nc-nd": "cc-by-nc-nd", "cc0": "public-domain"}
UA = "table-check-research/0.1 (research script)"
# Earlier pools' harvests, by folder name under the corpus root: papers already in one of them are left out of
# this pool. Give each folder's name, and the sha256 of its candidates.jsonl to pin it (or None to accept it as is).
EARLIER: dict[str, str | None] = {}


def _get(url: str, tries: int = 8):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(min(60, 5 * (i + 1)))


def earlier_dois(corpus_root: Path) -> tuple[set[str], dict]:
    dois, shas = set(), {}
    for name, pinned in EARLIER.items():
        data = (corpus_root / name / "candidates.jsonl").read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if pinned is not None and sha != pinned:
            raise ValueError(f"{name}: candidates.jsonl is not the pinned one")
        shas[name] = sha
        for line in data.decode("utf-8").split("\n"):
            if line.strip():
                d = json.loads(line).get("doi")
                if d:
                    dois.add(d.lower().removeprefix("https://doi.org/"))
    return dois, shas


def to_candidate(r: dict, part: str) -> dict:
    lic_raw = (r.get("license") or "").strip().lower()
    types = [t.lower() for t in (r.get("pubTypeList") or {}).get("pubType", [])]
    j = (r.get("journalInfo") or {}).get("journal") or {}
    pmcid = r["pmcid"]
    return {"paper_id": pmcid, "doi": (r.get("doi") or "").lower() or None, "title": r.get("title"),
            "publication_date": r.get("firstPublicationDate") or "", "journal_id": j.get("nlmid") or j.get("issn") or "",
            "journal_name": j.get("title"), "licence": LICENCES.get(lic_raw, lic_raw or "none"),
            "licence_source": "europepmc:license", "version": "publishedVersion",
            "pdf_url": f"https://pmc-oa-opendata.s3.amazonaws.com/{pmcid}",
            "landing_page_url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/",
            "is_retracted": "retracted publication" in types, "is_paratext": False,
            "language": r.get("language"), "abstract": r.get("abstractText")}


def harvest(corpus_root, out_dir, part: str = "part1", page_size: int = 1000, now=None) -> dict:
    corpus_root, out = Path(corpus_root), Path(out_dir)
    if (out / "harvest.json").exists():
        raise FileExistsError("this folder already holds a harvest")
    (out / "raw").mkdir(parents=True, exist_ok=True)
    query = PARTS[part]
    dois, shas = earlier_dois(corpus_root)
    cal = load_calibration_list(Path(__file__).resolve().parents[2] / "protocol" / "protocol.toml")
    cal_dois = {p.doi.lower() for p in cal.papers if p.doi} if cal else set()
    cal_pmc = {p.pmcid for p in cal.papers if p.pmcid} if cal else set()
    started = utc_stamp(now()) if now else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    cursor, page, rows, seen, left_out = "*", 0, [], set(), {"earlier_pool": 0, "calibration": 0, "no_pmcid": 0, "duplicate": 0}
    hit = None
    while True:
        q = urllib.parse.urlencode({"query": query, "format": "json", "resultType": "core", "pageSize": page_size,
                                    "cursorMark": cursor})
        body = _get(f"{SEARCH}?{q}")
        page += 1
        (out / "raw" / f"page-{page:04d}.json").write_bytes(body)
        d = json.loads(body)
        hit = d.get("hitCount", hit)
        res = d.get("resultList", {}).get("result", [])
        for r in res:
            pmcid = r.get("pmcid")
            if not pmcid:
                left_out["no_pmcid"] += 1; continue
            if pmcid in seen:
                left_out["duplicate"] += 1; continue
            seen.add(pmcid)
            c = to_candidate(r, part)
            if c["doi"] and c["doi"] in dois:
                left_out["earlier_pool"] += 1; continue
            if (c["doi"] and c["doi"] in cal_dois) or pmcid in cal_pmc:
                left_out["calibration"] += 1; continue
            rows.append(c)
        nxt = d.get("nextCursorMark")
        print(f"page {page}: {len(rows)} kept of {hit}", flush=True)
        if not res or not nxt or nxt == cursor:
            break
        cursor = nxt
        time.sleep(0.5)
    rows.sort(key=lambda c: c["paper_id"])
    write_jsonl(out / "candidates.jsonl", rows)
    rec = {"pool": "pool5", "part": part, "source": "Europe PMC REST search, resultType=core, cursor paging",
           "query": query, "hit_count": hit, "pages": page, "candidates": len(rows), "left_out": left_out,
           "earlier_pools_candidates_sha256": shas, "started_utc": started,
           "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "candidates_sha256": hashlib.sha256((out / "candidates.jsonl").read_bytes()).hexdigest()}
    write_json(out / "harvest.json", rec)
    return rec

"""Finding calibration papers PubMed Central holds, and fetching their JATS through the polite fetcher."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from table_check.calib.keys import MAX_KEY_BYTES, KeyUnreadable, jats_licence_text, jats_wraps
from table_check.corpus import utc_stamp, write_bytes_atomic, write_json
from table_check.corpus.fetch import FetchError
from table_check.corpus.licence import licences_in_text
from table_check.corpus.openalex import works_url
from table_check.llm.ledger import SAFE_ID

OAI_BASE = "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/"
_PMCID = re.compile(
    r"(?:https://www\.ncbi\.nlm\.nih\.gov/pmc/articles/|https://pmc\.ncbi\.nlm\.nih\.gov/articles/)?"
    r"(?:PMC)?([0-9]{1,9})/?", re.ASCII)
_PMCID_FULL = re.compile(r"PMC[0-9]{1,9}", re.ASCII)
_OAI_ERROR = re.compile(rb"<(?:[A-Za-z_][\w.-]*:)?error[\s/>]")


def pmc_works_url(journal_id: str, rules, page: int) -> str:
    """works_url's query with has_pmcid:true as the last filter and ids as the last selected field."""
    url = works_url(journal_id, rules, page)
    head, sep1, rest = url.partition("&select=")
    select, sep2, tail = rest.partition("&sort=")
    if not sep1 or not sep2:
        raise ValueError("unexpected works query")
    return f"{head},has_pmcid:true&select={select},ids&sort={tail}"


def parse_pmcid(work) -> str | None:
    """PMC<digits> from work["ids"]["pmcid"] in either host's form; None for anything else."""
    if not isinstance(work, dict):
        return None
    ids = work.get("ids")
    if not isinstance(ids, dict):
        return None
    value = ids.get("pmcid")
    if not isinstance(value, str):
        return None
    m = _PMCID.fullmatch(value.strip())
    return f"PMC{m.group(1)}" if m else None


def oai_url(pmcid: str) -> str:
    if not isinstance(pmcid, str) or not _PMCID_FULL.fullmatch(pmcid):
        raise ValueError("a PubMed Central id is PMC and 1 to 9 digits")
    return (OAI_BASE + "?verb=GetRecord&identifier=oai:pubmedcentral.nih.gov:" + pmcid[3:]
            + "&metadataPrefix=pmc")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def fetch_key(paper_id: str, pmcid: str, fetcher, out_dir, now=_utc_now) -> dict:
    """Ask once for one paper's JATS; write keys/raw/<paper>.json always and keys/raw/<paper>.xml when ok."""
    if not isinstance(paper_id, str) or not SAFE_ID.fullmatch(paper_id) or set(paper_id) == {"."}:
        raise ValueError("unsafe paper id")
    url = oai_url(pmcid)
    out = Path(out_dir)
    marker = {"paper_id": paper_id, "pmcid": pmcid, "url": url, "retrieved_utc": utc_stamp(now()),
              "outcome": None, "http_status": None, "bytes": None, "sha256": None,
              "licence_key": None, "tables": None, "oasis_tables": None,
              "more_than_one_table": None}
    body = b""
    try:
        r = fetcher.get(url, max_bytes=MAX_KEY_BYTES)
    except FetchError as exc:
        marker["outcome"] = f"fetch_error:{exc.kind}"
    else:
        marker["http_status"] = r.status
        body = r.body
        if r.status != 200:
            marker["outcome"] = f"http_{r.status}"
        elif r.truncated:
            marker["outcome"] = "too_large"
        elif _OAI_ERROR.search(body):
            marker["outcome"] = "oai_error"
        else:
            try:
                tables, oasis, more = jats_wraps(body)
                codes = sorted(licences_in_text(jats_licence_text(body)))
            except KeyUnreadable:
                marker["outcome"] = "unreadable"
            else:
                marker.update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest(), licence_key=codes,
                              tables=len(tables), oasis_tables=oasis, more_than_one_table=more)
                if len(codes) != 1:
                    marker["outcome"] = "licence_not_cc"
                elif not tables:
                    marker["outcome"] = "no_tables"
                else:
                    marker["outcome"] = "ok"
                    write_bytes_atomic(out / "keys" / "raw" / f"{paper_id}.xml", body)
    write_json(out / "keys" / "raw" / f"{paper_id}.json", marker)
    return marker

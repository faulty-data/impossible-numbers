"""The corrections and version lookup: one read of Crossref's record for a paper's DOI, through the
polite fetcher, plus the corpus record's version and OpenAlex's retraction mark.

An unknown never counts in a flag's favour: every lookup that fails leaves correction_on_record None,
unless OpenAlex marks the paper retracted, which makes it True with the lookup's reason kept.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote

from table_check.corpus.fetch import FetchError, Fetcher

CROSSREF_WORKS = "https://api.crossref.org/works/"
_MAX_BYTES = 2_000_000
_NOTICE_KEYS = ("doi", "type", "source", "date")


@dataclass(frozen=True)
class CorrectionsResult:
    correction_on_record: bool | None
    published_version: bool | None
    notices: tuple[dict, ...]
    checked_utc: str
    reason: str | None


def _clean_doi(doi) -> str | None:
    if not isinstance(doi, str):
        return None
    d = doi.strip()
    low = d.casefold()
    for prefix in ("https://doi.org/", "doi:"):
        if low.startswith(prefix):
            d = d[len(prefix):].strip()
            break
    return d or None


def _str_or_none(v) -> str | None:
    return v if isinstance(v, str) else None


def _notices(updated_by) -> tuple[dict, ...]:
    out = []
    for n in updated_by:
        if not isinstance(n, dict):
            n = {}
        upd = n.get("updated")
        stamp = upd.get("date-time") if isinstance(upd, dict) else None
        out.append({"doi": _str_or_none(n.get("DOI")), "type": _str_or_none(n.get("type")),
                    "source": _str_or_none(n.get("source")),
                    "date": stamp[:10] if isinstance(stamp, str) else None})
    return tuple(out)


def _published(version) -> bool | None:
    if version == "publishedVersion":
        return True
    if version in ("acceptedVersion", "submittedVersion"):
        return False
    return None


def lookup_corrections(record: dict, fetcher: Fetcher, now: datetime) -> CorrectionsResult:
    checked = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    published = _published(record.get("version"))
    retracted = record.get("is_retracted") is True
    doi = _clean_doi(record.get("doi"))

    def done(on_record, notices=(), reason=None):
        if retracted:       # OpenAlex's mark counts; a lookup that failed keeps its reason
            on_record = True
        return CorrectionsResult(on_record, published, tuple(notices), checked, reason)

    if doi is None:
        return done(None, reason="no DOI")
    try:
        reply = fetcher.get(CROSSREF_WORKS + quote(doi, safe="/"), max_bytes=_MAX_BYTES)
    except FetchError as e:
        return done(None, reason=f"lookup failed: {e.kind}")
    if reply.status != 200:
        return done(None, reason=f"lookup failed: HTTP {reply.status}")
    if reply.truncated:
        return done(None, reason="reply not readable")
    try:
        data = json.loads(reply.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return done(None, reason="reply not readable")
    msg = data.get("message") if isinstance(data, dict) else None
    if not isinstance(msg, dict) or not isinstance(msg.get("DOI"), str):
        return done(None, reason="reply not readable")
    if msg["DOI"].strip().casefold() != doi.casefold():
        return done(None, reason="reply names another DOI")
    updated_by = msg.get("updated-by")
    if updated_by is None:
        updated_by = []
    if not isinstance(updated_by, list):
        return done(None, reason="reply not readable")
    notices = _notices(updated_by)
    if notices:
        return done(True, notices)
    if not retracted and record.get("is_retracted") is not False:
        return done(None, reason="retraction mark not recorded")
    return done(False)


def corrections_to_dict(r: CorrectionsResult) -> dict:
    return {"correction_on_record": r.correction_on_record, "published_version": r.published_version,
            "notices": [{k: n.get(k) for k in _NOTICE_KEYS} for n in r.notices],
            "checked_utc": r.checked_utc, "reason": r.reason}

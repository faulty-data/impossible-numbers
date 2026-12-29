"""One download attempt per paper: the PDF kept only when it is one, one marker per attempt (``source`` says how it came)."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from table_check.corpus import utc_stamp, write_bytes_atomic, write_json
from table_check.corpus.fetch import FetchError
from table_check.llm.ledger import SAFE_ID

MAX_PDF_BYTES = 50_000_000
# Some BioMed Central journal sites moved their PDFs: the old links answer with the article's web page.
_MOVED_PDF = re.compile(r"https://[a-z0-9-]+\.biomedcentral\.com/(?:track|counter)/pdf/(10\.1186/[^/?#\s]+)")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def request_url(url: str) -> str:
    """The address actually asked for when a paper's listed PDF link is ``url``."""
    m = _MOVED_PDF.fullmatch(url)
    return f"https://link.springer.com/content/pdf/{m.group(1)}.pdf" if m else url


def download_one(c, fetcher, out_dir, now=_utc_now) -> dict:
    """Try c.pdf_url once; write downloads/<id>.json always and pdf/<id>.pdf when it is a PDF."""
    if not SAFE_ID.fullmatch(c.paper_id) or set(c.paper_id) == {"."}:
        raise ValueError("unsafe paper id")
    if c.pdf_url is None:
        raise ValueError("candidate has no pdf_url")
    out = Path(out_dir)
    url = request_url(c.pdf_url)
    marker = {"paper_id": c.paper_id, "source": "script", "url": url, "retrieved_utc": utc_stamp(now()),
              "outcome": None, "http_status": None, "content_type": None, "final_host": None,
              "bytes": None, "sha256": None, "file": None}
    try:
        r = fetcher.get(url, max_bytes=MAX_PDF_BYTES)
    except FetchError as exc:
        marker["outcome"] = f"fetch_error:{exc.kind}"
    else:
        marker["http_status"] = r.status
        marker["content_type"] = r.content_type
        marker["final_host"] = r.final_host
        if r.status != 200:
            marker["outcome"] = f"http_{r.status}"
        elif r.truncated:
            marker["outcome"] = "too_large"
        elif not r.body.startswith(b"%PDF-"):
            marker["outcome"] = "not_pdf"
        else:
            rel = f"pdf/{c.paper_id}.pdf"
            write_bytes_atomic(out / rel, r.body)
            marker.update(outcome="ok", bytes=len(r.body), sha256=hashlib.sha256(r.body).hexdigest(), file=rel)
    if url != c.pdf_url:
        marker["listed_url"] = c.pdf_url
    write_json(out / "downloads" / f"{c.paper_id}.json", marker)
    return marker

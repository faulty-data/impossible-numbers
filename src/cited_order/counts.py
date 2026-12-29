"""One pass over OpenAlex for the cited-by counts of a list of works, kept as a file.

The API key is read from OPENALEX_API_KEY and sent as the ``api_key`` query parameter, so a request URL holds it:
no URL is printed, written or put in an exception, and whatever the fetcher raises is replaced, not chained."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse

from table_check.corpus import write_bytes_atomic
from table_check.corpus.fetch import FetchError

API = "https://api.openalex.org/works"
ENV = "OPENALEX_API_KEY"
BATCH = 50
MAX_BYTES = 8_000_000
TRIES = 4
_WORK_ID = re.compile(r"W\d+")
_DOI_PREFIX = re.compile(r"^(?:doi:\s*)?(?:https?://(?:dx\.)?doi\.org/)?")


class CountsError(Exception):
    pass


def normal_doi(doi: str) -> str:
    """A DOI bare and lower-case: no "doi:" prefix and no doi.org or dx.doi.org address before it."""
    return _DOI_PREFIX.sub("", doi.strip().lower())


def _key() -> str:
    key = os.environ.get(ENV, "")
    if not key or any(c.isspace() for c in key):
        raise CountsError(f"the environment variable {ENV} is not set or holds white space; "
                          "nothing was asked of OpenAlex")
    return key


def _ask(fetcher, url: str, sleep, missing_ok: bool = False):
    """The JSON object at ``url``; None for a 404 when ``missing_ok``. A failed request is tried again, up to
    TRIES times. No message here names the URL."""
    why = "no answer"
    for attempt in range(TRIES):
        if attempt:
            sleep(5 * attempt)
        reply, again = None, True
        try:
            reply = fetcher.get(url, max_bytes=MAX_BYTES)
        except FetchError as e:
            why, again = f"fetch error {e.kind}", e.kind in ("timeout", "connection")
        except Exception as e:                   # its message may hold the URL: only the type is kept
            why, again = f"fetch error {type(e).__name__}", False
        if reply is not None:
            if reply.status == 404 and missing_ok:
                return None
            why = f"HTTP status {reply.status}"
            again = reply.status == 429 or reply.status >= 500
            if reply.status == 200:
                try:
                    body = None if reply.truncated else json.loads(reply.body.decode("utf-8"))
                except ValueError:
                    body = None
                if isinstance(body, dict):
                    return body
                why, again = "an answer that cannot be read", True
        if not again:
            break
    raise CountsError(f"OpenAlex could not be read: {why}")    # raised outside any except block: no chain


def _count(work: dict) -> int | None:
    n = work.get("cited_by_count")
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def read_counts(ids, *, key_kind: str, fetcher, out_path, sleep=time.sleep) -> dict:
    """Read the cited-by count of every id, 50 to a request, and write one JSONL row per id to ``out_path``.

    ``key_kind`` is "openalex" (W ids) or "doi". DOIs are compared lower-case without the https://doi.org/ prefix,
    and the returned dict and the file are keyed that way. An id OpenAlex does not find has the count None.
    Nothing is written unless every request succeeds, and an existing file is never replaced."""
    if key_kind not in ("openalex", "doi"):
        raise ValueError("key_kind is openalex or doi")
    if os.path.exists(out_path):
        raise FileExistsError("the counts file already exists; counts are not read twice")
    ids = list(dict.fromkeys(normal_doi(i) if key_kind == "doi" else i for i in ids))
    if key_kind == "openalex" and not all(_WORK_ID.fullmatch(i) for i in ids):
        raise CountsError("an id is not an OpenAlex work id")
    key = _key()
    counts: dict[str, int | None] = dict.fromkeys(ids)
    # A comma or a bar separates values inside a filter, so a DOI that holds one is asked for on its own.
    alone = [i for i in ids if "," in i or "|" in i]
    listed = [i for i in ids if i not in set(alone)]
    name = "openalex_id" if key_kind == "openalex" else "doi"
    for start in range(0, len(listed), BATCH):
        batch = listed[start:start + BATCH]
        page, seen = 1, 0
        while True:                       # more than one work can carry a DOI, so there may be a second page
            query = {"filter": f"{name}:{'|'.join(batch)}", "select": "id,cited_by_count" if key_kind == "openalex"
                     else "id,doi,cited_by_count", "per_page": BATCH, "api_key": key}
            if page > 1:
                query["page"] = page
            body = _ask(fetcher, f"{API}?{urllib.parse.urlencode(query, safe=':|,/')}", sleep)
            results, meta = body.get("results"), body.get("meta")
            total = meta.get("count") if isinstance(meta, dict) else None
            if not isinstance(results, list) or not all(isinstance(w, dict) for w in results):
                raise CountsError("OpenAlex sent an answer without a list of works")
            for work in results:
                if key_kind == "openalex":
                    got = str(work.get("id") or "").rsplit("/", 1)[-1]
                else:
                    got = normal_doi(str(work.get("doi") or ""))
                n = _count(work)
                if got in counts and n is not None and (counts[got] is None or n > counts[got]):
                    counts[got] = n
            if not isinstance(total, int) or isinstance(total, bool):
                raise CountsError("OpenAlex sent an answer that does not say how many works there are")
            if len(results) < min(BATCH, total - seen):
                raise CountsError("OpenAlex sent a short page: fewer works than it says remain")
            seen += len(results)
            if seen >= total:
                break
            page += 1                     # a full page with more to come
    for doi in alone:
        path = urllib.parse.quote(f"https://doi.org/{doi}", safe=":/")
        query = urllib.parse.urlencode({"select": "id,cited_by_count", "api_key": key})
        work = _ask(fetcher, f"{API}/{path}?{query}", sleep, missing_ok=True)
        counts[doi] = None if work is None else _count(work)
    text = "".join(json.dumps({"id": i, "cited_by_count": counts[i]}, ensure_ascii=False) + "\n" for i in ids)
    write_bytes_atomic(out_path, text.encode("utf-8"))
    return counts

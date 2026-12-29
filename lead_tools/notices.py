"""Step E of the conveyor: does Crossref or OpenAlex show a notice on the paper?

The only module of lead_tools that uses the network. "none found" needs all three lookups to answer.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import quote

CROSSREF = "https://api.crossref.org/works"
OPENALEX = "https://api.openalex.org/works/doi:"
USER_AGENT = "lead-tools-notices/1"         # no address and no personal detail
TIMEOUT = 20
TRIES = 2
# Crossref relation types that are not notices. Any type not listed here is reported, for a person to look at.
NOT_NOTICES = frozenset("""
    has-preprint is-preprint-of has-review is-review-of has-version is-version-of is-identical-to is-same-as
    references is-referenced-by cites is-cited-by has-supplement is-supplement-to is-supplemented-by is-part-of
    has-part has-comment is-comment-on has-reply is-reply-to is-based-on is-basis-for has-manuscript
    is-manuscript-of has-translation is-translation-of finances is-financed-by documents is-documented-by
    is-derived-from has-derivation has-related-material is-related-material
""".split())


class _Unreadable(ValueError):
    """A lookup that gave no usable answer."""


def http_fetch(url: str) -> tuple[int, str]:
    """(status code, text) of a GET, tried twice. The last network error is raised; a 404 is not tried again."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    for attempt in range(1, TRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as reply:
                return reply.status, reply.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as error:
            if error.code == 404 or attempt == TRIES:
                return error.code, ""
        except Exception:
            if attempt == TRIES:
                raise


def check_notices(doi: str, fetch, now: datetime) -> dict:
    """{"result": "none found" | "found: <type> <doi>; ..." | "could not check: ...", "at": the UTC time}.

    What one lookup finds is reported even when another fails."""
    encoded = quote(doi, safe="/:;()._-")
    lookups = (
        ("Crossref record", f"{CROSSREF}/{encoded}", _record),
        ("Crossref updates", f"{CROSSREF}?filter=updates:{encoded}&rows=20", _updates),
        ("OpenAlex", OPENALEX + encoded, _openalex),
    )
    found, failed = [], []
    for name, url, read in lookups:
        try:
            status, text = fetch(url)
            if status != 200:
                raise _Unreadable(f"status {status}")
            reply = json.loads(text)
            if not isinstance(reply, dict):
                raise _Unreadable("the reply is not a JSON object")
            found += read(reply, doi)
        except _Unreadable as error:
            failed.append(f"{name}, {error}")
        except json.JSONDecodeError:
            failed.append(f"{name}, the reply is not JSON")
        except Exception as error:          # whatever the fetch or an odd reply raises, the lookup has failed
            failed.append(f"{name}, {type(error).__name__}")
    if found:
        result = "found: " + "; ".join(dict.fromkeys(found))
    elif failed:
        result = "could not check: " + "; ".join(failed)
    else:
        result = "none found"
    return {"result": result, "at": now.astimezone(timezone.utc).isoformat(timespec="seconds")}


def _need(value, kind, what: str):
    if not isinstance(value, kind):
        raise _Unreadable(f"{what} is not as expected")
    return value


def _same(a, b: str) -> bool:
    return isinstance(a, str) and a.lower() == b.lower()


def _record(reply: dict, doi: str) -> list[str]:
    """Notices named on the paper's own Crossref record."""
    message = _need(reply.get("message"), dict, "message")
    if not _same(message.get("DOI"), doi):
        raise _Unreadable("the record is not of this DOI")
    found = []
    for key in ("update-to", "updated-by"):
        for item in _need(message.get(key, []), list, key):
            item = _need(item, dict, key)
            found.append(f"{item.get('type') or 'update'} {item.get('DOI') or 'no DOI given'}")
    for kind, items in _need(message.get("relation", {}), dict, "relation").items():
        if kind in NOT_NOTICES:
            continue
        for item in _need(items, list, "relation"):
            found.append(f"{kind} {_need(item, dict, 'relation').get('id') or 'no DOI given'}")
    return found


def _updates(reply: dict, doi: str) -> list[str]:
    """Works that Crossref lists as updating the paper. Every one of them counts, whatever its type."""
    message = _need(reply.get("message"), dict, "message")
    items = _need(message.get("items"), list, "items")
    if not items and message.get("total-results") != 0:
        raise _Unreadable("the list is not complete")
    found = []
    for item in items:
        item = _need(item, dict, "items")
        kinds = [u.get("type") for u in _need(item.get("update-to", []), list, "update-to")
                 if isinstance(u, dict) and _same(u.get("DOI"), doi)]
        found += [f"{kind or 'update'} {item.get('DOI') or 'no DOI given'}" for kind in kinds or [None]]
    return found


def _openalex(reply: dict, doi: str) -> list[str]:
    retracted = _need(reply.get("is_retracted"), bool, "is_retracted")
    other = reply.get("doi")
    if other is not None and not str(other).lower().endswith("/" + doi.lower()):
        raise _Unreadable("the record is not of this DOI")
    return [f"retraction {doi}"] if retracted else []

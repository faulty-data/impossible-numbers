"""The lead_tools command.

    python -m lead_tools notices DOI     ask Crossref for a correction, retraction or expression of concern

Two lookups, sent with the DOI and no personal detail: the paper's own record, and the records that update it.
Exit 0 when both answered; 2 when either did not, or on a wrong command line.
"""
from __future__ import annotations

import argparse
import json
import sys
from urllib.parse import quote

from .notices import CROSSREF, _record, _Unreadable, _updates, http_fetch

NONE_LISTED = "none listed at Crossref, which is not proof there is none"


def _plain(value, otherwise: str) -> str:
    """Text from a reply, kept to one line with no control characters."""
    text = "".join(c if c.isprintable() else " " for c in value) if isinstance(value, str) else ""
    return " ".join(text.split()) or otherwise


def _date(update: dict) -> str:
    updated = update.get("updated")
    if not isinstance(updated, dict):
        return "date not given"
    parts = updated.get("date-parts")
    if isinstance(parts, list) and parts and isinstance(parts[0], list):
        numbers = [n for n in parts[0][:3] if isinstance(n, int)]
        if numbers:
            return "-".join(f"{n:02}" for n in numbers)
    return _plain(updated.get("date-time"), "date not given")[:10] if updated.get("date-time") else "date not given"


def _notice(kind, date: str, doi) -> str:
    return f"{_plain(kind, 'update')}, {date}, notice {_plain(doi, 'DOI not given')}"


def _from_record(message: dict, doi: str) -> list[str]:
    """Lines for the paper's own record, which ``_record`` has already found readable."""
    lines = [_notice(u.get("type"), _date(u), u.get("DOI")) for u in message.get("updated-by", [])]
    for u in message.get("update-to", []):
        other = _plain(u.get("DOI"), "DOI not given")
        if other.lower() == doi.lower():        # changed in place: the record is its own notice
            lines.append(_notice(u.get("type"), _date(u), other))
        else:
            lines.append(f"this DOI is itself a notice: {_plain(u.get('type'), 'update')}, {_date(u)}, of {other}")
    named = {str(u.get("DOI")).lower() for u in message.get("updated-by", [])}
    relations = {key: message[key] for key in ("relation",) if key in message}
    for found in _record({"message": {"DOI": message["DOI"], **relations}}, doi):
        kind, other = found.split(" ", 1)
        if other.lower() not in named:
            lines.append(_notice(kind, "date not given", other))
    return lines


def _from_updates(message: dict, doi: str) -> list[str]:
    """Lines for the records that update the paper, which ``_updates`` has already found readable."""
    lines = []
    for item in message["items"]:
        ours = [u for u in item.get("update-to", [])
                if isinstance(u, dict) and str(u.get("DOI")).lower() == doi.lower()]
        lines += [_notice(u.get("type"), _date(u), item.get("DOI")) for u in ours or [{}]]
    return lines


def find_notices(doi: str, fetch) -> tuple[list[str], list[str]]:
    """``(lines, failed)``: every notice the two lookups list, and the lookups that gave no usable answer."""
    encoded = quote(doi, safe="/:;()._-")
    lookups = (
        ("Crossref record", f"{CROSSREF}/{encoded}", _record, _from_record),
        ("Crossref updates", f"{CROSSREF}?filter=updates:{encoded}&rows=20", _updates, _from_updates),
    )
    lines, failed = [], []
    for name, url, readable, read in lookups:
        try:
            status, text = fetch(url)
            if status != 200:
                raise _Unreadable(f"status {status}")
            reply = json.loads(text)
            if not isinstance(reply, dict):
                raise _Unreadable("the reply is not a JSON object")
            readable(reply, doi)                # raises on a reply that is not as expected
            lines += read(reply["message"], doi)
        except json.JSONDecodeError:
            failed.append(f"{name}, the reply is not JSON")
        except _Unreadable as error:
            failed.append(f"{name}, {error}")
        except Exception as error:              # whatever the fetch or an odd reply raises
            failed.append(f"{name}, {type(error).__name__}")
    return list(dict.fromkeys(lines)), failed


def main(argv=None, fetch=http_fetch) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m lead_tools")
    sub = parser.add_subparsers(dest="command", required=True)
    n = sub.add_parser("notices", help="ask Crossref for corrections and retractions of one DOI (uses the network)")
    n.add_argument("doi")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    lines, failed = find_notices(args.doi, fetch)
    for line in lines:
        print(line)
    if failed:
        print("could not check: " + "; ".join(failed), file=sys.stderr)
        return 2
    if not lines:
        print(NONE_LISTED)
    return 0


if __name__ == "__main__":
    sys.exit(main())

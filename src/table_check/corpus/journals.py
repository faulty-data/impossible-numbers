"""The journal list that defines the corpus frame: a strict loader and a checksum."""
from __future__ import annotations

import datetime
import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

_ID = re.compile(r"^S[1-9][0-9]*$")
_ISSN = re.compile(r"^[0-9]{4}-[0-9]{3}[0-9X]$")
_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_LIST_KEYS = {"version", "status", "approved_on", "checked_on", "source"}
_JOURNAL_KEYS = {"name", "openalex_id", "issn_l"}


@dataclass(frozen=True)
class Journal:
    name: str
    openalex_id: str
    issn_l: str


@dataclass(frozen=True)
class JournalList:
    version: str
    status: str
    approved_on: str | None
    journals: tuple[Journal, ...]


def _is_date(value: str) -> bool:
    if not _DATE.fullmatch(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def load_journals(path: str | Path) -> JournalList:
    try:
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"journal list is not valid TOML: {exc}") from None
    if set(data) != {"list", "journal"}:
        raise ValueError("journal list must have exactly the keys 'list' and 'journal'")
    head = data["list"]
    if not isinstance(head, dict) or set(head) != _LIST_KEYS:
        raise ValueError("'list' must have exactly the keys " + ", ".join(sorted(_LIST_KEYS)))
    for key in sorted(_LIST_KEYS):
        if not isinstance(head[key], str):
            raise ValueError(f"'list.{key}' must be a string")
    status, approved_on = head["status"], head["approved_on"]
    if status not in ("DRAFT", "APPROVED"):
        raise ValueError("'list.status' must be DRAFT or APPROVED")
    if status == "DRAFT" and approved_on != "":
        raise ValueError("a DRAFT list must have approved_on = \"\"")
    if status == "APPROVED" and not _is_date(approved_on):
        raise ValueError("an APPROVED list needs 'list.approved_on' written YYYY-MM-DD")
    if not _is_date(head["checked_on"]):
        raise ValueError("'list.checked_on' must be a date written YYYY-MM-DD")
    entries = data["journal"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("'journal' must be a non-empty array of tables")
    journals: list[Journal] = []
    seen: set[str] = set()
    seen_issn: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != _JOURNAL_KEYS:
            raise ValueError("each journal must have exactly the keys " + ", ".join(sorted(_JOURNAL_KEYS)))
        for key in sorted(_JOURNAL_KEYS):
            if not isinstance(entry[key], str):
                raise ValueError(f"journal key '{key}' must be a string")
        name = entry["name"]
        if not name or name != name.strip():
            raise ValueError("a journal name is empty or has leading or trailing space")
        if not _ID.fullmatch(entry["openalex_id"]):
            raise ValueError(f"journal '{name}' has an invalid openalex_id")
        if entry["openalex_id"] in seen:
            raise ValueError(f"journal '{name}' repeats an openalex_id")
        seen.add(entry["openalex_id"])
        if not _ISSN.fullmatch(entry["issn_l"]):
            raise ValueError(f"journal '{name}' has an invalid issn_l")
        if entry["issn_l"] in seen_issn:
            raise ValueError(f"journal '{name}' repeats an issn_l")
        seen_issn.add(entry["issn_l"])
        journals.append(Journal(name, entry["openalex_id"], entry["issn_l"]))
    return JournalList(head["version"], status, approved_on or None, tuple(journals))


def journals_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()

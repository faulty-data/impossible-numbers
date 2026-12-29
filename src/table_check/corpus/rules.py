"""The corpus rules read from the protocol's [corpus] table."""
from __future__ import annotations

import datetime
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from table_check.corpus.journals import journals_sha256, load_journals

CC_LICENCES = ("cc-by", "cc-by-sa", "cc-by-nd", "cc-by-nc", "cc-by-nc-sa", "cc-by-nc-nd", "public-domain")
VERSIONS = ("publishedVersion", "acceptedVersion")

_KEYS = {"journals", "journals_sha256", "from_date", "work_type", "licences", "versions", "sample_size", "seed"}
_SEED = re.compile(r"[A-Za-z0-9._-]{1,64}")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


@dataclass(frozen=True)
class CorpusRules:
    journals_path: Path
    journals_sha256: str
    from_date: str
    work_type: str
    licences: tuple[str, ...]
    versions: tuple[str, ...]
    sample_size: int
    seed: str


def _choice_list(table: dict, key: str, allowed: tuple[str, ...]) -> tuple[str, ...]:
    value = table[key]
    if not isinstance(value, list) or not value:
        raise ValueError(f"corpus.{key} must be a non-empty list")
    if not all(isinstance(v, str) for v in value):
        raise ValueError(f"corpus.{key} must hold strings")
    if len(set(value)) != len(value):
        raise ValueError(f"corpus.{key} repeats a value")
    for v in value:
        if v not in allowed:
            raise ValueError(f"corpus.{key} holds a value that is not allowed: {v!r}")
    return tuple(value)


def load_corpus_rules(protocol_path) -> CorpusRules:
    protocol_path = Path(protocol_path)
    try:
        data = tomllib.loads(protocol_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None
    table = data.get("corpus")
    if not isinstance(table, dict):
        raise ValueError("the protocol has no [corpus] table")
    missing = sorted(_KEYS - set(table))
    if missing:
        raise ValueError("corpus is missing the key " + ", ".join(missing))
    unknown = sorted(set(table) - _KEYS)
    if unknown:
        raise ValueError("corpus has an unknown key " + ", ".join(unknown))

    name = table["journals"]
    if (not isinstance(name, str) or not name or "/" in name or "\\" in name
            or not name.endswith(".toml")):
        raise ValueError("corpus.journals must be a plain file name ending in .toml")
    journals_path = protocol_path.parent / name
    pinned = table["journals_sha256"]
    if not isinstance(pinned, str):
        raise ValueError("corpus.journals_sha256 must be a string")
    try:
        actual = journals_sha256(journals_path)
    except OSError:
        raise ValueError("corpus.journals names a file that cannot be read") from None
    if pinned != actual:
        raise ValueError("the journal list differs from its checksum in the protocol")
    load_journals(journals_path)

    from_date = table["from_date"]
    if not isinstance(from_date, str) or not _DATE.fullmatch(from_date):
        raise ValueError("corpus.from_date must be a date written YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(from_date)
    except ValueError:
        raise ValueError("corpus.from_date must be a valid date") from None
    if table["work_type"] != "article":
        raise ValueError('corpus.work_type must be "article"')
    licences = _choice_list(table, "licences", CC_LICENCES)
    versions = _choice_list(table, "versions", VERSIONS)
    size = table["sample_size"]
    if not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= 10000:
        raise ValueError("corpus.sample_size must be a whole number from 1 to 10000")
    seed = table["seed"]
    if not isinstance(seed, str) or not _SEED.fullmatch(seed):
        raise ValueError("corpus.seed must be 1 to 64 letters, digits, '.', '_' or '-'")
    return CorpusRules(journals_path, pinned, from_date, "article", licences, versions, size, seed)

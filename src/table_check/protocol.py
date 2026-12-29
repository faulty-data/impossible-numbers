"""Freezing the protocol: a SHA-256 record that later code checks before a real batch.

Nothing here touches the network. The public URL is only stored, never opened.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from .fingerprint import checker_fingerprint


@dataclass(frozen=True)
class FrozenProtocol:
    protocol_path: str
    sha256: str
    frozen_on: str
    frozen_utc: str
    public_url: str | None = None
    posted_on: str | None = None
    checker: str | None = None


_SHA = re.compile(r"[0-9a-f]{64}")


class ProtocolNotFrozen(Exception):
    pass


class ProtocolNotPosted(Exception):
    pass


def load_amends(protocol_path: Path) -> tuple[str, ...]:
    """The checksums of earlier protocol files this one amends: the optional ``amends`` list of its [protocol] table.

    A sample drawn under one of them stands under this protocol (amendment 1.1)."""
    try:
        data = tomllib.loads(Path(protocol_path).read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None
    table = data.get("protocol")
    if not isinstance(table, dict) or "amends" not in table:
        return ()
    amends = table["amends"]
    if (not isinstance(amends, list) or not all(isinstance(a, str) and _SHA.fullmatch(a) for a in amends)
            or len(set(amends)) != len(amends)):
        raise ValueError("protocol.amends must be a list of distinct lower-case SHA-256 checksums")
    return tuple(amends)


def check_pinned_documents(protocol_path: Path) -> tuple[str, ...]:
    """Check every document the protocol file pins: each key of [protocol] ending in ``document`` (the amendment,
    the previous amendment, the base document) names a file beside the protocol, and ``<key>_sha256`` is its checksum.

    Returns the keys checked; raises ValueError for a missing checksum, a missing file or a different checksum."""
    protocol_path = Path(protocol_path)
    try:
        table = tomllib.loads(protocol_path.read_text(encoding="utf-8")).get("protocol")
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None
    if not isinstance(table, dict):
        raise ValueError("the protocol has no [protocol] table")
    keys = tuple(sorted(k for k in table if k.endswith("document")))
    if "document" not in keys:
        raise ValueError("the protocol pins no document")
    for key in keys:
        pinned = table.get(key + "_sha256")
        if not isinstance(table[key], str) or not isinstance(pinned, str) or not _SHA.fullmatch(pinned):
            raise ValueError(f"protocol.{key} needs a checksum in protocol.{key}_sha256")
        try:
            actual = _sha256((protocol_path.parent / table[key]).resolve())
        except OSError:
            raise ValueError(f"protocol.{key} names a file that cannot be read") from None
        if actual != pinned:
            raise ValueError(f"protocol.{key} differs from its checksum in the protocol")
    return keys


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_record(record_path: Path, fp: FrozenProtocol) -> None:
    record_path = Path(record_path)
    if record_path.exists():
        os.chmod(record_path, 0o644)
    record_path.write_text(json.dumps(asdict(fp), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(record_path, 0o444)


def _read_record(record_path: Path) -> FrozenProtocol:
    data = json.loads(Path(record_path).read_text(encoding="utf-8"))
    return FrozenProtocol(**data)


def freeze_protocol(protocol_path: Path, record_path: Path, today: date) -> FrozenProtocol:
    protocol_path, record_path = Path(protocol_path), Path(record_path)
    if "DRAFT" in protocol_path.read_text(encoding="utf-8"):
        raise ValueError("protocol still contains DRAFT; it cannot be frozen")
    try:
        pins = "document" in (tomllib.loads(protocol_path.read_text(encoding="utf-8")).get("protocol") or {})
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None
    if pins:                                    # a protocol that pins documents cannot be frozen with a stale pin
        for key in check_pinned_documents(protocol_path):
            name = tomllib.loads(protocol_path.read_text(encoding="utf-8"))["protocol"][key]
            if "DRAFT" in (protocol_path.parent / name).read_text(encoding="utf-8"):
                raise ValueError(f"the document named by protocol.{key} still contains DRAFT; it cannot be frozen")
    if record_path.exists():
        raise ValueError("a frozen record already exists; a new protocol version is a new file")
    fp = FrozenProtocol(
        protocol_path=protocol_path.name,
        sha256=_sha256(protocol_path),
        frozen_on=today.isoformat(),
        frozen_utc=datetime.now(timezone.utc).isoformat(),
        checker=checker_fingerprint(),
    )
    _write_record(record_path, fp)
    return fp


def require_frozen_protocol(protocol_path: Path, record_path: Path) -> FrozenProtocol:
    record_path = Path(record_path)
    if not record_path.exists():
        raise ProtocolNotFrozen(f"no frozen record at {record_path}")
    fp = _read_record(record_path)
    if _sha256(Path(protocol_path)) != fp.sha256:
        raise ProtocolNotFrozen("protocol file differs from its frozen record")
    if fp.checker is None:
        raise ProtocolNotFrozen("the frozen record does not pin the checker code")
    if checker_fingerprint() != fp.checker:
        raise ProtocolNotFrozen("the checker code differs from its frozen record")
    return fp


def record_public_posting(record_path: Path, public_url: str, posted_on: date) -> FrozenProtocol:
    if not public_url.startswith("https://"):
        raise ValueError("public_url must start with https://")
    fp = _read_record(record_path)
    if fp.public_url is not None or fp.posted_on is not None:
        raise ValueError("public posting is already recorded")
    posted = FrozenProtocol(
        protocol_path=fp.protocol_path,
        sha256=fp.sha256,
        frozen_on=fp.frozen_on,
        frozen_utc=fp.frozen_utc,
        public_url=public_url,
        posted_on=posted_on.isoformat(),
        checker=fp.checker,
    )
    _write_record(record_path, posted)
    return posted


def require_posted_protocol(protocol_path: Path, record_path: Path) -> FrozenProtocol:
    fp = require_frozen_protocol(protocol_path, record_path)
    if fp.public_url is None:
        raise ProtocolNotPosted("the frozen protocol has not been posted publicly")
    return fp

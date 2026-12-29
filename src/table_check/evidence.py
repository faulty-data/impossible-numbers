"""Evidence bundles (written once, hashed, read-only) and an append-only ledger."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import stat
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .card import Card, card_to_dict
from .checks.base import Flag
from .fingerprint import checker_fingerprint  # noqa: F401  (kept importable from here)
from .model import Table, table_to_dict
from .protocol import FrozenProtocol
from .runner import TableOutcome, _flag_dict, outcome_to_dict

class BundleExistsError(Exception):
    pass


class EvidenceMismatch(Exception):
    pass


@dataclass(frozen=True)
class BundleRecord:
    bundle_id: str
    flag_id: str
    paper_id: str
    table_id: str
    check: str
    created_utc: str
    manifest_sha256: str
    checker_version: str
    protocol_sha256: str | None


@dataclass(frozen=True)
class VerificationRecord:
    flag_id: str
    created_utc: str
    manifest_sha256: str
    tier: int | None
    protocol_sha256: str | None
    checker_version: str


_VCOLUMNS = ("flag_id", "created_utc", "manifest_sha256", "tier", "protocol_sha256", "checker_version")
VERIFY_SUFFIX = ".verify"


_COLUMNS = ("bundle_id", "flag_id", "paper_id", "table_id", "check_name", "created_utc",
            "manifest_sha256", "checker_version", "protocol_sha256")


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path)
        con.execute(
            "CREATE TABLE IF NOT EXISTS bundles ("
            "bundle_id TEXT PRIMARY KEY, flag_id TEXT NOT NULL, paper_id TEXT NOT NULL, "
            "table_id TEXT NOT NULL, check_name TEXT NOT NULL, created_utc TEXT NOT NULL, "
            "manifest_sha256 TEXT NOT NULL, checker_version TEXT NOT NULL, protocol_sha256 TEXT)")
        con.execute(
            "CREATE TABLE IF NOT EXISTS verifications ("
            "flag_id TEXT PRIMARY KEY, created_utc TEXT NOT NULL, manifest_sha256 TEXT NOT NULL, "
            "tier INTEGER, protocol_sha256 TEXT, checker_version TEXT NOT NULL)")
        for table in ("bundles", "verifications"):
            for name, ev in ((f"{table}_no_update", "UPDATE"), (f"{table}_no_delete", "DELETE")):
                con.execute(f"CREATE TRIGGER IF NOT EXISTS {name} BEFORE {ev} ON {table} "
                            "BEGIN SELECT RAISE(ABORT, 'append-only'); END")
        con.commit()
        return con

    def record_bundle(self, rec: BundleRecord) -> None:
        con = self._connect()
        try:
            with con:
                con.execute(
                    f"INSERT INTO bundles ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * 9)})",
                    (rec.bundle_id, rec.flag_id, rec.paper_id, rec.table_id, rec.check,
                     rec.created_utc, rec.manifest_sha256, rec.checker_version,
                     rec.protocol_sha256))
        finally:
            con.close()

    def _read(self, where: str = "", args: tuple = ()) -> list[BundleRecord]:
        if not self.path.exists():
            return []
        con = self._connect()
        try:
            rows = con.execute(
                f"SELECT {', '.join(_COLUMNS)} FROM bundles {where} ORDER BY rowid", args).fetchall()
        finally:
            con.close()
        return [BundleRecord(*r) for r in rows]

    def bundles(self) -> list[BundleRecord]:
        return self._read()

    def get(self, bundle_id: str) -> BundleRecord | None:
        rows = self._read("WHERE bundle_id = ?", (bundle_id,))
        return rows[0] if rows else None

    def record_verification(self, rec: VerificationRecord) -> None:
        con = self._connect()
        try:
            with con:
                con.execute(
                    f"INSERT INTO verifications ({', '.join(_VCOLUMNS)}) VALUES ({', '.join('?' * 6)})",
                    (rec.flag_id, rec.created_utc, rec.manifest_sha256, rec.tier, rec.protocol_sha256,
                     rec.checker_version))
        finally:
            con.close()

    def _read_verifications(self, where: str = "", args: tuple = ()) -> list[VerificationRecord]:
        if not self.path.exists():
            return []
        con = self._connect()
        try:
            rows = con.execute(
                f"SELECT {', '.join(_VCOLUMNS)} FROM verifications {where} ORDER BY rowid", args).fetchall()
        finally:
            con.close()
        return [VerificationRecord(*r) for r in rows]

    def verifications(self) -> list[VerificationRecord]:
        return self._read_verifications()

    def get_verification(self, flag_id: str) -> VerificationRecord | None:
        rows = self._read_verifications("WHERE flag_id = ?", (flag_id,))
        return rows[0] if rows else None


def _json_bytes(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _check_name(name: str) -> None:
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise ValueError(f"attachment name must be a plain file name, got {name!r}")


def _lock(root: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for f in filenames:
            os.chmod(Path(dirpath) / f, 0o444)
        os.chmod(dirpath, 0o555)


def _make_writable(root: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(root):
        os.chmod(dirpath, 0o755)
        for f in filenames:
            os.chmod(Path(dirpath) / f, 0o644)


def _content_files(flag: Flag, outcome: TableOutcome, transcripts: tuple[Table, Table],
                   card: Card, attachments: dict[str, Path]) -> dict[str, bytes]:
    """Every file of a bundle except meta.json and manifest.json, as bytes keyed by relative path."""
    for name, src in attachments.items():
        _check_name(name)
        if not Path(src).is_file():
            raise ValueError(f"attachment {name!r} is not a file: {src}")
    files: dict[str, bytes] = {
        "flag.json": _json_bytes(_flag_dict(flag)),
        "outcome.json": _json_bytes(outcome_to_dict(outcome)),
        "transcript_a.json": _json_bytes(table_to_dict(transcripts[0])),
        "transcript_b.json": _json_bytes(table_to_dict(transcripts[1])),
        "card.json": _json_bytes(card_to_dict(card)),
    }
    for name, src in attachments.items():
        files[f"files/{name}"] = Path(src).read_bytes()
    return files


def _write_folder(root: Path, name: str, files: dict[str, bytes], protocol: FrozenProtocol | None,
                  checker_version: str) -> tuple[str, bytes]:
    """Write files, meta.json and manifest.json into root/name through a temporary folder, read-only.
    Returns (created_utc, the manifest's bytes)."""
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".tmp-{name}"
    if tmp.is_symlink() or tmp.is_file():
        tmp.unlink()
    elif tmp.exists():
        _make_writable(tmp)
        shutil.rmtree(tmp)
    created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp.mkdir()
    files = {**files, "meta.json": _json_bytes({
        "checker_version": checker_version,
        "created_utc": created,
        "protocol": asdict(protocol) if protocol is not None else None,
    })}
    manifest: dict[str, str] = {}
    for rel, data in files.items():
        p = tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        manifest[rel] = _sha(data)
    mbytes = _json_bytes(manifest)
    (tmp / "manifest.json").write_bytes(mbytes)
    _lock(tmp)
    os.rename(tmp, root / name)
    return created, mbytes


def write_bundle(root: Path, ledger: Ledger, flag: Flag, outcome: TableOutcome,
                 transcripts: tuple[Table, Table], card: Card, attachments: dict[str, Path],
                 protocol: FrozenProtocol | None, checker_version: str) -> BundleRecord:
    root = Path(root)
    final = root / flag.flag_id
    if final.exists() or final.is_symlink():
        raise BundleExistsError(flag.flag_id)
    if ledger.get(flag.flag_id) is not None:
        raise BundleExistsError(flag.flag_id)
    files = _content_files(flag, outcome, transcripts, card, attachments)
    created, mbytes = _write_folder(root, flag.flag_id, files, protocol, checker_version)
    rec = BundleRecord(flag.flag_id, flag.flag_id, flag.paper_id, flag.table_id,
                       str(getattr(flag.check, "value", flag.check)), created, _sha(mbytes),
                       checker_version, protocol.sha256 if protocol is not None else None)
    ledger.record_bundle(rec)
    return rec


def verify_bundle(bundle_dir: Path, manifest_sha256: str | None = None) -> bool:
    d = Path(bundle_dir)
    try:
        if manifest_sha256 is not None and _sha((d / "manifest.json").read_bytes()) != manifest_sha256:
            return False
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            return False
        actual: set[str] = set()
        for p in d.rglob("*"):
            if p.is_symlink():
                return False
            if p.is_file():
                actual.add(p.relative_to(d).as_posix())
            elif not p.is_dir():
                return False
        if actual != set(manifest) | {"manifest.json"}:
            return False
        for rel, digest in manifest.items():
            if not isinstance(digest, str) or _sha((d / rel).read_bytes()) != digest:
                return False
    except (OSError, ValueError):
        return False
    return True


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_bundle_record(bundle_dir: Path) -> BundleRecord:
    d = Path(bundle_dir)
    if not verify_bundle(d):
        raise ValueError(f"bundle {d.name}: does not verify")
    try:
        flag = _read_json(d / "flag.json")
        outcome = _read_json(d / "outcome.json")
        meta = _read_json(d / "meta.json")
        protocol = meta.get("protocol")
        rec = BundleRecord(
            bundle_id=d.name, flag_id=flag["flag_id"], paper_id=outcome["paper_id"],
            table_id=outcome["table_id"], check=flag["check"], created_utc=meta["created_utc"],
            manifest_sha256=_sha((d / "manifest.json").read_bytes()),
            checker_version=meta["checker_version"],
            protocol_sha256=protocol["sha256"] if protocol is not None else None)
    except (OSError, KeyError, TypeError, AttributeError, ValueError):
        raise ValueError(f"bundle {d.name}: its files cannot be read as a bundle record") from None
    if rec.flag_id != d.name:
        raise ValueError(f"bundle {d.name}: the folder name is not the flag id")
    return rec


def ensure_bundle(root: Path, ledger: Ledger, flag: Flag, outcome: TableOutcome,
                  transcripts: tuple[Table, Table], card: Card, attachments: dict[str, Path],
                  protocol: FrozenProtocol | None, checker_version: str) -> tuple[BundleRecord, bool]:
    root = Path(root)
    bid = flag.flag_id
    folder = root / bid
    row = ledger.get(bid)
    present = folder.exists() or folder.is_symlink()
    if not present:
        if row is not None:
            raise EvidenceMismatch(f"{bid}: listed in the ledger but its folder is missing")
        return write_bundle(root, ledger, flag, outcome, transcripts, card, attachments,
                            protocol, checker_version), True
    files = _content_files(flag, outcome, transcripts, card, attachments)
    if folder.is_symlink() or not folder.is_dir() or not verify_bundle(folder):
        raise EvidenceMismatch(f"{bid}: the bundle on disk does not verify")
    try:
        manifest = _read_json(folder / "manifest.json")
        meta = _read_json(folder / "meta.json")
        on_disk_protocol = meta["protocol"]
        disk_version = meta["checker_version"]
        disk_protocol_sha = on_disk_protocol["sha256"] if on_disk_protocol is not None else None
    except (OSError, KeyError, TypeError, ValueError):
        raise EvidenceMismatch(f"{bid}: the bundle on disk cannot be read") from None
    if set(manifest) != set(files) | {"meta.json"}:
        raise EvidenceMismatch(f"{bid}: the bundle holds different files")
    if any(manifest[rel] != _sha(data) for rel, data in files.items()):
        raise EvidenceMismatch(f"{bid}: the bundle holds different evidence")
    if disk_version != checker_version:
        raise EvidenceMismatch(f"{bid}: the bundle was written by a different checker version")
    if disk_protocol_sha != (protocol.sha256 if protocol is not None else None):
        raise EvidenceMismatch(f"{bid}: the bundle was written under a different protocol")
    try:
        rec = read_bundle_record(folder)
    except ValueError as e:
        raise EvidenceMismatch(str(e)) from None
    if row is None:
        ledger.record_bundle(rec)
    elif row != rec:
        raise EvidenceMismatch(f"{bid}: the ledger row differs from the bundle on disk")
    return rec, False


def _verification_files(record: dict, raw: dict[str, bytes]) -> dict[str, bytes]:
    files = {"record.json": _json_bytes(record)}
    for name, data in raw.items():
        _check_name(name)
        files[f"raw/{name}"] = bytes(data)
    return files


def write_verification_bundle(root: Path, ledger: Ledger, flag_id: str, record: dict, raw: dict[str, bytes],
                              protocol: FrozenProtocol | None, checker_version: str) -> VerificationRecord:
    """The flag's verification record and the raw replies behind it, written once into
    <flag_id>.verify/ beside the flag's bundle, and recorded in the ledger's verifications table."""
    root = Path(root)
    name = flag_id + VERIFY_SUFFIX
    if (root / name).exists() or (root / name).is_symlink() or ledger.get_verification(flag_id) is not None:
        raise BundleExistsError(name)
    created, mbytes = _write_folder(root, name, _verification_files(record, raw), protocol, checker_version)
    rec = VerificationRecord(flag_id, created, _sha(mbytes), record.get("tier"),
                             protocol.sha256 if protocol is not None else None, checker_version)
    ledger.record_verification(rec)
    return rec


def read_verification_record(bundle_dir: Path) -> VerificationRecord:
    d = Path(bundle_dir)
    if not verify_bundle(d):
        raise ValueError(f"bundle {d.name}: does not verify")
    try:
        record = _read_json(d / "record.json")
        meta = _read_json(d / "meta.json")
        protocol = meta.get("protocol")
        rec = VerificationRecord(
            flag_id=record["flag_id"], created_utc=meta["created_utc"],
            manifest_sha256=_sha((d / "manifest.json").read_bytes()), tier=record["tier"],
            protocol_sha256=protocol["sha256"] if protocol is not None else None,
            checker_version=meta["checker_version"])
    except (OSError, KeyError, TypeError, AttributeError, ValueError):
        raise ValueError(f"bundle {d.name}: its files cannot be read as a verification record") from None
    if rec.flag_id + VERIFY_SUFFIX != d.name:
        raise ValueError(f"bundle {d.name}: the folder name is not the flag id")
    return rec


def ensure_verification_bundle(root: Path, ledger: Ledger, flag_id: str, record: dict, raw: dict[str, bytes],
                               protocol: FrozenProtocol | None, checker_version: str
                               ) -> tuple[VerificationRecord, bool]:
    """Write the verification bundle, or check the one on disk holds exactly this record and these
    replies (and repair a missing ledger row), as ensure_bundle does for a flag's bundle."""
    root = Path(root)
    name = flag_id + VERIFY_SUFFIX
    folder = root / name
    row = ledger.get_verification(flag_id)
    if not (folder.exists() or folder.is_symlink()):
        if row is not None:
            raise EvidenceMismatch(f"{name}: listed in the ledger but its folder is missing")
        return write_verification_bundle(root, ledger, flag_id, record, raw, protocol, checker_version), True
    files = _verification_files(record, raw)
    if folder.is_symlink() or not folder.is_dir() or not verify_bundle(folder):
        raise EvidenceMismatch(f"{name}: the bundle on disk does not verify")
    try:
        manifest = _read_json(folder / "manifest.json")
        meta = _read_json(folder / "meta.json")
        disk_version = meta["checker_version"]
        disk_protocol_sha = meta["protocol"]["sha256"] if meta["protocol"] is not None else None
    except (OSError, KeyError, TypeError, ValueError):
        raise EvidenceMismatch(f"{name}: the bundle on disk cannot be read") from None
    if set(manifest) != set(files) | {"meta.json"}:
        raise EvidenceMismatch(f"{name}: the bundle holds different files")
    if any(manifest[rel] != _sha(data) for rel, data in files.items()):
        raise EvidenceMismatch(f"{name}: the bundle holds a different record")
    if disk_version != checker_version:
        raise EvidenceMismatch(f"{name}: the bundle was written by a different checker version")
    if disk_protocol_sha != (protocol.sha256 if protocol is not None else None):
        raise EvidenceMismatch(f"{name}: the bundle was written under a different protocol")
    try:
        rec = read_verification_record(folder)
    except ValueError as e:
        raise EvidenceMismatch(str(e)) from None
    if row is None:
        ledger.record_verification(rec)
    elif row != rec:
        raise EvidenceMismatch(f"{name}: the ledger row differs from the bundle on disk")
    return rec, False


def audit_evidence(root: Path, ledger: Ledger) -> list[str]:
    root = Path(root)
    problems: list[str] = []
    rows = ledger.bundles()
    vrows = ledger.verifications()
    ids = {r.bundle_id for r in rows} | {r.flag_id + VERIFY_SUFFIX for r in vrows}
    for r in rows:
        folder = root / r.bundle_id
        if folder.is_symlink() or not folder.is_dir():
            problems.append(f"{r.bundle_id}: listed in the ledger but its folder is missing")
        elif not verify_bundle(folder, r.manifest_sha256):
            problems.append(f"{r.bundle_id}: does not match the manifest hash in the ledger")
        else:
            try:
                same = read_bundle_record(folder) == r
            except ValueError:
                same = False
            if not same:
                problems.append(f"{r.bundle_id}: the ledger row differs from the bundle on disk")
    for r in vrows:
        name = r.flag_id + VERIFY_SUFFIX
        folder = root / name
        if folder.is_symlink() or not folder.is_dir():
            problems.append(f"{name}: listed in the ledger but its folder is missing")
        elif not verify_bundle(folder, r.manifest_sha256):
            problems.append(f"{name}: does not match the manifest hash in the ledger")
        else:
            try:
                same = read_verification_record(folder) == r
            except ValueError:
                same = False
            if not same:
                problems.append(f"{name}: the ledger row differs from the bundle on disk")
    if root.is_dir():
        for entry in root.iterdir():
            if entry.name in ids:
                continue
            if entry.is_symlink() or not entry.is_dir():
                problems.append(f"{entry.name}: unexpected file in the evidence folder")
            elif entry.name.startswith(".tmp-"):
                problems.append(f"{entry.name}: leftover temporary folder")
            else:
                problems.append(f"{entry.name}: folder has no ledger row")
    return sorted(problems)

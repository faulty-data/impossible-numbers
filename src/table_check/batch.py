"""Batch run: gated on the frozen protocol, safe to stop and start again."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import scipy

from .card import build_card, card_to_dict, render_card_html
from .evidence import EvidenceMismatch, Ledger, ensure_bundle
from .model import InvalidTable, Table, table_from_dict
from .params import load_params
from .protocol import require_frozen_protocol, require_posted_protocol
from .runner import outcome_to_dict, run_table


class RunMismatch(Exception):
    pass


class InputChanged(Exception):
    pass


class RunInProgress(Exception):
    pass


@dataclass
class BatchSummary:
    tables: int
    by_status: dict[str, int]
    flags: int
    held_flags: int
    set_aside_flags: int
    tested: int
    skipped_reasons: dict[str, int]
    resumed: int
    unreadable: dict[str, str]
    cells_total: int
    cells_agreed: int
    # Tables whose two readings stated the notes differently (checked under both), and tables with a
    # flag raised under one reading's notes only (no flag of the table).
    notes_split: int = 0
    split_flag_tables: int = 0


def _json_text(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(f".tmp-{path.name}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _take_lock(out_dir: Path) -> sqlite3.Connection:
    con = sqlite3.connect(out_dir / "run.lock", timeout=0, isolation_level=None)
    try:
        con.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError:
        con.close()
        raise RunInProgress("another run is using this output folder") from None
    return con


def _check_run_json(out_dir: Path, protocol, real_papers: bool) -> None:
    path = out_dir / "run.json"
    want = {"protocol_sha256": protocol.sha256, "checker": protocol.checker,
            "real_papers": real_papers}
    if path.exists():
        try:
            have = json.loads(path.read_text(encoding="utf-8"))
            same = all(have[k] == v for k, v in want.items())
        except (OSError, ValueError, KeyError, TypeError):
            same = False
        if not same:
            raise RunMismatch("this output folder belongs to a different frozen record")
        return
    if any((out_dir / n).exists() for n in ("outcomes", "cards", "evidence", "ledger.sqlite")):
        raise RunMismatch("this output folder holds results but no run record")
    _write_atomic(path, _json_text({
        **want,
        "python": platform.python_version(),
        "scipy": scipy.__version__,
        "started_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }))


def _pair_ids(pairs_dir: Path) -> list[str]:
    ids: set[str] = set()
    for p in Path(pairs_dir).iterdir():
        if not p.is_file():
            continue
        for suffix in (".a.json", ".b.json"):
            if p.name.endswith(suffix) and len(p.name) > len(suffix):
                ids.add(p.name[: -len(suffix)])
    return sorted(ids)


def _read_outcome(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(data, dict) or not isinstance(data.get("inputs_sha256"), dict)
            or not isinstance(data.get("flags"), list) or not isinstance(data.get("status"), str)):
        return None
    g = data.get("gate")
    if (not isinstance(g, dict) or not isinstance(g.get("status"), str)
            or not isinstance(g.get("total_keys"), int) or not isinstance(g.get("agreed"), int)):
        return None
    return data


def _read_input(path: Path):
    """Return (bytes, None) or (None, reason)."""
    try:
        return path.read_bytes(), None
    except OSError:
        return None, f"missing {path.name}"


def _parse(name: str, data: bytes) -> tuple[Table | None, str | None]:
    try:
        obj = json.loads(data.decode("utf-8"))
    except ValueError:
        return None, f"{name}: not valid JSON"
    try:
        return table_from_dict(obj), None
    except InvalidTable as e:
        return None, f"{name}: not a valid table ({e})"


def run_batch(pairs_dir: Path, out_dir: Path, protocol_path: Path, record_path: Path,
              require_posted: bool = False) -> BatchSummary:
    pairs_dir, out_dir = Path(pairs_dir), Path(out_dir)
    gate = require_posted_protocol if require_posted else require_frozen_protocol
    protocol = gate(protocol_path, record_path)
    if not pairs_dir.is_dir():
        raise FileNotFoundError(f"no pairs folder: {pairs_dir.name}")
    out_dir.mkdir(parents=True, exist_ok=True)
    lock = _take_lock(out_dir)
    try:
        return _run_locked(pairs_dir, out_dir, protocol_path, record_path, protocol,
                           require_posted, gate)
    finally:
        lock.close()


def _run_locked(pairs_dir, out_dir, protocol_path, record_path, protocol, real_papers,
                gate) -> BatchSummary:
    _check_run_json(out_dir, protocol, real_papers)
    params = load_params(protocol_path)
    gate(protocol_path, record_path)      # the file read just now is still the frozen one
    outcomes_dir = out_dir / "outcomes"
    cards_dir = out_dir / "cards"
    ids = _pair_ids(pairs_dir)

    # Pass 1: finished tables must still match their inputs, before anything new is written.
    done: dict[str, dict] = {}
    holders: dict[tuple[str, str], str] = {}
    if outcomes_dir.is_dir():
        for p in sorted(outcomes_dir.glob("*.json")):
            if p.name.startswith("."):
                continue
            pair = p.name[: -len(".json")]
            outcome = _read_outcome(p)
            if outcome is None:
                continue
            if pair not in ids:
                raise InputChanged(f"{pair}: a finished table has no input files any more")
            for side in ("a", "b"):
                data, _ = _read_input(pairs_dir / f"{pair}.{side}.json")
                if data is None or _sha(data) != outcome["inputs_sha256"].get(side):
                    raise InputChanged(f"{pair}: input {side} changed after the table was finished")
            done[pair] = outcome
            if outcome["gate"]["status"] != "identity_mismatch":
                holders.setdefault((outcome["paper_id"], outcome["table_id"]), pair)

    # Pass 2: run what is not finished.
    unreadable: dict[str, str] = {}
    results: dict[str, dict] = dict(done)
    outcomes_dir.mkdir(exist_ok=True)
    cards_dir.mkdir(exist_ok=True)
    ledger = Ledger(out_dir / "ledger.sqlite")
    for pair in ids:
        if pair in done:
            continue
        raw: dict[str, bytes | None] = {}
        reasons: dict[str, str | None] = {}
        tables: dict[str, Table | None] = {}
        for side in ("a", "b"):
            name = f"{pair}.{side}.json"
            data, reason = _read_input(pairs_dir / name)
            raw[side] = data
            tables[side] = None
            if data is not None:
                tables[side], reason = _parse(name, data)
            reasons[side] = reason
        bad = reasons["a"] or reasons["b"]
        if bad:
            unreadable[pair] = bad
            continue
        a, b = tables["a"], tables["b"]
        name = (a.paper_id, a.table_id) if (a.paper_id, a.table_id) == (b.paper_id, b.table_id) else None
        if name is not None and name in holders:
            unreadable[pair] = f"same paper and table as {holders[name]}"
            continue
        outcome = run_table(a, b, params)
        for flag in outcome.flags:
            card = build_card(flag, outcome.table, None, notes_fields=outcome.notes_fields, params=params)
            _write_atomic(cards_dir / f"{flag.flag_id}.json", _json_text(card_to_dict(card)))
            _write_atomic(cards_dir / f"{flag.flag_id}.html", render_card_html(card) + "\n")
            ensure_bundle(out_dir / "evidence", ledger, flag, outcome, (a, b), card, {},
                          protocol, protocol.checker)
        d = outcome_to_dict(outcome)
        d["inputs_sha256"] = {"a": _sha(raw["a"]), "b": _sha(raw["b"])}
        _write_atomic(outcomes_dir / f"{pair}.json", _json_text(d))
        results[pair] = d
        if name is not None:
            holders[name] = pair

    by_status: dict[str, int] = {}
    skipped: dict[str, int] = {}
    flags = held = aside = tested = cells_total = cells_agreed = notes_split = split_flag_tables = 0
    for d in results.values():
        by_status[d["status"]] = by_status.get(d["status"], 0) + 1
        flags += len(d["flags"])
        held += len(d["held_flags"])
        aside += len(d["set_aside_flags"])
        tested += d["tested"]
        cells_total += d["gate"]["total_keys"]
        cells_agreed += d["gate"]["agreed"]
        notes_split += d["gate"]["status"] == "ok" and bool(d["gate"].get("notes_fields"))
        split_flag_tables += bool(d.get("split_flags"))
        for reason, n in d["skipped"].items():
            skipped[reason] = skipped.get(reason, 0) + n
    in_ledger = len(ledger.bundles())
    if in_ledger != flags:
        raise EvidenceMismatch(
            f"the ledger holds {in_ledger} bundles but the outcome files list {flags} flags")
    summary = BatchSummary(len(results), by_status, flags, held, aside, tested, skipped,
                           len(done), unreadable, cells_total, cells_agreed, notes_split, split_flag_tables)
    _write_atomic(out_dir / "summary.json", _json_text(asdict(summary)))
    listed = held_tables(results)
    _keep_held_transcripts(pairs_dir, out_dir, listed, results)
    _write_atomic(out_dir / HELD_TABLES, _json_text(listed))
    return summary


# The tables held by the exception rule (rule 3), listed for review (draft amendment 1.3, item E8). Each
# goes to the blind re-read once, as a table: verify compares the cells of its held flags, and records
# "re-read matches" (the flags stay held; the table goes on the owner's review list) or a misreading
# (nothing goes forward). Its two transcripts are kept with the list, since a held flag has no bundle.
HELD_TABLES = "held_tables.json"
HELD_DIR = "held"


def held_tables(results: dict[str, dict]) -> list[dict]:
    """One entry per held table, in pair order: where it is, how many flags it holds, and their checks."""
    out = []
    for pair in sorted(results):
        d = results[pair]
        if d["status"] != "exception":
            continue
        checks = sorted({f["check"] for f in d["held_flags"]})
        out.append({"pair": pair, "paper_id": d["paper_id"], "table_id": d["table_id"],
                    "held_flags": len(d["held_flags"]), "tested": d["tested"], "checks": checks,
                    "loosened": sorted({n for f in d["held_flags"] for n in f.get("loosened", ())}),
                    "inputs_sha256": dict(d["inputs_sha256"])})
    return out


def _keep_held_transcripts(pairs_dir: Path, out_dir: Path, listed: list[dict], results: dict[str, dict]) -> None:
    """The two transcripts of each held table, copied byte for byte into held/ (written once; a copy
    already there must still match the outcome file's checksum)."""
    folder = out_dir / HELD_DIR
    for e in listed:
        for side in ("a", "b"):
            want = results[e["pair"]]["inputs_sha256"][side]
            dest = folder / f"{e['pair']}.{side}.json"
            if dest.is_file():
                if _sha(dest.read_bytes()) != want:
                    raise InputChanged(f"{e['pair']}: the kept transcript {side} of a held table changed")
                continue
            data, _ = _read_input(pairs_dir / f"{e['pair']}.{side}.json")
            if data is None or _sha(data) != want:
                raise InputChanged(f"{e['pair']}: input {side} of a held table changed")
            folder.mkdir(exist_ok=True)
            tmp = dest.with_name(f".{dest.name}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, dest)

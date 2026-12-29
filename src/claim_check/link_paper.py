"""Item B5: Part B on one paper that another registered check or the private leads pass has already raised.

Two paid readings under the same budget rules as the calibration, then the rule. What it writes quotes the paper and is
a lead, not a finding: the output folder is private.
"""
from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import dataclass
from pathlib import Path

from table_check.llm.budget import Budget
from table_check.llm.client import make_client
from table_check.llm.ledger import CallLedger
from table_check.llm.models import ReaderModels
from table_check.llm.prices import format_dollars

from .link_calibrate import Stop, apply_rule, check_budget, plan_calls, readings
from .linking import paper_texts
from table_check.fingerprint import fingerprint_of
from table_check.protocol import ProtocolNotFrozen, ProtocolNotPosted, require_posted_protocol

from .settings import DEFAULT_PROTOCOL, Settings
from .tables import Table, read_tables

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_PINS = DEFAULT_PROTOCOL.parent / "protocol.toml"
DEFAULT_RECORD = DEFAULT_PROTOCOL.parent / "FROZEN.json"
SOURCES = ("registered", "screening")      # what raised the paper: a registered check, or the private screening pass


def settings_sha256(path) -> str:
    """Of the settings file's bytes, with Windows line ends read as plain ones."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def current_pins(settings_path=DEFAULT_PROTOCOL) -> dict:
    return {"code_fingerprint": fingerprint_of(PACKAGE_DIR), "settings_sha256": settings_sha256(settings_path)}


def require_pins(pins_path=DEFAULT_PINS, settings_path=DEFAULT_PROTOCOL, record_path=DEFAULT_RECORD) -> dict:
    """The code and the settings as they stand, when the protocol file is the frozen and publicly posted one and both
    equal its [claim_check] table. Raises ValueError otherwise: no paper is read by code or settings other than the
    frozen ones, and none before the posting."""
    try:
        require_posted_protocol(Path(pins_path), Path(record_path))
    except ProtocolNotPosted as e:
        raise ValueError(f"no paper is read before the posting: {e} (frozen record)") from None
    except ProtocolNotFrozen as e:
        raise ValueError(f"the protocol file is not the frozen record's: {e}") from None
    except (OSError, ValueError, TypeError, RecursionError) as e:
        raise ValueError(f"the frozen record cannot be read ({type(e).__name__})") from None
    try:
        table = tomllib.loads(Path(pins_path).read_text(encoding="utf-8")).get("claim_check")
        now = current_pins(settings_path)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError) as e:
        raise ValueError(f"the frozen record cannot be read ({type(e).__name__})") from None
    if not isinstance(table, dict):
        raise ValueError("the frozen record has no [claim_check] table: the claim check is not pinned")
    for name, what in (("code_fingerprint", "the claim_check code"), ("settings_sha256", "the claim check's settings")):
        pinned = table.get(name)
        if not isinstance(pinned, str) or not pinned.strip():
            raise ValueError(f"the frozen record does not pin {what}")
        if pinned.strip() != now[name]:
            raise ValueError(f"{what} differ from the frozen record")
    return now


_COUNTS = ("replies_not_read", "dropped", "not_paired", "pairs_not_flagged")


@dataclass(frozen=True)
class OnePaper:
    paper_id: str                          # from a checksum of the file; it names no paper
    text: str
    claim_text: str
    tables: tuple[Table, ...] = ()


def load_paper(path) -> OnePaper:
    """Raises ValueError when the file cannot be read as an article with an abstract or conclusions."""
    try:
        xml = Path(path).read_bytes()
    except OSError as e:
        raise ValueError(f"the XML file cannot be read ({type(e).__name__})") from None
    claim_text, text = paper_texts(xml)
    if not claim_text.strip():
        raise ValueError("no abstract or conclusions could be read from the XML")
    return OnePaper("x" + hashlib.sha256(xml).hexdigest()[:16], text, claim_text, read_tables(xml))


def link_one(paper: OnePaper, settings: Settings, budget: Budget, out: Path, models: ReaderModels, *,
             source: str, pins: dict) -> dict:
    """The two readings and the rule, written to ``out``. A stopped run gives no flag. Raises ValueError when the
    budget does not cover the worst case."""
    if source not in SOURCES:
        raise ValueError("the source must be one of: " + ", ".join(SOURCES))
    plan = plan_calls([paper], models, settings)
    check_budget(plan, budget, out)
    client = make_client()
    out.mkdir(parents=True, exist_ok=True)
    ledger, made, stopped, error = CallLedger(out / "calls.sqlite"), [], None, None
    got = {"kept": [], "pairs": 0, "flags": []} | {name: {} for name in _COUNTS}
    try:
        got = apply_rule(readings(client, plan, budget, ledger, out, made), paper.claim_text, paper.text, settings,
                         paper.tables)
    except Stop as e:
        stopped, error = e.why, str(e)
    r = {"paper_id": paper.paper_id, "source": source, "code_fingerprint": pins["code_fingerprint"],
         "settings_sha256": pins["settings_sha256"], "models": {"reading 1": models.reader_image, "reading 2": models.reader_text},
         "effort": models.effort, "thinking": models.thinking, "max_tokens": settings.linking.max_tokens,
         "version": settings.version, "complete": stopped is None, "stopped": stopped, "error": error,
         "calls": len(made), "spent_nano": ledger.spent_nano()} | got
    (out / "result.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return r


def report_text(r: dict) -> str:
    """Counts only: the quotes stay in result.json."""
    lines = [f"calls made: {r['calls']}; spent: {format_dollars(r['spent_nano'])}",
             f"claims kept in each reading: {r['kept']}; pairs: {r['pairs']}; flags: {len(r['flags'])}"]
    for name in _COUNTS:
        lines.append(f"{name.replace('_', ' ')}: " + ("; ".join(f"{w}: {n}" for w, n in sorted(r[name].items())) or "none"))
    if r["stopped"]:
        lines.append(f"stopped ({r['stopped']}): {r['error']}")
    return "\n".join(lines)

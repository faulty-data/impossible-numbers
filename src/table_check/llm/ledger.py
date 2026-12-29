"""An SQLite ledger of model calls. It holds counts, ids and checksums, never page content."""
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from table_check.llm.prices import Usage

_SCHEMA = """CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY,
    at_utc TEXT,
    purpose TEXT,
    model TEXT,
    pair_id TEXT,
    reader TEXT,
    attempt INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_write_tokens INTEGER,
    cache_read_tokens INTEGER,
    cost_nano INTEGER,
    cost_is_bound INTEGER,
    outcome TEXT,
    request_sha256 TEXT,
    batch INTEGER NOT NULL DEFAULT 0
)"""
SAFE_ID = re.compile(r"[A-Za-z0-9._-]+")
_SAFE_ID = SAFE_ID


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


@dataclass(frozen=True)
class CallRecord:
    purpose: str
    model: str
    pair_id: str
    reader: str
    attempt: int
    usage: Usage
    cost_nano: int
    cost_is_bound: bool
    outcome: str
    request_sha256: str
    batch: bool = False


class CallLedger:
    def __init__(self, path):
        self.path = Path(path)
        with closing(self._connect()) as con:
            con.execute(_SCHEMA)
            if "batch" not in {r[1] for r in con.execute("PRAGMA table_info(calls)")}:
                # a ledger made before batching: old rows keep their meaning and read as unbatched
                con.execute("ALTER TABLE calls ADD COLUMN batch INTEGER NOT NULL DEFAULT 0")
            con.commit()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.path))

    def record(self, rec: CallRecord) -> None:
        if not _SAFE_ID.fullmatch(rec.pair_id):
            raise ValueError("pair_id may hold only letters, digits, '.', '_' and '-'")
        if rec.reader not in ("a", "b", "r"):
            raise ValueError("reader must be 'a', 'b' or 'r'")
        if not _is_int(rec.cost_nano):
            raise ValueError("cost_nano must be an int")
        u = rec.usage
        for name in ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens"):
            if not _is_int(getattr(u, name)):
                raise ValueError(f"{name} must be an int")
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with closing(self._connect()) as con:
            con.execute(
                "INSERT INTO calls (at_utc, purpose, model, pair_id, reader, attempt, input_tokens, "
                "output_tokens, cache_write_tokens, cache_read_tokens, cost_nano, cost_is_bound, outcome, "
                "request_sha256, batch) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (at, rec.purpose, rec.model, rec.pair_id, rec.reader, rec.attempt, u.input_tokens,
                 u.output_tokens, u.cache_write_tokens, u.cache_read_tokens, rec.cost_nano,
                 1 if rec.cost_is_bound else 0, rec.outcome, rec.request_sha256,
                 1 if rec.batch else 0))
            con.commit()

    def spent_nano(self) -> int:
        with closing(self._connect()) as con:
            return con.execute("SELECT COALESCE(SUM(cost_nano), 0) FROM calls").fetchone()[0]

    def columns(self) -> tuple[str, ...]:
        with closing(self._connect()) as con:
            return tuple(r[1] for r in con.execute("PRAGMA table_info(calls)"))

    def rows(self) -> list[dict]:
        with closing(self._connect()) as con:
            cur = con.execute("SELECT * FROM calls ORDER BY id")
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    @staticmethod
    def _read_only(path, query: str):
        """Run one query on an existing ledger opened read-only; None when there is no file.

        Nothing is created: no file, no table. A file that is not a ledger is a ValueError whose
        message names no path."""
        p = Path(path)
        if not p.exists():
            return None
        uri = p.resolve().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True)) as con:
                cur = con.execute(query)
                names = [d[0] for d in cur.description]
                return names, cur.fetchall()
        except sqlite3.DatabaseError:
            raise ValueError("the call ledger is not a readable ledger file") from None

    @staticmethod
    def read_spent(path) -> int | None:
        got = CallLedger._read_only(path, "SELECT COALESCE(SUM(cost_nano), 0) FROM calls")
        return None if got is None else got[1][0][0]

    @staticmethod
    def read_rows(path) -> list[dict] | None:
        got = CallLedger._read_only(path, "SELECT * FROM calls ORDER BY id")
        return None if got is None else [dict(zip(got[0], r)) for r in got[1]]

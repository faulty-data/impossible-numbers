"""Reading the batch, run and protocol files. Nothing here writes anywhere.

Every file is read with the readers of ``table_check`` where one exists. A file that is missing, unreadable or
fails its recorded checksum raises ReportStop with a plain message that names the file."""
from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from table_check.corpus.openalex import PARTS
from table_check.corpus.pool2 import tag_topics
from table_check.corpus.run import load_record
from table_check.corpus.sample import CorpusChanged, read_candidates
from table_check.params import load_params
from table_check.protocol import ProtocolNotFrozen, load_amends, require_frozen_protocol

POOLS = (1, 2, 3, 4)
STOPPED_BY = (None, "corrections", "reread", "innocent")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
REGISTER = "batches-drawn.jsonl"
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
# The values corpus.json's "stopped" can have, as the writers (corpus/nextbatch.py, corpus/run.py) write them.
STOPPED_VALUES = ("limit", "exhausted")


class ReportStop(Exception):
    """The report cannot be made; the message says why, naming the file."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_bytes(path: Path, what: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError:
        raise ReportStop(f"{what} cannot be read") from None


def read_json(path: Path, what: str):
    data = read_bytes(path, what)
    try:
        return json.loads(data.decode("utf-8")), data
    except (UnicodeDecodeError, ValueError):
        raise ReportStop(f"{what} cannot be read") from None


@dataclass(frozen=True)
class ProtocolInfo:
    sha256: str
    record_sha256: str
    checker: str
    posted_on: str | None
    wilson_z: float
    topics: tuple[str, ...]                      # every topic, in the protocol's order
    old_topics: tuple[str, ...]                  # the topics of [[pool2.topic]]
    added: tuple[tuple[str, tuple[str, ...]], ...]   # the added topics with their phrases, in order
    amends: tuple[str, ...] = ()                 # checksums of earlier protocol files this one amends


def read_protocol(protocol_path, record_path) -> ProtocolInfo:
    protocol_path, record_path = Path(protocol_path), Path(record_path)
    try:
        fp = require_frozen_protocol(protocol_path, record_path)
    except ProtocolNotFrozen as exc:
        raise ReportStop(f"{record_path.name}: {exc}") from None
    except (OSError, ValueError, TypeError):
        raise ReportStop(f"{record_path.name} cannot be read") from None
    posted = fp.posted_on or None
    if posted is not None and not _DATE.fullmatch(posted):
        raise ReportStop(f"{record_path.name}: posted_on is not a date")
    try:
        params = load_params(protocol_path)
        amends = load_amends(protocol_path)
        data = tomllib.loads(protocol_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReportStop(f"{protocol_path.name} cannot be read: {exc}") from None
    listed = data.get("topic")
    if not isinstance(listed, list) or not listed:
        raise ReportStop(f"{protocol_path.name} has no top-level [[topic]] list")
    topics = []
    for item in listed:
        if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                or not isinstance(item.get("phrases"), list) or not all(isinstance(p, str) for p in item["phrases"])):
            raise ReportStop(f"{protocol_path.name}: a [[topic]] has no name or no phrases")
        topics.append((item["name"], tuple(item["phrases"])))
    names = tuple(n for n, _ in topics)
    if len(set(names)) != len(names):
        raise ReportStop(f"{protocol_path.name}: [[topic]] repeats a name")
    old_listed = (data.get("pool2") or {}).get("topic") if isinstance(data.get("pool2"), dict) else None
    old = tuple(t.get("name") for t in old_listed) if isinstance(old_listed, list) else ()
    if not all(isinstance(n, str) for n in old) or not set(old) <= set(names):
        raise ReportStop(f"{protocol_path.name}: [[pool2.topic]] names a topic that is not in [[topic]]")
    return ProtocolInfo(fp.sha256, sha(read_bytes(record_path, record_path.name)), fp.checker or "", posted,
                        params.wilson_z, names, old, tuple((n, p) for n, p in topics if n not in old), amends)


@dataclass
class FlagFact:
    flag_id: str
    verified: bool
    tier: int | None = None
    stopped_by: str | None = None
    candidate: bool = False
    loosened: tuple[str, ...] = ()
    correction_on_record: bool = False           # the record's verification.correction_on_record is True
    reread_matches: bool | None = None           # the record's reread.matches (None: not made or not readable)


@dataclass
class PaperFact:
    paper_id: str
    checked: bool
    tables_tested: int
    held_tables: int
    held_flags: int
    not_read: bool | None                         # None: the cut's table index was not found
    flags: list[FlagFact]
    topics: tuple[str, ...]
    part: str | None


@dataclass
class BatchData:
    pool: int
    name: str
    papers: list[PaperFact]
    finished: bool                                # verification and run both finished
    flags_total: int
    flags_unverified: int
    drawn_on: str | None
    stopped: str | None
    tables_known: bool
    run_protocol: str = ""                        # the protocol checksum in the run's run.json
    unreadable_tables: int = 0                    # tables listed as unreadable in the run's summary.json
    digests: dict[str, str] = field(default_factory=dict)


def split_batch_spec(spec: str) -> tuple[int, list[str]]:
    """``POOL:CORPUS_DIR:RUN_DIR[:TABLES_DIR]``; a Windows drive letter's colon is not a separator."""
    pool_text, sep, rest = spec.partition(":")
    if not sep or pool_text not in ("1", "2", "3", "4"):
        raise ReportStop(f"--batch {spec!r}: it must start with the pool (1, 2, 3 or 4) and a colon")
    pieces: list[str] = []
    for token in rest.split(":"):
        if pieces and len(pieces[-1]) == 1 and pieces[-1].isalpha() and token[:1] in ("\\", "/"):
            pieces[-1] = pieces[-1] + ":" + token
        else:
            pieces.append(token)
    if len(pieces) not in (2, 3) or not all(pieces):
        raise ReportStop(f"--batch {spec!r}: it must be POOL:CORPUS_DIR:RUN_DIR (and optionally :TABLES_DIR)")
    return int(pool_text), pieces


def _drawn_on(corpus: Path, registers: list[Path], digests: dict[str, str]) -> str | None:
    """The UTC date (YYYY-MM-DD) of the batch's line in a register of batches; None when no line is found.

    Only the registers given are read (the register is written in the pool's source corpus folder, not beside the
    batch). The bytes of each line used go into ``digests``."""
    files = [r / REGISTER if r.is_dir() else r for r in registers]
    here = corpus.resolve()
    found = []
    for f in files:
        if not f.is_file():
            continue
        try:
            raw_lines = [x for x in f.read_bytes().split(b"\n") if x]
            lines = [(json.loads(x.decode("utf-8")), x) for x in raw_lines]
        except (OSError, ValueError):
            raise ReportStop(f"{f.name} cannot be read") from None
        for e, raw in lines:
            if not isinstance(e, dict) or not isinstance(e.get("folder"), str) or not isinstance(e.get("at"), str):
                raise ReportStop(f"{f.name} cannot be read")
            by_path = isinstance(e.get("path"), str) and Path(e["path"]).resolve() == here
            if by_path or e["folder"] == corpus.name:
                found.append((by_path, e["at"], raw))
    exact = {at for by_path, at, _ in found if by_path}
    stamps = exact or {at for _, at, _ in found}
    if len(stamps) > 1:
        raise ReportStop(f"{REGISTER}: more than one line for the batch folder {corpus.name}")
    if not stamps:
        return None
    at = next(iter(stamps))
    if not _STAMP.fullmatch(at):
        raise ReportStop(f"{REGISTER}: the time of the batch folder {corpus.name} is not a UTC time")
    for n, (by_path, a, raw) in enumerate(x for x in found if x[1] == at):
        digests[f"register line {n}"] = sha(raw)
    return at[:10]


def read_batch(pool: int, corpus_dir, run_dir, tables_dir, registers, info: ProtocolInfo) -> BatchData:
    corpus, run = Path(corpus_dir), Path(run_dir)
    name = corpus.name
    digests: dict[str, str] = {}

    meta, meta_bytes = read_json(corpus / "corpus.json", f"{name}/corpus.json")
    if not isinstance(meta, dict):
        raise ReportStop(f"{name}/corpus.json cannot be read")
    digests["corpus.json"] = sha(meta_bytes)
    papers_bytes = read_bytes(corpus / "papers.jsonl", f"{name}/papers.jsonl")
    if meta.get("papers_sha256") != sha(papers_bytes):
        raise ReportStop(f"{name}/papers.jsonl differs from its checksum in corpus.json")
    digests["papers.jsonl"] = sha(papers_bytes)
    try:
        rows = load_record(corpus)
    except (OSError, ValueError):
        raise ReportStop(f"{name}/papers.jsonl cannot be read") from None

    ids = [r["paper_id"] for r in rows]
    if len(set(ids)) != len(ids) or not all(isinstance(i, str) and i for i in ids):
        raise ReportStop(f"{name}/papers.jsonl repeats a paper or holds a row with no paper id")
    if not all(isinstance(r["accepted"], bool) for r in rows):
        raise ReportStop(f"{name}/papers.jsonl: a row's accepted is not true or false")
    accepted = [r for r in rows if r["accepted"]]
    by_id = {r["paper_id"]: r for r in accepted}

    topic_names = set(info.topics)
    topics_of: dict[str, tuple[str, ...]] = {r["paper_id"]: () for r in accepted}
    part_of: dict[str, str | None] = {r["paper_id"]: None for r in accepted}
    if pool == 1:
        if any("topics" in r or "part" in r for r in rows):
            raise ReportStop(f"{name}/papers.jsonl: a first-pool row holds topics or a part")
    else:
        if any("topics" not in r for r in rows):
            raise ReportStop(f"{name}/papers.jsonl: a row of pool {pool} has no topics")
        for r in accepted:
            t = r["topics"]
            if not isinstance(t, list) or not all(isinstance(x, str) for x in t) or not set(t) <= topic_names:
                raise ReportStop(f"{name}/papers.jsonl: a row of pool {pool} holds a topic that is not in the protocol")
            topics_of[r["paper_id"]] = tuple(t)
    if pool == 3:
        for r in rows:
            if r.get("part") not in PARTS:
                raise ReportStop(f"{name}/papers.jsonl: a row of pool 3 has no part (priority or comparison)")
        for r in accepted:
            part_of[r["paper_id"]] = r["part"]
        by_part = meta.get("by_part")
        if by_part is not None:
            want = {p: sum(1 for r in accepted if r["part"] == p) for p in PARTS}
            if not isinstance(by_part, dict) or by_part.get("accepted") != want:
                raise ReportStop(f"{name}/corpus.json: its count of accepted papers by part differs from papers.jsonl")
    elif any("part" in r for r in rows):
        raise ReportStop(f"{name}/papers.jsonl: a row of pool {pool} holds a part")

    drawn_on = None
    if pool == 2:                           # the register is read for pool 2 only
        drawn_on = _drawn_on(corpus, [Path(r) for r in registers], digests)
        if drawn_on is None:
            raise ReportStop(f"{REGISTER}: no line for the batch folder {name} (its draw time is needed for pool 2); "
                             f"give --register the pool's source corpus folder, the one corpus-batch writes "
                             f"{REGISTER} in")
        try:
            candidates, _ = read_candidates(corpus)
        except CorpusChanged as exc:
            raise ReportStop(f"{name}: {exc}") from None
        digests["candidates.jsonl"] = sha(read_bytes(corpus / "candidates.jsonl", f"{name}/candidates.jsonl"))
        cand = {c.paper_id: c for c in candidates}
        for pid, r in by_id.items():
            c = cand.get(pid)
            if c is None:
                raise ReportStop(f"{name}/candidates.jsonl has no candidate for a paper of papers.jsonl")
            added = tag_topics(c.title, c.abstract, info.added)
            topics_of[pid] = tuple(n for n in info.topics if n in set(topics_of[pid]) | set(added))

    # The run folder: its run record first.
    run_rec, run_bytes = read_json(run / "run.json", f"{run.name}/run.json")
    run_sha = run_rec.get("protocol_sha256") if isinstance(run_rec, dict) else None
    if not isinstance(run_sha, str):
        raise ReportStop(f"{run.name}/run.json cannot be read")
    if run_sha != info.sha256 and run_sha not in info.amends:
        raise ReportStop(f"{run.name}/run.json: the run was made under another protocol file "
                         f"({run_sha[:12]}), not this one or one it amends")
    digests["run.json"] = sha(run_bytes)
    unreadable_tables = 0
    if (run / "summary.json").exists():
        summ, summ_bytes = read_json(run / "summary.json", f"{run.name}/summary.json")
        un = summ.get("unreadable") if isinstance(summ, dict) else None
        if not isinstance(un, (dict, list)):
            raise ReportStop(f"{run.name}/summary.json cannot be read")
        unreadable_tables = len(un)
        digests["summary.json"] = sha(summ_bytes)

    out_dir = run / "outcomes"
    if not out_dir.is_dir():
        raise ReportStop(f"{run.name}/outcomes cannot be read")
    outcomes: dict[str, dict] = {}
    for p in sorted(out_dir.glob("*.json")):
        if p.name.startswith("."):
            continue
        d, raw = read_json(p, f"{run.name}/outcomes/{p.name}")
        pair = p.stem
        ok = (isinstance(d, dict) and isinstance(d.get("paper_id"), str) and isinstance(d.get("status"), str)
              and isinstance(d.get("flags"), list) and isinstance(d.get("held_flags"), list)
              and all(isinstance(f, dict) and isinstance(f.get("flag_id"), str) for f in d["flags"] + d["held_flags"]))
        if not ok:
            raise ReportStop(f"{run.name}/outcomes/{p.name} cannot be read")
        if d["paper_id"] not in by_id or not pair.startswith(d["paper_id"] + ".T"):
            raise ReportStop(f"{run.name}/outcomes/{p.name} is not a table of an accepted paper of {name}")
        outcomes[pair] = d
        digests[f"outcomes/{p.name}"] = sha(raw)

    held_now = sorted(p for p, d in outcomes.items() if d["status"] == "exception")
    if (run / "held_tables.json").exists() or held_now:       # an older run has none, and may have no held table
        held, held_bytes = read_json(run / "held_tables.json", f"{run.name}/held_tables.json")
        digests["held_tables.json"] = sha(held_bytes)
        if not isinstance(held, list) or not all(isinstance(e, dict) and isinstance(e.get("pair"), str) for e in held):
            raise ReportStop(f"{run.name}/held_tables.json cannot be read")
        if sorted(e["pair"] for e in held) != held_now:
            raise ReportStop(f"{run.name}/held_tables.json does not list the tables the outcome files hold")

    all_flags = [f["flag_id"] for d in outcomes.values() for f in d["flags"]]
    if len(set(all_flags)) != len(all_flags):
        raise ReportStop(f"{run.name}/outcomes repeats a flag id")
    records = _read_records(run, outcomes, digests)

    # The cut step's table index.
    unread: set[str] | None = None
    candidates_for_cut = [Path(tables_dir) / "cut.json"] if tables_dir else []
    for p in candidates_for_cut:
        if p.is_file():
            c, raw = read_json(p, f"{p.parent.name}/cut.json")
            ids_unread = c.get("papers_not_read") if isinstance(c, dict) else None
            if not isinstance(ids_unread, list) or not all(isinstance(i, str) for i in ids_unread):
                raise ReportStop(f"{p.parent.name}/cut.json cannot be read")
            unread = set(ids_unread)
            digests["cut.json"] = sha(raw)
            break
    if tables_dir and unread is None:
        raise ReportStop(f"{Path(tables_dir).name}/cut.json cannot be read")

    papers: list[PaperFact] = []
    for pid in sorted(by_id):
        mine = [d for d in outcomes.values() if d["paper_id"] == pid]
        facts = []
        for d in mine:
            for f in d["flags"]:
                rec = records.get(f["flag_id"])
                if rec is None:
                    facts.append(FlagFact(f["flag_id"], False))
                else:
                    ver, rr = rec.get("verification"), rec.get("reread")
                    facts.append(FlagFact(f["flag_id"], True, rec["tier"], rec["stopped_by"],
                                          rec.get("tier2_candidate", False), tuple(rec.get("loosened", ())),
                                          isinstance(ver, dict) and ver.get("correction_on_record") is True,
                                          rr.get("matches") if isinstance(rr, dict) and isinstance(rr.get("matches"), bool)
                                          else None))
        tested = sum(1 for d in mine if d["status"] in ("clean", "flags"))
        papers.append(PaperFact(pid, tested > 0, tested, sum(1 for d in mine if d["status"] == "exception"),
                                sum(len(d["held_flags"]) for d in mine),
                                None if unread is None else pid in unread, facts, topics_of[pid], part_of[pid]))
    unverified = sum(1 for p in papers for f in p.flags if not f.verified)
    stopped = meta.get("stopped")
    return BatchData(pool, name, papers, unverified == 0 and unreadable_tables == 0,
                     sum(len(p.flags) for p in papers), unverified, drawn_on,
                     stopped if isinstance(stopped, str) else None, unread is not None,
                     run_sha, unreadable_tables, digests)


def _read_records(run: Path, outcomes: dict[str, dict], digests: dict[str, str]) -> dict[str, dict]:
    """The verification records on disk, each checked against the outcome file it was made from."""
    folder = run / "verification"
    if not folder.is_dir():
        return {}
    flag_pair = {f["flag_id"]: (pair, d["paper_id"]) for pair, d in outcomes.items() for f in d["flags"]}
    out: dict[str, dict] = {}
    for p in sorted(folder.glob("*.json")):
        if p.name.startswith("."):
            continue
        where = f"{run.name}/verification/{p.name}"
        rec, raw = read_json(p, where)
        if (not isinstance(rec, dict) or rec.get("flag_id") != p.stem or rec.get("tier") not in (None, 1, 2)
                or isinstance(rec.get("tier"), bool) or rec.get("stopped_by") not in STOPPED_BY
                or not isinstance(rec.get("tier2_candidate", False), bool)
                or not isinstance(rec.get("loosened", []), list)
                or not all(isinstance(x, str) for x in rec.get("loosened", [])) or not isinstance(rec.get("pair"), str)
                or not isinstance(rec.get("outcome_sha256"), str)):
            raise ReportStop(f"{where} cannot be read")
        if p.stem not in flag_pair or flag_pair[p.stem][0] != rec["pair"]:
            raise ReportStop(f"{where} names a flag that is not in the outcome files")
        now = sha(read_bytes(run / "outcomes" / f"{rec['pair']}.json", f"{run.name}/outcomes/{rec['pair']}.json"))
        if now != rec["outcome_sha256"]:
            raise ReportStop(f"{where} differs from the outcome file it was made from (checksum)")
        out[p.stem] = rec
        digests[f"verification/{p.name}"] = sha(raw)
    return out

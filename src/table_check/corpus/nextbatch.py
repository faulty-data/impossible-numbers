"""A further batch of the drawn sample, after the pilot and any earlier batch (amendment 1.1, sections D and E).

It walks the recorded order from the paper after the last one tried, asks for each PDF under the pilot's rules and
stops at ``size`` accepted papers. A paper on a host that refuses scripted requests is recorded as ``hand_host``
and never requested: a batch has no hand downloads. The batch folder has the layout of a corpus folder, so the
steps after the download read it unchanged. All network access is in ``corpus/fetch.py``."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from table_check import batch
from table_check.batch import RunInProgress
from table_check.corpus import utc_stamp, write_json, write_jsonl
from table_check.corpus.download import download_one, request_url
from table_check.corpus.openalex import PARTS
from table_check.corpus.hand import hand_slots, host_of, load_hand_rules, on_hand_host
from table_check.corpus.run import (REFUSED_AFTER, _ACCEPTING, _CANDIDATE_FIELDS, _MARKER_FIELDS, _REFUSALS,
                                    _add_subfield, _licence_of, _pdf_screen_of, _pdf_text_reader, _read_json, _utc_now,
                                    check_drawn_sample, load_record)
from table_check.corpus.sample import BATCH_ONLY_POOLS, CorpusChanged
from table_check.llm.ledger import SAFE_ID

_NOT_TRIED = ("hand_pending", "hand_host")      # rows that are not a scripted try, so they do not set where the next batch starts


@dataclass
class BatchSummary:
    batch_size: int
    considered: int
    accepted: int
    requests: int
    stopped: str | None
    by_outcome: dict[str, int]
    first_rank: int | None
    last_rank: int | None
    passed_over_by_host: dict[str, dict[str, int]] = field(default_factory=dict)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _earlier(after_dirs, sample_sha: str, order, slots, hand, size, pool=None) -> tuple[list[str], set[str], int]:
    """Check each earlier folder; return (sha256 of each corpus.json, ids already tried, highest scripted rank)."""
    shas: list[str] = []
    seen: set[str] = set()
    top = 0
    for i, d in enumerate(after_dirs):
        d = Path(d)
        if not d.is_dir():
            raise FileNotFoundError("an --after folder")
        if i == 0 and pool:             # the second, third and fourth pools have no pilot download: nothing is consumed before rank 1
            if (d / "corpus.json").exists() or (d / "papers.jsonl").exists():
                raise CorpusChanged(f"the {BATCH_ONLY_POOLS[pool]}'s folder holds a download record; it is drawn in batches only")
            continue
        corpus = _read_json(d / "corpus.json", "corpus.json")
        try:
            papers = (d / "papers.jsonl").read_bytes()
            corpus_bytes = (d / "corpus.json").read_bytes()
        except OSError:
            raise CorpusChanged("papers.jsonl cannot be read") from None
        if corpus.get("papers_sha256") != _sha(papers):
            raise CorpusChanged("papers.jsonl differs from its checksum in corpus.json")
        if corpus.get("sample_sha256") != sample_sha:
            raise CorpusChanged("an --after folder was drawn from another sample")
        if i == 0:                      # the pilot: it has no earlier folder, and its [hand] note is the rules in force
            if corpus.get("after") is not None:
                raise CorpusChanged("the first --after folder must be the pilot; the --after folders are not a chain")
            if corpus.get("stopped") is not None:
                raise CorpusChanged("the pilot's download was stopped before it was finished")
            note = corpus.get("hand")
            if (not isinstance(note, dict) or note.get("hosts") != sorted(hand.hosts)
                    or note.get("papers") != hand.papers):
                raise CorpusChanged("the protocol's [hand] rules differ from the pilot's")
        else:
            if corpus.get("after") != shas:
                raise CorpusChanged("the --after folders are not a chain: a folder is left out or out of order")
            if corpus.get("batch_size") != size:
                raise CorpusChanged("an earlier batch was drawn with another batch size")
            if corpus.get("stopped") is not None:
                raise CorpusChanged("an earlier batch was left unfilled (stopped: " + str(corpus.get("stopped")) + ")")
        shas.append(_sha(corpus_bytes))
        try:
            rows = load_record(d)
        except (OSError, ValueError):
            raise CorpusChanged("papers.jsonl cannot be read") from None
        for r in rows:
            rank, pid = r["rank"], r["paper_id"]
            if isinstance(rank, bool) or not isinstance(rank, int) or not 1 <= rank <= len(order) or order[rank - 1] != pid:
                raise CorpusChanged("papers.jsonl does not follow the order of the sample")
            seen.add(pid)
            if r["outcome"] in _NOT_TRIED or pid in slots:
                continue
            top = max(top, rank)
    return shas, seen, top


_REGISTRY = "batches-drawn.jsonl"


def _registry(corpus: Path) -> list[dict]:
    """The batches drawn from this corpus folder, in order. The one file corpus-batch writes in it."""
    path = corpus / _REGISTRY
    if not path.exists():
        return []
    try:
        entries = [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]
        ok = (all(isinstance(e, dict) and set(e) == {"folder", "index", "at", "path"} and isinstance(e["folder"], str)
                  and isinstance(e["path"], str) for e in entries)
              and [e["index"] for e in entries] == list(range(1, len(entries) + 1))
              and len({e["path"] for e in entries}) == len(entries))
    except (OSError, ValueError):
        ok = False
    if not ok:
        raise CorpusChanged(f"{_REGISTRY} cannot be read")
    return entries


@contextlib.contextmanager
def _register_lock(corpus: Path):
    """An exclusive lock on the register, in a file of its own (not the download lock)."""
    con = sqlite3.connect(corpus / "batches-drawn.lock", timeout=0, isolation_level=None)
    try:
        con.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError:
        con.close()
        raise RunInProgress("another draw is using the register of batches") from None
    try:
        yield
    finally:
        con.close()


def _register(corpus: Path, out: Path, index: int, now) -> None:
    line = json.dumps({"folder": out.name, "index": index, "at": utc_stamp(now()), "path": str(out.resolve())}) + "\n"
    with open(corpus / _REGISTRY, "a", encoding="utf-8", newline="\n") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


def _copy_inputs(src: Path, dst: Path) -> None:
    """The files the later steps and corpus-verify read beside the record: copied once, never changed."""
    harvest = _read_json(src / "harvest.json", "harvest.json")
    names = ["sample.json", "harvest.json", "candidates.jsonl"]
    if (src / "us_screen.jsonl").is_file():
        names.append("us_screen.jsonl")
    requests = harvest.get("requests")
    if not isinstance(requests, list):
        raise CorpusChanged("harvest.json cannot be read")
    for r in requests:
        rel = r.get("file") if isinstance(r, dict) else None
        if not isinstance(rel, str) or Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise CorpusChanged("harvest.json cannot be read")
        names.append(rel)
    for rel in names:
        a, b = src / rel, dst / rel
        try:
            if b.exists():
                if b.read_bytes() != a.read_bytes():
                    raise CorpusChanged(f"{rel} in the batch folder differs from the corpus folder")
                continue
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(a, b)
        except OSError:
            raise CorpusChanged(f"{rel} cannot be copied") from None


def draw_batch(corpus_dir, batch_dir, after_dirs, size, protocol_path, record_path, fetcher, max_downloads,
               now=_utc_now) -> BatchSummary:
    after_dirs = list(after_dirs)
    if not after_dirs:
        raise ValueError("at least one --after folder is needed")
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise ValueError("size must be a whole number of at least 1")
    corpus, out = Path(corpus_dir), Path(batch_dir)
    def _overlap(a: Path, b: Path) -> bool:
        a, b = a.resolve(), b.resolve()
        return a == b or a in b.parents or b in a.parents
    if any(_overlap(out, Path(d)) for d in (corpus, *after_dirs)):
        raise ValueError("the batch folder must be a new folder, not the corpus folder or an --after folder")
    drawn = check_drawn_sample(corpus_dir, protocol_path, record_path, max_downloads)
    order, by_id, priority, metadata_screens = drawn.order, drawn.by_id, drawn.priority, drawn.metadata_screens
    hand = load_hand_rules(protocol_path)
    if hand is None:
        raise ValueError("the protocol has no [hand] table: a batch needs it to know which hosts to pass over")
    slots = frozenset(hand_slots(order, by_id, hand))
    after, seen, top = _earlier(after_dirs, _sha(drawn.sample_bytes), order, slots, hand, size, drawn.pool)
    reader = _pdf_text_reader()
    with _register_lock(corpus):          # read, checked and written as one step: two draws cannot take one index
        paths = [e["path"] for e in _registry(corpus)]
        here = str(out.resolve())
        expected = [str(corpus.resolve())] + (paths[:paths.index(here)] if here in paths else paths)
        if [str(Path(d).resolve()) for d in after_dirs] != expected:
            raise CorpusChanged("the --after folders are not the pilot and every batch in the registry before this "
                                "one, in the registry's order")
        if here not in paths:             # first draw of this folder: written down before any request is made
            _register(corpus, out, len(paths) + 1, now)
    out.mkdir(parents=True, exist_ok=True)
    lock = batch._take_lock(out)
    try:
        if (out / "corpus.json").exists():
            have = _read_json(out / "corpus.json", "corpus.json")
            if have.get("after") != after or have.get("batch_size") != size:
                raise CorpusChanged("this folder was drawn with other --after folders or another size")
        _copy_inputs(corpus, out)
        rows: list[dict] = []
        accepted = requests = 0
        refusals: dict[str, int] = {}          # refusals in a row, per host asked, in the order walked
        stopped = None
        pdf_screens: dict[str, int] | None = {} if priority is not None else None
        full = False
        for rank in range(top + 1, len(order) + 1):
            pid = order[rank - 1]
            if pid in seen:
                continue
            c = by_id.get(pid)
            if c is None or not SAFE_ID.fullmatch(pid):
                raise CorpusChanged("the sample names a paper that is not a candidate")
            mpath = out / "downloads" / f"{pid}.json"
            host = host_of(request_url(c.pdf_url))
            if on_hand_host(c, hand):
                marker = {"outcome": "hand_host"}
            elif mpath.exists():
                marker = _read_json(mpath, f"{pid}.json")
                if not isinstance(marker.get("outcome"), str) or marker.get("paper_id") != pid:
                    raise CorpusChanged(f"{pid}.json is not a download record")
                if marker["outcome"] == "ok":
                    try:
                        got = _sha((out / "pdf" / f"{pid}.pdf").read_bytes())
                    except OSError:
                        got = None
                    if got is None or got != marker.get("sha256"):
                        raise CorpusChanged(f"{pid}.pdf changed after it was downloaded")
                if host is not None:
                    refusals[host] = refusals.get(host, 0) + 1 if marker["outcome"] in _REFUSALS else 0
            elif host is not None and refusals.get(host, 0) >= REFUSED_AFTER:
                marker = {"outcome": "host_refused"}
            else:
                if requests >= max_downloads:
                    stopped = "limit"
                    break
                marker = download_one(c, fetcher, out, now)
                requests += 1
                if host is not None:
                    refusals[host] = refusals.get(host, 0) + 1 if marker["outcome"] in _REFUSALS else 0
            codes = finding = None
            if marker.get("outcome") == "ok":
                codes, finding = _licence_of(out, c)
                if priority is not None:
                    key = f"{metadata_screens[pid].cls}->{_pdf_screen_of(out, c, priority.terms)['class']}"
                    pdf_screens[key] = pdf_screens.get(key, 0) + 1
            ok = finding in _ACCEPTING
            accepted += ok
            row = {"rank": rank, "paper_id": pid}
            row.update({k: getattr(c, k) for k in _CANDIDATE_FIELDS})
            row.update({k: marker.get(k) for k in _MARKER_FIELDS})
            row.update(licence_pdf=codes, licence_finding=finding, accepted=ok)
            _add_subfield(row, c)
            rows.append(row)
            if accepted >= size:
                full = True
                break
        if not full and stopped is None:
            stopped = "exhausted"
        by_outcome: dict[str, int] = {}
        passed: dict[str, dict[str, int]] = {"hand_host": {}, "host_refused": {}}
        for r in rows:
            by_outcome[r["outcome"]] = by_outcome.get(r["outcome"], 0) + 1
            if r["outcome"] in passed:
                h = host_of(request_url(r["pdf_url"])) or "(no host)"
                passed[r["outcome"]][h] = passed[r["outcome"]].get(h, 0) + 1
        by_outcome = dict(sorted(by_outcome.items()))
        passed = {k: dict(sorted(v.items())) for k, v in passed.items()}
        first, last = (rows[0]["rank"], rows[-1]["rank"]) if rows else (None, None)
        write_jsonl(out / "papers.jsonl", rows)
        extra = {}
        if drawn.pool == "pool3":           # the third pool's batches count their rows and accepted papers by part
            extra = {"by_part": {"considered": {part: sum(1 for r in rows if r["part"] == part) for part in PARTS},
                                 "accepted": {part: sum(1 for r in rows if r["part"] == part and r["accepted"])
                                              for part in PARTS}}}
        write_json(out / "corpus.json", {
            "sample_sha256": _sha(drawn.sample_bytes), "sample_size": drawn.size,
            "considered": len(rows), "accepted": accepted, "by_outcome": by_outcome,
            "stopped": stopped, "papers_sha256": _sha((out / "papers.jsonl").read_bytes()),
            "pdf_text_reader": reader,
            "us_screen_pdf": dict(sorted(pdf_screens.items())) if pdf_screens is not None else None,
            "hand": None, "host_refused": passed["host_refused"],
            "batch_size": size, "first_rank": first, "last_rank": last, "after": after,
            "passed_over_by_host": passed, **extra, "updated_utc": utc_stamp(now())})
        return BatchSummary(size, len(rows), accepted, requests, stopped, by_outcome, first, last, passed)
    finally:
        lock.close()

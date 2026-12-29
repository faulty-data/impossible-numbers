"""Draw a pool's most-cited order (protocol 2.1, item 11).

    python -m cited_order draw --pool pool2 --seeded CORPUS/sample.json --after BATCH1 --after BATCH2

``--seeded`` is where the pool's registered order is: the sample.json of its corpus folder (pools 1 to 6) or the
kept list (pool 8). ``--after`` names every batch folder already drawn; their papers are left out. Pool 5 also
takes ``--part``.

The record has one place, so no option can lead to a second read: the folder cited-order beside the seeded file,
as order-POOL[-PART].json with counts-POOL[-PART].jsonl. While the record is there, the pool is not read again. A
counts file without a record is left over from an interrupted run and is replaced.

    python -m cited_order batch --pool pool2 --seeded CORPUS/sample.json --after BATCH1 BATCH2 --out NEW --size N

draws the next batch in the recorded order (pools 1 to 5; see batch.py)."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from table_check.corpus import utc_stamp, write_bytes_atomic
from table_check.corpus.fetch import make_fetcher
from table_check.corpus.rules import load_corpus_rules
from table_check.protocol import require_posted_protocol

from .batch import batch_medical, batch_pools_1_to_4
from .common import FOLDER, PROTOCOL, DrawError, _check_home, _check_part, _sha, _tried
from .counts import CountsError, normal_doi, read_counts
from .order import cited_order_groups

BY_WORK_ID = ("pool1", "pool2", "pool3", "pool4")
BY_DOI = ("pool5", "pool6")
POOLS = (*BY_WORK_ID, *BY_DOI, "pool8")          # pool 7 is a list of datasets with no drawn sample to read


def _sample(pool: str, seeded: Path, data: bytes):
    """(groups of ids, id to OpenAlex key) from a sample.json and, for a pool keyed by DOI, its candidates."""
    sample = json.loads(data)
    harvest = json.loads((seeded.parent / "harvest.json").read_text(encoding="utf-8"))
    named = harvest.get("pool") or "pool1"          # the first pool's harvest names no pool
    if named != pool:
        raise DrawError(f"the seeded file is of {named}, not {pool}")
    order = sample["order"]
    candidates = (seeded.parent / "candidates.jsonl").read_bytes()
    if not _sha(candidates) == sample["candidates_sha256"] == harvest.get("candidates_sha256"):
        raise DrawError("the sample, the harvest record and candidates.jsonl do not belong together")
    if pool in BY_WORK_ID:
        return [order], {p: p for p in order}
    dois = {}
    for line in candidates.decode("utf-8").split("\n"):
        if line.strip():
            row = json.loads(line)
            if row.get("doi"):
                dois[row["paper_id"]] = normal_doi(row["doi"])
    return [order], {p: dois[p] for p in order if p in dois}


def _kept_list(data: bytes, seeded: Path, protocol: Path):
    """Pool 8: the two groups of the kept list, in its rank order, keyed by DOI."""
    table = tomllib.loads(protocol.read_text(encoding="utf-8"))["pool8"]
    if seeded != (protocol.parent / table["kept_list"]).resolve():
        raise DrawError("--seeded must be the kept list where [pool8] names it, not a copy")
    if _sha(data) != table["kept_list_sha256"]:
        raise DrawError("the list is not the kept one: its checksum differs from [pool8]")
    lines = [line for line in data.decode("utf-8").split("\n") if line and not line.startswith("#")]
    rows = sorted(csv.DictReader(io.StringIO("\n".join(lines)), delimiter="\t"), key=lambda r: int(r["rank"]))
    if {r["group"] for r in rows} - {"top", "other"}:
        raise DrawError("the list has a group other than top and other")
    groups = [[normal_doi(r["doi"]) for r in rows if r["group"] == g] for g in ("top", "other")]
    return groups, {i: i for g in groups for i in g}


def draw(pool: str, seeded, after_dirs, *, fetcher, part=None, protocol=PROTOCOL,
         now=lambda: datetime.now(timezone.utc)) -> dict:
    """Read the counts once, write the counts file and the record of the order, and return the record."""
    if pool not in POOLS:
        raise DrawError("the pool must be one of " + ", ".join(POOLS))
    seeded = Path(seeded).resolve()
    name = pool if part is None else f"{pool}-{part}"
    home = seeded.parent / FOLDER
    record_path, counts_path = home / f"order-{name}.json", home / f"counts-{name}.jsonl"
    _check_part(pool, part, seeded)
    if record_path.exists():
        raise DrawError(f"{name} already has a record; counts are not read twice")
    if pool != "pool8":                                     # pool 8's place is fixed by the protocol file
        _check_home(seeded, name)
        register = seeded.parent / "batches-drawn.jsonl"
        if register.exists() and any(json.loads(x).get("state") == "drawing"
                                     for x in register.read_text(encoding="utf-8").split("\n") if x.strip()):
            raise DrawError("a batch folder of this pool is not finished; finish it before drawing the order")
    data = seeded.read_bytes()
    seeded_sha = _sha(data)
    groups, keys = _kept_list(data, seeded, Path(protocol)) if pool == "pool8" else _sample(pool, seeded, data)
    tried = _tried(after_dirs, seeded, pool, seeded_sha)
    gone = {i for t in tried for i in t["ids"]}
    groups = [[p for p in g if p not in gone] for g in groups]
    left = [p for g in groups for p in g]
    no_key = [p for p in left if p not in keys]
    home.mkdir(exist_ok=True)
    counts_tmp = home / f".tmp-{os.getpid()}-{counts_path.name}"
    record_tmp = home / f".tmp-{os.getpid()}-{record_path.name}"
    counts_tmp.unlink(missing_ok=True)
    try:
        read_utc = utc_stamp(now())
        by_key = read_counts([keys[p] for p in left if p in keys],
                             key_kind="openalex" if pool in BY_WORK_ID else "doi",
                             fetcher=fetcher, out_path=counts_tmp)
        counts = {p: by_key.get(keys[p]) for p in left if p in keys}
        with_count = sum(1 for n in counts.values() if n is not None)
        record = {
            "pool": pool,
            "part": part,
            "seeded_file": seeded.name,
            "seeded_sha256": seeded_sha,
            "counts_file": counts_path.name,
            "counts_sha256": _sha(counts_tmp.read_bytes()),
            "read_utc": read_utc,
            "papers": len(left),
            "group_sizes": [len(g) for g in groups],
            "with_count": with_count,
            "without_count": len(left) - with_count,
            "no_key": no_key,
            "no_key_note": "no DOI to ask OpenAlex with: not asked, and counted as 0",
            "excluded": tried,
            "order": cited_order_groups(groups, counts),
        }
        write_bytes_atomic(record_tmp, (json.dumps(record, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        if record_path.exists():                              # another run finished first
            raise DrawError(f"{name} already has a record; counts are not read twice")
        os.replace(counts_tmp, counts_path)
        os.replace(record_tmp, record_path)                   # last: only the record blocks a rerun
    finally:
        counts_tmp.unlink(missing_ok=True)
        record_tmp.unlink(missing_ok=True)
    return record


def _batch(args, make) -> int:
    """Exit codes as corpus-batch: 0 done; 2 refused; 4 request limit reached; 6 the order ran out."""
    try:
        if args.pool in ("pool6", "pool8"):
            raise DrawError(f"{args.pool} cannot be drawn this way yet: no batch draw exists for it")
        if args.size < 1 or args.max_downloads < 1:
            raise DrawError("--size and --max-downloads must be at least 1")
        if args.pool == "pool5":
            from medical_pool.batch import BATCH_SIZE

            if args.size != BATCH_SIZE:
                raise DrawError(f"--size must be {BATCH_SIZE}, the registered batch size of pool5")
            r = batch_medical(args.part, args.seeded, args.after, args.out, args.size, fetcher=make(),
                              max_downloads=args.max_downloads)
            stopped = r["stopped"]
            print(f"considered: {r['considered']}\naccepted: {r['accepted']} of {args.size}")
        else:
            require_posted_protocol(Path(args.protocol), Path(args.record))
            size = load_corpus_rules(Path(args.protocol)).sample_size
            if args.size != size:
                raise DrawError(f"--size must be the protocol's batch size, {size}, as corpus-batch draws it")
            summary = batch_pools_1_to_4(args.pool, args.seeded, args.after, args.out, args.size, args.protocol,
                                         args.record, make(), max_downloads=args.max_downloads, part=args.part)
            stopped = summary.stopped
            print(f"considered: {summary.considered}\naccepted: {summary.accepted} of {summary.batch_size}\n"
                  f"requests: {summary.requests}")
    except Exception as e:                     # every refusal of the checks reused here, shown as corpus-batch does
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if stopped:
        print(f"stopped: {stopped}")
    return {None: 0, "limit": 4, "exhausted": 6}[stopped]


def main(argv=None, make=make_fetcher) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="python -m cited_order")
    subs = ap.add_subparsers(dest="cmd", required=True)
    bat = subs.add_parser("batch", help="draw the next batch in a pool's cited order")
    bat.add_argument("--pool", required=True, choices=POOLS)
    bat.add_argument("--part", help="pool5 only")
    bat.add_argument("--seeded", required=True, help="the pool's sample.json")
    bat.add_argument("--after", nargs="+", action="extend", default=[], help="every batch folder already drawn, in order")
    bat.add_argument("--out", required=True, help="the new batch folder")
    bat.add_argument("--size", type=int, required=True)
    bat.add_argument("--max-downloads", type=int, required=True, help="stop after this many download requests")
    bat.add_argument("--protocol", default=str(PROTOCOL))
    bat.add_argument("--record", default=str(PROTOCOL.parent / "FROZEN.json"))
    cmd = subs.add_parser("draw", help="draw a pool's most-cited order")
    cmd.add_argument("--pool", required=True, choices=POOLS)
    cmd.add_argument("--part", help="pool5 only: the part the seeded file is of, such as part1")
    cmd.add_argument("--seeded", required=True, help="the pool's sample.json, or the posted list for pool8")
    cmd.add_argument("--after", nargs="+", action="extend", default=[], help="every batch folder already drawn")
    args = ap.parse_args(argv)
    if args.cmd == "batch":
        return _batch(args, make)
    try:
        r = draw(args.pool, args.seeded, args.after, part=args.part, fetcher=make())
    except (DrawError, CountsError, OSError, ValueError, KeyError) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(f"{r['pool']}: {r['papers']} papers in order, {r['with_count']} with a count, "
          f"{len(r['no_key'])} with no DOI, "
          f"{sum(len(t['ids']) for t in r['excluded'])} left out as already tried")
    print(f"counts sha256 {r['counts_sha256']}, read {r['read_utc']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

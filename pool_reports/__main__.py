"""python -m pool_reports OUT --protocol protocol/protocol.toml --record protocol/FROZEN.json
--batch POOL:CORPUS_DIR:RUN_DIR[:TABLES_DIR] [--batch ...] [--register FOLDER] [--compare POOL:ROW POOL:ROW]

Writes OUT/report.json and OUT/report.md. Reads only; makes no model call and no network request.

--register must point at the pool's source corpus folder, the one corpus-batch writes batches-drawn.jsonl in
(it is not beside the batch folder); it is read for pool 2 only. The fourth field of --batch is the cut step's
folder (the one holding cut.json)."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from .build import batch_summary, build_pool, compare
from .read import POOLS, ReportStop, read_batch, read_protocol, split_batch_spec
from .render import render_json, render_md


def make_report(protocol_path, record_path, batch_specs, registers=(), compares=()) -> dict:
    info = read_protocol(protocol_path, record_path)
    by_pool: dict[int, list] = {}
    digests = []
    for spec in batch_specs:
        pool, parts = split_batch_spec(spec)
        tables = parts[2] if len(parts) == 3 else None
        b = read_batch(pool, parts[0], parts[1], tables, registers, info)
        by_pool.setdefault(pool, []).append(b)
        digests.append([pool, len(by_pool[pool]), b.name, sorted(b.digests.items())])
    if not by_pool:
        raise ReportStop("at least one --batch is needed")
    pools = {p: build_pool(p, by_pool[p], info) for p in POOLS if p in by_pool}
    z = info.wilson_z
    inputs = hashlib.sha256(json.dumps([info.sha256, info.record_sha256, info.checker, digests,
                                        [list(c) for c in compares]],
                                       sort_keys=True).encode("utf-8")).hexdigest()
    tier_counts = {str(p): pd.rows[0]["tier1"] + pd.rows[0]["tier2"] for p, pd in pools.items()}
    return {
        "protocol": {"sha256": info.sha256, "checker": info.checker, "posted_on": info.posted_on, "wilson_z": z},
        "inputs_sha256": inputs,
        "pools": {str(p): {"batches": [batch_summary(b, i, info) for i, b in enumerate(pd.batches, start=1)],
                           "rows": pd.rows} for p, pd in pools.items()},
        "flags_with_a_tier": {"by_pool": tier_counts, "all_pools": sum(tier_counts.values())},
        "comparisons": [compare(a, b, pools, z) for a, b in compares],
    }


def write_report(out_dir, report: dict) -> None:
    out = Path(out_dir)
    js, md = out / "report.json", out / "report.md"
    if js.exists():
        try:
            have = json.loads(js.read_text(encoding="utf-8"))
            same = have["inputs_sha256"] == report["inputs_sha256"]
        except (OSError, ValueError, KeyError, TypeError):
            same = False
        if not same:
            raise ReportStop(f"{out.name}/report.json was made from other inputs; use another folder")
    elif md.exists():
        raise ReportStop(f"{out.name}/report.md exists without a report.json; use another folder")
    out.mkdir(parents=True, exist_ok=True)
    for path, text in ((js, render_json(report)), (md, render_md(report))):
        path.write_bytes(text.encode("utf-8"))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="pool_reports", description=" ".join(__doc__.split("\n\n")[1:2]),
                                 epilog=" ".join(__doc__.split("\n\n")[2:]),
                                 usage="python -m pool_reports OUT --protocol FILE --record FILE "
                                       "--batch POOL:CORPUS_DIR:RUN_DIR[:TABLES_DIR] [--batch ...] [--register FOLDER] "
                                       "[--compare POOL:ROW POOL:ROW]")
    ap.add_argument("out")
    ap.add_argument("--protocol", required=True)
    ap.add_argument("--record", required=True)
    ap.add_argument("--batch", action="append", default=[], metavar="POOL:CORPUS_DIR:RUN_DIR[:TABLES_DIR]",
                    help="a batch: its pool (1 to 4), its batch folder, its run folder, and (the fourth field) the "
                         "cut step's folder, the one holding cut.json, which tells papers not read")
    ap.add_argument("--register", action="append", default=[], metavar="FOLDER",
                    help="the pool's source corpus folder, where corpus-batch writes batches-drawn.jsonl (not the "
                         "batch folder); needed for pool 2, whose draw times come from it")
    ap.add_argument("--compare", action="append", nargs=2, default=[], metavar=("POOL:ROW_A", "POOL:ROW_B"),
                    help="two topic rows of one pool, or the two parts of pool 3")
    args = ap.parse_args(argv)
    try:
        report = make_report(args.protocol, args.record, args.batch, args.register, [tuple(c) for c in args.compare])
        write_report(args.out, report)
    except ReportStop as exc:
        print(f"pool_reports: {exc}", file=sys.stderr)
        return 2
    print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

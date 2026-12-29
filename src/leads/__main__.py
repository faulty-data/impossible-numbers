"""python -m leads scan OUT_DIR --pairs DIR [--pairs DIR ...] [--corpus DIR ...] [--protocol FILE]

Reads only the folders named; writes leads.json and leads.md into OUT_DIR. Calls no model."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from table_check.params import load_params

from .scan import corpus_verdicts, scan, write_report


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="leads")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("scan")
    s.add_argument("out_dir")
    s.add_argument("--pairs", action="append", required=True)
    s.add_argument("--corpus", action="append", default=[])
    s.add_argument("--protocol", default="protocol/protocol.toml")
    s.add_argument("--top", type=int, default=60)
    s.add_argument("--risk", default=None, help="JSON: paper id or DOI -> list of risk-list names")
    args = ap.parse_args(argv)
    params = load_params(Path(args.protocol))
    verdicts = corpus_verdicts([Path(c) for c in args.corpus]) if args.corpus else None
    result = scan([Path(p) for p in args.pairs], params, verdicts,
                  progress=lambda m: print(m, file=sys.stderr),
                  risk=json.loads(Path(args.risk).read_text(encoding="utf-8")) if args.risk else None)
    write_report(result, Path(args.out_dir), args.top)
    c = result["counts"]
    print(f"papers {c['papers']}; tables {c['tables_by_status']}; leads {c['leads_by_family']}; "
          f"priority {c['priority']}; unreadable pairs {c['unreadable_pairs']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

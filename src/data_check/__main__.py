"""The Data Check command. `python -m data_check calibrate` runs the measure on made-up files (task D6)."""
from __future__ import annotations

import argparse
import json
import sys
import time


def _whole(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m data_check")
    sub = parser.add_subparsers(dest="command")
    c = sub.add_parser("calibrate", help="measure Data Check on made-up files; exit 0 when gate D1 passes")
    c.add_argument("--per-family", type=_whole, default=100)
    c.add_argument("--seed", default="1")
    c.add_argument("--json", dest="json_path")
    c.add_argument("--keep")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    if args.command != "calibrate":
        parser.print_usage(sys.stderr)
        return 2
    from .calibrate import calibrate, report_dict, report_text
    start = time.monotonic()
    report = calibrate(args.per_family, args.seed, keep=args.keep)
    sys.stdout.write(report_text(report))
    sys.stdout.write(f"Took {time.monotonic() - start:.0f} seconds\n")
    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8") as fh:
            json.dump(report_dict(report), fh, indent=1)
            fh.write("\n")
    return 0 if report.gate else 1


if __name__ == "__main__":
    sys.exit(main())

"""The Data Check command.

    python -m data_check check data.xlsx [more ...]   run every rule on each file and print what it found
    python -m data_check check data.csv --all         also what was set aside, excused or below the bar, and why
                                                      things were left out
    python -m data_check check data.csv --json        one JSON object per file
    python -m data_check calibrate                    measure on made-up files (task D6)
"""
from __future__ import annotations

import argparse
import errno
import json
import os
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


def _drop_output() -> None:
    """Point standard output at nothing, so that closing it at exit raises nothing."""
    try:
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, sys.stdout.fileno())
        os.close(nowhere)
    except (OSError, ValueError, AttributeError):  # standard output has no file descriptor
        pass


def _check(args) -> int:
    """Check each file on its own. Exit 2 when a file could not be read; 1, silently, on a closed pipe."""
    from .report import json_line, read_report, text_lines
    code = 0
    try:
        for name in args.files:
            report = read_report(name)
            if not report["read"]:
                code = 2
            if args.json:
                sys.stdout.write(json_line(report))
            elif report["read"]:
                sys.stdout.write("".join(line + "\n" for line in text_lines(report, args.all)))
            else:
                sys.stdout.flush()
                sys.stderr.write(f"{report['file']}: could not be read ({report['reason']})\n")
            sys.stdout.flush()
    except OSError as e:
        _drop_output()
        if isinstance(e, BrokenPipeError) or e.errno == errno.EINVAL:  # Windows reports a closed pipe as EINVAL
            return 1
        sys.stderr.write(f"the output could not be written ({e.strerror or type(e).__name__})\n")
        return 2
    return code


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m data_check")
    sub = parser.add_subparsers(dest="command")
    k = sub.add_parser("check", help="check data files, each on its own; exit 2 when a file could not be read")
    k.add_argument("files", nargs="+", metavar="FILE", help="an .xlsx, .csv, .tsv or .dta file")
    k.add_argument("--all", action="store_true",
                   help="also print what was set aside, excused or below the bar, and counts of what was left out")
    k.add_argument("--json", action="store_true", help="one JSON object per file, with everything --all prints")
    c = sub.add_parser("calibrate", help="measure Data Check on made-up files; exit 0 when gate D1 passes")
    c.add_argument("--per-family", type=_whole, default=100)
    c.add_argument("--seed", default="1")
    c.add_argument("--json", dest="json_path")
    c.add_argument("--keep")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    if args.command == "check":
        return _check(args)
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

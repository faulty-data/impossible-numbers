"""Run every screen on one or more JATS XML files.

    python -m jats_screens paper.xml [more.xml ...] [--json]

Screens: printed t or z against the printed p (TP); a printed 95% interval against the printed p, and a ratio
outside its own interval (CI); means, SDs and group sizes against the printed p (D) and counts against it (X);
values no whole number of people can give (C, G, S); identical rows of numbers in two tables (DUP).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

from . import ci_jats, diff_jats, dup_jats, pv_jats, tp_jats

ROW_SCREENS = (("t or z against p", tp_jats.check_table), ("interval against p", ci_jats.check_table),
               ("means or counts against p", diff_jats.check_table))


def _root(path: str):
    data = re.sub(rb"<!DOCTYPE[^>]*>", b"", open(path, "rb").read())
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return ET.fromstring(re.sub(rb"&(?!amp;|lt;|gt;|quot;|apos;|#)\w+;", b" ", data))


def scan(path: str) -> tuple[list[dict], int]:
    """Every flag of every screen on one file, and the number of rows the row screens tested."""
    root = _root(path)
    flags: list[dict] = []
    tested = 0
    for wrap in root.iter():
        if pv_jats.local(wrap.tag) != "table-wrap":
            continue
        for _, check in ROW_SCREENS:
            found, n = check(wrap)
            tested += n
            flags.extend(found)
        found, _ = pv_jats.check_table(wrap)
        flags.extend(found)
    flags.extend(dup_jats.scan_file(path))
    for f in flags:
        f["file"] = os.path.basename(path)
    return flags, tested


def _line(f: dict) -> str:
    where = f"{f['file']}, {f.get('table') or f.get('t1', '')}"
    if f["check"] == "DUP":
        return f"DUP  {where} and {f['t2']}: {f['shared']} rows of numbers are identical"
    row = f.get("row", "")
    if f["check"] == "TP":
        return f"TP   {where}, row '{row}': t or z {f['t']} with p {f['p']} ({f['dir']})"
    if f["check"] == "CI":
        return (f"CI   {where}, row '{row}': estimate {f['est']} ({f['lo']} to {f['hi']}) with p {f['p'] or 'n/a'} "
                f"({f['dir']})")
    if f["check"] in ("D", "X"):
        return f"{f['check']}    {where}, row '{row}': printed p {f.get('p')} ({f.get('dir')})"
    if f["check"] == "C":
        m = re.match(r"\s*(\d+)\s*[\(\[]\s*(\d+(?:\.\d+)?)", str(f.get("cell", "")))
        if m:
            k, pct = m.group(1), m.group(2)
            return (f"C    {where}, row '{row}': cell {k} ({pct}): no group size from {k} to {f.get('dmax')} "
                    f"gives {pct}% for a count of {k} (nearest heading says n = {f.get('n')})")
    return f"{f['check']}    {where}, row '{row}': cell {f.get('cell')} with n = {f.get('n')}"


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="python -m jats_screens", description=__doc__.split("\n")[0])
    ap.add_argument("xml", nargs="+")
    ap.add_argument("--json", action="store_true", help="print one JSON object per flag")
    args = ap.parse_args(argv)
    total = bad = 0
    for path in args.xml:
        try:
            flags, tested = scan(path)
        except (OSError, ET.ParseError) as exc:
            bad += 1
            print(f"{path}: could not be read ({type(exc).__name__})", file=sys.stderr)
            continue
        total += len(flags)
        for f in flags:
            print(json.dumps(f, ensure_ascii=False, default=str) if args.json else _line(f))
        if not args.json:
            print(f"{os.path.basename(path)}: {len(flags)} flag(s); {tested} rows tested by the row screens")
    if not args.json and total:
        print("A flag is a reason to read the page. Check each one against the paper before saying anything.")
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

"""The Text Check command.

    python -m text_check synth --seed 41 --out items.jsonl     made-up sentences with known answers
    python -m text_check calibrate --seed 73                   measure on them; exit 0 when the gate holds
    python -m text_check scan paper.xml                        read one JATS XML file and print every result
    python -m text_check fingerprint                           the fingerprint of the text_check code
    python -m text_check freeze                                pin the code in the protocol and freeze it
    python -m text_check record-posting --url https://...      record where the frozen protocol was posted
    python -m text_check run XML_FOLDER OUT_FOLDER             the folder run (needs a frozen, posted record)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

DEFAULT_PROTOCOL = "protocol/text_check.toml"
DEFAULT_RECORD = "protocol/text_check.FROZEN.json"


def _whole(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a whole number") from None
    if value < 0:
        raise argparse.ArgumentTypeError("must not be negative")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m text_check")
    sub = parser.add_subparsers(dest="command")
    s = sub.add_parser("synth", help="write made-up sentences with known answers as JSON lines")
    s.add_argument("--seed", type=int, default=41)
    s.add_argument("--honest", type=_whole, default=5000)
    s.add_argument("--planted", type=_whole, default=1000)
    s.add_argument("--out", help="file to write (default: standard output)")
    c = sub.add_parser("calibrate", help="measure Text Check on made-up sentences; exit 0 when the gate holds")
    c.add_argument("--seed", type=int, default=41)
    c.add_argument("--honest", type=_whole, default=5000)
    c.add_argument("--planted", type=_whole, default=1000)
    c.add_argument("--show", type=_whole, default=10, help="how many failing items to print")
    sc = sub.add_parser("scan", help="read one JATS XML file and print every result, one JSON line each")
    sc.add_argument("xml")
    sub.add_parser("fingerprint", help="print the fingerprint of the text_check code")
    fr = sub.add_parser("freeze", help="write the code fingerprint into the protocol file and freeze it")
    fr.add_argument("--protocol", default=DEFAULT_PROTOCOL)
    fr.add_argument("--record", default=DEFAULT_RECORD)
    rp = sub.add_parser("record-posting", help="record the public posting of the frozen protocol")
    rp.add_argument("--url", required=True)
    rp.add_argument("--record", default=DEFAULT_RECORD)
    ru = sub.add_parser("run", help="read every JATS file in a folder under the frozen, posted record")
    ru.add_argument("xml_dir")
    ru.add_argument("out_dir")
    ru.add_argument("--protocol", default=DEFAULT_PROTOCOL)
    ru.add_argument("--record", default=DEFAULT_RECORD)
    ru.add_argument("--calibration-only", action="store_true",
                    help="papers that are not real findings (no posting needed); never for the registered run")
    ru.add_argument("--workers", type=_whole, default=os.cpu_count() or 1,
                    help="processes that read files at once (default: one per processor)")
    return parser


def _synth(args) -> int:
    from .synth import make_items
    items = make_items(args.seed, args.honest, args.planted)
    lines = "".join(json.dumps(asdict(i), ensure_ascii=False) + "\n" for i in items)
    if args.out:
        Path(args.out).write_text(lines, encoding="utf-8")
    else:
        sys.stdout.write(lines)
    return 0


def _calibrate(args) -> int:
    from .calibrate import failures, gate, measure
    from .synth import make_items
    items = make_items(args.seed, args.honest, args.planted)
    m = measure(items)
    sys.stdout.write(json.dumps(m, indent=1) + "\n")
    ok = gate(m)
    sys.stdout.write(f"seed {args.seed}: gate {'holds' if ok else 'FAILS'}\n")
    if not ok:
        for truth, status, sentence in failures(items)[: args.show]:
            sys.stdout.write(f"  {truth} read as {status}: {sentence}\n")
    return 0 if ok else 1


def _scan(args) -> int:
    from .jats import read_paper, results
    from .recompute import classify
    try:
        paper = read_paper(Path(args.xml).read_bytes())
    except OSError as e:
        sys.stderr.write(f"{args.xml}: could not be read ({e})\n")
        return 2
    except Exception as e:      # not XML, or not a JATS paper
        sys.stderr.write(f"{args.xml}: not a JATS XML file ({type(e).__name__})\n")
        return 2
    for r in results(paper):
        v = classify(r, paper.one_tailed)
        sys.stdout.write(json.dumps({"doi": paper.doi, "section": r.section, "in_abstract": r.in_abstract,
                                     "text": r.text, "status": v.status, "reason": v.reason,
                                     "computed": v.computed, "tails_used": v.tails_used,
                                     "sentence_out": v.sentence_out}, ensure_ascii=False) + "\n")
    return 0


def _fingerprint(args) -> int:
    from .run import code_fingerprint
    sys.stdout.write(code_fingerprint() + "\n")
    return 0


def _freeze(args) -> int:
    from .run import freeze
    try:
        rec = freeze(Path(args.protocol), Path(args.record), date.today())
    except ValueError as exc:
        sys.stderr.write(f"not frozen: {exc}\n")
        return 1
    sys.stdout.write(f"frozen {rec.protocol_path} sha256 {rec.sha256} on {rec.frozen_on}\n")
    return 0


def _record_posting(args) -> int:
    from table_check.protocol import record_public_posting
    try:
        rec = record_public_posting(Path(args.record), args.url, date.today())
    except (ValueError, OSError) as exc:
        sys.stderr.write(f"not recorded: {exc}\n")
        return 1
    sys.stdout.write(f"posting recorded: {rec.public_url} on {rec.posted_on}\n")
    return 0


def _run(args) -> int:
    from .run import run_folder

    def progress(n, total):
        if n % 1000 == 0 or n == total:
            sys.stderr.write(f"{n} of {total} files\n")

    summary = run_folder(Path(args.xml_dir), Path(args.out_dir), Path(args.protocol), Path(args.record),
                         real_papers=not args.calibration_only, progress=progress,
                         workers=max(1, args.workers))
    sys.stdout.write(json.dumps({k: v for k, v in summary.items() if k != "unreadable_files"}, indent=1) + "\n")
    return 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    handlers = {"synth": _synth, "calibrate": _calibrate, "scan": _scan, "fingerprint": _fingerprint,
                "freeze": _freeze, "record-posting": _record_posting, "run": _run}
    if args.command not in handlers:
        parser.print_usage(sys.stderr)
        return 2
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())

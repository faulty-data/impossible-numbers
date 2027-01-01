"""The Wording Check command.

    python -m wording_check paper.xml            read one JATS XML or .txt file, one JSON line per unclear_wording
                                                 or no_match result
    python -m wording_check paper.txt --text     the same, one plain line per result
    python -m wording_check paper.txt --all      also the clear and not_tested results
    python -m wording_check calibrate --seed 41  measure on made-up sentences; exit 0 when the gate holds
"""
from __future__ import annotations

import argparse
import errno
import json
import os
import re
import sys
from pathlib import Path

from .calibrate import gate, make_sentences, measure
from .rule import check_text


def _paragraphs(path: Path) -> list[tuple[str, str]]:
    """(section, paragraph) pairs. In a .txt file a blank line ends a paragraph."""
    if path.suffix.lower() == ".txt":
        return [("", p) for p in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")) if p.strip()]
    from text_check.jats import paper_text
    paper = paper_text(path.read_bytes())
    return [("abstract", p) for p in paper.abstract.split("\n") if p.strip()] + list(paper.body)


def _span(ends: list[float]) -> str:
    return f"{ends[0]}% to {ends[1]}%"


def _text_line(r: dict) -> str:
    out = f"{r['status']} ({r['reason']})"
    if "c" in r:
        out += f": {r['a']}% and {r['b']}%, stated change {r['c']}{'%' if r['c_unit'] == '%' else ' points'}"
    if "gap" in r:
        out += (f"; gap {r['gap']} points; relative change {_span(r['relative_to_a'])} of {r['a']}%"
                f" or {_span(r['relative_to_b'])} of {r['b']}%")
    if r.get("says_relative"):
        out += '; the sentence says "relative"'
    return f"{out} | {r['sentence']}"


SHOWN = ("unclear_wording", "no_match")     # --all adds the rest


def _check(args) -> int:
    try:
        paragraphs = _paragraphs(Path(args.file))
    except OSError as e:
        sys.stderr.write(f"{args.file}: could not be read ({e.strerror or type(e).__name__})\n")
        return 2
    except UnicodeDecodeError:
        sys.stderr.write(f"{args.file}: not a UTF-8 text file\n")
        return 2
    except Exception as e:      # not XML, or not a JATS paper
        sys.stderr.write(f"{args.file}: not a JATS XML file ({type(e).__name__})\n")
        return 2
    for section, paragraph in paragraphs:
        for r in check_text(paragraph):
            if not args.all and r["status"] not in SHOWN:
                continue
            line = _text_line(r) if args.text else json.dumps({"section": section, **r}, ensure_ascii=False)
            sys.stdout.write(line + "\n")
    return 0


def _calibrate(args) -> int:
    clear, planted = map(measure, make_sentences(args.seed))
    ok = gate(clear, planted)
    n, found = sum(planted.values()), planted["unclear_wording"]
    sys.stdout.write(f"seed {args.seed}: {clear['unclear_wording']} unclear_wording among {sum(clear.values())} clear "
                     f"sentences ({clear['clear']} read as clear, {clear['not_tested']} not tested); {found} of {n} planted found "
                     f"({100 * found / n:.1f}%); gate {'holds' if ok else 'FAILS'}\n")
    return 0 if ok else 1


def _drop_output() -> None:
    """Point standard output at nothing, so that closing it at exit raises nothing."""
    try:
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, sys.stdout.fileno())
        os.close(nowhere)
    except (OSError, ValueError, AttributeError):      # standard output has no file descriptor
        pass


def _run(command, args) -> int:
    """Run a command. Exit 1, silently, when the reader of the output has gone (as with ``| head``)."""
    try:
        code = command(args)
        sys.stdout.flush()
        return code
    except OSError as e:
        _drop_output()
        if isinstance(e, BrokenPipeError) or e.errno == errno.EINVAL:     # Windows reports a closed pipe as EINVAL
            return 1
        sys.stderr.write(f"the output could not be written ({e.strerror or type(e).__name__})\n")
        return 2


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["calibrate"]:
        parser = argparse.ArgumentParser(prog="python -m wording_check calibrate")
        parser.add_argument("--seed", type=int, default=41)
        argv, command = argv[1:], _calibrate
    else:
        parser = argparse.ArgumentParser(prog="python -m wording_check",
                                         epilog="python -m wording_check calibrate [--seed N] measures the rule on "
                                                "made-up sentences; exit 0 when the gate holds")
        parser.add_argument("file", help="a JATS .xml file or a .txt file")
        parser.add_argument("--text", action="store_true", help="one plain line per result instead of JSON")
        parser.add_argument("--all", action="store_true", help="also print the clear and not_tested results")
        command = _check
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    return _run(command, args)


if __name__ == "__main__":
    sys.exit(main())

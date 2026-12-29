"""The runner: steps A, B, C and F on one lead file, and E when asked. It writes only the status entries of the
steps that ran, and claim_results, what B and C found for each claim.

python3 -m lead_tools.steps <lead.json> --xml <xml> [--pdf-text <txt>] [--notices] [--now ISO]
"""
from __future__ import annotations

import argparse
import copy
import importlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from lead_tools.main_claim import check_main_claim
from lead_tools.notices import check_notices, http_fetch
from lead_tools.rules import RATIO_COUNTS
from lead_tools.schema import claims_checksum, validate_lead
from lead_tools.sources import check_sources, xml_text

REPOSITORY = Path(__file__).resolve().parents[1]

NO_LIBRARY = "not run: rule library not installed"


class Refused(ValueError):
    """Nothing was written."""


def _library(name: str, attribute: str):
    """A function of the rule library, or None when the library is not there."""
    try:
        return getattr(importlib.import_module(f"lead_tools.{name}"), attribute)
    except ImportError:
        return None


_UNTRIED = {"answer": "not tried", "blocking": [], "would_fit_if": [], "not_tried_by_code": []}


def _recomputed(answers: list) -> str:
    """A claim that fits is a fault in the lead file, which a person must look at: it keeps the gate open."""
    stand, fit, cannot = (answers.count(a) for a in ("stands", "fits", "cannot tell"))
    if stand and not fit:
        return f"stands: {stand} of {len(answers)} claims; cannot tell: {cannot}"
    return f"mixed: {stand} stand, {fit} fit, {cannot} cannot tell"


def run_steps(lead: dict, *, xml: str, pdf_text: str | None, now: datetime, notices: bool = False,
              fetch=http_fetch, check=None, innocent=None) -> tuple[dict, list[str]]:
    """A copy of the lead with the new status entries and claim_results, and one line a step. check and innocent stand
    in for rules.check and innocent.claim_result; by default those are imported. The XML goes to the one rule that needs
    the paper's own table."""
    problems = validate_lead(lead)
    if problems:
        raise Refused("the lead file is not valid: " + "; ".join(problems))
    out, lines = copy.deepcopy(lead), []
    at = now.astimezone(timezone.utc).isoformat(timespec="seconds")

    def record(step: str, result: str) -> None:
        out["status"][step] = {"result": result, "at": at, "by": "code"}
        lines.append(f"{step}: {result}")

    if pdf_text is None:
        lines.append("sources: not run: no PDF text")
    else:
        record("sources", check_sources(lead, xml_text(xml), pdf_text)["result"])

    def table(claim: dict) -> dict:
        return {"xml": xml} if claim["rule"] == RATIO_COUNTS else {}

    out.pop("claim_results", None)          # those of an earlier run say nothing about this one
    out.pop("claims_sha256", None)
    standing = None
    check = check or _library("rules", "check")
    innocent = innocent or _library("innocent", "claim_result")
    if check is None:
        lines.append(f"recompute: {NO_LIBRARY}")
    else:
        found = [check(c["rule"], c["inputs"], c["quotes"], **table(c)) for c in copy.deepcopy(lead["claims"])]
        standing = [i for i, result in enumerate(found) if result.answer == "stands"]
        record("recompute", _recomputed([result.answer for result in found]))

    if check is None or innocent is None:
        lines.append(f"innocent: {NO_LIBRARY}")
    else:
        tried = [innocent(copy.deepcopy(claim), **table(claim)) if i in standing else dict(_UNTRIED)
                 for i, claim in enumerate(lead["claims"])]
        record("innocent", _library("innocent", "summary")(tried))
        out["claim_results"] = [
            {"recompute": result.answer, "why": result.why, "innocent": reading["answer"],
             **{key: reading[key] for key in ("blocking", "would_fit_if", "not_tried_by_code")}}
            for result, reading in zip(found, tried)]
        out["claims_sha256"] = claims_checksum(lead["claims"])

    record("main_claim", check_main_claim(out, xml, standing)["result"])

    if notices:
        record("notices", check_notices(lead["paper"]["doi"], fetch, now)["result"])
    else:
        lines.append("notices: not run: --notices not given")

    problems = validate_lead(out)
    if problems:
        raise Refused("the lead file would not be valid: " + "; ".join(problems))
    return out, lines


def _write(path: Path, lead: dict) -> None:
    """Replace the file in one move, so that a failure leaves the old one."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write(json.dumps(lead, indent=2, ensure_ascii=False) + "\n")
        os.chmod(temporary, path.stat().st_mode & 0o777)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _time(text: str) -> datetime:
    """An ISO time; one with no offset is taken as UTC."""
    when = datetime.fromisoformat(text)
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python3 -m lead_tools.steps", description="Run the code steps on a lead.")
    parser.add_argument("lead")
    parser.add_argument("--xml", required=True, help="the paper's JATS XML")
    parser.add_argument("--pdf-text", help="the text layer of the publisher PDF; without it step A is not run")
    parser.add_argument("--notices", action="store_true", help="also ask Crossref and OpenAlex (uses the network)")
    parser.add_argument("--now", type=_time, help="the time to record; the default is now in UTC")
    args = parser.parse_args(argv)

    def read(name):
        return Path(name).read_text(encoding="utf-8-sig", errors="replace")

    try:
        path = Path(args.lead).resolve()
        if path.is_relative_to(REPOSITORY):
            raise Refused("a lead file names a paper, so it is never written into this repository")
        lead = json.loads(path.read_text(encoding="utf-8-sig"))
        out, lines = run_steps(lead, xml=read(args.xml), pdf_text=read(args.pdf_text) if args.pdf_text else None,
                               now=args.now or datetime.now(timezone.utc), notices=args.notices)
        _write(path, out)
    except (OSError, ValueError, RecursionError) as e:       # Refused is a ValueError
        print(f"nothing written: {e}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())

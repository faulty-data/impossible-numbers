"""The folder run (task 6): every JATS file in a folder, under a frozen record.

``run_folder`` refuses to start (``SystemExit``) when the record is missing, when the protocol file or the
``text_check`` code differs from what the record pins, or, for real papers, when the record has no public posting.
It writes three files and nothing else, none of which holds an absolute path:

- ``results.jsonl``: one line per result read;
- ``flags.jsonl``: the gross results only, with the sentence that reports each and the checksum of its file;
- ``summary.json``: counts by status and reason, papers read, papers with no result, papers that could not be read.
"""
from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import replace
from datetime import date
from pathlib import Path

from table_check.fingerprint import fingerprint_of
from table_check.protocol import (ProtocolNotFrozen, ProtocolNotPosted, freeze_protocol, require_frozen_protocol,
                                  require_posted_protocol)

from .extract import extract
from .jats import paper_text
from .recompute import REASONS, STATUSES, classify, is_adjusted

ALPHA = 0.05
PACKAGE_DIR = Path(__file__).resolve().parent
OUTPUT_NAMES = ("results.jsonl", "flags.jsonl", "summary.json")
XML_SUFFIXES = (".xml", ".nxml")


def code_fingerprint() -> str:
    return fingerprint_of(PACKAGE_DIR)


def load_settings(protocol_path: Path) -> dict:
    try:
        table = tomllib.loads(Path(protocol_path).read_text(encoding="utf-8")).get("text_check")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"the Text Check protocol cannot be read: {exc}") from None
    if not isinstance(table, dict):
        raise ValueError("the protocol has no [text_check] table")
    alpha, window = table.get("alpha"), table.get("pairing_window")
    adjust, one_tailed = table.get("adjust_words"), table.get("one_tailed_words")
    if not isinstance(alpha, float) or not 0 < alpha < 1:
        raise ValueError("text_check.alpha must be a number between 0 and 1")
    if not isinstance(window, int) or window < 0:
        raise ValueError("text_check.pairing_window must be a whole number")
    for name, words in (("adjust_words", adjust), ("one_tailed_words", one_tailed)):
        if not isinstance(words, list) or not words or not all(isinstance(w, str) and w for w in words):
            raise ValueError(f"text_check.{name} must be a list of words")
    patterns = table.get("adjust_patterns")
    if not isinstance(patterns, list) or not all(isinstance(x, str) and x for x in patterns):
        raise ValueError("text_check.adjust_patterns must be a list of patterns")
    return {"alpha": alpha, "pairing_window": window, "adjust_words": tuple(w.lower() for w in adjust),
            "adjust_patterns": tuple(patterns),
            "one_tailed_words": tuple(w.lower() for w in one_tailed),
            "code_fingerprint": table.get("code_fingerprint") or ""}


_FINGERPRINT_LINE = re.compile(r'^code_fingerprint\s*=.*$', re.M)


def freeze(protocol_path: Path, record_path: Path, today: date):
    """Write the current code's fingerprint into the protocol file, then freeze it (a record holding its checksum)."""
    protocol_path, record_path = Path(protocol_path), Path(record_path)
    if record_path.exists():
        raise ValueError("a frozen record already exists; a new protocol version is a new file")
    load_settings(protocol_path)
    text = protocol_path.read_text(encoding="utf-8")
    line = f'code_fingerprint = "{code_fingerprint()}"'
    text = _FINGERPRINT_LINE.sub(line, text, count=1) if _FINGERPRINT_LINE.search(text) else \
        text.rstrip("\n") + "\n" + line + "\n"
    protocol_path.write_text(text, encoding="utf-8")
    return freeze_protocol(protocol_path, record_path, today)


def _gate(protocol_path: Path, record_path: Path, real_papers: bool) -> tuple[dict, object]:
    try:
        if real_papers:
            fp = require_posted_protocol(protocol_path, record_path)
        else:
            fp = require_frozen_protocol(protocol_path, record_path)
    except ProtocolNotPosted as exc:
        raise SystemExit(f"Text Check will not read real papers: {exc}; record the posting first") from None
    except ProtocolNotFrozen as exc:
        raise SystemExit(f"Text Check will not run: {exc}") from None
    except (OSError, ValueError, TypeError) as exc:
        raise SystemExit(f"Text Check will not run: the record cannot be read ({exc})") from None
    try:
        settings = load_settings(protocol_path)
    except ValueError as exc:
        raise SystemExit(f"Text Check will not run: {exc}") from None
    if not settings["code_fingerprint"]:
        raise SystemExit("Text Check will not run: the protocol does not pin the text_check code")
    if fingerprint_of(PACKAGE_DIR) != settings["code_fingerprint"]:
        raise SystemExit("Text Check will not run: the text_check code differs from its frozen record")
    return settings, fp


def _results(paper, window: int):
    """As ``jats.results``, with the pairing window the protocol sets."""
    out = []
    for par in paper.abstract.split("\n"):
        if par.strip():
            out.extend(replace(r, in_abstract=True) for r in extract(par, "abstract", window))
    keys = {(r.kind, r.df1, r.df2, r.stat, r.p_op, r.p_value) for r in out}
    for title, par in paper.body:
        for r in extract(par, title, window):
            key = (r.kind, r.df1, r.df2, r.stat, r.p_op, r.p_value)
            out.append(replace(r, in_abstract=True) if key in keys else r)
    return out


def xml_files(xml_dir: Path) -> list[Path]:
    xml_dir = Path(xml_dir)
    return sorted((p for p in xml_dir.rglob("*") if p.is_file() and p.suffix.lower() in XML_SUFFIXES),
                  key=lambda p: p.relative_to(xml_dir).as_posix())


def _read_one(job: tuple[str, str, dict]) -> tuple:
    """Read one file: ``("unreadable", rel)`` or ``("read", rel, one_tailed, [line, ...], [flag, ...])``."""
    path, rel, settings = job
    data = Path(path).read_bytes()
    try:
        paper = paper_text(data, settings["one_tailed_words"])
    except (ValueError, RecursionError):
        return ("unreadable", rel)
    sha = hashlib.sha256(data).hexdigest()
    whole = paper.abstract + "\n" + "\n".join(t for _, t in paper.body)
    # For the confirming step only: an adjustment named anywhere in the paper (it never changes a status).
    paper_adjustment = is_adjusted(whole, settings["adjust_words"], settings["adjust_patterns"])
    lines, flags = [], []
    for r in _results(paper, settings["pairing_window"]):
        v = classify(r, paper.one_tailed, settings["alpha"], settings["adjust_words"], settings["adjust_patterns"])
        line = {"file": rel, "doi": paper.doi, "section": r.section, "in_abstract": r.in_abstract,
                "text": r.text, "sentence": r.sentence, "status": v.status, "reason": v.reason,
                "computed": list(v.computed) if v.computed else None, "tails_used": v.tails_used,
                "kind": r.kind, "df1": r.df1, "df2": r.df2, "stat": r.stat, "p_op": r.p_op,
                "p_value": r.p_value, "p_raw": r.p_raw, "one_tailed_paper": paper.one_tailed,
                "paper_mentions_adjustment": paper_adjustment}
        lines.append(line)
        if v.status == "gross":
            flags.append({**line, "sentence_out": v.sentence_out, "sha256": sha})
    return ("read", rel, paper.one_tailed, lines, flags)


def run_folder(xml_dir: Path, out_dir: Path, protocol_path: Path, record_path: Path, real_papers: bool,
               progress=None, workers: int = 1) -> dict:
    """Read every ``.xml``/``.nxml`` file under ``xml_dir`` (in path order) and write the three output files.

    With ``workers`` above 1 the files are read in that many processes; the output is the same, line for line."""
    xml_dir, out_dir = Path(xml_dir), Path(out_dir)
    protocol_path, record_path = Path(protocol_path), Path(record_path)
    settings, fp = _gate(protocol_path, record_path, real_papers)
    if not xml_dir.is_dir():
        raise SystemExit("Text Check will not run: the XML folder does not exist")
    out_dir.mkdir(parents=True, exist_ok=True)
    if any((out_dir / name).exists() for name in OUTPUT_NAMES):
        raise SystemExit("Text Check will not run: the output folder already holds a run; choose a new one")

    by_status = {s: 0 for s in STATUSES}
    by_reason = {r: 0 for r in REASONS}
    counts = {"papers_read": 0, "papers_with_no_result": 0, "papers_unreadable": 0, "results": 0,
              "results_in_abstract": 0, "papers_one_tailed": 0}
    unreadable: list[str] = []
    files = xml_files(xml_dir)
    jobs = [(str(p), p.relative_to(xml_dir).as_posix(), settings) for p in files]
    pool = None
    if workers > 1 and len(jobs) > 1:
        from concurrent.futures import ProcessPoolExecutor
        pool = ProcessPoolExecutor(max_workers=workers)
        outcomes = pool.map(_read_one, jobs, chunksize=max(1, min(64, len(jobs) // (workers * 4) or 1)))
    else:
        outcomes = map(_read_one, jobs)
    try:
        with open(out_dir / "results.jsonl", "w", encoding="utf-8") as res, \
                open(out_dir / "flags.jsonl", "w", encoding="utf-8") as flg:
            for n, outcome in enumerate(outcomes, 1):
                if outcome[0] == "unreadable":
                    counts["papers_unreadable"] += 1
                    unreadable.append(outcome[1])
                else:
                    _, rel, one_tailed, lines, flags = outcome
                    counts["papers_read"] += 1
                    counts["papers_one_tailed"] += int(one_tailed)
                    if not lines:
                        counts["papers_with_no_result"] += 1
                    for line in lines:
                        counts["results"] += 1
                        counts["results_in_abstract"] += int(line["in_abstract"])
                        by_status[line["status"]] += 1
                        if line["reason"]:
                            by_reason[line["reason"]] += 1
                        res.write(json.dumps(line, ensure_ascii=False) + "\n")
                    for flag in flags:
                        flg.write(json.dumps(flag, ensure_ascii=False) + "\n")
                if progress is not None:
                    progress(n, len(jobs))
    finally:
        if pool is not None:
            pool.shutdown()
    summary = {**counts, "by_status": by_status, "by_reason": by_reason, "flags": by_status["gross"],
               "unreadable_files": unreadable, "protocol": protocol_path.name, "protocol_sha256": fp.sha256,
               "code_fingerprint": settings["code_fingerprint"], "real_papers": bool(real_papers),
               "posted": fp.public_url is not None}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary

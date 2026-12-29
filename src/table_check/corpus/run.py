"""The download run in rank order, resumable, and the record of every paper considered."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from table_check import batch
from table_check.corpus import utc_stamp, write_json, write_jsonl
from table_check.corpus.calibration import load_calibration_list
from table_check.corpus.download import download_one, request_url
from table_check.corpus.hand import host_of, hand_slots, load_hand_rules, on_hand_host
from table_check.corpus.licence import (FINDINGS, licence_finding, licences_in_text, pdf_first_pages_text,
                                        pdf_text)
from table_check.corpus.openalex import Pool2Candidate, candidate_from_dict, candidate_to_dict, InvalidWork
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.sample import (BATCH_ONLY_POOLS, CorpusChanged, batch_only_pool, pool_rules,
                                       read_candidates, sample_plan)
from table_check.corpus.usdata import CLASSES, load_us_priority, screen_text
from table_check.llm.ledger import SAFE_ID
from table_check.protocol import load_amends, require_frozen_protocol

RECORD_FIELDS = ("rank", "paper_id", "doi", "title", "publication_date", "journal_id", "journal_name",
                 "licence", "licence_source", "version", "pdf_url", "landing_page_url", "is_retracted",
                 "is_paratext", "language", "retrieved_utc", "outcome", "http_status", "content_type",
                 "final_host", "bytes", "sha256", "file", "licence_pdf", "licence_finding", "accepted")
_CANDIDATE_FIELDS = ("doi", "title", "publication_date", "journal_id", "journal_name", "licence",
                     "licence_source", "version", "pdf_url", "landing_page_url", "is_retracted",
                     "is_paratext", "language")
_MARKER_FIELDS = ("retrieved_utc", "outcome", "http_status", "content_type", "final_host", "bytes",
                  "sha256", "file")
_ACCEPTING = ("confirmed", "pdf_silent")
_PASSED_OVER = ("hand_pending", "hand_host", "host_refused")        # rows with no request and no download record
_REFUSALS = ("http_401", "http_403", "http_429")
REFUSED_AFTER = 3                                                   # refusals in a row that stop a host for this run
PDF_SCREEN_PAGES = 2
_UNREADABLE = "pdf_unreadable"


def _add_subfield(row: dict, c) -> None:
    """A paper of the second, third or fourth pool keeps its subfield id in its row, so results can be split by
    subfield (a third-pool paper's may be None), and a third-pool paper keeps its part."""
    if isinstance(c, Pool2Candidate):
        row["subfield_id"] = c.subfield_id
        row["topics"] = list(c.topics)
        part = getattr(c, "part", None)
        if part is not None:
            row["part"] = part


class SampleMismatch(ValueError):
    pass


class PdfReaderMissing(Exception):
    pass


def _pdf_text_reader() -> str:
    """The name and version of the PDF text reader; refused before any download when it cannot be imported."""
    try:
        import pdfplumber
    except ImportError:
        raise PdfReaderMissing("the PDF text reader pdfplumber cannot be imported") from None
    return f"pdfplumber {getattr(pdfplumber, '__version__', 'unknown')}"


@dataclass
class DownloadSummary:
    sample_size: int
    considered: int
    accepted: int
    requests: int
    stopped: str | None
    by_outcome: dict[str, int]
    hand_accepted: int = 0
    hand_pending: int = 0
    hand_not_requested: int = 0
    host_refused: dict[str, int] = field(default_factory=dict)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _read_json(path: Path, name: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CorpusChanged(f"{name} cannot be read") from None
    if not isinstance(data, dict):
        raise CorpusChanged(f"{name} cannot be read")
    return data


def _licence_of(out: Path, c) -> tuple[list[str], str]:
    path = out / "licence" / f"{c.paper_id}.json"
    if path.exists():
        d = _read_json(path, f"{c.paper_id}.json")
        codes, finding = d.get("licence_pdf"), d.get("licence_finding")
        if (d.get("paper_id") != c.paper_id or not isinstance(codes, list)
                or not all(isinstance(x, str) for x in codes) or finding not in FINDINGS):
            raise CorpusChanged(f"{c.paper_id}.json is not this paper's licence record")
        return codes, finding
    data = (out / "pdf" / f"{c.paper_id}.pdf").read_bytes()     # an error opening the file is not a finding
    try:
        text = pdf_text(data)
    except Exception:
        found, finding = frozenset(), "pdf_unreadable"
    else:
        found = licences_in_text(text)
        finding = licence_finding(c.licence, found)
    codes = sorted(found)
    write_json(path, {"paper_id": c.paper_id, "licence_pdf": codes, "licence_finding": finding})
    return codes, finding


def _has_ok_marker(out: Path, pid: str) -> bool:
    try:
        marker = json.loads((out / "downloads" / f"{pid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(marker, dict) and marker.get("outcome") == "ok"


def _pdf_screen_of(out: Path, c, terms) -> dict:
    """The US screen of the first pages of one downloaded PDF, written once and read back when resumed."""
    path = out / "screen" / f"{c.paper_id}.json"
    if path.exists():
        d = _read_json(path, f"{c.paper_id}.json")
        us, other = d.get("us"), d.get("other")
        if (d.get("paper_id") != c.paper_id or d.get("terms_sha256") != terms.sha256
                or d.get("pages") != PDF_SCREEN_PAGES
                or d.get("class") not in (*CLASSES, _UNREADABLE)
                or not isinstance(us, list) or not all(isinstance(x, str) for x in us)
                or not isinstance(other, list) or not all(isinstance(x, str) for x in other)):
            raise CorpusChanged(f"{c.paper_id}.json is not this paper's US screen")
        return d
    data = (out / "pdf" / f"{c.paper_id}.pdf").read_bytes()
    try:
        s = screen_text(pdf_first_pages_text(data, PDF_SCREEN_PAGES), terms)
    except Exception:
        cls, us, other = _UNREADABLE, [], []
    else:
        cls, us, other = s.cls, list(s.us), list(s.other)
    d = {"paper_id": c.paper_id, "pages": PDF_SCREEN_PAGES, "terms_sha256": terms.sha256,
         "class": cls, "us": us, "other": other}
    write_json(path, d)
    return d


@dataclass(frozen=True)
class DrawnSample:
    """A sample.json that has been checked against the frozen protocol, the harvest and the other inputs."""
    fingerprint: object
    rules: object
    priority: object
    sample_bytes: bytes
    order: list
    size: int
    by_id: dict
    metadata_screens: object
    pool2: bool = False
    pool: str | None = None             # the name of a pool drawn in batches only (pool2, pool3, pool4)


_UNSET = object()


def check_drawn_sample(out_dir, protocol_path, record_path, max_downloads=_UNSET) -> DrawnSample:
    """Read sample.json and check it as the download does. ``max_downloads``, when given, is checked in its place."""
    fp = require_frozen_protocol(protocol_path, record_path)
    rules = load_corpus_rules(protocol_path)
    out = Path(out_dir)
    amends = load_amends(protocol_path)            # a malformed list is its own error
    if not (out / "sample.json").is_file():
        raise FileNotFoundError("sample.json")
    try:
        sample_bytes = (out / "sample.json").read_bytes()
        sample = json.loads(sample_bytes.decode("utf-8"))
        order, size = sample["order"], sample["sample_size"]
        same = sample["protocol_sha256"] == fp.sha256 or sample["protocol_sha256"] in amends
    except (OSError, ValueError, KeyError, TypeError):
        raise CorpusChanged("sample.json cannot be read") from None
    if (not isinstance(order, list) or not all(isinstance(p, str) for p in order)
            or isinstance(size, bool) or not isinstance(size, int) or size < 1):
        raise CorpusChanged("sample.json cannot be read")
    if not same:
        raise SampleMismatch("the sample was drawn under another protocol")
    if max_downloads is not _UNSET and (
            isinstance(max_downloads, bool) or not isinstance(max_downloads, int) or max_downloads < 1):
        raise ValueError("max_downloads must be a whole number of at least 1")
    calibration = load_calibration_list(protocol_path)
    if sample.get("calibration_sha256") != (calibration.sha256 if calibration is not None else None):
        raise CorpusChanged("sample.json was drawn with another calibration list")
    exclude = frozenset(p.paper_id for p in calibration.papers) if calibration is not None else frozenset()
    priority = load_us_priority(protocol_path)
    recorded = sample.get("us_priority")
    if recorded is not None and not isinstance(recorded, dict):
        raise CorpusChanged("sample.json cannot be read")
    if (recorded.get("terms_sha256") if recorded is not None else None) != (
            priority.terms.sha256 if priority is not None else None):
        raise CorpusChanged("sample.json was drawn with another US word list")
    candidates, harvest_record = read_candidates(out)
    pool = batch_only_pool(harvest_record)
    if pool:                                                       # these pools are ordered under their own seeds
        rules = pool_rules(protocol_path, rules, harvest_record)
    if (sample.get("candidates_sha256") != harvest_record.get("candidates_sha256") or size != rules.sample_size
            or order != (plan := sample_plan(candidates, rules, exclude, priority, by_part=pool == "pool3"))[0]):
        raise CorpusChanged("sample.json does not follow from the harvest and the corpus rules")
    return DrawnSample(fp, rules, priority, sample_bytes, order, size, {c.paper_id: c for c in candidates}, plan[2],
                       pool == "pool2", pool)


def download_sample(out_dir, protocol_path, record_path, fetcher, max_downloads, now=_utc_now) -> DownloadSummary:
    drawn = check_drawn_sample(out_dir, protocol_path, record_path, max_downloads)
    if drawn.pool:
        raise CorpusChanged(f"this is a folder of the {BATCH_ONLY_POOLS[drawn.pool]}, which is drawn in batches only (corpus-batch)")
    out = Path(out_dir)
    order, size, sample_bytes, priority = drawn.order, drawn.size, drawn.sample_bytes, drawn.priority
    metadata_screens, by_id = drawn.metadata_screens, drawn.by_id
    hand = load_hand_rules(protocol_path)
    slots = frozenset(hand_slots(order, by_id, hand)) if hand is not None else frozenset()
    script_target = size - hand.papers if hand is not None else size
    reader = _pdf_text_reader()

    lock = batch._take_lock(out)
    try:
        rows: list[dict] = []
        script_accepted = hand_accepted = requests = slots_passed = 0
        refusals: dict[str, int] = {}          # refusals in a row, per host asked, in this run
        stopped = None
        pdf_screens: dict[str, int] | None = {} if priority is not None else None
        for rank, pid in enumerate(order, start=1):
            if script_accepted >= script_target and slots_passed == len(slots):
                break
            c = by_id.get(pid)
            if c is None or not SAFE_ID.fullmatch(pid):
                raise CorpusChanged("the sample names a paper that is not a candidate")
            is_slot = pid in slots
            on_hand = hand is not None and on_hand_host(c, hand)
            slots_passed += is_slot
            if script_accepted >= script_target and not on_hand:
                continue                       # the scripted quota is met; only the hand slots are still being passed
            mpath = out / "downloads" / f"{pid}.json"
            if on_hand and not is_slot:
                marker = {"outcome": "hand_host"}
            elif mpath.exists():
                marker = _read_json(mpath, f"{pid}.json")
                if not isinstance(marker.get("outcome"), str) or marker.get("paper_id") != pid:
                    raise CorpusChanged(f"{pid}.json is not a download record")
                if marker.get("outcome") == "ok":
                    pdf = out / "pdf" / f"{pid}.pdf"
                    try:
                        have = hashlib.sha256(pdf.read_bytes()).hexdigest()
                    except OSError:
                        have = None
                    if have is None or have != marker.get("sha256"):
                        raise CorpusChanged(f"{pid}.pdf changed after it was downloaded")
            elif is_slot:
                marker = {"outcome": "hand_pending"}
            elif (host := host_of(request_url(c.pdf_url))) is not None and refusals.get(host, 0) >= REFUSED_AFTER:
                marker = {"outcome": "host_refused"}
            else:
                if requests >= max_downloads:
                    stopped = "limit"
                    break
                marker = download_one(c, fetcher, out, now)
                requests += 1
                if host is not None:
                    refusals[host] = refusals.get(host, 0) + 1 if marker["outcome"] in _REFUSALS else 0
            codes = finding = None
            if marker.get("outcome") == "ok":
                codes, finding = _licence_of(out, c)
            if priority is not None and marker.get("outcome") == "ok":
                key = f"{metadata_screens[pid].cls}->{_pdf_screen_of(out, c, priority.terms)['class']}"
                pdf_screens[key] = pdf_screens.get(key, 0) + 1
            ok = finding in _ACCEPTING
            if ok and is_slot:
                hand_accepted += 1
            elif ok:
                script_accepted += 1
            row = {"rank": rank, "paper_id": pid}
            row.update({k: getattr(c, k) for k in _CANDIDATE_FIELDS})
            row.update({k: marker.get(k) for k in _MARKER_FIELDS})
            row.update(licence_pdf=codes, licence_finding=finding, accepted=ok)
            _add_subfield(row, c)
            rows.append(row)
        else:
            if script_accepted < script_target:
                stopped = "exhausted"
        by_outcome: dict[str, int] = {}
        for r in rows:
            by_outcome[r["outcome"]] = by_outcome.get(r["outcome"], 0) + 1
        by_outcome = dict(sorted(by_outcome.items()))
        accepted = script_accepted + hand_accepted
        passed = {k: by_outcome.get(k, 0) for k in _PASSED_OVER}
        host_refused: dict[str, int] = {}
        for r in rows:
            if r["outcome"] == "host_refused":
                h = host_of(request_url(r["pdf_url"]))
                host_refused[h] = host_refused.get(h, 0) + 1
        host_refused = dict(sorted(host_refused.items()))
        if hand is not None:                    # every slot with no ok marker, also those this run did not reach
            hand_pending = sum(1 for pid in sorted(slots) if not _has_ok_marker(out, pid))
        hand_note = None if hand is None else {
            "hosts": sorted(hand.hosts), "papers": hand.papers, "accepted": hand_accepted,
            "pending": hand_pending, "not_requested": passed["hand_host"]}
        write_jsonl(out / "papers.jsonl", rows)
        write_json(out / "corpus.json", {
            "sample_sha256": hashlib.sha256(sample_bytes).hexdigest(), "sample_size": size,
            "considered": len(rows), "accepted": accepted, "by_outcome": by_outcome,
            "stopped": stopped, "papers_sha256": hashlib.sha256((out / "papers.jsonl").read_bytes()).hexdigest(),
            "pdf_text_reader": reader,
            "us_screen_pdf": dict(sorted(pdf_screens.items())) if pdf_screens is not None else None,
            "hand": hand_note, "host_refused": host_refused,
            "updated_utc": utc_stamp(now())})
        return DownloadSummary(size, len(rows), accepted, requests, stopped, by_outcome, hand_accepted,
                               hand_pending if hand is not None else 0, passed["hand_host"], host_refused)
    finally:
        lock.close()


def load_record(out_dir) -> list[dict]:
    rows = []
    text = (Path(out_dir) / "papers.jsonl").read_text(encoding="utf-8")
    for line in text.split("\n"):
        if not line:
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or set(row) - {"subfield_id", "topics", "part"} != set(RECORD_FIELDS):
            raise ValueError("a row of papers.jsonl does not have the record's fields")
        if ("subfield_id" in row) != ("topics" in row):
            raise ValueError("a row of papers.jsonl holds a subfield id or topics without the other")
        rows.append(row)
    return rows


def _sha256_of(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _check_file(out: Path, rel: str, expected, problems: list[str]) -> None:
    have = _sha256_of(out / rel)
    if have is None:
        problems.append(f"{rel}: missing")
    elif have != expected:
        problems.append(f"{rel}: checksum differs")


def _candidates_by_id(out: Path, problems: list[str]) -> dict | None:
    try:
        data = (out / "candidates.jsonl").read_text(encoding="utf-8")
        found = [candidate_to_dict(candidate_from_dict(json.loads(line))) for line in data.split("\n") if line]
    except (OSError, ValueError, InvalidWork):
        problems.append("candidates.jsonl: cannot be read")
        return None
    return {d["paper_id"]: d for d in found}


def _row_problems(row: dict, candidates: dict | None) -> list[str]:
    """What in one row of papers.jsonl does not follow from the rest of the row or from candidates.jsonl."""
    found = []
    ok = row["outcome"] == "ok"
    if row["accepted"] != (ok and row["licence_finding"] in _ACCEPTING):
        found.append("accepted does not follow from its outcome and licence finding")
    if ok and row["licence_finding"] != "pdf_unreadable":
        codes = row["licence_pdf"]
        if (not isinstance(codes, list) or not all(isinstance(x, str) for x in codes)
                or row["licence_finding"] != licence_finding(row["licence"], frozenset(codes))):
            found.append("licence finding does not follow from the licences read")
    if candidates is not None:
        c = candidates.get(row["paper_id"]) if isinstance(row["paper_id"], str) else None
        if (c is None or any(row[k] != c[k] for k in _CANDIDATE_FIELDS)
                or row.get("subfield_id") != c.get("subfield_id") or row.get("topics") != c.get("topics")
                or row.get("part") != c.get("part")):
            found.append("differs from candidates.jsonl")
    return found


def verify_corpus(out_dir) -> tuple[list[str], int, int]:
    """Check every recorded file against its record. Returns (problems, papers checked, pages)."""
    out = Path(out_dir)
    problems: list[str] = []
    if not (out / "harvest.json").is_file():
        raise FileNotFoundError("harvest.json")
    harvest = _read_json(out / "harvest.json", "harvest.json")
    requests = harvest.get("requests")
    if not isinstance(requests, list) or not all(isinstance(r, dict) for r in requests):
        raise CorpusChanged("harvest.json cannot be read")
    for r in requests:
        _check_file(out, str(r.get("file")), r.get("sha256"), problems)
    _check_file(out, "candidates.jsonl", harvest.get("candidates_sha256"), problems)
    papers = 0
    screens_recorded = False
    if (out / "corpus.json").exists():
        corpus = _read_json(out / "corpus.json", "corpus.json")
        _check_file(out, "sample.json", corpus.get("sample_sha256"), problems)
        screens_recorded = corpus.get("us_screen_pdf") is not None
        if (out / "papers.jsonl").exists():
            _check_file(out, "papers.jsonl", corpus.get("papers_sha256"), problems)
        try:
            us_priority = _read_json(out / "sample.json", "sample.json").get("us_priority")
        except CorpusChanged:
            us_priority = None
        if isinstance(us_priority, dict):
            _check_file(out, "us_screen.jsonl", us_priority.get("screen_sha256"), problems)
    elif (out / "papers.jsonl").exists():
        problems.append("corpus.json: missing")
    if (out / "papers.jsonl").exists():
        try:
            rows = load_record(out)
        except (OSError, ValueError):
            raise CorpusChanged("papers.jsonl cannot be read") from None
        candidates = _candidates_by_id(out, problems)
        for row in rows:
            papers += 1
            pid = str(row["paper_id"])
            problems.extend(f"papers.jsonl: {pid} {p}" for p in _row_problems(row, candidates))
            if row["outcome"] in _PASSED_OVER:
                if (any(row[k] is not None for k in _MARKER_FIELDS if k != "outcome")
                        or row["licence_pdf"] is not None or row["licence_finding"] is not None or row["accepted"]):
                    problems.append(f"papers.jsonl: {pid} was passed over without a request but holds a record")
                continue
            mrel, lrel = f"downloads/{pid}.json", f"licence/{pid}.json"
            if not (out / mrel).exists():
                problems.append(f"{mrel}: missing")
                continue
            try:
                marker = _read_json(out / mrel, mrel)
            except CorpusChanged:
                marker = {}
            if marker.get("outcome") != row["outcome"] or marker.get("sha256") != row["sha256"]:
                problems.append(f"{mrel}: differs from papers.jsonl")
            if row["outcome"] != "ok":
                continue                      # a PDF beside any other outcome is not part of the record
            _check_file(out, str(row["file"]), row["sha256"], problems)
            if screens_recorded and not (out / "screen" / f"{pid}.json").exists():
                problems.append(f"screen/{pid}.json: missing")
            if not (out / lrel).exists():
                problems.append(f"{lrel}: missing")
            else:
                try:
                    lic = _read_json(out / lrel, lrel)
                except CorpusChanged:
                    lic = {}
                if (lic.get("licence_finding") != row["licence_finding"]
                        or lic.get("licence_pdf") != row["licence_pdf"]):
                    problems.append(f"{lrel}: differs from papers.jsonl")
    return problems, papers, len(requests)

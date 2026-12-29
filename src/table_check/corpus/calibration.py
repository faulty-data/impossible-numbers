"""The calibration list: papers that measure the pipeline before the protocol is frozen, pinned by checksum."""
from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from table_check import protocol as _protocol
from table_check.llm.ledger import SAFE_ID

KEY_SOURCES = ("pmc-oai", "hand")
STATUSES = ("DRAFT", "APPROVED")
# found from this file, so a scratch folder with a protocol of its own never stands in for the repository's
REPOSITORY_PROTOCOL = Path(__file__).resolve().parents[3] / "protocol" / "protocol.toml"
_PMCID = re.compile(r"PMC[0-9]+")
_PAPER_KEYS = {"paper_id", "doi", "pmcid", "key_source", "withdrawn"}


class CalibrationChanged(ValueError):
    pass


class CalibrationNotApproved(ValueError):
    pass


@dataclass(frozen=True)
class CalibrationPaper:
    paper_id: str
    doi: str
    pmcid: str
    key_source: str
    withdrawn: bool


@dataclass(frozen=True)
class CalibrationList:
    status: str
    seed: str
    papers: tuple[CalibrationPaper, ...]
    sha256: str


def _is_file_name(name) -> bool:
    if not isinstance(name, str) or not name or name in (".", ".."):
        return False
    return (PurePosixPath(name).name == name and PureWindowsPath(name).name == name
            and PureWindowsPath(name).drive == "")


def _parse_papers(entries) -> tuple[CalibrationPaper, ...]:
    if not isinstance(entries, list):
        raise ValueError("papers: must be an array of tables")
    papers: list[CalibrationPaper] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != _PAPER_KEYS:
            raise ValueError("papers: each paper must have exactly the keys " + ", ".join(sorted(_PAPER_KEYS)))
        for key in ("paper_id", "doi", "pmcid", "key_source"):
            if not isinstance(entry[key], str):
                raise ValueError(f"papers.{key}: must be a string")
        if not isinstance(entry["withdrawn"], bool):
            raise ValueError("papers.withdrawn: must be true or false")
        if not SAFE_ID.fullmatch(entry["paper_id"]) or set(entry["paper_id"]) == {"."}:
            raise ValueError("papers.paper_id: not a safe id")
        if entry["key_source"] not in KEY_SOURCES:
            raise ValueError("papers.key_source: must be one of " + ", ".join(KEY_SOURCES))
        if entry["key_source"] == "pmc-oai" and not _PMCID.fullmatch(entry["pmcid"]):
            raise ValueError("papers.pmcid: a pmc-oai paper needs PMC and digits")
        if entry["paper_id"] in seen:
            raise ValueError("papers.paper_id: listed twice")
        seen.add(entry["paper_id"])
        papers.append(CalibrationPaper(entry["paper_id"], entry["doi"], entry["pmcid"], entry["key_source"],
                                       entry["withdrawn"]))
    return tuple(papers)


def load_calibration_list(protocol_path) -> CalibrationList | None:
    """The pinned list, or None when the protocol has no [calibration] table."""
    protocol_path = Path(protocol_path)
    try:
        proto = tomllib.loads(protocol_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"protocol is not valid TOML: {exc}") from None
    if "calibration" not in proto:
        return None
    pin = proto["calibration"]
    if not isinstance(pin, dict) or set(pin) != {"papers", "papers_sha256"}:
        raise ValueError("calibration: must have exactly the keys papers and papers_sha256")
    if not _is_file_name(pin["papers"]):
        raise ValueError("papers: not a file name beside the protocol")
    if not isinstance(pin["papers_sha256"], str):
        raise ValueError("papers_sha256: must be a string")
    try:
        data = (protocol_path.parent / pin["papers"]).read_bytes()
    except OSError:
        raise ValueError("papers: the calibration list cannot be read") from None
    sha = hashlib.sha256(data).hexdigest()
    if sha != pin["papers_sha256"]:
        raise CalibrationChanged("the calibration list changed after it was pinned")
    try:
        body = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"the calibration list is not valid TOML: {exc}") from None
    if not set(body) <= {"calibration", "papers"} or "calibration" not in body:
        raise ValueError("the calibration list must have only the tables calibration and papers")
    head = body["calibration"]
    if not isinstance(head, dict) or set(head) != {"status", "seed"}:
        raise ValueError("calibration: must have exactly the keys status and seed")
    if head["status"] not in STATUSES:
        raise ValueError("calibration.status: must be DRAFT or APPROVED")
    if not isinstance(head["seed"], str) or not head["seed"]:
        raise ValueError("calibration.seed: must be a non-empty string")
    papers = _parse_papers(body.get("papers", []))
    return CalibrationList(head["status"], head["seed"], papers, sha)


def calibration_ids(protocol_path) -> frozenset:
    """Every listed id, withdrawn ones included (a paper once listed stays out of the sample)."""
    cal = load_calibration_list(protocol_path)
    return frozenset() if cal is None else frozenset(p.paper_id for p in cal.papers)


def withdrawn_among(paper_ids, protocol_path) -> frozenset:
    """Which of these papers the repository's own list names as withdrawn (none under any other protocol file)."""
    if Path(protocol_path).resolve() != Path(REPOSITORY_PROTOCOL).resolve():
        return frozenset()
    cal = load_calibration_list(protocol_path)
    if cal is None:
        return frozenset()
    return frozenset(paper_ids) & frozenset(p.paper_id for p in cal.papers if p.withdrawn)


def require_calibration_or_posted(paper_ids, protocol_path, record_path) -> CalibrationList | None:
    """The one gate for reading or scoring real papers before posting.

    Calibration papers (listed, not withdrawn) in the repository's own protocol are exempt once its list is
    APPROVED (a DRAFT list gives no exemption); any other
    protocol file gives no exemption, and every other paper needs the posted protocol.
    """
    ids = set(paper_ids)
    cal = None
    if Path(protocol_path).resolve() == Path(REPOSITORY_PROTOCOL).resolve():
        cal = load_calibration_list(protocol_path)
        if cal is not None and cal.status == "APPROVED" and ids and ids <= {p.paper_id for p in cal.papers if not p.withdrawn}:
            return cal
    _protocol.require_posted_protocol(Path(protocol_path), Path(record_path))
    return cal

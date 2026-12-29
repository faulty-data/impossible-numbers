"""Building the calibration folder: papers chosen by a seeded rank among those PubMed Central holds."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from table_check import batch
from table_check.calib.keys import KeyUnreadable, jats_wraps, key_to_dict, key_tokens
from table_check.calib.sources import fetch_key, parse_pmcid, pmc_works_url
from table_check.corpus import utc_stamp, write_bytes_atomic, write_json, write_jsonl
from table_check.corpus.calibration import load_calibration_list
from table_check.corpus.download import download_one
from table_check.corpus.fetch import FetchError
from table_check.corpus.journals import load_journals
from table_check.corpus.openalex import PER_PAGE, MAX_RESULTS
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.run import (RECORD_FIELDS, _ACCEPTING, _CANDIDATE_FIELDS, _MARKER_FIELDS, _licence_of)
from table_check.corpus.sample import CorpusChanged, ineligible_reason, rank_key, read_candidates
from table_check.llm.ledger import SAFE_ID
from table_check.reading.cut import pair_id as cut_pair_id
from table_check.reading.locate import LABEL_FORM

# the forms the caption finder reads (Table or TABLE, a number or a roman numeral); the pair id is the cut's own
LABEL = re.compile(r"(?:Table|TABLE)\s+(" + LABEL_FORM + r")\s*[.:]?")
MAX_LIST_BYTES = 20_000_000
_KEY_NAME = re.compile(r"[^.]+\.T(?:" + LABEL_FORM + r")\.json")
_NOTES_NAME = re.compile(r"[^.]+\.T(?:" + LABEL_FORM + r")\.notes\.json")
_WORK_ID = re.compile(r"https://openalex\.org/(W[0-9]+)")


@dataclass
class BuildSummary:
    """What one build did. Counts describe the folder as the run found it, except the two request counts.

    pmc_papers: the works OpenAlex lists with a PubMed Central id that parse_pmcid reads.
    pmcid_unparsed: the works with an OpenAlex id whose ids.pmcid is set (not null, not empty) but not read.
    eligible: the pmc_papers that are candidates of the harvest, pass every sample rule
        (ineligible_reason is None) and are not on the calibration list already.
    carried: the papers on the calibration list already (withdrawn ones included).
    keys_tried: eligible papers walked whose key was fetched (in this run or an earlier one).
    keys_ok: of those, the keys with outcome ok.
    pdfs_tried: papers whose PDF was asked for (in this run or an earlier one).
    accepted: papers kept: PDF licence confirmed or silent, key licence the candidate's, a readable key table.
    key_tables: key tables written for the accepted papers.
    list_requests: OpenAlex list pages asked for in this run.
    requests: key and PDF requests made in this run (robots.txt reads and redirect hops are not counted).
    stopped: "list_limit", "list_errors", "limit", "exhausted" or None.
    errors: one line per list page that could not be used.
    key_losses: key tables left out, counted by reason: "oasis" (a table-wrap holding a CALS/OASIS table, the
        whole wrap), "more_than_one_table" (a table-wrap holding more than one XHTML table, the whole wrap),
        "label_not_read" (a label the caption finder's forms do not cover), "key_unreadable" (a table whose
        key_tokens cannot read a range), "no_numbers" (a table with no number in it), "duplicate_label" (a
        second table with a label already keyed).
    rejected: papers tried and not accepted, by reason: "key:<outcome>", "download:<outcome>",
        "licence:<finding>", "key_licence_differs", "no_key_tables" (the key leaves no table written).
    """
    pmc_papers: int = 0
    pmcid_unparsed: int = 0
    eligible: int = 0
    carried: int = 0
    keys_tried: int = 0
    keys_ok: int = 0
    pdfs_tried: int = 0
    accepted: int = 0
    key_tables: int = 0
    list_requests: int = 0
    requests: int = 0
    stopped: str | None = None
    errors: list[str] = field(default_factory=list)
    key_losses: dict[str, int] = field(default_factory=dict)
    rejected: dict[str, int] = field(default_factory=dict)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _whole(value, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a whole number of at least 1")


def _read_marker(path: Path, name: str, paper_id: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CorpusChanged(f"{name} cannot be read") from None
    if not isinstance(data, dict) or data.get("paper_id") != paper_id or not isinstance(data.get("outcome"), str):
        raise CorpusChanged(f"{name} is not this paper's record")
    return data


def _list_pages(fetcher, rules, journals, out: Path, max_list_requests: int, summary: BuildSummary) -> dict[str, str]:
    """paper id -> PMCID for every work the lists name; sets summary.stopped to list_limit at the cap."""
    found: dict[str, str] = {}
    unparsed: set[str] = set()
    try:
        _list_walk(fetcher, rules, journals, out, max_list_requests, summary, found, unparsed)
    finally:
        summary.pmcid_unparsed = len(unparsed - set(found))
    return found


def _list_walk(fetcher, rules, journals, out, max_list_requests, summary, found, unparsed) -> None:
    for journal in journals:
        page = 1
        while True:
            tag = f"{journal.openalex_id} page {page}"
            raw = out / "raw" / "openalex" / f"{journal.openalex_id}.p{page}.json"
            fresh = False
            if raw.is_file():
                body = raw.read_bytes()            # the pool is rebuilt from the bytes the choice was made on
            else:
                if summary.list_requests >= max_list_requests:
                    summary.stopped = "list_limit"
                    return
                summary.list_requests += 1
                try:
                    r = fetcher.get(pmc_works_url(journal.openalex_id, rules, page), max_bytes=MAX_LIST_BYTES)
                except FetchError as exc:
                    summary.errors.append(f"{tag}: fetch_error:{exc.kind}")
                    break
                if r.status != 200:
                    summary.errors.append(f"{tag}: http_{r.status}")
                    break
                if r.truncated:
                    summary.errors.append(f"{tag}: too_large")
                    break
                body, fresh = r.body, True
            try:
                results = json.loads(body.decode("utf-8"))["results"]
                if not isinstance(results, list):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                summary.errors.append(f"{tag}: unreadable")
                break
            if fresh:
                write_bytes_atomic(raw, body)
            for work in results:
                m = _WORK_ID.fullmatch(work.get("id", "")) if isinstance(work, dict) and isinstance(work.get("id"), str) else None
                if m is None:
                    continue
                pmcid = parse_pmcid(work)
                if pmcid is not None:
                    found[m.group(1)] = pmcid
                else:
                    ids = work.get("ids")
                    if isinstance(ids, dict) and ids.get("pmcid") not in (None, ""):
                        unparsed.add(m.group(1))
            if len(results) < PER_PAGE or page * PER_PAGE >= MAX_RESULTS:
                break
            page += 1


def _key_tables(out: Path, paper_id: str, marker: dict, losses: dict[str, int]) -> list[tuple[str, dict]]:
    """The tables of a paper's stored JATS the key can use: (pair id, key dict), in table order."""
    rel = f"keys/raw/{paper_id}.xml"
    try:
        data = (out / rel).read_bytes()
    except OSError:
        raise ValueError(f"{rel} cannot be read") from None
    if hashlib.sha256(data).hexdigest() != marker.get("sha256"):
        raise ValueError(f"{rel} changed after it was fetched")
    tables, oasis, more_than_one = jats_wraps(data)
    for reason, n in (("oasis", oasis), ("more_than_one_table", more_than_one)):
        if n:
            losses[reason] = losses.get(reason, 0) + n
    kept: list[tuple[str, dict]] = []
    seen: set[str] = set()

    def lost(reason: str) -> None:
        losses[reason] = losses.get(reason, 0) + 1
    for t in tables:
        m = LABEL.fullmatch(t.label)
        if m is None:
            lost("label_not_read")
            continue
        try:
            tokens = key_tokens(t)
        except KeyUnreadable:
            lost("key_unreadable")
            continue
        if not tokens:
            lost("no_numbers")
            continue
        pair = cut_pair_id(paper_id, m.group(1))
        if pair in seen:
            lost("duplicate_label")
            continue
        seen.add(pair)
        kept.append((pair, key_to_dict(t)))
    return kept


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def _draft_text(seed: str, entries) -> str:
    lines = ["# The calibration list as it will stand if the project owner approves it as built.",
             "# Papers already listed come first, unchanged; then every paper this build accepted, in the seeded",
             "# order. No paper is picked out or left out by hand.", "",
             "[calibration]", 'status = "DRAFT"', f"seed = {_toml_string(seed)}"]
    for paper_id, doi, pmcid, key_source, withdrawn in entries:
        lines += ["", "[[papers]]", f"paper_id = {_toml_string(paper_id)}", f"doi = {_toml_string(doi)}",
                  f"pmcid = {_toml_string(pmcid)}", f"key_source = {_toml_string(key_source)}",
                  f"withdrawn = {'true' if withdrawn else 'false'}"]
    return "\n".join(lines) + "\n"


def _refuse_a_rebuild_over_listed_papers(cal, out: Path) -> None:
    """Once the list is APPROVED, a build into a folder that holds papers on it would sweep their keys."""
    if cal.status != "APPROVED":
        return
    listed = {p.paper_id for p in cal.papers}
    held: set[str] = set()
    keys = out / "keys"
    if keys.is_dir():
        held |= {p.name.split(".")[0] for p in keys.glob("*.json")}
    record = out / "papers.jsonl"
    if record.is_file():
        for line in record.read_text(encoding="utf-8").splitlines():
            try:
                held.add(json.loads(line)["paper_id"])
            except (ValueError, KeyError, TypeError):
                continue
    if listed & held:
        raise ValueError("this folder holds papers on the approved calibration list: a later build goes into a new folder")


def build_calibration(harvest_dir, protocol_path, fetcher, out_dir, papers, max_list_requests, max_requests,
                      now=_utc_now) -> BuildSummary:
    """Build or resume a calibration folder. A smaller `papers` on a rerun shrinks the draft to that many."""
    _whole(papers, "papers")
    _whole(max_list_requests, "max_list_requests")
    _whole(max_requests, "max_requests")
    cal = load_calibration_list(protocol_path)
    if cal is None:
        raise ValueError("calibration: the protocol pins no calibration list")
    rules = load_corpus_rules(protocol_path)
    journals = load_journals(rules.journals_path).journals
    candidates, _record = read_candidates(harvest_dir)
    out = Path(out_dir)
    _refuse_a_rebuild_over_listed_papers(cal, out)
    out.mkdir(parents=True, exist_ok=True)
    lock = batch._take_lock(out)
    try:
        summary = BuildSummary(carried=len(cal.papers))
        listed = frozenset(p.paper_id for p in cal.papers)
        in_pmc = _list_pages(fetcher, rules, journals, out, max_list_requests, summary)
        summary.pmc_papers = len(in_pmc)
        if summary.stopped is None and summary.errors:
            summary.stopped = "list_errors"
        pool = [c for c in candidates
                if c.paper_id in in_pmc and c.paper_id not in listed and ineligible_reason(c, rules) is None]
        pool.sort(key=lambda c: c.paper_id)
        summary.eligible = len(pool)
        if summary.stopped in ("list_limit", "list_errors"):
            # the pool is partial: the earlier choice, draft and record stay as they were
            record = asdict(summary)
            record["updated_utc"] = utc_stamp(now())
            write_json(out / "pmc.json", record)
            return summary
        write_jsonl(out / "pmc.jsonl", [{"paper_id": c.paper_id, "pmcid": in_pmc[c.paper_id]} for c in pool])
        order = sorted(pool, key=lambda c: (rank_key(cal.seed, c.paper_id), c.paper_id))

        rows: list[dict] = []
        taken: list[tuple[str, str, str, str, bool]] = []
        losses: dict[str, int] = {}
        keyed: dict[str, list[tuple[str, dict]]] = {}
        rejections: list[dict] = []
        refused: dict[str, int] = {}

        def reject(paper_id: str, reason: str) -> None:
            refused[reason] = refused.get(reason, 0) + 1
            rejections.append({"id": paper_id, "reason": reason})

        for rank, c in enumerate(order, start=1):
            if summary.accepted == papers:
                break
            if not SAFE_ID.fullmatch(c.paper_id):
                raise CorpusChanged("the harvest names a paper with an unsafe id")
            kpath = out / "keys" / "raw" / f"{c.paper_id}.json"
            if kpath.exists():
                key = _read_marker(kpath, f"keys/raw/{c.paper_id}.json", c.paper_id)
            else:
                if summary.requests >= max_requests:
                    summary.stopped = "limit"
                    break
                key = fetch_key(c.paper_id, in_pmc[c.paper_id], fetcher, out, now)
                summary.requests += 1
            summary.keys_tried += 1
            if key["outcome"] != "ok":
                reject(c.paper_id, f"key:{key['outcome']}")
                continue
            summary.keys_ok += 1
            dpath = out / "downloads" / f"{c.paper_id}.json"
            if dpath.exists():
                marker = _read_marker(dpath, f"downloads/{c.paper_id}.json", c.paper_id)
                if marker["outcome"] == "ok":
                    try:
                        have = hashlib.sha256((out / "pdf" / f"{c.paper_id}.pdf").read_bytes()).hexdigest()
                    except OSError:
                        have = None
                    if have is None or have != marker.get("sha256"):
                        raise CorpusChanged(f"{c.paper_id}.pdf changed after it was downloaded")
            else:
                if summary.requests >= max_requests:
                    summary.stopped = "limit"
                    break
                marker = download_one(c, fetcher, out, now)
                summary.requests += 1
            summary.pdfs_tried += 1
            codes = finding = None
            if marker["outcome"] == "ok":
                codes, finding = _licence_of(out, c)
            ok = False
            if marker["outcome"] != "ok":
                reject(c.paper_id, f"download:{marker['outcome']}")
            elif finding not in _ACCEPTING:
                reject(c.paper_id, f"licence:{finding}")
            elif key.get("licence_key") != [c.licence]:
                reject(c.paper_id, "key_licence_differs")
            else:
                tables = _key_tables(out, c.paper_id, key, losses)
                if tables:
                    keyed[c.paper_id] = tables
                    ok = True
                else:
                    reject(c.paper_id, "no_key_tables")
            row = {"rank": rank, "paper_id": c.paper_id}
            row.update({k: getattr(c, k) for k in _CANDIDATE_FIELDS})
            row.update({k: marker.get(k) for k in _MARKER_FIELDS})
            row.update(licence_pdf=codes, licence_finding=finding, accepted=ok)
            if set(row) != set(RECORD_FIELDS):
                raise CorpusChanged("a row does not have the record's fields")
            rows.append(row)
            if ok:
                summary.accepted += 1
                taken.append((c.paper_id, c.doi or "", in_pmc[c.paper_id], "pmc-oai", False))
        if summary.stopped is None and summary.accepted < papers:
            summary.stopped = "exhausted"

        for pid, tables in keyed.items():
            for pair, key_dict in tables:
                write_json(out / "keys" / f"{pair}.json", key_dict)
                summary.key_tables += 1
        keys_dir = out / "keys"
        found = sorted(keys_dir.glob("*.json")) if keys_dir.is_dir() else []
        for note in found:                          # person-checked notes keys are never touched
            if _NOTES_NAME.fullmatch(note.name) and note.name.split(".")[0] not in keyed:
                raise ValueError(f"{note.name} belongs to a paper this run did not accept")
        for stale in found:
            if _KEY_NAME.fullmatch(stale.name) and stale.name.split(".")[0] not in keyed:
                stale.unlink()                      # an answer key of a paper this run did not accept
        summary.key_losses = dict(sorted(losses.items()))
        summary.rejected = dict(sorted(refused.items()))
        write_jsonl(out / "rejections.jsonl", rejections)
        write_jsonl(out / "papers.jsonl", rows)
        entries = [(p.paper_id, p.doi, p.pmcid, p.key_source, p.withdrawn) for p in cal.papers] + taken
        write_bytes_atomic(out / "calibration-draft.toml", _draft_text(cal.seed, entries).encode("utf-8"))
        record = asdict(summary)
        record["updated_utc"] = utc_stamp(now())
        write_json(out / "pmc.json", record)
        return summary
    finally:
        lock.close()


@dataclass
class RekeySummary:
    """What a rekey did: the accepted papers, the key tables now written, the key tables left out by reason, and
    the pair ids whose file held a different key (changed), had no file (added) or was taken away (removed)."""
    papers: int = 0
    key_tables: int = 0
    key_losses: dict[str, int] = field(default_factory=dict)
    changed: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def _left(reason: str) -> ValueError:
    return ValueError(f"{reason}; the folder was left as it was")


def _accepted_papers(out: Path) -> list[str]:
    try:
        lines = (out / "papers.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        raise _left("papers.jsonl cannot be read") from None
    ids: list[str] = []
    for line in lines:
        try:
            row = json.loads(line)
            accepted, paper_id = row["accepted"], row["paper_id"]
        except (ValueError, KeyError, TypeError):
            raise _left("papers.jsonl holds a row that cannot be read") from None
        if accepted is not True:
            continue
        if not isinstance(paper_id, str) or not SAFE_ID.fullmatch(paper_id):
            raise _left("papers.jsonl names a paper with an unsafe id")
        if paper_id in ids:
            raise _left(f"papers.jsonl names {paper_id} as accepted twice")
        ids.append(paper_id)
    if not ids:
        raise _left("papers.jsonl holds no accepted paper")
    return ids


def rekey_calibration(out_dir, now=_utc_now) -> RekeySummary:
    """Rebuild the answer keys of the papers a folder accepted from the records it stored. No request is made.
    Everything is computed and checked before a file is written; a refusal leaves the folder as it was."""
    out = Path(out_dir)
    if not out.is_dir():
        raise _left("the folder does not exist")
    lock = batch._take_lock(out)
    try:
        summary = RekeySummary()
        papers = _accepted_papers(out)
        losses: dict[str, int] = {}
        new: dict[str, dict] = {}
        for paper_id in papers:
            name = f"keys/raw/{paper_id}.json"
            try:
                marker = _read_marker(out / "keys" / "raw" / f"{paper_id}.json", name, paper_id)
                if marker["outcome"] != "ok":
                    raise ValueError(f"{name} records the outcome {marker['outcome']}")
                tables = _key_tables(out, paper_id, marker, losses)
            except ValueError as e:
                raise _left(f"{paper_id}: {e}") from None
            if not tables:
                raise _left(f"{paper_id} has no table the key can use now")
            for pair, key_dict in tables:
                new[pair] = key_dict
        keys_dir = out / "keys"
        found = sorted(keys_dir.glob("*.json")) if keys_dir.is_dir() else []
        for note in found:
            if _NOTES_NAME.fullmatch(note.name) and note.name[:-len(".notes.json")] not in new:
                raise _left(f"{note.name} names a table the new keys do not hold")
        existing = {f.name[:-len(".json")]: f for f in found if _KEY_NAME.fullmatch(f.name)}
        for pair, key_dict in sorted(new.items()):
            have = existing.get(pair)
            if have is None:
                summary.added.append(pair)
                continue
            try:
                same = have.read_bytes() == batch._json_text(key_dict).encode("utf-8")
            except OSError:
                raise _left(f"{have.name} cannot be read") from None
            if not same:
                summary.changed.append(pair)
        summary.removed = sorted(set(existing) - set(new))
        # every check has passed: write
        for pair in summary.added + summary.changed:
            write_json(keys_dir / f"{pair}.json", new[pair])
        for pair in summary.removed:
            existing[pair].unlink()
        summary.papers = len(papers)
        summary.key_tables = len(new)
        summary.key_losses = dict(sorted(losses.items()))
        record = asdict(summary)
        record["updated_utc"] = utc_stamp(now())
        write_json(out / "rekey.json", record)
        return summary
    finally:
        lock.close()

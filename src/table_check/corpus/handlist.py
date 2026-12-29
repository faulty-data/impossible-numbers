"""The page of papers to download by hand, and the import of the PDFs the owner saved.

``make_hand_list`` writes the list of hand slots (JSON, a plain web page, a CSV); ``import_hand`` files the PDFs
saved in one folder as the scripted download would. Neither makes a network request.
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from table_check import batch
from table_check.corpus import utc_stamp, write_bytes_atomic, write_json
from table_check.corpus.download import MAX_PDF_BYTES
from table_check.corpus.calibration import load_calibration_list
from table_check.corpus.hand import hand_slots, host_of, load_hand_rules
from table_check.corpus.licence import _normalise, pdf_first_pages_text
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.run import _ACCEPTING, _licence_of, _pdf_text_reader, check_drawn_sample
from table_check.corpus.sample import BATCH_ONLY_POOLS, CorpusChanged, batch_only_pool, check_harvest_rules, read_candidates, sample_plan
from table_check.corpus.usdata import load_us_priority
from table_check.llm.ledger import SAFE_ID

_TAGS = re.compile(r"<[^>]*>")
LIST_FILES = ("hand-list.json", "hand-list.html", "hand-list.csv")
_CSV_COLUMNS = ("n", "paper_id", "doi", "journal", "year", "title", "pdf_url", "article_page")
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


class HandListError(ValueError):
    """The hand list or the import cannot go on; the message says what to do."""


@dataclass(frozen=True)
class HandListSummary:
    slots: int
    by_host: dict[str, int]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_of(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_hand_list(out_dir, protocol_path, now=_utc_now) -> HandListSummary:
    """Write hand-list.json, .html and .csv into the harvest folder. Needs no sample and no frozen protocol."""
    protocol_path = Path(protocol_path)
    hand = load_hand_rules(protocol_path)
    if hand is None:
        raise HandListError("the protocol has no [hand] table, so there are no papers to download by hand")
    rules = load_corpus_rules(protocol_path)
    calibration = load_calibration_list(protocol_path)
    exclude = frozenset(p.paper_id for p in calibration.papers) if calibration is not None else frozenset()
    priority = load_us_priority(protocol_path)
    out = Path(out_dir)
    for name in ("harvest.json", "candidates.jsonl"):
        if not (out / name).is_file():
            raise FileNotFoundError(name)
    candidates, harvest_record = read_candidates(out)
    if batch_only_pool(harvest_record):
        raise HandListError(f"this is a folder of the {BATCH_ONLY_POOLS[harvest_record['pool']]}, "
                            "which is drawn in batches only; it has no hand list")
    check_harvest_rules(harvest_record, rules)
    order = sample_plan(candidates, rules, exclude, priority)[0]
    by_id = {c.paper_id: c for c in candidates}
    slots = []
    for n, pid in enumerate(hand_slots(order, by_id, hand), start=1):
        c = by_id[pid]
        slots.append({"n": n, "paper_id": pid, "doi": c.doi, "journal_name": c.journal_name,
                      "year": c.publication_date[:4], "title": c.title, "pdf_url": c.pdf_url,
                      "doi_url": f"https://doi.org/{c.doi}" if c.doi else None})
    lock = batch._take_lock(out)
    try:
        write_bytes_atomic(out / "hand-list.html", hand_list_html(slots).encode("utf-8"))
        write_bytes_atomic(out / "hand-list.csv", hand_list_csv(slots).encode("utf-8-sig"))
        write_json(out / "hand-list.json", {
            "protocol_sha256": _sha256_of(protocol_path),
            "candidates_sha256": harvest_record["candidates_sha256"],
            "calibration_sha256": calibration.sha256 if calibration is not None else None,
            "us_terms_sha256": priority.terms.sha256 if priority is not None else None,
            "hosts": sorted(hand.hosts), "papers": hand.papers, "slots": slots,
            "created_utc": utc_stamp(now())})
    finally:
        lock.close()
    by_host: dict[str, int] = {}
    for s in slots:
        h = host_of(s["pdf_url"])
        by_host[h] = by_host.get(h, 0) + 1
    return HandListSummary(len(slots), dict(sorted(by_host.items())))


def plain_title(title):
    """A listed title as the owner reads it: tags removed, entities decoded."""
    return html.unescape(_TAGS.sub("", title)) if isinstance(title, str) else title


def _safe_cell(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_STARTS) else text


def hand_list_csv(slots) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(_CSV_COLUMNS)
    for s in slots:
        w.writerow([_safe_cell(v) for v in (s["n"], s["paper_id"], s["doi"], s["journal_name"], s["year"],
                                            plain_title(s["title"]), s["pdf_url"], s["doi_url"])])
    return buf.getvalue()


def _link(url, label: str) -> str:
    """A link for an http or https address only; anything else gives an empty cell."""
    if not isinstance(url, str) or host_of(url) is None:
        return ""
    return f'<a href="{html.escape(url.strip(), quote=True)}" rel="noopener noreferrer">{html.escape(label)}</a>'


def _cell(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


_NOTE = (
    "<h1>Papers to download by hand</h1>\n"
    "<p>These are the papers that the publishers do not let the program download. "
    "For each row below, open the \"PDF\" link and save the PDF into one new, empty folder. "
    "The files can have any file names.</p>\n"
    "<p>If a link shows a web page instead of the PDF, open the \"Article page\" link and use the PDF button "
    "on that page.</p>\n"
    "<p>When you have saved as many as you can, tell Claude the folder.</p>\n"
    "<p>If Claude cannot tell which paper a file is, it will ask you to rename the file to the name in the "
    "\"Name if asked\" column.</p>\n")


def hand_list_html(slots) -> str:
    rows = ["<tr><th>n</th><th>Journal</th><th>Year</th><th>Title</th><th>PDF</th><th>Article page</th><th>Name if asked</th></tr>"]
    for s in slots:
        rows.append("<tr>" + "".join(f"<td>{c}</td>" for c in (
            _cell(s["n"]), _cell(s["journal_name"]), _cell(s["year"]), _cell(plain_title(s["title"])),
            _link(s["pdf_url"], "PDF"), _link(s["doi_url"], "Article page"),
            _cell(f"{s['paper_id']}.pdf"))) + "</tr>")
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<title>Papers to download by hand</title>\n"
            "<style>body{font-family:sans-serif;margin:2em;max-width:70em}"
            "table{border-collapse:collapse}td,th{border:1px solid #999;padding:4px 8px;text-align:left;"
            "vertical-align:top}</style>\n</head>\n<body>\n" + _NOTE
            + "<table>\n" + "\n".join(rows) + "\n</table>\n</body>\n</html>\n")


# ------------------------------------------------------------------ the import

_RENAME = "rename it to its name in the list's \"Name if asked\" column, such as W123.pdf, and import again"
_NAME_ALONE = ("filed by its name alone: its first two pages show neither its DOI nor its title; "
               "check that it is the right file")
_UNREAD_NAME_ALONE = "filed by its name alone: its text could not be read; check that it is the right file"
MIN_TITLE_KEY = 30
_HOW = {"doi+title": "DOI and title", "title": "title", "name+doi+title": "name, DOI and title",
        "name+doi": "name and DOI", "name+title": "name and title", "name": "name alone"}


@dataclass(frozen=True)
class FileResult:
    name: str
    paper_id: str | None
    status: str                    # imported, unchanged, refused or skipped
    reason: str | None = None
    finding: str | None = None
    matched_by: str | None = None
    title: str | None = None
    note: str | None = None


@dataclass
class ImportSummary:
    results: list
    imported: int
    unchanged: int
    refused: int
    skipped: int
    missing: list
    slots: int
    lines: list                    # every line: one for each file, then the totals
    tail: list                     # the totals only


def title_key(text, markup=False) -> str:
    """Letters and digits only: accents and case dropped; for a listed title (markup=True) tags are removed and entities decoded."""
    if not isinstance(text, str):
        return ""
    if markup:
        text = html.unescape(_TAGS.sub("", text))
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def doi_shown(text: str, doi) -> bool:
    """The DOI appears whole: at most one white-space character between its characters, no digit before it, and not part of a longer one."""
    if not doi:
        return False
    body = r"\s?".join(re.escape(ch) for ch in doi)
    return re.search(r"(?<![0-9])" + body + r"(?![A-Za-z0-9])(?![.\-_/][A-Za-z0-9])", text,
                     re.I) is not None


def _short(title) -> str:
    t = plain_title(title)
    t = t if isinstance(t, str) and t.strip() else "no title listed"
    t = " ".join(t.split())
    return t if len(t) <= 80 else t[:77] + "..."


def _slot_of(name: str, data: bytes, ids, by_id) -> tuple:
    """(paper id, matched_by, note, None) for the slot a file is, or (None, None, None, the reason it is refused)."""
    def refuse(why): return None, None, None, why

    def who(p): return f'{p} ("{_short(by_id[p].title)}")'

    named = name[:-4] if name.lower().endswith(".pdf") and name[:-4] in ids else None
    try:
        raw = pdf_first_pages_text(data, 2)
    except Exception:
        raw = None
    if raw is None:
        if named is not None:
            return named, "name", _UNREAD_NAME_ALONE, None
        return refuse("no listed paper's DOI or title on its first two pages (its text could not be read); "
                      + _RENAME)
    text = _normalise(raw)
    key = title_key(text)
    shown = {}
    for p in sorted(ids):
        c = by_id[p]
        tk = title_key(c.title, markup=True)
        shown[p] = (doi_shown(text, c.doi), bool(tk) and tk in key)
    both = [p for p in sorted(ids) if all(shown[p])]
    some = [p for p in sorted(ids) if any(shown[p])]

    def what(p):
        return {(True, True): "the DOI and title", (True, False): "the DOI", (False, True): "the title"}[shown[p]]

    if named is not None:
        others = [p for p in some if p != named]
        if named not in both and [p for p in both if p != named]:
            o = [p for p in both if p != named][0]
            return refuse(f"its first two pages show the DOI and title of {who(o)} but not those of {named}; "
                          f"if it is that paper, rename the file to {o}.pdf and import again")
        if any(shown[named]):
            d, t = shown[named]
            return named, "name" + ("+doi" if d else "") + ("+title" if t else ""), None, None
        if others:
            return refuse("its first two pages show " + "; ".join(f"{what(o)} of {who(o)}" for o in others)
                          + f", and the DOI and title of {named} do not show; if it is "
                          + ("that paper" if len(others) == 1 else "one of them")
                          + f", rename the file to that paper's name, such as {others[0]}.pdf, and import again")
        return named, "name", _NAME_ALONE, None
    if len(both) == 1:
        return both[0], "doi+title", None, None
    if len(both) > 1:
        return refuse("matches more than one paper: " + ", ".join(who(p) for p in both) + "; " + _RENAME)
    if len(some) == 1:
        p = some[0]
        d, t = shown[p]
        if t and not d and len(title_key(by_id[p].title, markup=True)) >= MIN_TITLE_KEY:
            return p, "title", None, None
        return refuse(f"its first two pages show {what(p)} of {who(p)}, but not the rest, so the file may only cite "
                      f"that paper; if it is that paper, {_RENAME}")
    if len(some) > 1:
        return refuse("its first two pages show the DOI or title of more than one listed paper: "
                      + ", ".join(who(p) for p in some) + "; " + _RENAME)
    return refuse("no listed paper's DOI or title on its first two pages; if it is one of the listed papers, "
                  + _RENAME)


def _same_list(out: Path, slots: list[str]) -> None:
    path = out / "hand-list.json"
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        listed = [s["paper_id"] for s in data["slots"]]
    except (OSError, ValueError, KeyError, TypeError):
        listed = None
    if listed != slots:
        raise CorpusChanged("the hand list (hand-list.json) was made under other inputs than this sample; "
                            "make it again with corpus-hand-list, then import again")


def _read_marker(out: Path, pid: str) -> dict | None:
    path = out / "downloads" / f"{pid}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CorpusChanged(f"{pid}.json cannot be read") from None
    if not isinstance(data, dict) or data.get("paper_id") != pid or not isinstance(data.get("outcome"), str):
        raise CorpusChanged(f"{pid}.json is not a download record")
    return data


def _has_pdf(out: Path, pid: str) -> bool:
    m = _read_marker(out, pid)
    return m is not None and m.get("outcome") == "ok"


def import_hand(out_dir, folder, protocol_path, record_path, now=_utc_now, report=None) -> ImportSummary:
    """File the PDFs saved in ``folder`` as the download would, one hand slot for each PDF.

    ``report``, when given, is called with each file's line as soon as the file is decided.
    """
    out, folder = Path(out_dir), Path(folder)
    drawn = check_drawn_sample(out, protocol_path, record_path)
    hand = load_hand_rules(protocol_path)
    if hand is None:
        raise HandListError("the protocol has no [hand] table, so there are no papers to import by hand")
    slots = hand_slots(drawn.order, drawn.by_id, hand)
    if not all(SAFE_ID.fullmatch(p) for p in slots):
        raise CorpusChanged("the sample names a paper that is not a candidate")
    _same_list(out, slots)
    if not folder.is_dir():
        raise HandListError(f"the folder {folder.name!r} does not exist; tell Claude the folder where you saved the PDFs")
    _pdf_text_reader()
    for pid in slots:                                   # the folder's own records, before any saved file is read
        if _has_pdf(out, pid) and (out / "licence" / f"{pid}.json").exists():
            _licence_of(out, drawn.by_id[pid])
    ids = frozenset(slots)
    # checksum -> the slot whose ok marker names it; the first slot wins when two ok markers share a checksum,
    # which only markers written before one PDF was kept under one paper could do
    held: dict[str, str] = {}
    stored = set()                                      # slots that already have an ok marker
    for pid in slots:
        m = _read_marker(out, pid)
        if m is not None and m.get("outcome") == "ok" and isinstance(m.get("sha256"), str):
            held.setdefault(m["sha256"], pid)
            stored.add(pid)
    names = sorted(e.name for e in folder.iterdir() if e.is_file())
    lock = batch._take_lock(out)
    try:
        prepared: dict[str, object] = {}                # name -> Prepared or a refused FileResult
        for name in names:
            if name.lower().endswith(".pdf"):
                try:
                    prepared[name] = _prepare(folder / name, name, ids, drawn.by_id)
                except OSError as e:
                    prepared[name] = FileResult(name, None, "refused", f"this file could not be read ({e.strerror or 'file error'});"
                                                " check it and import again")
        group: dict[str, dict[str, list]] = {}          # slot -> checksum -> names, for slots with no PDF yet
        for name, x in prepared.items():
            if isinstance(x, Prepared) and x.pid not in stored:
                group.setdefault(x.pid, {}).setdefault(x.sha, []).append(name)
        clashing = {pid: sorted(n for v in by.values() for n in v) for pid, by in group.items() if len(by) > 1}
        results: list[FileResult] = []
        for name in names:
            x = prepared.get(name)
            if x is None:
                r = FileResult(name, None, "skipped", "not a .pdf file")
            elif isinstance(x, FileResult):
                r = x
            elif x.pid in clashing:
                r = FileResult(name, x.pid, "refused", f"two different files for {x.pid}: {', '.join(clashing[x.pid])}; "
                               "keep the article's PDF and import again")
            else:
                try:
                    r = _import_file(out, folder / name, x, drawn.by_id, held, now)
                except OSError as e:
                    r = FileResult(name, x.pid, "refused", f"this file could not be read or filed ({e.strerror or 'file error'});"
                                   " check it and import again")
            results.append(r)
            if report is not None:
                report(_result_line(r))
        counts = {k: sum(1 for r in results if r.status == k) for k in ("imported", "unchanged", "refused", "skipped")}
        missing = [p for p in slots if not _has_pdf(out, p)]
        unrecorded = sum(1 for r in results if r.status in ("imported", "unchanged") and r.finding is None
                         and r.note and "not recorded" in r.note)
        silent = []
        for p in slots:
            f = None if p in missing else _finding_of(out, drawn.by_id[p])
            if f is not None and f not in _ACCEPTING:
                silent.append(p)
        tail = _tail_lines(counts, missing, len(slots), silent, unrecorded)
        return ImportSummary(results, counts["imported"], counts["unchanged"], counts["refused"], counts["skipped"],
                             missing, len(slots), [_result_line(r) for r in results] + tail, tail)
    finally:
        lock.close()


@dataclass(frozen=True)
class Prepared:
    name: str
    pid: str
    how: str
    note: str | None
    sha: str


def _finding_of(out: Path, c):
    """The licence finding stored for a paper, or None when it cannot be read."""
    try:
        return _licence_of(out, c)[1]
    except (OSError, CorpusChanged):
        return None


def _prepare(path, name, ids, by_id):
    """Read one saved file and say which slot it is; a FileResult when it is refused."""
    def refuse(reason):
        return FileResult(name, None, "refused", reason)

    if path.stat().st_size > MAX_PDF_BYTES:
        return refuse(f"too large (over {MAX_PDF_BYTES // 1_000_000} MB), so it is not a paper's PDF; "
                      "save the paper's PDF again and import again")
    data = path.read_bytes()
    if not data.startswith(b"%PDF-"):
        return refuse("not a PDF (perhaps a web page saved as .pdf); open the paper's \"Article page\" link, "
                      "use its PDF button, save the PDF again and import again")
    pid, how, note, why = _slot_of(name, data, ids, by_id)
    if pid is None:
        return refuse(why)
    return Prepared(name, pid, how, note, hashlib.sha256(data).hexdigest())


def _import_file(out, path, x, by_id, held, now) -> FileResult:
    name, pid, sha = x.name, x.pid, x.sha

    def refuse(reason):
        return FileResult(name, pid, "refused", reason)

    c = by_id[pid]
    title = _short(c.title)

    def done(status, finding, extra=None):
        return FileResult(name, pid, status, None, finding, x.how, title,
                          "; ".join(y for y in (x.note, extra) if y) or None)

    def with_licence(status, extra=None):
        try:
            _, finding = _licence_of(out, c)
        except (OSError, CorpusChanged) as e:
            return done(status, None, "filed, but its licence check was not recorded "
                        f"({getattr(e, 'strerror', None) or e}); import again")
        return done(status, finding, extra)

    twin = held.get(sha)
    if twin is not None and twin != pid:
        return refuse(f'the same file is already filed as {twin} ("{_short(by_id[twin].title)}"); '
                      "keep one copy and import again")
    marker = _read_marker(out, pid)
    if marker is not None and marker.get("outcome") == "ok":
        stored = out / "pdf" / f"{pid}.pdf"
        try:
            have = hashlib.sha256(stored.read_bytes()).hexdigest()
        except OSError:
            have = None
        if have is None or have != marker.get("sha256"):
            return refuse(f"the PDF already stored for {pid} does not match its record; run corpus-verify")
        if have != sha:
            return refuse(f"{pid} already has another PDF; if this one is the right one, tell Claude")
        return with_licence("unchanged", "the same file is already filed")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return refuse("this file changed while it was being imported; import again")
    rel = f"pdf/{pid}.pdf"
    removed = []
    for label, stale in (("licence", out / "licence" / f"{pid}.json"), ("screen", out / "screen" / f"{pid}.json")):
        if stale.exists():
            stale.unlink()                              # left by a PDF that no record names
            removed.append(label)
    try:
        write_bytes_atomic(out / rel, data)
        write_json(out / "downloads" / f"{pid}.json", {
            "paper_id": pid, "url": c.pdf_url, "retrieved_utc": utc_stamp(now()), "outcome": "ok",
            "http_status": None, "content_type": "application/pdf", "final_host": None, "bytes": len(data),
            "sha256": sha, "file": rel, "source": "hand", "imported_from": name, "matched_by": x.how})
    except OSError as e:
        return refuse(f"its PDF or record could not be written ({e.strerror or 'file error'}); import again")
    held[sha] = pid
    return with_licence("imported", ("removed leftover " + " and ".join(removed) + " records") if removed else None)


def _licence_words(finding: str | None) -> str:
    if finding in _ACCEPTING:
        return f"licence check: {finding}, it counts"
    if finding == "pdf_differs":
        return "licence check: pdf_differs, the PDF names another licence, so it does not count"
    return f"licence check: {finding}, its text could not be read, so it does not count"


def _result_line(r) -> str:
    if r.status == "skipped":
        return f"{r.name}: skipped ({r.reason})"
    if r.status == "refused":
        return f"{r.name}: {r.paper_id or '(no paper)'} refused: {r.reason}"
    how = f", matched by {_HOW[r.matched_by]}" if r.matched_by else ""
    line = f'{r.name}: {r.paper_id} {r.status}{how}: "{r.title}"'
    if r.finding:
        line += f" ({_licence_words(r.finding)})"
    if r.note:
        line += f" - {r.note}"
    return line


def _tail_lines(counts, missing, total, silent, unrecorded) -> list[str]:
    lines = [f"imported: {counts['imported']}, unchanged: {counts['unchanged']}, "
             f"refused: {counts['refused']}, skipped: {counts['skipped']}"]
    if missing:
        lines.append(f"{len(missing)} of {total} hand papers still need a PDF: {', '.join(missing)}")
        if silent:
            lines.append(f"{len(silent)} of the PDFs filed do not count (licence): {', '.join(silent)}")
    elif silent:
        lines.append(f"all {total} hand papers have a PDF, but {len(silent)} of them do not count (licence): "
                     + ", ".join(silent))
    else:
        lines.append(f"all {total} hand papers have a PDF")
    if unrecorded:
        lines.append(f"{unrecorded} filed without a recorded licence check: import again to record it.")
    if counts["refused"]:
        lines.append("Fix the refused files as described above and run corpus-import again.")
    if counts["imported"] or counts["unchanged"]:
        lines.append("Next: run corpus-download again; it counts the papers filed here.")
    return lines

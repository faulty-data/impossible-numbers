"""The paper page: every table the tables folder holds for a paper, each with one state. No table is
left off and none is called passing without an outcome. Nothing of the screens the routing made is shown."""
from __future__ import annotations

import html
import json
from pathlib import Path

from ..batch import _json_text, _write_atomic
from ..calib.score import CLEAN_ONE_READING, STATUS_WORDS, _papers_not_read

NO_TEXT_LAYER = "forwarded to the readers without routing (no text layer)"
PAPER_NOT_READ = "not checked (the paper could not be read)"


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _tier_of(run_dir: Path, flag_id: str) -> str:
    rec = _load(run_dir / "verified" / f"{flag_id}.json")
    if not isinstance(rec, dict) or "tier" not in rec:
        return "not verified"
    return "no tier" if rec["tier"] is None else str(rec["tier"])


def _state(tables_dir: Path, run_dir: Path, entry: dict) -> tuple[str, list[dict]]:
    pair = entry["pair_id"]
    cut = entry.get("cut")
    if cut == "too_many_parts":
        return "not checked (the table was not cut in full)", []
    if cut != "ok":
        return "not checked (the table could not be cut)", []
    route_path = tables_dir / "routes" / f"{pair}.json"
    if route_path.exists():
        route = _load(route_path)
        if not isinstance(route, dict):
            return "not checked (the routing record could not be read)", []
    elif (run_dir / "outcomes" / f"{pair}.json").is_file():   # no routing file: the run's own outcome speaks
        route = {"forwarded": True}
    else:
        return "not checked (not routed)", []
    if route.get("forwarded") is not True:
        if route.get("kind") is None:
            return "not checked (routing reply unreadable)", []
        return "not checked (routed as other)", []
    extra = f"; {NO_TEXT_LAYER}" if route.get("no_text_layer") else ""
    outcome_path = run_dir / "outcomes" / f"{pair}.json"
    if not outcome_path.exists():
        return "not checked (not read)" + extra, []
    outcome = _load(outcome_path)
    if not isinstance(outcome, dict) or "status" not in outcome:
        return "not checked (the outcome record could not be read)" + extra, []
    status = outcome["status"]
    if status == "clean" and outcome.get("split_flags"):    # as calib.score counts it
        status = CLEAN_ONE_READING
    flags = [{"flag_id": f["flag_id"], "tier": _tier_of(run_dir, f["flag_id"])}
             for f in outcome.get("flags") or [] if isinstance(f, dict) and "flag_id" in f]
    return STATUS_WORDS.get(status, str(status)) + extra, flags


def _entries(tables_dir: Path, paper_id: str) -> list | None:
    """The entries of the paper's regions file, or None when the file cannot be read."""
    record = _load(Path(tables_dir) / "regions" / f"{paper_id}.json")
    if not isinstance(record, dict) or not isinstance(record.get("tables"), list):
        return None
    return record["tables"]


def paper_states(tables_dir: Path, run_dir: Path, paper_id: str) -> list[dict]:
    """One dict per table of the paper, in the order its regions file gives."""
    tables_dir, run_dir = Path(tables_dir), Path(run_dir)
    entries = _entries(tables_dir, paper_id)
    if entries is None:
        return [{"table_id": None, "label": None, "flags": [],
                 "state": "not checked (the list of the paper's tables could not be read)"}]
    out = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("pair_id"), str):
            out.append({"table_id": None, "label": None, "flags": [],
                        "state": "not checked (this table's entry could not be read)"})
            continue
        state, flags = _state(tables_dir, run_dir, entry)
        out.append({"table_id": entry["pair_id"], "label": entry.get("label"), "state": state, "flags": flags})
    return out


def _page_html(paper_id: str, states: list[dict], count: int | None) -> str:
    e = html.escape
    heading = ("the list of its tables could not be read" if count is None
               else f"{count} table" + ("" if count == 1 else "s"))
    rows = []
    for s in states:
        flags = "".join(f"<li>{e(f['flag_id'])}, tier: {e(f['tier'])}</li>" for f in s["flags"])
        rows.append(f"<tr><td>{e(s['table_id'] or '')}</td><td>{e(s['state'])}</td>"
                    f"<td>{'<ul>' + flags + '</ul>' if flags else ''}</td></tr>\n")
    return ('<div class="paper">\n'
            f'<h2>Paper {e(paper_id)}: {heading}</h2>\n'
            '<table class="tables"><tr><th>Table</th><th>State</th><th>Flags</th></tr>\n'
            + "".join(rows) + '</table>\n</div>')


def write_paper_pages(tables_dir: Path, run_dir: Path) -> int:
    """`papers/<paper_id>.json` and `.html` under the run folder, one per regions file and one per paper
    the cut could not read (cut.json's papers_not_read) that has none; the count written."""
    tables_dir, run_dir = Path(tables_dir), Path(run_dir)
    folder = tables_dir / "regions"
    count = 0
    for paper_id in sorted(_papers_not_read(tables_dir)):
        if (folder / f"{paper_id}.json").exists() or not paper_id or Path(paper_id).name != paper_id:
            continue
        states = [{"table_id": None, "label": None, "flags": [], "state": PAPER_NOT_READ}]
        out = run_dir / "papers"
        out.mkdir(parents=True, exist_ok=True)
        _write_atomic(out / f"{paper_id}.json", _json_text({"paper_id": paper_id, "table_count": None, "tables": states}))
        _write_atomic(out / f"{paper_id}.html", _page_html(paper_id, states, None) + "\n")
        count += 1
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if path.name.startswith("."):
            continue
        paper_id = path.stem
        states = paper_states(tables_dir, run_dir, paper_id)
        entries = _entries(tables_dir, paper_id)
        n_tables = None if entries is None else len(entries)
        out = run_dir / "papers"
        out.mkdir(parents=True, exist_ok=True)
        _write_atomic(out / f"{paper_id}.json", _json_text({"paper_id": paper_id, "table_count": n_tables, "tables": states}))
        _write_atomic(out / f"{paper_id}.html", _page_html(paper_id, states, n_tables) + "\n")
        count += 1
    return count

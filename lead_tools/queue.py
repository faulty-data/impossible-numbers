"""Build the queue from the lead files: python3 -m lead_tools.queue <root> <out.jsonl>"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter

from lead_tools.schema import STEPS, validate_lead


def _str(v) -> str:
    return v if isinstance(v, str) else ""


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _row(path: str, root: str) -> dict:
    """One queue row for one lead file; a field of the wrong type is given as ""."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        problems = validate_lead(data)
    except (OSError, ValueError, RecursionError):
        data, problems = None, ["not valid JSON"]
    lead = _dict(data)
    status = _dict(lead.get("status"))
    row = {"id": _str(lead.get("id")), "doi": _str(_dict(lead.get("paper")).get("doi")),
           "kind": _str(lead.get("kind")), "source_scan": _str(lead.get("source_scan")),
           "valid": not problems, "problems": problems,
           "folder": os.path.relpath(os.path.dirname(path), root).replace(os.sep, "/")}
    for step in STEPS:
        row[step] = _str(_dict(status.get(step)).get("result"))
    return row


def build_queue(root: str) -> list[dict]:
    """A row for every file named lead.json under root, sorted by id and then folder."""
    rows = [_row(os.path.join(folder, "lead.json"), root)
            for folder, _, files in os.walk(root) if "lead.json" in files]
    return sorted(rows, key=lambda r: (r["id"], r["folder"]))


def summary(rows: list[dict]) -> str:
    """One line: the number of leads, the number valid, and how many have each result at each step."""
    parts = [f"leads: {len(rows)}", f"valid: {sum(r['valid'] for r in rows)}"]
    for step in STEPS:
        for result, n in sorted(Counter(r[step] for r in rows if r[step]).items()):
            parts.append(f"{step} {' '.join(result.split())}: {n}")
    return "; ".join(parts)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: python3 -m lead_tools.queue <root> <out.jsonl>", file=sys.stderr)
        return 2
    root, out = args
    if not os.path.isdir(root):
        print(f"{root} is not a folder; nothing was written", file=sys.stderr)
        return 2
    rows = build_queue(root)
    with open(out, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(row) + "\n" for row in rows)
    print(summary(rows).encode("utf-8", "backslashreplace").decode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

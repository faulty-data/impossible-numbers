"""Counts of pool 7 so far, from results.jsonl. Usage: python tally.py <work dir>"""
import json, sys
from collections import Counter
from pathlib import Path
w = Path(sys.argv[1]); rows = [json.loads(l) for l in open(w / "results.jsonl", encoding="utf-8")]
skip = Counter(r["result"].get("skipped") for r in rows if r["result"].get("skipped"))
read = [r for r in rows if not r["result"].get("skipped")]
flags = Counter(); leads = Counter(); large = []; dsets = set(); papers = set()
for r in read:
    for m in r["result"].get("matches", []):
        if m["outcome"] == "flagged":
            (leads if m["rule"] in ("multiple", "shift") else flags)[m["rule"]] += 1
    for s in r["result"].get("duplicates", []):
        if s.get("large"):
            large.append((r["dataset_doi"], r["paper_doi"], r["name"], s["sheet"], s["duplicated"], s["compared"]))
    if r.get("flagged"):
        dsets.add(r["dataset_doi"]); papers.add(r["paper_doi"])
print(json.dumps({"files_done": len(rows), "files_read": len(read), "datasets_done": len({r["dataset_doi"] for r in rows}),
                  "skipped": dict(skip), "flags": dict(flags), "leads": dict(leads),
                  "files_with_a_flag_or_lead": sum(1 for r in read if r.get("flagged")),
                  "datasets_with_a_flag_or_lead": len(dsets), "papers": len(papers),
                  "large_duplicate_sheets": large}, indent=1))

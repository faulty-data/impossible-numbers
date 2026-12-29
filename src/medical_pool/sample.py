"""The order of a pool 5 part: version 1's order (item A3 of the medical pool section): the same eligibility
checks, the seeded order of the [corpus] table, and papers about the United States first (title and abstract)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from table_check.corpus import write_json, write_jsonl
from table_check.corpus.calibration import load_calibration_list
from table_check.corpus.openalex import candidate_from_dict
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.sample import sample_plan
from table_check.corpus.usdata import load_us_priority

PROTOCOL = Path(__file__).resolve().parents[2] / "protocol" / "protocol.toml"


def read(out: Path):
    h = json.loads((out / "harvest.json").read_text(encoding="utf-8"))
    data = (out / "candidates.jsonl").read_bytes()
    if hashlib.sha256(data).hexdigest() != h["candidates_sha256"]:
        raise ValueError("candidates.jsonl changed after the harvest")
    cands = [candidate_from_dict(json.loads(l)) for l in data.decode("utf-8").split("\n") if l.strip()]
    return cands, h


def plan(out: Path):
    cands, h = read(out)
    rules = load_corpus_rules(PROTOCOL)
    cal = load_calibration_list(PROTOCOL)
    exclude = frozenset(p.paper_id for p in cal.papers) if cal else frozenset()
    priority = load_us_priority(PROTOCOL)
    order, ineligible, screens = sample_plan(cands, rules, exclude, priority)
    return cands, h, rules, priority, order, ineligible, screens


def draw(out_dir) -> dict:
    out = Path(out_dir)
    if (out / "sample.json").exists():
        raise FileExistsError("this folder already holds a sample")
    cands, h, rules, priority, order, ineligible, screens = plan(out)
    counts = {k: sum(1 for x in screens.values() if x.cls == k) for k in ("us", "not_us", "unclear")}
    write_jsonl(out / "us_screen.jsonl", [{"paper_id": p, "class": screens[p].cls, "us": list(screens[p].us),
                                            "other": list(screens[p].other)} for p in sorted(screens)])
    rec = {"pool": "pool5", "part": h["part"], "seed": rules.seed, "licences": list(rules.licences),
           "versions": list(rules.versions), "from_date": rules.from_date,
           "protocol_sha256": hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
           "candidates_sha256": h["candidates_sha256"], "candidates": len(cands), "eligible": len(order),
           "ineligible": ineligible, "us_priority": {"us_first": priority.us_first,
                                                     "terms_sha256": priority.terms.sha256, **counts},
           "order": order}
    write_json(out / "sample.json", rec)
    return {k: v for k, v in rec.items() if k != "order"}

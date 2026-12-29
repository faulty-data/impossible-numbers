"""Measuring Text Check on made-up sentences with known answers (task 5)."""
from __future__ import annotations

from .extract import extract
from .recompute import classify

KEYS = ("honest", "honest_flagged", "honest_not_found", "planted_gross", "planted_gross_caught", "planted_minor",
        "planted_minor_found_inconsistent", "planted_minor_flagged")


def _verdict(sentence: str):
    found = extract(sentence, "body")
    if len(found) != 1:
        return None
    v = classify(found[0], one_tailed_paper=False)
    return None if v.status == "skip" else v


def measure(items) -> dict:
    """Counts by truth: an item is found when exactly one test is read from it and that test is not skipped."""
    m = {k: 0 for k in KEYS}
    for item in items:
        v = _verdict(item.sentence)
        if item.truth == "honest":
            m["honest"] += 1
            if v is None:
                m["honest_not_found"] += 1
            elif v.status == "gross":
                m["honest_flagged"] += 1
        elif item.truth == "planted_gross":
            m["planted_gross"] += 1
            if v is not None and v.status == "gross":
                m["planted_gross_caught"] += 1
        elif item.truth == "planted_minor":
            m["planted_minor"] += 1
            if v is not None and v.status in ("inconsistent", "gross"):
                m["planted_minor_found_inconsistent"] += 1
            if v is not None and v.status == "gross":
                m["planted_minor_flagged"] += 1
        else:
            raise ValueError(f"unknown truth: {item.truth!r}")
    return m


def gate(m: dict) -> bool:
    return (m["honest_not_found"] == 0 and m["honest_flagged"] == 0 and m["planted_minor_flagged"] == 0
            and m["planted_gross_caught"] == m["planted_gross"]
            and m["planted_minor_found_inconsistent"] == m["planted_minor"])


def failures(items) -> list[tuple[str, str, str]]:
    """The items that break the gate, with what was read: for looking into a failed calibration."""
    out = []
    for item in items:
        v = _verdict(item.sentence)
        status = "not_found" if v is None else v.status
        bad = ((item.truth == "honest" and status in ("not_found", "gross"))
               or (item.truth == "planted_gross" and status != "gross")
               or (item.truth == "planted_minor" and status not in ("inconsistent",)))
        if bad:
            out.append((item.truth, status, item.sentence))
    return out

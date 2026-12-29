"""Measuring Part A on made-up sentences with known answers, and its gates."""
from __future__ import annotations

from .run import check_abstract
from .settings import Settings

SEEDS = (41, 73, 99, 7, 123, 2026)
HONEST, HELD, PLANTED = 3000, 1000, 500

KEYS = ("honest", "honest_tested", "honest_flagged", "held", "held_stopped", "held_flagged", "planted",
        "planted_caught", "planted_outside_rule", "ties", "ties_flagged")


def measure(items, settings: Settings) -> dict:
    m = dict.fromkeys(KEYS, 0)
    for item in items:
        got = check_abstract(item.sentence, settings)
        flagged = bool(got["flags"])
        m[item.truth] += 1
        if item.truth == "planted":
            m["planted_caught"] += flagged
            # A planted p-value that shares its sentence with another result is outside the rule by design
            # (run.py): it is counted here, never flagged, and left out of the catch gate.
            m["planted_outside_rule"] += (not flagged and "p not alone in its sentence" in got["not_tested"])
        else:
            m[f"{item.truth}_flagged"] += flagged
        if item.truth == "honest":
            m["honest_tested"] += got["tested"] == 1
        if item.truth == "held":
            m["held_stopped"] += got["not_tested"].get("hold-back word", 0) == 1
        if item.tie:
            m["ties"] += 1
            m["ties_flagged"] += flagged
    return m


def gates(m: dict) -> list[tuple[str, bool]]:
    return [
        ("honest sentences flagged, at most 1 in 100",
         100 * (m["honest_flagged"] + m["held_flagged"]) <= m["honest"] + m["held"]),
        ("planted sentences caught, at least 95 in 100", 100 * m["planted_caught"] >= 95 * (m["planted"] - m["planted_outside_rule"])),
        ("no sentence flagged for a limit printed as 1.00 or p = .05", m["ties_flagged"] == 0),
    ]


def failures(items, settings: Settings) -> list[tuple[str, str]]:
    """The sentences read wrongly, for looking into a failed gate."""
    return [(i.truth, i.sentence) for i in items
            if bool(check_abstract(i.sentence, settings)["flags"]) != (i.truth == "planted")]

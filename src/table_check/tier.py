"""Tier assignment by rule. A model never decides a tier."""
from __future__ import annotations

from dataclasses import dataclass

from .checks.base import Flag
from .runner import TableOutcome


@dataclass(frozen=True)
class Verification:
    reread_matches: bool | None = None
    innocent_explanation_found: bool | None = None
    correction_on_record: bool | None = None
    published_version: bool | None = None
    hypothesis_quote: str | None = None


def assign_tier(flag: Flag, outcome: TableOutcome, v: Verification) -> int | None:
    """Tier 1 only if every condition holds; any unknown counts as not met."""
    if outcome.status != "flags" or flag not in outcome.flags:
        return None
    if not (v.reread_matches is True
            and v.innocent_explanation_found is False
            and v.correction_on_record is False
            and v.published_version is True):
        return None
    if (flag.crosses_line and isinstance(v.hypothesis_quote, str)
            and v.hypothesis_quote.strip()):
        return 2
    return 1


def is_tier2_candidate(flag: Flag, outcome: TableOutcome, v: Verification, params=None) -> bool:
    """A Tier 1 flag whose claimed significance is on the wrong side of the significance line but for
    which no hypothesis quote was found (loosened rule, params.tier2_candidate_on_crossing). It goes to the
    owner's queue first; Tier 2 proper, and the outside reader, still need the quote."""
    if params is not None and not getattr(params, "tier2_candidate_on_crossing", False):
        return False
    return assign_tier(flag, outcome, v) == 1 and bool(flag.crosses_line)

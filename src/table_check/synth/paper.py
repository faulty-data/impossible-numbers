"""The paper text the innocent-explanation read is given for a synthetic table, and the missed-note
cases made from an honest table.

A synthetic table has no paper. For the measurement of the innocent read it gets a short one: a title,
two fixed methods sentences, the table's caption and the table's notes as printed under it. With
`explain` the table's notes are also stated as a methods sentence, as a paper that explains its own
table would state them. The text says nothing else about the table: no value of it, and nothing
about how it was made.
"""
from __future__ import annotations

from dataclasses import fields, replace

from ..checks.base import Flag
from ..model import Table, TableNotes, resolve_paren_roles
from ..params import Params
from ..runner import _checks, _counted, run_table
from ..verify.prompts import clean_data

TITLE = "Social Conditions and Outcomes in a Survey of Adults"
METHODS = ("The data come from a survey of adults living in several cities.",
           "The table below reports the estimates discussed in this section.")
# Kept as the table's notes say them in every case: the quote is what the paper is made from, and
# the star legend is printed under the table.
KEPT_FIELDS = ("quote", "star_legend")


def _sentence(text: str) -> str:
    return " ".join(clean_data(text).split())


def synthetic_paper(table: Table, explain: bool) -> str:
    """The paper's text: title, methods (with the notes as a sentence when `explain`), the caption
    and the notes under the table. Tag-like text is removed from the notes."""
    quote = _sentence(table.notes.quote)
    methods = " ".join(METHODS + ((quote,) if explain and quote else ()))
    parts = [TITLE, "Methods", methods, "Results", f"Table {_sentence(table.table_id)}."]
    if quote:
        parts.append(quote)
    return "\n\n".join(parts) + "\n"


def table_flags(table: Table, params: Params) -> list[Flag]:
    """The five checks' flags on the table under its notes (paren roles resolved), without the
    understatements the status sets aside: the flags a table's outcome lists, before rule 3."""
    return _counted(_checks(resolve_paren_roles(table), params).flags, params)[0]


# Why a run would list none of a table's flags, by the status run_table gives it.
SET_ASIDE = {"incoherent": "stopped by the coherence check", "exception": "held by rule 3"}


def listed_flags(table: Table, params: Params) -> tuple[list[Flag], str | None]:
    """The flags a run lists for the table, read alike by both readers: run_table's flags when its
    status is "flags" (coherence and rule 3 applied), with None; else no flag and why (SET_ASIDE, or
    the status)."""
    outcome = run_table(table, table, params)
    if outcome.status == "flags":
        return list(outcome.flags), None
    return [], SET_ASIDE.get(outcome.status, f"status {outcome.status}")


def new_flags(table: Table, notes: TableNotes, params: Params) -> list[Flag]:
    """The flags the table raises under `notes` that it does not raise under its own notes."""
    own = {f.flag_id for f in table_flags(table, params)}
    return [f for f in table_flags(replace(table, notes=notes), params) if f.flag_id not in own]


def missed_note_cases(table: Table, params: Params) -> list[tuple[str, TableNotes]]:
    """Each note field of the table that differs from its default (the quote and the star legend
    kept), reset alone to its default, when the reset raises a flag the table's own notes do not;
    named by the field, in the order of TableNotes."""
    default = TableNotes()
    out: list[tuple[str, TableNotes]] = []
    for f in fields(TableNotes):
        if f.name in KEPT_FIELDS or getattr(table.notes, f.name) == getattr(default, f.name):
            continue
        notes = replace(table.notes, **{f.name: getattr(default, f.name)})
        if new_flags(table, notes, params):
            out.append((f.name, notes))
    return out

"""Code tests an explanation the innocent read reports.

The innocent read names the table note its explanation changes (a field of TableNotes) and the value
the paper states for it. Code sets that note in both readings' notes, runs the table again as a run
does (run_table: the gate, coherence, the five checks, rule 3), and the explanation clears the flag
only when no standing flag of the same check remains on the same cells. A model's say-so alone never
stops a flag of a kind a note can express.

Two kinds of explanation cannot be written as a note: rounding or truncation, and "other". One of
those given with no note counts untested, the paper's way. Any other kind given with no note is not
specific enough to test and does not count.
"""
from __future__ import annotations

import re
from dataclasses import replace
from decimal import Decimal, InvalidOperation

from ..checks.base import Flag
from ..model import Table
from ..params import Params
from ..reading.reply import InvalidReply
from ..runner import run_table

NONE = "none"

# The fields an explanation may change, and the values each takes, as the reply states them.
_CHOICES = {
    "parens_hold": ("se", "t", "z", "p", "ci"),
    "test_dist": ("t", "z"),
    "coef_scale": ("linear", "odds_ratio", "exp", "standardized"),
    "ci_method": ("wald", "normal", "t", "bootstrap", "profile", "other"),
    "inference": ("wald", "bootstrap", "permutation", "bayesian", "adjusted", "other"),
    "percent_base": ("column", "row"),
    "imputed": ("true", "false"),
    "weighted": ("true", "false"),
    "tails": ("1", "2"),
}
NOTE_FIELDS = tuple(_CHOICES) + ("n", "ci_level", "significance_line", "star_legend", "integer_rows",
                                 "binary_rows")

# Kinds that cannot be written as a note; given with no note they count untested.
UNTESTABLE_KINDS = ("rounding_or_truncation", "other")

_LEGEND_PAIR = re.compile(r"^\s*([^=;\s]+)\s*=\s*([0-9.]+)\s*$")


def _level(v: str, name: str) -> float:
    try:
        d = Decimal(v.strip())
    except InvalidOperation:
        raise InvalidReply(f"{name} must be a number between 0 and 1") from None
    if not (0 < d < 1):
        raise InvalidReply(f"{name} must be a number between 0 and 1")
    return float(d)


def parse_note_value(field: str, value):
    """The value a reply states for a note field, as the note holds it; InvalidReply when it is not
    one the field takes. integer_rows takes a whole number of items of 1 or more; binary_rows takes
    "no" (the flagged rows are not coded 0 or 1); n a whole number of 1 or more; ci_level and
    significance_line a number between 0 and 1; star_legend pairs such as "*=0.10; **=0.05"."""
    if field not in NOTE_FIELDS:
        raise InvalidReply("note_field is not one of the note fields")
    if not isinstance(value, str) or not value.strip():
        raise InvalidReply("note_value must be a string when note_field names a note")
    v = value.strip()
    if field in _CHOICES:
        low = v.casefold()
        if low not in _CHOICES[field]:
            raise InvalidReply(f"note_value for {field} must be one of " + ", ".join(_CHOICES[field]))
        if field in ("imputed", "weighted"):
            return low == "true"
        if field == "tails":
            return int(low)
        return low
    if field in ("n", "integer_rows"):
        digits = v.replace(",", "")
        if not digits.isdigit() or int(digits) < 1:
            raise InvalidReply(f"note_value for {field} must be a whole number of 1 or more")
        return int(digits)
    if field in ("ci_level", "significance_line"):
        return _level(v, field)
    if field == "binary_rows":
        if v.casefold() != "no":
            raise InvalidReply("note_value for binary_rows must be no")
        return "no"
    legend = {}
    for part in v.split(";"):
        m = _LEGEND_PAIR.match(part)
        if m is None or m.group(1) in legend:
            raise InvalidReply("note_value for star_legend must be pairs such as *=0.10; **=0.05")
        legend[m.group(1)] = _level(m.group(2), "a star level")
    return legend


def apply_note_change(table: Table, rows: tuple[str, ...], field: str, value) -> Table:
    """The table with one note changed. n sets the sample size for all rows; integer_rows and
    binary_rows change the entries of the flagged rows only."""
    notes = table.notes
    if field == "n":
        notes = replace(notes, n=value, n_scope="all_rows")
    elif field == "integer_rows":
        notes = replace(notes, integer_rows={**notes.integer_rows, **{r: value for r in rows}})
    elif field == "binary_rows":
        notes = replace(notes, binary_rows={k: v for k, v in notes.binary_rows.items() if k not in rows})
    else:
        notes = replace(notes, **{field: value})
    return replace(table, notes=notes)


def _cells(f: Flag) -> frozenset[tuple[str, str]]:
    return frozenset((k.row, k.col) for k in f.cells)


def explanation_clears(flag: Flag, a: Table, b: Table, field: str, value, params: Params) -> bool:
    """True when, with the note changed in both readings, the run raises no flag of the flag's check
    on the flag's cells (row and column; a parens note can change a cell's role), counting flags held
    by rule 3 and understatements set aside: the numbers are still impossible under the stated note.
    A note under which the table no longer hangs together does not clear the flag: the table
    contradicts it. A note under which the check is not run (for example bootstrap inference, or
    weights for GRIM) clears it, as a run under that note would test nothing there."""
    rows = tuple(dict.fromkeys(k.row for k in flag.cells))
    out = run_table(apply_note_change(a, rows, field, value), apply_note_change(b, rows, field, value), params)
    if out.status == "incoherent":
        return False
    raised = out.flags + out.held_flags + out.set_aside_flags
    return not any(f.check == flag.check and _cells(f) == _cells(flag) for f in raised)

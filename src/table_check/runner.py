"""Run one table through gate, coherence, the five checks and the three rules.

When the two readings state the notes differently, coherence and the checks run under each
reading's notes, and a flag stands only when both runs raise it."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

from .checks import CHECKS
from .checks.base import CONVENTION_REASONS, LOOSE_UNDER, CheckType, Flag, with_loosened
from .coherence import hangs_together
from .gate import GateResult, agree, norm_label
from .model import CellKey, Role, Table, TableNotes, resolve_paren_roles
from .params import Params

Status = Literal["disagreed", "incoherent", "skipped_unexplained", "untestable",
                 "clean", "flags", "exception"]

# Checks whose "under" flags say the paper claims less than its numbers support.
_UNDERSTATEMENT_CHECKS = frozenset({CheckType.STARS, CheckType.TEST_STAT})

_BOTH_LINE = ("The two readings state the notes differently ({fields}); "
              "this flag holds under the notes of each.")


@dataclass
class TableOutcome:
    paper_id: str
    table_id: str
    status: Status
    flags: list[Flag]
    held_flags: list[Flag]
    set_aside_flags: list[Flag]
    tested: int
    skipped: dict[str, int]
    gate: GateResult
    table: Table | None
    problems: list[str] = field(default_factory=list)
    # With split notes: the number of flags of either run that the other run did not raise.
    split_unmatched: int = 0
    notes_fields: list[str] = field(default_factory=list)
    # Those flags themselves, each with the reading whose notes raised it ("A" or "B"). They are
    # not flags of the table; they are kept so that they can be looked at.
    split_flags: list[tuple[str, Flag]] = field(default_factory=list)


@dataclass
class _Run:
    """The five checks over one table: their flags, what each check tested and why they skipped."""
    flags: list[Flag]
    tested_by: dict[CheckType, int]
    skipped: dict[str, int]

    @property
    def tested(self) -> int:
        return sum(self.tested_by.values())


def _checks(table: Table, params: Params) -> _Run:
    run = _Run([], {}, {})
    for check in CheckType:
        res = CHECKS[check](table, params)
        run.flags.extend(res.flags)
        run.tested_by[check] = res.tested
        for reason, n in res.skipped.items():
            run.skipped[reason] = run.skipped.get(reason, 0) + n
    return run


def _outcome(a: Table, gate: GateResult, status: Status, table: Table | None = None, *,
             flags=(), held=(), aside=(), tested=0, skipped=None, problems=(),
             split=()) -> TableOutcome:
    return TableOutcome(a.paper_id, a.table_id, status, list(flags), list(held), list(aside),
                        tested, dict(skipped or {}), gate, table, list(problems), len(split),
                        list(gate.notes_fields), list(split))


def run_table(a: Table, b: Table, params: Params) -> TableOutcome:
    gate = agree(a, b)
    if gate.status != "ok" or gate.table is None:
        return _outcome(a, gate, "disagreed",
                        problems=[f"The two transcriptions did not agree: {gate.status}."])

    table = resolve_paren_roles(gate.table)
    coh = hangs_together(table, params)
    if gate.notes_b is None:
        if not coh.ok:
            return _outcome(a, gate, "incoherent", table, problems=coh.problems)
        return _concluded(a, gate, table, _checks(table, params), params)

    # The readings state the notes differently: the checks run under each reading's notes,
    # and only what holds under both stands. The outcome's table is the A-notes run's.
    notes_b = _in_labels_of(gate.table, gate.notes_b)
    table_b = resolve_paren_roles(replace(gate.table, notes=notes_b))
    coh_b = hangs_together(table_b, params)
    if not (coh.ok and coh_b.ok):
        problems = ([f"Under reading A's notes: {p}" for p in coh.problems]
                    + [f"Under reading B's notes: {p}" for p in coh_b.problems])
        return _outcome(a, gate, "incoherent", table, problems=problems)
    run_a, run_b = _checks(table, params), _checks(table_b, params)
    standing, alone = _held_by_both(run_a.flags, run_b.flags, _paren_keys(gate.table, table),
                                    _paren_keys(gate.table, table_b), gate.notes_fields)
    # Each check counts only as many relations as it tested under both readings' notes.
    tested_by = {c: min(run_a.tested_by[c], run_b.tested_by[c]) for c in CheckType}
    skipped = {r: max(run_a.skipped.get(r, 0), run_b.skipped.get(r, 0))
               for r in {**run_a.skipped, **run_b.skipped}}
    # Rule 3 under either reading's notes alone holds the table: readings that split on the
    # notes are the case it exists for.
    held = any(_is_exception(len(_counted(r.flags, params)[0]), r.tested, params)
               for r in (run_a, run_b))
    return _concluded(a, gate, table, _Run(standing, tested_by, skipped), params, alone, held)


def _in_labels_of(table: Table, notes: TableNotes) -> TableNotes:
    """Reading B's notes keyed by the agreed table's labels. The gate leaves a key of
    binary_rows, integer_rows or df as B printed it, or rewrites it to A's label normalised,
    while the checks look a key up as the table prints the label. A label of the table that a
    key names in another form (equal after norm_label) gets that key's value, when every key
    naming it gives one value; otherwise it gets none."""
    def keyed(d: dict, labels: list[str]) -> dict:
        out = dict(d)
        for label in labels:
            if label not in d:
                values = {v for k, v in d.items() if norm_label(k) == norm_label(label)}
                if len(values) == 1:
                    out[label] = values.pop()
        return out

    rows, cols = table.rows(), table.cols()
    return replace(notes, binary_rows=keyed(notes.binary_rows, rows),
                   integer_rows=keyed(notes.integer_rows, rows), df=keyed(notes.df, cols))


def _paren_keys(agreed: Table, resolved: Table) -> frozenset[CellKey]:
    """The keys the agreed table's paren cells take under one reading's notes
    (resolve_paren_roles keeps the cells in their order)."""
    return frozenset(r.key for c, r in zip(agreed.cells, resolved.cells) if c.role == Role.PAREN)


def _cells(f: Flag, paren: frozenset[CellKey]) -> frozenset[tuple]:
    """A flag's cells as (row, col, role), a paren cell of the agreed table as (row, col) alone:
    parens_hold, the only note that changes a cell's role, can resolve a paren cell under one
    reading's notes and not under the other's. Both runs check the agreed table, so a cell has
    the same labels in each."""
    at = {(k.row, k.col) for k in paren}
    return frozenset((k.row, k.col) if k in paren or ((k.row, k.col) in at and k.role in _PAREN_ROLES)
                     else (k.row, k.col, k.role) for k in f.cells)


# The roles a paren cell takes under some reading of what the parentheses hold. A reading whose notes
# leave the parentheses unexplained can still test them every way (loosened rule) and name the cell
# by the role it tested; it is the same printed cell.
_PAREN_ROLES = frozenset({Role.PAREN, Role.SE, Role.T, Role.P})


def _held_by_both(flags_a: list[Flag], flags_b: list[Flag], paren_a: frozenset[CellKey],
                  paren_b: frozenset[CellKey], fields: list[str]
                  ) -> tuple[list[Flag], list[tuple[str, Flag]]]:
    """The A run's flags that the B run raised too, and the flags of either run that the other
    did not raise, each with its reading (A's in their order, then B's). A flag of B matches a
    flag of A of the same check and direction on the same cells (_cells); flags are matched one
    to one. A standing flag is the A run's flag with a line at the end of its trace, and it
    crosses the significance line only when both matched flags do."""
    line = _BOTH_LINE.format(fields=", ".join(fields))
    keys_b = [(g.check, g.direction, _cells(g, paren_b)) for g in flags_b]
    free = set(range(len(flags_b)))     # flags of B not yet matched
    standing: list[Flag] = []
    alone: list[tuple[str, Flag]] = []
    for f in flags_a:
        mine = (f.check, f.direction, _cells(f, paren_a))
        j = next((j for j, key in enumerate(keys_b) if j in free and key == mine), None)
        if j is None:
            alone.append(("A", f))
        else:
            free.discard(j)
            standing.append(with_loosened(replace(f, trace=f"{f.trace} {line}",
                                                  crosses_line=f.crosses_line and flags_b[j].crosses_line),
                                          *flags_b[j].loosened))   # it rests on what either reading needed
    alone += [("B", g) for j, g in enumerate(flags_b) if j in free]
    return standing, alone


def _counted(flags: list[Flag], params: Params) -> tuple[list[Flag], list[Flag]]:
    """The flags the status counts, and the understatements set aside (unless they are to be
    reviewed)."""
    counted: list[Flag] = []
    aside: list[Flag] = []
    for f in flags:
        understated = f.check in _UNDERSTATEMENT_CHECKS and f.direction == "under"
        if understated and not params.review_understated:
            aside.append(f)
        elif understated:
            counted.append(with_loosened(f, LOOSE_UNDER))
        else:
            counted.append(f)
    return counted, aside


def _is_exception(n: int, tested: int, params: Params) -> bool:
    """Rule 3: n counted flags among `tested` relations are many failures in one table."""
    return n >= params.exception_min_flags or (
        tested > 0 and n >= params.exception_min_flags_for_share
        and n / tested >= params.exception_min_share)


def _concluded(a: Table, gate: GateResult, table: Table, run: _Run, params: Params,
               split=(), held: bool = False) -> TableOutcome:
    """The status from the flags, the count tested and the skip reasons (the three rules).
    `split`: the flags raised under one reading's notes only, with their readings; `held`: rule 3
    already holds the table under one reading's notes alone."""
    flags, aside = _counted(run.flags, params)
    if held:
        return _outcome(a, gate, "exception", table, held=flags, aside=aside,
                        tested=run.tested, skipped=run.skipped, split=split)
    if run.tested == 0:
        status = ("skipped_unexplained" if any(r in CONVENTION_REASONS for r in run.skipped)
                  else "untestable")
        return _outcome(a, gate, status, table, tested=0, skipped=run.skipped, split=split)
    if _is_exception(len(flags), run.tested, params):
        return _outcome(a, gate, "exception", table, held=flags, aside=aside,
                        tested=run.tested, skipped=run.skipped, split=split)
    return _outcome(a, gate, "flags" if flags else "clean", table, flags=flags, aside=aside,
                    tested=run.tested, skipped=run.skipped, split=split)


def _flag_dict(f: Flag) -> dict:
    return {
        "flag_id": f.flag_id,
        "check": str(getattr(f.check, "value", f.check)),
        "cells": [[k.row, k.col, str(getattr(k.role, "value", k.role))] for k in f.cells],
        "arithmetic": f.arithmetic,
        "trace": f.trace,
        "direction": f.direction,
        "crosses_line": f.crosses_line,
        **({"loosened": list(f.loosened)} if f.loosened else {}),   # absent on a flag of the 1.2.1 rules
    }


def outcome_to_dict(o: TableOutcome) -> dict:
    def key(k):
        return [k.row, k.col, str(getattr(k.role, "value", k.role))]

    g = o.gate
    return {
        "paper_id": o.paper_id,
        "table_id": o.table_id,
        "status": o.status,
        "flags": [_flag_dict(f) for f in o.flags],
        "held_flags": [_flag_dict(f) for f in o.held_flags],
        "set_aside_flags": [_flag_dict(f) for f in o.set_aside_flags],
        "tested": o.tested,
        "skipped": dict(o.skipped),
        "split_unmatched": o.split_unmatched,
        "split_flags": [{**_flag_dict(f), "reading": r} for r, f in o.split_flags],
        "gate": {
            "status": g.status,
            "agreed": g.agreed,
            "total_keys": g.total_keys,
            "disagreed": [key(k) for k in g.disagreed],
            "only_in_a": [key(k) for k in g.only_in_a],
            "only_in_b": [key(k) for k in g.only_in_b],
            "dropped_with_position": [key(k) for k in g.dropped_with_position],
            "repeated": [key(k) for k in g.repeated],
            "pairs": [list(p) for p in g.pairs],
            "notes_fields": list(o.notes_fields),
        },
        "problems": list(o.problems),
    }

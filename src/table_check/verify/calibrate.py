"""calibrate-verify: the two model reads measured on the synthetic set.

Planted cases are the flags a run lists for a planted table's truth under its own notes (run_table's
flags when its status is "flags": coherence and rule 3 applied; synth.paper.listed_flags): true errors
that would reach verify. Each planted table with such a flag is re-read once from its rendered page, and
code compares each flag's cells with the truth table; each flag is given to the innocent read, both
models, with a paper that explains nothing.

Missed-note cases come from the honest tables: a note field reset to its default that raises a flag
(synth.paper.missed_note_cases), kept when a run lists it for the table under the reset notes. Each
such flag is given to the innocent read, both models, with a paper whose methods state the table's notes.

A candidate flag a run would not list (the table stopped by the coherence check, or held by rule 3) is
not a case: the report counts those set aside, by why.

Every call goes through the same bounded, priced, budget-stopped, ledgered call as verify, tried twice
in all, its raw reply kept once; a second run uses what is recorded. Nothing here applies a threshold:
the report only counts.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from ..batch import _take_lock
from ..calibrate import _load_truth
from ..checks.base import Flag
from ..llm.budget import Budget
from ..llm.ledger import CallLedger
from ..llm.models import VerifyModels
from ..llm.prices import format_dollars
from ..model import Table, resolve_paren_roles
from ..params import Params
from ..reading.pages import TableInput, png_size
from ..reading.transcribe import _validate
from ..synth.paper import listed_flags, missed_note_cases, new_flags, synthetic_paper, table_flags
from .explain import explanation_clears, parse_note_value
from .innocent import CLEARED, REJECTED, UNSPECIFIC, UNTESTED, flag_block, innocent_request, verdict
from .innocent import counts as counts_
from .reread import compare_reread, reread_request
from .run import VerifyStopped, _bound_and_worst, _call, _parse_innocent, attempts_left

_REREAD = ("verify_calibrate_reread", "r", "reread")
_FIRST = ("verify_calibrate_innocent", "a", "innocent_first")
_SECOND = ("verify_calibrate_innocent", "b", "innocent_second")


@dataclass
class VerifyCalibration:
    """The counts of one measurement. reread: per check, the planted flags, those not re-read (no page
    or no readable reply), their cells compared and matched, and the flags whose cells all matched.
    planted: per check, the planted cases and those the first model, the second, and either explained
    away. missed: per note field, the missed-note cases and those in which the first model, the
    second, and either found the explanation. planted_set_aside, missed_set_aside: the candidate flags
    a run would not list, by why."""
    models: dict[str, str]
    planted_tables: int = 0
    planted_cases: int = 0
    missed_cases: int = 0
    planted_set_aside: dict[str, int] = field(default_factory=dict)
    missed_set_aside: dict[str, int] = field(default_factory=dict)
    pages_missing: int = 0
    reread: dict[str, dict[str, int]] = field(default_factory=dict)
    planted: dict[str, dict[str, int]] = field(default_factory=dict)
    missed: dict[str, dict[str, int]] = field(default_factory=dict)
    unreadable: dict[str, int] = field(default_factory=lambda: {"reread": 0, "innocent_first": 0,
                                                                "innocent_second": 0})
    calls: int = 0
    spent_nano: int = 0
    planned_calls: int = 0
    worst_case_nano: int = 0
    dry_run: bool = False
    stopped: str | None = None
    error: str | None = None


@dataclass
class _Case:
    case_id: str
    group: str            # the check (planted) or the note field (missed note)
    flag: Flag
    table: Table          # the table the flag was raised on, with the notes it was raised under
    paper: str
    raw: Table | None = None   # that table before its paren cells are resolved, to test an explanation


@dataclass
class _Ctx:
    """What run._call uses: the output folder (raw replies under raw/), the call ledger, the budget,
    the client and the count of calls made."""
    vdir: Path
    calls: CallLedger
    budget: Budget
    client: object
    made: int = 0


def _set_aside(counts: dict[str, int], why: str, n: int) -> None:
    if n:
        counts[why] = counts.get(why, 0) + n


def _planted(st_list, params: Params, aside: dict[str, int]) -> list[tuple[Table, list[Flag], Table]]:
    out = []
    for st in st_list:
        if st.planted is None:
            continue
        table = resolve_paren_roles(st.table)
        flags, why = listed_flags(table, params)
        if flags:
            out.append((table, flags, st.table))
        else:
            _set_aside(aside, why, len(table_flags(table, params)))
    return out


def _missed(st_list, params: Params, aside: dict[str, int]) -> list[_Case]:
    cases = []
    for st in st_list:
        if st.planted is not None or st.variant in (None, "instruction"):
            continue
        table = st.table          # its paren cells resolved by the checks, under the notes of each case
        paper = synthetic_paper(table, explain=True)
        for name, notes in missed_note_cases(table, params):
            reset = replace(table, notes=notes)
            listed, why = listed_flags(reset, params)
            by_id = {f.flag_id: f for f in listed}
            for f in new_flags(table, notes, params):
                if f.flag_id in by_id:
                    cases.append(_Case(f"{table.table_id}.{name}.{f.flag_id}", name, by_id[f.flag_id], reset, paper,
                                       reset))
                else:
                    _set_aside(aside, why or "not listed by the run", 1)
    return cases


def _page(synth: Path, table: Table) -> list[tuple[bytes, int, int]] | None:
    path = synth / "png" / f"{table.table_id}.png"
    try:
        width, height = png_size(path)
        return [(path.read_bytes(), width, height)]
    except (OSError, ValueError):
        return None


def _bump(d: dict, group: str, keys: tuple[str, ...]) -> dict[str, int]:
    return d.setdefault(group, dict.fromkeys(keys, 0))


_REREAD_KEYS = ("flags", "not_reread", "cells_compared", "cells_matched", "flags_all_matched")
_READ_KEYS = ("cases", "first", "second", "either", "first_rejected", "second_rejected",
              "first_unspecific", "second_unspecific", "counted_untested")


def _left(rows: list[dict], kind: tuple[str, str, str], key: str) -> int:
    return attempts_left(rows, kind[0], key, kind[1])


def _innocent_requests(case: _Case, m: VerifyModels):
    block = flag_block(case.flag, case.table)
    return (innocent_request(case.paper, block, m.innocent_first, m),
            innocent_request(case.paper, block, m.innocent_second, m))


def _plan(report: VerifyCalibration, rows: list[dict], kind, key: str, req) -> None:
    left = _left(rows, kind, key)
    if left:
        report.planned_calls += 1
        report.worst_case_nano += left * _bound_and_worst(req)[1]


def _read_both(ctx: _Ctx, case: _Case, m: VerifyModels, report: VerifyCalibration, counts: dict,
               params: Params) -> None:
    """Both models read every case. A model's answer counts as verify counts it: its explanation
    cleared by code under the note it names, or of a kind no note expresses (innocent.verdict)."""
    first_req, second_req = _innocent_requests(case, m)

    def test(r) -> bool:
        return explanation_clears(case.flag, case.raw, case.raw, r.note_field,
                                  parse_note_value(r.note_field, r.note_value), params)

    verdicts = []
    for kind, req in ((_FIRST, first_req), (_SECOND, second_req)):
        purpose, reader, step = kind
        reply, _ = _call(ctx, purpose=purpose, key=case.case_id, reader=reader, step=step, req=req,
                         names=[case.case_id], parse=_parse_innocent)
        if reply is None:
            report.unreadable[step] += 1
        verdicts.append(verdict(reply, test))
    answers = [counts_(v) for v in verdicts]
    slot = _bump(counts, case.group, _READ_KEYS)
    slot["cases"] += 1
    slot["first"] += answers[0]
    slot["second"] += answers[1]
    slot["either"] += answers[0] or answers[1]
    for name, v in zip(("first", "second"), verdicts):
        slot[f"{name}_rejected"] += v == REJECTED
        slot[f"{name}_unspecific"] += v == UNSPECIFIC
    slot["counted_untested"] += UNTESTED in verdicts and (answers[0] or answers[1]) and CLEARED not in verdicts


def _reread_counts(ctx: _Ctx | None, synth: Path, table: Table, flags: list[Flag], m: VerifyModels,
                   report: VerifyCalibration, rows: list[dict] | None) -> None:
    parts = _page(synth, table)
    if parts is None:
        report.pages_missing += 1
    reread = None
    if parts is not None:
        req = reread_request(parts, m)
        if ctx is None:
            _plan(report, rows, _REREAD, table.table_id, req)
        else:
            page = TableInput(table.table_id, table.paper_id, table.table_id, (), (), None)
            purpose, reader, step = _REREAD
            reread, _ = _call(ctx, purpose=purpose, key=table.table_id, reader=reader, step=step, req=req,
                              names=[table.table_id], parse=lambda stop, text: _validate(stop, text, page)[:2])
            if reread is None:
                report.unreadable[step] += 1
    for f in flags:
        slot = _bump(report.reread, f.check.value, _REREAD_KEYS)
        slot["flags"] += 1
        if reread is None:
            slot["not_reread"] += ctx is not None or parts is None
            continue
        for k in f.cells:
            slot["cells_compared"] += 1
            slot["cells_matched"] += compare_reread(table, reread, replace(f, cells=(k,)))[0]
        slot["flags_all_matched"] += compare_reread(table, reread, f)[0]


def calibrate_verify(synth_dir: Path, out_dir: Path, client, models: VerifyModels, budget: Budget,
                     dry_run: bool = False, *, params: Params = Params()) -> VerifyCalibration:
    """The measurement over a synthetic set folder (truth/ and png/, as `synth --honest` writes it).
    Raw replies and the call ledger go to out_dir; a dry run calls nothing and writes nothing."""
    synth, out = Path(synth_dir), Path(out_dir)
    tables = _load_truth(synth / "truth")
    planted_aside: dict[str, int] = {}
    missed_aside: dict[str, int] = {}
    planted = _planted(tables, params, planted_aside)
    planted_cases = [_Case(f"{t.table_id}.{f.flag_id}", f.check.value, f, t, synthetic_paper(t, explain=False), raw)
                     for t, flags, raw in planted for f in flags]
    missed = _missed(tables, params, missed_aside)
    report = VerifyCalibration({"reread": models.reread, "first": models.innocent_first,
                                "second": models.innocent_second},
                               len(planted), len(planted_cases), len(missed), planted_aside, missed_aside,
                               dry_run=dry_run)
    if dry_run:          # reads the ledger if there is one; creates nothing
        rows = CallLedger.read_rows(out / "calls.sqlite") or []
        report.spent_nano = sum(r["cost_nano"] for r in rows)
        for t, flags, _raw in planted:
            _reread_counts(None, synth, t, flags, models, report, rows)
        for case in planted_cases + missed:
            for kind, req in zip((_FIRST, _SECOND), _innocent_requests(case, models)):
                _plan(report, rows, kind, case.case_id, req)
        return report
    out.mkdir(parents=True, exist_ok=True)
    lock = _take_lock(out)
    try:
        (out / "raw").mkdir(exist_ok=True)
        ctx = _Ctx(out, CallLedger(out / "calls.sqlite"), budget, client)
        try:
            by_table = {t.table_id: (t, flags) for t, flags, _raw in planted}
            for table_id, (t, flags) in by_table.items():
                _reread_counts(ctx, synth, t, flags, models, report, None)
                for case in planted_cases:
                    if case.table.table_id == table_id:
                        _read_both(ctx, case, models, report, report.planted, params)
            for case in missed:
                _read_both(ctx, case, models, report, report.missed, params)
        except VerifyStopped as e:
            report.stopped, report.error = e.why, str(e)
        report.calls, report.spent_nano = ctx.made, ctx.calls.spent_nano()
    finally:
        lock.close()
    return report


# ---------------------------------------------------------------------------------------------
# The report


def report_dict(r: VerifyCalibration) -> dict:
    return asdict(r)


def _aside_line(what: str, aside: dict[str, int]) -> str:
    line = f"{what} cases set aside, as a run would not list them: {sum(aside.values())}"
    if aside:
        line += " (" + "; ".join(f"{why}: {n}" for why, n in sorted(aside.items())) + ")"
    return line


def report_text(r: VerifyCalibration) -> str:
    first, second, reread = r.models["first"], r.models["second"], r.models["reread"]
    lines = [f"Planted tables with a flag: {r.planted_tables}",
             f"Planted cases (flags on planted tables): {r.planted_cases}",
             f"Missed-note cases (flags on honest tables with one note reset): {r.missed_cases}",
             _aside_line("Planted", r.planted_set_aside),
             _aside_line("Missed-note", r.missed_set_aside),
             f"Blind re-read by {reread}, per check:"]
    if r.pages_missing:
        lines.append(f"  pages missing: {r.pages_missing}")
    lines += [f"  {c}: flags {s['flags']} (not re-read {s['not_reread']}), cells compared {s['cells_compared']}, "
              f"cells matched {s['cells_matched']}, flags whose cells all matched {s['flags_all_matched']}"
              for c, s in sorted(r.reread.items())]
    def tail(s: dict) -> str:
        return (f"; set aside by code: rejected {s['first_rejected']} and {s['second_rejected']}, "
                f"not specific {s['first_unspecific']} and {s['second_unspecific']}; "
                f"counted untested {s['counted_untested']}")

    lines.append("Innocent read on planted cases, per check: explained away (an explanation counts as "
                 "verify counts it)")
    lines += [f"  {c}: cases {s['cases']}, by {first} {s['first']}, by {second} {s['second']}, "
              f"after both reads (by either) {s['either']}{tail(s)}" for c, s in sorted(r.planted.items())]
    lines.append("Innocent read on missed-note cases, per note field: explanation found (as verify counts it)")
    lines += [f"  {n}: cases {s['cases']}, by {first} {s['first']}, by {second} {s['second']}, "
              f"by either {s['either']}{tail(s)}" for n, s in sorted(r.missed.items())]
    u = r.unreadable
    lines.append(f"Unreadable replies (twice): re-read {u['reread']}, first read {u['innocent_first']}, "
                 f"second read {u['innocent_second']}")
    lines += [f"Calls: {r.calls}", f"Spent: {format_dollars(r.spent_nano)}"]
    if r.dry_run:
        lines += [f"calls planned: {r.planned_calls}", f"worst case: {format_dollars(r.worst_case_nano)}"]
    if r.stopped:
        lines.append(f"stopped: {r.stopped}" + (f": {r.error}" if r.error else ""))
    lines.append("No threshold is applied here: these are counts only.")
    return "\n".join(lines)

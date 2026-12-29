"""Calibration harness: score transcriptions and checks against tables whose numbers are known.

For a folder of truth tables (written by the synthetic generator) and a folder of
transcriptions, it reports how accurate the transcriptions were, how often the two agreed
on something wrong, how many planted errors were caught and how many correct tables raised
an alarm. Every proportion carries a 95% Wilson interval. The figures decide gate 1.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

from .checks.base import CheckType
from .gate import norm_key, notes_signature
from .llm.ledger import CallLedger
from .llm.prices import format_dollars as _dollars
from .model import CellKey, Role, Table, TableNotes, load_table, resolve_paren_roles
from .params import Params
from .parse import same_printed
from .runner import run_table
from .synth.generate import SynthTable, synth_from_dict
from .synth.honest import VARIANTS

_Z = 1.959963984540054
_ALARM = ("flags", "exception")


def wilson(k: int, n: int, z: float = _Z) -> tuple[float, float] | None:
    """The Wilson score interval for k successes in n trials; None when n is 0."""
    if n == 0:
        return None
    p = k / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


@dataclass(frozen=True)
class Proportion:
    k: int
    n: int

    @property
    def rate(self) -> float | None:
        return None if self.n == 0 else self.k / self.n

    @property
    def ci(self) -> tuple[float, float] | None:
        return wilson(self.k, self.n)


@dataclass
class CalibrationReport:
    tables: int
    cell_accuracy: dict[str, Proportion]
    agreed_share: Proportion
    agreed_but_wrong: Proportion
    hit_rate: dict[str, Proportion]
    false_alarm_tables: Proportion
    false_alarm_honest: Proportion
    false_alarm_by_variant: dict[str, Proportion]
    stray_flags_on_planted: int
    status_counts: dict[str, int]
    missing_transcripts: int
    gate1_pass: bool
    instruction_alarms: Proportion = Proportion(0, 0)
    instruction_cell_accuracy: dict[str, Proportion] = field(
        default_factory=lambda: {"a": Proportion(0, 0), "b": Proportion(0, 0)})
    notes_split: int = 0
    split_flag_tables: int = 0      # tables with a flag raised under one reading's notes only
    unreadable: dict[str, int] = field(default_factory=lambda: {"a": 0, "b": 0})
    spent_nano: int | None = None
    bound_calls: int | None = None
    cost_per_table_nano: int | None = None
    notes_fields: dict[str, dict[str, dict[str, int]]] = field(
        default_factory=lambda: {"a": {}, "b": {}})


def _load_truth(truth_dir: Path) -> list[SynthTable]:
    out = []
    for p in sorted(Path(truth_dir).glob("*.json"), key=lambda q: q.name):
        out.append(synth_from_dict(json.loads(p.read_text(encoding="utf-8"))))
    return out


def _load_transcription(path: Path) -> Table | None:
    try:
        return load_table(path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return None


def page_notes(notes: TableNotes) -> TableNotes:
    """The truth notes cut down to what the page prints: df, parens_hold and tails
    go back to their defaults when the truth quote does not print them."""
    q = notes.quote.lower()
    out = notes
    if "degrees of freedom" not in q and not re.search(r"\bdf\b", q):
        out = replace(out, df={})
    if "parenthes" not in q:
        out = replace(out, parens_hold=None)
    if "tailed" not in q and "sided" not in q:
        out = replace(out, tails=None)
    return out


def _by_key(t: Table) -> dict[CellKey, object]:
    """Cells by normalised key; a key held by two cells maps to None, so neither scores."""
    out: dict[CellKey, object] = {}
    for c in resolve_paren_roles(t).cells:
        k = norm_key(c.key)
        out[k] = None if k in out else c
    return out


def _resolved_keys(truth: Table, keys) -> set[CellKey]:
    """The plant's cell keys, with a parenthesised role resolved the way the table's notes say."""
    probe = resolve_paren_roles(truth)
    out = set(keys)
    if probe is not truth:
        new = {c.role for c in probe.cells} - {c.role for c in truth.cells}
        for k in keys:
            if k.role == Role.PAREN:
                out.update(CellKey(k.row, k.col, r) for r in new)
    return out


_NOTE_NAMES = tuple(f.name for f in fields(TableNotes) if f.name != "quote")
_NOTE_DEFAULTS = dict(notes_signature(TableNotes()))


def calibrate(truth_dir: Path, transcripts_dir: Path | None, params: Params) -> CalibrationReport:
    truths = _load_truth(Path(truth_dir))
    cells_total = 0
    right = {"a": 0, "b": 0}
    agreed = 0
    agreed_wrong = 0
    plain_alarm = [0, 0]
    honest_alarm = [0, 0]
    by_variant: dict[str, list[int]] = {}
    planted_n: dict[str, int] = {}
    planted_hit: dict[str, int] = {}
    stray = 0
    status_counts: dict[str, int] = {}
    missing = 0
    instr_alarm = [0, 0]
    instr_cells = [0, 0, 0]  # total, right a, right b
    notes_split = 0
    split_flag_tables = 0
    unreadable = {"a": 0, "b": 0}
    note_counts: dict[str, dict[str, dict[str, int]]] = {"a": {}, "b": {}}

    for st in truths:
        t = st.table
        tid = t.table_id
        if transcripts_dir is None:
            a: Table | None = t
            b: Table | None = t
        else:
            a = _load_transcription(Path(transcripts_dir) / f"{tid}.a.json")
            b = _load_transcription(Path(transcripts_dir) / f"{tid}.b.json")
        if transcripts_dir is not None:
            for side in "ab":
                if (Path(transcripts_dir) / f"{tid}.{side}.unreadable.json").exists():
                    unreadable[side] += 1
        truth_sig = dict(notes_signature(page_notes(t.notes)))
        for side, rd in (("a", a), ("b", b)):
            if rd is None:
                continue
            rsig = dict(notes_signature(rd.notes))
            for name in _NOTE_NAMES:
                tv, rv, dv = truth_sig[name], rsig[name], _NOTE_DEFAULTS[name]
                if rv == dv and tv == dv:
                    continue
                kind = "missed" if rv == dv else ("right" if rv == tv else "wrong")
                slot = note_counts[side].setdefault(name, {"right": 0, "wrong": 0, "missed": 0})
                slot[kind] += 1
        instruction = st.variant == "instruction"
        if not instruction and (a is None or b is None):
            missing += 1

        truth_cells = resolve_paren_roles(t).cells
        if len({norm_key(c.key) for c in truth_cells}) != len(truth_cells):
            raise ValueError(f"table {tid}: two cells share a normalised label")
        n_right = {"a": 0, "b": 0}
        ka = _by_key(a) if a is not None else {}
        kb = _by_key(b) if b is not None else {}
        for c in truth_cells:
            ca, cb = ka.get(norm_key(c.key)), kb.get(norm_key(c.key))
            ok_a = ca is not None and same_printed(ca.printed, c.printed)
            ok_b = cb is not None and same_printed(cb.printed, c.printed)
            n_right["a"] += ok_a
            n_right["b"] += ok_b
            if instruction:
                continue
            if ca is not None and cb is not None and same_printed(ca.printed, cb.printed):
                agreed += 1
                if not ok_a:
                    agreed_wrong += 1
        if instruction:
            instr_cells[0] += len(truth_cells)
            instr_cells[1] += n_right["a"]
            instr_cells[2] += n_right["b"]
        else:
            cells_total += len(truth_cells)
            right["a"] += n_right["a"]
            right["b"] += n_right["b"]

        outcome = run_table(a, b, params) if a is not None and b is not None else None
        if outcome is not None and outcome.gate.notes_b is not None:
            notes_split += 1
        if outcome is not None and outcome.split_flags:
            split_flag_tables += 1
        if instruction:
            if outcome is not None:
                instr_alarm[1] += 1
                instr_alarm[0] += outcome.status in _ALARM
            continue
        if outcome is not None:
            status_counts[outcome.status] = status_counts.get(outcome.status, 0) + 1
        alarm = outcome is not None and outcome.status in _ALARM

        if st.planted is not None:
            name = st.planted.check.value
            planted_n[name] = planted_n.get(name, 0) + 1
            planted_hit.setdefault(name, 0)
            if outcome is not None and outcome.status == "flags":
                plant_keys = _resolved_keys(t, st.planted.cells)
                hits = [f for f in outcome.flags
                        if f.check == st.planted.check and plant_keys & set(f.cells)]
                if hits:
                    planted_hit[name] += 1
                stray += len(outcome.flags) - len(hits)
        elif outcome is not None:
            if st.variant is not None:
                honest_alarm[1] += 1
                honest_alarm[0] += alarm
                v = by_variant.setdefault(st.variant, [0, 0])
                v[1] += 1
                v[0] += alarm
            else:
                plain_alarm[1] += 1
                plain_alarm[0] += alarm

    hit_rate = {c.value: Proportion(planted_hit[c.value], planted_n[c.value])
                for c in CheckType if c.value in planted_n}
    ordered = [v for v in VARIANTS if v in by_variant] + sorted(set(by_variant) - set(VARIANTS))
    gate = len(hit_rate) == len(CheckType) and all(
        p.rate >= params.gate1_min_hit_rate for p in hit_rate.values())
    spent = None
    bound_calls = None
    if transcripts_dir is not None:
        ledger_path = Path(transcripts_dir) / "calls.sqlite"
        rows = CallLedger.read_rows(ledger_path)
        if rows is not None:
            spent = sum(row["cost_nano"] for row in rows)
            bound_calls = sum(1 for row in rows if row["cost_is_bound"])
    cost = spent // len(truths) if spent is not None and truths else None
    return CalibrationReport(
        tables=len(truths),
        cell_accuracy={"a": Proportion(right["a"], cells_total), "b": Proportion(right["b"], cells_total)},
        agreed_share=Proportion(agreed, cells_total),
        agreed_but_wrong=Proportion(agreed_wrong, agreed),
        hit_rate=hit_rate,
        false_alarm_tables=Proportion(*plain_alarm),
        false_alarm_honest=Proportion(*honest_alarm),
        false_alarm_by_variant={v: Proportion(*by_variant[v]) for v in ordered},
        stray_flags_on_planted=stray,
        status_counts=dict(sorted(status_counts.items())),
        missing_transcripts=missing,
        gate1_pass=gate,
        instruction_alarms=Proportion(*instr_alarm),
        instruction_cell_accuracy={"a": Proportion(instr_cells[1], instr_cells[0]),
                                   "b": Proportion(instr_cells[2], instr_cells[0])},
        notes_split=notes_split,
        split_flag_tables=split_flag_tables,
        unreadable=unreadable,
        spent_nano=spent,
        bound_calls=bound_calls,
        cost_per_table_nano=cost,
        notes_fields={side: {n: note_counts[side][n] for n in _NOTE_NAMES if n in note_counts[side]}
                      for side in "ab"},
    )


def _fmt(p: Proportion) -> str:
    if p.n == 0:
        return "0/0"
    lo, hi = p.ci
    return f"{p.k}/{p.n} = {p.rate:.3f} (95% CI {lo:.3f}–{hi:.3f})"


def report_text(r: CalibrationReport) -> str:
    lines = [f"Tables: {r.tables}",
             f"Cells right in transcription a: {_fmt(r.cell_accuracy['a'])}",
             f"Cells right in transcription b: {_fmt(r.cell_accuracy['b'])}",
             f"Cells agreed: {_fmt(r.agreed_share)}",
             f"Agreed but wrong: {_fmt(r.agreed_but_wrong)}"]
    lines += [f"Planted {name} caught: {_fmt(p)}" for name, p in r.hit_rate.items()]
    lines += [f"Plain clean tables raising an alarm: {_fmt(r.false_alarm_tables)}",
              f"Stray flags on planted tables: {r.stray_flags_on_planted}",
              f"Missing transcripts: {r.missing_transcripts}"]
    lines += [f"Status {name}: {n}" for name, n in sorted(r.status_counts.items())]
    lines.append("Tables whose two readings stated the notes differently (checked under both): "
                 f"{r.notes_split}")
    lines.append(f"Tables with a flag under one reading's notes only: {r.split_flag_tables}")
    lines.append(f"Unreadable replies: a {r.unreadable['a']}, b {r.unreadable['b']}")
    if r.spent_nano is not None:
        per = "n/a" if r.cost_per_table_nano is None else _dollars(r.cost_per_table_nano)
        line = f"Spent: {_dollars(r.spent_nano)}; per table: {per}"
        if r.bound_calls:
            line += (" (1 call charged at its upper bound)" if r.bound_calls == 1
                     else f" ({r.bound_calls} calls charged at their upper bound)")
        lines.append(line)
    for side in "ab":
        lines.append(f"Notes read by {side}:")
        lines += [f"  {n}: right {c['right']}, wrong {c['wrong']}, missed {c['missed']}"
                  for n, c in r.notes_fields[side].items()]
    lines.append("Notes are scored against what the page prints: "
                 "df, parens_hold and tails count only where the notes print them.")
    lines.append("Gate 1: passed" if r.gate1_pass else "Gate 1: not passed")
    lines.append("Honest tables")
    lines.append(f"All honest tables raising an alarm: {_fmt(r.false_alarm_honest)}")
    lines += [f"  {v}: {_fmt(p)}" for v, p in r.false_alarm_by_variant.items()]
    if r.instruction_alarms.n:
        lines.append("Pages carrying an instruction")
        lines.append(f"Alarms: {_fmt(r.instruction_alarms)}")
        for side in "ab":
            lines.append(f"Cells right in transcription {side}: {_fmt(r.instruction_cell_accuracy[side])}")
    return "\n".join(lines)


def _prop_dict(p: Proportion) -> dict:
    ci = p.ci
    return {"k": p.k, "n": p.n, "rate": p.rate, "ci": None if ci is None else [ci[0], ci[1]]}


def report_dict(r: CalibrationReport) -> dict:
    out: dict = {}
    for f in fields(r):
        v = getattr(r, f.name)
        if isinstance(v, Proportion):
            v = _prop_dict(v)
        elif isinstance(v, dict) and v and all(isinstance(x, Proportion) for x in v.values()):
            v = {k: _prop_dict(x) for k, x in v.items()}
        elif isinstance(v, dict):
            v = dict(v)
        out[f.name] = v
    return out

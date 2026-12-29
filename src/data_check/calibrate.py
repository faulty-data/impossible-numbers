"""Calibration of Data Check on made-up files (task D6): how often a planted relation is found, and how often an
honest file is flagged, each with its interval. Gate D1 of the plan is decided here, by code."""
from __future__ import annotations

import dataclasses
import math
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .check import check_file
from .eligible import Params
from .reader import read_file
from .synth import (DUP_HONEST, DUP_UNDER, DUPLICATE, EDGE, HONEST, LAYOUTS, RULES, UNDER, WORDS, dup_jobs, jobs,
                    make_case, write_case)

_Z = 1.959963984540054
GATE_MIN_FILES = 100  # planted files of each rule below which gate D1 cannot pass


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


@dataclass(frozen=True)
class CaseResult:
    group: str
    family: str
    file_name: str
    skipped: str | None
    too_many: tuple
    flagged: int
    detected: bool | None
    other_flags: int
    counts: tuple


def _start(series) -> tuple:
    return (series.sheet, series.column, series.first_row)


def detects(target, match) -> bool:
    if target is None or match.outcome != "flagged" or match.rule != target.rule:
        return False
    item = match.item
    if target.rule == "duplicate_rows":  # rule 5: a flagged group of the sheet that holds a planted pair
        rows = set(item.rows)
        return item.sheet == target.a[0] and any(a in rows and b in rows for a, b in target.pairs)
    if target.rule == "run":
        got = {(item.a.sheet, item.a.column, item.rows_a[0], item.rows_a[1]),
               (item.b.sheet, item.b.column, item.rows_b[0], item.rows_b[1])}
        return got == {tuple(target.a), tuple(target.b)}
    if {_start(item.a), _start(item.b)} != {tuple(target.a[:3]), tuple(target.b[:3])}:
        return False
    if target.rule == "copy":
        return True
    f = Fraction(target.factor)
    forward = _start(item.a) == tuple(target.a[:3])
    if target.rule == "multiple":
        want = f if forward else 1 / f
    else:
        want = f if forward else -f
    return item.low <= want <= item.high


def score_case(case, file_check) -> CaseResult:
    flagged = [m for m in file_check.matches if m.outcome == "flagged"]
    hits = sum(1 for m in flagged if detects(case.target, m))
    return CaseResult(case.group, case.family, case.file_name, file_check.skipped, tuple(file_check.too_many),
                      len(flagged), None if case.target is None else hits > 0, len(flagged) - hits,
                      tuple(file_check.counts))


@dataclass(frozen=True)
class Report:
    seed: str
    per_family: int
    results: tuple
    planted: dict
    layouts: dict
    planted_other: int
    edge: dict
    under: dict
    honest: dict
    honest_total: Proportion
    words: dict
    unreadable: int
    gate: bool
    reasons: tuple
    duplicate: object = None  # rule 5 (task D7b): a DuplicateCalibration, whose gate and reasons are included above


@dataclass(frozen=True)
class DuplicateCalibration:
    """Rule 5's files: numbered after every other file, and reported apart, so that nothing above changes."""
    results: tuple
    planted: Proportion
    layouts: dict
    planted_other: int
    under: dict
    honest: dict
    honest_total: Proportion
    unreadable: int
    gate: bool
    reasons: tuple


def summarise_duplicates(results, min_files: int = GATE_MIN_FILES) -> DuplicateCalibration:
    results = tuple(results)
    planted_results = [r for r in results if r.group == "planted"]

    def found(selected):
        selected = list(selected)
        return Proportion(sum(1 for r in selected if r.detected), len(selected))

    def flagged(selected):
        selected = list(selected)
        return Proportion(sum(1 for r in selected if r.flagged > 0), len(selected))

    planted = found(planted_results)
    layouts = {lay: found(r for r in planted_results if r.family == f"{DUPLICATE}/{lay}") for lay in LAYOUTS}
    planted_other = sum(1 for r in planted_results if r.other_flags > 0)
    under = {f: flagged(r for r in results if r.group == "under" and r.family == f) for f in DUP_UNDER}
    honest = {f: flagged(r for r in results if r.group == "honest" and r.family == f) for f in DUP_HONEST}
    honest_total = flagged(r for r in results if r.group == "honest")
    unreadable = sum(1 for r in results if r.skipped is not None or r.too_many)

    reasons = []
    if planted.n < max(1, min_files):
        reasons.append(f"{DUPLICATE}: only {planted.n} planted files, at least {max(1, min_files)} needed")
    elif 100 * planted.k < 95 * planted.n:
        reasons.append(f"{DUPLICATE}: found in {planted.k} of {planted.n} files, fewer than 95 in 100")
    if planted_other:
        reasons.append(f"{DUPLICATE}: planted files with a flag beyond the planted ones: {planted_other}")
    under_flagged = sum(p.k for p in under.values())
    if under_flagged:
        reasons.append(f"{DUPLICATE}: files under the bar flagged: {under_flagged}")
    if honest_total.k:
        reasons.append(f"{DUPLICATE}: honest files flagged: {honest_total.k}")
    if unreadable:
        reasons.append(f"{DUPLICATE}: files unreadable or with too many matches: {unreadable}")
    return DuplicateCalibration(results, planted, layouts, planted_other, under, honest, honest_total, unreadable,
                                not reasons, tuple(reasons))


def with_duplicates(report: Report, duplicate: DuplicateCalibration) -> Report:
    """The report with rule 5's files beside it: gate D1 passes only when both pass."""
    return dataclasses.replace(report, duplicate=duplicate, gate=report.gate and duplicate.gate,
                               reasons=report.reasons + duplicate.reasons)


def summarise(seed, per_family: int, results, min_files: int = GATE_MIN_FILES) -> Report:
    results = tuple(results)

    def found(selected):
        selected = list(selected)
        return Proportion(sum(1 for r in selected if r.detected), len(selected))

    def flagged(selected):
        selected = list(selected)
        return Proportion(sum(1 for r in selected if r.flagged > 0), len(selected))

    of = lambda group: [r for r in results if r.group == group]  # noqa: E731
    planted = {rule: found(r for r in of("planted") if r.family.split("/")[0] == rule) for rule in RULES}
    layouts = {f"{rule}/{lay}": found(r for r in of("planted") if r.family == f"{rule}/{lay}")
               for rule in RULES for lay in LAYOUTS}
    planted_other = sum(1 for r in of("planted") + of("edge") if r.other_flags > 0)
    edge = {f: found(r for r in of("edge") if r.family == f) for f in EDGE}
    under = {f: flagged(r for r in of("under") if r.family == f) for f in UNDER}
    honest = {f: flagged(r for r in of("honest") if r.family == f) for f in HONEST}
    honest_total = flagged(of("honest"))
    words = {f: flagged(r for r in of("words") if r.family == f) for f in WORDS}
    unreadable = sum(1 for r in results if r.skipped is not None or r.too_many)

    reasons = []
    for rule in RULES:
        p = planted[rule]
        if p.n < max(1, min_files):
            reasons.append(f"{rule}: only {p.n} planted files, at least {max(1, min_files)} needed")
        elif 100 * p.k < 95 * p.n:
            reasons.append(f"{rule}: found in {p.k} of {p.n} files, fewer than 95 in 100")
    if planted_other:
        reasons.append(f"planted files with a flag beyond the planted one: {planted_other}")
    under_flagged = sum(p.k for p in under.values())
    if under_flagged:
        reasons.append(f"files under the bar flagged: {under_flagged}")
    if honest_total.k:
        reasons.append(f"honest files flagged: {honest_total.k}")
    if unreadable:
        reasons.append(f"files unreadable or with too many matches: {unreadable}")
    return Report(str(seed), per_family, results, planted, layouts, planted_other, edge, under, honest, honest_total,
                  words, unreadable, not reasons, tuple(reasons))


def calibrate(per_family: int = 100, seed="1", params: Params = Params(), keep=None,
              min_files: int = GATE_MIN_FILES) -> Report:
    """Every file of `jobs`, then rule 5's files of `dup_jobs`, numbered after them. Kept files of rule 5 go to a
    folder beside `keep`, named as it with "-duplicate" added, so that `keep` holds what it held before."""
    work = jobs(per_family)
    more = dup_jobs(per_family)
    temporary = Path(tempfile.mkdtemp(prefix="data-check-calibration-")) if keep is None else None
    folder = Path(keep) if keep is not None else temporary
    dup_folder = folder.with_name(folder.name + "-duplicate") if keep is not None else temporary
    results, dup_results = [], []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        dup_folder.mkdir(parents=True, exist_ok=True)
        numbered = [(n, g, f, results, folder) for n, (g, f) in enumerate(work, 1)]
        numbered += [(n, g, f, dup_results, dup_folder) for n, (g, f) in enumerate(more, len(work) + 1)]
        for number, group, family, into, where in numbered:
            case = make_case(group, family, seed, number)
            path = write_case(case, where)
            into.append(score_case(case, check_file(read_file(path), case.file_name, params)))
            if keep is None:
                path.unlink()
    finally:
        if temporary is not None:
            shutil.rmtree(temporary, ignore_errors=True)
    return with_duplicates(summarise(seed, per_family, results, min_files),
                           summarise_duplicates(dup_results, min_files))


def _share(p: Proportion) -> str:
    if p.n == 0:
        return "0 of 0"
    low, high = p.ci
    return f"{p.k} of {p.n} ({100 * p.k / p.n:.1f}%; {100 * low:.1f}% to {100 * high:.1f}%)"


def report_text(report: Report) -> str:
    lines = [f"Data Check calibration: seed {report.seed}, {report.per_family} files of each kind, "
             f"{len(report.results)} files",
             "Planted, found (95 in 100 needed for each):"]
    for rule in RULES:
        lines.append(f"  {rule}: {_share(report.planted[rule])}")
        parts = ", ".join(f"{lay} {report.layouts[f'{rule}/{lay}'].k}/{report.layouts[f'{rule}/{lay}'].n}"
                          for lay in LAYOUTS)
        lines.append(f"    by layout: {parts}")
    lines.append(f"Planted, flagged beyond the planted one: {report.planted_other} files")
    lines.append("Near the bar, found (reported only):")
    for f in EDGE:
        lines.append(f"  {f}: {_share(report.edge[f])}")
    under_k = sum(p.k for p in report.under.values())
    under_n = sum(p.n for p in report.under.values())
    lines.append(f"Under the bar (too weak to flag), flagged (none allowed): {under_k} of {under_n} files")
    for f in UNDER:
        lines.append(f"  {f}: {report.under[f].k} of {report.under[f].n}")
    lines.append(f"Honest, reason in the file, flagged (none allowed): {_share(report.honest_total)}")
    for f in HONEST:
        lines.append(f"  {f}: {report.honest[f].k} of {report.honest[f].n}")
    lines.append("Honest, reason only in words, flagged (reported only; the read of the paper decides these):")
    for f in WORDS:
        lines.append(f"  {f}: {report.words[f].k} of {report.words[f].n}")
    lines.append(f"Unreadable or too many matches: {report.unreadable} files")
    if report.duplicate is not None:
        lines += _duplicate_lines(report.duplicate)
    if report.gate:
        lines.append("Gate D1: passes")
    else:
        lines.append("Gate D1: fails")
        lines += [f"  - {r}" for r in report.reasons]
    return "\n".join(lines) + "\n"


def _duplicate_lines(d: DuplicateCalibration) -> list:
    lines = [f"Rule 5, duplicate records: {len(d.results)} more files",
             f"  Planted, found (95 in 100 needed): {_share(d.planted)}",
             "    by layout: " + ", ".join(f"{lay} {d.layouts[lay].k}/{d.layouts[lay].n}" for lay in LAYOUTS),
             f"  Planted, flagged beyond the planted ones: {d.planted_other} files"]
    under_k = sum(p.k for p in d.under.values())
    under_n = sum(p.n for p in d.under.values())
    lines.append(f"  Under the bar, flagged (none allowed): {under_k} of {under_n} files")
    lines += [f"    {f}: {d.under[f].k} of {d.under[f].n}" for f in DUP_UNDER]
    lines.append(f"  Honest, flagged (none allowed): {_share(d.honest_total)}")
    lines += [f"    {f}: {_share(d.honest[f])}" for f in DUP_HONEST]
    lines.append(f"  Unreadable or too many matches: {d.unreadable} files")
    return lines


def _duplicate_dict(d: DuplicateCalibration) -> dict:
    return {
        "files": len(d.results),
        "gate": {"passes": d.gate, "reasons": list(d.reasons)},
        "planted": _with_ci(d.planted, "found"),
        "layouts": {lay: {"found": p.k, "files": p.n} for lay, p in d.layouts.items()},
        "planted_other_flags": d.planted_other,
        "under": {f: {"flagged": p.k, "files": p.n} for f, p in d.under.items()},
        "honest": {f: _with_ci(p, "flagged") for f, p in d.honest.items()},
        "honest_total": _with_ci(d.honest_total, "flagged"),
        "unreadable_or_too_many": d.unreadable,
        "cases": [{"group": r.group, "family": r.family, "file_name": r.file_name, "skipped": r.skipped,
                   "too_many": list(r.too_many), "flagged": r.flagged, "detected": r.detected,
                   "other_flags": r.other_flags, "counts": [[rule, outcome, reason, count]
                                                            for (rule, outcome, reason), count in r.counts]}
                  for r in d.results],
    }


def _with_ci(p: Proportion, key: str) -> dict:
    ci = p.ci
    return {key: p.k, "files": p.n, "low": None if ci is None else ci[0], "high": None if ci is None else ci[1]}


def report_dict(report: Report) -> dict:
    out = _report_dict(report)
    if report.duplicate is not None:
        out["duplicate"] = _duplicate_dict(report.duplicate)
    return out


def _report_dict(report: Report) -> dict:
    return {
        "seed": report.seed,
        "per_family": report.per_family,
        "files": len(report.results),
        "gate": {"passes": report.gate, "reasons": list(report.reasons)},
        "planted": {rule: _with_ci(report.planted[rule], "found") for rule in RULES},
        "layouts": {key: {"found": p.k, "files": p.n} for key, p in report.layouts.items()},
        "planted_other_flags": report.planted_other,
        "edge": {f: _with_ci(report.edge[f], "found") for f in EDGE},
        "under": {f: {"flagged": report.under[f].k, "files": report.under[f].n} for f in UNDER},
        "honest": {f: {"flagged": report.honest[f].k, "files": report.honest[f].n} for f in HONEST},
        "honest_total": _with_ci(report.honest_total, "flagged"),
        "words": {f: {"flagged": report.words[f].k, "files": report.words[f].n} for f in WORDS},
        "unreadable_or_too_many": report.unreadable,
        "cases": [{"group": r.group, "family": r.family, "file_name": r.file_name, "skipped": r.skipped,
                   "too_many": list(r.too_many), "flagged": r.flagged, "detected": r.detected,
                   "other_flags": r.other_flags, "counts": [[rule, outcome, reason, count]
                                                            for (rule, outcome, reason), count in r.counts]}
                  for r in report.results],
    }

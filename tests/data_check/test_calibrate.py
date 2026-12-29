"""Task D6: scoring the made-up files, the report and gate D1, and the command."""
import json
import math
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openpyxl")

from data_check import calibrate as cal  # noqa: E402
from data_check.__main__ import main  # noqa: E402
from data_check.calibrate import (CaseResult, Proportion, Report, calibrate, detects, report_dict,  # noqa: E402
                                  report_text, score_case, summarise, wilson)
from data_check.check import Match  # noqa: E402
from data_check.synth import EDGE, HONEST, LAYOUTS, RULES, UNDER, WORDS, Case, Target, jobs, make_case  # noqa: E402

FORBIDDEN = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")


# ------------------------------------------------------------------------------------------------ the interval

def test_wilson_is_table_checks_own():
    tc = pytest.importorskip("table_check.calibrate")
    assert cal._Z == tc._Z == 1.959963984540054
    for n in list(range(0, 61)) + [99, 100, 101, 400, 1900, 3900]:
        for k in sorted({0, 1, n // 3, n // 2, n - 1, n} - {-1}):
            if 0 <= k <= n:
                assert wilson(k, n) == tc.wilson(k, n)
    assert wilson(0, 0) is None


def test_wilson_values():
    low, high = wilson(100, 100)
    assert high == 1.0 and abs(low - 0.963007) < 1e-6
    low, high = wilson(0, 1900)
    assert 0.0 <= low < 1e-12 and abs(high - 0.0020177) < 1e-6
    low, high = wilson(95, 100)
    assert abs(low - 0.888250) < 1e-6 and abs(high - 0.978456) < 1e-6


def test_proportion():
    assert Proportion(3, 4).rate == 0.75 and Proportion(3, 4).ci == wilson(3, 4)
    assert Proportion(0, 0).rate is None and Proportion(0, 0).ci is None


# ------------------------------------------------------------------------------------------------ detection

def _s(sheet, column, first_row):
    return NS(sheet=sheet, column=column, first_row=first_row)


def _m(rule, item, outcome="flagged"):
    return Match(rule, item, outcome, None)


COPY = Target("copy", ("data", 3, 1, 40), ("data", 7, 1, 40))
MULT = Target("multiple", ("data", 3, 1, 40), ("data", 7, 1, 40), Decimal("0.59"))
SHIFT = Target("shift", ("data", 3, 1, 40), ("data", 7, 1, 40), Decimal("-0.0042"))
RUN = Target("run", ("data", 3, 20, 34), ("data", 7, 50, 64))


def test_a_copy_is_found_by_its_two_series_in_either_order():
    assert detects(COPY, _m("copy", NS(a=_s("data", 3, 1), b=_s("data", 7, 1))))
    assert detects(COPY, _m("copy", NS(a=_s("data", 7, 1), b=_s("data", 3, 1))))
    assert not detects(COPY, _m("copy", NS(a=_s("data", 3, 1), b=_s("data", 8, 1))))
    assert not detects(COPY, _m("copy", NS(a=_s("data", 3, 1), b=_s("data", 7, 2))))
    assert not detects(COPY, _m("copy", NS(a=_s("other", 3, 1), b=_s("data", 7, 1))))
    assert not detects(COPY, _m("copy", NS(a=_s("data", 3, 1), b=_s("data", 7, 1)), "below_bar"))
    assert not detects(COPY, _m("copy", NS(a=_s("data", 3, 1), b=_s("data", 7, 1)), "set_aside"))
    assert not detects(COPY, _m("multiple", NS(a=_s("data", 3, 1), b=_s("data", 7, 1), low=1, high=1)))
    assert not detects(None, _m("copy", NS(a=_s("data", 3, 1), b=_s("data", 7, 1))))


def test_a_multiple_needs_its_factor_inside_the_range():
    f = Fraction("0.59")
    item = NS(a=_s("data", 3, 1), b=_s("data", 7, 1), low=f - Fraction(1, 10 ** 6), high=f + Fraction(1, 10 ** 6))
    assert detects(MULT, _m("multiple", item))
    item = NS(a=_s("data", 7, 1), b=_s("data", 3, 1), low=1 / f - Fraction(1, 10 ** 6), high=1 / f + Fraction(1, 10 ** 6))
    assert detects(MULT, _m("multiple", item))       # the other way round: 1/k
    item = NS(a=_s("data", 7, 1), b=_s("data", 3, 1), low=f - Fraction(1, 10 ** 6), high=f + Fraction(1, 10 ** 6))
    assert not detects(MULT, _m("multiple", item))
    item = NS(a=_s("data", 3, 1), b=_s("data", 7, 1), low=f, high=f)
    assert detects(MULT, _m("multiple", item))       # the ends count
    item = NS(a=_s("data", 3, 1), b=_s("data", 7, 1), low=f + Fraction(1, 10 ** 9), high=f + Fraction(1, 10 ** 6))
    assert not detects(MULT, _m("multiple", item))
    item = NS(a=_s("data", 3, 1), b=_s("data", 7, 1), low=f - Fraction(1, 10 ** 6), high=f - Fraction(1, 10 ** 9))
    assert not detects(MULT, _m("multiple", item))
    assert not detects(MULT, _m("shift", NS(a=_s("data", 3, 1), b=_s("data", 7, 1), low=f, high=f)))


def test_a_shift_needs_its_constant_inside_the_range():
    c = Fraction("-0.0042")
    item = NS(a=_s("data", 3, 1), b=_s("data", 7, 1), low=c, high=c)
    assert detects(SHIFT, _m("shift", item))
    item = NS(a=_s("data", 7, 1), b=_s("data", 3, 1), low=-c, high=-c)
    assert detects(SHIFT, _m("shift", item))         # the other way round: -c
    item = NS(a=_s("data", 7, 1), b=_s("data", 3, 1), low=c, high=c)
    assert not detects(SHIFT, _m("shift", item))


def test_a_run_needs_both_places_exactly():
    def run(a, ra, b, rb):
        return _m("run", NS(a=_s("data", a, 1), b=_s("data", b, 1), rows_a=ra, rows_b=rb))
    assert detects(RUN, run(3, (20, 34), 7, (50, 64)))
    assert detects(RUN, run(7, (50, 64), 3, (20, 34)))
    assert not detects(RUN, run(3, (20, 33), 7, (50, 63)))     # one row short
    assert not detects(RUN, run(3, (19, 34), 7, (49, 64)))     # one row long
    assert not detects(RUN, run(3, (20, 34), 8, (50, 64)))
    assert not detects(RUN, _m("run", run(3, (20, 34), 7, (50, 64)).item, "excused"))
    assert not detects(RUN, _m("copy", run(3, (20, 34), 7, (50, 64)).item))


def test_score_case():
    good = _m("copy", NS(a=_s("data", 3, 1), b=_s("data", 7, 1)))
    other = _m("copy", NS(a=_s("data", 4, 1), b=_s("data", 5, 1)))
    quiet = _m("copy", NS(a=_s("data", 4, 1), b=_s("data", 6, 1)), "set_aside")
    fc = NS(skipped=None, too_many=(), matches=(good, other, quiet), counts=((("copy", "flagged", ""), 2),))
    case = Case("planted", "copy/block", "file_00001.xlsx", (), COPY)
    r = score_case(case, fc)
    assert r == CaseResult("planted", "copy/block", "file_00001.xlsx", None, (), 2, True, 1,
                           ((("copy", "flagged", ""), 2),))
    fc = NS(skipped=None, too_many=("run",), matches=(other,), counts=())
    r = score_case(case, fc)
    assert (r.detected, r.flagged, r.other_flags, r.too_many) == (False, 1, 1, ("run",))
    honest = Case("honest", "axes", "file_00002.xlsx", ())
    r = score_case(honest, NS(skipped="unreadable", too_many=(), matches=(), counts=()))
    assert (r.detected, r.flagged, r.other_flags, r.skipped) == (None, 0, 0, "unreadable")


# ------------------------------------------------------------------------------------------------ the report

def _results(per_family=1, change=None):
    out = []
    for number, (group, family) in enumerate(jobs(per_family), 1):
        target = group in ("planted", "edge")
        r = CaseResult(group, family, f"file_{number:05d}.xlsx", None, (), 1 if target or group == "words" else 0,
                       True if target else None, 0, ())
        if change:
            r = change(r)
        out.append(r)
    return out


def test_summarise_counts_every_group():
    rep = summarise("1", 2, _results(2), min_files=1)
    assert isinstance(rep, Report)
    assert rep.seed == "1" and rep.per_family == 2 and len(rep.results) == 78
    assert rep.planted == {rule: Proportion(2, 2) for rule in RULES}
    assert rep.layouts["copy/block"] == Proportion(1, 1) and rep.layouts["copy/csv"] == Proportion(0, 0)
    assert set(rep.layouts) == {f"{r}/{lay}" for r in RULES for lay in LAYOUTS}
    assert rep.edge == {f: Proportion(2, 2) for f in EDGE}
    assert rep.under == {f: Proportion(0, 2) for f in UNDER}
    assert rep.honest == {f: Proportion(0, 2) for f in HONEST}
    assert rep.honest_total == Proportion(0, 38)
    assert rep.words == {f: Proportion(2, 2) for f in WORDS}
    assert (rep.planted_other, rep.unreadable, rep.gate, rep.reasons) == (0, 0, True, ())


def _set(r, **kw):
    return CaseResult(**{**r.__dict__, **kw})


def test_the_gate_needs_95_in_100_for_each_rule():
    def miss(k):
        state = {"n": 0}

        def change(r):
            if r.family.startswith("run/"):
                state["n"] += 1
                if state["n"] <= k:
                    return _set(r, detected=False, flagged=0)
            return r
        return change

    rep = summarise("1", 20, _results(20, miss(1)), min_files=20)
    assert rep.planted["run"] == Proportion(19, 20) and rep.gate is True
    rep = summarise("1", 20, _results(20, miss(2)), min_files=20)
    assert rep.planted["run"] == Proportion(18, 20) and rep.gate is False
    assert rep.reasons == ("run: found in 18 of 20 files, fewer than 95 in 100",)


def test_the_gate_allows_no_honest_flag_no_flag_under_the_bar_and_nothing_beyond_the_planted_one():
    rep = summarise("1", 1, _results(1, lambda r: _set(r, flagged=1) if r.family == "kelvin" else r), min_files=1)
    assert rep.gate is False and rep.honest["kelvin"] == Proportion(1, 1) and rep.honest_total == Proportion(1, 19)
    assert rep.reasons == ("honest files flagged: 1",)
    rep = summarise("1", 1, _results(1, lambda r: _set(r, flagged=2) if r.group == "under" else r), min_files=1)
    assert rep.reasons == ("files under the bar flagged: 9",)
    rep = summarise("1", 1, _results(1, lambda r: _set(r, other_flags=1, flagged=2) if r.family == "edge_run" else r),
                    min_files=1)
    assert rep.reasons == ("planted files with a flag beyond the planted one: 1",)
    rep = summarise("1", 1, _results(1, lambda r: _set(r, skipped="unreadable") if r.group == "words" else r),
                    min_files=1)
    assert rep.reasons == ("files unreadable or with too many matches: 5",)
    rep = summarise("1", 1, _results(1, lambda r: _set(r, too_many=("copy",)) if r.family == "axes" else r),
                    min_files=1)
    assert rep.reasons == ("files unreadable or with too many matches: 1",)
    # words and edge are reported, never gated
    rep = summarise("1", 1, _results(1, lambda r: _set(r, detected=False, flagged=0) if r.group == "edge" else
                                     (_set(r, flagged=0) if r.group == "words" else r)), min_files=1)
    assert rep.gate is True and rep.edge["edge_copy"] == Proportion(0, 1) and rep.words["near_copy"] == Proportion(0, 1)


def test_reasons_come_in_a_fixed_order():
    def change(r):
        if r.family.startswith("copy/"):
            return _set(r, detected=False, flagged=0)
        if r.family == "shift/block":
            return _set(r, detected=False, flagged=0)
        if r.group in ("honest", "under") or r.family == "edge_copy":
            return _set(r, flagged=1, other_flags=1, skipped="unreadable")
        return r
    rep = summarise("x", 1, _results(1, change), min_files=1)
    assert rep.reasons == ("copy: found in 0 of 1 files, fewer than 95 in 100",
                           "shift: found in 0 of 1 files, fewer than 95 in 100",
                           "planted files with a flag beyond the planted one: 1",
                           "files under the bar flagged: 9",
                           "honest files flagged: 19",
                           "files unreadable or with too many matches: 29")


TEXT_1 = """\
Data Check calibration: seed 1, 1 files of each kind, 39 files
Planted, found (95 in 100 needed for each):
  copy: 1 of 1 (100.0%; 20.7% to 100.0%)
    by layout: block 1/1, sheets 0/0, two_headings 0/0, wide 0/0, blanks 0/0, hidden 0/0, csv 0/0
  multiple: 1 of 1 (100.0%; 20.7% to 100.0%)
    by layout: block 1/1, sheets 0/0, two_headings 0/0, wide 0/0, blanks 0/0, hidden 0/0, csv 0/0
  shift: 1 of 1 (100.0%; 20.7% to 100.0%)
    by layout: block 1/1, sheets 0/0, two_headings 0/0, wide 0/0, blanks 0/0, hidden 0/0, csv 0/0
  run: 1 of 1 (100.0%; 20.7% to 100.0%)
    by layout: block 1/1, sheets 0/0, two_headings 0/0, wide 0/0, blanks 0/0, hidden 0/0, csv 0/0
Planted, flagged beyond the planted one: 0 files
Near the bar, found (reported only):
  edge_copy: 1 of 1 (100.0%; 20.7% to 100.0%)
  edge_run: 1 of 1 (100.0%; 20.7% to 100.0%)
Under the bar (too weak to flag), flagged (none allowed): 0 of 9 files
  short_copy: 0 of 1
  coarse_copy: 0 of 1
  two_digit_copy: 0 of 1
  low_information_copy: 0 of 1
  short_run: 0 of 1
  one_value: 0 of 1
  noisy_multiple: 0 of 1
  one_row_off: 0 of 1
  affine: 0 of 1
Honest, reason in the file, flagged (none allowed): 0 of 19 (0.0%; 0.0% to 16.8%)
  shared_control: 0 of 1
  same_variable: 0 of 1
  normalised: 0 of 1
  converted: 0 of 1
  kelvin: 0 of 1
  centred: 0 of 1
  rounded: 0 of 1
  coarse: 0 of 1
  recoded: 0 of 1
  formulas: 0 of 1
  axes: 0 of 1
  stacked: 0 of 1
  seasonal: 0 of 1
  made_up_name: 0 of 1
  summary_sheet: 0 of 1
  lagged: 0 of 1
  group_lookup: 0 of 1
  missing_codes: 0 of 1
  independent: 0 of 1
Honest, reason only in words, flagged (reported only; the read of the paper decides these):
  near_copy: 1 of 1
  inflation: 1 of 1
  stacked_no_id: 1 of 1
  summary_renamed: 1 of 1
  simulation_unnamed: 1 of 1
Unreadable or too many matches: 0 files
Gate D1: passes
"""


def test_report_text_exactly():
    assert report_text(summarise("1", 1, _results(1), min_files=1)) == TEXT_1


def test_report_text_lists_the_reasons_when_the_gate_fails():
    rep = summarise("1", 1, _results(1, lambda r: _set(r, flagged=1) if r.family == "kelvin" else r), min_files=1)
    text = report_text(rep)
    assert text.endswith("Gate D1: fails\n  - honest files flagged: 1\n")
    assert "  kelvin: 1 of 1\n" in text
    assert "Honest, reason in the file, flagged (none allowed): 1 of 19 (5.3%; 0.9% to 24.6%)\n" in text


def test_report_dict_is_plain_json():
    rep = summarise("1", 1, _results(1), min_files=1)
    d = report_dict(rep)
    again = json.loads(json.dumps(d))
    assert again == d
    assert set(d) == {"seed", "per_family", "files", "gate", "planted", "layouts", "planted_other_flags", "edge",
                      "under", "honest", "honest_total", "words", "unreadable_or_too_many", "cases"}
    assert d["gate"] == {"passes": True, "reasons": []}
    assert d["planted"]["copy"]["found"] == 1 and d["planted"]["copy"]["files"] == 1
    assert d["planted"]["copy"]["high"] == 1.0
    assert d["layouts"]["copy/sheets"] == {"found": 0, "files": 0}
    assert d["honest_total"]["flagged"] == 0 and d["honest_total"]["files"] == 19
    assert d["under"]["affine"] == {"flagged": 0, "files": 1}
    assert len(d["cases"]) == 39
    assert d["cases"][0] == {"group": "planted", "family": "copy/block", "file_name": "file_00001.xlsx",
                             "skipped": None, "too_many": [], "flagged": 1, "detected": True, "other_flags": 0,
                             "counts": []}


# ------------------------------------------------------------------------------------------------ the whole measure

def test_calibrate_once_of_each_kind(tmp_path):
    rep = calibrate(1, "11", keep=tmp_path / "kept", min_files=1)
    assert len(rep.results) == 39 and rep.gate is True, rep.reasons
    assert [(r.group, r.family) for r in rep.results] == jobs(1)
    assert all(r.detected for r in rep.results if r.group in ("planted",))
    kept = sorted(p.name for p in (tmp_path / "kept").iterdir())
    assert len(kept) == 39 and "file_00001.xlsx" in kept and "file_00039.xlsx" in kept
    text = report_text(rep)
    assert not any(stem in text.lower() for stem in FORBIDDEN)


def test_calibrate_every_layout(tmp_path):
    rep = calibrate(7, "12", min_files=7)
    assert rep.gate is True, rep.reasons
    assert all(p == Proportion(1, 1) for p in rep.layouts.values())
    assert rep.honest_total == Proportion(0, 7 * 19)
    # a summary sheet that lists the same units under a new heading is excused since rule C3
    assert all(p.k == p.n == 7 for f, p in rep.words.items() if f != "summary_renamed")
    assert rep.words["summary_renamed"] == Proportion(0, 7)


def test_calibrate_leaves_no_files_behind(tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    calibrate(1, "13")
    assert list(tmp_path.iterdir()) == []


def test_calibrate_is_repeatable():
    a, b = calibrate(1, "14"), calibrate(1, "14")
    assert a == b


# ------------------------------------------------------------------------------------------------ the command

def test_command(tmp_path, capsys):
    out = tmp_path / "r.json"
    # one file of each kind is too few for the gate: the command still reports, and exits 1
    assert main(["calibrate", "--per-family", "1", "--seed", "15", "--json", str(out)]) == 1
    printed = capsys.readouterr().out
    assert printed.startswith("Data Check calibration: seed 15, 1 files of each kind, 39 files\n")
    assert ("Gate D1: fails\n  - copy: only 1 planted files, at least 100 needed\n"
            "  - multiple: only 1 planted files, at least 100 needed\n") in printed
    assert printed.splitlines()[-1].startswith("Took ")
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["seed"] == "15" and d["files"] == 39 and d["gate"]["passes"] is False


def test_command_exits_1_when_the_gate_fails(monkeypatch, capsys):
    real = cal.summarise

    def failing(seed, per_family, results, min_files=100):
        results = [_set(r, flagged=1) if r.group == "honest" else r for r in results]
        return real(seed, per_family, results, 1)
    monkeypatch.setattr(cal, "summarise", failing)
    assert main(["calibrate", "--per-family", "1"]) == 1
    assert "Gate D1: fails\n  - honest files flagged: 19\n" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [[], ["other"], ["calibrate", "--per-family", "0"], ["calibrate", "--per-family", "x"],
                                  ["calibrate", "--nothing"]])
def test_command_refuses_what_it_does_not_know(argv, capsys):
    assert main(argv) == 2


def test_the_gate_needs_100_planted_files_of_each_rule():
    # after a review: 1 of 1 found used to pass
    rep = summarise("1", 1, _results(1))
    assert rep.gate is False
    assert rep.reasons == tuple(f"{rule}: only 1 planted files, at least 100 needed" for rule in RULES)
    rep = summarise("1", 99, _results(99))
    assert rep.gate is False and len(rep.reasons) == 4
    rep = summarise("1", 100, _results(100))
    assert rep.gate is True and rep.reasons == ()
    assert cal.GATE_MIN_FILES == 100

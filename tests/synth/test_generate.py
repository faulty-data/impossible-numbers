# tests/synth/test_generate.py
from tests.builders import STRICT
from collections import Counter
from table_check.params import Params
from table_check.runner import run_table
from table_check.checks.base import CheckType
from table_check.synth.generate import generate_suite, write_suite, synth_from_dict, LAYOUTS
import json

SUITE = generate_suite(seed=7, n_tables=70)

def test_half_planted_evenly():
    planted = [s.planted.check for s in SUITE if s.planted]
    assert len(planted) == 35 and set(Counter(planted).values()) == {7}
    assert Counter(s.layout for s in SUITE) == {l: 10 for l in LAYOUTS}

def test_clean_tables_raise_nothing():
    for s in SUITE:
        if not s.planted:
            o = run_table(s.table, s.table, Params())
            assert o.status == "clean" and o.tested > 0 and not o.held_flags and not o.set_aside_flags, (s.table.table_id, o.status, o.flags, o.set_aside_flags, o.problems)

def test_each_plant_caught_exactly_once():
    for s in SUITE:
        if s.planted:
            o = run_table(s.table, s.table, STRICT)   # 1.2.1 rules: an understatement beside a planted error is set aside
            assert o.status == "flags" and len(o.flags) == 1, (s.table.table_id, o.status, o.flags)
            f = o.flags[0]
            assert f.check == s.planted.check and set(f.cells) & set(s.planted.cells)

def test_hard_layout_conventions_in_truth():
    dash = next(s for s in SUITE if s.layout == "dash_minus" and s.table.kind == "regression")
    assert any("–" in c.raw for c in dash.table.cells)
    foot = next(s for s in SUITE if s.layout == "footnote_marks" and s.table.kind == "regression")
    assert set(foot.table.notes.star_legend) == {"†", "‡", "§"}

def test_deterministic_and_round_trip(tmp_path):
    assert generate_suite(seed=7, n_tables=70) == SUITE
    write_suite(SUITE[:3], tmp_path)
    d = json.loads((tmp_path / "truth" / f"{SUITE[1].table.table_id}.json").read_text(encoding="utf-8"))
    assert synth_from_dict(d) == SUITE[1]

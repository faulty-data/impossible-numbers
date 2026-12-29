"""Tests of the leads pass (design note leads-pass, tests 1 to 12)."""
from __future__ import annotations

import ast
import json
import random
import re
from dataclasses import replace
from pathlib import Path

import pytest

from leads.families import (alone_flags, equal_spreads, face_value, last_digits, one_reader, recorded, repeated_lines,
                            sig_digits)
from leads.scan import scan, score, table_leads, write_report
from table_check.model import Cell, Role, Table, TableNotes, table_to_dict
from table_check.params import Params, load_params
from table_check.runner import run_table
from table_check.synth.generate import generate_suite
from table_check.synth.honest import generate_honest

REPO = Path(__file__).resolve().parents[2]
PARAMS = load_params(REPO / "protocol" / "protocol.toml")
BANNED = re.compile(r"fraud|fabricat|misconduct|manipulat|intent|dishonest|falsif", re.I)


def _alter(table: Table, avoid: set) -> Table | None:
    """Reading B: the table with one numeric cell not in `avoid` printed one last digit higher."""
    for i, c in enumerate(table.cells):
        if (c.row_label, c.col_label) in avoid or c.role == Role.STARS:
            continue
        m = re.search(r"(\d)(?!.*\d)", c.raw)
        if not m:
            continue
        d = (int(m.group(1)) + 1) % 10
        raw = c.raw[:m.start()] + str(d) + c.raw[m.end():]
        cells = list(table.cells)
        cells[i] = replace(c, raw=raw)
        return replace(table, cells=tuple(cells))
    return None


def _planted(seed=41, n=200):
    return [st for st in generate_suite(seed, n) if st.planted is not None]


# 1. Both readings print the planted cells alike but differ elsewhere: a corroborated L1 lead on the planted cells.
def test_1_l1_corroborated_behind_disagreement():
    caught = tried = 0
    for st in _planted():
        a = st.table
        o = run_table(a, a, PARAMS)
        if not (o.flags or o.held_flags):
            continue
        planted = {(k.row, k.col) for k in st.planted.cells}
        used = {(k.row, k.col) for f in list(o.flags) + list(o.held_flags) for k in f.cells}
        # Counts checks test a whole sum group; any cell of a group the flag uses changes it.
        groups = {(k.row, k.col) for g in a.sum_groups for k in (*g.parts, g.total)
                  if used & {(k2.row, k2.col) for k2 in (*g.parts, g.total)}}
        b = _alter(a, used | groups)
        if b is None or run_table(b, b, PARAMS).status == "incoherent":
            continue                     # the alteration itself broke a relation of reading B
        tried += 1
        ls = one_reader(a, b, PARAMS)
        if any(l.family == "L1c" and planted & {(c[0], c[1]) for c in l.cells} for l in ls):
            caught += 1
    assert tried >= 20
    assert caught / tried >= 0.95, (caught, tried)


# 2. Reading B misreads a planted cell, so the registered run loses the flag: the scan gives an L1 lead from A.
def test_2_l1_single_reader_flag_lost_to_the_gate():
    found = tried = 0
    for st in _planted():
        a = st.table
        if not run_table(a, a, PARAMS).flags:
            continue
        k = st.planted.cells[0]
        others = {(c.row_label, c.col_label) for c in a.cells} - {(k.row, k.col)}
        b = _alter(a, others)
        if b is None:
            continue
        reg = run_table(a, b, PARAMS)
        if reg.flags or reg.held_flags:
            continue                     # the registered run still raises it from the other cells
        tried += 1
        _, ls, _ = table_leads(a, b, PARAMS)
        if any(l.family == "L1" and "A" in l.reading for l in ls):
            found += 1
    assert tried >= 10 and found / tried >= 0.8, (found, tried)


# 3. Honest tables with one altered cell in reading B: the rate is counted and reported, not limited.
def test_3_l1_on_honest_tables_is_measured(capsys):
    honest = [st for st in generate_suite(41, 200) if st.planted is None]
    leads = tables = 0
    for st in honest:
        b = _alter(st.table, set())
        if b is None:
            continue
        tables += 1
        leads += bool(one_reader(st.table, b, PARAMS))
    print(f"honest tables with an L1 lead: {leads} of {tables}")
    assert tables >= 50


# 4. Recorded flags: one lead each, right family.
def test_4_recorded():
    f = {"check": "stars", "cells": [["x", "M1", "coef"]], "arithmetic": "a", "direction": "over",
         "crosses_line": True}
    o = {"paper_id": "p", "table_id": "t", "held_flags": [f], "split_flags": [{**f, "reading": "B"}],
         "set_aside_flags": [f]}
    fams = sorted(l.family for l in recorded(o))
    assert fams == ["L2aside", "L2held", "L2split"]


def _reg(coef, se, marker, legend=None, decimals_note=""):
    legend = legend or {"*": 0.05, "**": 0.01, "***": 0.001}
    cells = (Cell("Treatment", "Model 1", Role.COEF, f"{coef}{marker}"), Cell("Treatment", "Model 1", Role.SE, f"({se})"))
    return Table("p", "t", "regression", cells, TableNotes(parens_hold="se", star_legend=legend, tails=2, test_dist="z"))


# 5. Face value.
def test_5_face_value():
    assert face_value(_reg("0.20", "0.10", "*"), PARAMS) == []
    ls = face_value(_reg("0.19", "0.11", "**"), PARAMS)
    assert len(ls) == 1 and ls[0].direction == "over" and ls[0].crosses_line is True    # p .084 against **
    ls = face_value(_reg("0.30", "0.11", "***"), PARAMS)   # z 2.73, p .006: claims p<.001, still under .05
    assert len(ls) == 1 and ls[0].crosses_line is False
    assert face_value(_reg("0.196", "0.100", "*"), PARAMS) == []
    ls = face_value(_reg("0.15", "0.10", "*"), PARAMS)     # z 1.5, needs 1.96: claims p<.05, p is .13
    assert len(ls) == 1 and ls[0].crosses_line is True
    t = _reg("0.40", "0.10", "")                            # z 4.0 printed with no star ...
    assert face_value(t, PARAMS) == []                      # ... in a column that prints no markers: no lead
    t = replace(t, cells=t.cells + (Cell("Age", "Model 1", Role.COEF, "0.90***"), Cell("Age", "Model 1", Role.SE, "(0.10)")))
    ls = face_value(t, PARAMS)                              # ... in a column that does print markers
    assert any(l.family == "L3u" and l.direction == "under" and not l.crosses_line for l in ls)


def test_5b_face_value_reads_rounding_and_one_tail_the_papers_way():
    assert face_value(_reg("-0.01", "0.01", "*"), PARAMS) == []          # -0.0149 / 0.0050 gives t near 3
    t = _reg(".145", ".087", "*")
    t1 = replace(t, notes=replace(t.notes, tails=None, test_dist=None))
    assert face_value(t1, PARAMS) == []                                  # one tail: 1.69 or more passes 1.645
    assert face_value(t, PARAMS) != []                                   # stated two tails: needs 1.96


def test_r6_l1_role_clash_is_not_a_lead():
    a = Table("p", "t", "regression", (Cell("x", "M", Role.COEF, "0.006***"), Cell("x", "M", Role.T, "0.000"),
                                       Cell("y", "M", Role.COEF, "0.5"), Cell("y", "M", Role.SE, "0.1")),
              TableNotes(star_legend={"*": 0.05, "**": 0.01, "***": 0.001}, tails=2, test_dist="z"))
    b = replace(a, cells=(Cell("x", "M", Role.COEF, "0.006***"), Cell("x", "M", Role.SE, "0.000"),
                          Cell("y", "M", Role.COEF, "0.6"), Cell("y", "M", Role.SE, "0.1")))
    assert not [l for l in one_reader(a, b, PARAMS) if l.reading == "A" and l.cells[0][0] == "x"]


def _desc(rows: dict[str, list[str]], role=Role.MEAN, cols=("G1", "G2", "G3", "G4", "G5")):
    cells = tuple(Cell(r, c, role, v) for r, vals in rows.items() for c, v in zip(cols, vals))
    return Table("p", "t", "descriptive", cells, TableNotes())


# 6. Repeated row or column.
def test_6_repeated_lines():
    t = _desc({"Age": ["34.2", "35.1", "36.8", "33.9", "40.2"], "Income": ["34.2", "35.1", "36.8", "33.9", "40.2"],
               "Height": ["1.71", "1.68", "1.75", "1.70", "1.66"]})
    ls = repeated_lines(t)
    assert len(ls) == 1 and ls[0].family == "L4a"
    t2 = _desc({"Age": ["34.2", "35.1", "36.8", "33.9", "40.2"], "Income": ["34.2", "35.1", "12.8", "13.9", "10.2"]})
    assert repeated_lines(t2) == []
    t3 = _desc({"A": ["0", "1", "100", "0", "1"], "B": ["0", "1", "100", "0", "1"]})
    assert repeated_lines(t3) == []


# 7. Equal spreads.
def test_7_equal_spreads():
    cols = ("G1", "G2", "G3")
    cells = []
    for c, m in zip(cols, ("40.1", "45.2", "50.3")):
        cells += [Cell("Score", c, Role.MEAN, m), Cell("Score", c, Role.SD, "12.34")]
    t = Table("p", "t", "descriptive", tuple(cells), TableNotes())
    assert len(equal_spreads(t)) == 1
    cells2 = [replace(c, raw="1.2") if c.role == Role.SD else c for c in cells]
    assert equal_spreads(replace(t, cells=tuple(cells2))) == []


# 8. Last digits.
def test_8_last_digits():
    rng = random.Random(8)
    def tab(vals):
        return Table("p", "t", "descriptive", tuple(Cell(f"r{i}", "c", Role.MEAN, v) for i, v in enumerate(vals)),
                     TableNotes())
    uniform = [f"{rng.randint(10, 99)}.{rng.randint(0, 9)}" for _ in range(200)]
    assert last_digits([tab(uniform)]) == []
    fives = [f"{rng.randint(10, 99)}.{rng.choice('05')}" for _ in range(200)]
    assert len(last_digits([tab(fives)])) == 1


def test_sig_digits():
    assert sig_digits("0.0450") == 3 and sig_digits("12.34") == 4 and sig_digits("1.2") == 2 and sig_digits("—") == 0


# 9. Ranking.
def test_9_ranking():
    from leads.families import Lead
    a = Lead("L1c", "p", "t", [], "", crosses_line=True)
    b = Lead("L4b", "p", "t", [], "")
    assert score(a, "key", True) > score(b, "not_key", False)


# 10. Wording, over a whole scan of made-up pairs (planted and honest, with altered B readings).
def test_10_scan_and_wording(tmp_path):
    pairs = tmp_path / "pairs"
    pairs.mkdir()
    suite = generate_suite(51, 120) + generate_honest(51, 40)
    for i, st in enumerate(suite):
        a = replace(st.table, table_id=f"T{i}", paper_id=f"P{i % 7}")
        b = _alter(a, set()) if i % 3 == 0 else a
        for name, t in (("a", a), ("b", b or a)):
            (pairs / f"x{i:03d}.{name}.json").write_text(json.dumps(table_to_dict(t)), encoding="utf-8")
    result = scan([pairs], PARAMS)
    assert result["counts"]["leads_by_family"]
    assert not any(x["family"] == "error" for x in result["leads"]), [x for x in result["leads"] if x["family"] == "error"][:3]
    write_report(result, tmp_path / "out")
    text = (tmp_path / "out" / "leads.md").read_text(encoding="utf-8") + json.dumps(result)
    assert not BANNED.search(text)
    src = "".join(p.read_text(encoding="utf-8") for p in (REPO / "src" / "leads").glob("*.py"))
    assert not BANNED.search(src)


# 11. No model call.
def test_11_no_model_client():
    for p in (REPO / "src" / "leads").glob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        names = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
                {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not any("anthropic" in n or "llm" in n for n in names), (p.name, names)


# Review points.
def _paren_reg(se_a="0.11", se_b="0.11"):
    def t(se):
        cells = (Cell("Treatment", "Model 1", Role.COEF, "0.19**"), Cell("Treatment", "Model 1", Role.PAREN, f"({se})"),
                 Cell("Age", "Model 1", Role.COEF, "0.52**"), Cell("Age", "Model 1", Role.PAREN, "(0.10)"))
        return Table("p", "t", "regression", cells,
                     TableNotes(parens_hold="se", star_legend={"*": 0.05, "**": 0.01}, tails=2, test_dist="z"))
    return t(se_a), t(se_b)


def test_r1_paren_cells_keep_their_text_and_corroboration_needs_equal_text():
    a, b = _paren_reg("0.11", "0.12")
    ls = [l for l in one_reader(a, b, PARAMS) if l.cells and l.cells[0][0] == "Treatment"]
    assert ls and all(l.family == "L1" for l in ls)
    assert all(c[3] for l in ls for c in l.cells)          # every cell carries its printed text
    a, b = _paren_reg("0.11", "0.11")
    assert any(l.family == "L1c" for l in one_reader(a, replace(b, cells=b.cells[:2] + (Cell("Age", "Model 1", Role.COEF, "0.53**"), b.cells[3])), PARAMS))


def test_r2_legend_without_the_default_line_does_not_crash():
    t = _reg("0.19", "0.11", "**", legend={"*": 0.10, "**": 0.01})
    face_value(t, PARAMS)


def test_r3_count_rows_and_round_integers():
    t = _desc({"Number of schools": ["120", "135", "150", "160", "170"],
               "Number of districts": ["120", "135", "150", "160", "170"]})
    assert repeated_lines(t) == []
    t = _desc({"Age": ["34.2", "35.1", "36.8", "33.9", "40.2"], "Age (years)": ["34.2", "35.1", "36.8", "33.9", "40.2"]})
    assert repeated_lines(t) == []
    rng = random.Random(4)
    rows = Table("p", "t", "descriptive", tuple(Cell(f"r{i}", "c", Role.MEAN, f"{rng.randint(1, 9)},{rng.randint(1, 9)}00")
                                               for i in range(150)), TableNotes())
    assert last_digits([rows]) == []


def test_r4_priority_needs_a_named_result():
    pairs_like = {"family": "L3"}
    from leads.scan import PRIORITY_FAMILIES
    assert "L4c" not in PRIORITY_FAMILIES and "L3" in PRIORITY_FAMILIES


# 12. Frozen code unchanged.
def test_r5_risk_lists_raise_the_score_and_are_listed(tmp_path):
    pairs = tmp_path / "pairs"
    pairs.mkdir()
    st = [x for x in generate_suite(41, 40) if x.planted is not None][0]
    a = replace(st.table, paper_id="W1")
    b = _alter(a, set()) or a
    for name, t in (("a", a), ("b", b)):
        (pairs / f"W1.T1.{name}.json").write_text(json.dumps(table_to_dict(t)), encoding="utf-8")
    r0 = scan([pairs], PARAMS)
    r1 = scan([pairs], PARAMS, risk={"W1": ["tortured_phrases"]})
    assert r1["counts"]["risk_papers_held"] == ["W1"]
    if r0["leads"]:
        assert r1["leads"][0]["score"] == r0["leads"][0]["score"] + 3
    write_report(r1, tmp_path / "o")


def test_r7_priority_is_capped_per_table():
    from leads import scan as sc
    assert sc.PRIORITY_PER_TABLE == 3

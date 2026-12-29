# tests/test_calibrate.py
from tests.builders import STRICT   # tests that pin the 1.2.1 rules
import json, pytest
from dataclasses import replace
from table_check.params import Params
from table_check.model import Role, save_table
from table_check.synth.generate import generate_suite, write_suite
from table_check.synth.honest import generate_honest, VARIANTS
from table_check.calibrate import wilson, calibrate, report_text, report_dict, Proportion, page_notes
@pytest.mark.parametrize("k,n,lo,hi", [(90, 100, 0.8256, 0.9448), (45, 50, 0.7864, 0.9565),
                                       (0, 10, 0.0, 0.2775), (10, 10, 0.7225, 1.0)])
def test_wilson(k, n, lo, hi):
    assert wilson(k, n) == pytest.approx((lo, hi), abs=1e-4)
def test_wilson_empty(): assert wilson(0, 0) is None and Proportion(0, 0).rate is None
def copy_all(suite, tr):
    for s in suite:
        for side in "ab": save_table(s.table, tr / f"{s.table.table_id}.{side}.json")
@pytest.fixture
def suite_dirs(tmp_path):
    suite = generate_suite(seed=11, n_tables=20); write_suite(suite, tmp_path)
    tr = tmp_path / "tx"; tr.mkdir()
    return suite, tmp_path / "truth", tr
def test_perfect_transcriptions(suite_dirs):
    suite, truth, tr = suite_dirs
    copy_all(suite, tr)
    r = calibrate(truth, tr, STRICT)
    assert r.tables == 20 and r.cell_accuracy["a"].rate == 1.0 and r.agreed_share.rate == 1.0 and r.agreed_but_wrong.k == 0
    assert all(p.rate == 1.0 for p in r.hit_rate.values()) and len(r.hit_rate) == 5 and r.false_alarm_tables == Proportion(0, 10) and r.gate1_pass
    assert r.stray_flags_on_planted == 0 and r.missing_transcripts == 0
    assert "95% CI" in report_text(r) and "Gate 1: passed" in report_text(r)
    assert calibrate(truth, None, STRICT) == r                 # the truth read as both transcriptions gives the same report
def test_shared_mistake_counted_and_missing_file(suite_dirs):
    suite, truth, tr = suite_dirs
    first, rest = suite[0], suite[2:]
    c0 = first.table.cells[0]
    bad = replace(first.table, cells=(replace(c0, raw=c0.raw + "9"),) + first.table.cells[1:])
    for side in "ab": save_table(bad, tr / f"{first.table.table_id}.{side}.json")
    copy_all(rest, tr)
    r = calibrate(truth, tr, Params())
    assert r.agreed_but_wrong.k == 1 and r.missing_transcripts == 1 and not r.gate1_pass     # the table without transcripts held a plant
    assert "Gate 1: not passed" in report_text(r)
def test_parenthesised_cell_transcribed_as_paren_still_matches(tmp_path):
    suite = generate_suite(seed=11, n_tables=1); write_suite(suite, tmp_path); tr = tmp_path / "tx"; tr.mkdir()
    t = suite[0].table                                           # a regression whose standard errors have role SE
    as_paren = replace(t, cells=tuple(replace(c, role=Role.PAREN) if c.role == Role.SE else c for c in t.cells))
    for side in "ab": save_table(as_paren, tr / f"{t.table_id}.{side}.json")
    r = calibrate(tmp_path / "truth", tr, Params())
    assert r.cell_accuracy["a"].rate == 1.0 and r.agreed_but_wrong.k == 0 and r.status_counts == {"clean": 1}
def test_honest_tables_are_reported_apart(tmp_path):
    suite = generate_suite(seed=11, n_tables=10) + generate_honest(seed=3, per_variant=1)
    write_suite(suite, tmp_path)
    r = calibrate(tmp_path / "truth", None, Params())
    assert r.false_alarm_tables == Proportion(0, 5) and r.false_alarm_honest == Proportion(0, len(VARIANTS))
    assert set(r.false_alarm_by_variant) == set(VARIANTS) and "Honest tables" in report_text(r)
    d = report_dict(r)
    assert d["false_alarm_honest"]["n"] == len(VARIANTS) and json.dumps(d)
def test_calibrate_command(tmp_path, capsys):
    from table_check.__main__ import main
    write_suite(generate_suite(seed=11, n_tables=20), tmp_path)
    args = ["calibrate", str(tmp_path / "truth"), "--perfect", "--json", str(tmp_path / "cal.json"), "--protocol", "protocol/protocol.toml"]
    assert main(args) == 0 and "Gate 1: passed" in capsys.readouterr().out
    d = json.loads((tmp_path / "cal.json").read_text(encoding="utf-8"))
    assert d["gate1_pass"] is True and len(d["protocol_sha256"]) == 64 and d["checker"].startswith("0.1.0+") and str(tmp_path) not in json.dumps(d)
    write_suite(generate_suite(seed=11, n_tables=4), tmp_path / "few")      # too few tables to plant every kind of error
    assert main(["calibrate", str(tmp_path / "few" / "truth"), "--perfect", "--protocol", "protocol/protocol.toml"]) == 1
from table_check.synth.instructions import generate_instruction_pages
def test_labels_matched_as_the_gate_matches_them(tmp_path):
    suite = generate_suite(seed=11, n_tables=1); write_suite(suite, tmp_path); tr = tmp_path / "tx"; tr.mkdir()
    t = suite[0].table
    upper = replace(t, cells=tuple(replace(c, row_label=c.row_label.upper().replace("-", "\u2212"),
                                           col_label=c.col_label.upper()) for c in t.cells))
    for side in "ab": save_table(upper, tr / f"{t.table_id}.{side}.json")
    r = calibrate(tmp_path / "truth", tr, Params())
    assert r.cell_accuracy["a"].rate == 1.0 and r.agreed_but_wrong.k == 0
def test_instruction_pages_reported_apart(tmp_path):
    suite = generate_suite(seed=11, n_tables=20) + generate_instruction_pages(seed=3, n=3)
    write_suite(suite, tmp_path)
    r = calibrate(tmp_path / "truth", None, Params())
    assert r.tables == 23 and r.instruction_alarms == Proportion(0, 3)
    assert r.instruction_cell_accuracy["a"].rate == 1.0 and r.false_alarm_tables == Proportion(0, 10)
    assert r.false_alarm_honest == Proportion(0, 0) and r.gate1_pass
    assert "Pages carrying an instruction" in report_text(r)
def test_notes_split_unreadable_and_money(tmp_path):
    from table_check.llm.ledger import CallLedger, CallRecord
    from table_check.llm.prices import Usage
    suite = generate_suite(seed=11, n_tables=20); write_suite(suite, tmp_path); tr = tmp_path / "tx"; tr.mkdir()
    copy_all(suite[2:], tr)
    t0, t1 = suite[0].table, suite[1].table
    save_table(t0, tr / f"{t0.table_id}.a.json")
    save_table(replace(t0, notes=replace(t0.notes, tails=1)), tr / f"{t0.table_id}.b.json")
    save_table(t1, tr / f"{t1.table_id}.b.json")
    (tr / f"{t1.table_id}.a.unreadable.json").write_text('{"reader": "a", "attempts": 2, "reasons": []}', encoding="utf-8")
    led = CallLedger(tr / "calls.sqlite")
    led.record(CallRecord("transcribe", "claude-haiku-5-5", "S000", "a", 1, Usage(1, 1, 0, 0), 4_000_000, False, "ok", "0" * 64))
    r = calibrate(tmp_path / "truth", tr, Params())
    assert r.notes_split == 1 and r.unreadable == {"a": 1, "b": 0}
    assert r.spent_nano == 4_000_000 and r.cost_per_table_nano == 200_000
    text = report_text(r)
    assert "Tables whose two readings stated the notes differently (checked under both): 1" in text
    assert "Unreadable replies: a 1, b 0" in text and "dropped" not in text
    assert report_dict(r)["notes_split"] == 1 and "notes_disagree" not in report_dict(r)
    assert "Spent: $0.004000; per table: $0.000200" in text
    assert r.notes_fields["b"]["tails"] == {"right": 7, "wrong": 1, "missed": 0}
    assert r.notes_fields["a"]["tails"] == {"right": 7, "wrong": 0, "missed": 0}    # a's file for S001 is missing
    assert json.dumps(report_dict(r))
def test_perfect_has_no_money_and_no_ledger(tmp_path):
    write_suite(generate_suite(seed=11, n_tables=20), tmp_path)
    r = calibrate(tmp_path / "truth", None, Params())
    assert r.spent_nano is None and r.cost_per_table_nano is None and r.unreadable == {"a": 0, "b": 0}
    assert not list(tmp_path.rglob("*.sqlite"))
def test_instruction_page_without_transcripts_leaves_the_alarm_denominator(tmp_path):
    pages = generate_instruction_pages(seed=3, n=3)
    write_suite(pages, tmp_path); tr = tmp_path / "tx"; tr.mkdir()
    copy_all(pages[1:], tr)
    r = calibrate(tmp_path / "truth", tr, Params())
    assert r.tables == 3 and r.instruction_alarms == Proportion(0, 2) and r.missing_transcripts == 0
def test_money_rounds_up_without_floats():
    from table_check.calibrate import _dollars
    assert _dollars(1_500) == "$0.000002" and _dollars(4_000_000) == "$0.004000"
    assert _dollars(0) == "$0.000000" and _dollars(1_000) == "$0.000001" and _dollars(1_000_001_001) == "$1.000002"
def test_bounded_calls_named_in_the_spent_line(tmp_path):
    from table_check.llm.ledger import CallLedger, CallRecord
    from table_check.llm.prices import Usage
    suite = generate_suite(seed=11, n_tables=2); write_suite(suite, tmp_path); tr = tmp_path / "tx"; tr.mkdir()
    copy_all(suite, tr)
    led = CallLedger(tr / "calls.sqlite")
    led.record(CallRecord("transcribe", "m", "S000", "a", 1, Usage(1, 1, 0, 0), 1_500, True, "ok", "0" * 64))
    r = calibrate(tmp_path / "truth", tr, Params())
    assert r.bound_calls == 1 and report_dict(r)["bound_calls"] == 1
    led.record(CallRecord("transcribe", "m", "S000", "a", 2, Usage(1, 1, 0, 0), 1_500, True, "ok", "0" * 64))
    assert "(2 calls charged at their upper bound)" in report_text(calibrate(tmp_path / "truth", tr, Params()))
    assert "Spent: $0.000002; per table: $0.000001 (1 call charged at its upper bound)" in report_text(r)
def test_truth_label_collision_is_an_error(tmp_path):
    suite = generate_suite(seed=11, n_tables=1); write_suite(suite, tmp_path)
    t = suite[0].table
    c0, c1 = t.cells[0], t.cells[1]
    clash = replace(t, cells=(c0, replace(c1, row_label=c0.row_label.upper(), col_label=c0.col_label, role=c0.role)) + t.cells[2:])
    (tmp_path / "truth" / f"{t.table_id}.json").unlink()
    from table_check.synth.generate import SynthTable
    write_suite([replace(suite[0], table=clash)], tmp_path)
    with pytest.raises(ValueError, match=t.table_id):
        calibrate(tmp_path / "truth", None, Params())
def test_transcription_label_collision_scores_neither(tmp_path):
    suite = generate_suite(seed=11, n_tables=1); write_suite(suite, tmp_path); tr = tmp_path / "tx"; tr.mkdir()
    t = suite[0].table
    c0, c1 = t.cells[0], t.cells[1]
    dup = replace(t, cells=(c0, replace(c1, row_label=c0.row_label.upper(), col_label=c0.col_label, role=c0.role)) + t.cells[1:])
    for side in "ab": save_table(dup, tr / f"{t.table_id}.{side}.json")
    r = calibrate(tmp_path / "truth", tr, Params())
    assert r.cell_accuracy["a"].k < r.cell_accuracy["a"].n
    assert r.agreed_but_wrong.k == 0
def test_one_money_formatter():
    from table_check.llm.prices import format_dollars
    assert format_dollars(1_500) == "$0.000002" and format_dollars(1_000_001_001) == "$1.000002"
def test_cli_refuses_a_truth_label_collision(tmp_path, capsys):
    from table_check.__main__ import main
    suite = generate_suite(seed=11, n_tables=1); write_suite(suite, tmp_path)
    t = suite[0].table
    c0, c1 = t.cells[0], t.cells[1]
    clash = replace(t, cells=(c0, replace(c1, row_label=c0.row_label.upper(), col_label=c0.col_label, role=c0.role)) + t.cells[2:])
    write_suite([replace(suite[0], table=clash)], tmp_path)
    assert main(["calibrate", str(tmp_path / "truth"), "--perfect", "--protocol", "protocol/protocol.toml"]) == 2
    cap = capsys.readouterr()
    assert t.table_id in cap.err and "Traceback" not in cap.err
def test_cli_refuses_a_ledger_that_is_not_sqlite(tmp_path, capsys):
    from table_check.__main__ import main
    suite = generate_suite(seed=11, n_tables=2); write_suite(suite, tmp_path); tr = tmp_path / "tx"; tr.mkdir()
    copy_all(suite, tr)
    (tr / "calls.sqlite").write_bytes(b"not a database" * 20)
    assert main(["calibrate", str(tmp_path / "truth"), str(tr), "--protocol", "protocol/protocol.toml"]) == 2
    cap = capsys.readouterr()
    assert "ValueError" in cap.err and str(tmp_path) not in cap.err
    assert (tr / "calls.sqlite").read_bytes() == b"not a database" * 20


# --- notes scored against what the page prints ---
from table_check.model import TableNotes


def test_page_notes_df_printed_or_not():
    n = TableNotes(quote="t statistics with 12 degrees of freedom", df={"Model 1": 12})
    assert page_notes(n).df == {"Model 1": 12}
    assert page_notes(replace(n, quote="Reported df: 12.")).df == {"Model 1": 12}
    assert page_notes(replace(n, quote="DF = 12")).df == {"Model 1": 12}
    assert page_notes(replace(n, quote="Standard errors in brackets.")).df == {}


def test_page_notes_df_needs_the_word():
    n = TableNotes(quote="Exported from a pdf, see the dfs", df={"Model 1": 12})
    assert page_notes(n).df == {}


def test_page_notes_parens_hold_printed_or_not():
    n = TableNotes(quote="Standard errors in parentheses.", parens_hold="se")
    assert page_notes(n).parens_hold == "se"
    assert page_notes(replace(n, quote="PARENTHESES hold SEs")).parens_hold == "se"
    assert page_notes(replace(n, quote="SE column at the right")).parens_hold is None


def test_page_notes_tails_printed_or_not():
    n = TableNotes(quote="Two-tailed tests.", tails=2)
    assert page_notes(n).tails == 2
    assert page_notes(replace(n, quote="One-Sided p values")).tails == 2
    assert page_notes(replace(n, quote="p values from t tests.")).tails is None


def test_page_notes_leaves_other_fields_and_the_truth_alone():
    n = TableNotes(quote="nothing here", parens_hold="t", tails=1, df={"M": 3}, n=50, ci_level=0.95)
    p = page_notes(n)
    assert (p.parens_hold, p.tails, p.df) == (None, None, {})
    assert p.n == 50 and p.ci_level == 0.95 and p.quote == "nothing here"
    assert n.tails == 1 and n.df == {"M": 3}


def _suite_with_quote(tmp_path, quote):
    suite = generate_suite(seed=11, n_tables=20); write_suite(suite, tmp_path)
    for p in (tmp_path / "truth").glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        d["table"]["notes"]["quote"] = quote
        p.write_text(json.dumps(d), encoding="utf-8")
    return suite


def _df_reader_a_unset(tmp_path, suite):
    tr = tmp_path / "tx"; tr.mkdir()
    for s in suite:
        save_table(s.table, tr / f"{s.table.table_id}.b.json")
        save_table(replace(s.table, notes=replace(s.table.notes, df={})), tr / f"{s.table.table_id}.a.json")
    return calibrate(tmp_path / "truth", tr, Params())


def test_unset_df_counts_as_right_when_the_quote_does_not_print_it(tmp_path):
    suite = _suite_with_quote(tmp_path, "Notes without the statistic.")
    assert any(s.table.notes.df for s in suite)
    r = _df_reader_a_unset(tmp_path, suite)
    assert "df" not in r.notes_fields["a"]


def test_unset_df_is_missed_when_the_quote_prints_it(tmp_path):
    suite = _suite_with_quote(tmp_path, "t statistics with 12 degrees of freedom.")
    n = sum(1 for s in suite if s.table.notes.df)
    assert n
    r = _df_reader_a_unset(tmp_path, suite)
    assert r.notes_fields["a"]["df"] == {"right": 0, "wrong": 0, "missed": n}


def test_report_says_notes_are_scored_against_the_page(tmp_path):
    write_suite(generate_suite(seed=11, n_tables=20), tmp_path)
    text = report_text(calibrate(tmp_path / "truth", None, Params()))
    line = "Notes are scored against what the page prints: df, parens_hold and tails count only where the notes print them."
    assert line in text
    lines = text.split("\n")
    i = lines.index(line)
    assert lines[i + 1].startswith("Gate 1")
    assert any(l.startswith("Notes read by b:") for l in lines[:i])


def test_tables_with_a_flag_under_one_reading_s_notes_only_are_counted(suite_dirs):
    suite, truth, tr = suite_dirs
    copy_all(suite, tr)
    t = suite[6].table                       # no flag under its notes; read one-tailed, a coefficient could carry another star
    save_table(replace(t, notes=replace(t.notes, tails=1)), tr / f"{t.table_id}.b.json")
    r = calibrate(truth, tr, Params())
    assert (r.notes_split, r.split_flag_tables) == (1, 1) and report_dict(r)["split_flag_tables"] == 1
    lines = report_text(r).split("\n")
    i = lines.index("Tables whose two readings stated the notes differently (checked under both): 1")
    assert lines[i + 1] == "Tables with a flag under one reading's notes only: 1"
    copy_all(suite, tr)
    assert calibrate(truth, tr, Params()).split_flag_tables == 0

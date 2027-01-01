"""`python -m data_check check FILE ...`, on files made up here."""
import csv
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from data_check import report  # noqa: E402
from data_check.__main__ import main  # noqa: E402
from data_check.grid import S1_NOTE, S2_FIXED_NOTE, S2_NOTE, TripleParams  # noqa: E402
from data_check.reader import read_file  # noqa: E402

SRC = Path(__file__).resolve().parents[2] / "src"


def readings(n, seed):
    """n made-up readings with three decimals, wandering up and down."""
    rng = random.Random(seed)
    return [rng.randrange(10_000, 90_000) / 1000 for _ in range(n)]


def book(path, columns, title="Sheet1"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    ws.append(list(columns))
    for row in zip(*columns.values()):
        ws.append(list(row))
    wb.save(path)
    return str(path)


def tea(tmp_path):
    first = readings(20, 1)
    return book(tmp_path / "tea.xlsx", {"Green": first, "Black": readings(20, 2), "White": first})


def shade(tmp_path):
    return book(tmp_path / "shade.xlsx", {"Oak": readings(20, 3), "Elm": readings(20, 4)})


def weeks(tmp_path):
    a, b, c = readings(8, 11), readings(8, 12), readings(8, 13)

    def mean(x, y):
        return [round((p + q) / 2, 3) for p, q in zip(x, y)]

    return book(tmp_path / "weeks.xlsx",
                {"Mon": a, "Tue": b, "Wed": c, "Thu": mean(a, b), "Fri": mean(b, c), "Sat": mean(a, c)})


def spaced(tmp_path, name="pots.csv", middle_first=False):
    """A .csv of 30 rows of three values with two decimals, each row evenly spaced."""
    rng = random.Random(5)
    rows = [["Cup", "Mug", "Pot"]]
    for i in range(30):
        low = rng.randrange(100, 500) * 10 + 3  # every value ends in 3, so each has two decimals
        step = rng.randrange(11, 90) * 10
        three = [low, low + step, low + 2 * step]
        if middle_first:
            three = [three[1], three[0], three[2]]
        else:  # the middle value first or last, never in place: three in one step are not tested
            three = [three[1], three[0], three[2]] if i % 2 else [three[0], three[2], three[1]]
        rows.append([f"{v / 100:.2f}" for v in three])
    path = tmp_path / name
    with open(path, "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return str(path)


THRESHOLDS = ("thresholds: at least 20 groups, at least 40.0% evenly spaced, the middle value in one place in under "
              "90.0%, and a place in the layout judged on its own from 5 evenly spaced")


def two_sheets(tmp_path):
    """A workbook of two sheets with 24 and 6 evenly spaced groups of three, and one with none."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, count, extra in (("Cups", 24, 0), ("Mugs", 6, 0), ("Pans", 0, 10)):
        ws = wb.create_sheet(title)
        ws.append(["Oak", "Elm", "Ash"])
        for i in range(count):
            low, step = 10 + i * 7 % 23 + 0.13, 1.1 + i % 5  # every value ends in 3
            three = [low, low + step, low + 2 * step]
            ws.append([round(three[j], 2) for j in ((1, 0, 2) if i % 2 else (0, 2, 1))])
        for i in range(extra):
            ws.append([round(11.17 + i * 3 % 7, 2), round(52.91 - i * 5 % 11, 2), round(23.39 + i * 2 % 13 * 1.9, 2)])
    path = tmp_path / "pans.xlsx"
    wb.save(path)
    return str(path)


def spaced_line(out):
    (line,) = [l for l in out.splitlines() if l.startswith("  tested, evenly spaced groups:")]
    return line


def run(capsys, *args):
    code = main(["check", *args])
    out, err = capsys.readouterr()
    return code, out, err


def result_lines(out):
    """The lines that report something: not a file name, a tested count or a note."""
    return [line for line in out.splitlines()
            if line.startswith("  ") and not line.startswith(("  tested, ", "  note: "))]


def test_a_planted_copied_column_gives_one_line_naming_both_ranges(tmp_path, capsys):
    code, out, err = run(capsys, tea(tmp_path))
    assert (code, err) == (0, "")
    assert out.splitlines()[0].endswith("tea.xlsx")
    assert result_lines(out) == ['  sheet "Sheet1": A2:A21 equals C2:C21, in 20 of 20 rows']


def test_an_honest_workbook_gives_no_result_line_and_says_what_was_tested(tmp_path, capsys):
    code, out, err = run(capsys, shade(tmp_path))
    assert (code, err) == (0, "")
    assert result_lines(out) == []
    assert out.splitlines()[1:] == [
        "  tested, copied columns: 2 columns",
        "  tested, multiples and shifts: 2 columns",
        "  tested, repeated runs: 2 columns",
        "  tested, repeated rows: 0 rows",
        "  tested, averaged columns: 0 columns, and 0 rows with rows and columns exchanged",
        "  tested, evenly spaced groups: 0 groups of three",
    ]


def test_three_linked_averages_give_three_lines_and_the_note_once(tmp_path, capsys):
    code, out, err = run(capsys, weeks(tmp_path))
    assert (code, err) == (0, "")
    assert result_lines(out) == [
        '  sheet "Sheet1": D2:D9 equals the average of A2:A9 and B2:B9, in 8 of 8 rows',
        '  sheet "Sheet1": E2:E9 equals the average of B2:B9 and C2:C9, in 8 of 8 rows',
        '  sheet "Sheet1": F2:F9 equals the average of A2:A9 and C2:C9, in 8 of 8 rows',
    ]
    assert out.count(S1_NOTE) == 1


def test_a_reported_file_gives_the_counts_the_thresholds_and_the_sheets(tmp_path, capsys):
    code, out, _ = run(capsys, two_sheets(tmp_path))
    assert code == 0
    assert spaced_line(out) == ("  tested, evenly spaced groups: 40 groups of three, 30 evenly spaced (75.0%), "
                                "middle value first 15, second 0, third 15; " + THRESHOLDS)
    assert result_lines(out) == ['  sheet "Cups": 24 evenly spaced groups of three',
                                 '  sheet "Mugs": 6 evenly spaced groups of three']
    assert out.count(S2_NOTE) == 1


def test_the_thresholds_printed_are_the_ones_the_verdict_used(tmp_path, capsys, monkeypatch):
    real = report.triples_verdict
    monkeypatch.setattr(report, "triples_verdict", lambda counts: real(counts, TripleParams(min_groups=31)))
    _, out, _ = run(capsys, spaced(tmp_path))
    assert "thresholds: at least 31 groups," in spaced_line(out)
    assert result_lines(out) == [] and S2_NOTE not in out


def test_the_counts_are_printed_when_the_file_is_not_reported(tmp_path, capsys):
    _, out, _ = run(capsys, book(tmp_path / "rain.xlsx", {n: readings(10, i) for i, n in enumerate("PQR", 20)}))
    assert spaced_line(out).startswith("  tested, evenly spaced groups: 10 groups of three, ")
    assert spaced_line(out).endswith(THRESHOLDS)
    assert result_lines(out) == [] and S2_NOTE not in out


def test_a_fixed_layout_gives_the_counts_and_its_note_only_with_all(tmp_path, capsys):
    path = spaced(tmp_path, middle_first=True)
    _, out, _ = run(capsys, path)
    assert spaced_line(out) == ("  tested, evenly spaced groups: 30 groups of three, 30 evenly spaced (100.0%), "
                                "middle value first 30, second 0, third 0; not counted toward the thresholds: "
                                "30 groups, 30 evenly spaced; " + THRESHOLDS)
    assert result_lines(out) == [] and S2_FIXED_NOTE not in out
    _, out, _ = run(capsys, path, "--all")
    assert S2_FIXED_NOTE in out
    assert "  evenly spaced groups, fixed layout: 30 groups of three tested, 30 evenly spaced" in out.splitlines()


def test_json_holds_the_thresholds_and_the_count_of_each_sheet(tmp_path, capsys):
    _, out, _ = run(capsys, "--json", two_sheets(tmp_path))
    spacing = json.loads(out)["evenly_spaced"]
    assert spacing["thresholds"] == {"min_groups": 20, "min_share": "2/5", "position_share": "9/10",
                                     "min_even_in_slot": 5}
    assert spacing["sheets"] == [{"sheet": "Cups", "tested": 24, "even": 24},
                                 {"sheet": "Mugs", "tested": 6, "even": 6},
                                 {"sheet": "Pans", "tested": 10, "even": 0}]
    assert (spacing["all_tested"], spacing["all_even"], spacing["all_middle"]) == (40, 30, [15, 0, 15])


def left_out_lines(out):
    return [line for line in out.splitlines() if "left out" in line]


def test_groups_too_wide_to_compare_are_said_to_be_left_out(tmp_path, capsys):
    wide = book(tmp_path / "wide.xlsx", {f"k{i}": readings(6, 40 + i) for i in range(26)})
    _, out, _ = run(capsys, wide)
    assert left_out_lines(out) == ["  averaged columns, left out: too wide 26 columns"]
    long = book(tmp_path / "long.xlsx", {f"k{i}": readings(30, 70 + i) for i in range(6)})
    _, out, _ = run(capsys, long)
    assert left_out_lines(out) == ["  averaged columns, left out: too wide 30 rows with rows and columns exchanged"]


def test_groups_too_large_to_compare_are_said_to_be_left_out(tmp_path, capsys, monkeypatch):
    real = report.find_averaged

    def too_large(sheet):
        found = real(sheet)
        found.tally.skipped["too_large"] += 7
        found.exchanged_tally.skipped["too_large"] += 2
        return found

    monkeypatch.setattr(report, "find_averaged", too_large)
    _, out, _ = run(capsys, shade(tmp_path))
    assert left_out_lines(out) == ["  averaged columns, left out: too large 7 columns, too large 2 rows with rows "
                                   "and columns exchanged"]


def test_nothing_too_wide_or_large_gives_no_left_out_line(tmp_path, capsys):
    _, out, _ = run(capsys, weeks(tmp_path))
    assert left_out_lines(out) == []


def test_averages_in_a_file_named_as_made_up_are_set_aside(tmp_path, capsys):
    path = Path(weeks(tmp_path)).rename(tmp_path / "example_weeks.xlsx")
    _, out, _ = run(capsys, str(path))
    assert result_lines(out) == [] and S1_NOTE not in out
    assert ("  tested, averaged columns: 6 columns, and 8 rows with rows and columns exchanged; results set aside: "
            "made up by name") in out.splitlines()
    _, out, _ = run(capsys, str(path), "--all")
    marked = [line for line in out.splitlines() if "equals the average of" in line]
    assert len(marked) == 3 and all(line.startswith("  [set aside: made up by name] ") for line in marked)
    assert out.count(S1_NOTE) == 1
    _, out, _ = run(capsys, str(path), "--json")
    assert json.loads(out)["averaged"]["set_aside"] == "made_up_by_name"


def test_evenly_spaced_groups_in_a_file_named_as_made_up_are_set_aside(tmp_path, capsys):
    path = spaced(tmp_path, name="simulated_pots.csv")
    _, out, _ = run(capsys, path)
    assert spaced_line(out) == ("  tested, evenly spaced groups: 30 groups of three; results set aside: made up by "
                                "name")
    assert result_lines(out) == [] and S2_NOTE not in out and "evenly spaced (" not in out
    _, out, _ = run(capsys, path, "--all")
    mark = "[set aside: made up by name] "
    assert spaced_line(out).startswith("  tested, evenly spaced groups: 30 groups of three, 30 evenly spaced (100.0%)")
    assert spaced_line(out).endswith("; results set aside: made up by name")
    assert f'  {mark}sheet "simulated_pots.csv": 30 evenly spaced groups of three' in out.splitlines()
    assert out.count(S2_NOTE) == 1
    _, out, _ = run(capsys, path, "--json")
    assert json.loads(out)["evenly_spaced"]["set_aside"] == "made_up_by_name"


def test_json_keeps_the_outcome_word_of_the_existing_checks(tmp_path, capsys):
    path = Path(tea(tmp_path)).rename(tmp_path / "example_tea.xlsx")
    _, out, _ = run(capsys, str(path), "--json")
    (match,) = json.loads(out)["matches"]
    assert (match["outcome"], match["reason"]) == ("set_aside", "made_up_by_name")


def test_all_adds_what_was_excused_and_the_skip_counts(tmp_path, capsys):
    base = readings(20, 6)
    path = book(tmp_path / "leaf.xlsx", {"Leaf": base, "Stem": [round(3 * v, 3) for v in base]})
    _, plain, _ = run(capsys, path)
    assert result_lines(plain) == [] and "left out" not in plain
    _, out, _ = run(capsys, path, "--all")
    lines = out.splitlines()
    assert any(line.startswith("  [excused: whole number] ") and "B2:B21 equals A2:A21 times 3" in line
               for line in lines)
    assert "  averaged columns, left out: none" in lines
    assert "  averaged columns with rows and columns exchanged, left out: none" in lines
    assert any(line.startswith("  evenly spaced groups: ") for line in lines)
    assert any(line.startswith("  evenly spaced groups, left out: ") for line in lines)


def test_all_counts_the_averaged_columns_left_out_by_reason(tmp_path, capsys):
    path = book(tmp_path / "jar.xlsx", {name: readings(8, i) for i, name in
                                        enumerate(["Mean", "Jam", "Rye", "Oat", "Fig", "Yam"])})
    _, out, _ = run(capsys, path, "--all")
    assert "  averaged columns, left out: labelled 1" in out.splitlines()


def test_a_text_file_named_xlsx_gets_one_line_and_the_other_file_is_checked(tmp_path, capsys):
    bad = tmp_path / "notes.xlsx"
    bad.write_text("steep the leaves for three minutes\n", encoding="utf-8")
    code, out, err = run(capsys, str(bad), tea(tmp_path))
    assert code == 2
    assert err.splitlines() == [f"{bad}: could not be read (not an .xlsx workbook)"]
    assert len(result_lines(out)) == 1 and "notes.xlsx" not in out


def test_a_missing_file_and_a_broken_workbook_each_get_one_line(tmp_path, capsys):
    gone = str(tmp_path / "gone.xlsx")
    broken = tmp_path / "broken.xlsx"
    import zipfile
    with zipfile.ZipFile(broken, "w") as z:
        z.writestr("hello.txt", "tea")
    code, out, err = run(capsys, gone, str(broken))
    assert (code, out) == (2, "")
    assert err.splitlines() == [f"{gone}: could not be read (no such file)",
                                f"{broken}: could not be read (unreadable as .xlsx)"]


def test_without_openpyxl_the_line_says_how_to_install_it(tmp_path, capsys, monkeypatch):
    path = tea(tmp_path)
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    code, _, err = run(capsys, path)
    assert code == 2
    assert err.splitlines() == [f'{path}: could not be read (.xlsx support is not installed: '
                                f'pip install -e ".[data]")']


def test_json_holds_the_same_results_one_object_for_each_file(tmp_path, capsys):
    gone = str(tmp_path / "gone.csv")
    code, out, err = run(capsys, "--json", tea(tmp_path), weeks(tmp_path), spaced(tmp_path), gone)
    assert (code, err) == (2, "")
    first, second, third, fourth = map(json.loads, out.splitlines())
    (copy,) = [m for m in first["matches"] if m["outcome"] == "flagged"]
    assert copy["rule"] == "copy" and copy["text"] == 'sheet "Sheet1": A2:A21 equals C2:C21, in 20 of 20 rows'
    averaged = second["averaged"]["results"]
    assert [a["column"] for a in averaged] == ["D2:D9", "E2:E9", "F2:F9"]
    assert averaged[0]["averaged"] == ["A2:A9", "B2:B9"]
    assert all(isinstance(a["chance"], str) and "/" in a["chance"] for a in averaged)
    assert second["averaged"]["note"] == S1_NOTE
    assert second["averaged"]["left_out"]["labelled"] == 0
    assert third["evenly_spaced"] == {**third["evenly_spaced"], "outcome": "reported", "tested": 30, "even": 30,
                                      "note": S2_NOTE}
    assert fourth == {"file": gone, "read": False, "reason": "no such file"}


def test_a_closed_pipe_ends_quietly(tmp_path):
    paths = [tea(tmp_path)] * 5
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    read_end, write_end = os.pipe()
    os.close(read_end)
    done = subprocess.run([sys.executable, "-m", "data_check", "check", *paths], stdout=write_end,
                          stderr=subprocess.PIPE, env=env, timeout=120)
    os.close(write_end)
    assert (done.returncode, done.stderr) == (1, b"")


def test_a_workbook_with_a_chart_sheet_is_read_without_it(tmp_path):
    from openpyxl.chart import BarChart, Reference
    path = tea(tmp_path)
    wb = openpyxl.load_workbook(path)
    chart = BarChart()
    chart.add_data(Reference(wb["Sheet1"], min_col=1, min_row=1, max_row=21), titles_from_data=True)
    wb.create_chartsheet("Picture").add_chart(chart)
    wb.save(path)
    got = read_file(path)
    assert got.skipped is None
    assert [s.name for s in got.sheets] == ["Sheet1"]

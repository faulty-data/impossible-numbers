"""Rule W1: percent or percentage points. Every sentence is made up."""
import errno
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from wording_check.__main__ import main
from wording_check.calibrate import _DOWN, _UP, SHAPED, TABLE_SHAPES, make_sentences, measure
from wording_check.rule import check_text

U, C, N = "unclear_wording", "clear", "not_tested"

ROWS = [
    (1, "Attendance rose from 20% to 25%, an increase of 5%.", U, "points_only"),
    (2, "Attendance rose from 20% to 25%, an increase of 25%.", C, "relative"),
    (3, "Attendance rose from 20% to 25%, an increase of 5 percentage points.", C, "points_stated"),
    (4, "Uptake fell from 50% to 25%, a 25% drop.", U, "points_only"),
    (5, "Germination fell from 100% to 90%, a 10% decrease.", C, "both"),
    (6, "Late arrivals fell from 40.0% to 38.0%, a reduction of 2.0%.", U, "points_only"),
    (7, "Absence fell from 12% to 11%, a fall of 1%.", C, "both"),
    (8, "Attendance rose from 20% to 25%, an increase of 7%.", "no_match", "no_match"),
    (9, "There was an absolute increase of 5% (from 20% to 25%).", C, "absolute_stated"),
    (10, "There was a relative increase of 5% (from 20% to 25%).", U, "points_only"),
    (11, "The rate was 20% in the first class, 25% in the second and 31% in the third, 5% higher.",
     N, "several_percentages"),
    (12, "Sprouting rose from 0% to 5%, an increase of 5%.", N, "zero_base"),
    (13, "Sleep problems were reported by 20% versus 25%, a difference of 5%.", N, "difference_word"),
    (14, "Uptake was 25% in tea drinkers and 50% in coffee drinkers, 25% higher.", U, "points_only"),
    (15, "Attendance rose from 20 percent to 25 percent, an increase of 5 percent.", U, "points_only"),
    (16, "Attendance rose from 20% to 25%, an increase of 5 pp.", C, "points_stated"),
    (17, "Attendance rose from 20% to 25% (p = 0.05), a 5% increase.", U, "points_only"),
    (18, "Attendance rose from 20% to 25%. This was a 5% increase.", N, "no_change_stated"),
    (19, "Attendance rose from 20% to 25%, a 1.25-fold increase.", N, "no_change_stated"),
    (20, "The dose rose from 20 mg to 25 mg, an increase of 5%.", None, None),
    (21, "Leaf spot rose from 2% to 4%, a 2% increase.", U, "points_only"),
    (22, "Attendance rose from 20 to 25%, an increase of 5%.", U, "points_only"),
    (23, "Attendance rose from 20% to 25% (95% CI 21% to 29%), a 5% increase.", U, "points_only"),
    (24, "Attendance rose from 20% to 25%, an increase of 5 points.", C, "points_stated"),
    (25, "Attendance rose from 20% to 25%, while a further 5% attended more than one club.",
     N, "no_change_stated"),
    (26, "Fewer than 5% of plants in the 40% to 45% humidity range wilted.", N, "range"),
    (27, "Humidity was 40% vs 45%, and growth was 5% higher.", N, "not_adjacent"),
    (28, "Uptake rose from 20% to 25% in adults, with a smaller increase of 5% in children.", N, "not_adjacent"),
    (29, "The fee rose 5% and attendance went from 20% to 25%.", N, "not_adjacent"),
    (30, "Attendance rose from 20% to 25%, a 5% absolute increase.", C, "absolute_stated"),
    (31, "Attendance rose from 20% to 25%, a percentage-point increase of 5%.", C, "points_stated"),
    (32, "Napping rose from 20% to 25%, an absolute weekly increase of 5%.", C, "absolute_stated"),
    (33, "Napping rose from 20% to 25%, an increase of 5% in absolute terms.", C, "absolute_stated"),
    (34, "Napping rose from 20% to 25%, a percentage point increase of 5%.", C, "points_stated"),
    (35, "Napping rose from 20% to 25%, an increase of 5 percent points.", C, "points_stated"),
    (36, "Napping rose from 20% to 25%, an increase of 5% (percentage points).", C, "points_stated"),
    (37, "Napping showed an absolute increase by 5% (from 20% to 25%).", C, "absolute_stated"),
    (38, "Attendance rose by 5%, from 20% to 25%, where all changes are in percentage points.", C, "points_stated"),
    (39, "Humidity rose from 40% to 45% as leaf growth fell 5%.", N, "word_after_pair"),
    (40, "Fern cover was 40% in shade and 45% in sun, 5% lower than last year.", N, "other_reference"),
    (41, "Attendance rose from 20% to 50%, then fell 30%.", N, "not_adjacent"),
    (42, "Attendance rose from 20% to 25%; an increase of 5% was the goal.", N, "not_adjacent"),
    (43, "Napping rose 5% a year from 20% to 25%.", N, "not_adjacent"),
    (44, "Milk with 2% vs 4% fat gave a 2% increase in sales.", N, "word_after_pair"),
    (45, "Tea drinking rose 20% in spring and 25% in autumn, 5% more.", N, "pair_is_change"),
    (46, "Attendance rose by 5% to 25%, a 20% increase.", N, "pair_is_change"),
    (47, "Attendance rose from 20% to 25%, an increase of 5-percentage-points.", C, "points_stated"),
    (48, "Napping rose from 20% to 25%, an increase of 5% (95% CI 1 to 9 percentage points).", C, "points_stated"),
    (49, "Attendance rose from 20% to 25% after a 5% drop in the fee.", N, "not_adjacent"),
    (50, "Attendance rose from 20% to 25%, because tea costs fell 5%.", N, "not_adjacent"),
    (51, "Absence fell from 20% to 15%, so attendance rose 5%.", N, "not_adjacent"),
    (52, "Attendance rose from 20% to 25%, a 5% increase from last year.", N, "other_reference"),
    (53, "Attendance rose from 20% to 50%, before it fell 30%.", N, "not_adjacent"),
    (54, "Tea showed a rise of 20% in spring and 25% in autumn, 5% more.", N, "pair_is_change"),
    (55, "Attendance rose from 20% to 25%, an increase of 5% (relative change 1.25).", N, "other_reference"),
    (56, "Attendance rose from 20% to 25%, a 5% increase every year.", N, "other_reference"),
    (57, "Attendance rose from 20% to 25%, short of an increase of 5%.", N, "not_adjacent"),
    (58, "Attendance rose from 20% to 25%, an arithmetic increase of 5%.", N, "not_adjacent"),
    (59, "Absence fell from 20% to 15%, a 5% gain.", N, "direction"),
    (60, "Attendance rose from 20% to 25% in spring, 5% lower.", N, "direction"),
    (61, "Absence fell from 20% to 15%, a 5% rise.", N, "direction"),
    (62, "Attendance rose from 20% to 25% in spring, a 5% fall.", N, "direction"),
    (63, "Absence fell from 20% to 15%, a 5% improvement.", U, "points_only"),
    (64, "Rainy weeks came with a 6% increase in lateness from 30% to 36%.", U, "points_only"),
    (65, "There was a 20% increase in lateness from 30% to 36%.", C, "relative"),
    (66, "There was a 6% increase in lateness and yawning among older pupils in winter from 30% to 36%.", N, "not_adjacent"),
    (67, "There was a 6% increase in lateness from 30% to 36%, mostly in winter.", N, "other_reference"),
    (68, "There was a 5% increase in napping each year from 20% to 25%.", N, "not_adjacent"),
    (69, "Rainy weeks came with a 6% increase in lateness from 30% to 36% [5].", U, "points_only"),
    (70, "Attendance rose from 20% to 25% [3, 4], an increase of 5% [].", U, "points_only"),
    (71, "Attendance went up by 5% to 25%, a 20% increase.", N, "pair_is_change"),
    (72, "Attendance was up 5% to 25%, a 20% increase.", N, "pair_is_change"),
    (73, "Attendance rose from <20% to 25%, a 5% increase.", None, None),
    (74, "Attendance rose from 20% to 25% after the fee rose, a 5% increase.", N, "not_adjacent"),
    (75, "Attendance rose from 20% to 25% after prices rose, an increase of 5%.", N, "not_adjacent"),
]
INTERVALS = {
    1: {"gap_interval": [4, 6], "relative_to_a": [19.5, 30.8], "relative_to_b": [15.7, 24.5]},
    7: {"gap_interval": [0, 2], "relative_to_a": [0, 17.4]},
    21: {"gap_interval": [1, 3], "relative_to_a": [40, 200], "relative_to_b": [22.2, 85.7]},
    64: {"relative_to_a": [16.4, 23.7]},
}


@pytest.mark.parametrize("row,sentence,status,reason", ROWS, ids=[f"row{r[0]}" for r in ROWS])
def test_row(row, sentence, status, reason):
    got = check_text(sentence)
    if status is None:
        assert got == []
        return
    assert [(r["status"], r["reason"]) for r in got] == [(status, reason)]
    for key, ends in INTERVALS.get(row, {}).items():
        assert got[0][key] == ends
    if row == 1:
        assert got[0]["gap"] == "5"
    if status == U:
        assert got[0]["says_relative"] is (row == 10)


def _file(tmp_path):
    path = tmp_path / "tea.txt"
    path.write_text("\n".join(ROWS[n - 1][1] for n in (1, 2, 26)) + "\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("options,statuses", [([], [U]), (["--all"], [U, C, N])])
def test_command_json_lines(tmp_path, capsys, options, statuses):
    assert main([str(_file(tmp_path)), *options]) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [x["status"] for x in lines] == statuses


@pytest.mark.parametrize("options,count", [([], 1), (["--all"], 3)])
def test_command_text_lines(tmp_path, capsys, options, count):
    assert main([str(_file(tmp_path)), "--text", *options]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == count
    assert lines[0].startswith("unclear_wording") and "19.5% to 30.8%" in lines[0]


def test_command_prints_no_match_by_default(tmp_path, capsys):
    path = tmp_path / "tea.txt"
    path.write_text(ROWS[7][1], encoding="utf-8")
    assert main([str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "no_match"


def test_command_reads_xml(tmp_path, capsys):
    path = tmp_path / "tea.xml"
    path.write_text("<article><body><sec><title>Results</title><p>" + ROWS[0][1] + "</p></sec></body></article>",
                    encoding="utf-8")
    assert main([str(path)]) == 0
    line = json.loads(capsys.readouterr().out)
    assert (line["status"], line["section"]) == (U, "Results")


@pytest.mark.parametrize("name,content", [("missing.txt", None), ("bad.txt", b"\xff\xfe\xff"), ("bad.xml", b"tea")])
def test_unreadable_file(tmp_path, capsys, name, content):
    path = tmp_path / name
    if content is not None:
        path.write_bytes(content)
    assert main([str(path)]) == 2
    out, err = capsys.readouterr()
    assert out == "" and len(err.splitlines()) == 1 and "Traceback" not in err


def test_calibrate_gate_holds(capsys):
    assert main(["calibrate", "--seed", "3"]) == 0
    out = capsys.readouterr().out
    assert "2000" in out and "500" in out


def test_calibrate_gate_can_fail(monkeypatch, capsys):
    monkeypatch.setattr("wording_check.calibrate.check_text", lambda text: [])
    assert main(["calibrate", "--seed", "3"]) == 1


def test_unit_bracket_is_read_before_removal():
    text = "Napping rose from 20% to 25%, an increase of 5% (95% CI 1% to 9% (percentage points))."
    assert [(r["status"], r["reason"]) for r in check_text(text)] == [(C, "points_stated")]


def test_made_up_sentences_repeat_and_are_read():
    clear, planted = make_sentences(5)
    assert (clear, planted) == make_sentences(5)
    assert (len(clear), len(planted)) == (2000, 500)
    counts = measure(clear)
    assert counts["unclear_wording"] == counts["no_line"] == 0
    assert counts["clear"] >= 1500


def test_made_up_table_shapes():
    assert SHAPED >= 300 and len(TABLE_SHAPES) == 42       # rows 25 to 58, 65 to 68, 71, 72, 74, 75
    shaped = make_sentences(5)[0][-SHAPED:]
    assert measure(shaped)["unclear_wording"] == measure(shaped)["no_line"] == 0


def test_generators_use_layout_z():
    for made_up in make_sentences(5):
        assert sum(" brought " in s for s in made_up) >= 20


@pytest.mark.parametrize("sentence", [
    "Attendance rose from 20% to " + "7" * 5000 + "%, an increase of 5%.",
    "Attendance rose from 20% to 25." + "3" * 60 + "%, an increase of 5%.",
    "Attendance rose from " + "2" * 400 + "% to " + "3" * 400 + "%, an increase of 5%.",
], ids=["5000 digits", "60 decimals", "400-digit pair"])
def test_very_long_numbers_are_not_read(sentence):
    assert check_text(sentence) == []


@pytest.mark.parametrize("sign", ["<", ">", "\u2264", "\u2265", "~"])
@pytest.mark.parametrize("space", ["", " "])
def test_bounds_are_not_read(sign, space):
    assert check_text(f"Attendance rose from 20% to {sign}{space}25%, an increase of 5%.") == []
    (line,) = check_text(f"Attendance rose from 20% to 25%, an increase of {sign}{space}5%.")
    assert line["reason"] == "no_change_stated"
    assert check_text(f"Napping was 20% in spring, {sign}{space}5% in summer and 25% in autumn, 5% higher.") == []


@pytest.mark.parametrize("nested", ["(" * 20000 + ")" * 20000, "[" * 20000, "(" * 20000 + "p = 0.03" + ")" * 20000])
def test_deep_brackets_return(nested):
    text = f"Attendance rose from 20% to 25% {nested}, an increase of 5%."
    assert len(check_text(text)) == 1


def test_bracket_matching_by_kind():
    (line,) = check_text("Attendance rose from 20% to 25% (wet [days) (95% CI 21% to 29%), a 5% increase.")
    assert line["status"] == U                              # the second bracket goes, though "[" never closes
    (line,) = check_text("Attendance rose from 20% to 25% (days [wet] (p = 0.03)), a 5% increase.")
    assert line["status"] == U                              # the outermost bracket goes, with all it holds


def test_closed_pipe_ends_quietly(tmp_path):
    """The reading end is closed long before the program has started up and writes."""
    path = tmp_path / "tea.txt"
    path.write_text((ROWS[0][1] + "\n\n") * 1000, encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    run = subprocess.Popen([sys.executable, "-m", "wording_check", str(path)], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env={**os.environ, "PYTHONPATH": str(src)})
    run.stdout.close()
    assert run.stderr.read() == b""
    run.stderr.close()
    assert run.wait(timeout=60) == 1


class _Refusing:
    def __init__(self, number):
        self.number = number

    def write(self, text):
        raise OSError(self.number, os.strerror(self.number))

    def flush(self):
        pass


@pytest.mark.parametrize("number,lines", [(errno.EPIPE, 0), (errno.EINVAL, 0), (errno.ENOSPC, 1)])
def test_output_that_cannot_be_written(tmp_path, monkeypatch, capsys, number, lines):
    """Windows reports a closed pipe as EINVAL. A full disk is not a closed pipe: it gets one plain line."""
    path = _file(tmp_path)
    monkeypatch.setattr(sys, "stdout", _Refusing(number))
    assert main([str(path)]) == (2 if lines else 1)
    assert len(capsys.readouterr().err.splitlines()) == lines


def test_planted_sentences_avoid_shapes_that_are_not_tested():
    for sentence in make_sentences(5)[1]:
        assert not re.search(r"\b(?:by|up|down) [\d.]+(?:%| percent| per cent)? (?:to|in|vs|versus|than|compared)\b", sentence)
        assert not re.search(r"[<>~\u2264\u2265] ?[\d.]+(?:%| percent| per cent)", sentence)
        assert [r["status"] for r in check_text(sentence)] == [U]


def test_planted_directions_agree_with_the_pair():
    """No planted sentence holds a word for the other direction (one invented subject has "growth" in its name)."""
    for seed in (5, 6):
        for sentence in make_sentences(seed)[1]:
            (line,) = check_text(sentence)
            assert line["reason"] != "direction"
            up = float(line["b"]) > float(line["a"])
            words = sentence.replace("eaf growth in shade", "").replace(",", " ").replace(".", " ").split()
            wrong = _DOWN if up else _UP
            assert not set(words) & {w for group in wrong.values() for w in group}

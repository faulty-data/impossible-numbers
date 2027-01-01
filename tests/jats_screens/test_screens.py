"""The packaged JATS screens on made-up tables with known answers."""
from pathlib import Path

from jats_screens.__main__ import main, scan

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "paper-with-errors.xml"


def _paper(*tables: str) -> str:
    return f"<article><front><article-meta/></front><body><sec>{''.join(tables)}</sec></body></article>"


def _table(label: str, header: list[str], rows: list[list[str]], caption: str = "A made-up table") -> str:
    head = "".join(f"<th>{h}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (f"<table-wrap><label>{label}</label><caption><p>{caption}</p></caption><table><thead><tr>{head}</tr></thead>"
            f"<tbody>{body}</tbody></table></table-wrap>")


def _scan(tmp_path, xml: str):
    path = tmp_path / "paper.xml"
    path.write_text(xml, encoding="utf-8")
    return scan(str(path))


def test_the_example_paper_raises_its_two_planted_flags():
    flags, tested = scan(str(EXAMPLE))
    assert sorted((f["check"], f["row"]) for f in flags) == [("CI", "Factor A"), ("TP", "Predictor B")]
    assert tested == 6


def test_t_against_p_flags_only_the_row_that_cannot_be(tmp_path):
    rows = [["A", "4.20", "&lt;0.001"], ["B", "0.50", "0.003"], ["C", "2.10", "0.036"]]
    flags, tested = _scan(tmp_path, _paper(_table("Table 1", ["Predictor", "t", "p"], rows)))
    assert [(f["check"], f["dir"], f["row"]) for f in flags] == [("TP", "over", "B")] and tested == 3


def test_a_large_t_printed_as_not_significant_is_flagged_under(tmp_path):
    rows = [["A", "6.40", "0.52"], ["B", "0.40", "0.69"]]
    flags, _ = _scan(tmp_path, _paper(_table("Table 1", ["Predictor", "t", "p"], rows)))
    assert [(f["check"], f["dir"], f["row"]) for f in flags] == [("TP", "under", "A")]


def test_honest_rows_raise_nothing(tmp_path):
    t1 = _table("Table 1", ["Predictor", "t", "p"], [["A", "2.10", "0.036"], ["B", "0.50", "0.62"], ["C", "3.30", "0.001"]])
    t2 = _table("Table 2", ["Factor", "OR (95% CI)", "p"],
                [["A", "2.40 (1.50-3.84)", "&lt;0.001"], ["B", "0.90 (0.60-1.35)", "0.61"]], "Odds ratios")
    flags, tested = _scan(tmp_path, _paper(t1, t2))
    assert flags == [] and tested == 5


def test_interval_against_p(tmp_path):
    rows = [["A", "1.10 (0.70-1.73)", "0.002"], ["B", "2.40 (1.50-3.84)", "0.45"], ["C", "0.90 (0.60-1.35)", "0.61"]]
    flags, _ = _scan(tmp_path, _paper(_table("Table 2", ["Factor", "OR (95% CI)", "p"], rows, "Odds ratios")))
    assert sorted((f["check"], f["dir"], f["row"]) for f in flags) == [("CI", "over", "A"), ("CI", "under", "B")]


def test_a_ratio_outside_its_own_interval(tmp_path):
    rows = [["A", "3.90 (1.20-2.10)", "0.01"], ["B", "1.60 (1.20-2.10)", "0.02"]]
    flags, _ = _scan(tmp_path, _paper(_table("Table 2", ["Factor", "OR (95% CI)", "p"], rows, "Odds ratios")))
    assert [(f["check"], f["dir"], f["row"]) for f in flags] == [("CI", "outside", "A")]


def test_rows_copied_between_two_tables(tmp_path):
    rows = [[f"Row {i}", f"{i}.12", f"{i}.34", f"{i}.56", f"{i}.78"] for i in range(1, 6)]
    t1 = _table("Table 1", ["Variable", "W", "X", "Y", "Z"], rows)
    t2 = _table("Table 2", ["Measure", "Q1", "Q2", "Q3", "Q4"], rows)
    flags, _ = _scan(tmp_path, _paper(t1, t2))
    assert [(f["check"], f["shared"]) for f in flags] == [("DUP", 5)]


def test_the_command_prints_each_flag_and_a_reminder(capsys):
    assert main([str(EXAMPLE)]) == 0
    out = capsys.readouterr().out
    assert "TP " in out and "CI " in out and "2 flag(s)" in out and "reason to read the page" in out


def test_the_command_reports_a_file_it_cannot_read(tmp_path, capsys):
    assert main([str(tmp_path / "missing.xml")]) == 2
    assert "could not be read" in capsys.readouterr().err


def _count_paper(tmp_path):
    tea = _table("Table 1", ["Variable", "Tea drinkers (n = 24)", "Coffee drinkers (n = 30)"],
                 [["Tried it before", "13 (54.5)", "20 (66.7)"]], "Made-up tea and coffee drinkers, n (%)")
    path = tmp_path / "paper.xml"
    path.write_text(_paper(tea), encoding="utf-8")
    return str(path)


def test_a_count_that_no_group_size_gives_says_which_sizes_were_tried(tmp_path, capsys):
    assert main([_count_paper(tmp_path)]) == 0
    line = capsys.readouterr().out.splitlines()[0]
    assert line == ("C    paper.xml, Table 1, row 'Tried it before': cell 13 (54.5): no group size from 13 to 54 "
                    "gives 54.5% for a count of 13 (nearest heading says n = 24)")
    assert "no group size from" in line and "nearest heading says" in line


def test_a_line_of_another_code_is_unchanged(tmp_path, capsys):
    rows = [["A", "4.20", "&lt;0.001"], ["B", "0.50", "0.003"]]
    path = tmp_path / "paper.xml"
    path.write_text(_paper(_table("Table 2", ["Predictor", "t", "p"], rows)), encoding="utf-8")
    assert main([str(path)]) == 0
    assert capsys.readouterr().out.splitlines()[0] == \
        "TP   paper.xml, Table 2, row 'B': t or z 0.50 with p 0.003 (over)"


def test_json_for_a_count_flag_is_unchanged(tmp_path, capsys):
    assert main(["--json", _count_paper(tmp_path)]) == 0
    assert capsys.readouterr().out == (
        '{"check": "C", "table": "Table 1", "row": "Tried it before", "col": 1, '
        '"hdr": "Tea drinkers (n = 24)", "cell": "13 (54.5)", "n": 24, "dmax": 54, "at_n": "54.17", '
        '"file": "paper.xml"}\n')

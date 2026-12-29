import hashlib
from decimal import Decimal
from pathlib import Path

import pytest

pytest.importorskip("openpyxl")

from data_check import reader  # noqa: E402
from data_check.reader import Limits, column_letters, read_file  # noqa: E402
from tests.data_check.builders import wells, write_text, write_xlsx  # noqa: E402

W = wells(20)
W2 = wells(20, seed=11)


def by_heading(sheet):
    return {s.heading: s for s in sheet.series}


def values(series):
    return [c.value for c in series.cells]


def test_column_letters():
    assert [column_letters(i) for i in (0, 25, 26, 27, 64, 66, 701, 702)] == ["A", "Z", "AA", "AB", "BM", "BO", "ZZ", "AAA"]


def test_csv_columns_become_series_with_their_headings(tmp_path):
    lines = ["Well 1,Well 2,note"] + [f"{a!r},{b!r},x" for a, b in zip(W, W2)]
    p = write_text(tmp_path / "wells.csv", "\n".join(lines) + "\n")
    got = read_file(p)
    assert (got.format, got.skipped) == ("csv", None)
    assert got.sha256 == hashlib.sha256(p.read_bytes()).hexdigest()
    (sheet,) = got.sheets
    assert (sheet.name, sheet.hidden, sheet.rows, sheet.columns) == ("wells.csv", False, 21, 3)
    assert [(s.heading, s.column, s.first_row, s.last_row, s.problem, s.hidden) for s in sheet.series] == [
        ("Well 1", 0, 1, 20, None, False), ("Well 2", 1, 1, 20, None, False)]
    assert values(sheet.series[0]) == [Decimal(repr(x)) for x in W]
    assert all(c.kind == "number" for c in sheet.series[1].cells)


def test_tsv_and_crlf_and_a_byte_order_mark(tmp_path):
    text = "﻿a\tb\r\n1.5\t2.25\r\n3.5\t4.25\r\n"
    got = read_file(write_text(tmp_path / "t.tsv", text))
    (sheet,) = got.sheets
    assert got.format == "tsv" and [s.heading for s in sheet.series] == ["a", "b"]
    assert values(by_heading(sheet)["b"]) == [Decimal("2.25"), Decimal("4.25")]


def test_csv_keeps_stored_digits_and_blanks_inside_a_run(tmp_path):
    got = read_file(write_text(tmp_path / "d.csv", "x,y\n2.50,1\n,2\n2.5,3\n,\n"))
    x = by_heading(got.sheets[0])["x"]
    assert (x.first_row, x.last_row) == (1, 3)                      # the trailing blank row is not part of the run
    assert [c.kind for c in x.cells] == ["number", "blank", "number"]
    assert [c.text for c in x.cells] == ["2.50", "", "2.5"]


def test_a_number_never_guessed_ends_the_run(tmp_path):
    # decimal commas, a percent sign and a thousands comma are text (rule F3); text splits a column into runs
    text = "h1\th2\th3\n1.5\t0,59\t7\n2.5\t0,61\t8\n3.5\t12%\t9\nmore\t1,234\t10\n4.5\t5\t11\n5.5\t6\t12\n"
    got = read_file(write_text(tmp_path / "f3.tsv", text))
    series = [(s.heading, s.first_row, s.last_row, s.problem) for s in got.sheets[0].series]
    # a heading is at most three text cells, read downward
    assert series == [("h1", 1, 3, None), ("more", 5, 6, None), ("0,61 | 12% | 1,234", 5, 6, None), ("h3", 1, 6, None)]


def test_headings_join_downward_and_a_missing_heading_is_a_problem(tmp_path):
    text = "Site A,,9.5\n(mV),1.25,8.5\n1.5,2.25,7.5\n2.5,3.25,6.5\n"
    got = read_file(write_text(tmp_path / "h.csv", text))
    series = [(s.column, s.heading, s.first_row, s.problem) for s in got.sheets[0].series]
    assert series == [(0, "Site A | (mV)", 2, None), (1, None, 1, "no_heading"), (2, None, 0, "no_heading")]


def test_a_lone_number_is_not_a_series(tmp_path):
    got = read_file(write_text(tmp_path / "one.csv", "n,label\n5,total\nx,y\n"))
    assert got.sheets[0].series == ()


def test_ragged_rows_are_padded(tmp_path):
    got = read_file(write_text(tmp_path / "r.csv", "a,b,c\n1.5,2.5\n3.5,4.5,5.5\n6.5\n"))
    sheet = got.sheets[0]
    assert (sheet.rows, sheet.columns) == (4, 3)
    assert [(s.heading, s.first_row, s.last_row) for s in sheet.series] == [("a", 1, 3), ("b", 1, 2)]


def test_csv_readers_that_disagree_mark_the_series(tmp_path):
    # the csv module joins the quoted field; the plain split cuts it in two, so the columns to its right shift
    text = 'name,a,b\n"x, y",1.5,2.5\nz,3.5,4.5\nw,5.5,6.5\n'
    got = read_file(write_text(tmp_path / "q.csv", text))
    assert [(s.heading, s.problem) for s in got.sheets[0].series] == [("a", "readers_disagree"), ("b", "readers_disagree")]


def test_one_reader_changed_by_hand_marks_only_that_series(tmp_path, monkeypatch):
    p = write_text(tmp_path / "w.csv", "Well 1,Well 3\n" + "".join(f"{a!r},{a!r}\n" for a in W))
    real = reader._csv_split

    def one_cell_off(path, delimiter):
        sheets = real(path, delimiter)
        sheets[0].rows[5][1] = reader.number_cell("9.999999")
        return sheets
    monkeypatch.setattr(reader, "_csv_split", one_cell_off)
    got = read_file(p)
    assert [(s.heading, s.problem) for s in got.sheets[0].series] == [("Well 1", None), ("Well 3", "readers_disagree")]


def test_xlsx_values_formulas_and_kinds(tmp_path):
    rows = [["Well 1", "Double", "Raw", "Mixed", "When"]]
    for i in range(4):
        rows.append([W[i], ("f", f"A{i + 2}*2", 2 * W[i]), ("raw", "0.10000000000000001"), 1.5 + i, ("date", 44000.0 + i)])
    rows[2][3] = ("b", 1)
    p = write_xlsx(tmp_path / "v.xlsx", [{"name": "Raw", "rows": rows}], shared_strings=True)
    got = read_file(p)
    assert (got.format, got.skipped, got.sha256) == ("xlsx", None, hashlib.sha256(p.read_bytes()).hexdigest())
    sheet = got.sheets[0]
    assert (sheet.name, sheet.hidden, sheet.rows, sheet.columns) == ("Raw", False, 5, 5)
    s = by_heading(sheet)
    assert values(s["Well 1"]) == [Decimal(repr(x)) for x in W[:4]] and s["Well 1"].problem is None
    assert s["Double"].problem == "formula" and [c.kind for c in s["Double"].cells] == ["formula"] * 4
    assert values(s["Raw"]) == [Decimal("0.1")] * 4 and [c.text for c in s["Raw"].cells] == ["0.1"] * 4
    # a true/false cell is neither number nor text: it ends the run above it and the next run has no heading
    assert [(x.column, x.heading, x.first_row, x.last_row, x.problem) for x in sheet.series if x.column == 3] == [
        (3, None, 3, 4, "no_heading")]
    # the library reads a date-formatted cell as a date and the direct read as a number: no series either way
    assert [x for x in sheet.series if x.column == 4] == []


def test_xlsx_inline_strings_read_like_shared_ones(tmp_path):
    rows = [["a", "b"], [1.5, 2.5], [3.5, 4.5]]
    one = read_file(write_xlsx(tmp_path / "i.xlsx", [{"name": "S", "rows": rows}]))
    two = read_file(write_xlsx(tmp_path / "s.xlsx", [{"name": "S", "rows": rows}], shared_strings=True))
    assert one.sheets == two.sheets and [s.heading for s in one.sheets[0].series] == ["a", "b"]


def test_xlsx_hidden_sheets_and_columns_are_read_and_marked(tmp_path):
    rows = [["a", "b"]] + [[W[i], W2[i]] for i in range(5)]
    p = write_xlsx(tmp_path / "hid.xlsx", [
        {"name": "Shown", "rows": rows, "hidden_cols": [1]},
        {"name": "Tucked", "rows": rows, "state": "hidden"},
        {"name": "Deep", "rows": rows, "state": "veryHidden"}])
    got = read_file(p)
    assert [(s.name, s.hidden) for s in got.sheets] == [("Shown", False), ("Tucked", True), ("Deep", True)]
    assert [(s.heading, s.hidden) for s in got.sheets[0].series] == [("a", False), ("b", True)]
    assert [(s.heading, s.hidden, s.problem) for s in got.sheets[1].series] == [("a", True, None), ("b", True, None)]


def test_xlsx_merged_headings(tmp_path):
    rows = [["Treated", None, "Alone", None, "Wide", None],
            ["Well 1", "Well 2", None, None, None, None]] + [[W[i], W2[i], W[i + 5], None, W2[i + 5], W[i + 10]] for i in range(4)]
    p = write_xlsx(tmp_path / "m.xlsx", [{"name": "S", "rows": rows, "merged": ["A1:B1", "C1:C2", "E1:F2"]}])
    series = [(s.column, s.heading, s.problem) for s in read_file(p).sheets[0].series]
    assert series == [
        (0, "Treated | Well 1", None), (1, "Treated | Well 2", None),   # a group label over two labelled columns
        (2, "Alone", None),                                             # merged downward only: still one column's own
        (4, None, "merged_heading"), (5, None, "merged_heading")]       # one label over two columns and nothing else


def test_xlsx_macros_are_never_run_and_the_file_is_read_as_data(tmp_path):
    rows = [["a"], [1.5], [2.5]]
    p = write_xlsx(tmp_path / "macro.xlsm", [{"name": "S", "rows": rows}], extra={"xl/vbaProject.bin": b"not run"})
    assert read_file(p).skipped == "format"                          # only .xlsx, .csv and .tsv are read (rule F1)
    q = write_xlsx(tmp_path / "macro.xlsx", [{"name": "S", "rows": rows}], extra={"xl/vbaProject.bin": b"not run"})
    assert [s.heading for s in read_file(q).sheets[0].series] == ["a"]


def test_files_that_are_skipped(tmp_path):
    rows = [["a"], [1.5], [2.5]]
    small = write_xlsx(tmp_path / "ok.xlsx", [{"name": "S", "rows": rows}])
    assert read_file(small, Limits(max_bytes=small.stat().st_size - 1)).skipped == "too_large"
    assert read_file(small, Limits(max_bytes=small.stat().st_size)).skipped is None
    big = write_xlsx(tmp_path / "bomb.xlsx", [{"name": "S", "rows": rows}], extra={"xl/media/pad.bin": b"\0" * 2_000_000})
    assert big.stat().st_size < 100_000
    assert read_file(big, Limits(max_unpacked=1_000_000)).skipped == "unpacks_too_large"
    old = tmp_path / "old.xlsx"
    old.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 600)   # an old or password-protected workbook
    assert read_file(old).skipped == "not_a_workbook"
    spoiled = write_xlsx(tmp_path / "dt.xlsx", [{"name": "S", "rows": rows}], doctype_in="xl/worksheets/sheet1.xml")
    assert read_file(spoiled).skipped == "unexpected_xml"
    for name in ("data.xls", "data.sav", "data.ods", "data.txt", "data"):
        other = tmp_path / name
        other.write_bytes(b"a,b\n1,2\n")
        got = read_file(other)
        assert (got.skipped, got.sheets, got.format) == ("format", (), None)
    csv_big = write_text(tmp_path / "big.csv", "a\n" + "1.5\n" * 100)
    assert read_file(csv_big, Limits(max_bytes=50)).skipped == "too_large"
    assert read_file(tmp_path / "old.xlsx").sha256 == hashlib.sha256(old.read_bytes()).hexdigest()


def test_a_skipped_file_is_never_handed_to_the_library(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("the library was asked to open a file that must be skipped")
    monkeypatch.setattr(reader, "_xlsx_library", boom)
    rows = [["a"], [1.5], [2.5]]
    spoiled = write_xlsx(tmp_path / "dt.xlsx", [{"name": "S", "rows": rows}], doctype_in="xl/workbook.xml")
    assert read_file(spoiled).skipped == "unexpected_xml"
    big = write_xlsx(tmp_path / "bomb.xlsx", [{"name": "S", "rows": rows}], extra={"pad.bin": b"\0" * 2_000_000})
    assert read_file(big, Limits(max_unpacked=1_000_000)).skipped == "unpacks_too_large"


def test_a_file_the_library_cannot_open_is_skipped_not_raised(tmp_path):
    p = tmp_path / "junk.xlsx"
    p.write_bytes(b"PK\x03\x04 this is not a zip file at all")
    assert read_file(p).skipped in ("not_a_workbook", "unreadable")
    q = tmp_path / "bytes.csv"
    q.write_bytes(b"a,b\n1.5,\xff\xfe\n2.5,3.5\n")                  # not UTF-8: read with replacement, never raised
    assert [s.heading for s in read_file(q).sheets[0].series] == ["a"]


def test_reading_changes_nothing_and_names_no_machine(tmp_path):
    p = write_xlsx(tmp_path / "v.xlsx", [{"name": "S", "rows": [["a"], [1.5], [2.5]]}])
    before = p.read_bytes()
    got = read_file(p)
    assert p.read_bytes() == before and sorted(x.name for x in tmp_path.iterdir()) == ["v.xlsx"]
    assert str(tmp_path) not in repr(got)


def test_the_reader_runs_nothing_and_asks_the_network_nothing():
    import re
    src = Path("src/data_check")
    net = re.compile(r"^\s*(?:import|from)\s+(?:urllib|socket|http|requests|subprocess|ftplib|smtplib)\b", re.M)
    assert [p.name for p in sorted(src.rglob("*.py")) if net.search(p.read_text(encoding="utf-8"))] == []
    text = "".join(p.read_text(encoding="utf-8") for p in src.rglob("*.py"))
    assert "keep_vba=True" not in text and "os.system" not in text and "eval(" not in text

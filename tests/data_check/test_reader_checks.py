"""Cases added by the maintainer's own trials of the reader, after the build."""
import zipfile

import pytest

pytest.importorskip("openpyxl")

from data_check.cells import float_cell  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from tests.data_check.builders import wells, write_text, write_xlsx  # noqa: E402


def test_a_stored_negative_zero_reads_as_zero():
    assert float_cell(-0.0).text == "0"
    assert float_cell(0.0).text == "0"


def test_a_semicolon_separated_csv_is_skipped_not_split_on_its_decimal_commas(tmp_path):
    path = write_text(tmp_path / "eu.csv", "a;b\n1,5;2,5\n1,6;2,6\n")
    got = read_file(path)
    assert got.skipped == "delimiter"
    assert got.sheets == ()


def test_a_comma_separated_csv_with_a_semicolon_in_a_heading_is_still_read(tmp_path):
    path = write_text(tmp_path / "ok.csv", "dose; mg,weight\n1.5,2.5\n1.6,2.6\n")
    got = read_file(path)
    assert got.skipped is None
    assert [s.heading for s in got.sheets[0].series] == ["dose; mg", "weight"]


def test_a_doctype_in_any_member_of_a_workbook_skips_the_file(tmp_path):
    path = write_xlsx(tmp_path / "w.xlsx", [{"name": "S", "rows": [["x"]] + [[v] for v in wells(12)]}])
    assert read_file(path).skipped is None
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("xl/media/picture.bin", b'<!DOCTYPE a [<!ENTITY b "c">]><a/>')
    assert read_file(path).skipped == "unexpected_xml"


# --- cases from the separate reviewer's reading of the change -------------------------------------------------


def _sheet(rows, **more):
    return [dict({"name": "S", "rows": rows}, **more)]


def test_a_semicolon_file_under_a_title_line_is_still_skipped(tmp_path):
    path = write_text(tmp_path / "eu.csv", "Title, run 2\na;b\n1,5;2,5\n1,6;2,6\n1,7;2,7\n")
    assert read_file(path).skipped == "delimiter"
    path = write_text(tmp_path / "eu2.csv", "Title\n\n1,5;2,5\n1,6;2,6\n")
    assert read_file(path).skipped == "delimiter"


def test_a_very_long_run_of_digits_is_text_and_takes_no_time(tmp_path):
    import time
    from data_check.cells import number_cell
    start = time.perf_counter()
    assert number_cell("9" * 100_000 + "x") is None
    assert number_cell("9" * 65) is None
    assert number_cell("9" * 64) is not None
    assert time.perf_counter() - start < 1.0


@pytest.mark.parametrize("text", ["1e9999", "1e99999999999999999999", "1E+1000"])
def test_an_exponent_of_more_than_three_digits_is_text(text):
    from data_check.cells import number_cell
    assert number_cell(text) is None


def test_one_odd_cell_does_not_lose_the_file(tmp_path):
    path = write_text(tmp_path / "a.csv", "x,y\n1.5,1e99999999999999999999\n2.5,3\n3.5,4\n")
    got = read_file(path)
    assert got.skipped is None
    assert [s.heading for s in got.sheets[0].series] == ["x", "y | 1e99999999999999999999"]


def test_whole_numbers_too_large_for_a_workbook_to_store_form_no_series(tmp_path):
    big = [("raw", str(9007199254740993 + 2 * i)) for i in range(12)]
    huge = [("raw", "1234567890123456789" + str(i % 10)) for i in range(12)]
    rows = [["id", "code", "w"]] + [[b, h, v] for b, h, v in zip(big, huge, wells(12))]
    got = read_file(write_xlsx(tmp_path / "w.xlsx", _sheet(rows)))
    assert got.skipped is None
    assert [s.heading for s in got.sheets[0].series] == ["w"]


def test_a_stored_number_of_more_than_17_digits_is_set_aside(tmp_path):
    rows = [["x"]] + [[("raw", "0.12345678901234567891")], [("raw", "0.12345678901234567892")]] + [[v] for v in wells(10)]
    got = read_file(write_xlsx(tmp_path / "w.xlsx", _sheet(rows)))
    assert [s.problem for s in got.sheets[0].series] == ["readers_disagree"]


@pytest.mark.parametrize("raw", ["1_5", " 7 ", "٣", "0x10", "nan", "inf"])
def test_stored_text_that_only_a_lenient_parser_calls_a_number_is_not_a_number(raw):
    from data_check.cells import stored_number_cell
    assert stored_number_cell(raw).kind == "other"


def test_the_largest_exact_whole_number_is_read():
    from data_check.cells import stored_number_cell
    assert stored_number_cell("9007199254740992").text == "9007199254740992"
    assert stored_number_cell("9007199254740993").kind == "other"
    assert stored_number_cell("-9007199254740993").kind == "other"


def test_a_hidden_column_range_of_any_width_costs_nothing(tmp_path):
    path = write_xlsx(tmp_path / "w.xlsx", _sheet([["x"]] + [[v] for v in wells(12)]))
    import zipfile as zf
    with zf.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    name = "xl/worksheets/sheet1.xml"
    parts[name] = parts[name].replace(b"<sheetData>", b'<cols><col min="1" max="4000000000" hidden="1"/></cols><sheetData>')
    with zf.ZipFile(path, "w") as z:
        for n, data in parts.items():
            z.writestr(n, data)
    got = read_file(path)
    assert got.skipped in (None, "unreadable")   # the library may refuse the width; neither reader may expand it
    if got.skipped is None:
        assert [s.hidden for s in got.sheets[0].series] == [True]


def test_one_far_cell_does_not_build_a_huge_grid(tmp_path):
    rows = [["x"]] + [[v] for v in wells(12)]
    path = write_xlsx(tmp_path / "w.xlsx", _sheet(rows))
    import zipfile as zf
    with zf.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    name = "xl/worksheets/sheet1.xml"
    parts[name] = parts[name].replace(b"</sheetData>", b'<row r="1048576"><c r="XFD1048576"><v>1</v></c></row></sheetData>')
    with zf.ZipFile(path, "w") as z:
        for n, data in parts.items():
            z.writestr(n, data)
    assert read_file(path).skipped == "unreadable"


def test_a_sheet_with_too_many_merged_cells_is_skipped(tmp_path):
    rows = [["x"]] + [[v] for v in wells(12)]
    got = read_file(write_xlsx(tmp_path / "w.xlsx", _sheet(rows, merged=["C1:ZZ2000"])))
    assert got.skipped == "unreadable"


def test_many_merged_ranges_are_read_quickly(tmp_path):
    import time
    n = 3000
    from tests.data_check.builders import letters
    rows = [["g"] * n, ["h"] * n] + [[float(r) + 0.5] * n for r in range(3)]
    merged = [f"{letters(c)}1:{letters(c + 1)}1" for c in range(0, n, 2)]
    path = write_xlsx(tmp_path / "w.xlsx", _sheet(rows, merged=merged))
    start = time.perf_counter()
    got = read_file(path)
    assert time.perf_counter() - start < 5.0
    assert len(got.sheets[0].series) == n
    assert {s.heading for s in got.sheets[0].series} == {"g | h"}


def test_a_wide_merged_label_directly_above_the_numbers_is_a_group_label_for_every_column(tmp_path):
    w = wells(12)
    rows = [["Group", None, None]] + [[v, v + 1, v + 2] for v in w]
    got = read_file(write_xlsx(tmp_path / "w.xlsx", _sheet(rows, merged=["A1:C1"])))
    assert [(s.heading, s.problem) for s in got.sheets[0].series] == [(None, "merged_heading")] * 3


def test_a_link_or_a_pipe_is_never_opened(tmp_path):
    import os
    real = write_text(tmp_path / "real.csv", "x\n1.5\n2.5\n")
    link = tmp_path / "link.csv"
    tried = 0
    try:
        os.symlink(real, link)
    except (OSError, NotImplementedError):      # Windows lets only some accounts make links
        pass
    else:
        tried += 1
        assert read_file(link) == read_file(link).__class__(None, "", (), "unreadable")
    if hasattr(os, "mkfifo"):                   # Windows has no named pipes of this kind
        tried += 1
        pipe = tmp_path / "pipe.csv"
        os.mkfifo(pipe)
        assert read_file(pipe).skipped == "unreadable"
    if not tried:
        pytest.skip("this system can make neither a link nor a pipe")


def test_the_two_workbook_readers_must_agree_on_cells_and_on_layout(tmp_path, monkeypatch):
    from data_check import reader
    from data_check.cells import Cell
    rows = [["x", "y"]] + [[v, v + 1] for v in wells(12)]
    path = write_xlsx(tmp_path / "w.xlsx", _sheet(rows))
    assert [s.problem for s in read_file(path).sheets[0].series] == [None, None]
    direct = reader._xlsx_direct

    def one_cell_off(p):
        sheets = direct(p)
        sheets[0].rows[5][0] = Cell("number", "1", __import__("decimal").Decimal(1))
        return sheets

    monkeypatch.setattr(reader, "_xlsx_direct", one_cell_off)
    assert [s.problem for s in read_file(path).sheets[0].series] == ["readers_disagree", None]

    def hidden_differs(p):
        sheets = direct(p)
        sheets[0].hidden_columns = {1}
        return sheets

    monkeypatch.setattr(reader, "_xlsx_direct", hidden_differs)
    assert [s.problem for s in read_file(path).sheets[0].series] == ["readers_disagree"] * 2

    def other_names(p):
        sheets = direct(p)
        sheets[0].name = "T"
        return sheets

    monkeypatch.setattr(reader, "_xlsx_direct", other_names)
    assert read_file(path).skipped == "unreadable"


def test_a_skipped_workbook_reaches_neither_reader(tmp_path, monkeypatch):
    from data_check import reader

    def never(p):
        raise AssertionError("a reader was given a skipped file")

    monkeypatch.setattr(reader, "_xlsx_library", never)
    monkeypatch.setattr(reader, "_xlsx_direct", never)
    rows = [["x"]] + [[v] for v in wells(12)]
    spoiled = write_xlsx(tmp_path / "d.xlsx", _sheet(rows), doctype_in="xl/workbook.xml")
    assert read_file(spoiled).skipped == "unexpected_xml"
    assert read_file(write_text(tmp_path / "n.xlsx", "not a zip")).skipped == "not_a_workbook"


def test_a_doctype_written_in_utf16_is_found(tmp_path):
    import zipfile as zf
    path = write_xlsx(tmp_path / "w.xlsx", _sheet([["x"]] + [[v] for v in wells(12)]))
    with zf.ZipFile(path, "a") as z:
        z.writestr("xl/other.xml", '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE a><a/>'.encode("utf-16"))
    assert read_file(path).skipped == "unexpected_xml"


def test_a_stored_negative_zero_agrees_in_both_readers(tmp_path):
    rows = [["x"]] + [[("raw", "-0")], [("raw", "-0.0")]] + [[v] for v in wells(10)]
    got = read_file(write_xlsx(tmp_path / "w.xlsx", _sheet(rows)))
    assert [s.problem for s in got.sheets[0].series] == [None]
    assert [c.text for c in got.sheets[0].series[0].cells[:2]] == ["0", "0"]


def test_a_workbook_written_by_the_library_with_an_empty_sheet_is_read(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["weight"])
    for v in wells(12):
        ws.append([v])
    wb.create_sheet("empty")
    path = tmp_path / "w.xlsx"
    wb.save(path)
    got = read_file(path)
    assert got.skipped is None
    assert [(s.name, s.rows, s.columns, len(s.series)) for s in got.sheets] == [("Data", 13, 1, 1), ("empty", 0, 0, 0)]
    assert [c.text for c in got.sheets[0].series[0].cells] == [repr(v) for v in wells(12)]

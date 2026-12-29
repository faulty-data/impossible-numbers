import random
import struct
import sys
import time

import pytest

pd = pytest.importorskip("pandas")

from data_check import dta, reader  # noqa: E402
from data_check.cells import float_cell, significant_digits  # noqa: E402
from data_check.check import check_file  # noqa: E402
from data_check.reader import Limits, read_file  # noqa: E402
from tests.data_check.builders import wells, write_text  # noqa: E402
from tests.data_check.dta_builders import write_dta  # noqa: E402

W1, W2 = wells(20), wells(20, seed=11)
F32 = [0.1, 0.25, 3.3] + [round(i * 1.37 + 0.01, 2) for i in range(17)]


def grid(got):
    (sheet,) = got.sheets
    return [[(c.kind, c.text) for c in row] for row in sheet.grid]


def column(got, name):
    rows = grid(got)
    i = rows[0].index(("text", name))
    return [row[i] for row in rows[1:]]


def pandas_file(tmp_path, version=118, name="t.dta"):
    frame = pd.DataFrame({
        "x": pd.Series(W1, dtype="float64"),
        "f": pd.Series(F32, dtype="float32"),
        "b": pd.Series(range(20), dtype="int8"),
        "i": pd.Series([i * 1000 - 9000 for i in range(20)], dtype="int16"),
        "l": pd.Series([i * 100000 - 900000 for i in range(20)], dtype="int32"),
        "s": [f"row {i}" for i in range(20)],
    })
    path = tmp_path / name
    frame.to_stata(path, write_index=False, version=version)
    return path


def check_st1(got):
    assert (got.format, got.skipped) == ("dta", None)
    (sheet,) = got.sheets
    assert (sheet.name, sheet.hidden, sheet.rows, sheet.columns) == ("data", False, 21, 6)
    assert [c.text for c in sheet.grid[0]] == ["x", "f", "b", "i", "l", "s"]
    assert column(got, "x") == [("number", float_cell(v).text) for v in W1]
    assert [t for _, t in column(got, "f")[:3]] == ["0.1", "0.25", "3.3"]
    assert [t for _, t in column(got, "f")] == [repr(v) for v in F32]
    assert column(got, "b") == [("number", str(i)) for i in range(20)]
    assert column(got, "i") == [("number", str(i * 1000 - 9000)) for i in range(20)]
    assert column(got, "l") == [("number", str(i * 100000 - 900000)) for i in range(20)]
    assert column(got, "s") == [("text", f"row {i}") for i in range(20)] and all(
        s.problem is None for s in sheet.series)


# ST1, ST2

def test_pandas_version_118(tmp_path):
    check_st1(read_file(pandas_file(tmp_path, 118)))


@pytest.mark.parametrize("version", [114, 117, 119])
def test_pandas_other_versions(tmp_path, version):
    check_st1(read_file(pandas_file(tmp_path, version)))


# ST3

BUILT = [("d", "double", [1.5, 2.25, -3.125, 0.1]), ("f", "float", [0.1, 0.25, 3.3, -7.5]),
         ("b", "byte", [1, -2, 100, 0]), ("i", "int", [5, -6, 32740, 0]), ("l", "long", [1, -2, 2147483620, 0]),
         ("s", "str6", ["a", "bc", "", "def"])]


def test_both_versions_and_byte_orders_give_the_same_cells(tmp_path):
    seen = []
    for version in (114, 118):
        for order in ("<", ">"):
            got = read_file(write_dta(tmp_path / f"v{version}{ord(order)}.dta", BUILT, version, order))
            assert got.skipped is None, (version, order)
            assert not any(s.problem for s in got.sheets[0].series)
            seen.append(grid(got))
    assert all(g == seen[0] for g in seen)
    assert [t for _, t in column(read_file(tmp_path / "v11460.dta"), "f")] == ["0.1", "0.25", "3.3", "-7.5"]
    assert column(read_file(tmp_path / "v11460.dta"), "s") == [("text", "a"), ("text", "bc"), ("blank", ""),
                                                               ("text", "def")]


def test_old_versions_113_and_115_are_read(tmp_path):
    for version in (113, 115):
        got = read_file(write_dta(tmp_path / f"{version}.dta", BUILT, version))
        assert got.skipped is None and grid(got)[1][0] == ("number", "1.5")


def test_latin1_before_118_and_utf8_from_118(tmp_path):
    old = read_file(write_dta(tmp_path / "o.dta", [("s", "str4", ["caf\u00e9"])], 114))
    new = read_file(write_dta(tmp_path / "n.dta", [("s", "str8", ["caf\u00e9"])], 118))
    assert column(old, "s") == column(new, "s") == [("text", "caf\u00e9")]


def test_a_string_of_digits_stays_text(tmp_path):
    got = read_file(write_dta(tmp_path / "z.dta", [("s", "str3", ["12", "7", "3"]), ("n", "byte", [1, 2, 3])]))
    assert column(got, "s") == [("text", "12"), ("text", "7"), ("text", "3")]


# ST4

def test_missing_codes_are_blank(tmp_path):
    cols = [("d", "double", [1.5, None, ".a", ".z", 2.5]), ("i", "int", [1, None, ".b", 7, 8]),
            ("f", "float", [0.5, None, ".a", ".z", 3.5]), ("b", "byte", [1, ".a", ".z", None, 5]),
            ("l", "long", [1, None, ".c", 4, 5])]
    for version in (114, 118):
        for order in "<>":
            got = read_file(write_dta(tmp_path / f"m{version}{ord(order)}.dta", cols, version, order))
            assert got.skipped is None
            assert [k for k, _ in column(got, "d")] == ["number", "blank", "blank", "blank", "number"]
            assert [k for k, _ in column(got, "i")] == ["number", "blank", "blank", "number", "number"]
            assert [k for k, _ in column(got, "f")] == ["number", "blank", "blank", "blank", "number"]
            assert [k for k, _ in column(got, "b")] == ["number", "blank", "blank", "blank", "number"]
            assert [k for k, _ in column(got, "l")] == ["number", "blank", "blank", "number", "number"]
            assert not any(s.problem for s in got.sheets[0].series)


def test_a_value_just_above_the_largest_valid_one_is_missing_and_just_below_is_not(tmp_path):
    cols = [("b", "byte", [100, 101, 5]), ("i", "int", [32740, 32741, 5]), ("l", "long", [2147483620, 2147483621, 5])]
    got = read_file(write_dta(tmp_path / "e.dta", cols, 118))
    assert column(got, "b") == [("number", "100"), ("blank", ""), ("number", "5")]
    assert column(got, "i")[0] == ("number", "32740") and column(got, "i")[1][0] == "blank"
    assert column(got, "l")[0] == ("number", "2147483620") and column(got, "l")[1][0] == "blank"


# ST5

def test_strl_values_are_text(tmp_path):
    cols = [("n", "int", [1, 2, 3, 4]), ("t", "strL", ["first long text", "", "second", "first long text"])]
    for version in (117, 118, 119):
        for order in "<>":
            got = read_file(write_dta(tmp_path / f"l{version}{ord(order)}.dta", cols, version, order))
            assert got.skipped is None, (version, order)
            assert column(got, "t") == [("text", "first long text"), ("blank", ""), ("text", "second"),
                                        ("text", "first long text")]
            assert not any(s.problem for s in got.sheets[0].series)


def test_a_strl_that_is_not_in_the_file_is_an_other_cell(monkeypatch, tmp_path):
    path = write_dta(tmp_path / "s.dta", [("t", "strL", ["abc", "def"])], 118)
    path.write_bytes(path.read_bytes().replace(b"GSO", b"XXX"))  # no entry of the table can be found
    a = dta.read_a(path)[0].rows
    assert [c.kind for c in a[1]] == ["other"]


# ST6

def test_damaged_files_are_unreadable_and_quick(tmp_path):
    whole = pandas_file(tmp_path).read_bytes()
    rng = random.Random(5)
    cases = {
        "half.dta": whole[:len(whole) // 2],
        "random.dta": bytes(rng.randrange(256) for _ in range(2000)),
        "pre_data.dta": whole[:300],
    }
    path = write_dta(tmp_path / "claim.dta", [("x", "double", [1.0, 2.0])], 118, claim_obs=10 ** 9)
    cases["claim118.dta"] = path.read_bytes()[:1000]
    cases["claim114.dta"] = write_dta(tmp_path / "c.dta", [("x", "double", [1.0, 2.0])], 114,
                                      claim_obs=10 ** 9).read_bytes()[:1000]
    for name, blob in cases.items():
        p = tmp_path / name
        p.write_bytes(blob)
        began = time.perf_counter()
        got = read_file(p)
        assert (got.skipped, got.sheets) == ("unreadable", ()), name
        assert time.perf_counter() - began < 1, name


def test_a_header_claiming_too_many_cells_is_refused_before_allocation(tmp_path):
    cols = [(f"v{i}", "byte", [1, 2]) for i in range(40)]
    p = write_dta(tmp_path / "big.dta", cols, 118, claim_obs=10 ** 9)
    assert read_file(p).skipped == "unreadable"
    p = write_dta(tmp_path / "big2.dta", cols, 114, claim_obs=2_000_000)  # 80 million cells
    assert read_file(p).skipped == "unreadable"


def test_an_empty_file_and_a_folder_named_dta(tmp_path):
    (tmp_path / "e.dta").write_bytes(b"")
    (tmp_path / "d.dta").mkdir()
    assert read_file(tmp_path / "e.dta").skipped == "unreadable"
    assert read_file(tmp_path / "d.dta").skipped == "unreadable"


# ST7

@pytest.mark.parametrize("version", [105, 108, 110, 111, 112, 116, 120, 121])
def test_other_versions_are_skipped_as_format(tmp_path, version):
    got = read_file(write_dta(tmp_path / "v.dta", BUILT, version))
    assert (got.skipped, got.sheets) == ("format", ())
    assert got.format == "dta"


def test_a_tagged_file_of_another_release_is_skipped_as_format(tmp_path):
    path = write_dta(tmp_path / "r.dta", BUILT, 118)
    path.write_bytes(path.read_bytes().replace(b"<release>118<", b"<release>121<", 1))
    assert read_file(path).skipped == "format"


# ST8

def test_one_different_cell_from_the_second_reader_marks_that_column(tmp_path, monkeypatch):
    path = pandas_file(tmp_path)
    real = dta.read_b

    def altered(p):
        (sheet,) = real(p)
        sheet.rows[3][1] = float_cell(0.3)  # column f, observation 3
        return [sheet]

    monkeypatch.setattr(dta, "read_b", altered)
    got = read_file(path)
    problems = {s.heading: s.problem for s in got.sheets[0].series}
    assert problems == {"x": None, "f": "readers_disagree", "b": None, "i": None, "l": None}


# ST9

def test_pandas_absent_skips_the_file(tmp_path, monkeypatch):
    path = pandas_file(tmp_path)
    monkeypatch.setitem(sys.modules, "pandas", None)
    got = read_file(path)
    assert (got.skipped, got.sheets) == ("second_reader_missing", ())


# ST10, ST12

def t1_frame():
    return pd.DataFrame({"well_1": W1, "well_2": W2, "well_3": W1})


def flagged_copies(got, name):
    checked = check_file(got, name)
    return [m for m in checked.matches if m.rule == "copy" and m.outcome == "flagged"]


def test_a_copy_in_a_dta_file_is_flagged(tmp_path):
    t1_frame().to_stata(tmp_path / "wells.dta", write_index=False, version=118)
    got = read_file(tmp_path / "wells.dta")
    assert got.skipped is None
    (match,) = flagged_copies(got, "wells.dta")
    assert (match.item.rows_matching, match.item.rows_compared) == (20, 20)
    assert {match.item.a.heading, match.item.b.heading} == {"well_1", "well_3"}


def test_the_same_data_as_a_tab_file_is_flagged_alike(tmp_path):
    lines = ["well_1\twell_2\twell_3"] + [f"{a!r}\t{b!r}\t{a!r}" for a, b in zip(W1, W2)]
    path = write_text(tmp_path / "wells.tab", "\n".join(lines) + "\n")
    got = read_file(path)
    assert (got.format, got.skipped) == ("tsv", None)
    same = read_file(write_text(tmp_path / "wells.tsv", path.read_text(encoding="utf-8")))
    assert grid(got) == grid(same)
    (match,) = flagged_copies(got, "wells.tab")
    assert (match.item.rows_matching, match.item.rows_compared) == (20, 20)


# ST11

def test_a_value_labelled_variable_holds_its_codes(tmp_path):
    frame = pd.DataFrame({"g": pd.Categorical(["lo", "mid", "hi", "mid", "lo", "hi"], categories=["lo", "mid", "hi"]),
                          "n": range(6)})
    frame.to_stata(tmp_path / "v.dta", write_index=False, version=118)
    got = read_file(tmp_path / "v.dta")
    assert got.skipped is None
    assert column(got, "g") == [("number", t) for t in ("0", "1", "2", "1", "0", "2")]
    assert not any(s.problem for s in got.sheets[0].series)


def test_a_date_holds_its_day_number(tmp_path):
    frame = pd.DataFrame({"when": pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-04"]), "n": [1, 2, 3]})
    frame.to_stata(tmp_path / "dt.dta", write_index=False, version=118, convert_dates={"when": "td"})
    got = read_file(tmp_path / "dt.dta")
    days = [int(t) for _, t in column(got, "when")]
    assert days[1] - days[0] == 1 and days[2] - days[1] == 2
    assert not any(s.problem for s in got.sheets[0].series)


# ST13

def test_a_file_over_the_limit_is_not_parsed(tmp_path, monkeypatch):
    path = pandas_file(tmp_path)

    def boom(p):
        raise AssertionError("parsed")

    monkeypatch.setattr(dta, "read_a", boom)
    monkeypatch.setattr(dta, "read_b", boom)
    got = read_file(path, Limits(max_bytes=100))
    assert (got.skipped, got.format) == ("too_large", "dta")


# ST14

def shortest_digits(x):
    for p in range(1, 10):
        y = float(f"{x:.{p}g}")
        try:
            if struct.unpack("f", struct.pack("f", y))[0] == x:
                return p
        except OverflowError:
            pass
    return 9


def test_float32_text_is_the_shortest_that_reads_back_and_both_readers_agree(tmp_path):
    rng = random.Random(14)
    values = []
    while len(values) < 5000:
        x = struct.unpack("<f", struct.pack("<I", rng.getrandbits(32)))[0]
        if x == x and abs(x) <= 1.701e38:
            values.append(x)
    path = write_dta(tmp_path / "f.dta", [("f", "float", values)], 118)
    (a,) = dta.read_a(path)
    (b,) = dta.read_b(path)
    assert a.rows == b.rows
    for x, row in zip(values, a.rows[1:]):
        cell = row[0]
        assert cell.kind == "number"
        assert struct.unpack("f", struct.pack("f", float(cell.text)))[0] == x
        assert significant_digits(cell.value) <= shortest_digits(x)


def test_float32_ten_of_a_tenth_is_not_widened(tmp_path):
    path = write_dta(tmp_path / "t.dta", [("f", "float", [0.1, 0.2, 16777216.0, 1e-5, 1e20, -0.0])], 114)
    texts = [row[0].text for row in dta.read_a(path)[0].rows[1:]]
    assert texts == ["0.1", "0.2", "16777216", "1e-05", "1e+20", "0"]
    assert [row[0].text for row in dta.read_b(path)[0].rows[1:]] == texts


def test_reader_b_alone_and_reader_a_alone_agree_on_a_mixed_file(tmp_path):
    cols = [("d", "double", [1.5, None, ".a", 2.25]), ("s", "str4", ["ab", "", "x", "yz"]),
            ("f", "float", [0.1, ".z", None, 7.0]), ("l", "long", [1, 2, None, 4]),
            ("t", "strL", ["a", "", "bb", "a"])]
    for version in (118,):
        path = write_dta(tmp_path / "m.dta", cols, version)
        assert dta.read_a(path)[0].rows == dta.read_b(path)[0].rows
    path = write_dta(tmp_path / "m2.dta", cols[:4], 114, ">")
    assert dta.read_a(path)[0].rows == dta.read_b(path)[0].rows


def test_no_names_or_cells_are_run(tmp_path):
    cols = [("__import__", "byte", [1, 2]), ("x", "str40", ["=1+1", "$(touch /tmp/never)"])]
    got = read_file(write_dta(tmp_path / "n.dta", cols, 118))
    assert column(got, "x") == [("text", "=1+1"), ("text", "$(touch /tmp/never)")]


def test_zero_observations_and_zero_variables(tmp_path):
    got = read_file(write_dta(tmp_path / "z.dta", [("a", "byte", [])], 118))
    assert got.skipped is None and got.sheets[0].rows == 1
    got = read_file(write_dta(tmp_path / "zz.dta", [], 114))
    assert got.skipped is None and got.sheets[0].columns == 0

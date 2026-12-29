"""Task D6: the made-up files. Each kind is checked for what it must hold, read back through the reader."""
import zipfile
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

import pytest

pytest.importorskip("openpyxl")

from data_check import synth  # noqa: E402
from data_check.check import check_file  # noqa: E402
from data_check.eligible import why_not  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from data_check.setaside import (CONTROL_WORDS, DERIVED_WORDS, UNIT_WORDS, derived, file_set_aside,  # noqa: E402
                                 is_control, pair_set_aside, tokens)
from data_check.synth import (EDGE, GROUPS, HONEST, LAYOUTS, RULES, UNDER, WORDS, Case, Formula,  # noqa: E402
                              Target, background, families, fine, jobs, make_case, write_case, write_text, write_xlsx)

D = Decimal
SEEDS = ("1", "2", "3")
FORBIDDEN = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")


def _read(case, tmp_path):
    path = write_case(case, tmp_path)
    return path, read_file(path)


def _series(file_read, place):
    sheet, column, first_row = place[0], place[1], place[2]
    for sh in file_read.sheets:
        if sh.name != sheet:
            continue
        for s in sh.series:
            if s.column == column and s.first_row <= first_row <= s.last_row:
                return s
    raise AssertionError(f"no series at {place}")


def _value(cell):
    return cell.value if cell.kind == "number" else None


# ------------------------------------------------------------------------------------------------ the writers

def test_xlsx_round_trip(tmp_path):
    sheets = (
        {"name": "data", "rows": [["id", "x", "y", "f"], [1, D("12.300"), "a b", Formula("B2*2", D("24.6"))],
                                  [2, D("-0.000125"), None, Formula("B3*2", D("-0.00025"))],
                                  [3, D("7.5"), "c", Formula("B4*2", 15)]]},
        {"name": "calc", "state": "hidden", "merged": ["A1:B1"],
         "rows": [["Wave 1", None], ["p", "q"], [D("1.25"), D("2.5")], [D("3.75"), D("5")]]},
    )
    path = write_xlsx(tmp_path / "w.xlsx", sheets)
    assert path == tmp_path / "w.xlsx"
    got = read_file(path)
    assert got.skipped is None and got.format == "xlsx"
    assert [(s.name, s.hidden) for s in got.sheets] == [("data", False), ("calc", True)]
    x = _series(got, ("data", 1, 1))
    assert x.heading == "x" and [c.value for c in x.cells] == [D("12.3"), D("-0.000125"), D("7.5")]
    with zipfile.ZipFile(path) as z:
        text = z.read("xl/worksheets/sheet1.xml").decode()
    assert "<v>12.300</v>" in text and "<v>-0.000125</v>" in text and "<f>B2*2</f><v>24.6</v>" in text
    f = _series(got, ("data", 3, 1))
    assert f.problem == "formula"
    p = _series(got, ("calc", 0, 2))
    assert p.heading == "Wave 1 | p" and p.hidden is True


def test_xlsx_is_the_same_bytes_every_time(tmp_path):
    case = make_case("planted", "copy/two_headings", "9", 3)
    (tmp_path / "1").mkdir()
    (tmp_path / "2").mkdir()
    a = write_case(case, tmp_path / "1").read_bytes()
    b = write_case(case, tmp_path / "2").read_bytes()
    assert a == b
    with zipfile.ZipFile(tmp_path / "1" / case.file_name) as z:
        assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in z.infolist())


@pytest.mark.parametrize("bad", [1.5, True, False, b"x", object()])
def test_xlsx_refuses_floats_and_other_values(tmp_path, bad):
    with pytest.raises(ValueError):
        write_xlsx(tmp_path / "w.xlsx", ({"name": "s", "rows": [["h"], [bad]]},))


def test_text_round_trip(tmp_path):
    rows = [["id", "x", "note"], [1, D("1.250"), "a,b"], [2, None, 'say "hi"'], [3, D("2.5"), ""]]
    path = write_text(tmp_path / "t.tsv", rows, "\t")
    assert path.read_text(encoding="utf-8") == 'id\tx\tnote\n1\t1.250\ta,b\n2\t\t"say ""hi"""\n3\t2.5\t\n'
    got = read_file(path)
    assert got.skipped is None and got.format == "tsv"
    path = write_text(tmp_path / "t.csv", rows, ",")
    assert path.read_text(encoding="utf-8").splitlines()[1] == '1,1.250,"a,b"'


@pytest.mark.parametrize("bad", [Formula("A1", 1), 1.5, True])
def test_text_refuses_formulas_and_floats(tmp_path, bad):
    with pytest.raises(ValueError):
        write_text(tmp_path / "t.csv", [["h"], [bad]], ",")


def test_write_case_by_suffix(tmp_path):
    rows = [["id", "x"], [1, D("1.5")]]
    with pytest.raises(ValueError):
        write_case(Case("honest", "x", "f.tsv", ({"name": "f.tsv", "rows": rows},)), tmp_path)
    with pytest.raises(ValueError):
        write_case(Case("honest", "x", "f.csv", ({"name": "f.csv", "rows": rows}, {"name": "g", "rows": rows})),
                   tmp_path)
    assert write_case(Case("honest", "x", "f.csv", ({"name": "f.csv", "rows": rows},)), tmp_path).read_text(encoding="utf-8") == \
        "id,x\n1,1.5\n"


# ------------------------------------------------------------------------------------------------ values

def test_fine_values():
    import random
    rng = random.Random(4)
    got = fine(rng, 500, 10, 20, 4, avoid=(D("15.0001"),))
    assert len(got) == 500 and len(set(got)) == 500
    for v in got:
        assert isinstance(v, Decimal)
        assert D(10) <= v < D(20)
        assert v.as_tuple().exponent == -4
        assert v != v.to_integral_value()
        assert v != D("15.0001")
    assert fine(random.Random(4), 500, 10, 20, 4, avoid=(D("15.0001"),)) == got


def test_background_values():
    import random
    for seed in range(40):
        got = background(random.Random(seed), 60)
        places = -got[0].as_tuple().exponent
        assert 3 <= places <= 6
        assert all(-v.as_tuple().exponent == places for v in got)
        low = min(got)
        assert any(D(x) <= low and max(got) < D(10 * x) for x in (1, 10, 100))
        assert len(set(got)) == 60


# ------------------------------------------------------------------------------------------------ the lists

def test_the_lists():
    assert GROUPS == ("planted", "edge", "under", "honest", "words")
    assert RULES == ("copy", "multiple", "shift", "run")
    assert LAYOUTS == ("block", "sheets", "two_headings", "wide", "blanks", "hidden", "csv")
    assert EDGE == ("edge_copy", "edge_run")
    assert UNDER == ("short_copy", "coarse_copy", "two_digit_copy", "low_information_copy", "short_run", "one_value",
                     "noisy_multiple", "one_row_off", "affine")
    assert HONEST == ("shared_control", "same_variable", "normalised", "converted", "kelvin", "centred", "rounded",
                      "coarse", "recoded", "formulas", "axes", "stacked", "seasonal", "made_up_name", "summary_sheet",
                      "lagged", "group_lookup", "missing_codes", "independent")
    assert WORDS == ("near_copy", "inflation", "stacked_no_id", "summary_renamed", "simulation_unnamed")
    assert families("planted") == tuple(f"{r}/{lay}" for r in RULES for lay in LAYOUTS)
    assert families("honest") == HONEST and families("words") == WORDS
    with pytest.raises(KeyError):
        families("other")


def test_neutral_words_are_plain():
    words = synth.NEUTRAL
    assert len(words) >= 40 and len(set(words)) == len(words)
    for w in words:
        assert tokens(w) == (w,)
        assert w not in CONTROL_WORDS | DERIVED_WORDS | UNIT_WORDS
        assert not any(stem in w for stem in FORBIDDEN)
        assert file_set_aside(w + ".xlsx") is None


def test_factor_lists():
    assert synth.FACTORS == ("0.59", "0.731", "1.37", "2.43", "3.17", "0.293", "4.61", "1.87", "0.941", "6.29",
                             "0.4471", "1.2783")
    assert synth.SHIFTS == ("-0.0042", "0.0137", "1.2843", "-2.5071", "0.3319", "-0.8826", "3.0417", "-0.0593")
    assert len(synth.CONVERTED) == 37 and "2.2046" in synth.CONVERTED and "0.621" in synth.CONVERTED
    assert synth.INFLATION == ("1.2783", "1.0921", "0.8734")
    for name in synth.MADE_UP_NAMES:
        assert file_set_aside(name + ".xlsx") == "made_up_by_name"


def test_jobs():
    got = jobs(3)
    assert len(got) == 3 * (4 + 2 + 9 + 19 + 5)
    assert got[:4] == [("planted", "copy/block"), ("planted", "copy/sheets"), ("planted", "copy/two_headings"),
                       ("planted", "multiple/block")]
    assert got[12:14] == [("edge", "edge_copy"), ("edge", "edge_copy")]
    assert got[-1] == ("words", "simulation_unnamed")
    assert [g for g, _ in jobs(8)[:32]].count("planted") == 32
    assert jobs(8)[7] == ("planted", "copy/block")
    for bad in (0, -1, True, 2.0, "3"):
        with pytest.raises(ValueError):
            jobs(bad)


def test_make_case_is_repeatable_and_named_by_number():
    for group in GROUPS:
        for family in families(group):
            a = make_case(group, family, "7", 12)
            assert a == make_case(group, family, "7", 12)
            assert (a.group, a.family) == (group, family)
            if family != "made_up_name":
                assert a.file_name in ("file_00012.xlsx", "file_00012.csv")
            else:
                assert a.file_name.endswith("_00012.xlsx") and a.file_name[:-11] in synth.MADE_UP_NAMES
            assert (a.file_name.endswith(".csv")) == (family == "copy/csv" or family.endswith("/csv"))
    assert make_case("under", "affine", "7", 12) != make_case("under", "affine", "8", 12)
    for group, family in (("planted", "copy/nowhere"), ("planted", "twice/block"), ("under", "nothing"),
                          ("nowhere", "affine")):
        with pytest.raises(ValueError):
            make_case(group, family, "1", 1)


# ------------------------------------------------------------------------------------------------ planted

def _check_planted(case, tmp_path):
    path, got = _read(case, tmp_path)
    t = case.target
    assert got.skipped is None
    assert file_set_aside(case.file_name) is None
    if t.rule == "run":
        sa, sb = _series(got, t.a), _series(got, t.b)
        length = t.a[3] - t.a[2] + 1
        assert t.b[3] - t.b[2] + 1 == length
        xa = [_value(sa.cells[r - sa.first_row]) for r in range(t.a[2], t.a[3] + 1)]
        xb = [_value(sb.cells[r - sb.first_row]) for r in range(t.b[2], t.b[3] + 1)]
        assert None not in xa and xa == xb
        for ra, rb in ((t.a[2] - 1, t.b[2] - 1), (t.a[3] + 1, t.b[3] + 1)):
            if sa.first_row <= ra <= sa.last_row and sb.first_row <= rb <= sb.last_row:
                va, vb = _value(sa.cells[ra - sa.first_row]), _value(sb.cells[rb - sb.first_row])
                assert va is None or vb is None or va != vb
        if t.a[0] == t.b[0]:
            assert abs(t.a[2] - t.b[2]) >= 13
    else:
        sa, sb = _series(got, t.a), _series(got, t.b)
        assert (sa.first_row, sa.last_row) == (t.a[2], t.a[3]) and (sb.first_row, sb.last_row) == (t.b[2], t.b[3])
        va, vb = [_value(c) for c in sa.cells], [_value(c) for c in sb.cells]
        assert [v is None for v in va] == [v is None for v in vb]
        pairs = [(x, y) for x, y in zip(va, vb) if x is not None]
        if t.rule == "copy":
            assert t.factor is None and all(x == y for x, y in pairs)
        elif t.rule == "multiple":
            assert str(t.factor) in synth.FACTORS
            assert all(y == (t.factor * x).quantize(D("0.001"), ROUND_HALF_EVEN) for x, y in pairs)
        else:
            assert str(t.factor) in synth.SHIFTS
            assert all(y == x + t.factor for x, y in pairs)
    for s in (sa, sb):
        assert why_not(s) is None
    assert pair_set_aside(sa.heading, sb.heading) is None
    for s in (sa, sb):
        assert not derived(s.heading) and not is_control(tokens(s.heading))
    return got, sa, sb


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("layout", LAYOUTS)
def test_planted_cases_hold_their_relation(tmp_path, rule, layout):
    seen_blank = False
    for seed in SEEDS:
        case = make_case("planted", f"{rule}/{layout}", seed, 5)
        assert case.group == "planted" and case.target.rule == rule
        folder = tmp_path / seed
        folder.mkdir()
        got, sa, sb = _check_planted(case, folder)
        if layout == "two_headings":
            assert sa.heading.startswith("Wave ") and sb.heading.startswith("Wave ")
            assert " | " in sa.heading
        if layout == "hidden":
            assert sa.hidden and sb.hidden
            assert [s.hidden for s in got.sheets] == [False, True]
        if layout == "sheets":
            assert sa.sheet != sb.sheet and len(got.sheets) == 3
        if layout == "wide":
            assert sum(1 for s in got.sheets[0].series if why_not(s) is None) >= 200
        if layout == "csv":
            assert case.file_name.endswith(".csv") and got.sheets[0].name == case.file_name
        if layout in ("block", "wide", "blanks"):
            assert len(got.sheets) == 1
        if layout == "blanks":
            seen_blank = seen_blank or any(c.kind == "blank" for s in (sa, sb) for c in s.cells)
        if rule == "run":
            length = case.target.a[3] - case.target.a[2] + 1
            assert (15 <= length <= 20) if layout == "wide" else (15 <= length <= 30)
        else:
            n = sa.last_row - sa.first_row + 1
            assert (30 <= n <= 60) if layout == "wide" else (20 <= n <= 120)
    if layout == "blanks":
        assert seen_blank


@pytest.mark.parametrize("family", EDGE)
def test_edge_cases(tmp_path, family):
    for seed in SEEDS:
        case = make_case("edge", family, seed, 2)
        folder = tmp_path / seed
        folder.mkdir()
        got, sa, sb = _check_planted(case, folder)
        length = case.target.a[3] - case.target.a[2] + 1
        assert 10 <= length <= 14
        assert case.target.rule == ("copy" if family == "edge_copy" else "run")


# ------------------------------------------------------------------------------------------------ under the bar

def _numbers(file_read, heading):
    for sh in file_read.sheets:
        for s in sh.series:
            if s.heading == heading:
                return [_value(c) for c in s.cells]
    raise AssertionError(heading)


def test_under_the_bar_shapes(tmp_path):
    def read(family, seed="1"):
        folder = tmp_path / f"{family}{seed}"
        folder.mkdir()
        return _read(make_case("under", family, seed, 1), folder)[1]

    g = read("short_copy")
    assert _numbers(g, "burglary") == _numbers(g, "robbery") and len(_numbers(g, "burglary")) == 9
    g = read("coarse_copy")
    a = _numbers(g, "q1")
    assert a == _numbers(g, "q2") and len(a) == 200 and set(a) <= {1, 2, 3, 4, 5}
    g = read("two_digit_copy")
    a = _numbers(g, "share_a")
    assert a == _numbers(g, "share_b") and 12 <= len(a) <= 40 and all(D("0.01") <= v <= D("0.99") for v in a)
    g = read("low_information_copy")
    a = _numbers(g, "burglary")
    assert a == _numbers(g, "robbery") and len(a) == 10 and len(set(a)) == 9
    g = read("short_run")
    x, y = _numbers(g, "burglary"), _numbers(g, "robbery")
    assert x[3:12] == y[25:34] and x[2] != y[24] and x[12] != y[34]
    g = read("one_value")
    a, b = _numbers(g, "burglary"), _numbers(g, "robbery")
    assert len(set(a[:30])) == 1 and b[20:50] == a[:30]
    g = read("one_row_off")
    a, b = _numbers(g, "burglary"), _numbers(g, "robbery")
    k = D("0.59")
    off = [i for i in range(len(a)) if b[i] != (k * a[i]).quantize(D("0.001"), ROUND_HALF_EVEN)]
    assert len(off) == 1
    i = off[0]
    assert abs(b[i] - (k * a[i]).quantize(D("0.001"), ROUND_HALF_EVEN)) == D("0.001")
    assert 2 * abs(b[i] - k * a[i]) > D("0.001")          # outside what rounding allows
    g = read("affine")
    a, b = _numbers(g, "burglary"), _numbers(g, "robbery")
    assert all(y == (D("1.37") * x + D("4.2")).quantize(D("0.001"), ROUND_HALF_EVEN) for x, y in zip(a, b))
    g = read("noisy_multiple")
    a, b = _numbers(g, "burglary"), _numbers(g, "robbery")
    assert all(abs(y - D("0.59") * x) <= D("0.59") * x / 1000 + D("0.0005") for x, y in zip(a, b))


@pytest.mark.parametrize("family", UNDER)
def test_under_the_bar_is_never_flagged(tmp_path, family):
    for seed in SEEDS:
        case = make_case("under", family, seed, 4)
        assert case.target is None
        folder = tmp_path / seed
        folder.mkdir()
        path, got = _read(case, folder)
        result = check_file(got, case.file_name)
        assert result.skipped is None
        assert [m for m in result.matches if m.outcome == "flagged"] == []


# ------------------------------------------------------------------------------------------------ honest

@pytest.mark.parametrize("family", HONEST)
def test_honest_files_are_never_flagged(tmp_path, family):
    for seed in ("1", "2", "3", "4", "5"):
        case = make_case("honest", family, seed, 6)
        assert case.target is None and case.group == "honest"
        folder = tmp_path / seed
        folder.mkdir()
        path, got = _read(case, folder)
        result = check_file(got, case.file_name)
        assert result.skipped is None and result.too_many == ()
        assert [m for m in result.matches if m.outcome == "flagged"] == []
        if family == "made_up_name":
            assert result.set_aside == "made_up_by_name"


def test_honest_files_hold_what_they_say(tmp_path):
    def read(family, seed):
        folder = tmp_path / f"{family}{seed}"
        folder.mkdir()
        case = make_case("honest", family, seed, 1)
        return case, _read(case, folder)[1]

    kinds = set()
    for seed in [str(s) for s in range(12)]:
        case, g = read("converted", seed)
        a, b = [[_value(c) for c in s.cells] for s in g.sheets[0].series[1:3]]
        ratios = {(y / x).quantize(D("1e-3")) for x, y in zip(a, b)}
        assert len(ratios) <= 2
        case, g = read("formulas", seed)
        assert [s.problem for s in g.sheets[0].series][2:] == ["formula", "formula", "formula"]
        case, g = read("made_up_name", seed)
        assert case.file_name[:-11] in synth.MADE_UP_NAMES and case.file_name.endswith("_00001.xlsx")
        case, g = read("stacked", seed)
        kinds.add(len(g.sheets))
    assert kinds == {1, 2}


# ------------------------------------------------------------------------------------------------ words only

@pytest.mark.parametrize("family", WORDS)
def test_words_only_files_are_flagged_today(tmp_path, family):
    for seed in SEEDS:
        case = make_case("words", family, seed, 7)
        folder = tmp_path / seed
        folder.mkdir()
        path, got = _read(case, folder)
        result = check_file(got, case.file_name)
        if family == "summary_renamed":  # the same units listed again: excused since rule C3
            assert [(m.outcome, m.reason) for m in result.matches] == [("excused", "same_units")]
        else:
            assert any(m.outcome == "flagged" for m in result.matches)


@pytest.mark.parametrize("seed", range(5))
def test_fine_values_are_distinct_and_never_whole_even_when_few_are_left(seed):
    import random
    # [1, 2) at one place holds ten values, one of them whole: asking for nine must give the other nine
    got = fine(random.Random(seed), 9, 1, 2, 1)
    assert sorted(got) == [D(f"1.{d}") for d in range(1, 10)]


def test_small_decimals_are_written_without_an_exponent(tmp_path):
    path = write_xlsx(tmp_path / "small.xlsx", ({"name": "data", "rows": [["x"], [D("1E-7")], [D("0.0000123")]]},))
    with zipfile.ZipFile(path) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode()
    assert ">0.0000001<" in xml and ">0.0000123<" in xml and "E-" not in xml

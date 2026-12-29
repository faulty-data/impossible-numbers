"""Task D7b: rule 5's made-up files in the calibration, how they are scored and reported, and that no earlier file
changed."""
import hashlib
import zipfile
import json
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openpyxl")

from data_check import synth  # noqa: E402
from data_check.calibrate import (CaseResult, DuplicateCalibration, Proportion, calibrate, detects,  # noqa: E402
                                  report_dict, report_text, summarise, summarise_duplicates, with_duplicates)
from data_check.check import Match, check_file  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from data_check.synth import (DUP_HONEST, DUP_UNDER, DUPLICATE, LAYOUTS, Target, dup_jobs, jobs,  # noqa: E402
                              make_case, write_case)

FORBIDDEN = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")


# ------------------------------------------------------------------------------------------------ the lists

def test_the_families_of_rule_5():
    assert DUPLICATE == "duplicate"
    assert DUP_UNDER == ("duplicate_short", "duplicate_coarse")
    assert DUP_HONEST == ("survey_correlated", "survey_skip", "panel_long", "expanded", "same_unit_twice",
                          "aggregate")


def test_dup_jobs_come_after_every_earlier_file():
    got = dup_jobs(3)
    assert len(got) == 3 * (1 + 2 + 6)
    assert got[:3] == [("planted", "duplicate/block"), ("planted", "duplicate/sheets"),
                       ("planted", "duplicate/two_headings")]
    assert [f for _, f in dup_jobs(7)[:7]] == [f"duplicate/{lay}" for lay in LAYOUTS]
    assert got[3:5] == [("under", "duplicate_short")] * 2 and got[-1] == ("honest", "aggregate")
    assert len(jobs(3)) == 3 * 39                       # the earlier list is as it was
    for bad in (0, -1, True, 2.0, "3"):
        with pytest.raises(ValueError):
            dup_jobs(bad)


# A digest of what every earlier file of jobs(3) holds for seeds 41 and 51, as the code before task D7b wrote them.
# A workbook is a zip file, and the packed bytes of a zip differ between operating systems and Python versions, so
# the digest is taken over what the workbook holds (each part's name and unpacked text), not over its packed bytes.
EARLIER = "8c7723ca8d4fd72e292eb6e405b5092880f3b2087fff9c55ca3ca9aefd57d090"


def _held(path) -> bytes:
    if path.suffix != ".xlsx":
        return path.read_bytes()
    with zipfile.ZipFile(path) as z:
        return b"".join(name.encode("utf-8") + b"\0" + z.read(name) + b"\0" for name in z.namelist())


def test_no_earlier_file_changed(tmp_path):
    digest = hashlib.sha256()
    for seed in ("41", "51"):
        for number, (group, family) in enumerate(jobs(3), 1):
            folder = tmp_path / f"{seed}-{number}"
            folder.mkdir()
            digest.update(_held(write_case(make_case(group, family, seed, number), folder)))
    assert digest.hexdigest() == EARLIER


def _families():
    return sorted(set(dup_jobs(1)) | {("planted", f"duplicate/{lay}") for lay in LAYOUTS})


@pytest.mark.parametrize("group, family", _families())
def test_every_family_is_the_same_bytes_for_the_same_seed(tmp_path, group, family):
    a = make_case(group, family, "41", 200)
    assert a == make_case(group, family, "41", 200)
    assert (a.group, a.family) == (group, family)
    (tmp_path / "1").mkdir()
    (tmp_path / "2").mkdir()
    assert write_case(a, tmp_path / "1").read_bytes() == write_case(make_case(group, family, "41", 200),
                                                                     tmp_path / "2").read_bytes()
    assert make_case(group, family, "42", 200) != a


def test_an_unknown_family_is_refused():
    with pytest.raises(ValueError):
        make_case("planted", "duplicate/other", "1", 1)


# ------------------------------------------------------------------------------------------------ what the files hold

def _sheet(file_read, name):
    return next(s for s in file_read.sheets if s.name == name)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_planted_pairs_are_records_listed_twice_with_new_ids(tmp_path, layout):
    for number in (3, 4):
        case = make_case("planted", f"duplicate/{layout}", "5", number)
        target = case.target
        assert target.rule == "duplicate_rows" and 1 <= len(target.pairs) <= 50
        folder = tmp_path / str(number)
        folder.mkdir()
        got = read_file(write_case(case, folder))
        grid = _sheet(got, target.a[0]).grid
        for a, b in target.pairs:
            assert a < b
            assert [c.text for c in grid[a][1:]] == [c.text for c in grid[b][1:]]
            assert grid[a][0].text != grid[b][0].text          # a new id
        check = check_file(got, case.file_name)
        assert any(detects(target, m) for m in check.matches)


def test_the_planted_survey_holds_correlated_items_and_demographics():
    case = make_case("planted", "duplicate/block", "6", 1)
    heads = case.sheets[0]["rows"][0]
    assert heads[0] in synth._ID_HEADINGS and {"age", "sex", "education"} <= set(heads)
    items = [h for h in heads if h[:1] in "qQix" and h[-2:].isdigit()]
    assert 10 <= len(items) <= 30
    assert 300 <= len(case.sheets[0]["rows"]) - 1 <= 2050


def test_honest_files_hold_what_their_family_says(tmp_path):
    for number in range(1, 7):
        case = make_case("honest", "expanded", "8", number)
        heads = case.sheets[0]["rows"][0]
        has_weight = any(h in ("freq", "frequency", "count", "fweight") for h in heads)
        assert has_weight == (number % 2 == 1) and len(heads) - has_weight < 8
    case = make_case("honest", "same_unit_twice", "8", 1)
    ids = [r[0] for r in case.sheets[0]["rows"][1:]]
    assert len(set(ids)) < len(ids)
    case = make_case("honest", "panel_long", "8", 1)
    assert case.sheets[0]["rows"][0][1] in ("wave", "year")
    case = make_case("honest", "survey_skip", "8", 1)
    assert any(h.startswith("s") and h.endswith("_any") for h in case.sheets[0]["rows"][0])
    for number in range(1, 4):
        case = make_case("honest", "survey_correlated", "8", number)
        rows = case.sheets[0]["rows"]
        assert 500 <= len(rows) - 1 <= 5000
    case = make_case("honest", "aggregate", "8", 1)
    rows = case.sheets[0]["rows"]
    assert sum(1 for r in rows[1:] if all(v == 0 for v in r[-6:])) > 0      # rows of zeros


def test_honest_and_under_files_are_not_flagged(tmp_path):
    for group, families in (("honest", DUP_HONEST), ("under", DUP_UNDER)):
        for family in families:
            for number in (1, 2):
                case = make_case(group, family, "9", number)
                folder = tmp_path / f"{family}-{number}"
                folder.mkdir()
                check = check_file(read_file(write_case(case, folder)), case.file_name)
                assert not [m for m in check.matches if m.outcome == "flagged"], (family, number)
                assert check.too_many == () and check.skipped is None


# ------------------------------------------------------------------------------------------------ scoring

def test_a_group_is_found_when_it_holds_a_planted_pair():
    target = Target("duplicate_rows", ("data",), (), None, ((5, 90), (12, 40)))

    def m(sheet, rows, outcome="flagged", rule="duplicate_rows"):
        return Match(rule, NS(sheet=sheet, rows=rows), outcome, None)
    assert detects(target, m("data", (5, 90)))
    assert detects(target, m("data", (5, 33, 90)))
    assert not detects(target, m("data", (5, 40)))
    assert not detects(target, m("other", (5, 90)))
    assert not detects(target, m("data", (5, 90), "below_bar"))
    assert not detects(target, m("data", (5, 90), "set_aside"))
    assert not detects(target, m("data", (5, 90), rule="copy"))


def _results(per_family=1, change=None):
    out = []
    for number, (group, family) in enumerate(dup_jobs(per_family), 40):
        r = CaseResult(group, family, f"file_{number:05d}.xlsx", None, (), 1 if group == "planted" else 0,
                       True if group == "planted" else None, 0, ())
        out.append(change(r) if change else r)
    return out


def _set(r, **kw):
    return CaseResult(**{**r.__dict__, **kw})


def test_summarise_duplicates_and_the_gate():
    d = summarise_duplicates(_results(100))
    assert isinstance(d, DuplicateCalibration)
    assert d.planted == Proportion(100, 100) and d.gate is True and d.reasons == ()
    assert d.layouts["block"] == Proportion(15, 15) and d.layouts["csv"] == Proportion(14, 14)
    assert d.honest == {f: Proportion(0, 100) for f in DUP_HONEST} and d.honest_total == Proportion(0, 600)
    assert summarise_duplicates(_results(1)).reasons == ("duplicate: only 1 planted files, at least 100 needed",)

    state = {"n": 0}

    def miss(r):
        if r.group == "planted":
            state["n"] += 1
            if state["n"] <= 6:
                return _set(r, detected=False, flagged=0)
        if r.family == "survey_skip" and r.file_name.endswith("00500.xlsx"):
            return _set(r, flagged=1)
        if r.family == "duplicate_coarse" and r.file_name.endswith("00300.xlsx"):
            return _set(r, flagged=1, too_many=("duplicate_rows",))
        return r
    d = summarise_duplicates(_results(100, miss))
    assert d.gate is False
    assert d.reasons == ("duplicate: found in 94 of 100 files, fewer than 95 in 100",
                         "duplicate: files under the bar flagged: 1",
                         "duplicate: honest files flagged: 1",
                         "duplicate: files unreadable or with too many matches: 1")
    d = summarise_duplicates(_results(100, lambda r: _set(r, other_flags=1) if r.group == "planted" else r))
    assert d.reasons == ("duplicate: planted files with a flag beyond the planted ones: 100",)


def test_the_report_shows_rule_5_after_the_rest():
    from tests.data_check.test_calibrate import _results as earlier
    rep = summarise("1", 1, earlier(1), min_files=1)
    both = with_duplicates(rep, summarise_duplicates(_results(1), min_files=1))
    assert both.gate is True and both.results == rep.results
    text = report_text(both)
    assert text.startswith(report_text(rep).split("Gate D1")[0])
    assert ("Rule 5, duplicate records: 9 more files\n"
            "  Planted, found (95 in 100 needed): 1 of 1 (100.0%; 20.7% to 100.0%)\n"
            "    by layout: block 1/1, sheets 0/0, two_headings 0/0, wide 0/0, blanks 0/0, hidden 0/0, csv 0/0\n"
            "  Planted, flagged beyond the planted ones: 0 files\n"
            "  Under the bar, flagged (none allowed): 0 of 2 files\n") in text
    assert text.endswith("  Unreadable or too many matches: 0 files\nGate D1: passes\n")
    assert not any(stem in text.lower() for stem in FORBIDDEN)
    d = report_dict(both)
    assert json.loads(json.dumps(d)) == d
    assert set(d) - set(report_dict(rep)) == {"duplicate"}
    assert d["duplicate"]["files"] == 9 and d["duplicate"]["honest"]["aggregate"]["flagged"] == 0
    failing = with_duplicates(rep, summarise_duplicates(_results(1)))
    assert failing.gate is False and failing.reasons == ("duplicate: only 1 planted files, at least 100 needed",)
    assert report_text(failing).endswith("Gate D1: fails\n  - duplicate: only 1 planted files, at least 100 needed\n")


def test_calibrate_runs_rule_5_files_and_keeps_them_beside_the_others(tmp_path):
    rep = calibrate(1, "21", keep=tmp_path / "kept", min_files=1)
    assert rep.duplicate is not None and rep.gate is True, rep.reasons
    d = rep.duplicate
    assert [(r.group, r.family) for r in d.results] == dup_jobs(1)
    assert [r.file_name[:10] for r in d.results] == [f"file_{n:05d}" for n in range(40, 49)]
    assert d.planted == Proportion(1, 1) and d.honest_total == Proportion(0, 6)
    assert len(list((tmp_path / "kept").iterdir())) == 39
    assert len(list((tmp_path / "kept-duplicate").iterdir())) == 9

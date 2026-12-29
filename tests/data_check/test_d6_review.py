"""Task D6: the rules added after the review of all of Data Check (C3, C4, rounded fractions and
three-digit factors). Each case is a way an honest file was flagged before."""
import random
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from fractions import Fraction

import pytest

pytest.importorskip("openpyxl")

from data_check.check import check_file  # noqa: E402
from data_check.reader import read_file  # noqa: E402
from data_check.relations import RECIPROCAL_MAX, ROUNDED_DIGITS, excuse_shift, find_relations  # noqa: E402
from data_check.synth import FACTORS, SHIFTS, fine, write_xlsx  # noqa: E402
from tests.data_check.tables import read_columns  # noqa: E402

D = Decimal


def _sheet(name, columns):
    rows = [[h for h, _ in columns]] + [list(r) for r in zip(*[cells for _, cells in columns])]
    return {"name": name, "rows": rows}


def _check(tmp_path, sheets, name="t.xlsx"):
    path = write_xlsx(tmp_path / name, sheets)
    return check_file(read_file(path), name)


def _values(seed, n=40, low=100, high=1000, places=3):
    return fine(random.Random(seed), n, low, high, places)


# ------------------------------------------------------------------------------------------------ rule C3: copies

def test_a_variable_listed_again_for_the_same_units_on_another_sheet_is_excused(tmp_path):
    ids, base = list(range(1001, 1041)), _values(1)
    fc = _check(tmp_path, (_sheet("wave 1", [("id", ids), ("baseline_income", base)]),
                           _sheet("wave 2", [("id", ids), ("income_at_entry", list(base))])))
    assert [(m.rule, m.outcome, m.reason) for m in fc.matches] == [("copy", "excused", "same_units")]


def test_text_labels_count_as_units_too(tmp_path):
    units, base = [f"County {i}" for i in range(40)], _values(2)
    fc = _check(tmp_path, (_sheet("2018", [("county", units), ("alpha", base)]),
                           _sheet("2019", [("county", list(units)), ("beta", list(base))])))
    assert [(m.outcome, m.reason) for m in fc.matches] == [("excused", "same_units")]


def test_a_copy_onto_other_units_is_still_flagged(tmp_path):
    base = _values(3)
    fc = _check(tmp_path, (_sheet("2018", [("id", list(range(1001, 1041))), ("burglary", base)]),
                           _sheet("2019", [("id", list(range(2001, 2041))), ("robbery", list(base))])))
    assert [(m.rule, m.outcome) for m in fc.matches] == [("copy", "flagged")]


def test_a_copy_onto_the_same_units_in_other_rows_is_still_flagged(tmp_path):
    ids, base = list(range(1001, 1041)), _values(4)
    fc = _check(tmp_path, (_sheet("2018", [("id", ids), ("burglary", base)]),
                           _sheet("2019", [("id", ids[::-1]), ("robbery", list(base))])))
    assert [(m.rule, m.outcome) for m in fc.matches] == [("copy", "flagged")]


def test_a_copy_in_one_sheet_is_never_excused_by_its_units(tmp_path):
    ids, base = list(range(1001, 1041)), _values(5)
    fc = _check(tmp_path, (_sheet("data", [("id", ids), ("burglary", base), ("robbery", list(base))]),))
    assert [(m.rule, m.outcome) for m in fc.matches] == [("copy", "flagged")]


def test_a_copy_without_a_label_column_is_still_flagged(tmp_path):
    base = _values(6)
    fc = _check(tmp_path, (_sheet("2018", [("burglary", base)]), _sheet("2019", [("robbery", list(base))])))
    assert [(m.rule, m.outcome) for m in fc.matches] == [("copy", "flagged")]


def test_a_shared_whole_number_column_does_not_excuse_a_copy_when_the_ids_differ(tmp_path):
    # the second review : an age column listed in both sheets agreed, and the copy was excused
    rng = random.Random(13)
    age, base = [rng.randint(20, 70) for _ in range(40)], _values(13)
    fc = _check(tmp_path, (_sheet("w1", [("id", list(range(1001, 1041))), ("age", age), ("a", base)]),
                           _sheet("w2", [("id", list(range(2001, 2041))), ("age", list(age)), ("b", list(base))])))
    assert [(m.rule, m.outcome) for m in fc.matches] == [("copy", "flagged")]


def test_a_count_pasted_along_with_the_copy_does_not_excuse_it(tmp_path):
    rng = random.Random(14)
    n, base = [rng.randint(100, 900) for _ in range(40)], _values(14)
    fc = _check(tmp_path, (_sheet("2018", [("agency", [f"A{i}" for i in range(40)]), ("n", n), ("burglary", base)]),
                           _sheet("2019", [("agency", [f"B{i}" for i in range(40)]), ("n", list(n)),
                                           ("robbery", list(base))])))
    assert [(m.rule, m.outcome) for m in fc.matches] == [("copy", "flagged")]


def test_the_same_ids_and_a_shared_age_still_excuse_a_repeated_variable(tmp_path):
    rng = random.Random(15)
    ids, age, base = list(range(1001, 1041)), [rng.randint(20, 70) for _ in range(40)], _values(15)
    fc = _check(tmp_path, (_sheet("w1", [("id", ids), ("age", age), ("baseline_income", base)]),
                           _sheet("w2", [("id", list(ids)), ("age", list(age)), ("income_at_entry", list(base))])))
    assert [(m.outcome, m.reason) for m in fc.matches] == [("excused", "same_units")]


def test_a_copy_lower_down_with_blanks_is_excused_on_the_same_units(tmp_path):
    ids, base = list(range(1001, 1041)), _values(16)
    base[5] = None
    top = [[None, None]] * 3
    s2 = _sheet("w2", [("id", list(ids)), ("income_at_entry", list(base))])
    s2 = {"name": "w2", "rows": [["note", None]] + top + s2["rows"]}
    fc = _check(tmp_path, (_sheet("w1", [("id", ids), ("baseline_income", base)]), s2))
    assert [(m.outcome, m.reason) for m in fc.matches] == [("excused", "same_units")]


# ------------------------------------------------------------------------------------------------ rounded fractions

@pytest.mark.parametrize("k,want", [
    ("0.08333", "whole_number"),     # 1/12, months to years
    ("0.0833", "whole_number"),
    ("0.1429", "whole_number"),      # 1/7, days to weeks
    ("0.04167", "whole_number"),     # 1/24, hours to days
    ("0.00274", "whole_number"),     # 1/365, days to years
    ("0.5556", "simple_fraction"),   # 5/9
    ("1.667", "simple_fraction"),    # 5/3
    ("0.3333", "whole_number"),      # 1/3 is also 1/n, which comes first
    ("0.621", "conversion"),         # three digits count
    ("3.28", "conversion"),
    ("1.61", "conversion"),
    ("0.454", "conversion"),
    ("0.305", "conversion"),
])
def test_a_factor_typed_to_fewer_digits_is_excused(tmp_path, k, want):
    a = [f"{v}" for v in _values(7, places=4, low=10, high=200)]
    b = [f"{(D(v) * D(k)).quantize(D('1e-6'), ROUND_HALF_EVEN)}" for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"alpha": a, "beta": b})).relations
    assert (r.kind, r.excused, r.flagged) == ("multiple", want, False)


def test_the_limits_of_the_lists():
    assert ROUNDED_DIGITS == range(3, 16) and RECIPROCAL_MAX == 400


@pytest.mark.parametrize("k", FACTORS)
def test_no_planted_factor_is_excused(tmp_path, k):
    a = [f"{v}" for v in _values(8)]
    b = [f"{(D(v) * D(k)).quantize(D('1e-3'), ROUND_HALF_EVEN)}" for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"burglary": a, "robbery": b})).relations
    assert (r.kind, r.excused, r.flagged) == ("multiple", None, True)


# ------------------------------------------------------------------------------------------------ rule C4: centring

@pytest.mark.parametrize("rounding", [ROUND_HALF_EVEN, ROUND_HALF_UP])
@pytest.mark.parametrize("places", ["0.1", "0.01", "0.001"])
@pytest.mark.parametrize("how", ["mean", "median", "min", "max", "first", "last"])
def test_a_centre_typed_to_fewer_places_is_excused(tmp_path, how, places, rounding):
    a = _values(9, low=1, high=50, places=4)
    s = sorted(a)
    ref = {"mean": sum(a) / len(a), "median": (s[19] + s[20]) / 2, "min": s[0], "max": s[-1], "first": a[0],
           "last": a[-1]}[how]
    ref = ref.quantize(D(places), rounding)
    b = [v - ref for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"alpha": [str(v) for v in a],
                                                   "beta": [str(v) for v in b]})).relations
    # a centre that rounds to a whole number is an offset, which comes first
    assert (r.kind, r.excused, r.flagged) == ("shift", "offset" if ref == ref.to_integral_value() else "centring",
                                              False)


@pytest.mark.parametrize("c", SHIFTS)
def test_no_planted_shift_is_excused(tmp_path, c):
    a = _values(10, low=1, high=50, places=4)
    b = [v + D(c) for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"burglary": [str(v) for v in a],
                                                   "robbery": [str(v) for v in b]})).relations
    assert (r.kind, r.excused, r.flagged) == ("shift", None, True)


def test_a_shift_far_from_every_rounded_centre_is_not_excused(tmp_path):
    a = _values(11, low=1, high=50, places=4)
    b = [v - D("7.3127") for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"alpha": [str(v) for v in a],
                                                   "beta": [str(v) for v in b]})).relations
    assert (r.kind, r.excused) == ("shift", None)
    assert excuse_shift(r.a, r.b, Fraction("-7.3127"), Fraction("-7.3127")) is None


@pytest.mark.parametrize("ref", ["1.196", "1.197", "32.332", "32.333"])
def test_a_centre_at_a_tie_is_excused_whichever_way_it_was_rounded(tmp_path, ref):
    # a calibration run, seed 51: the smallest value 1.1965 and the last 32.3325 taken off as 1.196
    # and 32.332 (rounded half to even) were flagged
    a = [D("1.1965")] + _values(12, n=38, low=2, high=50, places=4) + [D("32.3325")]  # the first and the last
    b = [v - D(ref) for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"alpha": [str(v) for v in a],
                                                   "beta": [str(v) for v in b]})).relations
    assert (r.kind, r.excused, r.flagged) == ("shift", "centring", False)

"""Rule C1 of task D6: a published conversion or statistical factor rounded to four or more significant digits is an
ordinary multiple, as the exact factor already was."""
import math
import time
from decimal import Decimal
from fractions import Fraction

import pytest

pytest.importorskip("openpyxl")

from data_check.relations import (CONVERSIONS, ROUNDED_CONVERSIONS, ROUNDED_DIGITS, ROUNDED_STATISTICAL,  # noqa: E402
                                  STATISTICAL, excuse_multiple, find_relations, round_sig,
                                  round_sig_even)
from tests.data_check.builders import wells  # noqa: E402
from tests.data_check.tables import read_columns, series_of  # noqa: E402

D = Decimal
F = Fraction


@pytest.mark.parametrize("x, digits, want", [
    (F("2.2046226218487757"), 4, F("2.205")),
    (F("2.2046226218487757"), 5, F("2.2046")),
    (F("2.2046226218487757"), 9, F("2.20462262")),
    (F("0.3937007874015748"), 4, F("0.3937")),
    (F(1, 3), 4, F("0.3333")),
    (F(2, 3), 4, F("0.6667")),
    (F("9.9996"), 4, F(10)),
    (F("0.00012345"), 3, F("0.000123")),
    (F("0.00012355"), 4, F("0.0001236")),   # half goes up
    (F("12345"), 2, F(12000)),
    (F("2.5"), 1, F(3)),
    (F(1), 4, F(1)),
    (F("123.45"), 15, F("123.45")),
])
def test_round_sig_is_exact(x, digits, want):
    got = round_sig(x, digits)
    assert isinstance(got, Fraction)
    assert got == want


@pytest.mark.parametrize("x, digits", [(F(0), 4), (F(-2), 4), (F(2), 0), (F(2), -1), (F(2), True), (F(2), 4.0)])
def test_round_sig_refuses_what_it_cannot_round(x, digits):
    with pytest.raises(ValueError):
        round_sig(x, digits)


def test_the_rounded_lists_hold_every_rounding_of_every_factor_and_its_reciprocal():
    assert tuple(ROUNDED_DIGITS) == tuple(range(3, 16))
    want = {f(x, d) for c in CONVERSIONS for x in (c, 1 / c) for d in range(3, 16) for f in (round_sig, round_sig_even)}
    assert set(ROUNDED_CONVERSIONS) == want
    assert list(ROUNDED_CONVERSIONS) == sorted(want)
    want = {f(x, d) for c in STATISTICAL for x in (c, 1 / c) for d in range(3, 16) for f in (round_sig, round_sig_even)}
    assert set(ROUNDED_STATISTICAL) == want
    assert list(ROUNDED_STATISTICAL) == sorted(want)
    from data_check.relations import RECIPROCAL_MAX, ROUNDED_RECIPROCALS, ROUNDED_SIMPLE, SIMPLE_FRACTIONS
    want = {f(x, d) for c in SIMPLE_FRACTIONS for x in (c, 1 / c) for d in range(3, 16) for f in (round_sig, round_sig_even)}
    assert list(ROUNDED_SIMPLE) == sorted(want)
    want = {f(x, d) for n in range(2, RECIPROCAL_MAX + 1) for x in (F(1, n), F(n)) for d in range(3, 16)
            for f in (round_sig, round_sig_even)}
    assert list(ROUNDED_RECIPROCALS) == sorted(want)


def _pair(tmp_path):
    (tmp_path / "a").mkdir(exist_ok=True)
    (tmp_path / "b").mkdir(exist_ok=True)
    return series_of(tmp_path / "a", ["1.5", "2.25", "3.125"], "a"), series_of(tmp_path / "b", ["7.1", "8.2", "9.3"], "b")


def _excuse(tmp_path, k, half_width=F(1, 10 ** 12)):
    a, b = _pair(tmp_path)
    return excuse_multiple(a, b, F(k) - half_width, F(k) + half_width)


@pytest.mark.parametrize("k, want", [
    ("2.20462262", "conversion"),   # pounds per kilogram, nine digits
    ("2.2046", "conversion"),
    ("2.205", "conversion"),
    ("0.6214", "conversion"),       # miles per kilometre
    ("0.621371192", "conversion"),
    ("3.2808", "conversion"),       # feet per metre
    ("3.28084", "conversion"),
    ("0.3937", "conversion"),       # inches per centimetre
    ("39.37", "conversion"),        # inches per metre: 100 / 2.54, rounded
    ("1.0936", "conversion"),
    ("2.471", "conversion"),        # acres per hectare
    ("0.4047", "conversion"),
    ("35.3147", "conversion"),      # cubic feet per cubic metre
    ("28.35", "conversion"),
    ("3.785", "conversion"),
    ("0.4536", "conversion"),
    ("1.6093", "conversion"),
    ("0.2642", "conversion"),       # gallons per litre
    ("-2.2046", "conversion"),      # the sign does not matter
    ("3.1416", "statistical"),
    ("2.3026", "statistical"),
    ("0.4343", "statistical"),
    ("1.4427", "statistical"),
    ("2.20", "simple_fraction"),    # 11/5 comes first, as before
    ("0.621", "conversion"),        # three digits count since the review 
    ("3.28", "conversion"),
    ("0.305", "conversion"),
    ("2.21", None),
    ("0.3938", None),
    ("0.59", None),
    ("1.2783", None),
    ("0.731", None),
    ("1.37", None),
    ("2.43", None),
    ("3.17", None),
    ("0.283", "conversion"),        # 0.2832 cubic feet: no longer a planted factor
    ("0.293", None),
    ("4.61", None),
    ("1.83", "simple_fraction"),    # 11/6: no longer a planted factor
    ("1.87", None),
    ("0.917", "simple_fraction"),   # 11/12: no longer a planted factor
    ("0.941", None),
    ("6.29", None),
    ("0.4471", None),
    ("1.0921", None),
    ("0.8734", None),
])
def test_rounded_factors(tmp_path, k, want):
    assert _excuse(tmp_path, k) == want


def test_a_rounded_factor_counts_only_when_inside_the_range(tmp_path):
    a, b = _pair(tmp_path)
    r = F("2.2046")
    assert excuse_multiple(a, b, r, r) == "conversion"
    assert excuse_multiple(a, b, r + F(1, 10 ** 9), r + F(2, 10 ** 9)) is None
    assert excuse_multiple(a, b, r - F(2, 10 ** 9), r - F(1, 10 ** 9)) is None


def test_powers_of_ten_apply_to_rounded_conversions_but_not_to_statistical_ones(tmp_path):
    assert _excuse(tmp_path, "0.022046") == "conversion"
    assert _excuse(tmp_path, "2204.6") == "conversion"
    assert _excuse(tmp_path, "31.416") is None
    assert _excuse(tmp_path, "3.1416") == "statistical"


def test_the_order_of_reasons_is_kept(tmp_path):
    # 2.54 is exact: conversion as before; 1.96 is in the short list: statistical as before
    assert _excuse(tmp_path, "2.54") == "conversion"
    assert _excuse(tmp_path, "1.96") == "statistical"
    # 1.41421 is close to the square root of 2 (1.4142136), and to no rounded conversion or statistical factor
    assert _excuse(tmp_path, "1.41421", F(1, 10 ** 5)) == "root"


def test_a_file_converted_with_a_rounded_factor_is_not_flagged(tmp_path):
    a = [f"{v * 100:.4f}" for v in wells(40)]
    b = [f"{D(v) * D('2.2046'):.6f}" for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"weight_one": a, "weight_two": b})).relations
    assert (r.kind, r.excused, r.flagged) == ("multiple", "conversion", False)


def test_the_rule_stays_quick(tmp_path):
    a, b = _pair(tmp_path)
    start = time.perf_counter()
    for i in range(2000):
        k = F(1, 1) + F(i, 7919)
        excuse_multiple(a, b, k - F(1, 10 ** 12), k + F(1, 10 ** 12))
    assert time.perf_counter() - start < 10


# Rule C2 (task D6): when both readings of a pair hold, b = k × a to the rounding of b and a = k × b to the rounding
# of a, the range for k covers both, so the exact factor lies inside it whichever column comes first.

def test_a_converted_column_placed_before_its_source_is_not_flagged(tmp_path):
    a = [f"{v * 100:.4f}" for v in wells(40)]
    b = [f"{(D(v) * D('2.20462262')).quantize(D('1e-6'))}" for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"weight_lb": b, "weight_kg": a})).relations
    assert (r.kind, r.excused, r.flagged) == ("multiple", "conversion", False)
    assert r.low <= 1 / F("2.20462262") <= r.high


def test_a_derived_column_first_divided_by_twelve_is_not_flagged(tmp_path):
    m = [f"{v * 10:.4f}" for v in wells(40)]
    y = [f"{(D(v) / 12).quantize(D('1e-6'))}" for v in m]
    (r,) = find_relations(read_columns(tmp_path, {"sentence_years": y, "sentence_months": m})).relations
    assert r.kind == "multiple" and not r.flagged
    assert r.low <= 12 <= r.high


@pytest.mark.parametrize("first", ["source", "result"])
def test_a_planted_multiple_is_found_with_its_exact_factor_whichever_column_comes_first(tmp_path, first):
    a = [f"{v * 100:.4f}" for v in wells(40)]
    b = [f"{(D(v) * D('0.941')).quantize(D('1e-3'))}" for v in a]
    columns = {"burglary": a, "robbery": b} if first == "source" else {"robbery": b, "burglary": a}
    (r,) = find_relations(read_columns(tmp_path, columns)).relations
    assert (r.kind, r.flagged) == ("multiple", True)
    want = F("0.941") if r.a.heading == "burglary" else 1 / F("0.941")  # the range is for r.b = k × r.a
    assert r.low <= want <= r.high


@pytest.mark.parametrize("seed", [3, 5, 6])
def test_a_planted_multiple_placed_before_its_source_keeps_its_exact_factor(tmp_path, seed):
    # both columns carry three places; read from the multiple, the source's rounding alone gives a range that misses
    # 1/0.941 for these seeds (found by search); with rule C2 the range covers the other reading too
    import random
    rng = random.Random(seed)
    a = sorted(set(D(rng.randrange(100000, 1000000)).scaleb(-3) for _ in range(30)))
    rng.shuffle(a)
    b = [(D("0.941") * v).quantize(D("0.001")) for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"robbery": [str(v) for v in b],
                                                   "burglary": [str(v) for v in a]})).relations
    assert (r.kind, r.flagged) == ("multiple", True)
    want = F("0.941") if r.a.heading == "burglary" else 1 / F("0.941")
    assert r.low <= want <= r.high


def test_a_column_divided_by_a_rounded_factor_is_a_conversion(tmp_path):
    # pounds to kilograms by dividing by 2.2046: k = 1/2.2046 is no rounding of 0.45359237, but 1/k is a rounding
    # of 2.20462262 (rule C1, the reciprocal reading)
    a = [f"{v * 100:.4f}" for v in wells(40)]
    b = [f"{(D(v) / D('2.2046')).quantize(D('1e-6'))}" for v in a]
    (r,) = find_relations(read_columns(tmp_path, {"weight_one": a, "weight_two": b})).relations
    assert (r.kind, r.excused, r.flagged) == ("multiple", "conversion", False)


@pytest.mark.parametrize("x,digits,want", [
    ("2.20462262", 4, "2.205"),   # no tie: the same as round_sig
    ("0.125", 2, "0.12"),         # a tie: to even, where round_sig gives 0.13
    ("0.135", 2, "0.14"),         # a tie whose even neighbour is up
    ("1.375", 3, "1.38"),
    ("32.3325", 5, "32.332"),
    ("1.23", 5, "1.23"),
    ("0.0833333", 3, "0.0833"),
])
def test_round_sig_even(x, digits, want):
    from decimal import ROUND_HALF_EVEN, Context
    assert round_sig_even(F(x), digits) == F(want)
    assert F(Context(prec=digits, rounding=ROUND_HALF_EVEN).create_decimal(D(x))) == F(want)

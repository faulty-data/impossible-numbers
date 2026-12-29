# tests/checks/test_possible_values_data.py
"""Rules A, B and C of design note possible-values on data sets made by a seeded generator.

Each data set is a list of whole-number answers. Its mean, its SDs and its share at or above the scale's
middle are worked out from the answers with fractions and decimals, never with the rules' own arithmetic,
and printed as a table would print them. Printed correctly, none may be flagged; with the SD or the
percentage replaced by a random one, the rules must find some."""
import random
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction

from table_check.checks.binary_sd import check_binary_sd
from table_check.checks.counts import check_counts
from table_check.checks.grim import check_grim
from table_check.model import Role
from table_check.params import Params
from tests.builders import tbl

P = Params()
SETS = 2000
SCALES = ((1, 5), (0, 10))
ROUNDINGS = (ROUND_HALF_UP, ROUND_HALF_EVEN)


def _dec(x: Fraction) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 80
        return Decimal(x.numerator) / Decimal(x.denominator)


def _sqrt(x: Fraction) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 80
        return (Decimal(x.numerator) / Decimal(x.denominator)).sqrt()


def _print(x: Decimal, places: int, rounding: str) -> str:
    with localcontext() as ctx:
        ctx.prec = 80
        return str(x.quantize(Decimal(1).scaleb(-places), rounding=rounding))


def _data_sets():
    rnd = random.Random(20261220)
    for _ in range(SETS):
        lo, hi = rnd.choice(SCALES)
        n = rnd.randint(5, 120)
        answers = [rnd.randint(lo, hi) for _ in range(n)]
        if rnd.random() < 0.5:                       # some sets lean to one end of the scale
            edge = rnd.choice((lo, hi))
            answers = [edge if rnd.random() < 0.6 else a for a in answers]
        yield rnd, lo, hi, answers


def _printed(lo, hi, answers, rounding):
    n = len(answers)
    mean = Fraction(sum(answers), n)
    ss = sum((a - mean) ** 2 for a in answers)
    sample_sd, pop_sd = _sqrt(ss / (n - 1)), _sqrt(ss / n)
    middle = Fraction(lo + hi, 2)
    share = Fraction(100 * sum(1 for a in answers if a >= middle), n)
    return (_print(_dec(mean), 2, rounding), _print(sample_sd, 2, rounding), _print(pop_sd, 2, rounding),
            _print(_dec(share), 1, rounding), str(min(answers)), str(max(answers)), str(n))


def _range_table(mean, sd, mn, mx, n):
    return tbl("descriptive", [("Trust in police", "All", Role.MEAN, mean), ("Trust in police", "All", Role.SD, sd),
                               ("Trust in police", "All", Role.MIN, mn), ("Trust in police", "All", Role.MAX, mx),
                               ("Trust in police", "All", Role.N, n)])


def _share_table(pct, n):
    return tbl("crosstab", [("At or above the middle", "Treatment", Role.PERCENT, pct),
                            ("N", "Treatment", Role.N, n)], percent_base="column", n_scope="all_rows")


def _whole_table(mean, sd, n):
    return tbl("descriptive", [("Trust", "All", Role.MEAN, mean), ("Trust", "All", Role.SD, sd),
                               ("Trust", "All", Role.N, n)], integer_rows={"Trust": 1})


def test_correct_tables_raise_no_flag_and_random_values_raise_some():
    clean_flags = []
    b_flags = c_flags = 0
    tested = {"a": 0, "b": 0, "c": 0}
    for rnd, lo, hi, answers in _data_sets():
        for rounding in ROUNDINGS:
            mean, s_sd, p_sd, pct, mn, mx, n = _printed(lo, hi, answers, rounding)
            for sd in (s_sd, p_sd):
                a = check_binary_sd(_range_table(mean, sd, mn, mx, n), P)
                c = check_grim(_whole_table(mean, sd, n), P)
                clean_flags += a.flags + c.flags
                tested["a"] += a.tested
                tested["c"] += c.tested
            b = check_counts(_share_table(pct, n), P)
            clean_flags += b.flags
            tested["b"] += b.tested
        rand_sd = f"{rnd.randint(0, 100 * (hi - lo)) / 100:.2f}"
        rand_pct = f"{rnd.randint(0, 1000) / 10:.1f}"
        mean, _, _, _, _, _, n = _printed(lo, hi, answers, ROUND_HALF_UP)
        b_flags += len(check_counts(_share_table(rand_pct, n), P).flags)
        c_flags += sum(1 for f in check_grim(_whole_table(mean, rand_sd, n), P).flags
                       if ("Trust", "All", Role.SD) in f.cells)
    assert clean_flags == []
    assert min(tested.values()) > 0
    assert b_flags >= 1 and c_flags >= 1

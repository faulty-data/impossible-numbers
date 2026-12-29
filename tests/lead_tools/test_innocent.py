"""Step C: made-up rows that fail until one named reading is applied. No real paper, DOI or person."""
import math
import random
from collections import Counter

import pytest

from lead_tools import dists, innocent
from lead_tools.innocent import (ADJUSTED, CHANGE, CHI_SQUARE, CONSISTENT, FEWER_GROUPS, NONE_FOUND, NOTHING_STANDS,
                                 ONE_SIDED, claim_result, lead_result, try_readings)
from lead_tools.rules import RULES, check
from tests.lead_tools.builders import crude_claim, lead
from tests.lead_tools.test_rules import FAIL, ROWS, SEEDS, Z95, Row, _whole_row, claim, paper_of, rows, spread


def two(z):
    return 2 * dists.normal_sf(abs(z))


def _interval(rng, centre, half, p, d=3, label="OR"):
    return Row(rng).add("low", math.exp(centre - half), d, label).add("high", math.exp(centre + half), d, "to").add(
        "p", p, 4, "p =").done()


def _digit(name):
    return f"one more digit of rounding on {name}"


# ---------------------------------------------------------------- ratio and its interval

def ratio_99(rng):
    se, z = rng.uniform(0.1, 0.5), rng.uniform(2.35, 2.55)
    return _interval(rng, z * se, 2.575829 * se, two(z))


def ratio_90(rng):
    se = rng.uniform(0.1, 0.3)
    return _interval(rng, 3.5 * se, Z95 * se, rng.uniform(0.055, 0.095))


def ratio_one_sided(rng):
    se = rng.uniform(0.1, 0.5)
    return _interval(rng, rng.uniform(0, 1.1) * se, Z95 * se, rng.uniform(0.028, 0.045))


def ratio_adjusted_interval(rng):
    m, se = rng.randint(6, 20), rng.uniform(0.1, 0.4)
    crit = dists.normal_isf(0.025 / m)
    z = rng.uniform(0.93, 0.98) * crit
    return _interval(rng, z * se, crit * se, two(z))


def ratio_adjusted_p(rng):
    m, z, se = rng.randint(5, 20), rng.uniform(2.6, 3.2), rng.uniform(0.1, 0.3)
    return _interval(rng, z * se, Z95 * se, min(1, m * two(z)))


def ratio_difference(rng):
    se = rng.uniform(0.5, 2)
    z = rng.uniform(2.3, 3.5)
    row = Row(rng).add("low", (z - Z95) * se, 3, "change").add("high", (z + Z95) * se, 3, "to")
    return row.add("p", two(z), 4, "p =").done()


def ratio_percent(rng):
    se, z = rng.uniform(0.05, 0.3), rng.uniform(-1.2, 1.2)
    row = Row(rng).add("low", 100 * math.exp((z - Z95) * se), 1, "relative to control")
    return row.add("high", 100 * math.exp((z + Z95) * se), 1, "to").add("p", two(z), 3, "p =").done()


def ratio_digit(rng):
    return (Row(rng).add("low", rng.uniform(1.03, 1.07), 2, "OR").add("high", rng.uniform(4, 9), 2, "to")
            .add("p", rng.uniform(0.25, 0.9), 3, "p =").done())


# ---------------------------------------------------------------- estimate and its interval

def _outside(rng, estimate, low, high, d=3):
    return Row(rng).add("estimate", estimate, d, "est").add("low", low, d, "CI").add("high", high, d, "to").done()


def estimate_log(rng):
    b, se = rng.gauss(0, 1), rng.uniform(0.05, 0.3)
    return _outside(rng, b, math.exp(b - 2 * se), math.exp(b + 2 * se))


def estimate_opposite(rng):
    b, se = rng.uniform(0.3, 1.5), rng.uniform(0.02, 0.15)
    if rng.random() < 0.5:
        return _outside(rng, -b, b - 2 * se, b + 2 * se)
    return _outside(rng, math.exp(-b), math.exp(b - 2 * se), math.exp(b + 2 * se))


def estimate_percent(rng):
    b = rng.uniform(0.1, 0.9)
    return _outside(rng, b, 100 * (b - 0.05), 100 * (b + 0.05))


def estimate_swapped(rng):
    b, se = rng.uniform(-1, 2), rng.uniform(0.05, 0.5)
    low, high = b - 2 * se, b + 2 * se
    if rng.random() < 0.5:
        low, b, high = map(math.exp, (low, b, high))
    return _outside(rng, low, b, high) if rng.random() < 0.5 else _outside(rng, high, low, b)


def estimate_digit(rng):
    low = rng.uniform(0.5, 3)
    return _outside(rng, low - rng.uniform(0.045, 0.09), low, low + rng.uniform(1, 2), 2)


# ---------------------------------------------------------------- t and F against p

def _t_row(rng, t, df, p, d=3):
    return Row(rng).add("t", t, d, "t").whole("df", df).add("p", p, 4, "p =").done()


def t_welch(rng):
    t = rng.uniform(2.5, 6)
    return _t_row(rng, t, rng.randint(40, 200), dists.t_two_tailed(t, rng.uniform(2, 5)))


def t_is_z(rng):
    t = rng.uniform(2, 3.3)
    return _t_row(rng, t, rng.randint(2, 5), two(t))


def t_is_f(rng):
    t, df = rng.uniform(1.8, 3), rng.randint(20, 200)
    return _t_row(rng, t * t, df, dists.t_two_tailed(t, df))


def t_adjusted(rng):
    t, df = rng.uniform(2, 4.5), rng.randint(20, 200)
    return _t_row(rng, t, df, min(1, rng.randint(3, 20) * dists.t_two_tailed(t, df)))


def t_digit(rng):
    df, t = rng.randint(20, 200), rng.uniform(1.5, 3)
    return _t_row(rng, t + rng.uniform(0.045, 0.08), df, dists.t_two_tailed(t, df), 2)


def _f_row(rng, f, df1, df2, p, d=3):
    return Row(rng).add("f", f, d, "F").whole("df1", df1, "df").whole("df2", df2, "and").add("p", p, 4, "p =").done()


def f_swapped(rng):
    f, df1, df2 = rng.uniform(2, 4), rng.randint(2, 6), rng.randint(20, 200)
    return _f_row(rng, f, df2, df1, dists.f_sf(f, df1, df2))


def f_other_df(rng):
    t, df1, df2 = rng.uniform(1.6, 3.2), rng.randint(3, 8), rng.randint(20, 200)
    return _f_row(rng, t * t, df1, df2, dists.t_two_tailed(t, df2))


def f_is_t(rng):
    t, df2 = rng.uniform(1.8, 4), rng.randint(20, 200)
    return _f_row(rng, t, 1, df2, dists.t_two_tailed(t, df2))


def f_one_sided(rng):
    f, df2 = rng.uniform(1, 9), rng.randint(20, 200)
    return _f_row(rng, f, 1, df2, dists.f_sf(f, 1, df2) / 2)


def f_sphericity(rng):
    f, df1, df2, e = rng.uniform(3, 8), rng.randint(3, 6), rng.randint(20, 200), rng.uniform(0.4, 0.7)
    return _f_row(rng, f, df1, df2, dists.f_sf(f, df1 * e, df2 * e))


def f_adjusted(rng):
    f, df1, df2 = rng.uniform(3, 8), rng.randint(1, 6), rng.randint(20, 200)
    return _f_row(rng, f, df1, df2, min(1, rng.randint(2, 20) * dists.f_sf(f, df1, df2)))


def f_chi_square(rng):
    x, df = rng.uniform(3, 9), rng.randint(1, 4)
    return _f_row(rng, x, rng.randint(2, 6), rng.randint(20, 200), dists.chi2_sf(x, df))


def f_digit(rng):
    f, df1, df2 = rng.uniform(2, 5), rng.randint(1, 6), rng.randint(20, 200)
    return _f_row(rng, f + rng.uniform(0.05, 0.08), df1, df2, dists.f_sf(f, df1, df2), 2)


# ---------------------------------------------------------------- regression rows

def _model(rng, **changes):
    b, se = rng.choice((-1, 1)) * rng.uniform(0.4, 0.95), rng.uniform(0.1, 0.35)
    m = {"b": b, "se": se, "wald": (b / se) ** 2, "p": two(b / se), "or_": math.exp(b),
         "low": math.exp(b - Z95 * se), "high": math.exp(b + Z95 * se)}
    return m, b, se


def _model_row(rng, m, d=3):
    row = Row(rng)
    for name, label in (("b", "B"), ("se", "SE"), ("wald", "Wald"), ("or_", "OR"), ("low", "CI"), ("high", "to")):
        if m.get(name) is not None:
            row.add(name, m[name], d, label)
    if m.get("p") is not None:
        row.add("p", m["p"], 4, "p =")
    return row.done()


def c_standardised(rng):
    m, b, se = _model(rng)
    m["b"] = b * rng.uniform(0.2, 0.7)
    return _model_row(rng, m)


def c_log10(rng):
    m, b, se = _model(rng)
    m.update(or_=10 ** b, low=10 ** (b - Z95 * se), high=10 ** (b + Z95 * se))
    return _model_row(rng, m)


def c_shifted(rng):
    m, b, se = _model(rng)
    if b > 0:
        m, b = {**m, "or_": math.exp(-b), "low": math.exp(-b - Z95 * se), "high": math.exp(-b + Z95 * se)}, -b
    return _model_row(rng, {"b": m["se"], "se": m["wald"], "wald": m["p"], "p": m["or_"], "or_": m["low"],
                            "low": m["high"]})


def c_opposite(rng):
    m, b, se = _model(rng)
    m.update(or_=math.exp(-b), low=math.exp(-b - Z95 * se), high=math.exp(-b + Z95 * se))
    return _model_row(rng, m)


def c_step(rng):
    m, b, se = _model(rng)
    k = rng.choice((5, 10))
    m.update(b=b / k, se=se / k)
    return _model_row(rng, m, 4)


def c_se_of_or(rng):
    m, b, se = _model(rng)
    m["se"] = se * math.exp(b)
    return _model_row(rng, m)


def c_t_statistic(rng):
    m, b, se = _model(rng)
    t = b / se
    m.update(wald=t, p=dists.t_two_tailed(t, rng.randint(2, 6)))
    return _model_row(rng, m)


def c_more_df(rng):
    m, b, se = _model(rng)
    m["p"] = dists.chi2_sf(m["wald"], rng.randint(2, 5))
    return _model_row(rng, m)


def c_adjusted(rng):
    m, b, se = _model(rng)
    m["p"] = min(1, rng.randint(2, 20) * m["p"])
    return _model_row(rng, m)


def c_other_direction(rng):
    m, b, se = _model(rng)
    m["p"] = 1 - m["p"] / 2
    return _model_row(rng, m)


def c_digit(rng):
    m, b, se = _model(rng)
    m["b"] = b + rng.choice((-1, 1)) * rng.uniform(0.0045, 0.007)
    return _model_row(rng, m)


# ---------------------------------------------------------------- SDs

def total_parts_se(rng):
    n = rng.randint(16, 400)
    parts = [rng.uniform(1, 9) for _ in range(rng.randint(2, 6))]
    row = Row(rng).whole("n", n, "n =").add("total_sd", sum(parts) * rng.uniform(0.6, 0.95), 2, "total ±")
    for i, x in enumerate(parts, 1):
        row.add(f"part_sd_{i}", x / math.sqrt(n), 2, "part ±")
    return row.done()


def total_digit(rng):
    parts = [rng.uniform(1, 9) for _ in range(2)]
    row = Row(rng).whole("n", 40, "n =").add("total_sd", sum(parts) + rng.uniform(0.055, 0.09), 2, "total ±")
    for i, x in enumerate(parts, 1):
        row.add(f"part_sd_{i}", x, 2, "part ±")
    return row.done()


def _sample(rng, n, high):
    middle = rng.uniform(0.3, high - 0.3)
    return [min(high, max(0, round(rng.gauss(middle, high / 5 + 0.3)))) for _ in range(n)]


def whole_se(rng):
    n, high = rng.randint(20, 150), rng.randint(2, 6)
    m, sd = spread(_sample(rng, n, high), 1)
    return _whole_row(rng, m, sd / math.sqrt(n), n, 0, high, 3)


def whole_half_interval(rng):
    n, high = rng.randint(20, 150), rng.randint(2, 6)
    m, sd = spread(_sample(rng, n, high), 1)
    return _whole_row(rng, m, sd / math.sqrt(n) * dists.t_isf(0.025, n - 1), n, 0, high, 3)


def whole_wider(rng):
    n, high = rng.randint(20, 150), rng.randint(2, 5)
    m, sd = spread([rng.choice((0, 0, 3 * high)) for _ in range(n)], 1)
    inputs, quotes = _whole_row(rng, m, sd, n, 0, high, 2)
    return inputs, [quotes[0] + f"; possible range 0-{3 * high}"]


def whole_halves(rng):
    n, high = rng.randint(5, 40), rng.randint(2, 6)
    base = rng.randint(0, high - 1)
    m, sd = spread([base + rng.choice((0.5, 0.5, 0.5, 1)) for _ in range(n)], 1)
    return _whole_row(rng, m, sd, n, 0, high, 3)


def whole_fewer(rng):
    n, high = rng.randint(6, 14), rng.randint(1, 3)
    m, sd = spread([rng.randint(0, high) for _ in range(rng.randint(math.ceil(n / 2), n - 1))], 1)
    return _whole_row(rng, m, sd, n, 0, high, 3)


def whole_digit(rng):
    n, high = rng.randint(30, 150), rng.randint(2, 6)
    top = rng.randint(3, n - 3)                             # so many at the top of the scale, the rest at 0
    m, sd = spread([high] * top + [0] * (n - top), 1)
    return _whole_row(rng, m, sd + rng.uniform(0.045, 0.08), n, 0, high, 2)


# ---------------------------------------------------------------- a crude ratio and the counts of its row

def _counts(rng, low=5, high=500):
    return [rng.randint(low, high) for _ in range(4)]


def _odds(a, b, c, d):
    return a * d / (b * c)


def _risk(a, b, c, d):
    return a * (c + d) / (c * (a + b))


def _counts_row(rng, counts, x, d=3):
    inputs, quotes = Row(rng).add("estimate", x, d, "").done()
    return crude_claim(counts, quotes[0].split()[1])[:2]


def counts_coding(rng):
    a, b, c, d = counts = _counts(rng)
    return _counts_row(rng, counts, rng.choice((_odds, _risk))(*rng.choice(((c, d, a, b), (b, a, d, c), (d, c, b, a)))))


def counts_exchanged(rng):
    a, b, c, d = counts = _counts(rng)
    return _counts_row(rng, counts, _risk(*rng.choice(((a, c, b, d), (b, d, a, c), (c, a, d, b)))))


def counts_half(rng):
    counts = _counts(rng, 2, 40)
    return _counts_row(rng, counts, rng.choice((_odds, _risk))(*(x + 0.5 for x in counts)))


def counts_conditional(rng):
    a, b, c, d = counts = _counts(rng, 2, 25)
    low, high = 1e-6, 1e6
    for _ in range(60):
        mid = math.sqrt(low * high)
        low, high = (mid, high) if dists.two_by_two_given_margins(a, b, c, d, mid)[0] < a else (low, mid)
    return _counts_row(rng, counts, low)


def counts_totals(rng):
    a, b, c, d = _counts(rng)
    return _counts_row(rng, (a, a + b, c, c + d), rng.choice((_odds, _risk))(a, b, c, d))


def counts_percentages(rng):
    p, q = rng.uniform(5, 95), rng.uniform(5, 95)
    counts = round(p), round(100 - p), round(q), round(100 - q)
    return _counts_row(rng, counts, rng.choice((_odds, _risk))(p, 100 - p, q, 100 - q))


def counts_rounded(rng):
    """The two shares, or the logarithm of the ratio, rounded before the ratio was worked out."""
    a, b, c, d = counts = _counts(rng, 60)
    if rng.random() < 0.3:
        return _counts_row(rng, counts, math.exp(round(math.log(rng.choice((_odds, _risk))(a, b, c, d)), 2)))
    decimals = rng.choice((0, 1))
    p, q = round(100 * a / (a + b), decimals), round(100 * c / (c + d), decimals)
    return _counts_row(rng, counts, rng.choice((_odds, _risk))(p, 100 - p, q, 100 - q))


def counts_misprint(rng):
    a, b, c, d = _counts(rng, 100, 899)
    return _counts_row(rng, (a + 100, b, c, d), rng.choice((_odds, _risk))(a, b, c, d))


def counts_digit(rng):
    a, b, c, d = counts = _counts(rng, 100, 899)
    return _counts_row(rng, counts, _odds(a, b, c, d) + rng.choice((-1, 1)) * rng.uniform(0.002, 0.008))


MAKERS = {
    "ratio-interval-p": [
        (ratio_99, "the interval is at 99%"), (ratio_90, "the interval is at 90%"), (ratio_one_sided, ONE_SIDED),
        (ratio_adjusted_interval, "the interval is adjusted for several comparisons and the p is not"),
        (ratio_adjusted_p, ADJUSTED),
        (ratio_difference, "the interval is of a difference or a percentage, with no effect at 0 or 100"),
        (ratio_percent, "the interval is of a difference or a percentage, with no effect at 0 or 100"),
        (ratio_digit, _digit("low"))],
    "estimate-outside-interval": [
        (estimate_log, "the interval is of the log estimate, or the estimate is the log"),
        (estimate_opposite, "the estimate and the interval are for opposite directions"),
        (estimate_percent, "the estimate and the interval differ by a factor of 100 (a share and a percentage)"),
        (estimate_swapped, "the estimate and one limit swapped places"), (estimate_digit, _digit("estimate"))],
    "t-against-p": [
        (t_welch, "a smaller df (Welch)"), (t_is_z, "the statistic is a z"),
        (t_is_z, "the statistic is the z of a Mann-Whitney test"),
        (t_is_f, "the statistic is an F on 1 and df, or t squared"), (t_adjusted, ADJUSTED), (t_digit, _digit("t"))],
    "f-against-p": [
        (f_swapped, "df1 and df2 swapped"), (f_other_df, "F is t squared with the other df"),
        (f_is_t, "the statistic is a t, not its square"), (f_one_sided, ONE_SIDED),
        (f_sphericity, "the p is corrected for lack of sphericity"), (f_adjusted, ADJUSTED), (f_chi_square, CHI_SQUARE),
        (f_digit, _digit("f"))],
    "coefficient-se-wald-or": [
        (c_standardised, "the coefficient column holds standardised betas"),
        (c_log10, "a base-10 logarithm in place of the natural one"),
        (c_shifted, "columns shifted by one place"), (c_opposite, "the odds ratio is for the opposite direction"),
        (c_step, "the odds ratio is for another step of the variable"),
        (c_se_of_or, "the standard error is of the odds ratio, not of its logarithm"),
        (c_t_statistic, "the Wald statistic is a t with few degrees of freedom"),
        (c_more_df, "the Wald statistic is on 2 to 5 degrees of freedom"), (c_adjusted, ADJUSTED),
        (c_other_direction, "the p is one-sided in the other direction"), (c_digit, _digit("b"))],
    "sd-of-total-against-parts": [
        (total_parts_se, "the parts' ± values are standard errors"), (total_digit, _digit("total_sd"))],
    "whole-number-mean-sd": [
        (whole_se, "the ± value is a standard error"), (whole_half_interval, "the ± value is half of a 95% interval"),
        (whole_wider, "the scores run over a wider stated range"), (whole_halves, "the scores can fall on halves"),
        (whole_fewer, "n is smaller (missing answers)"), (whole_digit, _digit("sd"))],
    "ratio-against-counts": [
        (counts_coding, innocent.OTHER_CODING), (counts_exchanged, innocent.EXCHANGED),
        (counts_half, innocent.HALF_ADDED), (counts_conditional, innocent.SMALL_SAMPLE),
        (counts_totals, innocent.GROUP_TOTALS), (counts_percentages, innocent.WHOLE_PERCENT), (counts_rounded, innocent.ROUNDED_STEPS),
        (counts_misprint, innocent.MISPRINT), (counts_digit, _digit("estimate"))],
}


def standing_rows(rule, count=ROWS):
    """`count` rows a seed that step B calls "stands", the makers in turn. One that rounding lets fit is remade."""
    for seed in SEEDS:
        rng = random.Random(seed)
        for i in range(count):
            make, name = MAKERS[rule][i % len(MAKERS[rule])]
            for _ in range(400):
                inputs, quotes = make(rng)
                inputs = {k.rstrip("_"): v for k, v in inputs.items()}
                if check(rule, inputs, quotes, paper_of(rule, quotes)).answer == "stands":
                    break
            else:
                pytest.fail(f"{make.__name__} makes no row that stands")
            yield name, inputs, quotes


def readings_tally(rule):
    found, missed = Counter(), []
    for name, inputs, quotes in standing_rows(rule):
        fitting = {r.name for r in try_readings(rule, inputs, quotes, paper_of(rule, quotes)) if r.fits}
        if name in fitting:
            found[name] += 1
        else:
            missed.append((name, quotes))
    return found, missed


@pytest.mark.parametrize("rule", RULES)
def test_the_named_reading_is_found(rule):
    found, missed = readings_tally(rule)
    assert not missed, missed[:3]
    assert sum(found.values()) == ROWS * len(SEEDS) and set(found) == {name for _, name in MAKERS[rule]}


@pytest.mark.parametrize("rule", RULES)
def test_a_consistent_reading_blocks_and_one_that_needs_a_change_does_not(rule):
    only_consistent = only_change = 0
    for i, (name, inputs, quotes) in enumerate(standing_rows(rule, 60)):
        if rule == "sd-of-total-against-parts" and i % 2:
            quotes = [quotes[0] + "; values are mean ± SD"]
        xml = paper_of(rule, quotes)
        kinds = {r.name: r.kind for r in try_readings(rule, inputs, quotes, xml) if r.fits}
        got = claim_result({"rule": rule, "inputs": inputs, "quotes": quotes}, xml)
        assert name in got["blocking"] + got["would_fit_if"]
        assert set(got["blocking"]) == {n for n, kind in kinds.items() if kind == CONSISTENT}
        if set(kinds.values()) == {CONSISTENT}:
            only_consistent += 1
            assert got["answer"] == "blocked" and got["would_fit_if"] == []
        elif set(kinds.values()) == {CHANGE}:
            only_change += 1
            assert got["answer"] == "clean" and got["blocking"] == [] and name in got["would_fit_if"]
        else:
            assert got["answer"] == "blocked"
    assert only_consistent and only_change


def nothing_found(rule, count=100):
    """How many rows built to fail outright have no reading that fits."""
    return sum(not any(r.fits for r in try_readings(rule, *row, paper_of(rule, row[1]))) for row in rows(FAIL[rule], count))


@pytest.mark.parametrize("rule", RULES)
def test_some_rows_built_to_fail_have_no_reading(rule):
    if rule == "sd-of-total-against-parts":                 # those rows carry an n: SE for SD nearly always fits them
        inputs, quotes = claim("n = 4; ± 55.0; ± 2.0; ± 3.0", n=4, total_sd=55.0, part_sd_1=2.0, part_sd_2=3.0)
        assert not any(r.fits for r in try_readings(rule, inputs, quotes))
    else:
        assert nothing_found(rule) > 0


# ---------------------------------------------------------------- by hand

def _named(readings, name):
    return next(r for r in readings if r.name == name)


def test_nothing_is_tried_on_a_claim_that_does_not_stand():
    assert try_readings("t-against-p", *claim("t(58) = 2.50, p = .015", t=2.5, df=58, p=0.015)) == []
    assert try_readings("t-against-p", {}, []) == [] and try_readings("no-such-rule", {}, []) == []


def test_untried_readings_are_listed_and_do_not_block():
    inputs, quotes = claim("OR 0.84 to 1.69, p = .0001", low=0.84, high=1.69, p=0.0001)
    readings = try_readings("ratio-interval-p", inputs, quotes)
    other = _named(readings, innocent.OTHER_TEST)
    assert (other.tried, other.fits) == (False, None) and "not tried" in other.note
    assert not any(r.fits for r in readings)
    got = claim_result({"rule": "ratio-interval-p", "inputs": inputs, "quotes": quotes})
    assert got["answer"] == "clean" and innocent.OTHER_TEST in got["not_tried_by_code"]


def test_a_ratio_named_in_the_quotes_rules_out_a_difference():
    name = "the interval is of a difference or a percentage, with no effect at 0 or 100"
    values = dict(low=0.84, high=1.69, p=0.0001)
    assert _named(try_readings("ratio-interval-p", *claim("0.84 to 1.69, p = .0001", **values)), name).fits
    assert not _named(try_readings("ratio-interval-p", *claim("HR 0.84 to 1.69, p = .0001", **values)), name).fits
    # An estimate at the geometric centre and not at the plain one also rules it out.
    inputs, quotes = claim("1.19 (0.84 to 1.69), p = .0001", ratio=1.19, **values)
    assert not _named(try_readings("ratio-interval-p", inputs, quotes), name).fits


def test_parts_without_a_group_size_cannot_be_cleared_of_the_standard_error_reading():
    inputs, quotes = claim("± 9.5; ± 2.1; ± 3.0", total_sd=9.5, part_sd_1=2.1, part_sd_2=3.0)
    got = _named(try_readings("sd-of-total-against-parts", inputs, quotes), "the parts' ± values are standard errors")
    assert got.fits and "4 or more" in got.note


def test_unstandardised_in_the_quotes_rules_out_standardised_betas():
    name = "the coefficient column holds standardised betas"
    values = dict(b=0.5, se=0.2, or_=3.9)
    row = "0.500, SE 0.200, OR 3.900"
    assert _named(try_readings("coefficient-se-wald-or", *claim(f"B {row}", **values)), name).fits
    assert not _named(try_readings("coefficient-se-wald-or", *claim(f"Unstandardized B {row}", **values)), name).fits


def _claim(quote, rule, **values):
    inputs, quotes = claim(quote, **values)
    return {"rule": rule, "inputs": inputs, "quotes": quotes}


FITS_B = _claim("t(58) = 2.50, p = .015", "t-against-p", t=2.5, df=58, p=0.015)
NO_READING = _claim("n = 60, scores 0 to 3, 1.84 (0.005)", "whole-number-mean-sd", mean=1.84, sd=0.005, n=60,
                    low_score=0, high_score=3)
ONE_READING = _claim("t(58) = 2.50, p = .15", "t-against-p", t=2.5, df=58, p=0.15)


def test_lead_result():
    assert lead_result(lead(claims=[NO_READING])) == "none found for 1 of 1 standing claims; blocked: 0"
    assert lead_result(lead(claims=[NO_READING, FITS_B])) == "none found for 1 of 1 standing claims; blocked: 0"
    got = lead_result(lead(claims=[ONE_READING, NO_READING, FITS_B, NO_READING]))
    assert got == "none found for 2 of 3 standing claims; blocked: 1"
    got = lead_result(lead(claims=[ONE_READING, FITS_B, ONE_READING]))
    assert got.startswith("found: ") and got.count("a smaller df (Welch)") == 1


def test_claim_result_of_a_claim_that_does_not_stand():
    nothing = {"answer": "not tried", "blocking": [], "would_fit_if": [], "not_tried_by_code": []}
    for bad in (FITS_B, None, 3, {}, {"rule": []}, {"rule": "t-against-p", "inputs": [], "quotes": None}):
        assert claim_result(bad) == nothing


def test_a_lead_with_no_standing_claim_does_not_read_as_none_found():
    for claims in ([FITS_B], [], None, [3], [{}]):
        assert lead_result(lead(claims=claims)) == NOTHING_STANDS
    assert not NOTHING_STANDS.startswith(NONE_FOUND)
    assert lead_result(None) == NOTHING_STANDS


# ---------------------------------------------------------------- the class of a reading is decided from the quotes

R, T, F = "ratio-interval-p", "t-against-p", "f-against-p"
RATIO = dict(low=0.82, high=1.71, p=0.038)
TOTAL = dict(n=60, total_sd=9.5, part_sd_1=2.1, part_sd_2=3.0)
SCORES = dict(mean=1.84, sd=0.05, n=60, low_score=0, high_score=3)
STEP = dict(b=0.05, se=0.01, or_=1.65)
IS_99, INTERVAL_ADJUSTED = "the interval is at 99%", "the interval is adjusted for several comparisons and the p is not"
PARTS_SE, IS_SE = "the parts' ± values are standard errors", "the ± value is a standard error"
T_IS_F, F_IS_T = "the statistic is an F on 1 and df, or t squared", "the statistic is a t, not its square"
OTHER_STEP = "the odds ratio is for another step of the variable"
SPHERICITY = "the p is corrected for lack of sphericity"
T_ROW, F_ROW = dict(t=4.0, df=58, p=0.05), dict(f=5.99, df1=3, df2=60, p=0.05)


@pytest.mark.parametrize("rule,values,name,row,kind", [
    (R, RATIO, IS_99, "OR 0.82 to 1.71, p .038", CONSISTENT),
    (R, RATIO, IS_99, "OR (95% CI) 0.82 to 1.71, p .038", CHANGE),
    (R, RATIO, ONE_SIDED, "OR 0.82 to 1.71, p .038", CONSISTENT),
    (R, RATIO, ONE_SIDED, "OR 0.82 to 1.71, two-sided p .038", CHANGE),
    (R, RATIO, ONE_SIDED, "OR 0.82 to 1.71, Sig. (2-tailed) .038", CHANGE),
    (R, RATIO, ONE_SIDED, "OR 0.82 to 1.71, one- or two-sided p .038; one-sided where marked", CONSISTENT),
    (R, RATIO, INTERVAL_ADJUSTED, "OR 0.82 to 1.71, p .038", CHANGE),
    (R, RATIO, INTERVAL_ADJUSTED, "Unadjusted OR 0.82 to 1.71, p .038", CHANGE),
    (R, RATIO, INTERVAL_ADJUSTED, "Adjusted OR 0.82 to 1.71, p .038", CHANGE),            # adjusted for covariates
    (T, T_ROW, T_IS_F, "4.00 58 .05", CONSISTENT),
    (T, T_ROW, T_IS_F, "t(58) = 4.00, p .05", CHANGE),
    (T, T_ROW, T_IS_F, "t value or F value 4.00, df 58, p .05", CONSISTENT),
    (F, F_ROW, CHI_SQUARE, "5.99 3 60 .05", CONSISTENT),
    (F, F_ROW, CHI_SQUARE, "F(3, 60) = 5.99, p .05", CHANGE),
    (F, F_ROW, CHI_SQUARE, "F value or χ² 5.99, 3, 60, p .05", CONSISTENT),
    (F, dict(f=3.0, df1=1, df2=60, p=0.004), F_IS_T, "3.00 1 60 .004", CONSISTENT),
    (F, dict(f=3.0, df1=1, df2=60, p=0.004), F_IS_T, "F(1,60) = 3.00, p .004", CHANGE),
    (F, dict(f=3.0, df1=60, df2=3, p=0.037), "df1 and df2 swapped", "3.00 60 3 .037", CONSISTENT),
    (F, dict(f=3.0, df1=60, df2=3, p=0.037), "df1 and df2 swapped", "F(60,3) = 3.00, p .037", CHANGE),
    (F, dict(f=3.1, df1=3, df2=60, p=0.06), SPHERICITY, "3.10 3 60 .06", CONSISTENT),
    (F, dict(f=3.0, n_1=20, n_2=21, n_3=22, n_4=23, p=0.06), SPHERICITY, "3.00 n = 20, 21, 22 and 23, .06", CHANGE),
    ("sd-of-total-against-parts", TOTAL, PARTS_SE, "n 60; ± 9.5; ± 2.1; ± 3.0", CONSISTENT),
    ("sd-of-total-against-parts", TOTAL, PARTS_SE, "n 60; M±SD ± 9.5; ± 2.1; ± 3.0", CHANGE),
    ("sd-of-total-against-parts", TOTAL, PARTS_SE, "n 60; SD or SE ± 9.5; ± 2.1; ± 3.0", CONSISTENT),
    ("whole-number-mean-sd", SCORES, IS_SE, "n = 60, scores 0 to 3, 1.84 ± 0.05", CONSISTENT),
    ("whole-number-mean-sd", SCORES, IS_SE, "n = 60, scores 0 to 3, mean 1.84, standard deviation 0.05", CHANGE),
    ("coefficient-se-wald-or", STEP, OTHER_STEP, "B 0.05 SE 0.01 OR 1.65", CHANGE),
    ("coefficient-se-wald-or", STEP, OTHER_STEP, "Age, per 10 years: B 0.05 SE 0.01 OR 1.65", CONSISTENT),
])
def test_the_quotes_decide_the_class(rule, values, name, row, kind):
    inputs, quotes = claim(row, **values)
    got = _named(try_readings(rule, inputs, quotes), name)
    assert got.fits and got.kind == kind
    result = claim_result({"rule": rule, "inputs": inputs, "quotes": quotes})
    assert name in result["blocking" if kind == CONSISTENT else "would_fit_if"]


def test_a_printed_level_turns_a_blocked_claim_into_a_clean_one():
    values = dict(low=0.88, high=1.77, p=0.015)
    bare, headed = (_claim(q, R, **values) for q in ("OR 0.88 to 1.77, p .015", "OR (95% CI) 0.88 to 1.77, p .015"))
    assert claim_result(bare)["answer"] == "blocked" and claim_result(bare)["blocking"] == [IS_99]
    assert claim_result(headed)["answer"] == "clean" and IS_99 in claim_result(headed)["would_fit_if"]


def test_the_standard_error_reading_uses_the_group_size():
    # The parts add up to 5.1: as standard errors of 9 people, to 15.3; of 4 people, to 10.2.
    for n, total, fits in ((9, 14.0, True), (4, 14.0, False)):
        inputs, quotes = claim(f"n = {n}; ± {total}; ± 2.1; ± 3.0", n=n, total_sd=total, part_sd_1=2.1, part_sd_2=3.0)
        got = _named(try_readings("sd-of-total-against-parts", inputs, quotes), PARTS_SE)
        assert got.fits is fits and f"n = {n}," in got.note


def _sizes_row(rng, f, sizes, p):
    row = Row(rng).add("f", f, 3, "statistic")
    for i, n in enumerate(sizes, 1):
        row.whole(f"n_{i}", n, "n =")
    return row.add("p", p, 3, "p =").done()


@pytest.mark.parametrize("name", [CHI_SQUARE, FEWER_GROUPS])
def test_honest_rows_under_group_sizes_that_are_not_a_one_way_f_of_them_all_are_blocked(name):
    stood = 0
    for seed in SEEDS:
        rng = random.Random(seed)
        for _ in range(100):
            sizes = [rng.randint(8, 60) for _ in range(rng.randint(3, 6))]
            x = rng.uniform(1, 9)
            if name == CHI_SQUARE:
                p = dists.chi2_sf(x, rng.randint(1, 10))
            else:
                some = rng.sample(sizes, rng.randint(2, len(sizes) - 1))
                p = dists.f_sf(x, len(some) - 1, sum(some) - len(some) - rng.randint(0, 5))
            inputs, quotes = _sizes_row(rng, x, sizes, p)
            got = claim_result({"rule": F, "inputs": inputs, "quotes": quotes})
            assert got["answer"] != "clean", quotes
            if got["answer"] == "blocked":
                assert name in got["blocking"]
                stood += 1
    assert stood > 50


def test_every_reading_has_a_class_and_a_reason():
    names = {n for n in innocent._CLASSES if n not in (innocent.ROUNDING, innocent.LEVEL)}
    for rule in RULES:
        for _, inputs, quotes in standing_rows(rule, len(MAKERS[rule])):
            for r in try_readings(rule, inputs, quotes, paper_of(rule, quotes)):
                assert r.kind in (CONSISTENT, CHANGE)
                names.add(r.name)
    names |= {f"the interval is at {level}%" for level in (90, 95, 99)}
    assert innocent.MISPRINT in names
    assert all(reason for _, reason in innocent._CLASSES.values())


def test_no_word_about_cause_in_any_sentence():
    words = ("fraud", "fabricat", "falsif", "manipulat", "misconduct", "dishonest", "deliberate", "intentional",
             "cheat", "fake")
    for rule in RULES:
        for _, inputs, quotes in standing_rows(rule, 12):
            xml = paper_of(rule, quotes)
            text = check(rule, inputs, quotes, xml).why + " ".join(
                r.name + r.note for r in try_readings(rule, inputs, quotes, xml))
            text += " ".join(reason for _, reason in innocent._CLASSES.values())
            assert not any(word in text.lower() for word in words)


@pytest.mark.parametrize("quote, says", [
    ("adjusted odds ratio", False), ("Adjusted OR (95% CI)", False), ("adjusted hazard ratio", False),
    ("adjusted for age and sex", False), ("in the adjusted model", False), ("adjusted analysis", False),
    ("adjusted for multiple comparisons", True), ("Bonferroni-adjusted", True), ("adjusted p", True),
    ("p values were adjusted", True), ("after adjustment", True), ("adjusted odds ratio, Holm", True),
])
def test_adjusting_for_covariates_is_not_adjusting_for_several_comparisons(quote, says):
    from lead_tools import innocent
    assert innocent._says(innocent._ADJUST_WORDS, [quote]) is says

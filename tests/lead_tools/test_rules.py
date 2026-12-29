"""Step B: made-up rows with a known answer, and edge cases written by hand. No real paper, DOI or person."""
import itertools
import math
import random
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal

import pytest

from lead_tools import dists
from lead_tools.rules import RULES, check
from lead_tools.schema import number_in_quote
from tests.lead_tools.builders import crude_claim, jats, wrap

SEEDS = (41, 73, 99)
ROWS = 700              # per seed: 2,100 a rule
Z95 = 1.959963985


def claim(quote, **values):
    """Inputs all tied to one quote; `or_` stands for "or"."""
    return {name.rstrip("_"): {"value": value, "quote": 0} for name, value in values.items()}, [quote]


def answer(rule, quote, **values):
    return check(rule, *claim(quote, **values)).answer


class Row:
    """Collects printed numbers into one quote. Each number is rounded or cut, as printed tables do."""

    def __init__(self, rng):
        self.rng, self.words, self.values = rng, [], {}

    def add(self, name, x, decimals, label=None, how=None):
        how = how or self.rng.choice((ROUND_HALF_UP, ROUND_DOWN))
        text = str(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-decimals), how))
        if self.rng.random() < 0.3 and text.startswith("0."):
            text = text[1:]
        self.words.append(f"{label or name} {text}")
        self.values[name] = float(text)
        return self

    def whole(self, name, n, label=None):
        self.words.append(f"{label or name} {n}")
        self.values[name] = n
        return self

    def p(self, p):
        style = self.rng.random()
        for bound in (".001", ".01", ".05"):
            if p < float(bound) and style < 0.3:
                self.words.append(f"p {self.rng.choice(('<', '< ', '&lt; '))}{bound}")
                self.values["p"] = float(bound)
                return self
        if p > 0.05 and style < 0.15:
            self.words.append("p > 0.05")
            self.values["p"] = 0.05
            return self
        return self.add("p", min(p, 1.0), self.rng.choice((2, 3, 3, 4)), "p =")

    def done(self):
        return claim("; ".join(self.words), **self.values)


def edge(rng, x, decimals):
    """Sometimes move x to the exact halfway point between two printed values."""
    if rng.random() < 0.3:
        unit = 10 ** -decimals
        return round((math.floor(x / unit) + 0.5) * unit, decimals + 1)
    return x


# ---------------------------------------------------------------- rows built to fit

def fit_ratio(rng):
    if rng.random() < 0.1:                                  # an exact tie: a limit at 1 and p at the level
        se = rng.uniform(0.05, 0.6)
        b = Z95 * se
    else:
        se = rng.uniform(0.02, 0.9)
        b = rng.gauss(0, 2.5) * se
    z = b / se + (rng.uniform(-0.25, 0.25) if rng.random() < 0.3 else 0)       # a p from a sister test
    level, crit = rng.choice(((95, Z95), (95, Z95), (95, 2.0), (90, 1.644854), (99, 2.575829)))
    d = rng.choice((2, 2, 3))
    row = Row(rng).add("low", math.exp(b - crit * se), d, "OR").add("high", math.exp(b + crit * se), d, "to")
    row.p(2 * dists.normal_sf(abs(z)))
    if level != 95:
        row.words[0] = f"{level}% CI " + row.words[0]
    return row.done()


def fit_estimate(rng):
    b, se, d = rng.gauss(0, 1), rng.uniform(0.001, 0.8), rng.choice((1, 2, 3))
    low, high = b - se * rng.uniform(0, 2), b + se * rng.uniform(0, 2)
    if rng.random() < 0.3:
        low = b                                             # the estimate sits on its limit
    if rng.random() < 0.5:
        low, b, high = map(math.exp, (low, b, high))
    b = edge(rng, b, d)
    low, high = min(low, b), max(high, b)
    return Row(rng).add("estimate", b, d, "est").add("low", low, d, "CI").add("high", high, d, "to").done()


def _t(rng):
    n1, n2 = rng.randint(2, 200), rng.randint(2, 200)
    return n1, n2, edge(rng, abs(rng.gauss(0, 2.2)), 2)


def fit_t(rng):
    n1, n2, t = _t(rng)
    welch = rng.random() < 0.4
    df = rng.uniform(min(n1, n2) - 1, n1 + n2 - 2) if welch else n1 + n2 - 2
    p = dists.t_two_tailed(t, df)
    p = rng.choice((p, p, p, p / 2))
    row = Row(rng).add("t", t * rng.choice((1, -1)), rng.choice((1, 2, 2, 3)), "t")
    if rng.random() < 0.5:
        row.whole("n1", n1).whole("n2", n2)
    elif welch and rng.random() < 0.5:
        row.add("df", df, 1)
    else:
        row.whole("df", max(1, round(df)))
    return row.p(p).done()


def fit_f(rng):
    df1, df2 = rng.randint(1, 8), rng.choice((rng.randint(1, 30), rng.randint(20, 900)))
    f = edge(rng, rng.expovariate(0.4), 2)
    row = Row(rng).add("f", f, rng.choice((1, 2, 2, 3)), "F").whole("df1", df1, "df").whole("df2", df2, "and")
    return row.p(dists.f_sf(f, df1, df2)).done()


def _model(rng):
    se = rng.uniform(0.03, 0.8)
    return rng.gauss(0, 2.5) * se, se


def _coefficient_row(rng, b, se, wald, p, ratio, low, high, drop=True, bound=True):
    row, d = Row(rng), rng.choice((2, 3, 3))
    cells = [("b", b, d, "B"), ("se", se, d, "SE"), ("wald", wald, rng.choice((1, 2, 3)), "Wald"),
             ("or", ratio, d, "OR"), ("low", low, d, "95% CI"), ("high", high, d, "to")]
    gone = set(rng.sample(["se", "wald", "or", "low"], rng.choice((0, 0, 1)))) if drop else ()
    for name, x, places, label in cells:
        if name not in gone:
            row.add(name, x, places, label)
    return (row.p(p) if bound else row.add("p", p, 3, "p =")).done()


def _groups(rng):
    return [rng.randint(3, 80) for _ in range(rng.randint(2, 6))]


def _sizes_row(rng, f, sizes, p, d=2, bound=True):
    row = Row(rng).add("f", f, d, "F")
    style = rng.choice(("n{}", "n_{}"))
    for i, n in enumerate(sizes, 1):
        row.whole(style.format(i), n, f"group {chr(96 + i)}, n =")
    return (row.p(p) if bound else row.add("p", p, 4, "p =")).done()


def fit_f_sizes(rng):
    """A one-way F whose second df was lowered by up to ten covariates or missing values."""
    sizes, f = _groups(rng), edge(rng, rng.expovariate(0.4), 2)
    top = sum(sizes) - len(sizes)
    p = dists.f_sf(f, len(sizes) - 1, max(1, top - rng.choice((0, 0, rng.randint(1, 10)))))
    return _sizes_row(rng, f, sizes, p, rng.choice((1, 2, 2, 3)))


def fail_f_sizes(rng):
    sizes, f = [n + 15 for n in _groups(rng)], rng.uniform(1.0, 4.5)
    p = _wrong_p(rng, dists.f_sf(f, len(sizes) - 1, sum(sizes) - len(sizes)))
    return _sizes_row(rng, f, sizes, p, bound=False)


def fit_coefficient(rng):
    b, se = _model(rng)
    crit = rng.choice((Z95, Z95, 2.0))
    low, high = b - crit * se, b + crit * se
    if rng.random() < 0.2:                                  # an uneven interval, as from a likelihood profile
        low, high = b - crit * se * rng.uniform(1, 1.5), b + crit * se * rng.uniform(0.8, 1.4)
    p = 2 * dists.normal_sf(abs(b / se))
    wald = rng.choice(((b / se) ** 2, b / se))
    raw = rng.random() < 0.1                                # the interval is of b itself
    return _coefficient_row(rng, b, se, wald, rng.choice((p, p, p, p / 2)), math.exp(b),
                            low if raw else math.exp(low), high if raw else math.exp(high))


def _parts(rng):
    return [rng.uniform(0.3, 9) for _ in range(rng.randint(2, 6))]


def _total_row(rng, total, parts, n, d=None, tight=False):
    d = d or rng.choice((1, 2))
    row = Row(rng).whole("n", n, "n =").add("total_sd", total, d, "total ±", ROUND_UP if tight else None)
    for i, part in enumerate(parts, 1):
        row.add(f"part_sd_{i}", part, d, f"scale {chr(96 + i)} ±", ROUND_DOWN if tight else None)
    return row.done()


def fit_total(rng):
    parts = _parts(rng)
    r = rng.choice((1.0, 1.0, rng.uniform(-0.1, 1)))        # half the rows are exact ties: parts that move as one
    s = sum(parts)
    square = sum(x * x for x in parts)
    return _total_row(rng, math.sqrt(max(0.0, square + r * (s * s - square))), parts, rng.randint(5, 500),
                      tight=rng.random() < 0.5)


def spread(scores, less):
    n, m = len(scores), sum(scores) / len(scores)
    return m, math.sqrt(sum((x - m) ** 2 for x in scores) / (n - less))


def _whole_row(rng, m, sd, n, low, high, d=None):
    d = d or rng.choice((1, 2, 2, 3))
    return (Row(rng).whole("n", n, "n =").whole("low_score", low, "scores").whole("high_score", high, "to")
            .add("mean", m, d, "mean").add("sd", sd, d, "SD").done())


def _scores(rng, n, low, high):
    kind = rng.random()
    if kind < 0.2:
        return [rng.choice((low, high)) for _ in range(n)]  # the largest spread
    if kind < 0.4:
        return [low] * (n - 1) + [rng.randint(low, high)]   # nearly none
    middle = rng.uniform(low, high)
    return [min(high, max(low, round(rng.gauss(middle, (high - low) / 4)))) for _ in range(n)]


def fit_whole(rng):
    n, low = rng.randint(2, 150), rng.randint(0, 1)
    high = low + rng.randint(1, 10)
    return _whole_row(rng, *spread(_scores(rng, n, low, high), rng.choice((0, 1))), n, low, high)


# ---------------------------------------------------------------- rows built to fail

def fail_ratio(rng):
    se = rng.uniform(0.1, 0.6)
    if rng.random() < 0.5:
        b, p = rng.uniform(-0.8, 0.8) * se, rng.uniform(0.0002, 0.013)
    else:
        b, p = rng.choice((-1, 1)) * rng.uniform(3.6, 6) * se, rng.uniform(0.12, 0.95)
    row = Row(rng).add("low", math.exp(b - Z95 * se), 3, "OR 95% CI").add("high", math.exp(b + Z95 * se), 3, "to")
    return row.p(p).done()


def fail_estimate(rng):
    d = rng.choice((1, 2, 3))
    low = rng.uniform(-3, 3)
    high = low + rng.uniform(0.2, 2)
    away = rng.uniform(4.1, 40) * 10 ** -d
    return (Row(rng).add("estimate", rng.choice((low - away, high + away)), d, "est").add("low", low, d, "CI")
            .add("high", high, d, "to").done())


def _wrong_p(rng, p):
    """A p well away from p, from half of it, and from the other tail."""
    return p * rng.uniform(4, 9) if p < 0.04 else p * rng.uniform(0.02, 0.2)


def fail_t(rng):
    n1, n2 = rng.randint(10, 200), rng.randint(10, 200)
    t = rng.uniform(1.0, 2.9)
    p = _wrong_p(rng, dists.t_two_tailed(t, n1 + n2 - 2))
    return Row(rng).add("t", t, 2, "t").whole("df", n1 + n2 - 2).add("p", p, 4, "p =").done()


def fail_f(rng):
    df1, df2 = rng.randint(1, 6), rng.randint(20, 300)
    f = rng.uniform(1.0, 4.5)
    p = _wrong_p(rng, dists.f_sf(f, df1, df2))
    return (Row(rng).add("f", f, 2, "F").whole("df1", df1, "df").whole("df2", df2, "and").add("p", p, 4, "p =").done())


def fail_coefficient(rng):
    """One of the four identities is broken, the others hold."""
    b, se = rng.choice((-1, 1)) * rng.uniform(0.4, 1.4), rng.uniform(0.15, 0.3)
    wald, p = (b / se) ** 2, 2 * dists.normal_sf(abs(b / se))
    ratio, low, high = (math.exp(b + k * Z95 * se) for k in (0, -1, 1))
    broken = rng.choice(("wald", "or", "limit", "p"))
    if broken == "wald":
        wald *= rng.uniform(1.8, 3)
        p = 2 * dists.normal_sf(math.sqrt(wald))
    elif broken == "or":
        ratio *= rng.choice((0.6, 1.6))
    elif broken == "limit":
        low *= math.exp(-rng.uniform(1.4, 2) * Z95 * se)
    else:
        p = rng.uniform(0.35, 0.6)
    return _coefficient_row(rng, b, se, wald, p, ratio, low, high, drop=False, bound=broken != "p")


def fail_total(rng):
    parts = _parts(rng)
    return _total_row(rng, sum(parts) * rng.uniform(1.05, 3) + 0.2 * (len(parts) + 1), parts, rng.randint(5, 500))


def fail_whole(rng):
    n, low, high = rng.randint(8, 150), 0, rng.randint(2, 10)
    if rng.random() < 0.5:                                  # a mean between two whole numbers with almost no spread
        m = rng.randint(0, high - 1) + rng.uniform(0.2, 0.8)
        return _whole_row(rng, m, rng.uniform(0.02, 0.3), n, low, high, rng.choice((2, 3)))
    m = rng.uniform(0.1, high - 0.1)
    most = math.sqrt(m * (high - m) * n / (n - 1))
    return _whole_row(rng, m, most * 1.05 + 0.1, n, low, high, rng.choice((2, 3)))


def _counts_row(rng, counts, x, half, label, d=None):
    row, d = Row(rng), d or rng.choice((1, 2, 3))
    for name, value in (("estimate", x), ("low", x * math.exp(-half)), ("high", x * math.exp(half))):
        row.add(name, value, d)
    return crude_claim(counts, *(word.split()[1] for word in row.words), heading=label)[:2]


def fit_counts(rng):
    a, b, c, d = counts = [rng.randint(5, 500) for _ in range(4)]
    if rng.random() < 0.5:
        x, half = a * d / (b * c), Z95 * math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        return _counts_row(rng, counts, x, half, "Crude OR")
    x, half = a * (c + d) / (c * (a + b)), Z95 * math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    return _counts_row(rng, counts, x, half, "Crude RR")


def fail_counts(rng):
    a, b, c, d = counts = [rng.randint(5, 500) for _ in range(4)]
    biggest = max(a * d / (b * c), a * (c + d) / (c * (a + b)))
    return _counts_row(rng, counts, biggest * rng.uniform(1.25, 6) + 0.02, 0.4, "COR", 2)


FIT = dict(zip(RULES, (fit_ratio, fit_estimate, fit_t, fit_f, fit_coefficient, fit_total, fit_whole, fit_counts)))
FAIL = dict(zip(RULES, (fail_ratio, fail_estimate, fail_t, fail_f, fail_coefficient, fail_total, fail_whole,
                        fail_counts)))


def rows(make, count=ROWS):
    for seed in SEEDS:
        rng = random.Random(seed)
        for _ in range(count):
            yield make(rng)


def paper_of(rule, quotes):
    """The invented table that prints the quotes of a ratio-against-counts claim; no other rule needs one."""
    if rule != "ratio-against-counts":
        return None
    heading, *lines = quotes
    cells = [(line[:9], *line[10:].split(" ", 2)) for line in lines]        # "Group one", two counts, the ratio
    return jats(wrap(("Characteristic", "Ill", "Well", heading), cells))


def tally(rule, make):
    counts = {"stands": 0, "fits": 0, "cannot tell": 0}
    for inputs, quotes in rows(make):
        got = check(rule, inputs, quotes, paper_of(rule, quotes))
        assert all(number_in_quote(x["value"], quotes[x["quote"]]) for x in inputs.values()), quotes
        counts[got.answer] += 1
    return counts


@pytest.mark.parametrize("rule", RULES)
def test_no_row_built_to_fit_stands(rule):
    counts = tally(rule, FIT[rule])
    assert counts["stands"] == 0
    assert counts["fits"] >= 0.8 * ROWS * len(SEEDS), counts    # and the rule does decide most of them


@pytest.mark.parametrize("rule", RULES)
def test_every_row_built_to_fail_stands(rule):
    assert tally(rule, FAIL[rule])["stands"] == ROWS * len(SEEDS)


def test_group_sizes_in_place_of_the_df_of_an_f():
    assert tally("f-against-p", fit_f_sizes)["stands"] == 0
    assert tally("f-against-p", fail_f_sizes)["stands"] == ROWS * len(SEEDS)


def test_f_from_group_sizes_by_hand():
    rule, sizes = "f-against-p", dict(n_1=10, n_2=11, n_3=12)
    got = check(rule, *claim("groups of 10, 11 and 12: 4.00, p .20", f=4.0, p=0.2, **sizes))
    assert got.answer == "stands" and "every second df from 20 to 30" in got.why and "df 2 " in got.why
    # F(2, 30) = 4.00 gives .0289 and F(2, 20) = 4.00 gives .0346: any df2 between the two will do.
    assert answer(rule, "groups of 10, 11 and 12: 4.000, p .0346", f=4.0, p=0.0346, **sizes) == "fits"
    assert answer(rule, "groups of 10, 11 and 12: 4.000, p .0380", f=4.0, p=0.038, **sizes) == "stands"
    assert answer(rule, "groups of 10 and 12: 4.00, p .20", f=4.0, p=0.2, n_1=10, n_3=12) == "cannot tell"
    assert answer(rule, "a group of 10: 4.00, p .20", f=4.0, p=0.2, n_1=10) == "cannot tell"
    assert answer(rule, "groups of 10 and 10.5: 4.00, p .20", f=4.0, p=0.2, n_1=10, n_2=10.5) == "cannot tell"
    assert answer(rule, "groups of 1 and 1: 4.00, p .20", f=4.0, p=0.2, n_1=1, n_2=1) == "cannot tell"
    assert answer(rule, "df 2; 10, 11 and 12: 4.00, p .20", f=4.0, p=0.2, df1=2, **sizes) == "cannot tell"
    # Printed df come first.
    assert answer(rule, "F(2,5) = 4.00, p .09; 10, 11, 12", f=4.0, p=0.09, df1=2, df2=5, **sizes) == "fits"


def test_the_row_makers_follow_the_rule_order():
    assert RULES == ("ratio-interval-p", "estimate-outside-interval", "t-against-p", "f-against-p",
                     "coefficient-se-wald-or", "sd-of-total-against-parts", "whole-number-mean-sd", "ratio-against-counts")


# ---------------------------------------------------------------- edge cases by hand

R = "ratio-interval-p"


@pytest.mark.parametrize("quote,low,high,p,want", [
    ("OR 0.84–1.69, p = .016", 0.84, 1.69, 0.016, "stands"),
    ("OR 1.00–1.69, p = .30", 1.0, 1.69, 0.30, "fits"),              # a limit printed exactly 1.00
    ("OR 0.52–1.00, p = .001", 0.52, 1.0, 0.001, "fits"),
    ("OR 0.99–1.69, p = .001", 0.99, 1.69, 0.001, "fits"),           # .99 may be cut from just under 1
    ("OR 0.40–2.60, p = 0.05", 0.4, 2.6, 0.05, "fits"),              # p printed exactly at the level
    ("OR 2.10–4.60, p = 0.05", 2.1, 4.6, 0.05, "fits"),
    ("OR 0.40–2.60, p < 0.05", 0.4, 2.6, 0.05, "stands"),            # below .05 is not at .05
    ("OR 0.40–2.60, p ≤ 0.05", 0.4, 2.6, 0.05, "fits"),
    ("OR 0.40–2.60, p <= 0.05", 0.4, 2.6, 0.05, "fits"),
    ("OR 2.10–4.60, p > 0.05", 2.1, 4.6, 0.05, "stands"),
    ("OR 2.10–4.60, p ≥ 0.05", 2.1, 4.6, 0.05, "fits"),
    ("OR 0.90–2.60, p = .03", 0.9, 2.6, 0.03, "cannot tell"),        # two usual tests may part this far
    ("OR 0.40–2.60, p = .000", 0.4, 2.6, 0.0, "stands"),
    ("OR 2.10–4.60, p = .000", 2.1, 4.6, 0.0, "fits"),
    ("OR 1.69–0.84, p = .016", 1.69, 0.84, 0.016, "stands"),         # limits printed the other way round
    ("90% CI 1.10–1.69, p = .07", 1.10, 1.69, 0.07, "fits"),         # the level is read from the quote
    ("OR 0.84–1.69, p for trend = .016", 0.84, 1.69, 0.016, "cannot tell"),
    ("RR 0.84–1.69, Bonferroni p = .016", 0.84, 1.69, 0.016, "cannot tell"),
    ("OR 0.84–1.69, p = 1.6%, or .016", 0.84, 1.69, 1.6, "cannot tell"),
    ("OR 0.84–1.69, p = 0.5%", 0.84, 1.69, 0.5, "cannot tell"),
    ("OR 2.84–3.69, p = 0.5 × 10−4", 2.84, 3.69, 0.5, "cannot tell"),
    ("OR 2.84–3.69, p = 0.5e-4", 2.84, 3.69, 0.5, "cannot tell"),
    ("OR 2.84–3.69, p ≈ 0.5", 2.84, 3.69, 0.5, "cannot tell"),
    ("change -0.84 to 1.69, p = .016", -0.84, 1.69, 0.016, "cannot tell"),
    ("OR 2.10–2.10, p = .60", 2.10, 2.10, 0.60, "stands"),
    ("OR 0.00–0.00, p = .60", 0.0, 0.0, 0.60, "cannot tell"),
])
def test_ratio_interval_edges(quote, low, high, p, want):
    assert answer(R, quote, low=low, high=high, p=p) == want


def test_a_plain_chi_square_beside_a_wald_interval_does_not_stand():
    """Honest two-by-two tables print these two tests together, and near the border they part."""
    rng = random.Random(99)
    for _ in range(1000):
        a, b, c, d = (rng.randint(3, 60) for _ in range(4))
        n, se = a + b + c + d, math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        x = n * (a * d - b * c) ** 2 / ((a + b) * (c + d) * (a + c) * (b + d))
        centre = math.log(a * d / b / c)
        low, high = math.exp(centre - Z95 * se), math.exp(centre + Z95 * se)
        row = Row(rng).add("low", low, 2, "OR").add("high", high, 2, "to")
        assert check(R, *row.p(dists.chi2_sf(x, 1)).done()).answer != "stands", (a, b, c, d)


def test_lower_bound_written_before_the_p():
    rule = "f-against-p"
    assert answer(rule, "F = 4.20, df 1 and 60, .01 < p < .05", f=4.2, df1=1, df2=60, p=0.01) == "fits"
    assert answer(rule, "F = 90.2, df 1 and 60, .01 < p < .05", f=90.2, df1=1, df2=60, p=0.01) == "stands"


@pytest.mark.parametrize("quote,estimate,low,high,want", [
    ("1.10 (1.10 to 2.30)", 1.1, 1.1, 2.3, "fits"),
    ("2.30 (1.10 to 2.30)", 2.3, 1.1, 2.3, "fits"),
    ("1.08 (1.10 to 2.30)", 1.08, 1.1, 2.3, "fits"),
    ("1.07 (1.10 to 2.30)", 1.07, 1.1, 2.3, "stands"),
    ("1 (1.10 to 2.30)", 1, 1.1, 2.3, "fits"),                       # a whole 1 may be 1.4 rounded or 1.9 cut
    ("-0.40 (-0.90 to -0.10)", -0.4, -0.9, -0.1, "fits"),
    ("-0.40 (-0.10 to -0.90)", -0.4, -0.1, -0.9, "fits"),
    ("-1.40 (-0.90 to -0.10)", -1.4, -0.9, -0.1, "stands"),
    ("bootstrap: 1.07 (1.10 to 2.30)", 1.07, 1.1, 2.3, "cannot tell"),
])
def test_estimate_edges(quote, estimate, low, high, want):
    assert answer("estimate-outside-interval", quote, estimate=estimate, low=low, high=high) == want


T = "t-against-p"


def test_t_edges():
    assert answer(T, "t(1) = 12.71, p = 0.05", t=12.71, df=1, p=0.05) == "fits"
    assert answer(T, "t(1) = 12.71, p < .001", t=12.71, df=1, p=0.001) == "stands"
    assert answer(T, "t(1) = 1.00, p = .50", t=1.0, df=1, p=0.5) == "fits"
    assert answer(T, "t(58) = 2.50, p = .015", t=2.5, df=58, p=0.015) == "fits"
    assert answer(T, "t(58) = 2.50, p = .008", t=2.5, df=58, p=0.008) == "fits"          # one-tailed
    assert answer(T, "t(58) = 2.50, p = .20", t=2.5, df=58, p=0.2) == "stands"
    assert answer(T, "t = 2.50, n = 5 and 55, p = .06", t=2.5, n1=5, n2=55, p=0.06) == "fits"        # Welch
    assert answer(T, "t(58) = 2.50, Tukey p = .20", t=2.5, df=58, p=0.2) == "cannot tell"
    assert answer(T, "t = 2.50, p = .20", t=2.5, p=0.2) == "cannot tell"
    assert answer(T, "t(58) = 60.2, p = .000", t=60.2, df=58, p=0.0) == "fits"
    assert answer(T, "t(58) = 0.00, p = 1.000", t=0.0, df=58, p=1.0) == "fits"


def test_f_edges():
    rule = "f-against-p"
    assert answer(rule, "F(2,117) = 98765.4, p < .001", f=98765.4, df1=2, df2=117, p=0.001) == "fits"
    assert answer(rule, "F(2,117) = 98765.4, p = .000", f=98765.4, df1=2, df2=117, p=0.0) == "fits"
    assert answer(rule, "F(2,117) = 98765.4, p = .40", f=98765.4, df1=2, df2=117, p=0.4) == "stands"
    assert answer(rule, "F(2,117) < 1, p = .60", f=1, df1=2, df2=117, p=0.6) == "fits"
    assert answer(rule, "F(2,117) < 1, p = .01", f=1, df1=2, df2=117, p=0.01) == "stands"
    assert answer(rule, "F(2,117) = 9.1, Greenhouse p = .4", f=9.1, df1=2, df2=117, p=0.4) == "cannot tell"


def test_not_significant_needs_a_level():
    rule = "f-against-p"
    inputs, quotes = claim("F(1,58) = 19.5, ns; level 0.05", f=19.5, df1=1, df2=58, p="ns")
    assert check(rule, inputs, quotes).answer == "cannot tell"
    inputs["alpha"] = {"value": 0.05, "quote": 0}
    assert check(rule, inputs, quotes).answer == "stands"
    inputs, quotes = claim("F(1,58) = 1.5, ns; level 0.05", f=1.5, df1=1, df2=58, p="ns", alpha=0.05)
    assert check(rule, inputs, quotes).answer == "fits"


def test_coefficient_names_the_identity_that_fails():
    quote = "B 0.500 SE 0.200 Wald 6.250 p .012 OR 3.200 (1.114, 2.440)"
    values = dict(b=0.5, se=0.2, wald=6.25, p=0.012, or_=3.2, low=1.114, high=2.44)
    got = check("coefficient-se-wald-or", *claim(quote, **values))
    assert got.answer == "stands" and "odds ratio 3.200" in got.why
    assert got.details["identities"] == {"wald": "fits", "or": "fails", "low": "fits", "high": "fits", "p": "fits"}
    assert answer("coefficient-se-wald-or", "B 0.5, p .01", b=0.5, p=0.01) == "cannot tell"


def test_sd_of_total():
    rule = "sd-of-total-against-parts"
    assert answer(rule, "± 5.0; ± 2.0; ± 3.0", total_sd=5.0, part_sd_1=2.0, part_sd_2=3.0) == "fits"
    assert answer(rule, "± 5.3; ± 2.0; ± 3.0", total_sd=5.3, part_sd_1=2.0, part_sd_2=3.0) == "fits"
    assert answer(rule, "± 5.4; ± 2.0; ± 3.0", total_sd=5.4, part_sd_1=2.0, part_sd_2=3.0) == "stands"
    assert answer(rule, "± 5.4; ± 2.0", total_sd=5.4, part_sd_1=2.0) == "cannot tell"
    listed = {"total_sd": {"value": 5.4, "quote": 0},
              "part_sds": [{"value": 2.0, "quote": 0}, {"value": 3.0, "quote": 0}]}
    assert check(rule, listed, ["± 5.4; ± 2.0; ± 3.0"]).answer == "stands"


W = "whole-number-mean-sd"


def test_whole_numbers_by_hand():
    def one(mean, sd, quote):
        return answer(W, quote, mean=mean, sd=sd, n=60, low_score=0, high_score=3)

    assert one(1.84, 0.005, "n = 60, scores 0 to 3, 1.84 (0.005)") == "stands"
    assert one(1.50, 0.50, "n = 60, scores 0 to 3, 1.50 (0.50)") == "fits"
    assert one(1.50, 1.52, "n = 60, scores 0 to 3, 1.50 (1.52)") == "fits"        # half 0 and half 3, rounded
    assert one(1.50, 1.60, "n = 60, scores 0 to 3, 1.50 (1.60)") == "stands"
    assert one(3.20, 0.50, "n = 60, scores 0 to 3, 3.20 (0.50)") == "stands"
    assert one(1.84, 0.005, "n = 60, scores 0 to 3, adjusted mean 1.84 (0.005)") == "cannot tell"


def test_whole_numbers_against_every_possible_set_of_scores():
    """For small groups, list every set of scores: a row that some set can give must never stand."""
    rng = random.Random(41)
    stood = 0
    for n, high in ((2, 3), (3, 3), (4, 3), (5, 2), (6, 2), (4, 5)):
        sets = [spread(s, less) for s in itertools.combinations_with_replacement(range(high + 1), n)
                for less in (0, 1)]
        for _ in range(150):
            m, sd = round(rng.uniform(0, high), 2), round(rng.uniform(0, high * 0.75), 2)
            got = answer(W, f"n = {n}, scores 0 to {high}: {m:.2f} ({sd:.2f})", mean=m, sd=sd, n=n, low_score=0,
                         high_score=high)
            possible = any(abs(a - m) <= 0.01 and abs(b - sd) <= 0.01 for a, b in sets)
            assert not (possible and got == "stands"), (n, high, m, sd)
            stood += got == "stands"
        for m, sd in sets:
            text = f"n = {n}, scores 0 to {high}: {m:.2f} ({sd:.2f})"
            assert answer(W, text, mean=round(m, 2), sd=round(sd, 2), n=n, low_score=0, high_score=high) == "fits"
    assert stood > 300


def test_badly_formed_claims_cannot_tell_and_never_raise():
    good, quotes = claim("t(58) = 2.50, p = .20", t=2.5, df=58, p=0.2)
    for name in good:
        for bad in (None, 3, {}, {"value": True, "quote": 0}, {"value": 2.5, "quote": 7}, {"value": 9.99, "quote": 0},
                    {"value": "2.5", "quote": 0}, {"value": math.nan, "quote": 0}):
            assert check(T, {**good, name: bad}, quotes).answer == "cannot tell"
        assert check(T, {k: v for k, v in good.items() if k != name}, quotes).answer == "cannot tell"
    for rule in RULES:
        for inputs, q in ((None, None), ({}, []), ([], ["x"]), ({"p": 1}, [None])):
            assert check(rule, inputs, q).answer == "cannot tell"
    assert check("no-such-rule", good, quotes).answer == "cannot tell"
    assert check(None, good, quotes).answer == "cannot tell"


def test_the_widest_printing_of_a_number_counts():
    assert answer(T, "t(58) = 2.5 (2.500), p = .0190", t=2.5, df=58, p=0.019) == "fits"
    assert answer(T, "t(58) = 2.500, p = .0190", t=2.5, df=58, p=0.019) == "stands"

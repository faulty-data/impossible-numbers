"""The rule ratio-against-counts: a crude ratio beside the four counts of its row. No real paper, DOI or person."""
import math
import random
from collections import Counter
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from fractions import Fraction

import pytest

from lead_tools import dists, innocent, rules
from lead_tools.innocent import CHANGE, CONSISTENT, claim_result, try_readings
from lead_tools.main_claim import check_main_claim
from lead_tools.rules import RATIO_COUNTS, check
from tests.lead_tools.builders import complete, crude_claim, jats, wrap
from tests.lead_tools.test_rules import Z95

SEED, UNSEEN = 2212, 90417          # the second seed was first run after the code was final
HEADINGS = {"or": ("COR (95% CI)", "Crude OR (95% CI)", "Unadjusted odds ratio", "Univariate OR"),
            "rr": ("Crude RR (95% CI)", "Unadjusted risk ratio", "Crude relative risk (95% CI)")}


def printed(x, decimals, how=ROUND_HALF_UP):
    return str(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-decimals), how))


def odds(a, b, c, d):
    return a * d / (b * c)


def risk(a, b, c, d):
    return a * (c + d) / (c * (a + b))


class Row(dict):
    """A claim, and beside it the XML of an invented table that prints it."""
    xml = None


def row(counts, estimate, low=None, high=None, heading="COR (95% CI)", **more):
    """A claim with the heading, the row and the reference row in a quote each."""
    inputs, quotes, xml = crude_claim(counts, estimate, low, high, heading)
    c = Row(rule=RATIO_COUNTS, inputs={**inputs, **more}, quotes=quotes)
    c.xml = xml
    return c


def answered(c):
    return check(c["rule"], c["inputs"], c["quotes"], c.xml)


def ask(*args, **kw):
    return answered(row(*args, **kw))


def result(c):
    return claim_result(c, c.xml)["answer"]


def fitting(c):
    return {r.name: r.kind for r in try_readings(c["rule"], c["inputs"], c["quotes"], c.xml) if r.fits}


# ---------------------------------------------------------------- known answers by seed

def honest(rng):
    """Counts of 5 to 500 and a ratio with its Wald limits, printed to 1, 2 or 3 decimals, rounded or cut."""
    counts = [rng.randint(5, 500) for _ in range(4)]
    a, b, c, d = rng.choice((lambda a, b, c, d: (a, b, c, d), lambda a, b, c, d: (c, d, a, b),
                             lambda a, b, c, d: (b, a, d, c), lambda a, b, c, d: (d, c, b, a)))(*counts)
    kind, decimals = rng.choice(("or", "rr")), rng.choice((1, 2, 3))
    if kind == "or":
        x, se = odds(a, b, c, d), math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    else:
        x, se = risk(a, b, c, d), math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    z = rng.choice((Z95, 1.96, 2.0))
    texts = [printed(v, decimals, rng.choice((ROUND_HALF_UP, ROUND_DOWN)))
             for v in (x, x * math.exp(-z * se), x * math.exp(z * se))]
    return row(counts, *texts, heading=rng.choice(HEADINGS[kind]))


def honest_tally(seed, count):
    rng, seen = random.Random(seed), Counter()
    for _ in range(count):
        c = honest(rng)
        got = result(c)
        seen[got if got != "not tried" else answered(c).answer] += 1
        assert got in ("blocked", "not tried"), c
    return seen


def test_no_honest_row_stands_clean():
    seen = honest_tally(SEED, 10_000)
    assert seen["clean"] == 0 and seen["fits"] > 2_000 and seen["blocked"] > 2_000, seen


def test_no_honest_row_of_an_unseen_seed_stands_clean():
    seen = honest_tally(UNSEEN, 100_000)
    assert seen["clean"] == 0 and seen["fits"] > 20_000 and seen["blocked"] > 20_000, seen


def test_honest_rows_in_the_direct_coding_keep_their_own_interval():
    """Woolf's limits, printed to 2 decimals, are always inside the tolerance: "fits", never "cannot tell"."""
    rng = random.Random(SEED)
    for _ in range(3_000):
        a, b, c, d = (rng.randint(5, 500) for _ in range(4))
        x, half = odds(a, b, c, d), rng.choice((Z95, 2.0)) * math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        assert ask((a, b, c, d), *(printed(v, 2) for v in (x, x * math.exp(-half), x * math.exp(half)))
                   ).answer == "fits"


def codings(a, b, c, d):
    return (a, b, c, d), (c, d, a, b), (b, a, d, c), (d, c, b, a)


def every_value(counts):
    """The value of the ratio under every reading that code tries and that needs nothing changed."""
    a, b, c, d = counts
    tables = [(a, b, c, d), (a, c, b, d), tuple(x + 0.5 for x in counts)]
    tables.append((a + 0.5, c + 0.5, b + 0.5, d + 0.5))
    for t in ((a, b - a, c, d - c), (a - b, b, c - d, d)):
        if min(t) > 0:
            tables += [t, (t[0], t[2], t[1], t[3])]
    return [f(*t) for table in tables for t in codings(*table) for f in (odds, risk)]


def rounded_values(counts):
    """The same, worked out from shares, odds or a logarithm that were rounded or cut first."""
    a, b, c, d = counts
    out = []
    for t in (*codings(a, b, c, d), *codings(a, c, b, d)):
        for scale in (100, 1000):
            for f in (odds, risk):
                out += [math.exp(k(scale * math.log(f(*t))) / scale) for k in (math.floor, math.ceil)]
            for x, y, bottom in ((t[0] / (t[0] + t[1]), t[2] / (t[2] + t[3]), 1), (t[0] / t[1], t[2] / t[3], 0)):
                for p in (math.floor(x * scale), math.ceil(x * scale)):
                    for q in (math.floor(y * scale), math.ceil(y * scale)):
                        if p and q:
                            out.append(p / q)
                            if bottom and p < scale and q < scale:
                                out.append(p * (scale - q) / (q * (scale - p)))
    return out


def planted(rng, away_from):
    """A row whose estimate is 25 per cent or more, and more than two printed units, from each value given. A lone 1 is
    left out: it may only mark a reference group, and the rule cannot tell."""
    while True:
        counts = [rng.randint(5, 500) for _ in range(4)]
        decimals = rng.choice((1, 2, 3))
        x = float(printed(odds(*counts) * math.exp(rng.choice((-1, 1)) * rng.uniform(0.25, 2.5)), decimals))
        if x not in (0, 1) and all(abs(x - v) >= max(0.25 * v, 2.01 * 10 ** -decimals) for v in away_from(counts)):
            return row(counts, printed(x, decimals))


def test_every_planted_row_away_from_all_readings_stands_and_is_clean():
    rng, seen = random.Random(SEED), Counter()
    for _ in range(3_000):
        c = planted(rng, lambda t: every_value(t) + rounded_values(t))
        assert answered(c).answer == "stands", c
        seen[result(c)] += 1
    assert seen == {"clean": 3_000}


def test_planted_rows_away_from_the_two_plain_ratios_only():
    """All stand. Some land by chance on another reading, which blocks them: counted, with the reading."""
    rng, seen = random.Random(SEED + 1), Counter()
    for _ in range(3_000):
        c = planted(rng, lambda t: (odds(*t), risk(*t)))
        assert answered(c).answer == "stands", c
        got = claim_result(c, c.xml)
        seen[got["answer"]] += 1
        assert (got["answer"] == "blocked") == bool(got["blocking"])
    assert seen["clean"] + seen["blocked"] == 3_000 and seen["clean"] > 1_500, seen


# ---------------------------------------------------------------- the rule by hand: 30 20 | 15 35
# odds ratio 30*35/(20*15) = 3.5; risk ratio (30/50)/(15/50) = 2; Woolf limits 1.529 and 8.012.

T = (30, 20, 15, 35)


@pytest.mark.parametrize("estimate,want", [
    ("3.5", "fits"), ("3.50", "fits"), ("2.0", "fits"), ("2.00", "fits"),
    ("3.49", "fits"), ("3.51", "fits"),                     # ties: 3.50 is the far end of what 3.49 can stand for
    ("3.48", "stands"), ("3.52", "stands"), ("5.10", "stands"), ("1.98", "stands")])
def test_the_estimate_alone(estimate, want):
    assert ask(T, estimate).answer == want


def test_what_the_answer_says():
    got = ask(T, "5.10")
    assert got.why == ("The counts 30, 20, 15 and 35 give a crude odds ratio of 3.50 (risk ratio 2.00), but 5.10 is "
                       "printed.")
    assert got.details["ranges"]["estimate"] == [5.09, 5.11]


@pytest.mark.parametrize("low,high,want", [
    ("1.53", "8.01", "fits"), ("1.50", "8.20", "fits"),     # within 3 per cent
    ("1.5", "8.0", "fits"), ("8.01", "1.53", "fits"),
    ("1.41", "9.00", "cannot tell"),                        # another method, or a model that allows for clusters
    ("3.1", "3.9", "cannot tell"), ("0.10", "0.20", "cannot tell")])
def test_an_interval_that_does_not_fit_never_stands_by_itself(low, high, want):
    assert ask(T, "3.50", low, high).answer == want


def test_the_interval_must_be_of_the_measure_that_the_estimate_fits():
    # Risk ratio 2: limits 2*exp(-/+1.96*sqrt(1/30 - 1/50 + 1/15 - 1/50)) = 1.247 and 3.208.
    assert ask(T, "2.00", "1.25", "3.21", heading="Crude RR (95% CI)").answer == "fits"
    assert ask(T, "2.00", "1.53", "8.01").answer == "cannot tell"


def test_the_stated_level_is_used():
    assert ask(T, "3.50", "1.75", "7.02", heading="COR (90% CI)").answer == "fits"
    level = {"level": {"value": 90, "quote": 0}}
    assert ask(T, "3.50", "1.75", "7.02", heading="COR, 90 per cent CI", **level).answer == "fits"
    assert ask(T, "3.50", "1.75", "7.02").answer == "cannot tell"


def test_with_a_count_below_5_the_interval_is_not_tested():
    assert ask((4, 20, 10, 25), "0.50", "0.01", "99.0").answer == "fits"
    assert ask((4, 20, 10, 25), "3.90", "0.01", "99.0").answer == "stands"


# ---------------------------------------------------------------- "cannot tell"

@pytest.mark.parametrize("heading", [
    "OR (95% CI)", "Odds ratio", "AOR (95% CI)", "Crude", "Univariate analysis",           # no crude ratio is named
    "Crude HR", "Unadjusted hazard ratio", "Univariate Cox regression, RR", "Crude rate ratio", "Crude IRR",
    "Crude incidence ratio, OR", "Crude PR", "Crude prevalence ratio", "COR from a prevalence model",
    "Crude OR per 1 year increase", "Crude odds ratio (matched pairs)", "Crude OR, conditional logistic",
    "Mantel-Haenszel crude OR", "Crude OR, weighted", "Unadjusted OR (GEE)", "Univariate β, OR",
    "Unadjusted odds ratio (bootstrap)", "Crude OR (credible interval)", "Correlation (COR)",
    "COR (95% CI) | AOR (95% CI)", "Crude OR and OR adjusted for age", "Univariate OR | Multivariable OR"])
def test_a_heading_that_does_not_settle_a_crude_odds_or_risk_ratio(heading):
    assert ask(T, "5.10", heading=heading).answer == "cannot tell"


@pytest.mark.parametrize("heading", [
    "COR (95% CI)", "Crude OR", "crude odds ratio", "Unadjusted OR", "Un-adjusted OR", "Univariate OR",
    "Bivariate analysis: odds ratio", "Crude RR", "Unadjusted relative risk", "Crude risk ratio"])
def test_a_heading_that_does(heading):
    assert ask(T, "5.10", heading=heading).answer == "stands"


@pytest.mark.parametrize("counts", [(0, 20, 15, 35), (30, 0, 15, 35), (30, 20, 0, 35), (30, 20, 15, 0),
                                    (-30, 20, 15, 35), ("30.5", 20, 15, 35), (30, 20, 15, "35.0")])
def test_a_count_that_is_zero_negative_or_not_whole(counts):
    assert ask(counts, "5.10").answer == "cannot tell"


@pytest.mark.parametrize("name", ["a", "b", "c", "d", "estimate"])
def test_a_missing_input(name):
    c = row(T, "5.10", "2.20", "11.80")
    del c["inputs"][name]
    assert answered(c).answer == "cannot tell"
    c["inputs"][name] = {"value": 77, "quote": 1}
    assert answered(c).answer == "cannot tell"


@pytest.mark.parametrize("cells", [("30%", "20%", "5.10"), ("30 %", "20", "5.10"), ("<30", "20", "5.10"),
                                   ("about 30", "20", "5.10"), ("30", "20", "5.10%")])
def test_a_count_or_ratio_printed_as_a_percentage_a_bound_or_an_approximate_number(cells):
    inputs, quotes, _ = crude_claim(T, "5.10")
    quotes[1] = "Group one " + " ".join(cells)
    xml = jats(wrap(("Characteristic", "Ill", "Well", quotes[0]), [("Group one", *cells), ("Group two", "15", "35", "1")]))
    got = check(RATIO_COUNTS, inputs, quotes, xml)
    assert got.answer == "cannot tell" and "table" not in got.why


def test_a_count_with_its_percentage_and_one_with_a_thousands_comma_are_read():
    inputs, quotes, _ = crude_claim((1300, 20, 15, 35), "5.10")
    rows = [("Group one", "1,300 (98.5%)", "20 (1.5%)", "5.10"), ("Group two", "15 (30.0)", "35 (70.0)", "1")]
    quotes[1:] = [" ".join(r) for r in rows]
    xml = jats(wrap(("Characteristic", "Ill", "Well", quotes[0]), rows))
    assert check(RATIO_COUNTS, inputs, quotes, xml).answer == "stands"


def test_a_lone_1_marks_a_reference_group():
    assert ask(T, "1.00").answer == "cannot tell" and ask(T, "1").answer == "cannot tell"
    assert ask(T, "1.00", "0.50", "2.00").answer == "stands"
    assert ask(T, "-5.10").answer == "cannot tell"


# ---------------------------------------------------------------- innocent readings by hand

@pytest.mark.parametrize("counts,estimate,name,kind", [
    (T, "0.29", innocent.OTHER_CODING, CONSISTENT),         # 1 / 3.5
    (T, "0.50", innocent.OTHER_CODING, CONSISTENT),         # 1 / 2
    (T, "0.57", innocent.OTHER_CODING, CONSISTENT),         # without the outcome: (20/50) / (35/50)
    (T, "1.75", innocent.OTHER_CODING, CONSISTENT),
    (T, "1.83", innocent.EXCHANGED, CONSISTENT),            # (30/45) / (20/55)
    (T, "0.55", innocent.EXCHANGED, CONSISTENT),
])
def test_another_coding_and_an_exchanged_table(counts, estimate, name, kind):
    assert fitting(row(counts, estimate)).get(name) == kind
    assert result(row(counts, estimate)) == "blocked"


def test_a_half_added_to_every_cell():
    # 5*90/(40*6) = 1.875; 5.5*90.5/(40.5*6.5) = 1.8908.
    c = row((5, 40, 6, 90), "1.891")
    assert fitting(c)[innocent.HALF_ADDED] == CONSISTENT and result(c) == "blocked"


def test_the_conditional_estimate_of_an_exact_test():
    # 3 1 | 1 3: the plain odds ratio is 9; the conditional one solves (16x + 18x^2*2 + 16x^3*3 + x^4*4)/(...) = 3.
    c = row((3, 1, 1, 3), "6.408")
    assert fitting(c)[innocent.SMALL_SAMPLE] == CONSISTENT and result(c) == "blocked"
    assert innocent.SMALL_SAMPLE not in fitting(row((300, 200, 150, 350), "3.70"))


def test_a_ratio_worked_out_from_rounded_numbers():
    # 100 of 300 and 50 of 240 are 33.3% and 20.8%: a risk ratio of 1.60, but 33/21 = 1.571 and 33/20 = 1.65.
    # The odds ratio is 1.90, with a logarithm of 0.6419: exp(0.64) = 1.896.
    counts = (100, 200, 50, 190)
    for estimate in ("1.571", "1.650", "1.896"):
        c = row(counts, estimate)
        assert fitting(c)[innocent.ROUNDED_STEPS] == CONSISTENT and result(c) == "blocked"
    assert innocent.ROUNDED_STEPS not in fitting(row(counts, "1.615"))


def ordinary_rows(rng):
    """Honest rows whose ratio was worked out by hand from rounded shares, or from a rounded coefficient."""
    a, b, c, d = counts = [rng.randint(5, 500) for _ in range(4)]
    how = rng.choice(("share 0", "share 1", "log 2", "log 3"))
    if how.startswith("log"):
        x = math.exp(round(math.log(rng.choice((odds, risk))(*counts)), int(how[-1])))
    else:
        p, q = (round(100 * x, int(how[-1])) for x in (a / (a + b), c / (c + d)))
        if not (0 < p < 100 and 0 < q < 100):
            return ordinary_rows(rng)
        x = rng.choice((odds, risk))(p, 100 - p, q, 100 - q)
    return row(counts, printed(x, rng.choice((1, 2, 3))))


def test_no_honest_row_worked_out_from_rounded_numbers_stands_clean():
    rng = random.Random(SEED)
    seen = Counter(result(ordinary_rows(rng)) for _ in range(5_000))
    assert seen["clean"] == 0 and seen["blocked"] > 500, seen


def test_the_second_count_is_the_total_of_the_group():
    # 30 of 50 and 15 of 50 given as 30, 50, 15, 50: the odds ratio is again 3.5.
    for counts, estimate in (((30, 50, 15, 50), "3.50"), ((30, 50, 15, 50), "0.29"), ((50, 20, 50, 35), "3.50")):
        c = row(counts, estimate)
        assert fitting(c)[innocent.GROUP_TOTALS] == CONSISTENT and result(c) == "blocked"
    assert innocent.GROUP_TOTALS not in fitting(row((30, 20, 15, 35), "9.99"))


def test_whole_percentages_in_place_of_counts():
    # 8% and 3%: the true shares may be 7.6 and 3.4, or 8.4 and 2.6.
    for estimate in ("2.40", "3.30"):
        c = row((8, 92, 3, 97), estimate)
        assert fitting(c)[innocent.WHOLE_PERCENT] == CONSISTENT and result(c) == "blocked"
    assert innocent.WHOLE_PERCENT not in fitting(row((8, 91, 3, 80), "3.30"))


def test_one_digit_of_one_count():
    # 30 20 15 35 with 25 in place of 35: 30*25/(20*15) = 2.5; with 70 in place of 20: 1.0.
    c = row(T, "2.50")
    assert fitting(c)[innocent.MISPRINT] == CHANGE
    got = claim_result(c, c.xml)
    assert got["answer"] == "clean" and innocent.MISPRINT in got["would_fit_if"]


def test_a_misprint_needs_the_rest_to_fit():
    assert innocent.MISPRINT not in fitting(row((300, 200, 150, 350), "91.123"))


def test_one_more_digit_of_rounding_on_the_estimate_does_not_block():
    c = row((300, 200, 150, 350), "3.59")
    assert fitting(c) == {"one more digit of rounding on estimate": CHANGE, innocent.MISPRINT: CHANGE}
    assert result(c) == "clean"


def test_the_readings_that_code_cannot_try_are_listed():
    c = row(T, "9.99")
    got = claim_result(c, c.xml)
    assert got["not_tried_by_code"] == [innocent.ADJUSTED_RATIO, innocent.OTHER_PEOPLE, innocent.OTHER_REFERENCE,
                                        innocent.MATCHED]


# ---------------------------------------------------------------- the noncentral hypergeometric distribution

@pytest.mark.parametrize("table", [(3, 1, 1, 3), (5, 40, 6, 90), (12, 7, 9, 30), (1, 9, 8, 2)])
@pytest.mark.parametrize("ratio", [0.05, 0.7, 1.0, 6.408, 40.0])
def test_noncentral_hypergeometric_against_plain_sums(table, ratio):
    a, b, c, d = table
    ks = range(max(0, a - d), min(a + b, a + c) + 1)
    w = [math.comb(a + b, k) * math.comb(c + d, a + c - k) * Fraction(ratio) ** k for k in ks]
    mean = float(sum(k * x for k, x in zip(ks, w)) / sum(w))
    middle = float((sum(x for k, x in zip(ks, w) if k < a) + w[a - ks[0]] / 2) / sum(w))
    got = dists.two_by_two_given_margins(a, b, c, d, ratio)
    assert got == pytest.approx((mean, middle), rel=1e-9)


# ---------------------------------------------------------------- the main claim

@pytest.mark.parametrize("counts,estimate,want", [
    ((30, 20, 15, 35), "9.1", ("3.50", "2.00", "9.1")), ((30, 20, 15, 35), "9.123", ("3.500", "2.000", "9.123")),
    ((1, 400, 300, 4), "9.12", ("0.000033", "0.0025", "9.12")), ((20, 10, 10, 20), "99", ("4.00", "2.00", "99"))])
def test_the_numbers_of_the_sentence(counts, estimate, want):
    c = row(counts, estimate)
    assert rules.crude_texts(rules.read_inputs(c["rule"], c["inputs"], c["quotes"])) == want


def test_a_count_does_not_link_the_main_claim_but_the_ratio_does():
    def linked(sentence):
        c = dict(row(T, "5.10"), where={"section": "Table 2", "row": None, "column": None, "pdf_page": None})
        xml = f"<article><front><article-meta><abstract><p>{sentence}</p></abstract></article-meta></front></article>"
        return check_main_claim(complete(claims=[c], main_claim={"where": "abstract", "quote": sentence}), xml,
                                [0])["result"]

    assert linked("The outcome was more frequent after 30 days.").startswith("not linked")
    assert linked("The outcome was more frequent (COR 5.10).") == "linked"

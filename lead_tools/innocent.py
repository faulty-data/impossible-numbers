"""Step C of the conveyor: readings under which the printed numbers of a standing claim would fit together.

A reading fits when the rule no longer "stands" under it; a reading that merely cannot be ruled out counts as fitting.
Each reading has a class, decided from the claim's quotes (the table _CLASSES):
- consistent: nothing in the quotes contradicts it and it is an ordinary way to report. If it fits, the claim is
  blocked.
- needs-a-change: it needs something printed to be wrong or rounded more coarsely than printed, or something the paper
  would be expected to state and of which the quotes show no sign. If it fits, it is reported and does not block.
Between the two, a doubt goes to "consistent". A reading that code cannot try is listed with tried = False: it does not
change the result, but a person must see it."""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import combinations

from . import dists, rules
from .rules import INF, STANDS, CannotTell, Printed

CONSISTENT, CHANGE = "consistent", "needs-a-change"
CLEAN, BLOCKED, NOT_TRIED = "clean", "blocked", "not tried"         # not tried: the claim does not stand
NONE_FOUND = "none found"
NOTHING_STANDS = "not tried: no claim stands"
COMPARISONS = range(2, 21)              # numbers of comparisons tried for a p or an interval adjusted for many tests
UNIT_STEPS = (2, 5, 10, 100, 0.5, 0.2, 0.1, 0.01)
MOST_SPLITS = 200_000                   # totals looked at while trying smaller group sizes

_RATIO_WORDS = re.compile(r"ratio|\ba?(?:OR|HR|RR|IRR|PR|SHR|SMR)s?\b|relative risk|\b(?:odds|hazards?)\b", re.I)
_UNSTANDARDISED = re.compile(r"(?:un|non.?)standardi[sz]ed", re.I)
_SPAN = re.compile(r"(?<![\d.,])(\d+)\s*(?:to|[-\u2010-\u2015\u2212])\s*(\d+)(?![\d]|[.,]\d)")


@dataclass(frozen=True)
class Reading:
    name: str
    tried: bool
    fits: bool | None
    note: str
    kind: str = CONSISTENT


def _try(name: str, run, note: str = "") -> Reading:
    """Run the rule under a reading; `run` gives a rules.Result or a plain True or False."""
    try:
        out = run()
    except CannotTell as reason:
        return Reading(name, False, None, f"not tried by code: {reason}")
    if isinstance(out, bool):
        return Reading(name, True, out, note)
    return Reading(name, True, out.answer != STANDS, note or out.why)


def _not_tried(name: str, why: str) -> Reading:
    return Reading(name, False, None, f"not tried by code: {why}")


def _every_rule(rule: str, nums: dict, quotes: list) -> Iterator[Reading]:
    yield Reading("a printed number was cut, not rounded", True, False, "already inside the ranges of step B")
    for name, x in nums.items():
        if name in rules.NOT_WIDENED or name in ("parts", "sizes", "ratio") or x.text == "ns":
            continue
        if name == "estimate" and rule == "ratio-interval-p":
            continue
        if rule == rules.RATIO_COUNTS and name in rules.COUNTS:
            continue
        yield _try(f"one more digit of rounding on {name}",
                   lambda n=name, x=x: rules.decide(rule, {**nums, n: _wider(n, x)}, quotes))
    for i, part in enumerate(nums.get("parts", ())):
        parts = [rules.widen(q) if j == i else q for j, q in enumerate(nums["parts"])]
        yield _try(f"one more digit of rounding on part {i + 1}",
                   lambda parts=parts: rules.decide(rule, {**nums, "parts": parts}, quotes))


def _wider(name: str, x: Printed) -> Printed:
    y = rules.widen(x)
    if name in ("p", "se", "sd", "f", "total_sd", "or"):
        y = replace(y, lo=max(y.lo, Fraction(0)))
    return replace(y, hi=min(y.hi, Fraction(1))) if name == "p" else y


def _adjusted(ranges: list, p: Printed) -> bool:
    """Does the printed p fit the computed one multiplied by a whole number of comparisons, or by Sidak's formula?"""
    for lo, hi in ranges:
        for m in COMPARISONS:
            if rules.p_meets([(min(1.0, m * lo), min(1.0, m * hi)),
                              (-math.expm1(m * math.log1p(-min(lo, 1 - 1e-16))),
                               -math.expm1(m * math.log1p(-min(hi, 1 - 1e-16))))], p):
                return True
    return False


ADJUSTED = "the p is adjusted for several comparisons"
ONE_SIDED = "the p belongs to a one-sided test"
OTHER_TEST = "the p belongs to a different test (trend, overall, interaction)"
CHI_SQUARE = "the statistic is a chi-square (or a Kruskal-Wallis H)"
FEWER_GROUPS = "the test compares fewer of the groups"
CHI_SQUARE_DF = range(1, 11)
OTHER_CODING = "the ratio is coded the other way round"
EXCHANGED = "the rows and columns of the counts are exchanged"
HALF_ADDED = "0.5 was added to every count"
SMALL_SAMPLE = "the odds ratio is the estimate of an exact test"
GROUP_TOTALS = "one count of each pair is the whole group"
WHOLE_PERCENT = "the counts are whole percentages"
ROUNDED_STEPS = "the ratio was worked out from rounded numbers"
MISPRINT = "one count is printed with one other digit"
ADJUSTED_RATIO = "the ratio is an adjusted one under a crude heading"
OTHER_PEOPLE = "the counts are weighted or are of other people than the model"
OTHER_REFERENCE = "the ratio compares with another reference group"
MATCHED = "the ratio is from a matched or clustered analysis"
MOST_GROUPS = 10                        # above this many groups their combinations are not tried


# ---------------------------------------------------------------- one list per rule

def _ratio(nums: dict, quotes: list) -> Iterator[Reading]:
    stated = rules._level(nums, quotes)
    for percent in (90, 99):
        level = Fraction(percent, 100)
        if level != stated:
            yield _try(f"the interval is at {percent}%", lambda level=level: rules.ratio_interval_p(nums, level),
                       _implied(nums, level))
    if stated != Fraction(95, 100):
        yield _try("the interval is at 95%", lambda: rules.ratio_interval_p(nums, Fraction(95, 100)))
    yield _try(ONE_SIDED, lambda: rules.ratio_interval_p(nums, stated, p_factor=2))
    yield _try("the interval is adjusted for several comparisons and the p is not", lambda: any(
        rules.ratio_interval_p(nums, 1 - (1 - stated) / m).answer != STANDS for m in COMPARISONS),
               "levels for 2 to 20 comparisons")
    yield _try(ADJUSTED, lambda: _ratio_adjusted(nums, stated), "2 to 20 comparisons, p from the interval")
    yield _other_null(nums, quotes, stated)
    yield _not_tried(OTHER_TEST, "it needs the paper's text")


def _implied(nums: dict, level: Fraction) -> str:
    """For the person reading: the p that the interval itself points to at this level (normal, on the log scale)."""
    low, high = sorted(float(nums[k].value) for k in ("low", "high"))
    if not 0 < low < high:
        return ""
    z = abs(math.log(low) + math.log(high)) / math.log(high / low) * dists.normal_isf(float(1 - level) / 2)
    return f"at this level the interval itself points to p of about {rules.number(2 * dists.normal_sf(z))}"


def _ratio_adjusted(nums: dict, level: Fraction) -> bool:
    low, high = sorted((nums["low"], nums["high"]), key=lambda x: x.value)
    crit = dists.normal_isf(float(1 - level) / 2)
    zs = []
    for a in (rules._ln(low.lo), rules._ln(low.hi)):
        for b in (rules._ln(high.lo), rules._ln(high.hi)):
            zs.append(crit if INF in (abs(a), abs(b)) else abs(a + b) / (b - a) * crit if b > a else INF)
    lowest = 0.0 if rules._ln(low.lo) <= 0 <= rules._ln(high.hi) else min(zs)
    return _adjusted([(2 * dists.normal_sf(max(zs)), 2 * dists.normal_sf(lowest))], nums["p"])


def _other_null(nums: dict, quotes: list, level: Fraction) -> Reading:
    """The interval may be of a difference (no effect at 0) or of a ratio in percent (no effect at 100)."""
    name = "the interval is of a difference or a percentage, with no effect at 0 or 100"
    if any(_RATIO_WORDS.search(q) for q in quotes if isinstance(q, str)):
        return Reading(name, True, False, "the quotes name a ratio")
    low, high = nums["low"], nums["high"]

    def run() -> bool:
        # As percentages, limits both below 10 would be ratios under a tenth: not taken as a percentage.
        if max(low.value, high.value) >= 10 and rules.ratio_interval_p(nums, level, null=100).answer != STANDS:
            return True
        estimate = nums.get("estimate") or nums.get("ratio")
        central = estimate is None or rules._meet(2 * estimate.lo, 2 * estimate.hi, low.lo + high.lo, low.hi + high.hi)
        return central and rules.ratio_interval_p(nums, level, null=0).answer != STANDS

    return _try(name, run, "no quote names a ratio; quote the heading if it does")


def _inside(lo, hi, nums: dict) -> bool:
    a, b = sorted((nums["low"], nums["high"]), key=lambda x: x.value)
    return rules._meet(float(lo), float(hi), float(a.lo), float(b.hi))


def _estimate(nums: dict, quotes: list) -> Iterator[Reading]:
    e = nums["estimate"]
    exp = [math.exp(min(float(x), 700.0)) for x in (e.lo, e.hi)]
    yield _try("the interval is of the log estimate, or the estimate is the log",
               lambda: _inside(rules._ln(e.lo), rules._ln(e.hi), nums) or _inside(*exp, nums))
    yield _try("the estimate and the interval are for opposite directions",
               lambda: _inside(-e.hi, -e.lo, nums) or (e.lo > 0 and _inside(1 / float(e.hi), 1 / float(e.lo), nums)))
    yield _try("the estimate and the interval differ by a factor of 100 (a share and a percentage)",
               lambda: _inside(e.lo * 100, e.hi * 100, nums) or _inside(float(e.lo) / 100, float(e.hi) / 100, nums))
    yield _try("the estimate and one limit swapped places", lambda: _swapped(nums),
               "the middle number must lie at the centre of the other two, plainly or on the log scale")
    yield _not_tried("the interval was built by resampling or belongs to another model", "it needs the paper's text")


def _swapped(nums: dict) -> bool:
    low, mid, high = sorted((nums["estimate"], nums["low"], nums["high"]), key=lambda x: x.value)
    if rules._meet(2 * mid.lo, 2 * mid.hi, low.lo + high.lo, low.hi + high.hi):
        return True
    return high.value > 0 and low.value >= 0 and rules._meet(
        2 * rules._ln(mid.lo), 2 * rules._ln(mid.hi), rules._ln(low.lo) + rules._ln(high.lo),
        rules._ln(low.hi) + rules._ln(high.hi))


def _t(nums: dict, quotes: list) -> Iterator[Reading]:
    size, p = nums["t"].size(), nums["p"]
    df = rules.t_df(nums)

    def fits(t, df) -> bool:
        return rules.p_meets(rules.tails(*rules.t_range(t, df)), p)

    yield Reading("one-tailed", True, False, "already tried inside step B, in both directions")
    top = max(df[1], float(nums["n1"].value + nums["n2"].value - 2) if {"n1", "n2"} <= nums.keys() else 0)
    yield _try("a smaller df (Welch)", lambda: fits(size, (min(1.0, df[0]), top)), f"df from 1 to {rules.number(top)}")
    for name in ("the statistic is a z", "the statistic is the z of a Mann-Whitney test"):
        yield _try(name, lambda: fits(size, (INF, INF)))
    yield _try("the statistic is an F on 1 and df, or t squared",
               lambda: fits([math.sqrt(x) for x in size], df))
    yield _try(ADJUSTED, lambda: _adjusted([rules.t_range(size, df)], p), "2 to 20 comparisons")
    yield _not_tried("a standard error was used as an SD, or the reverse", "the rule takes t as printed")


def _f(nums: dict, quotes: list) -> Iterator[Reading]:
    f, p = nums["f"], nums["p"]
    df1, df2 = rules.f_dfs(nums)

    def fits(ranges) -> bool:
        return rules.p_meets(ranges, p)

    if "sizes" in nums:
        yield Reading("df1 and df2 swapped", True, False, "no df is printed: they come from the group sizes")
        yield _try(FEWER_GROUPS, lambda: fits(_fewer_groups(nums)), "every choice of two groups or more, not all")
    else:
        yield _try("df1 and df2 swapped", lambda: fits([rules.f_range((f.lo, f.hi), df2, df1)]))
    yield _try(CHI_SQUARE, lambda: fits([(dists.chi2_sf(float(f.hi), df), dists.chi2_sf(float(f.lo), df))
                                         for df in CHI_SQUARE_DF]), "df from 1 to 10")
    yield _try("F is t squared with the other df", lambda: fits(
        [rules.f_range((f.lo, f.hi), (1.0, 1.0), df) for df in (df1, df2)]))
    yield _try("the statistic is a t, not its square", lambda: fits(
        [r for df in (df1, df2) for r in rules.tails(*rules.t_range((f.lo, f.hi), df))]))
    if df1 == (1.0, 1.0):
        lo, hi = rules.f_range((f.lo, f.hi), df1, df2)
        yield _try(ONE_SIDED, lambda: fits(rules.tails(lo, hi)))
    else:
        yield Reading(ONE_SIDED, True, False, "an F with df1 above 1 has no one-sided test")
    yield _try("the p is corrected for lack of sphericity", lambda: _sphericity(f, df1, df2, p),
               "both df multiplied by the same share, from 1/df1 to 1")
    yield _try(ADJUSTED, lambda: _adjusted([rules.f_range((f.lo, f.hi), df1, df2)], p), "2 to 20 comparisons")


def _fewer_groups(nums: dict) -> list:
    """The p of a one-way F over every smaller choice of the groups."""
    sizes = [int(n.value) for n in nums["sizes"]]
    if len(sizes) > MOST_GROUPS:
        raise CannotTell(f"there are more than {MOST_GROUPS} groups")
    choices = {(k, sum(some)) for k in range(2, len(sizes)) for some in combinations(sizes, k)}
    f = (nums["f"].lo, nums["f"].hi)
    return [rules.f_range(f, *rules.one_way_dfs(k, people)) for k, people in sorted(choices) if people > k]


def _sphericity(f: Printed, df1: tuple, df2: tuple, p: Printed) -> bool:
    if df1[1] <= 1:
        return False
    ps = [dists.f_sf(float(x), df1[0] * e, d * e) for x in (f.lo, f.hi) for d in df2
          for e in (1 / df1[1] + (1 - 1 / df1[1]) * i / 10 for i in range(11))]
    return rules.p_meets([(min(ps), max(ps))], p)


_COLUMNS = ("b", "se", "wald", "p", "or", "low", "high")


def _coefficient(nums: dict, quotes: list) -> Iterator[Reading]:
    level = rules._level(nums, quotes)

    def under(nums_=nums, k=1.0):
        return rules.coefficient_se_wald_or(nums_, level, k)

    yield _standardised(nums, quotes, level)
    yield _try("a base-10 logarithm in place of the natural one", lambda: under(k=math.log(10)))
    yield _try("columns shifted by one place", lambda: _shifted(nums, level))
    yield _try("the odds ratio is for the opposite direction", lambda: under(k=-1.0))
    yield _try("the odds ratio is for another step of the variable",
               lambda: any(under(k=k).answer != STANDS for k in UNIT_STEPS), "steps from 0.01 to 100 units")
    if "se" in nums and ("or" in nums or "b" in nums):
        yield _try("the standard error is of the odds ratio, not of its logarithm", lambda: under(_se_of_or(nums)))
    for percent in (90, 95, 99):
        if Fraction(percent, 100) != level and {"low", "high"} & nums.keys():
            yield _try(f"the interval is at {percent}%",
                       lambda c=percent: rules.coefficient_se_wald_or(nums, Fraction(c, 100)))
    if {"wald", "p"} <= nums.keys():
        w = tuple(float(x) for x in nums["wald"].size())
        rest = {k: v for k, v in nums.items() if k != "p"}
        rest_ok = all(state != "fails" for _, state, _ in rules.coefficient_identities(rest, level))
        yield _try("the Wald statistic is a t with few degrees of freedom",
                   lambda: rest_ok and rules.p_meets(rules.tails(*rules.t_range(w, (1.0, INF))), nums["p"]),
                   "df from 1 up")
        yield _try("the p is one-sided in the other direction",
                   lambda: rest_ok and rules.p_meets(rules.wald_p_ranges(w, 2), nums["p"]))
        yield _try("the Wald statistic is on 2 to 5 degrees of freedom",
                   lambda: rest_ok and rules.p_meets(
                       [(dists.chi2_sf(w[1], df), dists.chi2_sf(w[0], df)) for df in range(2, 6)], nums["p"]))
        yield _try(ADJUSTED, lambda: rest_ok and _adjusted(rules.wald_p_ranges(w, 0), nums["p"]),
                   "2 to 20 comparisons")


def _standardised(nums: dict, quotes: list, level: Fraction) -> Reading:
    name = "the coefficient column holds standardised betas"
    if "b" not in nums:
        return Reading(name, True, False, "no coefficient is an input")
    if any(_UNSTANDARDISED.search(q) for q in quotes if isinstance(q, str)):
        return Reading(name, True, False, "the quotes say unstandardised")
    b, rest = nums["b"], {k: v for k, v in nums.items() if k != "b"}
    if b.size()[0] > 1:
        return Reading(name, True, False, "a standardised beta is not expected above 1")
    if "or" in nums:
        # The raw coefficient is then the logarithm of the odds ratio: it takes the place of the printed one.
        lo, hi = rules._ln(nums["or"].lo), rules._ln(nums["or"].hi)
        if (lo > 0 and b.hi < 0) or (hi < 0 and b.lo > 0):
            return Reading(name, True, False, "the coefficient and the odds ratio point in opposite directions")
        if INF not in (abs(lo), abs(hi)):
            rest["b"] = replace(b, lo=Fraction(lo), hi=Fraction(hi))
            rest.pop("or")
    fails = any(state == "fails" for _, state, _ in rules.coefficient_identities(rest, level))
    return Reading(name, True, not fails, "the printed coefficient is left out and the other numbers are compared")


def _se_of_or(nums: dict) -> dict:
    """SE(log OR) = SE(OR) / OR, the usual approximation."""
    if "or" in nums:
        lo, hi = float(nums["or"].lo), float(nums["or"].hi)
    else:
        lo, hi = (math.exp(min(float(x), 700.0)) for x in (nums["b"].lo, nums["b"].hi))
    if lo <= 0 or hi == INF:
        raise CannotTell("the odds ratio may be 0 or has no upper bound")
    se = nums["se"]
    return {**nums, "se": replace(se, lo=Fraction(float(se.lo) / hi), hi=Fraction(float(se.hi) / lo))}


def _shifted(nums: dict, level: Fraction) -> bool:
    """Each value belongs to the neighbouring heading, in the usual order of the columns."""
    present = [c for c in _COLUMNS if c in nums]
    for heads, values in ((present[1:], present[:-1]), (present[:-1], present[1:])):
        moved = {head: nums[value] for head, value in zip(heads, values)}
        if any(moved[c].value < 0 for c in ("se", "or", "p") if c in moved):
            continue
        if "p" in moved and moved["p"].value > 1:
            continue
        for c in ("se", "or", "p"):
            if c in moved:
                moved[c] = replace(moved[c], lo=max(moved[c].lo, Fraction(0)))
        states = [state for _, state, _ in rules.coefficient_identities(moved, level)]
        if states and "fails" not in states:
            return True
    return False


def _total(nums: dict, quotes: list) -> Iterator[Reading]:
    parts, both, total = ("the parts' ± values are standard errors", "all ± values are standard errors",
                          "the total's ± value is a standard error")
    n = int(nums["n"].value) if "n" in nums else None
    if n is not None:
        root, note = math.sqrt(n), f"each such value multiplied by the root of n = {n}, and the rule run again"
        yield _try(parts, lambda: rules.sd_of_total_against_parts(nums, part_factor=root), note)
        yield _try(both, lambda: rules.sd_of_total_against_parts(nums, root, root), note)
        yield _try(total, lambda: rules.sd_of_total_against_parts(nums, total_factor=root), note)
    else:
        most = sum(float(part.hi) for part in nums["parts"])
        needed = (float(nums["total_sd"].lo) / most) ** 2 if most > 0 else INF
        if needed == INF:
            yield Reading(parts, True, False, "the parts are printed as 0")
        else:
            yield Reading(parts, True, True, f"it fits for any group of {math.ceil(needed)} or more; no n is an input")
        yield Reading(both, True, False, "with one group size the root of n cancels out")
        yield Reading(total, True, False, "the total would be larger still")
    yield _not_tried("the total is on another scale, has further parts or rests on other people",
                     "it needs the paper's text")


def _whole(nums: dict, quotes: list) -> Iterator[Reading]:
    s, n = nums["sd"], int(nums["n"].value)
    low, high = int(nums["low_score"].value), int(nums["high_score"].value)
    slack = 1e-9

    def times(lo: float, hi: float) -> tuple:
        return Fraction(float(s.lo) * lo * (1 - slack)), Fraction(float(s.hi) * hi * (1 + slack))

    root = math.sqrt(n)
    yield _try("the ± value is a standard error",
               lambda: rules.whole_number_mean_sd(nums, sd=times(math.sqrt(max(n - 1, 1)), root)),
               f"the value multiplied by the root of n = {n} (or of n - 1), and the rule run again")
    yield _try("the ± value is half of a 95% interval", lambda: rules.whole_number_mean_sd(
        nums, sd=times(math.sqrt(max(n - 1, 1)) / dists.t_isf(0.025, max(n - 1, 1)), root / 1.959963)))
    spans = {(int(m[1]), int(m[2])) for q in quotes if isinstance(q, str) for m in _SPAN.finditer(q)}
    spans = sorted(x for x in spans if x[0] <= low and x[1] >= high and x != (low, high))
    name = "the scores run over a wider stated range"
    if spans:
        yield _try(name, lambda: any(rules.whole_number_mean_sd(nums, low=a, high=b).answer != STANDS
                                     for a, b in spans), "; ".join(f"{a} to {b}" for a, b in spans))
    else:
        yield _not_tried(name, "no wider range stands in the quotes")
    yield _try("the scores can fall on halves", lambda: rules.whole_number_mean_sd(nums, steps=2))
    yield _try("n is smaller (missing answers)", lambda: _smaller_n(nums, n), f"n from {max(2, math.ceil(n / 2))} up")


def _smaller_n(nums: dict, n: int) -> bool:
    width, done = float(nums["mean"].hi - nums["mean"].lo), 0.0
    for smaller in range(n - 1, max(2, math.ceil(n / 2)) - 1, -1):
        if rules.whole_number_mean_sd(nums, n=smaller).answer != STANDS:
            return True
        done += smaller * width + 1
        if done > MOST_SPLITS:
            raise CannotTell(f"only group sizes down to {smaller} were tried, and none fits")
    return False


def _codings(table: tuple) -> list:
    """The table with either group, and either outcome, taken as the reference."""
    a, b, c, d = table
    return [(a, b, c, d), (c, d, a, b), (b, a, d, c), (d, c, b, a)]


def _every_way(table: tuple) -> list:
    """Every coding of the table and of the table with its rows and columns exchanged."""
    a, b, c, d = table
    return _codings(table) + _codings((a, c, b, d))


def _counts(nums: dict, quotes: list) -> Iterator[Reading]:
    """The claim stands on the ratio alone, so a reading fits when the ratio of the counts under it can be the printed
    one, whatever the interval. The readings are tried in every coding."""
    table, estimate = rules.table_of(nums), nums["estimate"]
    a, b, c, d = table

    def fits(tables) -> bool:
        return any(any(rules.ratio_meets(t, estimate)) for t in tables)

    yield _try(OTHER_CODING, lambda: fits(_codings(table)), "the other group, the other outcome or both as reference")
    yield _try(EXCHANGED, lambda: fits(_codings((a, c, b, d))), "a with c and b with d, in any coding")
    yield _try(HALF_ADDED, lambda: fits(_every_way(_half_added(table))))
    yield _try(SMALL_SAMPLE, lambda: any(_exact_estimate(t, estimate) for t in _codings(table)[:2]),
               "anything from the plain odds ratio to the conditional or the median-unbiased one")
    wholes = [t for t in ((a, b - a, c, d - c), (a - b, b, c - d, d)) if min(t) > 0]
    yield _try(GROUP_TOTALS, lambda: fits(way for t in wholes for way in _every_way(t)),
               "one count of each pair taken from the other")
    yield _try(WHOLE_PERCENT, lambda: any(_percentages(t, estimate) for t in _every_way(table)),
               "for pairs that add up to 99, 100 or 101: every share within one point")
    yield _try(ROUNDED_STEPS, lambda: any(_from_rounded(t, estimate) for t in _every_way(table)),
               "shares or odds to 2 or 3 decimals, or the logarithm of the ratio to 2 or 3 decimals")
    yield _try(MISPRINT, lambda: fits(_one_digit(table)))
    for name in (ADJUSTED_RATIO, OTHER_PEOPLE, OTHER_REFERENCE, MATCHED):
        yield _not_tried(name, "it needs the paper's text")


def _half_added(table: tuple) -> tuple:
    """0.5 added to each count, and all of them doubled to stay whole: no ratio changes by that."""
    return tuple(2 * n + 1 for n in table)


def _exact_estimate(table: tuple, estimate: Printed) -> bool:
    """Does the printed range meet the span of the usual estimates of the odds ratio of a small table?"""
    a = table[0]
    plain = [rules.crude_ratios(t)[0] for t in (table, _half_added(table))]

    def sides(x) -> tuple[bool, bool]:
        """Is some estimate at x or above it, and some at x or below it?"""
        if x <= 0 or x == INF:
            return x <= 0, x == INF
        mean, middle = dists.two_by_two_given_margins(*table, float(x))
        return (any(p >= x for p in plain) or mean <= a + 1e-9 or middle >= 0.5 - 1e-9,
                any(p <= x for p in plain) or mean >= a - 1e-9 or middle <= 0.5 + 1e-9)

    return sides(estimate.lo)[0] and sides(estimate.hi)[1]


def _from_rounded(table: tuple, estimate: Printed) -> bool:
    """Were the two shares, the two odds, or the logarithm of the ratio rounded or cut before the last step?"""
    a, b, c, d = table

    def near(top: int, bottom: int, scale: int) -> set:
        return {scale * top // bottom, -(-scale * top // bottom)} - {0}

    for scale in (100, 1000):
        for p in near(a, a + b, scale) - {scale}:
            for q in near(c, c + d, scale) - {scale}:
                if any(rules.ratio_meets((p, scale - p, q, scale - q), estimate)):
                    return True
        if any(rules.ratio_meets((p, scale, q, scale), estimate)[0]
               for p in near(a, b, scale) for q in near(c, d, scale)):
            return True
        for ratio in rules.crude_ratios(table):
            log = scale * math.log(ratio)
            if any(rules._meet(math.exp(end / scale), math.exp(end / scale), float(estimate.lo), float(estimate.hi))
                   for end in (math.floor(log), math.ceil(log))):
                return True
    return False


def _percentages(table: tuple, estimate: Printed) -> bool:
    a, b, c, d = table
    if not (99 <= a + b <= 101 and 99 <= c + d <= 101):
        return False

    def most(top: int, bottom: int):
        return Fraction(top, bottom) if bottom > 0 else INF

    ranges = [(Fraction((a - 1) * (d - 1), (b + 1) * (c + 1)), most((a + 1) * (d + 1), (b - 1) * (c - 1))),
              (Fraction(a - 1, c + 1), most(a + 1, c - 1))]
    return any(lo <= estimate.hi and estimate.lo <= hi for lo, hi in ranges)


def _one_digit(table: tuple) -> Iterator[tuple]:
    """The table with one digit of one count replaced. No count becomes 0 or gets a leading zero."""
    for i, count in enumerate(table):
        text = str(count)
        for place, old in enumerate(text):
            step = 10 ** (len(text) - 1 - place)
            for digit in range(0 if place else 1, 10):
                if digit != int(old):
                    changed = count + (digit - int(old)) * step
                    yield (*table[:i], changed, *table[i + 1:])


_LISTS = {
    "ratio-interval-p": _ratio,
    "estimate-outside-interval": _estimate,
    "t-against-p": _t,
    "f-against-p": _f,
    "coefficient-se-wald-or": _coefficient,
    "sd-of-total-against-parts": _total,
    "whole-number-mean-sd": _whole,
    rules.RATIO_COUNTS: _counts,
}


# ---------------------------------------------------------------- the class of each reading

_TWO_TAILED = re.compile(r"\b(?:two|2)[\s\u2010-\u2015\u2212-]*(?:tail|side)", re.I)
_ONE_TAILED = re.compile(r"\b(?:one|1)[\s\u2010-\u2015\u2212-]*(?:tail|side)", re.I)
# "Adjusted odds ratio" and "adjusted for age" speak of covariates, not of several comparisons.
_ADJUST_WORDS = re.compile(r"\badjust(?!ed\s+(?:odds|hazard|risk|rate|relative|prevalence|incidence|[OHRP]R\b|IRR\b"
                           r"|ratio|model|analys|estimate|for\b))|\bcorrect(?:ed|ion)|bonferroni|\bholm|hochberg|[sš]id[aá]k|tukey|\bfdr\b"
                           r"|false discovery|\bmultipl(?:e|icity)\b|comparisons", re.I)
_SD_WORDS = re.compile(r"(?<!\w)s\.?\s?d\.?s?(?!\w)|standard deviation", re.I)
_SE_WORDS = re.compile(r"(?<!\w)s\.?\s?e\.?(?:\s?m\.?)?s?(?!\w)|standard error", re.I)
_STEP_WORDS = re.compile(r"\b(?:per|each|every|units?|increments?|increases?|decreases?|steps?)\b", re.I)
_LABEL_END = r"\s*(?:[(\[=:<>]|[\s\u2010\u2011-]?(?:values?|tests?|stat(?:istic)?s?)\b)"
_T_LABEL = re.compile(r"(?<![\w.'\u2019])[tT]" + _LABEL_END)
_F_LABEL = re.compile(r"(?<![\w.'\u2019])F" + _LABEL_END)
_OTHER_THAN_T = re.compile(r"(?<![\w.])(?:F|H|Z|z|[xX][2²])(?!\w)|χ|\bchi\b|kruskal")
_OTHER_THAN_F = re.compile(r"(?<![\w.'\u2019])(?:t|H|Z|z|[xX][2²])(?!\w)|χ|\b[cC]hi\b|[kK]ruskal")


def _says(pattern: re.Pattern, quotes: list) -> bool:
    return any(pattern.search(q) for q in quotes if isinstance(q, str))


def _by_level(nums: dict, quotes: list) -> str:
    return CHANGE if "level" in nums or _says(rules._LEVEL, quotes) else CONSISTENT


def _by_tails(nums: dict, quotes: list) -> str:
    return CHANGE if _says(_TWO_TAILED, quotes) and not _says(_ONE_TAILED, quotes) else CONSISTENT


def _by_adjusting(nums: dict, quotes: list) -> str:
    return CONSISTENT if _says(_ADJUST_WORDS, quotes) else CHANGE


def _by_sd(nums: dict, quotes: list) -> str:
    return CHANGE if _says(_SD_WORDS, quotes) and not _says(_SE_WORDS, quotes) else CONSISTENT


def _by_t_label(nums: dict, quotes: list) -> str:
    return CHANGE if _says(_T_LABEL, quotes) and not _says(_OTHER_THAN_T, quotes) else CONSISTENT


def _by_f_label(nums: dict, quotes: list) -> str:
    return CHANGE if _says(_F_LABEL, quotes) and not _says(_OTHER_THAN_F, quotes) else CONSISTENT


def _by_step(nums: dict, quotes: list) -> str:
    return CONSISTENT if _says(_STEP_WORDS, quotes) else CHANGE


def _by_groups(nums: dict, quotes: list) -> str:
    return CHANGE if "sizes" in nums else CONSISTENT


def _by_df_order(nums: dict, quotes: list) -> str:
    """Is the pair printed as "F(a, b)" or "df = a, b", which says which one comes first?"""
    if not {"df1", "df2"} <= nums.keys():
        return CONSISTENT
    first, second = (re.escape(nums[k].text) for k in ("df1", "df2"))
    pair = re.compile(r"(?<!\w)(?:F|df)\s*[(\[=:]*\s*" + first + r"\s*[,;/]\s*" + second + r"(?![\d.])", re.I)
    return CHANGE if _says(pair, quotes) else CONSISTENT


ROUNDING, LEVEL = "one more digit of rounding on", "the interval is at"
# The class of every reading, or the function that decides it from the quotes, and the reason in a line. Names that end
# in an input or in a level are listed once, by their beginning.
_CLASSES: dict[str, tuple[str | Callable, str]] = {
    "a printed number was cut, not rounded": (
        CONSISTENT, "many tables cut; it is inside step B's ranges, so it never fits here"),
    ROUNDING: (CHANGE, "the number would be rounded more coarsely than its printed digits say"),
    LEVEL: (_by_level, "another level is ordinary, but contradicts a level printed in the quotes"),
    ONE_SIDED: (_by_tails, "one-sided p values are ordinary, but contradict a printed two-tailed or two-sided"),
    "the interval is adjusted for several comparisons and the p is not": (
        _by_adjusting, "a paper is expected to state it, so the quotes must show a word of it"),
    ADJUSTED: (_by_adjusting, "a paper is expected to state it, so the quotes must show a word of it"),
    "the interval is of a difference or a percentage, with no effect at 0 or 100": (
        CONSISTENT, "ordinary scales; a quote that names a ratio already rules it out"),
    OTHER_TEST: (CONSISTENT, "tables print such p values beside single rows; only the text can tell"),
    "the interval is of the log estimate, or the estimate is the log": (
        CONSISTENT, "a coefficient beside the limits of its exponential, or the reverse, is a common layout"),
    "the estimate and the interval are for opposite directions": (
        CHANGE, "the two would describe different comparisons under one heading"),
    "the estimate and the interval differ by a factor of 100 (a share and a percentage)": (
        CONSISTENT, "shares and percentages are both ordinary, and the numbers show which is which"),
    "the estimate and one limit swapped places": (CHANGE, "two printed numbers would stand in the wrong place"),
    "the interval was built by resampling or belongs to another model": (
        CONSISTENT, "ordinary, and stated in the text and not in the row"),
    "one-tailed": (_by_tails, "as for a one-sided p; step B has already allowed it, so it never fits here"),
    "a smaller df (Welch)": (CONSISTENT, "many programs print the pooled df beside Welch's p"),
    "the statistic is a z": (CONSISTENT, "the normal curve is often used in place of t"),
    "the statistic is the z of a Mann-Whitney test": (
        CONSISTENT, "tables often put rank tests in the column of the t tests"),
    "the statistic is an F on 1 and df, or t squared": (
        _by_t_label, "ordinary for two groups, but contradicts a statistic printed as t"),
    "a standard error was used as an SD, or the reverse": (CONSISTENT, "only the raw means and SDs could tell"),
    "df1 and df2 swapped": (_by_df_order, "contradicts a printed pair; without one the order is only our naming"),
    FEWER_GROUPS: (CONSISTENT, "the group sizes come from a heading, and a row may leave out a group"),
    CHI_SQUARE: (_by_f_label, "tables mix F and chi-square in one column; contradicts a statistic printed as F"),
    "F is t squared with the other df": (CHANGE, "the first df would not be the one printed or implied by the groups"),
    "the statistic is a t, not its square": (
        _by_f_label, "ordinary for two groups, but contradicts a statistic printed as F"),
    "the p is corrected for lack of sphericity": (
        _by_groups, "plain df beside a corrected p is ordinary; separate groups have no sphericity to correct for"),
    "the coefficient column holds standardised betas": (
        CONSISTENT, "ordinary; a quote that says unstandardised already rules it out"),
    "a base-10 logarithm in place of the natural one": (CHANGE, "no usual program does it, so it would be stated"),
    "columns shifted by one place": (CHANGE, "the printed headings would be wrong for the row"),
    "the odds ratio is for the opposite direction": (
        CHANGE, "the two would describe different comparisons under one heading"),
    "the odds ratio is for another step of the variable": (
        _by_step, "a paper is expected to state the step, so the quotes must show a word of it"),
    "the standard error is of the odds ratio, not of its logarithm": (CONSISTENT, "usual output of some programs"),
    "the Wald statistic is a t with few degrees of freedom": (CONSISTENT, "usual for survey and clustered models"),
    "the p is one-sided in the other direction": (_by_tails, "as for a one-sided p"),
    "the Wald statistic is on 2 to 5 degrees of freedom": (
        CONSISTENT, "programs print the overall test of a variable on its first row"),
    "the parts' ± values are standard errors": (_by_sd, "± is ordinary for both; contradicts a printed SD"),
    "all ± values are standard errors": (_by_sd, "± is ordinary for both; contradicts a printed SD"),
    "the total's ± value is a standard error": (_by_sd, "± is ordinary for both; contradicts a printed SD"),
    "the total is on another scale, has further parts or rests on other people": (
        CONSISTENT, "ordinary, and only the text can tell"),
    "the ± value is a standard error": (_by_sd, "± is ordinary for both; contradicts a printed SD"),
    "the ± value is half of a 95% interval": (_by_sd, "± is ordinary for both; contradicts a printed SD"),
    "the scores run over a wider stated range": (CONSISTENT, "the wider range is printed in the quotes"),
    "the scores can fall on halves": (CONSISTENT, "half points and means of two items are ordinary"),
    "n is smaller (missing answers)": (CONSISTENT, "missing answers under a group's full n are ordinary"),
    OTHER_CODING: (CONSISTENT, "papers often do not say which group or which outcome is the reference"),
    EXCHANGED: (CONSISTENT, "tables count by the outcome or by the group, and the quotes need not show which"),
    HALF_ADDED: (CONSISTENT, "a usual correction, often left unsaid"),
    SMALL_SAMPLE: (CONSISTENT, "programs print it beside an exact test and call it the odds ratio"),
    GROUP_TOTALS: (CONSISTENT, "a pair of columns is often cases and all people of the group"),
    WHOLE_PERCENT: (CONSISTENT, "a column of percentages is easily taken for counts when each pair adds up to 100"),
    ROUNDED_STEPS: (CONSISTENT, "ratios are often worked out by hand from printed percentages or coefficients"),
    MISPRINT: (CHANGE, "a printed count would be wrong"),
    ADJUSTED_RATIO: (CONSISTENT, "only the text can tell"),
    OTHER_PEOPLE: (CONSISTENT, "ordinary, and stated in the text and not in the row"),
    OTHER_REFERENCE: (CONSISTENT, "the quoted counts of the reference group are the lead's choice"),
    MATCHED: (CONSISTENT, "ordinary, and stated in the text and not in the row"),
}


def kind_of(name: str, nums: dict, quotes: list) -> str:
    """The class of a reading for one claim."""
    key = next((start for start in (ROUNDING, LEVEL) if name.startswith(start + " ")), name)
    kind = _CLASSES[key][0]
    return kind if isinstance(kind, str) else kind(nums, quotes)


# ---------------------------------------------------------------- the entry points

def try_readings(rule: str, inputs: dict, quotes: list[str], xml: str | None = None) -> list[Reading]:
    """Every reading listed for the rule, tried on one claim. Empty when the claim does not stand, which for
    ratio-against-counts needs the paper's XML."""
    if rule not in rules.RULES:
        return []
    try:
        nums = rules.read_inputs(rule, inputs, quotes)
        quotes = list(quotes)
        if rules.check(rule, inputs, quotes, xml).answer != STANDS:
            return []
    except CannotTell:
        return []
    return [replace(r, kind=kind_of(r.name, nums, quotes))
            for r in (*_every_rule(rule, nums, quotes), *_LISTS[rule](nums, quotes))]


def claim_result(claim: dict, xml: str | None = None) -> dict:
    """"clean" when the claim stands and no consistent reading fits it, "blocked" when one does, "not tried" when the
    claim does not stand; with the names of the blocking readings, of those that need a change, and of the untried."""
    claim = claim if isinstance(claim, dict) else {}
    readings = try_readings(claim.get("rule"), claim.get("inputs"), claim.get("quotes"), xml)
    blocking = [r.name for r in readings if r.fits and r.kind == CONSISTENT]
    return {"answer": NOT_TRIED if not readings else BLOCKED if blocking else CLEAN,    # a standing claim has some
            "blocking": blocking,
            "would_fit_if": [r.name for r in readings if r.fits and r.kind == CHANGE],
            "not_tried_by_code": [r.name for r in readings if not r.tried]}


def summary(results: list[dict]) -> str:
    """The step's one result, from the results of the claims. "none found" needs a clean claim; a lead with no standing
    claim has had nothing tried, and says so."""
    standing = [r for r in results if r["answer"] != NOT_TRIED]
    if not standing:
        return NOTHING_STANDS
    clean = sum(r["answer"] == CLEAN for r in standing)
    if clean:
        return f"{NONE_FOUND} for {clean} of {len(standing)} standing claims; blocked: {len(standing) - clean}"
    return "found: " + "; ".join(dict.fromkeys(name for r in standing for name in r["blocking"]))


def lead_result(lead: dict, xml: str | None = None) -> str:
    claims = lead.get("claims") if isinstance(lead, dict) else None
    return summary([claim_result(claim, xml) for claim in (claims if isinstance(claims, list) else ())])

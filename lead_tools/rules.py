"""Step B of the conveyor: can the printed numbers of one claim all be correct as printed?

`check` answers "stands" (no values inside the rounding of the printed numbers fit together), "fits", or "cannot tell"
(a number the rule needs is missing, unreadable, or not enough to decide). Every ambiguity goes the paper's way."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from fractions import Fraction

from . import crude_table, dists
from .schema import _F_DF, _NUMBER, _is_number

STANDS, FITS, CANNOT = "stands", "fits", "cannot tell"
INF = math.inf
PAD = 1e-6                  # relative slack on a computed tail area or logarithm, far above the error of the arithmetic
Z_ROUNDING = 2 / 1.959963   # an interval may have been built with 2 in place of 1.96
NEAR_Z = 0.5                # how far two tests of one comparison (Wald, score, likelihood ratio, exact) may part, in z
HALF_WIDTHS = (0.5, 2.0)    # how far the half-width of a profile or robust interval may be from z times the SE

_LESS = re.compile(r"(?:<|≤|⩽|≦|＜|&lt;|&le;|\b(?:less|lower|smaller) than|\bbelow|\bunder)\s*$", re.I)
_MORE = re.compile(r"(?:>|≥|⩾|≧|＞|&gt;|&ge;|\b(?:greater|more|higher|larger) than|\babove|\bover)\s*$", re.I)
_OR_EQUAL = re.compile(r"(?:≤|⩽|≦|≥|⩾|≧|&le;|&ge;)\s*$|[<>]\s*=\s*$")
_LOOSE_EQUAL = re.compile(r"([<>])\s*=\s*$")
_ABOUT = re.compile(r"(?:[~≈≃∼]|\b(?:about|approximately|approx\.?|around|circa|nearly|almost|ca\.))\s*$", re.I)
_LESS_THAN_P = re.compile(r"\s*(<|≤|&lt;)\s*p\b", re.I)      # ".01 < p": the number is a lower bound
_MORE_THAN_P = re.compile(r"\s*(>|≥|&gt;)\s*p\b", re.I)
_POWER = re.compile(r"\s*[x×·∙⋅*]\s*10(?![\d.])|\s*[x×·∙⋅*]\s*10[-\u2212\u2013]?\d|[eE]\s?[-+\u2212\u2013]?\d")
_LEVEL = re.compile(r"(\d{2}(?:\.\d+)?)\s*%\s*-?\s*(?:confidence|C\.?\s?I|cred|CrI)", re.I)

# Words in a claim's own quotes that say the numbers need not obey the plain identity: the answer is "cannot tell".
_P_ADJUSTED = (r"bonferroni|\bholm|hochberg|[sš]id[aá]k|tukey|scheff|dunnett|\bdunn\b|games.howell|newman|keuls|\bfdr\b"
               r"|false discovery|benjamini|\bq.?values?\b|permutation|bootstrap|monte carlo"
               r"|multiple (?:comparison|test)"
               r"|(?:adjusted|corrected)\s+p\b|\bp\s?[-_ ]?\(?(?:adj|corr)|\bpadj|\bmid.?p\b|\bexact\b")
_OTHER_NULL = r"equivalence|\btost\b|non.?inferiority|superiority margin"
_SPHERICITY = r"greenhouse|huynh|sphericity|epsilon|ε"
_BAYES = r"credible|\bcri\b|bayes|posterior|\bhpdi?\b|\bhdi\b"
_OTHER_P = (r"\btrend|interaction|heterogeneity|\boverall\b|log.?rank|likelihood.ratio|fisher|chi.?squared?\b|χ|"
            r"mann.whitney|wilcoxon")
_OTHER_INTERVAL = r"bootstrap|bias.corrected|\bbca\b|" + _BAYES
_NOT_RAW = (r"\badjusted\b|imput|\bweighted|least.squares? means?|\bls.?means?\b|marginal means?|transformed|"
            r"z.scores?|t.scores?|standardi[sz]ed|\bmedian|\biqr\b|percent|%")

_PERCENT_NEXT = re.compile(r"\s*(?:%|\bper\s?cent)", re.I)


@dataclass(frozen=True)
class Result:
    answer: str
    why: str
    details: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Printed:
    """A printed number and every value it can stand for: one unit of its last printed digit each way."""
    text: str               # as printed, with its relation sign if it has one
    value: Fraction
    unit: Fraction
    lo: Fraction | float
    hi: Fraction | float
    lo_open: bool = False
    hi_open: bool = False
    exact: bool = True      # printed as a plain whole number

    def scaled(self, k) -> "Printed":
        lo, hi = sorted((self.lo * k, self.hi * k))
        return replace(self, lo=lo, hi=hi)

    def size(self) -> tuple:
        """The range of the absolute value."""
        lo, hi = abs(self.lo), abs(self.hi)
        return (0 if self.lo <= 0 <= self.hi else min(lo, hi)), max(lo, hi)


class CannotTell(ValueError):
    """The printed inputs do not decide the rule; the message says why."""


# ---------------------------------------------------------------- reading the inputs

def _range(relation: str, value: Fraction, unit: Fraction, closed: bool) -> tuple:
    if relation == "<":
        return -INF, (value if value > 0 else value + unit), False, value > 0 and not closed
    if relation == ">":
        return value, INF, not closed, False
    return value - unit, value + unit, False, False


def _places(value, quote: str) -> list[tuple]:
    """(relation, unit, closed, text, usable) for each place where the value is printed in the quote."""
    wanted = Decimal(value) if isinstance(value, int) else Decimal(repr(value))
    out = []
    for m in _NUMBER.finditer(quote):
        parts = m["num"].split(",")
        if len(parts) > 1 and not _F_DF.search(quote[:m.start()]):
            parts = ["".join(parts)]
        for i, part in enumerate(parts):
            found = Decimal(part)
            if i == 0 and m["sign"]:
                found = found.copy_negate()
            if found != wanted:
                continue
            before, after = quote[:m.start()], quote[m.end():]
            relation, closed = "=", bool(_OR_EQUAL.search(before))
            loose = _LOOSE_EQUAL.search(before)
            if _LESS.search(before) or (loose and loose[1] == "<"):
                relation = "<"
            elif _MORE.search(before) or (loose and loose[1] == ">"):
                relation = ">"
            elif _LESS_THAN_P.match(after):
                relation, closed = ">", "≤" in _LESS_THAN_P.match(after)[1]
            elif _MORE_THAN_P.match(after):
                relation, closed = "<", "≥" in _MORE_THAN_P.match(after)[1]
            decimals = len(part.partition(".")[2])
            usable = not (_ABOUT.search(before) or _POWER.match(after))
            shown = (relation if relation != "=" else "") + ("-" if found < 0 else "") + part
            out.append((relation, Fraction(1, 10 ** decimals), closed, shown, usable))
    return out


def _read(name: str, item, quotes: list) -> Printed:
    if not isinstance(item, dict) or not _is_number(item.get("value")):
        raise CannotTell(f"the input {name} has no readable number")
    index = item.get("quote")
    if (not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(quotes)
            or not isinstance(quotes[index], str)):
        raise CannotTell(f"the input {name} is not tied to a quote")
    places = _places(item["value"], quotes[index])
    if not places:
        raise CannotTell(f"the input {name} is not found as printed in its quote")
    if not all(place[4] for place in places):
        raise CannotTell(f"the input {name} is printed as an approximate number or with a power of ten")
    value = Fraction(repr(item["value"])) if isinstance(item["value"], float) else Fraction(item["value"])
    # Printed at several places of the quote: the widest reading of them all.
    ranges = [_range(relation, value, unit, closed) for relation, unit, closed, _, _ in places]
    lo, hi = min(r[0] for r in ranges), max(r[1] for r in ranges)
    return Printed(places[0][3], value, max(place[1] for place in places), lo, hi,
                   all(r[2] for r in ranges if r[0] == lo), all(r[3] for r in ranges if r[1] == hi),
                   all(place[0] == "=" for place in places) and any(place[1] == 1 for place in places))


def widen(x: Printed) -> Printed:
    """The same number as if it had been printed with one digit fewer."""
    lo = x.lo if x.lo == -INF else x.value - 10 * x.unit
    hi = x.hi if x.hi == INF else x.value + 10 * x.unit
    return replace(x, lo=lo, hi=hi, unit=10 * x.unit, lo_open=False, hi_open=False)


_PART = re.compile(r"part_sd(?:s)?_?\w+$")
_GROUP = re.compile(r"n_?([1-9]\d*)$")
RATIO_COUNTS = "ratio-against-counts"
COUNTS = ("a", "b", "c", "d")
FEW = 5                     # with a count below this the interval of a crude ratio is not tested
LIMIT_UNITS, LIMIT_SHARE = 2, Fraction(3, 100)      # how far a printed limit may be from Woolf's: the looser of the two
LOST_DF = 10                # how far covariates and missing values may have lowered the second df of a one-way F
NOT_WIDENED = frozenset(("level", "alpha", "n", "n1", "n2", "df", "df1", "df2", "low_score", "high_score"))
_NEEDED = {
    "ratio-interval-p": ("low", "high", "p"),
    "estimate-outside-interval": ("estimate", "low", "high"),
    "t-against-p": ("t", "p"),
    "f-against-p": ("f", "p"),              # and both df, or the group sizes
    "coefficient-se-wald-or": (),
    "sd-of-total-against-parts": ("total_sd",),
    "whole-number-mean-sd": ("mean", "sd", "n", "low_score", "high_score"),
    RATIO_COUNTS: COUNTS + ("estimate",),
}
_USED = {
    "ratio-interval-p": ("level", "estimate", "ratio", "alpha"),
    "estimate-outside-interval": (),
    "t-against-p": ("df", "n1", "n2", "alpha"),
    "f-against-p": ("df1", "df2", "alpha"),
    "coefficient-se-wald-or": ("b", "se", "wald", "or", "low", "high", "p", "level", "alpha"),
    "sd-of-total-against-parts": ("n",),
    "whole-number-mean-sd": (),
    RATIO_COUNTS: ("low", "high", "level"),
}
_STOP_WORDS = {
    "ratio-interval-p": "|".join((_P_ADJUSTED, _OTHER_NULL, _BAYES, _OTHER_P)),
    "estimate-outside-interval": _OTHER_INTERVAL,
    "t-against-p": "|".join((_P_ADJUSTED, _OTHER_NULL)),
    "f-against-p": "|".join((_P_ADJUSTED, _OTHER_NULL, _SPHERICITY)),
    "coefficient-se-wald-or": "|".join((_P_ADJUSTED, _OTHER_NULL, _BAYES, "firth|penali[sz]ed|likelihood.ratio")),
    "sd-of-total-against-parts": r"\bmedian|\biqr\b|" + _BAYES,
    "whole-number-mean-sd": _NOT_RAW,
}


def _not_significant(item, quotes: list, inputs: dict) -> Printed | None:
    """A p printed only as "ns" says it is at or above a level; without a printed level nothing can be decided."""
    if not isinstance(item, dict) or not isinstance(item.get("value"), str):
        return None
    if not re.fullmatch(r"\s*(?:n\.?\s?s\.?|not significant|non.?significant)\s*", item["value"], re.I):
        return None
    if "alpha" not in inputs:
        raise CannotTell("p is printed only as not significant, with no level printed")
    alpha = _read("alpha", inputs["alpha"], quotes)
    if not 0 < alpha.value < 1:
        raise CannotTell("the printed level of significance is not between 0 and 1")
    return Printed("ns", alpha.value, alpha.unit, alpha.value, Fraction(1), exact=False)


def _group_sizes(inputs: dict, quotes: list) -> list:
    """The sizes n_1 to n_k (or n1 to nk) of the groups of a one-way comparison, in order."""
    named = [(int(m[1]), name) for name in inputs if (m := _GROUP.match(name))]
    if not named:
        raise CannotTell("the inputs df1 and df2 are missing, and no group sizes are given")
    named.sort()
    if [i for i, _ in named] != list(range(1, len(named) + 1)) or len(named) < 2:
        raise CannotTell("the group sizes are not numbered from 1 up, each once, for two groups or more")
    sizes = [_read(name, inputs[name], quotes) for _, name in named]
    if any(not n.exact or n.value <= 0 for n in sizes):
        raise CannotTell("a group size is not printed as a plain whole number above 0")
    if sum(n.value for n in sizes) <= len(sizes):
        raise CannotTell("the groups are too small to leave a second df")
    return sizes


def _need_crude_heading(inputs: dict, quotes: list) -> None:
    """One quote must be, as a whole, a heading that names a crude odds or risk ratio. No quote may speak of anything
    but the plain ratio of four counts, and none but the claim's rows may name a ratio that it does not call crude."""
    for q in quotes:
        if isinstance(q, str) and (word := crude_table.not_plain(q)):
            raise CannotTell(f'the quotes say "{word}", and the plain identity need not hold there')
    rows = {inputs[name].get("quote") for name in COUNTS + ("estimate", "low", "high")
            if isinstance(inputs.get(name), dict)}
    texts = [q for i, q in enumerate(quotes) if isinstance(q, str) and i not in rows]
    if not any(map(crude_table.names_crude, texts)):
        raise CannotTell("no one quoted heading names a crude or unadjusted odds ratio or risk ratio and nothing else")
    if any(crude_table.names_a_ratio(q) and not crude_table.names_crude(q) for q in texts):
        raise CannotTell("another quote names a ratio that it does not say is crude")


def _only_as_percentage(item: dict, quote: str) -> bool:
    """Is every printing of the number in its quote followed by a percent sign?"""
    wanted = Decimal(repr(item["value"]))
    return all(_PERCENT_NEXT.match(quote, m.end()) for m in _NUMBER.finditer(quote)
               if abs(Decimal(m["num"].replace(",", ""))) == abs(wanted))


def _sane_counts(nums: dict, inputs: dict, quotes: list) -> None:
    for name in COUNTS:
        if not nums[name].exact or nums[name].value.denominator != 1:
            raise CannotTell(f"the count {name} is not printed as a plain whole number")
        if nums[name].value <= 0:
            raise CannotTell(f"the count {name} is not above 0")
    for name in COUNTS + ("estimate",):
        if _only_as_percentage(inputs[name], quotes[inputs[name]["quote"]]):
            raise CannotTell(f"the input {name} is printed as a percentage")
    for name in ("estimate", "low", "high"):
        if name in nums and nums[name].value < 0:
            raise CannotTell(f"the input {name} of a ratio is printed below 0")
    if nums["estimate"].value == 1 and not {"low", "high"} & nums.keys():
        raise CannotTell("a ratio of 1 with no interval may only mark the reference group")


def read_inputs(rule: str, inputs: dict, quotes: list) -> dict:
    """The printed numbers the rule uses, by name; the parts of a total are a list under "parts", and group sizes that
    stand in for the df of an F are a list under "sizes"."""
    if not isinstance(inputs, dict) or not isinstance(quotes, (list, tuple)):
        raise CannotTell("the claim has no readable inputs")
    quotes = list(quotes)
    if rule == RATIO_COUNTS:
        _need_crude_heading(inputs, quotes)
    elif words := re.search(_STOP_WORDS[rule], " ".join(q for q in quotes if isinstance(q, str)), re.I):
        raise CannotTell(f'the quotes say "{words[0].strip()}", and the plain identity need not hold there')
    nums: dict = {}
    for name in _NEEDED[rule]:
        if name not in inputs:
            raise CannotTell(f"the input {name} is missing")
    for name in _NEEDED[rule] + _USED[rule]:
        if name in inputs and name != "alpha":
            special = _not_significant(inputs[name], quotes, inputs) if name == "p" else None
            nums[name] = special or _read(name, inputs[name], quotes)
    if rule == "f-against-p" and not {"df1", "df2"} <= nums.keys():
        if {"df1", "df2"} & nums.keys():
            raise CannotTell("only one of df1 and df2 is given")
        nums["sizes"] = _group_sizes(inputs, quotes)
    if rule == "sd-of-total-against-parts":
        listed = inputs.get("part_sds")
        parts = listed if isinstance(listed, list) else [inputs[k] for k in sorted(inputs) if _PART.match(k)]
        nums["parts"] = [_read(f"part {i}", part, quotes) for i, part in enumerate(parts, 1)]
        if len(nums["parts"]) < 2:
            raise CannotTell("fewer than two parts of the total are given")
    _sane(nums, quotes)
    if rule == RATIO_COUNTS:
        _sane_counts(nums, inputs, quotes)
    return nums


def _sane(nums: dict, quotes: list) -> None:
    """Refuse values outside what the named quantity can be; clip ranges to it."""
    for name in ("n", "n1", "n2", "low_score", "high_score"):
        if name in nums and not nums[name].exact:
            raise CannotTell(f"{name} is not printed as a plain whole number")
    for name in ("n", "n1", "n2", "df", "df1", "df2"):
        if name in nums and nums[name].value <= 0:
            raise CannotTell(f"{name} is not above 0")
    for name in ("df", "df1", "df2"):
        if name in nums and (nums[name].lo == -INF or nums[name].hi == INF):
            raise CannotTell(f"{name} is printed only as a bound")
    for name in ("b", "se"):
        if name in nums and INF in (-nums[name].lo if name == "b" else 0, nums[name].hi):
            raise CannotTell(f"{name} is printed only as a bound")
    for name in ("se", "sd", "f", "total_sd", "or"):
        if name in nums:
            if nums[name].value < 0:
                raise CannotTell(f"{name} is printed below 0")
            nums[name] = replace(nums[name], lo=max(nums[name].lo, Fraction(0)))
    for part in nums.get("parts", ()):
        if part.value < 0:
            raise CannotTell("the SD of a part is printed below 0")
    if "p" in nums:
        p = nums["p"]
        if not 0 <= p.value <= 1:
            raise CannotTell("p is not between 0 and 1")
        joined = " ".join(q for q in quotes if isinstance(q, str))
        if re.search(r"(?<![\d.])" + re.escape(p.text.lstrip("<>")) + r"\s*%", joined):
            raise CannotTell("p is printed as a percentage")
        nums["p"] = replace(p, lo=max(p.lo, Fraction(0)), hi=min(p.hi, Fraction(1)))


def _level(nums: dict, quotes: list) -> Fraction:
    """The stated level of the interval as a share, 95% where none is printed."""
    if "level" in nums:
        level = nums["level"].value
        level = level if level < 1 else level / 100
    else:
        found = {Fraction(m[1]) / 100 for q in quotes if isinstance(q, str) for m in _LEVEL.finditer(q)}
        if len(found) > 1:
            raise CannotTell("intervals of more than one level are quoted")
        level = found.pop() if found else Fraction(95, 100)
    if not Fraction(1, 2) <= level < 1:
        raise CannotTell("the level of the interval is not readable")
    return level


# ---------------------------------------------------------------- small helpers

def _meet(lo, hi, lo2, hi2) -> bool:
    """True when the two ranges touch, with a hair of slack for floating point."""
    def hair(x):
        return PAD * abs(x) + 1e-12 if abs(x) != INF else 0

    return lo - hair(lo) <= hi2 + hair(hi2) and lo2 - hair(lo2) <= hi + hair(hi)


def p_meets(ranges: list, p: Printed) -> bool:
    return any(_meet(lo, hi, float(p.lo), float(p.hi)) for lo, hi in ranges)


def tails(lo: float, hi: float) -> list:
    """The two-tailed range, one-tailed in the direction found, and one-tailed in the other direction."""
    return [(lo, hi), (lo / 2, hi / 2), (1 - hi / 2, 1 - lo / 2)]


def _ln(x) -> float:
    if x <= 0:
        return -INF
    return INF if x == INF else math.log(x)


def say(p: Printed) -> str:
    return f"p {p.text}" if p.text[:1] in "<>" or p.text == "ns" else f"p = {p.text}"


def number(x: float) -> str:
    return f"{float(x):.4g}"


def _result(ok: bool, why_not: str, why: str, **details) -> Result:
    return Result(FITS, why, details) if ok else Result(STANDS, why_not, details)


# ---------------------------------------------------------------- the rules, on numbers already read

def ratio_interval_p(nums: dict, level: Fraction, null=1, p_factor: int = 1) -> Result:
    """`null` is the value of no effect; `p_factor` 2 reads the printed p as one-tailed."""
    a, b, p = nums["low"], nums["high"], nums["p"]
    if a.value > b.value:
        a, b = b, a
    if null != 0 and a.value < 0:
        raise CannotTell("a limit of a ratio is printed below 0")
    if null != 0 and b.value == 0:
        raise CannotTell("both limits of the ratio are printed as 0")
    alpha = 1 - level
    p_lo, p_hi = p.lo * p_factor, min(p.hi * p_factor, 1)
    includes = a.hi < null < b.lo
    excludes = a.lo > null or b.hi < null
    p_below = p_hi < alpha or (p_hi == alpha and p.hi_open)
    p_above = p_lo > alpha or (p_lo == alpha and p.lo_open)
    shown = f"{a.text} to {b.text}"
    percent = f"{number(level * 100)}%"
    if not ((includes and p_below) or (excludes and p_above)):
        return Result(FITS, f"The {percent} interval {shown} and {say(p)} can agree about {null}.")
    # Two tests of one comparison need not agree close to the border: compare how far each puts the result from it.
    crit = dists.normal_isf(float(alpha) / 2)
    scale = _ln if null == 1 else (lambda x: float(x - null))
    zs = []
    for low in (a.lo, a.hi):
        for high in (b.lo, b.hi):
            low_, high_ = scale(low), scale(high)
            if INF in (abs(low_), abs(high_)):
                zs.append(crit)
            else:
                zs.append(abs(low_ + high_) / (high_ - low_) * crit if high_ > low_ else INF)
    z_p = [dists.normal_isf(float(x) / 2) for x in (p_hi, p_lo)]
    gap = z_p[0] - max(zs) if includes else min(zs) - z_p[1]
    if gap <= NEAR_Z:
        return Result(CANNOT, f"The {percent} interval {shown} and {say(p)} fall on different sides of {null} but so "
                              "near the border that two usual tests of one comparison could do the same.",
                      {"gap_in_z": gap})
    side = (f"includes {null}, which needs p of at least" if includes else f"excludes {null}, which needs p of at most")
    return Result(STANDS, f"The {percent} interval {shown} {side} {number(alpha)}, but {say(p)} is printed.",
                  {"gap_in_z": gap, "interval_includes_null": includes})


def estimate_outside_interval(nums: dict) -> Result:
    e, a, b = nums["estimate"], nums["low"], nums["high"]
    if a.value > b.value:
        a, b = b, a
    ok = e.hi >= a.lo and e.lo <= b.hi
    return _result(ok, f"The estimate {e.text} lies outside its own interval, {a.text} to {b.text}, at every value "
                       "inside rounding.",
                   f"The estimate {e.text} can lie inside its interval, {a.text} to {b.text}.")


def _df_range(x: Printed) -> tuple[float, float]:
    """A df printed whole may be a decimal one that was rounded; it is not taken below 1 for that reason."""
    return float(max(x.lo, min(x.value, 1))), float(x.hi)


def t_df(nums: dict) -> tuple[float, float]:
    if "df" in nums:
        return _df_range(nums["df"])
    if "n1" in nums and "n2" in nums:
        n1, n2 = int(nums["n1"].value), int(nums["n2"].value)
        if min(n1, n2) < 2:
            raise CannotTell("a group has fewer than two people")
        return float(min(n1, n2) - 1), float(n1 + n2 - 2)   # Welch's df lies between; the top is the pooled df
    raise CannotTell("neither df nor both group sizes are given")


def t_range(t: tuple, df: tuple) -> tuple[float, float]:
    """Two-tailed p over a range of |t| and of df: it falls as either rises."""
    return dists.t_two_tailed(float(t[1]), df[1]), dists.t_two_tailed(float(t[0]), df[0])


def t_against_p(nums: dict) -> Result:
    df, p = t_df(nums), nums["p"]
    lo, hi = t_range(nums["t"].size(), df)
    given = f"df {nums['df'].text}" if "df" in nums else f"groups of {nums['n1'].text} and {nums['n2'].text}"
    return _result(p_meets(tails(lo, hi), p),
                   f"t = {nums['t'].text} with {given} gives a two-tailed p between {number(lo)} and {number(hi)}, or "
                   f"half of that one-tailed, but {say(p)} is printed.",
                   f"t = {nums['t'].text} with {given} can give {say(p)}.", p_range=[lo, hi])


def f_range(f: tuple, df1: tuple, df2: tuple) -> tuple[float, float]:
    """Upper-tail p over ranges of F and both df. It is not monotone in the df, so each is stepped through."""
    def steps(lo, hi):
        return [lo + (hi - lo) * i / 4 for i in range(5)] if hi > lo else [lo]

    ps = [dists.f_sf(float(x), a, b) for x in set(f) for a in steps(*df1) for b in steps(*df2)]
    return min(ps) * 0.995, min(1.0, max(ps) * 1.005)


def one_way_dfs(k: int, people: int) -> tuple:
    return (float(k - 1),) * 2, (float(max(1, people - k - LOST_DF)), float(people - k))


def f_dfs(nums: dict) -> tuple:
    """df1 is taken as exact when printed whole; df2 may be a rounded one. From group sizes: k - 1, and N - k or up to
    LOST_DF fewer."""
    if "sizes" in nums:
        k = len(nums["sizes"])
        return one_way_dfs(k, int(sum(n.value for n in nums["sizes"])))
    df1 = nums["df1"]
    return ((float(df1.value),) * 2 if df1.exact else _df_range(df1)), _df_range(nums["df2"])


def f_against_p(nums: dict) -> Result:
    f, p = nums["f"], nums["p"]
    df1, df2 = f_dfs(nums)
    if "sizes" in nums:
        ranges = [f_range((f.lo, f.hi), df1, (float(d), float(d))) for d in range(int(df2[0]), int(df2[1]) + 1)]
        given = (f"F = {f.text} with groups of {', '.join(n.text for n in nums['sizes'])} (df {int(df1[0])} and every "
                 f"second df from {int(df2[0])} to {int(df2[1])}, since covariates or missing values can lower it)")
    else:
        ranges = [f_range((f.lo, f.hi), df1, df2)]
        given = f"F = {f.text} with df {nums['df1'].text} and {nums['df2'].text}"
    lo, hi = min(r[0] for r in ranges), max(r[1] for r in ranges)
    return _result(p_meets(ranges, p),
                   f"{given} gives p between {number(lo)} and {number(hi)}, but {say(p)} is printed.",
                   f"{given} can give {say(p)}.", p_range=[lo, hi])


def wald_p_ranges(w: tuple, tail: int | None = None) -> list:
    """Every p that a Wald statistic can give, read as a chi-square on 1 df and as a z: two-tailed and one-tailed in the
    direction found, or only the one of `tails` asked for."""
    out = []
    for lo, hi in ((math.sqrt(w[0]), math.sqrt(w[1])), w):
        ranges = tails(2 * dists.normal_sf(float(hi)), 2 * dists.normal_sf(float(lo)))
        out += ranges[:2] if tail is None else [ranges[tail]]
    return out


def _limit_states(nums: dict, crit: float) -> list[tuple[str, str, str]]:
    """Are the printed limits b -/+ z*SE, or the exponentials of that? Both limits are read on the same scale, the one
    that suits the printed numbers better."""
    b, se = nums["b"], nums["se"]
    limits = [k for k in ("low", "high") if k in nums]
    near, far = crit * float(se.lo), crit * Z_ROUNDING * float(se.hi)
    choices = []
    for scale in (_ln, float):
        if scale is _ln and any(nums[k].value < 0 for k in limits):
            continue
        states = []
        for k in limits:
            # The distance from b to the limit, outwards, over every value inside rounding.
            ends = [(float(x) - scale(y)) * (1 if k == "low" else -1) for x in (b.lo, b.hi)
                    for y in (nums[k].lo, nums[k].hi)]
            lo, hi = min(ends), max(ends)
            states.append("fits" if _meet(lo, hi, near, far) else
                          "open" if _meet(lo, hi, HALF_WIDTHS[0] * near, HALF_WIDTHS[1] * far) else "fails")
        choices.append((states.count("fails"), states.count("open"), states))
    states = min(choices, key=lambda c: c[:2])[2]
    return [(k, state, f"the {k} limit {nums[k].text} is not b {'-' if k == 'low' else '+'} z*SE, or its exponential, "
                       f"for b = {b.text} and SE = {se.text}") for k, state in zip(limits, states)]


def coefficient_identities(nums: dict, level: Fraction, k: float = 1.0) -> list[tuple[str, str, str]]:
    """(identity, "fits" / "fails" / "open", sentence) for each identity that the inputs allow. `k` is the number the
    coefficient is multiplied by before the exponential is taken (1 as planned; ln 10 for a base-10 logarithm)."""
    out = []
    scaled = dict(nums)
    if "b" in nums:
        scaled["b"] = nums["b"].scaled(Fraction(k))
    if "se" in nums:
        scaled["se"] = nums["se"].scaled(abs(Fraction(k)))
    if {"b", "se", "wald"} <= nums.keys():
        b, se, w = nums["b"].size(), nums["se"], nums["wald"].size()
        lo, hi = float(b[0] / se.hi) if se.hi != INF else 0.0, (float(b[1] / se.lo) if se.lo > 0 else INF)
        ok = _meet(lo, hi, *map(float, w)) or _meet(lo * lo, hi * hi, *map(float, w))
        out.append(("wald", "fits" if ok else "fails",
                    f"the Wald statistic {nums['wald'].text} is neither b/SE nor its square for b = {nums['b'].text} "
                    f"and SE = {se.text}"))
    if {"b", "or"} <= nums.keys():
        ratio, b = nums["or"], scaled["b"]
        ok = _meet(_ln(ratio.lo), _ln(ratio.hi), float(b.lo), float(b.hi))
        out.append(("or", "fits" if ok else "fails",
                    f"the odds ratio {ratio.text} is not the exponential of b = {nums['b'].text}"))
    if {"b", "se"} <= nums.keys() and {"low", "high"} & nums.keys():
        out += _limit_states(scaled, dists.normal_isf(float(1 - level) / 2))
    if {"wald", "p"} <= nums.keys():
        ok = p_meets(wald_p_ranges(nums["wald"].size()), nums["p"])
        out.append(("p", "fits" if ok else "fails",
                    f"{say(nums['p'])} is not the p of a Wald statistic of {nums['wald'].text} on 1 df"))
    return out


def coefficient_se_wald_or(nums: dict, level: Fraction, k: float = 1.0) -> Result:
    found = coefficient_identities(nums, level, k)
    states = {name: state for name, state, _ in found}
    failed = [text for _, state, text in found if state == "fails"]
    if failed:
        text = "; ".join(failed)
        return Result(STANDS, text[0].upper() + text[1:] + ".", {"identities": states})
    if not found:
        raise CannotTell("the inputs given do not share an identity")
    if "open" in states.values():
        return Result(CANNOT, "The printed limits are not b -/+ z*SE, but an interval built by another usual method "
                              "could have them.", {"identities": states})
    return Result(FITS, "Every identity that the printed numbers allow can hold.", {"identities": states})


def sd_of_total_against_parts(nums: dict, part_factor: float = 1.0, total_factor: float = 1.0) -> Result:
    total, parts = nums["total_sd"], nums["parts"]
    low = float(total.lo) * total_factor
    most = sum(float(part.hi) for part in parts) * part_factor
    shown = " + ".join(part.text for part in parts)
    return _result(low <= most * (1 + 1e-12),
                   f"The SD of the total, {total.text}, is larger than the SDs of its parts added up ({shown}), which "
                   "is the most it can be.",
                   f"The SD of the total, {total.text}, is not above the sum of its parts' SDs ({shown}).",
                   smallest_total=low, largest_sum=most)


MAX_N = 100_000


def whole_numbers_exist(mean: tuple, sd: tuple, n: int, low: int, high: int) -> bool:
    """Can n whole numbers from low to high have a mean and an SD (n - 1 or n below the line) in these ranges?

    For a total S, the sum of squares Q runs from the most even split to the most extreme one and always has the parity
    of S. A few Q near the extreme end cannot be reached; they are counted as possible, the paper's way."""
    mean = (max(Fraction(mean[0]), low), min(Fraction(mean[1]), high))
    if mean[0] > mean[1] or n < 1:
        return False
    sd_lo, sd_hi = max(sd[0], Fraction(0)) ** 2, sd[1] ** 2
    for total in range(math.ceil(n * mean[0]), math.floor(n * mean[1]) + 1):
        base, rest = divmod(total, n)
        q_min = n * base * base + rest * (2 * base + 1)
        if high > low:
            tops, left = divmod(total - n * low, high - low)
            q_max = tops * high * high + (n - tops) * low * low + (left * left + 2 * left * low if left else 0)
        else:
            q_max = q_min
        for d in {n - 1, n} - {0}:
            lo = max(q_min, math.ceil(sd_lo * d + Fraction(total * total, n)))
            hi = min(q_max, math.floor(sd_hi * d + Fraction(total * total, n)))
            lo += (lo - total) % 2
            if lo <= hi:
                return True
    return False


def whole_number_mean_sd(nums: dict, sd: tuple | None = None, n: int | None = None, low: int | None = None,
                         high: int | None = None, steps: int = 1) -> Result:
    """`steps` 2 allows scores in halves."""
    m, s = nums["mean"], nums["sd"]
    n = int(nums["n"].value) if n is None else n
    low = int(nums["low_score"].value) if low is None else low
    high = int(nums["high_score"].value) if high is None else high
    if low > high:
        raise CannotTell("the lowest score is above the highest")
    if n < 2 or n > MAX_N or INF in (abs(m.lo), abs(m.hi)) or s.hi == INF:
        raise CannotTell("the mean, the SD or n cannot be used")
    sd = (s.lo, s.hi) if sd is None else sd
    ok = whole_numbers_exist((m.lo * steps, m.hi * steps), (sd[0] * steps, sd[1] * steps), n, low * steps,
                             high * steps)
    shown = f"mean {m.text} and SD {s.text}"
    return _result(ok, f"No {n} whole-number scores from {low} to {high} have a {shown}, at any value inside rounding.",
                   f"{n} whole-number scores from {low} to {high} can have a {shown}.")


def table_of(nums: dict) -> tuple:
    return tuple(int(nums[name].value) for name in COUNTS)


def crude_ratios(table: tuple) -> tuple[Fraction, Fraction]:
    """The odds ratio and the risk ratio of a, b (with and without the outcome) against c, d."""
    a, b, c, d = table
    return Fraction(a * d) / Fraction(b * c), Fraction(a * (c + d)) / Fraction(c * (a + b))


def ratio_meets(table: tuple, estimate: Printed) -> list[bool]:
    """Can the printed ratio be the odds ratio, and can it be the risk ratio, of a table of whole numbers above 0? Ends
    count as inside. Multiplied out, so exact. An end of the printed range is a float only when it is infinite."""
    a, b, c, d = table
    lo, hi = estimate.lo, estimate.hi
    return [(isinstance(lo, float) or lo.numerator * bottom <= top * lo.denominator)
            and (isinstance(hi, float) or top * hi.denominator <= hi.numerator * bottom)
            for top, bottom in ((a * d, b * c), (a * (c + d), c * (a + b)))]


def _woolf_fits(nums: dict, table: tuple, which: int, crit: float) -> bool:
    """Can the printed limits be the Wald limits, on the log scale, of the odds ratio (0) or the risk ratio (1)?"""
    a, b, c, d = table
    centre = _ln(crude_ratios(table)[which])
    se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d if which == 0 else 1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    limits = {name: nums[name] for name in ("low", "high") if name in nums}
    if len(limits) == 2 and limits["low"].value > limits["high"].value:
        limits = {"low": limits["high"], "high": limits["low"]}
    for name, x in limits.items():
        ends = [math.exp(centre + (-1 if name == "low" else 1) * z * se) for z in (crit, crit * Z_ROUNDING)]
        slack = float(LIMIT_SHARE)
        lo = min(min(ends) * (1 - slack), min(ends) - LIMIT_UNITS * float(x.unit))
        hi = max(max(ends) * (1 + slack), max(ends) + LIMIT_UNITS * float(x.unit))
        printed = (float(x.lo), float(x.hi)) if INF in (abs(x.lo), abs(x.hi)) else (float(x.value),) * 2
        if not _meet(lo, hi, *printed):
            return False
    return True


def _places_of(x: Printed) -> int:
    return len(str(x.unit.denominator)) - 1


def _decimal(x: Fraction, places: int) -> str:
    """x to so many decimals, half up, and to as many more as give it two digits that are not leading zeros."""
    while x * 10 ** places < 10:
        places += 1
    whole = math.floor(x * 10 ** places + Fraction(1, 2))
    return f"{whole // 10 ** places}.{whole % 10 ** places:0{places}d}"


def crude_texts(nums: dict) -> tuple[str, str, str]:
    """The odds ratio and the risk ratio of the printed counts, and the ratio as printed."""
    places = max(2, _places_of(nums["estimate"]))
    odds, risk = crude_ratios(table_of(nums))
    return _decimal(odds, places), _decimal(risk, places), nums["estimate"].text


def ratio_against_counts(nums: dict, level: Fraction) -> Result:
    """Only the ratio itself can make the claim stand. Limits that are not Woolf's are left open: exact, score, profile
    and robust limits, and those of a model with clusters, can lie far from them."""
    table = table_of(nums)
    odds, risk, shown = crude_texts(nums)
    counts = "{}, {}, {} and {}".format(*(nums[name].text for name in COUNTS))
    given = f"The counts {counts} give a crude odds ratio of {odds} (risk ratio {risk})"
    fitting = [which for which, ok in enumerate(ratio_meets(table, nums["estimate"])) if ok]
    if not fitting:
        return Result(STANDS, f"{given}, but {shown} is printed.")
    if {"low", "high"} & nums.keys() and min(table) >= FEW:
        crit = dists.normal_isf(float(1 - level) / 2)
        if not any(_woolf_fits(nums, table, which, crit) for which in fitting):
            return Result(CANNOT, f"{given}, and {shown} can be one of these, but the printed interval is not the "
                                  "usual one for these counts; another method or model could have it.")
    return Result(FITS, f"{given}, and {shown} can be one of these.")


# ---------------------------------------------------------------- the one entry point

def decide(rule: str, nums: dict, quotes: list) -> Result:
    """The rule applied to numbers already read. Raises CannotTell."""
    if rule == "ratio-interval-p":
        return ratio_interval_p(nums, _level(nums, quotes))
    if rule == "coefficient-se-wald-or":
        return coefficient_se_wald_or(nums, _level(nums, quotes))
    if rule == RATIO_COUNTS:
        return ratio_against_counts(nums, _level(nums, quotes))
    return {"estimate-outside-interval": estimate_outside_interval, "t-against-p": t_against_p,
            "f-against-p": f_against_p, "sd-of-total-against-parts": sd_of_total_against_parts,
            "whole-number-mean-sd": whole_number_mean_sd}[rule](nums)


RULES = tuple(_NEEDED)


def _need_proof(inputs: dict, quotes: list, xml: str | None) -> None:
    try:
        crude_table.prove(inputs, quotes, xml)
    except crude_table.Unproved as reason:
        raise CannotTell(f"not proved by the table: {reason}") from None


def check(rule: str, inputs: dict, quotes: list[str], xml: str | None = None) -> Result:
    """Do the printed numbers of one claim fit together? Never raises on a badly formed claim.

    `xml` is the paper's JATS XML. Only ratio-against-counts uses it: without it, or when the paper's own table does not
    show that the ratio is the crude one of the counts, that rule never answers "stands"."""
    if rule not in RULES:
        return Result(CANNOT, f"There is no rule named {rule!r}.")
    try:
        nums = read_inputs(rule, inputs, quotes)
        result = decide(rule, nums, list(quotes))
        if rule == RATIO_COUNTS and result.answer == STANDS:
            _need_proof(inputs, list(quotes), xml)
    except CannotTell as reason:
        text = str(reason)
        return Result(CANNOT, text[0].upper() + text[1:] + ".")
    ranges = {name: [None if abs(end) == INF else float(end) for end in (x.lo, x.hi)]
              for name, x in nums.items() if name not in ("parts", "sizes")}
    return replace(result, details={**result.details, "ranges": ranges})

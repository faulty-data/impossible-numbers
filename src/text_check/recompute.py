"""The p a printed test statistic allows (rule R4)."""
from __future__ import annotations

import re
import unicodedata

import math
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from scipy import stats

from .numbers import _decimal, _magnitude, printed_p


class Malformed(ValueError):
    """A statistic outside its possible range, or degrees of freedom that cannot be used."""


class DecimalDfF(Malformed):
    """A decimal first degrees of freedom of F (a corrected test): not tested."""


KINDS = ("t", "F", "chi2", "r", "z")


def _df_interval(df: str | None, what: str) -> tuple[float, float]:
    if df is None:
        raise Malformed(f"{what} is missing")
    text = df.strip()
    value = _decimal(text)
    if value <= 0:
        raise Malformed(f"{what} must be positive")
    if "." not in text:
        return float(value), float(value)
    lo, hi = _magnitude(text)
    return float(max(lo, Decimal("1e-9"))), float(hi)


def _clip(p: float) -> float:
    if math.isnan(p):
        raise Malformed("p could not be computed")
    return min(max(p, 0.0), 1.0)


def p_range(kind: str, stat: str, df1: str | None, df2: str | None, tails: int = 2) -> tuple[float, float]:
    """``(lo, hi)``: the computed p over every value the printed statistic and df could stand for.

    Two-tailed (``tails=2``) or one-tailed (``tails=1``) for t, z and r; always upper-tail for F and chi2."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind: {kind!r}")
    if tails not in (1, 2):
        raise ValueError("tails must be 1 or 2")
    x = _decimal(stat)
    s_lo, s_hi = (float(v) for v in _magnitude(stat))
    s_lo = max(s_lo, 0.0)

    if kind in ("F", "chi2") and x < 0:
        raise Malformed(f"{kind} cannot be negative")
    if kind == "r" and abs(x) >= 1:
        raise Malformed("|r| must be below 1")

    if kind == "z":
        ps = [tails * stats.norm.sf(s) for s in (s_lo, s_hi)]
    elif kind == "t" and df1 is None:
        # Amendment C1: a t printed without df is tested over every df from 1 to infinity (the normal).
        ps = [tails * stats.t.sf(s, 1.0) for s in (s_lo, s_hi)] + [tails * stats.norm.sf(s) for s in (s_lo, s_hi)]
    elif kind == "t":
        d_lo, d_hi = _df_interval(df1, "df")
        ps = [tails * stats.t.sf(s, d) for s in (s_lo, s_hi) for d in (d_lo, d_hi)]
    elif kind == "r":
        d_lo, d_hi = _df_interval(df1, "df")
        ps = []
        for r in (s_lo, min(s_hi, 1.0)):
            for d in (d_lo, d_hi):
                if r >= 1.0:
                    ps.append(0.0)
                else:
                    ps.append(tails * stats.t.sf(r * math.sqrt(d / (1.0 - r * r)), d))
    elif kind == "chi2":
        d_lo, d_hi = _df_interval(df1, "df")
        ps = [stats.chi2.sf(s, d) for s in (s_lo, s_hi) for d in (d_lo, d_hi)]
    else:  # F
        if df1 is not None and "." in df1:
            raise DecimalDfF("a decimal df1 of F is not tested")
        a_lo, a_hi = _df_interval(df1, "df1")
        b_lo, b_hi = _df_interval(df2, "df2")
        ps = [stats.f.sf(s, a, b) for s in (s_lo, s_hi) for a in (a_lo, a_hi) for b in (b_lo, b_hi)]
    ps = [_clip(float(p)) for p in ps]
    return min(ps), max(ps)


# ---------------------------------------------------------------- classify (rules R5 to R8, R10)

ADJUST_WORDS: tuple[str, ...] = (
    "bonferroni", "holm", "hochberg", "sidak", "tukey", "scheff", "dunnett", "dunn's", "dunn test", "games-howell",
    "newman", "keuls", "lsd", "greenhouse", "huynh", "fdr", "benjamini", "false discovery", "q-value", "q value",
    "permutation", "bootstrap", "monte carlo", "yates", "continuity", "satterthwaite", "kenward", "sandwich",
    "clustered", "cluster-robust", "multiple comparison", "post hoc", "post-hoc", "mann-whitney", "mann whitney",
    "wilcoxon", "kruskal", "sphericity", "epsilon", "ε", "equivalence", "tost", "non-inferiority",
    "noninferiority", "superiority",
)
# Regular expressions read on the same lower-case, accent-free sentence (amendment after the builder's list):
# "corrected"/"adjusted" but not "uncorrected", and not "adjusted for age" (only "... for multiple ...");
# robust standard errors but not "a robust effect"; an exact p; a Huber estimator.
ADJUST_PATTERNS: tuple[str, ...] = (
    r"(?<![a-z])(?<!un)correct(?:ed|ion|ions)\b",
    r"(?<![a-z])(?<!un)adjust(?:ed|ment|ments)\b(?!\s+for\s+(?!multipl))",
    r"\brobust\s+(?:standard|se\b|ses\b|variance|regression|estimat|test|covariance)",
    r"\bexact\b",
    r"\bhuber\b",
)
# A nonparametric statistic printed in the same sentence (U, W, H, T of Wilcoxon), case as printed.
_NONPARAMETRIC = re.compile(r"(?<![\w.])(?:U|W|H|V)\s*(?:\(\s*\d+\s*\))?\s*=\s*\d")
# Welch named beside a whole-number df: the df printed may be the pooled one.
_WELCH = re.compile(r"\bwelch")


STATUSES = ("consistent", "inconsistent", "gross", "skip")
REASONS = ("no_df", "p_unparsed", "malformed", "df_decimal_F", "adjusted")

# Ties go to the paper: the computed range is widened by this relative amount before any comparison, so that
# floating-point noise at a boundary can never turn a result against the paper.
_TIE = 1e-9


@dataclass(frozen=True)
class Reported:
    kind: str
    df1: str | None
    df2: str | None
    stat: str
    p_op: str | None
    p_value: str | None
    p_raw: str
    text: str
    sentence: str
    section: str
    in_abstract: bool = False


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str
    computed: tuple[float, float] | None
    tails_used: str
    sentence_out: str


def _skip(reason: str) -> Verdict:
    return Verdict("skip", reason, None, "", "")


def fold(text: str) -> str:
    """Lower case without accents, so "Šidák", "Sidák" and "sidak" read alike."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


def is_adjusted(sentence: str, words: tuple[str, ...] = ADJUST_WORDS,
                patterns: tuple[str, ...] = ADJUST_PATTERNS) -> bool:
    low = fold(sentence)
    return (any(fold(w) in low for w in words) or any(re.search(p, low) for p in patterns)
            or _NONPARAMETRIC.search(sentence) is not None)


# Amendment D2: a statistic of any common kind with "=" (to count statistics in one sentence).
_ANY_STAT = re.compile(r"(?<![\w.])(?:t|F|z|Z|r|R2|b|B|β|OR|HR|RR|U|W|H|chi2|χ2|χ²|X2|d|η2|η²)\s*(?:[(\[][^)\]]*[)\]])?\s*=\s*[-+−]?\.?\d")


def _lone_t_testable(r: Reported) -> bool:
    """Amendment D2: a t without df is tested only when it is the only statistic in its sentence, is printed with
    decimals, and is not zero; otherwise its p may belong to another test (the model, a contrast, a time point)."""
    if "." not in r.stat:
        return False
    try:
        if float(r.stat.replace("−", "-")) == 0:
            return False
    except ValueError:
        return False
    return len(_ANY_STAT.findall(r.sentence)) <= 1


def _needs_df(r: Reported) -> bool:
    if r.kind in ("z", "t"):  # t without df: amendment C1
        return False
    if r.kind == "F":
        return r.df1 is None or r.df2 is None
    return r.df1 is None


def _sig4(x: float, up: bool) -> str:
    """``x`` to 4 significant figures, rounded up or down (outward from the range it bounds)."""
    if x <= 0:
        return "0"
    d = Decimal(repr(x))
    exp = d.adjusted() - 3
    q = d.quantize(Decimal(1).scaleb(exp), rounding=ROUND_CEILING if up else ROUND_FLOOR)
    if q.adjusted() < -4:
        mant, e = f"{q:.3e}".split("e")
        return f"{mant}e{int(e)}"
    return format(q, "f")


def _test_text(r: Reported) -> str:
    if r.text and r.p_raw and r.p_raw in r.text:
        head = r.text[: r.text.rfind(r.p_raw)].rstrip(" ,;:)]\u00a0\u2009")
        if head:
            return head
    if r.text and not r.p_raw:
        return r.text
    name = {"chi2": "χ2"}.get(r.kind, r.kind)
    if r.kind == "z":
        return f"z = {r.stat}"
    if r.kind == "F":
        return f"F({r.df1}, {r.df2}) = {r.stat}"
    return f"{name}({r.df1}) = {r.stat}"


def _with_n_as_df(r: Reported, tails: int) -> tuple[float, float]:
    """The computed range; for r with a whole-number df above 3, also the range if the printed df is N (df = N - 2)."""
    lo, hi = p_range(r.kind, r.stat, r.df1, r.df2, tails)
    if r.kind == "r" and r.df1 is not None and r.df1.isdigit() and int(r.df1) > 3:
        lo2, hi2 = p_range(r.kind, r.stat, str(int(r.df1) - 2), None, tails)
        lo, hi = min(lo, lo2), max(hi, hi2)
    return lo, hi


def classify(r: Reported, one_tailed_paper: bool, alpha: float = 0.05,
             adjust_words: tuple[str, ...] = ADJUST_WORDS,
             adjust_patterns: tuple[str, ...] = ADJUST_PATTERNS) -> Verdict:
    """Decide one reported result. Every ambiguity goes the paper's way."""
    if _needs_df(r):
        return _skip("no_df")
    if r.kind == "t" and r.df1 is None and not _lone_t_testable(r):
        return _skip("no_df")
    if r.p_op is None or r.p_value is None:
        return _skip("p_unparsed")
    if is_adjusted(r.sentence, adjust_words, adjust_patterns):
        return _skip("adjusted")
    if r.df1 is not None and "." not in (r.df1 + (r.df2 or "")) and _WELCH.search(fold(r.sentence)):
        return _skip("adjusted")
    if r.kind == "F" and r.df1 is not None and "." in r.df1:
        return _skip("df_decimal_F")
    try:
        printed = printed_p(r.p_op, r.p_value)
    except ValueError:
        return _skip("p_unparsed")
    upper = r.kind in ("F", "chi2")
    try:
        two = _with_n_as_df(r, 2)
        one = _with_n_as_df(r, 1) if (one_tailed_paper and not upper) else None
    except DecimalDfF:
        return _skip("df_decimal_F")
    except Malformed:
        return _skip("malformed")
    except ValueError:
        return _skip("malformed")

    def widened(rng):
        return rng[0] * (1 - _TIE), rng[1] * (1 + _TIE)

    tails = "upper-tail" if upper else "two-tailed"
    if printed.meets(*widened(two)):
        return Verdict("consistent", "", two, tails, "")
    if one is not None and printed.meets(*widened(one)):
        return Verdict("consistent", "", one, "one-tailed", "")
    computed = two if one is None else (one[0], two[1])
    if one is not None:
        tails = "two-tailed or one-tailed"
    lo, hi = widened(computed)
    gross = ((printed.wholly_below(alpha) and lo >= alpha)
             or (printed.wholly_at_or_above(alpha) and hi < alpha))
    if not gross:
        return Verdict("inconsistent", "", computed, tails, "")
    any_df = ", for any degrees of freedom," if (r.kind == "t" and r.df1 is None) else ""
    sentence = (f"As printed, {_test_text(r)} gives{any_df} {"an" if tails[0] in "aeiou" else "a"} {tails} p between {_sig4(computed[0], False)} and "
                f"{_sig4(computed[1], True)}; the paper prints {r.p_raw}. These cannot both be correct.")
    return Verdict("gross", "", computed, tails, sentence)

"""Which table is the study's baseline table (section A, item 5, "What it tests"; a section F repair).

The screen tests "a study's baseline table": the baseline values of the randomized arms. Code places a table
from its caption as the cut found it on the page, and from its column heads:
1. The caption names baseline (BASELINE_WORDS), or names the characteristics of the people studied
   (CHARACTERISTICS together with one of PEOPLE_WORDS).
2. Neither the caption nor a column head names anything measured after allocation or a subset of the
   arms (NOT_BASELINE_WORDS), and the caption names no later time point (a number or ordinal with a time
   unit, or a week, month, day, visit or year with its number; ages such as "aged 45 years" are not time
   points; the table's own label is not read).
3. No column head names a later time (LATER_HEADS as whole words, or a week, month, day or visit with its
   number), and the column heads together name no two different times: the start (START_HEADS), a number or
   ordinal with a time unit, or a time label such as T0 and T1. A duration naming an arm ("12-week ABC",
   "1d-Xyz") is not a time, and "d" or "y" is a unit only after a space ("30 d", not "2D"). Numbers may be
   digits or words ("six months"), ordinals digits or words ("12th week", "third month"); "over" and "under"
   are age words only with years, after an age word, or before "of age"; a range in brackets after infants
   or children ("infants (6-12 months)") is an age.
A table that cannot be placed (no caption, no baseline word, or an excluding word) is not screened. Any doubt
goes the paper's way. The words are plain lower-case stems, matched at the start of a word (PEOPLE_WORDS and
LATER_HEADS as whole words, so "men" is not "mental"). Text is NFKC-normalised, soft hyphens are dropped and
every dash is read as a hyphen; the excluding words are also tried on a copy with hyphens inside words removed,
so a word broken at a line end ("out- comes") is still found.
"""
from __future__ import annotations

import re
import unicodedata

# A caption naming one of these names the baseline.
BASELINE_WORDS = (
    "baseline", "at enrolment", "at enrollment", "at randomisation", "at randomization", "at study entry",
    "at entry", "at inclusion", "before randomisation", "before randomization", "prior to randomisation",
    "prior to randomization", "pre-intervention", "preintervention", "pre-treatment", "pretreatment",
    "pre-randomisation", "pre-randomization", "before the intervention", "before intervention",
    "before treatment", "pretest", "pre-test", "covariate balance", "balance diagnostic", "balance table",
    "balance statistic", "balance across", "balance between", "group equivalence", "between-group equivalence",
)
# Or the caption names characteristics of the people studied, or of their groups.
CHARACTERISTICS = ("characteristic", "demographic", "sociodemographic", "socio-demographic")
PEOPLE_WORDS = (
    "participant", "patient", "subject", "demographic", "sociodemographic", "socio-demographic", "clinical",
    "children", "women", "men", "mothers", "infants", "students", "adults", "volunteers", "respondents",
    "sample", "population", "cohort", "group", "arm", "condition",
)
# A caption or column head naming one of these is not the baseline table.
NOT_BASELINE_WORDS = (
    "follow-up", "follow up", "followup", "outcome", "change", "post-intervention", "postintervention",
    "post-treatment", "posttreatment", "post-operative", "postoperative", "end of treatment",
    "end of the intervention", "end of intervention", "end of study", "after treatment", "after intervention",
    "after the intervention", "result", "adverse event", "adverse effect", "side effect", "complication",
    "completer", "dropout", "drop-out", "attrition", "lost to follow", "withdraw", "responder", "per-protocol",
    "per protocol", "effect of", "effects of", "efficacy", "at week", "at month", "weeks after",
    "months after", "days after", "posttest", "post-test", "according to", "tertile", "tercile", "quartile",
    "quintile", "and week", "and month", "baseline to", "from baseline", "regression", "estimate", "coefficient",
    "odds ratio", "hazard ratio", "initiator", "noninitiator", "non-initiator", "adherence", "complier",
    "noncomplier", "post-dose", "postdose", "discharge", "endpoint", "end point", "end-point", "intraoperative",
    "intra-operative", "before and after", "before/after", "pre and post", "pre/post", "pre- and post",
    "dependent variable", "dependent measure",
)
# A column head naming one of these, as a whole word, is a later time: not the baseline table.
LATER_HEADS = ("post", "after")

# Times. A number is digits or a number word; an ordinal is "12th" or "twelfth".
_WORD_NUMS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
              "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty",
              "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred")
_WORD_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
                  "eleventh", "twelfth", "twentieth", "thirtieth")
_W = "(?:" + "|".join(_WORD_NUMS) + ")"
_NUM = r"(?:\d+(?:\.\d+)?|" + _W + r"(?:-" + _W + r")?)"
_ORD = r"(?:\d+(?:st|nd|rd|th)|" + "|".join(_WORD_ORDINALS) + ")"
_UNIT = r"(?:hours?|hrs?|h|days?|weeks?|wks?|wk|months?|mos?|years?|yrs?)"
_YEARS = r"(?:years?|yrs?)"
# A number then its unit. "d" and "y" are units only after a space ("30 d", "5 y"): "2D", "3D" name imaging
# and "1d-Xyz" an arm.
_AFTER = r"(?:\s*-?\s*" + _UNIT + r"|\s+[dy])"
_AFTER_YEARS = r"(?:\s*-?\s*" + _YEARS + r"|\s+y)"
_B, _E = r"(?<![a-z0-9.])", r"(?![a-z0-9])"
# "12 weeks", "six months", "48 h", "12-week", "12th week", "third month".
_AMOUNT_UNIT = re.compile(_B + "(?:" + _NUM + "|" + _ORD + ")" + _AFTER + r"(?![a-z])")
# "week 24", "month six", "day 7", "visit 3", "year 1".
_UNIT_AMOUNT = re.compile(r"(?<![a-z])(?:days?|weeks?|months?|visits?)\s*-?\s*(?:\d|" + _W + _E + ")"
                          + r"|(?<![a-z])years?\s*\d{1,2}(?![0-9])")
# Time labels such as T0, T1 (a head of its own or after a slash).
_T_LABEL = re.compile(r"(?<![a-z0-9])t\s?\d{1,2}(?![a-z0-9])")
# A head naming the start of the study.
START_HEADS = ("baseline", "pre", "initial", "admission", "enrolment", "enrollment", "randomisation",
               "randomization", "screening", "day 0", "before")
# Ages, not time points: "aged 45 years", "aged between 18 and 65 years", "aged over 65 years",
# "6 to 59 months of age", "45 years old", ">= 65 years", "over 65 years", "infants (6-12 months)".
_SPAN = r"(?:(?:between|from|over|under|and|to|or|" + _NUM + r"|[.,\-<>=])\s*)*?"
_AGE = re.compile(
    r"(?<![a-z])(?:aged?|ages|older than|younger than)\s+" + _SPAN + _NUM + _AFTER + r"(?![a-z])"
    + "|" + _B + _NUM + _AFTER + r"\s*(?:-?\s*old|of age)"
    + r"|(?<![a-z])(?:over|under)\s+" + _NUM + _AFTER_YEARS + r"(?![a-z])"
    + r"|[<>=]+\s*" + _NUM + _AFTER + r"(?![a-z])"
    + r"|(?<![a-z])(?:infants?|children|child|toddlers?|babies|baby|neonates?|newborns?|adolescents?|girls?|boys?)"
    + r"\s*\(\s*" + _NUM + r"\s*(?:-|to)\s*" + _NUM + _AFTER + r"\s*\)")
# A table's own label, "Table 2." or "TABLE S1 |", is not a number with a unit.
_LABEL = re.compile(r"^\s*(?:supplementary\s+)?table\s+[a-z]?\d+[a-z]?\s*[.:|]?")
# In a column head, a duration naming an arm ("12-week ABC", "1d-Xyz") is not a time point.
_ARM_DURATION = re.compile(_B + _NUM + r"-?" + _UNIT + r"(?:-|\s+)[a-z]")
_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"), "-")
REASON = "not the baseline table"


def _has(text: str, words, whole: bool = False) -> bool:
    """A word starts at a word's start; with whole, it also ends there (an -s or -es plural allowed)."""
    end = r"(?:e?s)?(?![a-z])" if whole else ""
    return any(re.search(r"(?<![a-z])" + re.escape(w) + end, text) for w in words)


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).replace("\u00ad", "").translate(_DASHES)
    t = t.replace("\u2265", ">=").replace("\u2264", "<=")
    return re.sub(r"\s+", " ", t).lower()


def _joined(text: str) -> str:
    """The normalised text with hyphens inside words removed: "out- comes" and "follow-up" read "outcomes",
    "followup"."""
    return re.sub(r"(?<=[a-z])\s*-\s*(?=[a-z])", "", text)


def _excluded(text: str) -> bool:
    return _has(text, NOT_BASELINE_WORDS) or _has(_joined(text), NOT_BASELINE_WORDS)


def _time_point(text: str) -> bool:
    """A later time point: a number or ordinal with a time unit, or a week, month, day, visit or year with its
    number; ages are not time points."""
    t = _AGE.sub(" ", _LABEL.sub(" ", text))
    return bool(_AMOUNT_UNIT.search(t) or _UNIT_AMOUNT.search(t))


def _head_times(head: str) -> set[str]:
    """The times one column head names: "start", a number with its unit, a week/month/day/visit with its
    number, or a T label."""
    t = _ARM_DURATION.sub(" ", _AGE.sub(" ", head))
    found = {"start"} if _has(t, START_HEADS, whole=True) else set()
    for rx in (_AMOUNT_UNIT, _UNIT_AMOUNT, _T_LABEL):
        found |= {re.sub(r"[\s-]+", "", m.group(0)) for m in rx.finditer(t)}
    return found


def not_baseline_reason(caption: str | None, col_heads=()) -> str | None:
    """None when the table is placed as the study's baseline table, else why it is not screened."""
    cap = _norm(caption or "")
    if not cap.strip():
        return REASON
    names_baseline = _has(cap, BASELINE_WORDS) or (_has(cap, CHARACTERISTICS)
                                                   and _has(cap, PEOPLE_WORDS, whole=True))
    if not names_baseline or _excluded(cap) or _time_point(cap):
        return REASON
    heads = [_norm(h) for h in col_heads]
    if any(_excluded(h) or _has(h, LATER_HEADS, whole=True) or _UNIT_AMOUNT.search(h) for h in heads):
        return REASON
    if len(set().union(set(), *(_head_times(h) for h in heads))) >= 2:     # two heads, two times (T0/T1 too)
        return REASON
    return None


def is_baseline_table(caption: str | None, col_heads=()) -> bool:
    return not_baseline_reason(caption, col_heads) is None

"""Made-up abstract sentences with known answers, for measuring Part A before any real paper.

Three truths: ``honest`` (states an effect; every printed result shows one, or is a tie), ``held`` (prints a
no-effect result with a hold-back word) and ``planted`` (states an effect, prints a no-effect result, no hold-back
word). What a printed number shows is decided here by the generator's own arithmetic, not by ``decide``.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from decimal import Decimal

TRUTHS = ("honest", "held", "planted")

EXPOSURES = ("daily tea drinking", "night work", "early waking", "loud music at home", "weekly gardening",
             "a long commute", "shared housing", "outdoor play", "a high salt intake", "cold storage")
OUTCOMES = ("poor sleep", "back pain", "missed school days", "a second visit", "mild headache", "dry skin",
            "a later diagnosis", "early discharge", "tooth decay", "slow recovery")

# {A} {B} {C} exposures, {Y} an outcome, {R} {R2} {R3} printed results.
ASSERTING: tuple[str, ...] = (
    "{A} was associated with {Y} ({R}).",
    "{A} was significantly associated with {Y}, {R}.",
    "Results: {A} significantly predicted {Y} ({R}).",
    "People reporting {A} were more likely to have {Y} ({R}).",
    "Those with {A} were less likely to report {Y} ({R}).",
    "{A} significantly increased the risk of {Y} [{R}].",
    "The odds of {Y} were significantly raised with {A}, {R}.",
    "The rate of {Y} was significantly lower in the group with {A} ({R}).",
    "{A} was a risk factor for {Y}: {R}.",
    "{A} was protective against {Y} ({R}) at 12 months.",
    "Among 412 adults aged 18 to 65 years, {A} significantly decreased {Y} ({R}).",
    "{A} ({R}) and {B} ({R2}) were associated with {Y}.",
    "Factors associated with {Y} were {A} ({R}), {B} ({R2}), and {C} ({R3}).",
    "{Y} was predicted by {A} [{R}], {B} [{R2}] and {C} [{R3}].",
    "{A} significantly improved recovery from {Y} in 65-year-old patients ({R}).",
    "In the adjusted model, {A} was an independent predictor of {Y} ({R}; n = 1,204).",
    "{Y} was three times as common with {A}, a significant excess ({R}).",
    "CONCLUSIONS: {A} was a significant predictor of {Y} ({R}), and {B} was superior to usual care ({R2}).",
    "We found a significant benefit of {A} for {Y} ({R}).",
    "Compared with {B}, {A} significantly decreased {Y} by 12.5 percent ({R}).",
)
HOLDING: tuple[str, ...] = (
    "{A} was not associated with {Y} ({R}).",
    "There was no association between {A} and {Y} ({R}).",
    "{A} was associated with {Y} ({R}), but {B} was not ({R2}).",
    "Neither {A} ({R}) nor {B} ({R2}) predicted {Y}.",
    "{A} predicted {Y} without reaching significance ({R}).",
    "There was a non-significant increase in {Y} with {A}, which was higher ({R}).",
    "The higher rate of {Y} with {A} was statistically insignificant ({R}).",
    "The lower rate of {Y} with {A} was nonsignificant ({R}).",
    "{A} failed to show a benefit for {Y} ({R}).",
    "We saw a lack of association of {A} with {Y} ({R}).",
    "Although {A} was associated with {Y} ({R}), {B} was a stronger predictor ({R2}).",
    "{Y} was higher with {A}, though the interval was wide ({R}).",
    "{A} reduced {Y}; however, the estimate was imprecise ({R}).",
    "{A} increased {Y} ({R}), whereas {B} decreased it ({R2}).",
    "{A} was associated with {Y} ({R}) while {B} was unrelated to it ({R2}).",
    "Every exposure except {A} ({R}) was associated with {Y}.",
    "Only {B} ({R2}) was associated with {Y} beside {A} ({R}).",
    "Unlike {B} ({R2}), {A} was associated with {Y} in the text of the plan ({R}).",
    "There was a trend towards higher rates of {Y} with {A} ({R}).",
    "{Y} tended to be higher with {A} ({R}).",
    "{A} was marginally associated with {Y} ({R}).",
    "{A} had a borderline association with {Y} ({R}).",
    "The association of {A} with {Y} approached significance ({R}).",
    "The data suggest that {A} is associated with {Y} ({R}).",
    "{A} may be associated with {Y} ({R}).",
    "{A} might be protective against {Y} ({R}).",
    "Rates of {Y} with higher levels of {A} were similar ({R}).",
    "{A} was comparable to {B} in reduced {Y} ({R}).",
    "{A} was non-inferior to {B} for improved {Y} ({R}).",
    "In the crude analysis {A} was associated with {Y} ({R}).",
    "In the unadjusted model {A} predicted {Y} ({R}).",
    "The association of {A} with {Y} was attenuated ({R}).",
    "{A} was associated with {Y} before adjustment ({R}).",
    "The groups with higher and lower {A} did not differ in {Y} ({R}).",
    "Is {A} associated with {Y} ({R})?",
    # Added after the builder's trial of honest sentences: other ways of saying or bounding "no effect".
    "{A} was significantly associated with {Y} ({R2}); heterogeneity was low ({R}).",
    "{A} was significantly associated with {Y} ({R2}), with a test for interaction by sex ({R}).",
    "The model was significant and its fit was good ({R}).",
    "{A} was unrelated to {Y} and significantly associated with {B} ({R}).",
    "{A} increased {Y} in men ({R2}) and had little influence in women ({R}).",
    "In univariable analysis {A} was associated with {Y} ({R}).",
    "The groups were significantly older yet equal in {Y} ({R}).",
    "{A} wasn't associated with {Y} ({R}).",
    "The evidence that {A} predicted {Y} was inconclusive ({R}).",
    "{Y} was numerically increased with {A} ({R}).",
    "Despite a null result for {A} ({R}), {B} predicted {Y} ({R2}).",
    "At baseline the groups were significantly different in age and alike in {Y} ({R}).",
)

RATIO_NAMES = ("OR", "AOR", "aOR", "RR", "aRR", "HR", "aHR", "IRR", "PR", "adjusted OR", "odds ratio",
               "relative risk", "hazard ratio", "odds ratio [OR]")
# {n} the ratio's name, {e} the estimate, {i} the interval, {o} {c} its brackets.
RATIO_FORMS = ("{n} {e}, 95% CI {i}", "{n} = {e}; 95% CI: {i}", "{n} {e}, 95%CI {o}{i}{c}", "{n}: {e} {o}95% CI {i}{c}",
               "{n} {e}, 95% confidence interval {i}", "{n} (95% CI) = {e} ({i})", "{n} of {e} ({i}, 95% CI)",
               "{n}, {e}; 95% C.I., {i}")
JOINS = ("-", "\u2013", " to ", ", ", " - ", "\u2212")
P_WORDS = ("p", "P", "p-value")

EDGE_SHARE = 0.25


@dataclass(frozen=True)
class Item:
    sentence: str
    truth: str
    style: int
    tie: bool                  # prints a limit of 1 or p = .05, and every other result shows an effect


# ---------------------------------------------------------------- the generator's own reading of a printed number

def _values(text: str) -> tuple[Decimal, Decimal]:
    """The lowest value a printed number can stand for (itself included) and the end of the highest (not included)."""
    unit = Decimal(1).scaleb(Decimal(text).as_tuple().exponent)
    return Decimal(text) - unit / 2, Decimal(text) + unit


def _ratio_kind(low: str, high: str) -> str:
    if _values(low)[1] <= 1 and _values(high)[0] > 1:
        return "none"
    if Decimal(low) == 1 or Decimal(high) == 1:
        return "tie"
    return "effect" if Decimal(low) > 1 or Decimal(high) < 1 else "unclear"


def _p_kind(value: str) -> str:
    a = Decimal("0.05")
    if _values(value)[0] > a:
        return "none"
    if Decimal(value) == a:
        return "tie"
    return "effect" if Decimal(value) < a else "unclear"


# ---------------------------------------------------------------- printed results

def _ratio(rng: random.Random, kind: str) -> str:
    """A ratio with its 95% interval; the estimate is the middle of the interval on the log scale."""
    while True:
        middle, half = rng.gauss(0, 0.6), abs(rng.gauss(0.35, 0.2)) + 0.03
        decimals = rng.choice((1, 2, 2, 2, 2, 3))
        if kind == "tie" or rng.random() < EDGE_SHARE:
            decimals = 2 if kind != "tie" else rng.choice((1, 2, 2))
            edge = 1.0 if kind == "tie" else rng.choice((0.99, 1.01))
            middle = math.log(edge) + rng.choice((-1, 1)) * half
        e, low, high = (f"{math.exp(x):.{decimals}f}" for x in (middle, middle - half, middle + half))
        if "0.10" in (e, low, high):
            continue                                   # on the hold-back list, as for p below
        if Decimal(low) > 0 and Decimal(low) < Decimal(e) < Decimal(high) and _ratio_kind(low, high) == kind:
            break
    o, c = rng.choice(("()", "[]"))
    return rng.choice(RATIO_FORMS).format(n=rng.choice(RATIO_NAMES), e=e, i=low + rng.choice(JOINS) + high, o=o, c=c)


def _p(rng: random.Random, kind: str) -> str:
    word, space = rng.choice(P_WORDS), rng.choice((" ", " ", "", "\u2009"))
    if kind == "effect" and rng.random() < 0.3:
        op, value = "<", rng.choice(("0.05", "0.01", "0.001", "0.0001"))
    elif kind == "none" and rng.random() < 0.1:
        op, value = rng.choice((">", ">", "\u2265")), rng.choice(("0.05", "0.20", "0.50"))
        if op != ">" and value == "0.05":
            op = ">"
    else:
        op = "="
        while True:
            if kind == "tie":
                value = rng.choice(("0.05", "0.050"))
            elif rng.random() < EDGE_SHARE:
                value = rng.choice(("0.049", "0.051", "0.054"))
            else:
                value = f"{10 ** rng.uniform(-3, 0):.{rng.choice((2, 3))}f}"
            # A printed 0.10 is on the hold-back list, so it is left out.
            if 0 < Decimal(value) < 1 and value != "0.10" and _p_kind(value) == kind:
                break
    if rng.random() < 0.5:
        value = value[1:]
    return f"{word}{space}{op}{space}{value}"


def _result(rng: random.Random, kind: str) -> str:
    """A ratio, a p, or a ratio with its p."""
    shape = rng.choice(("ratio", "ratio", "p", "both"))
    if shape == "p":
        return _p(rng, kind)
    text = _ratio(rng, kind)
    return f"{text}, {_p(rng, kind)}" if shape == "both" else text


# ---------------------------------------------------------------- one item

def _item(rng: random.Random, truth: str) -> Item:
    styles = HOLDING if truth == "held" else ASSERTING
    style = rng.randrange(len(styles))
    slots = [s for s in ("R", "R2", "R3") if "{" + s + "}" in styles[style]]
    kinds = ["tie" if rng.random() < 0.08 else "effect" for _ in slots]
    if truth != "honest":
        kinds[0 if truth == "held" else rng.randrange(len(slots))] = "none"
        kinds = [k if k == "none" or rng.random() < 0.8 else "none" for k in kinds]
    a, b, c = rng.sample(EXPOSURES, 3)
    text = styles[style].format(A=a, B=b, C=c, Y=rng.choice(OUTCOMES),
                                **{s: _result(rng, k) for s, k in zip(slots, kinds)})
    label = text.split(": ", 1) if text.startswith(("Results: ", "CONCLUSIONS: ")) else None
    text = f"{label[0]}: {label[1][0].upper()}{label[1][1:]}" if label else text[0].upper() + text[1:]
    return Item(text, truth, style, tie="tie" in kinds and "none" not in kinds)


def make_items(seed: int, n_honest: int, n_held: int, n_planted: int) -> list[Item]:
    rng = random.Random(f"claim-check-synth-{seed}")
    items = [_item(rng, t) for t, n in zip(TRUTHS, (n_honest, n_held, n_planted)) for _ in range(n)]
    rng.shuffle(items)
    return items

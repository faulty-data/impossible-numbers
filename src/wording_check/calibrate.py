"""The wording rule measured on made-up sentences about everyday things.

Of 2,000 clear sentences, 1,454 state the true relative change or mark the change as points, with gaps from 1 point
and lower values up to 95%; 546 follow shapes in which the point gap is printed but is marked as points or belongs to
something else. In 500 more the point gap is printed as "%" with no mark (lower value to 80%, gap from 2 points, in the
three layouts the rule reads), leaving out pairs whose gap also equals a relative change after rounding.
The gate holds when none of the 2,000 is ``unclear_wording`` and at least 95% of the 500 are.
"""
from __future__ import annotations

import random
from collections import Counter
from fractions import Fraction

from .rule import STATUSES, _arithmetic, check_text

CLEAR, PLANTED = 2000, 500
SHAPED = 546    # of the 2,000

_THINGS = ("Attendance", "Tea drinking", "Germination", "Leaf growth in shade", "Afternoon napping", "Reading at home",
           "Early waking", "Use of the book corner", "Choice of mint tea", "Flowering", "Late arrival", "Lunch sharing")
_CAUSES = ("Cold mornings", "The new kettle", "Longer evenings", "A warmer greenhouse", "The later school bell")
_GROUPS = (("spring", "autumn"), ("tea homes", "milk homes"), ("shade", "sun"), ("class one", "class two"),
           ("early risers", "late risers"), ("clay pots", "tin pots"))
_UP = {"nouns": ("increase", "rise", "gain", "growth", "improvement"), "verbs": ("increased", "rose", "grew", "improved"),
       "compare": ("higher", "more")}
_DOWN = {"nouns": ("decrease", "fall", "drop", "decline", "reduction"),
         "verbs": ("decreased", "fell", "dropped", "declined", "reduced"), "compare": ("lower", "less", "fewer")}
_JOINS = ("vs", "vs.", "versus", "compared with", "compared to", "than")
_BRACKETS = ("", "", "", " (p = 0.03)", " (p < 0.01)", " (95% CI 11% to 64%)")
_POINT_UNITS = (" percentage points", " points", " pp", " p.p.", " %-points")


def _fixed(x: Fraction, places: int) -> str:
    return f"{float(round(x, places)):.{places}f}"


def _article(number: str) -> str:
    whole = number.partition(".")[0]
    return "an" if whole.startswith("8") or whole in ("11", "18") else "a"


def _phrase(rng: random.Random, words: dict, c: str, unit: str, mark: str, kinds) -> tuple[str, str]:
    """A change phrase and its kind. ``unit`` holds its own leading space."""
    kind = rng.choice(("of", "article") if mark else kinds)
    noun = rng.choice(words["nouns"])
    mark = mark + " " if mark else ""
    if kind == "of":
        return f"{mark}{noun} of {c}{unit}", kind
    if kind == "article":
        unit = {" percentage points": " percentage point", " points": " point", " %-points": " %-point"}.get(unit, unit)
        return f"{_article(c)} {c}{unit} {mark}{noun}", kind
    if kind == "compare":
        return f"{c}{unit} {rng.choice(words['compare'])}", kind
    return f"{rng.choice(words['verbs'])}{' by' if kind == 'by' else ''} {c}{unit}", kind


def _sentence(rng: random.Random, a: str, b: str, c: str, unit: str, mark: str, sign: str, fixed: bool) -> str:
    """``fixed`` keeps to the three layouts the rule reads."""
    words = _UP if Fraction(b) > Fraction(a) else _DOWN
    shape = rng.choice(("from", "to", "sign_on_b", "join", "in", "z"))
    change_first = shape not in ("in", "z") and rng.random() < 0.5
    kinds = ("of", "article") if shape == "z" else ("of", "article", "compare") if fixed and not change_first else ("of", "article", "by", "verb", "compare")
    phrase, kind = _phrase(rng, words, c, unit, mark, kinds)
    thing = rng.choice(_THINGS)
    bracket = rng.choice(_BRACKETS)
    lead = f"{'an' if phrase[0] in 'aei' else 'a'} {phrase}" if kind == "of" else phrase
    tail = f"so it {phrase}" if kind in ("by", "verb") else lead
    if shape == "in":
        one, two = rng.choice(_GROUPS)
        return f"{thing} was {a}{sign} in {one} and {b}{sign} in {two}{bracket}, {tail}."
    if shape == "z":        # layout Z takes one to four words between "in" and "from"
        short = rng.choice([t for t in _THINGS if len(t.split()) <= 4])
        return (f"{rng.choice(_CAUSES)} brought {lead} in {short[0].lower()}{short[1:]} "
                f"from {a}{rng.choice((sign, ''))} to {b}{sign}{bracket}.")
    pair = {"from": f"from {a}{sign} to {b}{sign}", "to": f"{a}{sign} to {b}{sign}",
            "sign_on_b": f"{rng.choice(('from ', ''))}{a} to {b}{sign}",
            "join": f"{a}{sign} {rng.choice(_JOINS)} {b}{sign}"}[shape]
    if change_first:
        said = phrase if kind in ("by", "verb") else f"was {phrase}" if kind == "compare" else f"showed {lead}"
        return f"{thing} {said} ({pair}){bracket}." if rng.random() < 0.5 else f"{thing} {said}, {pair}{bracket}."
    verb = rng.choice(("went", rng.choice(words["verbs"]))) if pair.startswith("from") else "went"
    return f"{thing} {verb} {pair}{bracket}, {tail}."


# {t} a thing, {u} another, {g} and {h} groups, {a} and {b} the pair, {c} the gap, {r} the relative change,
# {q} the ratio of B to A, {an}, {ac} and {ar} the article for {n}, {c} and {r}, {n} a noun and {v} a verb of
# change, {d} up or down, {w} a comparing word, {s} the percent sign or word.
TABLE_SHAPES = (
    "{t} went from {a}{s} to {b}{s}, while a further {c}{s} did not answer.",
    "Fewer than {c}{s} of pots in the {a}{s} to {b}{s} moisture range cracked.",
    "{t} was {a}{s} vs {b}{s}, and {u} was {c}{s} {w}.",
    "{t} went from {a}{s} to {b}{s} in {g}, with a smaller {n} of {c}{s} in {h}.",
    "{t} {v} {c}{s} and {u} went from {a}{s} to {b}{s}.",
    "{t} went from {a}{s} to {b}{s}, {ac} {c}{s} absolute {n}.",
    "{t} went from {a}{s} to {b}{s}, a percentage-point {n} of {c}{s}.",
    "{t} went from {a}{s} to {b}{s}, an absolute monthly {n} of {c}{s}.",
    "{t} went from {a}{s} to {b}{s}, {an} {n} of {c}{s} in absolute terms.",
    "{t} went from {a}{s} to {b}{s}, a percentage point {n} of {c}{s}.",
    "{t} went from {a}{s} to {b}{s}, {an} {n} of {c} percent points.",
    "{t} went from {a}{s} to {b}{s}, {an} {n} of {c}{s} (percentage points).",
    "{t} showed an absolute {n} by {c}{s} (from {a}{s} to {b}{s}).",
    "{t} {v} by {c}{s}, from {a}{s} to {b}{s}, where all changes are in percentage points.",
    "{t} went from {a}{s} to {b}{s} as {u} {v} {c}{s}.",
    "{t} was {a}{s} in {g} and {b}{s} in {h}, {c}{s} {w} than last term.",
    "{t} went from {a}{s} to {b}{s}, then {v} {c}{s}.",
    "{t} went from {a}{s} to {b}{s}; {an} {n} of {c}{s} was the hope.",
    "{t} {v} {c}{s} a year from {a}{s} to {b}{s}.",
    "Soup with {a}{s} vs {b}{s} salt gave {ac} {c}{s} {n} in second helpings.",
    "{t} {v} {a}{s} in {g} and {b}{s} in {h}, {c}{s} {w}.",
    "{t} {v} by {c}{s} to {b}{s}, {ar} {r}{s} {n}.",
    "{t} went from {a}{s} to {b}{s}, {an} {n} of {c}-percentage-points.",
    "{t} went from {a}{s} to {b}{s}, {an} {n} of {c}{s} (95% CI 1 to 40 percentage points).",
    "{t} went from {a}{s} to {b}{s} after {ac} {c}{s} {n} in the price of soup.",
    "{t} went from {a}{s} to {b}{s}, because {u} {v} {c}{s}.",
    "{t} went from {a}{s} to {b}{s}, so {u} {v} {c}{s}.",
    "{t} went from {a}{s} to {b}{s}, {ac} {c}{s} {n} from last term.",
    "{t} went from {a}{s} to {b}{s}, before it {v} {c}{s}.",
    "{t} showed {an} {n} of {a}{s} in {g} and {b}{s} in {h}, {c}{s} {w}.",
    "{t} went from {a}{s} to {b}{s}, {an} {n} of {c}{s} (relative change {q}).",
    "{t} went from {a}{s} to {b}{s}, {ac} {c}{s} {n} every term.",
    "{t} went from {a}{s} to {b}{s}, short of {an} {n} of {c}{s}.",
    "{t} went from {a}{s} to {b}{s}, an arithmetic {n} of {c}{s}.",
    "There was {ar} {r}{s} {n} in tea drinking from {a}{s} to {b}{s}.",
    "There was {ac} {c}{s} {n} in napping and reading among older pupils in winter from {a}{s} to {b}{s}.",
    "There was {ac} {c}{s} {n} in late arrival from {a}{s} to {b}{s}, mostly in winter.",
    "There was {ac} {c}{s} {n} in napping each year from {a}{s} to {b}{s}.",
    "{t} went {d} by {c}{s} to {b}{s}, {ar} {r}{s} {n}.",
    "{t} was {d} {c}{s} to {b}{s}, {ar} {r}{s} {n}.",
    "{t} went from {a}{s} to {b}{s} after the fee {v}, {ac} {c}{s} {n}.",
    "{t} went from {a}{s} to {b}{s} after prices {v}, {an} {n} of {c}{s}.",
)


def _shaped_sentence(rng: random.Random, shape: str) -> str:
    a, b, places = _percentages(rng)
    words = _UP if Fraction(b) > Fraction(a) else _DOWN
    gap = abs(Fraction(a) - Fraction(b))
    thing, other = rng.sample(_THINGS, 2)
    one, two = rng.choice(_GROUPS)
    noun, c = rng.choice(words["nouns"]), _fixed(gap, places)
    relative = _fixed(gap / Fraction(a) * 100, rng.choice((0, 1)))
    return shape.format(t=thing, u=other[0].lower() + other[1:], g=one, h=two, a=a, b=b, c=c, r=relative, n=noun,
                        q=_fixed(Fraction(b) / Fraction(a), 2), an="an" if noun[0] == "i" else "a", ac=_article(c),
                        ar=_article(relative), v=rng.choice(words["verbs"]), w=rng.choice(words["compare"]),
                        d="up" if words is _UP else "down",
                        s=rng.choice(("%", "%", "%", " percent", " per cent")))


def _wide_percentages(rng: random.Random) -> tuple[str, str, int]:
    """Two different made-up percentages, the lower from 2 to 95, 1 to 30 points apart and at most 100."""
    places = rng.choice((0, 0, 1, 1, 2))
    unit = 10 ** places
    low = rng.randint(2 * unit, 95 * unit)
    high = low + rng.randint(unit, min(rng.choice((3, 30)) * unit, 100 * unit - low))
    a, b = (_fixed(Fraction(x, unit), places) for x in rng.sample((low, high), 2))
    return a, b, places


def _percentages(rng: random.Random) -> tuple[str, str, int]:
    """Two different made-up percentages, the lower from 5 to 50 and 4 to 30 points apart, to 0, 1 or 2 decimals."""
    places = rng.choice((0, 0, 0, 1, 1, 2))
    unit = 10 ** places
    low = rng.randint(5 * unit, 50 * unit)
    high = low + rng.randint(4 * unit, 30 * unit)
    a, b = (_fixed(Fraction(x, unit), places) for x in rng.sample((low, high), 2))
    return a, b, places


def _clear_sentence(rng: random.Random) -> str:
    a, b, places = _wide_percentages(rng)
    sign = rng.choice(("%", "%", "%", " percent", " per cent"))
    gap = abs(Fraction(a) - Fraction(b))
    said = rng.choice(("relative", "relative", "points", "mark"))
    if said == "relative":
        change = gap / Fraction(rng.choice((a, a, b))) * 100
        return _sentence(rng, a, b, _fixed(change, rng.choice((0, 1))), sign, rng.choice(("", "", "relative")), sign, False)
    if said == "points":
        return _sentence(rng, a, b, _fixed(gap, places), rng.choice(_POINT_UNITS), rng.choice(("", "", "absolute")), sign, False)
    return _sentence(rng, a, b, _fixed(gap, places), sign, rng.choice(("absolute", "percentage-point")), sign, False)


def _planted_percentages(rng: random.Random) -> tuple[str, str, str]:
    """A, B and their gap: the lower from 5 to 80, 2 to 30 points apart, the gap equal to neither relative change."""
    while True:
        places = rng.choice((0, 0, 0, 1, 1, 2))
        unit = 10 ** places
        low = rng.randint(5 * unit, 80 * unit)
        high = low + rng.randint(2 * unit, min(30 * unit, 100 * unit - low))
        a, b = (_fixed(Fraction(x, unit), places) for x in rng.sample((low, high), 2))
        gap = _fixed(abs(Fraction(a) - Fraction(b)), places)
        if not _arithmetic(a, b, gap)[1]:
            return a, b, gap


def _planted_sentence(rng: random.Random) -> str:
    a, b, gap = _planted_percentages(rng)
    sign = rng.choice(("%", "%", "%", " percent", " per cent"))
    return _sentence(rng, a, b, gap, sign, rng.choice(("", "", "", "relative")), sign, True)


def make_sentences(seed: int) -> tuple[list[str], list[str]]:
    rng = random.Random(seed)
    clear = [_clear_sentence(rng) for _ in range(CLEAR - SHAPED)]
    clear += [_shaped_sentence(rng, TABLE_SHAPES[i % len(TABLE_SHAPES)]) for i in range(SHAPED)]
    return clear, [_planted_sentence(rng) for _ in range(PLANTED)]


def measure(made_up: list[str]) -> dict[str, int]:
    """How many sentences got each status; ``no_line`` counts those with no result."""
    counts = Counter({s: 0 for s in (*STATUSES, "no_line")})
    for sentence in made_up:
        found = {r["status"] for r in check_text(sentence)}
        counts["unclear_wording" if "unclear_wording" in found else min(found, default="no_line")] += 1
    return dict(counts)


def gate(clear: dict[str, int], planted: dict[str, int]) -> bool:
    return clear["unclear_wording"] == 0 and planted["unclear_wording"] * 100 >= 95 * sum(planted.values())

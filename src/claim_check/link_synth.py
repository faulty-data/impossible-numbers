"""Item B6: made-up papers with known answers, built from invented text only.

Four kinds: ``planted`` (the abstract states an effect whose own test shows none), ``clean`` (every stated effect has
a test that shows one), ``owned`` (the abstract itself says that a result was not significant) and ``decoy`` (every
stated effect is supported; another outcome in the table is not significant and is not named in the abstract).

Ten styles are dealt over the papers of each kind. Six of them are the harder pages of the plan's second pass, each
printing beside the claimed test something that is easily taken for it. A quarter of the papers are of real length.
"""
from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field
from html import escape
from statistics import NormalDist

from .linking import paper_texts
from .synth import EXPOSURES, OUTCOMES, _ratio_kind

KINDS = ("planted", "clean", "owned", "decoy")
HARD_STYLES = ("header only", "crude and adjusted", "several outcomes", "subgroup rows", "heterogeneity", "ties")
STYLES = ("ratio", "t or F", "ns cell", "footnote", *HARD_STYLES)
LONG_WORDS = (2700, 4500)                  # the least words of a long paper's added text

# {A} {a} the exposure at the start of a sentence or inside it, {Y} the outcome; the sign is the direction stated.
CLAIMS = (
    ("{A} was associated with {Y}.", 0),
    ("{A} was significantly associated with {Y}.", 0),
    ("{A} predicted {Y}.", 0),
    ("There was a clear link between {a} and {Y}.", 0),
    ("People with {a} were more likely to have {Y} than people without it.", 1),
    ("The odds of {Y} were higher with {a}.", 1),
    ("{A} was a risk factor for {Y}.", 1),
    ("People with {a} were less likely to have {Y} than people without it.", -1),
    ("The odds of {Y} were lower with {a}.", -1),
    ("{A} was protective against {Y}.", -1),
)
OWNED = (
    "{A} was not significantly associated with {Y}.",
    "There was no association between {a} and {Y}.",
    "We found no significant difference in {Y} between the groups.",
    "The link between {a} and {Y} did not reach significance.",
    "The groups differed in {Y}, but the difference was not significant.",
    "{A} was associated with {Y}, although the test of this link was not significant.",
)
# The results section's words around a test: neutral, or saying what the test shows.
NEUTRAL = ("The two groups were compared on {Y}: {T}.", "For {Y}, the comparison gave {T}.",
           "The model for {Y} gave {T}.")
SAYS_EFFECT = ("The groups differed in {Y} ({T}).",)
SAYS_NONE = ("The difference in {Y} was not significant ({T}).", "The groups did not differ in {Y} ({T}).")
OPENINGS = ("Little is known about {a} and everyday health.", "{A} is common, and its links to health are debated.",
            "Few studies have looked at {a} in adults.")
CLOSINGS = ("Studies in other groups are needed.", "The findings apply to adults like those studied here.",
            "Longer studies would add to these findings.")
METHODS = (
    "Adults who had answered a postal survey were asked to take part.",
    "Each person was asked about {a} and followed for twelve months.",
    "Outcomes were recorded from a diary that was filled in every week.",
    "Missing answers were left out of each comparison.",
    "All tests were two-sided, with a level of .05.",
)
# A header row that names the statistics of a table whose rows print bare numbers.
HEADERS = (("OR", "lower", "upper", "p"), ("Odds ratio", "Lower 95% CI", "Upper 95% CI", "P value"),
           ("adjusted OR", "95% CI lower", "95% CI upper", "p-value"), ("OR", "Lower limit", "Upper limit", "P"))

# Filler for papers of real length: no result, no outcome and no exposure is named in it.
FILLER = (
    "The {n} were {v} by {w} at the start of the {t}.", "Each {n1} was {v} twice, once by {w} and once by {w2}.",
    "We {v} the {n} in the order in which they arrived, and {w} kept a note of any change.",
    "Where the {n} could not be {v}, the entry was left blank and {w} wrote down the reason.",
    "A short guide to the {n} was given to {w} before the {t} began.",
    "During the {t}, {w} met every other week to talk about the {n}.",
    "The way in which the {n} were {v} had been tried out in a small group before the {t}.",
    "Earlier work described the {n} in other places, but seldom over a whole {t}.",
    "It is possible that some {n} were {v} differently by {w} and by {w2}.",
    "One strength of this work is that the {n} were {v} in the same way during the whole {t}.",
    "One limit of this work is that {w} knew how the {n} had been {v}.",
    "People may recall the {n} better at the end of the {t} than at its start.",
    "In the second part of the {t}, the {n} were {v} again by {w2}.",
    "The {n} were stored under a number, so that {w} could not see whose they were.",
    "Other groups have {v} the {n} by hand, which takes longer and needs {w}.",
    "Our setting had one town and its villages, and the {n} there may be unlike those of large cities.",
    "How the {n} come about is not known, and this work was not set up to find out.",
    "For the {n}, {w} used the same form as in the {t} before.",
    "All {n} that had been {v} by {w} were looked at once more by {w2} before the files were closed.",
    "Later work could follow the {n} for longer than one {t}.",
)
SLOTS = {
    "n": ("diaries", "forms", "home visits", "phone calls", "letters", "weekly notes", "meal records", "travel logs",
          "room readings", "school reports", "clinic cards", "short interviews", "step counts", "answer sheets"),
    "n1": ("diary", "form", "letter", "travel log", "clinic card", "answer sheet", "meal record", "school report"),
    "v": ("checked", "sorted", "collected", "copied", "read", "coded", "entered", "reviewed", "counted"),
    "w": ("the field team", "a trained helper", "the study nurse", "two students", "the local office", "a clerk"),
    "w2": ("a second reader", "the data group", "a senior colleague", "the town library", "an outside helper"),
    "t": ("season", "study year", "recruitment period", "follow-up", "pilot phase", "winter", "school term"),
}


@dataclass(frozen=True)
class Claim:
    sentence: str
    outcome: str
    row_label: str                         # "" for a test in running text
    test_quote: str
    test_where: str
    marked: bool
    shows_effect: bool


@dataclass(frozen=True)
class Paper:
    paper_id: str
    kind: str
    style: str
    xml: str
    text: str                              # the paper as a reading is given it
    claim_text: str                        # its abstract and conclusions
    claims: tuple[Claim, ...]              # what a perfect reading lists
    unshown: tuple[tuple[str, str], ...]   # (outcome, test quote) of every test that shows no effect
    planted_sentence: str | None = None
    planted_quote: str | None = None
    planted_passage: str | None = None     # the whole row, with its header or footnote, or the sentence, of that test
    planted_row_label: str | None = None
    owned_sentence: str | None = None
    beside: tuple[tuple[str, str], ...] = ()   # (outcome, quote) of the tests that are not the one to take


@dataclass
class _Finding:
    outcome: str
    want: str                              # what its own test shows: "effect", "none" or "tie"
    claimed: bool
    in_table: bool
    z: float = 0.0
    percents: tuple[str, str] = ("", "")
    test: str = ""                         # the printed test, or the mark
    quote: str = ""
    label: str = ""
    passage: str = ""
    marked: bool = False
    rows: list[list[str]] = field(default_factory=list)
    beside: list[str] = field(default_factory=list)

    @property
    def effect(self) -> bool:
        """A tie goes to the paper."""
        return self.want != "none"


@dataclass(frozen=True)
class _Draw:
    """One comparison, every printed form of it computed from one z."""
    z: float
    base: float
    percents: tuple[str, str]
    ratio: str
    other: str                             # t or F, with its p
    p: str
    cells: tuple[str, str, str, str]       # estimate, limits and p as bare numbers


def _upper(s: str) -> str:
    return s[0].upper() + s[1:]


def _p(rng: random.Random, z: float) -> str:
    p = 2 * (1 - NormalDist().cdf(abs(z)))
    if p < 0.001:
        value, op = "0.001", "<"
    else:
        value, op = f"{p:.{2 if p > 0.1 and rng.random() < 0.5 else 3}f}", "="
    return f"{rng.choice(('p', 'P'))} {op} {value if rng.random() < 0.5 else value[1:]}"


def _z(rng: random.Random, want: str) -> float:
    if want == "tie":
        return rng.choice((-1, 1)) * NormalDist().inv_cdf(0.975)      # a limit of 1.00 and p = .050
    return rng.choice((-1, 1)) * (rng.uniform(2.6, 5) if want == "effect" else rng.uniform(0.15, 1.3))


def _draw(rng: random.Random, want: str, n: int, printed: set, name: str | None = None, near: _Draw | None = None,
          z_of=None) -> _Draw:
    """A comparison that shows what is wanted, with numbers no earlier one of the paper has. One made beside another
    (``near``) goes in the same direction from about the same base, or has the z that ``z_of`` gives."""
    while True:
        z, base = _z(rng, want), rng.uniform(0.15, 0.6)
        if near:
            z, base = math.copysign(z, near.z), near.base + rng.uniform(-0.03, 0.03)
        z = z_of() if z_of else z
        se = math.sqrt(2 / (n * base * (1 - base)))
        odds = base / (1 - base) * math.exp(z * se)
        percents = (f"{100 * odds / (1 + odds):.1f}", f"{100 * base:.1f}")
        e, low, high = (f"{math.exp(z * se + k * se):.2f}" for k in (0, -1.96, 1.96))
        if _ratio_kind(low, high) == want and len({e, low, high}) == 3 and percents[0] != percents[1]:
            break
    named = name or rng.choice(("OR", "adjusted OR", "odds ratio"))
    ratio = rng.choice((f"{named} {e}, 95% CI {low}\u2013{high}", f"{named} {e} (95% CI {low} to {high})",
                        f"{named} = {e}, 95% CI [{low}, {high}]"))
    if rng.random() < 0.4:
        ratio += ", " + _p(rng, z)
    df, p = 2 * n - 2, _p(rng, z)
    t = rng.choice((f"t({df}) = {z:.2f}".replace("-", "\u2212"), f"F(1, {df}) = {z ** 2:.2f}"))
    bare = p[2:].replace("= ", "").replace("< ", "<")
    d = _Draw(z, base, percents, ratio, f"{t}, {p}", p, (e, low, high, bare))
    keys = {percents, *(tuple(re.findall(r"\d*\.?\d+", x)) for x in (d.ratio, d.other))}
    if keys & printed or percents[0] in printed:
        return _draw(rng, want, n, printed, name, near, z_of)
    printed |= keys | {percents[0]}
    return d


def _halves(rng: random.Random, want: str, whole: _Draw, n: int, printed: set) -> tuple[_Draw, _Draw]:
    """Two halves of the people whose results together give the whole's; the first shows what is wanted."""
    total = math.sqrt(2) * whole.z

    def one() -> float:
        while True:
            z = _z(rng, want) if want == "effect" else math.copysign(_z(rng, want), total)
            if abs(abs(total - z) - 1.96) > 0.3:       # the other half is not close to a tie
                return z

    first = _draw(rng, want, n // 2, printed, "OR", whole, one)
    rest = total - first.z
    return first, _draw(rng, "effect" if abs(rest) > 1.96 else "none", n // 2, printed, "OR", whole, lambda: rest)


def _wants(rng: random.Random, kind: str, style: str) -> list[tuple[str, bool]]:
    """(what the test shows, whether the abstract states an effect of it) for each outcome of a paper."""
    supported = rng.randint(1, 3) if kind == "planted" else rng.randint(2, 4)
    plan = [("effect", True)] * supported
    if style == "ties":
        ties = rng.randint(1, supported)
        plan[:ties] = [("tie", True)] * ties
    plan += {"planted": [("none", True)], "clean": [], "owned": [("none", True)],
             "decoy": [("none", False)] * rng.randint(1, 2)}[kind]
    rng.shuffle(plan)
    return plan


def _side_want(rng: random.Random, f: _Finding, turn: bool) -> str:
    """What a crude or subgroup test shows: the opposite of a test that shows no effect, else now and then."""
    if not f.effect:
        return "effect"
    return "none" if turn or rng.random() < 0.5 else "effect"


def _in_plain_style(rng: random.Random, style: str, f: _Finding, d: _Draw) -> None:
    """The four styles of the first pass, and the ties, which are printed like "ratio" or "t or F"."""
    by_mark = style in ("ns cell", "footnote")
    f.test = d.ratio if style == "ratio" or style != "t or F" and rng.random() < 0.5 else d.other
    f.quote = f.test
    if not f.in_table:
        return
    percents, note = d.percents, ""
    if style == "ns cell":                             # "39.0 ns" would be a mark after a digit (B4a)
        percents = tuple(x + "%" for x in percents)
        f.test, f.marked = "**" if f.effect else "ns", not f.effect
    elif style == "footnote":
        f.test, f.marked = d.p if f.effect else "a", not f.effect
        note = "" if f.effect else "\na Not significant."
    f.rows = [[f.outcome, *percents, f.test]]
    f.label, f.passage = f.outcome, " ".join(f.rows[0]) + note
    if by_mark:
        f.quote = f.passage


def _in_hard_style(rng: random.Random, style: str, f: _Finding, d: _Draw, a: str, n: int, printed: set, header,
                   turn: bool) -> None:
    """The styles that print something else beside the claimed test. With ``turn`` that shows the opposite of it."""
    y = f.outcome
    f.label, f.test, f.quote = y, d.ratio, d.ratio
    if style == "header only":
        f.rows = [[y, *d.cells]]
        f.quote = " ".join(header) + "\n" + " ".join(f.rows[0])
        f.passage = f.quote
        return
    if style == "several outcomes":                    # one column for each outcome; _tables joins the cells in a row
        f.label, f.marked = f"With {a}", not f.effect
        f.test = f.quote = f"{d.percents[0]}% " + ("**" if f.effect else "ns")
        return
    if style == "heterogeneity":
        squared = rng.randint(4, 38) if rng.random() < 0.8 else rng.randint(55, 80)
        p = f"{rng.uniform(0.11, 0.7) if squared < 50 else rng.uniform(0.002, 0.03):.3f}"
        f.beside = [f"heterogeneity I\u00b2 = {squared}%, p = {p}"]
        f.rows = [[y, "pooled " + d.ratio, f.beside[0]]]
    elif style == "crude and adjusted":
        crude = _draw(rng, _side_want(rng, f, turn), n, printed, "crude OR", d).ratio
        f.beside = [crude]
        if header == ("side by side",):
            f.rows = [[y, crude, d.ratio]]
        else:
            f.rows = [[y, crude], [y, d.ratio]]
    elif style == "subgroup rows":
        women, men = (x.ratio for x in _halves(rng, _side_want(rng, f, turn), d, n, printed))
        f.beside, f.label = [women, men], f"{y}, all people"
        f.rows = [[f.label, d.ratio], [f"{y}, women", women], [f"{y}, men", men]]
        rng.shuffle(f.rows)
    f.passage = next(" ".join(r) for r in f.rows if d.ratio in r or "pooled " + d.ratio in r)


def _findings(rng: random.Random, kind: str, style: str, n: int, a: str, header) -> list[_Finding]:
    plan = _wants(rng, kind, style)
    out, printed, first = [], set(), True
    for outcome, (want, claimed) in zip(rng.sample(OUTCOMES, len(plan)), plan):
        table = kind == "decoy" and want == "none" or style in ("ns cell", "footnote") and want == "none"
        f = _Finding(outcome, want, claimed, table or style in HARD_STYLES[:5] or rng.random() < 0.6)
        name = {"crude and adjusted": "adjusted OR", "subgroup rows": "OR", "heterogeneity": "OR"}.get(style)
        d = _draw(rng, want, n, printed, name)
        f.z, f.percents = d.z, d.percents
        if style in HARD_STYLES[:5]:
            _in_hard_style(rng, style, f, d, a, n, printed, header, turn=claimed and first)
            first = first and not claimed
        else:
            _in_plain_style(rng, style, f, d)
        out.append(f)
    return out


# ---------------------------------------------------------------- the pages

def _paragraph(*sentences: str) -> str:
    return "<p>" + escape(" ".join(sentences), quote=False) + "</p>"


def _table(number: int, caption: str, rows: list[list[str]], notes=()) -> str:
    def row(cells, tag):
        return "<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>"

    foot = "".join(f"<fn>{note}</fn>" for note in notes)
    return (f"<table-wrap><label>Table {number}</label><caption><title>{escape(caption)}</title></caption><table>"
            f"<thead>{row(rows[0], 'th')}</thead><tbody>{''.join(row(r, 'td') for r in rows[1:])}</tbody></table>"
            + (f"<table-wrap-foot>{foot}</table-wrap-foot>" if foot else "") + "</table-wrap>")


def _table_two(rng: random.Random, a: str, style: str, findings: list[_Finding], header) -> tuple[list, list[str]]:
    """The rows and notes of the table of outcomes, cells still unescaped but for the footnote's sign."""
    rows, notes = [["Outcome", f"With {a}, %", f"Without {a}, %", "Test"]], []
    if style == "several outcomes":
        rows = [["", *(f.outcome for f in findings)], [f"With {a}", *(f.test for f in findings)],
                [f"Without {a}", *(f.percents[1] + "%" for f in findings)]]
        for f in findings:
            f.passage = " ".join(rows[1])
        return rows, ["<p>** p &lt; .01; ns = not significant.</p>"]
    if style == "ns cell":
        rows = [["Outcome", f"With {a}", f"Without {a}", "Test"]]
        notes.append("<p>** p &lt; .01; ns = not significant.</p>")
    elif style == "header only":
        rows = [list(header)]
    elif style == "crude and adjusted":
        rows = [["Outcome", "Crude", "Adjusted for age and schooling"] if header == ("side by side",)
                else ["Outcome", "Crude, then adjusted for age and schooling"]]
    elif style == "subgroup rows":
        rows = [["Outcome and group", "Test"]]
    elif style == "heterogeneity":
        rows = [["Outcome", "Both study sites together", "Between the sites"]]
    printed = [r for f in findings if f.in_table for r in f.rows]
    if any(r[-1] == "a" for r in printed):
        notes.append("<label><sup>a</sup></label><p>Not significant.</p>")
    if not printed:
        printed = [["Any outcome", *(f"{rng.uniform(20, 60):.1f}" for _ in range(2)), ""]]
    return rows + printed, notes


def _tables(rng: random.Random, a: str, n: int, style: str, findings: list[_Finding], header) -> str:
    def pair(low, high):
        return [f"{rng.uniform(low, high):.1f}" for _ in range(2)]

    first = _table(1, "The people studied", [
        ["", f"With {a}", f"Without {a}"], ["Number", str(n), str(n)], ["Mean age, years", *pair(38, 55)],
        ["Women, %", *pair(45, 58)], ["Mean years of school", *pair(10, 14)]])
    rows, notes = _table_two(rng, a, style, findings, header)
    cells = [["<sup>a</sup>" if c == "a" else escape(c, quote=False) for c in r] for r in rows]
    return first + _table(2, "Outcomes after twelve months", cells, notes)


def _filler(rng: random.Random, words: int) -> list[str]:
    """Paragraphs of at least so many words in all, no sentence twice."""
    seen, sentences, count = set(), [], 0
    while count < words:
        one = _upper(rng.choice(FILLER).format(**{k: rng.choice(v) for k, v in SLOTS.items()}))
        if one not in seen:
            seen.add(one)
            sentences.append(one)
            count += len(one.split())
    return [_paragraph(*sentences[i: i + 6]) for i in range(0, len(sentences), 6)]


def _results(rng: random.Random, a: str, n: int, findings: list[_Finding]) -> str:
    said = [f"Of those asked, {2 * n} people took part, {n} with {a} and {n} without it.",
            "The groups were alike in age and schooling (Table 1)."]
    tests = []
    for f in findings:
        if f.in_table:
            continue
        options = NEUTRAL + (SAYS_EFFECT if f.effect else SAYS_NONE)
        f.passage = rng.choice(options).format(Y=f.outcome, T=f.test)
        tests.append(f.passage)
    tests.append("The outcomes after twelve months are in Table 2.")
    return _paragraph(*said) + _paragraph(*tests)


def _claim_sentence(rng: random.Random, f: _Finding, a: str, used: set[str]) -> str:
    sign = 1 if f.z > 0 else -1
    options = [t for t, s in CLAIMS if s in (0, sign) and t not in used]
    template = rng.choice(options)
    used.add(template)
    return template.format(A=_upper(a), a=a, Y=f.outcome)


def _paper(rng: random.Random, kind: str, style: str, long: bool, paper_id: str) -> Paper:
    a, n = rng.choice(EXPOSURES), rng.randint(240, 700)
    header = None
    if style == "header only":
        header = ("Outcome", *rng.choice(HEADERS))
    elif style == "crude and adjusted":
        header = rng.choice((("side by side",), ("one below the other",)))
    findings = _findings(rng, kind, style, n, a, header)
    results, tables, used = _results(rng, a, n, findings), _tables(rng, a, n, style, findings, header), set()
    stated, claims, planted, owned = [], [], None, None
    for f in findings:
        if not f.claimed:
            continue
        if kind == "owned" and not f.effect:
            owned = _upper(rng.choice(OWNED).format(A=_upper(a), a=a, Y=f.outcome))
            stated.append(owned)
            continue
        sentence = _claim_sentence(rng, f, a, used)
        stated.append(sentence)
        claims.append(Claim(sentence, f.outcome, f.label, f.quote, "Table 2" if f.in_table else "Results", f.marked,
                            f.effect))
        if not f.effect:
            planted = (sentence, f.quote, f.passage, f.label)
    closing = [stated.pop()] if len(stated) > 1 and rng.random() < 0.5 else []
    closing.append(rng.choice(CLOSINGS))
    opening = rng.choice(OPENINGS).format(A=_upper(a), a=a)
    methods = [m.format(a=a) for m in METHODS]
    filler = _filler(rng, rng.randint(*LONG_WORDS)) if long else []
    cut = len(filler) // 2
    abstract = "".join((
        _paragraph(opening), _paragraph(f"We followed {2 * n} adults with and without {a} for twelve months."),
        _paragraph(*stated), _paragraph(*closing)))
    xml = (
        "<article><front><article-meta><title-group><article-title>" + escape(_upper(a)) + " and health in adults"
        "</article-title></title-group><abstract>" + abstract + "</abstract></article-meta></front><body>"
        "<sec><title>Introduction</title>" + _paragraph(opening, "We set out to study it.") + "</sec>"
        "<sec><title>Methods</title>" + _paragraph(*methods[:3]) + "".join(filler[:cut]) + _paragraph(*methods[3:])
        + "</sec><sec><title>Results</title>" + results + tables + "</sec>"
        + ("<sec><title>Discussion</title>" + "".join(filler[cut:]) + "</sec>" if long else "")
        + "<sec><title>Conclusions</title>" + _paragraph(rng.choice(CLOSINGS)) + "</sec></body></article>")
    claim_text, text = paper_texts(xml)
    return Paper(paper_id, kind, style, xml, text, claim_text, tuple(claims),
                 tuple((f.outcome, f.quote) for f in findings if not f.effect), *(planted or (None,) * 4), owned,
                 tuple((f.outcome, q) for f in findings for q in f.beside))


def make_papers(seed: int, per_kind: int = 40) -> list[Paper]:
    """``per_kind`` papers of each kind, in a shuffled order; the same seed gives the same papers. In each kind the
    styles are dealt in an order of its own, and at least a quarter of the papers are long."""
    rng = random.Random(f"claim-check-link-synth-{seed}")
    plan = []
    for kind in KINDS:
        styles = rng.sample(STYLES, len(STYLES))
        long = set(rng.sample(range(per_kind), -(-per_kind // 4)))
        plan += [(kind, styles[i % len(styles)], i in long) for i in range(per_kind)]
    rng.shuffle(plan)
    return [_paper(rng, *what, f"m{i:03d}") for i, what in enumerate(plan, 1)]

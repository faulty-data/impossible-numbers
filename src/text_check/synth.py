"""Made-up sentences with known answers, for measuring Text Check before any real paper (task 5).

Every item is one sentence that reports one test, printed the way a reader would see it. Honest items print the
p that the true statistic gives. Planted items replace it: a planted gross item prints a p on the other side of .05
(at least .02 from .05 in the printed value); a planted minor item prints a wrong p on the same side, at least a
factor of 3 from the true p.

A planted item is kept only when its error is plain from the printed numbers themselves: the generator checks, with
its own small computation (not the one in ``recompute``), that the printed p cannot come from any value the printed
statistic and df could stand for, and, for a gross item, that every such value lies on the other side of .05.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from decimal import Decimal

from scipy import stats

TRUTHS = ("honest", "planted_gross", "planted_minor")
KINDS = ("t", "F", "chi2", "r", "z")
ALPHA = 0.05


@dataclass(frozen=True)
class Item:
    sentence: str
    truth: str


@dataclass(frozen=True)
class Frame:
    template: str              # with {T} for the test and {P} for the p
    open: str = "("
    close: str = ")"
    pword: str = "p"
    space: str = " "
    minus: str = "-"
    chi: str = "χ2"
    with_n: bool = False
    welch: bool = False
    scientific: bool = False
    leading_zero: bool = False


FRAMES: tuple[Frame, ...] = (
    Frame("The groups differed, {T}, {P}."),
    Frame("There was a clear difference ({T}, {P}).", chi="χ²"),
    Frame("We observed an effect [{T}; {P}].", open="[", close="]", chi="chi-square"),
    Frame("The result was plain: {T}, {P}.", pword="P", leading_zero=True, chi="X2"),
    Frame("Scores changed over the sessions, {T}; {P}, as expected.", minus="\u2212", chi="chi2"),
    Frame("As predicted, the association held ({T}: {P}).", pword="p-value", chi="Chi-squared"),
    Frame("Results: {T}, {P}.", space="\u2009", minus="\u2212", chi="χ²"),
    Frame("{T}, {P}, for the main comparison.", space="\u00a0", with_n=True),
    Frame("In Study 2 the pattern repeated, {T}, {P}, and was stable.", leading_zero=True, chi="chi square"),
    Frame("The second measure also differed ({T}), {P}.", chi="χ2", with_n=True),
    Frame("The unequal-variance test gave {T}, {P}.", welch=True),
    Frame("With unequal variances allowed, {T}, {P}, the gap remained.", welch=True, minus="\u2212", pword="P"),
    Frame("The difference was large, {T}, {P}.", scientific=True),
    Frame("Again the groups differed, {T}, {P}.", scientific=True, pword="P", leading_zero=True, chi="χ²"),
    Frame("The interaction was {T}, {P}.", open="[", close="]", space="\u00a0", minus="\u2013"),
    Frame("Ratings rose from the first to the last trial ({T}, {P}).", pword="p-value", scientific=True,
          chi="X2"),
    Frame("Older participants scored higher, {T},{P}.", space="", chi="chi-square"),
    Frame("For the control items the effect was {T}; {P}.", minus="\u2212", space="\u2009", welch=True),
    Frame("Among the 412 children, {T}, {P}.", chi="Chi-square", with_n=True, leading_zero=True),
    Frame("The model term was reliable, {T}, {P}, see the next part.", pword="P", chi="χ2"),
)


# ---------------------------------------------------------------- the generator's own interval arithmetic

def _interval(text: str) -> tuple[float, float]:
    x = abs(Decimal(text))
    d = len(text.split(".", 1)[1]) if "." in text else 0
    h = Decimal(5).scaleb(-(d + 1))
    return float(max(x - h, Decimal(0))), float(x + 2 * h)


def _p_of(kind: str, s: float, a: float, b: float) -> float:
    if kind == "t":
        return 2 * stats.t.sf(s, a)
    if kind == "z":
        return 2 * stats.norm.sf(s)
    if kind == "r":
        return 0.0 if s >= 1 else 2 * stats.t.sf(s * math.sqrt(a / (1 - s * s)), a)
    if kind == "chi2":
        return stats.chi2.sf(s, a)
    return stats.f.sf(s, a, b)


def _computed(kind: str, stat: str, df1: str | None, df2: str | None) -> tuple[float, float]:
    s_lo, s_hi = _interval(stat)
    if kind == "r":
        s_hi = min(s_hi, 1.0)
    a_set = [1.0] if df1 is None else (sorted(set(_interval(df1))) if "." in df1 else [float(df1)])
    if kind == "r" and df1 is not None and df1.isdigit() and int(df1) > 3:
        a_set = a_set + [float(int(df1) - 2)]  # amendment A3: the printed df of r may be N
    b_set = [1.0] if df2 is None else [float(df2)]
    ps = [min(1.0, max(0.0, float(_p_of(kind, s, a, b)))) for s in (s_lo, s_hi) for a in a_set for b in b_set]
    return min(ps), max(ps)


def _printed(op: str, value: str) -> tuple[float, float]:
    """The printed p as a closed interval (the generator only needs it to stay clear of the computed range)."""
    if "e" in value:
        mant, exp = value.split("e")
        lo, hi = _interval(mant)
        return lo * 10 ** int(exp), hi * 10 ** int(exp)
    v = float(value)
    if op == "<":
        return 0.0, v
    if op == "=":
        return _interval(value)
    raise ValueError(op)


# ---------------------------------------------------------------- printing

def _fmt(x: float, decimals: int, leading_zero: bool = True) -> str:
    s = f"{x:.{decimals}f}"
    if not leading_zero and s.startswith("0."):
        s = s[1:]
    return s


def _p_text(frame: Frame, op: str, value: str) -> str:
    sp = frame.space
    shown = value
    if "e" in value:
        mant, exp = value.split("e")
        exp_s = exp.replace("-", frame.minus)
        shown = f"{mant} × 10{exp_s}" if sp else f"{mant}×10{exp_s}"
    op_s = {"<": "<", "=": "="}[op]
    return f"{frame.pword}{sp}{op_s}{sp}{shown}"


def _test_text(frame: Frame, kind: str, df1: str | None, df2: str | None, stat: str, n: int) -> str:
    sp = frame.space
    stat = stat.replace("-", frame.minus)
    o, c = frame.open, frame.close
    if kind == "t":
        return f"t{o}{df1}{c}{sp}={sp}{stat}"
    if kind == "F":
        return f"F{o}{df1},{sp or ' '}{df2}{c}{sp}={sp}{stat}"
    if kind == "chi2":
        inside = f"{df1}, N{sp}={sp}{n}" if frame.with_n else df1
        return f"{frame.chi}{o}{inside}{c}{sp}={sp}{stat}"
    if kind == "r":
        return f"r{o}{df1}{c}{sp}={sp}{stat}"
    return f"z{sp}={sp}{stat}"


# ---------------------------------------------------------------- one item

def _draw_test(rng: random.Random, kind: str, frame: Frame):
    """A true test and its printed statistic: (true p, stat text, df1 text, df2 text, n)."""
    while True:
        p = 10 ** rng.uniform(-6, math.log10(0.9))
        df1 = df2 = None
        n = rng.randint(40, 2000)
        if kind == "t":
            if frame.welch:
                d = rng.uniform(10, 400)
                df1 = f"{d:.1f}"
            else:
                d = rng.randint(10, 400)
                df1 = str(d)
            x = stats.t.isf(p / 2, d)
            stat = _fmt(x * rng.choice((1, -1)), 2)
        elif kind == "F":
            a, b = rng.randint(1, 5), rng.randint(10, 400)
            df1, df2 = str(a), str(b)
            stat = _fmt(stats.f.isf(p, a, b), 2)
        elif kind == "chi2":
            a = rng.randint(1, 6)
            df1 = str(a)
            stat = _fmt(stats.chi2.isf(p, a), 2)
        elif kind == "r":
            d = rng.randint(10, 400)
            df1 = str(d)
            t = stats.t.isf(p / 2, d)
            r = t / math.sqrt(t * t + d)
            decimals = rng.choice((2, 3))
            stat = _fmt(r, decimals, leading_zero=frame.leading_zero)
            if abs(float(stat)) >= 1:
                stat = _fmt(r, 3, leading_zero=frame.leading_zero)
            if abs(float(stat)) >= 1:
                continue
            if rng.random() < 0.5:
                stat = "-" + stat
        else:
            x = stats.norm.isf(p / 2)
            stat = _fmt(x * rng.choice((1, -1)), 2)
        if float(stat.lstrip("-")) == 0:
            continue
        return p, stat, df1, df2, n


def _honest_p(rng: random.Random, frame: Frame, p: float) -> tuple[str, str]:
    lz = frame.leading_zero
    if p < 0.001:
        if frame.scientific and rng.random() < 0.7:
            e = math.floor(math.log10(p))
            mant = p / 10 ** e
            m = f"{mant:.1f}"
            if m == "10.0":
                m, e = "1.0", e + 1
            return "=", f"{m}e{e}"
        return "<", _fmt(0.001, 3, lz)
    style = rng.random()
    if p < 0.01 and style < 0.15:
        return "<", _fmt(0.01, 2, lz)
    if p < 0.05 and style < 0.3:
        return "<", _fmt(0.05, 2, lz)
    decimals = rng.choice((2, 3))
    return "=", _fmt(p, decimals, lz)


def _gross_p(rng: random.Random, frame: Frame, p: float) -> tuple[str, str]:
    lz = frame.leading_zero
    if p < ALPHA:
        v = rng.uniform(0.07, 0.9)
        return "=", _fmt(v, rng.choice((2, 3)), lz)
    style = rng.random()
    if style < 0.15:
        return "<", _fmt(0.01, 2, lz)
    if style < 0.25:
        return "<", _fmt(0.001, 3, lz)
    v = 10 ** rng.uniform(-3, math.log10(0.03))
    return "=", _fmt(v, 3, lz)


def _minor_p(rng: random.Random, frame: Frame, p: float) -> tuple[str, str] | None:
    lz = frame.leading_zero
    factor = 10 ** rng.uniform(math.log10(3), math.log10(30))
    if p < ALPHA:
        ups = p * factor
        downs = p / factor
        cand = [x for x in (ups, downs) if 0.001 <= x <= 0.045]
    else:
        ups = p * factor
        downs = p / factor
        cand = [x for x in (ups, downs) if 0.06 <= x <= 0.99]
    if not cand:
        return None
    v = rng.choice(cand)
    return "=", _fmt(v, 3 if v < 0.1 else rng.choice((2, 3)), lz)


def _clear_error(kind, stat, df1, df2, op, value, gross: bool, p_true: float) -> bool:
    lo, hi = _computed(kind, stat, df1, df2)
    plo, phi = _printed(op, value)
    margin = 1e-6
    if not (phi < lo * (1 - margin) or plo > hi * (1 + margin)):
        return False                                   # the printed p could come from the printed numbers
    below_true = p_true < ALPHA
    if gross:
        if below_true:
            return hi < ALPHA * (1 - margin) and plo >= ALPHA
        return lo >= ALPHA * (1 + margin) and phi < ALPHA
    if below_true:
        return phi < ALPHA and hi < ALPHA
    return plo >= ALPHA and lo >= ALPHA


def _item(rng: random.Random, kind: str, truth: str) -> Item:
    while True:
        frame = rng.choice(FRAMES)
        p, stat, df1, df2, n = _draw_test(rng, kind, frame)
        if truth == "honest":
            op, value = _honest_p(rng, frame, p)
        elif truth == "planted_gross":
            op, value = _gross_p(rng, frame, p)
            if not _clear_error(kind, stat, df1, df2, op, value, True, p):
                continue
        else:
            got = _minor_p(rng, frame, p)
            if got is None:
                continue
            op, value = got
            if not _clear_error(kind, stat, df1, df2, op, value, False, p):
                continue
        sentence = frame.template.format(T=_test_text(frame, kind, df1, df2, stat, n), P=_p_text(frame, op, value))
        return Item(sentence=sentence, truth=truth)


def make_items(seed: int, n_honest: int, n_planted: int) -> list[Item]:
    """``n_honest`` honest items and ``n_planted`` planted ones (half gross, half minor), kinds in equal shares."""
    rng = random.Random(f"text-check-synth-{seed}")
    plan = ["honest"] * n_honest + ["planted_gross"] * (n_planted - n_planted // 2) + ["planted_minor"] * (n_planted // 2)
    items, counts = [], {t: 0 for t in TRUTHS}
    for truth in plan:
        items.append(_item(rng, KINDS[counts[truth] % len(KINDS)], truth))
        counts[truth] += 1
    order = list(range(len(items)))
    rng.shuffle(order)
    return [items[i] for i in order]

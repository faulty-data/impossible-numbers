"""Find reported tests in plain text (rules R1 and R2; the sentence that rule R8 reads).

The text is normalised first (``normalise``); every match keeps a map back to the text as printed, so a result's
``text`` and ``p_raw`` are the printed characters, while its ``sentence`` and numbers are the normalised ones.
"""
from __future__ import annotations

import re
import unicodedata

from .numbers import p_value_point
from .recompute import Reported

PAIRING_WINDOW = 60

MINUS_LIKE = "\u2212\u2012\u2013\u2014\ufe63\uff0d\u2010\u2011"
_DROP = {"\u200b", "\u200c", "\u200d", "\u2060", "\u2061", "\u2062", "\u2063", "\u2064", "\ufeff", "\u00ad"}


# ---------------------------------------------------------------- normalisation with a map back to the input

class _Mapped:
    """A string with, for each of its characters, the span of input characters it came from."""

    __slots__ = ("s", "lo", "hi")

    def __init__(self, s: str, lo: list[int], hi: list[int]):
        self.s, self.lo, self.hi = s, lo, hi

    def sub(self, pattern: re.Pattern, repl) -> "_Mapped":
        out, lo, hi = [], [], []
        pos = 0
        for m in pattern.finditer(self.s):
            a, b = m.span()
            out.append(self.s[pos:a]); lo.extend(self.lo[pos:a]); hi.extend(self.hi[pos:a])
            new = repl(m) if callable(repl) else repl
            if b > a:
                src_lo, src_hi = self.lo[a], self.hi[b - 1]
            else:
                src_lo = src_hi = self.lo[a] if a < len(self.lo) else (self.hi[-1] if self.hi else 0)
            out.append(new); lo.extend([src_lo] * len(new)); hi.extend([src_hi] * len(new))
            pos = b
        out.append(self.s[pos:]); lo.extend(self.lo[pos:]); hi.extend(self.hi[pos:])
        return _Mapped("".join(out), lo, hi)

    def source(self, a: int, b: int) -> tuple[int, int]:
        if b <= a:
            return (self.lo[a], self.lo[a]) if a < len(self.lo) else (0, 0)
        return self.lo[a], self.hi[b - 1]


_SPACES = re.compile(r" {2,}")
_CHI = re.compile(r"(?<![\w.])(?:[χΧ]\s*\^?\s*2|[χΧ]|X\s*2|chi\s*-?\s*2|chi[\s-]*squared?)\s*(?=[(\[])", re.I)
_TIMES = re.compile(r"(?<=\d)\s*[×x*·⋅]\s*(?=10\s*\^?\s*[-+]?\s*\d)")


def _char(c: str) -> str:
    if c in _DROP:
        return ""
    if c in MINUS_LIKE:
        return "-"
    if c in "\t\n\r\f\v" or unicodedata.category(c) == "Zs":
        return " "
    n = unicodedata.normalize("NFKC", c)
    return "".join("-" if x in MINUS_LIKE else (" " if unicodedata.category(x) == "Zs" else x) for x in n)


def _normalise_mapped(text: str) -> _Mapped:
    out, lo, hi = [], [], []
    for i, c in enumerate(text):
        n = _char(c)
        out.append(n); lo.extend([i] * len(n)); hi.extend([i + 1] * len(n))
    m = _Mapped("".join(out), lo, hi)
    m = m.sub(_SPACES, " ")
    m = m.sub(_CHI, "chi2")
    m = m.sub(_TIMES, " x ")
    return m


def normalise(text: str) -> str:
    """NFKC; minus-like characters to ``-``; space-like characters to one plain space; chi-square spellings
    before a bracket to ``chi2``; a multiplication sign between a number and ``10`` to `` x ``."""
    return _normalise_mapped(unicodedata.normalize("NFC", text)).s


# ---------------------------------------------------------------- sentences

_ABBREVIATIONS = {
    "e.g.", "i.e.", "al.", "vs.", "cf.", "fig.", "p.", "n.",
    # Further abbreviations that end in a full stop inside a sentence (a longer sentence only ever widens the
    # reading of rule R8, so these go the paper's way).
    "figs.", "eq.", "eqs.", "ref.", "refs.", "no.", "nos.", "approx.", "ca.", "resp.", "viz.", "pp.", "vol.",
    "dr.", "prof.", "mr.", "ms.", "mrs.", "st.", "sp.", "spp.", "var.", "ssp.", "suppl.", "tab.", "e.g", "i.e",
}
_LEAD = "([{\"'“‘"


def _is_abbreviation(s: str, i: int) -> bool:
    m = re.search(r"(\S+)$", s[: i + 1])
    if not m:
        return False
    token = m.group(1).lstrip(_LEAD)
    if token.lower() in _ABBREVIATIONS:
        return True
    return re.fullmatch(r"(?:[A-Z]\.)+", token) is not None


def _sentence_spans(s: str) -> list[tuple[int, int]]:
    spans, start, depth, n = [], 0, 0, len(s)
    for i, ch in enumerate(s):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch in ".?!" and depth == 0 and i + 1 < n and s[i + 1] == " ":
            k = i + 1
            while k < n and s[k] == " ":
                k += 1
            if k < n and not s[k].isupper():
                continue
            if ch == "." and _is_abbreviation(s, i):
                continue
            spans.append((start, i + 1))
            start = k
    if start < n:
        spans.append((start, n))
    return [(a, b) for a, b in spans if s[a:b].strip()]


def sentences(text: str) -> list[str]:
    s = normalise(text)
    return [s[a:b].strip() for a, b in _sentence_spans(s)]


# ---------------------------------------------------------------- tests and their p

_NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"
_END = r"(?!\d)(?!\.\d)"
_STAT = rf"(?P<stat>[-+]?\s?{_NUM}){_END}"
_DF = r"\d+(?:\.\d+)?"
# Amendment D1: a thousands separator, only in the one df of t and in the second df of F (after "df1, ").
_DFK = r"(?:\d{1,3}(?:,\d{3})+(?![\d.])|\d+(?:\.\d+)?)"
_DFQ = r"(?:df\s*=\s*)?"
_OPEN, _CLOSE = r"[(\[]", r"[)\]]"
_EQ = r"\s*=\s*"
_START = r"(?<![\w.'’])"

_KIND_PATTERNS = (
    ("t", re.compile(rf"{_START}t\s*(?:{_OPEN}\s*{_DFQ}(?P<df1>{_DFK})\s*{_CLOSE})?{_EQ}{_STAT}")),
    ("F", re.compile(rf"{_START}F\s*(?:{_OPEN}\s*{_DFQ}(?P<df1>{_DF})\s*(?:[,;/]\s*(?P<df2>{_DF})|[,;]\s+(?P<df2k>{_DFK}))\s*{_CLOSE})?"
                     rf"{_EQ}{_STAT}")),
    ("chi2", re.compile(rf"{_START}(?:chi2\s*{_OPEN}\s*{_DFQ}(?P<df1>{_DF})\s*(?:[,;]\s*[Nn]\s*=\s*\d[\d,]*\s*)?"
                        rf"{_CLOSE}|chi2|[χΧ]\s*2|X2|chi[\s-]*squared?){_EQ}{_STAT}", re.I)),
    ("r", re.compile(rf"{_START}r\s*(?:{_OPEN}\s*{_DFQ}(?P<df1>{_DF})\s*{_CLOSE})?{_EQ}{_STAT}")),
    ("z", re.compile(rf"{_START}[zZ]{_EQ}{_STAT}")),
)

_SEPARATORS = re.compile(r"[\s,;:)\]]*")
_P_VALUE = rf"(?P<mant>{_NUM})(?:\s*x\s*10\s*\^?\s*(?P<exp>[-+]?\s*\d+)|\s*[eE]\s*(?P<exp2>[-+]?\d+))?{_END}"
_P = re.compile(rf"(?:[pP](?:\s*-?\s*[vV][aA][lL][uU][eE]s?)?)(?![\w])\s*"
                rf"(?P<op>=\s*<|=\s*>|=\s*≤|=\s*≥|<=|>=|=<|=>|≤|≥|⩽|⩾|≦|≧|=|<|>)\s*(?:{_P_VALUE})?")
_UNREAD_POWER = re.compile(r"\s*(?:(?:x|×|\*|·|⋅)\s*10|/|÷)")  # also a bound divided, as in "p < .05/3"
_TOKEN = re.compile(r"[^\s,;:)\]]{1,20}")
_OPS = {"=": "=", "<": "<", ">": ">", "<=": "<=", ">=": ">=", "=<": "<=", "=>": ">=",
        "≤": "<=", "≥": ">=", "⩽": "<=", "⩾": ">=", "≦": "<=", "≧": ">="}


def _op(raw: str) -> str:
    """The comparison as printed; "p = < .001" (amendment C2) reads as the bound after the equals sign."""
    if re.fullmatch(r"=\s+[<>≤≥]", raw) or raw in ("=≤", "=≥"):
        return _OPS[raw[-1]]
    return _OPS[raw]


def _p_value(m: re.Match) -> str | None:
    mant = m.group("mant")
    if mant is None:
        return None
    exp = m.group("exp") or m.group("exp2")
    value = f"{mant}e{int(exp.replace(' ', ''))}" if exp else mant
    try:
        if p_value_point(value) > 1:
            return None
    except ValueError:
        return None
    return value


def _find_tests(s: str) -> list[tuple[str, re.Match]]:
    found = []
    for kind, pat in _KIND_PATTERNS:
        for m in pat.finditer(s):
            found.append((m.start(), -m.end(), kind, m))
    found.sort(key=lambda x: (x[0], x[1]))
    kept, last_end = [], -1
    for start, neg_end, kind, m in found:
        if start < last_end:
            continue
        kept.append((kind, m))
        last_end = -neg_end
    return kept


def extract(text: str, section: str, window: int = PAIRING_WINDOW) -> list[Reported]:
    """Every reported test in ``text``, in order; one whose p cannot be read has ``p_op = p_value = None``."""
    original = unicodedata.normalize("NFC", text)
    mapped = _normalise_mapped(original)
    s = mapped.s
    out: list[Reported] = []
    for a, b in _sentence_spans(s):
        sent = s[a:b]
        sentence = sent.strip()
        for kind, m in _find_tests(sent):
            stat = m.group("stat").replace(" ", "")
            df1 = m.groupdict().get("df1")
            df2 = m.groupdict().get("df2") or m.groupdict().get("df2k")
            df1 = df1.replace(",", "") if df1 else df1
            df2 = df2.replace(",", "") if df2 else df2
            end = m.end()
            sep = _SEPARATORS.match(sent, end)
            after = sep.end()
            p_op = p_value = None
            p_raw = ""
            stop = end
            pm = _P.match(sent, after) if after - end <= window else None
            if pm:
                p_raw_span = (after, pm.end())
                value = _p_value(pm)
                if value is not None and _UNREAD_POWER.match(sent, pm.end()):
                    value = None  # "0.22 x 10" with an exponent that cannot be read: not the mantissa alone
                if value is not None:
                    p_op, p_value = _op(pm.group("op")), value
                    stop = pm.end()
                else:
                    tok = _TOKEN.match(sent, pm.end())
                    p_raw_span = (after, tok.end() if tok else pm.end())
                lo, hi = mapped.source(a + p_raw_span[0], a + p_raw_span[1])
                p_raw = original[lo:hi].strip()
            elif after < len(sent) and after - end <= window:
                tok = _TOKEN.match(sent, after)
                if tok and tok.group(0).lower().rstrip(".") in ("ns", "n.s", "n. s"):
                    lo, hi = mapped.source(a + after, a + tok.end())
                    p_raw = original[lo:hi]
            lo, hi = mapped.source(a + m.start(), a + stop)
            out.append(Reported(kind=kind, df1=df1, df2=df2 if kind == "F" else None, stat=stat, p_op=p_op,
                                p_value=p_value, p_raw=p_raw, text=original[lo:hi], sentence=sentence,
                                section=section))
    return out

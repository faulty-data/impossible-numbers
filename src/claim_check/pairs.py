"""Items B3 and B4: which claims the two readings agree on, and which of those the paper's own test does not show."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from lead_tools.sources import normalise as normalise_quote

from .borrowed import _NUM
from .decide import why_no_effect
from .linking import default_settings, sentence_key, two_lines
from .read import _INTERVAL, LOW_BOUND, UNREADABLE_P, Result, _inside, read_results
from .run import _P_MENTION, _own_p_shows_effect
from .rows import before_another_test, characters, crude_and_adjusted, is_legend, may_rest_on_crude, without_legend
from .settings import Settings
from .tables import header_of, own_cells, without_header

SAYS = ("The sentence states an effect; the paper's own test of it, quoted here, does not show one at the "
        ".05 level.")

ONE_READING = "sentence in one reading only"
DIFFERENT = "the two readings quote different tests"
LABELS = "the two readings give different row labels"
SEVERAL = "more than one candidate pair for the sentence"

NOT_READ = "test not readable"
SHOWS = "a result in the quote shows an effect or could"
DISAGREE = "interval and its own p disagree"
SEVERAL_P = "more than one p in the quote"
LEGEND = "only a legend, or a mark without its row"
BOTH_MARKS = "a mark beside a star, a dagger or a p below a bound"
OTHER_TEST = "a test of something else"
CAUTIOUS = "the sentence itself holds a cautious or denying word"

_NUMBER = re.compile(rf"(?<![\w.]){_NUM}")
_LEVEL = re.compile(r"(\d+(?:\.\d+)?)\s*%")
# Something beside a mark that it can belong to: a word that is not a legend's heading, or a printed statistic.
_CONTENT = re.compile(r"(?<![^\W_])(?!(?:notes?|legend|key|abbreviations?)(?![^\W_]))[^\W\d_]{2,}|\d*\.\d|=\s*\d", re.I)
# A footnote's sign with the p it stands for ("a p > .05"), and nothing else.
_SIGN_LEGEND = re.compile(rf"(?:[^\w\s(\[]\s*|[a-oq-z]\s+)[pP](?:[\s-]*values?)?\s*(?:>=?|\u2265)\s*{_NUM}\.?")
# A row's label without a decimal number in it, then whole and decimal numbers, of which the last four are the ratio, its
# limits and its p.
_DATA_ROW = re.compile(
    rf"\s+(?:(?!\d*\.\d).)*?(?:(?<![\w.,<>=-]){_NUM}\s+)*?(?<![\w.,<>=-])(?P<e>{_NUM})\s+(?P<low>{_NUM})\s+(?P<high>{_NUM})\s+"
    rf"(?P<op><=|>=|[<>=\u2264\u2265])?\s*(?P<p>{_NUM})[\s|]*")


@dataclass(frozen=True)
class Pair:
    sentence: str
    first: dict                # the claim as reading 1 gave it
    second: dict               # and reading 2


def _numbers(quote: str) -> list[str]:
    return _NUMBER.findall(characters(quote))


def _run_inside(short: list[str], long: list[str]) -> bool:
    return any(long[i: i + len(short)] == short for i in range(len(long) - len(short) + 1))


def _same_test(a: str, b: str, settings: Settings) -> bool:
    """B3 and B3a: the same numbers, or the shorter quote's numbers as a run inside the longer's. A quote without a
    number has only its words to go by."""
    x, y = _numbers(a), _numbers(b)
    if not x or not y:
        return normalise_quote(a) == normalise_quote(b)
    if x == y:
        return True
    if len(x) > len(y):
        a, x, y = b, y, x
    return _run_inside(x, y) and (len(x) > 1 or _mark(a, settings) is not None)


def _label(claim: dict) -> str:
    return normalise_quote(claim.get("row_label") or "")


def _by_sentence(claims, settings: Settings) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for c in claims:
        key = sentence_key(c["sentence"], settings)
        out.setdefault(normalise_quote(c["sentence"]) if key is None else key, []).append(c)
    return out


def pair_readings(kept_1, kept_2, settings: Settings | None = None) -> tuple[list[Pair], Counter]:
    """The pairs of two lists of kept claims, and a count by reason of the sentences that gave none."""
    settings = settings or default_settings()
    first, second = _by_sentence(kept_1, settings), _by_sentence(kept_2, settings)
    pairs, counted = [], Counter()
    for sentence in dict.fromkeys([*first, *second]):
        if sentence not in first or sentence not in second:
            counted[ONE_READING] += 1
            continue
        same = [(a, b) for a in first[sentence] for b in second[sentence]
                if _same_test(a["test_quote"], b["test_quote"], settings)]
        found = [(a, b) for a, b in same if _label(a) == _label(b)]
        if len(found) == 1:
            pairs.append(Pair(found[0][0]["sentence"], *found[0]))
        else:
            counted[SEVERAL if found else LABELS if same else DIFFERENT] += 1
    return pairs, counted


# ---------------------------------------------------------------- B4, the decision

def _tied_to_its_row(quote: str, s: str, settings: Settings) -> bool:
    """False when the mark is a footnote's and the row it is quoted with does not carry the footnote's sign."""
    k = settings.linking
    if (m := k.footnote_re.search(s)) and not re.search(rf"(?<![A-Za-z]){m['sign']}(?![A-Za-z0-9])", s[:m.start()]):
        return False
    lines = [characters(x) for x in two_lines(quote) or ()]
    if not lines or k.mark_re.search(lines[0]):
        return True
    m = k.mark_re.search(lines[1])
    if not m or _CONTENT.search(k.mark_word_re.sub(" ", lines[1])):
        return True                                    # the second line is a row of its own, not a bare footnote
    sign = lines[1][: m.start()].strip()
    return bool(sign) and re.search(rf"(?<![A-Za-z.]){re.escape(sign)}(?![\w.])", lines[0]) is not None


def _mark(quote: str, settings: Settings) -> str | None:
    """B4a: the mark of a quote that also holds the row or the test it belongs to."""
    s = settings.linking.legend_re.sub(" ", characters(quote))
    m = settings.linking.mark_re.search(s)
    if not m or not _CONTENT.search(settings.linking.mark_word_re.sub(" ", s)):
        return None
    return m.group(0) if _tied_to_its_row(quote, s, settings) else None


def _header_row(quote: str, s: str, settings: Settings) -> tuple[str | None, str | None] | None:
    """The reading of "header row, data row" where the header names a ratio, its two limits and its p, in that order
    and last; None when the quote has no such header."""
    k = settings.linking
    names = list(settings.ratio_re.finditer(s))
    header = next((m for n in names if (m := k.header_rest_re.match(s, n.end()))), None)
    if header is None:
        return None
    both = two_lines(quote)
    row = _DATA_ROW.fullmatch(s, header.end())
    levels = {float(x) for x in _LEVEL.findall(s[: header.end()])}
    if (len(names) > 1 or row is None or levels - {settings.interval_level}
            or both and characters(both[0]).rstrip(" |") != s[: header.end()].rstrip(" |")):
        return None, NOT_READ
    e, low, high = row["e"], row["low"], row["high"]
    ps, _ = read_results(f"p {row['op'] or '='} {row['p']}", settings)
    if len(ps) != 1 or not _inside(e, low, high) or float(low) >= float(high):
        return None, NOT_READ
    why = why_no_effect(Result("ratio", row.group(0), 0, estimate=e, low=low, high=high), settings)
    why_p = why_no_effect(ps[0], settings)
    if why and why_p:
        return f"{why}; {why_p}", None
    return None, DISAGREE if why or why_p else SHOWS


def _header_above(quote: str, tables, settings: Settings) -> str | None:
    """B4h: the header row that the table of a quoted row prints above it, where that row names no statistic itself."""
    header = None if settings.ratio_re.search(characters(quote)) else header_of(quote, tables, settings)
    return header if header and settings.ratio_re.search(characters(header)) else None


_PLAIN_CELL = re.compile(r"[\d.,%()\u00b1/\s-]*")


def _read_cells(cells: list[str], settings: Settings) -> tuple[str | None, str | None]:
    """B4j: the claimed outcome's cells of the quoted rows: numbers and one mark, or not read."""
    whole = " ; ".join(characters(c) for c in cells)
    if settings.linking.both_marks_re.search(whole):
        return None, BOTH_MARKS
    marks = [m.group(0) for c in cells if (m := settings.linking.mark_re.search(characters(c)))]
    rest = settings.linking.mark_word_re.sub(" ", whole.replace(";", " "))
    if len(marks) != 1 or not _PLAIN_CELL.fullmatch(rest) or not re.search(r"\d", rest):
        return None, NOT_READ
    return f'the paper marks the test "{marks[0]}"', None


def _read_adjusted(ratio: Result, own: Result | None, settings: Settings) -> tuple[str | None, str | None]:
    """B4g: what the adjusted result shows."""
    whys = [why_no_effect(r, settings) for r in (ratio, own) if r]
    if all(whys):
        return "adjusted: " + "; ".join(whys), None
    return None, DISAGREE if any(whys) else SHOWS


def _read_test(claim: dict, settings: Settings, tables=(), text: str = "") -> tuple[str | None, str | None]:
    """(why the quoted test shows no effect, None), or (None, why it is not taken to show none)."""
    quote, k = claim["test_quote"], settings.linking
    whole = characters(quote.replace("|", " "))
    if k.other_test_re.search(characters(claim.get("row_label") or "")):
        return None, OTHER_TEST
    if k.other_test_re.search(whole):
        if (cut := before_another_test(whole, settings)) is None:
            return None, OTHER_TEST
        quote = whole = cut
    if _SIGN_LEGEND.fullmatch(whole):
        return None, LEGEND
    rows = [x for x in quote.splitlines() if x.strip() and not is_legend(x, settings)]
    if k.mark_re.search(characters(" ".join(rows))):
        cells = own_cells(rows, claim.get("outcome") or "", claim["sentence"], tables, settings)
        if cells is not None:
            return _read_cells(cells, settings)
    quote = without_legend(without_header(quote, tables, settings), settings)
    if sum(bool(x.strip()) for x in quote.splitlines()) > 2:
        return None, NOT_READ                          # more than a row with its header or its footnote
    whole = characters(quote.replace("|", " "))
    if (both := crude_and_adjusted(whole, settings)) and not may_rest_on_crude(text, settings):
        return _read_adjusted(*both, settings)
    mark = _mark(quote, settings)
    if mark and k.both_marks_re.search(whole):
        return None, BOTH_MARKS
    if header := _header_above(quote, tables, settings):
        quote = header + "\n" + quote
        whole = characters(quote)
    if (got := _header_row(quote, whole, settings)) is not None:
        return got
    s = k.legend_re.sub(" ", whole)
    results, skipped = read_results(s, settings)
    ratios, ps = [r for r in results if r.kind == "ratio"], [r for r in results if r.kind == "p"]
    whys = [why_no_effect(r, settings) for r in results]
    if any(why_no_effect(r, settings) and _own_p_shows_effect(s, r, results) for r in ratios):
        return None, DISAGREE
    if not all(whys):
        return None, SHOWS
    if results and k.both_marks_re.search(whole):
        # B4k: a result that shows no effect beside a star, a dagger or a p below a bound: the paper's own mark says
        # the opposite, and code cannot tell which of the two is the slip.
        return None, BOTH_MARKS
    if mark:
        return f'the paper marks the test "{mark}"', None
    if not results and k.mark_word_re.search(whole):
        return None, LEGEND
    mentions = len(_P_MENTION.findall(s))
    if not results or skipped[LOW_BOUND] or skipped[UNREADABLE_P]:
        return None, NOT_READ
    if ratios:
        # A p that is printed but not read could be the ratio's own and could show an effect. An interval that is not
        # read could be the one the claim is about, as in a row of crude and adjusted results under one header.
        if mentions > len(ps) or len(_INTERVAL.findall(s)) > len(ratios):
            return None, NOT_READ
        return "; ".join(whys), None
    return (None, SEVERAL_P) if mentions > 1 else (whys[0], None)


def _cautious(sentence: str, settings: Settings) -> bool:
    """B4e: the sentence holds a hold-back word of part A that part B does not allow, or a phrase part B adds."""
    link = settings.linking
    if link.guard_adds_re.search(sentence):
        return True
    return any(m.group(0).strip().lower() not in link.guard_allows for m in settings.hold_back_re.finditer(sentence))


def _same_outcome(pair: Pair) -> bool:
    names = [c.get("outcome") for c in (pair.first, pair.second)]
    return all(isinstance(n, str) for n in names) and len({normalise_quote(n).lower() for n in names}) == 1


def judge(pair: Pair, settings: Settings, tables=(), text: str = "") -> tuple[dict | None, str | None]:
    """(the flag, None) or (None, the reason there is none). The shorter quote must show no effect; of two with as
    many numbers, both must. Where one is longer, it must either show none by the same rules, or hold no result that
    shows an effect or ties: it may hold the paper's own p or an adjusted result that the shorter left off. The flag
    quotes the shorter. ``tables`` are the paper's, read by ``tables.read_tables``, and ``text`` is
    the paper's text."""
    # A reading may hand over a sentence that itself says the result was not significant. Such a sentence claims no
    # effect, so the code checks the sentence with the hold-back words of part A before anything else.
    if _cautious(pair.sentence, settings):
        return None, CAUTIOUS
    claims = sorted((pair.first, pair.second), key=lambda c: len(_numbers(c["test_quote"])))
    if not _same_outcome(pair):                        # then no column is the claim's (B4j)
        claims = [c | {"outcome": ""} for c in claims]
    different = len({len(_numbers(c["test_quote"])) for c in claims}) == 2
    whys = []
    for i, claim in enumerate(claims):
        why, reason = _read_test(claim, settings, tables, text)
        if different and i == 1:
            # The longer quote need not be readable as a whole, but no result read in it may show an effect or tie.
            results, _ = read_results(claim["test_quote"], settings)
            if reason and any(why_no_effect(r, settings) is None for r in results):
                return None, "the longer quote holds a result that shows an effect"
            continue
        if reason:
            return None, reason
        whys.append(why)
    quote = claims[0]["test_quote"]
    return {"sentence": pair.sentence, "row_label": claims[0].get("row_label") or "", "test_quote": quote,
            "header_row": _header_above(quote, tables, settings) or "", "where": claims[0].get("test_where"),
            "says": SAYS, "why": whys[0]}, None


def decide_pair(pair: Pair, settings: Settings, tables=(), text: str = "") -> dict | None:
    """The flag of a pair, or None."""
    return judge(pair, settings, tables, text)[0]

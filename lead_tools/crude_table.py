"""For the rule ratio-against-counts: is the printed ratio the plain crude one of the counts, by the paper's own table?

`names_crude` reads one heading, `not_plain` finds a word that speaks of any other ratio, and `prove` finds the claim's
two rows in the JATS XML and raises Unproved, with the condition that failed, unless every condition holds. A heading
must match a short list of forms in full; whatever is not on it is not crude. Every doubt goes the paper's way."""
from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from .sources import _INLINE, element_text, find_quote, normalise


class Unproved(ValueError):
    """The table does not show that the ratio is the crude one of the counts; the message says why not."""


# ---------------------------------------------------------------- headings and words

_INVISIBLE = dict.fromkeys((0x200b, 0x200c, 0x200d, 0x2060, 0xfeff))

_CRUDE = r"(?i:crude|un[- ]?adjusted|univaria(?:te|ble)|bivaria(?:te|ble))"
_ADJUSTED = r"(?i:adj(?:usted|\.)?|multi-?varia(?:te|ble))"
_MEASURE = r"(?:ORs?|RRs?|(?i:odds[- ]ratios?|risk ratios?|relative risks?)(?: ?\([cC]?(?:OR|RR)\))?)"
_INTERVAL = (r"(?:[,;:]? ?(?:with |at )?[(\[]? ?(?:\d\d(?:\.\d+)? ?(?:%|(?i:per ?cent)) ?)?"
             r"(?:CIs?|C\.I\.?|(?i:confidence (?:interval|limit)s?|interval))(?:[ ,:]{0,2}\d\d(?:\.\d+)? ?%)? ?[)\]]?)?")


def _forms(word: str, short: str) -> re.Pattern:
    return re.compile(rf"(?:{short}|{word}(?: (?i:analysis))?[,:]? (?:{_MEASURE}|{short})"
                      rf"|{_MEASURE}(?:, ?{word}| ?\({word}\))){_INTERVAL}")


_CRUDE_HEADING = _forms(_CRUDE, "[cC]ORs?")
_ADJUSTED_HEADING = _forms(_ADJUSTED, "[aA](?:OR|RR)s?")
_CRUDE_WORD = re.compile(r"\b[cC]ORs?\w{0,2}\b|(?i:crude|un[- ]?adj|univaria|bivaria)")
_CRUDE_P = re.compile(rf"{_CRUDE},? (?i:p(?:[- ]?values?)?)")

# Words that speak of a ratio, a model or a design whose ratio the four counts do not give.
_NOT_UN = r"(?<!un)(?<!un-)(?<!un )(?<!non-)(?<!non )(?<!\bnot )"
_SAYS_ADJUSTED = (rf"{_NOT_UN}adj(?!ac|ect|oin|unct)[a-z]*|\bmulti[- ]?varia\w*"
                  r"|\bc?aor(?:s|[a-z]?\d*)\b|\barr(?:s|[a-z]?\d*)\b")
_OTHER_WORDS = "|".join((
    # adjusted, by another name
    r"\ba\. ?o\. ?r\b", r"\bmultiple (?:\w+ ){0,2}(?:logistic|linear|regress|analys|variable|model|predictor)",
    r"\bmulti[- ]?(?:predictor|factor|level|nomial|ple[- ]adjust)", r"\bmv[ar]?\b", r"\bmutual", r"\bcontroll",
    r"\bcontrol (?:for|variable)", r"\baccount(?:s|ed|ing)? for\b", r"\b(?:into|in) account\b",
    r"\ballow(?:s|ed|ing)? for\b", r"\bcorrect(?:s|ed|ing)\b", r"\bajust", r"\bfully\b", r"\bholding\b",
    r"\bnet of\b", r"\bconsidering\b", r"\b(?:block|step) \d", r"covaria", r"\bconfound", r"\bindependent",
    r"\bfinal\b", r"\bpartial", r"\bstepwise", r"\b(?:backward|forward)\b", r"\bparsimon",
    # a model
    r"\bmodel", r"regress", r"\blogi(?:t\b|st)", r"\bprobit", r"\bglm", r"\bg?lmm\b", r"glimmix", r"cloglog",
    r"log[- ]?linear", r"subdistribution", r"\bgee\b", r"generali[sz]ed", r"estimating equation", r"\bmixed\b",
    r"\brandom", r"\bfixed[- ]effect", r"\bfrail", r"\bhierarch", r"\bnested", r"\bcluster", r"\bordinal",
    r"\bordered\b", r"\bproportional", r"\bcumulative", r"\bpolytomous", r"\bpoisson", r"log[- ]?binomial",
    r"\bcox\b", r"\bfirth", r"penali[sz]ed", r"\blasso\b", r"\bridge\b",
    # weights, matching, other designs
    r"(?<!birth )(?<!birth-)(?<!body )(?<!body-)\bweight", r"\biptw?\b", r"\bipwt?\b", r"inverse[- ]probab",
    r"\bpropensity", r"\bmatched", r"\bpaired\b", r"\bpeto\b", r"\bmatching\b", r"mcnemar", r"\bconditional",
    r"\bmantel", r"haenszel", r"\bstrat(?:if|um|a\b)", r"\bpooled", r"\bmeta[- ]?analy", r"\bsurvey",
    r"complex sampl", r"design effect", r"\bimput", r"standardi[sz]", r"bootstrap", r"bias[- .]corrected", r"\bbca\b",
    r"credible", r"\bcri\b", r"bayes", r"posterior", r"\bhpdi?\b", r"\bhdi\b", r"\btrend", r"\binteraction",
    # a ratio per unit
    r"\bper(?:[ -]+(?!cent\b)|\d)", r"/ ?\d+[- ]?(?:year|month|day|unit|point|kg|mg|cm|mm|sd)", r"\beach\b",
    r"\bevery\b", r"\bincrement", r"\bcontinuous", r"\badditional\b",
    r"\b(?:unit|year|month|day|sd|fold|point|kg|mg|g|cm|mm|deviation)s?[ -]+(?:increase|decrease|change|rise)",
    r"\b(?:increase|decrease|change|rise) (?:of|by|in)\b",
    # another measure
    r"\bhazards?\b", r"\b[acu]?(?:hr|irr|pr|por|shr|smr|sir|ir|idr)s?\b", r"\brates?\b", r"\bincidence\b",
    r"\bperson[- ]?(?:years?|months?|days?|time)", r"\bdifference", r"\bcoefficient", r"\bbeta\b", "β",
    r"\bcorrelation", r"\bpulmonale\b", r"\bprevalence\W+(?:\w+\W+){0,3}?(?:ratio|odds|or\b|model|regress)",
))
# In capitals as printed: a prefix or an ending glued to OR or RR. "FOR", "MAJOR" and the like do not match.
_GLUED = (r"\b(?:[aAmMwWpPiIsSgGhH]|[aA][dD][jJ]?|[mM][vVuUhH]|MVA)[-_. ]{0,2}(?:OR|RR)\w{0,3}\b"
          r"|\b(?:OR|RR)[-_]?(?!s\b)[a-z0-9]\w*")
_NOT_PLAIN = re.compile(rf"(?i:{_SAYS_ADJUSTED}|{_OTHER_WORDS})|{_GLUED}")
_EXEMPT = re.compile(rf"(?i:(?:{_SAYS_ADJUSTED})(?!\w)(?![ ,]*(?:for|by|to|on|with|using)\b))")
_ANY_RATIO = re.compile(r"\b\w{0,4}(?:OR|RR)s?\w{0,3}\b|(?i:\bodds|\bratios?\b|relative risk)")


def plain(text: str) -> str:
    return normalise(text.translate(_INVISIBLE))


def names_crude(heading: str) -> bool:
    """Is this one heading, as a whole, a crude odds ratio or risk ratio with or without its interval?"""
    heading = plain(heading)
    return bool(_CRUDE_HEADING.fullmatch(heading)) and not not_plain(heading)


def not_plain(text: str) -> str | None:
    """The first word that speaks of something other than the plain ratio of four counts."""
    found = _NOT_PLAIN.search(plain(text))
    return found[0].strip() if found else None


def names_a_ratio(text: str) -> bool:
    return bool(_ANY_RATIO.search(plain(text)))


# ---------------------------------------------------------------- the tables of the article

_NOT_THE_PAPER = ("sub-article", "response")
_RAISED = frozenset(("sup", "sub", "xref", "fn", "strike"))
_MARKS = "*†‡§¶#"
MOST_COLUMNS = 200


@dataclass(frozen=True)
class Table:
    lines: tuple[str, ...]              # the body rows as the paper's text has them
    problem: str | None                 # why its columns cannot be read
    labels: tuple[str, ...] = ()        # the heading of each column, header rows joined from the top
    rows: tuple[tuple[str, ...], ...] = ()
    parts: tuple[int, ...] = ()         # which tbody each row is in
    caption: str = ""
    notes: str = ""                     # everything else printed with the table outside its rows


def _local(element) -> str:
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""


def _flag(text: str | None) -> str:
    """A raised or circled digit is a footnote mark, which NFKC would glue to the number before it."""
    return "".join("^" + c if not c.isdecimal() and re.search(r"[0-9]", unicodedata.normalize("NFKC", c)) else c
                   for c in text or "")


def _cell(element) -> str:
    """The text of a cell, with ^ before whatever is raised, lowered or a link, other than plain signs."""
    def read(e) -> str:
        inside = _flag(e.text) + "".join(read(c) + _flag(c.tail) for c in e)
        if _local(e) in _RAISED and inside.strip().strip(_MARKS + " ,"):
            return "^" + inside.strip()
        return inside if _local(e) in _INLINE or _local(e) in _RAISED else f" {inside} "

    return plain(read(element))


def _span(cell, name: str) -> int:
    text = cell.get(name, "1").strip()
    if not re.fullmatch(r"[1-9]\d{0,2}", text):
        raise Unproved(f"a cell of the table has an unreadable {name}")
    return int(text)


def _cells(row) -> list:
    return [c for c in row if _local(c) in ("td", "th")]


def _labels(rows: list) -> tuple:
    """One label for each column from the header rows, or Unproved when the spans leave a doubt."""
    slots: dict = {}
    for y, row in enumerate(rows):
        x = 0
        for cell in _cells(row):
            while (y, x) in slots:
                x += 1
            wide, tall, text = _span(cell, "colspan"), _span(cell, "rowspan"), _cell(cell)
            if y + tall > len(rows):
                raise Unproved("a heading of the table spans rows below the header")
            for at in ((y + j, x + i) for j in range(tall) for i in range(wide)):
                if at in slots:
                    raise Unproved("the spanning headings of the table overlap")
                slots[at] = (id(cell), text)
            x += wide
    width = 1 + max((x for _, x in slots), default=-1)
    if not 0 < width <= MOST_COLUMNS or len(slots) != width * len(rows):
        raise Unproved("the header rows of the table are not of one length")
    labels = []
    for x in range(width):
        column = list(dict.fromkeys(slots[y, x] for y in range(len(rows))))
        texts = [text for _, text in column]
        if x and any(not text and any(texts[i + 1:]) for i, text in enumerate(texts)):
            raise Unproved("a heading of the table stands under an empty one, so what spans it is not certain")
        labels.append(" ".join(filter(None, texts)))
    if not all(labels[1:]):
        raise Unproved("a column of the table has no heading")
    return tuple(labels)


def _read(table, wrap, group) -> Table:
    trs = [(r, part) for i, part in enumerate(table) for r in ([part] if _local(part) == "tr" else part)
           if _local(r) == "tr"]
    heads = [r for r, part in trs if _local(part) == "thead"]
    foot = [r for r, part in trs if _local(part) == "tfoot"]
    if not heads:
        for r, _ in trs:
            if not _cells(r) or any(_local(c) != "th" for c in _cells(r)):
                break
            heads.append(r)
    chosen = {id(r) for r in heads + foot}
    body = [(r, id(part) if _local(part) == "tbody" else 0) for r, part in trs if id(r) not in chosen]
    lines = tuple(normalise(element_text(r)) for r, _ in body)
    try:
        if wrap is None:
            raise Unproved("the table stands outside a table-wrap, so its caption is not known")
        if sum(_local(e) == "table" for e in wrap.iter()) != 1:
            raise Unproved("more than one table is printed under one caption")
        if sum(_local(e) == "tr" for e in table.iter()) != len(trs) or sum(_local(p) == "thead" for p in table) > 1:
            raise Unproved("the rows of the table are not in one plain body with one header")
        if not heads:
            raise Unproved("the table has no header row")
        labels, rows = _labels(heads), []
        for r, _ in body:
            cells = _cells(r)
            if any(_span(c, "rowspan") != 1 for c in cells):
                raise Unproved("a cell in the body of the table spans rows")
            spans, texts = [_span(c, "colspan") for c in cells], [_cell(c) for c in cells]
            if sum(spans) != len(labels):
                raise Unproved("a row of the table is longer or shorter than its header")
            if max(spans) > 1 and sum(map(bool, texts)) > 1:
                raise Unproved("a cell among others in the body of the table spans columns")
            if sum(map(bool, texts)) > 1 and all(_local(c) == "th" for c in cells):
                raise Unproved("a second header stands in the body of the table")
            rows.append(tuple(t for text, wide in zip(texts, spans) for t in [text] + [""] * (wide - 1)))
    except Unproved as reason:
        return Table(lines, str(reason))
    captions = [element_text(c) for e in (wrap, group) if e is not None for c in e if _local(c) == "caption"]
    notes = [_outside(e) for e in (wrap, group) if e is not None] + [element_text(r) for r in foot]
    return Table(lines, None, labels, tuple(rows), tuple(part for _, part in body), " ".join(captions), " ".join(notes))


def _outside(element) -> str:
    """All text in the element but its caption and its tables."""
    out = [element.text or ""]
    for child in element:
        skip = _local(child) in ("caption", "table", "table-wrap")
        out.append(("" if skip else _outside(child)) + (child.tail or ""))
    gap = "" if _local(element) in _INLINE else " "
    return gap + "".join(out) + gap


@lru_cache(maxsize=4)
def read_tables(xml: str) -> tuple[Table, ...]:
    try:
        root = ET.fromstring(xml)
    except Exception:
        raise Unproved("the XML of the paper does not parse") from None
    try:
        return _tables(root)
    except RecursionError:
        raise Unproved("the XML of the paper is nested too deeply to read") from None


def _tables(root) -> tuple[Table, ...]:
    found, todo = [], [(root, None, None)]
    while todo:
        element, wrap, group = todo.pop()
        kind = _local(element)
        if kind in _NOT_THE_PAPER:
            continue
        if kind == "table":
            found.append(_read(element, wrap, group))
            continue
        wrap = element if kind == "table-wrap" else wrap
        group = element if kind == "table-wrap-group" and group is None else group
        todo += [(child, wrap, group) for child in reversed(element)]
    return tuple(found)


# ---------------------------------------------------------------- the proof

_N = r"(?:\d+(?:\.\d+)?|\.\d+)"
_M = f"[{re.escape(_MARKS)}]*"
_RATIO_CELL = re.compile(rf"({_N}) ?{_M}(?: ?[(\[]? ?(?:\d\d(?:\.\d+)? ?% ?CI[:,]? ?)?"
                         rf"{_N} ?(?:-|,|;|to) ?{_N} ?[)\]]?)? ?{_M}")
_COUNT_CELL = re.compile(rf"(\d{{1,3}}(?:,\d{{3}})+|\d+) ?{_M}( ?[(\[] ?{_N} ?%? ?[)\]])? ?{_M}")
_ONE = r"1(?:\.0+)?"
_REFERENCE_CELL = re.compile(rf"{_ONE}|(?:{_ONE} ?)?\(?(?i:ref\.?|reference)\)?|R")
_REFERENCE_WORD = re.compile(r"\b(?:ref|reference)\b", re.I)
_NO_RATIO = re.compile(r"-*|(?i:n/?a|ns)")
_TOTAL = re.compile(r"\btotals?\b|\boverall\b|\ball\b|\bsum\b|^\(?n\)?$", re.I)
_NOT_A_COUNT = re.compile(r"\bperson|\bexpected|\bmeans?\b|\bmedian|\bsd\b|\bmissing"
                          r"|(?:%|per ?cent\w*)\W*(?:n|no|number)\b", re.I)
_SHARE = re.compile(r"%|\bper ?cent", re.I)
_COUNT_SIGN = re.compile(r"\b(?:n|no\.|nos?\.?(?= ?[(\[]? ?%)|number|freq\w*|counts?|per ?cent\w*)", re.I)
_P_LABEL = re.compile(r"\bp\b", re.I)


def prove(inputs: dict, quotes: list, xml: str) -> None:
    """Raise Unproved unless the paper's own table shows that the estimate is the crude ratio of a, b against c, d."""
    if not isinstance(xml, str) or not xml.strip():
        raise Unproved("no XML of the paper was given")
    tied = {name: inputs[name]["quote"] for name in inputs if name in ("a", "b", "c", "d", "estimate", "low", "high")}
    mine, other = tied["estimate"], tied["c"]
    if any(tied[n] != mine for n in tied if n not in ("c", "d")) or tied["d"] != other:
        raise Unproved("a, b and the ratio must be tied to the quote of one row, and c and d to the reference row's")
    if mine == other:
        raise Unproved("the row and its reference row are not quoted apart")
    tables = read_tables(xml)
    table, at = _find(tables, quotes[mine], "row")
    ref_table, ref_at = _find(tables, quotes[other], "reference row")
    if table is not ref_table:
        raise Unproved("the row and the reference row are in different tables")
    if at == ref_at:
        raise Unproved("the row and the reference row are one row of the table")
    if table.problem:
        raise Unproved(table.problem)
    value = {n: Decimal(repr(inputs[n]["value"])) for n in ("a", "b", "c", "d", "estimate")}
    row, ref = table.rows[at], table.rows[ref_at]

    column = _ratio_column(table, row, value["estimate"], quotes)
    _words_around(table, column)
    if not _is_reference(ref, column):
        raise Unproved("the reference row is not marked as the reference in the column of the ratio")
    pair = _count_columns(table, row, ref, value, column)
    if any(value["estimate"] in _numbers(text) for x, text in enumerate(row) if x not in (0, column, *pair)):
        raise Unproved("the ratio is printed in another column of the row too")
    _one_reference(table, at, ref_at, column, pair)


def _find(tables: tuple, quote: str, name: str) -> tuple[Table, int]:
    found = [(t, i) for t in tables for i, line in enumerate(t.lines) if find_quote(quote, line)]
    if not found:
        raise Unproved(f"the quoted {name} is not found in a table of the XML")
    if len(found) > 1:
        raise Unproved(f"the quoted {name} fits more than one row of the tables")
    return found[0]


def _numbers(text: str) -> list[Decimal]:
    return [Decimal(x.replace(",", "")) for x in re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+", text)]


def _ratio_column(table: Table, row: tuple, estimate: Decimal, quotes: list) -> int:
    crude = [x for x, label in enumerate(table.labels) if names_crude(label)]
    if not crude:
        raise Unproved("no column of the table is headed as a crude odds or risk ratio")
    if len(crude) > 1 or any(_CRUDE_WORD.search(label) and not _CRUDE_P.fullmatch(label)
                             for x, label in enumerate(table.labels) if x not in crude):
        raise Unproved("more than one column of the table is headed as crude")
    column = crude[0]
    cell = _RATIO_CELL.fullmatch(row[column])
    if not cell or Decimal(cell[1]) != estimate:
        raise Unproved("the ratio is not the one printed in the crude column of the row")
    if not any(isinstance(q, str) and plain(q) == table.labels[column] for q in quotes):
        raise Unproved("the quoted heading is not the heading of the column that prints the ratio")
    for text in (r[column] for r in table.rows):
        if not (_RATIO_CELL.fullmatch(text) or _REFERENCE_CELL.fullmatch(text) or _NO_RATIO.fullmatch(text)):
            raise Unproved("the crude column holds something other than ratios")
    return column


def _words_around(table: Table, column: int) -> None:
    """The caption may name both the crude and the adjusted ratios when a column of its own holds the adjusted ones.
    The notes may not: a note on an adjustment need not say which column it is about."""
    caption = plain(table.caption)
    adjusted = any(_ADJUSTED_HEADING.fullmatch(label) for x, label in enumerate(table.labels) if x != column)
    if adjusted and _CRUDE_WORD.search(caption):
        caption = _EXEMPT.sub(" ", caption)
    if word := not_plain(caption) or not_plain(table.notes):
        raise Unproved(f'the caption or the notes of the table say "{word}"')


def _is_reference(row: tuple, column: int) -> bool:
    if row[column]:
        return bool(_REFERENCE_CELL.fullmatch(row[column]))
    return bool(_REFERENCE_WORD.search(row[0]))


def _count(text: str) -> int | None:
    m = _COUNT_CELL.fullmatch(text)
    return int(m[1].replace(",", "")) if m else None


def _count_columns(table: Table, row: tuple, ref: tuple, value: dict, column: int) -> tuple[int, int]:
    places = [x for x in range(1, len(row)) if x != column]
    pairs = [(x, y) for x in places for y in places if x != y
             and (_count(row[x]), _count(row[y]), _count(ref[x]), _count(ref[y]))
             == (value["a"], value["b"], value["c"], value["d"])]
    if not pairs:
        raise Unproved("the four counts do not stand in the two rows in the same two columns")
    if len(pairs) > 1:
        raise Unproved("the four counts fit more than one pair of columns")
    pair = pairs[0]
    names = [table.labels[x] for x in pair]
    for x, label in zip(pair, names):
        if _TOTAL.search(label) or _NOT_A_COUNT.search(label) or not_plain(label):
            raise Unproved(f'the column "{label}" need not hold plain counts of one outcome')
        if _SHARE.search(label) and not all(_COUNT_CELL.fullmatch(r[x])[2] for r in (row, ref)):
            raise Unproved(f'the column "{label}" may hold percentages')
        if not re.search(r"[^\W\d_]", _COUNT_SIGN.sub("", label)) and not (
                label.lower().startswith("no") and any(n.lower().startswith("yes") for n in names)):
            raise Unproved(f'the heading "{label}" does not say what the column counts')
    if names[0] == names[1]:
        raise Unproved("the two columns of counts have the same heading")
    for x in places:
        label = table.labels[x]
        if x in pair or _SHARE.search(label) or _P_LABEL.search(label) or _ADJUSTED_HEADING.fullmatch(label):
            continue
        for cells, whole in ((row, value["a"] + value["b"]), (ref, value["c"] + value["d"])):
            n = _count(cells[x])
            if n is not None and not (_TOTAL.search(label) and n == whole):
                raise Unproved(f'the column "{label}" holds a count that is not the sum of the two')
    return pair


def _one_reference(table: Table, at: int, ref_at: int, column: int, pair: tuple) -> None:
    """The two rows are of one variable: no line that opens a part stands between them, and the part has no other
    reference row."""
    def opens(row: tuple) -> bool:
        return not any(row[x] for x in (column, *pair))

    for row in table.rows:
        if opens(row) and (word := not_plain(" ".join(row))):
            raise Unproved(f'a line inside the table says "{word}"')
    for name, i in (("row", at), ("reference row", ref_at)):
        if word := not_plain(table.rows[i][0]):
            raise Unproved(f'the label of the {name} says "{word}"')
    first = last = at
    while first > 0 and not opens(table.rows[first - 1]) and table.parts[first - 1] == table.parts[at]:
        first -= 1
    while last + 1 < len(table.rows) and not opens(table.rows[last + 1]) and table.parts[last + 1] == table.parts[at]:
        last += 1
    if not first <= ref_at <= last:
        raise Unproved("the reference row is in another part of the table than the row")
    if [i for i in range(first, last + 1)
            if _is_reference(table.rows[i], column) or _REFERENCE_WORD.search(table.rows[i][0])] != [ref_at]:
        raise Unproved("the part of the table with the row has more than one reference row")

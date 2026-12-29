"""The tables of a JATS article cell by cell, for rules B4h and B4j.

Only a plain table is read by its columns: one header row, no cell that spans others, every row as long as the header.
In any other table code cannot tell which column a cell stands in, so its rows are only counted.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

from lead_tools.sources import normalise

from .linking import element_text, read_article
from .borrowed import _children, _local
from .settings import Settings


@dataclass(frozen=True)
class Table:
    header: tuple[str, ...]                # () when the table is not plain
    rows: tuple[tuple[str, ...], ...]      # its other rows
    lines: tuple[str, ...]                 # each of those rows as the paper's text has it
    header_line: str
    caption: str                           # its label and caption
    notes: str


@dataclass(frozen=True)
class Found:
    table: Table
    at: int                                # which row


def _table(wrap: ET.Element) -> Table | None:
    inner = [t for t in wrap.iter() if _local(t.tag) == "table"]
    trs = [r for t in inner[:1] for r in t.iter() if _local(r.tag) == "tr"]
    if not trs:
        return None
    heads = [r for t in inner for part in _children(t, "thead") for r in part.iter() if _local(r.tag) == "tr"]
    cells = [[c for c in r if _local(c.tag) in ("td", "th")] for r in trs]
    if not heads and all(_local(c.tag) == "th" for c in cells[0]):
        heads = [r for r, of in zip(trs, cells) if all(_local(c.tag) == "th" for c in of)]
    plain = (len(inner) == 1 and heads == trs[:1] and len({len(x) for x in cells}) == 1
             and all(c.get(k, "1").strip() == "1" for x in cells for c in x for k in ("colspan", "rowspan")))
    read = [tuple(normalise(element_text(c)) for c in x) for x in cells]
    lines = tuple(normalise(element_text(r)) for r in trs)
    around = {name: " ".join(element_text(e) for e in wrap if _local(e.tag) in tags)
              for name, tags in (("caption", ("label", "caption")), ("notes", ("table-wrap-foot",)))}
    if not plain:
        return Table((), tuple(read), lines, "", **around)
    return Table(read[0], tuple(read[1:]), lines[1:], lines[0], **around)


def read_tables(xml) -> tuple[Table, ...]:
    """Every table of the article's body; none when the XML cannot be read."""
    try:
        article = read_article(xml)
        wraps = [w for part in ("body", "floats-group") for top in _children(article, part) for w in top.iter()
                 if _local(w.tag) == "table-wrap"]
        return tuple(t for w in wraps if (t := _table(w)))
    except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
        return ()


def _is_other(table: Table, settings: Settings) -> bool:
    """The caption says that the table holds crude results or another test, or some level in it is not 95%."""
    k, words = settings.linking, " ".join((table.caption, table.header_line))
    levels = {float(x) for x in settings.level_re.findall(" ".join((words, table.notes)))}
    return bool(k.other_test_re.search(words) or k.not_adjusted_re.search(words) or levels - {settings.interval_level})


def _the_row(line: str, tables, settings: Settings) -> Found | None:
    """The one row of all the tables that is this line, when its table is plain."""
    found = [Found(t, i) for t in tables for i, x in enumerate(t.lines) if x == normalise(line)]
    if len(found) != 1 or not found[0].table.header or _is_other(found[0].table, settings):
        return None
    return found[0]


def header_of(line: str, tables, settings: Settings) -> str | None:
    """B4h: the header row of a quoted row, when nothing in the table can change what the header says of the row."""
    if not (f := _the_row(line, tables, settings)):
        return None
    t, row = f.table, f.table.rows[f.at]
    if not all(row) or not all(t.header[1:]):
        return None                                    # an empty cell moves the numbers after it
    if any(sum(map(bool, r)) < 2 for r in t.rows[: f.at]):
        return None                                    # a line that opens a part of the table: "Crude", "Women"
    if sum(r[0].lower() == row[0].lower() for r in t.rows) > 1 or settings.linking.not_adjusted_re.search(row[0]):
        return None
    return t.header_line


def without_header(quote: str, tables, settings: Settings) -> str:
    """B4h: the quote without the header row of its own table, when that header names no ratio to read the row by."""
    lines = [x for x in quote.splitlines() if x.strip()]
    if len(lines) < 2 or not (f := _the_row(lines[1], tables, settings)):
        return quote
    if normalise(lines[0]) != f.table.header_line or settings.ratio_re.search(f.table.header_line):
        return quote
    return "\n".join(lines[1:])


def _holds(text: str, words: str) -> bool:
    return bool(words) and f" {_words(words)} " in f" {_words(text)} "


def _words(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in normalise(text).lower()).split())


def own_cells(lines: list[str], outcome: str, sentence: str, tables, settings: Settings) -> list[str] | None:
    """B4j: what the quoted rows print in the column of the claim's outcome; None when that column is not certain."""
    found = [f for x in lines if (f := _the_row(x, tables, settings))]
    if not found or any(f.table is not found[0].table for f in found):
        return None
    t = found[0].table
    if len(lines) - len(found) != sum(normalise(x) == t.header_line for x in lines):
        return None                                    # a line of the quote is neither a row nor the header
    names = [_words(h) for h in t.header]
    if not _words(outcome) or names.count(_words(outcome)) != 1 or not _holds(sentence, outcome):
        return None
    at = names.index(_words(outcome))
    if at == 0 or any(_holds(sentence, h) for i, h in enumerate(t.header) if i != at and i):
        return None                                    # the sentence names another column too
    return [t.rows[f.at][at] for f in found]

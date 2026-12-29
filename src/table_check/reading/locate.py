"""Finding tables in a paper's frames by their `Table N` captions, with continuation pages and columns."""
from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, replace

from table_check.reading.paper import Line

LABEL_FORM = r"[A-Z]?[0-9]{1,3}[a-z]?|[IVXLC]{1,7}"
CAPTION = re.compile(r"(?:Table|TABLE)\s+(?P<label>" + LABEL_FORM + r")(?![0-9A-Za-z])\s*(?P<sep>[.:|]?)\s*(?P<rest>.*)")
CONTINUED = re.compile(r"[(\[]?\s*(?:continued|cont['’]d|cont\.?)(?![a-z])", re.I)
NOTE_START = re.compile(r"(?:Notes?|NOTES?|Source|Sources|Abbreviations)\b|[*†‡§#]")
NOTE_LETTER = re.compile(r"[a-z]\s")
NOTE_WORD = re.compile(r"(?:Notes?|NOTES?|Sources?)\b")
NOTE_WORD_STOPPED = re.compile(r"(?:Notes?|NOTES?|Sources?)[.:]")
MARGIN = 2.0
BOTTOM_BAND = 0.15
PROSE_SHARE = 0.6
GAP_LINES = 2.0
SLACK = 6.0
PRE_ROW_MAX = 8
NUMERIC_TOKEN = re.compile(r"[+\-\u2212]?[0-9]+(?:\.[0-9]+)?[*\u2020\u2021A-Za-z()]*")
NUMERIC_TOKENS = 3
NUMERIC_SHARE = 0.25
# A label run on at once by a point, hyphen or dash and a digit is a compound number (3.2, S1.2, C-1, 1-3):
# LABEL_FORM reads only its head, so the line names a label it cannot read and is not that label's caption.
COMPOUND = re.compile(r"[.\-\u2010-\u2014][0-9]")
# Two type sizes are the same within SIZE_SLACK points. The paper's body type is the largest size that sets at
# least BODY_SHARE of its characters.
SIZE_SLACK = 0.5
BODY_SHARE = 0.25
# A line in the head or foot margin (the top or the bottom RUNNING_BAND of the page) that stands on at least
# RUNNING_MIN of the left-hand (or of the right-hand) pages, and on more than half of them, is a running head or
# foot of facing pages.
RUNNING_MIN = 3
RUNNING_BAND = 0.08
# A line that opens with the table word and a label names a table, whether or not LABEL_FORM reads the label
# (A.1, 3.1, S2.4): it is another table's caption, or a sentence citing one, and never a line of the table above.
TABLE_WORD = re.compile(r"(?:Table|TABLE)\s+[A-Z0-9]")
# A line set close under the line above (less than CLOSE of a line box below it) keeps the spacing of the lines
# it follows: a caption's further line, or a row whose cells were read as one line.
CLOSE = 0.5
# Notes stand right under a table's bottom rule, about a line below its last row; text after a float is set off by
# the float's own space. After the rows, a wide line in the table's own type is a note without a note word, or a
# wide row, when it starts within NOTE_GAP line boxes under the table's last row or the wide line kept above it.
NOTE_GAP = 1.25
# A caption set on several lines: each next line starts at the caption's left edge (within CAPTION_ALIGN points)
# and no further below the line above than CAPTION_LEAD of its own size (a caption is set solid or nearly so, at
# most 1.3 times its size in leading, while the table under it starts after a rule or a wider gap), in the
# caption's type size.
CAPTION_ALIGN = 1.0
CAPTION_LEAD = 0.3
HYPHENS = "-\u2010"
SOFT_HYPHEN = "\u00ad"


@dataclass(frozen=True)
class Caption:
    label: str
    continued: bool
    line: Line


@dataclass(frozen=True)
class Part:
    page: int
    quarter: int
    box: tuple[float, float, float, float]
    rows_seen: bool = True


@dataclass(frozen=True)
class TableRegion:
    label: str
    caption: str
    parts: tuple


class Tables(list):
    """The tables found; `rejected` lists (page, text) of caption-shaped lines that were not taken for captions:
    sentences, and labels run on into a compound number the label form cannot read."""
    rejected: list


def _rejected(m, continued):
    if COMPOUND.match(m.string, m.end("label")):
        return True
    rest = m.group("rest")
    return not m.group("sep") and not continued and rest[:1] != "" and (rest[0] in "(,;)" or rest[0].islower())


def caption_of(line):
    m = CAPTION.fullmatch(line.text)
    if m is None:
        return None
    continued = CONTINUED.match(m.group("rest")) is not None
    if _rejected(m, continued):
        return None
    return Caption(m.group("label"), continued, line)


def _rejected_line(line):
    m = CAPTION.fullmatch(line.text)
    return m is not None and _rejected(m, CONTINUED.match(m.group("rest")) is not None)


def _names_table(line):
    """A line that opens with the table word and a label: a caption (read or not), or a sentence citing a table."""
    return TABLE_WORD.match(line.text) is not None


def drop_running(frames):
    """Running heads and feet: a line that stands at the same place with the same text (digits aside) on more
    than half of the pages; or, in the head or foot margin, on more than half (and at least RUNNING_MIN) of the
    left-hand or of the right-hand pages, since facing pages carry different heads and put the page number on
    opposite sides. A caption is never one: a table set at the same place on several pages keeps its caption."""
    frames = list(frames)
    pages = {f.page for f in frames}
    if len(pages) < 3:
        return frames

    def key(f, line):
        return (f.quarter, round(line.top), round(line.x0), re.sub(r"[0-9]+", "#", line.text))
    seen: dict = {}
    margin: set = set()
    for f in frames:
        for l in f.lines:
            if CAPTION.fullmatch(l.text):
                continue
            k = key(f, l)
            seen.setdefault(k, set()).add(f.page)
            if l.bottom <= RUNNING_BAND * f.height or l.top >= (1 - RUNNING_BAND) * f.height:
                margin.add(k)
    sides = [{p for p in pages if p % 2 == side} for side in (0, 1)]

    def recurs(k, on):
        return len(on) > len(pages) / 2 or k in margin and any(
            len(on & side) >= RUNNING_MIN and len(on & side) > len(side) / 2 for side in sides)
    running = {k for k, p in seen.items() if recurs(k, p)}
    return [replace(f, lines=tuple(l for l in f.lines if key(f, l) not in running)) for f in frames]


def columns(frame):
    lines = frame.lines
    if not lines:
        return [(0.0, frame.width)]
    left = min(l.x0 for l in lines)
    right = max(l.x1 for l in lines)
    mid = (left + right) / 2
    half = (right - left) / 2
    wide = [l for l in lines if l.x1 - l.x0 >= 0.7 * half]
    if (sum(1 for l in wide if l.x1 <= mid + SLACK) >= 3
            and sum(1 for l in wide if l.x0 >= mid - SLACK) >= 3):
        return [(left, mid), (mid, right)]
    return [(left, right)]


def _in(line, col):
    return line.x0 >= col[0] - SLACK and line.x1 <= col[1] + SLACK


def _prose(line, width):
    return (line.x1 - line.x0) >= PROSE_SHARE * width


def _width(cols, col):
    """The width prose is measured against: the narrowest column when the page has two or more."""
    if len(cols) >= 2:
        return min(c[1] - c[0] for c in cols)
    return col[1] - col[0]


def _column_of(line, cols):
    return next((c for c in cols if _in(line, c)), None)


def _part(frame, taken, first_top, rows_seen=True):
    x0 = max(0.0, min(l.x0 for l in taken) - MARGIN)
    x1 = min(frame.width, max(l.x1 for l in taken) + MARGIN)
    top = max(0.0, first_top - MARGIN)
    bottom = min(frame.height, max(l.bottom for l in taken) + MARGIN)
    return Part(frame.page, frame.quarter, tuple(round(v, 2) for v in (x0, top, x1, bottom)), rows_seen)


def _numeric(text):
    """A line of numbers is a row of a table, whatever its width or type size."""
    if sum(1 for t in text.split() if NUMERIC_TOKEN.fullmatch(t)) >= NUMERIC_TOKENS:
        return True
    chars = [c for c in text if not c.isspace()]
    return bool(chars) and sum(c.isdigit() for c in chars) / len(chars) >= NUMERIC_SHARE


def _type(line):
    """The type size a line is set in (its box when the size is not known: a line made by hand)."""
    return line.size or (line.bottom - line.top)


def body_size(frames):
    """The paper's body type: the largest type size that sets at least BODY_SHARE of its characters. Tables,
    notes, captions, footnotes and references are set in it or smaller; headings are larger but short. None
    when no size sets that share."""
    weight: Counter = Counter()
    for f in frames:
        for l in f.lines:
            weight[round(_type(l), 1)] += sum(1 for c in l.text if not c.isspace())
    total = sum(weight.values())
    return max((s for s, n in weight.items() if n >= BODY_SHARE * total), default=None)


def _pre_row_ok(taken, lowest, line):
    """A prose line before the first row belongs to the caption while it follows closely in the same type size."""
    if len(taken) - 1 >= PRE_ROW_MAX:
        return False
    median = statistics.median(l.bottom - l.top for l in taken)
    size = statistics.median(_type(l) for l in taken)
    return line.top - lowest < CLOSE * median and abs(_type(line) - size) <= SIZE_SLACK


def _note_start(line, frame, col, width):
    """A line starts the notes only when it stands alone on its row (no cell beside it in the column), and a
    short line opening with Note(s)/Source(s) only when the word is followed by "." or ":"."""
    if not NOTE_START.match(line.text):
        return False
    top = round(line.top)
    if any(l is not line and round(l.top) == top and _in(l, col) for l in frame.lines):
        return False
    if NOTE_WORD.match(line.text) and not _prose(line, width):
        return NOTE_WORD_STOPPED.match(line.text) is not None
    return True


def _beside(line, lines, col):
    """The other lines of the column on this line's row (their tops within CLOSE of its line box): the cells beside
    it, an empty list when the line stands alone on its row."""
    return [l for l in lines
            if l is not line and abs(l.top - line.top) < CLOSE * (line.bottom - line.top) and _in(l, col)]


def _row_of_values(line, lines, col, width=None):
    """The line stands on a row of cells (another line of the column beside it) and a cell of that row is a line
    of numbers: a row of the table's values. With `width`, no line of the row is prose-wide either: a table's row is
    set in narrow cells, while a sentence or a link full of digits is itself as wide as prose; a note's or an
    entry's number set apart from a prose-wide text stands beside prose; a one-line note's number and text do make
    a row of values, which is why a sub-heading must stand alone on its row."""
    row = [l for l in lines if _in(l, col) and abs(l.top - line.top) < CLOSE * (line.bottom - line.top)]
    if width is not None and any(_prose(l, width) for l in row):
        return False
    return len(row) > 1 and any(_numeric(l.text) for l in row)


def _next_in(after, col, lowest, limit):
    """The next line of the column, or None when the column ends, a table is named first or the next line starts
    more than the gap limit below."""
    for nxt in after:
        if not _in(nxt, col):
            continue
        if _names_table(nxt) or nxt.top - lowest > limit:
            return None
        return nxt
    return None


def _body_text(line, lines, i, col, width, lowest, anchor, limit, body, rows, unit):
    """After the rows, a prose-wide line is body text, which ends the table, unless it is one of the table's lines.
    In the table's own type (smaller than the body type and no larger than the rows) it is one when it is the first
    cell of its row and two or more lines of numbers, and no prose, stand beside it (a row whose label is as wide as
    prose, its value cells to its right), when it starts within NOTE_GAP line boxes under `anchor`, the table's last
    row or the wide line kept above it (a wide row, or a note without a note word), or when it stands alone on its
    row and the next line stands on a row of values (a sub-heading over rows). A line of a text set in two columns
    has the other column's line beside it, or, when numbers are set apart, that column's number and text; and its
    own number can stand to its left. Since a sub-heading stands alone on its row and a row's label is its row's
    first cell, such a line is neither. The exception is a line with no number of its own to its left (a note or
    entry going on from the page before) beside a numbered one-line note or entry at least a quarter digits: it is
    taken for a row label (a known limit, pinned). In any other type the line is one of the table's only when it
    keeps the rows' own spacing (less than CLOSE of a line box under the line above) and a narrower line follows
    it: a row or head line whose cells were read as one line. `unit` is the median line box of the lines taken."""
    nxt = _next_in(lines[i + 1:], col, max(lowest, line.bottom), limit)
    size = _type(line)
    if body is not None and size < body - SIZE_SLACK and size <= statistics.median(rows) + SIZE_SLACK:
        cells = _beside(line, lines, col)
        if (not any(_prose(l, width) or l.x0 < line.x0 for l in cells)
                and sum(_numeric(l.text) for l in cells) >= 2):
            return False
        return not (line.top - anchor <= NOTE_GAP * unit
                    or (not cells and nxt is not None and _row_of_values(nxt, lines, col, width)))
    return not (line.top - lowest < CLOSE * unit and nxt is not None and not _prose(nxt, width))


def _walk(frame, caption_line, col, cols, median, body=None):
    """The lines of a caption's region, whether a row was seen, and whether the notes under the rows were reached
    (not when a line taken as a note stood on a row of values: a row heading that opens with a note mark).
    Gaps are measured in the larger of the frame's median line and the caption's type size: a table set smaller
    than its caption keeps the spacing of the caption's type, and on a page it fills alone (a wide table printed
    sideways) the frame's median is the table's smaller type."""
    width = _width(cols, col)
    limit = GAP_LINES * max(median, _type(caption_line))
    taken = [caption_line]
    lowest = caption_line.bottom
    seen_row = False
    notes = False
    note_sizes: list = []
    row_sizes: list = []
    previous_row = False
    cells = False                    # a line taken after the notes started stood on a row of values: it was a row
    anchor = caption_line.bottom     # the bottom of the last line taken, a line set off by a space aside
    for i, line in enumerate(frame.lines):
        if line.top <= caption_line.top or not _in(line, col):
            continue
        if _names_table(line):
            break
        if line.top - lowest > limit:
            break
        size = _type(line)
        if notes:
            if line.top - lowest > statistics.median(l.bottom - l.top for l in taken):
                break
            if size > statistics.median(note_sizes) + SIZE_SLACK:
                break
            note_sizes.append(size)
            cells = cells or _row_of_values(line, frame.lines, col)
            previous_row = False
        elif seen_row and _note_start(line, frame, col, width):
            notes = True
            note_sizes.append(size)
            previous_row = False
        elif _numeric(line.text):
            seen_row = True
            previous_row = True
            row_sizes.append(size)
            if (line.top - lowest > NOTE_GAP * statistics.median(l.bottom - l.top for l in taken)
                    and not _row_of_values(line, frame.lines, col, width)):
                taken.append(line)       # a line of numbers set off by a space and on no row of values (a sentence
                lowest = max(lowest, line.bottom)   # full of numbers, the number of a note) is taken, but a note
                continue                            # is not measured from it
        elif _prose(line, width):
            if not seen_row and not _pre_row_ok(taken, lowest, line):
                break
            elif previous_row and NOTE_LETTER.match(line.text):
                notes = True
                note_sizes.append(size)
            elif seen_row:
                unit = statistics.median(l.bottom - l.top for l in taken)
                if _body_text(line, frame.lines, i, col, width, lowest, anchor, limit, body, row_sizes, unit):
                    break
            elif _note_start(line, frame, col, width):
                notes = True
                note_sizes.append(size)
            previous_row = seen_row and not notes      # a wide line kept after the rows is a row
        else:
            seen_row = True
            previous_row = True
            row_sizes.append(size)
            if (not _beside(line, frame.lines, col)
                    and line.top - lowest > NOTE_GAP * statistics.median(l.bottom - l.top for l in taken)):
                taken.append(line)       # a short line set alone after a space (a heading) is taken, but
                lowest = max(lowest, line.bottom)   # a note is not measured from it
                continue
        taken.append(line)
        lowest = max(lowest, line.bottom)
        anchor = max(anchor, line.bottom)
    return taken, seen_row, seen_row and notes and not cells


def _run_on(frames, frame, region_col):
    nxt = next((g for g in frames if g.page == frame.page + 1 and g.quarter == frame.quarter), None)
    if nxt is None or not nxt.lines:
        return None
    cols = columns(nxt)
    col = min(cols, key=lambda c: abs(c[0] - region_col[0]))
    if abs(col[0] - region_col[0]) > SLACK:
        return None
    width = _width(cols, col)
    taken = []
    for line in nxt.lines:
        if not _in(line, col):
            continue
        if _names_table(line) or _prose(line, width):
            break
        taken.append(line)
    if len({round(l.top) for l in taken}) < 2:
        return None
    if taken[0].top > nxt.height * BOTTOM_BAND:
        return None
    return _part(nxt, taken, min(l.top for l in taken))


def _join(text, more):
    """Two lines of one caption as one text, with one space between them. A line that ends in a hyphen right after
    a character was broken there: the hyphen stays, with no space after it, since a word broken at the line end
    and a compound broken at its own hyphen cannot be told apart. A soft hyphen only marks a break, and goes."""
    if text[-1:] == SOFT_HYPHEN:
        return text[:-1] + more
    if text[-1:] in HYPHENS and text[-2:-1].strip():
        return text + more
    return text + " " + more


def caption_text(frame, line):
    """The text of the caption that starts at this line: the line and the lines below it that carry it on. The
    first line below at the caption's left edge that stands further off, is set larger or much smaller, holds a
    row of numbers or names a table ends it."""
    text, last = line.text, line
    size = _type(line)
    for below in frame.lines:
        if below.top <= last.top or abs(below.x0 - line.x0) > CAPTION_ALIGN:
            continue
        s = _type(below)
        numbers = sum(1 for t in below.text.split() if NUMERIC_TOKEN.fullmatch(t))
        if (below.top - last.bottom > CAPTION_LEAD * s or not 0.75 * size <= s <= size + SIZE_SLACK
                or numbers >= NUMERIC_TOKENS or _names_table(below)):
            break
        text, last = _join(text, below.text), below
    return text


def _walk_up(frame, caption_line, col, cols, median):
    """Amendment 1.4, item R1: the lines of a table printed above its caption, for a caption with no row under it.
    Going up from the caption, a line of the column is taken while it starts no more than the gap limit above the
    line below it, is not prose-wide and names no table; the walk stops at the first line that fails. The lines
    taken make the table only when one of them is a line of numbers; otherwise there is nothing above."""
    width = _width(cols, col)
    limit = GAP_LINES * max(median, _type(caption_line))
    above = [l for l in frame.lines if l.bottom <= caption_line.top + CLOSE and l is not caption_line and _in(l, col)]
    above.sort(key=lambda l: l.top, reverse=True)
    taken: list = []
    highest = caption_line.top
    seen_row = False
    for line in above:
        if highest - line.bottom > limit or _names_table(line) or _prose(line, width):
            break
        taken.append(line)
        highest = min(highest, line.top)
        seen_row = seen_row or _numeric(line.text)
    return (taken, True) if seen_row else ([], False)


def find_tables(frames):
    frames = drop_running(frames)
    body = body_size(frames)
    order: list = []
    tables: dict = {}
    rejected: list = []
    for frame in frames:
        if not frame.lines:
            continue
        cols = columns(frame)
        median = statistics.median(l.bottom - l.top for l in frame.lines)
        span = (min(l.x0 for l in frame.lines), max(l.x1 for l in frame.lines))
        seen = set()
        last = None
        for line in frame.lines:
            cap = caption_of(line)
            if cap is None and _rejected_line(line):
                rejected.append((frame.page, line.text))
            if cap is None or cap.label in seen:
                continue
            seen.add(cap.label)
            col = _column_of(line, cols) or span
            taken, rows, foot = _walk(frame, line, col, cols, median, body)
            part = _part(frame, taken, line.top, rows)
            if not rows:
                up, rows_up = _walk_up(frame, line, col, cols, median)
                if rows_up:
                    taken = up + [line]
                    part = _part(frame, taken, min(l.top for l in up), True)
                    foot = True          # a table over its caption has ended at its caption: it does not run on
            if cap.label not in tables:
                order.append(cap.label)
                tables[cap.label] = [caption_text(frame, line), []]
            tables[cap.label][1].append(part)
            last = (cap.label, col, part.box[3], foot)
        # A table whose notes were reached under its rows has ended: its notes are set once, under the last row.
        if last is not None and not last[3] and last[2] >= frame.height * (1 - BOTTOM_BAND):
            extra = _run_on(frames, frame, last[1])
            if extra is not None:
                tables[last[0]][1].append(extra)
    out = Tables(TableRegion(label, tables[label][0], tuple(tables[label][1])) for label in order)
    out.rejected = rejected
    return out

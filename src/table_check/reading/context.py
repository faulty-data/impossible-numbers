"""The paper's own title and text for the notes the readers set: without its tables and references, cut to a size."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from table_check.corpus import write_bytes_atomic
from table_check.reading.locate import SLACK, columns, drop_running, find_tables
from table_check.reading.paper import open_paper, read_frames

REFERENCES = re.compile(r"(?:References|REFERENCES|Bibliography|BIBLIOGRAPHY|Works Cited|Literature Cited|"
                        r"Reference List)\.?")
KEYWORDS = re.compile(r"standard error|confidence interval|bootstrap|robust|cluster|imput|weight|odds ratio|"
                      r"logistic|probit|poisson|negative binomial|coded|dummy|reference (?:group|category)|"
                      r"one-tailed|two-tailed|one-sided|two-sided|significan|p\s*[<≤=]|N\s*=|missing|sample",
                      re.IGNORECASE)
TAGLIKE = re.compile(r"<\s*/?\s*(?:paper|table|page|notes?|system|instructions?)(?:\s*/?>|\s+[A-Za-z_:][^<>]*>)",
                     re.IGNORECASE)
GAP = "[…]"
FIRST_LINES = 20
_KEY = "context_max_chars"
_LOW, _HIGH = 1000, 200000


@dataclass(frozen=True)
class ReadingRules:
    context_max_chars: int


def load_reading(protocol_path) -> ReadingRules:
    with open(Path(protocol_path), "rb") as f:
        table = tomllib.load(f).get("reading")
    if not isinstance(table, dict):
        raise ValueError(f"{_KEY}: the [reading] table is missing")
    if _KEY not in table:
        raise ValueError(f"{_KEY}: missing from [reading]")
    for k in table:
        if k != _KEY:
            raise ValueError(f"{k}: unknown key in [reading]")
    n = table[_KEY]
    _check_cap(n)
    return ReadingRules(n)


def _check_cap(n) -> None:
    if type(n) is not int or not _LOW <= n <= _HIGH:
        raise ValueError(f"{_KEY}: not a whole number from {_LOW} to {_HIGH}")


def _clean(text) -> str:
    """Tag-like tokens that could open or close a prompt block become a space; other < and > stay."""
    while True:
        cleaned = TAGLIKE.sub(" ", text)
        if cleaned == text:
            return text
        text = cleaned


def _inside_part(frame, line, regions) -> bool:
    centre = (line.top + line.bottom) / 2
    for region in regions:
        for part in region.parts:
            if part.page != frame.page or part.quarter != frame.quarter:
                continue
            x0, top, x1, bottom = part.box
            if top <= centre <= bottom and line.x0 < x1 and line.x1 > x0:
                return True
    return False


def reading_order(frame) -> list:
    """The frame's lines in reading order. On a page in two columns a band is the lines between two full-width
    lines: the left column top to bottom, then the right; a full-width line stands where it falls."""
    cols = columns(frame)
    lines = sorted(frame.lines, key=lambda l: (l.top, l.x0))
    if len(cols) < 2:
        return lines
    mid = cols[0][1]
    out: list = []
    band: list = [[], []]

    def flush():
        out.extend(band[0])
        out.extend(band[1])
        band[0], band[1] = [], []
    for line in lines:
        if line.x1 <= mid + SLACK:
            band[0].append(line)
        elif line.x0 >= mid - SLACK:
            band[1].append(line)
        else:
            flush()
            out.append(line)
    flush()
    return out


def paper_lines(frames, regions) -> list:
    """The text lines of the paper in order, without table parts, running heads and feet, and the references."""
    out = []
    for frame in drop_running(frames):
        for line in reading_order(frame):
            if REFERENCES.fullmatch(line.text.strip()):
                return out
            if not _inside_part(frame, line, regions):
                out.append(_clean(line.text))
    return out


def _wanted(lines, regions) -> list:
    mentions = [re.compile(r"\bTables?\s+" + re.escape(r.label) + r"(?![0-9A-Za-z])") for r in regions]
    chosen = set(range(min(FIRST_LINES, len(lines))))
    for i, text in enumerate(lines):
        if KEYWORDS.search(text) or any(m.search(text) for m in mentions):
            chosen.update(j for j in (i - 1, i, i + 1) if 0 <= j < len(lines))
    return sorted(chosen)


def paper_context(title, frames, regions, max_chars) -> str:
    _check_cap(max_chars)
    title = _clean(("" if title is None else str(title)).replace("\r", " ").replace("\n", " "))[:max_chars // 4]
    head = f"Title: {title}\n\n"
    lines = paper_lines(frames, regions)
    full = head + "\n".join(lines)
    if len(full) <= max_chars:
        return full
    out = head
    previous = -1
    first = True
    for i in _wanted(lines, regions):
        piece = lines[i] if first else "\n" + lines[i]
        if not first and i != previous + 1:
            piece = "\n" + GAP + piece
        elif first and i != 0:
            piece = GAP + "\n" + lines[i]
        if len(out) + len(piece) > max_chars:
            break
        out += piece
        previous = i
        first = False
    return out


def write_context(corpus_dir, paper_id, out_dir, max_chars) -> str:
    _check_cap(max_chars)
    data, row = open_paper(corpus_dir, paper_id)
    _, frames = read_frames(data)
    text = paper_context(row["title"], frames, find_tables(frames), max_chars)
    write_bytes_atomic(Path(out_dir) / "context" / f"{paper_id}.txt", (text + "\n").encode("utf-8"))
    return text

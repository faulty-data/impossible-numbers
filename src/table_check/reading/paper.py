"""A real PDF's pages as frames of upright text: characters grouped by the way they face and turned upright."""
from __future__ import annotations

import hashlib
import io
import statistics
from dataclasses import dataclass
from pathlib import Path

from table_check.corpus.run import load_record
from table_check.corpus.sample import CorpusChanged
from table_check.llm.ledger import SAFE_ID

GAP_EMS = 2.0
# Two characters further apart than this (in points) start a new word. pdfplumber's default of 3 joins
# whole lines into one word in journals that set text tightly and print no space characters (a caption then reads
# "Table1:Summaryofthesample..."), so no caption is found.
WORD_GAP_PT = 1.5


class PaperNotInCorpus(LookupError):
    pass


class PaperNotAccepted(ValueError):
    pass


@dataclass(frozen=True)
class Line:
    top: float
    bottom: float
    x0: float
    x1: float
    text: str
    # The type size the line is set in: the median height of its characters. A mark set small and raised, or a
    # label in a face that sits higher on the baseline, makes the line's box taller but leaves its size as it is.
    # 0.0 when it is not known (a line made by hand).
    size: float = 0.0


@dataclass(frozen=True)
class Frame:
    page: int
    quarter: int
    width: float
    height: float
    lines: tuple
    chars: tuple


def quarter(matrix) -> int:
    """Clockwise quarter turns that make a character with this matrix upright."""
    a, b = matrix[0], matrix[1]
    if abs(a) >= abs(b):
        return 0 if a > 0 else 2
    return 1 if b > 0 else 3


def turn_box(box, size, q):
    """Turn a box (x0, top, x1, bottom) on a page of size (w, h) by q clockwise quarter turns."""
    x0, top, x1, bottom = box
    w, h = size
    if q == 0:
        return (x0, top, x1, bottom), (w, h)
    if q == 1:
        return (h - bottom, x0, h - top, x1), (h, w)
    if q == 2:
        return (w - x1, h - bottom, w - x0, h - top), (w, h)
    if q == 3:
        return (top, w - x1, bottom, w - x0), (h, w)
    raise ValueError("q must be 0, 1, 2 or 3")


def _lines(chars) -> tuple:
    from pdfplumber import utils
    words = utils.extract_words(chars, x_tolerance=WORD_GAP_PT, return_chars=True)
    out = []
    for cluster in utils.cluster_objects(words, "top", 3):
        cluster = sorted(cluster, key=lambda w: w["x0"])
        pieces = [[cluster[0]]]
        for prev, word in zip(cluster, cluster[1:]):
            em = max(prev["bottom"] - prev["top"], word["bottom"] - word["top"])
            if word["x0"] - prev["x1"] > GAP_EMS * em:
                pieces.append([word])
            else:
                pieces[-1].append(word)
        for piece in pieces:
            size = statistics.median(c["bottom"] - c["top"] for w in piece for c in w["chars"])
            out.append(Line(min(w["top"] for w in piece), max(w["bottom"] for w in piece), piece[0]["x0"],
                            max(w["x1"] for w in piece), " ".join(w["text"] for w in piece), round(size, 2)))
    return tuple(sorted(out, key=lambda l: (l.top, l.x0)))


def read_frames(data: bytes):
    """(page count, frames) of a PDF: one frame per page and facing, in upright coordinates."""
    import pdfplumber
    frames = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = len(pdf.pages)
        for index, page in enumerate(pdf.pages):
            size = (page.width, page.height)
            groups: dict = {}
            for c in page.chars:
                groups.setdefault(quarter(c["matrix"]), []).append(c)
            for q in sorted(groups):
                chars = []
                new_size = size
                for c in groups[q]:
                    (x0, top, x1, bottom), new_size = turn_box((c["x0"], c["top"], c["x1"], c["bottom"]), size, q)
                    chars.append({"text": c["text"], "fontname": c.get("fontname"), "size": c.get("size"),
                                  "x0": x0, "top": top, "x1": x1, "bottom": bottom, "doctop": top,
                                  "width": x1 - x0, "height": bottom - top, "upright": True})
                frames.append(Frame(index, q, new_size[0], new_size[1], _lines(chars), tuple(chars)))
    return pages, frames


def open_paper(folder, paper_id):
    """The PDF bytes and record row of an accepted paper, only if the file still matches its checksum."""
    if not SAFE_ID.fullmatch(paper_id) or set(paper_id) == {"."}:
        raise ValueError("paper id is not a safe id")
    row = next((r for r in load_record(folder) if r["paper_id"] == paper_id), None)
    if row is None:
        raise PaperNotInCorpus(f"{paper_id} is not in the corpus")
    if row["accepted"] is not True:
        raise PaperNotAccepted(f"{paper_id} was not accepted")
    try:
        data = (Path(folder) / row["file"]).read_bytes()
    except (OSError, TypeError):
        raise CorpusChanged(f"{paper_id}.pdf cannot be read") from None
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise CorpusChanged(f"{paper_id}.pdf changed after it was downloaded")
    return data, row

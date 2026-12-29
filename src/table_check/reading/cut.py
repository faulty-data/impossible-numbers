"""Cutting each part of a located table into an upright PNG crop and the text-layer slice of the same box."""
from __future__ import annotations

import hashlib
import io
import math
import re
from dataclasses import dataclass
from pathlib import Path

from table_check.corpus import write_bytes_atomic, write_json
from table_check.reading.locate import find_tables
from table_check.reading.paper import WORD_GAP_PT, open_paper, read_frames, turn_box

MAX_DPI, MIN_DPI, LONG_EDGE, MAX_TOKENS, MAX_PARTS = 200, 72, 2576, 4784, 4


def crop_dpi(w_pt, h_pt) -> int:
    """The highest whole dpi (200 down to 72) at which a crop stays within the image-size bounds."""
    for dpi in range(MAX_DPI, MIN_DPI - 1, -1):
        w = math.ceil(w_pt * dpi / 72)
        h = math.ceil(h_pt * dpi / 72)
        if max(w, h) <= LONG_EDGE and math.ceil(w / 28) * math.ceil(h / 28) <= MAX_TOKENS:
            return dpi
    return MIN_DPI


def pair_id(paper_id, label) -> str:
    return f"{paper_id}.T{label}"


def slice_text(frame, box) -> str:
    """The frame's characters whose centre lies inside the box, laid out as rows."""
    from pdfplumber import utils
    x0, top, x1, bottom = box
    chars = []
    for c in frame.chars:
        cx = (c["x0"] + c["x1"]) / 2
        cy = (c["top"] + c["bottom"]) / 2
        if x0 <= cx <= x1 and top <= cy <= bottom:
            chars.append({**c, "x0": c["x0"] - x0, "x1": c["x1"] - x0, "top": c["top"] - top,
                          "bottom": c["bottom"] - top, "doctop": c["top"] - top})
    if not chars:
        return ""
    text = utils.extract_text(chars, layout=True, layout_width=x1 - x0, layout_height=bottom - top,
                              x_tolerance=WORD_GAP_PT)
    lines = [line.rstrip() for line in text.split("\n")]
    out: list = []
    for line in lines:
        if line == "" and out and out[-1] == "":
            continue
        out.append(line)
    return "\n".join(out).strip("\n")


@dataclass(frozen=True)
class CutPart:
    png: bytes
    width: int
    height: int
    text: str
    dpi: int


def cut_part(data, frames, part, pdf=None) -> CutPart:
    import pdfplumber
    from PIL import Image
    frame = next(f for f in frames if f.page == part.page and f.quarter == part.quarter)
    q = frame.quarter
    x0, top, x1, bottom = part.box
    dpi = crop_dpi(x1 - x0, bottom - top)
    text = slice_text(frame, part.box)
    box, _ = turn_box(part.box, (frame.width, frame.height), (4 - q) % 4)
    own = pdf is None
    if own:
        pdf = pdfplumber.open(io.BytesIO(data))
    try:
        page = pdf.pages[part.page]
        box = (max(0.0, box[0]), max(0.0, box[1]), min(float(page.width), box[2]), min(float(page.height), box[3]))
        shown = page.crop(box).to_image(resolution=dpi)
        try:
            image = shown.original
            turn = {1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_90}.get(q)
            upright = image.transpose(turn) if turn is not None else image
            try:
                buf = io.BytesIO()
                upright.save(buf, format="PNG")
                width, height = upright.size
            finally:
                if upright is not image:
                    upright.close()
        finally:
            shown.close() if hasattr(shown, "close") else None
    finally:
        if own:
            pdf.close()
    return CutPart(buf.getvalue(), width, height, text, dpi)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _cut_table(data, frames, pdf, region, pair, out_dir, written):
    parts = []
    for k, part in enumerate(region.parts[:MAX_PARTS], start=1):
        cut = cut_part(data, frames, part, pdf)
        text_bytes = (cut.text + "\n").encode("utf-8")
        write_bytes_atomic(out_dir / "crops" / f"{pair}.p{k}.png", cut.png)
        write_bytes_atomic(out_dir / "crops" / f"{pair}.p{k}.txt", text_bytes)
        written.update({f"{pair}.p{k}.png", f"{pair}.p{k}.txt"})
        parts.append({"page": part.page, "quarter": part.quarter, "box": list(part.box), "dpi": cut.dpi,
                      "width": cut.width, "height": cut.height, "png_sha256": _sha(cut.png),
                      "text_sha256": _sha(text_bytes), "rows_seen": part.rows_seen})
    return parts


def cut_paper(corpus_dir, paper_id, out_dir) -> dict:
    import pdfplumber
    data, row = open_paper(corpus_dir, paper_id)
    out_dir = Path(out_dir)
    pages, frames = read_frames(data)
    regions = find_tables(frames)
    tables = []
    written: set = set()
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for region in regions:
            pair = pair_id(paper_id, region.label)
            record = {"pair_id": pair, "label": region.label, "caption": region.caption, "cut": "ok",
                      "parts_found": len(region.parts), "parts": [], "uncut_parts": [
                          {"page": p.page, "quarter": p.quarter, "box": list(p.box), "rows_seen": p.rows_seen}
                          for p in region.parts[MAX_PARTS:]]}
            try:
                record["parts"] = _cut_table(data, frames, pdf, region, pair, out_dir, written)
                if len(region.parts) > MAX_PARTS:
                    record["cut"] = "too_many_parts"
            except Exception as exc:
                record["cut"] = "cut_failed"
                record["cut_error"] = type(exc).__name__
                record["parts"] = []
            tables.append(record)
    crops = out_dir / "crops"
    if crops.is_dir():
        for stale in crops.glob(f"{paper_id}.T*"):
            if stale.name not in written:
                stale.unlink()
    rejected = [[page, text] for page, text in regions.rejected]
    record = {"paper_id": paper_id, "title": row["title"], "pdf_sha256": row["sha256"], "pages": pages,
              "tables": tables, "rejected": {"count": len(rejected), "pairs": rejected}}
    write_json(out_dir / "regions" / f"{paper_id}.json", record)
    return record


class TablesExist(Exception):
    """The output folder already holds cut tables; cutting is never done twice into one folder."""


def _remove_partial(out_dir: Path, paper_id: str) -> None:
    for folder, pattern in (("crops", f"{paper_id}.T*"), ("regions", f"{paper_id}.json"),
                            ("context", f"{paper_id}.txt")):
        for stale in (out_dir / folder).glob(pattern) if (out_dir / folder).is_dir() else ():
            stale.unlink()


def cut_corpus(corpus_dir, out_dir, context_max_chars):
    """Cut every accepted paper of a corpus folder.

    Returns (papers, tables found, tables not cut, ids of papers that could not be read). A paper that
    cannot be read leaves no partial file and the run goes on; a changed corpus is refused."""
    from table_check.corpus.run import load_record
    from table_check.corpus.sample import CorpusChanged
    from table_check.reading.context import write_context
    out_dir = Path(out_dir)
    if (out_dir / "regions").exists():
        raise TablesExist("this folder already holds cut tables")
    papers = tables = not_cut = 0
    unread: list = []
    for row in load_record(corpus_dir):
        if row["accepted"] is not True:
            continue
        try:
            record = cut_paper(corpus_dir, row["paper_id"], out_dir)
            write_context(corpus_dir, row["paper_id"], out_dir, context_max_chars)
        except CorpusChanged:
            raise
        except Exception:
            _remove_partial(out_dir, row["paper_id"])
            unread.append(row["paper_id"])
            continue
        papers += 1
        tables += len(record["tables"])
        not_cut += sum(1 for t in record["tables"] if t["cut"] != "ok")
    write_json(out_dir / "cut.json", {"papers_not_read": unread})     # so scoring can tell a paper not read from a table not found
    return papers, tables, not_cut, unread

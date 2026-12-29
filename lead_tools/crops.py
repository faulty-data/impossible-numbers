"""Find the printed line that holds every quoted number, and cut a picture of it from the PDF page.

This locates text; it judges nothing. A line that is not found is reported as not found, never guessed. The PDF
libraries (pdfplumber, pypdfium2, PIL) are imported inside the functions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from lead_tools.sources import normalise

LINE_TOLERANCE = 3.0      # points between the vertical centres of words on one line
TOUCHING = 0.15           # a gap below this share of the text height is no space at all
JOINABLE = 0.6            # words no further apart than this share of the text height may be read as one


@dataclass
class Found:
    """Where the tokens are. Boxes are (x0, top, x1, bottom) in points from the top left of the page as shown."""
    page: int                  # 1-based
    token_boxes: list          # one box for each token, in the order asked
    line_box: tuple
    ambiguous: bool = False
    count: int = 1             # how many lines matched (after the page hint)


def _dots(text: str) -> str:
    """A middle-dot decimal point as a full stop; the length does not change."""
    return re.sub("(?<=\\d)[\u00b7\u2219\u22c5](?=\\d)", ".", text)


def _union(boxes) -> tuple:
    x0, top, x1, bottom = zip(*boxes)
    return min(x0), min(top), max(x1), max(bottom)


def _lines(pdf_path):
    """Yield (page number, words from left to right) for every text line; rotated pages and text are left out."""
    import pdfplumber

    with pdfplumber.open(pdf_path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            if page.rotation and page.rotation % 360:
                continue
            # The rendered picture is the crop box; move every coordinate to its top left corner.
            left, top = max(page.cropbox[0], page.bbox[0]), max(page.cropbox[1], page.bbox[1])
            right, bottom = min(page.cropbox[2], page.bbox[2]), min(page.cropbox[3], page.bbox[3])
            words = []
            for word in page.extract_words(return_chars=True):
                x, y = (word["x0"] + word["x1"]) / 2, (word["top"] + word["bottom"]) / 2
                if not (word.get("upright", True) and left <= x <= right and top <= y <= bottom):
                    continue
                chars = [(c, (ch["x0"] - left, ch["top"] - top, ch["x1"] - left, ch["bottom"] - top))
                         for ch in word["chars"] for c in normalise(ch["text"])]
                if chars:
                    words.append((y, chars, _union(box for _, box in chars)))
            words.sort(key=lambda w: w[0])
            line: list = []
            for word in words:
                if line and word[0] - line[0][0] > LINE_TOLERANCE:
                    yield number, sorted(line, key=lambda w: w[2][0])
                    line = []
                line.append(word)
            if line:
                yield number, sorted(line, key=lambda w: w[2][0])


def _readings(words) -> list:
    """The line as [(character, box or None)], twice: as spaced, and with near neighbouring words joined.

    Two numbers are never joined: a space stays between a digit and a digit."""
    spaced, joined = [], []
    previous = None
    for _, chars, box in words:
        if previous:
            gap, height = box[0] - previous[0][2], box[3] - box[1]
            if gap > TOUCHING * height:
                spaced.append((" ", None))
                if gap > JOINABLE * height or (previous[1].isdigit() and chars[0][0].isdigit()):
                    joined.append((" ", None))
        spaced += chars
        joined += chars
        previous = box, chars[-1][0]
    return [spaced, joined]


def _occurrences(token: str, readings: list) -> list:
    """The boxes of the characters of each place the token stands in the line, from the left, not inside a longer
    number (the boundary rule of sources._bounded_in)."""
    # A token with a decimal point may stand next to a comma, as in "(0.46,0.73)": there the comma parts two numbers.
    comma = "" if "." in token else ","
    head = rf"(?<![\d.{comma}])" if token[0].isdigit() or token[0] == "." else ""
    tail = rf"(?!\d)(?![.{comma}]\d)" if token[-1].isdigit() else ""
    pattern = head + re.escape(token) + tail
    places = set()
    for reading in readings:
        text = _dots("".join(c for c, _ in reading))
        for match in re.finditer(pattern, text):
            places.add(tuple(box for _, box in reading[match.start():match.end()] if box))
    return sorted(places)


def _match(tokens: list, words: list) -> list | None:
    """One box for each token, or None. A token listed twice needs two places on the line."""
    readings = _readings(words)
    taken: dict = {}
    boxes = []
    for token in tokens:
        used = taken.setdefault(token, set())
        place = next((p for p in _occurrences(token, readings) if used.isdisjoint(p)), None)
        if place is None:
            return None
        used.update(place)
        boxes.append(_union(place))
    return boxes


def find_item(pdf_path, tokens: list[str], page_hint: int | None = None) -> Found | None:
    """The one text line of the PDF that holds every token, or None.

    When several lines do, those on page page_hint (1-based) are preferred; if several are still left the first is
    returned with ambiguous set."""
    wanted = [_dots(normalise(token)) for token in tokens]
    if not wanted or not all(wanted):
        return None
    matches = []
    for page, words in _lines(pdf_path):
        boxes = _match(wanted, words)
        if boxes:
            matches.append(Found(page, boxes, _union(w[2] for w in words)))
    matches = [m for m in matches if m.page == page_hint] or matches
    if not matches:
        return None
    first = matches[0]
    first.count, first.ambiguous = len(matches), len(matches) > 1
    return first


def cut(pdf_path, found_list, out_png, *, above=140, below=50, scale=2.0) -> None:
    """Save a PNG of the full page width round the found lines, with a red rectangle round each token.

    All of found_list must be on one page. above and below are in points; out_png is a path or a binary file."""
    import pypdfium2
    from PIL import ImageDraw

    pages = {found.page for found in found_list}
    if len(pages) != 1:
        raise ValueError("cut needs found items, all on one page")
    pdf = pypdfium2.PdfDocument(pdf_path)
    try:
        image = pdf[pages.pop() - 1].render(scale=scale).to_pil().convert("RGB")
    finally:
        pdf.close()
    draw = ImageDraw.Draw(image)
    for found in found_list:
        for x0, top, x1, bottom in found.token_boxes:
            # Two pixels outside the box, so that the outline does not cover the glyphs.
            draw.rectangle((x0 * scale - 2, top * scale - 2, x1 * scale + 2, bottom * scale + 2),
                           outline=(255, 0, 0), width=2)
    upper = max(0, int((min(f.line_box[1] for f in found_list) - above) * scale))
    lower = min(image.height, round((max(f.line_box[3] for f in found_list) + below) * scale))
    image.crop((0, upper, image.width, lower)).save(out_png, format="PNG")

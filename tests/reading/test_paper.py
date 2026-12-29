# tests/reading/test_paper.py
import pytest
from table_check.corpus.sample import CorpusChanged
from table_check.reading.paper import (Frame, Line, PaperNotAccepted, PaperNotInCorpus, open_paper, quarter,
                                       read_frames, turn_box)
from tests.reading.pdfmaker import corpus_with, make_pdf
def _ready():
    try:
        import pdfplumber  # noqa: F401
    except ImportError:
        return False
    return True
needs_pdf = pytest.mark.skipif(not _ready(), reason="pdfplumber not installed")
def test_quarter():
    assert [quarter(m) for m in ((0.75, 0, 0, 0.75, 9, 9), (0, 1, -1, 0, 0, 0), (-1, 0, 0, -1, 0, 0), (0, -0.75, 0.75, 0, 0, 0))] == [0, 1, 2, 3]
@pytest.mark.parametrize("q", [0, 1, 2, 3])
def test_turn_box_round_trip(q):
    box, size = turn_box((10, 20, 30, 50), (612, 792), q)
    assert turn_box(box, size, (4 - q) % 4) == ((10, 20, 30, 50), (612, 792))
def test_turn_box_values():
    assert turn_box((10, 20, 30, 50), (612, 792), 1) == ((742, 10, 772, 30), (792, 612))
    assert turn_box((10, 20, 30, 50), (612, 792), 2) == ((582, 742, 602, 772), (612, 792))
    assert turn_box((10, 20, 30, 50), (612, 792), 3) == ((20, 582, 50, 602), (792, 612))
    with pytest.raises(ValueError):
        turn_box((0, 0, 1, 1), (1, 1), 4)
@needs_pdf
def test_frames_of_a_made_paper():
    data = make_pdf([
        {"lines": [(72, 100, "Table 1 Regression of arrests on age", 10, 0), (200, 120, "Model 1", 9, 0),
                   (72, 135, "Age", 9, 0), (200, 135, "0.183***", 9, 0)]},
        {"lines": [(72, 72, "Table 2 Sideways", 10, 0), (72, 90, "Age 0.25", 9, 0)], "rotate": 90},
        {"lines": [(100, 700, "Table 3 Turned text", 10, 1), (130, 700, "Age 0.10", 9, 1)]},
        {"lines": []},
    ])
    pages, frames = read_frames(data)
    assert pages == 4
    assert [(f.page, f.quarter, f.width, f.height) for f in frames] == [(0, 0, 612, 792), (1, 3, 612, 792), (2, 1, 792, 612)]
    assert [[l.text for l in f.lines] for f in frames] == [
        ["Table 1 Regression of arrests on age", "Model 1", "Age", "0.183***"],
        ["Table 2 Sideways", "Age 0.25"],
        ["Table 3 Turned text", "Age 0.10"]]
    assert frames[0].lines[0].top == pytest.approx(102.1, abs=0.2) and frames[0].lines[0].x0 == pytest.approx(72, abs=0.2)
    assert frames[1].lines[0].top == pytest.approx(74.1, abs=0.2) and frames[1].lines[0].x0 == pytest.approx(72, abs=0.2)
    assert frames[2].lines[0].top == pytest.approx(102.1, abs=0.2) and frames[2].lines[0].x0 == pytest.approx(92, abs=0.2)
    assert all(c["upright"] for f in frames for c in f.chars)
@needs_pdf
def test_open_paper_checks_the_record(tmp_path):
    data = make_pdf([{"lines": [(72, 72, "Table 1", 10, 0)]}])
    folder = corpus_with(tmp_path / "c", {"W1": data})
    got, row = open_paper(folder, "W1")
    assert got == data and row["paper_id"] == "W1" and row["accepted"] is True
    with pytest.raises(PaperNotInCorpus):
        open_paper(folder, "W2")
    with pytest.raises(ValueError):
        open_paper(folder, "../W1")
    (folder / "pdf" / "W1.pdf").write_bytes(data + b"x")
    with pytest.raises(CorpusChanged, match="W1.pdf changed after it was downloaded"):
        open_paper(folder, "W1")
    other = corpus_with(tmp_path / "d", {"W1": data}, accepted=False)
    with pytest.raises(PaperNotAccepted):
        open_paper(other, "W1")


def _chars(words, start=72.0, letter=4.6, inside=0.2, between=2.0, top=100.0, size=9.0):
    """Characters of one line set tightly: each letter `letter` wide, `inside` apart within a word,
    `between` apart between words (the spacing of some journals' PDFs, with no space characters)."""
    chars, x = [], start
    for n, word in enumerate(words):
        if n:
            x += between - inside
        for ch in word:
            chars.append({"text": ch, "fontname": "F", "size": size, "x0": x, "x1": x + letter, "top": top,
                          "bottom": top + size, "doctop": top, "width": letter, "height": size, "upright": True})
            x += letter + inside
    return chars


def test_tightly_set_words_are_kept_apart():
    from table_check.reading.paper import _lines
    lines = _lines(_chars(["Table", "1:", "Classification", "of", "marriages"]))
    assert [l.text for l in lines] == ["Table 1: Classification of marriages"]


def test_letters_set_close_stay_one_word():
    from table_check.reading.paper import _lines
    lines = _lines(_chars(["Coefficient", "0.215"], inside=1.0, between=3.5))
    assert [l.text for l in lines] == ["Coefficient 0.215"]

# tests/reading/test_locate_caption_below.py
"""Amendment 1.4, item R1: a caption printed under its table. When no row is seen under a caption, the rows set
right above it (up to a gap, prose or another table's caption) are the table's."""
import pytest
from tests.reading.pdfmaker import PROSE
from tests.reading.test_locate import _bottom, _found
from tests.reading.test_paper import needs_pdf


def _rows(top, n=4):
    out = [(72, top, "Group", 9, 0), (200, top, "Start", 9, 0), (300, top, "End", 9, 0)]
    for i in range(1, n + 1):
        y = top + 12 * i
        out += [(72, y, f"Group {i}", 9, 0), (200, y, f"0.{i}5", 9, 0), (300, y, f"0.{i}1", 9, 0)]
    return out


@needs_pdf
def test_rows_right_above_a_caption_with_no_rows_under_it_are_its_table():
    prose_above = [(72, 72 + 13 * i, PROSE, 10, 0) for i in range(4)]
    rows = _rows(150)                                   # head at 150, last row at 198
    caption = [(72, 214, "Table 2. Magnitude of change by subgroup.", 10, 0)]
    prose_below = [(72, 240 + 13 * i, PROSE, 10, 0) for i in range(6)]
    part = _bottom(prose_above + rows + caption + prose_below)
    assert part.rows_seen is True
    x0, top, x1, bottom = part.box
    assert top == pytest.approx(150.07, abs=1.0)        # the head line, not the prose above it
    assert bottom == pytest.approx(214 + 14, abs=4.0)   # down to the caption's own line


@needs_pdf
def test_prose_above_a_caption_with_no_rows_is_not_taken():
    prose_above = [(72, 72 + 13 * i, PROSE, 10, 0) for i in range(6)]
    caption = [(72, 160, "Table 1 Counts", 10, 0)]
    prose_below = [(72, 190 + 13 * i, PROSE, 10, 0) for i in range(6)]
    part = _bottom(prose_above + caption + prose_below)
    assert part.rows_seen is False
    assert part.box[1] == pytest.approx(160.07, abs=0.5)


@needs_pdf
def test_rows_above_stop_at_a_gap():
    far_rows = _rows(72)                                # ends at 120; a wide gap before the caption
    caption = [(72, 220, "Table 1 Counts", 10, 0)]
    prose_below = [(72, 250 + 13 * i, PROSE, 10, 0) for i in range(6)]
    part = _bottom(far_rows + caption + prose_below)
    assert part.rows_seen is False and part.box[1] == pytest.approx(220.07, abs=0.5)


@needs_pdf
def test_rows_above_stop_at_another_tables_caption():
    first = [(72, 72, "Table 1 Earlier table", 10, 0)] + _rows(90, 2)   # Table 1 over its rows (90 to 114)
    second = _rows(130, 2)                                              # Table 2's rows (130 to 154)
    caption = [(72, 170, "Table 2 Later table", 10, 0)]
    prose_below = [(72, 200 + 13 * i, PROSE, 10, 0) for i in range(6)]
    found = _found(first + second + caption + prose_below)
    t2 = next(r for r in found if r.label == "2")
    [part] = t2.parts
    assert part.rows_seen is True
    assert part.box[1] > 72 + 10                         # never reaches up to Table 1's caption


@needs_pdf
def test_a_caption_over_its_rows_is_unchanged():
    rows = [(72, 100, "Table 1 Counts", 10, 0)] + _rows(118)
    part = _bottom(rows + [(72, 200 + 13 * i, PROSE, 10, 0) for i in range(6)])
    assert part.rows_seen is True and part.box[1] == pytest.approx(100.07, abs=0.5)

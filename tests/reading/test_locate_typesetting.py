# tests/reading/test_locate_typesetting.py
"""Where a table starts and ends, read from how tables are typeset: the type size of a line, the paper's body type,
notes under the rows, captions on several lines, compound labels and the running heads of facing pages. Every page
and every text here is made up: drawn with pdfmaker, built from characters, or built from lines."""
import pytest
from table_check.reading.locate import _join, body_size, caption_of, caption_text, drop_running, find_tables
from table_check.reading.paper import Frame, Line, _lines, read_frames
from tests.reading.pdfmaker import HEAD, LEFT, PROSE, RIGHT, make_pdf
from tests.reading.test_locate import L, _bottom, _found
from tests.reading.test_paper import _chars, needs_pdf

# pdfmaker sets a line drawn at top t in s pt type in the box from t + 0.2075 s to t + 1.2075 s: an 8 pt line
# drawn at t stands from t + 1.66 to t + 9.66, a 10 pt line from t + 2.075 to t + 12.075. A part's box reaches
# 2 pt past its lines.
_TREES = ("ash birch cedar elm fir hazel holly larch lime maple oak pine plane poplar rowan spruce willow yew alder "
          "aspen beech box cherry hornbeam juniper walnut").split()


def _text(k, n=14):
    """A line of body text unlike the line made with any other k (about 400 pt wide in 10 pt)."""
    return " ".join(_TREES[(k * 7 + j * (k % 5 + 1)) % len(_TREES)] for j in range(n)) + " and so on"


def _on_second_page(lines, first=0):
    """The one part of the one table on the second of two pages, the first a page of body text in 10 pt (so that
    the paper's body type is 10 pt whatever the table's page holds)."""
    page0 = [(72, 60 + 13 * i, _text(first + i), 10, 0) for i in range(50)]
    [region] = _found([{"lines": page0}, {"lines": lines}])
    [part] = region.parts
    return part


def _table(top, rows=4, size=8, pitch=10, cells=(250, 330, 410), caption="Table 1 Counts of the cases by year"):
    """A caption at `top`, a head row 14 pt under it, then `rows` rows `pitch` apart. The lines, and the top of
    the last row."""
    lines = [(72, top, caption, size, 0)] + [(x, top + 14, h, size, 0) for x, h in zip(cells, ("Year 1", "Year 2", "Year 3"))]
    for i in range(rows):
        t = top + 28 + pitch * i
        lines += [(72, t, f"Place {chr(65 + i)}", size, 0)] + [(x, t, f"{i}.{k}{i}", size, 0) for k, x in enumerate(cells)]
    return lines, top + 28 + pitch * (rows - 1)


# ---- the type size of a line ----
def test_a_line_has_the_type_size_of_most_of_its_characters():
    # A raised mark set smaller ("+p") makes the line's box taller, not its type larger.
    chars = (_chars(["n", "=", "53;"], size=8.0) + _chars(["+"], start=102.0, top=99.0, size=6.0)
             + _chars(["p", "<", ".10"], start=106.8, size=8.0))
    [line] = _lines(chars)
    assert line.text == "n = 53; +p < .10"
    assert line.size == 8.0 and line.bottom - line.top == pytest.approx(9.0)


def test_a_line_in_two_faces_keeps_its_type_size():
    # the label's face sits 0.78 pt higher on the baseline: the line's box is 10.74 pt tall, its type 9.96 pt
    label = _chars(["Table", "1:"], top=99.22, size=9.96, between=2.5)
    title = _chars(["Mean", "scores", "by", "group"], start=label[-1]["x1"] + 2.5, top=100.0, size=9.96, between=2.5)
    [line] = _lines(label + title)
    assert line.text == "Table 1: Mean scores by group"
    assert line.bottom - line.top == pytest.approx(10.74) and line.size == pytest.approx(9.96)


def test_a_line_made_by_hand_has_no_size():
    assert Line(10.0, 20.0, 72.0, 300.0, "Age").size == 0.0


@needs_pdf
def test_a_raised_mark_leaves_the_size_of_a_line_alone():
    _, frames = read_frames(make_pdf([{"lines": [(72, 163, "+", 6, 0), (76, 164, "p < .10 in a two-sided test.", 8, 0)]}]))
    [line] = frames[0].lines
    assert line.bottom - line.top == pytest.approx(9.42, abs=0.1)     # the box: the raised "+" makes it taller
    assert line.size == pytest.approx(8.0, abs=0.01)                    # the size: the line's own characters


def test_the_body_type_is_the_largest_size_that_sets_a_quarter_of_the_text():
    def line(size, n):
        return Line(0.0, size, 72.0, 72.0 + n, "x" * n, size)
    # 8 pt sets more of the text (tables, notes, references), but 10 pt sets a quarter of it and is larger.
    lines = (line(8.0, 500), line(10.0, 450), line(12.0, 40), line(14.0, 10))
    assert body_size([Frame(0, 0, 612.0, 792.0, lines, ())]) == 10.0
    assert body_size([Frame(0, 0, 612.0, 792.0, (line(9.0, 10),), ())]) == 9.0
    assert body_size([Frame(0, 0, 612.0, 792.0, (), ())]) is None
    assert body_size([]) is None


# ---- before the first row: a caption whose label is set in a second face ----
# Pages built from characters as pdfplumber gives them, with no PDF: words 2.5 pt apart and no space characters,
# type 9.96 pt. The label `Table 1:` is in a second face whose boxes sit 0.78 pt higher on the same baseline, so
# the caption's first line box is 10.74 pt tall while its type is 9.96 pt.
SIZE = 9.96
TITLE = "Mean scores of the children by family income group and gender in each wave of the survey".split()
TITLE_2 = "from the first wave of the panel through the last wave in the second school year".split()
BODY_WORDS = "The two groups drew apart in the first year of the study and came closer again in the next one".split()
NOTE_WORDS = ("Note: Every score was put on one scale and the two problem scores were turned round so that a high "
              "score is good").split()
COLS = [160.0, 230.0, 300.0, 370.0, 440.0, 510.0]


def _words(words, x, top, size=SIZE):
    return _chars(words, start=x, top=top, size=size, between=2.5)


def _run(cells, top, start=72.0, gap=12.0):
    """One line of cells (each a list of words), the cells `gap` pt apart."""
    chars, x = [], start
    for words in cells:
        run = _words(words, x, top)
        chars += run
        x = run[-1]["x1"] + gap
    return chars


def _at(xs, texts, top, size=SIZE):
    """Short cells at the given left edges, far enough apart to be lines of their own."""
    return [c for x, t in zip(xs, texts) for c in _words(t.split(), x, top, size)]


def _found_in(chars):
    return find_tables([Frame(0, 0, 612.0, 792.0, _lines(chars), tuple(chars))])


def _caption(two_faces=True, second_line=True):
    label = _words(["Table", "1:"], 72.0, 124.97 if two_faces else 125.75)
    chars = label + _words(TITLE, label[-1]["x1"] + 2.5, 125.75)
    return chars + (_words(TITLE_2, 72.0, 137.71) if second_line else [])


def _cell_rows(first_top, n=6):
    cells = ["Low income", "0.17", "0.13", "0.09", "0.22", "0.18", "0.26"]
    return [c for i in range(n) for c in _at([72.0] + COLS, cells, first_top + 11.96 * i)]


HEADS = (_at([c - 10 for c in COLS], ["Start of"] * 6, 154.24)
         + _run([["First", "Year"], ["First", "Year"], ["Second", "Year"], ["Second", "Year"], ["Third", "Year"],
                 ["Third", "Year"]], 166.20, start=134.0)
         + _at(COLS, ["1", "2", "3", "4", "5", "6"], 178.15)
         + _words(["Reading", "scores"], 78.0, 195.11))


@needs_pdf
def test_a_caption_whose_label_is_in_a_second_face_keeps_its_second_line_and_its_rows():
    # was: the second caption line (box 9.96 pt) was not "the same size" as the first (box 10.74 pt), so the walk
    # stopped after the first caption line, with no heads and no rows
    [region] = _found_in(_caption() + _cell_rows(154.24) + _words(BODY_WORDS, 72.0, 260.0))
    part = region.parts[0]
    assert part.rows_seen is True
    assert part.box[1] == pytest.approx(122.97, abs=0.05)
    assert part.box[3] == pytest.approx(154.24 + 11.96 * 5 + SIZE + 2, abs=0.05)


@needs_pdf
def test_a_wide_line_of_column_heads_set_close_does_not_end_the_table():
    # was: "First Year First Year Second Year ..." (cells 12 pt apart, under the 2 ems that cut a line in two) is
    # prose-wide, and prose after the first head line ended the table above its rows; a row, not prose, follows it
    [region] = _found_in(_caption(two_faces=False) + HEADS + _cell_rows(207.07))
    part = region.parts[0]
    assert part.rows_seen is True
    assert part.box[3] == pytest.approx(207.07 + 11.96 * 5 + SIZE + 2, abs=0.05)


@needs_pdf
def test_a_table_set_without_spaces_runs_from_its_caption_to_its_note():
    chars = (_caption() + HEADS + _cell_rows(207.07) + _words(NOTE_WORDS, 72.0, 283.0)
             + _words(BODY_WORDS, 72.0, 330.0))
    [region] = _found_in(chars)
    part = region.parts[0]
    assert part.rows_seen is True
    assert part.box[1] == pytest.approx(122.97, abs=0.05)
    assert part.box[3] == pytest.approx(283.0 + SIZE + 2, abs=0.05)


@needs_pdf
def test_after_a_row_of_numbers_a_wide_line_with_nothing_under_it_still_ends_the_table():
    # two columns of body text set 12 pt apart read as one line, the last on the page: in the body type, it is prose
    merged = _run([BODY_WORDS[:9], BODY_WORDS[9:]], 154.24 + 11.96 * 3)
    [region] = _found_in(_caption(two_faces=False) + _cell_rows(154.24, n=3) + merged)
    assert region.parts[0].box[3] == pytest.approx(154.24 + 11.96 * 2 + SIZE + 2, abs=0.05)


@needs_pdf
def test_before_any_row_text_set_in_two_close_columns_stays_prose():
    # a caption over two columns of body text set 12 pt apart: no row yet, so the eight-line limit still holds
    body = [c for i in range(12) for c in _run([BODY_WORDS[:9], BODY_WORDS[9:]], 137.71 + 11.96 * i)]
    [region] = _found_in(_caption(two_faces=False, second_line=False) + body)
    part = region.parts[0]
    assert part.rows_seen is False
    assert part.box[3] == pytest.approx(137.71 + 11.96 * 7 + SIZE + 2, abs=0.05)


# ---- after the rows: wide rows, notes without a note word, notes with a raised mark ----
_BODY = "Body text of the page runs across the whole column of the page width here."   # 10 pt: 72 to 406


def _body_lines(top, n=5, text=_BODY):
    return [(72, top + 14 * i, text, 10, 0) for i in range(n)]


@needs_pdf
def test_a_full_width_table_keeps_wide_sub_heading_rows_on_a_two_column_page():
    # The page is in two columns, so a full-width table measures prose against one column (about 220 pt): its
    # sub-heading rows ("Result: ...", 8 pt, over 132 pt) are as wide as prose. They are rows, not body text:
    # they are set in the table's type, smaller than the body text, within a line and a quarter of the line above.
    # (The caption spans both columns: a caption that fits one column takes the table for that column's.)
    rows = [(72, 100, "Table 3. Change in the weekly hours of the shift workers in the two years after the new rule", 8, 0),
            (330, 114, "Year 1 only", 8, 0), (420, 114, "Years 1 and 2", 8, 0),
            (72, 128, "Result: any change in the number of shifts in a week", 8, 0),
            (80, 140, "Rule effect", 8, 0), (330, 140, "-0.041", 8, 0), (420, 140, "-0.027", 8, 0),
            (330, 152, "(0.031)", 8, 0), (420, 152, "(0.026)", 8, 0),
            (72, 166, "Result: a shift moved with less than a day of warning", 8, 0),
            (80, 178, "Rule effect", 8, 0), (330, 178, "-0.035", 8, 0), (420, 178, "-0.022", 8, 0),
            (72, 194, "Source: Own counts from the pay records.", 8, 0)]
    body = [(x, 240 + 14 * i, t, 10, 0) for i in range(8) for x, t in ((72, LEFT), (322, RIGHT))]
    assert _bottom(rows + body).box[3] == pytest.approx(194 + 9.66 + 2, abs=0.5)   # all rows and the source line


@needs_pdf
def test_notes_keep_a_line_made_taller_by_a_raised_mark():
    # "+p < .10 ..." sets its "+" small and raised, so the line's box is about 9.4 pt high against 8 pt notes; its
    # characters are 8 pt, so it is still a note line (the key to the marks in the table).
    lines = ([(72, 100, "Table 1. Who took part in the study", 8, 0), (330, 114, "All", 8, 0),
              (72, 126, "Age (years)", 8, 0), (330, 126, "41.3", 8, 0),
              (72, 138, "Women", 8, 0), (330, 138, "57.9%", 8, 0),
              (72, 152, "Source: Own counts.", 8, 0),
              (72, 163, "+", 6, 0), (76, 164, "p < .10 in a two-sided test.", 8, 0)]
             + _body_lines(200))
    assert _bottom(lines).box[3] == pytest.approx(164 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_table_in_the_body_type_keeps_wide_row_labels():
    # Table and body text are both 10 pt; prose is 260 pt or more here. "3. ..." has its cells beside it; "4. ..."
    # has a narrow line under it; both are set at the rows' own spacing (4 pt under the line above, under half a
    # line). Body text is a paragraph: a wide line followed by another. The notes keep their line whose box a
    # raised note letter makes taller.
    lines = ([(72, 100, "Table 3: Fit of the four models of choice.", 10, 0),
              (430, 116, "F1", 10, 0), (480, 116, "F2", 10, 0),
              (80, 130, "1. One-sample fit", 10, 0), (430, 130, "0.71", 10, 0), (480, 130, "0.69", 10, 0),
              (72, 144, "Fits with terms", 10, 0),
              (80, 158, "3. Two-sample fit with terms for the age and for the region of birth", 10, 0),
              (430, 158, "1.94", 10, 0), (480, 158, "2.03", 10, 0),
              (80, 172, "4. Two-sample fit with terms for the age, the region of birth and", 10, 0),
              (80, 186, "the year of entry", 10, 0),
              (80, 200, "Model 1: plain fit", 10, 0), (430, 200, "2.41", 10, 0), (480, 200, "2.57", 10, 0),
              (430, 214, "(0.19)", 10, 0), (480, 214, "(0.22)", 10, 0),
              (72, 232, "Notes: F1 = first fit; F2 = second fit.", 10, 0),
              (72, 245, "a", 7, 0), (76, 246, "Levels of the tests come from five hundred draws of the sample.", 10, 0),
              (72, 260, "Each draw keeps the size of the sample.", 10, 0)]
             + _body_lines(300, text=PROSE))
    assert _bottom(lines).box[3] == pytest.approx(260 + 12.07 + 2, abs=0.5)


@needs_pdf
def test_a_merged_head_row_beside_its_label_is_a_row():
    # 8 pt table under 10 pt body text: the head row "plain partial whole ..." is joined into one line wider than
    # prose (the column is about 276 pt); the rows under it hold only marks.
    lines = (_body_lines(60, 4, text=PROSE)
             + [(72, 150, "Table 5 Summary of the tests of the three models", 8, 0),
                (150, 164, "fit A", 8, 0), (230, 164, "fit B", 8, 0), (310, 164, "fit C", 8, 0),
                (72, 176, "terms", 8, 0),
                (150, 176, "plain partial whole plain partial whole plain partial whole", 8, 0),
                (72, 188, "walking", 8, 0), (150, 188, "*** ***", 8, 0), (230, 188, "*** **", 8, 0),
                (310, 188, "n.s.", 8, 0),
                (72, 200, "cycling", 8, 0), (150, 200, "**", 8, 0), (230, 200, "*", 8, 0), (310, 200, "*", 8, 0),
                (72, 214, "Note. plain = fit with no added terms; whole = fit with every term", 8, 0),
                (72, 224, "* p < .05; ** p < .01; *** p < .001 in two-sided tests", 8, 0)]
             + _body_lines(262, 4, text=PROSE))
    assert _bottom(lines).box[3] == pytest.approx(224 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_row_label_joined_to_its_value_is_a_row():
    # Caption in the left margin, the table to its right; the first row's label and value are joined into one
    # 8 pt line wider than prose. The cut used to stop above it, through the middle of the row.
    lines = ([(72, 60, "Table 2 Who took part,", 8, 0), (72, 70, "n = 1,184,950", 8, 0),
              (330, 62, "n (%)", 8, 0),
              (170, 74, "Any first stay in a care home before the age of eighteen 98,340 (7.9%)", 8, 0),
              (170, 84, "or in a foster home", 8, 0),
              (170, 96, "Sex", 8, 0), (178, 108, "Girls", 8, 0), (330, 108, "576,402", 8, 0),
              (178, 120, "Boys", 8, 0), (330, 120, "608,548", 8, 0)]
             + _body_lines(150))
    assert _bottom(lines).box[3] == pytest.approx(120 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_wide_head_line_and_unlabelled_notes_in_the_table_type_are_kept():
    # The second head line is joined across three cells; the notes under the rows start without a note word,
    # 0.75 of a line under the last row. Both are 8 pt under 10 pt body text, so neither is body text.
    lines = ([(72, 60, "Table 3 Outcomes by group", 8, 0),
              (150, 72, "Any first stay", 8, 0), (230, 72, "Any first stay", 8, 0), (310, 72, "First stay", 8, 0),
              (150, 82, "with a parent before 16 with a parent after 16 with a relative at any age", 8, 0),
              (72, 96, "Sex", 8, 0),
              (80, 108, "Girls", 8, 0), (150, 108, "98,210 (4.7%)", 8, 0), (230, 108, "41,306 (2.0%)", 8, 0),
              (310, 108, "2,871 (0.1%)", 8, 0),
              (80, 120, "Boys", 8, 0), (150, 120, "203,544 (9.8%)", 8, 0), (230, 120, "150,229 (7.2%)", 8, 0),
              (310, 120, "14,902 (0.7%)", 8, 0),
              (72, 134, "Counts under ten are not shown and the other counts are given to the nearest ten under", 8, 0),
              (72, 144, "the release rules of the archive, so that a small share can show as no share at all", 8, 0),
              (72, 156, "Abbreviations: IQR interquartile range, OR odds ratio", 8, 0)]
             + _body_lines(190))
    assert _bottom(lines).box[3] == pytest.approx(156 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_note_without_a_label_in_the_tables_type_is_kept_and_the_body_after_it_is_not():
    # The note under the bottom rule opens with an abbreviation, not with "Note" or a mark, one line under the
    # last row. It is set in the rows' 8 pt; the body text after it is set in 10 pt and comes within two line
    # heights, so only its type ends the table.
    above = [(72, 60 + 14 * i, PROSE, 10, 0) for i in range(4)]
    rows = [(x, 140 + 12 * i, t, 8, 0) for i in range(3) for x, t in ((72, f"Var{i}"), (200, "0.61 0.48 -7.3 -1.95"))]
    note = (72, 180, "MD = mean difference; * p < 0.05, ** p < 0.01 in tests of each difference from zero.", 8, 0)
    below = [(72, 205 + 14 * i, PROSE, 10, 0) for i in range(6)]
    part = _bottom(above + [(72, 120, "Table 1 Balance of the two groups", 10, 0)] + rows + [note] + below)
    assert part.box[3] == pytest.approx(180 + 9.66 + 2, abs=0.5) and part.rows_seen is True


@needs_pdf
def test_a_long_note_without_a_label_on_a_sideways_page_is_kept_whole():
    # A page printed sideways holds only the table, so the body type is the paper's (10 pt, on page 0). The note
    # runs three lines in the rows' 8 pt; its first word sits higher than the rest (a letter from a font with other
    # metrics), so that line's box is taller than the rows although its type is not.
    page0 = [(72, 72 + 14 * i, PROSE, 10, 0) for i in range(30)]
    rows = [(x, 140 + 12 * i, t, 8, 0) for i in range(2)
            for x, t in ((72, f"Scale {i}"), (200, "3.18 (0.61)"), (300, "0.27"))]
    notes = [(72, 168.5, "All", 8, 0),
             (90, 170, "gaps are given in units of the pooled spread of the two groups at the start of the study;", 8, 0),
             (72, 180, "the adjusted gaps come from models that allow for the grouping of the pupils by school", 8, 0),
             (72, 190, "and for each of the other terms; IQR = interquartile range; ns = no clear difference", 8, 0)]
    page1 = [(72, 120, "Table 2 Mean scores of the two groups before and after weighting", 10, 0)] + rows + notes
    [region] = _found([{"lines": page0}, {"lines": page1, "rotate": 90}])
    [part] = region.parts
    assert (part.page, part.quarter) == (1, 3)
    assert part.box[3] == pytest.approx(190 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_long_row_in_the_tables_type_does_not_end_the_table():
    # A row label as wide as prose, in the rows' 8 pt, is part of the table; the body text in 10 pt after the last
    # row still ends it.
    above = [(72, 60 + 14 * i, PROSE, 10, 0) for i in range(4)]
    rows = [(72, 140, "Age group", 8, 0),
            (72, 152, "Highest qualification held at the start of the study, by level and by the field of study", 8, 0),
            (72, 164, "Region of residence at the time of the survey", 8, 0)]
    below = [(72, 190 + 14 * i, PROSE, 10, 0) for i in range(4)]
    part = _bottom(above + [(72, 120, "Table 1 Measures used in the study", 10, 0)] + rows + below)
    assert part.box[3] == pytest.approx(164 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_body_text_in_the_body_type_still_ends_a_table_in_the_body_type():
    # A wide 10 pt line followed by another wide line is a paragraph: the table ends above it.
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (80, 116, "Age", 10, 0), (300, 116, "12", 10, 0),
              (80, 130, "Sex", 10, 0), (300, 130, "4", 10, 0)] + [(72, 146 + 13 * i, PROSE, 10, 0) for i in range(4)])
    assert _bottom(lines).box[3] == pytest.approx(130 + 12.07 + 2, abs=0.5)


@needs_pdf
def test_a_table_in_the_body_type_still_ends_at_prose_after_its_rows():
    # Where a journal sets its tables in the body type, a note without a label cannot be told from body text by
    # its type: a prose line after the rows that starts a paragraph still ends the table, as before.
    above = [(72, 60 + 14 * i, PROSE, 10, 0) for i in range(4)]
    rows = [(x, 140 + 14 * i, t, 10, 0) for i in range(2) for x, t in ((72, f"Var{i}"), (220, "0.54"))]
    part = _bottom(above + [(72, 120, "Table 1 Counts", 10, 0)] + rows + [(72, 172 + 14 * i, PROSE, 10, 0) for i in range(4)])
    assert part.box[3] == pytest.approx(154 + 12.07 + 2, abs=0.5)


@needs_pdf
def test_a_line_between_the_rows_type_and_the_body_type_ends_the_table():
    # The table's own type is no larger than its rows: a prose line in 9 pt after 8 pt rows is not taken as one.
    above = [(72, 60 + 14 * i, PROSE, 10, 0) for i in range(6)]
    rows = [(x, 140 + 12 * i, t, 8, 0) for i in range(2) for x, t in ((72, f"Var{i}"), (200, "0.54"))]
    part = _bottom(above + [(72, 120, "Table 1 Counts", 10, 0)] + rows + [(72, 168, PROSE, 9, 0)])
    assert part.box[3] == pytest.approx(152 + 9.66 + 2, abs=0.5)


# ---- after the rows: text set off by the float's own space is not the table's ----
# A table at the top of a page in 8 pt, its last row standing from 119.66 to 127.66: a part that ends there ends
# at 129.66. The text after a float is set off by the float's space (here 14 to 16 pt, about two 8 pt lines).
_LAST_ROW_END = 127.66


@needs_pdf
@pytest.mark.parametrize("after", [
    [(72, 142, _text(1), 10, 0), (72, 155, "the end of the paragraph.", 10, 0)],      # the tail of a paragraph
    [(72, 142, _text(2)[:80], 10, 0), (72, 162, "Discussion", 11, 0)],               # its last line and a heading
    [(72, 142, _text(3), 10, 0), (250, 160, "y = a + b x + e", 10, 0)],               # a line and an equation
], ids=["paragraph tail", "line and heading", "line and equation"])
def test_body_text_set_off_from_a_table_is_not_taken_whatever_follows_it(after):
    # A wide line in the body type after the rows is the table's (a row whose cells were read as one line) only
    # when it keeps the rows' own spacing, under half a line below them; these lines start two lines under.
    table, _ = _table(60)
    paragraph = [(84, 180 + 13 * i, _text(10 + i), 10, 0) for i in range(30)]
    assert _bottom(table + after + paragraph).box[3] == pytest.approx(_LAST_ROW_END + 2, abs=0.5)


@needs_pdf
def test_known_limit_text_at_the_rows_spacing_under_a_table_in_the_body_type_joins_it():
    # Known limit: a table set in the body type and not floated, with a paragraph tail (a wide line and a short
    # one) 3 pt under its last row: the wide line keeps the rows' own spacing and a narrower line follows it, as
    # for a row whose cells were read as one line, so both lines are taken.
    table, last = _table(60, size=10, pitch=14, cells=(260, 340, 420))
    after = [(72, last + 13, _text(4), 10, 0), (72, last + 26, "the end of it.", 10, 0)]
    paragraph = [(84, last + 39 + 13 * i, _text(20 + i), 10, 0) for i in range(30)]
    assert _bottom(table + after + paragraph).box[3] == pytest.approx(last + 26 + 12.075 + 2, abs=0.5)


@needs_pdf
@pytest.mark.parametrize("lines_under, kept", [(0.25, True), (1.0, True), (1.2, True), (1.5, False), (1.9, False)])
def test_a_wide_line_in_the_tables_type_is_a_note_only_within_a_line_and_a_quarter_of_the_rows(lines_under, kept):
    # Notes stand right under the table's bottom rule, about a line under its last row (0.9 to 1.0 of a line in
    # the papers measured); a footnote or the text after a float is set off by the float's space (1.5 lines or
    # more). NOTE_GAP (1.25 lines) lies between.
    table, _ = _table(60)
    top = _LAST_ROW_END + 8 * lines_under - 1.66
    note = (72, top, "The counts take in every case opened in the year, whether or not it was closed by its end.", 8, 0)
    body = [(72, top + 40 + 13 * i, _text(30 + i), 10, 0) for i in range(30)]
    end = top + 9.66 if kept else _LAST_ROW_END
    assert _bottom(table + [note] + body).box[3] == pytest.approx(end + 2, abs=0.5)


@needs_pdf
def test_a_page_footnote_under_a_table_at_the_foot_of_a_page_is_not_taken():
    # The footnote is in the table's 8 pt and as wide as prose, but it stands 1.5 lines under the last row and
    # no row of values follows it.
    upper = [(72, 60 + 13 * i, _text(40 + i), 10, 0) for i in range(36)]
    table, last = _table(540, rows=10)
    top = last + 8 + 12
    foot = [(72, top, "1 The figures come from the yearly returns of each office and are scaled to the size of the", 8, 0),
            (72, top + 10, "area each office serves; the appendix gives the sources and the scaling.", 8, 0)]
    assert _bottom(upper + table + foot).box[3] == pytest.approx(last + 9.66 + 2, abs=0.5)


@needs_pdf
def test_the_references_under_a_table_are_not_taken():
    # A list of references in the table's 8 pt, 1.75 lines under the rows, on a page of the reference list (the
    # body type, 10 pt, is set on the page before); the second line of each holds digits enough to be a line of
    # numbers, but nothing stands beside it, so it is no row of values.
    table, last = _table(60)
    refs = []
    for i in range(25):
        refs += [(72, last + 22 + 22 * i, f"Writer, A. B., and C. D. Writer ({1990 + i}). A title of a work in the list "
                  "of works cited. Review 12: 34-56.", 8, 0),
                 (84, last + 32 + 22 * i, f"doi: 10.1000/review.{1990 + i}.0012345 and a second line.", 8, 0)]
    assert _on_second_page(table + refs, first=500).box[3] == pytest.approx(_LAST_ROW_END + 2, abs=0.5)


@needs_pdf
def test_references_under_a_heading_after_a_table_are_not_taken():
    # A short heading 1.5 lines under the rows is taken, as any short line within the gap limit (a row heading
    # cannot be told from it); the references under it, in the table's 8 pt (the body type, 10 pt, is set on the
    # page before), are measured from the table's last row, not from the heading set off above them: no notes.
    table, last = _table(60)
    heading = (72, last + 21.66, "References", 10, 0)
    refs = [(72, last + 39.66 + 10 * i, f"Writer, A. B. ({2000 + i}). A title of a work in the list of works cited, "
             f"part {i}.", 8, 0) for i in range(30)]
    assert _on_second_page(table + [heading] + refs, first=600).box[3] == pytest.approx(last + 21.66 + 12.075 + 2, abs=0.5)


@needs_pdf
def test_footnotes_in_two_columns_under_a_full_width_table_are_not_taken():
    # A full-width table on a two-column page (its caption spans both columns); the page's footnotes are set in
    # two columns 1.5 lines under it. Each footnote line has another beside it, but no row of values is there.
    upper = [(x, 60 + 13 * i, t, 10, 0) for i in range(33) for x, t in ((72, LEFT), (322, RIGHT))]
    caption = "Table 2 Counts of the cases by year and by place in each of the four parts of the country"
    table, last = _table(500, rows=6, cells=(300, 400, 500), caption=caption)
    top = last + 8 + 12
    notes = [(x, top + 10 * i, t, 8, 0) for i in range(4) for x, t in (
        (72, f"{2 * i + 1} A note of the page set in the left column, line {i}."),
        (322, f"{2 * i + 2} A note of the page set in the right column, line {i}."))]
    part = _bottom(upper + table + notes)
    assert part.box[2] > 500 and part.box[3] == pytest.approx(last + 9.66 + 2, abs=0.5)


def _doi_beside_the_first(i):
    return (f"https://doi.org/10.1000/review.{2000 + i}.{10000 + i}" if i % 3 == 0
            else f"Other, C. D. ({2000 + i}). Another title of a work in the list.")


def _pages_beside_the_second(i):
    return "12(3), 45-67." if i % 3 == 1 else f"Other, C. D. ({2000 + i}). Another title of a work in the list."


@needs_pdf
@pytest.mark.parametrize("right", [_doi_beside_the_first, _pages_beside_the_second],
                         ids=["a link as wide as prose beside the first", "a short line of numbers beside the second"])
def test_a_line_of_numbers_in_a_reference_list_in_two_columns_does_not_join_the_list_to_the_table(right):
    # A full-width table at the top of a page of the reference list, the list set in two columns in the table's 8 pt,
    # 1.75 lines under the rows (the body type, 10 pt, is set on the page before). One line of the right column has
    # digits enough to be a line of numbers. The first reference has the right column's line beside it, so it is no
    # sub-heading (a sub-heading stands alone on its row) and no row label (one line beside it, not two cells of
    # numbers): it stands 1.75 lines under the rows, and the list is not taken.
    caption = "Table 4 Counts of the cases by year and by place in each of the four parts of the country"
    table, last = _table(60, rows=6, cells=(300, 400, 500), caption=caption)
    refs = []
    for i in range(40):
        left = (f"Writer, A. B. ({1990 + i}). A title of a work cited in part {i}." if i % 2 == 0
                else "Review of the Works Cited, volume and issue, pages.")
        refs += [(72, last + 22 + 10 * i, left, 8, 0), (322, last + 22 + 10 * i, right(i), 8, 0)]
    part = _on_second_page(table + refs, first=700)
    assert part.box[3] == pytest.approx(last + 9.66 + 2, abs=0.5)


@needs_pdf
def test_footnotes_in_two_columns_whose_first_is_a_line_of_numbers_are_not_taken():
    # The page's footnotes in two columns 1.5 lines under a full-width table; the first footnote is a line of numbers.
    # It is taken, as any line of numbers within the gap limit (a row cannot be told from it), but it is set off by
    # a space and stands on a row with prose in it, so it does not carry the table's spacing on to the footnotes.
    upper = [(x, 60 + 13 * i, t, 10, 0) for i in range(33) for x, t in ((72, LEFT), (322, RIGHT))]
    caption = "Table 2 Counts of the cases by year and by place in each of the four parts of the country"
    table, last = _table(500, rows=6, cells=(300, 400, 500), caption=caption)
    top = last + 8 + 12
    notes = [(72, top, "1 Counts for 2001, 2002, 2003 and 2004: 1,234; 2,345; 3,456.", 8, 0),
             (322, top, "2 A note of the page set in the right column, line 0.", 8, 0)]
    notes += [(x, top + 10 * i, t, 8, 0) for i in range(1, 6) for x, t in (
        (72, f"A note of the page set in the left column, line {i}, and more."),
        (322, f"A note of the page set in the right column, line {i}, and more."))]
    part = _bottom(upper + table + notes)
    assert part.box[2] < 530 and part.box[3] == pytest.approx(top + 9.66 + 2, abs=0.5)


@needs_pdf
@pytest.mark.parametrize("beside_first, second_right", [
    ("Other, C. D. (2000). Another title of a work in the list.", "Press, Place."),
    ("Anon. (2004).", "Anon. (2005)."),
], ids=["a reference beside the first", "an entry of one short line beside the first"])
def test_a_reference_list_in_two_columns_whose_second_row_holds_two_short_lines_is_not_taken(beside_first, second_right):
    # A full-width table at the top of a page of the reference list, the list set in two columns in the table's 8 pt,
    # 1.75 lines under the rows (the body type, 10 pt, is set on the page before). On the list's second row an entry
    # ends in the left column, in its pages, and the right column holds a short line: two narrow lines, one of them a
    # line of numbers. The first reference has the right column's line beside it, as every line of a text set in two
    # columns has, wide or not: it is no sub-heading, and the list is not taken.
    caption = "Table 4 Counts of the cases by year and by place in each of the four parts of the country"
    table, last = _table(60, rows=6, cells=(300, 400, 500), caption=caption)
    refs = []
    for i in range(40):
        left = f"Writer, A. B. ({1990 + i}). A title of a work cited in part {i} of it."
        right = f"Other, C. D. ({2000 + i}). Another title of a work in the list."
        if i == 0:
            right = beside_first
        elif i == 1:
            left, right = "Review 12: 34-56.", second_right
        refs += [(72, last + 22 + 10 * i, left, 8, 0), (322, last + 22 + 10 * i, right, 8, 0)]
    assert _on_second_page(table + refs, first=700).box[3] == pytest.approx(last + 9.66 + 2, abs=0.5)


@needs_pdf
@pytest.mark.parametrize("beside_first, second_right", [
    ("2 A note of the page set in the right column, line 0, and more.", "and the rest."),
    ("2 Ibid., p. 12.", "3 Ibid., p. 34."),
    ("2 See the text.", "3 Ibid., p. 34."),
], ids=["a note beside the first", "a note of one short line of numbers beside the first",
        "a note of one short line of words beside the first"])
def test_footnotes_in_two_columns_whose_second_row_holds_two_short_lines_are_not_taken(beside_first, second_right):
    # The page's footnotes in two columns 1.5 lines under a full-width table. On their second row the first note ends
    # in a year and the right column holds a short line: two narrow lines, one of them a line of numbers. The first
    # note has the right column's line beside it, wide or not: it is no sub-heading, and the notes are not taken.
    upper = [(x, 60 + 13 * i, t, 10, 0) for i in range(33) for x, t in ((72, LEFT), (322, RIGHT))]
    caption = "Table 2 Counts of the cases by year and by place in each of the four parts of the country"
    table, last = _table(500, rows=6, cells=(300, 400, 500), caption=caption)
    top = last + 8 + 12
    notes = [(72, top, "1 A note of the page set in the left column, line 0, and more.", 8, 0), (322, top, beside_first, 8, 0),
             (72, top + 10, "as in 2004.", 8, 0), (322, top + 10, second_right, 8, 0)]
    notes += [(x, top + 10 * i, t, 8, 0) for i in range(2, 6) for x, t in (
        (72, f"A note of the page set in the left column, line {i}, and more."),
        (322, f"A note of the page set in the right column, line {i}, and more."))]
    assert _bottom(upper + table + notes).box[3] == pytest.approx(last + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_numbered_list_whose_numbers_stand_apart_is_not_taken():
    # A list of works cited, each number set more than two ems from its text (a line of its own), 1.75 lines under
    # the rows. The first number is taken, as any line of numbers within the gap limit, but it is set off by a space
    # and has prose beside it: the list is measured from the table's last row, not from the number.
    table, last = _table(60)
    refs = []
    for i in range(25):
        t = last + 22 + 20 * i
        refs += [(72, t, f"{i + 1}.", 8, 0),
                 (100, t, f"Writer, A. B., and C. D. Writer. A title of a work in the list of works cited, part {i}.", 8, 0),
                 (100, t + 10, "Review of the Works Cited, volume and issue, and the pages of it.", 8, 0)]
    part = _on_second_page(table + refs, first=800)
    assert part.box[3] == pytest.approx(last + 22 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_notes_whose_numbers_stand_apart_are_not_taken_over_a_note_of_one_short_line():
    # The page's notes in one column 1.5 lines under a table at the foot of a page, each number set more than two ems
    # from its text (a line of its own). The second note is one short line, so its row (its number and "Ibid., p. 12.")
    # holds two narrow lines, one of them a line of numbers. The first note's text has its number beside it: it is no
    # sub-heading over that row. Its number is taken, as any line of numbers within the gap limit.
    upper = [(72, 60 + 13 * i, _text(40 + i), 10, 0) for i in range(36)]
    table, last = _table(540, rows=10)
    top = last + 8 + 12
    note = "The figures come from the yearly returns of each office and are scaled to the size of the area served."
    foot = [(72, top, "1", 8, 0), (100, top, note, 8, 0), (72, top + 10, "2", 8, 0), (100, top + 10, "Ibid., p. 12.", 8, 0),
            (72, top + 20, "3", 8, 0), (100, top + 20, note, 8, 0)]
    assert _bottom(upper + table + foot).box[3] == pytest.approx(top + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_row_of_values_set_off_by_a_space_carries_the_tables_spacing():
    # A last row set 1.75 lines under the others, its first cell a line of numbers (a year), the other cells beside
    # it: a row of values, so a note without a note word right under it is the table's.
    table, last = _table(60)
    row = [(72, last + 22, "2004", 8, 0), (250, last + 22, "0.31", 8, 0), (330, last + 22, "0.45", 8, 0)]
    note = (72, last + 38, "The counts take in every case opened in the year, whether or not it was closed by its end.", 8, 0)
    body = [(72, last + 90 + 13 * i, _text(30 + i), 10, 0) for i in range(30)]
    assert _bottom(table + row + [note] + body).box[3] == pytest.approx(last + 38 + 9.66 + 2, abs=0.5)


# A full-width table on a page set in two columns: prose is measured against one column (about 226 pt here), so an
# 8 pt row label 136 pt wide or more (some 38 characters) is as wide as prose.
_TWO_COLUMNS = [(x, 60 + 13 * i, t, 10, 0) for i in range(26) for x, t in ((72, LEFT), (322, RIGHT))]
_CAPTION_2 = "Table 2 Counts of the cases by year and by place in each of the four parts of the country"


@needs_pdf
@pytest.mark.parametrize("with_note", [False, True], ids=["alone", "a note under it"])
def test_a_last_row_after_a_space_with_a_label_as_wide_as_prose_is_kept(with_note):
    # The last row stands 1.75 lines under the others, its label as wide as prose and two value cells beside it: a row
    # of the table, since a line of a text set in two columns has one line beside it, the other column's. A note
    # without a note word right under the row is the table's too.
    table, last = _table(420, cells=(300, 400, 500), caption=_CAPTION_2)
    row = [(72, last + 22, "Places where the scheme ran in both of its years", 8, 0),
           (400, last + 22, "0.31", 8, 0), (500, last + 22, "0.45", 8, 0)]
    note = [(72, last + 38, "The counts take in every case opened in the year, whether or not it was closed.", 8, 0)]
    end = last + 38 if with_note else last + 22
    assert _bottom(_TWO_COLUMNS + table + row + (note if with_note else [])).box[3] == pytest.approx(end + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_panel_after_a_short_heading_whose_first_rows_have_labels_as_wide_as_prose_is_kept():
    # A short panel heading 1.75 lines under the rows (taken as a heading set off by a space), then two rows whose labels
    # are as wide as prose, each with two value cells beside it, then a row with a short label.
    table, last = _table(420, cells=(300, 400, 500), caption=_CAPTION_2)
    top = last + 22
    panel = [(72, top, "Women", 8, 0)]
    for i, label in enumerate(["Places where the scheme ran in both of its years",
                               "Places where the scheme ran in its first year only", "Place H"]):
        panel += [(80, top + 12 + 10 * i, label, 8, 0)] + [
            (x, top + 12 + 10 * i, f"{i}.{k}7", 8, 0) for k, x in enumerate((400, 500))]
    assert _bottom(_TWO_COLUMNS + table + panel).box[3] == pytest.approx(top + 32 + 9.66 + 2, abs=0.5)


@needs_pdf
@pytest.mark.parametrize("values", [
    [(500, "0.31")],
    [(400, "0.31"), (422, "0.45")],
], ids=["one value", "two values set 6 pt apart"])
def test_known_limit_a_last_row_after_a_space_with_a_label_as_wide_as_prose_and_one_line_of_numbers_ends_the_table(
        values):
    # Known limit, on the side of cutting short: a last row 1.75 lines under the others whose label is as wide as prose
    # has one line of numbers beside it, which includes several values set closer than 2 ems and read as one line, as
    # a line of a text set in two columns has the other column's line: it ends the table.
    table, last = _table(420, cells=(300, 400, 500), caption=_CAPTION_2)
    row = [(72, last + 22, "Places where the scheme ran in both of its years", 8, 0)] + [
        (x, last + 22, text, 8, 0) for x, text in values]
    assert _bottom(_TWO_COLUMNS + table + row).box[3] == pytest.approx(last + 9.66 + 2, abs=0.5)


def _notes_apart(top, first_left, first_right):
    """The page's notes in two columns from `top`, 8 pt, each number set more than two ems from its text (a line of
    its own): the first row as given, (number or None, text) for each column, then five rows of wide lines, a number
    before every other one."""
    notes = []
    for x, (number, text) in ((72, first_left), (322, first_right)):
        notes += ([(x, top, number, 8, 0)] if number else []) + [(x + 32, top, text, 8, 0)]
    for i in range(1, 6):
        for x, side, first in ((72, "left", 1), (322, "right", 21)):
            notes += ([(x, top + 10 * i, str(i + first), 8, 0)] if i % 2 == 0 else []) + [
                (x + 32, top + 10 * i, f"A note set in the {side} column, line {i}, and so on.", 8, 0)]
    return notes


_UPPER_TWO_COLUMNS = [(x, 60 + 13 * i, t, 10, 0) for i in range(33) for x, t in ((72, LEFT), (322, RIGHT))]


@needs_pdf
@pytest.mark.parametrize("first_left, first_right", [
    (("1", "A note set in the left column, line 0, and so on."), ("2", "See the text.")),
    (("1", "A note set in the left column, line 0, and so on."), ("2", "Ibid., 12-34.")),
    (("[1]", "Writer, A. B. (1990). A title of a work cited."), ("[21]", "Anon. (2004).")),
], ids=["a short note of words beside", "a short note of numbers beside", "a numbered list, a short entry beside"])
def test_a_text_in_two_columns_whose_numbers_stand_apart_has_no_row_label(first_left, first_right):
    # The page's notes, or a numbered list, in two columns 1.5 lines under a full-width table, each number set apart
    # from its text; the right column opens with one short line. Beside the left column's first text stand two lines
    # of numbers (its own number and the right column's) and no prose, as beside a row's label as wide as prose; but a
    # row's label is its row's first cell, and this text has its number to its left. The first number is taken, as any
    # line of numbers within the gap limit; the text and the lines under it are not.
    table, last = _table(500, rows=6, cells=(300, 400, 500), caption=_CAPTION_2)
    top = last + 8 + 12
    notes = _notes_apart(top, first_left, first_right)
    assert _bottom(_UPPER_TWO_COLUMNS + table + notes).box[3] == pytest.approx(top + 9.66 + 2, abs=0.5)


@needs_pdf
def test_known_limit_a_last_row_after_a_space_with_a_number_before_a_label_as_wide_as_prose_ends_the_table():
    # Known limit, on the side of cutting short: a row's label is its row's first cell, so a last row 1.75 lines under
    # the others whose label as wide as prose has the row's number set apart to its left (a line of its own) is not
    # taken for a row. The number is taken, as any line of numbers within the gap limit, and the walk ends at the
    # label: the note under the row is not taken.
    table, last = _table(420, cells=(300, 400, 500), caption=_CAPTION_2)
    row = [(72, last + 22, "9", 8, 0), (100, last + 22, "Places where the scheme ran in both of its years", 8, 0),
           (400, last + 22, "0.31", 8, 0), (500, last + 22, "0.45", 8, 0)]
    note = [(72, last + 38, "The counts take in every case opened in the year, whether or not it was closed.", 8, 0)]
    assert _bottom(_TWO_COLUMNS + table + row + note).box[3] == pytest.approx(last + 22 + 9.66 + 2, abs=0.5)


@needs_pdf
@pytest.mark.parametrize("first_left, first_right", [
    ((None, "A note set in the left column, line 0, and so on."), ("2", "Ibid., 12-34.")),
    ((None, "Review of the Works Cited, volume and issue."), ("[21]", "Anon. (2004).")),
], ids=["notes", "a numbered list"])
def test_known_limit_notes_or_a_numbered_list_whose_numbers_stand_apart_join_the_table_when_the_first_goes_on(
        first_left, first_right):
    # Known limit: the page's notes, or a numbered list, in two columns 1.5 lines under a full-width table, each number
    # set apart from its text. The left column opens with a wide line that goes on from a note or an entry of the page
    # before (no number to its left), the right column with a numbered one-line note or entry of numbers ("2",
    # "Ibid., 12-34."; "[21]", "Anon. (2004)."). A wide first cell with two lines of numbers and no prose beside it
    # reads as a row whose label is as wide as prose, and the notes join the table.
    table, last = _table(500, rows=6, cells=(300, 400, 500), caption=_CAPTION_2)
    top = last + 8 + 12
    notes = _notes_apart(top, first_left, first_right)
    assert _bottom(_UPPER_TWO_COLUMNS + table + notes).box[3] == pytest.approx(top + 50 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_sub_heading_over_a_row_of_values_after_a_space_is_kept():
    # A second panel: its heading, a wide line in the table's type, stands 1.75 lines under the rows (beyond
    # NOTE_GAP), but it stands alone on its row and a row of values follows it.
    table, last = _table(60)
    top = last + 22
    panel = [(72, top, "Second panel: the places where the scheme ran in its first and in its second year", 8, 0)]
    for i in range(3):
        panel += [(80, top + 12 + 10 * i, f"Place {chr(70 + i)}", 8, 0)] + [
            (x, top + 12 + 10 * i, f"{i}.{k}7", 8, 0) for k, x in enumerate((250, 330, 410))]
    body = [(72, top + 70 + 13 * i, _text(60 + i), 10, 0) for i in range(30)]
    assert _bottom(table + panel + body).box[3] == pytest.approx(top + 32 + 9.66 + 2, abs=0.5)


@needs_pdf
def test_known_limit_a_sub_heading_over_rows_of_words_after_a_space_ends_the_table():
    # Known limit, on the side of cutting short: a second panel whose rows hold only words ("yes", "no"), under a
    # heading 1.75 lines under the rows, is not taken.
    table, last = _table(60)
    top = last + 22
    panel = [(72, top, "Second panel: the places where the scheme ran in its first and in its second year", 8, 0)]
    for i in range(3):
        panel += [(80, top + 12 + 10 * i, f"Place {chr(70 + i)}", 8, 0), (250, top + 12 + 10 * i, "yes", 8, 0),
                  (330, top + 12 + 10 * i, "no", 8, 0)]
    body = [(72, top + 70 + 13 * i, _text(70 + i), 10, 0) for i in range(30)]
    assert _bottom(table + panel + body).box[3] == pytest.approx(_LAST_ROW_END + 2, abs=0.5)


@needs_pdf
def test_known_limit_a_sub_heading_after_a_space_over_a_row_with_a_label_as_wide_as_prose_ends_the_table():
    # Known limit, on the side of cutting short: the row of values under a sub-heading holds no prose-wide line (a
    # sentence or a link full of digits is itself as wide as prose), so a second panel whose first row label is as
    # wide as prose, under a heading 1.75 lines under the rows, is not taken. The walk ends at the heading; the row
    # itself, its two value cells beside its label, would be kept.
    table, last = _table(60)
    top = last + 22
    panel = [(72, top, "Second panel: the places where the scheme ran in its first and in its second year", 8, 0),
             (80, top + 12, "Places where the scheme ran in both of its years and in every part of each of them", 8, 0),
             (400, top + 12, "0.17", 8, 0), (460, top + 12, "0.25", 8, 0)]
    for i in range(2):
        panel += [(80, top + 22 + 10 * i, f"Place {chr(70 + i)}", 8, 0)] + [
            (x, top + 22 + 10 * i, f"{i}.{k}7", 8, 0) for k, x in enumerate((400, 460))]
    body = [(72, top + 70 + 13 * i, _text(75 + i), 10, 0) for i in range(30)]
    assert _bottom(table + panel + body).box[3] == pytest.approx(_LAST_ROW_END + 2, abs=0.5)


@needs_pdf
@pytest.mark.parametrize("beside, ends", [
    ([(None, 480, "(percent)")], 0),
    ([(None, 300, "Men"), (None, 400, "Women"), (None, 500, "All")], 0),
    ([("2.", 72, None)], 22),
], ids=["a unit", "the column heads repeated", "its own number set apart"])
def test_known_limit_a_sub_heading_after_a_space_with_anything_else_on_its_row_ends_the_table(beside, ends):
    # Known limit, on the side of cutting short: a sub-heading stands alone on its row. A wide line 1.75 lines under the
    # rows with a short unit beside it ("(percent)"), the column heads repeated, or its own number set apart to its
    # left cannot be told from a line of a text set in two columns, whose other column's line may be short, so it ends
    # the table even over a row of values. The number set apart is taken, as any line of numbers within the gap limit
    # (`ends` is how far under the last row the walk ends: at the heading's row for it, at the last row otherwise).
    table, last = _table(420, cells=(300, 400, 500), caption=_CAPTION_2)
    top = last + 22
    heading = (100 if beside[0][0] else 72, top, "Second panel: the places where the scheme ran", 8, 0)
    panel = [heading] + [(x, top, text or number, 8, 0) for number, x, text in beside]
    for i in range(3):
        panel += [(80, top + 12 + 10 * i, f"Place {chr(70 + i)}", 8, 0)] + [
            (x, top + 12 + 10 * i, f"{i}.{k}7", 8, 0) for k, x in enumerate((300, 400, 500))]
    assert _bottom(_TWO_COLUMNS + table + panel).box[3] == pytest.approx(last + ends + 9.66 + 2, abs=0.5)


@needs_pdf
def test_known_limit_a_footnote_within_a_line_and_a_quarter_of_the_rows_joins_the_table():
    # Known limit: a page footnote in the table's type set only 1.1 lines under the last row is taken for a note.
    upper = [(72, 60 + 13 * i, _text(80 + i), 10, 0) for i in range(36)]
    table, last = _table(540, rows=10)
    top = last + 8 + 8.8
    foot = (72, top, "1 The figures come from the yearly returns of each office and are scaled to the area served", 8, 0)
    assert _bottom(upper + table + [foot]).box[3] == pytest.approx(top + 9.66 + 2, abs=0.5)


# ---- a line that names a table ends the walk, the run-on and the caption ----
def _stacked(second, gap=13):
    """Two tables stacked at the top of a page, `gap` pt between the first's last row and the second's caption."""
    first, last = _table(60, rows=6, pitch=11, caption="Table 5 Estimates of the effect of the new rule on the claims")
    then, end = _table(last + gap, rows=6, pitch=11, caption=second)
    body = [(72, end + 30 + 13 * i, _text(90 + i), 10, 0) for i in range(30)]
    return first + then + body, last


@needs_pdf
def test_a_table_stacked_under_another_with_a_label_the_form_cannot_read_ends_the_one_above():
    # "Table A.1" is not read as a caption (the label form has no point after a letter), but it names a table.
    lines, last = _stacked("Table A.1 Estimates of the effect when the largest region is left out")
    found = _found(lines)
    assert [r.label for r in found] == ["5"]
    assert found[0].parts[0].box[3] == pytest.approx(last + 9.66 + 2, abs=0.5)


@needs_pdf
def test_a_table_stacked_under_another_with_a_compound_label_ends_the_one_above():
    lines, last = _stacked("Table 5.1 Estimates of the effect when the largest region is left out")
    found = _found(lines)
    assert [r.label for r in found] == ["5"]
    assert found[0].parts[0].box[3] == pytest.approx(last + 9.66 + 2, abs=0.5)
    assert found.rejected == [(0, "Table 5.1 Estimates of the effect when the largest region is left out")]


@needs_pdf
def test_known_limit_a_table_stacked_under_another_whose_caption_opens_with_another_word_joins_it():
    # Known limit: "Appendix Table A1 ..." names no table at its start; a short line 1.5 lines under the rows is
    # taken, as any short line within the gap limit, and the second table's rows follow it.
    lines, last = _stacked("Appendix Table A1 Estimates when the largest region is left out", gap=21.66)
    [region] = _found(lines)
    assert region.parts[0].box[3] > last + 40


@needs_pdf
def test_known_limit_a_note_line_that_opens_with_a_table_label_ends_the_notes():
    # Known limit: a note wrapped so that its second line opens "Table 2 ..." ends the notes there.
    table, last = _table(60)
    notes = [(72, last + 18, "Note: The counts for the last year are taken from the same office returns as in", 8, 0),
             (72, last + 28, "Table 2 of the earlier report, and are scaled to the size of the area in the same way.", 8, 0)]
    body = [(72, last + 70 + 13 * i, _text(100 + i), 10, 0) for i in range(30)]
    assert _bottom(table + notes + body).box[3] == pytest.approx(last + 18 + 9.66 + 2, abs=0.5)


# ---- a table set in a smaller type than its caption, filling its frame (a wide table printed sideways) ----
_SMALL_COLS = (170.0, 290.0, 410.0, 530.0)
_CAPTION = "Table 1 Regression of income on age by model"


def _small_type_frame(note=True, after=(), caption=None):
    """A turned frame holding only a table set in 6 pt under an 8 pt caption, spaced in the journal's own measure:
    13.5 pt from the caption to the column heads (the top rule lies there), 12.1 pt from the heads to the first body
    line, rows 11 pt apart, a note 8.6 pt under the last row. The frame's median line is 6 pt: two lines are 12 pt."""
    caption = caption or Line(60.0, 68.0, 50.0, 300.0, _CAPTION, 8.0)
    lines = [Line(81.5, 87.5, x, x + 20.0, f"Model {k}", 6.0) for k, x in enumerate(_SMALL_COLS, start=1)]
    lines += [Line(99.6, 105.6, 50.0, 80.0, "Panel A", 6.0)]
    for k, name in enumerate(("Intercept", "Age", "Income", "Year")):
        top = 110.6 + 11.0 * k
        lines += [Line(top, top + 6.0, 56.0, 100.0, name, 6.0)]
        lines += [Line(top, top + 6.0, x, x + 25.0, "0.274***", 6.0) for x in _SMALL_COLS]
    if note:
        lines += [Line(158.2, 164.2, 50.0, 130.0, "* p < .05; ** p < .01", 6.0)]
    lines += list(after)
    return Frame(0, 1, 666.0, 439.0, tuple(sorted(lines + [caption], key=lambda l: (l.top, l.x0))), ())


def test_a_small_type_table_under_a_larger_caption_keeps_its_heads_rows_and_notes():
    # Both gaps above the body (13.5 and 12.1 pt) are wider than two 6 pt lines; they are measured in 8 pt caption type.
    [region] = find_tables([_small_type_frame()])
    [part] = region.parts
    assert (part.page, part.quarter, part.rows_seen) == (0, 1, True)
    assert part.box == pytest.approx((48.0, 58.0, 557.0, 166.2), abs=0.01)


def test_a_gap_wider_than_two_caption_lines_still_ends_a_small_type_table():
    # 17 pt under the last row is more than two lines of the caption's type (16 pt): the line there is not the table's.
    [region] = find_tables([_small_type_frame(note=False, after=[Line(166.6, 172.6, 50.0, 90.0, "Discussion", 6.0)])])
    assert region.parts[0].box[3] == pytest.approx(151.6, abs=0.01)


def test_a_caption_line_taller_than_its_type_does_not_widen_the_gap():
    # A superscript lifts the caption line's top to 56 (a 12 pt box), but its type is 8 pt: the limit stays 16 pt.
    caption = Line(56.0, 68.0, 50.0, 300.0, _CAPTION + "a", 8.0)
    frame = _small_type_frame(note=False, caption=caption, after=[Line(166.6, 172.6, 50.0, 90.0, "Discussion", 6.0)])
    [region] = find_tables([frame])
    assert region.parts[0].rows_seen is True and region.parts[0].box[3] == pytest.approx(151.6, abs=0.01)


def test_known_limit_a_short_line_within_two_caption_lines_of_a_small_type_table_joins_it():
    # Known limit: 14 pt under the last row is within two lines of the caption's type (16 pt), so a short line there
    # is taken with the table.
    [region] = find_tables([_small_type_frame(note=False, after=[Line(163.6, 169.6, 50.0, 90.0, "Discussion", 6.0)])])
    assert region.parts[0].box[3] == pytest.approx(171.6, abs=0.01)


@needs_pdf
def test_a_sideways_table_in_small_type_on_a_page_without_a_rotation_flag():
    # Every line but the running head is drawn turned a quarter (reading up the page); the page's /Rotate is 0.
    # In the upright frame a turned line drawn at (x, top) stands at top x + 0.207 * size and at x0 792 - top.
    turned = [(60, 720, _CAPTION, 8, 1)]
    turned += [(82, 792 - x, f"Model {k}", 6, 1) for k, x in enumerate((200, 320, 440, 560), start=1)]
    turned += [(100.5, 720, "Panel A", 6, 1)]
    for k, name in enumerate(("Intercept", "Age", "Income", "Year")):
        x = 112 + 11 * k
        turned += [(x, 714, name, 6, 1)] + [(x, 792 - c, "0.274***", 6, 1) for c in (200, 320, 440, 560)]
    turned += [(160, 720, "* p < .05; ** p < .01", 6, 1)]
    _, frames = read_frames(make_pdf([{"lines": [(72, 30, HEAD, 8, 0)] + turned}]))
    assert [(f.page, f.quarter) for f in frames] == [(0, 0), (0, 1)]
    [region] = find_tables(frames)
    [part] = region.parts
    assert (part.page, part.quarter, part.rows_seen) == (0, 1, True)
    assert part.box[1] == pytest.approx(59.66, abs=0.5) and part.box[3] == pytest.approx(169.24, abs=0.5)


# ---- the next page: notes close a table; running heads of facing pages ----
_WORDS = ["Text", "Copy", "Body", "Line", "Word", "Page"]
_NOTE = "Note. * p < .05; the counts are of arrests recorded by the police in each city."


def _rows(top, n, xs=(72, 300, 450)):
    return [(x, top + 14 * i, t, 9, 0) for i in range(n) for x, t in zip(xs, (f"Var{i}", f"{i}.5", f"{i}.7"))]


def _facing(table_page, next_lines, centred=False):
    """Six pages whose left-hand (even) and right-hand (odd) pages carry different running heads and put the page
    number on opposite sides, each body unlike the others; Table 1 at the foot of `table_page`, the next page's
    lines after its head. One column of prose, or two columns with a head centred over the gutter."""
    pages = []
    for n in range(6):
        odd, w = n % 2, _WORDS[n]
        if centred:
            head = [(200, 30, "A Running Title Set over the Gutter" if odd else "Journal of Tests, Volume and Issue", 8, 0),
                    (72 if odd else 500, 30, str(52 + n), 8, 0)]
            body = [(x, 52 + 14 * i, f"{w} of the {side} column runs to the gutter.", 10, 0)
                    for i in range(48) for x, side in ((72, "left"), (322, "right"))]
        else:
            head = [(72, 30, "A short running title", 8, 0), (330, 30, str(52 + n), 8, 0)] if odd else [
                (250, 30, "A. Author et al.", 8, 0), (72, 30, str(52 + n), 8, 0)]
            body = [(72, 52 + 14 * i, f"This is a {w.lower()} line of body text that runs across the page width.", 10, 0)
                    for i in range(48)]
        if n == table_page and centred:
            body = [b for b in body if not (b[0] == 72 and b[1] > 620)] + [(72, 640, "Table 1 Counts", 10, 0)] + [
                (x, 658 + 14 * i, t, 9, 0) for i in range(6) for x, t in ((72, f"Y{i}"), (180, str(i)))]
        elif n == table_page:
            body = body[:38] + [(72, 600, "Table 1 Counts", 10, 0)] + _rows(620, 9, (72, 200, 300))
        elif n == table_page + 1:
            body = [(x, top, t.replace("Text", w), size, 0) for x, top, t, size, _ in next_lines]
        pages.append({"lines": head + body})
    return pages


@needs_pdf
def test_a_table_that_ends_in_its_notes_does_not_run_on():
    # The table's note is the last thing set under it; the labels of a figure at the top of the next page
    # (short lines, not prose) are not its rows.
    page0 = ([(72, 72 + 14 * i, PROSE, 10, 0) for i in range(30)] + [(72, 600, "Table 1 Counts", 10, 0)]
             + _rows(620, 6) + [(72, 706, _NOTE, 9, 0)])
    page1 = ([(140, 60, "Exposure", 9, 0), (140, 71, "Mediator", 9, 0), (330, 66, "Outcome", 9, 0),
              (220, 90, ".24*", 9, 0), (72, 300, "Fig. 2 Path model", 9, 0)]
             + [(72, 330 + 14 * i, PROSE, 10, 0) for i in range(10)])
    [region] = _found([{"lines": page0}, {"lines": page1}])
    assert [p.box for p in region.parts] == [pytest.approx((70.0, 600.07, 464.51, 718.86), abs=0.5)]


def test_a_footnote_letter_after_a_wide_row_closes_the_table():
    # A wide sub-heading row in the table's 8 pt is kept as a row, so the footnote letter line right under it is a
    # note: the table has ended at the foot of the page, and the short lines at the top of the next page are not
    # its rows.
    body = [Line(60.0 + 14 * i, 70.0 + 14 * i, 72.0, 430.0, PROSE, 10.0) for i in range(30)]
    table = [Line(600.0, 610.0, 72.0, 250.0, "Table 1 Counts by group", 10.0)]
    for k, label in enumerate(("Age", "Sex", "Year")):
        top = 620.0 + 12 * k
        table += [Line(top, top + 8, 72.0, 110.0, label, 8.0), Line(top, top + 8, 300.0, 320.0, f"0.{k}2", 8.0)]
    table += [Line(656.0, 664.0, 72.0, 400.0, "Weighted by the design of the sample and adjusted for age", 8.0),
              Line(668.0, 676.0, 72.0, 400.0, "a Small counts are shown as a range under the release rules", 8.0)]
    page1 = [Line(40.0, 48.0, 72.0, 100.0, "Sex", 8.0), Line(40.0, 48.0, 300.0, 315.0, "0.4", 8.0),
             Line(52.0, 60.0, 72.0, 100.0, "Year", 8.0), Line(52.0, 60.0, 300.0, 315.0, "0.5", 8.0)]
    page1 += [Line(80.0 + 14 * i, 90.0 + 14 * i, 72.0, 430.0, PROSE, 10.0) for i in range(30)]
    frames = [Frame(0, 0, 612.0, 792.0, tuple(body + table), ()), Frame(1, 0, 612.0, 792.0, tuple(page1), ())]
    [region] = find_tables(frames)
    assert [(p.page, p.box) for p in region.parts] == [(0, (70.0, 598.0, 402.0, 678.0))]


@needs_pdf
def test_a_row_heading_that_opens_with_a_note_mark_does_not_close_the_table():
    # "# of earlier stays" stands alone on its row and opens with a note mark, so the walk reads on as notes; the
    # rows after it stand beside their values, so they were rows and the table has not ended: it runs on.
    upper = [(72, 60 + 13 * i, _text(110 + i), 10, 0) for i in range(30)]
    table = [(72, 470, "Table 1 Earlier stays of the two groups", 9, 0), (300, 484, "Treated", 8, 0),
             (400, 484, "Control", 8, 0)]
    labels = ["Age at the first stay", "Any earlier stay", "# of earlier stays", "None", "One", "Two or three",
              "Four or more"] + [f"Any record of kind {k}" for k in range(17)]
    for i, label in enumerate(labels):
        top = 498 + 11 * i
        table.append((80 if label in ("None", "One", "Two or three", "Four or more") else 72, top, label, 8, 0))
        if not label.startswith("#"):
            table += [(300, top, f"0.{10 + i}", 8, 0), (400, top, f"0.{40 + i}", 8, 0)]
    page1 = [(72, 40 + 11 * j, f"Any record of kind {17 + j}", 8, 0) for j in range(6)]
    page1 += [(x, 40 + 11 * j, f"0.{60 + j}", 8, 0) for j in range(6) for x in (300, 400)]
    page1 += [(72, 150 + 13 * i, _text(140 + i), 10, 0) for i in range(40)]
    [region] = _found([{"lines": upper + table}, {"lines": page1}])
    assert [p.page for p in region.parts] == [0, 1]
    assert region.parts[1].box[3] == pytest.approx(40 + 55 + 9.66 + 2, abs=0.5)


def test_running_heads_of_facing_pages_are_dropped():
    # Left- and right-hand pages carry different heads and page numbers, each on half of the pages and none on
    # the title page; a cell standing at the same place on two right-hand pages is not a running line.
    def body(n):
        return f"Body text of page {'abcdefg'[n]}, unlike any other page."

    def frame(n):
        odd = n % 2
        lines = [Line(60, 70, 72, 400, body(n))]
        if n:
            lines += [Line(30, 38, 72 if odd else 300, 140 if odd else 388, "A short running title" if odd else "A. Author"),
                      Line(30, 38, 330 if odd else 72, 339 if odd else 81, str(52 + n))]
        if n in (1, 3):
            lines.append(Line(80, 89, 200, 215, f"0.{n}2"))
        return Frame(n, 0, 612, 792, tuple(sorted(lines, key=lambda l: (l.top, l.x0))), ())
    kept = drop_running([frame(n) for n in range(7)])
    assert [[l.text for l in f.lines] for f in kept] == [[body(0)], [body(1), "0.12"], [body(2)], [body(3), "0.32"],
                                                         [body(4)], [body(5)], [body(6)]]


def test_only_the_head_and_foot_margins_hold_running_lines_of_facing_pages():
    # Ten pages; on three of the five right-hand pages a cell stands at the same place in the middle of the page,
    # and a line stands at the same place in the foot margin: the cell is a table's (a table carried over pages),
    # the foot line is a running foot.
    def frame(n):
        lines = [Line(60, 70, 72, 400, f"Body text of page {'abcdefghij'[n]}, unlike any other page.")]
        if n in (3, 5, 7):
            lines += [Line(400, 408, 300, 320, f"{n}.25"), Line(740, 748, 72, 200, "A running foot of the page")]
        return Frame(n, 0, 612, 792, tuple(lines), ())
    kept = drop_running([frame(n) for n in range(10)])
    assert [[l.text for l in f.lines][1:] for f in kept if f.page in (3, 5, 7)] == [["3.25"], ["5.25"], ["7.25"]]


def test_a_caption_is_never_a_running_line():
    # "Table 1 (continued)" at the same place in the head margin of every page but the first, and a caption set
    # as a label line on three of the five left-hand pages: both are kept; the running head on every page goes.
    def frame(n):
        lines = [Line(30, 38, 250, 330, "A running head"), Line(100, 110, 72, 400, f"Body text of page {'abcdefghij'[n]}.")]
        if n:
            lines.append(Line(44, 54, 72, 170, "Table 1 (continued)"))
        if n in (2, 4, 6):
            lines.append(Line(56, 66, 72, 110, f"Table {n + 1}"))
        return Frame(n, 0, 612, 792, tuple(sorted(lines, key=lambda l: (l.top, l.x0))), ())
    kept = drop_running([frame(n) for n in range(10)])
    assert [l.text for l in kept[4].lines] == ["Table 1 (continued)", "Table 5", "Body text of page e."]


@needs_pdf
def test_label_line_captions_at_the_same_place_on_facing_pages_are_found():
    # Ten pages with the running heads of facing pages; on three of the five left-hand pages a table at the top,
    # its caption set as a label line ("Table 2") over a title line, at the same place on each.
    pages = []
    for n in range(10):
        head = [(72, 30, "A. Author et al.", 8, 0), (500, 30, str(100 + n), 8, 0)] if n % 2 == 0 else [
            (300, 30, "A short title of the paper", 8, 0), (72, 30, str(100 + n), 8, 0)]
        if n in (2, 4, 6):
            k = n // 2
            lines = [(72, 44, f"Table {k}", 9, 0), (72, 55, f"Counts for the {['', 'first', 'second', 'third'][k]} "
                                                          "group of places", 9, 0)]
            lines += [(x, 74, h, 8, 0) for x, h in zip((250, 330, 410), ("Year 1", "Year 2", "Year 3"))]
            for i in range(6):
                lines += [(72, 88 + 10 * i, f"Place {chr(65 + i)}{n}", 8, 0)] + [
                    (x, 88 + 10 * i, f"{n}.{i}{j}", 8, 0) for j, x in enumerate((250, 330, 410))]
            lines += [(72, 170 + 13 * i, _text(200 + 50 * n + i), 10, 0) for i in range(40)]
        else:
            lines = [(72, 60 + 13 * i, _text(200 + 50 * n + i), 10, 0) for i in range(50)]
        pages.append({"lines": head + lines})
    found = _found(pages)
    assert [(r.label, [p.page for p in r.parts]) for r in found] == [("1", [2]), ("2", [4]), ("3", [6])]
    assert found[1].caption == "Table 2 Counts for the second group of places"


@needs_pdf
def test_a_table_carried_over_pages_of_both_sides_keeps_its_value_columns():
    # A long table over pages 5 to 9 of ten: its values stand at the same places on three right-hand pages, outside
    # the head and foot margins, so they are not running lines.
    pages = []
    for n in range(10):
        head = [(72, 30, "A. Author et al.", 8, 0), (500, 30, str(100 + n), 8, 0)] if n % 2 == 0 else [
            (300, 30, "A short title of the paper", 8, 0), (72, 30, str(100 + n), 8, 0)]
        if n >= 5:
            lines = [(72, 60, "Table 1 Results of the models" if n == 5 else "Table 1 (continued)", 9, 0)]
            for i in range(60):
                lines += [(72, 80 + 11 * i, f"{_TREES[(n * 3 + i * 5) % 26]} {_TREES[(n + i) % 26]}", 8, 0),
                          (300, 80 + 11 * i, f"{(i * 7 + n) % 9}.{(i + n) % 10}{n}", 8, 0),
                          (380, 80 + 11 * i, f"({(i + n) % 3}.{i % 10}{n})", 8, 0)]
        else:
            lines = [(72, 60 + 13 * i, _text(300 + 50 * n + i), 10, 0) for i in range(50)]
        pages.append({"lines": head + lines})
    [region] = _found(pages)
    assert [p.page for p in region.parts] == [5, 6, 7, 8, 9]
    assert all(p.box[2] > 400 and p.box[3] == pytest.approx(80 + 11 * 59 + 9.66 + 2, abs=0.5) for p in region.parts)


@needs_pdf
def test_a_figure_under_facing_running_heads_is_no_run_on():
    # The next page's head and page number (each on half the pages) and the caption of a figure that holds no
    # text are not rows of the table.
    figure = [(72, 472, "Fig. 2 Path model of the two outcomes", 9, 0)] + [
        (72, 497 + 12 * i, "This is a long line of body text that runs across the page width.", 10, 0) for i in range(8)]
    [region] = _found(_facing(2, figure))
    assert [(p.page, p.box) for p in region.parts] == [(2, pytest.approx((70.0, 600.07, 314.51, 744.86), abs=0.5))]


@needs_pdf
def test_a_real_run_on_under_facing_running_heads_starts_at_its_first_row():
    # Rows carried on at the top of the left column, under a head centred over the gutter: still a part,
    # without the head and the page number.
    rows = [(72, 50, "Sex", 9, 0), (180, 50, "4", 9, 0), (72, 64, "Year", 9, 0), (180, 64, "5", 9, 0)]
    after = ([(72, 90 + 14 * i, "Text of the left column runs to the gutter.", 10, 0) for i in range(40)]
             + [(322, 52 + 14 * i, "Text of the right column runs to the gutter.", 10, 0) for i in range(46)])
    [region] = _found(_facing(2, rows + after, centred=True))
    assert [(p.page, p.box) for p in region.parts] == [(2, pytest.approx((70.0, 640.07, 187.0, 740.86), abs=0.5)),
                                                       (3, pytest.approx((70.0, 49.86, 187.0, 76.86), abs=0.5))]


@needs_pdf
def test_a_repeated_caption_after_notes_still_adds_a_part():
    page0 = ([(72, 72 + 14 * i, PROSE, 10, 0) for i in range(30)] + [(72, 600, "Table 1 Counts", 10, 0)]
             + _rows(620, 6) + [(72, 706, _NOTE, 9, 0)])
    page1 = [(72, 40, "Table 1 (continued)", 10, 0)] + _rows(58, 3) + [(72, 120 + 14 * i, PROSE, 10, 0) for i in range(10)]
    [region] = _found([{"lines": page0}, {"lines": page1}])
    assert [p.box for p in region.parts] == [pytest.approx((70.0, 600.07, 464.51, 718.86), abs=0.5),
                                             pytest.approx((70.0, 40.07, 464.51, 98.86), abs=0.5)]


# ---- a label run on into a compound number ----
_CITED = "Table S7.4). As in the older cohort, the younger cohort shows the same rise in the rate of the outcome"


@pytest.mark.parametrize("text", [
    _CITED, "Table 2.1 shows the results of the model", "Table 3.2 Results by wave", "Table C.1 Robustness checks",
    "Table 3-2 Results by wave", "Table 1–3 show the results"])
def test_a_label_run_on_into_a_compound_number_is_not_a_caption(text):
    assert caption_of(L(text)) is None


@pytest.mark.parametrize("text, label", [
    ("Table S3. Supplementary results", "S3"), ("Table 2.Results by wave", "2"),
    ("Table 1. 2010 census counts", "1"), ("Table 4 1990-2000 rates", "4"), ("Table 2–continued", "2")])
def test_a_point_or_dash_after_a_label_without_a_digit_still_leaves_a_caption(text, label):
    assert caption_of(L(text)).label == label


@needs_pdf
def test_a_cited_compound_label_at_a_line_start_is_no_table():
    # A citation of supplementary tables wraps so that a body line starts "Table S7.4)."; a logo set as the
    # digits "1 3" sits below it, where the walk would take it for a row.
    lines = [(72, 100 + 12 * i, PROSE, 10, 0) for i in range(3)] + [
        (72, 136, "and the cohorts differ in their levels (Figure S7.1, Table S7.3,", 10, 0),
        (72, 148, _CITED, 10, 0), (72, 175, "1 3", 15, 0)]
    found = _found(lines)
    assert list(found) == [] and found.rejected == [(0, _CITED)]


@needs_pdf
def test_a_compound_numbered_caption_is_listed_not_located():
    lines = [(72, 100, "Table 3.2 Results by wave", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0)]
    found = _found(lines)
    assert list(found) == [] and found.rejected == [(0, "Table 3.2 Results by wave")]


# ---- a caption on several lines ----
def _frame(*lines):
    return Frame(0, 0, 612.0, 792.0, tuple(sorted(lines, key=lambda l: (l.top, l.x0))), ())


CAP = Line(100.0, 110.0, 72.0, 400.0, "Table 2 Counts by year")


def test_a_caption_on_two_lines_is_read_whole():
    cap = Line(100.0, 110.0, 72.0, 540.0, "Table 2 Effect of the schooling of mothers and aunts on the schooling of")
    more = Line(112.0, 122.0, 72.2, 300.0, "girls born between 1901 and 1925")
    head = Line(131.0, 140.0, 72.0, 110.0, "Variable")
    assert caption_text(_frame(cap, more, head), cap) == (
        "Table 2 Effect of the schooling of mothers and aunts on the schooling of girls born between 1901 and 1925")


def test_a_caption_in_the_margin_is_read_whole_between_the_cells_beside_it():
    cap = [Line(59.7, 68.1, 51.0, 148.3, "Table 4 Linear model of sen-"),
           Line(69.6, 77.6, 51.0, 146.3, "tence length for theft")]
    cells = [Line(62.5 + 11.2 * i, 70.5 + 11.2 * i, 167.0, 380.0, f"Court {i} 0.214 0.358 1.120") for i in range(4)]
    assert caption_text(_frame(*cap, *cells), cap[0]) == "Table 4 Linear model of sen-tence length for theft"


def test_a_caption_line_made_taller_by_a_raised_mark_keeps_its_next_line():
    # A note mark set small and raised lifts the first line's box to 11 pt; both lines are set in 8 pt type.
    cap = Line(97.0, 108.0, 72.0, 400.0, "Table 2 Counts of arrests by city and by year of the surveya", 8.0)
    more = Line(109.6, 117.6, 72.0, 300.0, "for the cities in the sample", 8.0)
    assert caption_text(_frame(cap, more), cap) == (
        "Table 2 Counts of arrests by city and by year of the surveya for the cities in the sample")


@pytest.mark.parametrize("below", [
    Line(113.2, 121.2, 72.0, 120.0, "wave"),                    # a column head 0.4 of its height below
    Line(111.5, 123.5, 72.0, 300.0, "A HEADING SET LARGER"),    # larger than the caption
    Line(111.5, 118.5, 72.0, 300.0, "a much smaller line"),     # under three quarters of its size
    Line(111.5, 120.5, 72.0, 300.0, "Age 0.12 0.34 0.56"),      # a row of numbers
    Line(111.5, 121.5, 72.0, 300.0, "Table 3 Rates"),           # the next caption
    Line(111.5, 121.5, 72.0, 300.0, "Table A.1 Rates"),         # a caption whose label the form cannot read
    Line(111.5, 121.5, 80.0, 300.0, "an indented line"),        # another left edge
])
def test_a_caption_does_not_take_a_line_that_is_not_its_own(below):
    assert caption_text(_frame(CAP, below), CAP) == "Table 2 Counts by year"


@pytest.mark.parametrize("tail", ["n = 1,234,567", "2011)."])
def test_a_caption_line_with_a_number_or_two_is_still_the_caption(tail):
    more = Line(111.5, 121.5, 72.0, 140.0, tail)
    assert caption_text(_frame(CAP, more), CAP) == "Table 2 Counts by year " + tail


def test_a_caption_ends_at_the_first_line_of_its_edge_that_is_not_its_own():
    more = Line(112.0, 122.0, 72.0, 300.0, "and region")
    head = Line(126.0, 134.0, 72.0, 120.0, "Variable")
    late = Line(135.0, 145.0, 72.0, 300.0, "set close below the head")
    assert caption_text(_frame(CAP, more, head, late), CAP) == "Table 2 Counts by year and region"


@pytest.mark.parametrize("a, b, joined", [
    ("effects of pre-", "1990 rules", "effects of pre-1990 rules"),           # a hyphen before a digit
    ("schooling of great-", "grandmothers", "schooling of great-grandmothers"),  # a compound broken at its hyphen
    ("Linear model of sen-", "tence length", "Linear model of sen-tence length"),  # a word broken at the line end
    ("Linear model of sen\u00ad", "tence", "Linear model of sentence"),           # a soft hyphen only marks a break
    ("a range -", "of values", "a range - of values"),                       # a dash set off by a space
    ("by mother’s", "schooling", "by mother’s schooling"),
    ("Who took part,", "n = 1,184,950", "Who took part, n = 1,184,950"),
])
def test_two_lines_of_a_caption_are_joined(a, b, joined):
    assert _join(a, b) == joined


def test_known_limit_a_word_broken_at_the_line_end_keeps_its_hyphen():
    # Known limit: a word broken at the line end cannot be told from a compound broken at its own hyphen, so the
    # hyphen stays in both; the stored caption shows the break as the page does.
    assert _join("incar-", "ceration") == "incar-ceration"


@needs_pdf
def test_the_stored_caption_holds_every_line_of_the_caption():
    lines = ([(72, 100, "Table 2 Effect of the schooling of mothers and aunts on the schooling of", 10, 0),
              (72, 112, "girls born between 1901 and 1925", 10, 0)]
             + [(x, 134 + 12 * i, t, 9, 0) for i in range(3) for x, t in ((72, "Year"), (200, "12"))])
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.caption == ("Table 2 Effect of the schooling of mothers and aunts on the schooling of girls born "
                              "between 1901 and 1925")


@needs_pdf
def test_a_margin_caption_is_stored_whole():
    cells = [(200, 203 + 11 * i, f"Court {i}   0.214   0.358   1.120", 8, 0) for i in range(5)]
    lines = [(51, 200, "Table 4 Linear model of sen-", 8, 0), (51, 209.5, "tence length for theft", 8, 0)]
    [region] = find_tables(read_frames(make_pdf([{"lines": lines + cells}]))[1])
    assert region.caption == "Table 4 Linear model of sen-tence length for theft"

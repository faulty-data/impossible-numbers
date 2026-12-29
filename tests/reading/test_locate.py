# tests/reading/test_locate.py
import pytest
from table_check.reading.locate import Part, caption_of, columns, drop_running, find_tables
from table_check.reading.paper import Line, read_frames
from tests.reading.pdfmaker import HEAD, PROSE, make_pdf, sample_paper, two_column_page
from tests.reading.test_paper import needs_pdf
def L(text):
    return Line(10.0, 20.0, 72.0, 300.0, text)
@pytest.mark.parametrize("text, label, continued", [
    ("Table 1 Regression of arrests on age", "1", False),
    ("Table 1. Descriptive statistics", "1", False),
    ("TABLE 2", "2", False),
    ("Table 2 (continued)", "2", True),
    ("Table 2 Continued", "2", True),
    ("Table 3 cont.", "3", True),
    ("Table A1 Robustness checks", "A1", False),
    ("Table IV Results", "IV", False),
    ("Table 10: Counts", "10", False),
    ("Table 1a Models", "1a", False),
])
def test_captions(text, label, continued):
    c = caption_of(L(text))
    assert (c.label, c.continued) == (label, continued)
@pytest.mark.parametrize("text", ["Table 1 shows that age matters.", "Tables 1 and 2 show", "As Table 1 shows, age matters.",
                                  "Table", "Table 12345 Too long", "Tablet 1"])
def test_not_captions(text):
    assert caption_of(L(text)) is None
def _boxes(regions):
    return [(r.label, r.caption, [(p.page, p.quarter) for p in r.parts]) for r in regions]
@needs_pdf
def test_tables_found_in_a_made_paper():
    _, frames = read_frames(sample_paper())
    regions = find_tables(frames)
    assert _boxes(regions) == [("1", "Table 1 Regression of arrests on age", [(0, 0)]),
                               ("2", "Table 2 Descriptive statistics", [(0, 0), (1, 0)]),
                               ("3", "Table 3 Turned model", [(2, 3), (3, 0)])]
    want = [[(70.0, 100.07, 238.52, 147.86)], [(70.0, 300.07, 224.51, 722.86), (70.0, 39.86, 219.51, 67.86)],
            [(70.0, 200.07, 234.01, 247.86), (70.0, 60.07, 219.51, 92.86)]]
    for r, boxes in zip(regions, want):
        assert [p.box for p in r.parts] == [pytest.approx(b, abs=0.5) for b in boxes]
@needs_pdf
def test_a_table_that_ends_above_the_bottom_does_not_run_on():
    data = make_pdf([
        {"lines": [(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0)]},
        {"lines": [(72, 40, "Sex", 9, 0), (200, 40, "4", 9, 0), (72, 55, "Year", 9, 0), (200, 55, "2001", 9, 0)]},
    ])
    regions = find_tables(read_frames(data)[1])
    assert _boxes(regions) == [("1", "Table 1 Counts", [(0, 0)])]
@needs_pdf
def test_run_on_stops_at_prose_and_needs_two_rows():
    one_row = make_pdf([
        {"lines": [(72, 600, "Table 1 Counts", 10, 0), (72, 700, "Age", 9, 0), (200, 700, "12", 9, 0)]},
        {"lines": [(72, 40, "Sex", 9, 0), (200, 40, "4", 9, 0), (72, 60, PROSE, 10, 0), (72, 80, "Year 2001", 9, 0)]},
    ])
    assert _boxes(find_tables(read_frames(one_row)[1])) == [("1", "Table 1 Counts", [(0, 0)])]
@needs_pdf
def test_only_the_first_caption_of_a_label_on_a_page():
    data = make_pdf([{"lines": [(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age 12", 9, 0),
                                (72, 300, "Table 1 Counts", 10, 0), (72, 320, "Sex 4", 9, 0)]}])
    regions = find_tables(read_frames(data)[1])
    assert len(regions) == 1 and len(regions[0].parts) == 1
    assert isinstance(regions[0].parts[0], Part)
@needs_pdf
def test_two_columns_keep_a_table_to_its_own_column():
    _, frames = read_frames(two_column_page())
    assert columns(frames[0]) == [pytest.approx((72.0, 292.32), abs=0.5), pytest.approx((292.32, 512.64), abs=0.5)]
    [region] = find_tables(frames)
    assert region.caption == "Table 1 Counts by year"
    assert region.parts[0].box == pytest.approx((70.0, 150.07, 192.01, 208.86), abs=0.5)
@needs_pdf
def test_a_table_ends_at_prose_or_a_gap_and_keeps_its_notes():
    data = make_pdf([{"lines": [
        (72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0),
        (72, 135, "Note. * p < .05; the counts are of arrests recorded by the police in each city.", 9, 0),
        (72, 148, "They include every arrest in the year of the survey and in the year before it.", 9, 0),
        (72, 190, PROSE, 10, 0),
        (72, 400, "Table 2 Rates", 10, 0), (72, 420, "Age", 9, 0), (200, 420, "0.4", 9, 0),
        (72, 433, PROSE, 10, 0)]}])
    t1, t2 = find_tables(read_frames(data)[1])
    assert t1.parts[0].box[3] == pytest.approx(160.86, abs=0.5)     # the notes are in, the prose after the gap is not
    assert t2.parts[0].box[3] == pytest.approx(432.86, abs=0.5)      # prose right after a row ends the table
@needs_pdf
def test_running_heads_are_dropped():
    _, frames = read_frames(sample_paper())
    kept = drop_running(frames)
    assert all(l.text != HEAD for f in kept for l in f.lines)
    assert any(l.text == HEAD for f in frames for l in f.lines)


# ---- fix round 1 ----
from tests.reading.pdfmaker import LEFT, RIGHT


def _two_cols(left_top, right_top, left_n=6, right_n=6):
    return ([(72, left_top + 14 * i, LEFT, 10, 0) for i in range(left_n)]
            + [(322, right_top + 14 * i, RIGHT, 10, 0) for i in range(right_n)])


@needs_pdf
def test_a_right_column_run_on_follows_its_column():
    page0 = ([(72, 72 + 14 * i, LEFT, 10, 0) for i in range(6)] + [(322, 72 + 14 * i, RIGHT, 10, 0) for i in range(6)]
             + [(322, 600, "Table 1 Counts", 10, 0)]
             + [(x, 618 + 14 * i, t, 9, 0) for i in range(5) for x, t in ((322, f"Y{i}"), (430, str(i)))])
    page1 = ([(322, 40, "Sex", 9, 0), (430, 40, "4", 9, 0), (322, 55, "Year", 9, 0), (430, 55, "5", 9, 0)]
             + _two_cols(80, 80))
    [region] = find_tables(read_frames(make_pdf([{"lines": page0}, {"lines": page1}]))[1])
    assert [(p.page, p.quarter) for p in region.parts] == [(0, 0), (1, 0)]
    assert region.parts[1].box[0] == pytest.approx(320.0, abs=0.5)
    assert region.parts[1].box[3] == pytest.approx(67.87, abs=0.5)


@needs_pdf
def test_a_full_width_caption_ends_before_a_two_column_body():
    lines = ([(72, 100, "Table 1 Counts by year and region for the full survey sample used here", 10, 0)]
             + [(x, 120 + 14 * i, t, 9, 0) for i in range(3) for x, t in ((72, "Year"), (300, "N"), (450, "Rate"))]
             + _two_cols(170, 170))
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].box[3] == pytest.approx(160.87, abs=0.5)


@needs_pdf
def test_a_four_line_caption_keeps_its_rows():
    w = "and the second line of the title runs across most of the column width here"
    lines = ([(72, 100, "Table 1. Title", 10, 0)] + [(72, 112 + 12 * i, w, 10, 0) for i in range(3)]
             + [(x, 160 + 12 * i, t, 9, 0) for i in range(3) for x, t in ((72, "Year"), (200, "12"))])
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].box[3] == pytest.approx(196.87, abs=0.5) and region.parts[0].rows_seen is True


@needs_pdf
def test_a_caption_followed_by_a_paragraph_after_a_gap_has_no_rows():
    lines = [(72, 100, "Table 1 Counts", 10, 0)] + [(72, 130 + 12 * i, PROSE, 10, 0) for i in range(4)]
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].box[3] == pytest.approx(114.07, abs=0.5) and region.parts[0].rows_seen is False


@needs_pdf
def test_pre_row_lines_stop_after_eight():
    lines = [(72, 100, "Table 1 Counts", 10, 0)] + [(72, 112 + 12 * i, PROSE, 10, 0) for i in range(12)]
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].box[3] == pytest.approx(112 + 12 * 8 + 0.07 + 2, abs=0.5)
    assert region.parts[0].rows_seen is False


@needs_pdf
def test_a_long_title_without_a_separator_is_found_on_one_column_and_in_a_right_column():
    one = [(72, 60 + 14 * i, PROSE, 10, 0) for i in range(4)]
    rows = lambda x: [(xx, 168 + 14 * i, t, 9, 0) for i in range(3) for xx, t in ((x, "Year"), (x + 128, "12"))]
    long = "Table 2 Descriptive statistics of the analytic sample by treatment arm and wave"
    [region] = find_tables(read_frames(make_pdf([{"lines": one + [(72, 150, long, 10, 0)] + rows(72)}]))[1])
    assert region.label == "2" and region.parts[0].rows_seen is True
    cols = ([(72, 72 + 14 * i, LEFT, 10, 0) for i in range(14)] + [(322, 72 + 14 * i, RIGHT, 10, 0) for i in range(5)]
            + [(322, 150, "Table 1 Descriptive statistics of the sample by group", 10, 0)]
            + [(x, 168 + 14 * i, t, 9, 0) for i in range(3) for x, t in ((322, "2001"), (430, "12"))])
    [region] = find_tables(read_frames(make_pdf([{"lines": cols}]))[1])
    assert region.label == "1" and region.parts[0].box[0] == pytest.approx(320.0, abs=0.5)


@needs_pdf
def test_notes_end_at_a_line_taller_than_the_notes():
    lines = [(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0),
             (72, 135, "Note. * p < .05; the counts are of arrests recorded by the police in each city.", 9, 0),
             (72, 149, PROSE, 10, 0)]
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].box[3] == pytest.approx(147.87, abs=0.5)


@needs_pdf
def test_a_body_line_starting_with_a_letter_after_prose_is_not_a_note():
    body = "a body line of text that is long enough to count as prose across the page width."
    lines = [(72, 100, "Table 1 Counts", 10, 0), (72, 114, body, 10, 0), (72, 130, "Age", 9, 0), (200, 130, "12", 9, 0),
             (72, 144, "Sex", 9, 0), (200, 144, "4", 9, 0), (72, 160, PROSE, 10, 0)]
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].box[3] == pytest.approx(156.87, abs=0.5)


@needs_pdf
def test_a_note_letter_line_right_after_a_row_is_a_note():
    lines = [(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0),
             (72, 134, "a Standard errors in parentheses and the model is estimated by ordinary least squares.", 9, 0),
             (72, 146, "They include every arrest in the year of the survey and in the year before it.", 9, 0),
             (72, 190, PROSE, 10, 0)]
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].box[3] == pytest.approx(158.87, abs=0.5)


@needs_pdf
def test_a_right_column_caption_is_found_and_kept_to_its_column():
    lines = ([(72, 72 + 14 * i, LEFT, 10, 0) for i in range(14)] + [(322, 72 + 14 * i, RIGHT, 10, 0) for i in range(5)]
             + [(322, 150, "Table 1 Counts by year", 10, 0)]
             + [(x, 168 + 14 * i, t, 9, 0) for i in range(3) for x, t in ((322, "2001"), (430, "12"))]
             + [(322, 214 + 14 * i, RIGHT, 10, 0) for i in range(4)])
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    box = region.parts[0].box
    assert box[0] == pytest.approx(320.0, abs=0.5) and box[3] == pytest.approx(208.87, abs=0.5) and box[2] < 450


@needs_pdf
def test_fewer_than_three_pages_drop_nothing():
    data = make_pdf([{"lines": [(72, 20, HEAD, 8, 0), (72, 72, PROSE, 10, 0)]},
                     {"lines": [(72, 20, HEAD, 8, 0), (72, 90, PROSE, 10, 0)]}])
    frames = read_frames(data)[1]
    assert [f.lines for f in drop_running(frames)] == [f.lines for f in frames]


@needs_pdf
def test_a_one_column_page_has_one_column():
    assert len(columns(read_frames(sample_paper())[1][0])) == 1


def test_a_sentence_without_a_separator_is_not_a_caption():
    for text in ["Table 2 (panel B) reports the results of the model.", "Table 2, panel B, reports it", "Table 2; see text",
                 "Table 2 ) odd", "Table 2 reports the results"]:
        assert caption_of(L(text)) is None
    assert caption_of(L("Table 2. Panel B")) is not None


@needs_pdf
def test_rejected_caption_shaped_lines_are_listed():
    text = "Table 2 (panel B) reports the results of the model in the full sample of the survey."
    found = find_tables(read_frames(make_pdf([{"lines": [(72, 100, text, 10, 0), (72, 130, "Table 1 Counts", 10, 0),
                                                        (72, 150, "Age", 9, 0), (200, 150, "12", 9, 0)]}]))[1])
    assert [r.label for r in found] == ["1"]
    assert found.rejected == [(0, text)]


@needs_pdf
def test_merged_numeric_rows_in_a_smaller_font_are_rows():
    nums = " ".join(str(n) for n in range(12, 36))
    lines = [(72, 100, "Table 1 Counts", 10, 0)] + [(72, 112 + 12 * i, f"Age {nums}", 9, 0) for i in range(3)]
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].rows_seen is True
    assert region.parts[0].box[3] == pytest.approx(112 + 24 + 0.07 + 10.8 + 2, abs=0.6)


@needs_pdf
def test_a_note_line_with_numbers_still_starts_the_notes():
    notes = ["Note. N = 1,234 in 2001, 2002 and 2003 waves; * p < .05 in each of the city samples.",
             "They include every arrest in the year of the survey and in the year before it.",
             "Standard errors are clustered by city in all of the models that are reported."]
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0)]
             + [(72, 134 + 12 * i, n, 9, 0) for i, n in enumerate(notes)] + [(72, 134 + 36 + 30, PROSE, 10, 0)])
    [region] = find_tables(read_frames(make_pdf([{"lines": lines}]))[1])
    assert region.parts[0].box[3] == pytest.approx(170.87, abs=0.5)


# ---- fix round 5: every reviewer probe case is a regression test ----
def _found(lines_or_pages):
    pages = lines_or_pages if isinstance(lines_or_pages[0], dict) else [{"lines": lines_or_pages}]
    return find_tables(read_frames(make_pdf(pages))[1])


def _bottom(lines):
    [region] = _found(lines)
    [part] = region.parts
    return part


@needs_pdf
def test_probe_a_right_column_table_between_prose():
    left = [(72, 72 + 14 * i, LEFT, 10, 0) for i in range(5)] + [(72, 214 + 14 * i, LEFT, 10, 0) for i in range(8)]
    right_top = [(322, 72 + 14 * i, RIGHT, 10, 0) for i in range(3)]
    table = [(322, 150, "Table 1 Counts by year", 10, 0), (322, 168, "Year", 9, 0), (430, 168, "N", 9, 0),
             (322, 182, "2001", 9, 0), (430, 182, "12", 9, 0), (322, 196, "2002", 9, 0), (430, 196, "15", 9, 0)]
    after = [(322, 214 + 14 * i, RIGHT, 10, 0) for i in range(6)]
    assert _bottom(left + right_top + table + after).box == pytest.approx((320.0, 150.07, 442.01, 208.86), abs=0.5)


@needs_pdf
def test_probe_b_full_width_table_on_a_two_column_page():
    body = ([(x, 72 + 14 * i, t, 10, 0) for i in range(5) for x, t in ((72, LEFT), (322, RIGHT))]
            + [(x, 250 + 14 * i, t, 10, 0) for i in range(12) for x, t in ((72, LEFT), (322, RIGHT))])
    tab = ([(72, 150, "Table 1 Counts by year across both columns of the page here", 10, 0)]
           + [(x, 168 + 14 * i, t, 9, 0) for i in range(3) for x, t in ((72, "Year"), (300, "12"), (450, "12"))])
    assert _bottom(body + tab).box == pytest.approx((70.0, 150.07, 462.01, 208.86), abs=0.5)


@needs_pdf
def test_probe_c_caption_then_prose_only():
    part = _bottom([(72, 100, "Table 1 Counts", 10, 0)] + [(72, 120 + 13 * i, PROSE, 10, 0) for i in range(10)])
    assert part.box[3] == pytest.approx(114.07, abs=0.5) and part.rows_seen is False


@needs_pdf
def test_probe_e_wide_numeric_rows_then_prose():
    nums = " ".join(str(n) for n in range(12, 36))
    rows = [(72, 120 + 12 * i, f"Age {nums}", 9, 0) for i in range(3)]
    part = _bottom([(72, 100, "Table 1 Counts", 10, 0)] + rows + [(72, 164 + 13 * i, PROSE, 10, 0) for i in range(6)])
    assert part.box[3] == pytest.approx(156.86, abs=0.5) and part.rows_seen is True


@needs_pdf
def test_probe_f_a_sentence_shaped_like_a_caption_is_no_table():
    text = "Table 2 (panel B) reports the results of the model"
    found = _found([(72, 100, text, 10, 0)] + [(72, 115 + 13 * i, PROSE, 10, 0) for i in range(5)])
    assert list(found) == [] and found.rejected == [(0, text)]


@needs_pdf
def test_probe_g_rows_then_prose_after_a_typical_gap():
    rows = [(x, 120 + 12 * i, t, 9, 0) for i in range(4) for x, t in ((72, "Age"), (200, "1.2"))]
    part = _bottom([(72, 100, "Table 1 Counts", 10, 0)] + rows + [(72, 179 + 13 * i, PROSE, 10, 0) for i in range(4)])
    assert part.box[3] == pytest.approx(168.86, abs=0.5)


@needs_pdf
def test_probe2_b_full_width_table_then_a_two_column_body_after_14_pt():
    above = [(x, 40 + 14 * i, t, 10, 0) for i in range(6) for x, t in ((72, LEFT), (322, RIGHT))]
    tab = ([(72, 140, "Table 1 Counts by year across both columns of the page here", 10, 0)]
           + [(x, 156 + 12 * i, t, 9, 0) for i in range(3) for x, t in ((72, "Year"), (300, "12"), (450, "12"))])
    below = [(x, 205 + 14 * i, t, 10, 0) for i in range(30) for x, t in ((72, LEFT), (322, RIGHT))]
    assert _bottom(above + tab + below).box[3] == pytest.approx(192.86, abs=0.5)


@needs_pdf
def test_probe2_h_a_note_then_prose_straight_after():
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (72, 115, "Age", 9, 0), (200, 115, "12", 9, 0),
              (72, 128, "Note. p < .05", 9, 0)] + [(72, 141 + 13 * i, PROSE, 10, 0) for i in range(5)])
    assert _bottom(lines).box[3] == pytest.approx(140.86, abs=0.5)


@needs_pdf
def test_probe2_i_known_limit_prose_lines_starting_with_a_letter_after_a_row_are_taken_as_notes():
    # Known limit (accepted Minor): the first "a ..." line follows a row, so it starts the notes and the
    # three body lines after it at the same size and pitch are taken with it (4 lines).
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (72, 115, "Age", 9, 0), (200, 115, "12", 9, 0)]
             + [(72, 130 + 13 * i, "a " + PROSE[:60], 10, 0) for i in range(4)])
    assert _bottom(lines).box[3] == pytest.approx(183.07, abs=0.5)


@needs_pdf
def test_probe3_a_long_note_then_body_after_14_pt():
    ln = "Note. * p < .05; the counts are of arrests recorded by the police in each city."
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (72, 115, "Age", 9, 0), (200, 115, "12", 9, 0), (72, 128, ln, 9, 0)]
             + [(72, 151 + 13 * i, PROSE, 10, 0) for i in range(8)])
    assert _bottom(lines).box[3] == pytest.approx(140.86, abs=0.5)


def _right_column_run_on(caption_row):
    """The reviewer's run-on pages: a right-column table whose caption is on left-column row `caption_row`."""
    left = [(72, 60 + 14 * i, LEFT, 10, 0) for i in range(caption_row + 5)]
    right = [(322, 60 + 14 * i, RIGHT, 10, 0) for i in range(caption_row)]
    tab = [(322, 60 + 14 * caption_row, "Table 1 Counts", 10, 0), (322, 60 + 14 * (caption_row + 1), "Year", 9, 0),
           (430, 60 + 14 * (caption_row + 1), "N", 9, 0), (322, 60 + 14 * (caption_row + 2), "2001", 9, 0),
           (430, 60 + 14 * (caption_row + 2), "1", 9, 0)]
    p1 = ([(72, 60 + 14 * i, LEFT, 10, 0) for i in range(40)]
          + [(322, 40, "2002", 9, 0), (430, 40, "5", 9, 0), (322, 54, "2003", 9, 0), (430, 54, "6", 9, 0)]
          + [(322, 80 + 14 * i, RIGHT, 10, 0) for i in range(30)])
    [region] = _found([{"lines": left + right + tab}, {"lines": p1}])
    return region


@needs_pdf
def test_probe3_a_right_column_table_above_the_bottom_band_does_not_run_on():
    region = _right_column_run_on(36)
    assert [p.box for p in region.parts] == [pytest.approx((320.0, 564.07, 438.5, 604.86), abs=0.5)]


@needs_pdf
def test_probe4_a_right_column_table_in_the_bottom_band_runs_on_in_its_column():
    region = _right_column_run_on(42)
    assert [p.box for p in region.parts] == [pytest.approx((320.0, 648.07, 438.5, 688.86), abs=0.5),
                                             pytest.approx((320.0, 39.86, 437.0, 66.86), abs=0.5)]


_PROBE5_COLS = [(72, 72 + 14 * i, LEFT, 10, 0) for i in range(14)] + [(322, 72 + 14 * i, RIGHT, 10, 0) for i in range(5)]
_PROBE5_ONE = [(72, 60 + 14 * i, PROSE, 10, 0) for i in range(4)]


@needs_pdf
def test_probe5_a_two_line_caption_without_a_separator_in_a_right_column():
    tab = ([(322, 150, "Table 1 Descriptive statistics of the sample by group", 10, 0), (322, 164, "and region for 2001", 10, 0)]
           + [(x, 182 + 14 * i, t, 9, 0) for i in range(3) for x, t in ((322, "2001"), (430, "12"))])
    assert _bottom(_PROBE5_COLS + tab).box == pytest.approx((320.0, 150.07, 555.2, 222.86), abs=0.5)


@needs_pdf
def test_probe5_a_long_caption_with_a_separator_in_a_right_column():
    tab = ([(322, 150, "Table 1. Descriptive statistics of the sample by group", 10, 0)]
           + [(x, 168 + 14 * i, t, 9, 0) for i in range(3) for x, t in ((322, "2001"), (430, "12"))])
    assert _bottom(_PROBE5_COLS + tab).box == pytest.approx((320.0, 150.07, 557.98, 208.86), abs=0.5)


@pytest.mark.parametrize("caption, x1", [
    ("Table 2 Descriptive statistics of the analytic sample by treatment arm and wave", 424.13),
    ("Table 2 Descriptive statistics of the analytic sample by treatment arm", 378.55)])
@needs_pdf
def test_probe5_a_long_caption_without_a_separator_on_one_column(caption, x1):
    tab = [(72, 150, caption, 10, 0)] + [(x, 168 + 14 * i, t, 9, 0) for i in range(3) for x, t in ((72, "Year"), (200, "12"))]
    [region] = _found(_PROBE5_ONE + tab)
    assert region.label == "2" and region.parts[0].box == pytest.approx((70.0, 150.07, x1, 208.86), abs=0.5)


# probe6 is test_a_four_line_caption_keeps_its_rows; probe7's numeric note line is
# test_a_note_line_with_numbers_still_starts_the_notes.


@needs_pdf
def test_probe7_a_plain_note_keeps_its_wrapped_lines():
    notes = ["Note. * p < .05; the counts are of arrests recorded by the police in each city.",
             "They include every arrest in the year of the survey and in the year before it.",
             "Standard errors are clustered by city in all of the models that are reported."]
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0)]
             + [(72, 134 + 12 * i, n, 9, 0) for i, n in enumerate(notes)] + [(72, 200, PROSE, 10, 0)])
    assert _bottom(lines).box[3] == pytest.approx(170.87, abs=0.5)


def _probe8(third):
    return [(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0),
            (72, 132, third, 9, 0), (200, 132, "4", 9, 0), (72, 156, "Panel B", 9, 0),
            (72, 168, "Sex", 9, 0), (200, 168, "7", 9, 0), (72, 180, "Year", 9, 0), (200, 180, "2001", 9, 0)]


@pytest.mark.parametrize("label", ["Children", "# of children", "Source of income", "Notes taken"])
@needs_pdf
def test_probe8_a_note_like_row_label_stays_a_row(label):
    assert _bottom(_probe8(label)).box[3] == pytest.approx(192.86, abs=0.5)


@needs_pdf
def test_a_lone_star_line_after_the_rows_starts_the_notes():
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0),
              (72, 132, "Sex", 9, 0), (200, 132, "4", 9, 0), (72, 146, "* p < .05", 9, 0),
              (72, 158, "They include every arrest in the year of the survey and in the year before it.", 9, 0),
              (72, 200, PROSE, 10, 0)])
    assert _bottom(lines).box[3] == pytest.approx(170.86, abs=0.5)


@needs_pdf
def test_a_lone_note_line_after_the_rows_starts_the_notes():
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0),
              (72, 132, "Sex", 9, 0), (200, 132, "4", 9, 0), (72, 146, "Note.", 9, 0),
              (72, 158, "They include every arrest in the year of the survey and in the year before it.", 9, 0),
              (72, 200, PROSE, 10, 0)])
    assert _bottom(lines).box[3] == pytest.approx(170.86, abs=0.5)


@needs_pdf
def test_a_note_word_without_a_stop_after_the_rows_is_a_row():
    lines = ([(72, 100, "Table 1 Counts", 10, 0), (72, 120, "Age", 9, 0), (200, 120, "12", 9, 0),
              (72, 132, "Sources of income", 9, 0), (72, 144, "Wages", 9, 0), (200, 144, "4", 9, 0),
              (72, 168, "Sex", 9, 0), (200, 168, "7", 9, 0)])
    assert _bottom(lines).box[3] == pytest.approx(180.86, abs=0.5)

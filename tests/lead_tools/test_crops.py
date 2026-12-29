import pytest

pdfplumber = pytest.importorskip("pdfplumber")
pytest.importorskip("pypdfium2")
pytest.importorskip("PIL")

from PIL import Image

from lead_tools.crops import cut, find_item
from tests.lead_tools.builders import pdf_bytes

HEADER = (72, 700, "Item        Score     Value")
ROW = [(72, 680, "Widget A"), (200, 680, "\u22120.246"), (300, 680, "0.014")]


def write(tmp_path, *pages, name="made.pdf", **kw):
    path = tmp_path / name
    path.write_bytes(pdf_bytes(*pages, **kw))
    return path


def near(box, x0, baseline, size=10, height=792):
    """The box begins at x0 and sits on the baseline (PDF coordinates), within 3 points."""
    assert box[0] == pytest.approx(x0, abs=1)
    assert box[3] == pytest.approx(height - baseline, abs=3)
    assert box[3] - box[1] == pytest.approx(size, abs=3)


def test_the_made_pdf_reads_as_written(tmp_path):
    with pdfplumber.open(write(tmp_path, [HEADER, *ROW])) as pdf:
        words = [w["text"] for w in pdf.pages[0].extract_words()]
    assert words == ["Item", "Score", "Value", "Widget", "A", "\u22120.246", "0.014"]


def test_a_line_with_all_tokens_is_found_with_its_boxes(tmp_path):
    found = find_item(write(tmp_path, [HEADER, *ROW]), ["Widget A", "0.246", "0.014"])
    assert (found.page, found.ambiguous, found.count) == (1, False, 1)
    label, score, value = found.token_boxes
    near(label, 72, 680)
    assert score[2] == pytest.approx(200 + 5.84 + 27.8 - 2.8, abs=3)   # the box is the digits, not the sign
    near(value, 300, 680)
    assert found.line_box[0] == pytest.approx(72, abs=1)
    assert found.line_box[2] >= value[2]


def test_a_token_inside_a_longer_word_boxes_only_its_characters(tmp_path):
    found = find_item(write(tmp_path, [(72, 680, "p=0.014")]), ["0.014"])
    near(found.token_boxes[0], 72 + 11.4, 680)


@pytest.mark.parametrize("printed", ["11.19", "1.195", "1.19.3"])
def test_a_number_inside_a_longer_number_is_not_matched(tmp_path, printed):
    assert find_item(write(tmp_path, [(72, 680, f"Widget {printed}")]), ["Widget", "1.19"]) is None


def test_a_decimal_number_is_found_inside_a_comma_joined_interval(tmp_path):
    path = write(tmp_path, [(72, 680, "Widget 0.82(0.46,0.73)")])
    assert find_item(path, ["Widget", "0.82", "0.46", "0.73"]) is not None


@pytest.mark.parametrize("printed", ["1,146", "146,000"])
def test_a_whole_number_is_not_matched_inside_a_grouped_number(tmp_path, printed):
    assert find_item(write(tmp_path, [(72, 680, f"Widget {printed}")]), ["Widget", "146"]) is None


def test_two_cells_are_not_joined_into_one_number(tmp_path):
    path = write(tmp_path, [(72, 680, "Widget 0.2 46")])
    assert find_item(path, ["0.246"]) is None
    path = write(tmp_path, [(72, 680, "Widget 0."), (300, 680, "246")], name="apart.pdf")
    assert find_item(path, ["0.246"]) is None


def test_a_token_over_neighbouring_words_is_matched(tmp_path):
    path = write(tmp_path, [(72, 680, "Widget \u2212 0.246 and p = 0.014")])
    found = find_item(path, ["-0.246", "p=0.014"])
    assert found is not None and len(found.token_boxes) == 2


def test_tokens_on_two_lines_are_not_found(tmp_path):
    path = write(tmp_path, [(72, 680, "Widget 0.246"), (72, 660, "Gadget 0.014")])
    assert find_item(path, ["0.246", "0.014"]) is None


def test_every_token_is_needed_and_a_repeat_needs_a_second_occurrence(tmp_path):
    path = write(tmp_path, ROW)
    assert find_item(path, ["Widget", "0.999"]) is None
    assert find_item(path, ["0.014", "0.014"]) is None
    assert find_item(path, []) is None
    assert find_item(path, ["Widget", " "]) is None
    twice = find_item(write(tmp_path, [(72, 680, "0.5 and 0.5")], name="twice.pdf"), ["0.5", "0.5"])
    assert twice.token_boxes[0] != twice.token_boxes[1]


@pytest.mark.parametrize("printed, asked", [("\u22120.246", "-0.246"), ("-0.246", "\u22120.246"),
                                            ("-0.246", "\u20130.246"), ("0\xb7246", "0.246"), ("0.246", "0\xb7246")])
def test_minus_and_decimal_forms_agree(tmp_path, printed, asked):
    assert find_item(write(tmp_path, [(72, 680, f"Widget {printed}")]), ["Widget", asked]) is not None


def test_page_hint_picks_between_two_matching_lines(tmp_path):
    path = write(tmp_path, [(72, 680, "Widget 0.014")], [(72, 500, "Widget 0.014")])
    found = find_item(path, ["Widget", "0.014"], page_hint=2)
    assert (found.page, found.ambiguous, found.count) == (2, False, 1)
    near(found.token_boxes[0], 72, 500)


@pytest.mark.parametrize("hint", [None, 9])
def test_ambiguity_is_reported_and_the_first_is_returned(tmp_path, hint):
    path = write(tmp_path, [(72, 680, "Widget 0.014")], [(72, 500, "Widget 0.014")])
    found = find_item(path, ["Widget", "0.014"], page_hint=hint)
    assert (found.page, found.ambiguous, found.count) == (1, True, 2)


def test_a_rotated_page_and_sideways_text_are_not_found(tmp_path):
    assert find_item(write(tmp_path, ROW, rotate=90), ["0.014"]) is None


def test_text_outside_the_crop_box_is_not_found(tmp_path):
    path = write(tmp_path, [(20, 680, "Hidden 0.5"), (200, 680, "Shown 0.7")], crop=(100, 0, 612, 792))
    assert find_item(path, ["0.5"]) is None
    assert find_item(path, ["0.7"]) is not None


def red_pixels(png):
    image = Image.open(png).convert("RGB")
    w, h = image.size
    data = image.load()
    return image.size, [(x, y) for y in range(h) for x in range(w)
                        if data[x, y][0] > 200 and data[x, y][1] < 60 and data[x, y][2] < 60]


@pytest.mark.parametrize("kw, left, top", [({}, 0, 0),
                                           ({"media": (10, 20, 622, 812)}, 10, -20),
                                           ({"crop": (50, 60, 560, 750)}, 50, 42)])
def test_cut_writes_a_png_with_red_boxes_round_the_tokens(tmp_path, kw, left, top):
    path = write(tmp_path, [HEADER, *ROW], **kw)
    found = find_item(path, ["0.246", "0.014"])
    out = tmp_path / "cut.png"
    cut(path, [found], out, above=40, below=20, scale=2.0)
    (width, height), red = red_pixels(out)
    x0, y0, x1, y1 = kw.get("crop") or kw.get("media") or (0, 0, 612, 792)
    assert width == pytest.approx((x1 - x0) * 2, abs=2)
    line_height = found.line_box[3] - found.line_box[1]
    assert height == pytest.approx((40 + line_height + 20) * 2, abs=3)
    # In the picture: the baseline of the row, and the left edge of the value, at twice the scale.
    baseline = (40 + line_height) * 2
    value_left = (300 - x0) * 2
    assert any(abs(x - value_left) <= 5 and abs(y - (baseline - 8)) <= 14 for x, y in red)
    assert min(x for x, _ in red) > (200 - x0) * 2
    # Unfilled: the middle of the box is not red.
    box = found.token_boxes[1]
    middle = ((box[0] + box[2]), baseline - line_height)
    assert not any(abs(x - middle[0]) < 3 and abs(y - middle[1]) < 3 for x, y in red)


def test_cut_refuses_items_from_two_pages(tmp_path):
    path = write(tmp_path, [(72, 680, "0.1")], [(72, 680, "0.2")])
    with pytest.raises(ValueError):
        cut(path, [find_item(path, ["0.1"]), find_item(path, ["0.2"])], tmp_path / "x.png")
    with pytest.raises(ValueError):
        cut(path, [], tmp_path / "x.png")

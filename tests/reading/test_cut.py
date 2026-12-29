# tests/reading/test_cut.py
import hashlib, io, json
import pytest
from table_check.reading.cut import cut_paper, cut_part, crop_dpi, pair_id, slice_text
from table_check.reading.locate import find_tables
from table_check.reading.paper import read_frames
from tests.reading.pdfmaker import corpus_with, make_pdf, sample_paper
from tests.reading.test_paper import needs_pdf
@pytest.mark.parametrize("w, h, dpi", [(612, 792, 198), (200, 100, 200), (1200, 300, 154), (5000, 5000, 72)])
def test_crop_dpi(w, h, dpi):
    assert crop_dpi(w, h) == dpi
def test_pair_id():
    assert pair_id("W1234567890", "2") == "W1234567890.T2" and pair_id("W1", "A1") == "W1.TA1"
@needs_pdf
def test_cuts_of_a_made_paper():
    from PIL import Image
    data = sample_paper()
    _, frames = read_frames(data)
    regions = find_tables(frames)
    got = [(r.label, k) + (lambda c: (c.width, c.height, c.dpi, c.text))(cut_part(data, frames, p))
           for r in regions for k, p in enumerate(r.parts, start=1)]
    assert [g[:5] for g in got] == [("1", 1, 468, 132, 200), ("2", 1, 429, 1174, 200), ("2", 2, 415, 77, 200),
                                    ("3", 1, 455, 132, 200), ("3", 2, 415, 91, 200)]
    assert got[0][5] == "Table 1 Regression of arrests on age\n\n                  Model 1\nAge               0.183***"
    assert got[1][5].startswith("Table 2 Descriptive statistics\n\n                  Mean\nVar00             0.5\nVar01             1.5\n")
    assert got[1][5].endswith("Var25             25.5")
    assert got[2][5] == "Female            0.52\nMarried           0.31"
    assert got[3][5] == "Table 3 Turned model\n\n                  Model 1\nAge               1.20"
    turned = cut_part(data, frames, regions[2].parts[0])
    img = Image.open(io.BytesIO(turned.png))
    assert img.format == "PNG" and img.size == (455, 132)
    left = img.crop((0, 0, 40, 132)).convert("L").getextrema()[0]
    assert left < 128          # the caption's first letters are at the left of the upright crop
@needs_pdf
def test_slice_text_keeps_only_the_box():
    _, frames = read_frames(sample_paper())
    assert slice_text(frames[0], (70, 130, 240, 145)) == "Age               0.183***"
    assert slice_text(frames[0], (400, 400, 500, 500)) == ""
@needs_pdf
def test_cut_paper_writes_the_tables_folder(tmp_path):
    data = sample_paper()
    corpus_with(tmp_path / "c", {"W1": data})
    record = cut_paper(tmp_path / "c", "W1", tmp_path / "t")
    files = sorted(p.relative_to(tmp_path / "t").as_posix() for p in (tmp_path / "t").rglob("*") if p.is_file())
    assert files == ["crops/W1.T1.p1.png", "crops/W1.T1.p1.txt", "crops/W1.T2.p1.png", "crops/W1.T2.p1.txt",
                     "crops/W1.T2.p2.png", "crops/W1.T2.p2.txt", "crops/W1.T3.p1.png", "crops/W1.T3.p1.txt",
                     "crops/W1.T3.p2.png", "crops/W1.T3.p2.txt", "regions/W1.json"]
    on_disk = json.loads((tmp_path / "t" / "regions" / "W1.json").read_text(encoding="utf-8"))
    assert on_disk == record
    assert (record["paper_id"], record["title"], record["pages"]) == ("W1", "Paper W1", 4)
    assert record["pdf_sha256"] == hashlib.sha256(data).hexdigest()
    assert [t["pair_id"] for t in record["tables"]] == ["W1.T1", "W1.T2", "W1.T3"]
    assert [t["cut"] for t in record["tables"]] == ["ok", "ok", "ok"]
    p = record["tables"][2]["parts"][0]
    assert (p["page"], p["quarter"], p["dpi"], p["width"], p["height"]) == (2, 3, 200, 455, 132)
    assert p["png_sha256"] == hashlib.sha256((tmp_path / "t" / "crops" / "W1.T3.p1.png").read_bytes()).hexdigest()
    assert (tmp_path / "t" / "crops" / "W1.T1.p1.txt").read_bytes().endswith(b"0.183***\n")
    assert str(tmp_path) not in (tmp_path / "t" / "regions" / "W1.json").read_text(encoding="utf-8")
@needs_pdf
def test_cut_paper_caps_parts(tmp_path):
    pages = [{"lines": [(72, 60 + 10 * i, "Table 1 (continued)" if i else "Table 1 Counts", 10, 0),
                        (72, 80 + 10 * i, f"Row{i} {i}", 9, 0)]} for i in range(6)]
    corpus_with(tmp_path / "c", {"W1": make_pdf(pages)})
    record = cut_paper(tmp_path / "c", "W1", tmp_path / "t")
    t = record["tables"][0]
    assert t["cut"] == "too_many_parts" and len(t["parts"]) == 4
    assert t["parts_found"] == 6 and len(t["uncut_parts"]) == 2
    assert set(t["uncut_parts"][0]) == {"page", "quarter", "box", "rows_seen"}
@needs_pdf
def test_rows_seen_and_rejected_are_carried(tmp_path):
    pages = [{"lines": [(72, 60, "Table 1 shows that arrests rose", 10, 0), (72, 80, "Table 2 Counts", 10, 0)]}]
    corpus_with(tmp_path / "c", {"W1": make_pdf(pages)})
    record = cut_paper(tmp_path / "c", "W1", tmp_path / "t")
    assert [t["label"] for t in record["tables"]] == ["2"]
    assert record["tables"][0]["parts"][0]["rows_seen"] is False
    assert record["rejected"] == {"count": 1, "pairs": [[0, "Table 1 shows that arrests rose"]]}
    assert json.loads((tmp_path / "t" / "regions" / "W1.json").read_text(encoding="utf-8")) == record
@needs_pdf
def test_a_part_that_cannot_be_cut_is_recorded_not_fatal(tmp_path, monkeypatch):
    import table_check.reading.cut as cut
    real = cut.cut_part
    def flaky(data, frames, part, pdf=None):
        if part.page == 1:
            raise RuntimeError("secret C:/path text")
        return real(data, frames, part, pdf)
    monkeypatch.setattr(cut, "cut_part", flaky)
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    record = cut.cut_paper(tmp_path / "c", "W1", tmp_path / "t")
    by = {t["pair_id"]: t for t in record["tables"]}
    assert by["W1.T1"]["cut"] == "ok" and by["W1.T1"]["parts"]
    failed = [t for t in record["tables"] if t["cut"] == "cut_failed"]
    assert failed and all(t["cut_error"] == "RuntimeError" and t["parts"] == [] for t in failed)
    assert "secret" not in (tmp_path / "t" / "regions" / "W1.json").read_text(encoding="utf-8")
@needs_pdf
def test_rows_seen_true_no_rejects_and_empty_slice(tmp_path, monkeypatch):
    import table_check.reading.cut as cut
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    record = cut.cut_paper(tmp_path / "c", "W1", tmp_path / "t")
    assert record["rejected"] == {"count": 0, "pairs": []}
    assert record["tables"][0]["parts"][0]["rows_seen"] is True
    monkeypatch.setattr(cut, "slice_text", lambda frame, box: "")
    record = cut.cut_paper(tmp_path / "c", "W1", tmp_path / "t2")
    assert record["tables"][0]["cut"] == "ok"
    assert (tmp_path / "t2" / "crops" / "W1.T1.p1.txt").read_bytes() == b"\n"
@needs_pdf
def test_a_rerun_leaves_no_stale_crops(tmp_path):
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    stale = tmp_path / "t" / "crops" / "W1.T9.p1.png"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"x")
    other = tmp_path / "t" / "crops" / "W10.T1.p1.png"
    other.write_bytes(b"x")
    cut_paper(tmp_path / "c", "W1", tmp_path / "t")
    assert not stale.exists() and other.exists()

@needs_pdf
def test_cut_corpus_keeps_the_ids_of_papers_it_could_not_read(tmp_path):
    import json
    from table_check.reading.cut import cut_corpus
    corpus_with(tmp_path / "c", {"W1": sample_paper(), "W2": b"%PDF-1.4 this is not a pdf"})
    *_, unread = cut_corpus(tmp_path / "c", tmp_path / "t", 16000)
    assert unread == ["W2"]
    assert json.loads((tmp_path / "t" / "cut.json").read_text(encoding="utf-8")) == {"papers_not_read": ["W2"]}


def test_a_tightly_set_slice_keeps_its_words_apart():
    from table_check.reading.paper import Frame, _lines
    from tests.reading.test_paper import _chars
    chars = _chars(["Table", "1:", "Classification", "of", "marriages"], top=100.0) + \
        _chars(["Education", "0.215", "(0.03)"], top=120.0)
    frame = Frame(0, 0, 612.0, 792.0, _lines(chars), tuple(chars))
    assert slice_text(frame, (60, 90, 400, 140)).split("\n") == [
        "Table 1: Classification of marriages", "", "Education 0.215 (0.03)"]

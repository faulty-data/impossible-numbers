# tests/reading/test_pages.py
import json, struct
import pytest
from table_check.reading.pages import MissingPage, PageInput, list_pages, page_text, png_size
from table_check.synth.generate import generate_suite, write_suite
from table_check.synth.render import find_chrome, render_files
def fake_png(w, h):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00"
def test_png_size(tmp_path):
    p = tmp_path / "a.png"; p.write_bytes(fake_png(1240, 1754))
    assert png_size(p) == (1240, 1754)
    (tmp_path / "b.png").write_bytes(b"GIF89a" + bytes(30))
    with pytest.raises(ValueError):
        png_size(tmp_path / "b.png")
def test_list_pages(tmp_path):
    suite = generate_suite(seed=7, n_tables=2); write_suite(suite, tmp_path)
    for k in ("pdf", "png"): (tmp_path / k).mkdir()
    for s in suite:
        (tmp_path / "pdf" / f"{s.table.table_id}.pdf").write_bytes(b"%PDF-")
        (tmp_path / "png" / f"{s.table.table_id}.png").write_bytes(fake_png(10, 10))
    pages = list_pages(tmp_path)
    assert [p.table_id for p in pages] == ["S000", "S001"] and pages[0].paper_id == "synthetic"
    assert pages[1] == PageInput("S001", "synthetic", tmp_path / "pdf" / "S001.pdf", tmp_path / "png" / "S001.png")
    (tmp_path / "png" / "S001.png").unlink()
    with pytest.raises(MissingPage) as e:
        list_pages(tmp_path)
    assert "S001" in str(e.value) and "png" in str(e.value) and str(tmp_path) not in str(e.value)
def _ready():
    try:
        import pdfplumber  # noqa: F401
    except ImportError:
        return False
    return find_chrome() is not None
@pytest.mark.skipif(not _ready(), reason="renderer not installed")
def test_page_text_of_a_rendered_page(tmp_path):
    st = generate_suite(seed=7, n_tables=2)[1]                    # S001, side_by_side
    out = render_files(st, tmp_path)
    text = page_text(out["pdf"])
    assert text.splitlines()[0].strip() == "Table S001"
    assert "Unstandardized OLS coefficients (b)" in text and all(l == l.rstrip() for l in text.splitlines())
    assert not text.startswith("\n") and not text.endswith("\n")
def test_unsafe_table_id_refused(tmp_path):
    suite = generate_suite(seed=7, n_tables=1); write_suite(suite, tmp_path)
    truth = tmp_path / "truth" / "S000.json"
    d = json.loads(truth.read_text(encoding="utf-8")); d["table"]["table_id"] = "../S000"
    truth.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ValueError) as e:
        list_pages(tmp_path)
    assert str(tmp_path) not in str(e.value) and "S000.json" in str(e.value)

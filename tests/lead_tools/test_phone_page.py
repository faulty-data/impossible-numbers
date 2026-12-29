import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("pdfplumber")
pytest.importorskip("pypdfium2")
pytest.importorskip("PIL")

from lead_tools.phone_page import build_page
from tests.lead_tools.builders import pdf_bytes

ROOT = Path(__file__).resolve().parents[2]


def spec(tmp_path, items=None, **lead_changes):
    path = tmp_path / "made.pdf"
    path.write_bytes(pdf_bytes([(72, 680, "Widget 0.246 0.014"), (72, 640, "Gadget 0.5")],
                               [(72, 680, "Gadget 0.5")]))
    lead = {"id": "example-1", "heading": "First <made> & up", "pdf": str(path),
            "items": items or [{"say": "row Widget: p < 0.02", "tokens": ["Widget", "0.014"], "page": 1},
                               {"say": "row Absent: 9.99", "tokens": ["Absent", "9.99"]},
                               {"say": "row Gadget: 0.5", "tokens": ["Gadget", "0.5"]}]}
    lead.update(lead_changes)
    return {"title": "Made <title>", "leads": [lead]}


def test_one_numbered_block_per_item_and_the_report(tmp_path):
    page, report = build_page(spec(tmp_path))
    assert re.findall(r'<span class="num">(\d+)</span>', page) == ["1", "2", "3"]
    assert page.count('src="data:image/png;base64,') == 2
    assert page.count("Should show:") == 2
    assert "found in 2 places; this is the first" in page
    assert "Answer with the numbers that do NOT match the picture, or say all match." in page
    assert [(i["number"], i["result"], i["page"], i["places"]) for i in report["items"]] == [
        (1, "found", 1, 1), (2, "not found", None, 0), (3, "ambiguous", 1, 2)]


def test_the_missing_item_has_a_box_and_no_picture(tmp_path):
    page, _ = build_page(spec(tmp_path))
    second = page.split('<span class="num">2</span>')[1].split('<span class="num">3</span>')[0]
    assert "Not found in the PDF by the program: row Absent: 9.99" in second
    assert "<img" not in second


def test_spec_text_is_escaped_and_nothing_is_loaded(tmp_path):
    page, _ = build_page(spec(tmp_path))
    assert "p &lt; 0.02" in page and "p < 0.02" not in page
    assert "Made &lt;title&gt;" in page and "First &lt;made&gt; &amp; up" in page
    for banned in ("http://", "https://", "<script", "<link", "@import", "url("):
        assert banned not in page.lower()
    assert 'name="viewport"' in page and "prefers-color-scheme: dark" in page


def test_items_are_numbered_across_leads(tmp_path):
    two = spec(tmp_path)
    two["leads"].append(dict(two["leads"][0], id="example-2", heading="Second"))
    page, report = build_page(two)
    assert re.findall(r'<span class="num">(\d+)</span>', page) == ["1", "2", "3", "4", "5", "6"]
    assert [i["lead"] for i in report["items"]] == ["example-1"] * 3 + ["example-2"] * 3


@pytest.mark.parametrize("bad", [
    {}, {"title": "t", "leads": []}, {"title": "t", "leads": [{"id": "a"}]},
    {"title": "t", "leads": [{"id": "a", "heading": "h", "pdf": "x.pdf", "items": [{"say": "s", "tokens": "12"}]}]},
    {"title": "t", "leads": [{"id": "a", "heading": "h", "pdf": "x.pdf", "items": [{"say": "s", "tokens": []}]}]},
])
def test_a_bad_spec_is_refused(bad):
    with pytest.raises(ValueError):
        build_page(bad)


def test_command_line_writes_the_page_and_the_report(tmp_path):
    spec_path, out = tmp_path / "spec.json", tmp_path / "out.html"
    spec_path.write_text(json.dumps(spec(tmp_path)), encoding="utf-8")
    command = [sys.executable, "-m", "lead_tools.phone_page", str(spec_path), str(out)]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert out.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert len(json.loads(Path(f"{out}.report.json").read_text(encoding="utf-8"))["items"]) == 3


def test_a_missing_pdf_is_an_error_not_a_not_found(tmp_path):
    spec_path, out = tmp_path / "spec.json", tmp_path / "out.html"
    spec_path.write_text(json.dumps(spec(tmp_path, pdf=str(tmp_path / "gone.pdf"))), encoding="utf-8")
    command = [sys.executable, "-m", "lead_tools.phone_page", str(spec_path), str(out)]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 1 and "gone.pdf" in done.stderr
    assert not out.exists()


def test_a_broken_pdf_is_refused_by_name(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    with pytest.raises(ValueError, match="broken.pdf"):
        build_page(spec(tmp_path, pdf=str(broken)))


def test_the_modules_import_without_the_pdf_libraries():
    code = ("import sys\n"
            "for name in ('pdfplumber', 'pypdfium2', 'PIL'): sys.modules[name] = None\n"
            "import lead_tools.crops, lead_tools.phone_page\n")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)

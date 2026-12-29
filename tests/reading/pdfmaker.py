"""Small PDFs with text exactly where a test puts it, made with pypdfium2 (no browser)."""
import ctypes, hashlib, io
from pathlib import Path


def make_pdf(pages, size=(612, 792)):
    """pages: a list of {"lines": [(x, top, text, font_size, turned)], "rotate": 0}.
    x and top are points from the top-left corner of the page as drawn (before any /Rotate);
    turned=1 draws the line turned a quarter counter-clockwise (it reads from bottom to top)."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    doc = pdfium.PdfDocument.new()
    font = raw.FPDFText_LoadStandardFont(doc.raw, b"Helvetica")
    w, h = size
    for spec in pages:
        page = doc.new_page(w, h)
        for x, top, text, fs, turned in spec["lines"]:
            obj = raw.FPDFPageObj_CreateTextObj(doc.raw, font, ctypes.c_float(fs))
            buf = ctypes.create_string_buffer((text + "\x00").encode("utf-16-le"))
            raw.FPDFText_SetText(obj, ctypes.cast(buf, ctypes.POINTER(raw.FPDF_WCHAR)))
            if turned:
                raw.FPDFPageObj_Transform(obj, 0, 1, -1, 0, x + fs, h - top)
            else:
                raw.FPDFPageObj_Transform(obj, 1, 0, 0, 1, x, h - top - fs)
            raw.FPDFPage_InsertObject(page.raw, obj)
        raw.FPDFPage_GenerateContent(page.raw)
        if spec.get("rotate"):
            page.set_rotation(spec["rotate"])
    out = io.BytesIO()
    doc.save(out)
    doc.close()
    return out.getvalue()


PROSE = "This is a long line of body text that runs across the page width."


HEAD = "Journal of Tests 12 (2026)"


def sample_paper():
    """Four pages with a running head: Tables 1 and 2 on page 0, Table 2 running on to page 1 without a
    caption, Table 3 on a page with /Rotate 90 continued under a repeated caption on page 3."""
    rows = [(72, 335 + 15 * i, f"Var{i:02d}", 9, 0) for i in range(26)] + [
        (200, 335 + 15 * i, f"{i + 0.5:.1f}", 9, 0) for i in range(26)]
    return make_pdf([
        {"lines": [(72, 20, HEAD, 8, 0), (72, 72, PROSE, 10, 0), (72, 100, "Table 1 Regression of arrests on age", 10, 0),
                   (200, 120, "Model 1", 9, 0), (72, 135, "Age", 9, 0), (200, 135, "0.183***", 9, 0),
                   (72, 300, "Table 2 Descriptive statistics", 10, 0), (200, 320, "Mean", 9, 0)] + rows},
        {"lines": [(72, 20, HEAD, 8, 0), (72, 40, "Female", 9, 0), (200, 40, "0.52", 9, 0),
                   (72, 55, "Married", 9, 0), (200, 55, "0.31", 9, 0),
                   (72, 80, PROSE, 10, 0), (72, 120, "As Table 1 shows, age matters.", 10, 0)]},
        {"lines": [(72, 200, "Table 3 Turned model", 10, 0), (200, 220, "Model 1", 9, 0), (72, 235, "Age", 9, 0),
                   (200, 235, "1.20", 9, 0)], "rotate": 90},
        {"lines": [(72, 20, HEAD, 8, 0), (72, 60, "Table 3 (continued)", 10, 0), (72, 80, "Sex", 9, 0),
                   (200, 80, "0.90", 9, 0), (72, 110, PROSE, 10, 0)]},
    ])


LEFT = "Text of the left column runs to the gutter."
RIGHT = "Text of the right column runs to the margin."


def two_column_page():
    """One page in two columns of prose, with Table 1 in the left column between prose."""
    left = [(72, 72 + 14 * i, LEFT, 10, 0) for i in range(5)]
    table = [(72, 150, "Table 1 Counts by year", 10, 0), (72, 168, "Year", 9, 0), (180, 168, "N", 9, 0),
             (72, 182, "2001", 9, 0), (180, 182, "12", 9, 0), (72, 196, "2002", 9, 0), (180, 196, "15", 9, 0)]
    after = [(72, 214 + 14 * i, LEFT, 10, 0) for i in range(4)]
    right = [(322, 72 + 14 * i, RIGHT, 10, 0) for i in range(14)]
    return make_pdf([{"lines": left + table + after + right}])


RECORD = {"rank": 1, "doi": "10.9999/w1", "title": "Paper 1", "publication_date": "2012-12-01",
          "journal_id": "S10", "journal_name": "Journal One", "licence": "cc-by",
          "licence_source": "openalex:best_oa_location.license", "version": "publishedVersion",
          "pdf_url": "https://example.org/pdf/W1.pdf", "landing_page_url": "https://doi.org/10.9999/w1",
          "is_retracted": False, "is_paratext": False, "language": "en", "retrieved_utc": "2026-12-14T08:00:00Z",
          "outcome": "ok", "http_status": 200, "content_type": "application/pdf", "final_host": "example.org",
          "licence_pdf": ["cc-by"], "licence_finding": "confirmed", "accepted": True}


def corpus_with(folder, pdfs, accepted=True):
    """A corpus folder holding the given PDFs ({paper id: bytes}) and a papers.jsonl row for each."""
    from table_check.corpus import write_bytes_atomic, write_jsonl
    folder = Path(folder)
    rows = []
    for rank, (pid, data) in enumerate(sorted(pdfs.items()), start=1):
        write_bytes_atomic(folder / "pdf" / f"{pid}.pdf", data)
        rows.append({**RECORD, "rank": rank, "paper_id": pid, "title": f"Paper {pid}", "bytes": len(data),
                     "sha256": hashlib.sha256(data).hexdigest(), "file": f"pdf/{pid}.pdf", "accepted": accepted})
    write_jsonl(folder / "papers.jsonl", rows)
    return folder

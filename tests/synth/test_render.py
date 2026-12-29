# tests/synth/test_render.py
import html, re, shutil, pytest
from table_check.model import Role
from table_check.synth.generate import generate_suite
from table_check.synth.honest import generate_honest, VARIANTS
from table_check.synth.render import render_html, render_files, find_chrome
SUITE = generate_suite(seed=7, n_tables=28)
HONEST = generate_honest(seed=5, per_variant=1)
MARKS = "*†‡§+"
def by(layout, kind="regression"): return next(s for s in SUITE if s.layout == layout and s.table.kind == kind)
def test_every_raw_value_and_the_quote_are_printed():
    for s in SUITE + HONEST:
        text = html.unescape(render_html(s))
        for c in s.table.cells:
            assert c.raw.rstrip(MARKS) in text, (s.table.table_id, c.raw)
        assert s.table.notes.quote in text, s.table.table_id
def test_layout_features():
    assert "<sup>" in render_html(by("superscript_stars"))
    assert "rotate(90deg)" in render_html(by("rotated"))
    assert "colspan" in render_html(by("tight_merged"))
    assert "†" in render_html(by("footnote_marks"))
def test_estimate_and_standard_error_share_a_cell_except_side_by_side():
    def together(s):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", html.unescape(render_html(s)), re.S)
        pairs = [(c.raw.rstrip(MARKS), s.table.get(c.row_label, c.col_label, Role.SE).raw) for c in s.table.cells
                 if c.role == Role.COEF and s.table.get(c.row_label, c.col_label, Role.SE) is not None]
        est, se = next((e, x) for e, x in pairs if e not in x and x.strip("()") not in e)
        return any(est in td and se in td for td in tds)
    assert together(by("stacked")) and together(by("dash_minus")) and not together(by("side_by_side"))
def test_page_is_self_contained():
    for s in SUITE[:7] + HONEST:
        page = render_html(s).lower()
        assert page.lstrip().startswith("<!doctype html") and "<script" not in page and "http" not in page and "<link" not in page
def _pdfplumber_ready():
    try:
        import pdfplumber  # noqa: F401
    except ImportError:
        return False
    return True
@pytest.mark.skipif(not (find_chrome() and _pdfplumber_ready()), reason="renderer not installed")
def test_pdf_and_png(tmp_path):
    from PIL import Image
    out = render_files(by("rotated"), tmp_path)
    assert out["pdf"].read_bytes()[:5] == b"%PDF-" and out["png"].read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert (out["html"].parent.name, out["pdf"].parent.name, out["png"].parent.name) == ("html", "pdf", "png")
    with Image.open(out["png"]) as im:
        assert im.size == (1754, 1240)                       # A4 landscape at 150 dpi
def test_find_chrome_looks_in_windows_install_folders(tmp_path, monkeypatch):
    import shutil
    from table_check.synth import render
    exe = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    exe.parent.mkdir(parents=True); exe.write_bytes(b"")
    monkeypatch.delenv("TABLE_CHECK_CHROME", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert render.find_chrome() == str(exe)
    monkeypatch.delenv("LOCALAPPDATA")
    assert render.find_chrome() is None
def test_renderer_problem_names_pdfplumber(monkeypatch):
    import builtins, inspect
    from table_check.synth import render
    real = builtins.__import__
    def fake(name, *a, **k):
        if name == "pdfplumber":
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake)
    monkeypatch.setenv("TABLE_CHECK_CHROME", "chrome")
    assert render.renderer_problem() == "cannot render: pdfplumber (pip install pdfplumber) not found"
    assert "pdftoppm" not in inspect.getsource(render)
def test_synth_command_writes_truth_files(tmp_path, capsys):
    from table_check.__main__ import main
    assert main(["synth", str(tmp_path / "s"), "--seed", "7", "--n", "7", "--honest", "1", "--no-render"]) == 0
    assert len(list((tmp_path / "s" / "truth").glob("*.json"))) == 7 + len(VARIANTS) and not (tmp_path / "s" / "png").exists()
def test_browser_is_told_to_stay_offline(tmp_path):
    from table_check.synth.render import chrome_command
    cmd = chrome_command("chrome", tmp_path / "a.pdf", tmp_path / "a.html")
    for flag in ("--headless=new", "--disable-background-networking", "--disable-component-update", "--disable-sync",
                 "--disable-default-apps", "--disable-extensions", "--no-first-run", "--no-proxy-server",
                 "--host-resolver-rules=MAP * ~NOTFOUND"):
        assert flag in cmd, flag
    assert cmd[0] == "chrome" and cmd[-1].startswith("file:") and any(c.startswith("--print-to-pdf=") for c in cmd)

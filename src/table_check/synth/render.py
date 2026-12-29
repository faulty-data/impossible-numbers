"""Render synthetic tables as pictures: an HTML page, printed to PDF by headless Chrome,
then turned into a PNG by pdfplumber.

The page is all a transcriber will see. It prints every value exactly as the table holds
it and says nothing the table's own notes do not say: a title ("Table" and the id), the
table, the notes' quote and, in the footnote_marks layout, a legend built from the notes'
star legend.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
from pathlib import Path

from ..model import Cell, Role, Table
from .generate import SynthTable

_BROWSERS = ("google-chrome", "chromium", "chromium-browser", "chrome")
_MARKS = re.compile(r"[*†‡§+]+$")

# Roles that share one printed cell with the coefficient, and the roles that get their own
# printed columns (in regression tables), in printing order.
_SHARED = (Role.SE, Role.PAREN)
_OWN = (Role.T, Role.P, Role.CI_LOW, Role.CI_HIGH)
_SIDE = (Role.COEF, Role.SE, Role.PAREN, *_OWN)
_PLAIN = (Role.MEAN, Role.SD, Role.MIN, Role.MAX, Role.N, Role.COUNT, Role.PERCENT)

_HEADS = {
    Role.SE: "SE", Role.T: "t", Role.P: "p", Role.CI_LOW: "CI low", Role.CI_HIGH: "CI high",
    Role.MEAN: "Mean", Role.SD: "SD", Role.MIN: "Min", Role.MAX: "Max", Role.N: "N",
    Role.COUNT: "n", Role.PERCENT: "%",
}


def find_chrome() -> str | None:
    env = os.environ.get("TABLE_CHECK_CHROME")
    if env:
        return env
    for name in _BROWSERS:
        found = shutil.which(name)
        if found:
            return found
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            exe = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if exe.is_file():
                return str(exe)
    return None


def _esc(text: str) -> str:
    return html.escape(text)


def _cell_html(cell: Cell, layout: str) -> str:
    raw = cell.raw
    if layout == "superscript_stars" and cell.role == Role.COEF:
        m = _MARKS.search(raw)
        if m:
            return f"{_esc(raw[:m.start()])}<sup>{_esc(m.group())}</sup>"
    return _esc(raw)


class _Column:
    """One printed column of a group: a header and the roles printed in it."""

    def __init__(self, head: str, roles: tuple[Role, ...], shared: bool = False):
        self.head = head
        self.roles = roles
        self.shared = shared  # estimate and its parenthesised value on one line


def _group_columns(t: Table, group: str, layout: str) -> list[_Column]:
    present = {c.role for c in t.cells if c.col_label == group}
    if t.kind != "regression":
        return [_Column(_HEADS.get(r, ""), (r,)) for r in _PLAIN if r in present]
    est = "b" if t.notes.coef_scale == "linear" else "Estimate"
    if layout == "side_by_side":
        return [_Column(est if r == Role.COEF else _HEADS.get(r, ""), (r,))
                for r in _SIDE if r in present]
    if layout == "stacked":
        return [_Column(est, tuple(r for r in _SIDE if r in present))]
    cols = [_Column(est, (Role.COEF, *_SHARED), shared=True)]
    cols += [_Column(_HEADS[r], (r,)) for r in _OWN if r in present]
    return cols


def _body_cell(t: Table, row: str, group: str, columns: list[_Column], layout: str) -> list[str]:
    """The printed cells of one row in one group, as HTML strings."""
    shown: set[Role] = set()
    out: list[str] = []
    for col in columns:
        parts = []
        for role in col.roles:
            cell = t.get(row, group, role)
            if cell is not None:
                parts.append(_cell_html(cell, layout))
                shown.add(role)
        sep = "<br>" if layout == "stacked" and len(col.roles) > 1 else " "
        out.append(sep.join(parts))
    # A cell whose role has no column of its own (an N row, a fit row) goes first.
    extra = [_cell_html(c, layout) for c in t.cells
             if c.row_label == row and c.col_label == group and c.role not in shown]
    if extra:
        out[0] = "<br>".join([out[0], *extra]) if out[0] else "<br>".join(extra)
    return out


_CSS = """
@page { size: %(page)s; margin: %(margin)s; }
html, body { margin: 0; padding: 0; }
body { font-family: "Times New Roman", "Liberation Serif", Times, serif; color: #000;
       background: #fff; font-size: %(base)s; }
%(rot_css)s
.title { margin: 0 0 6pt 0; font-size: %(base)s; }
table { width: 100%%; border-collapse: collapse; font-size: %(base)s; }
th, td { padding: %(pad)s; vertical-align: top; }
th { font-weight: normal; text-align: center; }
td { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
th.lab { text-align: left; white-space: nowrap; }
thead th.lab { border-bottom: 0; }
thead th.lab.last { border-bottom: 1pt solid #000; }
thead tr:first-child th { border-top: 1pt solid #000; }
thead th.hd { border-bottom: 0.5pt solid #000; }
thead tr:last-child th, thead th.last { border-bottom: 1pt solid #000; }
tbody tr:last-child th, tbody tr:last-child td { border-bottom: 1pt solid #000; }
sup { font-size: 70%%; line-height: 0; }
.quote, .legend { margin: 5pt 0 0 0; font-size: %(small)s; text-align: left; }
"""


def _heads(t: Table, groups: list[str], cols: dict[str, list[_Column]], layout: str) -> str:
    two = any(len(c) > 1 for c in cols.values())
    n_rows = 1 + two + (layout == "tight_merged")
    total = sum(len(c) for c in cols.values())
    rows: list[str] = []
    stub = f'<th class="lab last" rowspan="{n_rows}"></th>'
    if layout == "tight_merged":
        rows.append(f'<tr>{stub}<th class="hd" colspan="{total}"></th></tr>')
        stub = ""
    first = []
    for g in groups:
        k = len(cols[g])
        if k > 1:
            first.append(f'<th class="hd" colspan="{k}">{_esc(g)}</th>')
        elif two:
            first.append(f'<th class="last" rowspan="2">{_esc(g)}</th>')
        else:
            first.append(f'<th colspan="1">{_esc(g)}</th>')
    rows.append(f"<tr>{stub}{''.join(first)}</tr>")
    if two:
        second = "".join(f"<th>{_esc(c.head)}</th>" for g in groups if len(cols[g]) > 1
                         for c in cols[g])
        # keep the second row aligned: single-column groups are covered by rowspan above
        rows.append(f"<tr>{second}</tr>")
    return "<thead>\n" + "\n".join(rows) + "\n</thead>"


def _legend(t: Table) -> str:
    legend = t.notes.star_legend
    if not legend:
        return ""
    marks = ", ".join(f"{m} p < {str(v)[1:] if str(v).startswith('0') else v}"
                      for m, v in sorted(legend.items(), key=lambda kv: -kv[1]))
    return f'<p class="legend">{_esc(marks)}</p>'


def render_html(st: SynthTable) -> str:
    if st.page:
        from .medical import render_page
        return render_page(st)
    t, layout = st.table, st.layout
    groups = t.cols()
    cols = {g: _group_columns(t, g, layout) for g in groups}
    body = []
    for row in t.rows():
        cells = []
        for g in groups:
            cells += [f"<td>{x}</td>" for x in _body_cell(t, row, g, cols[g], layout)]
        body.append(f'<tr><th class="lab" scope="row">{_esc(row)}</th>{"".join(cells)}</tr>')
    tight = layout == "tight_merged"
    rotated = layout == "rotated"
    rot_css = ""
    if rotated:
        rot_css = ("body { width: 297mm; height: 209mm; overflow: hidden; position: relative; }\n"
                   ".rot { position: absolute; left: 15mm; bottom: calc(100% - 15mm);"
                   " width: 180mm; transform-origin: 0 100%; transform: rotate(90deg); }")
    css = _CSS % {
        "page": "A4 landscape" if rotated else "A4 portrait",
        "margin": "0" if rotated else "20mm 18mm",
        "base": "8pt" if tight else "10.5pt",
        "small": "7pt" if tight else "8.5pt",
        "pad": "2px" if tight else "3px 9px",
        "rot_css": rot_css,
    }
    title = f"Table {t.table_id}"
    quote = f'<p class="quote">{_esc(t.notes.quote)}</p>' if t.notes.quote else ""
    legend = _legend(t) if layout == "footnote_marks" else ""
    inner = (f'<p class="title">{_esc(title)}</p>\n<table>\n{_heads(t, groups, cols, layout)}\n'
             f'<tbody>\n{chr(10).join(body)}\n</tbody>\n</table>\n{quote}\n{legend}')
    if rotated:
        inner = f'<div class="rot">\n{inner}\n</div>'
    return (f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f'<title>{_esc(title)}</title>\n<style>{css}</style>\n</head>\n'
            f'<body>\n{inner}\n</body>\n</html>\n')


def renderer_problem() -> str | None:
    """What is missing for printing, or None when the browser and pdfplumber are found."""
    missing = []
    if find_chrome() is None:
        missing.append("a Chrome or Chromium browser (set TABLE_CHECK_CHROME to its path)")
    try:
        import pdfplumber  # noqa: F401
    except ImportError:
        missing.append("pdfplumber (pip install pdfplumber)")
    return "cannot render: " + " and ".join(missing) + " not found" if missing else None


def chrome_command(chrome: str, pdf: Path, html: Path) -> list[str]:
    """The full browser command: headless printing with every network feature switched off."""
    return [chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
            "--disable-background-networking", "--disable-component-update", "--disable-sync",
            "--disable-default-apps", "--disable-extensions", "--no-first-run",
            "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND",
            f"--print-to-pdf={pdf}", Path(html).resolve().as_uri()]


def render_files(st: SynthTable, out_dir: Path) -> dict[str, Path]:
    problem = renderer_problem()
    if problem:
        raise RuntimeError(problem)
    chrome = find_chrome()
    out_dir = Path(out_dir)
    tid = st.table.table_id
    paths = {k: out_dir / k / f"{tid}.{k}" for k in ("html", "pdf", "png")}
    for p in paths.values():
        p.parent.mkdir(parents=True, exist_ok=True)
    paths["html"].write_text(render_html(st), encoding="utf-8")
    subprocess.run(chrome_command(chrome, paths["pdf"], paths["html"]),
                   check=True, timeout=60, capture_output=True)
    import pdfplumber
    with pdfplumber.open(paths["pdf"]) as pdf:
        pdf.pages[0].to_image(resolution=150).save(paths["png"])
    return paths

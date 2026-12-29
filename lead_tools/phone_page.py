"""One page for a phone: for each item a picture cut from the PDF with the quoted numbers boxed, and what it should
show. A person looks and answers; nothing here judges the paper.

python3 -m lead_tools.phone_page spec.json out.html

The spec: {"title": ..., "leads": [{"id", "heading", "pdf", "items": [{"say", "tokens": [...], "page"?}]}]}
The page is one self-contained file. <out>.report.json says for each item whether it was found.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import sys
from html import escape
from pathlib import Path

from lead_tools.crops import cut, find_item

CLOSING = "Answer with the numbers that do NOT match the picture, or say all match."

# A tap on a picture shows it at full size, to be scrolled sideways; a second tap fits it again. CSS only.
_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; --ink: #111; --paper: #fff; --rule: #bbb; }}
@media (prefers-color-scheme: dark) {{ :root {{ --ink: #eee; --paper: #111; --rule: #555; }} }}
body {{ margin: 0 auto; max-width: 40rem; padding: 12px; background: var(--paper); color: var(--ink);
  font: 17px/1.45 system-ui, -apple-system, sans-serif; overflow-wrap: break-word; }}
h1 {{ font-size: 1.3rem; }}
h2 {{ font-size: 1.1rem; border-top: 2px solid var(--rule); padding-top: 12px; }}
.item {{ margin: 0 0 28px; }}
.num {{ display: inline-block; font-weight: bold; font-size: 1.3rem; }}
label {{ display: block; overflow-x: auto; border: 1px solid var(--rule); background: #fff; cursor: zoom-in; }}
input {{ position: absolute; opacity: 0; }}
img {{ display: block; width: 100%; height: auto; }}
input:checked + label {{ cursor: zoom-out; }}
input:checked + label img {{ width: auto; max-width: none; }}
.missing {{ border: 2px dashed var(--rule); padding: 12px; }}
</style>
</head>
<body>
<h1>{title}</h1>
<p>Tap a picture to see it full size.</p>
{body}
<p>{closing}</p>
</body>
</html>
"""


def _check(spec) -> None:
    """Raise ValueError unless the spec has the shape given above."""
    def need(ok, what):
        if not ok:
            raise ValueError(f"spec: {what}")

    def texts(d, *keys):
        return isinstance(d, dict) and all(isinstance(d.get(k), str) and d[k].strip() for k in keys)

    need(texts(spec, "title") and isinstance(spec.get("leads"), list) and spec["leads"],
         "needs a title and a list of leads")
    for lead in spec["leads"]:
        need(texts(lead, "id", "heading", "pdf") and isinstance(lead.get("items"), list) and lead["items"],
             "each lead needs id, heading, pdf and a list of items")
        for item in lead["items"]:
            need(texts(item, "say"), f"each item of {lead['id']} needs say")
            tokens = item.get("tokens")
            need(isinstance(tokens, list) and tokens and all(isinstance(t, str) and t.strip() for t in tokens),
                 f"each item of {lead['id']} needs tokens, a list of strings")
            need(item.get("page") is None or type(item["page"]) is int, f"page in {lead['id']} must be a number")


def _block(number: int, pdf: str, item: dict) -> tuple[str, dict]:
    """The HTML of one item and its line of the report."""
    try:
        found = find_item(pdf, item["tokens"], item.get("page"))
    except Exception as error:      # the PDF libraries raise their own kinds; a broken file is not a "not found"
        raise ValueError(f"cannot read {pdf}: {error}") from error
    say = escape(item["say"])
    top = f'<div class="item">\n<span class="num">{number}</span>\n'
    if found is None:
        record = {"result": "not found", "page": None, "places": 0}
        return top + f'<div class="missing">Not found in the PDF by the program: {say}</div>\n</div>', record
    picture = io.BytesIO()
    cut(pdf, [found], picture)
    data = base64.b64encode(picture.getvalue()).decode("ascii")
    note = f"<br>\n<em>found in {found.count} places; this is the first</em>" if found.ambiguous else ""
    html = (f'{top}<input type="checkbox" id="zoom{number}">\n'
            f'<label for="zoom{number}"><img src="data:image/png;base64,{data}" '
            f'alt="Item {number}, PDF page {found.page}"></label>\n'
            f'<div>Should show: {say}{note}</div>\n</div>')
    return html, {"result": "ambiguous" if found.ambiguous else "found", "page": found.page, "places": found.count}


def build_page(spec: dict) -> tuple[str, dict]:
    """The HTML page and the report. Items are numbered across the whole page."""
    _check(spec)
    body, items, number = [], [], 0
    for lead in spec["leads"]:
        body.append(f"<h2>{escape(lead['heading'])}</h2>")
        for item in lead["items"]:
            number += 1
            html, record = _block(number, lead["pdf"], item)
            body.append(html)
            items.append({"number": number, "lead": lead["id"], **record})
    page = _PAGE.format(title=escape(spec["title"]), body="\n".join(body), closing=CLOSING)
    return page, {"items": items}


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="lead_tools.phone_page", description=__doc__)
    parser.add_argument("spec")
    parser.add_argument("out")
    args = parser.parse_args(argv)
    try:
        page, report = build_page(json.loads(Path(args.spec).read_text(encoding="utf-8")))
        Path(args.out).write_text(page, encoding="utf-8")
        Path(args.out + ".report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as error:
        print(f"phone_page: {error}", file=sys.stderr)
        return 1
    missing = sum(item["result"] == "not found" for item in report["items"])
    print(f"{len(report['items'])} items, {missing} not found: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

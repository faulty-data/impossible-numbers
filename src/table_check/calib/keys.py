"""Answer keys from the publisher's full text (JATS XML): each table-wrap becomes a grid, and the grid's numbers
become the printed tokens the readers are asked for.

The XML is data. Entities are refused, an author manuscript is refused, and nothing in it is followed.
Only the standard library parses it."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
from dataclasses import dataclass

MAX_KEY_BYTES = 20_000_000
MAX_SPAN = 100
MARKS = frozenset("*†‡§+#")
BLOCKS = frozenset({"p", "title", "fn", "list-item", "label", "caption", "def-item", "td", "th", "tr", "break"})
CALS_PARTS = frozenset({"tgroup", "row", "entry", "colspec"})


class KeyUnreadable(ValueError):
    """The XML cannot serve as an answer key; the message says why."""


@dataclass(frozen=True)
class KeyTable:
    label: str
    caption: str
    foot: str
    head: tuple[tuple[str, ...], ...]
    body: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class KeyToken:
    section: str
    row: str
    column: tuple[str, ...]
    printed: str


# ---------------------------------------------------------------- reading the XML

def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _namespace(tag) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


_BOMS = (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")


def _declares_entities(data: bytes) -> bool:
    return b"<!ENTITY" in data


def _not_utf8(data: bytes) -> bool:
    if data.startswith(_BOMS) or b"\x00" in data[:64]:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _name(name: str) -> str:
    return "{" + name if "}" in name else name


def _parse(data) -> ET.Element:
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_KEY_BYTES:
        raise KeyUnreadable("the XML is too large or not bytes")
    data = bytes(data)
    if _not_utf8(data):
        raise KeyUnreadable("the XML is not UTF-8")
    if _declares_entities(data):
        raise KeyUnreadable("the XML declares entities")
    builder = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True

    def refuse(*args):
        raise KeyUnreadable("the XML declares entities")
    parser.EntityDeclHandler = refuse
    parser.StartElementHandler = lambda n, a: builder.start(_name(n), {_name(k): v for k, v in a.items()})
    parser.EndElementHandler = lambda n: builder.end(_name(n))
    parser.CharacterDataHandler = builder.data
    try:
        parser.Parse(data, True)
    except expat.ExpatError as e:
        raise KeyUnreadable("not well-formed XML") from e
    return builder.close()


def _is_manuscript(root: ET.Element) -> bool:
    return any(_local(e.tag) == "article-id" and e.get("pub-id-type") == "manuscript" for e in root.iter())


MATHML = "http://www.w3.org/1998/Math/MathML"
_DOC_START, _DOC_END = "\\begin{document}", "\\end{document}"


def _formula(tex: str) -> str:
    """The formula of a tex-math text: between the document markers when it has them, without the dollar signs."""
    start, end = tex.find(_DOC_START), tex.rfind(_DOC_END)
    if start >= 0 and end > start:
        tex = tex[start + len(_DOC_START):end]
    return tex.strip().strip("$").strip()


def _one_form(el: ET.Element) -> ET.Element | None:
    """The one form of an alternatives element that is read: the first MathML, else the first tex-math."""
    for child in el:
        if _local(child.tag) == "math" and _namespace(child.tag) == MATHML:
            return child
    for child in el:
        if _local(child.tag) == "tex-math":
            return child
    return None


def _collect(el: ET.Element, out: list[str], mode: str | None) -> None:
    """Append the text of el. mode None keeps everything; "first" is a row-label column; "other" any other column.
    A formula is read once: an alternatives element gives one of its forms, a tex-math only its formula."""
    tag = _local(el.tag)
    if tag == "tex-math":
        out.append(_formula("".join(el.itertext())))
        return
    if tag == "alternatives":
        form = _one_form(el)
        if form is not None:
            _collect(form, out, mode)
        return
    if mode is not None and tag == "xref" and el.get("ref-type") in ("fn", "table-fn"):
        text = "".join(el.itertext()).strip()
        if mode != "first" and text and all(ch in MARKS for ch in text):
            out.append(text)
        return
    if mode == "first" and tag == "sup" and not any(ch.isdigit() for ch in "".join(el.itertext())):
        return
    block = tag in BLOCKS
    if block:
        out.append(" ")
    if el.text:
        out.append(el.text)
    for child in el:
        _collect(child, out, mode)
        if child.tail:
            out.append(child.tail)
    if block:
        out.append(" ")


def _text(el: ET.Element | None, mode: str | None = None) -> str:
    if el is None:
        return ""
    out: list[str] = []
    _collect(el, out, mode)
    return " ".join("".join(out).split())


def _span(cell: ET.Element, name: str) -> int:
    try:
        n = int(cell.get(name, "1"))
    except ValueError:
        return 1
    return n if 1 <= n <= MAX_SPAN else 1


def _is_cals(table: ET.Element) -> bool:
    if "oasis" in _namespace(table.tag).lower():
        return True
    return any(_local(e.tag) in CALS_PARTS for e in table.iter())


def _grid(rows: list[ET.Element], head: bool) -> list[list[str]]:
    """Lay the cells of rows into a grid, following colspan and rowspan as the rules say."""
    out: list[list[str]] = []
    pending: dict[int, list] = {}          # column -> [rows still covered, text carried]
    for tr in rows:
        cells: dict[int, str] = {}
        for col in sorted(pending):
            n, text = pending[col]
            cells[col] = text
            if n <= 1:
                del pending[col]
            else:
                pending[col][0] = n - 1
        col = 0
        for cell in tr:
            if _local(cell.tag) not in ("td", "th"):
                continue
            while col in cells:
                col += 1
            start = col
            cs, rs = _span(cell, "colspan"), _span(cell, "rowspan")
            text = _text(cell, "first" if start == 0 else "other")
            for c in range(start, start + cs):
                if c in cells:
                    continue
                cells[c] = text if (head or c == start) else ""
                if rs > 1:
                    carry = text if (not head and start == 0 and c == 0) else ""
                    pending[c] = [rs - 1, carry]
            col = start + cs
        out.append([cells.get(c, "") for c in range(max(cells) + 1)] if cells else [])
    return out


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) == name]


def jats_wraps(data) -> tuple[list[KeyTable], int, int]:
    """The XHTML tables of a JATS file, and how many table-wraps were skipped: `oasis` (any CALS/OASIS table in
    the wrap) and `more_than_one` (more than one XHTML table in the wrap). A skipped wrap gives no table at all."""
    root = _parse(data)
    if _is_manuscript(root):
        raise KeyUnreadable("an author manuscript, not the published version")
    tables: list[KeyTable] = []
    oasis = more_than_one = 0
    for wrap in root.iter():
        if _local(wrap.tag) != "table-wrap":
            continue
        found = [e for e in wrap.iter() if _local(e.tag) == "table"]
        if not found:
            continue
        if any(_is_cals(t) for t in found):
            oasis += 1
            continue
        if len(found) > 1:
            more_than_one += 1
            continue
        table = found[0]
        label = _text(next(iter(_children(wrap, "label")), None))
        caption = _text(next(iter(_children(wrap, "caption")), None))
        foot = " ".join(t for t in (_text(f) for f in _children(wrap, "table-wrap-foot")) if t)
        head_rows = [tr for th in _children(table, "thead") for tr in _children(th, "tr")]
        body_rows = [tr for tb in _children(table, "tbody") for tr in _children(tb, "tr")] + _children(table, "tr")
        head, body = _grid(head_rows, True), _grid(body_rows, False)
        width = max((len(r) for r in head + body), default=0)
        pad = lambda rows: tuple(tuple(r) + ("",) * (width - len(r)) for r in rows)
        tables.append(KeyTable(label, caption, foot, pad(head), pad(body)))
    return tables, oasis, more_than_one


def jats_tables(data) -> tuple[list[KeyTable], int]:
    """The XHTML tables and how many table-wraps were skipped for holding a CALS/OASIS table."""
    tables, oasis, _more = jats_wraps(data)
    return tables, oasis


def read_jats_tables(data) -> list[KeyTable]:
    return jats_tables(data)[0]


def jats_licence_text(data) -> str:
    """The licence text of the article: what stands under <permissions> and <license>, never a link in the body."""
    root = _parse(data)
    parts: list[str] = []
    seen: set[int] = set()
    for top in root.iter():
        if _local(top.tag) not in ("permissions", "license"):
            continue
        for e in top.iter():
            if id(e) in seen:
                continue
            seen.add(id(e))
            for name, value in e.attrib.items():
                if _local(name) == "href":
                    parts.append(value)
            if _local(e.tag) in ("license", "license_ref"):
                parts.append(" ".join("".join(e.itertext()).split()))
    return " ".join(p for p in parts if p)


# ---------------------------------------------------------------- printed tokens

_NUM = r"[-−–]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)?(?:\.[0-9]+)?"
_THOUSANDS = r"[-−–]?[1-9][0-9]{0,2}(?:,[0-9]{3})+(?:\.[0-9]+)?"
_PAIR = re.compile(r"[\[(](?!\s*" + _THOUSANDS + r"\s*[\])])\s*(" + _NUM + r")\s*[,;]\s*(" + _NUM + r")\s*[\])]")
_RANGE = re.compile(r"(?<![0-9.,])(" + _NUM + r")\s*(?:[–—]|\bto\b)\s*(" + _NUM + r")(?![0-9])")
_TOKEN = re.compile(r"[(\[]?(?:[<>≤≥]\s*)?" + _NUM + r"%?[)\]]?[*†‡§+]*")
# A minus sign set apart from its number by white space, where it cannot be a dash between two numbers: at the
# start of the cell, right after "(", or after a colon and white space ("− 0.80**", "(− 0.5)", "b: − 0.5").
_SPACED_MINUS = re.compile(r"(^\s*|\(|:\s+)([-−–])\s+(?=[0-9])")


def _has_digit(s: str) -> bool:
    return any(ch.isdigit() for ch in s)


def _balanced(token: str) -> str:
    opener = token[0] if token[0] in "([" else ""
    closer_at = next((i for i, ch in enumerate(token) if ch in ")]"), -1)
    if opener and closer_at < 0:
        token = token[1:]
    elif not opener and closer_at >= 0:
        token = token[:closer_at] + token[closer_at + 1:]
    return token


def tokenise(text: str) -> list[str]:
    found: list[tuple[int, str]] = []
    work = _SPACED_MINUS.sub(r"\1\2", text)       # the sign stays with its number
    for pattern in (_PAIR, _RANGE):
        for m in list(pattern.finditer(work)):
            a, b = m.group(1), m.group(2)
            if not (_has_digit(a) and _has_digit(b)):
                continue
            found.append((m.start(1), a))
            found.append((m.start(2), b))
            work = work[:m.start()] + " " * (m.end() - m.start()) + work[m.end():]
    for m in _TOKEN.finditer(work):
        if _has_digit(m.group()):
            found.append((m.start(), _balanced(m.group())))
    return [t for _, t in sorted(found, key=lambda p: p[0])]


_DASH_BETWEEN_DIGITS = re.compile(r"[0-9][-−–]\.?[0-9]")


def key_tokens(table: KeyTable) -> list[KeyToken]:
    width = len(table.head[0]) if table.head else (len(table.body[0]) if table.body else 0)
    paths: list[tuple[str, ...]] = []
    for c in range(width):
        path: list[str] = []
        above = None
        for row in table.head:
            cell = row[c]
            if cell and cell != above:
                path.append(cell)
            above = cell
        paths.append(tuple(path))
    out: list[KeyToken] = []
    section = ""
    for row in table.body:
        if row[0] and not any(row[1:]):
            section = row[0]
            continue
        if any(_DASH_BETWEEN_DIGITS.search(cell) for cell in row[1:]):
            raise KeyUnreadable("a cell has a range the key cannot read")
        for c in range(1, len(row)):
            for printed in tokenise(row[c]):
                out.append(KeyToken(section, row[0], paths[c] if c < len(paths) else (), printed))
    return out


def key_to_dict(table: KeyTable) -> dict:
    return {"label": table.label, "caption": table.caption, "foot": table.foot,
            "head": [list(r) for r in table.head], "body": [list(r) for r in table.body]}


def key_from_dict(d: dict) -> KeyTable:
    return KeyTable(d["label"], d["caption"], d["foot"],
                    tuple(tuple(r) for r in d["head"]), tuple(tuple(r) for r in d["body"]))

"""Page inputs for the model readers: the rendered pages, a PNG's size, a PDF's text layer."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from ..llm.ledger import SAFE_ID

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class MissingPage(FileNotFoundError):
    """A rendered page file is missing. The message names the id and the kind, never a path."""


@dataclass(frozen=True)
class PageInput:
    table_id: str
    paper_id: str
    pdf: Path
    png: Path

    @property
    def pair_id(self) -> str:
        return self.table_id


class CropsChanged(ValueError):
    """A crop or text slice no longer matches the checksum recorded when it was cut."""


@dataclass(frozen=True)
class TableInput:
    pair_id: str
    paper_id: str
    table_id: str
    pngs: tuple
    texts: tuple
    context: str | None
    png_data: tuple = ()      # the checked bytes of each crop, so what is sent is what was checked
    png_sizes: tuple = ()


def list_pages(synth_dir: Path) -> list[PageInput]:
    root = Path(synth_dir)
    pages: list[PageInput] = []
    for truth in sorted((root / "truth").glob("*.json"), key=lambda p: p.name):
        table = json.loads(truth.read_text(encoding="utf-8"))["table"]
        table_id, paper_id = table["table_id"], table["paper_id"]
        if not isinstance(table_id, str) or not SAFE_ID.fullmatch(table_id):
            raise ValueError(f"truth file {truth.name}: the table id may hold only letters, digits, "
                             "'.', '_' and '-'")
        pdf = root / "pdf" / f"{table_id}.pdf"
        png = root / "png" / f"{table_id}.png"
        for kind, path in (("pdf", pdf), ("png", png)):
            if not path.is_file():
                raise MissingPage(f"table {table_id}: the {kind} page is missing")
        pages.append(PageInput(table_id, paper_id, pdf, png))
    return pages


def png_size(path: Path) -> tuple[int, int]:
    """Width and height from the PNG header, without decoding the image."""
    with Path(path).open("rb") as f:
        head = f.read(24)
    if len(head) < 24 or not head.startswith(_PNG_SIGNATURE):
        raise ValueError("not a PNG file")
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def page_text(pdf: Path) -> str:
    """The text layer of the first page, line ends stripped, blank edges dropped."""
    import pdfplumber

    with pdfplumber.open(Path(pdf)) as doc:
        raw = doc.pages[0].extract_text(layout=True) or ""
    lines = [line.rstrip() for line in raw.splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def _kept(path: Path, expected: str, name: str) -> bytes:
    try:
        data = path.read_bytes()
    except OSError:
        raise CropsChanged(f"crops/{name} changed after it was cut") from None
    if hashlib.sha256(data).hexdigest() != expected:
        raise CropsChanged(f"crops/{name} changed after it was cut")
    return data


def _drop_one_newline(text: str) -> str:
    return text[:-1] if text.endswith("\n") else text


class CutTables(list):
    """The forwarded tables, with how many tables were left out and why."""
    not_cut = 0
    routed_out = 0
    not_routed = 0


def _bad(name: str, what: str = "is not a readable regions or routes file"):
    return ValueError(f"{name}: {what}")


def list_cut_tables(tables_dir, max_context: int | None = None, skip_papers=frozenset()) -> CutTables:
    """The tables the router forwarded, cut in full, in region-file name order then table order.

    Papers named in skip_papers are left out whole (the command says how many)."""
    from .cut import pair_id as cut_pair_id

    root = Path(tables_dir)
    items = CutTables()
    for region_file in sorted((root / "regions").glob("*.json"), key=lambda p: p.name):
        name = region_file.name
        try:
            region = json.loads(region_file.read_text(encoding="utf-8"))
            paper_id = region["paper_id"]
            if not isinstance(paper_id, str) or not SAFE_ID.fullmatch(paper_id):
                raise _bad(name, "has an unsafe paper id")
            if paper_id in skip_papers:
                continue
            context_path = root / "context" / f"{paper_id}.txt"
            context = None
            if context_path.is_file():
                context = _drop_one_newline(context_path.read_text(encoding="utf-8"))
                if max_context is not None and len(context) > max_context:
                    raise ValueError(f"context/{context_path.name} is longer than the protocol allows")
            for table in region["tables"]:
                _one_table(root, name, paper_id, table, context, items, cut_pair_id)
        except (KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeDecodeError):
            raise _bad(name) from None
    return items


def _one_table(root, name, paper_id, table, context, items, cut_pair_id):
    pair = table["pair_id"]
    if (not isinstance(pair, str) or not SAFE_ID.fullmatch(pair)
            or pair != cut_pair_id(paper_id, table["label"])):
        raise _bad(name, "has a table whose id does not match its paper and label")
    if table["cut"] != "ok":
        items.not_cut += 1
        return
    route_path = root / "routes" / f"{pair}.json"
    if not route_path.is_file():
        items.not_routed += 1
        return
    forwarded = json.loads(route_path.read_text(encoding="utf-8"))["forwarded"]
    if forwarded is not True:
        items.routed_out += 1
        return
    pngs, texts, datas, sizes = [], [], [], []
    for k, part in enumerate(table["parts"], 1):
        png = root / "crops" / f"{pair}.p{k}.png"
        txt = root / "crops" / f"{pair}.p{k}.txt"
        png_data = _kept(png, part["png_sha256"], png.name)
        data = _kept(txt, part["text_sha256"], txt.name)
        pngs.append(png)
        datas.append(png_data)
        sizes.append((int.from_bytes(png_data[16:20], "big"), int.from_bytes(png_data[20:24], "big")))
        texts.append(_drop_one_newline(data.decode("utf-8")))
    items.append(TableInput(pair, paper_id, "T" + table["label"], tuple(pngs), tuple(texts), context,
                            tuple(datas), tuple(sizes)))

"""Reads a published data file (.xlsx, .csv, .tsv) twice, by two separate pieces of code, and reduces it to series.

Nothing is compared and nothing is flagged here. Files are data: nothing in one is run, followed or fetched,
and a file never causes an exception to leave `read_file`.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import io
import os
import posixpath
import re
import stat
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .cells import BLANK, MAX_EXACT_INTEGER, Cell, float_cell, number_cell, stored_number_cell

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_ATTR = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"

_MAX_GRID_CELLS = 5_000_000  # a sheet larger than this is skipped as unreadable, never built
_MAX_MERGED_CELLS = 1_000_000  # the cells all merged ranges of a sheet may cover together
_MAX_COLUMNS = 16_384  # the widest sheet the format allows
_MAX_HEADING_ROWS = 3
_FORMATS = {".xlsx": "xlsx", ".csv": "csv", ".tsv": "tsv", ".tab": "tsv", ".dta": "dta"}


@dataclass(frozen=True)
class Limits:
    max_bytes: int = 50_000_000
    max_unpacked: int = 500_000_000


@dataclass(frozen=True)
class Series:
    sheet: str
    column: int
    first_row: int
    last_row: int
    heading: str | None
    problem: str | None
    cells: tuple
    hidden: bool


@dataclass(frozen=True)
class Sheet:
    name: str
    hidden: bool
    rows: int
    columns: int
    series: tuple
    grid: tuple = ()  # the rows of the sheet as the first reader read them: tuples of the same Cell objects


@dataclass(frozen=True)
class FileRead:
    format: str | None
    sha256: str
    sheets: tuple
    skipped: str | None


@dataclass
class RawSheet:
    name: str
    hidden: bool
    hidden_columns: set = field(default_factory=set)
    merged: list = field(default_factory=list)
    rows: list = field(default_factory=list)


class _Skip(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def column_letters(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def _column_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


# ---------------------------------------------------------------------------------------------------------------
# read_file


def read_file(path, limits: Limits = Limits()) -> FileRead:
    path = Path(path)
    sha = ""
    fmt = None
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):  # a link, a pipe or a folder is never opened
            return FileRead(None, "", (), "unreadable")
        sha = _sha256(path)
        fmt = _FORMATS.get(path.suffix.lower())
        if path.stat().st_size > limits.max_bytes:
            return FileRead(fmt, sha, (), "too_large")
        if fmt is None:
            return FileRead(None, sha, (), "format")
        if fmt == "xlsx":
            _check_workbook_archive(path, limits)
            # the direct read goes first: it is cheap, and its limits on grid and merged cells
            # refuse a sheet before the library spends time building it
            second = _xlsx_direct(path)
            first = _xlsx_library(path)
            if [s.name for s in first] != [s.name for s in second]:
                raise _Skip("unreadable")
        elif fmt == "dta":
            from . import dta  # not at the top: dta takes RawSheet and _check_grid from this module

            return FileRead(fmt, sha, dta.read_sheets(path), None)
        else:
            delimiter = "," if fmt == "csv" else "\t"
            if fmt == "csv" and _semicolon_separated(path):
                raise _Skip("delimiter")
            first, second = _csv_module(path, delimiter), _csv_split(path, delimiter)
        sheets = tuple(_build_sheet(a, b) for a, b in zip(first, second))
        return FileRead(fmt, sha, sheets, None)
    except _Skip as skip:
        return FileRead(fmt, sha, (), skip.reason)
    except Exception:
        return FileRead(fmt, sha, (), "unreadable")
    finally:
        _FIELDS.clear()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _markers() -> list:
    out = []
    for word in ("<!DOCTYPE", "<!ENTITY"):
        for enc in ("utf-8", "utf-16-le", "utf-16-be"):
            out.append(word.encode(enc))
    return out


_MARKERS = _markers()
_TAIL = max(len(m) for m in _MARKERS)


def _check_workbook_archive(path: Path, limits: Limits) -> None:
    """The three checks that must pass before either reader's parser is given the file."""
    if not zipfile.is_zipfile(path):
        raise _Skip("not_a_workbook")
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if sum(i.file_size for i in infos) > limits.max_unpacked:
            raise _Skip("unpacks_too_large")
        read_total = 0
        for info in infos:  # every member, whatever its name: a relationship can point a reader at any of them
            tail = b""
            with z.open(info) as member:
                while True:
                    chunk = member.read(1 << 20)
                    if not chunk:
                        break
                    read_total += len(chunk)
                    if read_total > limits.max_unpacked:  # a member that holds more than its directory declared
                        raise _Skip("unpacks_too_large")
                    window = tail + chunk
                    if any(m in window for m in _MARKERS):
                        raise _Skip("unexpected_xml")
                    tail = window[-_TAIL:]


def _check_grid(rows: int, columns: int) -> None:
    if rows * columns > _MAX_GRID_CELLS:
        raise _Skip("unreadable")


# ---------------------------------------------------------------------------------------------------------------
# CSV and TSV: two readers


def _decoded(path: Path) -> str:
    text = Path(path).read_bytes().decode("utf-8", errors="replace")
    return text[1:] if text.startswith("﻿") else text


_SPLIT_NUMBER = re.compile(r"[0-9];[+-]?[0-9.]")


def _semicolon_separated(path: Path) -> bool:
    """True when any line of a .csv suggests its fields are separated by semicolons.

    Such files usually write decimals with a comma, so splitting them on commas would cut numbers in two.
    A line with more semicolons than commas, or a digit, a semicolon and a number side by side, is enough.
    """
    for line in _decoded(path).splitlines():
        if line.count(";") > line.count(",") or _SPLIT_NUMBER.search(line):
            return True
    return False


_FIELDS: dict = {}  # field text to its cell, for one file: a value seen again costs no new memory


def _field_cell(text: str) -> Cell:
    cell = _FIELDS.get(text)
    if cell is None:
        if text.strip(" ") == "":
            cell = BLANK
        else:
            number = number_cell(text)
            cell = number if number is not None else Cell("text", text, None)
        _FIELDS[text] = cell
    return cell


def _pad(rows: list) -> list:
    width = max((len(r) for r in rows), default=0)
    _check_grid(len(rows), width)
    return [r + [BLANK] * (width - len(r)) for r in rows]


def _csv_module(path, delimiter):
    path = Path(path)
    reader = csv.reader(io.StringIO(_decoded(path), newline=""), delimiter=delimiter)
    rows = [[_field_cell(f) for f in record] for record in reader]
    return [RawSheet(path.name, False, set(), [], _pad(rows))]


def _csv_split(path, delimiter):
    path = Path(path)
    lines = _decoded(path).split("\n")
    lines = [line[:-1] if line.endswith("\r") else line for line in lines]
    while lines and lines[-1] == "":
        lines.pop()
    rows = [[_field_cell(f) for f in line.split(delimiter)] for line in lines]
    return [RawSheet(path.name, False, set(), [], _pad(rows))]


# ---------------------------------------------------------------------------------------------------------------
# .xlsx: the library, and the direct read


def _library_cell(c) -> Cell:
    kind = getattr(c, "data_type", "n")
    value = getattr(c, "value", None)
    if kind == "f":
        return Cell("formula", "", None)
    if kind == "e":
        return Cell("other", "", None)
    if value is None:
        return BLANK
    if isinstance(value, bool):
        return Cell("other", "", None)
    if isinstance(value, int):
        return float_cell(float(value)) if abs(value) <= MAX_EXACT_INTEGER else Cell("other", "", None)
    if isinstance(value, float):
        return float_cell(value)
    if isinstance(value, str):
        return BLANK if value == "" else Cell("text", value, None)
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return Cell("other", value.isoformat(), None)
    return Cell("other", "", None)


def _xlsx_library(path):
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=False, keep_links=False)
    try:
        sheets = []
        for ws in wb.worksheets:
            max_r, max_c = ws.max_row or 0, ws.max_column or 0
            if max_r == 1 and max_c == 1 and getattr(ws._cells.get((1, 1)), "value", None) is None:
                max_r = max_c = 0
            _check_grid(max_r, max_c)
            rows = [[BLANK] * max_c for _ in range(max_r)]
            for (r, col), c in list(ws._cells.items()):  # only the cells the file holds, not every position
                if r <= max_r and col <= max_c:
                    rows[r - 1][col - 1] = _library_cell(c)
            hidden_columns = set()
            for key, dim in ws.column_dimensions.items():
                if dim.hidden:
                    low = dim.min if dim.min is not None else openpyxl.utils.column_index_from_string(key)
                    high = dim.max if dim.max is not None else low
                    hidden_columns.update(range(max(low, 1) - 1, min(high, _MAX_COLUMNS)))
            merged = [(r.min_row - 1, r.min_col - 1, r.max_row - 1, r.max_col - 1) for r in ws.merged_cells.ranges]
            sheets.append(RawSheet(ws.title, ws.sheet_state != "visible", hidden_columns, merged, rows))
        return sheets
    finally:
        wb.close()


def _text_of(element) -> str:
    """All text of an <si> or <is> element, leaving out phonetic runs."""
    parts = []

    def walk(node):
        for child in node:
            tag = child.tag
            if tag == _MAIN + "rPh":
                continue
            if tag == _MAIN + "t":
                parts.append(child.text or "")
            else:
                walk(child)

    walk(element)
    return "".join(parts)


_CELL_REF = re.compile(r"([A-Za-z]+)([0-9]+)")


def _range_bounds(ref: str):
    parts = ref.split(":")
    first = _CELL_REF.fullmatch(parts[0].replace("$", ""))
    last = _CELL_REF.fullmatch(parts[-1].replace("$", ""))
    if first is None or last is None:
        raise ValueError("bad range")
    return (int(first.group(2)) - 1, _column_index(first.group(1).upper()),
            int(last.group(2)) - 1, _column_index(last.group(1).upper()))


def _xlsx_direct(path):
    with zipfile.ZipFile(path) as z:
        workbook = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels.iter(_PKG_REL + "Relationship")}
        # a chart sheet holds no cells, and the library leaves it out of its worksheets
        charts = {r.get("Id") for r in rels.iter(_PKG_REL + "Relationship") if "chartsheet" in r.get("Type", "")}
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(_MAIN + "si"):
                shared.append(_text_of(si))
        sheets = []
        for tag in workbook.iter(_MAIN + "sheet"):
            if tag.get(_REL_ATTR) in charts:
                continue
            target = targets[tag.get(_REL_ATTR)]
            part = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
            sheets.append(_direct_sheet(ET.fromstring(z.read(part)), tag.get("name"),
                                        tag.get("state", "visible") != "visible", shared))
        return sheets


def _direct_sheet(root, name: str, hidden: bool, shared: list) -> RawSheet:
    grid = {}
    top = left = 0
    max_r = max_c = 0
    next_row = 0
    for row in root.iter(_MAIN + "row"):
        r_attr = row.get("r")
        row_index = int(r_attr) - 1 if r_attr else next_row
        next_row = row_index + 1
        next_col = 0
        for c in row.iter(_MAIN + "c"):
            ref = c.get("r")
            if ref:
                m = _CELL_REF.fullmatch(ref)
                if m is None:
                    raise ValueError("bad cell reference")
                r, col = int(m.group(2)) - 1, _column_index(m.group(1).upper())
            else:
                r, col = row_index, next_col
            next_col = col + 1
            cell = _direct_cell(c, shared)
            if cell is not BLANK:
                grid[(r, col)] = cell
            max_r, max_c = max(max_r, r + 1), max(max_c, col + 1)
    merged = [_range_bounds(m.get("ref")) for m in root.iter(_MAIN + "mergeCell")]
    for (r1, c1, r2, c2) in merged:
        max_r, max_c = max(max_r, r2 + 1), max(max_c, c2 + 1)
    for (r, col), rng in _merged_index(merged).items():
        if (r, col) != (rng[0], rng[1]):
            grid.pop((r, col), None)
    _check_grid(max_r, max_c)
    rows = [[BLANK] * max_c for _ in range(max_r)]
    for (r, col), cell in grid.items():
        rows[r][col] = cell
    hidden_columns = set()
    for col in root.iter(_MAIN + "col"):
        if col.get("hidden") in ("1", "true"):
            low = int(col.get("min"))
            high = int(col.get("max", low))
            hidden_columns.update(range(max(low, 1) - 1, min(high, _MAX_COLUMNS)))
    return RawSheet(name, hidden, hidden_columns, merged, rows)


def _direct_cell(c, shared: list) -> Cell:
    if c.find(_MAIN + "f") is not None:
        return Cell("formula", "", None)
    kind = c.get("t")
    v = c.find(_MAIN + "v")
    if kind == "inlineStr":
        inline = c.find(_MAIN + "is")
        text = _text_of(inline) if inline is not None else ""
        return BLANK if text == "" else Cell("text", text, None)
    if kind in ("b", "e"):
        return Cell("other", "", None)
    if v is None:
        return BLANK
    if kind == "s":
        text = shared[int(v.text)]
        return BLANK if text == "" else Cell("text", text, None)
    if kind == "str":
        text = v.text or ""
        return BLANK if text == "" else Cell("text", text, None)
    if kind is None or kind == "n":
        return stored_number_cell(v.text or "")
    return Cell("other", "", None)


# ---------------------------------------------------------------------------------------------------------------
# From grid to series


def _merged_index(merged: list) -> dict:
    """Each cell covered by a merged range, mapped to the first range that covers it."""
    if sum((r2 - r1 + 1) * (c2 - c1 + 1) for r1, c1, r2, c2 in merged) > _MAX_MERGED_CELLS:
        raise _Skip("unreadable")
    index = {}
    for rng in merged:
        for r in range(rng[0], rng[2] + 1):
            for c in range(rng[1], rng[3] + 1):
                index.setdefault((r, c), rng)
    return index


def _build_sheet(first: RawSheet, second: RawSheet) -> Sheet:
    rows = first.rows
    columns = len(rows[0]) if rows else 0
    index = _merged_index(first.merged)
    # what the two readers say about the sheet itself must agree too, or every series of it is set aside
    same_layout = (first.hidden == second.hidden and set(first.hidden_columns) == set(second.hidden_columns)
                   and sorted(first.merged) == sorted(second.merged))
    series = []
    for column in range(columns):
        for first_row, last_row in _runs(rows, column):
            series.append(_make_series(first, second, index, same_layout, column, first_row, last_row))
    return Sheet(first.name, first.hidden, len(rows), columns, tuple(series), tuple(tuple(r) for r in rows))


def _runs(rows: list, column: int) -> list:
    runs = []
    start = last = None
    count = 0

    def close():
        if start is not None and count >= 2:
            runs.append((start, last))

    for r, row in enumerate(rows):
        kind = row[column].kind
        if kind in ("number", "formula"):
            if start is None:
                start = r
            last = r
            count += 1
        elif kind == "blank":
            continue
        else:
            close()
            start = last = None
            count = 0
    close()
    return runs


def _label(rows: list, index: dict, r: int, c: int):
    """(text, "own" or "group", the merged range covering the cell or None, cell positions read) or None.

    A cell inside a merged range wider than one column is always a group label, its top-left cell included.
    """
    cell = rows[r][c]
    rng = index.get((r, c))
    if rng is not None:
        top = rows[rng[0]][rng[1]]
        if top.kind != "text":
            return None
        wide = rng[3] > rng[1]
        return top.text, ("group" if wide else "own"), rng, [(r, c), (rng[0], rng[1])]
    if cell.kind == "text":
        return cell.text, "own", None, [(r, c)]
    return None


def _heading(rows: list, index: dict, column: int, first_row: int):
    """(heading or None, problem or None, positions of the cells the heading was read from)."""
    read = []
    if first_row == 0:
        return None, "no_heading", read
    above = _label(rows, index, first_row - 1, column)
    read.append((first_row - 1, column))
    if above is None:
        return None, "no_heading", read
    if above[1] == "group":
        read.extend(above[3])
        return None, "merged_heading", read
    labels = []
    used = set()
    for step in range(1, _MAX_HEADING_ROWS + 1):
        r = first_row - step
        if r < 0:
            break
        read.append((r, column))
        got = _label(rows, index, r, column)
        if got is None:
            break
        text, _, rng, positions = got
        if rng is not None:
            if rng in used:
                continue
            used.add(rng)
        read.extend(positions)
        labels.append(text)
    return " | ".join(reversed(labels)), None, read


def _make_series(first: RawSheet, second: RawSheet, index: dict, same_layout: bool, column: int, first_row: int,
                 last_row: int) -> Series:
    rows = first.rows
    cells = tuple(rows[r][column] for r in range(first_row, last_row + 1))
    heading, heading_problem, read = _heading(rows, index, column, first_row)
    checked = [(r, column) for r in range(first_row, last_row + 1)] + read
    problem = None
    if not same_layout or any(_cell_at(first.rows, r, c) != _cell_at(second.rows, r, c) for r, c in checked):
        problem = "readers_disagree"
    elif any(c.kind == "formula" for c in cells):
        problem = "formula"
    else:
        problem = heading_problem
    hidden = first.hidden or column in first.hidden_columns
    return Series(first.name, column, first_row, last_row, heading, problem, cells, hidden)


def _cell_at(rows: list, r: int, c: int) -> Cell:
    if 0 <= r < len(rows) and 0 <= c < len(rows[r]):
        return rows[r][c]
    return BLANK

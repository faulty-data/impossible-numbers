"""Stata .dta files, read twice: by `struct` alone (reader A) and by `pandas.read_stata` (reader B).

Each reader returns a list holding one `reader.RawSheet` named "data": row 0 holds the variable names as text cells,
row i holds observation i. Value labels, display formats and variable labels are not used (rule F5). Nothing in a file
is run or followed. Whatever the header claims is checked against the file's size before anything is allocated.
"""
from __future__ import annotations

import gc
import math
import struct
from pathlib import Path

from .cells import BLANK, Cell, float_cell
from .reader import RawSheet, _build_sheet, _check_grid, _Skip

OLD_VERSIONS = (113, 114, 115)
TAGGED_VERSIONS = (117, 118, 119)
_FLOAT_MISSING = 1.701e38  # above this a 4-byte float is one of Stata's missing codes
_DOUBLE_MISSING = 8.988e307
_BYTE_MAX, _INT_MAX, _LONG_MAX = 100, 32740, 2147483620
_OLD_FIXED = {251: ("b", 1, "byte"), 252: ("h", 2, "int"), 253: ("i", 4, "long"), 254: ("f", 4, "float"),
              255: ("d", 8, "double")}
_NEW_FIXED = {65530: 251, 65529: 252, 65528: 253, 65527: 254, 65526: 255}
_STRL = "strL"
_OTHER = Cell("other", "", None)


# ---------------------------------------------------------------------------------------------------------------
# values to cells (rules F5.4 to F5.7), shared by both readers

def _whole_cell(kind: str):
    limit = {"byte": _BYTE_MAX, "int": _INT_MAX, "long": _LONG_MAX}[kind]

    def make(v) -> Cell:
        return BLANK if v > limit else float_cell(float(v))
    return make


def _float32_cell(x: float) -> Cell:
    if not math.isfinite(x):
        return _OTHER
    if x > _FLOAT_MISSING:
        return BLANK
    if x == 0:
        return float_cell(0.0)
    for digits in range(1, 10):
        y = float(f"{x:.{digits}g}")
        try:
            if struct.unpack("f", struct.pack("f", y))[0] == x:
                return float_cell(y)
        except OverflowError:
            continue
    return float_cell(x)


def _double_cell(x: float) -> Cell:
    if not math.isfinite(x):
        return _OTHER
    return BLANK if x > _DOUBLE_MISSING else float_cell(x)


def _text_cell(text: str) -> Cell:
    text = text.rstrip("\0")
    return BLANK if text == "" else Cell("text", text, None)


def _numeric_maker(kind: str):
    if kind in ("byte", "int", "long"):
        return _whole_cell(kind)
    return _float32_cell if kind == "float" else _double_cell


def _decoder(version: int):
    def decode(raw: bytes) -> Cell:
        text = raw.rstrip(b"\0")
        if not text:
            return BLANK
        return Cell("text", text.decode("utf-8", errors="replace") if version >= 118 else text.decode("latin-1"),
                    None)
    return decode


def _names_row(names: list) -> list:
    return [Cell("text", n, None) if n else BLANK for n in names]


def _sheet(names: list, columns: list) -> RawSheet:
    """columns: one list of cells per variable, all of the same length."""
    rows = [_names_row(names)]
    rows.extend(map(list, zip(*columns)) if columns else [])
    return RawSheet("data", False, set(), [], rows)


def _map_column(values, make) -> list:
    """Each distinct value is turned into a cell once."""
    table = {v: make(v) for v in set(values)}
    return [table[v] for v in values]


# ---------------------------------------------------------------------------------------------------------------
# reader A: struct only

class _Layout:
    def __init__(self):
        self.order = "<"
        self.version = 0
        self.nobs = 0
        self.names: list = []
        self.kinds: list = []      # "byte", "int", "long", "float", "double", "strL" or the width of a string
        self.data_start = 0
        self.data_end = 0
        self.strls: tuple | None = None   # (start, end) of the strls section, tagged versions only

    @property
    def width(self) -> int:
        return sum(_kind_width(k) for k in self.kinds)


def _kind_width(kind) -> int:
    if isinstance(kind, int):
        return kind
    return {"byte": 1, "int": 2, "long": 4, "float": 4, "double": 8, _STRL: 8}[kind]


def _name(raw: bytes, version: int) -> str:
    raw = raw.split(b"\0", 1)[0]
    return raw.decode("utf-8" if version >= 118 else "latin-1", errors="replace")


def read_sheets(path) -> tuple:
    """Both readers, then the existing `_build_sheet`. Millions of cells are made and kept, and the cycle collector
    would scan them again and again for nothing, so it is paused for the duration."""
    was_on = gc.isenabled()
    gc.disable()
    try:
        first = read_a(path)  # its header checks come first: pandas is given only a file that passed them
        second = read_b(path)
        return tuple(_build_sheet(a, b) for a, b in zip(first, second))
    finally:
        if was_on:
            gc.enable()


def read_a(path) -> list:
    blob = Path(path).read_bytes()
    layout = _parse_header(blob)
    return [_sheet(layout.names, _a_columns(blob, layout))]


def _parse_header(blob: bytes) -> _Layout:
    if blob.startswith(b"<stata_dta>"):
        return _parse_tagged(blob)
    if len(blob) >= 4 and 100 <= blob[0] <= 116 and blob[1] in (1, 2) and blob[2] == 1:
        if blob[0] not in OLD_VERSIONS:
            raise _Skip("format")
        return _parse_old(blob)
    raise _Skip("unreadable")


def _parse_old(blob: bytes) -> _Layout:
    lay = _Layout()
    lay.version = blob[0]
    lay.order = ">" if blob[1] == 1 else "<"
    if len(blob) < 109:
        raise _Skip("unreadable")
    nvar, nobs = struct.unpack_from(lay.order + "hi", blob, 4)
    if nvar < 0 or nobs < 0:
        raise _Skip("unreadable")
    fmt_size = 12 if lay.version == 113 else 49
    pos = 109
    fixed = nvar * (1 + 33 + fmt_size + 33 + 81) + (nvar + 1) * 2 + 5
    if pos + fixed > len(blob):
        raise _Skip("unreadable")
    kinds = []
    for code in blob[pos:pos + nvar]:
        if 1 <= code <= 244:
            kinds.append(code)
        elif code in _OLD_FIXED:
            kinds.append(_OLD_FIXED[code][2])
        else:
            raise _Skip("unreadable")
    pos += nvar
    lay.names = [_name(blob[pos + 33 * i:pos + 33 * (i + 1)], lay.version) for i in range(nvar)]
    pos += nvar * 33
    pos += (nvar + 1) * 2 + nvar * fmt_size + nvar * 33 + nvar * 81
    while True:  # expansion fields: a type byte and a length, ended by a zero type
        if pos + 5 > len(blob):
            raise _Skip("unreadable")
        kind, length = struct.unpack_from(lay.order + "Bi", blob, pos)
        pos += 5
        if kind == 0:
            break
        if length < 0 or pos + length > len(blob):
            raise _Skip("unreadable")
        pos += length
    lay.kinds, lay.nobs = kinds, nobs
    lay.data_start = pos
    lay.data_end = len(blob)
    return _checked(lay, nvar)


def _checked(lay: _Layout, nvar: int) -> _Layout:
    if nvar == 0:
        lay.nobs = 0
    _check_grid(lay.nobs + 1, nvar)
    if lay.width * lay.nobs > lay.data_end - lay.data_start:
        raise _Skip("unreadable")
    return lay


def _parse_tagged(blob: bytes) -> _Layout:
    lay = _Layout()
    prefix = b"<stata_dta><header><release>"
    if not blob.startswith(prefix) or blob[len(prefix) + 3:len(prefix) + 3 + 10] != b"</release>":
        raise _Skip("unreadable")
    digits = blob[len(prefix):len(prefix) + 3]
    if not digits.isdigit():
        raise _Skip("unreadable")
    lay.version = int(digits)
    if lay.version not in TAGGED_VERSIONS:
        raise _Skip("format")
    pos = len(prefix) + 3 + 10

    def expect(tag: bytes) -> None:
        nonlocal pos
        if blob[pos:pos + len(tag)] != tag:
            raise _Skip("unreadable")
        pos += len(tag)

    expect(b"<byteorder>")
    code = blob[pos:pos + 3]
    if code not in (b"LSF", b"MSF"):
        raise _Skip("unreadable")
    lay.order = "<" if code == b"LSF" else ">"
    pos += 3
    expect(b"</byteorder><K>")
    k_size = 4 if lay.version == 119 else 2
    n_size = 4 if lay.version == 117 else 8
    if pos + k_size + 4 + 3 + n_size > len(blob):
        raise _Skip("unreadable")
    nvar = int.from_bytes(blob[pos:pos + k_size], "little" if lay.order == "<" else "big")
    pos += k_size
    expect(b"</K><N>")
    lay.nobs = int.from_bytes(blob[pos:pos + n_size], "little" if lay.order == "<" else "big")
    pos += n_size
    expect(b"</N><label>")
    l_size = 2 if lay.version >= 118 else 1
    if pos + l_size > len(blob):
        raise _Skip("unreadable")
    pos += l_size + int.from_bytes(blob[pos:pos + l_size], "little" if lay.order == "<" else "big")
    expect(b"</label><timestamp>")
    if pos + 1 > len(blob):
        raise _Skip("unreadable")
    pos += 1 + blob[pos]
    expect(b"</timestamp></header><map>")
    if pos + 14 * 8 + len(b"</map>") > len(blob):
        raise _Skip("unreadable")
    offsets = struct.unpack_from(lay.order + "Q" * 14, blob, pos)
    if any(a > b for a, b in zip(offsets, offsets[1:])) or offsets[-1] > len(blob):
        raise _Skip("unreadable")
    wide = lay.version >= 118
    name_size = 129 if wide else 33
    types_at = offsets[2] + len(b"<variable_types>")
    names_at = offsets[3] + len(b"<varnames>")
    if (blob[offsets[2]:types_at] != b"<variable_types>" or blob[offsets[3]:names_at] != b"<varnames>"
            or blob[offsets[9]:offsets[9] + 6] != b"<data>" or blob[offsets[10]:offsets[10] + 7] != b"<strls>"):
        raise _Skip("unreadable")
    if (types_at + nvar * 2 > offsets[3] or names_at + nvar * name_size > offsets[4]):
        raise _Skip("unreadable")
    kinds = []
    for (code,) in struct.iter_unpack(lay.order + "H", blob[types_at:types_at + nvar * 2]):
        if 1 <= code <= 2045:
            kinds.append(code)
        elif code == 32768:
            kinds.append(_STRL)
        elif code in _NEW_FIXED:
            kinds.append(_OLD_FIXED[_NEW_FIXED[code]][2])
        else:
            raise _Skip("unreadable")
    lay.kinds = kinds
    lay.names = [_name(blob[names_at + name_size * i:names_at + name_size * (i + 1)], lay.version)
                 for i in range(nvar)]
    lay.data_start = offsets[9] + len(b"<data>")
    lay.data_end = offsets[10] - len(b"</data>")
    if lay.data_end < lay.data_start:
        raise _Skip("unreadable")
    lay.strls = (offsets[10] + len(b"<strls>"), offsets[11] - len(b"</strls>"))
    return _checked(lay, nvar)


def _a_columns(blob: bytes, lay: _Layout) -> list:
    nvar, nobs = len(lay.kinds), lay.nobs
    if nvar == 0 or nobs == 0:
        return [[] for _ in range(nvar)]
    fmt = lay.order
    for kind in lay.kinds:
        if isinstance(kind, int):
            fmt += f"{kind}s"
        elif kind == _STRL:
            fmt += "8s"
        else:
            fmt += {"byte": "b", "int": "h", "long": "i", "float": "f", "double": "d"}[kind]
    end = lay.data_start + lay.width * nobs
    columns = [[] for _ in range(nvar)]
    for row in struct.iter_unpack(fmt, memoryview(blob)[lay.data_start:end]):
        for column, value in zip(columns, row):
            column.append(value)
    strls = None
    out = []
    for kind, values in zip(lay.kinds, columns):
        if isinstance(kind, int):
            out.append(_map_column(values, _decoder(lay.version)))
        elif kind == _STRL:
            if strls is None:
                strls = _read_strls(blob, lay)
            out.append(_map_column(values, lambda raw: _strl_cell(raw, strls, lay)))
        else:
            out.append(_map_column(values, _numeric_maker(kind)))
    return out


def _strl_key(raw: bytes, lay: _Layout):
    if lay.version == 117:
        return struct.unpack(lay.order + "II", raw)
    (q,) = struct.unpack(lay.order + "Q", raw)
    v_bytes = 2 if lay.version == 118 else 3
    if lay.order == "<":
        return q & ((1 << (8 * v_bytes)) - 1), q >> (8 * v_bytes)
    return q >> (8 * (8 - v_bytes)), q & ((1 << (8 * (8 - v_bytes))) - 1)


def _strl_cell(raw: bytes, strls: dict, lay: _Layout) -> Cell:
    key = _strl_key(raw, lay)
    if key == (0, 0):
        return BLANK
    return strls.get(key, _OTHER)


def _read_strls(blob: bytes, lay: _Layout) -> dict:
    """(v, o) to cell, from the strls section. A section that stops making sense ends the table there."""
    if lay.strls is None:
        return {}
    pos, end = lay.strls
    o_size = 4 if lay.version == 117 else 8
    head = 3 + 4 + o_size + 1 + 4
    table = {}
    decode = _decoder(lay.version)
    while pos + head <= end and blob[pos:pos + 3] == b"GSO":
        v = int.from_bytes(blob[pos + 3:pos + 7], "little" if lay.order == "<" else "big")
        o = int.from_bytes(blob[pos + 7:pos + 7 + o_size], "little" if lay.order == "<" else "big")
        kind = blob[pos + 7 + o_size]
        length = int.from_bytes(blob[pos + 8 + o_size:pos + head], "little" if lay.order == "<" else "big")
        pos += head
        if pos + length > end:
            break
        table[(v, o)] = decode(blob[pos:pos + length]) if kind == 130 else _OTHER
        pos += length
    return table


# ---------------------------------------------------------------------------------------------------------------
# reader B: pandas

def read_b(path) -> list:
    try:
        import pandas
    except ImportError:
        raise _Skip("second_reader_missing") from None
    with pandas.read_stata(path, convert_dates=False, convert_categoricals=False, convert_missing=True,
                           preserve_dtypes=True, order_categoricals=False, iterator=True) as stata:
        frame = stata.read()
        declared = list(getattr(stata, "_typlist", []) or [])
    names = [str(c) for c in frame.columns]
    columns = []
    for i in range(len(names)):
        code = declared[i] if i < len(declared) else None
        columns.append(_b_column(frame.iloc[:, i], code, pandas))
    return [_sheet(names, columns)]


_B_KINDS = {"b": "byte", "h": "int", "l": "long", "f": "float", "d": "double"}


def _b_column(series, code, pandas) -> list:
    values = series.tolist()
    if isinstance(code, int) or code == "Q":
        return _map_column_any(values, _b_text)
    kind = _B_KINDS.get(code)
    if kind is None:  # the reader did not say: go by what it returned
        kind = "float" if str(series.dtype) == "float32" else "double"
    make = _numeric_maker(kind)
    missing = pandas.io.stata.StataMissingValue

    def cell(v):
        if isinstance(v, missing):
            return BLANK
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return _OTHER
        if v != v:
            return _OTHER
        return make(v)
    return _map_column_any(values, cell)


def _b_text(v) -> Cell:
    return _text_cell(v) if isinstance(v, str) else _OTHER


def _map_column_any(values, make) -> list:
    """As _map_column, for values that may not be hashable (a pandas missing value) or may be NaN."""
    cache: dict = {}
    out = []
    for v in values:
        key = (type(v), v) if type(v) in (int, float, str) and v == v else None
        cell = cache.get(key) if key is not None else None
        if cell is None:
            cell = make(v)
            if key is not None:
                cache[key] = cell
        out.append(cell)
    return out

"""A small Stata .dta writer for the Data Check tests, standard library only, written from the published format
description (`help dta`) and without `data_check.dta`.

It writes versions 113 to 115 (old, binary header) and 117 to 119 (tagged sections), either byte order, with
byte, int, long, float, double, fixed strings, extended missing codes (.a to .z) and strL (117 and later).
`version` may be any number: below 117 the old layout is written, from 117 on the tagged layout.
"""
from __future__ import annotations

import struct
from pathlib import Path

_OLD_CODES = {"byte": 251, "int": 252, "long": 253, "float": 254, "double": 255}
_NEW_CODES = {"byte": 65530, "int": 65529, "long": 65528, "float": 65527, "double": 65526, "strL": 32768}
_FIXED = {"byte": ("b", 1), "int": ("h", 2), "long": ("i", 4), "float": ("f", 4), "double": ("d", 8)}
_LIMITS = {"byte": (-127, 100), "int": (-32767, 32740), "long": (-2147483647, 2147483620)}
_MISSING_BASE = {"byte": 101, "int": 32741, "long": 2147483621}


def missing_index(code) -> int | None:
    """None -> 0 ('.'), '.a' to '.z' -> 1 to 26; anything else is not a missing code."""
    if code is None or code == ".":
        return 0
    if isinstance(code, str) and len(code) == 2 and code[0] == "." and "a" <= code[1] <= "z":
        return ord(code[1]) - 96
    return None


def _pack_value(kind: str, value, order: str) -> bytes:
    k = missing_index(value) if (value is None or (isinstance(value, str) and value.startswith("."))) else None
    if kind in _MISSING_BASE:
        if k is not None:
            value = _MISSING_BASE[kind] + k
        low, high = _LIMITS[kind]
        if not (low <= value <= _MISSING_BASE[kind] + 26):
            raise ValueError(f"{value} does not fit {kind}")
        return struct.pack(order + _FIXED[kind][0], value)
    if kind == "float":
        if k is not None:
            return struct.pack(order + "I", 0x7F000000 + k * 0x800)
        return struct.pack(order + "f", value)
    if kind == "double":
        if k is not None:
            return struct.pack(order + "Q", 0x7FE0000000000000 + (k << 40))
        return struct.pack(order + "d", value)
    raise ValueError(kind)


def _fixed_width(kind: str) -> int:
    if kind.startswith("str") and kind != "strL":
        return int(kind[3:])
    return _FIXED[kind][1]


def _padded(text: str, size: int) -> bytes:
    raw = text.encode("ascii")
    assert len(raw) < size
    return raw + b"\0" * (size - len(raw))


def write_dta(path, columns, version: int = 118, byteorder: str = "<", claim_obs: int | None = None) -> Path:
    """columns: list of (name, kind, values). kind is "byte", "int", "long", "float", "double", "strL" or "strN".
    values: numbers, None (the missing '.'), ".a" to ".z", or text for strings. claim_obs: the observation count
    written in the header in place of the real one (the data stay as they are)."""
    path = Path(path)
    order = byteorder
    nvar = len(columns)
    nobs = len(columns[0][2]) if columns else 0
    assert all(len(c[2]) == nobs for c in columns)
    if version < 117:
        blob = _old(columns, version, order, nvar, nobs, claim_obs)
    else:
        blob = _new(columns, version, order, nvar, nobs, claim_obs)
    path.write_bytes(blob)
    return path


def _text_bytes(text: str, version: int) -> bytes:
    return text.encode("utf-8" if version >= 118 else "latin-1")


def _row_bytes(columns, i, version, order, strl_index=None) -> bytes:
    out = []
    for name, kind, values in columns:
        v = values[i]
        if kind == "strL":
            out.append(strl_index(v))
        elif kind.startswith("str"):
            raw = _text_bytes(v, version)
            size = int(kind[3:])
            assert len(raw) <= size
            out.append(raw + b"\0" * (size - len(raw)))
        else:
            out.append(_pack_value(kind, v, order))
    return b"".join(out)


def _old(columns, version, order, nvar, nobs, claim_obs) -> bytes:
    fmt_width = 12 if version == 113 else 49
    head = struct.pack("BBBB", version, 1 if order == ">" else 2, 1, 0)
    head += struct.pack(order + "hi", nvar, nobs if claim_obs is None else claim_obs)
    head += _padded("test file", 81) + _padded("20 Dec 2026 10:00", 18)
    types = bytes(_OLD_CODES[k] if k in _OLD_CODES else int(k[3:]) for _, k, _ in columns)
    names = b"".join(_padded(n, 33) for n, _, _ in columns)
    sortlist = struct.pack(order + "h" * (nvar + 1), *([0] * (nvar + 1)))
    fmts = b"".join(_padded("%9.0g" if k in _OLD_CODES else f"%{k[3:]}s", fmt_width) for _, k, _ in columns)
    lbls = b"".join(_padded("", 33) for _ in columns)
    vlabs = b"".join(_padded("", 81) for _ in columns)
    expansion = struct.pack(order + "Bi", 0, 0)
    data = b"".join(_row_bytes(columns, i, version, order) for i in range(nobs))
    value_labels = b""
    return head + types + names + sortlist + fmts + lbls + vlabs + expansion + data + value_labels


def _new(columns, version, order, nvar, nobs, claim_obs) -> bytes:
    wide = version >= 118
    name_size = 129 if wide else 33
    fmt_size = 57 if wide else 49
    label_size = 321 if wide else 81
    k_fmt = "I" if version >= 119 else "H"
    n_fmt = "Q" if version >= 118 else "I"
    sort_fmt = "I" if version >= 119 else "H"
    tag = lambda t, body: f"<{t}>".encode() + body + f"</{t}>".encode()  # noqa: E731

    # strL: a table of (v, o) -> text, v is the variable number from 1, o the order of appearance from 1
    gso = []
    pointer = {}

    def strl_pointer_factory(col_index):
        def make(value):
            if value == "":
                v, o = 0, 0
            else:
                key = (col_index + 1, value)
                if key not in pointer:
                    pointer[key] = len([1 for k in pointer if k[0] == col_index + 1]) + 1
                    gso.append((col_index + 1, pointer[key], value))
                v, o = col_index + 1, pointer[key]
            return _pack_pointer(v, o, version, order)
        return make

    makers = {i: strl_pointer_factory(i) for i, (_, k, _) in enumerate(columns) if k == "strL"}
    rows = []
    for r in range(nobs):
        parts = []
        for i, (name, kind, values) in enumerate(columns):
            v = values[r]
            if kind == "strL":
                parts.append(makers[i](v))
            elif kind.startswith("str"):
                raw = _text_bytes(v, version)
                size = int(kind[3:])
                assert len(raw) <= size
                parts.append(raw + b"\0" * (size - len(raw)))
            else:
                parts.append(_pack_value(kind, v, order))
        rows.append(b"".join(parts))
    data_body = b"".join(rows)

    release = tag("release", str(version).encode())
    byteorder = tag("byteorder", b"MSF" if order == ">" else b"LSF")
    k_tag = tag("K", struct.pack(order + k_fmt, nvar))
    n_tag = tag("N", struct.pack(order + n_fmt, nobs if claim_obs is None else claim_obs))
    label = b"test file"
    label_tag = tag("label", struct.pack(order + ("H" if wide else "B"), len(label)) + label)
    stamp = b"20 Dec 2026 10:00"
    stamp_tag = tag("timestamp", struct.pack("B", len(stamp)) + stamp)
    header = tag("header", release + byteorder + k_tag + n_tag + label_tag + stamp_tag)

    def code(kind):
        if kind in _NEW_CODES:
            return _NEW_CODES[kind]
        return int(kind[3:])

    types = tag("variable_types", b"".join(struct.pack(order + "H", code(k)) for _, k, _ in columns))
    names = tag("varnames", b"".join(_text_padded(n, name_size) for n, _, _ in columns))
    sortlist = tag("sortlist", struct.pack(order + sort_fmt * (nvar + 1), *([0] * (nvar + 1))))
    fmts = tag("formats", b"".join(
        _text_padded("%9.0g" if (k in _NEW_CODES and k != "strL") else (f"%9s" if k == "strL" else f"%{k[3:]}s"),
                     fmt_size) for _, k, _ in columns))
    lbl_names = tag("value_label_names", b"".join(_text_padded("", name_size) for _ in columns))
    var_labels = tag("variable_labels", b"".join(_text_padded("", label_size) for _ in columns))
    chars = tag("characteristics", b"")
    data = tag("data", data_body)
    strls_body = b""
    for v, o, text in gso:
        raw = text.encode("utf-8") + b"\0"
        v_bytes = struct.pack(order + "I", v)
        o_bytes = struct.pack(order + ("Q" if wide else "I"), o)
        strls_body += b"GSO" + v_bytes + o_bytes + struct.pack("B", 130) + struct.pack(order + "I", len(raw)) + raw
    strls = tag("strls", strls_body)
    value_labels = tag("value_labels", b"")

    start = len(b"<stata_dta>")
    map_size = len(b"<map>") + 14 * 8 + len(b"</map>")
    offsets = [0]  # <stata_dta>
    pos = start + len(header)
    offsets.append(pos)  # <map>
    pos += map_size
    for piece in (types, names, sortlist, fmts, lbl_names, var_labels, chars, data, strls, value_labels):
        offsets.append(pos)
        pos += len(piece)
    offsets.append(pos)  # </stata_dta>
    pos += len(b"</stata_dta>")
    offsets.append(pos)  # end of file
    assert len(offsets) == 14
    map_tag = tag("map", struct.pack(order + "Q" * 14, *offsets))
    assert len(map_tag) == map_size
    return (b"<stata_dta>" + header + map_tag + types + names + sortlist + fmts + lbl_names + var_labels + chars
            + data + strls + value_labels + b"</stata_dta>")


def _text_padded(text: str, size: int) -> bytes:
    raw = text.encode("utf-8")
    assert len(raw) < size
    return raw + b"\0" * (size - len(raw))


def _pack_pointer(v: int, o: int, version: int, order: str) -> bytes:
    if version == 117:
        return struct.pack(order + "II", v, o)
    v_bytes = 2 if version == 118 else 3
    if order == "<":
        return struct.pack("<Q", v | (o << (8 * v_bytes)))
    return struct.pack(">Q", (v << (8 * (8 - v_bytes))) | o)

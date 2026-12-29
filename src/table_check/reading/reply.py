"""The JSON a model reader replies in, and its strict conversion to a Table.

Nothing a reply holds is repaired, stripped or guessed: it passes the strict
loader as it stands or it is invalid.
"""
from __future__ import annotations

import json
from dataclasses import MISSING, dataclass, fields

from ..model import (
    _ENUMS, Role, Table, TableNotes, table_from_dict,
)

_str = {"type": "string"}


def _enum(values) -> dict:
    return {"type": "string", "enum": list(values)}


def _null(s: dict) -> dict:
    return {"anyOf": [s, {"type": "null"}]}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props),
            "additionalProperties": False}


def _list(s: dict) -> dict:
    return {"type": "array", "items": s}


_INT = {"type": "integer"}
_NUM = {"type": "number"}
_BOOL = {"type": "boolean"}
_KINDS = ("regression", "descriptive", "crosstab")
_ROLES = [r.value for r in Role]
_KEY = _obj({"row": _str, "col": _str, "role": _enum(_ROLES)})


def _note_field(name: str) -> dict:
    if name == "quote":
        return _str
    if name == "tails":
        return _null({"type": "integer", "enum": list(_ENUMS["tails"])})
    if name in _ENUMS:
        return _null(_enum(_ENUMS[name]))
    return _NOTE_OTHER[name]


_NOTE_OTHER = {
    "n": _null(_INT),
    "ci_level": _null(_NUM),
    "significance_line": _null(_NUM),
    "imputed": _null(_BOOL),
    "weighted": _null(_BOOL),
    "star_legend": _list(_obj({"marker": _str, "level": _NUM})),
    "df": _list(_obj({"column": _str, "df": _INT})),
    "binary_rows": _list(_obj({"row": _str, "coding": _str})),
    "integer_rows": _list(_obj({"row": _str, "items": _INT})),
}

_NOTE_NAMES = [f.name for f in fields(TableNotes)]

REPLY_SCHEMA = _obj({
    "kind": _enum(_KINDS),
    "cells": _list(_obj({"row": _str, "col": _str, "role": _enum(_ROLES), "printed": _str})),
    "sum_groups": _list(_obj({
        "parts": _list(_KEY), "total": _KEY,
        "exhaustive": _BOOL, "exclusive": _BOOL,
    })),
    "notes": _obj({n: _note_field(n) for n in _NOTE_NAMES}),
    "sources": _list(_obj({
        "field": _enum(n for n in _NOTE_NAMES if n != "quote"),
        "where": _enum(("table", "paper")),
        "words": _str,
    })),
})
_WHERE = ("table", "paper")


@dataclass(frozen=True)
class Source:
    """The words that state one note, and where they are printed."""
    field: str
    where: str
    words: str

# notes fields sent as lists of pairs: name -> (key field, value field)
_PAIRS = {
    "star_legend": ("marker", "level"),
    "df": ("column", "df"),
    "binary_rows": ("row", "coding"),
    "integer_rows": ("row", "items"),
}


class InvalidReply(ValueError):
    """A reply that is not valid JSON, or does not pass the strict loader."""


def _no_constant(name: str):
    raise InvalidReply(f"not allowed in a reply: {name}")


def _no_duplicates(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise InvalidReply(f"repeated key in an object: {k!r}")
        d[k] = v
    return d


def parse_reply(text: str, paper_id: str, table_id: str) -> Table:
    return parse_reply_full(text, paper_id, table_id)[0]


def parse_reply_full(text: str, paper_id: str, table_id: str) -> tuple[Table, tuple[Source, ...]]:
    if not isinstance(text, str):
        raise InvalidReply("the reply text is not a string")
    try:
        data = json.loads(text, parse_constant=_no_constant, object_pairs_hook=_no_duplicates)
    except InvalidReply:
        raise
    except (ValueError, RecursionError) as e:
        raise InvalidReply(f"not valid JSON: {e}") from None
    return reply_to_table_full(data, paper_id, table_id)


def _exact(d, keys, where: str) -> dict:
    if not isinstance(d, dict):
        raise InvalidReply(f"{where} must be an object")
    if set(d) != set(keys):
        raise InvalidReply(f"{where} has the wrong keys: {sorted(set(d) ^ set(keys))}")
    return d


def _list_of(v, where: str) -> list:
    if not isinstance(v, list):
        raise InvalidReply(f"{where} must be a list")
    return v


def _string(v, where: str) -> str:
    if not isinstance(v, str):
        raise InvalidReply(f"{where} must be a string")
    return v


def _key_list(k, where: str) -> list:
    _exact(k, ("row", "col", "role"), where)
    return [_string(k["row"], where), _string(k["col"], where), _string(k["role"], where)]


def _pairs_to_dict(name: str, items) -> dict:
    kf, vf = _PAIRS[name]
    out = {}
    for item in _list_of(items, f"notes.{name}"):
        _exact(item, (kf, vf), f"notes.{name} entry")
        key = _string(item[kf], f"notes.{name} {kf}")
        if key in out:
            raise InvalidReply(f"notes.{name} repeats {key!r}")
        out[key] = item[vf]
    return out


def _default(name: str):
    f = next(f for f in fields(TableNotes) if f.name == name)
    if f.default is not MISSING:
        return f.default
    return f.default_factory()


def reply_to_table(data, paper_id: str, table_id: str) -> Table:
    return reply_to_table_full(data, paper_id, table_id)[0]


def reply_to_table_full(data, paper_id: str, table_id: str) -> tuple[Table, tuple[Source, ...]]:
    try:
        return _convert(data, paper_id, table_id)
    except InvalidReply:
        raise
    except (ValueError, KeyError, TypeError) as e:
        raise InvalidReply(f"invalid reply: {e}") from None


def _convert(data, paper_id: str, table_id: str) -> tuple[Table, tuple[Source, ...]]:
    _exact(data, REPLY_SCHEMA["properties"], "reply")
    cells = []
    for c in _list_of(data["cells"], "cells"):
        _exact(c, ("row", "col", "role", "printed"), "cell")
        cells.append([_string(c[k], f"cell {k}") for k in ("row", "col", "role", "printed")])
    groups = []
    for g in _list_of(data["sum_groups"], "sum_groups"):
        _exact(g, ("parts", "total", "exhaustive", "exclusive"), "sum group")
        groups.append({
            "parts": [_key_list(k, "sum group part") for k in _list_of(g["parts"], "sum group parts")],
            "total": _key_list(g["total"], "sum group total"),
            "exhaustive": g["exhaustive"],
            "exclusive": g["exclusive"],
        })
    raw = _exact(data["notes"], _NOTE_NAMES, "notes")
    notes = {}
    for name in _NOTE_NAMES:
        v = raw[name]
        if name in _PAIRS:
            notes[name] = _pairs_to_dict(name, v)
        elif v is None:
            notes[name] = _default(name)
        else:
            notes[name] = v
    table = table_from_dict({
        "paper_id": paper_id, "table_id": table_id, "kind": data["kind"],
        "cells": cells, "notes": notes, "sum_groups": groups,
    })
    stated = [n for n in _NOTE_NAMES if n != "quote"
              and getattr(table.notes, n) != _default(n)]
    if table.notes.quote == "" and stated:
        raise InvalidReply(f"notes stated without a quote: {stated}")
    sources = []
    seen = set()
    for item in _list_of(data["sources"], "sources"):
        _exact(item, ("field", "where", "words"), "source")
        field = _string(item["field"], "source field")
        where = _string(item["where"], "source where")
        words = _string(item["words"], "source words")
        if field not in _NOTE_NAMES or field == "quote":
            raise InvalidReply("a source names a field that is not a note")
        if where not in _WHERE:
            raise InvalidReply("a source names a place that is not allowed")
        if not words.strip():
            raise InvalidReply("a source has no words")
        if field not in stated:
            raise InvalidReply(f"a source for a note that is not stated: {field}")
        # A note may rest on more than one sentence of the page (one for the score rows, one for the
        # change row): several sources for one note are kept. The same line given twice is refused.
        if (field, where, words) in seen:
            raise InvalidReply("a source is given twice")
        seen.add((field, where, words))
        sources.append(Source(field, where, words))
    missing = [n for n in stated if n not in {s.field for s in sources}]
    if missing:
        raise InvalidReply(f"notes stated without a source: {missing}")
    return table, tuple(sources)


def table_to_reply(t: Table) -> dict:
    n = t.notes
    notes = {}
    for name in _NOTE_NAMES:
        v = getattr(n, name)
        if name in _PAIRS:
            kf, vf = _PAIRS[name]
            notes[name] = [{kf: k, vf: x} for k, x in v.items()]
        else:
            notes[name] = v
    sources = [{"field": name, "where": "table", "words": n.quote}
               for name in _NOTE_NAMES
               if name != "quote" and getattr(n, name) != _default(name)]
    return {
        "kind": t.kind,
        "cells": [{"row": c.row_label, "col": c.col_label, "role": c.role.value, "printed": c.raw}
                  for c in t.cells],
        "sum_groups": [
            {"parts": [{"row": k.row, "col": k.col, "role": k.role.value} for k in g.parts],
             "total": {"row": g.total.row, "col": g.total.col, "role": g.total.role.value},
             "exhaustive": g.exhaustive, "exclusive": g.exclusive}
            for g in t.sum_groups
        ],
        "notes": notes,
        "sources": sources,
    }

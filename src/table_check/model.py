"""Table data model: cells keyed by (row, column, role), notes, sum groups, JSON."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, replace
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Literal, NamedTuple

from .parse import Printed, norm_marker, parse_printed


class Role(StrEnum):
    COEF = "coef"
    SE = "se"
    T = "t"
    P = "p"
    CI_LOW = "ci_low"
    CI_HIGH = "ci_high"
    STARS = "stars"
    MEAN = "mean"
    SD = "sd"
    N = "n"
    COUNT = "count"
    PERCENT = "percent"
    MIN = "min"
    MAX = "max"
    PAREN = "paren"


class CellKey(NamedTuple):
    row: str
    col: str
    role: Role


@dataclass(frozen=True)
class Cell:
    row_label: str
    col_label: str
    role: Role
    raw: str

    @property
    def key(self) -> CellKey:
        return CellKey(self.row_label, self.col_label, self.role)

    @property
    def printed(self) -> Printed:
        return parse_printed(self.raw)

    @property
    def value(self) -> Decimal | None:
        return self.printed.value

    @property
    def decimals(self) -> int | None:
        return self.printed.decimals

    @property
    def marker(self) -> str:
        return self.printed.marker


@dataclass(frozen=True)
class SumGroup:
    parts: tuple[CellKey, ...]
    total: CellKey
    exhaustive: bool = False
    exclusive: bool = False


@dataclass(frozen=True)
class TableNotes:
    quote: str = ""
    parens_hold: Literal["se", "t", "z", "p", "ci"] | None = None
    star_legend: dict[str, float] = field(default_factory=dict)
    tails: Literal[1, 2] | None = None
    n: int | None = None
    n_scope: Literal["all_rows"] | None = None
    df: dict[str, int] = field(default_factory=dict)
    test_dist: Literal["t", "z"] | None = None
    coef_scale: Literal["linear", "odds_ratio", "exp", "standardized"] | None = None
    ci_level: float | None = None
    ci_method: Literal["wald", "normal", "t", "bootstrap", "profile", "other"] | None = None
    inference: Literal["wald", "bootstrap", "permutation", "bayesian", "adjusted", "other"] | None = None
    imputed: bool | None = None
    weighted: bool | None = None
    significance_line: float | None = None
    binary_rows: dict[str, str] = field(default_factory=dict)
    integer_rows: dict[str, int] = field(default_factory=dict)
    percent_base: Literal["column", "row"] | None = None


@dataclass(frozen=True)
class Table:
    paper_id: str
    table_id: str
    kind: Literal["regression", "descriptive", "crosstab"]
    cells: tuple[Cell, ...]
    notes: TableNotes
    sum_groups: tuple[SumGroup, ...] = ()

    def get(self, row: str, col: str, role: Role) -> Cell | None:
        for c in self.cells:
            if c.row_label == row and c.col_label == col and c.role == role:
                return c
        return None

    def rows(self) -> list[str]:
        return list(dict.fromkeys(c.row_label for c in self.cells))

    def cols(self) -> list[str]:
        return list(dict.fromkeys(c.col_label for c in self.cells))


_PAREN_ROLE = {"se": Role.SE, "t": Role.T, "z": Role.T, "p": Role.P}


def resolve_paren_roles(t: Table) -> Table:
    new_role = _PAREN_ROLE.get(t.notes.parens_hold or "")
    if new_role is None:
        return t
    cells = tuple(
        replace(c, role=new_role) if c.role == Role.PAREN else c for c in t.cells
    )
    sums = tuple(
        SumGroup(
            tuple(_remap(k, new_role) for k in g.parts), _remap(g.total, new_role),
            g.exhaustive, g.exclusive,
        )
        for g in t.sum_groups
    )
    return replace(t, cells=cells, sum_groups=sums)


def _remap(k: CellKey, new_role: Role) -> CellKey:
    return CellKey(k.row, k.col, new_role) if k.role == Role.PAREN else k


def _key_to_list(k: CellKey) -> list[str]:
    return [k.row, k.col, str(k.role.value)]


def table_to_dict(t: Table) -> dict:
    return {
        "paper_id": t.paper_id,
        "table_id": t.table_id,
        "kind": t.kind,
        "cells": [[c.row_label, c.col_label, c.role.value, c.raw] for c in t.cells],
        "notes": {f.name: _copy(getattr(t.notes, f.name)) for f in fields(TableNotes)},
        "sum_groups": [
            {
                "parts": [_key_to_list(k) for k in g.parts],
                "total": _key_to_list(g.total),
                "exhaustive": g.exhaustive,
                "exclusive": g.exclusive,
            }
            for g in t.sum_groups
        ],
    }


def _copy(v):
    return dict(v) if isinstance(v, dict) else v


class InvalidTable(ValueError):
    """A table file or object that is malformed or holds an invalid note value."""


_ENUMS: dict[str, tuple] = {
    "parens_hold": ("se", "t", "z", "p", "ci"),
    "tails": (1, 2),
    "n_scope": ("all_rows",),
    "test_dist": ("t", "z"),
    "coef_scale": ("linear", "odds_ratio", "exp", "standardized"),
    "ci_method": ("wald", "normal", "t", "bootstrap", "profile", "other"),
    "inference": ("wald", "bootstrap", "permutation", "bayesian", "adjusted", "other"),
    "percent_base": ("column", "row"),
}
_KINDS = ("regression", "descriptive", "crosstab")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_prop(v) -> bool:
    return _is_num(v) and 0 < v < 1


def _bad(name: str, v) -> InvalidTable:
    return InvalidTable(f"invalid value for {name}: {v!r}")


def _check_role(v, where: str) -> Role:
    try:
        return Role(v)
    except ValueError:
        raise InvalidTable(f"invalid role in {where}: {v!r}") from None


def _normal_legend(legend: dict) -> dict:
    """Keys read through norm_marker; two keys that become one must carry one level."""
    out: dict = {}
    for k, lvl in legend.items():
        k = norm_marker(k) if isinstance(k, str) else k
        if k in out and out[k] != lvl:
            raise InvalidTable("star_legend has two entries for one marker")
        out[k] = lvl
    return out


def validate_table(t: Table) -> None:
    if t.kind not in _KINDS:
        raise _bad("kind", t.kind)
    n = t.notes
    for name, allowed in _ENUMS.items():
        v = getattr(n, name)
        if v is not None and not any(v == a and type(v) is type(a) for a in allowed):
            raise _bad(name, v)
    if not isinstance(n.quote, str):
        raise _bad("quote", n.quote)
    for k, lvl in n.star_legend.items():
        if not _is_prop(lvl):
            raise _bad(f"star_legend[{k!r}]", lvl)
    for name in ("ci_level", "significance_line"):
        v = getattr(n, name)
        if v is not None and not _is_prop(v):
            raise _bad(name, v)
    if n.n is not None and not (_is_int(n.n) and n.n >= 1):
        raise _bad("n", n.n)
    for k, v in n.df.items():
        if not (_is_int(v) and v >= 1):
            raise _bad(f"df[{k!r}]", v)
    for k, v in n.integer_rows.items():
        if not (_is_int(v) and v >= 1):
            raise _bad(f"integer_rows[{k!r}]", v)
    for k, v in n.binary_rows.items():
        if not isinstance(v, str):
            raise _bad(f"binary_rows[{k!r}]", v)
    if n.weighted is not None and not isinstance(n.weighted, bool):
        raise _bad("weighted", n.weighted)
    if n.imputed is not None and not isinstance(n.imputed, bool):
        raise _bad("imputed", n.imputed)
    for c in t.cells:
        _check_role(c.role, "cell")
    for g in t.sum_groups:
        for k in (*g.parts, g.total):
            _check_role(k.role, "sum group")


def _key_from_list(x, where: str = "sum group") -> CellKey:
    if not isinstance(x, (list, tuple)) or len(x) != 3:
        raise InvalidTable(f"malformed cell key in {where}: {x!r}")
    return CellKey(x[0], x[1], _check_role(x[2], where))


def table_from_dict(d: dict) -> Table:
    if not isinstance(d, dict):
        raise InvalidTable(f"table must be an object, got {type(d).__name__}")
    top = {"paper_id", "table_id", "kind", "cells", "notes", "sum_groups"}
    for k in d:
        if k not in top:
            raise InvalidTable(f"unknown key in table: {k!r}")
    for k in ("paper_id", "table_id", "kind", "cells"):
        if k not in d:
            raise InvalidTable(f"missing key in table: {k!r}")
    raw_notes = d.get("notes") or {}
    if not isinstance(raw_notes, dict):
        raise _bad("notes", raw_notes)
    for k in ("star_legend", "df", "binary_rows", "integer_rows"):
        if k in raw_notes and not isinstance(raw_notes[k], dict):
            raise _bad(k, raw_notes[k])
    if not isinstance(d["cells"], (list, tuple)):
        raise _bad("cells", d["cells"])
    known = {f.name for f in fields(TableNotes)}
    for k in raw_notes:
        if k not in known:
            raise InvalidTable(f"unknown key in notes: {k!r} (value {raw_notes[k]!r}); the keys are: "
                               + ", ".join(sorted(known)))
    note_kw = {k: _copy(v) for k, v in raw_notes.items()}
    if isinstance(note_kw.get("star_legend"), dict):
        note_kw["star_legend"] = _normal_legend(note_kw["star_legend"])
    notes = TableNotes(**note_kw)
    cells = []
    for item in d["cells"]:
        if not isinstance(item, (list, tuple)) or len(item) != 4:
            raise InvalidTable(f"malformed cell: {item!r}")
        r, c, role, raw = item
        if not all(isinstance(x, str) for x in (r, c, raw)):
            raise InvalidTable(f"a cell's row label, column label and printed text must be text in quotes: {item!r}")
        cells.append(Cell(r, c, _check_role(role, "cell"), raw))
    groups = []
    for g in d.get("sum_groups") or []:
        if not isinstance(g, dict) or not {"parts", "total"} <= set(g) <= {"parts", "total", "exhaustive", "exclusive"}:
            raise InvalidTable(f"malformed sum group: {g!r}")
        for flag in ("exhaustive", "exclusive"):
            if not isinstance(g.get(flag, False), bool):
                raise _bad(f"sum group {flag}", g[flag])
        groups.append(
            SumGroup(
                tuple(_key_from_list(k) for k in g["parts"]),
                _key_from_list(g["total"]),
                g.get("exhaustive", False),
                g.get("exclusive", False),
            )
        )
    t = Table(d["paper_id"], d["table_id"], d["kind"], tuple(cells), notes, tuple(groups))
    validate_table(t)
    return t


def save_table(t: Table, path: Path) -> None:
    Path(path).write_text(
        json.dumps(table_to_dict(t), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def load_table(path: Path) -> Table:
    return table_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

"""Small builders for tests."""
from __future__ import annotations

from table_check.model import Cell, Role, SumGroup, Table, TableNotes, resolve_paren_roles


def tbl(kind: str, cells: list[tuple[str, str, Role, str]], sum_groups=(), **note_kw) -> Table:
    note_kw.setdefault("quote", "Test note.")
    t = Table(
        "P1",
        "T1",
        kind,  # type: ignore[arg-type]
        tuple(Cell(r, c, role, raw) for r, c, role, raw in cells),
        TableNotes(**note_kw),
        tuple(sum_groups),
    )
    return resolve_paren_roles(t)


def reg1(coef: str, paren: str, col: str = "M1", **note_kw) -> Table:
    return tbl(
        "regression",
        [("x", col, Role.COEF, coef), ("x", col, Role.PAREN, paren)],
        **note_kw,
    )


def strict(**kw):
    """The parameters of protocol 1.2.1, every loosened rule off, with these changes. The tests that pin
    the 1.2.1 rules use it; tests/checks/test_loosening.py tests the loosened rules."""
    from table_check.params import STRICT_1_2_1, Params
    return Params(**{**STRICT_1_2_1, **kw})


STRICT = strict()

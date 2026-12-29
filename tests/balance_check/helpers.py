"""Small builders of baseline tables in the readers' table model."""
from __future__ import annotations

from table_check.model import Cell, Role, SumGroup, Table, TableNotes


def baseline(arms: dict[str, int], cont=(), binary=(), extra=(), notes=None,
             total: bool = False, sums=()) -> Table:
    """cont: (label, [(mean, sd), ...]) per arm; binary: (label, [count, ...])."""
    cells: list[Cell] = []
    cols = list(arms)
    for col, n in arms.items():
        cells.append(Cell("N", col, Role.N, str(n)))
    if total:
        cells.append(Cell("N", "Total", Role.N, str(sum(arms.values()))))
    for label, vals in cont:
        for col, (m, s) in zip(cols, vals):
            cells.append(Cell(label, col, Role.MEAN, m))
            cells.append(Cell(label, col, Role.SD, s))
    for label, vals in binary:
        for col, c in zip(cols, vals):
            cells.append(Cell(label, col, Role.COUNT, str(c)))
    cells.extend(extra)
    return Table("p", "T1", "descriptive", tuple(cells), notes or TableNotes(), tuple(sums))

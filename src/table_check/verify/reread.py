"""The blind re-read: a third reader transcribes the whole flagged table again from its image crops,
with the image reader's instructions and nothing about the flag; code compares the flagged cells.

The re-read only transcribes. A cell it does not show, or shows otherwise, is not a match: an
unknown never counts in a flag's favour.
"""
from __future__ import annotations

from ..checks.base import Flag
from ..gate import align_labels, norm_label
from ..llm.client import Request
from ..llm.models import VerifyModels
from ..model import Cell, CellKey, Role, Table
from ..parse import norm_marker, parse_printed
from ..reading.prompts import SYSTEM_IMAGE, user_content_images
from ..reading.reply import REPLY_SCHEMA

# Where a paren cell of the agreed table may stand in the re-read, whose notes may resolve it.
_PAREN_FAMILY = frozenset({Role.PAREN, Role.SE, Role.T, Role.CI_LOW, Role.CI_HIGH})
# The roles a paren cell takes when the notes resolve it (model.resolve_paren_roles).
_RESOLVED_PAREN = frozenset({Role.SE, Role.T, Role.P})
# Where a cell of a table whose notes resolved its paren cells (a synthetic truth table) may stand in
# a re-read that writes what the page prints, after its own role and the paren cells there.
_RESOLVED_FAMILY = _PAREN_FAMILY | {Role.P}
_PRINTED_MAX = 40


def reread_request(parts: list[tuple[bytes, int, int]], m: VerifyModels) -> Request:
    """The image reader's request for a cut table, with no <paper> block, on the re-read's settings.
    It takes the crops and the settings only, so it is the same whichever cells were flagged."""
    return Request(m.reread, SYSTEM_IMAGE, user_content_images(parts), REPLY_SCHEMA,
                   m.reread_max_tokens, m.reread_effort, m.reread_thinking)


def _at(t: Table, row: str, col: str, roles) -> list[Cell]:
    r, c = norm_label(row), norm_label(col)
    return [x for x in t.cells if x.role in roles and norm_label(x.row_label) == r and norm_label(x.col_label) == c]


def agreed_cell(table: Table, k: CellKey) -> Cell | None:
    """The table's cell a flag names: by its key, or, for a flag raised on the table with its paren
    roles resolved, the paren cell at that position."""
    exact = _at(table, k.row, k.col, {k.role})
    if exact:
        return exact[0]
    if k.role in _RESOLVED_PAREN:
        paren = _at(table, k.row, k.col, {Role.PAREN})
        if paren:
            return paren[0]
    return None


def _collapsed(raw: str) -> str:
    return " ".join(raw.split())


def _same(a: Cell, b: Cell) -> bool:
    """Read the same: value, decimals, exponent, percent sign, bound, sign, whole marker (dagger, plus
    and the rest, after norm_marker) and bracket form all equal (as parse.same_printed, with the sign counted). Two cells with no parsed value read
    the same only when their printed text is identical once white space is collapsed."""
    pa, pb = parse_printed(a.raw), parse_printed(b.raw)
    if pa.value is None or pb.value is None:
        return pa.value is None and pb.value is None and _collapsed(a.raw) == _collapsed(b.raw)
    return ((pa.value, pa.decimals, pa.exponent, pa.is_percent, pa.bound, pa.negative,
             norm_marker(pa.marker), pa.bracket)
            == (pb.value, pb.decimals, pb.exponent, pb.is_percent, pb.bound, pb.negative,
             norm_marker(pb.marker), pb.bracket))


def compare_reread(agreed: Table, reread: Table, flag: Flag) -> tuple[bool, str | None]:
    """(True, None) when the re-read holds every cell of the flag printed alike (`_same`); else
    (False, reason). The table's kind is the reader's own choice and is not compared: only another
    paper or table id makes "another table". `agreed` is the gate's agreed table; a paren cell of it is looked
    up by (row, col) among the re-read's paren, SE, t and CI cells, and every such cell there must match.
    A cell of resolved role (SE, t or p, as in a synthetic truth table) is looked up by its role, then
    among the re-read's paren cells at its position, then among its paren, SE, t, CI and p cells there;
    the cells must still read the same, so no lookup makes a match of a cell read otherwise."""
    if (agreed.paper_id, agreed.table_id) != (reread.paper_id, reread.table_id):
        return False, "the re-read names another table"
    reread, _ = align_labels(agreed, reread)
    for k in flag.cells:
        mine = agreed_cell(agreed, k)
        if mine is None:
            return False, f"cell {k.row} / {k.col} not in the agreed table"
        found = _at(reread, mine.row_label, mine.col_label, {mine.role})
        if not found and mine.role == Role.PAREN:
            found = _at(reread, mine.row_label, mine.col_label, _PAREN_FAMILY)
        if not found and mine.role in _RESOLVED_PAREN:
            found = (_at(reread, mine.row_label, mine.col_label, {Role.PAREN})
                     or _at(reread, mine.row_label, mine.col_label, _RESOLVED_FAMILY))
        if not found:
            return False, f"cell {k.row} / {k.col} not in the re-read"
        for other in found:
            if not _same(mine, other):
                return False, f"cell {k.row} / {k.col} reads {other.raw[:_PRINTED_MAX]} in the re-read"
    return True, None

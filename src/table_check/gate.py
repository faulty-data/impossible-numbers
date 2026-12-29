"""Agreement gate: only cells both independent transcriptions agree on survive."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, fields, replace
from typing import Literal

from .model import Cell, CellKey, Role, SumGroup, Table, TableNotes, _PAREN_ROLE
from .parse import same_printed

Status = Literal["ok", "identity_mismatch", "no_agreement"]

# Hyphen, minus and every Unicode dash/minus character.
_DASHES = re.compile(r"[-­֊־᠆‐-―⁻₋−⸺⸻﹘﹣－]")
_SPACE = re.compile(r"\s+")


def norm_label(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).casefold()
    s = _DASHES.sub("-", s)
    return _SPACE.sub(" ", s).strip()


def norm_key(k: CellKey) -> CellKey:
    return CellKey(norm_label(k.row), norm_label(k.col), k.role)


def _group_sig(g: SumGroup):
    # Parts as a sorted multiset: order is harmless, a repeated part is not.
    return (
        tuple(sorted((norm_key(k) for k in g.parts), key=lambda k: (k.row, k.col, str(k.role)))),
        norm_key(g.total),
        g.exhaustive,
        g.exclusive,
    )


def notes_signature(n: TableNotes) -> tuple:
    """What the gate compares of two readings' notes: every field except the
    quote, with row and column labels normalised and the coding wording left out."""
    out = []
    for f in fields(TableNotes):
        if f.name == "quote":
            continue
        v = getattr(n, f.name)
        if f.name == "binary_rows":
            v = frozenset(norm_label(k) for k in v)
        elif f.name in ("integer_rows", "df"):
            v = frozenset((norm_label(k), x) for k, x in v.items())
        elif f.name == "star_legend":
            v = frozenset(v.items())
        out.append((f.name, v))
    return tuple(out)


@dataclass
class GateResult:
    status: Status
    table: Table | None
    agreed: int
    total_keys: int
    disagreed: list[CellKey]
    only_in_a: list[CellKey]
    only_in_b: list[CellKey]
    dropped_with_position: list[CellKey]
    # Keys at the positions a reading repeats, each distinct key once.
    repeated: list[CellKey] = field(default_factory=list)
    # Label pairings made after step 1: ("row" or "col", B's label, A's label, step).
    pairs: list[tuple[str, str, str, int]] = field(default_factory=list)
    # When the two readings state the notes differently: the fields whose signatures differ, in
    # TableNotes field order, named on every result once the labels are paired; and, only when
    # the cells agreed, B's notes (labels rewritten as the pairings say). The agreed table
    # carries A's notes.
    notes_b: TableNotes | None = None
    notes_fields: list[str] = field(default_factory=list)

    @property
    def survival(self) -> float:
        return self.agreed / self.total_keys if self.total_keys else 0.0


def _fail(status: Status) -> GateResult:
    return GateResult(status, None, 0, 0, [], [], [], [])


# --- Pairing the two readings' labels -------------------------------------

_TYPOGRAPHY = str.maketrans({
    "’": "'", "‘": "'", "ʼ": "'", "`": "'",
    "“": '"', "”": '"', "∕": "/", "⁄": "/", "×": "x",
    "∆": "δ",   # increment sign to Greek delta (casefolded, as norm_label leaves Δ)
})
_NOTE_MARK = set("*†‡§")


def _typo(label: str) -> str:
    """A normalised label with typographic variants made plain (white space kept)."""
    return label.replace(" \u0301", "'").translate(_TYPOGRAPHY)  # NFKC turns ´ into space + acute


def _form(label: str) -> str:
    return _SPACE.sub("", _typo(label))


def _words(label: str) -> list[str]:
    return [w for w in re.split(r"[\s/:_^]+", _typo(label)) if w]


def _marked(long: str, short: str) -> bool:
    """`long` is `short` followed by one to three note-marker characters."""
    tail = long[len(short):]
    return (len(short) >= 3 and long.startswith(short) and 1 <= len(tail) <= 3
            and all((c.isalpha() and c.islower()) or c in _NOTE_MARK for c in tail))


def _step2(b: str, a: str) -> bool:
    return _form(b) == _form(a)


def _step3(b: str, a: str) -> bool:
    fb, fa = _form(b), _form(a)
    return _marked(fb, fa) or _marked(fa, fb)


def _step4(b: str, a: str) -> bool:
    return sorted(_words(b)) == sorted(_words(a))


def _step5(b: str, a: str) -> bool:
    wb, wa = _words(b), _words(a)
    short, long = (wb, wa) if len(wb) <= len(wa) else (wa, wb)
    return bool(short) and (long[:len(short)] == short or long[len(long) - len(short):] == short)


_STEPS = ((2, _step2), (3, _step3), (4, _step4), (5, _step5))


def _pair_labels(kind: str, labels_a: list[str], labels_b: list[str]
                 ) -> tuple[dict[str, str], list[tuple[str, str, str, int]]]:
    """Map B's labels onto A's (both already normalised). Step 1 pairs equal labels;
    steps 2 to 5 pair a B label and an A label only when each is the other's
    one unpaired candidate under that step, an empty label never; step 6 pairs
    what is left in order (amendment 1.4)."""
    shared = set(labels_a) & set(labels_b)
    free_a = [x for x in labels_a if x not in shared and x]
    free_b = [x for x in labels_b if x not in shared and x]
    mapping: dict[str, str] = {}
    pairs: list[tuple[str, str, str, int]] = []
    for step, related in _STEPS:
        cand_b = {b: [a for a in free_a if related(b, a)] for b in free_b}
        cand_a = {a: [b for b in free_b if related(b, a)] for a in free_a}
        made = [(b, c[0]) for b, c in cand_b.items() if len(c) == 1 and len(cand_a[c[0]]) == 1]
        for b, a in made:
            mapping[b] = a
            pairs.append((kind, b, a, step))
        paired_a = {a for _, a in made}
        free_b = [x for x in free_b if x not in mapping]
        free_a = [x for x in free_a if x not in paired_a]
    return mapping, pairs


def _rewrite_b(b: Table, rows: dict[str, str], cols: dict[str, str]) -> Table:
    """B with its row and column labels (cells, sum groups, notes) put into A's."""
    def row(x: str) -> str:
        return rows.get(norm_label(x), x)

    def col(x: str) -> str:
        return cols.get(norm_label(x), x)

    def key(k: CellKey) -> CellKey:
        return CellKey(row(k.row), col(k.col), k.role)

    n = b.notes
    notes = replace(
        n,
        binary_rows={row(k): v for k, v in n.binary_rows.items()},
        integer_rows={row(k): v for k, v in n.integer_rows.items()},
        df={(k if k == "*" else col(k)): v for k, v in n.df.items()},
    )
    return replace(
        b,
        cells=tuple(replace(c, row_label=row(c.row_label), col_label=col(c.col_label)) for c in b.cells),
        sum_groups=tuple(replace(g, parts=tuple(key(k) for k in g.parts), total=key(g.total))
                         for g in b.sum_groups),
        notes=notes,
    )


def _labels(t: Table) -> tuple[list[str], list[str]]:
    rows = list(dict.fromkeys(norm_label(c.row_label) for c in t.cells))
    cols = list(dict.fromkeys(norm_label(c.col_label) for c in t.cells))
    return rows, cols


def _index(cells: tuple[Cell, ...]) -> tuple[dict[CellKey, Cell], set[CellKey]]:
    """Cells by normalised key (the first of a repeated key), and the repeated keys."""
    out: dict[CellKey, Cell] = {}
    repeated: set[CellKey] = set()
    for c in cells:
        k = norm_key(c.key)
        if k in out:
            repeated.add(k)
        else:
            out[k] = c
    return out, repeated


def align_labels(a: Table, b: Table) -> tuple[Table, list[tuple[str, str, str, int]]]:
    """B with its row and column labels paired onto A's (steps 1 to 5), and the pairings made after
    step 1. A label of B paired after step 1 becomes A's label normalised; any other label stays as B
    printed it, so a caller looks labels up by norm_label."""
    rows_a, cols_a = _labels(a)
    rows_b, cols_b = _labels(b)
    row_map, row_pairs = _pair_labels("row", rows_a, rows_b)
    col_map, col_pairs = _pair_labels("col", cols_a, cols_b)
    # Step 6 (amendment 1.4, item R3) pairs the rows left over only when the columns are anchored (a column label
    # the readings share or paired at steps 1 to 5), and the columns left over only when the rows are.
    rows_anchored = bool(set(rows_a) & set(rows_b)) or bool(row_map)
    cols_anchored = bool(set(cols_a) & set(cols_b)) or bool(col_map)
    if cols_anchored:
        row_pairs += _in_order("row", rows_a, rows_b, row_map)
    if rows_anchored:
        col_pairs += _in_order("col", cols_a, cols_b, col_map)
    return _rewrite_b(b, row_map, col_map), row_pairs + col_pairs


def _in_order(kind: str, labels_a: list[str], labels_b: list[str], mapping: dict[str, str]
              ) -> list[tuple[str, str, str, int]]:
    """Step 6: the labels still unpaired, the empty label among them, are paired in their order of first
    appearance when the two readings leave the same number unpaired (adds to `mapping`). The values then decide:
    a pairing in the wrong order puts different numbers side by side, and those cells do not agree."""
    shared = set(labels_a) & set(labels_b)
    done_a = set(mapping.values())
    left_a = [x for x in labels_a if x not in shared and x not in done_a]
    left_b = [x for x in labels_b if x not in shared and x not in mapping]
    if not left_a or len(left_a) != len(left_b):
        return []
    for b, a in zip(left_b, left_a):
        mapping[b] = a
    return [(kind, b, a, 6) for b, a in zip(left_b, left_a)]


def _name_parens(t: Table, other: Table) -> Table:
    """A cell this reading wrote as "in parentheses" takes the role its own note names (se, t or p) at
    each position where the other reading wrote a cell of that very role and no "in parentheses" cell.
    Nothing else changes: with no such note, or another role in the other reading, the cells stay as
    they are and do not agree."""
    role = _PAREN_ROLE.get(t.notes.parens_hold or "")
    if role is None:
        return t
    there = {norm_key(c.key) for c in other.cells}
    own = {norm_key(c.key) for c in t.cells}
    def named(k: CellKey) -> CellKey:
        n = norm_key(k)
        if (k.role == Role.PAREN and CellKey(n.row, n.col, role) in there
                and CellKey(n.row, n.col, Role.PAREN) not in there
                and CellKey(n.row, n.col, role) not in own):   # never make a second cell of that role
            return CellKey(k.row, k.col, role)
        return k
    cells = tuple(replace(c, role=named(c.key).role) for c in t.cells)
    sums = tuple(replace(g, parts=tuple(named(k) for k in g.parts), total=named(g.total)) for g in t.sum_groups)
    return replace(t, cells=cells, sum_groups=sums)


def agree(a: Table, b: Table) -> GateResult:
    if (a.paper_id, a.table_id) != (b.paper_id, b.table_id):
        return _fail("identity_mismatch")
    if a.kind != b.kind:
        # Amendment 1.4, item R2: readings that name the kind differently are compared cell by cell. The agreed
        # table is a regression table when either reading says so (the stricter coherence rules), else A's kind.
        kind = "regression" if "regression" in (a.kind, b.kind) else a.kind
        a, b = replace(a, kind=kind), replace(b, kind=kind)
    b, pairs = align_labels(a, b)
    a, b = _name_parens(a, b), _name_parens(b, a)
    # Notes the two readings state differently do not stop the comparison of cells.
    notes_fields = [name for (name, va), (_, vb) in
                    zip(notes_signature(a.notes), notes_signature(b.notes)) if va != vb]

    ia, rep_a = _index(a.cells)
    ib, rep_b = _index(b.cells)
    total = len(set(ia) | set(ib))

    def pos(k: CellKey) -> tuple[str, str]:
        return (k.row, k.col)

    # A position either reading repeats is set aside, in both readings.
    repeated_pos = {pos(k) for k in rep_a | rep_b}
    repeated: list[CellKey] = []
    seen: set[CellKey] = set()
    for c in (*a.cells, *b.cells):
        nk = norm_key(c.key)
        if pos(nk) in repeated_pos and nk not in seen:
            seen.add(nk)
            repeated.append(c.key)
    ia = {k: c for k, c in ia.items() if pos(k) not in repeated_pos}
    ib = {k: c for k, c in ib.items() if pos(k) not in repeated_pos}

    # Per-cell verdicts, then a position stands only if every cell at it agreed.
    same: dict[CellKey, bool] = {}
    for k, c in ia.items():
        other = ib.get(k)
        if other is not None:
            same[k] = same_printed(c.printed, other.printed)
    bad_positions = {pos(k) for k in ia if not same.get(k, False)}
    bad_positions |= {pos(k) for k in ib if k not in ia}

    agreed_keys: set[CellKey] = set()
    kept: list[Cell] = []
    disagreed: list[CellKey] = []
    only_a: list[CellKey] = []
    dropped: list[CellKey] = []
    for k, c in ia.items():  # table A order
        if k not in ib:
            only_a.append(c.key)
        elif not same[k]:
            disagreed.append(c.key)
        elif pos(k) in bad_positions:
            dropped.append(c.key)
        else:
            agreed_keys.add(k)
            kept.append(c)
    only_b = [c.key for k, c in ib.items() if k not in ia]

    b_groups = {_group_sig(g) for g in b.sum_groups}
    groups = tuple(
        g for g in a.sum_groups
        if _group_sig(g) in b_groups
        and all(norm_key(k) in agreed_keys for k in (*g.parts, g.total))
    )

    n = len(kept)
    if n == 0:
        return GateResult("no_agreement", None, 0, total, disagreed, only_a, only_b, dropped,
                          repeated, pairs, notes_fields=notes_fields)
    table = replace(a, cells=tuple(kept), sum_groups=groups)
    return GateResult("ok", table, n, total, disagreed, only_a, only_b, dropped, repeated, pairs,
                      b.notes if notes_fields else None, notes_fields)

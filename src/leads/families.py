"""The lead families of the leads pass (design note leads-pass).

A lead is a place where the printed numbers look wrong under a wider reading than the registered checks
give. It is never a finding. Code finds every lead; no model is called.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from scipy import stats

from table_check.checks.base import (crit, is_ancillary_row, is_transformed, p_from_t, readings,
                                     scale_doubtful, significance_line)
from table_check.model import Role, Table, resolve_paren_roles
from table_check.params import Params
from fractions import Fraction

from table_check.parse import interval, parse_printed
from table_check.runner import run_table

FACE_MARGIN = 1.0
DUP_MIN_CELLS = 4
SPREAD_MIN_GROUPS = 3
DIGITS_MIN = 100
DIGITS_ALPHA = 1e-4


@dataclass
class Lead:
    family: str                      # L1c, L1, L2held, L2split, L2aside, L3, L4a, L4b, L4c
    paper_id: str
    table_id: str
    cells: list[tuple[str, str, str, str]]   # row, col, role, printed text
    text: str
    check: str = ""
    direction: str | None = None
    crosses_line: bool = False
    reading: str = ""                # "A", "B", "AB" (both), or "" (agreed table)
    extra: dict = field(default_factory=dict)

    def key(self) -> tuple:
        return (self.family, self.paper_id, self.table_id, tuple(sorted(c[:3] for c in self.cells)), self.direction)


def _raw(table: Table, row: str, col: str, role: str) -> str:
    for c in table.cells:
        if c.row_label == row and c.col_label == col and str(c.role) == role:
            return c.raw
    return ""


def _flag_cells(f, table: Table) -> list[tuple[str, str, str, str]]:
    out = []
    for k in f.cells:
        role = str(getattr(k.role, "value", k.role))
        out.append((k.row, k.col, role, _raw(table, k.row, k.col, role)))
    return out


def _sig(f) -> tuple:
    return (str(f.check), f.direction, frozenset((k.row, k.col, str(k.role)) for k in f.cells))


# L1 -----------------------------------------------------------------------------------------------------

def alone_flags(x: Table, params: Params):
    """Reading x run through the registered checks by itself: its counted, held and set-aside flags."""
    o = run_table(x, x, params)
    return o, list(o.flags) + list(o.held_flags) + list(o.set_aside_flags)


def one_reading(x: Table, params: Params, name: str) -> list[Lead]:
    """L1 for a table that has only one readable reading: its own flags, never corroborated."""
    x = resolve_paren_roles(x)
    _, fx = alone_flags(x, params)
    return [Lead("L1", x.paper_id, x.table_id, _flag_cells(f, x), f.arithmetic, str(f.check), f.direction,
                 f.crosses_line, name) for f in fx]


def one_reader(a: Table, b: Table, params: Params) -> list[Lead]:
    """L1: each reading of a table the gate refused (or that did not hang together) checked alone."""
    a, b = resolve_paren_roles(a), resolve_paren_roles(b)   # flags name paren cells by their resolved role
    _, fa = alone_flags(a, params)
    _, fb = alone_flags(b, params)
    sig_b = {_sig(g): g for g in fb}
    roles = {x: {} for x in ("a", "b")}
    for name, t in (("a", a), ("b", b)):
        for c in t.cells:
            roles[name].setdefault((c.row_label, c.col_label), set()).add(str(c.role))

    def role_clash(cells, other):
        """A cell the other reading prints at the same place under another role (an SE read as a t, say)."""
        return any((r, c) in roles[other] and role not in roles[other][(r, c)] and role != "stars"
                   for r, c, role, _ in cells)

    leads: list[Lead] = []
    seen_b = set()
    for f in fa:
        s = _sig(f)
        cells = _flag_cells(f, a)
        if s in sig_b:
            seen_b.add(s)
            same = all(_raw(b, r, c, role) == raw for r, c, role, raw in cells)
            fam, rd = ("L1c", "AB") if same else ("L1", "A")
            cross = f.crosses_line and sig_b[s].crosses_line
        else:
            fam, rd, cross = "L1", "A", f.crosses_line
        if fam == "L1" and role_clash(cells, "b"):
            continue
        leads.append(Lead(fam, a.paper_id, a.table_id, cells, f.arithmetic, str(f.check), f.direction, cross, rd))
    for g in fb:
        if _sig(g) not in seen_b and not role_clash(_flag_cells(g, b), "a"):
            leads.append(Lead("L1", b.paper_id, b.table_id, _flag_cells(g, b), g.arithmetic, str(g.check),
                              g.direction, g.crosses_line, "B"))
    return leads


# L2 -----------------------------------------------------------------------------------------------------

_L2 = (("held_flags", "L2held"), ("split_flags", "L2split"), ("set_aside_flags", "L2aside"))


def recorded(outcome: dict, table: Table | None = None) -> list[Lead]:
    """L2: flags an outcome file records but does not count."""
    out = []
    for key, fam in _L2:
        for f in outcome.get(key) or []:
            cells = [(r, c, role, _raw(table, r, c, role) if table is not None else "") for r, c, role in f["cells"]]
            out.append(Lead(fam, outcome["paper_id"], outcome["table_id"], cells, f.get("arithmetic", ""),
                            f.get("check", ""), f.get("direction"), bool(f.get("crosses_line")), f.get("reading", "")))
    return out


# L3 -----------------------------------------------------------------------------------------------------

def _claim(marker: str, legend: dict[str, float]):
    levels = sorted(set(legend.values()))
    if not marker:
        return None, (levels[-1] if levels else None)
    level = legend[marker]
    smaller = [lv for lv in levels if lv < level]
    return level, (smaller[-1] if smaller else None)


def face_value(table: Table, params: Params, margin: float = FACE_MARGIN, skip_cells=frozenset()) -> list[Lead]:
    """L3: the printed stars against the p-value at the printed coefficient and SE themselves."""
    table = resolve_paren_roles(table)
    notes = table.notes
    legend = notes.star_legend
    if not legend or notes.inference not in (None, "wald"):
        return []
    line = significance_line(notes, params)
    starred_cols = {c.col_label for c in table.cells
                    if (c.role == Role.COEF and parse_printed(c.raw).marker)
                    or (c.role == Role.STARS and "".join(c.raw.split()))}
    leads = []
    for cc in table.cells:
        if cc.role != Role.COEF or is_ancillary_row(cc.row_label):
            continue
        row, col = cc.row_label, cc.col_label
        se_cell = table.get(row, col, Role.SE)
        if se_cell is None or is_transformed(notes, col) or scale_doubtful(table, col):
            continue
        if (row, col) in skip_cells:
            continue
        coef, se = parse_printed(cc.raw), parse_printed(se_cell.raw)
        if coef.value is None or se.value is None or se.bound or coef.bound or se.value <= 0:
            continue
        stars_cell = table.get(row, col, Role.STARS)
        markers = {m for m in (coef.marker, se.marker,
                               parse_printed(stars_cell.raw).marker if stars_cell else "") if m}
        if stars_cell is not None and not markers:
            s = "".join(stars_cell.raw.split())
            if s:
                markers.add(s)
        if len(markers) > 1 or any(m not in legend for m in markers):
            continue
        level, stronger = _claim(next(iter(markers), ""), legend)
        rd = readings(notes, col)
        try:
            c_iv, s_iv = interval(coef), interval(se, floor=Fraction(0))
        except ValueError:
            continue
        c_hi = float(max(abs(c_iv.lo), abs(c_iv.hi)))
        c_lo = 0.0 if c_iv.lo <= 0 <= c_iv.hi else float(min(abs(c_iv.lo), abs(c_iv.hi)))
        if s_iv.lo <= 0:
            continue
        t_face = abs(float(coef.value) / float(se.value))
        t_max = c_hi / float(s_iv.lo)          # the most the printed numbers allow, after rounding
        t_min = c_lo / float(s_iv.hi)          # the least
        cells = [(row, col, "coef", cc.raw), (row, col, "se", se_cell.raw)]
        if stars_cell is not None:
            cells.append((row, col, "stars", stars_cell.raw))
        if level is not None:
            # Over-claim, read the paper's way: one tail where the notes allow it, the normal unless a df is printed,
            # and the largest t that rounding allows. The registered check flags only past every reading; a lead is
            # raised from a ratio of the needed t to that largest t above `margin` (default 1.0: any shortfall).
            need = crit(level, rd.tails_over, rd.df_over)
            if t_max > 0 and need / t_max > margin:
                p = p_from_t(t_max, rd.tails_over, rd.df_over)
                text = (f"After rounding, the printed coefficient and SE give t of at most {t_max:.2f} (p at least "
                        f"{p:.3g}); the marker claims p < {level:g}, which needs t of about {need:.2f}.")
                leads.append(Lead("L3", table.paper_id, table.table_id, cells, text, "stars", "over",
                                  line is not None and level <= line < p,
                                  extra={"ratio": round(need / t_max, 3), "t_face": round(t_face, 3)}))
        elif stronger is not None and col in starred_cols and rd.df_under is not None:
            # No marker in a column that prints markers. Stars kept in a column of their own, or dropped in a
            # reading, explain many of these, so they never count as crossing the line.
            need = crit(stronger, rd.tails_under, rd.df_under)
            if t_min / need > margin:
                text = (f"After rounding, the printed coefficient and SE give t of at least {t_min:.2f}; the estimate "
                        f"is printed without a marker in a column that prints markers, yet the values give p < {stronger:g}.")
                leads.append(Lead("L3u", table.paper_id, table.table_id, cells, text, "stars", "under", False,
                                  extra={"ratio": round(t_min / need, 3), "t_face": round(t_face, 3)}))
    return leads


# L4 -----------------------------------------------------------------------------------------------------

_NUM = re.compile(r"[-−–]?\d*\.?\d+")
_TRIVIAL = {Decimal(0), Decimal(1), Decimal(100)}
_TOTALS = re.compile(r"\b(total|all|overall|sum|constant|intercept|_cons|observations|n|number|count|"
                     r"frequency|sample|cases|respondents|schools|districts|years)\b", re.I)


def sig_digits(raw: str) -> int:
    p = parse_printed(raw)
    if p.value is None:
        return 0
    s = re.sub(r"[^0-9]", "", format(abs(p.value), "f"))
    s = s.lstrip("0")
    return len(s)


def _numeric(table: Table, by: str) -> dict[str, dict[tuple, str]]:
    """Line label -> {(other label, role): raw} for parseable numeric cells, rows or columns."""
    out: dict[str, dict[tuple, str]] = {}
    for c in table.cells:
        p = parse_printed(c.raw)
        if p.value is None or c.role in (Role.STARS,):
            continue
        line, other = (c.row_label, c.col_label) if by == "row" else (c.col_label, c.row_label)
        out.setdefault(line, {})[(other, str(c.role))] = c.raw.strip()
    return out


def _norm_label(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def repeated_lines(table: Table, min_cells: int = DUP_MIN_CELLS) -> list[Lead]:
    """L4a: two rows (or columns) with different labels that print the same numbers in the same places."""
    leads = []
    for by in ("row", "col"):
        lines = {k: v for k, v in _numeric(table, by).items() if not _TOTALS.search(k)}
        names = list(lines)
        for i, x in enumerate(names):
            for y in names[i + 1:]:
                nx, ny = _norm_label(x), _norm_label(y)
                if nx == ny or nx.startswith(ny) or ny.startswith(nx):
                    continue
                common = [k for k in lines[x] if k in lines[y]]
                same = [k for k in common if lines[x][k] == lines[y][k]]
                if len(same) < min_cells or len(same) < len(common):
                    continue
                vals = [parse_printed(lines[x][k]).value for k in same]
                if len({v for v in vals}) < 3 or any(v in _TRIVIAL for v in vals):
                    continue
                if any(sig_digits(lines[x][k]) < 2 for k in same):
                    continue
                cells = []
                for (other, role) in same:
                    r1, c1 = (x, other) if by == "row" else (other, x)
                    r2, c2 = (y, other) if by == "row" else (other, y)
                    cells += [(r1, c1, role, lines[x][(other, role)]), (r2, c2, role, lines[y][(other, role)])]
                what = "rows" if by == "row" else "columns"
                text = (f"The {what} '{x}' and '{y}' print the same {len(same)} numbers in the same places, "
                        f"in every place both fill.")
                leads.append(Lead("L4a", table.paper_id, table.table_id, cells, text, "repeat"))
    return leads


def equal_spreads(table: Table, min_groups: int = SPREAD_MIN_GROUPS) -> list[Lead]:
    """L4b: a row whose SD is printed the same in three or more groups while its means differ."""
    leads = []
    for row in table.rows():
        sds = [c for c in table.cells if c.row_label == row and c.role == Role.SD]
        by_raw: dict[str, list] = {}
        for c in sds:
            if sig_digits(c.raw) >= 3:
                by_raw.setdefault(c.raw.strip(), []).append(c)
        for raw, group in by_raw.items():
            if len(group) < min_groups:
                continue
            means = [table.get(row, c.col_label, Role.MEAN) for c in group]
            vals = {parse_printed(m.raw).value for m in means if m is not None}
            if len(vals) < len(group) or None in vals:
                continue
            cells = [(row, c.col_label, "sd", c.raw) for c in group] + \
                    [(row, m.col_label, "mean", m.raw) for m in means]
            text = (f"Row '{row}' prints the SD {raw} in {len(group)} groups whose means all differ.")
            leads.append(Lead("L4b", table.paper_id, table.table_id, cells, text, "spread"))
    return leads


_DIGIT_ROLES = {Role.COEF, Role.SE, Role.MEAN, Role.SD}


def last_digits(tables: list[Table], min_n: int = DIGITS_MIN, alpha: float = DIGITS_ALPHA) -> list[Lead]:
    """L4c: the last printed decimal digits of a paper's estimates, SEs, means and SDs against even digits.
    Whole numbers are left out (they are often rounded to tens or hundreds); each table counts once."""
    if not tables:
        return []
    tables = list({t.table_id: t for t in tables}.values())
    digits = []
    for t in tables:
        for c in t.cells:
            if c.role in _DIGIT_ROLES and sig_digits(c.raw) >= 3:
                p = parse_printed(c.raw)
                if not p.decimals or p.decimals <= 0 or p.exponent:
                    continue
                s = format(abs(p.value), "f")
                digits.append(int(s[-1]))
    if len(digits) < min_n:
        return []
    counts = Counter(digits)
    obs = [counts.get(d, 0) for d in range(10)]
    chi = stats.chisquare(obs)
    if not (chi.pvalue < alpha):
        return []
    text = (f"Across {len(tables)} tables, {len(digits)} last digits are spread {obs} over 0 to 9; "
            f"even digits would give this or a larger spread with p = {chi.pvalue:.2g}.")
    return [Lead("L4c", tables[0].paper_id, "*", [], text, "digits", extra={"counts": obs, "p": float(chi.pvalue)})]

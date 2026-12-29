"""Made-up data files for calibration (task D6): planted relations, files too weak to flag, and honest files.

Every file is written by the standard library from numbers chosen here; nothing is read from outside. A case is fixed
by its seed, group, family and number, so the same arguments always give the same file, byte for byte.
"""
from __future__ import annotations

import bisect
import csv
import datetime
import io
import math
import random
import statistics
import zipfile
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from xml.sax.saxutils import escape

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"

NEUTRAL = ("burglary", "robbery", "assault", "larceny", "arson", "theft", "vandalism", "arrests", "citations",
           "complaints", "patrols", "calls", "stops", "searches", "seizures", "warrants", "detentions", "releases",
           "admissions", "caseload", "backlog", "staffing", "overtime", "budget", "spending", "income", "poverty",
           "density", "turnover", "vacancy", "enrollment", "attendance", "dropout", "tenure", "lighting",
           "foreclosures", "evictions", "permits", "licenses", "inspections", "violations", "fines", "fees", "bail",
           "parole", "probation", "recidivism", "victims", "offenders", "jurors")

GROUPS = ("planted", "edge", "under", "honest", "words")
RULES = ("copy", "multiple", "shift", "run")
LAYOUTS = ("block", "sheets", "two_headings", "wide", "blanks", "hidden", "csv")
EDGE = ("edge_copy", "edge_run")
UNDER = ("short_copy", "coarse_copy", "two_digit_copy", "low_information_copy", "short_run", "one_value",
         "noisy_multiple", "one_row_off", "affine")
HONEST = ("shared_control", "same_variable", "normalised", "converted", "kelvin", "centred", "rounded", "coarse",
          "recoded", "formulas", "axes", "stacked", "seasonal", "made_up_name", "summary_sheet", "lagged",
          "group_lookup", "missing_codes", "independent")
WORDS = ("near_copy", "inflation", "stacked_no_id", "summary_renamed", "simulation_unnamed")

# none is a rounding of a conversion, a simple fraction or 1/n (rules C1 and C3); 0.283, 1.83 and 0.917 were
# replaced when three-digit roundings began to count
FACTORS = ("0.59", "0.731", "1.37", "2.43", "3.17", "0.293", "4.61", "1.87", "0.941", "6.29", "0.4471", "1.2783")
SHIFTS = ("-0.0042", "0.0137", "1.2843", "-2.5071", "0.3319", "-0.8826", "3.0417", "-0.0593")
CONVERTED = ("2.54", "0.3048", "0.9144", "1.609344", "0.45359237", "3.785411784", "4.184", "365.25", "100", "1000",
             "60", "24", "7", "12", "0.01", "2.2046", "2.20462262", "0.6214", "0.621371192", "3.2808", "3.28084",
             "0.3937", "39.37", "1.0936", "2.471", "0.4047", "35.3147", "28.35", "3.785", "0.4536", "1.6093", "0.2642",
             "0.621", "3.28", "1.61", "0.454", "0.305")  # the last five: three digits, as people type them
INFLATION = ("1.2783", "1.0921", "0.8734")
MADE_UP_NAMES = ("simulated_data", "synthetic_panel", "montecarlo_runs", "bootstrap_results", "example_data",
                 "sim_output", "demo", "test_data", "template", "fake_data", "toy")

_THOUSANDTH = Decimal("0.001")


# ------------------------------------------------------------------------------------------------ writing files

@dataclass(frozen=True)
class Formula:
    text: str
    cached: int | Decimal


def _letters(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def _number(value) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise ValueError("a number cell must be an int or a Decimal")
    return format(value, "f") if isinstance(value, Decimal) else str(value)


def _xml_cell(ref: str, value) -> str:
    if value is None:
        return ""
    if isinstance(value, Formula):
        return f'<c r="{ref}"><f>{escape(value.text)}</f><v>{_number(value.cached)}</v></c>'
    if isinstance(value, str):
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
    return f'<c r="{ref}"><v>{_number(value)}</v></c>'


def write_xlsx(path, sheets) -> Path:
    path = Path(path)
    parts = []
    for i, sheet in enumerate(sheets, 1):
        rows = "".join(f'<row r="{r}">' + "".join(_xml_cell(f"{_letters(c)}{r}", v) for c, v in enumerate(row))
                       + "</row>" for r, row in enumerate(sheet["rows"], 1))
        merged = list(sheet.get("merged", ()))
        tail = (f'<mergeCells count="{len(merged)}">' + "".join(f'<mergeCell ref="{m}"/>' for m in merged)
                + "</mergeCells>") if merged else ""
        parts.append((f"xl/worksheets/sheet{i}.xml",
                      f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{_MAIN}">'
                      f"<sheetData>{rows}</sheetData>{tail}</worksheet>"))
    n = len(parts)
    tags = "".join(f'<sheet name="{escape(s["name"])}" sheetId="{i}" r:id="rId{i}"'
                   + (f' state="{s["state"]}"' if s.get("state") else "") + "/>" for i, s in enumerate(sheets, 1))
    rels = "".join(f'<Relationship Id="rId{i}" Type="{_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                   for i in range(1, n + 1))
    rels += f'<Relationship Id="rId{n + 1}" Type="{_REL}/styles" Target="styles.xml"/>'
    overrides = "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/'
                        'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, n + 1))
    head = [
        ("[Content_Types].xml",
         '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Default Extension="xml" ContentType="application/xml"/>'
         '<Override PartName="/xl/workbook.xml" '
         'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
         '<Override PartName="/xl/styles.xml" '
         'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
         + overrides + "</Types>"),
        ("_rels/.rels",
         f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_PKG}">'
         f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
        ("xl/workbook.xml",
         f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{_MAIN}" xmlns:r="{_REL}">'
         f"<sheets>{tags}</sheets></workbook>"),
        ("xl/_rels/workbook.xml.rels",
         f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_PKG}">{rels}</Relationships>'),
        ("xl/styles.xml",
         f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{_MAIN}">'
         '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
         '<fills count="2"><fill><patternFill patternType="none"/></fill>'
         '<fill><patternFill patternType="gray125"/></fill></fills>'
         '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
         '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
         '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
         '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'),
    ]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in head + parts:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, text)
    return path


def _text_field(value) -> str:
    if value is None:
        return ""
    if isinstance(value, Formula):
        raise ValueError("a text file cannot hold a formula")
    if isinstance(value, str):
        return value
    return _number(value)


def write_text(path, rows, delimiter: str) -> Path:
    path = Path(path)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
    for row in rows:
        writer.writerow([_text_field(v) for v in row])
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(buffer.getvalue())
    return path


@dataclass(frozen=True)
class Target:
    rule: str
    a: tuple
    b: tuple
    factor: Decimal | None = None
    pairs: tuple = ()  # rule 5 (task D7b): (row of a record, row of its repeat), rows of the grid counted from 0


@dataclass(frozen=True)
class Case:
    group: str
    family: str
    file_name: str
    sheets: tuple
    target: Target | None = None


def write_case(case: Case, folder) -> Path:
    path = Path(folder) / case.file_name
    if path.suffix == ".xlsx":
        return write_xlsx(path, case.sheets)
    if path.suffix == ".csv":
        if len(case.sheets) != 1:
            raise ValueError("a CSV file holds one sheet")
        return write_text(path, case.sheets[0]["rows"], ",")
    raise ValueError(f"no writer for {path.suffix!r}")


# ------------------------------------------------------------------------------------------------ values

def fine(rng, n: int, low: int, high: int, places: int, avoid=()) -> list:
    out, seen = [], set(avoid)
    lo, hi = low * 10 ** places, high * 10 ** places
    while len(out) < n:
        v = Decimal(rng.randrange(lo, hi)).scaleb(-places)
        if v in seen or v == v.to_integral_value():
            continue
        seen.add(v)
        out.append(v)
    return out


def background(rng, n: int) -> list:
    places = rng.randint(3, 6)
    low = rng.choice((1, 10, 100))
    return fine(rng, n, low, low * 10, places)


def strong(rng, n: int) -> list:
    """Values for a planted column: at least five significant digits as written, four if the last is a zero."""
    places = rng.randint(4, 6)
    low = rng.choice((1, 10, 100))
    return fine(rng, n, low, low * 10, places)


def _ids(n: int):
    return ("id", list(range(1, n + 1)))


def _units(n: int):
    return ("unit", [f"U{i + 1:04d}" for i in range(n)])


def _one_sheet(columns, name: str = "data") -> tuple:
    n = max(len(c) for _, c in columns)
    rows = [[h for h, _ in columns]] + [[c[r] if r < len(c) else None for _, c in columns] for r in range(n)]
    return ({"name": name, "rows": rows},)


def _pair_headings(rng):
    a, b = rng.sample(NEUTRAL, 2)
    return a, b


# ------------------------------------------------------------------------------------------------ layouts

def _layout(rng, layout: str, n: int, pair, file_name: str):
    """Place the two planted columns, each (heading, n cells), in a layout. Returns sheets and the two places
    (sheet, column, first row, last row) of the planted columns, as whole series."""
    if layout in ("block", "wide", "blanks", "csv", "hidden"):
        k = 200 if layout == "wide" else rng.randint(3, 8)
        bg = [(f"v{j + 1:03d}", background(rng, n)) for j in range(k)]
        if layout == "blanks":
            for _, cells in bg:
                for r in range(1, n - 1):
                    if rng.random() < 0.1:
                        cells[r] = None
        cols = [_units(n), _ids(n)] + bg
        first, second = sorted(rng.sample(range(2, len(cols) + 1), 2))
        cols.insert(first, pair[0])
        cols.insert(second, pair[1])
        name = {"csv": file_name, "hidden": "calc"}.get(layout, "data")
        sheets = _one_sheet(cols, name)
        if layout == "hidden":
            sheets = _one_sheet([_units(n), _ids(n)] + [(f"w{j + 1:03d}", background(rng, n)) for j in range(3)],
                                "data") + ({**sheets[0], "state": "hidden"},)
        return sheets, ((name, first, 1, n), (name, second, 1, n))
    if layout == "sheets":
        # each sheet lists other units, so a copy across sheets is not one variable listed again (rule C3)
        sheets, places = (), [None, None]
        for s, name in enumerate(("2018", "2019", "2020")):
            units = ("unit", [f"U{s}{i + 1:04d}" for i in range(n)])
            cols = [units, ("id", list(range(10000 * s + 1, 10000 * s + n + 1)))] + \
                [(f"v{j + 1:03d}", background(rng, n)) for j in range(rng.randint(2, 5))]
            if s != 1:
                which = 0 if s == 0 else 1
                at = rng.randint(2, len(cols))
                cols.insert(at, pair[which])
                places[which] = (name, at, 1, n)
            sheets += _one_sheet(cols, name)
        return sheets, tuple(places)
    if layout == "two_headings":
        groups = ("Wave 1", "Wave 2", "Wave 3")
        where = (rng.randint(0, 2), rng.randint(0, 2))
        cols = [(None, "unit", _units(n)[1]), (None, "id", _ids(n)[1])]
        places, merged, k = [None, None], [], 0
        for g, label in enumerate(groups):
            members = []
            for _ in range(rng.randint(1, 3)):
                k += 1
                members.append((f"v{k:03d}", background(rng, n)))
            for which in (0, 1):
                if where[which] == g:
                    members.insert(rng.randint(0, len(members)), which)
            start = len(cols)
            for m in members:
                if isinstance(m, int):
                    places[m] = len(cols)
                    cols.append((label, pair[m][0], pair[m][1]))
                else:
                    cols.append((label, m[0], m[1]))
            if len(cols) - start > 1:
                merged.append(f"{_letters(start)}1:{_letters(len(cols) - 1)}1")
        top = [None] * len(cols)
        for g, label in enumerate(groups):
            start = next(i for i, c in enumerate(cols) if c[0] == label)
            top[start] = label
        rows = [top, [h for _, h, _ in cols]] + [[c[r] for _, _, c in cols] for r in range(n)]
        return ({"name": "data", "rows": rows, "merged": merged},), (("data", places[0], 2, n + 1),
                                                                      ("data", places[1], 2, n + 1))
    raise ValueError(f"no layout {layout!r}")


def _planted(rng, rule: str, layout: str, file_name: str, group: str = "planted") -> Case:
    ha, hb = _pair_headings(rng)
    wide = layout == "wide"
    if rule in ("copy", "multiple", "shift"):
        n = rng.randint(30, 60) if wide else rng.randint(20, 120)
        factor = None
        if rule == "copy":
            a = strong(rng, n)
            b = list(a)
        elif rule == "multiple":
            a = fine(rng, n, 100, 1000, 3)
            factor = Decimal(rng.choice(FACTORS))
            b = [(factor * v).quantize(_THOUSANDTH, ROUND_HALF_EVEN) for v in a]
        else:
            a = fine(rng, n, 1, 50, 4)
            factor = Decimal(rng.choice(SHIFTS))
            b = [v + factor for v in a]
        if layout == "blanks":
            for r in range(1, n - 1):
                if rng.random() < 0.1:
                    a[r] = b[r] = None
        sheets, (pa, pb) = _layout(rng, layout, n, ((ha, a), (hb, b)), file_name)
        return Case(group, f"{rule}/{layout}", file_name, sheets, Target(rule, pa, pb, factor))
    if rule != "run":
        raise ValueError(f"no rule {rule!r}")
    length = rng.randint(15, 20) if wide else rng.randint(15, 30)
    need = 2 * length + 13
    n = rng.randint(max(need, 50), max(need, 50) + 20) if wide else rng.randint(max(need, 40), max(need, 40) + 110)
    x = strong(rng, n)
    y = fine(rng, n, 1000, 10000, 3, avoid=x)
    while True:
        i, j = rng.randint(0, n - length), rng.randint(0, n - length)
        if abs(i - j) >= 13:
            break
    y[j:j + length] = x[i:i + length]
    if layout == "blanks":
        for cells, s in ((x, i), (y, j)):
            for r in range(1, n - 1):
                if not s - 1 <= r <= s + length and rng.random() < 0.1:
                    cells[r] = None
    sheets, (pa, pb) = _layout(rng, layout, n, ((ha, x), (hb, y)), file_name)
    ta = (pa[0], pa[1], pa[2] + i, pa[2] + i + length - 1)
    tb = (pb[0], pb[1], pb[2] + j, pb[2] + j + length - 1)
    return Case(group, f"run/{layout}", file_name, sheets, Target("run", ta, tb))


# ------------------------------------------------------------------------------------------------ edge

def _edge(rng, family: str, file_name: str) -> Case:
    if family == "edge_copy":
        n = rng.randint(10, 14)
        a = fine(rng, n, 1, 10, 3)
        cols = [_ids(n), ("burglary", a), ("robbery", list(a))]
        cols += [(f"v{k + 1:03d}", background(rng, n)) for k in range(rng.randint(2, 6))]
        target = Target("copy", ("data", 1, 1, n), ("data", 2, 1, n))
    elif family == "edge_run":
        n = rng.randint(40, 80)
        length = rng.randint(10, 14)
        x = background(rng, n)
        y = fine(rng, n, 1000, 10000, 3, avoid=x)
        while True:
            i, j = rng.randint(0, n - length), rng.randint(0, n - length)
            if abs(i - j) >= 13:
                break
        y[j:j + length] = x[i:i + length]
        cols = [_ids(n), ("burglary", x), ("robbery", y)]
        cols += [(f"v{k + 1:03d}", background(rng, n)) for k in range(rng.randint(18, 58))]
        target = Target("run", ("data", 1, 1 + i, i + length), ("data", 2, 1 + j, j + length))
    else:
        raise ValueError(f"no family {family!r}")
    return Case("edge", family, file_name, _one_sheet(cols), target)


# ------------------------------------------------------------------------------------------------ under the bar

def _under(rng, family: str, file_name: str) -> Case:
    k = Decimal("0.59")
    if family == "short_copy":
        a = background(rng, 9)
        cols = [_ids(9), ("burglary", a), ("robbery", list(a)), ("v001", background(rng, 9))]
    elif family == "coarse_copy":
        a = [rng.randint(1, 5) for _ in range(200)]
        cols = [_ids(200), ("q1", a), ("q2", list(a)), ("v001", background(rng, 200))]
    elif family == "two_digit_copy":
        n = rng.randint(12, 40)
        a = [Decimal(rng.randint(1, 99)).scaleb(-2) for _ in range(n)]
        cols = [_ids(n), ("share_a", a), ("share_b", list(a)), ("v001", background(rng, n))]
    elif family == "low_information_copy":
        a = fine(rng, 9, 1, 10, 3)
        a.insert(rng.randint(0, 9), a[rng.randint(0, 8)])
        cols = [_ids(10), ("burglary", a), ("robbery", list(a))]
    elif family == "short_run":
        n = rng.randint(40, 80)
        x = background(rng, n)
        y = fine(rng, n, 1000, 10000, 3, avoid=x)
        y[25:34] = x[3:12]
        cols = [_ids(n), ("burglary", x), ("robbery", y)]
    elif family == "one_value":
        v = fine(rng, 1, 1, 10, 4)[0]
        a, b = background(rng, 60), background(rng, 60)
        a[0:30] = [v] * 30
        b[20:50] = [v] * 30
        cols = [_ids(60), ("burglary", a), ("robbery", b)]
    elif family == "noisy_multiple":
        n = rng.randint(40, 120)
        a = fine(rng, n, 100, 1000, 3)
        b = [(k * v * (1 + Decimal(rng.randint(-1000, 1000)).scaleb(-6))).quantize(_THOUSANDTH, ROUND_HALF_EVEN)
             for v in a]
        cols = [_ids(n), ("burglary", a), ("robbery", b)]
    elif family == "one_row_off":
        n = rng.randint(40, 120)
        a = fine(rng, n, 100, 1000, 3)
        b = [(k * v).quantize(_THOUSANDTH, ROUND_HALF_EVEN) for v in a]
        r = rng.choice([r for r in range(1, n) if 2 * abs(b[r] - k * a[r]) < _THOUSANDTH])
        b[r] += _THOUSANDTH if b[r] >= k * a[r] else -_THOUSANDTH
        cols = [_ids(n), ("burglary", a), ("robbery", b)]
    elif family == "affine":
        n = rng.randint(40, 120)
        a = fine(rng, n, 100, 1000, 3)
        b = [(Decimal("1.37") * v + Decimal("4.2")).quantize(_THOUSANDTH, ROUND_HALF_EVEN) for v in a]
        cols = [_ids(n), ("burglary", a), ("robbery", b)]
    else:
        raise ValueError(f"no family {family!r}")
    return Case("under", family, file_name, _one_sheet(cols))


# ------------------------------------------------------------------------------------------------ honest

def _median(values):
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _honest(rng, family: str, file_name: str) -> Case:
    n = rng.randint(20, 100)
    if family == "shared_control":
        c = background(rng, n)
        variant = rng.randint(0, 2)
        if variant == 0:
            sheets = _one_sheet([_ids(n), ("Control (exp. 1)", c), ("Treated (exp. 1)", background(rng, n)),
                                 ("Control (exp. 2)", list(c)), ("Treated (exp. 2)", background(rng, n))])
        elif variant == 1:
            sheets = (_one_sheet([_ids(n), ("control", c), ("dose_a", background(rng, n))], "exp1")
                      + _one_sheet([_ids(n), ("Control", list(c)), ("dose_b", background(rng, n))], "exp2"))
        else:
            sheets = _one_sheet([_ids(n), ("placebo group", c), ("arm a", background(rng, n)),
                                 ("comparison", list(c)), ("arm b", background(rng, n))])
    elif family == "same_variable":
        a = background(rng, n)
        ha, hb = rng.choice((("income", "income_w1"), ("Household Income", "household income (2019)"),
                             ("spending", "Spending "), ("tenure", "tenure_wave2")))
        if rng.randint(0, 1) == 0:
            sheets = _one_sheet([_ids(n), (ha, a), ("v001", background(rng, n)), (hb, list(a))])
        else:
            sheets = (_one_sheet([_ids(n), (ha, a), ("v001", background(rng, n))], "wave 1")
                      + _one_sheet([_ids(n), (hb, list(a)), ("v002", background(rng, n))], "wave 2"))
    elif family == "normalised":
        a = fine(rng, n, 100, 1000, 3)
        how = rng.choice(("max", "first", "sum", "mean", "max100", "row"))
        ref = {"max": max(a), "first": a[0], "sum": sum(a), "mean": sum(a) / n, "max100": max(a) / 100,
               "row": a[rng.randint(1, n - 1)]}[how]
        unit = Decimal("1e-8") if how == "sum" else Decimal("1e-6")
        ha, hb = _pair_headings(rng)
        pair = [(ha, a), (hb, [(v / ref).quantize(unit, ROUND_HALF_EVEN) for v in a])]
        if rng.randint(0, 1) == 1:  # the derived column placed before its source (task D6, rule C2)
            pair.reverse()
        sheets = _one_sheet([_ids(n)] + pair + [("v001", background(rng, n))])
    elif family == "converted":
        a = fine(rng, n, 100, 1000, 3)
        f = Decimal(rng.choice(CONVERTED))
        ha, hb = _pair_headings(rng)
        pair = [(ha, a), (hb, [(f * v).quantize(Decimal("1e-6"), ROUND_HALF_EVEN) for v in a])]
        if rng.randint(0, 1) == 1:  # the converted column placed before its source (task D6, rule C2)
            pair.reverse()
        sheets = _one_sheet([_ids(n)] + pair + [("v001", background(rng, n))])
    elif family == "kelvin":
        a = fine(rng, n, 5, 40, 3)
        ha, hb = _pair_headings(rng)
        sheets = _one_sheet([_ids(n), (ha, a), (hb, [v + Decimal("273.15") for v in a])])
    elif family == "centred":
        a = fine(rng, n, 1, 50, 4)
        how = rng.choice(("mean", "median", "first", "min", "max", "last"))
        ref = {"mean": sum(a) / n, "median": _median(a), "first": a[0], "min": min(a), "max": max(a),
               "last": a[-1]}[how]
        if rng.randint(0, 1) == 1:  # the centre typed to fewer places (task D6, rule C4)
            ref = ref.quantize(Decimal(rng.choice(("0.1", "0.01", "0.001"))), ROUND_HALF_EVEN)
        ha, hb = _pair_headings(rng)
        sheets = _one_sheet([_ids(n), (ha, a), (hb, [(v - ref).quantize(Decimal("1e-4"), ROUND_HALF_EVEN) for v in a]),
                             ("v001", background(rng, n))])
    elif family == "rounded":
        a = fine(rng, n, 1, 100, 6)
        ha, hb = _pair_headings(rng)
        sheets = _one_sheet([_ids(n), (ha, a), (hb, [v.quantize(_THOUSANDTH, ROUND_HALF_EVEN) for v in a])])
    elif family == "coarse":
        n = rng.randint(50, 300)
        cols = [_ids(n)] + [(f"q{k + 1}", [rng.randint(1, 5) for _ in range(n)]) for k in range(6)]
        cols += [("age", [rng.randint(18, 80) for _ in range(n)]), ("female", [rng.randint(0, 1) for _ in range(n)]),
                 ("arrests", [rng.choice((0, 0, 0, 1, 1, 2, 3)) for _ in range(n)]),
                 ("share", [Decimal(rng.randint(1, 99)).scaleb(-2) for _ in range(n)])]
        sheets = _one_sheet(cols)
    elif family == "recoded":
        how = rng.choice(("k", "pct", "months", "x10", "typed"))
        if how == "k":
            a = fine(rng, n, 100, 1000, 3)
            cols = [_ids(n), ("income", a), ("income_k", [v / 1000 for v in a])]
        elif how == "pct":
            p = fine(rng, n, 0, 1, 6)
            cols = [_ids(n), ("share", p), ("share_pct", [v * 100 for v in p])]
        elif how == "months":
            m = fine(rng, n, 10, 200, 4)
            cols = [_ids(n), ("sentence years", [(v / 12).quantize(Decimal("1e-6"), ROUND_HALF_EVEN) for v in m]),
                    ("sentence months", m)]  # the derived column first (task D6, rule C2)
        elif how == "x10":
            a = fine(rng, n, 100, 1000, 3)
            cols = [_ids(n), ("score", a), ("score x 10", [v * 10 for v in a])]
        else:  # a fraction typed as a decimal: 1/12, 1/7, 1/24, 5/9, 1/3 (task D6, rule C3)
            a = fine(rng, n, 10, 200, 4)
            f = Decimal(rng.choice(("0.08333", "0.0833", "0.1429", "0.04167", "0.5556", "1.667", "0.3333")))
            ha, hb = _pair_headings(rng)
            cols = [_ids(n), (ha, a), (hb, [(f * v).quantize(Decimal("1e-6"), ROUND_HALF_EVEN) for v in a])]
        sheets = _one_sheet(cols)
    elif family == "formulas":
        a = fine(rng, n, 100, 1000, 3)
        k = Decimal("0.59")
        rows = [["id", "burglary", "robbery", "theft", "arrests"]]
        for r in range(n):
            x = r + 2
            rows.append([r + 1, a[r], Formula(f"B{x}*0.59", (k * a[r]).quantize(_THOUSANDTH, ROUND_HALF_EVEN)),
                         Formula(f"B{x}", a[r]), Formula(f"B{x}+0.0042", a[r] + Decimal("0.0042"))])
        sheets = ({"name": "data", "rows": rows},)
    elif family == "axes":
        n = rng.randint(15, 60)
        y0 = rng.randint(1960, 2000)
        sheets = _one_sheet([("year", list(range(y0, y0 + n))), ("period", list(range(1, n + 1))),
                             ("id", list(range(1001, 1001 + n))), ("id2", list(range(2001, 2001 + n))),
                             ("wavelength", [Decimal(4000 + 5 * i).scaleb(-1) for i in range(n)]),
                             ("dose", [Decimal(125 + 25 * i).scaleb(-3) for i in range(n)])])
    elif family == "stacked":
        people = rng.randint(20, 60)
        base = background(rng, people)
        text_ids = rng.randint(0, 1) == 1
        pid = [f"P{1000 + i}" if text_ids else 1000 + i for i in range(people)]
        if rng.randint(0, 1) == 0:
            rows = [["id", "wave", "baseline_income", "income"]]
            for w in (1, 2, 3):
                cur = background(rng, people)
                rows += [[pid[i], w, base[i], cur[i]] for i in range(people)]
            sheets = ({"name": "panel", "rows": rows},)
        else:
            sheets = ()
            # the second wave may name the repeated column differently (task D6, rule C3)
            names = ("baseline_income", rng.choice(("baseline_income", "income_at_entry", "intake")))
            for w in (1, 2):
                sheets += _one_sheet([("id", pid), (names[w - 1], list(base)), ("income", background(rng, people))],
                                     f"wave {w}")
    elif family == "seasonal":
        years = rng.randint(3, 8)
        factors = [x + Decimal("0.5") for x in fine(rng, 12, 0, 2, 4)]
        names = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        text = rng.randint(0, 1) == 1
        calls = background(rng, 12 * years)
        rows = [["year", "month", "seasonal_factor", "calls"]]
        for y in range(years):
            for m in range(12):
                rows.append([2010 + y, names[m] if text else m + 1, factors[m], calls[12 * y + m]])
        sheets = ({"name": "data", "rows": rows},)
    elif family == "made_up_name":
        name = f"{rng.choice(MADE_UP_NAMES)}{file_name[4:]}"
        inner = _planted(rng, rng.choice(RULES), "block", name)
        return Case("honest", family, name, inner.sheets)
    elif family == "summary_sheet":
        cols = [background(rng, n) for _ in range(4)]
        hs = rng.sample(NEUTRAL, 4)
        raw = _one_sheet([_ids(n)] + [(hs[k], cols[k]) for k in range(4)], "raw")
        if rng.randint(0, 1) == 0:
            summary = _one_sheet([_ids(n)] + [(hs[k], list(cols[k])) for k in (0, 2)], "summary")
        else:
            m = rng.randint(10, n)
            summary = _one_sheet([(hs[k], list(cols[k][:m])) for k in (1, 3)], "summary")
        sheets = raw + summary
    elif family == "lagged":
        places = rng.randint(4, 20)
        years = rng.randint(10, 15)
        cur = background(rng, places * years)
        before = fine(rng, places, 1000, 10000, 3, avoid=cur)
        rows = [["place", "year", "burglary", "prior_year"]]
        if rng.randint(0, 1) == 0:
            for p in range(places):
                for y in range(years):
                    k = p * years + y
                    rows.append([f"City {p + 1}", 2005 + y, cur[k], cur[k - 1] if y else before[p]])
        else:
            for y in range(years):
                for p in range(places):
                    k = y * places + p
                    rows.append([f"City {p + 1}", 2005 + y, cur[k], cur[k - places] if y else before[p]])
        sheets = ({"name": "data", "rows": rows},)
    elif family == "group_lookup":
        states = rng.randint(12, 25)
        counties = [rng.randint(3, 12) for _ in range(states)]
        value = background(rng, states)
        units = [(s, c) for s in range(states) for c in range(counties[s])]
        if rng.randint(0, 1) == 1:
            rng.shuffle(units)
        other = background(rng, 2 * len(units))
        rows = [["state", "county", "year", "state_gini", "burglary"]]
        for t, y in enumerate((2018, 2019)):
            for cid, (s, _) in enumerate(units, 1):
                rows.append([f"S{s + 1:02d}", 10000 + cid, y, value[s], other[t * len(units) + cid - 1]])
        sheets = ({"name": "data", "rows": rows},)
    elif family == "missing_codes":
        n = rng.randint(150, 300)
        block = rng.randint(10, 30)
        start = rng.randint(1, n - block)
        code = rng.choice((-9, -99, -999))
        cols = [_ids(n)]
        for k, heading in enumerate(rng.sample(NEUTRAL, 3)):
            cells = background(rng, n)
            cells[start:start + block] = [code] * block
            cols.append((heading, cells))
        sheets = _one_sheet(cols)
    elif family == "independent":
        n = rng.randint(100, 400)
        pop = [rng.randint(5000, 900000) for _ in range(n)]
        cols = [("agency", [f"A{i:05d}" for i in range(n)]), ("year", [rng.randint(2000, 2020) for _ in range(n)]),
                ("population", pop)]
        for crime in rng.sample(NEUTRAL, 5):
            counts = [rng.randint(0, max(1, p // 300)) for p in pop]
            cols.append((crime, counts))
            cols.append((f"{crime} per 100k",
                         [(Decimal(c) * 100000 / p).quantize(Decimal("0.1"), ROUND_HALF_EVEN) for c, p in zip(counts, pop)]))
        cols.append(("clearance", [Decimal(rng.randint(0, 1000)).scaleb(-3) for _ in range(n)]))
        cols.append(("budget", [Decimal(rng.randint(100000, 99999999)).scaleb(-2) for _ in range(n)]))
        sheets = _one_sheet(cols)
    else:
        raise ValueError(f"no family {family!r}")
    return Case("honest", family, file_name, sheets)


# ------------------------------------------------------------------------------------------------ words only

def _words(rng, family: str, file_name: str) -> Case:
    n = rng.randint(40, 120)
    if family == "near_copy":
        a = fine(rng, n, 100, 1000, 3)
        cap = sorted(a)[math.floor(n * 0.95)]
        sheets = _one_sheet([_ids(n), ("inc_raw", a), ("inc_tc", [min(v, cap) for v in a])])
    elif family == "inflation":
        a = fine(rng, n, 100, 1000, 3)
        f = Decimal(rng.choice(INFLATION))
        sheets = _one_sheet([_ids(n), ("cost_a", a), ("cost_b", [(f * v).quantize(Decimal("0.01"), ROUND_HALF_EVEN)
                                                                  for v in a])])
    elif family == "stacked_no_id":
        people = rng.randint(20, 60)
        base = background(rng, people)
        rows = [["wave", "baseline_income", "income"]]
        for w in (1, 2):
            cur = background(rng, people)
            rows += [[w, base[i], cur[i]] for i in range(people)]
        sheets = ({"name": "panel", "rows": rows},)
    elif family == "summary_renamed":
        a = background(rng, n)
        sheets = _one_sheet([_ids(n), ("burglary", a)], "raw") + _one_sheet([_ids(n), ("B_total", list(a))], "summary")
    elif family == "simulation_unnamed":
        a = background(rng, n)
        sheets = _one_sheet([_ids(n), ("scenario_1", a), ("scenario_2", list(a)), ("scenario_3", background(rng, n))])
    else:
        raise ValueError(f"no family {family!r}")
    return Case("words", family, file_name, sheets)


# ------------------------------------------------------------------------------------------------ rule 5: records

DUPLICATE = "duplicate"
DUP_UNDER = ("duplicate_short", "duplicate_coarse")
DUP_HONEST = ("survey_correlated", "survey_skip", "panel_long", "expanded", "same_unit_twice", "aggregate")

_NORMAL = statistics.NormalDist()
_ID_HEADINGS = ("id", "respid", "caseid", "ResponseId", "record")


def _item_params(rng, k: int, points: int, low: float, high: float, reversed_share: float = 0.0) -> list:
    """k items on 1..points: each its loading on one latent trait, drawn from low to high, and its own cut points.
    A share of the items is worded the other way round and kept as answered, so a respondent high on the trait
    answers them low."""
    base = [_NORMAL.inv_cdf(j / points) for j in range(1, points)]
    out = []
    for _ in range(k):
        loading = rng.uniform(low, high)
        shift = rng.uniform(-0.6, 0.6)
        sign = -1 if rng.random() < reversed_share else 1
        out.append((sign * loading, math.sqrt(1 - loading * loading), [c + shift for c in base]))
    return out


def _answer(rng, params, thetas) -> list:
    return [[1 + bisect.bisect(cuts, loading * t + rest * rng.gauss(0, 1)) for t in thetas]
            for loading, rest, cuts in params]


def _reversed_share(rng) -> float:
    return rng.choice((0.0, 0.0, rng.uniform(0.2, 0.5)))


def _line_value(rng, points: int) -> int:
    return rng.choice((1, (points + 1) // 2, (points + 1) // 2, points, points, rng.randint(1, points)))


def _straight_lines(rng, items, points: int, same: float, one_off: float) -> None:
    """Make a share `same` of the records give one answer to every item, and a share `one_off` the same answer to
    every item but one."""
    for r in range(len(items[0])):
        u = rng.random()
        if u >= same + one_off:
            continue
        v = _line_value(rng, points)
        for col in items:
            col[r] = v
        if u >= same:
            items[rng.randrange(len(items))][r] = v + 1 if v < points else v - 1


def _extreme_style(rng, items, points: int, share: float) -> None:
    """Make a share of the records answer only with the ends of the scale: below the middle as 1, above as `points`
    (an extreme response style)."""
    mid = (points + 1) / 2
    for r in range(len(items[0])):
        if rng.random() < share:
            for col in items:
                v = col[r]
                col[r] = 1 if v < mid else points if v > mid else rng.choice((1, points))


def _four_digits(x: float) -> int:
    return int(float(f"{max(x, 1000.0):.4g}"))


def _demographics(rng, n: int, kind: str) -> list:
    """Columns about the respondent: none; coarse groups; age in years; or rich, as survey exports often hold."""
    out = []
    if kind == "none":
        return out
    if kind == "coarse":
        out.append(("age_group", [rng.randint(1, 6) for _ in range(n)]))
        out.append(("sex", [rng.randint(1, 2) for _ in range(n)]))
        out.append(("region", [rng.randint(1, 4) for _ in range(n)]))
        out.append(("education", [rng.randint(1, 5) for _ in range(n)]))
        return out
    out.append(("age", [rng.randint(18, 90) for _ in range(n)]))
    out.append(("sex", [rng.randint(1, 2) for _ in range(n)]))
    out.append(("education", [rng.randint(1, 6) for _ in range(n)]))
    if kind == "years":
        return out
    start, days = datetime.date(2019, 3, 1), rng.randint(20, 90)
    zips = rng.sample(range(10000, 100000), rng.randint(20, 300))
    extra = (("interview_date", lambda: (start + datetime.timedelta(days=rng.randrange(days))).isoformat()),
             ("duration_sec", lambda: rng.randint(240, 3600)),
             ("zip", lambda: rng.choice(zips)),
             ("income", lambda: _four_digits(math.exp(rng.gauss(10.8, 0.6)))),
             ("weight", lambda: Decimal(rng.randint(200000, 5000000)).scaleb(-6)))
    for heading, draw in extra:
        if rng.random() < 0.8:
            out.append((heading, [draw() for _ in range(n)]))
    return out


def _survey(rng, n: int, k: int, points: int, loads: tuple, kind: str, same: float, one_off: float):
    """(demographic columns, item columns) of n respondents to k correlated items."""
    thetas = [rng.gauss(0, 1) for _ in range(n)]
    items = _answer(rng, _item_params(rng, k, points, *loads, _reversed_share(rng)), thetas)
    _extreme_style(rng, items, points, same)
    _straight_lines(rng, items, points, same, one_off)
    prefix = rng.choice(("q", "item", "Q", "x"))
    return _demographics(rng, n, kind), [(f"{prefix}{j + 1:02d}", items[j]) for j in range(k)]


def _id_column(rng, n: int, heading: str | None = None):
    heading = heading or rng.choice(_ID_HEADINGS)
    style = rng.randint(0, 2)
    if style == 0:
        return heading, list(range(1, n + 1))
    if style == 1:
        return heading, rng.sample(range(100000, 1000000), n)
    return heading, [f"R_{x:08X}" for x in rng.sample(range(16 ** 8), n)]


def _with_repeats(rng, cols, repeats: int):
    """The columns with `repeats` records listed a second time, each at a random place; and the pairs (place of a
    record, place of its second listing), counted from 0."""
    n = len(cols[0][1])
    sources = rng.sample(range(n), repeats)
    order = list(range(n))
    for s in sources:
        order.insert(rng.randint(0, len(order)), s)
    places = {}
    for at, s in enumerate(order):
        places.setdefault(s, []).append(at)
    pairs = tuple(sorted(tuple(places[s]) for s in sources))
    return [(h, [values[i] for i in order]) for h, values in cols], pairs


def _blank_items(rng, items) -> None:
    share = rng.uniform(0.03, 0.1)
    for _, values in items:
        for r in range(len(values)):
            if rng.random() < share:
                values[r] = None


def _grid(cols, top=None) -> list:
    n = max(len(c) for _, c in cols)
    rows = [[h for h, _ in cols]] + [[c[r] for _, c in cols] for r in range(n)]
    return ([top] if top is not None else []) + rows


def _dup_planted(rng, layout: str, file_name: str) -> Case:
    """A survey sheet with 1 to 50 records listed again with new ids, at random places (task D7b)."""
    wide = layout == "wide"
    n = rng.randint(300, 600) if wide else rng.randint(300, 2000)
    k = rng.randint(60, 120) if wide else rng.randint(10, 30)
    points = rng.choice((5, 7))
    demo, items = _survey(rng, n, k, points, (0.4, 0.8), "rich", 0.02, 0.02)
    if layout == "blanks":
        _blank_items(rng, items)
    repeats = rng.randint(1, 50)
    cols, pairs = _with_repeats(rng, demo + items, repeats)
    cols = [_id_column(rng, n + repeats)] + cols
    top = 1
    if layout in ("block", "wide", "blanks", "csv"):
        name = file_name if layout == "csv" else "data"
        sheets = ({"name": name, "rows": _grid(cols)},)
    elif layout == "hidden":
        name = "responses"
        readme = {"name": "readme", "rows": [["About this file"], ["One row for each response."],
                                             [f"Answers run from 1 to {points}."]]}
        sheets = (readme, {"name": name, "rows": _grid(cols), "state": "hidden"})
    elif layout == "two_headings":
        name, front = "data", 1 + len(demo)
        heads = [None] * len(cols)
        heads[0], heads[front] = "Background", "Questions"
        merged = [f"A1:{_letters(front - 1)}1", f"{_letters(front)}1:{_letters(len(cols) - 1)}1"]
        sheets = ({"name": name, "rows": _grid(cols, heads), "merged": merged},)
        top = 2
    elif layout == "sheets":
        names = ("2018", "2019", "2020")[:rng.randint(2, 3)]
        at = rng.randrange(len(names))
        name = names[at]
        sheets = ()
        for s, sheet_name in enumerate(names):
            if s == at:
                sheets += ({"name": sheet_name, "rows": _grid(cols)},)
                continue
            m = rng.randint(300, 1000)
            other_demo, other_items = _survey(rng, m, k, points, (0.4, 0.8), "rich", 0.02, 0.02)
            sheets += ({"name": sheet_name, "rows": _grid([_id_column(rng, m)] + other_demo + other_items)},)
    else:
        raise ValueError(f"no layout {layout!r}")
    pairs = tuple((a + top, b + top) for a, b in pairs)
    return Case("planted", f"{DUPLICATE}/{layout}", file_name, sheets, Target("duplicate_rows", (name,), (), None,
                                                                              pairs))


def _dup_under(rng, family: str, file_name: str) -> Case:
    if family == "duplicate_short":  # seven fine columns, as test DR4: below the bar whatever is repeated
        n = rng.randint(30, 200)
        cols = [(f"v{j + 1:03d}", background(rng, n)) for j in range(7)]
        repeats = rng.randint(1, 3)
    elif family == "duplicate_coarse":  # six columns on 1 to 4
        n = rng.randint(100, 1000)
        cols = [(f"c{j + 1}", [rng.randint(1, 4) for _ in range(n)]) for j in range(6)]
        repeats = rng.randint(1, 20)
    else:
        raise ValueError(f"no family {family!r}")
    cols, _ = _with_repeats(rng, cols, repeats)
    return Case("under", family, file_name, ({"name": "data", "rows": _grid([_ids(n + repeats)] + cols)},))


def _poisson(rng, mean: float) -> int:
    if mean >= 30:
        return max(0, round(rng.gauss(mean, math.sqrt(mean))))
    limit, k, p = math.exp(-mean), 0, rng.random()
    while p > limit:
        k += 1
        p *= rng.random()
    return k


def _skip_blocks(rng, items, thetas_hint=None) -> list:
    """Items in blocks; before each block after the first, a screening question (1 yes, 2 no). A no blanks the whole
    block."""
    out, at, b = [], 0, 0
    n = len(items[0][1])
    while at < len(items):
        size = rng.randint(4, 10)
        block = items[at:at + size]
        if b:
            no = rng.uniform(0.2, 0.6)
            screen = [2 if rng.random() < no else 1 for _ in range(n)]
            out.append((f"s{b}_any", screen))
            for _, values in block:
                for r in range(n):
                    if screen[r] == 2:
                        values[r] = None
        out += block
        at += size
        b += 1
    return out


def _dup_honest(rng, family: str, number: int) -> Case:
    """Honest files of rule 5: none may be flagged (task D7b)."""
    as_csv = rng.random() < 0.5
    file_name = f"file_{number:05d}{'.csv' if as_csv else '.xlsx'}"
    name = file_name if as_csv else "data"
    if family in ("survey_correlated", "survey_skip"):
        n = rng.randint(500, 5000)
        k = rng.randint(10, 40)
        points = rng.choice((5, 7))
        kind = rng.choice(("coarse", "coarse", "none", "years", "rich"))
        demo, items = _survey(rng, n, k, points, (0.6, 0.9), kind, 0.05, 0.05)
        if family == "survey_skip":
            items = _skip_blocks(rng, items)
        cols = [_id_column(rng, n)] + demo + items
    elif family == "panel_long":
        waves = rng.randint(2, 5)
        people = rng.randint(100, 5000 // waves)
        k = rng.randint(10, 30)
        points = rng.choice((5, 7))
        params = _item_params(rng, k, points, 0.6, 0.9, _reversed_share(rng))
        trait = [rng.gauss(0, 1) for _ in range(people)]
        fixed = [("sex", [rng.randint(1, 2) for _ in range(people)]),
                 ("birth_year", [rng.randint(1940, 2002) for _ in range(people)]),
                 ("education", [rng.randint(1, 5) for _ in range(people)]),
                 ("region", [rng.randint(1, 4) for _ in range(people)])]
        liners = {p: _line_value(rng, points) for p in range(people) if rng.random() < 0.05}
        extreme = [p for p in range(people) if rng.random() < 0.05]
        mid = (points + 1) / 2
        answers = []
        for _ in range(waves):
            items = _answer(rng, params, [t + rng.gauss(0, 0.3) for t in trait])
            for col in items:
                for p in extreme:
                    col[p] = 1 if col[p] < mid else points if col[p] > mid else rng.choice((1, points))
            for p, v in liners.items():
                for col in items:
                    col[p] = v
            _straight_lines(rng, items, points, 0.0, 0.05)
            answers.append(items)
        pid = _id_column(rng, people, rng.choice(("pid", "person_id", "id")))[1]
        by_person = rng.randint(0, 1) == 1
        order = [(p, w) for p in range(people) for w in range(waves)] if by_person else \
            [(p, w) for w in range(waves) for p in range(people)]
        wave_name, wave_value = rng.choice((("wave", lambda w: w + 1), ("year", lambda w: 2010 + 2 * w)))
        cols = [(rng.choice(("pid", "person_id", "id")), [pid[p] for p, _ in order]),
                (wave_name, [wave_value(w) for _, w in order])]
        cols += [(h, [v[p] for p, _ in order]) for h, v in fixed]
        cols += [(f"q{j + 1:02d}", [answers[w][j][p] for p, w in order]) for j in range(k)]
    elif family == "expanded":
        dims = [("sex", (1, 2)), ("age_group", (1, 2, 3, 4)), ("region", (1, 2, 3, 4)), ("education", (1, 2, 3)),
                ("employed", (0, 1)), ("victim", (0, 1)), ("reported", (0, 1))]
        if rng.randint(0, 1) == 1:
            dims.pop(rng.randrange(len(dims)))
        shares = [[rng.uniform(0.3, 1.0) for _ in codes] for _, codes in dims]
        n = rng.randint(300, 3000)
        cases = [tuple(rng.choices(codes, weights)[0] for (_, codes), weights in zip(dims, shares)) for _ in range(n)]
        if rng.randint(0, 1) == 1:
            cases.sort()  # listed cell by cell, as an expansion of a table is often written
        cols = [(h, [c[d] for c in cases]) for d, (h, _) in enumerate(dims)]
        if number % 2 == 1:  # the table's count beside every case it stands for
            count = Counter(cases)
            cols.append((rng.choice(("freq", "frequency", "count", "fweight")), [count[c] for c in cases]))
    elif family == "same_unit_twice":
        n = rng.randint(300, 3000)
        k = rng.randint(10, 30)
        demo, items = _survey(rng, n, k, rng.choice((5, 7)), (0.4, 0.8), rng.choice(("rich", "years")), 0.02, 0.02)
        heading, ids = _id_column(rng, n, rng.choice(("id", "respid", "caseid", "PersonID", "hhid", "participant")))
        cols = [(heading, ids)] + demo + items
        twice = rng.sample(range(n), max(1, round(n * rng.uniform(0.01, 0.05))))
        if rng.randint(0, 1) == 1:  # the merge lists the second copy right after the first
            again = set(twice)
            order = [i for r in range(n) for i in ((r, r) if r in again else (r,))]
        else:  # or at the end
            order = list(range(n)) + sorted(twice)
        cols = [(h, [v[i] for i in order]) for h, v in cols]
    elif family == "aggregate":
        states = rng.randint(3, 12)
        counties = [rng.randint(5, 30) for _ in range(states)]
        years = rng.randint(5, 15)
        while sum(counties) * years > 5000:
            years -= 1
        crimes = rng.sample(NEUTRAL[:24], rng.randint(6, 12))
        rates = [10 ** rng.uniform(-4.5, -2.5) for _ in crimes]
        full = rng.randint(0, 1) == 1
        heads = ["state", "county"] + (["fips"] if full else []) + ["year"] + (["population"] if full else []) + crimes
        rows = [heads]
        for s in range(states):
            for c in range(counties[s]):
                pop = int(math.exp(rng.gauss(9.5, 1.3)))
                for y in range(years):
                    row = [f"S{s + 1:02d}", f"County {c + 1:03d}"] + ([1000 * (s + 1) + c + 1] if full else [])
                    row += [2005 + y] + ([pop] if full else [])
                    row += [_poisson(rng, pop * rate) for rate in rates]
                    rows.append(row)
        return Case("honest", family, file_name, ({"name": name, "rows": rows},))
    else:
        raise ValueError(f"no family {family!r}")
    return Case("honest", family, file_name, ({"name": name, "rows": _grid(cols)},))


# ------------------------------------------------------------------------------------------------ the cases

def families(group: str) -> tuple:
    if group == "planted":
        return tuple(f"{r}/{lay}" for r in RULES for lay in LAYOUTS)
    return {"edge": EDGE, "under": UNDER, "honest": HONEST, "words": WORDS}[group]


def make_case(group: str, family: str, seed, number: int) -> Case:
    rng = random.Random(f"{seed}:{group}:{family}:{number}")
    if group == "planted" and family.partition("/")[0] == DUPLICATE:
        layout = family.partition("/")[2]
        if layout not in LAYOUTS:
            raise ValueError(f"no family {family!r}")
        return _dup_planted(rng, layout, f"file_{number:05d}{'.csv' if layout == 'csv' else '.xlsx'}")
    if group == "under" and family in DUP_UNDER:
        return _dup_under(rng, family, f"file_{number:05d}.xlsx")
    if group == "honest" and family in DUP_HONEST:
        return _dup_honest(rng, family, number)
    if group == "planted":
        rule, _, layout = family.partition("/")
        if rule not in RULES or layout not in LAYOUTS:
            raise ValueError(f"no family {family!r}")
        return _planted(rng, rule, layout, f"file_{number:05d}{'.csv' if layout == 'csv' else '.xlsx'}")
    file_name = f"file_{number:05d}.xlsx"
    if group == "edge":
        return _edge(rng, family, file_name)
    if group == "under":
        return _under(rng, family, file_name)
    if group == "honest":
        return _honest(rng, family, file_name)
    if group == "words":
        return _words(rng, family, file_name)
    raise ValueError(f"no group {group!r}")


def jobs(per_family: int) -> list:
    if isinstance(per_family, bool) or not isinstance(per_family, int) or per_family < 1:
        raise ValueError("per_family must be a whole number, at least 1")
    out = [("planted", f"{rule}/{LAYOUTS[i % len(LAYOUTS)]}") for rule in RULES for i in range(per_family)]
    for group, names in (("edge", EDGE), ("under", UNDER), ("honest", HONEST), ("words", WORDS)):
        out += [(group, name) for name in names for _ in range(per_family)]
    return out


def dup_jobs(per_family: int) -> list:
    """The files of rule 5 (task D7b), numbered after every file of `jobs`, so that no earlier file changes."""
    if isinstance(per_family, bool) or not isinstance(per_family, int) or per_family < 1:
        raise ValueError("per_family must be a whole number, at least 1")
    out = [("planted", f"{DUPLICATE}/{LAYOUTS[i % len(LAYOUTS)]}") for i in range(per_family)]
    for group, names in (("under", DUP_UNDER), ("honest", DUP_HONEST)):
        out += [(group, name) for name in names for _ in range(per_family)]
    return out

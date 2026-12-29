"""Made-up data files for the Data Check tests, written without either reader of `data_check.reader`."""
from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def letters(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def _cell(ref: str, value, strings: list | None) -> str:
    if value is None:
        return ""
    if isinstance(value, tuple):
        kind = value[0]
        if kind == "f":      # ("f", formula, cached number)
            return f'<c r="{ref}"><f>{escape(value[1])}</f><v>{value[2]!r}</v></c>'
        if kind == "raw":    # ("raw", text of <v>)
            return f'<c r="{ref}"><v>{value[1]}</v></c>'
        if kind == "b":
            return f'<c r="{ref}" t="b"><v>{value[1]}</v></c>'
        if kind == "e":
            return f'<c r="{ref}" t="e"><v>{escape(value[1])}</v></c>'
        if kind == "date":   # ("date", serial number) with a date number format
            return f'<c r="{ref}" s="1"><v>{value[1]!r}</v></c>'
        raise ValueError(kind)
    if isinstance(value, str):
        if strings is not None:
            if value not in strings:
                strings.append(value)
            return f'<c r="{ref}" t="s"><v>{strings.index(value)}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
    return f'<c r="{ref}"><v>{value!r}</v></c>'


def write_xlsx(path, sheets, shared_strings: bool = False, extra: dict | None = None,
               doctype_in: str | None = None) -> Path:
    """sheets: list of dicts with name, rows, and optionally state ("hidden"), merged (["A1:B1"]),
    hidden_cols ([0-based column]). extra: more zip members {name: bytes}. doctype_in: a part to spoil with a DOCTYPE."""
    path = Path(path)
    strings: list | None = [] if shared_strings else None
    parts = {}
    for i, sheet in enumerate(sheets, 1):
        rows_xml = []
        for r, row in enumerate(sheet["rows"], 1):
            cells = "".join(_cell(f"{letters(c)}{r}", v, strings) for c, v in enumerate(row))
            rows_xml.append(f'<row r="{r}">{cells}</row>')
        cols = "".join(f'<col min="{c + 1}" max="{c + 1}" width="9" hidden="1"/>' for c in sheet.get("hidden_cols", []))
        merged = "".join(f'<mergeCell ref="{m}"/>' for m in sheet.get("merged", []))
        parts[f"xl/worksheets/sheet{i}.xml"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{MAIN}">'
            + (f"<cols>{cols}</cols>" if cols else "")
            + f'<sheetData>{"".join(rows_xml)}</sheetData>'
            + (f'<mergeCells count="{len(sheet["merged"])}">{merged}</mergeCells>' if merged else "")
            + "</worksheet>")
    sheet_tags = "".join(
        f'<sheet name="{escape(s["name"])}" sheetId="{i}" r:id="rId{i}"'
        + (f' state="{s["state"]}"' if s.get("state") else "") + "/>"
        for i, s in enumerate(sheets, 1))
    parts["xl/workbook.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{MAIN}" '
                                f'xmlns:r="{REL}"><sheets>{sheet_tags}</sheets></workbook>')
    n = len(sheets)
    rels = "".join(f'<Relationship Id="rId{i}" Type="{REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                   for i in range(1, n + 1))
    rels += f'<Relationship Id="rId{n + 1}" Type="{REL}/styles" Target="styles.xml"/>'
    if strings is not None:
        rels += f'<Relationship Id="rId{n + 2}" Type="{REL}/sharedStrings" Target="sharedStrings.xml"/>'
        items = "".join(f'<si><t xml:space="preserve">{escape(s)}</t></si>' for s in strings)
        parts["xl/sharedStrings.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst xmlns="{MAIN}" '
                                         f'count="{len(strings)}" uniqueCount="{len(strings)}">{items}</sst>')
    parts["xl/_rels/workbook.xml.rels"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                           f'<Relationships xmlns="{PKG}">{rels}</Relationships>')
    parts["xl/styles.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{MAIN}">'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    parts["_rels/.rels"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG}">'
                            f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, n + 1))
    if strings is not None:
        overrides += ('<Override PartName="/xl/sharedStrings.xml" '
                      'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>')
    parts["[Content_Types].xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + overrides + "</Types>")
    if doctype_in:
        head, rest = parts[doctype_in].split("?>", 1)
        parts[doctype_in] = head + '?><!DOCTYPE x [<!ENTITY a "aaaa">]>' + rest
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


def write_text(path, text: str) -> Path:
    path = Path(path)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    return path


def wells(n: int = 20, seed: int = 7) -> list:
    """n six-decimal readings, all different, none in a constant step."""
    out, x = [], seed
    for _ in range(n):
        x = (x * 1103515245 + 12345) % 2147483648
        out.append(round(2 + (x % 5000000) / 1000000, 6))
    assert len(set(out)) == n
    return out

"""Item C8 of the medical pool rules: which of pool 5's flags are taken forward.

"For this pool a flag is taken forward only if the flagged number is in a row reporting an outcome the paper
itself names as primary, or is a number the abstract reports as a result. Code decides this from the two
readings. Other flags are recorded and counted and go no further."

Code only, no model call. Taking a flag forward needs evidence; in doubt it stays recorded.

(a) Abstract: a flagged cell's printed number appears in the abstract as a reported result: not a group
    size, table or version number, year, date or registry id. The abstract is what the finder of
    table_check.verify.conclusions reads up to an end line; with no end line there is none.
(b) Primary outcome: a flagged row's label is the outcome the paper names, as the complement of "primary
    outcome was / is / :" or the subject of "was the primary outcome"; or the row label says primary of an
    outcome or analysis; or the table's caption says "primary outcome" or "primary end point".

`verify` takes a run folder and checks every flag in it, so the step writes a second run folder that holds
only the flags taken forward, held flags included, and `verify` is pointed at that one. The first folder is
not changed, apart from the record takeforward.json.
"""
from __future__ import annotations

import json
import re
import shutil
import unicodedata
from pathlib import Path

from table_check.batch import _json_text, _read_outcome, _write_atomic
from table_check.evidence import Ledger
from table_check.gate import agree
from table_check.model import Role, resolve_paren_roles, table_from_dict
from table_check.reading.context import paper_lines
from table_check.reading.paper import open_paper, read_frames
from table_check.verify.conclusions import ABSTRACT_END, ABSTRACT_MAX, HEADING_MAX, NUMBER_DIGITS, key_sections
from table_check.verify.run import _flag_of

RECORD = "takeforward.json"


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"[−‐‑‒–—]", "-", text)
    text = re.sub(r"(?<=\d)[·∙](?=\d)", ".", text)
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)


# --- (a) a number of the abstract ----------------------------------------------------------------

_PRINTED = re.compile(r"([<>≤≥])?\s*(-)?\s*(\d+(?:\.\d+)?|\.\d+)\s*(%)?")
# After a number these make it a time or a dose, not a result; "mg/dL" or "mL/min" is a level, which may be one.
_UNIT_AFTER = re.compile(r"\s*-?\s*(?:weeks?|months?|years?|days?|hours?|h\b|minutes?|min\b|sessions?|"
                         r"(?:mg|ml|g)\b(?!\s*/\s*(?:d?l|ml|min)\b))")


_MONTH = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
          r"jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b\.?")
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_DATE = re.compile(
    r"(?<![\d.])(?:\d{1,4}([/-])\d{1,2}\1\d{1,4}|\d{1,2}\.\d{1,2}\.(?:19|20)\d\d|\d{1,2}/(?:19|20)\d\d)(?!\d)"
    rf"|(?<![\d.])\b(?:{_DAY}\s+{_MONTH}(?:,?\s*(?:19|20)\d\d)?|{_MONTH}\s*(?:{_DAY}\b,?\s*)?(?:(?:19|20)\d\d)?)")
_REGISTRY = re.compile(r"\b(?:isrctn|nct|actrn|ctri|chictr|irct|drks|umin|euctr|eudract|pactr|kct|jrct)"
                       r"\S{0,30}\s*(?:(?:number|no\.?|id)\s*)?[:#]?\s*\S{0,30}$")
_PEOPLE = re.compile(r"\b(?:participants?|patients?|subjects?|wom[ae]n|m[ae]n|adults?|children|people|persons?|"
                     r"individuals?|infants?|volunteers?)\b")
# A number in a clause that tells who was taken into the study is a count or a method value.
_ENROLMENT = re.compile(r"\b(?:enrol\w*|randomi[sz]\w*|recruit\w*|included|allocated|a total of)\b")
_BOUNDARY = re.compile(r"[;,()!?]|\.(?!\d)|:(?!\d)")


def in_abstract(raw: str, abstract: str, percent: bool = False) -> str | None:
    """The printed number of a cell, when the abstract reports it too; else None. The digits must be the same
    and stand alone ("1.2" is not in "11.25", "IL-1.2", "1.2x10" or "1.2e-3"), with the same sign and the same
    "<" or ">". A group size ("n = 40"), a table or version number, a date or a registry id is no result, nor
    is any number in a clause about enrolment or allocation, or one with a time or dose unit. A whole number
    printed as a percentage needs the % in the abstract. Any other whole number needs NUMBER_DIGITS digits, as
    in the conclusions filter (a bare 3 or 12 is as often "phase 3" or an affiliation mark), and must not open
    a word, be a year, or be followed in its clause by a word for the people counted."""
    m = _PRINTED.search(_norm(raw))
    if m is None:
        return None
    comparator, sign, digits, mark = m.groups()
    text = _norm(abstract)
    dates = [d.span() for d in _DATE.finditer(text) if any(c.isdigit() for c in d.group())]
    whole = "." not in digits
    percent = percent or bool(mark)
    for hit in re.finditer(rf"(?<![\d.]){re.escape(digits)}(?!\d|\.\d)", text):
        before, after = text[: hit.start()], text[hit.end():]
        if re.search(r"[a-z]-?$", before):
            continue                                   # part of a name: T0, IL-6
        if any(a <= hit.start() < b for a, b in dates) or _REGISTRY.search(before[-80:]):
            continue
        if re.search(r"\bn\s*=\s*$|\b(?:tables?|version|v\.)\s*$", before):
            continue
        if re.match(r"\s*(?:[x×*]\s*10|e[+-]?\d)", after):
            continue
        rest = _BOUNDARY.split(after)[0]                # what is left of the number's clause
        if _ENROLMENT.search(f"{_BOUNDARY.split(before)[-1]}{hit.group()}{rest}"):
            continue
        if not percent and _UNIT_AFTER.match(after):
            continue
        # A dash is a range only when it is closed up after a number ("0.5-1.2"); any other is a minus sign.
        minus = re.search(r"-\s*$", before) is not None and re.search(r"[\d%]-$", before) is None
        if minus != bool(sign):
            continue
        if minus:
            before = before.rstrip()[:-1]
        found = re.search(r"([<>≤≥])\s*$", before)
        if (found.group(1) if found else None) != comparator:
            continue
        if whole and percent and not re.match(r"\s*(?:%|percent)", after):
            continue
        if whole and not percent and (
                len(digits) < NUMBER_DIGITS or re.match(r"[a-z]|\s*%|/\d", after) or _PEOPLE.search(rest) or (len(digits) == 4 and 1900 <= int(digits) <= 2099)):
            continue
        return (comparator or "") + (sign or "") + digits + ("%" if mark else "")
    return None


# --- (b) a primary outcome -----------------------------------------------------------------------

_OUTCOME = (r"\b(?:primary|main)\s+(?:efficacy\s+|clinical\s+|study\s+|health\s+)?(?:outcomes?|end[\s-]?points?)"
            r"(?:\s+(?:measures?|variables?|parameters?))?\b")
# "The primary outcome was X", "primary end point: X".
_FORWARD = re.compile(
    _OUTCOME + r"\s*(?:\([^)]{0,40}\)\s*)?(?:of\s+(?:this|the|our)\s+(?:study|trial)\s*)?"
    r"(?:(?:was|were|is|are)\b|:)", re.I)
# "X was the primary outcome".
_BACKWARD = re.compile(r"\b(?:was|were|is|are)\s+(?:the|our|a|one\s+of\s+the)\s+(?=" + _OUTCOME + ")", re.I)
# A sentence that denies, or that tells of another study, names nothing.
_DOUBT = re.compile(r"\b(?:not|no|never|nor|neither|cannot)\b|n't\b|\bet\s+al\b|\b(?:previous(?:ly)?|prior|unlike)\b", re.I)
_OTHERS = re.compile(r"(?i:\breported\s+that\b|\btrials?\s+where\b|"
                     r"\bin\s+the\s+(?!(?:present|current)\b)(?:[\w-]+\s+){1,3}(?:trial|study)\b)"
                     r"|\b[A-Z][a-z]+(?:\s+and\s+(?:colleagues|[A-Z][a-z]+))?\s+(?:reported|found|showed)\b")
# What may follow "X was the primary outcome": the end of its clause, or how it was measured.
_AFTER_OUTCOME = re.compile(r"\s*(?:of\s+(?:this|the|our)\s+(?:study|trial)\b\s*)?"
                            r"(?:$|[.;,:!?()]|(?:was|were)\s+(?:measured|assessed)\b|(?:while|whereas|whilst|but)\b|"
                            r"and\b(?=[^.;,]*?\b(?:was|were|is|are)\b))", re.I)
_CLAUSE = re.compile(r"[;,!?]|\.(?!\d)|:\s|\b(?:while|whereas|whilst|but|secondary|exploratory)\b"
                     r"|\band\b(?=[^.;,]*?\b(?:was|were|is|are)\b)", re.I)
PHRASE_MAX = 250

_WORD = re.compile(r"[a-z0-9]+")
# Words that may stand at either end of a row label without naming anything: statistics, units and time.
_EMPTY = frozenset("""
mean median sd se iqr range ci number n no percent percentage proportion score value level baseline follow followup
post pre change week wk month year day hour min mg kg cm mm mmhg ml dl mmol point unit
""".split())
# Words that describe who was studied or a level of something. A row named by these alone reports no outcome.
_DESCRIPTOR = frozenset("age aged sex gender race ethnicity education african american white black asian "
                        "hispanic grade stage total".split())
# What may stand before a label in the named outcome, and what may follow it: anything else would make the
# outcome another thing ("mortality in patients with diabetes", "pain intensity training").
_LEAD = frozenset("the a an change mean absolute relative percent percentage improvement reduction increase "
                  "decrease difference in of from baseline to score".split())
_TAIL = frozenset("at after from between during over within in on to by score measured assessed as".split())
_WITHIN = frozenset("in of with among on for to from between".split())


def _tokens(text: str) -> list[str]:
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "is", "us")) else w
            for w in _WORD.findall(_norm(text))]


def primary_phrases(paper_text: str) -> list[str]:
    """The words with which the paper names a primary outcome: the complement, up to the end of its clause."""
    flat = " ".join(re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", paper_text).split())
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z(])", flat):
        if _DOUBT.search(sentence) or _OTHERS.search(sentence):
            continue
        found = [_CLAUSE.split(sentence[m.end():].lstrip(" :"))[0] for m in _FORWARD.finditer(sentence)]
        for m in _BACKWARD.finditer(sentence):
            named = re.compile(_OUTCOME, re.I).match(sentence, m.end())
            if named and _AFTER_OUTCOME.match(sentence, named.end()):
                found.append(_CLAUSE.split(sentence[: m.start()])[-1])
        out += [p.strip()[:PHRASE_MAX] for p in found if _tokens(p)]
    return out


def _is_head(name: list[str], item: list[str]) -> bool:
    n = len(name)
    return any(item[i : i + n] == name and all(w in _LEAD for w in item[:i])
               and (i + n == len(item) or item[i + n] in _TAIL)
               for i in range(len(item) - n + 1))


def names_row(label: str, phrase: str) -> bool:
    """The row's label is the outcome the phrase names: its words stand together and in order, with nothing
    before them but words such as "change in" and nothing after them that makes another thing of it. Outcomes
    listed with "and" count, up to the first that says of what or of whom. A category ("BMI < 25") and a row
    that only describes the people studied ("Age") report no outcome."""
    if re.search(r"[<>≤≥]", label):
        return False
    names = [re.sub(r"\([^)]*\)|±\s*\w+", " ", label)]
    names += re.findall(r"\(([A-Z][A-Za-z0-9-]*[A-Z0-9][A-Za-z0-9-]*)\)", label)
    items = []
    for part in re.split(r"\band\b", re.sub(r"\([^)]*\)", " ", phrase)):
        item = _tokens(part)
        items.append(item)
        start = next((i for i, w in enumerate(item) if w not in _LEAD), len(item))
        if _WITHIN & set(item[start:]):
            break
    for text in names:
        name = _tokens(text)
        while name and name[0] in _EMPTY:
            name = name[1:]
        while name and name[-1] in _EMPTY:
            name = name[:-1]
        if name and not set(name) <= _DESCRIPTOR and any(_is_head(name, item) for item in items):
            return True
    return False


# A label says primary of an outcome only in these forms: "primary" alone is as often a level of schooling
# ("Up to primary") or a kind of tumour.
_LABEL_PRIMARY = re.compile(
    r"(?<!non)(?<!non-)(?<!multi-)\bprimary\s+(?:efficacy\b|end[\s-]?points?\b|outcomes?\b|measures?\b|"
    r"analys[ie]s\b(?!\s+(?:population|set)\b)|composite\b)|^\s*primary\s*:", re.I)
# A caption must name an outcome or end point: "primary total knee arthroplasty" is an operation.
_CAPTION_PRIMARY = re.compile(r"(?<!non)(?<!non-)\bprimary\s+(?:outcomes?|end[\s-]?points?)\b", re.I)


# A caption about who was studied, or what goes with the outcome, is not a table of the outcome.
_CAPTION_OTHER = re.compile(r"\b(?:secondary|baseline|characteristics?|predictors?|demographics?|factors?|"
                            r"associated\s+with)\b", re.I)


# --- the decision ---------------------------------------------------------------------------------

_END = re.compile(r"(?:\d{1,2}\.?\s*)?(?:(?P<label>introduction\b|background\s*:)|key\s?words?\b|"
                  r"(?:clinical )?trial registration\b)", re.I)
# A long "Introduction: ..." or "Background: ..." line this near the heading is the abstract's own first part
# (a short one ends the abstract for the finder whatever is done here).
OWN_LABEL = 200


def abstract_of(paper_text: str) -> str:
    """The abstract, from the finder of the conclusions filter given only the lines from its heading to the
    line that ends it. With no end line within the finder's length, the finder would run on into the body,
    so there is no abstract."""
    lines = paper_text.splitlines()
    start = next((i for i in range(max(1, len(lines) // 3)) if key_sections([lines[i], "x"])[0]), None)
    if start is None:
        return ""
    read = len(lines[start])
    for end in range(start + 1, len(lines)):
        line = lines[end].strip()
        m = _END.match(line) or (ABSTRACT_END.match(line) if len(line) <= HEADING_MAX else None)
        own = read < OWN_LABEL and len(line) > HEADING_MAX and line.casefold().startswith(("introduction", "background"))
        if m and not own:
            return key_sections(lines[start:end])[0]
        read += len(line)
        if read > ABSTRACT_MAX:
            break
    return ""


def takes_forward(flag, table_readings, paper_text: str, caption: str | None = None) -> tuple[bool, str]:
    """(taken forward or not, why). table_readings are the two readings of the table; paper_text is the
    paper's lines up to its references, joined with newlines."""
    gate = agree(*table_readings)
    if gate.status != "ok" or gate.table is None:
        return False, "the two readings do not agree on the table"
    table = resolve_paren_roles(gate.table)
    cells = [table.get(k.row, k.col, k.role) or gate.table.get(k.row, k.col, k.role) for k in flag.cells]
    cells = [c for c in cells if c is not None]
    cells = [c for c in cells if c.role not in (Role.N, Role.STARS)]
    if not cells:
        return False, "no flagged number apart from a group size is in the table"
    abstract = abstract_of(paper_text)
    for c in cells:
        n = in_abstract(c.raw, abstract, c.role == Role.PERCENT)
        if n is not None:
            return True, f"the abstract prints the flagged number {n}"
    labels = list(dict.fromkeys(c.row_label for c in cells))
    for label in labels:
        if _LABEL_PRIMARY.search(label):
            return True, f'the row label says primary: "{label}"'
    phrases = primary_phrases(paper_text)
    for label in labels:
        for phrase in phrases:
            if names_row(label, phrase):
                return True, f'the row "{label}" is named as a primary outcome: "{phrase}"'
    if caption and _CAPTION_PRIMARY.search(caption) and not _CAPTION_OTHER.search(caption):
        return True, "the table's caption says primary outcome or end point"
    missing = [name for name, found in (("abstract", abstract), ("primary-outcome sentence", phrases)) if not found]
    if missing:
        return False, f"not shown: no {' and no '.join(missing)} found"
    return False, "not an abstract number, and the row is not named as a primary outcome"


# --- a run folder ---------------------------------------------------------------------------------

def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _caption(tables_dir: Path, paper_id: str, pair: str) -> str | None:
    try:
        region = _load(tables_dir / "regions" / f"{paper_id}.json")
        return next((t.get("caption") for t in region["tables"] if t["pair_id"] == pair), None)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _paper_text(corpus_dir: Path, paper_id: str) -> str | None:
    try:
        data, _ = open_paper(corpus_dir, paper_id)
        return "\n".join(paper_lines(read_frames(data)[1], []))
    except Exception:           # an unreadable paper shows nothing, so its flags stay recorded
        return None


def decide(run_dir, corpus_dir, tables_dir) -> dict:
    """The record of every flag of a run folder, held flags included: taken forward or not, and why.
    Reads only."""
    run_dir, corpus_dir, tables_dir = Path(run_dir), Path(corpus_dir), Path(tables_dir)
    papers: dict[str, str | None] = {}
    flags, unreadable = [], []
    for path in sorted((run_dir / "outcomes").glob("*.json")):
        if path.name.startswith("."):
            continue
        d = _read_outcome(path)
        if d is None:
            unreadable.append(path.stem)
            continue
        held = d.get("held_flags", []) if d["status"] == "exception" else []
        for kind, raw in [("flag", f) for f in d["flags"]] + [("held", f) for f in held]:
            flag = _flag_of(d, raw)
            pid = flag.paper_id
            if pid not in papers:
                papers[pid] = _paper_text(corpus_dir, pid)
            if kind == "flag":
                files = [run_dir / "evidence" / flag.flag_id / f"transcript_{s}.json" for s in "ab"]
            else:
                files = [run_dir / "held" / f"{path.stem}.{s}.json" for s in "ab"]
            if papers[pid] is None:
                forward, reason = False, "the paper cannot be read"
            else:
                try:
                    readings = tuple(table_from_dict(_load(f)) for f in files)
                except (OSError, ValueError, KeyError, TypeError):
                    forward, reason = False, "the two readings cannot be read"
                else:
                    forward, reason = takes_forward(flag, readings, papers[pid],
                                                    _caption(tables_dir, pid, path.stem))
            flags.append({"flag_id": flag.flag_id, "pair": path.stem, "kind": kind,
                          "taken_forward": forward, "reason": reason})
    return {"rule": "the medical pool rules, item C8", "flags_before": len(flags),
            "taken_forward": sum(f["taken_forward"] for f in flags), "unreadable_outcomes": unreadable,
            "flags": flags}


def build(run_dir, corpus_dir, tables_dir, out_dir) -> dict:
    """Write run_dir/takeforward.json and, in out_dir, the run folder `verify` is to be given. Refuses a
    run folder that `verify` has already worked on: the new folder would not know what was paid for."""
    run_dir, out_dir = Path(run_dir), Path(out_dir)
    if run_dir.resolve() == out_dir.resolve():
        raise ValueError("the new folder must not be the run folder")
    if (run_dir / "verification" / "calls.sqlite").exists():
        raise ValueError("verify has already run on this folder; nothing written")
    record = decide(run_dir, corpus_dir, tables_dir)
    keep = {f["flag_id"] for f in record["flags"] if f["taken_forward"]}
    pairs = {f["pair"] for f in record["flags"] if f["taken_forward"]}
    (out_dir / "outcomes").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(run_dir / "run.json", out_dir / "run.json")
    for old in (out_dir / "outcomes").glob("*.json"):
        if old.stem not in pairs:
            old.unlink()
    held_counts = {}
    for pair in sorted(pairs):
        source = run_dir / "outcomes" / f"{pair}.json"
        d = _load(source)
        cut = dict(d)
        cut["flags"] = [f for f in d["flags"] if f["flag_id"] in keep]
        if d["status"] == "exception":
            cut["held_flags"] = [f for f in d.get("held_flags", []) if f["flag_id"] in keep]
            held_counts[pair] = len(cut["held_flags"])
        if cut == d:
            shutil.copyfile(source, out_dir / "outcomes" / f"{pair}.json")
        else:
            _write_atomic(out_dir / "outcomes" / f"{pair}.json", _json_text(cut))
    listed = run_dir / "held_tables.json"
    entries = [{**e, "held_flags": held_counts[e["pair"]]}
               for e in (_load(listed) if listed.is_file() else []) if held_counts.get(e["pair"])]
    _write_atomic(out_dir / "held_tables.json", _json_text(entries))
    for e in entries:
        (out_dir / "held").mkdir(exist_ok=True)
        for s in "ab":
            shutil.copyfile(run_dir / "held" / f"{e['pair']}.{s}.json", out_dir / "held" / f"{e['pair']}.{s}.json")
    # Every flag's evidence bundle and the ledger that lists them, so the new folder passes an audit.
    for folder in sorted((run_dir / "evidence").glob("*")):
        target = out_dir / "evidence" / folder.name
        if folder.is_dir() and not target.exists():
            shutil.copytree(folder, target)
    # New rows are added one by one: the ledger there also holds what verify wrote, which stays.
    if (run_dir / "ledger.sqlite").is_file():
        there = Ledger(out_dir / "ledger.sqlite")
        have = {r.bundle_id for r in there.bundles()}
        for row in Ledger(run_dir / "ledger.sqlite").bundles():
            if row.bundle_id not in have:
                there.record_bundle(row)
    _write_atomic(run_dir / RECORD, _json_text(record))
    return record

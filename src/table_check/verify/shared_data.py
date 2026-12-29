"""Amendment 1.4, item R5: where a paper says its data are shared.

Code reads the paper's text layer and lists the repository links it prints (OSF, Dataverse, ICPSR, Zenodo,
figshare, Mendeley Data, GitHub, a journal's supporting files) and the lines of its data-availability statement.
It downloads nothing and opens no link: a refit from the authors' data follows the written procedure in the
amendment, one paper at a time, with the owner's yes for each download.
"""
from __future__ import annotations

import re

STATEMENT = re.compile(r"\b(?:data\s+(?:availability|accessibility|sharing)|availability\s+of\s+data"
                       r"|replication\s+(?:data|files|materials|package)|supporting\s+information"
                       r"|supplementary\s+(?:data|materials?|files?)|open\s+(?:data|materials))\b", re.I)
STATEMENT_LINES = 6
# Each pattern finds one repository's link or DOI as the paper prints it; a link broken over two lines is joined
# first (a line ending in '/', '.', '-' or '_' runs on into the next).
REPOSITORIES = (
    ("osf", re.compile(r"\bosf\.io/(?!preprints\b)([a-z0-9]{5})\b", re.I)),
    ("osf", re.compile(r"\b10\.17605/osf\.io/([a-z0-9]{5})\b", re.I)),
    ("dataverse", re.compile(r"\b(10\.7910/dvn/[a-z0-9]{6})\b", re.I)),
    ("dataverse", re.compile(r"dataverse\.[a-z.]+/dataset\.xhtml\?persistentid=doi:(10\.\S+)", re.I)),
    ("icpsr", re.compile(r"\b(10\.3886/(?:icpsr|e)[0-9]+(?:v[0-9]+)?)\b", re.I)),
    ("icpsr", re.compile(r"\bopenicpsr\.org/openicpsr/project/([0-9]+)\b", re.I)),
    ("zenodo", re.compile(r"\b10\.5281/zenodo\.([0-9]+)\b", re.I)),
    ("zenodo", re.compile(r"\bzenodo\.org/(?:record|records)/([0-9]+)\b", re.I)),
    ("figshare", re.compile(r"\b(10\.6084/m9\.figshare\.[0-9]+(?:\.v[0-9]+)?)\b", re.I)),
    ("mendeley", re.compile(r"\b(10\.17632/[a-z0-9]+(?:\.[0-9]+)?)\b", re.I)),
    ("github", re.compile(r"\bgithub\.com/([A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+)", re.I)),
    ("plos_si", re.compile(r"\b(10\.1371/journal\.[a-z]+\.[0-9]{7}\.s[0-9]{3})\b", re.I)),
)
RUNS_ON = ("/", ".", "-", "_")


def _joined(lines) -> list[str]:
    """Lines with a link broken at its end run on: a line whose last word is part of a link (it has a '/' or a
    DOI's '10.' and ends in '/', '.', '-' or '_') takes the next line's first word."""
    out: list[str] = []
    for line in lines:
        line = line.strip()
        last = out[-1].split(" ")[-1] if out else ""
        if last.endswith(RUNS_ON) and ("/" in last or "10." in last) and line:
            out[-1] = out[-1] + line
        else:
            out.append(line)
    return out


def find_shared_data(lines, doi: str | None = None) -> dict:
    """The repository links a paper prints, each once, in order of first appearance (with `doi`, the paper's
    DOI, a PLOS paper's first supporting file when its statement points there), and its data-availability
    statement (the lines from the first statement heading, at most STATEMENT_LINES of them)."""
    lines = _joined(lines)
    links: list = []
    seen: set = set()
    for i, line in enumerate(lines):
        for kind, rx in REPOSITORIES:
            for m in rx.finditer(line):
                ref = next(g for g in m.groups() if g) if m.groups() else m.group(0)
                ref = ref.rstrip(".,;)").lower() if kind != "github" else ref.rstrip(".,;)")
                if (kind, ref.lower()) in seen:
                    continue
                seen.add((kind, ref.lower()))
                links.append({"kind": kind, "ref": ref, "line": i})
    statement = None
    for i, line in enumerate(lines):
        if STATEMENT.search(line):
            statement = " ".join(lines[i:i + STATEMENT_LINES])
            break
    # A PLOS paper's supporting files are named from its DOI (doi.s001, doi.s002, ...) and its statement often says
    # only "within the paper and its Supporting Information files": the first file's DOI is then listed, marked
    # derived (the files are listed by hand from the article page, by the written procedure).
    if (doi and doi.lower().startswith("10.1371/journal.") and statement and re.search(r"supporting\s+information",
            statement, re.I) and not any(l["kind"] == "plos_si" for l in links)):
        links.append({"kind": "plos_si", "ref": doi.lower() + ".s001", "line": None, "derived": True})
    return {"links": links, "statement": statement}

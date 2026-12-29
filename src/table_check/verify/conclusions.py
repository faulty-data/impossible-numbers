"""Amendment 1.4, item R4: does a flag touch a result the paper names in its abstract or its conclusions?

Code decides, from the paper's text layer. A flag is "key" when the printed number of one of its cells, or every
distinctive word of one of its rows' own labels
(at least half of them, and two when it has two or more), appears in the abstract or the discussion and conclusions. It is
"not_key" when neither does. It is "unknown" when the paper's text cannot be read, or neither section is found:
an unknown flag goes on as a key flag would (ambiguity goes the paper's way, and a flag is never dropped unseen).

The filter decides only which verified flags go first to the owner's hand check. It never makes or removes a flag.
"""
from __future__ import annotations

import re
import unicodedata

HEADING_MAX = 60
ABSTRACT_HEAD = re.compile(r"(?:abstract|summary)\b[\s.:]*", re.I)
ABSTRACT_END = re.compile(r"(?:\d{1,2}\.?\s*)?(?:introduction|background|keywords?|key words)\b", re.I)
ABSTRACT_MAX = 4000
CONCLUSION_HEAD = re.compile(
    r"(?:\d{1,2}(?:\.\d{1,2})?\.?\s*)?(?:general\s+)?(?:discussion|conclusions?|concluding\s+(?:remarks|comments|thoughts)"
    r"|summary\s+and\s+(?:discussion|conclusions?)|discussion\s+and\s+conclusions?|implications)\b[\s.:]*",
    re.I)
WORD = re.compile(r"[a-z][a-z'\-]*[a-z]|[a-z]")
NUMBER = re.compile(r"[\-−]?\d*\.\d+|\d+")
STEM = 5
NUMBER_DIGITS = 3
APPARATUS = re.compile(r"\b(?:constant|intercept|cons|_cons)\b", re.I)
MIN_WORD = 4
# Words that name a table's apparatus, not a result: a row named only by them names nothing in the abstract.
GENERIC = frozenset("""
constant intercept model models total mean means median coefficient coefficients estimate estimates effect effects
variable variables controls control controlled interaction interactions main term terms value values ratio ratios
odds standard error errors deviation observations number cases sample adjusted unadjusted full reduced baseline
other others none level levels category categories reference group groups overall average step steps panel
with without from that this than year years wave waves time times score scores index scale scaled square squared
log logged dummy yes and the for not all any per less more equal than below above
""".split())


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return text.replace("−", "-").replace("–", "-").replace("—", "-")


def key_sections(lines) -> tuple[str, str, bool]:
    """The abstract, the discussion and conclusions, and whether either section was found by its heading.
    The abstract runs from an "Abstract" (or "Summary") heading to the introduction, at most ABSTRACT_MAX
    characters; the conclusions run from the first discussion or conclusion heading in the second half of the
    paper to its end (the lines stop before the references)."""
    lines = list(lines)
    abstract, found_a = "", False
    for i, line in enumerate(lines[: max(1, len(lines) // 3)]):
        head = ABSTRACT_HEAD.match(line.strip())
        if head is None or (head.end() < len(line.strip()) and not line.strip()[:8].lower().startswith("abstract")):
            continue                     # "Summary statistics ..." is no heading; "Abstract Text ..." opens one
        rest = [line.strip()[head.end():]]
        for nxt in lines[i + 1:]:
            if len(nxt) <= HEADING_MAX and ABSTRACT_END.match(nxt.strip()):
                break
            rest.append(nxt)
            if sum(len(x) for x in rest) > ABSTRACT_MAX:
                break
        abstract, found_a = " ".join(x for x in rest if x), True
        break
    conclusion, found_c = "", False
    for i in range(len(lines) // 2, len(lines)):
        line = lines[i].strip()
        if len(line) <= HEADING_MAX and CONCLUSION_HEAD.fullmatch(line):
            conclusion, found_c = " ".join(lines[i + 1:]), True
            break
    return abstract, conclusion, found_a or found_c


def distinctive(label: str) -> list[str]:
    """The words of a row's own label (after its last ':' prefix, a panel or group) that can name a result:
    at least MIN_WORD letters, not one of the GENERIC words."""
    own = _norm(label).rsplit(":", 1)[-1]
    return [w for w in WORD.findall(own) if len(w) >= MIN_WORD and w not in GENERIC]


def _number(raw: str) -> str | None:
    """A cell's printed number, without its stars and brackets, when it has a decimal point and at least NUMBER_DIGITS
    significant digits (a bare 1, 0.15 or 12 is too common to point at one result)."""
    m = NUMBER.search(_norm(raw).replace(",", ""))
    if m is None or "." not in m.group(0):
        return None
    digits = m.group(0).lstrip("-−").replace(".", "").lstrip("0")
    return m.group(0).lstrip("-−") if len(digits) >= NUMBER_DIGITS else None


def named(cells, abstract: str, conclusion: str, found: bool) -> dict:
    """The verdict for one flag: `cells` are (row label, printed text) pairs of the flag's cells."""
    if not found:
        return {"verdict": "unknown", "by": None, "match": None}
    text = _norm(abstract + " " + conclusion)
    words = set(WORD.findall(text))
    stems = {w[:STEM] for w in words if len(w) >= MIN_WORD}
    numbers = {n.lstrip("-") for n in NUMBER.findall(text.replace(",", ""))}
    own = [(label, raw) for label, raw in cells if not APPARATUS.search(_norm(label).rsplit(":", 1)[-1])]
    for _, raw in own:                  # a constant term names no result, whatever its number
        n = _number(raw)
        if n is not None and n in numbers:
            return {"verdict": "key", "by": "number", "match": n}
    for label, _ in own:
        d = distinctive(label)
        hit = [w for w in d if w[:STEM] in stems]
        if d and len(hit) >= min(2, len(d)) and 2 * len(hit) >= len(d):
            return {"verdict": "key", "by": "words", "match": " ".join(hit)}
    return {"verdict": "not_key", "by": None, "match": None}


def sort_run(run_dir, corpus_dir) -> dict:
    """The verdict for every verified card of a run folder (its `verified/*.json`), read from the corpus folder's
    PDFs, and for each paper the repository links and data statement it prints (item R5). Reads only; the caller writes the result. A card's label is its cell label's row part (before ' / ')."""
    import json
    from pathlib import Path

    from table_check.reading.context import paper_lines
    from table_check.reading.paper import open_paper, read_frames

    from table_check.verify.shared_data import find_shared_data

    sections: dict = {}
    shared: dict = {}
    out = {"flags": [], "counts": {"key": 0, "not_key": 0, "unknown": 0}, "shared_data": shared}
    for path in sorted(Path(run_dir, "verified").glob("*.json")):
        card = json.loads(path.read_text(encoding="utf-8"))
        pid = card["paper_id"]
        if pid not in sections:
            try:
                data, row = open_paper(corpus_dir, pid)
                lines = paper_lines(read_frames(data)[1], [])
                sections[pid] = key_sections(lines)
                shared[pid] = find_shared_data(lines, (row or {}).get("doi"))       # item R5: where the refit's data may be
            except Exception:            # a paper that cannot be read is unknown, never dropped
                sections[pid] = ("", "", False)
                shared[pid] = None
        cells = [(label.split(" / ")[0], raw) for label, raw in card["cells"]]
        v = named(cells, *sections[pid])
        out["counts"][v["verdict"]] += 1
        out["flags"].append({"flag_id": card["flag_id"], "paper_id": pid, "table_id": card["table_id"],
                             "tier": card.get("tier"), **v})
    order = {"key": 0, "unknown": 1, "not_key": 2}
    out["flags"].sort(key=lambda f: (order[f["verdict"]], f["paper_id"], f["table_id"], f["flag_id"]))
    return out

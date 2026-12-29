"""The innocent-explanation read: a model reads the paper's text up to its references (cut to a size)
with the flag in front of it and says whether the paper states something under which the numbers
can be right, quoting its words.

It can only stop a flag. Its "none found" is one condition code combines, never a confirmation, and
an unreadable reply leaves the answer unknown. An explanation it reports stops the flag only as
explain.py allows: code re-runs the table under the note the reply names. Nothing a reply holds is repaired: it passes the
strict loader as it stands or it is invalid.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Callable

from ..checks.base import Flag
from ..gate import _DASHES, _typo
from ..llm.client import Request, TextBlock
from ..llm.models import VerifyModels
from ..model import Table
from ..reading.reply import InvalidReply
from .explain import NONE, NOTE_FIELDS, UNTESTABLE_KINDS, parse_note_value
from .prompts import INNOCENT_KINDS, INNOCENT_SCHEMA, SYSTEM_INNOCENT, clean_data
from .reread import agreed_cell

__all__ = ["CLEARED", "INNOCENT_KINDS", "InnocentReply", "REJECTED", "UNSPECIFIC", "UNTESTED", "counts", "flag_block", "innocent_fields", "innocent_request",
           "parse_innocent", "quote_in_paper", "verdict"]

_KEYS = ("explanation_found", "kind", "words", "note_field", "note_value", "hypothesis_words")
_MAX_WORDS = 600
WORDS_NOT_FOUND = "words not found in the paper"


@dataclass(frozen=True)
class InnocentReply:
    explanation_found: bool
    kind: str
    words: str | None
    hypothesis_words: str | None
    note_field: str = NONE
    note_value: str | None = None


def _line(text: str) -> str:
    return " ".join(clean_data(text).split())


def flag_block(flag: Flag, table: Table) -> str:
    """The <flag> block, from the flag alone: the table id, the check's name, each flagged cell as
    row / col (role): printed, the flag's arithmetic and the table's notes quote. Paper content in it
    has tag-like text removed."""
    lines = ["<flag>", f"Table: {_line(flag.table_id)}", f"Check: {flag.check.value}", "Cells:"]
    for k in flag.cells:
        cell = agreed_cell(table, k)
        if cell is None:
            raise ValueError(f"a flagged cell is not in the table: {k.row} / {k.col} ({k.role.value})")
        lines.append(f"{_line(k.row)} / {_line(k.col)} ({k.role.value}): {_line(cell.raw)}")
    lines += [f"Arithmetic: {_line(flag.arithmetic)}", f"Table notes: {_line(table.notes.quote)}", "</flag>"]
    return "\n".join(lines)


def innocent_request(paper: str, flag_block: str, model: str, m: VerifyModels) -> Request:
    """The <paper> block (cache-marked, first) then the <flag> block, under the fixed system string."""
    paper_part = TextBlock("<paper>\n" + clean_data(paper) + "\n</paper>", cache=True)
    return Request(model, SYSTEM_INNOCENT, (paper_part, TextBlock(flag_block)), INNOCENT_SCHEMA,
                   m.innocent_max_tokens, m.innocent_effort, m.innocent_thinking)


def _no_constant(name: str):
    raise InvalidReply(f"not allowed in a reply: {name}")


def _no_duplicates(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise InvalidReply(f"repeated key in an object: {k!r}")
        d[k] = v
    return d


def _quote(v, name: str) -> str:
    if not isinstance(v, str) or not 1 <= len(v) <= _MAX_WORDS or not v.strip():
        raise InvalidReply(f"{name} must be a string of 1 to {_MAX_WORDS} characters")
    return v


def parse_innocent(text: str) -> InnocentReply:
    if not isinstance(text, str):
        raise InvalidReply("the reply text is not a string")
    try:
        data = json.loads(text, parse_constant=_no_constant, object_pairs_hook=_no_duplicates)
    except InvalidReply:
        raise
    except (ValueError, RecursionError) as e:
        raise InvalidReply(f"not valid JSON: {e}") from None
    if not isinstance(data, dict) or set(data) != set(_KEYS):
        raise InvalidReply("the reply must be an object with exactly " + ", ".join(_KEYS))
    found, kind, words, field, value, hyp = (data[k] for k in _KEYS)
    if type(found) is not bool:
        raise InvalidReply("explanation_found must be true or false")
    if not isinstance(kind, str) or kind not in INNOCENT_KINDS:
        raise InvalidReply("kind is not one of the kinds")
    if found:
        words = _quote(words, "words")
    else:
        if words is not None:
            raise InvalidReply("words must be null when nothing is found")
        if kind != "other":
            raise InvalidReply("kind must be other when nothing is found")
    if field != NONE and field not in NOTE_FIELDS:
        raise InvalidReply("note_field is not one of the note fields")
    if field == NONE or not found:
        if field != NONE or value is not None:
            raise InvalidReply("note_field must be none and note_value null unless an explanation names a note")
    else:
        parse_note_value(field, value)
    if hyp is not None:
        hyp = _quote(hyp, "hypothesis_words")
    return InnocentReply(found, kind, words, hyp, field, value)


_LINE_END_HYPHEN = re.compile(r"[-­‐]\s*\n\s*")


def _plain(s: str, join: bool) -> str:
    s = _LINE_END_HYPHEN.sub("" if join else "-", s)
    s = unicodedata.normalize("NFKC", s).casefold()
    s = _typo(_DASHES.sub("-", s))
    return " ".join(s.split())


def quote_in_paper(words: str, paper: str) -> bool:
    """The words appear in the paper, comparing after white space is collapsed, a word split by a
    hyphen at a line end is joined (or kept whole with its hyphen), typographic quotes and dashes are
    made plain as the gate's step 2 does, and case is ignored."""
    w = _plain(words, True)
    if not w:
        return False
    return w in _plain(paper, True) or w in _plain(paper, False)


# What code makes of one reply's explanation.
CLEARED = "cleared by code"            # the named note, set by code, leaves no such flag
REJECTED = "rejected by code"          # the named note, set by code, leaves the flag standing
UNTESTED = "counted untested"          # a kind no note expresses, given with no note
UNSPECIFIC = "not specific enough"     # a kind a note expresses, given with no note


def verdict(r: InnocentReply | None, test: Callable[[InnocentReply], bool]) -> str | None:
    """None when the reply is missing or reports no explanation; otherwise what code makes of it.
    test(reply) re-runs the table under the reply's note (explain.explanation_clears)."""
    if r is None or not r.explanation_found:
        return None
    if r.note_field == NONE:
        return UNTESTED if r.kind in UNTESTABLE_KINDS else UNSPECIFIC
    return CLEARED if test(r) else REJECTED


def counts(v: str | None) -> bool:
    return v in (CLEARED, UNTESTED)


def _entry(r: InnocentReply | None, paper: str, model: str | None, v: str | None) -> dict | None:
    if r is None:
        return None
    return {"model": model, "reply": asdict(r), "verdict": v,
            "words_found": None if r.words is None else quote_in_paper(r.words, paper),
            "hypothesis_found": None if r.hypothesis_words is None else quote_in_paper(r.hypothesis_words, paper)}


def innocent_fields(first: InnocentReply | None, second: InnocentReply | None, paper: str, *,
                    test: Callable[[InnocentReply], bool],
                    models: tuple[str | None, str | None] = (None, None)
                    ) -> tuple[bool | None, str | None, dict]:
    """innocent_explanation_found, hypothesis_quote and the record, from the first read's reply and the
    second's (None for a reply unreadable twice, or a read not made). An explanation stops the flag
    when code clears it under the note it names, or when it is of a kind no note expresses (verdict);
    its words are checked against the paper but counted either way. Neither read's explanation
    counting, with both replies read, gives False; the hypothesis quote is then the second reply's,
    kept only when the paper holds it. A reply the answer needs that is missing leaves both None."""
    notes: list[str] = []
    v1 = verdict(first, test)
    rec_first = _entry(first, paper, models[0], v1)
    if counts(v1):
        if not rec_first["words_found"]:
            notes.append(WORDS_NOT_FOUND)
        return True, None, {"first": rec_first, "second": None, "counted": "first", "notes": notes}
    v2 = verdict(second, test)
    rec_second = _entry(second, paper, models[1], v2)
    record = {"first": rec_first, "second": rec_second, "counted": None, "notes": notes}
    if counts(v2):
        if not rec_second["words_found"]:
            notes.append(WORDS_NOT_FOUND)
        record["counted"] = "second"
        return True, None, record
    if first is None or second is None:
        return None, None, record
    hyp = second.hypothesis_words if rec_second["hypothesis_found"] else None
    return False, hyp, record

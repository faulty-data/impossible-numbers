"""Review card: what was transcribed, the arithmetic, and one question."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from string import Template

from .checks.base import Flag, loosened_lines
from .model import Table

QUESTION = "Do the numbers printed on the page match the numbers on this card?"
ANSWERS = ("confirm", "reject", "unsure")
FORBIDDEN = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")

_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
NO_IMAGE = "No image is attached. Check these cells against the published page."


def _check_crop(path: str) -> None:
    if (_SCHEME.match(path) or path[:1] in ("/", "\\")
            or ".." in re.split(r"[/\\]", path)):
        raise ValueError(f"crop_image must be a relative path, got {path!r}")


@dataclass(frozen=True)
class Card:
    flag_id: str
    paper_id: str
    table_id: str
    check: str
    tier: int | None
    cells: tuple[tuple[str, str], ...]
    arithmetic: str
    note_quote: str
    question: str = QUESTION
    answers: tuple[str, ...] = ANSWERS
    crop_image: str | None = None
    # The lines the checks on a flag wrote (verify), shown after the arithmetic. Empty on a card of `run`.
    lines: tuple[str, ...] = ()


def notes_split_lines(notes_fields) -> tuple[str, ...]:
    """The sentence for a table whose two readings stated some notes differently; nothing otherwise."""
    if not notes_fields:
        return ()
    return (f"The two readings stated these notes differently: {', '.join(notes_fields)}. The arithmetic is "
            "shown under reading A's notes; the flag holds under the notes of each.",)


TIER2_CANDIDATE_LINE = ("Tier 2 candidate: the claimed significance is on the wrong side of the significance "
                        "line, but no hypothesis quote was found in the paper, so it is not sent to the outside "
                        "reader.")


def build_card(flag: Flag, table: Table, tier: int | None,
               crop_image: str | None = None, notes_fields=(), params=None) -> Card:
    if crop_image is not None:
        _check_crop(crop_image)
    raw = {(c.row_label, c.col_label, c.role): c.raw for c in table.cells}
    cells = []
    for k in flag.cells:
        role = str(getattr(k.role, "value", k.role))
        if (k.row, k.col, k.role) not in raw:
            raise ValueError(f"cell {k.row} / {k.col} / {role} is not in the table")
        cells.append((f"{k.row} / {k.col} / {role}", raw[(k.row, k.col, k.role)]))
    return Card(flag.flag_id, flag.paper_id, flag.table_id,
                str(getattr(flag.check, "value", flag.check)), tier, tuple(cells),
                flag.arithmetic, table.notes.quote, crop_image=crop_image,
                lines=notes_split_lines(notes_fields) + loosened_lines(flag, params))


_PAGE = Template(
    '<div class="card" data-flag="$flag_id">\n'
    '<p class="where">Paper $paper_id, table $table_id, check: $check</p>\n'
    '<h3 class="question">$question</h3>\n'
    '$image_html'
    '<table class="cells"><tr><th>Cell</th><th>Printed text</th></tr>\n$rows</table>\n'
    '<p class="arithmetic-label">Arithmetic</p>\n<pre class="arithmetic">$arithmetic</pre>\n'
    '$lines_html'
    '<p class="note-label">Table note</p>\n<blockquote class="note">$note</blockquote>\n'
    '<div class="answers">$buttons</div>\n'
    '</div>'
)


def render_card_html(card: Card) -> str:
    e = html.escape
    rows = "".join(f"<tr><td>{e(label)}</td><td>{e(raw)}</td></tr>\n" for label, raw in card.cells)
    buttons = "".join(f'<button type="button" value="{e(a)}">{e(a)}</button>' for a in card.answers)
    image_html = (f'<p class="no-image">{e(NO_IMAGE)}</p>\n' if not card.crop_image else
                  f'<img class="crop" src="{e(card.crop_image)}" alt="Crop of the printed table">\n')
    lines_html = ("" if not card.lines else
                  '<ul class="verification">' + "".join(f"<li>{e(x)}</li>" for x in card.lines) + "</ul>\n")
    return _PAGE.substitute(
        flag_id=e(card.flag_id), paper_id=e(card.paper_id), table_id=e(card.table_id),
        check=e(card.check), question=e(card.question),
        image_html=image_html, rows=rows, arithmetic=e(card.arithmetic),
        lines_html=lines_html, note=e(card.note_quote), buttons=buttons)


def card_to_dict(card: Card) -> dict:
    d = {
        "flag_id": card.flag_id, "paper_id": card.paper_id, "table_id": card.table_id,
        "check": card.check, "tier": card.tier,
        "cells": [[label, raw] for label, raw in card.cells],
        "arithmetic": card.arithmetic, "note_quote": card.note_quote,
        "question": card.question, "answers": list(card.answers),
        "crop_image": card.crop_image,
    }
    if card.lines:                      # a card without lines is written as before
        d["lines"] = list(card.lines)
    return d

"""The paper's text up to its references for the innocent-explanation read: tables kept, references
dropped, cut to a size."""
from __future__ import annotations

from table_check.reading.context import TAGLIKE, _clean, paper_lines
from table_check.reading.paper import open_paper, read_frames


def paper_text(corpus_dir, paper_id, max_chars) -> str:
    """The title (at most max_chars // 4 characters, as paper_context caps it) and the lines in reading
    order up to the references, tag-like text removed, cut at a line end to max_chars in all.
    Reads the corpus folder and writes nothing."""
    return paper_text_cut(corpus_dir, paper_id, max_chars)[0]


def paper_text_cut(corpus_dir, paper_id, max_chars) -> tuple[str, bool]:
    """paper_text's text, and whether it was cut at max_chars (lines before the references were left out)."""
    data, row = open_paper(corpus_dir, paper_id)
    _, frames = read_frames(data)
    title = _clean(("" if row["title"] is None else str(row["title"])).replace("\r", " ").replace("\n", " "))[:max_chars // 4]
    out = f"Title: {title}\n\n"
    first = True
    for line in paper_lines(frames, []):
        line = TAGLIKE.sub(" ", line)
        piece = line if first else "\n" + line
        if len(out) + len(piece) > max_chars:
            return out, True
        out += piece
        first = False
    return out, False

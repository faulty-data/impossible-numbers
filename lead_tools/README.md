# lead_tools

Tools for working one flag through to a checked result: the lead file format and its validator (`schema.py`), the
two-source quote check (`sources.py`), the code steps that recompute a lead and try innocent readings (`steps.py`,
`rules.py`, `innocent.py`, `main_claim.py`), the corrections lookup (`notices.py`), the ranked queue (`queue.py`)
and the picture page for checking numbers against the PDF (`phone_page.py`, `crops.py`).

Every step and every innocent reading is listed in `docs/rechecks.md`.

It confirms and clears no lead. Standard library only; `notices.py` is the one module that uses the network.

Run the tests from the repository root:

    python -m pytest tests/lead_tools -q

Build the queue from every `lead.json` under a folder:

    python -m lead_tools.queue <root> <out.jsonl>

Ask Crossref for a correction, retraction or expression of concern on one DOI, with no lead file:

    python -m lead_tools notices DOI

It makes two lookups (the paper's own record, and the records that update it), sends only the DOI, and prints each
notice with its type, date and DOI. Every update type Crossref lists is shown. "none listed at Crossref" is not proof
there is none. Exit code 2 means a lookup gave no usable answer.

## Phone page

For a person checking, on a phone, that quoted numbers are printed on the PDF page. For each item the page shows a
picture cut from the PDF with the numbers boxed in red, and what it should show. The program only finds text; it
judges nothing.

    python -m lead_tools.phone_page spec.json out.html

    {"title": "…", "leads": [{"id": "…", "heading": "…", "pdf": "/abs/path.pdf",
       "items": [{"say": "Table 2, row X: t −0.246 and p 0.014", "tokens": ["X", "0.246", "0.014"], "page": 5}]}]}

`out.html` is one self-contained file, and `out.html.report.json` says for each item: found, not found or ambiguous,
and the page. The page names a paper and carries pictures of it, so write it outside this repository. Needs
`pdfplumber`, `pypdfium2` and `PIL` (`crops.py` imports them only when used).

All tokens must stand on one text line; an item that does not is shown as not found, with no picture. Limits:

- A token is boxed at its first place on the line. A sign left out of a token is not looked for.
- Words at the same height are one line, so text in two columns side by side counts as one.
- A row that wraps over two lines, a table set as an image, a scan with no text layer, a rotated page and sideways
  text are reported as not found.

## Code steps

One command runs steps A (`sources`), B (`recompute`), C (`innocent`) and F
(`main_claim`) on a lead file, and E (`notices`) when asked:

    python -m lead_tools.steps <lead.json> --xml paper.xml [--pdf-text paper.txt] [--notices] [--now ISO]

It writes a status entry (`by` "code") for each step that ran and the list `claim_results`, leaves every
other entry as it was, and prints one line a step. A lead file inside this repository, or one that is or would become invalid, is not written. Without
`--pdf-text` step A is not run; without the rule library steps B and C are not run.

- `recompute` is "stands: N of M claims; cannot tell: K" when at least one claim stands and none fits, otherwise
  "mixed: N stand, F fit, K cannot tell".
- `innocent` tries readings under which the printed numbers would fit. A `consistent` reading (ordinary, and not
  contradicted by the claim's quotes) blocks the claim. One that `needs-a-change` (something printed would be wrong, or
  something unstated is assumed) does not; it is listed with the claim. The result is "none found for C of N standing
  claims; blocked: B" when at least one claim is clean, otherwise "found: ...".
- The class is decided from the quotes alone, so quote the column heading too: "95% CI", "mean ± SD" or "two-tailed"
  there settles a reading that would otherwise block.
- `claim_results` holds the results of these two steps for each claim, in the order of the claims. Run the steps again
  after any change to the claims.
- `f-against-p` takes `df1` and `df2`, or the group sizes `n_1` to `n_k` of a one-way comparison.
- `ratio-against-counts` takes `a`, `b` (with and without the outcome), `c`, `d` (the same in the reference group), the
  printed `estimate`, and `low`, `high` and `level` when printed. Give three quotes: the whole heading of the ratio's
  column ("COR (95% CI)", "Crude OR", "Unadjusted risk ratio") and nothing else in that quote; the row, to which `a`,
  `b`, the estimate and its limits are tied; and the reference row, to which `c` and `d` are tied. Only the ratio can
  make it stand, never the interval, and only when the paper's own table in the XML proves that it is the crude ratio of
  those counts (`crude_table.py`); otherwise it is "cannot tell" and `why` names the condition that failed.
- `main_claim` is "linked" only through a clean claim and with step B run in the same call; otherwise a link reads "linked (recompute not
  run)", which does not count as linked. An input named `level` never links a sentence.
- `notices` (`notices.py`) is the one module here that uses the network: two Crossref lookups and one OpenAlex
  lookup, sent with the DOI and no personal detail. "none found" needs all three to answer. A relation type it does
  not know is reported for a person to look at.

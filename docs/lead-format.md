# Working one flag through: the lead file

A "lead" is one flag written down so that the code can re-check it: which paper, which printed numbers, the exact
words each number was copied from, and the sentence of the abstract it may bear on. The code steps then recompute it,
try every innocent reading, and record what they found in the same file.

Try it on the made-up example. Lead files name a paper, so the tools refuse to write one inside this folder: copy
it somewhere else first.

```
mkdir ../my-leads
cp examples/lead.json ../my-leads/lead.json
python -m lead_tools.steps ../my-leads/lead.json --xml examples/paper-with-errors.xml
```

It prints one line per step:

```
sources: not run: no PDF text
recompute: stands: 1 of 1 claims; cannot tell: 0
innocent: none found for 1 of 1 standing claims; blocked: 0
main_claim: linked
notices: not run: --notices not given
```

and writes into the file, for each claim, `claim_results`: whether it stands, why, which innocent readings would make
the numbers fit (`would_fit_if`), which block the claim (`blocking`), and which the code could not try
(`not_tried_by_code`), for a person to look at.

Two optional inputs:

- `--pdf-text paper.txt` turns on the two-sources step: each quote must be found in both the XML and the PDF's text.
  Make the text file with `pdftotext -layout paper.pdf paper.txt`.
- `--notices` asks Crossref and OpenAlex whether a correction or retraction is on record. This sends the paper's DOI
  to those two services.

## The file

```json
{
  "schema": 1,
  "id": "example-lead-1",
  "paper": {"doi": "10.5555/example.100", "pmcid": "PMC1234567", "licence": "CC BY", "year": 2020,
            "journal": "Journal of Examples", "citations": 4, "countries": ["US"], "registered_trial": false},
  "kind": "impossible-as-printed",
  "source_scan": "jats_screens",
  "claims": [{
    "where": {"section": "Table 2", "row": "Factor A", "column": "p", "pdf_page": 1},
    "quotes": ["OR (95% CI)", "1.10 (0.70-1.73)", "0.002"],
    "rule": "ratio-interval-p",
    "inputs": {"estimate": {"value": 1.10, "quote": 1}, "low": {"value": 0.70, "quote": 1},
               "high": {"value": 1.73, "quote": 1}, "p": {"value": 0.002, "quote": 2}}
  }],
  "main_claim": {"where": "abstract", "quote": "Factor A was significantly associated with the outcome (OR 1.10)."},
  "status": {}
}
```

| Key | Meaning |
|---|---|
| `id` | Your own label: lower-case letters, digits and hyphens |
| `paper` | What you know about the paper. The DOI is used by the corrections lookup |
| `kind` | `impossible-as-printed`, or `claim-exceeds-own-test` for an abstract sentence that claims more than its own result shows |
| `source_scan` | Which program raised the flag (free text) |
| `claims` | One entry per set of numbers that cannot all be true |
| `claims[].quotes` | The exact printed text each number was copied from. Quote the column heading too ("95% CI", "two-tailed"): it settles readings that would otherwise count in the paper's favour |
| `claims[].rule` | Which arithmetic rule applies (below) |
| `claims[].inputs` | Each number, with `quote`: the position in `quotes` (counting from 0) where it is printed. A number that is not in its quote is refused |
| `main_claim` | A sentence from the `abstract`, `conclusion` or `title` that may rest on the flagged number, copied exactly |
| `status` | Leave empty. The steps fill it in |

## The rules and their inputs

| Rule | Says | Inputs needed | Optional |
|---|---|---|---|
| `ratio-interval-p` | A ratio's interval and its p disagree about "no effect" | `low`, `high`, `p` | `estimate`, `level` |
| `estimate-outside-interval` | An estimate lies outside its own interval | `estimate`, `low`, `high` | |
| `t-against-p` | A t value and its p do not match | `t`, `p` | `df`, or `n1` and `n2` |
| `f-against-p` | An F value and its p do not match | `f`, `p`, and `df1` and `df2` (or the group sizes `n_1` to `n_k`) | |
| `coefficient-se-wald-or` | A coefficient, its standard error, Wald statistic, odds ratio, interval and p do not fit together | any of `b`, `se`, `wald`, `or`, `low`, `high`, `p` | `level` |
| `sd-of-total-against-parts` | The SD of a total is impossible given the SDs of its parts | `total_sd` and the parts | `n` |
| `whole-number-mean-sd` | A mean and SD that whole-number answers cannot produce | `mean`, `sd`, `n`, `low_score`, `high_score` | |
| `ratio-against-counts` | A crude ratio that the row's own counts do not give | `a`, `b`, `c`, `d` (the four counts) and `estimate`; needs `--xml` (see `lead_tools/README.md`) | |

A starred result with a printed t or interval can go under `t-against-p` or `ratio-interval-p`, with `p` quoted from
the star legend; check on the page that the star belongs to that number. No rule covers a count against its
percentage (a `C` flag): check it on the page.

`python -m lead_tools.queue FOLDER out.jsonl` gathers every `lead.json` under a folder into one ranked list.
`python -m lead_tools.phone_page` builds the page of picture crops for a person's check; its input is described in
`lead_tools/README.md`.

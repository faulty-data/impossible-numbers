# The table file

One table is one JSON file. Type what is printed, character for character, and record only what the table's own
notes say. If the notes do not say something, leave it out: the check then skips what it cannot be sure of, and
counts the skip. Never fill a note from a guess or from the rest of the paper.

```json
{
  "paper_id": "EXAMPLE",
  "table_id": "T1",
  "kind": "regression",
  "notes": {
    "quote": "Standard errors in parentheses. * p < .05, ** p < .01, *** p < .001 (two-tailed tests).",
    "parens_hold": "se",
    "star_legend": {"*": 0.05, "**": 0.01, "***": 0.001},
    "tails": 2
  },
  "cells": [
    ["Age", "Model 1", "coef", "0.210***"],
    ["Age", "Model 1", "paren", "(0.150)"]
  ]
}
```

A table with odds ratios and intervals is in `examples/odds-ratio-with-error.json`. Type an interval as two cells,
`ci_low` and `ci_high`, each holding the bare number without its bracket or comma:

```json
["Female", "Model 1", "coef", "1.85**"],
["Female", "Model 1", "ci_low", "0.95"],
["Female", "Model 1", "ci_high", "3.60"]
```

and say what they are in the notes: `"coef_scale": "odds_ratio"` and `"ci_level": 0.95`, when the table says so.

## Top level

| Key | Meaning |
|---|---|
| `paper_id`, `table_id` | Any labels you like |
| `kind` | `regression`, `descriptive` or `crosstab` |
| `cells` | A list of `[row label, column label, role, text as printed]` |
| `notes` | What the table's notes say (below). Optional |
| `sum_groups` | Parts that should add to a total (below). Optional |

## Cells

Keep the printed text exactly, including stars, minus signs and trailing zeros: `"0.210***"`, `"(0.150)"`,
`"<.001"`. Every value is text in quotes, never a bare number. A single number printed in round brackets keeps its
brackets and gets the role `paren`; an interval is split into `ci_low` and `ci_high` as shown above. The number of decimals matters, because the check allows for rounding at the printed precision.

The row label and column label are yours to choose, but they are how cells are matched: a coefficient and its
standard error must carry the same row and column labels, and two typings of one table must use the same labels.
For a table with one column of results, any label will do ("Model 1").

Roles: `coef`, `se`, `t` (also used for z), `p`, `ci_low`, `ci_high`, `stars`, `paren` (a number in brackets, when
the notes say what the brackets hold), `mean`, `sd`, `n`, `count`, `percent`, `min`, `max`.

## Notes

| Key | Values | Record it when the notes say |
|---|---|---|
| `quote` | text | The notes themselves, copied word for word |
| `parens_hold` | `se`, `t`, `z`, `p`, `ci` | What the single numbers in round brackets are. With `ci`, still type the limits as `ci_low` and `ci_high` cells |
| `star_legend` | e.g. `{"*": 0.05}` | What each star or mark means |
| `tails` | `1` or `2` | One-tailed or two-tailed tests |
| `test_dist` | `t` or `z` | Which distribution the tests use |
| `df` | e.g. `{"Model 1": 240}` | Degrees of freedom for a column |
| `coef_scale` | `linear`, `odds_ratio`, `exp`, `standardized` | What kind of coefficient is printed |
| `ci_level` | e.g. `0.95` | The level of the printed intervals |
| `ci_method` | `wald`, `normal`, `t`, `bootstrap`, `profile`, `other` | How the intervals were made |
| `inference` | `wald`, `bootstrap`, `permutation`, `bayesian`, `adjusted`, `other` | How the tests were made. Anything but `wald` makes the check stand back |
| `imputed`, `weighted` | `true` or `false` | The data were imputed, or weighted |
| `significance_line` | e.g. `0.05` | A single stated threshold, such as "bold = p < .05" |
| `n`, `n_scope` | a whole number; `all_rows` | One sample size; add `n_scope` only when the table says that size holds for every row |
| `binary_rows` | `{"Female": "coded 1 for women"}` | A row is a yes/no variable; give the sentence that says so |
| `integer_rows` | `{"Trust": 1}` | A row is an average of whole-number answers; the number of items in the scale |
| `percent_base` | `column` or `row` | What the percentages are percentages of |

## Sum groups

```json
"sum_groups": [
  {"parts": [["Men", "All", "count"], ["Women", "All", "count"]],
   "total": ["Total", "All", "count"],
   "exhaustive": true, "exclusive": true}
]
```

`exhaustive` means the parts cover everyone; `exclusive` means nobody is in two parts. Set each only when the table
makes it plain.

## Two typings

Type the table twice, ideally by two people or two separate sessions who do not see each other's file, and pass both
files to `python -m table_check check`. Only cells and notes on which both agree are tested. If the program answers that the two typings did not agree at
all, the labels differ: compare the two files side by side.

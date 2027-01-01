# Every re-check a flag goes through

A flag from these programs is only arithmetic: "as printed, these numbers cannot all be correct". Before a flag is
treated as anything more, the tools try every ordinary explanation under which the printed numbers would fit after
all. This page lists all of them, so that anyone can see what was tried, and try the same on their own flags.

The rule throughout: **every doubt goes the paper's way.** A reading that cannot be ruled out counts as fitting.

## The steps, in order

| Step | What it does | Where |
|---|---|---|
| 1. Two independent readings | Each table is typed twice, separately. Only cells and notes on which both agree are tested | `table_check` gate; `python -m table_check check A.json B.json` |
| 2. Most lenient reading | The check uses the reading most favourable to the paper that the table's notes allow (tails, distribution, and the full rounding range of every printed digit). Step 7 goes further and also allows each number to have been cut rather than rounded | `src/table_check/checks/` |
| 3. Only what the table explains | A number whose meaning the notes do not state is skipped, and the skip is counted | `src/table_check/checks/` |
| 4. Many failures mean a misreading | Before any check, a typed table that does not hang together is set aside (`coherence.py`). After the checks, a table with three or more flags, or two that are at least half of what was tested, is held back (`runner.py`): the likelier explanation is that the table's layout was misread | `src/table_check/coherence.py`, `src/table_check/runner.py` |
| 5. Blind re-read | The flagged cells are read again from the page by a reader that is not told what was expected | `python -m table_check verify` |
| 6. Two sources | Each quoted number must be found in both the publisher's XML and the PDF text | `lead_tools/sources.py` |
| 7. Recompute | The claim is recomputed by a second, separate rule library from the quoted numbers alone | `lead_tools/rules.py` |
| 8. Innocent readings | Every reading in the table below is tried | `lead_tools/innocent.py` |
| 9. Corrections | Crossref and OpenAlex are asked for a correction, erratum or retraction of the paper. Without a lead file, `python -m lead_tools notices DOI` asks Crossref alone, free; none listed is not proof there is none | `lead_tools/notices.py`, `table_check verify` |
| 10. Main claim | Does a sentence of the abstract, title or conclusions rest on the flagged number? Many flags are in side results | `lead_tools/main_claim.py`, `table_check key-results` |
| 11. Shared data | The places where the paper says its data are posted are listed (nothing is downloaded), so that a person can refit the result from the data by hand | `table_check key-results`; `harvest_tools/refits/ols.py` is a small helper for a refit |
| 12. A person's eyes | A page of picture crops from the PDF, each number boxed, for a person to confirm the numbers are printed as quoted | `python -m lead_tools.phone_page` |

Steps 6 to 10 run with one command: `python -m lead_tools.steps lead.json --xml paper.xml --pdf-text paper.txt --notices`
(the program's own output calls them steps A, B, C, E and F). The file format and a worked example are in
[lead-format.md](lead-format.md). The lead file then records, for every claim, which readings were tried, which fit, and which the code could not try.

## The innocent readings

There are 55 named readings. Each belongs to one of two classes:

- **Blocks the flag.** An ordinary way to report that nothing in the paper's own words contradicts. If the numbers
  fit under it, the flag is dropped.
- **Reported beside the flag.** It would need something printed to be wrong, or something unstated that a paper
  would be expected to state. If the numbers fit under it, the flag stays and the reading is listed with it.

For some readings the class is decided from the words quoted from the paper: for example, a one-sided p is ordinary,
so it blocks the flag unless the paper prints "two-tailed" or "two-sided". When in doubt between the two classes, a
reading blocks. A reading the code cannot try for a given claim is listed as "not tried by code", so that a person
looks at it.

| Reading tried | If it fits | Why it is in that class |
|---|---|---|
| a printed number was cut, not rounded | blocks the flag if it fits | many tables cut; it is inside the ranges of step 7, so it never fits here |
| one more digit of rounding on | reported beside the flag if it fits | the number would be rounded more coarsely than its printed digits say |
| the interval is at | depends on the paper's own words (see the reason) | another level is ordinary, but contradicts a level printed in the quotes |
| the p belongs to a one-sided test | depends on the paper's own words (see the reason) | one-sided p values are ordinary, but contradict a printed two-tailed or two-sided |
| the interval is adjusted for several comparisons and the p is not | depends on the paper's own words (see the reason) | a paper is expected to state it, so the quotes must show a word of it |
| the p is adjusted for several comparisons | depends on the paper's own words (see the reason) | a paper is expected to state it, so the quotes must show a word of it |
| the interval is of a difference or a percentage, with no effect at 0 or 100 | blocks the flag if it fits | ordinary scales; a quote that names a ratio already rules it out |
| the p belongs to a different test (trend, overall, interaction) | blocks the flag if it fits | tables print such p values beside single rows; only the text can tell |
| the interval is of the log estimate, or the estimate is the log | blocks the flag if it fits | a coefficient beside the limits of its exponential, or the reverse, is a common layout |
| the estimate and the interval are for opposite directions | reported beside the flag if it fits | the two would describe different comparisons under one heading |
| the estimate and the interval differ by a factor of 100 (a share and a percentage) | blocks the flag if it fits | shares and percentages are both ordinary, and the numbers show which is which |
| the estimate and one limit swapped places | reported beside the flag if it fits | two printed numbers would stand in the wrong place |
| the interval was built by resampling or belongs to another model | blocks the flag if it fits | ordinary, and stated in the text and not in the row |
| one-tailed | depends on the paper's own words (see the reason) | as for a one-sided p; step 7 has already allowed it, so it never fits here |
| a smaller df (Welch) | blocks the flag if it fits | many programs print the pooled df beside Welch's p |
| the statistic is a z | blocks the flag if it fits | the normal curve is often used in place of t |
| the statistic is the z of a Mann-Whitney test | blocks the flag if it fits | tables often put rank tests in the column of the t tests |
| the statistic is an F on 1 and df, or t squared | depends on the paper's own words (see the reason) | ordinary for two groups, but contradicts a statistic printed as t |
| a standard error was used as an SD, or the reverse | blocks the flag if it fits | only the raw means and SDs could tell |
| df1 and df2 swapped | depends on the paper's own words (see the reason) | contradicts a printed pair; without one the order is only our naming |
| the test compares fewer of the groups | blocks the flag if it fits | the group sizes come from a heading, and a row may leave out a group |
| the statistic is a chi-square (or a Kruskal-Wallis H) | depends on the paper's own words (see the reason) | tables mix F and chi-square in one column; contradicts a statistic printed as F |
| F is t squared with the other df | reported beside the flag if it fits | the first df would not be the one printed or implied by the groups |
| the statistic is a t, not its square | depends on the paper's own words (see the reason) | ordinary for two groups, but contradicts a statistic printed as F |
| the p is corrected for lack of sphericity | depends on the paper's own words (see the reason) | plain df beside a corrected p is ordinary; separate groups have no sphericity to correct for |
| the coefficient column holds standardised betas | blocks the flag if it fits | ordinary; a quote that says unstandardised already rules it out |
| a base-10 logarithm in place of the natural one | reported beside the flag if it fits | no usual program does it, so it would be stated |
| columns shifted by one place | reported beside the flag if it fits | the printed headings would be wrong for the row |
| the odds ratio is for the opposite direction | reported beside the flag if it fits | the two would describe different comparisons under one heading |
| the odds ratio is for another step of the variable | depends on the paper's own words (see the reason) | a paper is expected to state the step, so the quotes must show a word of it |
| the standard error is of the odds ratio, not of its logarithm | blocks the flag if it fits | usual output of some programs |
| the Wald statistic is a t with few degrees of freedom | blocks the flag if it fits | usual for survey and clustered models |
| the p is one-sided in the other direction | depends on the paper's own words (see the reason) | as for a one-sided p |
| the Wald statistic is on 2 to 5 degrees of freedom | blocks the flag if it fits | programs print the overall test of a variable on its first row |
| the parts' ± values are standard errors | depends on the paper's own words (see the reason) | ± is ordinary for both; contradicts a printed SD |
| all ± values are standard errors | depends on the paper's own words (see the reason) | ± is ordinary for both; contradicts a printed SD |
| the total's ± value is a standard error | depends on the paper's own words (see the reason) | ± is ordinary for both; contradicts a printed SD |
| the total is on another scale, has further parts or rests on other people | blocks the flag if it fits | ordinary, and only the text can tell |
| the ± value is a standard error | depends on the paper's own words (see the reason) | ± is ordinary for both; contradicts a printed SD |
| the ± value is half of a 95% interval | depends on the paper's own words (see the reason) | ± is ordinary for both; contradicts a printed SD |
| the scores run over a wider stated range | blocks the flag if it fits | the wider range is printed in the quotes |
| the scores can fall on halves | blocks the flag if it fits | half points and means of two items are ordinary |
| n is smaller (missing answers) | blocks the flag if it fits | missing answers under a group's full n are ordinary |
| the ratio is coded the other way round | blocks the flag if it fits | papers often do not say which group or which outcome is the reference |
| the rows and columns of the counts are exchanged | blocks the flag if it fits | tables count by the outcome or by the group, and the quotes need not show which |
| 0.5 was added to every count | blocks the flag if it fits | a usual correction, often left unsaid |
| the odds ratio is the estimate of an exact test | blocks the flag if it fits | programs print it beside an exact test and call it the odds ratio |
| one count of each pair is the whole group | blocks the flag if it fits | a pair of columns is often cases and all people of the group |
| the counts are whole percentages | blocks the flag if it fits | a column of percentages is easily taken for counts when each pair adds up to 100 |
| the ratio was worked out from rounded numbers | blocks the flag if it fits | ratios are often worked out by hand from printed percentages or coefficients |
| one count is printed with one other digit | reported beside the flag if it fits | a printed count would be wrong |
| the ratio is an adjusted one under a crude heading | blocks the flag if it fits | only the text can tell |
| the counts are weighted or are of other people than the model | blocks the flag if it fits | ordinary, and stated in the text and not in the row |
| the ratio compares with another reference group | blocks the flag if it fits | the quoted counts of the reference group are the lead's choice |
| the ratio is from a matched or clustered analysis | blocks the flag if it fits | ordinary, and stated in the text and not in the row |

Readings whose names end in an input or a level (for example "the interval is at 90%", or more rounding on one
named number) are listed once, by their beginning.

## Ordinary readings for data-file results

Results of `python -m data_check check` do not go through the steps above, and the code does not try these readings.
Check them by hand, in the file, the figure legend and the methods. What each rule reports is in
[data-files.md](data-files.md).

For averaged columns:

- running or overlapping averages shown as columns
- gaps filled in by interpolation, or single rows or columns filled in from their neighbours
- an overall average built from a group average and a single repeat
- an average of the first two repeats beside the average of all three
- midvalues of pairs (crossing tables), and midpoints between layer edges
- a control column typed twice, with an average after each pair
- unlabelled summary columns
- unit conversions
- the same data shown for two figures

For groups of three in a perfect line:

- values rebuilt from a mean and a spread, for example a mean with that value plus and minus an error
- two repeats beside their average in a layout the fixed-position test did not catch, such as many very small tables
  that change layout

## What these steps cannot do

They cannot tell a typing or typesetting slip from any other cause, and they say nothing about why numbers disagree.
A flag that survives every step is still only a statement about what is printed.

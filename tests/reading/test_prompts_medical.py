# tests/reading/test_prompts_medical.py
# Reading rules of design note medical-protections, section 3: each new sentence is in both
# readers' instructions exactly once, and the sentence it replaces is gone.
from table_check.reading.prompts import SYSTEM_IMAGE, SYSTEM_TEXT

NEW = (
    # R-H (open question 1): group sizes printed in column heads
    "The col stays the head as printed, size included. A head with a size that spans several columns gives one such "
    "cell for each column under it. When the body also prints a row of sample sizes for that column, transcribe that "
    "row and not the size in the head.",
    "or a group size printed in a column head, as CELLS says.",
    # R-S (open question 2, F6, F7): split forms
    "These cases split one printed cell into two or more cells, and these are the only ones.",
    "A mean with its SD printed as 52.3 ± 11.2 gives mean 52.3 and sd 11.2: the ± is left out, as the separator of a "
    "pair is.",
    "When the heads, the row label or the notes say that the value beside a mean is its standard error, as in mean "
    "(SE) or mean ± SE, that value has role se, not sd.",
    "A proportion printed beside a count, such as 45 (0.36) when the heads or the notes say n (proportion), is not a "
    "percentage: give the count its cell and leave the proportion out.",
    "(4) A count with its denominator and its percentage, 45/124 (36.3), becomes count 45, n 124 and percent (36.3).",
    "(5) An estimate with its confidence interval, such as 1.42 (1.05–1.92) under OR (95% CI) or 52.3 (50.1–54.5) "
    "under mean (95% CI), becomes the estimate (coef for a coefficient or a ratio, mean for a mean) and a ci_low cell "
    "and a ci_high cell, as in (1).",
    "(6) A median with its interquartile range or its quartiles, such as 42 (35–51) under median (IQR), gives no cell: "
    "no role fits a median or a quartile. A median with its range, such as 42 [18–79] under median [range] or median "
    "(min–max), gives a min cell 18 and a max cell 79, and no cell for the median.",
    # R-F (F11): footnote letters
    "The one thing left out of a number is a letter that points to a footnote, such as the a in 0.04a or a raised ᵃ "
    "or ᵇ: write 0.04, and copy the footnote itself into the quote with the other notes.",
    # R-P (open question 6, F11): the p column
    "b, B, Estimate, Coef., SE, S.E., t, z, p, P value, p-value, Sig., 95% CI,",
    # (the sentence on the P value column that stood here is replaced by ruling L2: MEDICAL_TEST below)
    # R-G (case 25): sum groups of conditions a case can have together
    # R-L (open question 7): coef_scale for differences in means
    # R-W (F8): weighted
    # R-I (F9): integer_rows
    "Do not list a row that prints, in any column, a mean estimated from a model, such as an adjusted mean, a "
    "least-squares mean or an estimated marginal mean, even when the page says the answers are whole numbers: such a "
    "mean is not a whole-number total divided by n.",
    # R-B (cases 24 and 27, F10): percent_base
    "percent_base: column when the notes say the percentages are of the column total (column percentages, "
    "percentages of each column, of all respondents in each column, of the participants in each group); row when "
    "they are of the row total (row percentages, the share of each row's cases that is in each column). Otherwise "
    "leave it unset.",
    "Leave it unset also when some percentages of the table are of the row total and others of the column total; "
    "when the page says that the number printed beside a percentage is not the number the percentage counts, such as "
    "a number of events beside the percentage of patients with an event; and when the page says the percentages are "
    "of units other than those the table's sample sizes count, such as eyes, teeth, lesions, treatment periods, "
    "cycles or visits when the sample sizes count patients.",
)

GONE = (
    "The title, the column heads and the notes are not cells. No two cells",                         # R-H
    "row labelled N, Observations or Number of cases.\n",                                             # R-H
    "Three cases split one printed cell into two cells, and these are the only ones.",                # R-S
    "weighted means, survey weights), even when other numbers",                                      # R-W
    "of all respondents in each column); row when they are of the row total. Otherwise leave it unset.",  # R-B
    "- linear: \"unstandardized coefficients\", \"log odds\", \"logit coefficients\".\n",              # R-L
)


def test_new_reading_rules_in_both_prompts_once():
    for p in (SYSTEM_IMAGE, SYSTEM_TEXT):
        for s in NEW:
            assert p.count(s) == 1, s


def test_replaced_wordings_are_gone():
    for p in (SYSTEM_IMAGE, SYSTEM_TEXT):
        for s in GONE:
            assert s not in p, s


# Wording settled by the maintainer after the review of this change:
# the sentences below replace the five sentences of NEW that the review found contradictory,
# unbounded or inconsistent.
SETTLED = (
    "The title, the column heads and the notes are not cells, with one exception: a group size printed in a column head, such as Intervention (n = 124), Placebo, N = 88 or Women (n = 1,204), is also a cell, with row N, the column's col and role n, and with the number alone as printed: 124, 88 and 1,204.",
    'Use se only for a column headed as standard errors, and for the value that the heads, the row label or the notes name as the standard error of the mean printed beside it (mean (SE), mean ± SE).',
    'weighted: true when the page says that printed numbers use weights (weighted percentages, weighted means, survey weights, inverse probability or propensity score weights), or that printed percentages, rates or means are standardized or estimated from a model rather than counted (age-standardized or directly standardized percentages or rates, model-adjusted percentages, Kaplan–Meier estimates of the percentage with an event), even when other numbers, such as counts, are unweighted. Regression coefficients, standardized or not, do not make a table weighted.',
    '- linear: "unstandardized coefficients", "log odds", "logit coefficients", and differences in means on the scale of the outcome ("mean difference", "difference in means"). A standardized mean difference, such as Cohen\'s d, is standardized, not linear.',
    'Rows that each count the cases with one condition or event of their own, such as adverse events, symptoms, comorbid diagnoses or complications, are not the categories of one variable, since a case can have more than one; and a Total row that counts the cases with any of them (patients with any adverse event, with at least one complication) is not their sum. For such rows set both exclusive and exhaustive to false, unless the page says that each case is counted in one row only. The answers to one question, and the categories of one classification such as primary diagnosis, are still the categories of one variable.',
)


def test_settled_wordings_in_both_prompts_once():
    for p in (SYSTEM_IMAGE, SYSTEM_TEXT):
        for s in SETTLED:
            assert p.count(s) == 1, s


# Rulings of the maintainer after a reader test: kind for tables of more than one
# sort of content (K1), n_scope for groups whose sizes are printed (N1), percent_base (P2), integer_rows for change
# scores (I1), the P value column (L2) and the group size in a head (S1).
MEDICAL_TEST = (
    # K1
    "When a table holds more than one sort of content, decide kind in this order. It is regression when any column "
    "holds estimates from a model (odds, risk or hazard ratios, adjusted differences, coefficients), whatever the "
    "other columns hold. Otherwise it is descriptive when any row prints a mean, a median, an SD or a range. "
    "Otherwise it is crosstab: every row is counts and percentages of cases. So a baseline table with mean (SD) rows, "
    "n (%) rows and a P value column is descriptive; an outcomes table with n (%) for each group and a column headed "
    "Adjusted OR (95% CI) is regression; a table whose rows are all n (%) is crosstab.",
    # S1
    "Making that n cell does not change the col: every cell of the column, the n cell included, has the head exactly "
    "as printed, such as Intervention (n = 124), never shortened to the group's name.",
    # L2
    "A p-value column with no group head of its own, printed right after a column of coefficients or ratios, takes "
    "that column's col: with the heads Intervention (n = 124), Control (n = 118), Adjusted OR (95% CI) and P value, "
    "each P value has col Adjusted OR (95% CI), the col of the ratio in its row. Any other column whose heads are all "
    "sub-heads, with no group head above it, such as a P value column in a table with no column of coefficients or "
    "ratios, has col \"\".",
    "When a single row of heads holds only a word such as OR and sub-heads (OR, 95% CI, p), the whole row is "
    "sub-heads.",
    # N1
    'The page also says so when it says in so many words that nothing is missing from any row (every row rests on all the participants of its group, all participants had complete data, no data were missing) and the group sizes are printed in the column heads or in an N row: then set n_scope to all_rows and leave n unset. A sentence that percentages are of the participants in each group does not say so, and neither do sizes in the heads alone.',
    # I1
    "A row that the page defines as the difference between two rows it says are scored in whole numbers, for the "
    "same participants, such as a change from baseline, is listed too, with items 1.",
    # P2
    "The exception for a number beside a percentage holds only when that number is printed in the same cell as the "
    "percentage and is not the count the percentage is of; a column of event counts of its own, beside the cells "
    "n (%) of patients, does not unset the base, which is column when the notes say the percentages are of the "
    "patients in each group.",
    "Percentages of the participants in each group whose answer was recorded, with those not recorded shown in a "
    "row of their own, are column percentages.",
    "Cells printed as n/N (%), with an N of their own in each cell, leave percent_base unset.",
)

# Wording added after the review of the rulings above.
REVIEWED = (
    'An N row or group sizes in the heads do not make a table descriptive.',
    "A ratio or difference worked out from the table's own counts or means, with no model named, is not an estimate from a model.",
    'When no group head stands above it, a single head that prints a ratio together with its interval, such as OR (95% CI) or Adjusted OR (95% CI), names its column: its cells have that head as their col.',
    'A P value that is not the p-value of the estimate in its row, such as a P for trend, a P for interaction or an overall P, keeps col "".',
    "Leave it unset also when the page says that some rows' percentages are of other units than the rest, such as one row that is a percentage of practices in a table of patients.",
    'It describes the parentheses beside the coefficients, ratios or differences; parentheses beside the means of other columns, such as mean (SD) for each group, do not change it.',
)


def test_reviewed_wordings_in_both_prompts_once():
    for p in (SYSTEM_IMAGE, SYSTEM_TEXT):
        for s in REVIEWED:
            assert p.count(s) == 1, s


MEDICAL_TEST_GONE = (
    "also has col \"\", except that a p-value column printed right after a column of coefficients",
    "When a single row of heads mixes a word such as OR with sub-heads (OR, 95% CI, p), the whole row is sub-heads.",
)


def test_medical_test_rulings_in_both_prompts_once():
    for p in (SYSTEM_IMAGE, SYSTEM_TEXT):
        for s in MEDICAL_TEST:
            assert p.count(s) == 1, s
        for s in MEDICAL_TEST_GONE:
            assert s not in p, s


def test_the_p_column_rule_is_stated_once():
    for p in (SYSTEM_IMAGE, SYSTEM_TEXT):
        assert p.count("p-value column") == 1 and p.count("P value column") == 2
        assert p.count("takes that column's col") == 1 and "takes the coefficients' col" not in p

"""ratio-against-counts after the review: what a separate review made stand, and the proof by the paper's own table.
Every table is invented. No real paper, DOI or person."""
import copy
import math
import random
from collections import Counter
from datetime import datetime, timezone

import pytest

from lead_tools.innocent import claim_result
from lead_tools.rules import RATIO_COUNTS, check
from lead_tools.steps import run_steps
from tests.lead_tools.builders import crude_claim, jats, lead, wrap

T = (30, 20, 15, 35)        # odds ratio 3.5, risk ratio 2
HEAD = ("Characteristic", "Ill", "Well", "COR (95% CI)")
ONE, TWO = ("Group one", "30", "20", "5.10"), ("Group two", "15", "35", "1")


def ask(headings, estimate="5.10", column="COR (95% CI)"):
    """The rule with these headings quoted, and a table that by itself would prove the claim."""
    inputs, quotes, _ = crude_claim(T, estimate)
    n = len(headings)
    for item in inputs.values():
        item["quote"] += n - 1
    xml = jats(wrap((*HEAD[:3], column), [ONE[:3] + (estimate,), TWO]))
    return check(RATIO_COUNTS, inputs, [*headings, *quotes[1:]], xml)


def prove(*tables, estimate="5.10", quotes=("COR (95% CI)", "Group one 30 20 5.10", "Group two 15 35 1"), xml=None):
    inputs, _, _ = crude_claim(T, estimate)
    return check(RATIO_COUNTS, inputs, list(quotes), jats(*tables) if xml is None else xml)


def refused(got, *words):
    assert got.answer == "cannot tell", got
    assert got.why.startswith("Not proved by the table: ") and all(w in got.why for w in words), got.why
    return True


# ---------------------------------------------------------------- the four groups from the review

ADJUSTED = ["Adj OR", "adj. OR", "adj-OR", "adjOR", "ORadj", "OR (adj.)", "AORa", "aORb", "AOR1", "a-OR", "A.O.R.", "mOR",
            "AdOR", "Model 1", "Model 2", "Model 3", "Final model OR", "OR controlling for age", "OR, controlled for age",
            "OR accounting for age", "OR with covariates", "adjusts for age", "we adjust for age",
            "Multiple logistic regression OR", "binary logistic regression OR", "MVA OR", "Independent predictors OR",
            # close variants
            "Adj.OR", "OR_adj", "ORa", "OR2", "aOR (95% CI)", "a OR", "MOR", "MVOR", "mvOR", "pOR", "wOR", "Model A",
            "Multi-variable OR", "Multivariate OR", "OR allowing for age", "Partially adjusted OR", "Stepwise OR",
            "OR taking sex into account", "Mutually adjusted", "OR corrected for age", "Confounder-controlled OR",
            "A\u200bOR", "a\u2011OR", "OR\u1d43", "OR", "Odds ratio (95% CI)", "RR"]


@pytest.mark.parametrize("heading", ADJUSTED)
def test_group_1_an_adjusted_heading_beside_a_crude_one(heading):
    assert ask(["COR (95% CI)", heading]).answer == "cannot tell"
    assert ask([heading]).answer == "cannot tell"
    assert ask(["COR (95% CI)"]).answer == "stands"             # so it is that heading, and not the table


def test_group_1_both_headings_in_one_cell():
    both = "Crude OR (95% CI) | Adj. OR (95% CI)"
    assert ask([both]).answer == ask([both, "COR (95% CI)"]).answer == ask([both], column=both).answer == "cannot tell"


@pytest.mark.parametrize("headings", [
    ["OR (95% CI)", "Unadjusted p"], ["OR", "P (unadjusted)"], ["OR (95% CI)", "Bivariate p"],
    ["OR", "Univariate analysis p"], ["OR (95% CI)", "Crude prevalence (%)"], ["OR", "Crude mortality, n"],
    ["OR", "Crude data"], ["RR (95% CI)", "Crude birth weight"], ["Crude prevalence OR"], ["COR pulmonale", "OR"],
    ["COR pulmonale"], ["Cor pulmonale", "OR"], ["Crude", "OR"], ["Unadjusted", "Odds ratio"], ["Heart (COR)", "OR"],
    ["Crude mortality OR"], ["Crude p, OR"], ["Univariate p | OR"]])
def test_group_2_the_crude_word_and_the_ratio_word_of_different_things(headings):
    assert ask(headings).answer == "cannot tell"
    assert ask(headings, column=headings[0]).answer == "cannot tell"


def test_group_3_an_adjusted_value_given_as_the_crude_estimate():
    both = wrap((*HEAD, "AOR (95% CI)"), [ONE[:3] + ("3.50", "5.10"), TWO + ("1",)])
    refused(prove(both, quotes=("COR (95% CI)", "Group one 30 20 3.50 5.10", "Group two 15 35 1 1")),
            "not the one printed in the crude column")
    inputs, quotes, _ = crude_claim(T, "5.10")
    refused(check(RATIO_COUNTS, inputs, quotes), "no XML")


@pytest.mark.parametrize("heading", [
    "Crude OR (generalized linear mixed model)", "Crude OR (GLMM)", "Crude OR (random intercept)", "Crude OR (frailty)",
    "Crude OR (IPTW)", "Crude OR (weighted)", "Crude OR (proportional odds)", "Crude OR (ordinal logistic)",
    "Crude OR per-SD", "Crude OR for each 10-year increase", "Crude IR, RR",
    "Crude OR, inverse probability", "Crude OR (IPW)", "Crude OR, sampling weights", "Crude OR (GEE)", "Crude OR per unit",
    "Crude OR, 1-unit increase", "Crude OR (multilevel)", "Crude cumulative OR", "Crude OR for trend", "Crude OR (Firth)",
    "Crude OR per 5 kg", "Crude ORa", "Crude OR 2"])
def test_group_4_a_crude_ratio_that_is_not_that_of_the_counts(heading):
    assert ask([heading], column=heading).answer == "cannot tell"
    if heading not in ("Crude ORa", "Crude OR 2"):
        words = heading.replace("Crude OR", "").replace("RR", "").strip(" ,()")
        assert ask(["COR (95% CI)", words]).answer == "cannot tell"         # the word alone, in another quote


@pytest.mark.parametrize("heading", [
    "COR", "cOR", "COR (95% CI)", "COR (95%CI)", "COR [95 % CI]", "COR, 95% CI", "COR (CI 95%)", "Crude OR (95% CI)",
    "CRUDE OR", "Unadjusted odds ratio", "Unadjusted OR (95% confidence interval)", "Bivariate OR", "Univariable OR",
    "Crude odds ratio (OR)", "OR (crude)", "OR, unadjusted (95% CI)", "Un\u2011adjusted RR", "Univariate analysis, OR"])
def test_plain_crude_headings_can_still_stand(heading):
    assert ask([heading], column=heading).answer == "stands"


# ---------------------------------------------------------------- the proof by the table

PLAIN = wrap(HEAD, [ONE, TWO])


def test_a_plain_table_passes_and_without_it_nothing_stands():
    assert prove(PLAIN).answer == "stands"
    assert prove(PLAIN, wrap(("a", "b"), [("Group three", "1")])).answer == "stands"
    refused(prove(xml=""), "no XML")
    refused(prove(xml="<article>"), "does not parse")
    refused(prove(xml="<article/>"), "row is not found")
    deep = "<p>" * 3000 + "5.10" + "</p>" * 3000
    refused(prove(wrap(HEAD, [ONE[:3] + (f"<td>{deep}</td>",), TWO])), "nested too deeply")
    inputs, quotes, xml = crude_claim(T, "5.10")
    assert claim_result({"rule": RATIO_COUNTS, "inputs": inputs, "quotes": quotes})["answer"] == "not tried"
    assert claim_result({"rule": RATIO_COUNTS, "inputs": inputs, "quotes": quotes}, xml)["answer"] == "clean"


def test_a_claim_that_fits_needs_no_table():
    assert prove(xml="", estimate="3.50", quotes=("COR", "Group one 30 20 3.50", "Group two 15 35 1")).answer == "fits"


def test_two_columns_that_look_crude():
    for other in ("Crude OR", "Unadjusted RR (95% CI)", "COR2", "Crude estimate", "Univariate"):
        refused(prove(wrap((*HEAD, other), [ONE + ("4.00",), TWO + ("1",)]),
                      quotes=("COR (95% CI)", "Group one 30 20 5.10 4.00", "Group two 15 35 1 1")), "more than one column")
    assert prove(wrap((*HEAD, "Crude p-value"), [ONE + ("0.01",), TWO + ("",)]),
                 quotes=("COR (95% CI)", "Group one 30 20 5.10 0.01", "Group two 15 35 1")).answer == "stands"


def head(*rows):
    return "".join("<tr>" + "".join(f'<th colspan="{w}" rowspan="{h}">{t}</th>' for t, w, h in row) + "</tr>"
                   for row in rows)


def test_spanning_headers():
    rows = [ONE, TWO]
    good = head([("Characteristic", 1, 2), ("Outcome", 2, 1), ("COR (95% CI)", 1, 2)], [("Ill", 1, 1), ("Well", 1, 1)])
    assert prove(wrap(good, rows)).answer == "stands"
    for bad, word in (
            # The heading above is empty beside one that may reach over it.
            (head([("Characteristic", 1, 1), ("Outcome", 1, 1), ("", 1, 1), ("", 1, 1)],
                  [("", 1, 1), ("Ill", 1, 1), ("Well", 1, 1), ("COR (95% CI)", 1, 1)]), "under an empty one"),
            (head([("Characteristic", 1, 2), ("Outcome", 3, 1), ("COR (95% CI)", 1, 2)],
                  [("Ill", 1, 1), ("Well", 1, 1)]), "not of one length"),
            (head([("Characteristic", 1, 3), ("Outcome", 2, 1), ("COR (95% CI)", 1, 2)],
                  [("Ill", 1, 1), ("Well", 1, 1)]), "spans rows below"),
            (head([("Characteristic", 1, 2), ("Outcome", 2, 1), ("Multivariable model", 1, 1)],
                  [("Ill", 1, 1), ("Well", 1, 1), ("COR (95% CI)", 1, 1)]), "no column"),
            (head([("Adjusted analysis", 4, 1)], [(h, 1, 1) for h in HEAD]), "no column")):
        refused(prove(wrap(bad, rows)), word)


def test_a_crude_heading_that_spans_is_joined_but_must_be_quoted_as_one():
    split = head([("Characteristic", 1, 2), ("Ill", 1, 2), ("Well", 1, 2), ("Crude", 1, 1)], [("OR (95% CI)", 1, 1)])
    rows = ("Group one 30 20 5.10", "Group two 15 35 1")
    refused(prove(wrap(split, [ONE, TWO]), quotes=("COR (95% CI)", *rows)), "quoted heading is not the heading")
    assert prove(wrap(split, [ONE, TWO]), quotes=("Crude", "OR (95% CI)", *rows)).answer == "cannot tell"


def test_a_table_as_an_image_and_a_row_that_is_not_found_or_found_twice():
    image = '<table-wrap><label>Table 2</label><caption><p>x</p></caption><graphic href="t2.jpg"/></table-wrap>'
    refused(prove(image), "row is not found")
    refused(prove(wrap(HEAD, [("Group nine", "30", "20", "5.10"), TWO])), "row is not found")
    refused(prove(PLAIN, PLAIN), "more than one row")
    refused(prove(wrap(HEAD, [ONE]), wrap(HEAD, [TWO])), "different tables")
    refused(prove(wrap(HEAD, [ONE])), "reference row is not found")
    assert prove(xml=f"<article><sub-article><body>{PLAIN}</body></sub-article></article>").answer == "cannot tell"


def test_the_two_rows_are_quoted_apart():
    inputs, quotes, xml = crude_claim(T, "5.10")
    for item in inputs.values():
        item["quote"] = 1
    whole = [quotes[0], quotes[1] + " " + quotes[2]]
    refused(check(RATIO_COUNTS, inputs, whole, xml), "not quoted apart")
    inputs, quotes, xml = crude_claim((30, 20, 30, 20), "5.10")
    refused(check(RATIO_COUNTS, inputs, [quotes[0], quotes[1], quotes[1]], xml), "one row of the table")
    inputs, quotes, xml = crude_claim(T, "5.10")
    inputs["b"] = {"value": 35, "quote": 2}
    refused(check(RATIO_COUNTS, inputs, quotes, xml), "must be tied")


@pytest.mark.parametrize("caption,adjusted,foot,want", [
    ("Factors linked to illness", None, "", "stands"),
    ("Crude odds ratios of illness", None, "", "stands"),
    ("Multivariate analysis of illness", None, "", "cannot tell"),
    ("Multivariate analysis of illness", "AOR (95% CI)", "", "cannot tell"),            # does not name both
    ("Crude and adjusted odds ratios", None, "", "cannot tell"),
    ("Crude and adjusted odds ratios", "AOR (95% CI)", "", "stands"),
    ("Crude and adjusted odds ratios", "Adjusted OR (95% CI)", "", "stands"),
    ("Bivariate and multivariable analysis", "Adjusted OR", "", "stands"),
    ("Crude and adjusted odds ratios", "OR (95% CI)", "", "cannot tell"),               # not recognised as adjusted
    ("Crude and adjusted odds ratios", "AORa", "", "cannot tell"),
    ("Crude odds ratios, adjusted for age", "AOR (95% CI)", "", "cannot tell"),
    ("Crude and adjusted odds ratios, weighted", "AOR (95% CI)", "", "cannot tell"),
    ("Bivariate and multivariable logistic regression", "AOR (95% CI)", "", "cannot tell"),
    ("Mixed models of illness", None, "", "cannot tell"),
    ("Odds of illness", None, "All ratios are adjusted for age.", "cannot tell"),
    ("Odds of illness", "AOR (95% CI)", "Adjusted for age.", "cannot tell"),            # which column is not said
    ("Odds of illness", None, "Estimates allow for clustering.", "cannot tell"),
    ("Odds of illness", None, "Ratios are per10 points.", "cannot tell"),
    ("Odds of illness", None, "Fully corrected estimates.", "cannot tell"),
    ("Odds of illness", None, "Estimates from the LMM.", "cannot tell"),
    ("Odds of illness", None, "COR: crude odds ratio; CI: confidence interval", "stands")])
def test_the_caption_and_the_notes(caption, adjusted, foot, want):
    header, rows = HEAD, [ONE, TWO]
    if adjusted:
        header, rows = (*HEAD, adjusted), [ONE + ("4.40",), TWO + ("1",)]
    got = prove(wrap(header, rows, caption, foot), quotes=("COR (95% CI)", *map(" ".join, rows)))
    assert got.answer == want, got
    if want == "cannot tell":
        refused(got, "the caption or the notes")


def test_the_caption_of_a_group_of_tables_counts():
    group = f"<table-wrap-group><caption><p>Adjusted ratios</p></caption>{PLAIN}</table-wrap-group>"
    refused(prove(group), "the caption or the notes")
    bare = PLAIN[PLAIN.index("<table>"):PLAIN.index("</table>") + 8]
    refused(prove(bare), "outside a table-wrap")


THREE = [("Group one", "30", "20", "5.10"), ("Group two", "15", "35", "1.00"), ("Group three", "25", "25", "2.33")]


def test_three_groups_and_the_printed_reference():
    ref, other = "Group two 15 35 1.00", "Group three 25 25 2.33"
    assert prove(wrap(HEAD, THREE), quotes=(HEAD[3], "Group one 30 20 5.10", ref)).answer == "stands"
    inputs, _, _ = crude_claim((30, 20, 25, 25), "5.10")
    refused(check(RATIO_COUNTS, inputs, [HEAD[3], "Group one 30 20 5.10", other], jats(wrap(HEAD, THREE))),
            "not marked as the reference")


@pytest.mark.parametrize("mark,label,want", [
    ("1", "Group two", True), ("1.00", "Group two", True), ("Ref", "Group two", True), ("Ref.", "Group two", True),
    ("Reference", "Group two", True), ("R", "Group two", True), ("1 (ref)", "Group two", True),
    ("", "Group two (reference)", True), ("", "Group two", False), ("-", "Group two", False), ("0.99", "Group two", False),
    ("1.00 (0.50, 2.00)", "Group two", False), ("r", "Group two", False)])
def test_how_a_reference_row_is_marked(mark, label, want):
    row = (label, "15", "35", mark)
    got = prove(wrap(HEAD, [ONE, row]), quotes=(HEAD[3], "Group one 30 20 5.10", " ".join(row).strip()))
    assert got.answer == "stands" if want else refused(got)


def test_the_reference_row_of_another_variable():
    section, theirs = ("Second variable", "", "", ""), ("Group four", "18", "32", "1")
    mine = [ONE, ("Group five", "15", "36", "1")]
    refused(prove(wrap(HEAD, [*mine, section, TWO, ("Group six", "3", "9", "0.78")])), "another part")
    refused(prove(wrap(HEAD, [ONE, TWO, theirs])), "more than one reference")
    refused(prove(wrap(HEAD, [ONE, TWO, ("Group four (ref)", "18", "32", "1.20")])), "more than one reference")
    assert prove(wrap(HEAD, [("First variable", "", "", ""), ONE, TWO, section, theirs])).answer == "stands"
    wide = '<td colspan="4">Second variable</td>'
    assert prove(wrap(HEAD, [ONE, TWO, (wide,), theirs])).answer == "stands"
    refused(prove(wrap(HEAD, [ONE, (wide,), TWO])), "another part")


def test_a_line_inside_the_table_that_opens_an_adjusted_part():
    refused(prove(wrap(HEAD, [("Adjusted for age", "", "", ""), ONE, TWO])), "a line inside the table")
    refused(prove(wrap(HEAD, [("Characteristic", "Ill", "Well", "AOR"), ONE, TWO])), "something other than ratios")


def test_rows_and_cells_that_are_not_plain():
    refused(prove(wrap(HEAD, [ONE, TWO, ("Group three", "1", "2")])), "longer or shorter")
    refused(prove(wrap(HEAD, [ONE + ("",), TWO])), "longer or shorter")
    refused(prove(wrap(HEAD, [ONE[:3] + ('<td rowspan="2">5.10</td>',), TWO[:3]]),
                  quotes=(HEAD[3], "Group one 30 20 5.10", "Group two 15 35")), "spans rows")
    refused(prove(wrap(HEAD, [("Group one", "30", '<td colspan="2">20 5.10</td>'), TWO])), "spans columns")
    refused(prove(wrap(("Characteristic", "Ill", "", HEAD[3]), [ONE, TWO])), "no heading")
    refused(prove(wrap(HEAD, [ONE, TWO]).replace("<thead>", "<tbody>").replace("</thead>", "</tbody>")
                  .replace("<th>", "<td>").replace("</th>", "</td>")), "no header row")


def test_a_raised_digit_is_not_part_of_a_number():
    """30 with a raised 1 reads 301 in the paper's plain text."""
    inputs, _, _ = crude_claim((301, 20, 15, 35), "5.10")
    quotes = [HEAD[3], "Group one 301 20 5.10", "Group two 15 35 1"]
    for cell in ("<td>30<sup>1</sup></td>", "<td>30\u00b9</td>", '<td>30<xref ref-type="fn" rid="f1">1</xref></td>'):
        got = check(RATIO_COUNTS, inputs, quotes, jats(wrap(HEAD, [("Group one", cell, "20", "5.10"), TWO])))
        refused(got, "the four counts do not stand")
    starred = wrap(HEAD, [ONE[:3] + ("<td>5.10<sup>*</sup></td>",), TWO])
    assert prove(starred, quotes=(HEAD[3], "Group one 30 20 5.10*", "Group two 15 35 1")).answer == "stands"
    lettered = wrap(HEAD, [ONE[:3] + ("<td>5.10<sup>a</sup></td>",), TWO])
    refused(prove(lettered, quotes=(HEAD[3], "Group one 30 20 5.10a", "Group two 15 35 1")))
    noted = wrap((*HEAD[:3], "<th>COR (95% CI)<sup>a</sup></th>"), [ONE, TWO])
    refused(prove(noted), "no column")


@pytest.mark.parametrize("labels,cells,word", [
    (("Ill", "Total"), ("30", "20", "15", "35"), "need not hold plain counts"),
    (("Ill", "N"), ("30", "20", "15", "35"), "need not hold plain counts"),
    (("Ill (%)", "Well (%)"), ("30", "20", "15", "35"), "may hold percentages"),
    (("% (n) ill", "% (n) well"), ("30 (3)", "20 (2)", "15 (1)", "35 (3)"), "need not hold plain counts"),
    (("n (%)", "No. (%)"), ("30 (60)", "20 (40)", "15 (30)", "35 (70)"), "does not say what"),
    (("Weighted ill", "Weighted well"), ("30", "20", "15", "35"), "need not hold plain counts"),
    (("Ill", "Ill"), ("30", "20", "15", "35"), "same heading"),
    (("Ill, n (%)", "Well, n (%)"), ("30 (60)", "20 (40)", "15 (30)", "35 (70)"), None),
    (("Yes", "No"), ("30", "20", "15", "35"), None), (("Yes (%)", "No (%)"), ("30 (60)", "20 (40)", "15 (30)", "35 (70)"), None)])
def test_the_headings_of_the_counts(labels, cells, word):
    rows = [("Group one", *cells[:2], "5.10"), ("Group two", *cells[2:], "1")]
    got = prove(wrap(("Characteristic", *labels, HEAD[3]), rows), quotes=(HEAD[3], *map(" ".join, rows)))
    assert refused(got, word) if word else got.answer == "stands"


def test_the_counts_stand_in_the_same_two_columns():
    swapped = ("Group two", "35", "15", "1")
    refused(prove(wrap(HEAD, [ONE, swapped]), quotes=(HEAD[3], " ".join(ONE), " ".join(swapped))), "same two columns")


def test_a_third_column_of_counts():
    for label, one, two, want in (("Unknown", "7", "4", False), ("Total", "50", "50", True), ("Total", "57", "54", False)):
        rows = [(*ONE[:3], one, "5.10"), (*TWO[:3], two, "1")]
        got = prove(wrap((*HEAD[:3], label, HEAD[3]), rows), quotes=(HEAD[3], *map(" ".join, rows)))
        assert got.answer == "stands" if want else refused(got, "not the sum")


def test_the_same_ratio_in_another_column():
    rows = [ONE + ("5.10",), TWO + ("1",)]
    refused(prove(wrap((*HEAD, "AOR"), rows), quotes=(HEAD[3], *map(" ".join, rows))), "another column of the row too")


# ---------------------------------------------------------------- honest tables with a crude and an adjusted column

def both_columns(rng):
    """Two to four groups, the crude ratio true to its counts and an adjusted one that differs from it. The claim takes
    either value as the "crude" estimate, as a careless lead writer might."""
    groups = [(rng.randint(5, 500), rng.randint(5, 500)) for _ in range(rng.randint(2, 4))]
    at, ref = rng.sample(range(len(groups)), 2)
    c, d = groups[ref]
    places, rows = rng.choice((1, 2, 3)), []
    adjusted_first, crude, adj = rng.random() < 0.3, rng.choice(("COR", "Crude OR (95% CI)", "Unadjusted OR")), "AOR"
    for i, (a, b) in enumerate(groups):
        x = a * d / (b * c)
        y = x * math.exp(rng.choice((-1, 1)) * rng.uniform(0.3, 1.5))
        se = 1.96 * math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        pair = ["1", "1"] if i == ref else [
            f"{v:.{places}f} ({v * math.exp(-se):.{places}f}, {v * math.exp(se):.{places}f})" for v in (x, y)]
        rows.append((f"Level {'ABCD'[i]}", str(a), str(b), *(pair[::-1] if adjusted_first else pair)))
    heads = (adj, crude) if adjusted_first else (crude, adj)
    take_adjusted = rng.random() < 0.7
    cell = rows[at][3 + (take_adjusted != adjusted_first)]
    values = {"a": (rows[at][1], 1), "b": (rows[at][2], 1), "c": (rows[ref][1], 2), "d": (rows[ref][2], 2),
              "estimate": (cell.split()[0], 1)}
    inputs = {k: {"value": float(v) if "." in v else int(v), "quote": q} for k, (v, q) in values.items()}
    quotes = [crude, " ".join(rows[at]), " ".join(rows[ref])]
    caption = rng.choice(("Crude and adjusted odds ratios of illness", "Illness by level"))
    return inputs, quotes, jats(wrap((*HEAD[:3], *heads), rows, caption)), take_adjusted


@pytest.mark.parametrize("seed", [2212, 60611])
def test_no_honest_table_with_an_adjusted_column_stands(seed):
    rng, seen = random.Random(seed), Counter()
    for _ in range(5_000):
        inputs, quotes, xml, take_adjusted = both_columns(rng)
        got = check(RATIO_COUNTS, inputs, quotes, xml)
        seen[take_adjusted, got.answer] += 1
        assert got.answer != "stands", (quotes, got)
        if take_adjusted and got.answer == "cannot tell" and "ratio of 1" not in got.why:
            refused(got, "not the one printed in the crude column")
    assert seen[True, "cannot tell"] > 3_000 and seen[False, "fits"] > 1_000, seen


# ---------------------------------------------------------------- through the runner

def test_the_runner_gives_the_rule_the_papers_table():
    inputs, quotes, xml = crude_claim(T, "5.10")
    d = lead(main_claim=None)
    d["claims"][0].update(rule=RATIO_COUNTS, inputs=inputs, quotes=quotes)
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)
    out, _ = run_steps(copy.deepcopy(d), xml=xml, pdf_text=None, now=now)
    assert (out["claim_results"][0]["recompute"], out["claim_results"][0]["innocent"]) == ("stands", "clean")
    out, _ = run_steps(d, xml=xml.replace("COR (95% CI)", "AOR (95% CI)"), pdf_text=None, now=now)
    found = out["claim_results"][0]
    assert (found["recompute"], found["innocent"]) == ("cannot tell", "not tried")
    assert found["why"].startswith("Not proved by the table: no column of the table is headed as a crude")

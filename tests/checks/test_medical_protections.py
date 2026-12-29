# tests/checks/test_medical_protections.py
# Protections of design note medical-protections. For each case: the honest table, transcribed
# under the new rules, raises nothing (and shows its skip reason, or is tested and clean); the nearest true
# error is still flagged. Every number was printed by probes and
# checked by hand (section 9 of the plan).
from table_check.checks.base import CheckType
from table_check.model import Cell, CellKey, Role, SumGroup, Table, TableNotes
from table_check.params import Params
from table_check.runner import run_table
from table_check.synth.paper import table_flags

I = "Intervention (n = 124)"
COL = TableNotes(quote="Data are n (%). Percentages are of the participants in each group.", percent_base="column")


def _t(cells, notes, sums=(), kind="descriptive"):
    return Table("probe", "T1", kind, tuple(Cell(*c) for c in cells), notes, tuple(sums))


def _run(t):
    return run_table(t, t, Params())


def _one(t):
    (f,) = table_flags(t, Params())
    return f


def _group(rows, col, total="Total", exhaustive=True, exclusive=True):
    return SumGroup(tuple(CellKey(r, col, Role.COUNT) for r in rows), CellKey(total, col, Role.COUNT),
                    exhaustive, exclusive)


# Case 24: events beside a percentage of patients; percent_base stays unset (reading rule).
def test_events_beside_a_percentage_of_patients_is_not_tested_without_a_base():
    t = _t([("N", I, Role.N, "124"), ("Headache", I, Role.COUNT, "15"), ("Headache", I, Role.PERCENT, "(8.1)")],
           TableNotes(quote="Number of events (percentage of patients with at least one event). Percentages are "
                      "of the participants in each group."))
    o = _run(t)
    assert not table_flags(t, Params()) and o.status == "skipped_unexplained" and o.skipped == {"no_base": 1}


# Case 25: a Total row of patients with any event; both evidence fields false (reading rule), counted skip.
def test_total_row_of_patients_with_any_event_is_not_tested_and_the_skip_is_counted():
    rows = (("Headache", "15"), ("Nausea", "20"), ("Dizziness", "12"))
    t = _t([(r, I, Role.COUNT, v) for r, v in rows] + [("Total", I, Role.COUNT, "38")],
           TableNotes(quote="Number of patients with each adverse event; Total is the number of patients with any event."),
           [_group([r for r, _ in rows], I, exhaustive=False, exclusive=False)])
    o = _run(t)
    assert not table_flags(t, Params()) and o.status == "untestable" and o.skipped == {"no_sum_evidence": 1}


def test_parts_of_one_variable_above_their_total_are_still_flagged():
    rows = (("Never", "51"), ("Former", "31"), ("Current", "22"))
    t = _t([(r, I, Role.COUNT, v) for r, v in rows] + [("Total", I, Role.COUNT, "90")],
           TableNotes(quote="Smoking status, n."), [_group([r for r, _ in rows], I)])
    assert _one(t).arithmetic == "the printed parts 51 + 31 + 22 = 104, more than the printed total 90."
    assert _run(t).status == "flags"


# Case 26: imputed counts. Rule 2 reads each count as rounded.
IMP = TableNotes(quote="Missing values were multiply imputed; counts are averaged over imputations and rounded. "
                 "Percentages are of the participants in each group.", percent_base="column", imputed=True)


# Loosened (the project owner's choice): rule 1 runs, with each count, total and N read as a
# rounded average over the imputations.
def _imp(count, pct, n="124"):
    return _t([("N", I, Role.N, n), ("Responder", I, Role.COUNT, count), ("Responder", I, Role.PERCENT, pct)], IMP)


def test_imputed_count_beside_its_percentage_is_tested_as_rounded():
    # 61.5/124.5 = 49.39% to 62.5/123.5 = 50.61%: 49.6 and 50.4 can be true, and exact 62/124 = 50.0 too
    for pct in ("(49.6)", "(50.0)", "(50.4)", "(49.4)", "(50.6)"):
        o = _run(_imp("62", pct))
        assert not table_flags(_imp("62", pct), Params()) and o.status == "clean" and o.tested == 1, pct


def test_an_imputed_percentage_outside_the_rounded_range_is_flagged():
    f = _one(_imp("62", "(49.2)"))
    assert f.arithmetic == ("a count of at least 61.5 out of at most 124.5 is at least 49.39%; "
                            "printed 49.2% is at most 49.25% after rounding.")
    assert "rounded average over the imputations" in f.trace
    assert _run(_imp("62", "(45.0)")).status == "flags"
    # too large is not tested without the parts of a complete group: the denominator may be smaller
    assert _run(_imp("62", "(55.0)")).status == "clean"


# A count standing alone in a column labelled Total, along a stated row base, bounds the denominator.
ROWB = TableNotes(quote="Data are n (%). Percentages are of the row total.", percent_base="row")


def _rowp(pct, total_role=Role.COUNT, total_col="Total"):
    return _t([("Responders", "Intervention", Role.COUNT, "31"), ("Responders", "Intervention", Role.PERCENT, pct),
               ("Responders", "Control", Role.COUNT, "66"), ("Responders", "Control", Role.PERCENT, "(68.0)"),
               ("Responders", total_col, total_role, "97")], ROWB, kind="crosstab")


def test_a_total_column_of_counts_is_the_base_of_row_percentages():
    o = _run(_rowp("(32.0)"))
    assert o.status == "clean" and o.tested == 2
    f = _one(_rowp("(22.0)"))
    assert f.arithmetic == "31 out of at most 97 is at least 31.95%; printed 22.0% is at most 22.05% after rounding."
    # a percentage that is too large is not flagged from a Total alone
    assert _run(_rowp("(42.0)")).status == "clean"
    # the same table with the Total read as a sample size, as before
    assert _run(_rowp("(32.0)", Role.N)).status == "clean" and _one(_rowp("(22.0)", Role.N))


def test_a_column_not_labelled_total_is_not_taken_as_the_base():
    for label in ("Other site", "Total events", "Total cholesterol", "All-cause mortality", "Overall survival",
                  "All others"):
        t = _rowp("(22.0)", total_col=label)
        assert not table_flags(t, Params()) and _run(t).skipped.get("no_base", 0) >= 1, label
    for label in ("Total", "All", "Overall", "All patients", "Total (n = 97)", "Total, n = 97"):
        assert _run(_rowp("(22.0)", total_col=label)).status == "flags", label


def _row_cells(total):
    return [("Responders", "Intervention", Role.COUNT, "31"), ("Responders", "Intervention", Role.PERCENT, "(22.0)"),
            ("Responders", "Control", Role.COUNT, "66"), ("Responders", "Control", Role.PERCENT, "(68.0)"),
            ("Responders", "Total", Role.COUNT, total)]


def test_a_total_that_is_not_the_sum_of_the_rows_counts_is_not_taken_as_the_base():
    # a Total smaller than the true denominator would make a correct percentage look too small
    for total in ("90", "96", "98", "200"):
        t = _t(_row_cells(total), ROWB, kind="crosstab")
        assert not table_flags(t, Params()) and _run(t).skipped.get("no_base", 0) >= 1, total


def test_the_total_label_rule_is_for_a_stated_row_base_only_and_not_for_imputed_data():
    col = TableNotes(quote="Percentages are of the participants in each group.", percent_base="column")
    t = _t([("A", I, Role.COUNT, "60"), ("A", I, Role.PERCENT, "(30.0)"), ("B", I, Role.COUNT, "30"),
            ("B", I, Role.PERCENT, "(15.0)"), ("Total", I, Role.COUNT, "90")], col, kind="crosstab")
    assert not table_flags(t, Params()) and _run(t).skipped.get("no_base", 0) >= 1
    imp = TableNotes(quote="Missing values were imputed. Percentages are of the row total.", percent_base="row", imputed=True)
    t = _t(_row_cells("97"), imp, kind="crosstab")
    assert not table_flags(t, Params())


def test_one_count_with_a_percentage_is_not_enough_for_the_total_rule():
    t = _t([c for c in _row_cells("31") if c[1] != "Control"], ROWB, kind="crosstab")
    assert not table_flags(t, Params()) and _run(t).skipped.get("no_base", 0) >= 1


# Case 27: units larger than the group; percent_base stays unset (reading rule).
def test_percentages_of_eyes_are_not_tested_without_a_base():
    col = "Patients (n = 40)"
    t = _t([("N", col, Role.N, "40"), ("Cataract progression", col, Role.COUNT, "12"),
            ("Cataract progression", col, Role.PERCENT, "(15.0)")],
           TableNotes(quote="Percentages are of the eyes in each group (two eyes per patient)."))
    o = _run(t)
    assert not table_flags(t, Params()) and o.status == "skipped_unexplained" and o.skipped == {"no_base": 1}


# Case 28: missing-answer labels.
CATS = (("Never", 50), ("Former", 30), ("Current", 20))


def _smoking(missing, never="(50.0)"):
    cells = []
    for r, v in CATS:
        cells += [(r, I, Role.COUNT, str(v)), (r, I, Role.PERCENT, never if r == "Never" else f"({v}.0)")]
    cells += [(missing, I, Role.COUNT, "24"), ("Total", I, Role.COUNT, "124")]
    return _t(cells, TableNotes(quote="Percentages are of the participants in each group with data.", percent_base="column"),
              [_group(("Never", "Former", "Current", missing), I)], kind="crosstab")


def test_more_missing_answer_labels_are_left_out_of_the_denominator():
    for label in ("Missing", "Not recorded", "Not known", "Not available", "Not done", "Data not available",
                  "Not assessed", "Unavailable", "Declined to answer", "Prefer not to say",
                  # widened after the review of a reader test
                  "Not measured", "Not collected", "Not specified", "Not obtained", "Not tested", "Unclear",
                  "Not evaluable", "Unspecified", "Indeterminate", "No data", "Not documented"):
        t = _smoking(label)
        o = _run(t)
        assert not table_flags(t, Params()) and o.status == "clean" and o.tested == 4, label


def test_a_percentage_too_large_even_for_the_recorded_answers_is_still_flagged():
    f = _one(_smoking("Not recorded", never="(60.0)"))
    assert f.arithmetic == "50 out of at least 100 is at most 50.00%; printed 60.0% is at least 59.95% after rounding."
    assert "Missing-answer categories ('Not recorded') are left out of this sum" in f.trace
    f = _one(_smoking("Not recorded", never="(30.0)"))
    assert f.arithmetic == "50 out of at most 124 is at least 40.32%; printed 30.0% is at most 30.05% after rounding."
    for never in ("(60.0)", "(30.0)"):
        assert _run(_smoking("Not recorded", never=never)).status == "flags"


def test_labels_outside_the_pattern_still_flag_a_correct_table():
    # Labels that do not name a missing answer are not left out.
    for label in ("Awaiting result", "Withdrawn", "Other"):
        assert _run(_smoking(label)).status == "incoherent", label


# F6: a yes/no row printed as mean (SE).
ROW = "Female (1 = yes, 0 = no)"
SE_NOTES = TableNotes(quote="Values are mean (SE). Female is coded 1 = yes, 0 = no.", parens_hold="se",
                      binary_rows={ROW: "coded 1 = yes, 0 = no"})


def test_an_sd_in_parentheses_when_the_notes_say_parentheses_hold_se_is_not_tested():
    cells = [("N", I, Role.N, "124"), (ROW, I, Role.MEAN, "0.36"), (ROW, I, Role.SD, "(0.04)")]
    o = _run(_t(cells, SE_NOTES))
    assert not table_flags(_t(cells, SE_NOTES), Params()) and o.skipped["parens_not_sd"] == 1
    cells[2] = (ROW, I, Role.SE, "(0.04)")
    assert not table_flags(_t(cells, SE_NOTES), Params())


def test_an_sd_too_small_for_a_yes_no_row_is_still_flagged():
    cells = [("N", I, Role.N, "124"), (ROW, I, Role.MEAN, "0.36"), (ROW, I, Role.SD, "(0.04)")]
    notes = TableNotes(quote="Values are mean (SD). Female is coded 1 = yes, 0 = no.",
                       binary_rows={ROW: "coded 1 = yes, 0 = no"})
    want = ("printed SD 0.04 is at most 0.045 after rounding; with a mean of 0.36, the SD of a variable coded 0 or 1 "
            "is at least 0.47.")
    f = _one(_t(cells, notes))
    assert f.check == CheckType.BINARY_SD and f.direction == "under" and f.arithmetic == want
    # Not in parentheses, the value is still read as an SD whatever parens_hold says.
    cells[2] = (ROW, I, Role.SD, "0.04")
    assert _one(_t(cells, SE_NOTES)).arithmetic == want


# Split forms (open question 2): mean ± SD, n/N (%).
def test_mean_plus_minus_sd_with_the_sign_left_out():
    notes = TableNotes(quote="Data are mean ± SD. Female is coded 1 = yes, 0 = no.", binary_rows={ROW: "coded 1 = yes, 0 = no"})
    t = lambda sd: _t([("N", I, Role.N, "124"), (ROW, I, Role.MEAN, "0.48"), (ROW, I, Role.SD, sd)], notes)
    assert _run(t("0.50")).status == "clean" and _run(t("0.50")).tested == 1
    assert _run(t("± 0.50")).status == "incoherent"
    assert _one(t("0.30")).arithmetic == ("printed SD 0.30 is at most 0.305 after rounding; with a mean of 0.48, the SD "
                                          "of a variable coded 0 or 1 is at least 0.49.")


def test_count_over_denominator_with_percentage():
    notes = TableNotes(quote="Data are n/N (%).", percent_base="column")
    t = lambda pct: _t([("N", I, Role.N, "124"), ("Diabetes", I, Role.COUNT, "45"), ("Diabetes", I, Role.N, "124"),
                        ("Diabetes", I, Role.PERCENT, pct)], notes)
    assert _run(t("(36.3)")).status == "clean"
    assert _one(t("(30.3)")).arithmetic == "45 out of at most 124 is at least 36.29%; printed 30.3% is at most 30.35% after rounding."


# Group sizes in the heads (open question 1).
def test_group_size_from_the_head_lets_the_counts_check_run():
    t = lambda pct, n=True: _t(([("N", I, Role.N, "124")] if n else [])
                               + [("Female", I, Role.COUNT, "60"), ("Female", I, Role.PERCENT, pct)], COL)
    assert _run(t("(48.4)")).status == "clean" and _run(t("(48.4)")).tested == 1
    assert _one(t("(45.4)")).arithmetic == "60 out of at most 124 is at least 48.38%; printed 45.4% is at most 45.45% after rounding."
    assert _run(t("(48.4)", n=False)).skipped == {"no_base": 1}


# F7: a proportion beside a count is left out (reading rule): the count alone is not tested.
def test_count_without_its_proportion_is_not_tested():
    t = _t([("N", I, Role.N, "124"), ("Female", I, Role.COUNT, "45")], COL)
    o = _run(t)
    assert not table_flags(t, Params()) and o.status == "untestable" and o.tested == 0


# F9: an adjusted mean is not listed in integer_rows (reading rule).
def test_adjusted_mean_left_out_of_integer_rows_is_not_tested_by_grim():
    adj, base = "Pain at week 6 (adjusted)", "Pain at baseline"
    def t(listed):
        rows = {adj: 1, base: 1} if listed else {base: 1}
        return _t([(adj, I, Role.MEAN, "4.38"), (adj, I, Role.N, "38"), (base, I, Role.MEAN, "6.10"), (base, I, Role.N, "40")],
                  TableNotes(quote="Pain was scored from 0 to 10 in whole numbers. Week 6 values are means adjusted for "
                             "baseline pain (ANCOVA).", integer_rows=rows))
    o = _run(t(False))
    assert o.status == "clean" and o.tested == 1 and o.skipped == {"no_integer_evidence": 1}
    assert _one(t(True)).arithmetic == ("no whole-number total divided by 38 rounds to 4.38; the nearest are 166/38, "
                                        "which rounds to 4.37, and 167/38, which rounds to 4.39.")


# F10: row percentages under a row base.
def test_row_percentages_under_a_row_base():
    a, b = "Intervention (n = 53)", "Control (n = 151)"
    def t(base, pct="(25.8)"):
        return _t([("N", a, Role.N, "53"), ("N", b, Role.N, "151"), ("Responders", a, Role.COUNT, "31"),
                   ("Responders", a, Role.PERCENT, pct), ("Responders", b, Role.COUNT, "89"),
                   ("Responders", b, Role.PERCENT, "(74.2)"), ("Responders", "Total", Role.N, "120")],
                  TableNotes(quote="Percentages are of the row total.", percent_base=base))
    assert _run(t("row")).status == "clean" and _run(t("row")).tested == 2
    assert _run(t(None)).skipped == {"no_base": 2}
    assert _one(t("row", "(15.8)")).arithmetic == ("31 out of at most 120 is at least 25.83%; printed 15.8% is at most "
                                                   "15.85% after rounding.")
    assert _one(t("column")).arithmetic == "31 out of at most 53 is at least 58.49%; printed 25.8% is at most 25.85% after rounding."


# Open question 6 and F11: the p column of a regression table, and footnote letters.
def test_p_value_beside_its_ratio_in_one_col_hangs_together():
    q = "Odds ratios adjusted for age and sex, with 95% confidence intervals and two-sided Wald z tests."
    def t(pcol):
        return _t([("Stroke", "", Role.COEF, "1.42"), ("Stroke", "", Role.CI_LOW, "1.05"), ("Stroke", "", Role.CI_HIGH, "1.92"),
                   ("Stroke", pcol, Role.P, "0.004")],
                  TableNotes(quote=q, coef_scale="odds_ratio", ci_level=0.95, tails=2, test_dist="z"), kind="regression")
    assert _run(t("")).status != "incoherent"
    assert _run(t("P value")).problems == ["Row 'Stroke', column 'P value': a p-value has no coefficient beside it."]


def test_p_value_written_without_its_footnote_letter_hangs_together():
    for raw, status in (("0.04", "clean"), ("0.04a", "incoherent"), ("0.04ᵃ", "incoherent")):
        t = _t([("N", I, Role.N, "124"), ("Female", I, Role.COUNT, "60"), ("Female", I, Role.PERCENT, "(48.4)"),
                ("Female", "", Role.P, raw)], COL)
        assert _run(t).status == status, raw


# Open question 7: differences in means with coef_scale linear are tested.
def test_differences_in_means_on_a_linear_scale_are_tested():
    q = ("Differences in means (intervention minus control), on the scale of the outcome, with standard errors in "
         "parentheses. Two-sided P values from z tests.")
    def t(scale, p1="0.009"):
        cells = []
        for r, b, se, p in (("SBP", "2.1", "(0.80)", p1), ("DBP", "3.4", "(1.10)", "0.002"), ("HR", "1.5", "(0.70)", "0.032")):
            cells += [(r, "Adjusted difference", Role.COEF, b), (r, "Adjusted difference", Role.SE, se),
                      (r, "Adjusted difference", Role.P, p)]
        return _t(cells, TableNotes(quote=q, coef_scale=scale, tails=2, test_dist="z"), kind="regression")
    assert _run(t("linear")).status == "clean" and _run(t("linear")).tested == 3
    assert _run(t(None)).skipped["scale_unstated"] == 3 and _run(t(None)).tested == 0
    assert _one(t("linear", "0.001")).arithmetic == (
        "printed p 0.001 is at most 0.0015 after rounding; 2.1 ÷ 0.80 is at most 2.71 after rounding, which gives p of "
        "at least 0.006 (two-tailed, normal distribution).")

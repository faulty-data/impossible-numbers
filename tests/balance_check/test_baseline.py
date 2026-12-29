"""The balance screen tests only the study's baseline table (section A, item 5; a section F repair, 21 Dec 2026)."""
import json

import numpy as np
import pytest

from balance_check import baseline as rule
from balance_check.baseline import NOT_BASELINE_WORDS, is_baseline_table, not_baseline_reason
from balance_check.run import BalanceSummary, NoCaptions, balance_run, find_candidates, load_captions
from balance_check.synth import CAPTION, HONEST, PLANTED, make

from .helpers import baseline

KEPT = (
    "Table 1. Baseline characteristics of the participants",
    "Table 1 Baseline demographic and clinical characteristics by treatment group",
    "Table 2. Characteristics of patients at randomisation",
    "Table 1. Participant characteristics at enrollment",
    "Table 1. Demographic characteristics of the study population",
    "Table 1. Comparison of baseline data between the two groups",
    "Table 1. Sociodemographic characteristics of the women",
    "TABLE 1 Pre-intervention scores in the two arms",
)
DROPPED = (
    "Table 2. Outcomes at 12 months",
    "Table 3. Change from baseline in HbA1c",
    "Table 2. Baseline and follow-up values",
    "Table 4. Adverse events by group",
    "Table 3. Baseline characteristics of completers and dropouts",
    "Table 2. Primary and secondary results",
    "Table 2. Scores before and after the intervention",
    "Table 3. Efficacy endpoints",
    "Table 2. Mental health scores by group",
    "Table 5. Characteristics of mental health services",
)


@pytest.mark.parametrize("caption", KEPT)
def test_a_baseline_caption_is_kept(caption):
    assert is_baseline_table(caption)


@pytest.mark.parametrize("caption", DROPPED)
def test_a_caption_that_is_not_the_baseline_is_dropped(caption):
    assert not_baseline_reason(caption) == "not the baseline table"


@pytest.mark.parametrize("word", NOT_BASELINE_WORDS)
def test_each_excluding_word_drops_a_baseline_caption(word):
    assert is_baseline_table("Table 1. Baseline characteristics of the participants")
    assert not is_baseline_table(f"Table 1. Baseline characteristics of the participants, {word}")
    assert not is_baseline_table(f"TABLE 1. BASELINE CHARACTERISTICS, {word.upper()}")


@pytest.mark.parametrize("word", NOT_BASELINE_WORDS)
def test_each_excluding_word_in_a_column_head_drops_the_table(word):
    assert not is_baseline_table("Table 1. Baseline characteristics", ["Control (n = 20)", f"Arm A {word}"])


@pytest.mark.parametrize("caption", [None, "", "   "])
def test_a_table_with_no_caption_is_not_screened(caption):
    assert not_baseline_reason(caption) == "not the baseline table"


def test_every_made_up_study_is_placed_as_a_baseline_table():
    for i, kind in enumerate(HONEST + PLANTED):
        rng = np.random.default_rng([7, i])
        for _ in range(5):
            s = make(kind, rng)
            assert s.caption == CAPTION
            assert is_baseline_table(s.caption, s.table.cols()), kind


def _write_pair(folder, pair, table):
    d = {"paper_id": table.paper_id, "table_id": table.table_id, "kind": table.kind,
         "cells": [[c.row_label, c.col_label, c.role.value, c.raw] for c in table.cells], "notes": {}}
    for side in ("a", "b"):
        (folder / f"{pair}.{side}.json").write_text(json.dumps(d), encoding="utf-8")


def test_find_candidates_counts_the_tables_that_are_not_the_baseline(tmp_path, monkeypatch):
    import balance_check.run as run
    tr, tabs = tmp_path / "transcripts", tmp_path / "tables"
    tr.mkdir()
    (tabs / "regions").mkdir(parents=True)
    t = baseline({"Drug (n = 40)": 40, "Placebo (n = 40)": 40}, cont=[("Age", [("50.1", "8.2"), ("49.7", "7.9")])])
    for tid in ("T1", "T2", "T3"):
        _write_pair(tr, f"P1.{tid}", t)
    (tabs / "regions" / "P1.json").write_text(json.dumps({"paper_id": "P1", "tables": [
        {"pair_id": "P1.T1", "caption": "Table 1. Baseline characteristics of the participants"},
        {"pair_id": "P1.T2", "caption": "Table 2. Outcomes at 12 weeks"}]}), encoding="utf-8")
    monkeypatch.setattr(run, "paper_text_cut", lambda corpus, pid, n: ("Patients were randomized.", None))
    assert load_captions(tabs)["P1.T2"] == "Table 2. Outcomes at 12 weeks"
    s = BalanceSummary()
    cands, texts = find_candidates(tr, tmp_path / "corpus", s, tabs)
    assert [c.pair for c in cands] == ["P1.T1"] and s.candidates == 1
    assert s.not_candidates == {"not the baseline table": 2}     # T2 an outcome table, T3 no caption
    s = BalanceSummary()
    assert len(find_candidates(tr, tmp_path / "corpus", s, tabs, baseline_rule=False)[0]) == 3


def _folders(tmp_path, monkeypatch):
    import balance_check.run as run
    tr, tabs = tmp_path / "transcripts", tmp_path / "tables"
    tr.mkdir()
    (tabs / "regions").mkdir(parents=True)
    t = baseline({"Drug (n = 40)": 40, "Placebo (n = 40)": 40}, cont=[("Age", [("50.1", "8.2"), ("49.7", "7.9")]),
                                                                       ("BMI", [("27.1", "4.2"), ("26.8", "4.0")])])
    for tid in ("T1", "T2"):
        _write_pair(tr, f"P1.{tid}", t)
    (tabs / "regions" / "P1.json").write_text(json.dumps({"paper_id": "P1", "tables": [
        {"pair_id": "P1.T1", "caption": "Table 1. Baseline characteristics of the participants"},
        {"pair_id": "P1.T2", "caption": "Table 2. Scores at baseline and 12 weeks"}]}), encoding="utf-8")
    monkeypatch.setattr(run, "paper_text_cut", lambda corpus, pid, n: ("Patients were randomized.", None))
    return tr, tabs


def test_a_missing_or_wrong_tables_folder_stops_the_run(tmp_path, monkeypatch):
    tr, tabs = _folders(tmp_path, monkeypatch)
    for bad in (None, tmp_path / "no-such-folder", tmp_path):       # none, mistyped, a folder with no regions/
        with pytest.raises(NoCaptions):
            find_candidates(tr, tmp_path / "corpus", BalanceSummary(), bad)
    other = tmp_path / "other"
    (other / "regions").mkdir(parents=True)
    (other / "regions" / "P9.json").write_text(json.dumps({"paper_id": "P9", "tables": [
        {"pair_id": "P9.T1", "caption": "Table 1. Baseline characteristics"}]}), encoding="utf-8")
    with pytest.raises(NoCaptions):                                   # another run's tables folder
        find_candidates(tr, tmp_path / "corpus", BalanceSummary(), other)
    with pytest.raises(NoCaptions):
        balance_run(tr, tmp_path / "corpus", tmp_path / "out", None, None, dry_run=True, tables_dir=None)
    with pytest.raises(TypeError):                                    # tables_dir must be given
        balance_run(tr, tmp_path / "corpus", tmp_path / "out", None, None, dry_run=True)
    assert len(find_candidates(tr, tmp_path / "corpus", BalanceSummary(), None, baseline_rule=False)[0]) == 2


def test_balance_run_screens_only_the_baseline_table(tmp_path, monkeypatch):
    from table_check.llm.budget import Budget
    tr, tabs = _folders(tmp_path, monkeypatch)
    s = balance_run(tr, tmp_path / "corpus", tmp_path / "out", None, Budget(1_000_000_000), dry_run=True,
                    tables_dir=tabs)
    assert (s.tables, s.candidates, s.candidate_papers) == (2, 1, 1)
    assert s.not_candidates == {"not the baseline table": 1}
    assert s.worst_case_nano > 0


LATER = (
    "Table 2. Scores at baseline and 12 weeks",
    "Table 2. Values at baseline and 6 months",
    "Table 3. Baseline characteristics from the baseline visit to week 24",
    "Table 2. Characteristics of patients at discharge",
    "Table 2. Intraoperative characteristics of the patients",
    "Table 2. Descriptive statistics of dependent variables by group",
    "Table 2. Descriptive statistics by condition",
    "Table 3. Baseline and 3-month values in both groups",
    "Table 2. Patient characteristics post-dose",
    "Table 2. Primary endpoint by group, baseline values",
    "Table 2. Participant characteristics before and after the programme",
    "Table 2. Baseline and day 7 laboratory values of the patients",
)


@pytest.mark.parametrize("caption", LATER)
def test_a_later_time_point_or_outcome_caption_is_dropped(caption):
    assert not is_baseline_table(caption)


@pytest.mark.parametrize("caption", (
    "Table 1. Baseline characteristics of participants aged 45 years and over",
    "Table 1. Baseline characteristics of children aged 6 to 59 months",
    "Table 1. Baseline characteristics of adults 18 years old or more",
    "Table 1. Baseline characteristics of patients \u2265 65 years",
    "Table 1. Baseline characteristics of participants (n = 315)",
))
def test_an_age_is_not_a_time_point(caption):
    assert is_baseline_table(caption)


@pytest.mark.parametrize("heads", (
    ["Baseline", "6 months"], ["Pre", "Post"], ["Before", "After"], ["Drug week 4", "Placebo week 4"],
    ["Drug / Post (n = 20)", "Placebo / Post (n = 20)"], ["Drug, Week 12", "Placebo, Week 12"],
    ["Baseline (n = 40)", "12 weeks (n = 38)"],
))
def test_later_time_column_heads_drop_the_table(heads):
    assert not is_baseline_table("Table 1. Baseline characteristics of the participants", heads)


def test_arm_names_with_a_duration_and_postmenopausal_heads_are_kept():
    cap = "Table 1. Baseline characteristics of the participants"
    assert is_baseline_table(cap, ["4-week ABC (n=40)", "12-week ABC (n=40)", "Usual care (n=29)"])
    assert is_baseline_table(cap, ["Premenopausal women (n=801)", "Postmenopausal women (n=455)"])


@pytest.mark.parametrize("caption", (
    "Table 1. Baseline characteristics and out- comes of the patients",
    "Table 1. Baseline characteristics and out-comes of the patients",
    "Table 1. Baseline characteristics and e\ufb03cacy of the patients",
    "Table 1. Baseline characteristics of patients at follow\u2010 up",
    "Table 1. Baseline characteristics of patients at follow\u2014up",
    "Table 1. Baseline characteristics and out\u00adcomes of the patients",
    "Table 1. Baseline characteristics of com- pleters",
))
def test_broken_words_are_still_excluded(caption):
    assert not is_baseline_table(caption)


def test_the_word_lists_are_as_posted():
    assert rule.BASELINE_WORDS == (
        "baseline", "at enrolment", "at enrollment", "at randomisation", "at randomization", "at study entry",
        "at entry", "at inclusion", "before randomisation", "before randomization", "prior to randomisation",
        "prior to randomization", "pre-intervention", "preintervention", "pre-treatment", "pretreatment",
        "pre-randomisation", "pre-randomization", "before the intervention", "before intervention",
        "before treatment", "pretest", "pre-test", "covariate balance", "balance diagnostic", "balance table",
        "balance statistic", "balance across", "balance between", "group equivalence",
        "between-group equivalence")
    assert rule.CHARACTERISTICS == ("characteristic", "demographic", "sociodemographic", "socio-demographic")
    assert rule.PEOPLE_WORDS == (
        "participant", "patient", "subject", "demographic", "sociodemographic", "socio-demographic", "clinical",
        "children", "women", "men", "mothers", "infants", "students", "adults", "volunteers", "respondents",
        "sample", "population", "cohort", "group", "arm", "condition")
    assert rule.NOT_BASELINE_WORDS == (
        "follow-up", "follow up", "followup", "outcome", "change", "post-intervention", "postintervention",
        "post-treatment", "posttreatment", "post-operative", "postoperative", "end of treatment",
        "end of the intervention", "end of intervention", "end of study", "after treatment", "after intervention",
        "after the intervention", "result", "adverse event", "adverse effect", "side effect", "complication",
        "completer", "dropout", "drop-out", "attrition", "lost to follow", "withdraw", "responder",
        "per-protocol", "per protocol", "effect of", "effects of", "efficacy", "at week", "at month",
        "weeks after", "months after", "days after", "posttest", "post-test", "according to", "tertile",
        "tercile", "quartile", "quintile", "and week", "and month", "baseline to", "from baseline", "regression",
        "estimate", "coefficient", "odds ratio", "hazard ratio", "initiator", "noninitiator", "non-initiator",
        "adherence", "complier", "noncomplier", "post-dose", "postdose", "discharge", "endpoint", "end point",
        "end-point", "intraoperative", "intra-operative", "before and after", "before/after", "pre and post",
        "pre/post", "pre- and post", "dependent variable", "dependent measure")
    assert rule.LATER_HEADS == ("post", "after")
    assert rule.REASON == "not the baseline table"


@pytest.mark.parametrize("caption", (
    "Table 2. Baseline characteristics and weight over 12 weeks",
    "Table 2. Patient characteristics at baseline and over 24 months",
    "Table 2. Baseline characteristics of patients under 6 weeks of treatment",
    "Table 2. Scores at baseline and six months",
    "Table 2. Values at baseline and twelve weeks",
    "Table 2. Patient characteristics at the 12th week",
    "Table 2. Baseline characteristics of the participants one year later",
    "Table 2. Patient characteristics in the third month",
    "Table 2. Baseline characteristics and values at month six",
))
def test_over_under_and_spelled_out_or_ordinal_times_are_time_points(caption):
    assert not is_baseline_table(caption)


@pytest.mark.parametrize("caption", (
    "Table 1. Baseline characteristics of participants aged between 18 and 65 years",
    "Table 1. Baseline characteristics of infants (6-12 months)",
    "Table 1. Baseline characteristics of participants aged over 65 years",
    "Table 1. Baseline characteristics of patients over 65 years",
    "Table 1. Baseline characteristics of children under 5 years of age",
    "Table 1. Baseline characteristics of children under 6 months of age",
    "Table 12. Baseline characteristics of the participants",
))
def test_these_ages_and_labels_are_not_time_points(caption):
    assert is_baseline_table(caption)


@pytest.mark.parametrize("heads", (
    ["Baseline", "Six months"], ["Baseline", "3rd month"], ["Initial", "12 weeks"], ["Admission", "48 h"],
    ["T0", "T1"], ["Drug / T0", "Drug / T1", "Placebo / T0", "Placebo / T1"], ["Baseline", "Third month"],
    ["Drug / Baseline (n = 40)", "Drug / Six months (n = 38)"],
))
def test_two_heads_naming_different_times_drop_the_table(heads):
    assert not is_baseline_table("Table 1. Baseline characteristics of the participants", heads)


def test_heads_naming_one_time_only_are_kept():
    cap = "Table 1. Baseline characteristics of the participants"
    assert is_baseline_table(cap, ["Drug / Baseline (n = 40)", "Placebo / Baseline (n = 41)"])
    assert is_baseline_table(cap, ["Drug (n = 40)", "Placebo (n = 41)", "Total (n = 81)", "P value"])
    assert is_baseline_table(cap, ["Children aged 6 to 59 months (n = 40)", "Control (n = 41)"])


def test_the_start_heads_are_as_posted():
    assert rule.START_HEADS == ("baseline", "pre", "initial", "admission", "enrolment", "enrollment",
                                "randomisation", "randomization", "screening", "day 0", "before")


def test_arm_durations_and_imaging_heads_are_not_times():
    cap = "Table 1. Baseline patient characteristics"
    assert is_baseline_table(cap, ["4L-ABC group, N = 126", "4L-ABC+1d-Xyz, N = 120", "3L-ABC+3d-Xyz, N = 128"])
    assert is_baseline_table("Table 1. Demographics.", ["2D (50 patients), No. (%)", "3D (50 patients), No. (%)"])


@pytest.mark.parametrize("caption", (
    "Table 2. Patient characteristics at 30 d",
    "Table 2. Characteristics of patients at 7 d",
    "Table 2. Participant characteristics at baseline and 5 y",
))
def test_d_and_y_after_a_space_are_units(caption):
    assert not is_baseline_table(caption)


@pytest.mark.parametrize("heads", (["Baseline", "30 d"], ["Baseline", "1 y"]))
def test_d_and_y_heads_beside_baseline_drop_the_table(heads):
    assert not is_baseline_table("Table 1. Baseline characteristics of the participants", heads)


def test_ages_in_y_are_still_ages():
    assert is_baseline_table("Table 1. Baseline characteristics of patients aged 45 y")
    assert is_baseline_table("Table 1. Baseline characteristics of patients over 65 y")

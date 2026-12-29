"""Item C8: a pool 5 flag is taken forward only on evidence from the abstract or a named primary outcome."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from medical_pool.takeforward import abstract_of, build, in_abstract, names_row, primary_phrases, takes_forward
from table_check.batch import run_batch
from table_check.evidence import Ledger, audit_evidence
from table_check.llm.client import FakeClient
from table_check.model import Cell, Role, Table, TableNotes, save_table
from tests.reading.pdfmaker import corpus_with, make_pdf
from tests.verify import test_run as vr

FILLER = "\n".join(f"A further line of the paper number {i} goes here." for i in range(12))


def paper(abstract="", body=""):
    head = f"Abstract\n{abstract}\nIntroduction\n" if abstract else ""
    return f"A trial of something\n{head}{FILLER}\n{body}\n{FILLER}"


def flagged(label, raw, role=Role.MEAN):
    cells = (Cell(label, "A", role, raw), Cell("N", "A", Role.N, "23"))
    t = Table("P1", "T1", "descriptive", cells, TableNotes())
    return SimpleNamespace(cells=tuple(c.key for c in cells)), (t, t)


def decide(label, raw, abstract="", body="", role=Role.MEAN, caption=None):
    flag, readings = flagged(label, raw, role)
    return takes_forward(flag, readings, paper(abstract, body), caption)


def test_a_number_of_the_abstract_is_taken_forward():
    ok, why = decide("Sleep score", "8.87", "Scores were 8.87 and 12.19 after treatment.")
    assert ok and "8.87" in why


@pytest.mark.parametrize("abstract", ["It was 11.25 mm.", "It was 1.25 mm.", "It was 31.2 mm.", "It was 1.2.3 here.",
                                      "Levels of IL-1.2 rose.", "It was -1.2 mm.", "All p<1.2 here."])
def test_a_number_inside_another_does_not_count(abstract):
    assert not decide("Depth", "1.2", abstract)[0]


def test_how_a_number_is_printed():
    assert in_abstract("1.2", "from 0.5-1.2 mm") == "1.2"
    assert in_abstract("(13.07)", "age 46.88 (13.07).") == "13.07"
    assert in_abstract("-0.58", "a change of −0.58.") == "-0.58"
    assert in_abstract("1,234", "a score of 1234 here") == "1234"
    assert in_abstract("<0.001", "p<0.001") == "<0.001"
    assert in_abstract("40%", "in 40% of them") == "40%"
    assert in_abstract("40", "for 40 weeks") is None
    assert in_abstract("8", "lasted 8 of them", percent=True) is None
    assert in_abstract("1.20", "was 1.2 mm") is None
    assert in_abstract("152", "of whom 152 chose it") == "152"
    assert in_abstract("12", "of whom 12 chose it") is None
    assert in_abstract("200", "between 200/2009 and") is None
    assert in_abstract("3", "a phase 3 study") is None
    assert in_abstract("64", "a 64bit scanner") is None


def test_a_group_size_is_not_the_flagged_number():
    assert not decide("Fibromyalgia", "4.4%", "We enrolled 23 people.", role=Role.PERCENT)[0]


def test_a_named_primary_outcome_is_taken_forward():
    body = "The primary outcome was the change in systolic blood pressure at 12 weeks."
    ok, why = decide("Systolic blood pressure (mmHg)", "131.5", body=body)
    assert ok and "primary outcome" in why


@pytest.mark.parametrize("sentence", [
    "Pain intensity was the primary outcome.",
    "The primary end point: pain intensity at rest.",
    "The primary health outcomes of this study were pain intensity and sleep.",
    "The main outcome measure was pain intensity.",
    "In this trial, pain intensity was the primary outcome, and fatigue was secondary.",
    "Primary outcomes were fatigue and pain intensity.",
    "Pain intensity was the primary outcome and was measured daily.",
    "Pain intensity was the primary outcome of this study.",
    "Pain intensity was the primary outcome measure.",
    "In the present study the primary outcome was pain intensity.",
    "The primary outcome was the change from baseline in pain intensity at 12 weeks.",
])
def test_ways_of_naming_a_primary_outcome(sentence):
    assert any(names_row("Pain intensity", p) for p in primary_phrases(sentence))


@pytest.mark.parametrize("sentence", [
    "Secondary outcomes were pain intensity.",
    "The primary outcome was fatigue, and secondary outcomes were pain intensity.",
    "In the analysis of the primary outcome, pain intensity was a covariate.",
    "Details are in the main outcomes paper on pain intensity.",
])
def test_mentions_that_do_not_name_the_row(sentence):
    assert not any(names_row("Pain intensity", p) for p in primary_phrases(sentence))


def test_a_near_miss_overlap_is_not_a_match():
    body = "The primary outcome was systolic blood pressure."
    assert not decide("Diastolic blood pressure", "81.5", body=body)[0]


@pytest.mark.parametrize("label, outcome", [
    ("Total cholesterol, mg/dL", "LDL cholesterol"), ("Age (years)", "output at 65% of age-maximum heart rate"),
    ("BMI < 25", "the change in BMI"), ("Grade 2", "the number of Grade 2 ulcers healed"),
    ("Diabetes", "mortality in patients with diabetes"), ("Body weight", "birth weight relative to body surface"),
    ("Hypertension", "mortality in people with diabetes and hypertension"),
])
def test_rows_that_only_share_words_with_the_outcome(label, outcome):
    assert not names_row(label, outcome)


def test_a_label_or_caption_saying_primary():
    assert decide("Primary outcome: falls", "3.5")[0]
    assert decide("Falls", "3.5", caption="Table 2. Primary end points")[0]
    assert not decide("Primary school education", "3.5")[0]
    assert not decide("Up to primary", "3.5")[0]
    assert not decide("Multi-primary tumors: One primary only", "3.5")[0]
    assert not decide("Falls", "3.5", caption="Table 2. Primary and secondary outcomes")[0]
    assert not decide("Primary analysis population", "3.5")[0]


@pytest.mark.parametrize("caption", ["Table 1. Primary total knee arthroplasty", "Patients with primary open-angle glaucoma",
                                     "Table 3. Primary analysis population", "Non-primary outcomes"])
def test_a_caption_saying_only_primary_forwards_nothing(caption):
    assert not decide("Falls", "3.5", caption=caption)[0]


@pytest.mark.parametrize("caption", [
    "Baseline characteristics by primary outcome status", "Baseline characteristics of the primary outcome population",
    "Predictors of the primary outcome", "Demographics by primary outcome", "Variables associated with the primary outcome",
    "Risk factors for the primary endpoint",
])
def test_a_caption_about_something_else_forwards_nothing(caption):
    assert not decide("Falls", "3.5", caption=caption)[0]


@pytest.mark.parametrize("caption", ["Primary outcome at 12 weeks", "Primary outcomes", "Primary end points",
                                     "Primary endpoint results"])
def test_a_caption_naming_the_primary_outcome(caption):
    assert decide("Falls", "3.5", caption=caption)[0]


@pytest.mark.parametrize("sentence, label", [
    ("The primary outcome was not pain intensity.", "Pain intensity"),
    ("The primary outcome was fatigue and pain intensity was a secondary outcome.", "Pain intensity"),
    ("Primary outcomes were measured before pain intensity training.", "Pain intensity"),
    ("The primary outcome was assessed by a nurse blinded to pain intensity.", "Pain intensity"),
    ("Unlike prior trials where pain intensity was the primary outcome, ours used fatigue.", "Pain intensity"),
    ("Jones et al. reported that the primary outcome was hypertension.", "Hypertension"),
    ("The primary outcome was mortality in patients with diabetes.", "Diabetes"),
    ("The primary outcome was birth weight relative to body surface.", "Body weight"),
    ("Jones reported that the primary outcome was hypertension.", "Hypertension"),
    ("In the EXAMPLE trial the primary outcome was hypertension.", "Hypertension"),
    ("Smith and colleagues found the primary outcome was hypertension.", "Hypertension"),
    ("We reviewed a trial where the primary outcome was hypertension.", "Hypertension"),
    ("Smoking is the primary outcome risk factor.", "Smoking"),
])
def test_a_sentence_that_does_not_name_the_row_forwards_nothing(sentence, label):
    assert not decide(label, "3.5", body=sentence)[0]


@pytest.mark.parametrize("raw, abstract", [
    ("152", "We enrolled (n = 152) people."), ("152", "In all, N=152."), ("152", "We enrolled 152 participants."),
    ("152", "Of 152 eligible patients."), ("152", "All 152 subjects."), ("152", "See Table 152."),
    ("25.0", "Analysed with SPSS version 25.0."), ("2019", "Recruited in 2019."), ("12345678", "ISRCTN 12345678."),
    ("01234567", "Registered as NCT 01234567."), ("12613000123", "ACTRN: 12613000123."),
    ("2018", "CTRI/2018/05/013."), ("1800017", "ChiCTR-1800017."), ("201701", "IRCT number 201701."),
    ("12.05", "Seen on 12.05.2019."), ("12", "From 2019-05-12 on."),
    ("1.2", "a change of − 1.2 units"), ("1.2", "fell 0.5 -1.2 units"), ("1.2", "of 1.2x10 cells"),
    ("1.2", "of 1.2 × 10 cells"), ("1.2", "p was 1.2e-3"),
])
def test_an_appearance_that_reports_no_result(raw, abstract):
    assert in_abstract(raw, abstract) is None


@pytest.mark.parametrize("raw, abstract", [
    ("120", "120 women were enrolled."), ("120", "In all we enrolled 120."), ("120", "120 were randomised."),
    ("120", "120 were randomized to it."), ("120", "a total of 120 eligible adult female patients"),
    ("120", "We saw 120 eligible adult female patients"), ("120", "120 were recruited"), ("120", "120 were included"),
    ("120", "120 were allocated"), ("2.5", "a dose of 2.5 mg daily"), ("2.5", "given 2.5 mg/kg"),
    ("12.5", "assessed at 12.5 weeks"),
])
def test_enrolment_counts_and_method_values_are_no_results(raw, abstract):
    assert in_abstract(raw, abstract) is None


def test_a_level_and_a_result_in_another_clause_still_count():
    assert in_abstract("95.5", "glucose was 95.5 mg/dL") == "95.5"
    assert in_abstract("8.87", "120 were enrolled; the score was 8.87.") == "8.87"
    assert in_abstract("28.6%", "28.6% of patients improved") == "28.6%"


def test_a_spaced_minus_is_a_minus():
    assert in_abstract("-1.2", "a change of − 1.2 units") == "-1.2"


def test_where_the_abstract_ends():
    body = "Later the score was 8.87 here."
    lines = ["A trial", "Abstract", "Background: sleep matters to people who take part in trials of this kind.", "Results: scores were 12.19."]
    for end in ("Keywords: sleep", "1. Introduction", "Trial registration: none"):
        text = "\n".join(lines + [end, body] + [FILLER])
        assert "12.19" in abstract_of(text) and "8.87" not in abstract_of(text)
    late = "\n".join(lines + ["x" * 70] * 5 + ["Background: the body starts.", body, FILLER])
    assert "12.19" in abstract_of(late) and "8.87" not in abstract_of(late)
    assert abstract_of("\n".join(lines + [body] + ["A long line of the body with no heading at all."] * 120)) == ""


def test_no_abstract_and_no_primary_sentence_is_not_taken_forward():
    ok, why = decide("Falls", "3.5", body="Falls were 3.5 per person.")
    assert not ok and why == "not shown: no abstract and no primary-outcome sentence found"


# --- the step: verify is given only what was taken forward ----------------------------------------

def rows(tid, label):
    return vr.table(tid, [(label, "0.01**", "(0.02)")] + vr.CLEAN)


@vr.needs_pdf
def test_verify_checks_only_the_flags_taken_forward(tmp_path):
    kept, left = rows("T1", "Depression"), rows("T2", "Appetite")
    held = vr.table("T3", [("Depression", "0.01**", "(0.02)"), ("w", "0.02**", "(0.03)"),
                           ("v", "0.01**", "(0.03)")] + vr.CLEAN)
    s = vr.build(tmp_path, (kept, left, held))
    lines = vr.PAPER + [(72, 126, "The primary outcome was depression.", 10, 0)]
    corpus_with(tmp_path / "c2", {"W1": make_pdf([{"lines": lines}])})
    before = {p.name: p.read_bytes() for p in (s.out / "outcomes").glob("*.json")}
    view = tmp_path / "forward"

    record = build(s.out, tmp_path / "c2", s.tables, view)

    assert (record["flags_before"], record["taken_forward"]) == (5, 2)
    assert json.loads((s.out / "takeforward.json").read_text(encoding="utf-8")) == record
    assert {p.name: p.read_bytes() for p in (s.out / "outcomes").glob("*.json")} == before
    assert sorted(p.name for p in (view / "outcomes").glob("*.json")) == ["W1.T1.json", "W1.T3.json"]
    s.out, s.corpus = view, tmp_path / "c2"
    summary = vr.go(s, FakeClient([vr.reread_of(kept), vr.none(), vr.none(vr.OPUS), vr.reread_of(held)]))
    assert (summary.flags, summary.calls, summary.unreadable) == (1, 4, {})
    assert summary.held_tables_pending == [] and sum(summary.held_tables_reread.values()) == 1


@vr.needs_pdf
def test_a_second_build_keeps_what_verify_wrote_and_adds_the_new_flag(tmp_path):
    first, new = rows("T1", "Depression"), rows("T2", "Depression")
    s = vr.build(tmp_path, (first,))
    lines = vr.PAPER + [(72, 126, "The primary outcome was depression.", 10, 0)]
    corpus_with(tmp_path / "c2", {"W1": make_pdf([{"lines": lines}])})
    run, view = s.out, tmp_path / "forward"
    build(run, tmp_path / "c2", s.tables, view)
    s.out, s.corpus = view, tmp_path / "c2"
    assert vr.go(s, FakeClient([vr.reread_of(first), vr.none(), vr.none(vr.OPUS)])).flags == 1

    for side in "ab":
        save_table(new, tmp_path / "pairs" / f"W1.T2.{side}.json")
    data = vr.png("W1.T2")
    (s.tables / "crops" / "W1.T2.p1.png").write_bytes(data)
    region = json.loads((s.tables / "regions" / "W1.json").read_text(encoding="utf-8"))
    region["tables"].append({"pair_id": "W1.T2", "label": "2", "cut": "ok",
                             "parts": [{"png_sha256": hashlib.sha256(data).hexdigest()}]})
    (s.tables / "regions" / "W1.json").write_text(json.dumps(region), encoding="utf-8")
    run_batch(tmp_path / "pairs", run, s.proto, s.rec, require_posted=True)

    assert build(run, tmp_path / "c2", s.tables, view)["taken_forward"] == 2
    summary = vr.go(s, FakeClient([vr.reread_of(new), vr.none(), vr.none(vr.OPUS)]))
    assert (summary.flags, summary.verified_before, summary.calls) == (2, 1, 3)
    ledger = Ledger(view / "ledger.sqlite")
    assert len(ledger.verifications()) == 2 and audit_evidence(view / "evidence", ledger) == []


@vr.needs_pdf
def test_a_folder_verify_has_worked_on_is_refused(tmp_path):
    s = vr.build(tmp_path)
    vr.go(s, FakeClient([vr.reread_of(vr.ONE), vr.none(), vr.none(vr.OPUS)]))
    with pytest.raises(ValueError, match="already run"):
        build(s.out, s.corpus, s.tables, tmp_path / "forward")
    assert not (tmp_path / "forward").exists()

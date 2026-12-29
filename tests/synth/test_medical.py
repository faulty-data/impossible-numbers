# tests/synth/test_medical.py
import html, json
from dataclasses import replace
import numpy as np, pytest
from table_check.checks.base import CheckType
from table_check.model import Cell, CellKey, Role, SumGroup, Table, TableNotes, table_from_dict, table_to_dict
from table_check.params import Params
from table_check.runner import run_table
from table_check.synth.generate import synth_from_dict, synth_to_dict, write_suite
from table_check.synth.medical import (FLAGGED_TODAY, LAYOUTS, PLANT_CHECKS, VARIANTS, generate_medical,
                                       make_medical, make_medical_planted)
from table_check.synth.paper import table_flags
from table_check.synth.render import render_html

SKIP = {"weighted_percentages": "weighted", "standardized_percentages": "weighted",
        "adjusted_p_values": "inference_other", "imputed_means_and_counts": "imputed",
        "mixed_percentages": "no_base", "km_percentages": "no_base",
        "ae_events_with_patient_percent": "no_base", "ae_total_row_unstated": "no_sum_evidence",
        "units_larger_than_group": "no_base",
        "denominators_per_row": "no_base", "cluster_randomized": "no_base"}
FORMERLY_FLAGGED = ("ae_events_with_patient_percent", "ae_total_row_unstated", "imputed_whole_counts",
                    "units_larger_than_group", "not_recorded_category")
ALL = VARIANTS + tuple(FLAGGED_TODAY)


def test_lists():
    assert len(VARIANTS) == 28 and len(set(VARIANTS)) == 28 and set(SKIP) < set(VARIANTS)
    assert VARIANTS[23:] == FORMERLY_FLAGGED and FLAGGED_TODAY == {}
    assert PLANT_CHECKS == (CheckType.COUNTS, CheckType.GRIM, CheckType.BINARY_SD, CheckType.TEST_STAT, CheckType.STARS)
    assert LAYOUTS == ("header_n", "n_row")


@pytest.mark.parametrize("variant", VARIANTS)
def test_honest_medical_variant_raises_nothing(variant):
    for seed in range(12):
        st = make_medical(np.random.default_rng([seed, VARIANTS.index(variant)]), variant, f"M-{seed}", LAYOUTS[seed % 2])
        t = st.table
        o = run_table(t, t, Params())
        why = (variant, seed, o.status, o.flags, o.held_flags, o.set_aside_flags, dict(o.skipped), o.problems)
        assert st.planted is None and st.variant == variant and st.layout == LAYOUTS[seed % 2], why
        assert not o.flags and not o.held_flags and not o.set_aside_flags and not o.problems, why
        if variant in SKIP: assert o.skipped[SKIP[variant]] > 0 and o.status in ("clean", "untestable", "skipped_unexplained"), why
        else: assert o.status == "clean" and o.tested > 0, why


@pytest.mark.parametrize("variant", FORMERLY_FLAGGED)
def test_formerly_flagged_variant_is_clean_or_skipped_on_the_seeds_that_flagged_it(variant):
    for seed in range(12):
        st = make_medical(np.random.default_rng([seed, 100 + FORMERLY_FLAGGED.index(variant)]), variant, f"F-{seed}", LAYOUTS[seed % 2])
        o = run_table(st.table, st.table, Params())
        why = (variant, seed, o.status, o.flags, dict(o.skipped), o.problems)
        assert st.planted is None and not table_flags(st.table, Params()) and not o.problems, why
        if variant in SKIP: assert o.skipped[SKIP[variant]] > 0 and o.status in ("untestable", "skipped_unexplained"), why
        else: assert o.status == "clean" and o.tested > 0, why


@pytest.mark.parametrize("check", PLANT_CHECKS)
def test_planted_medical_table_raises_exactly_its_flag(check):
    for seed in range(12):
        st = make_medical_planted(np.random.default_rng([seed, 200 + PLANT_CHECKS.index(check)]), check, f"P-{seed}", LAYOUTS[seed % 2])
        o = run_table(st.table, st.table, Params())
        why = (check, seed, o.status, o.flags, o.problems, st.planted)
        assert st.planted.check == check and len(st.planted.cells) == 1 and st.variant is None, why
        assert o.status == "flags" and len(o.flags) == 1 and o.flags[0].check == check, why
        assert set(o.flags[0].cells) & set(st.planted.cells), why
        assert st.table.get(*st.planted.cells[0]).raw in st.planted.description, why


def test_deterministic_and_round_trip(tmp_path):
    suite = generate_medical(seed=3, per_kind=1)
    assert len(suite) == len(ALL) + len(PLANT_CHECKS) == 33 and generate_medical(seed=3, per_kind=1) == suite
    assert len({s.table.table_id for s in suite}) == 33 and {s.layout for s in suite} == set(LAYOUTS)
    assert [s.variant for s in suite[:len(ALL)]] == list(ALL) and [s.planted.check for s in suite[len(ALL):]] == list(PLANT_CHECKS)
    for s in suite:
        assert s.page and synth_from_dict(synth_to_dict(s)) == s and table_from_dict(table_to_dict(s.table)) == s.table
        assert synth_from_dict(json.loads(json.dumps(synth_to_dict(s)))) == s
    write_suite(suite, tmp_path)
    d = json.loads((tmp_path / "truth" / f"{suite[-1].table.table_id}.json").read_text(encoding="utf-8"))
    assert synth_from_dict(d) == suite[-1] and d["page"]


def test_page_prints_every_cell_and_the_quote():
    for s in generate_medical(seed=4, per_kind=2):
        heads = [t for r, _, t in s.page if r == ""]
        assert heads and len({c for r, c, _ in s.page if r == ""}) == len(heads), s.table.table_id
        for c in s.table.cells:
            texts = [t for r, _, t in s.page if r == c.row_label]
            if c.row_label == "N" and s.layout == "header_n":
                texts = heads
            assert any(c.raw in t for t in texts), (s.table.table_id, c)
        page = html.unescape(render_html(s))
        assert s.table.notes.quote in page and f"Table {s.table.table_id}" in page, s.table.table_id
        assert all(part in page for _, _, t in s.page for part in t.split(" / ")), s.table.table_id
        low = render_html(s).lower()
        assert low.lstrip().startswith("<!doctype html") and "<script" not in low and "http" not in low and "<link" not in low


def test_header_layout_prints_group_sizes_in_the_heads():
    s = make_medical(np.random.default_rng([1, 0]), "baseline_two_arms", "M-1", "header_n")
    ns = [c for c in s.table.cells if c.role == Role.N]
    assert len(ns) == 2 and all(c.row_label == "N" and c.col_label.endswith(f"(n = {c.raw})") for c in ns)
    assert not any(r == "N" for r, _, _ in s.page)
    s = make_medical(np.random.default_rng([1, 0]), "baseline_two_arms", "M-1", "n_row")
    assert [t for r, _, t in s.page if r == "N"] == [c.raw for c in s.table.cells if c.role == Role.N]


def test_synth_command_writes_medical_truth_files(tmp_path):
    from table_check.__main__ import main
    assert main(["synth", str(tmp_path / "s"), "--seed", "7", "--n", "0", "--medical", "1", "--no-render"]) == 0
    assert len(list((tmp_path / "s" / "truth").glob("*.json"))) == 33


# Findings: honest medical tables, transcribed as the plan says, that today's checks flag. Each pins
# today's behaviour, worked by the planner's probes; a later change to a check changes these on purpose.
I = "Intervention (n = 124)"
COL = TableNotes(quote="Data are n (%). Percentages are of the participants in each group.", percent_base="column")


def _t(cells, notes, sums=(), kind="descriptive"):
    return Table("probe", "T1", kind, tuple(Cell(*c) for c in cells), notes, tuple(sums))


def _one(t):
    (f,) = table_flags(t, Params())
    return f


def test_finding_events_counted_beside_a_percentage_of_patients():
    quote = ("Number of events (percentage of patients with at least one event). Percentages are of "
             "the participants in each group.")
    cells = [("N", I, Role.N, "124"), ("Headache", I, Role.COUNT, "15"), ("Headache", I, Role.PERCENT, "(8.1)")]
    t = _t(cells, TableNotes(quote=quote))                       # percent_base unset under the new reading rule
    assert not table_flags(t, Params()) and run_table(t, t, Params()).skipped == {"no_base": 1}
    t = _t(cells, TableNotes(quote=quote, percent_base="column"))  # a reader who sets the base still raises it
    f = _one(t)
    assert f.check == CheckType.COUNTS and run_table(t, t, Params()).status == "flags"
    assert f.arithmetic == "15 out of at most 124 is at least 12.09%; printed 8.1% is at most 8.15% after rounding."


def test_finding_total_row_of_patients_with_any_event():
    rows = (("Headache", "15"), ("Nausea", "20"), ("Dizziness", "12"))
    def t(evidence):
        return _t([(r, I, Role.COUNT, v) for r, v in rows] + [("Total", I, Role.COUNT, "38")],
                  TableNotes(quote="Number of patients with each adverse event."),
                  [SumGroup(tuple(CellKey(r, I, Role.COUNT) for r, _ in rows), CellKey("Total", I, Role.COUNT), evidence, evidence)])
    assert not table_flags(t(False), Params()) and run_table(t(False), t(False), Params()).skipped == {"no_sum_evidence": 1}
    assert _one(t(True)).arithmetic == "the printed parts 15 + 20 + 12 = 47, more than the printed total 38."


def test_finding_imputed_counts_rounded_to_whole_numbers():
    notes = TableNotes(quote="Missing values were multiply imputed; counts are averaged over imputations and rounded. "
                       "Percentages are of the participants in each group.", percent_base="column", imputed=True)
    t = _t([("N", I, Role.N, "124"), ("Responder", I, Role.COUNT, "62"), ("Responder", I, Role.PERCENT, "(49.6)")], notes)
    o = run_table(t, t, Params())
    assert not table_flags(t, Params()) and o.status == "clean" and o.tested == 1   # read as rounded
    cats = (("Mild", "40"), ("Moderate", "41"), ("Severe", "42"))
    t = _t([(r, I, Role.COUNT, v) for r, v in cats] + [("Total", I, Role.COUNT, "124")], notes,
           [SumGroup(tuple(CellKey(r, I, Role.COUNT) for r, _ in cats), CellKey("Total", I, Role.COUNT), True, True)])
    assert not table_flags(t, Params()) and run_table(t, t, Params()).status == "clean"


def test_finding_unit_of_analysis_larger_than_the_group():
    # The reading rule leaves percent_base unset for these tables; with it set (a misreading) they are raised.
    col = "Patients (n = 40)"
    t = _t([("N", col, Role.N, "40"), ("Cataract progression", col, Role.COUNT, "12"),
            ("Cataract progression", col, Role.PERCENT, "(15.0)")],
           TableNotes(quote="Percentages are of the eyes in each group (two eyes per patient).", percent_base="column"))
    assert _one(t).arithmetic == "12 out of at most 40 is at least 30.00%; printed 15.0% is at most 15.05% after rounding."
    col = "Drug (n = 40)"
    t = _t([("N", col, Role.N, "40"), ("Hypoglycaemia", col, Role.COUNT, "30"), ("Hypoglycaemia", col, Role.PERCENT, "(18.8)")],
           TableNotes(quote="Percentages are of the 160 treatment periods (four per patient).", percent_base="column"))
    assert _one(t).arithmetic == "30 out of at most 40 is at least 75.00%; printed 18.8% is at most 18.85% after rounding."


def test_finding_missing_category_label_not_known_to_the_counts_check():
    cats = (("Never", 50), ("Former", 30), ("Current", 20))
    def table(missing):
        cells = [c for r, v in cats for c in ((r, I, Role.COUNT, str(v)), (r, I, Role.PERCENT, f"({v}.0)"))]
        cells += [(missing, I, Role.COUNT, "24"), ("Total", I, Role.COUNT, "124")]
        parts = tuple(CellKey(r, I, Role.COUNT) for r in ("Never", "Former", "Current", missing))
        return _t(cells, TableNotes(quote="Percentages are of the participants in each group with data.", percent_base="column"),
                  [SumGroup(parts, CellKey("Total", I, Role.COUNT), True, True)], kind="crosstab")
    for label in ("Missing", "Not recorded"):
        assert not table_flags(table(label), Params()) and run_table(table(label), table(label), Params()).status == "clean"
    flags = table_flags(table("Awaiting result"), Params())
    assert [f.arithmetic for f in flags] == [
        "50 out of at least 124 is at most 40.33%; printed 50.0% is at least 49.95% after rounding.",
        "30 out of at least 124 is at most 24.20%; printed 30.0% is at least 29.95% after rounding.",
        "20 out of at least 124 is at most 16.13%; printed 20.0% is at least 19.95% after rounding."]
    assert run_table(table("Awaiting result"), table("Awaiting result"), Params()).status == "incoherent"


def test_finding_mean_and_se_of_a_yes_no_row_read_as_mean_and_sd():
    row = "Female (1 = yes, 0 = no)"
    cells = [("N", I, Role.N, "124"), (row, I, Role.MEAN, "0.36"), (row, I, Role.SD, "(0.04)")]
    notes = TableNotes(quote="Values are mean (SE). Female is coded 1 = yes, 0 = no.", parens_hold="se",
                       binary_rows={row: "coded 1 = yes, 0 = no"})
    assert not table_flags(_t(cells, notes), Params())
    assert run_table(_t(cells, notes), _t(cells, notes), Params()).skipped["parens_not_sd"] == 1
    f = _one(_t(cells, replace(notes, quote="Values are mean (SD). Female is coded 1 = yes, 0 = no.", parens_hold=None)))
    assert f.check == CheckType.BINARY_SD and f.direction == "under"
    assert f.arithmetic == ("printed SD 0.04 is at most 0.045 after rounding; with a mean of 0.36, the SD of a variable "
                            "coded 0 or 1 is at least 0.47.")
    cells[2] = (row, I, Role.SE, "(0.04)")
    assert not table_flags(_t(cells, notes), Params())


def test_finding_proportion_printed_where_a_percentage_usually_is():
    t = _t([("N", I, Role.N, "124"), ("Female", I, Role.COUNT, "45"), ("Female", I, Role.PERCENT, "(0.36)")], COL)
    assert _one(t).arithmetic == "45 out of at most 124 is at least 36.29%; printed 0.36% is at most 0.365% after rounding."


def test_finding_a_p_value_with_a_footnote_letter_makes_the_table_incoherent():
    for raw, status in (("<0.001", "clean"), ("NS", "clean"), ("0.04*", "clean"), ("0.04a", "incoherent")):
        t = _t([("N", I, Role.N, "124"), ("Female", I, Role.COUNT, "60"), ("Female", I, Role.PERCENT, "(48.4)"),
                ("Female", "", Role.P, raw)], COL)
        assert run_table(t, t, Params()).status == status, raw


def test_paper_ids_are_those_the_transcribe_command_accepts_without_a_posted_protocol():
    suite = generate_medical(seed=5, per_kind=1)
    assert {s.table.paper_id for s in suite if s.planted is None} == {"synthetic-honest"}
    assert {s.table.paper_id for s in suite if s.planted is not None} == {"synthetic"}


def test_planted_text_lands_in_the_planted_cells_own_column():
    # Added after review: when both arms print the same mean in a row, the page text that
    # changes must be the planted arm's, not the first cell that prints the old text.
    from table_check.synth.medical import _swap
    found = 0
    for seed in range(600):
        st = make_medical(np.random.default_rng([seed, 77]), "change_from_baseline", f"S-{seed}", LAYOUTS[seed % 2])
        for row in st.table.notes.integer_rows:
            means = [c for c in st.table.cells if c.row_label == row and c.role == Role.MEAN]
            if len(means) == 2 and means[0].raw == means[1].raw:
                second = means[1]
                table, page = _swap(st.table, st.page, second.key, "9.99")
                changed = [(r, c) for (r, c, t), (_, _, t0) in zip(page, st.page) if t != t0]
                assert len(changed) == 1 and changed[0][0] == row, (seed, row, changed)
                assert changed[0][1].startswith(second.col_label), (seed, row, changed)
                assert table.get(*second.key).raw == "9.99"
                found += 1
    assert found >= 3


# Rulings of the maintainer after a reader test: the answer key follows the
# readers' instructions (K2, P1, H1, W1, C1, L1).
_MODEL_ROLES = {Role.COEF}
_DESCRIPTIVE_ROLES = {Role.MEAN, Role.SD, Role.MIN, Role.MAX}


def _kind_by_the_rule(st):
    """K1 from the truth cells' roles; a median prints no cell, so a row whose label says median counts too."""
    roles = {c.role for c in st.table.cells}
    if roles & _MODEL_ROLES:
        return "regression"
    if roles & _DESCRIPTIVE_ROLES or any("median" in r.lower() for r, _, _ in st.page if r):
        return "descriptive"
    return "crosstab"


def _each(variant, seeds=6):
    for seed in range(seeds):
        yield make_medical(np.random.default_rng([seed, 300 + ALL.index(variant)]), variant, f"K-{seed}",
                           LAYOUTS[seed % 2])


@pytest.mark.parametrize("variant", ALL)
def test_kind_in_the_key_follows_the_kind_rule(variant):
    for st in _each(variant):
        assert st.table.kind == _kind_by_the_rule(st), (variant, st.table.kind)
    for check in PLANT_CHECKS:
        st = make_medical_planted(np.random.default_rng([1, 400]), check, "KP", LAYOUTS[0])
        assert st.table.kind == _kind_by_the_rule(st), (check, st.table.kind)


def test_kind_rule_examples():
    kinds = {v: next(_each(v, 1)).table.kind for v in ALL}
    assert kinds["three_arms"] == "descriptive"            # mean (SD) and n (%) rows with a P value column
    assert kinds["adjusted_ratios"] == "regression"        # n (%) per group and Adjusted OR (95% CI)
    assert kinds["crossover"] == kinds["weighted_percentages"] == "crosstab"   # n (%) rows only
    assert kinds["nonparametric_p"] == "descriptive"       # a median (IQR) row, which gives no cell


def test_percent_base_in_the_key():
    unset = ("denominators_per_row", "cluster_randomized")
    column = ("ae_patients_and_events", "not_recorded_category")
    for v in unset:
        assert all(st.table.notes.percent_base is None for st in _each(v)), v
    for v in column:
        assert all(st.table.notes.percent_base == "column" for st in _each(v)), v


def test_parens_hold_in_the_key_where_the_page_says_what_the_parentheses_hold():
    for v in ("adjusted_p_values", "p_bounds", "small_trial_df_unstated"):
        for st in _each(v):
            assert "standard errors in parentheses" in st.table.notes.quote
            assert any(t.endswith("Estimate (SE)") for r, _, t in st.page if not r)
            assert st.table.notes.parens_hold == "se", v
    st = make_medical_planted(np.random.default_rng([2, 401]), CheckType.TEST_STAT, "HP", LAYOUTS[1])
    assert st.table.notes.parens_hold == "se"
    for v in ("adjusted_ratios", "adjusted_ratios_with_stars"):
        for st in _each(v):
            assert any(t == "Adjusted OR (95% CI)" for r, _, t in st.page if not r)
            assert st.table.notes.parens_hold == "ci", v
    for v in ALL:
        st = next(_each(v, 1))
        if v not in ("adjusted_p_values", "p_bounds", "small_trial_df_unstated", "adjusted_ratios",
                     "adjusted_ratios_with_stars"):
            assert st.table.notes.parens_hold is None, v


def test_kaplan_meier_percentages_are_weighted_and_means_with_intervals_carry_the_level():
    assert all(st.table.notes.weighted is True for st in _each("km_percentages"))
    for st in _each("se_and_ci_for_means"):
        assert "mean (95% CI)" in st.table.notes.quote and st.table.notes.ci_level == 0.95


def test_model_columns_carry_the_col_the_instructions_give():
    for v in ("adjusted_ratios", "adjusted_ratios_with_stars"):
        for st in _each(v):
            heads = [t for r, _, t in st.page if not r]
            assert heads[-2:] == ["Adjusted OR (95% CI)", "P value"], heads
            model = [c for c in st.table.cells if c.role in (Role.COEF, Role.CI_LOW, Role.CI_HIGH, Role.P)]
            assert model and {c.col_label for c in model} == {"Adjusted OR (95% CI)"}, v
            assert "" not in {c.col_label for c in st.table.cells}
    for v in ("adjusted_p_values", "p_bounds", "small_trial_df_unstated"):
        for st in _each(v):
            heads = [t for r, _, t in st.page if not r]
            assert heads[-2:] == ["Adjusted difference / Estimate (SE)", "Adjusted difference / P value"], heads
            model = [c for c in st.table.cells if c.role in (Role.COEF, Role.SE, Role.P)]
            assert {c.col_label for c in model} == {"Adjusted difference"}, v


@pytest.mark.parametrize("check", (CheckType.STARS, CheckType.TEST_STAT))
def test_planted_model_cell_is_found_on_the_page_under_its_col(check):
    for seed in range(8):
        st = make_medical_planted(np.random.default_rng([seed, 500]), check, f"L-{seed}", LAYOUTS[seed % 2])
        key = st.planted.cells[0]
        assert key.col in ("Adjusted OR (95% CI)", "Adjusted difference") and repr(key.col) in st.planted.description
        new = st.table.get(*key).raw
        spots = [c for r, c, t in st.page if r == key.row and new in t]
        want = "Adjusted OR (95% CI)" if check == CheckType.STARS else "Adjusted difference / P value"
        assert want in spots, (seed, spots)

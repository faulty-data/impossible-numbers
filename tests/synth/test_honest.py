# tests/synth/test_honest.py
import numpy as np, pytest
from tests.builders import STRICT
from table_check.params import Params
from table_check.runner import run_table
from table_check.synth.generate import LAYOUTS, synth_to_dict, synth_from_dict
from table_check.synth.honest import VARIANTS, make_honest, generate_honest
SKIP = {"odds_ratios_stated": "transformed_coef", "odds_ratios_unstated_nested": "scale_unstated", "odds_ratios_unstated_singles": "scale_unstated",
        "rate_ratios_in_header": "transformed_coef", "standardized_betas": "transformed_coef", "bootstrap_inference": "inference_other",
        "weighted_crosstab": "weighted", "binary_as_percent": "mean_outside_01", "imputed_means": "imputed", "panel_between_within": "panel_sd",
        "odds_ratios_with_intervals_method_unstated": "ci_method_unstated", "odds_ratios_with_z": "transformed_coef"}
def test_variant_count(): assert len(VARIANTS) == 27 and len(set(VARIANTS)) == 27 and set(SKIP) < set(VARIANTS)
@pytest.mark.parametrize("variant", VARIANTS)
def test_honest_variant_raises_nothing(variant):
    for seed in range(12):
        t = make_honest(np.random.default_rng([seed, VARIANTS.index(variant)]), variant, f"H-{seed}")
        o = run_table(t, t, Params())            # the loosened rules raise nothing on an honest table either
        why = (variant, seed, o.status, o.flags, o.held_flags, o.set_aside_flags, dict(o.skipped))
        assert not o.flags and not o.held_flags and not o.set_aside_flags, why
        assert o.status in ("clean", "untestable", "skipped_unexplained"), why
        o = run_table(t, t, STRICT)              # the skip reasons of the 1.2.1 rules
        why = (variant, seed, o.status, o.flags, o.held_flags, o.set_aside_flags, dict(o.skipped))
        assert not o.flags and not o.held_flags and not o.set_aside_flags, why
        if variant in SKIP: assert o.skipped[SKIP[variant]] > 0 and o.status in ("clean", "untestable", "skipped_unexplained"), why
        else: assert o.status == "clean" and o.tested > 0, why
def test_suite_of_honest_tables():
    suite = generate_honest(seed=5, per_variant=2)
    assert len(suite) == 54 and all(s.planted is None and s.variant in VARIANTS and s.layout in LAYOUTS for s in suite)
    assert len({s.table.table_id for s in suite}) == 54 and generate_honest(seed=5, per_variant=2) == suite
    assert synth_from_dict(synth_to_dict(suite[0])) == suite[0]

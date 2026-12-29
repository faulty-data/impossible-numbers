import numpy as np

from balance_check import screen_table
from balance_check.synth import EXPECTED, HONEST, PLANTED, make, measure


def test_every_kind_builds_a_screenable_table():
    rng = np.random.default_rng(1)
    for kind in HONEST + PLANTED:
        s = make(kind, rng)
        r = screen_table(s.table, s.design)
        assert r.status == "screened", kind
        assert r.k >= 1, kind


def test_small_seeded_measurement_is_inside_the_gate():
    # deterministic: 60 per set, fixed seed
    out = measure(60, seed=5, kinds=("plain", "linked", "stratified_named", "copied", "times_ten"))
    for kind in ("plain", "linked", "stratified_named"):
        assert out[kind]["hit"] <= 1, (kind, out[kind])
    assert out["copied"]["expected_kind"] >= 50
    assert out["times_ten"]["expected_kind"] >= 45
    assert set(EXPECTED) == set(PLANTED)

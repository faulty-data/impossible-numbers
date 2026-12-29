import re
from collections import Counter

import pytest

from claim_check.__main__ import main
from claim_check.calibrate import SEEDS, gates, measure
from claim_check.settings import load_settings
from claim_check.synth import ASSERTING, HOLDING, make_items

S = load_settings()


def test_generator_counts_styles_and_edges():
    items = make_items(41, 3000, 1000, 500)
    assert Counter(i.truth for i in items) == {"honest": 3000, "held": 1000, "planted": 500}
    assert len(ASSERTING) >= 15 and len(HOLDING) >= 15
    for truth in ("honest", "held", "planted"):
        assert len({i.style for i in items if i.truth == truth}) >= 15
    text = {t: "\n".join(i.sentence for i in items if i.truth == t) for t in ("honest", "held", "planted")}
    for edge in (r"\b1\.00\b", r"\b1\.01\b", r"\b0\.99\b", r"= 0?\.049\b", r"= 0?\.05\b"):
        assert re.search(edge, text["honest"]), edge
    for edge in (r"\b0\.99\b", r"\b1\.01\b", r"= 0?\.051\b", r"= 0?\.054\b"):
        assert re.search(edge, text["planted"]), edge
    assert any(i.tie for i in items)
    assert items == make_items(41, 3000, 1000, 500) != make_items(73, 3000, 1000, 500)


def test_seeds_are_the_plan_s():
    assert SEEDS == (41, 73, 99, 7, 123, 2026)


def test_measure_and_gates():
    m = measure(make_items(123, 3000, 200, 100), S)
    assert m["honest"] == 3000 and m["held"] == 200 and m["planted"] == 100
    assert m["honest_tested"] >= 2900         # an honest sentence that is never tested would pass for nothing
    assert m["held_stopped"] == 200
    assert all(ok for _, ok in gates(m))


@pytest.mark.parametrize("change,failed", [
    ({"honest_flagged": 41}, 0), ({"planted_caught": 94}, 1), ({"ties_flagged": 1}, 2),
])
def test_each_gate_can_fail(change, failed):
    m = {"honest": 3000, "honest_flagged": 0, "honest_tested": 3000, "held": 1000, "held_flagged": 0,
         "held_stopped": 1000, "planted": 100, "planted_caught": 100, "planted_outside_rule": 0, "ties": 9, "ties_flagged": 0} | change
    assert [i for i, (_, ok) in enumerate(gates(m)) if not ok] == [failed]


def test_command(capsys):
    assert main(["calibrate", "--honest", "60", "--held", "30", "--planted", "20"]) == 0
    out = capsys.readouterr().out
    assert out.count("seed ") == 6 and "total" in out and "PASS" in out and "FAIL" not in out
    assert main([]) == 2

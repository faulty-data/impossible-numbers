from text_check.synth import make_items
from text_check.calibrate import measure

def test_gate_on_seed_41():
    m = measure(make_items(41, 5000, 1000))
    assert m["honest_not_found"] == 0
    assert m["honest_flagged"] == 0
    assert m["planted_minor_flagged"] == 0
    assert m["planted_gross_caught"] == m["planted_gross"]
    assert m["planted_minor_found_inconsistent"] == m["planted_minor"]

def test_seeds_differ():
    assert make_items(41, 50, 10) != make_items(42, 50, 10)
    assert make_items(41, 50, 10) == make_items(41, 50, 10)


# Builder's own tests below.

from collections import Counter

from text_check.__main__ import main
from text_check.calibrate import KEYS, gate
from text_check.synth import FRAMES


def test_twenty_frames_and_counts():
    assert len(FRAMES) == 20
    items = make_items(5, 100, 40)
    assert Counter(i.truth for i in items) == {"honest": 100, "planted_gross": 20, "planted_minor": 20}


def test_measure_keys_and_gate():
    m = measure(make_items(8, 200, 100))
    assert tuple(m) == KEYS
    assert gate(m)


def test_calibrate_command(capsys):
    assert main(["calibrate", "--seed", "3", "--honest", "200", "--planted", "50"]) == 0
    out = capsys.readouterr().out
    assert "gate holds" in out and "planted_gross_caught" in out


def test_frames_carry_no_adjust_or_one_tailed_words():
    from text_check.jats import ONE_TAILED_WORDS
    from text_check.recompute import ADJUST_WORDS
    for f in FRAMES:
        low = f.template.lower()
        assert not any(w in low for w in ADJUST_WORDS + ONE_TAILED_WORDS)

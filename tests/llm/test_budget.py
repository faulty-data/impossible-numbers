# tests/llm/test_budget.py
import pytest
from table_check.llm.budget import (IMAGE_TOKENS_MAX, PROMPT_ALLOWANCE, Budget, BudgetStop, image_tokens,
                                    parse_dollars, prompt_bound, worst_case_nano)
def test_parse_dollars():
    assert parse_dollars("5") == 5_000_000_000 and parse_dollars("0.25") == 250_000_000
    assert parse_dollars("1.000000001") == 1_000_000_001
    for bad in ("0", "0.0", "-1", "+1", "abc", "1e3", "0.0000000001", "nan", "inf", "", " 1", "1."):
        with pytest.raises(ValueError):
            parse_dollars(bad)
def test_stop_before_a_call_that_could_pass_the_limit():
    b = Budget(limit_nano=1000)
    b.check_before(400, 600)
    with pytest.raises(BudgetStop):
        b.check_before(401, 600)
def test_pause_at_four_fifths():
    b = Budget(1000)
    assert not b.paused(799) and b.paused(800)
    assert not Budget(1000, past_pause=True).paused(1000)
def test_image_tokens():
    assert image_tokens(1240, 1754) == 45 * 63 == 2835
    assert image_tokens(28, 28) == 1 and image_tokens(29, 28) == 2
    assert image_tokens(8000, 8000) == IMAGE_TOKENS_MAX == 4784
def test_prompt_bound_counts_bytes():
    assert prompt_bound("ab", ["héllo"], [(1240, 1754)]) == 2 + 6 + 2835 + PROMPT_ALLOWANCE
    assert prompt_bound("", [], []) == PROMPT_ALLOWANCE == 1000
def test_worst_case():
    assert worst_case_nano("claude-haiku-5-5", 10_000, 8000) == 10_000 * 125 + 8000 * 500 == 5_250_000
    assert worst_case_nano("claude-haiku-5-5", 100_001, 8000) == 100_001 * 625 + 8000 * 2500 == 82_500_625
def test_parse_dollars_exact_at_any_length():
    whole = "9" * 30
    assert parse_dollars(whole + ".123456789") == int(whole) * 10**9 + 123_456_789
    assert parse_dollars(whole) == int(whole) * 10**9 and parse_dollars("0.5") == 500_000_000

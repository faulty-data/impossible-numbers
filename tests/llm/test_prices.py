# tests/llm/test_prices.py
import dataclasses, pytest
from table_check.llm.prices import (PRICES, PRICES_CHECKED, PRICES_SOURCE, Price, Usage, UnknownModel,
                                    cost_nano, price_for)
def fields(p): return tuple(getattr(p, f.name) for f in dataclasses.fields(Price))
def test_haiku_tiers():
    assert fields(price_for("claude-haiku-5-5", 100_000)) == (100, 500, 125, 200, 10)
    assert fields(price_for("claude-haiku-5-5", 100_001)) == (500, 2500, 625, 1000, 50)
def test_flat_prices():
    assert fields(price_for("claude-sonnet-5-5", 10**6)) == (2000, 10000, 2500, 4000, 100)
    assert fields(price_for("claude-opus-5-5", 1)) == (4000, 20000, 5000, 8000, 200)
    assert fields(price_for("claude-fable-5-2", 1)) == (8000, 40000, 10000, 16000, 200)
def test_cost_is_exact():
    u = Usage(input_tokens=2000, output_tokens=1000, cache_write_tokens=1500, cache_read_tokens=3000)
    assert u.prompt_tokens == 6500
    assert cost_nano("claude-haiku-5-5", u) == 2000 * 100 + 1000 * 500 + 1500 * 125 + 3000 * 10 == 917_500
def test_threshold_counts_cache_tokens():
    u = Usage(input_tokens=1, output_tokens=0, cache_write_tokens=0, cache_read_tokens=100_000)
    assert cost_nano("claude-haiku-5-5", u) == 1 * 500 + 100_000 * 50 == 5_000_500
def test_unknown_model():
    with pytest.raises(UnknownModel):
        price_for("claude-haiku-4-5", 1)
def test_source_and_no_floats():
    assert PRICES_CHECKED == "2026-12-13" and PRICES_SOURCE == "https://platform.claude.com/docs/en/about-claude/pricing"
    for tiers in PRICES.values():
        for limit, price in tiers:
            assert limit is None or type(limit) is int
            assert all(type(x) is int for x in fields(price))
def test_batch_cost_is_half_rounded_up(monkeypatch):
    u = Usage(input_tokens=2000, output_tokens=1000, cache_write_tokens=1500, cache_read_tokens=3000)
    assert cost_nano("claude-haiku-5-5", u, batch=True) == 917_500 // 2 and cost_nano("claude-haiku-5-5", u) == 917_500
    from table_check.llm import prices
    monkeypatch.setitem(prices.PRICES, "odd", ((None, Price(1, 1, 1, 1, 1)),))
    assert cost_nano("odd", Usage(3, 0, 0, 0), batch=True) == 2 and cost_nano("odd", Usage(3, 0, 0, 0)) == 3
def test_batch_worst_case_is_half_rounded_up():
    from table_check.llm.budget import worst_case_nano
    assert worst_case_nano("claude-haiku-5-5", 1000, 1000) == 625_000
    assert worst_case_nano("claude-haiku-5-5", 1000, 1000, batch=True) == 312_500

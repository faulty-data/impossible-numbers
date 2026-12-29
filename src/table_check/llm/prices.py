"""Model prices in integer nano-dollars per token, and the exact cost of a call.

No float ever holds money here: $1 per million tokens is 1,000 nano-dollars per token.
"""
from dataclasses import dataclass

PRICES_CHECKED = "2026-12-13"
PRICES_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"


@dataclass(frozen=True)
class Price:
    """Nano-dollars per token."""
    input: int
    output: int
    cache_write_5m: int
    cache_write_1h: int
    cache_read: int


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens


# model id -> tiers in order, each (max_prompt_tokens, price); None means no upper limit.
PRICES: dict[str, tuple[tuple[int | None, Price], ...]] = {
    "claude-haiku-5-5": ((100_000, Price(100, 500, 125, 200, 10)),
                         (None, Price(500, 2500, 625, 1000, 50))),
    "claude-sonnet-5-5": ((None, Price(2000, 10000, 2500, 4000, 100)),),
    "claude-opus-5-5": ((None, Price(4000, 20000, 5000, 8000, 200)),),
    "claude-fable-5-2": ((None, Price(8000, 40000, 10000, 16000, 200)),),
}


class UnknownModel(KeyError):
    pass


def price_for(model: str, prompt_tokens: int) -> Price:
    if model not in PRICES:
        raise UnknownModel(model)
    for limit, price in PRICES[model]:
        if limit is None or limit >= prompt_tokens:
            return price
    raise UnknownModel(model)  # unreachable while every model ends with a None tier


def half_up(nano: int) -> int:
    """Half of an amount of nano-dollars, rounded up: the batch rate."""
    return -(-nano // 2)


def cost_nano(model: str, usage: Usage, batch: bool = False) -> int:
    """Exact cost in nano-dollars. Every cache write is priced at the 5-minute rate.

    A batched call costs half of every token rate, rounded up to a whole nano-dollar."""
    p = price_for(model, usage.prompt_tokens)
    cost = (usage.input_tokens * p.input + usage.output_tokens * p.output
            + usage.cache_write_tokens * p.cache_write_5m + usage.cache_read_tokens * p.cache_read)
    return half_up(cost) if batch else cost


def format_dollars(nano: int) -> str:
    """Nano-dollars as dollars to 6 decimals, rounded up to the next micro-dollar."""
    micro = -(-nano // 1000)
    return f"${micro // 1_000_000}.{micro % 1_000_000:06d}"

"""A budget that stops before any model call that could pass it, and the worst case of a call.

Money is an int of nano-dollars; no float is used anywhere in this module.
"""
import re
from dataclasses import dataclass

from table_check.llm.prices import half_up, price_for

IMAGE_TOKENS_MAX = 4784
PROMPT_ALLOWANCE = 1000  # message framing and the structured-output instructions the API adds

_DOLLARS = re.compile(r"[0-9]+(\.[0-9]{1,9})?")


class BudgetStop(Exception):
    pass


def parse_dollars(text: str) -> int:
    """Dollars as written (digits, optional point and 1-9 decimals) to nano-dollars. Zero is refused."""
    if not isinstance(text, str) or _DOLLARS.fullmatch(text) is None:
        raise ValueError(f"not an amount of dollars: {text!r}")
    whole, _, fraction = text.partition(".")
    nano = int(whole) * 1_000_000_000 + int(fraction.ljust(9, "0"))
    if nano <= 0:
        raise ValueError("the budget must be more than zero")
    return nano


@dataclass(frozen=True)
class Budget:
    limit_nano: int
    past_pause: bool = False

    def check_before(self, spent_nano: int, worst_nano: int) -> None:
        if spent_nano + worst_nano > self.limit_nano:
            raise BudgetStop(f"a call could pass the budget: spent {spent_nano} + worst case {worst_nano}"
                             f" > limit {self.limit_nano} (nano-dollars)")

    def over_pause_line(self, committed_nano: int) -> bool:
        """True when committing this much (spent plus worst cases) would pass the 80% line, unless past it by choice."""
        return (not self.past_pause) and 5 * committed_nano > 4 * self.limit_nano

    def paused(self, spent_nano: int) -> bool:
        return (not self.past_pause) and 5 * spent_nano >= 4 * self.limit_nano


def image_tokens(width: int, height: int) -> int:
    return min(-(-width // 28) * -(-height // 28), IMAGE_TOKENS_MAX)


def prompt_bound(system: str, texts: list[str], image_sizes: list[tuple[int, int]]) -> int:
    """An upper bound on prompt tokens: a token is never shorter than one byte of text."""
    return (len(system.encode("utf-8")) + sum(len(t.encode("utf-8")) for t in texts)
            + sum(image_tokens(w, h) for w, h in image_sizes) + PROMPT_ALLOWANCE)


def worst_case_nano(model: str, prompt_tokens: int, max_tokens: int, batch: bool = False) -> int:
    """Every prompt token at the cache-write price (the dearest) plus a full-length reply.

    At the batch rate this is half, rounded up."""
    p = price_for(model, prompt_tokens)
    worst = prompt_tokens * p.cache_write_5m + max_tokens * p.output
    return half_up(worst) if batch else worst

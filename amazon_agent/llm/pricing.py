"""AI model prices in US dollars per million tokens.

Source: platform.claude.com/docs/en/about-claude/pricing and the model pages (checked 18 Nov 2026).
If Anthropic changes prices, update this table. A model with no price here is refused, so the
budget guard can never under-count.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_write_5m: float
    cache_read: float


PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_write_5m=5.00, cache_read=0.20),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_write_5m=2.50, cache_read=0.10),
    # Haiku 5.5 has two price levels: prompts up to 100,000 tokens, and longer prompts.
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_write_5m=0.125, cache_read=0.01),
}
LONG_PROMPT_PRICES: dict[str, tuple[int, Price]] = {
    "claude-haiku-5-5": (100_000, Price(input=0.50, output=2.50, cache_write_5m=0.625, cache_read=0.05)),
}


# Message Batches API: "All usage is charged at 50% of the standard API prices" (checked 19 Nov 2026,
# platform.claude.com/docs/en/build-with-claude/batch-processing). Stacks with prompt caching.
BATCH_DISCOUNT = 0.5


class UnknownModelPrice(Exception):
    pass


def price_for(model: str, prompt_tokens: int) -> Price:
    if model not in PRICES:
        raise UnknownModelPrice(
            f"No price for model {model!r} in amazon_agent/llm/pricing.py. Add it (from Anthropic's pricing page) before use."
        )
    if model in LONG_PROMPT_PRICES:
        threshold, long_price = LONG_PROMPT_PRICES[model]
        if prompt_tokens > threshold:
            return long_price
    return PRICES[model]


def estimate_prompt_tokens(*texts: str) -> int:
    """Deliberately high estimate: 1 token per 2 UTF-8 bytes (real English is ~4 chars/token,
    Japanese ~1 char = 3 bytes/token), plus overhead."""
    total_bytes = sum(len(t.encode("utf-8")) for t in texts if t)
    return math.ceil(total_bytes / 2) + 200


def worst_case_cost(model: str, prompt_tokens_est: int, max_tokens: int) -> float:
    """Highest possible cost of one call: every input token billed at the cache-write rate
    (the most expensive input rate) and the full max_tokens of output (thinking included)."""
    p = price_for(model, prompt_tokens_est)
    input_rate = max(p.input, p.cache_write_5m)
    return (prompt_tokens_est * input_rate + max_tokens * p.output) / 1_000_000


def actual_cost(model: str, usage: dict) -> float:
    inp = int(usage.get("input_tokens") or 0)
    out = int(usage.get("output_tokens") or 0)
    cw = int(usage.get("cache_creation_input_tokens") or 0)
    cr = int(usage.get("cache_read_input_tokens") or 0)
    p = price_for(model, inp + cw + cr)
    return (inp * p.input + out * p.output + cw * p.cache_write_5m + cr * p.cache_read) / 1_000_000

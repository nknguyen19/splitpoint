from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float  # the 5-minute cache: 1.25x input
    cache_write_1h: float  # the 1-hour cache: 2x input. Claude Code writes this kind.


# List prices as of Nov 2026.
PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(4.00, 20.00, cache_read=0.20, cache_write=5.00, cache_write_1h=8.00),
    "claude-sonnet-5-5": Price(2.00, 10.00, cache_read=0.10, cache_write=2.50, cache_write_1h=4.00),
    "scripted": Price(0.0, 0.0, cache_read=0.0, cache_write=0.0, cache_write_1h=0.0),
}


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    cache_write_1h_tokens: int = 0,
) -> float | None:
    """Cost of one call, or None for a model missing from the table.

    `cache_write_1h_tokens` is the part of `cache_write_tokens` written to the 1-hour cache.
    """
    price = PRICES.get(model)
    if price is None:
        return None
    return (
        input_tokens * price.input
        + output_tokens * price.output
        + cache_read_tokens * price.cache_read
        + (cache_write_tokens - cache_write_1h_tokens) * price.cache_write
        + cache_write_1h_tokens * price.cache_write_1h
    ) / 1_000_000

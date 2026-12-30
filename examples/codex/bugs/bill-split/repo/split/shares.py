from collections.abc import Mapping
from decimal import Decimal

from split.money import to_money


def split(total: Decimal, weights: Mapping[str, int | Decimal], currency: str) -> dict:
    """What each person pays of `total`, in proportion to the weights."""
    whole = sum(weights.values())
    return {name: to_money(total * w / whole, currency) for name, w in weights.items()}

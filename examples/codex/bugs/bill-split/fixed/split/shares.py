from collections.abc import Mapping
from decimal import Decimal
from fractions import Fraction

from split.money import to_money, unit


def split(total: Decimal, weights: Mapping[str, int | Decimal], currency: str) -> dict:
    """What each person pays of `total`, in proportion to the weights."""
    step = unit(currency)
    units = int(to_money(abs(total), currency) / step)
    whole = sum(Fraction(w) for w in weights.values())
    exact = {name: units * Fraction(w) / whole for name, w in weights.items()}
    paid = {name: int(share) for name, share in exact.items()}
    left = units - sum(paid.values())
    for name in sorted(exact, key=lambda name: paid[name] - exact[name])[:left]:
        paid[name] += 1
    sign = -1 if total < 0 else 1
    return {name: sign * n * step for name, n in paid.items()}

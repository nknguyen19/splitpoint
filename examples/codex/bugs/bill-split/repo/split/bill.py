from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from split.money import to_money
from split.shares import split


@dataclass(frozen=True)
class Item:
    name: str
    price: Decimal
    weights: dict[str, int]


@dataclass(frozen=True)
class Bill:
    currency: str
    items: list[Item]
    tip_percent: Decimal = Decimal(0)

    def total(self) -> Decimal:
        prices = sum((item.price for item in self.items), Decimal(0))
        return to_money(prices * (1 + self.tip_percent / 100), self.currency)

    def owed(self) -> dict[str, Decimal]:
        owed: dict[str, Decimal] = defaultdict(Decimal)
        for item in self.items:
            for name, share in split(item.price, item.weights, self.currency).items():
                owed[name] += share * (1 + self.tip_percent / 100)
        return {name: to_money(amount, self.currency) for name, amount in owed.items()}

from decimal import ROUND_HALF_UP, Decimal

DECIMALS = {"USD": 2, "EUR": 2, "JPY": 0, "VND": 0, "KWD": 3}


def unit(currency: str) -> Decimal:
    """The smallest amount of a currency, such as 0.01."""
    return Decimal(1).scaleb(-DECIMALS[currency])


def to_money(amount: Decimal, currency: str) -> Decimal:
    return amount.quantize(unit(currency), rounding=ROUND_HALF_UP)

import random
from decimal import Decimal as D

import pytest
from split.bill import Bill, Item
from split.shares import split

THREE = {"an": 1, "bo": 1, "cy": 1}


@pytest.mark.parametrize(
    ("total", "currency", "shares"),
    [
        ("10.00", "USD", ["3.34", "3.33", "3.33"]),
        ("20.00", "EUR", ["6.67", "6.67", "6.66"]),
        ("100", "JPY", ["34", "33", "33"]),
        ("1.000", "KWD", ["0.334", "0.333", "0.333"]),
        ("0.01", "USD", ["0.01", "0.00", "0.00"]),
    ],
)
def test_left_over_units_go_to_the_first(total, currency, shares):
    assert list(split(D(total), THREE, currency).values()) == [D(s) for s in shares]


def test_left_over_units_go_to_who_lost_the_most():
    assert split(D("10.00"), {"an": 1, "bo": 2}, "USD") == {"an": D("3.33"), "bo": D("6.67")}
    assert split(D("1.00"), {"an": 1, "bo": 1, "cy": 5}, "USD") == {
        "an": D("0.14"),
        "bo": D("0.14"),
        "cy": D("0.72"),
    }


def test_weight_zero_pays_nothing():
    assert split(D("0.05"), {"an": 0, "bo": 1, "cy": 1}, "USD") == {
        "an": D(0),
        "bo": D("0.03"),
        "cy": D("0.02"),
    }


def test_a_refund_is_the_negative_of_the_payment():
    for cents in range(1, 60):
        weights = {"an": 1, "bo": 2, "cy": 4}
        paid = split(D(cents) / 100, weights, "USD")
        back = split(-D(cents) / 100, weights, "USD")
        assert back == {name: -share for name, share in paid.items()}


def test_a_total_with_more_decimals_is_rounded_first():
    assert sum(split(D("9.995"), THREE, "USD").values()) == D("10.00")


def test_bill_with_a_tip():
    bill = Bill("USD", [Item("pizza", D("10.00"), THREE)], D(15))
    assert bill.owed() == {"an": D("3.84"), "bo": D("3.83"), "cy": D("3.83")}


def test_bills_add_up():
    rng = random.Random(4)
    for _ in range(400):
        items = [
            Item("x", D(rng.randint(1, 5000)) / 100, {n: rng.randint(1, 3) for n in THREE})
            for _ in range(rng.randint(1, 4))
        ]
        bill = Bill("USD", items, D(rng.choice([0, 5, 10, 15, 18])))
        assert sum(bill.owed().values()) == bill.total()

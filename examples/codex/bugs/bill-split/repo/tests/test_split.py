from decimal import Decimal as D

from split.bill import Bill, Item
from split.shares import split


def test_even_split():
    assert split(D("9.00"), {"an": 1, "bo": 1, "cy": 1}, "USD") == {
        "an": D("3.00"),
        "bo": D("3.00"),
        "cy": D("3.00"),
    }


def test_weights():
    assert split(D("9.00"), {"an": 1, "bo": 2}, "USD") == {"an": D("3.00"), "bo": D("6.00")}


def test_bill_with_a_tip():
    bill = Bill("USD", [Item("pizza", D("20.00"), {"an": 1, "bo": 1})], D(10))
    assert bill.total() == D("22.00")
    assert bill.owed() == {"an": D("11.00"), "bo": D("11.00")}

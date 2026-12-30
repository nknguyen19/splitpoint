# split

Splits bills between people. Amounts are `Decimal`.

1. Amounts are whole multiples of the currency's smallest unit: 2 decimals for USD and EUR, 0
   for JPY and VND, 3 for KWD. A total with more decimals is rounded half up first.
2. The shares add up to the total, always. For a `Bill`, `owed()` adds up to `total()`.
3. Shares are rounded down. The units left over go, one each, to the people who lost the most
   to that rounding. On a tie, the person listed first gets it.
4. A person with weight 0 pays nothing.
5. Splitting a refund (a negative total) gives exactly the negative of splitting the payment.
6. A tip is split in proportion to what each person owes for the items, by the same rules.

`split/money.py` rounds, `split/shares.py` splits one amount, `split/bill.py` adds up a bill.
Run the tests with `pytest`.

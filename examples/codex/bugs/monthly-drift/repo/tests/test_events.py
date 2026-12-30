from datetime import date
from itertools import islice

from events.reminders import next_reminder
from events.rules import Rule
from events.series import Series


def first(series, n):
    return list(islice(series.days(), n))


def test_weekly():
    series = Series(date(2025, 1, 6), Rule("weekly", interval=2))
    assert first(series, 3) == [date(2025, 1, 6), date(2025, 1, 20), date(2025, 2, 3)]


def test_monthly_on_the_15th():
    series = Series(date(2025, 1, 15), Rule("monthly"))
    assert first(series, 3) == [date(2025, 1, 15), date(2025, 2, 15), date(2025, 3, 15)]


def test_monthly_uses_the_last_day_of_a_short_month():
    series = Series(date(2025, 1, 31), Rule("monthly"))
    assert first(series, 2) == [date(2025, 1, 31), date(2025, 2, 28)]


def test_a_skipped_day_counts_toward_count():
    series = Series(date(2025, 1, 6), Rule("daily", count=3), skipped=frozenset({date(2025, 1, 7)}))
    assert list(series.days()) == [date(2025, 1, 6), date(2025, 1, 8)]


def test_next_reminder():
    series = Series(date(2025, 1, 15), Rule("monthly", until=date(2025, 3, 31)))
    assert next_reminder(series, date(2025, 1, 15)) == date(2025, 2, 15)
    assert next_reminder(series, date(2025, 3, 15)) is None

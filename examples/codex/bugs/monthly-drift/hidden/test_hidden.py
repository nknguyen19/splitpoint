from datetime import date
from itertools import islice

from events.reminders import next_reminder
from events.rules import Rule
from events.series import Series

MONTH_ENDS = [date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 31), date(2025, 4, 30)]


def first(series, n):
    return list(islice(series.days(), n))


def test_monthly_goes_back_to_the_31st():
    assert first(Series(date(2025, 1, 31), Rule("monthly")), 4) == MONTH_ENDS


def test_every_two_months():
    series = Series(date(2024, 12, 31), Rule("monthly", interval=2))
    assert first(series, 3) == [date(2024, 12, 31), date(2025, 2, 28), date(2025, 4, 30)]


def test_yearly_goes_back_to_29_february():
    days = first(Series(date(2024, 2, 29), Rule("yearly")), 5)
    assert days[1] == date(2025, 2, 28)
    assert days[4] == date(2028, 2, 29)


def test_a_skipped_short_month_does_not_move_later_days():
    series = Series(date(2025, 1, 31), Rule("monthly", count=4), frozenset({date(2025, 2, 28)}))
    assert list(series.days()) == [MONTH_ENDS[0], *MONTH_ENDS[2:]]


def test_until_is_still_the_last_day():
    series = Series(date(2025, 1, 31), Rule("monthly", until=date(2025, 3, 30)))
    assert list(series.days()) == MONTH_ENDS[:2]


def test_reminder_after_a_short_month():
    series = Series(date(2025, 1, 31), Rule("monthly"))
    assert next_reminder(series, date(2025, 2, 28)) == date(2025, 3, 31)


def test_reminder_passes_a_skipped_short_month():
    series = Series(date(2025, 1, 31), Rule("monthly"), frozenset({date(2025, 2, 28)}))
    assert next_reminder(series, date(2025, 1, 31)) == date(2025, 3, 31)


def test_reminder_stops_at_until():
    series = Series(date(2025, 1, 31), Rule("monthly", until=date(2025, 3, 30)))
    assert next_reminder(series, date(2025, 2, 28)) is None


def test_weekly_is_unchanged():
    series = Series(date(2025, 1, 6), Rule("weekly"))
    assert first(series, 3) == [date(2025, 1, 6), date(2025, 1, 13), date(2025, 1, 20)]
    assert next_reminder(series, date(2025, 1, 13)) == date(2025, 1, 20)

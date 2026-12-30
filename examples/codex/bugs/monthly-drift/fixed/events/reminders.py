from datetime import date

from events.series import Series


def next_reminder(series: Series, last_sent: date) -> date | None:
    """The first event day after `last_sent`, or None when the series is over."""
    return next((day for day in series.days() if day > last_sent), None)

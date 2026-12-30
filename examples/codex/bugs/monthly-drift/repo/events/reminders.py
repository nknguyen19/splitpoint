from datetime import date

from events.series import Series


def next_reminder(series: Series, last_sent: date) -> date | None:
    """The first event day after `last_sent`, or None when `until` has passed."""
    day = series.rule.step(last_sent)
    while day in series.skipped:
        day = series.rule.step(day)
    if series.rule.until is not None and day > series.rule.until:
        return None
    return day

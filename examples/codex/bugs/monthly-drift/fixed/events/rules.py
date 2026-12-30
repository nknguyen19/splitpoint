from dataclasses import dataclass
from datetime import date, timedelta

from events.dates import add_months

DAYS = {"daily": 1, "weekly": 7}
MONTHS = {"monthly": 1, "yearly": 12}


@dataclass(frozen=True)
class Rule:
    """Repeat every `interval` days, weeks, months or years.

    `count` limits how many days the rule makes; skipped days count too. `until` is the last
    day it may make.
    """

    freq: str
    interval: int = 1
    count: int | None = None
    until: date | None = None

    def nth(self, start: date, n: int) -> date:
        """Counted from the start: a short month must not change the days after it."""
        if self.freq in DAYS:
            return start + timedelta(days=DAYS[self.freq] * self.interval * n)
        return add_months(start, MONTHS[self.freq] * self.interval * n)

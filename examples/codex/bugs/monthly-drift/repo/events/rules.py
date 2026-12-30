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

    def step(self, day: date) -> date:
        if self.freq in DAYS:
            return day + timedelta(days=DAYS[self.freq] * self.interval)
        return add_months(day, MONTHS[self.freq] * self.interval)

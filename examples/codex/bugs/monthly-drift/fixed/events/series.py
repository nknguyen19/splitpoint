from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date

from events.rules import Rule


@dataclass(frozen=True)
class Series:
    start: date
    rule: Rule
    skipped: frozenset[date] = field(default_factory=frozenset)

    def days(self) -> Iterator[date]:
        """The days the event falls on, in order. Endless when the rule has no end."""
        day, made = self.start, 0
        while self.rule.count is None or made < self.rule.count:
            if self.rule.until is not None and day > self.rule.until:
                return
            if day not in self.skipped:
                yield day
            made += 1
            day = self.rule.nth(self.start, made)

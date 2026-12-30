import math
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class Booking:
    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        # Two times in one zone are compared and subtracted by the wall clock, so keep UTC.
        object.__setattr__(self, "start", self.start.astimezone(UTC))
        object.__setattr__(self, "end", self.end.astimezone(UTC))

    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60

    def clashes(self, other: "Booking") -> bool:
        return self.start < other.end and other.start < self.end

    def price(self, rate: int) -> int:
        return math.ceil(self.minutes() / 30) * rate

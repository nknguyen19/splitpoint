import math
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Booking:
    start: datetime
    end: datetime

    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60

    def clashes(self, other: "Booking") -> bool:
        return self.start < other.end and other.start < self.end

    def price(self, rate: int) -> int:
        return math.ceil(self.minutes() / 30) * rate

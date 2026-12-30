from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Entry:
    value: Any
    expires: float

    def fresh(self, now: float) -> bool:
        return now < self.expires

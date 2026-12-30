from dataclasses import dataclass


@dataclass(frozen=True)
class Change:
    start: int
    old: str
    new: str

    def inverse(self) -> "Change":
        return Change(self.start, self.new, self.old)

    def apply(self, text: str) -> str:
        return text[: self.start] + self.new + text[self.start + len(self.old) :]

    def move(self, position: int) -> int:
        """Where a mark goes when this change is made."""
        if position < self.start:
            return position
        if position >= self.start + len(self.old):
            return position + len(self.new) - len(self.old)
        return self.start

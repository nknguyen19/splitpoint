from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from editcore.changes import Change


@dataclass(frozen=True)
class Mark:
    position: int
    placed: int  # which set_mark call placed it


@dataclass(frozen=True)
class Made:
    change: Change
    before: dict[str, Mark]
    after: dict[str, Mark]


class Buffer:
    def __init__(self, text: str = ""):
        self.text = text
        self._marks: dict[str, Mark] = {}
        self._placed = 0
        self._undo: list[list[Made]] = []
        self._redo: list[list[Made]] = []
        self._open: list[Made] | None = None

    def set_mark(self, name: str, position: int) -> None:
        self._placed += 1
        self._marks[name] = Mark(position, self._placed)

    def mark(self, name: str) -> int:
        return self._marks[name].position

    def replace(self, start: int, end: int, text: str) -> None:
        with self.group():
            change = Change(start, self.text[start:end], text)
            before = self._marks
            self._make(change, {})
            self._open.append(Made(change, before, self._marks))

    def replace_all(self, old: str, new: str) -> int:
        count = 0
        with self.group():
            at = self.text.find(old)
            while at != -1:
                self.replace(at, at + len(old), new)
                count += 1
                at = self.text.find(old, at + len(new))
        return count

    @contextmanager
    def group(self) -> Iterator[None]:
        if self._open is not None:
            yield
            return
        self._open = []
        try:
            yield
        except BaseException:
            self._take_back(self._open)
            raise
        else:
            if self._open:
                self._undo.append(self._open)
                self._redo.clear()
        finally:
            self._open = None

    def undo(self) -> bool:
        if not self._undo:
            return False
        step = self._undo.pop()
        self._take_back(step)
        self._redo.append(step)
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        step = self._redo.pop()
        for made in step:
            self._make(made.change, made.after)
        self._undo.append(step)
        return True

    def _take_back(self, step: list[Made]) -> None:
        for made in reversed(step):
            self._make(made.change.inverse(), made.before)

    def _make(self, change: Change, known: dict[str, Mark]) -> None:
        """Marks in `known` go exactly there, unless they were placed again since."""
        self.text = change.apply(self.text)
        marks = {}
        for name, mark in self._marks.items():
            if name in known and known[name].placed == mark.placed:
                marks[name] = known[name]
            else:
                marks[name] = Mark(change.move(mark.position), mark.placed)
        self._marks = marks

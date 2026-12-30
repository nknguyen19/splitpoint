from collections.abc import Iterator
from contextlib import contextmanager

from editcore.changes import Change


class Buffer:
    def __init__(self, text: str = ""):
        self.text = text
        self._marks: dict[str, int] = {}
        self._undo: list[list[Change]] = []
        self._redo: list[list[Change]] = []
        self._open: list[Change] | None = None

    def set_mark(self, name: str, position: int) -> None:
        self._marks[name] = position

    def mark(self, name: str) -> int:
        return self._marks[name]

    def replace(self, start: int, end: int, text: str) -> None:
        with self.group():
            change = Change(start, self.text[start:end], text)
            self._make(change)
            self._open.append(change)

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
        finally:
            self._undo.append(self._open)
            self._redo.clear()
            self._open = None

    def undo(self) -> bool:
        if not self._undo:
            return False
        step = self._undo.pop()
        for change in step:
            self._make(change.inverse())
        self._redo.append(step)
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        step = self._redo.pop()
        for change in step:
            self._make(change)
        self._undo.append(step)
        return True

    def _make(self, change: Change) -> None:
        self.text = change.apply(self.text)
        self._marks = {name: change.move(p) for name, p in self._marks.items()}

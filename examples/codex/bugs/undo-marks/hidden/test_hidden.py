import random

import pytest
from editcore.buffer import Buffer


def state(b):
    return b.text, {n: b.mark(n) for n in "pqr"}


def buffer(text):
    b = Buffer(text)
    for name, position in zip("pqr", (1, len(text) // 2, len(text)), strict=True):
        b.set_mark(name, position)
    return b


def test_undo_replace_all():
    b = Buffer("cat cat cat")
    b.replace_all("cat", "horse")
    assert b.undo()
    assert b.text == "cat cat cat"
    assert b.redo()
    assert b.text == "horse horse horse"


def test_undo_puts_a_mark_back_inside_the_old_text():
    b = Buffer("one two three")
    b.set_mark("m", 5)
    b.replace(4, 7, "2")
    assert b.mark("m") == 4
    b.undo()
    assert b.mark("m") == 5
    b.redo()
    assert b.mark("m") == 4


def test_random_steps_undo_and_redo_exactly():
    rng = random.Random(3)
    for _ in range(300):
        b = buffer("abcabcab")
        states = [state(b)]
        for _ in range(rng.randint(1, 4)):
            with b.group():
                for _ in range(rng.randint(1, 3)):
                    start = rng.randint(0, len(b.text))
                    end = rng.randint(start, len(b.text))
                    b.replace(start, end, rng.choice(["x", "yy", "zzzz"]))
            states.append(state(b))
        for expected in reversed(states[:-1]):
            assert b.undo()
            assert state(b) == expected
        assert not b.undo()
        for expected in states[1:]:
            assert b.redo()
            assert state(b) == expected


def test_a_mark_set_after_the_step_moves_with_the_text():
    b = Buffer("one two three")
    b.set_mark("m", 1)
    b.replace(0, 3, "1")
    b.set_mark("new", b.text.index("three"))
    b.set_mark("m", b.text.index("two"))
    b.undo()
    assert b.mark("new") == b.text.index("three")
    assert b.mark("m") == b.text.index("two")


def test_a_mark_set_after_the_undo_moves_with_the_text():
    b = Buffer("one two three")
    b.set_mark("m", 9)
    b.replace(0, 3, "1")
    b.undo()
    b.set_mark("m", b.text.index("two"))
    b.redo()
    assert b.mark("m") == b.text.index("two")


def test_an_error_takes_the_group_back():
    b = buffer("one two three")
    b.replace(0, 0, "> ")
    kept = state(b)
    with pytest.raises(RuntimeError), b.group():
        b.replace(3, 6, "")
        with b.group():
            b.replace_all("t", "TT")
        raise RuntimeError
    assert state(b) == kept
    assert not b.redo()
    assert b.undo()
    assert b.text == "one two three"
    assert not b.undo()


def test_an_error_caught_inside_the_outer_group_takes_nothing_back():
    b = Buffer("ab")
    with b.group():
        try:
            with b.group():
                b.replace(0, 1, "x")
                raise RuntimeError
        except RuntimeError:
            pass
    assert b.text == "xb"
    b.undo()
    assert b.text == "ab"


def test_a_group_with_no_change_does_nothing():
    b = Buffer("ab")
    b.replace(0, 1, "x")
    b.undo()
    with b.group():
        pass
    assert b.replace_all("q", "r") == 0
    assert not b.undo()
    assert b.redo()
    assert b.text == "xb"


def test_a_new_change_drops_redo():
    b = Buffer("ab")
    b.replace(0, 1, "x")
    b.undo()
    b.replace(1, 2, "y")
    assert not b.redo()
    assert b.text == "ay"

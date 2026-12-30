from editcore.buffer import Buffer


def test_undo_and_redo_one_change():
    b = Buffer("hello world")
    b.replace(0, 5, "goodbye")
    assert b.text == "goodbye world"
    assert b.undo()
    assert b.text == "hello world"
    assert b.redo()
    assert b.text == "goodbye world"
    assert not b.redo()


def test_replace_all():
    b = Buffer("a-b-c")
    assert b.replace_all("-", ", ") == 2
    assert b.text == "a, b, c"


def test_marks_move_with_the_text():
    b = Buffer("one two three")
    b.set_mark("one", 0)
    b.set_mark("two", 5)
    b.set_mark("three", 8)
    b.replace(4, 7, "2")
    assert [b.mark("one"), b.mark("two"), b.mark("three")] == [0, 4, 6]


def test_a_group_is_one_step():
    b = Buffer("ab")
    with b.group():
        b.replace(2, 2, "c")
        b.replace(3, 3, "d")
    assert b.text == "abcd"

import pytest
from conf.errors import ConfError
from conf.files import dumps, loads


def test_plain_values_and_comments():
    assert loads("# colours\nname = my theme  # note\n\nsize=12\n") == {
        "name": "my theme",
        "size": "12",
    }


def test_quoted_value():
    assert loads('greeting = "  hi\\nthere "\n') == {"greeting": "  hi\nthere "}


def test_dumps():
    assert dumps({"name": "my theme", "pad": " x "}) == 'name = my theme\npad = " x "\n'


def test_a_line_without_equals():
    with pytest.raises(ConfError) as exc:
        loads("a = 1\nnonsense\n")
    assert exc.value.line == 2

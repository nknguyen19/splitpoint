import random

import pytest
from conf.errors import ConfError
from conf.files import dumps, loads


def test_hash_inside_quotes():
    assert loads('accent = "#ff0000"  # red\n') == {"accent": "#ff0000"}


def test_escaped_quote_before_a_hash():
    assert loads('a = "x\\" # y" # z') == {"a": 'x" # y'}


def test_escaped_backslash_before_n():
    assert loads('a = "C:\\\\new"') == {"a": "C:\\new"}


def test_a_plain_backslash_is_ordinary():
    assert loads("a = C:\\new\\table") == {"a": "C:\\new\\table"}


def test_windows_path_with_a_hash():
    settings = {"dir": "C:\\new\\table #1\\"}
    assert loads(dumps(settings)) == settings


def test_windows_line_ends():
    assert loads('a = 1\r\nb = "2"\r\n') == {"a": "1", "b": "2"}


@pytest.mark.parametrize(
    "bad", ['a = "x', 'a = "x" y', 'a = "x\\"', 'a = "x\\q"', "b c = 1", "= 1", 'a = "']
)
def test_errors_name_the_line(bad):
    with pytest.raises(ConfError) as exc:
        loads(f"ok = 1\n\n{bad}\nz = 2")
    assert exc.value.line == 3


def test_other_line_characters_do_not_end_a_line():
    assert loads("a = x\x0cy\nb = p\u2028q") == {"a": "x\x0cy", "b": "p\u2028q"}


def test_plain_when_it_can_be():
    assert dumps({"dir": "C:\\new", "eq": "a=b"}) == "dir = C:\\new\neq = a=b\n"


def test_any_text_comes_back():
    rng = random.Random(7)
    alphabet = 'ab \t\n\r"\\#=nt\x0b\x0c\x1c\x85\u2028\u00a0\u1ec7'
    for _ in range(4000):
        value = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 6)))
        settings = {"k": value, "after": "1"}
        assert loads(dumps(settings)) == settings, repr(value)

import pytest
from loadcache.cache import Cache


def test_a_value_is_loaded_once_and_kept():
    calls = []
    cache = Cache(lambda key: calls.append(key) or key.upper(), ttl_s=10)
    assert [cache.get("a"), cache.get("a")] == ["A", "A"]
    assert calls == ["a"]


def test_an_old_value_is_loaded_again():
    now = [0.0]
    values = iter([1, 2])
    cache = Cache(lambda key: next(values), ttl_s=10, clock=lambda: now[0])
    assert cache.get("a") == 1
    now[0] = 10.0
    assert cache.get("a") == 2


def test_invalidate_and_clear():
    values = iter([1, 2, 3])
    cache = Cache(lambda key: next(values), ttl_s=10)
    assert cache.get("a") == 1
    cache.invalidate("a")
    assert cache.get("a") == 2
    cache.clear()
    assert cache.get("a") == 3


def test_an_error_is_not_kept():
    answers = iter([ValueError("down"), 5])

    def load(key):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    cache = Cache(load, ttl_s=10)
    with pytest.raises(ValueError):
        cache.get("a")
    assert cache.get("a") == 5

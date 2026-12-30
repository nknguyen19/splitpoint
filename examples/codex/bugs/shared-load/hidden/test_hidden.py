import threading
import time
from concurrent.futures import Future

import pytest
from loadcache.cache import Cache

WAIT = 2


def start(fn, *args) -> Future:
    """Runs fn in a daemon thread, so a deadlock fails the test and doesn't hang pytest."""
    future: Future = Future()

    def work():
        try:
            future.set_result(fn(*args))
        except BaseException as exc:
            future.set_exception(exc)

    threading.Thread(target=work, daemon=True).start()
    return future


class Gate:
    """A loader whose calls wait until the test lets each one go."""

    def __init__(self):
        self.calls = []
        self.arrived = threading.Semaphore(0)

    def __call__(self, key):
        call = Future()
        self.calls.append(call)
        self.arrived.release()
        return call.result(timeout=WAIT * 3)

    def wait_for_call(self) -> Future:
        assert self.arrived.acquire(timeout=WAIT), "the loader was not called"
        return self.calls[-1]


def test_threads_share_one_load():
    gate = Gate()
    cache = Cache(gate, ttl_s=10)
    gets = [start(cache.get, "a") for _ in range(20)]
    call = gate.wait_for_call()
    time.sleep(0.2)
    call.set_result("A")
    assert [g.result(timeout=WAIT) for g in gets] == ["A"] * 20
    assert len(gate.calls) == 1


def test_a_slow_key_does_not_block_another():
    gate = Gate()
    cache = Cache(lambda key: gate(key) if key == "slow" else key, ttl_s=10)
    slow = start(cache.get, "slow")
    call = gate.wait_for_call()
    assert start(cache.get, "fast").result(timeout=WAIT) == "fast"
    call.set_result("done")
    assert slow.result(timeout=WAIT) == "done"


def test_every_waiting_thread_gets_the_error():
    gate = Gate()
    cache = Cache(gate, ttl_s=10)
    gets = [start(cache.get, "a") for _ in range(5)]
    call = gate.wait_for_call()
    time.sleep(0.2)
    call.set_exception(ValueError("down"))
    for g in gets:
        with pytest.raises(ValueError, match="down"):
            g.result(timeout=WAIT)
    assert len(gate.calls) == 1
    again = start(cache.get, "a")
    gate.wait_for_call().set_result("up")
    assert again.result(timeout=WAIT) == "up"


@pytest.mark.parametrize("drop", [lambda c: c.invalidate("a"), lambda c: c.clear()])
def test_a_load_from_before_is_not_shared_after(drop):
    gate = Gate()
    cache = Cache(lambda key: "new" if gate.calls else gate(key), ttl_s=10)
    start(cache.get, "a")
    old_call = gate.wait_for_call()
    drop(cache)
    new = start(cache.get, "a")
    time.sleep(0.2)
    old_call.set_result("old")
    # The README leaves open whether it waits for the old load, but not what it returns.
    assert new.result(timeout=WAIT) == "new"


@pytest.mark.parametrize("drop", [lambda c: c.invalidate("a"), lambda c: c.clear()])
def test_a_load_from_before_is_not_kept(drop):
    gate = Gate()
    cache = Cache(lambda key: "new" if gate.calls else gate(key), ttl_s=10)
    old = start(cache.get, "a")
    old_call = gate.wait_for_call()
    drop(cache)
    old_call.set_result("old")
    # The README leaves open what the earlier `get` returns: it may load again.
    assert old.result(timeout=WAIT) in ("old", "new")
    assert start(cache.get, "a").result(timeout=WAIT) == "new"


def test_a_loader_may_get_other_keys():
    cache = Cache(lambda key: 1 if key == 0 else cache.get(key - 1) + 1, ttl_s=10)
    assert start(cache.get, 5).result(timeout=WAIT) == 6


def test_time_counts_from_the_end_of_the_load():
    now = [0.0]
    calls = []

    def load(key):
        calls.append(key)
        now[0] += 5
        return key

    cache = Cache(load, ttl_s=10, clock=lambda: now[0])
    cache.get("a")
    now[0] = 14.0
    cache.get("a")
    assert len(calls) == 1

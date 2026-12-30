from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest
from roomplan.room import Clash, Room

BERLIN = ZoneInfo("Europe/Berlin")


def at(hour, minute=0):
    return datetime(2025, 5, 6, hour, minute, tzinfo=BERLIN)


def test_free_slots_around_a_booking():
    room = Room("Europe/Berlin", time(9), time(13))
    room.book(at(10), at(10, 30))
    assert room.free(date(2025, 5, 6), 60) == [at(9), at(10, 30), at(11, 30)]


def test_clash():
    room = Room("Europe/Berlin", time(9), time(13))
    room.book(at(9), at(10))
    room.book(at(10), at(11))
    with pytest.raises(Clash):
        room.book(at(10, 30), at(12))


def test_price():
    room = Room("Europe/Berlin", time(9), time(13))
    assert room.book(at(9), at(10, 10)).price(rate=5) == 15

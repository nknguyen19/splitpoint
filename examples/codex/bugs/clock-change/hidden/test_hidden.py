from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import pytest
from roomplan.room import Clash, Room

BERLIN = ZoneInfo("Europe/Berlin")
SPRING = date(2025, 3, 30)
AUTUMN = date(2025, 10, 26)


def at(day, hour, minute=0, fold=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=BERLIN, fold=fold)


def night():
    return Room("Europe/Berlin", time(0), time(6))


def shown(slots):
    return [s.isoformat()[11:16] + s.isoformat()[19:] for s in slots]


@pytest.mark.parametrize(("day", "halves"), [(SPRING, 10), (AUTUMN, 14), (date(2025, 5, 6), 12)])
def test_price_is_for_real_time(day, halves):
    assert night().book(at(day, 0), at(day, 6)).price(rate=1) == halves


def test_slots_when_clocks_go_forward():
    assert shown(night().free(SPRING, 60)) == [
        "00:00+01:00",
        "01:00+01:00",
        "03:00+02:00",
        "04:00+02:00",
        "05:00+02:00",
    ]


def test_slots_when_clocks_go_back():
    assert shown(night().free(AUTUMN, 60)) == [
        "00:00+02:00",
        "01:00+02:00",
        "02:00+02:00",
        "02:00+01:00",
        "03:00+01:00",
        "04:00+01:00",
        "05:00+01:00",
    ]


def test_a_long_slot_over_the_change():
    assert shown(night().free(SPRING, 150)) == ["00:00+01:00", "03:30+02:00"]


def test_the_two_hours_do_not_clash():
    room = night()
    room.book(at(AUTUMN, 2), at(AUTUMN, 2, 30))
    room.book(at(AUTUMN, 2, fold=1), at(AUTUMN, 2, 30, fold=1))
    with pytest.raises(Clash):
        room.book(at(AUTUMN, 2, 15, fold=1), at(AUTUMN, 3))
    assert shown(room.free(AUTUMN, 30))[4:6] == ["02:30+02:00", "02:30+01:00"]


def test_a_booking_from_the_first_hour_into_the_second():
    room = night()
    booking = room.book(at(AUTUMN, 2, 30), at(AUTUMN, 2, 30, fold=1))
    assert booking.price(rate=1) == 2
    with pytest.raises(Clash):
        room.book(at(AUTUMN, 2, 45), at(AUTUMN, 2, 50))


def test_an_end_before_the_start_is_refused():
    with pytest.raises(ValueError):
        night().book(at(AUTUMN, 2, 10, fold=1), at(AUTUMN, 2, 50))


def test_a_booking_in_another_zone():
    room = night()
    room.book(datetime(2025, 3, 30, 0, tzinfo=UTC), datetime(2025, 3, 30, 2, tzinfo=UTC))
    assert shown(room.free(SPRING, 60)) == ["00:00+01:00", "04:00+02:00", "05:00+02:00"]


def test_open_over_midnight():
    room = Room("Europe/Berlin", time(23), time(4))
    assert len(room.free(date(2025, 3, 29), 60)) == 4
    assert len(room.free(date(2025, 10, 25), 60)) == 6

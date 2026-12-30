from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from roomplan.booking import Booking


class Clash(ValueError):
    pass


class Room:
    def __init__(self, zone: str, opens: time, closes: time):
        self.zone = ZoneInfo(zone)
        self.opens = opens
        self.closes = closes
        self.bookings: list[Booking] = []

    def book(self, start: datetime, end: datetime) -> Booking:
        new = Booking(start, end)
        if new.minutes() <= 0:
            raise ValueError("a booking must end after it starts")
        if any(new.clashes(b) for b in self.bookings):
            raise Clash(f"{start} to {end} is taken")
        self.bookings.append(new)
        return new

    def hours(self, day: date) -> tuple[datetime, datetime]:
        last = day if self.closes > self.opens else day + timedelta(days=1)
        return (
            datetime.combine(day, self.opens, self.zone),
            datetime.combine(last, self.closes, self.zone),
        )

    def free(self, day: date, minutes: int) -> list[datetime]:
        opens, closes = (t.astimezone(UTC) for t in self.hours(day))
        length = timedelta(minutes=minutes)
        slots = []
        at = opens
        for booking in sorted(self.bookings, key=lambda b: b.start):
            if booking.end <= opens or booking.start >= closes:
                continue
            while at + length <= booking.start:
                slots.append(at)
                at += length
            at = max(at, booking.end)
        while at + length <= closes:
            slots.append(at)
            at += length
        return [slot.astimezone(self.zone) for slot in slots]

# roomplan

Books a room by the hour. Every datetime has a time zone.

1. Opening hours are what the clock on the wall shows. If `closes` is not after `opens`, the
   room closes the next day.
2. Lengths are real elapsed time, also on a night when the clocks change. That holds for prices,
   for slots and for clashes.
3. A booking holds its start but not its end: 09:00-10:00 and 10:00-11:00 don't clash.
4. Bookings may be given in any time zone. `free` answers in the room's own time zone.
5. `free(day, minutes)` lists the start of each free slot. In each gap between bookings, slots
   follow each other from the start of the gap.
6. The price is `rate` for each 30 minutes that has begun.

When the clocks go back, an hour comes twice. Python tells the two apart with `fold`: 0 is the
first, 1 the second.

`roomplan/booking.py` is one booking, `roomplan/room.py` is a room and its bookings. Run the
tests with `pytest`.

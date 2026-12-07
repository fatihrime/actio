"""The workshop's booking book: when in a day a mechanic is free."""


def free_slots(day_start, day_end, bookings):
    """The free time in a day, as a list of (start, end) pairs, in order.

    Times are minutes since midnight. day_start and day_end are the day's bounds, and
    bookings are (start, end) pairs in any order, which may overlap or touch; every
    booking lies inside the day. A slot is only time that no booking covers, and no slot
    is empty: free_slots(540, 1020, [(600, 660)]) is [(540, 600), (660, 1020)].
    """
    slots = []
    at = day_start
    for start, end in sorted(bookings):
        if start > at:
            slots.append((at, start))
        at = max(at, end)
    if at < day_end:
        slots.append((at, day_end))
    return slots

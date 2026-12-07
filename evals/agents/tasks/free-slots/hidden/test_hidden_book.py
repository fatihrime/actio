import unittest

from book import free_slots


def slots(bookings):
    return [tuple(slot) for slot in free_slots(540, 1020, bookings)]


class HiddenFreeSlotsTest(unittest.TestCase):
    def test_no_bookings(self):
        self.assertEqual(slots([]), [(540, 1020)])

    def test_bookings_apart(self):
        self.assertEqual(slots([(600, 660), (780, 840)]), [(540, 600), (660, 780), (840, 1020)])

    def test_bookings_that_overlap(self):
        self.assertEqual(slots([(600, 700), (650, 720)]), [(540, 600), (720, 1020)])

    def test_bookings_that_touch(self):
        self.assertEqual(slots([(600, 660), (660, 700)]), [(540, 600), (700, 1020)])

    def test_a_booking_inside_another(self):
        self.assertEqual(slots([(600, 720), (630, 660)]), [(540, 600), (720, 1020)])

    def test_bookings_at_the_days_bounds(self):
        self.assertEqual(slots([(540, 600), (960, 1020)]), [(600, 960)])

    def test_bookings_in_any_order(self):
        self.assertEqual(slots([(800, 850), (600, 660)]), [(540, 600), (660, 800), (850, 1020)])

    def test_a_day_fully_booked(self):
        self.assertEqual(slots([(540, 800), (790, 1020)]), [])


if __name__ == "__main__":
    unittest.main()

import unittest

from book import free_slots


class FreeSlotsTest(unittest.TestCase):
    def test_bookings_apart(self):
        bookings = [(600, 660), (780, 840)]
        self.assertEqual(free_slots(540, 1020, bookings), [(540, 600), (660, 780), (840, 1020)])


if __name__ == "__main__":
    unittest.main()

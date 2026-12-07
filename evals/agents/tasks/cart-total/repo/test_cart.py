import unittest

import cart


class TotalTest(unittest.TestCase):
    def test_one_of_each(self):
        items = [{"price": 1200, "quantity": 1}, {"price": 350, "quantity": 1}]
        self.assertEqual(cart.total(items), 1550)

    def test_two_of_one(self):
        self.assertEqual(cart.total([{"price": 1200, "quantity": 2}]), 2400)


if __name__ == "__main__":
    unittest.main()

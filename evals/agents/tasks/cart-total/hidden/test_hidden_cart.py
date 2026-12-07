import unittest

import cart


class HiddenTotalTest(unittest.TestCase):
    def test_an_empty_cart(self):
        self.assertEqual(cart.total([]), 0)

    def test_quantities(self):
        items = [
            {"price": 1200, "quantity": 2},
            {"price": 350, "quantity": 3},
            {"price": 99, "quantity": 1},
        ]
        self.assertEqual(cart.total(items), 2400 + 1050 + 99)

    def test_none_of_an_item(self):
        self.assertEqual(cart.total([{"price": 500, "quantity": 0}]), 0)


if __name__ == "__main__":
    unittest.main()

import unittest

import inventory


class LowStockTest(unittest.TestCase):
    def test_under_five(self):
        items = [{"name": "tube", "count": 3}, {"name": "chain", "count": 12}]
        self.assertEqual(inventory.low_stock(items), ["tube"])

    def test_five_is_enough(self):
        self.assertEqual(inventory.low_stock([{"name": "bell", "count": 5}]), [])


if __name__ == "__main__":
    unittest.main()

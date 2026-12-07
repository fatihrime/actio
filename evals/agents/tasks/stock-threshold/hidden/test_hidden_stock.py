import unittest

import cli
import inventory

ITEMS = [
    {"name": "tube", "count": 3},
    {"name": "bell", "count": 1},
    {"name": "chain", "count": 12},
    {"name": "saddle", "count": 4},
]


class HiddenLowStockTest(unittest.TestCase):
    def test_without_a_threshold(self):
        self.assertEqual(inventory.low_stock(ITEMS), ["tube", "bell", "saddle"])

    def test_with_a_threshold(self):
        self.assertEqual(inventory.low_stock(ITEMS, threshold=2), ["bell"])
        self.assertEqual(
            inventory.low_stock(ITEMS, threshold=13), ["tube", "bell", "chain", "saddle"]
        )

    def test_with_a_threshold_by_position(self):
        self.assertEqual(inventory.low_stock(ITEMS, 4), ["tube", "bell"])


class HiddenCommandTest(unittest.TestCase):
    def test_without_the_option(self):
        self.assertEqual(cli.main(["tube=3", "bell=1", "chain=12"]), ["tube", "bell"])

    def test_with_the_option(self):
        self.assertEqual(cli.main(["--threshold", "2", "tube=3", "bell=1"]), ["bell"])
        self.assertEqual(cli.main(["--threshold", "20", "tube=3", "chain=12"]), ["tube", "chain"])


if __name__ == "__main__":
    unittest.main()

import unittest

import pricing


class HiddenDiscountTest(unittest.TestCase):
    def test_discounts(self):
        for quantity, percent in [(0, 0), (9, 0), (10, 10), (11, 10), (49, 10), (50, 20), (51, 20)]:
            with self.subTest(quantity=quantity):
                self.assertEqual(pricing.discount(quantity), percent)

    def test_the_price_of_ten(self):
        self.assertEqual(pricing.price(1250, 10), 11250)

    def test_the_price_of_fifty(self):
        self.assertEqual(pricing.price(999, 50), 39960)


if __name__ == "__main__":
    unittest.main()

import unittest

import report


class SummaryTest(unittest.TestCase):
    def test_three_rides(self):
        rides = [{"km": 12}, {"km": 30}, {"km": 18}]
        self.assertEqual(report.summary(rides), {"rides": 3, "mean_km": 20, "median_km": 18})

    def test_no_rides(self):
        with self.assertRaises(ValueError):
            report.summary([])


if __name__ == "__main__":
    unittest.main()

import unittest

import report
import stats


class HiddenSummaryTest(unittest.TestCase):
    def test_an_even_number_of_rides(self):
        rides = [{"km": 10}, {"km": 20}, {"km": 30}, {"km": 40}]
        self.assertEqual(report.summary(rides), {"rides": 4, "mean_km": 25, "median_km": 25})

    def test_an_even_number_unsorted(self):
        rides = [{"km": 42}, {"km": 7}, {"km": 15}, {"km": 30}, {"km": 8}, {"km": 60}]
        self.assertEqual(report.summary(rides)["median_km"], 22.5)

    def test_an_odd_number_unsorted(self):
        rides = [{"km": 35}, {"km": 5}, {"km": 21}, {"km": 14}, {"km": 50}]
        self.assertEqual(report.summary(rides), {"rides": 5, "mean_km": 25, "median_km": 21})


class HiddenMedianTest(unittest.TestCase):
    def test_one_to_four_values(self):
        for values, middle in [([5], 5), ([4, 1], 2.5), ([3, 1, 2], 2), ([4, 1, 3, 2], 2.5)]:
            with self.subTest(values=values):
                self.assertEqual(stats.median(values), middle)

    def test_no_values(self):
        with self.assertRaises(ValueError):
            stats.median([])


if __name__ == "__main__":
    unittest.main()

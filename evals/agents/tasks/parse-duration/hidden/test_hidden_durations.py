import unittest

from durations import parse_duration


class HiddenParseDurationTest(unittest.TestCase):
    def test_durations(self):
        for text, seconds in [
            ("1h30m", 5400),
            ("45m", 2700),
            ("2h", 7200),
            ("1h5s", 3605),
            ("1h2m3s", 3723),
            ("90s", 90),
            ("0m", 0),
            ("12h0m7s", 43207),
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse_duration(text), seconds)

    def test_what_is_no_duration(self):
        for text in ["", "90", "5m1h", "1m2m", "3d", "-5m", "1h 30m", " 45m", "h", "1.5h", "1h30"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_duration(text)


if __name__ == "__main__":
    unittest.main()

import unittest

from text import slug


class HiddenSlugTest(unittest.TestCase):
    def test_the_docstrings_examples(self):
        for title, expected in [
            ("Gravel Bikes", "gravel-bikes"),
            ("  Tyres & Tubes!  ", "tyres-tubes"),
            ("Café Racer", "caf-racer"),
            ("29er Wheels", "29er-wheels"),
            ("???", "untitled"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(slug(title), expected)

    def test_a_run_of_spaces_and_marks_is_one_hyphen(self):
        self.assertEqual(slug("Brakes,  Pads -- and   Discs"), "brakes-pads-and-discs")

    def test_digits_are_kept(self):
        self.assertEqual(slug("700c Tyres 2026"), "700c-tyres-2026")

    def test_nothing_is_kept_around_it(self):
        self.assertEqual(slug("--Saddle Bags!!"), "saddle-bags")
        self.assertEqual(slug("(Bells)"), "bells")

    def test_nothing_left(self):
        self.assertEqual(slug(""), "untitled")
        self.assertEqual(slug("---"), "untitled")

    def test_a_slug_stays_as_it_is(self):
        self.assertEqual(slug("chain-tools"), "chain-tools")


if __name__ == "__main__":
    unittest.main()

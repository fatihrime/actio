import unittest

import rows


class SplitRowTest(unittest.TestCase):
    def test_plain_fields(self):
        self.assertEqual(rows.split_row("tube,28 inch,4"), ["tube", "28 inch", "4"])

    def test_read_rows(self):
        self.assertEqual(rows.read_rows("a,b\n\nc,d\n"), [["a", "b"], ["c", "d"]])


if __name__ == "__main__":
    unittest.main()

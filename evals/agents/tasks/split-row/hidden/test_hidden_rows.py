import unittest

import rows


class HiddenSplitRowTest(unittest.TestCase):
    def test_plain_fields_stay(self):
        self.assertEqual(rows.split_row("tube,28 inch,4"), ["tube", "28 inch", "4"])

    def test_a_comma_inside_quotes(self):
        self.assertEqual(
            rows.split_row('"Chain, 11-speed",chain,2'), ["Chain, 11-speed", "chain", "2"]
        )

    def test_a_quoted_field_last_and_in_the_middle(self):
        self.assertEqual(rows.split_row('a,"b, c",d'), ["a", "b, c", "d"])
        self.assertEqual(rows.split_row('a,"b, c"'), ["a", "b, c"])

    def test_quotes_without_a_comma_are_taken_off(self):
        self.assertEqual(rows.split_row('"saddle",1'), ["saddle", "1"])

    def test_empty_fields(self):
        self.assertEqual(rows.split_row("a,,c"), ["a", "", "c"])
        self.assertEqual(rows.split_row('a,"",c'), ["a", "", "c"])
        self.assertEqual(rows.split_row(""), [""])

    def test_read_rows_uses_it(self):
        self.assertEqual(
            rows.read_rows('"Chain, 11-speed",2\n\nbell,1\n'),
            [["Chain, 11-speed", "2"], ["bell", "1"]],
        )


if __name__ == "__main__":
    unittest.main()

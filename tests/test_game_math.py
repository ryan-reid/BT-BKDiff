import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from d2lib.game_math import diminishing_return, parse_param_pair


class TestDiminishingReturn(unittest.TestCase):
    def test_integer_division_order_matches_d2moo(self):
        # D2Common_11033 does 110*lvl/(lvl+6) as an integer division first, then
        # (cap-start)*that/100. The old single-division form gave 69 here.
        self.assertEqual(diminishing_return(10, 1, 100), 68)

    def test_level_20_values_unchanged(self):
        # Regression guard: the issue #89 golden values are computed at level 20.
        self.assertEqual(diminishing_return(20, 1, 100), 84)
        self.assertEqual(diminishing_return(20, 5, 60), 51)
        self.assertEqual(diminishing_return(20, 10, 60), 52)

    def test_capped_at_max(self):
        # The game caps the result at the max param (D2Common_11033 clamps).
        self.assertEqual(diminishing_return(99, 0, 50), 50)

    def test_near_start_at_level_one(self):
        self.assertEqual(diminishing_return(1, 10, 60), 17)


class TestParseParamPair(unittest.TestCase):
    def test_classic_pairs(self):
        self.assertEqual(parse_param_pair("12"), (1, 2))
        self.assertEqual(parse_param_pair("78"), (7, 8))

    def test_d2r_extended_pairs(self):
        self.assertEqual(parse_param_pair("91"), (9, 10))
        self.assertEqual(parse_param_pair("21"), (11, 12))


if __name__ == "__main__":
    unittest.main()

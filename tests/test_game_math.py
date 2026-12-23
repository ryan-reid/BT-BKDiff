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

    def test_negative_steps_truncate_toward_zero_like_c(self):
        # lvl 100: inner = 103; -7 * 103 / 100 = -7.21 -> C gives -7 (floor gave -8).
        self.assertEqual(diminishing_return(100, 0, -7), -7)

    def test_decreasing_curve_clamps_to_cap_like_the_game(self):
        # D2Common_11033 only clamps from above, so cap < start always yields cap.
        self.assertEqual(diminishing_return(1, 50, 10), 10)
        self.assertEqual(diminishing_return(30, 50, 10), 10)


class TestParseParamPair(unittest.TestCase):
    def test_classic_pairs(self):
        self.assertEqual(parse_param_pair("12"), (1, 2))
        self.assertEqual(parse_param_pair("78"), (7, 8))

    def test_d2r_extended_pairs(self):
        self.assertEqual(parse_param_pair("91"), (9, 10))
        self.assertEqual(parse_param_pair("21"), (11, 12))


if __name__ == "__main__":
    unittest.main()


class TestItemTypeSocketCap(unittest.TestCase):
    def test_zero_max_sockets_means_no_sockets(self):
        # D2MOO ITEMS_GetMaxSockets: the item type's MaxSocketsN caps sockets even at 0
        # (Retail rings/amulets have GemSockets 1 but MaxSockets 0).
        from d2lib.data.items import BaseLookupRecord, ItemTypeMetaRecord
        from d2lib.domain.items import _base_max_sockets

        ring = BaseLookupRecord(code="rin", name_key="rin", fallback_name="Ring", type_code="ring",
                                type2_code="", level=1, level_req=0, gem_sockets=1, source_table="misc",
                                inv_width=1, inv_height=1)
        types = {"ring": ItemTypeMetaRecord(code="ring", item_type_name="Ring", equiv1="", equiv2="",
                                            ui_category="", store_page="", runeword_cat1="", runeword_cat2="",
                                            max_sockets_1=0, max_sockets_2=0, max_sockets_3=0, magic="", rare="")}
        self.assertEqual(0, _base_max_sockets(ring, types))
        self.assertEqual(1, _base_max_sockets(ring, {}))

"""D2MOO item math unit tests and golden Retail parity checks against ``data/retail``."""

from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from d2lib.data.bases import load_bases_tables
from d2lib.data.items import load_items_tables
from d2lib.domain.bases import compare_bases
from d2lib.domain.items import compare_items
from d2lib.domain.properties import collapse_raw_properties
from d2lib.game_math import (
    calculate_rolled_armor_defense,
    calculate_rolled_requirement,
    calculate_rolled_weapon_damage,
    calculate_shield_block,
)
from d2lib.repository import D2Repository
from d2lib.services.resolver import PropertyResolverService

RETAIL_DIR = pathlib.Path(__file__).resolve().parent.parent / "data" / "retail"


class PureItemMathTests(unittest.TestCase):
    """Direct D2MOO formula unit tests requiring zero external files."""

    def test_armor_defense_with_ed_uses_maxac_plus_one_and_ethereal_before_ed(self):
        # Herald of Zakarum (pa9): minac=144, maxac=168, ac%=150..200
        self.assertEqual(
            (422, 507),
            calculate_rolled_armor_defense(144, 168, ed_min=150, ed_max=200),
        )
        # Non-ED armor (Harlequin Crest uap): minac=98, maxac=141
        self.assertEqual(
            (98, 141),
            calculate_rolled_armor_defense(98, 141),
        )
        # Ethereal (1.5x floored) happens BEFORE %ED, then flat +ac
        # Skullder's / generic example: maxac=100 -> 101 -> eth 151 -> +100% ED = 302 + 10 = 312
        self.assertEqual(
            (312, 312),
            calculate_rolled_armor_defense(80, 100, ed_min=100, ed_max=100, plus_ac_min=10, plus_ac_max=10, ethereal=True),
        )
        # Jewelry / zero base defense
        self.assertIsNone(calculate_rolled_armor_defense(0, 0))

    def test_weapon_damage_ethereal_before_ed_plus_flat_modifiers(self):
        # Shadow Killer (7cs): 36-42, eth, 170-220% ED -> eth base 54-63 -> 145-172 to 170-201
        self.assertEqual(
            ((145, 172), (170, 201)),
            calculate_rolled_weapon_damage(36, 42, ed_min=170, ed_max=220, ethereal=True),
        )
        # Lightsabre (7cr): 31-35, 150-200% ED, dmg-norm 10/30 -> 87-103 to 117-135
        self.assertEqual(
            ((87, 103), (117, 135)),
            calculate_rolled_weapon_damage(31, 35, ed_min=150, ed_max=200, flat_min_lo=10, flat_min_hi=10, flat_max_lo=30, flat_max_hi=30),
        )
        self.assertIsNone(calculate_rolled_weapon_damage(0, 0))

    def test_requirement_ethereal_minus_ten_and_ease_clamping(self):
        self.assertEqual((100, 100), calculate_rolled_requirement(110, ethereal=True))
        self.assertEqual((0, 0), calculate_rolled_requirement(232, ease_min=-100, ease_max=-100))
        # Game: 208 + trunc(208 * -60 / 100) = 208 - 124 = 84 (C truncation, not floor).
        self.assertEqual((84, 84), calculate_rolled_requirement(208, ease_min=-60, ease_max=-60))
        # Ease is taken from the base requirement; ethereal -10 is applied afterwards.
        self.assertEqual((125, 125), calculate_rolled_requirement(156, ease_min=-20, ease_max=-20))
        self.assertEqual((70, 70), calculate_rolled_requirement(100, ease_min=-20, ease_max=-20, ethereal=True))
        self.assertEqual((70, 80), calculate_rolled_requirement(100, ease_min=-20, ease_max=-10, ethereal=True))
        self.assertEqual((0, 0), calculate_rolled_requirement(5, ethereal=True))
        self.assertEqual((0, 0), calculate_rolled_requirement(0, ease_min=-20, ease_max=-20))

    def test_shield_block_uses_charstats_factor_and_caps_at_75(self):
        # Stormshield (uit): base=22, +25% bonus -> Sorc (20)=67, Ama (25)=72, Pal (30)=75 capped
        self.assertEqual(67, calculate_shield_block(22, 20, bonus_block=25))
        self.assertEqual(72, calculate_shield_block(22, 25, bonus_block=25))
        self.assertEqual(75, calculate_shield_block(22, 30, bonus_block=25))


class DisplayGroupFoldingTests(unittest.TestCase):
    """Display-group property collapsing vs history slot-preservation rules."""

    def test_equal_all_attributes_collapse_while_unequal_remain_separate(self):
        equal = collapse_raw_properties([
            ("allskills", "", "2", "2"),
            ("str", "", "2", "2"),
            ("dex", "", "2", "2"),
            ("vit", "", "2", "2"),
            ("enr", "", "2", "2"),
        ])
        self.assertEqual([("allskills", "", "2", "2"), ("all-stats", "", "2", "2")], equal)

        unequal = collapse_raw_properties([
            ("str", "", "15", "15"),
            ("vit", "", "20", "20"),
            ("dex", "", "15", "15"),
        ])
        self.assertEqual(3, len(unequal))
        self.assertNotIn("all-stats", [c for c, _, _, _ in unequal])

    def test_fixed_elemental_min_max_fold_while_variable_ranges_preserve_split(self):
        # Fixed fire/lightning/cold
        folded_fire = collapse_raw_properties([("fire-min", "", "8", "8"), ("fire-max", "", "12", "12")])
        self.assertEqual([("dmg-fire", "", "8", "12")], folded_fire)

        folded_ltng = collapse_raw_properties([("ltng-min", "", "1", "1"), ("ltng-max", "", "20", "20")])
        self.assertEqual([("dmg-ltng", "", "1", "20")], folded_ltng)

        folded_cold = collapse_raw_properties([
            ("cold-min", "", "4", "4"),
            ("cold-max", "", "8", "8"),
            ("cold-len", "", "75", "75"),
        ])
        self.assertEqual([("dmg-cold", "75", "4", "8")], folded_cold)

        # Variable max (Mindrend) stays split so roll range isn't lost
        variable_ltng = collapse_raw_properties([("ltng-min", "", "1", "1"), ("ltng-max", "", "12", "15")])
        self.assertEqual([("ltng-min", "", "1", "1"), ("ltng-max", "", "12", "15")], variable_ltng)

        # Variable Eye of Etlich cold stays split
        variable_cold = collapse_raw_properties([
            ("cold-min", "", "1", "2"),
            ("cold-max", "", "3", "5"),
            ("cold-len", "", "50", "250"),
        ])
        self.assertEqual(3, len(variable_cold))

    def test_preserve_slots_skips_display_group_folding_for_history(self):
        props = [("str", "", "2", "2"), ("dex", "", "2", "2"), ("vit", "", "2", "2"), ("enr", "", "2", "2")]
        preserved = collapse_raw_properties(props, preserve_slots=True)
        self.assertEqual(4, len(preserved))
        self.assertEqual(["str", "dex", "vit", "enr"], [c for c, _, _, _ in preserved])


@unittest.skipUnless(RETAIL_DIR.exists(), "data/retail fixture directory not present")
class RetailGoldenParityTests(unittest.TestCase):
    """Golden D2R Retail parity suite across bases, uniques, sets, and runewords."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = D2Repository(str(RETAIL_DIR), locale="enUS")
        cls.bases_rep = compare_bases(load_bases_tables(cls.repo))
        cls.base_members = {m.code: m for f in cls.bases_rep.families for m in f.members}

        cls.items_rep = compare_items(load_items_tables(cls.repo))
        cls.uniques = {e["quality_key"]: e for e in cls.items_rep.items_by_family["unique"]}
        cls.sets = {e["quality_key"]: e for e in cls.items_rep.items_by_family["set"]}
        cls.runewords = {e["fallback_name"]: e for e in cls.items_rep.runewords}
        cls.resolver = PropertyResolverService(cls.repo)
        cls.fx_texts = {
            k: cls.resolver.resolve_property(slot.code, slot.param, slot.min_val, slot.max_val)["resolved_text"]
            for k, slot in cls.items_rep.fx_specs
        }

    def _prop_texts(self, entry: dict) -> list[str]:
        return [
            self.fx_texts.get(row["new_fx_key"], "")
            for row in entry["comparison"]["property_rows"]
            if row.get("new_fx_key") and not row.get("partial_kind")
        ]

    def _rune_prop_texts(self, entry: dict) -> list[tuple[str, str]]:
        return [
            (row.get("new_slot_group", ""), self.fx_texts.get(row["new_fx_key"], ""))
            for row in entry["comparison"]["rune_property_rows"]
            if row.get("new_fx_key")
        ]

    def test_base_shields_compute_per_class_block(self):
        uit = self.base_members["uit"]
        self.assertEqual(
            {"ama": 47, "sor": 42, "nec": 42, "pal": 52, "bar": 47, "dru": 42, "ass": 47, "war": 47},
            uit.block_by_class,
        )
        # Class-restricted Auric Shield & Voodoo Head only show their allowed class
        self.assertEqual({"pal": 52}, self.base_members["pa9"].block_by_class)
        self.assertEqual({"nec": 30}, self.base_members["ne9"].block_by_class)
        # Non-shield weapon has empty block_by_class
        self.assertEqual({}, self.base_members["7cr"].block_by_class)

    def test_golden_uniques_rolled_stats_and_pr149_regression_locks(self):
        # Herald of Zakarum: pa9 shield (must NOT emit one_hand_damage for Smite)
        hoz = self.uniques["Herald of Zakarum"]
        self.assertEqual([422, 507], hoz["rolled_stats"]["defense"])
        self.assertEqual({"pal": [75, 75]}, hoz["rolled_stats"]["block_by_class"])
        self.assertNotIn("one_hand_damage", hoz["rolled_stats"])

        self.assertEqual([252, 252], self.uniques["Vampiregaze"]["rolled_stats"]["defense"])
        self.assertEqual([1295, 1450], self.uniques["Arkaine's Valor"]["rolled_stats"]["defense"])

        shako = self.uniques["Harlequin Crest"]
        self.assertEqual([98, 141], shako["rolled_stats"]["defense"])
        shako_props = self._prop_texts(shako)
        self.assertIn("+2 to all Attributes", shako_props)

        lightsabre = self.uniques["Lightsabre"]
        self.assertEqual({"min": [87, 103], "max": [117, 135]}, lightsabre["rolled_stats"]["one_hand_damage"])
        self.assertIn("5% Chance to cast level 14-20 Chain Lightning on attack", self._prop_texts(lightsabre))

        tomb = self.uniques["Tomb Reaver"]
        self.assertEqual({"min": [99, 125], "max": [450, 570]}, tomb["rolled_stats"]["two_hand_damage"])
        self.assertIn("Socketed (1-3)", self._prop_texts(tomb))

        sk = self.uniques["Shadowkiller"]
        self.assertTrue(sk["rolled_stats"].get("ethereal"))
        self.assertEqual({"min": [145, 172], "max": [170, 201]}, sk["rolled_stats"]["one_hand_damage"])
        self.assertEqual([100, 100], sk["rolled_stats"]["str_req"])
        self.assertEqual([100, 100], sk["rolled_stats"]["dex_req"])

        gf = self.uniques["The Grandfather"]
        self.assertEqual({"min": [62, 87], "max": [162, 227]}, gf["rolled_stats"]["one_hand_damage"])
        self.assertEqual({"min": [145, 203], "max": [287, 402]}, gf["rolled_stats"]["two_hand_damage"])
        self.assertIn("+20 to all Attributes", self._prop_texts(gf))

        tyrael = self.uniques["Tyrael's Might"]
        self.assertEqual([1322, 1502], tyrael["rolled_stats"]["defense"])
        self.assertEqual([0, 0], tyrael["rolled_stats"]["str_req"])

        storm = self.uniques["Stormshield"]
        self.assertEqual([133, 148], storm["rolled_stats"]["defense"])
        self.assertNotIn("one_hand_damage", storm["rolled_stats"])
        self.assertEqual([67, 67], storm["rolled_stats"]["block_by_class"]["sor"])
        self.assertEqual([72, 72], storm["rolled_stats"]["block_by_class"]["ama"])
        self.assertEqual([75, 75], storm["rolled_stats"]["block_by_class"]["pal"])

        ward = self.uniques["Spirit Ward"]
        self.assertNotIn("one_hand_damage", ward["rolled_stats"])
        self.assertEqual([64, 74], ward["rolled_stats"]["block_by_class"]["sor"])
        self.assertEqual([69, 75], ward["rolled_stats"]["block_by_class"]["ama"])
        self.assertEqual([74, 75], ward["rolled_stats"]["block_by_class"]["pal"])

        # Elemental folding & split preservation + dmg-elem cold length
        self.assertIn("Adds 4-8 cold damage · Cold Length: 3 seconds", self._prop_texts(self.uniques["Gravenspine"]))
        self.assertIn("Adds 8-12 fire damage", self._prop_texts(self.uniques["Bladebone"]))
        mindrend_props = self._prop_texts(self.uniques["Mindrend"])
        self.assertIn("+1 to Minimum Lightning Damage", mindrend_props)
        self.assertIn("+12-15 to Maximum Lightning Damage", mindrend_props)
        etlich_props = self._prop_texts(self.uniques["The Eye of Etlich"])
        self.assertIn("+1-2 to Minimum Cold Damage", etlich_props)
        self.assertIn("Cold Length: 2-10 seconds", etlich_props)
        self.assertTrue(any("Cold Length: 1.32 seconds" in p for p in self._prop_texts(self.uniques["Hellrack"])))

    def test_golden_sets_and_runewords(self):
        tal_armor = self.sets["Tal Rasha's Howling Wind"]
        self.assertEqual([833, 941], tal_armor["rolled_stats"]["defense"])
        # 208 + trunc(208 * -60 / 100) = 84 (D2MOO ApplyRatio truncates toward zero)
        self.assertEqual([84, 84], tal_armor["rolled_stats"]["str_req"])

        ik_maul = self.sets["Immortal King's Stone Crusher"]
        self.assertEqual({"min": [231, 231], "max": [318, 318]}, ik_maul["rolled_stats"]["two_hand_damage"])
        self.assertIn("Socketed (2)", self._prop_texts(ik_maul))

        trang_shield = self.sets["Trang-Oul's Wing"]
        self.assertEqual([175, 189], trang_shield["rolled_stats"]["defense"])
        self.assertEqual({"nec": [60, 60]}, trang_shield["rolled_stats"]["block_by_class"])
        self.assertNotIn("one_hand_damage", trang_shield["rolled_stats"])

        self.assertIn("Adds 1-20 lightning damage", self._prop_texts(self.sets["Vidala's Barb"]))

        phoenix_runes = self._rune_prop_texts(self.runewords["Phoenix"])
        self.assertIn(("weapon", "14% Mana stolen per hit"), phoenix_runes)
        self.assertIn(("shield", "+10% to Maximum Fire Resist"), phoenix_runes)

        lw_runes = self._rune_prop_texts(self.runewords["Last Wish"])
        itd_count = sum(1 for _, txt in lw_runes if txt == "Ignore Target's Defense")
        self.assertEqual(1, itd_count)

        # Famine uses dmg-elem with blank param -> resolves Cold Length via func17 min/max (50-200 frames = 2-8 seconds)
        famine_props = self._prop_texts(self.runewords["Famine"])
        self.assertTrue(any("Cold Length: 2-8 seconds" in p for p in famine_props))


if __name__ == "__main__":
    unittest.main()

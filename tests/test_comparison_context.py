import os
import sys
import unittest

SCRIPT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from d2lib.wiki.comparison import (
    item_comparison_context,
    comparison_summary_context,
    comparison_stat_rows,
    entries_match,
    property_occurrence_map,
    rune_property_occurrence_map,
    runeword_compare_rows,
    base_item_comparison_context,
    gem_rune_comparison_context,
)
from d2lib.wiki.item_helpers import (
    item_slug,
    item_identity,
    item_filter_group,
    item_filter_type,
    should_include_item,
    item_title,
    item_summary,
)
from d2lib.utils import item_category_to_group


class TestItemCategoryToGroup(unittest.TestCase):
    def test_crossbow_before_bow(self):
        # 'crossbow' contains 'bow' — must not be classified as Bows.
        self.assertEqual("Crossbows", item_category_to_group("Crossbow"))
        self.assertEqual("Bows", item_category_to_group("Bow"))

    def test_weapons(self):
        self.assertEqual("Axes", item_category_to_group("Axe"))
        self.assertEqual("Swords", item_category_to_group("Sword"))
        self.assertEqual("Maces", item_category_to_group("Mace"))
        self.assertEqual("Maces", item_category_to_group("War Hammer"))
        self.assertEqual("Maces", item_category_to_group("Club"))
        self.assertEqual("Staves", item_category_to_group("Staff"))
        self.assertEqual("Daggers", item_category_to_group("Dagger"))
        self.assertEqual("Daggers", item_category_to_group("Knife"))
        self.assertEqual("Wands", item_category_to_group("Wand"))
        self.assertEqual("Scepters", item_category_to_group("Scepter"))
        self.assertEqual("Javelins", item_category_to_group("Javelin"))
        self.assertEqual("Spears", item_category_to_group("Spear"))
        self.assertEqual("Polearms", item_category_to_group("Polearm"))
        self.assertEqual("Throwing", item_category_to_group("Throwing"))
        self.assertEqual("Axes", item_category_to_group("Throwing Axe"))   # 'axe' matched before 'throwing'
        self.assertEqual("Daggers", item_category_to_group("Throwing Knife"))  # 'knife' matched before 'throwing'

    def test_armor(self):
        self.assertEqual("Helms", item_category_to_group("Helm"))
        self.assertEqual("Helms", item_category_to_group("Circlet"))
        self.assertEqual("Chests", item_category_to_group("Body Armor"))
        self.assertEqual("Shields", item_category_to_group("Shield"))
        self.assertEqual("Gloves", item_category_to_group("Gloves"))
        self.assertEqual("Belts", item_category_to_group("Belt"))
        self.assertEqual("Boots", item_category_to_group("Boots"))

    def test_jewelry(self):
        self.assertEqual("Amulets", item_category_to_group("Amulet"))
        self.assertEqual("Rings", item_category_to_group("Ring"))
        self.assertEqual("Charms", item_category_to_group("Charm"))
        self.assertEqual("Jewels", item_category_to_group("Jewel"))

    def test_class_gear(self):
        self.assertEqual("Class Weapons", item_category_to_group("Amazon Bow"))
        self.assertEqual("Class Weapons", item_category_to_group("Assassin Claw"))
        self.assertEqual("Class Armors", item_category_to_group("Druid Pelt"))
        self.assertEqual("Class Armors", item_category_to_group("Necromancer Primal"))

    def test_unknown(self):
        self.assertEqual("Others", item_category_to_group(""))
        self.assertEqual("Others", item_category_to_group("Unknown Type"))


class TestEntriesMatch(unittest.TestCase):
    def _entry(self, base="Sword", type_="Weapon", lvl="20", props=None):
        return {
            "base_item": base,
            "item_type": type_,
            "lvl_req": lvl,
            "properties": props or [{"resolved_text": "+10 str"}],
        }

    def test_identical(self):
        e = self._entry()
        self.assertTrue(entries_match(e, e))

    def test_different_base(self):
        self.assertFalse(entries_match(self._entry(base="Sword"), self._entry(base="Axe")))

    def test_different_lvl(self):
        self.assertFalse(entries_match(self._entry(lvl="20"), self._entry(lvl="30")))

    def test_different_props(self):
        a = self._entry(props=[{"resolved_text": "+10 str"}])
        b = self._entry(props=[{"resolved_text": "+20 str"}])
        self.assertFalse(entries_match(a, b))


class TestPropertyOccurrenceMap(unittest.TestCase):
    def test_single_property(self):
        entry = {"properties": [{"code": "str", "param": "", "resolved_text": "+10 Strength"}]}
        result = property_occurrence_map(entry)
        self.assertEqual({("str", "", 1): "+10 Strength"}, result)

    def test_duplicate_property_codes(self):
        entry = {
            "properties": [
                {"code": "dmg", "param": "", "resolved_text": "+5 Damage"},
                {"code": "dmg", "param": "", "resolved_text": "+10 Damage"},
            ]
        }
        result = property_occurrence_map(entry)
        self.assertIn(("dmg", "", 1), result)
        self.assertIn(("dmg", "", 2), result)

    def test_partial_set_bonuses(self):
        entry = {
            "properties": [],
            "partial_set_properties": [
                {"count": 2, "properties": [{"code": "str", "param": "", "resolved_text": "+5 Strength"}]}
            ],
        }
        result = property_occurrence_map(entry)
        key = ("partial-2-str", "", 1)
        self.assertIn(key, result)
        self.assertIn("With 2 Items", result[key])

    def test_empty_entry(self):
        self.assertEqual({}, property_occurrence_map({}))


class TestItemComparisonContext(unittest.TestCase):
    def _entry(self, base="Sword", type_="Weapon", lvl="20", props=None):
        return {
            "base_item": base,
            "item_type": type_,
            "lvl_req": lvl,
            "properties": props or [],
        }

    def test_new_item_is_added(self):
        result = item_comparison_context(self._entry(), "unique", None)
        self.assertEqual("added", result["state"])

    def test_unchanged_item(self):
        e = self._entry(props=[{"code": "str", "param": "", "resolved_text": "+10 str"}])
        result = item_comparison_context(e, "unique", e)
        self.assertEqual("unchanged", result["state"])

    def test_modified_lvl(self):
        old = self._entry(lvl="20")
        new = self._entry(lvl="30")
        result = item_comparison_context(new, "unique", old)
        self.assertEqual("modified", result["state"])
        labels = [r["label"] for r in result["stat_rows"]]
        self.assertIn("Level Requirement", labels)

    def test_added_property(self):
        old = self._entry(props=[])
        new = self._entry(props=[{"code": "str", "param": "", "resolved_text": "+10 Strength"}])
        result = item_comparison_context(new, "unique", old)
        self.assertEqual("modified", result["state"])
        added_rows = [r for r in result["property_rows"] if r["status"] == "added"]
        self.assertEqual(1, len(added_rows))

    def test_runeword_family(self):
        entry = {
            "runes": ["El", "Eld"],
            "base_items": ["Swords"],
            "required_level": "11",
            "properties": [],
        }
        result = item_comparison_context(entry, "runeword", None)
        self.assertEqual("added", result["state"])

    def test_set_family_includes_set_row(self):
        entry = self._entry()
        entry["raw_row"] = {"set": "Vidala's Rig"}
        old = self._entry()
        old["raw_row"] = {"set": "Vidala's Rig"}
        result = item_comparison_context(entry, "set", old)
        labels = [r["label"] for r in result["stat_rows"]]
        self.assertIn("Set", labels)

    def test_rows_only_contains_non_same(self):
        old = self._entry(lvl="20")
        new = self._entry(lvl="30")
        result = item_comparison_context(new, "unique", old)
        self.assertTrue(all(r["status"] != "same" for r in result["rows"]))


class TestComparisonSummaryContext(unittest.TestCase):
    def test_uses_status_field(self):
        comparison = {
            "rows": [
                {"label": "Base Item", "old": "Sword", "new": "Axe", "status": "changed"},
                {"label": "Level Requirement", "old": "", "new": "20", "status": "added"},
                {"label": "Item Type", "old": "Weapon", "new": "", "status": "removed"},
                {"label": "Same Thing", "old": "x", "new": "x", "status": "same"},
            ]
        }
        result = comparison_summary_context(comparison)
        self.assertEqual(1, len(result["changed"]))
        self.assertEqual("Base Item", result["changed"][0]["label"])
        self.assertEqual(1, len(result["added"]))
        self.assertEqual(1, len(result["removed"]))
        self.assertTrue(result["has_changes"])

    def test_no_changes(self):
        comparison = {"rows": [{"label": "Base Item", "old": "Sword", "new": "Sword", "status": "same"}]}
        result = comparison_summary_context(comparison)
        self.assertFalse(result["has_changes"])

    def test_empty_rows(self):
        result = comparison_summary_context({})
        self.assertFalse(result["has_changes"])


class TestItemSlug(unittest.TestCase):
    def test_basic_slug(self):
        entry = {"display_name": "Arkaine's Valor", "base_item": "Balrog Skin"}
        used: dict = {}
        slug = item_slug(entry, "unique", "Arkaine's Valor", used)
        self.assertEqual("arkaines-valor", slug)  # apostrophe stripped, not doubled
        self.assertIn(slug, used)

    def test_dedup_same_title(self):
        entry_a = {"display_name": "Twin Item", "base_item": "First Base"}
        entry_b = {"display_name": "Twin Item", "base_item": "Second Base"}
        used: dict = {}
        slug_a = item_slug(entry_a, "unique", "Twin Item", used)
        slug_b = item_slug(entry_b, "unique", "Twin Item", used)
        self.assertNotEqual(slug_a, slug_b)
        self.assertIn("twin-item", slug_a)

    def test_numeric_suffix_after_disambiguation(self):
        entry_a = {"display_name": "Twin Item", "base_item": "Shared Base"}
        entry_b = {"display_name": "Twin Item", "base_item": "Shared Base"}
        entry_c = {"display_name": "Twin Item", "base_item": "Shared Base"}
        used: dict = {}
        slug_a = item_slug(entry_a, "unique", "Twin Item", used)
        slug_b = item_slug(entry_b, "unique", "Twin Item", used)
        slug_c = item_slug(entry_c, "unique", "Twin Item", used)
        slugs = {slug_a, slug_b, slug_c}
        self.assertEqual(3, len(slugs))

    def test_runeword_uses_first_base(self):
        entry = {"name": "Spirit", "base_items": ["Swords", "Shields"]}
        used: dict = {}
        slug = item_slug(entry, "runeword", "Spirit", used)
        self.assertIn("spirit", slug)


class TestItemIdentity(unittest.TestCase):
    def test_uses_id_when_present(self):
        entry = {"id": "runeword_spirit_sword", "display_name": "Spirit", "base_item": "", "item_type": "", "lvl_req": ""}
        identity = item_identity(entry, "runeword")
        self.assertIn("runeword_spirit_sword", identity)
        self.assertTrue(identity.startswith("runeword|"))

    def test_fallback_uses_display_name(self):
        entry = {"display_name": "My Item", "base_item": "Sword", "item_type": "Weapon", "lvl_req": "20"}
        identity = item_identity(entry, "unique")
        self.assertTrue(identity.startswith("unique|"))
        self.assertIn("my-item", identity)

    def test_same_entry_gives_same_identity(self):
        entry = {"id": "abc123"}
        self.assertEqual(item_identity(entry, "unique"), item_identity(entry, "unique"))

    def test_family_prefix(self):
        entry = {"id": "x"}
        self.assertTrue(item_identity(entry, "set").startswith("set|"))
        self.assertTrue(item_identity(entry, "unique").startswith("unique|"))


class TestShouldIncludeItem(unittest.TestCase):
    def test_include_normal_unique(self):
        entry = {"display_name": "Real Item", "base_item": "Sword", "item_type": "Weapon", "properties": [{"resolved_text": "+10 str"}]}
        self.assertTrue(should_include_item(entry, "unique"))

    def test_exclude_blank_charm(self):
        entry = {"display_name": "Blank Charm", "base_item": "Small Charm", "item_type": "Charm", "properties": []}
        self.assertFalse(should_include_item(entry, "unique"))

    def test_exclude_expansion_placeholder(self):
        entry = {"display_name": "Something", "base_item": "Expansion", "item_type": "Expansion", "properties": []}
        self.assertFalse(should_include_item(entry, "unique"))

    def test_include_item_with_properties_despite_expansion_base(self):
        entry = {"display_name": "Something", "base_item": "Expansion", "item_type": "Expansion", "properties": [{"resolved_text": "+5 str"}]}
        self.assertTrue(should_include_item(entry, "unique"))

    def test_runeword_excluded_if_no_content(self):
        entry = {"base_items": ["Expansion"], "runes": [], "properties": []}
        self.assertFalse(should_include_item(entry, "runeword"))

    def test_runeword_included_if_has_runes(self):
        entry = {"base_items": [], "runes": ["El"], "properties": []}
        self.assertTrue(should_include_item(entry, "runeword"))


class TestBaseItemComparisonContext(unittest.TestCase):
    def _item(self, level=10, level_req=5, str_req=20, dex_req=10, sockets=2,
               defense_min=10, defense_max=30, block=0, speed=0,
               damage_min=None, damage_max=None, two_handed_only=False,
               inherent_stats=None, auto_prefix_summary=None, quality_bonus_summary=None):
        return {
            "level": level, "level_req": level_req, "str_req": str_req, "dex_req": dex_req,
            "sockets": sockets, "defense_min": defense_min, "defense_max": defense_max,
            "block": block, "speed": speed,
            "damage_min": damage_min, "damage_max": damage_max,
            "two_hand_damage_min": None, "two_hand_damage_max": None,
            "two_handed_only": two_handed_only,
            "inherent_stats": inherent_stats or [],
            "auto_prefix_summary": auto_prefix_summary or [],
            "quality_bonus_summary": quality_bonus_summary or [],
        }

    def test_weapon_wsm_row_uses_raw_integer_and_armor_omits_it(self):
        old_wep = self._item(defense_min=None, defense_max=None, damage_min=10, damage_max=20, speed=-15)
        new_wep = self._item(defense_min=None, defense_max=None, damage_min=10, damage_max=20, speed=20)
        wep_rows = {r["label"]: r for r in base_item_comparison_context(new_wep, old_wep)["stat_rows"]}
        self.assertEqual("-15", wep_rows["WSM"]["old"])
        self.assertEqual("20", wep_rows["WSM"]["new"])
        self.assertEqual("changed", wep_rows["WSM"]["status"])

        armor_rows = {r["label"]: r for r in base_item_comparison_context(self._item(speed=0), None)["stat_rows"]}
        self.assertNotIn("WSM", armor_rows)
        shield_rows = {
            r["label"]: r
            for r in base_item_comparison_context(
                self._item(defense_min=10, defense_max=20, damage_min=4, damage_max=10, speed=0),
                None,
            )["stat_rows"]
        }
        self.assertNotIn("WSM", shield_rows)

    def test_added_when_no_old(self):
        result = base_item_comparison_context(self._item(), None)
        self.assertEqual("added", result["state"])

    def test_unchanged_when_identical(self):
        item = self._item()
        result = base_item_comparison_context(item, item)
        self.assertEqual("unchanged", result["state"])

    def test_modified_stat(self):
        old = self._item(level_req=5)
        new = self._item(level_req=10)
        result = base_item_comparison_context(new, old)
        self.assertEqual("modified", result["state"])
        changed = [r for r in result["stat_rows"] if r["status"] == "changed"]
        self.assertTrue(any(r["label"] == "Req Lvl" for r in changed))


class TestGemRuneComparisonContext(unittest.TestCase):
    def _item(self, level=10, level_req=5, cost=1000, socket_effects=None):
        return {"level": level, "level_req": level_req, "cost": cost, "socket_effects": socket_effects or {}}

    def test_added(self):
        result = gem_rune_comparison_context(self._item(), None)
        self.assertEqual("added", result["state"])

    def test_unchanged(self):
        item = self._item()
        result = gem_rune_comparison_context(item, item)
        self.assertEqual("unchanged", result["state"])

    def test_socket_effect_change(self):
        old = self._item(socket_effects={"Weapon": ["+5 Damage"]})
        new = self._item(socket_effects={"Weapon": ["+10 Damage"]})
        result = gem_rune_comparison_context(new, old)
        self.assertEqual("modified", result["state"])
        weapon_row = next(r for r in result["property_rows"] if r["label"] == "Weapon")
        self.assertEqual("changed", weapon_row["status"])

    def test_set_stat_rows_prefer_localized_set_name_over_raw_set_key(self):
        entry = {
            "base_item": "Heavy Boots",
            "item_type": "Boots",
            "lvl_req": "20",
            "set_name": "Sander's Folly",
            "raw_row": {"set": "McAuley's Folly"},
        }
        old_entry = {
            "base_item": "Heavy Boots",
            "item_type": "Boots",
            "lvl_req": "20",
            "raw_row": {"set": "Fallback Set"},
        }
        rows = dict((label, (old_v, new_v)) for label, old_v, new_v in comparison_stat_rows(entry, "set", old_entry))
        self.assertEqual(("Fallback Set", "Sander's Folly"), rows["Set"])


class TestStructuredCrossLocaleComparison(unittest.TestCase):
    def test_runeword_compare_rows_use_structured_signatures(self):
        old_entry = {
            "properties": [
                {
                    "code": "oskill",
                    "canonical_code": "oskill",
                    "param": "Clay Golem",
                    "parameter_key": "75",
                    "min_val": "30",
                    "max_val": "30",
                    "resolved_text": "+30 Clay Golem",
                },
                {
                    "code": "str",
                    "canonical_code": "str",
                    "param": "",
                    "parameter_key": "",
                    "min_val": "10",
                    "max_val": "10",
                    "resolved_text": "+10 Strength",
                },
            ],
            "rune_properties": [
                {
                    "rune": "움",
                    "properties": [
                        {
                            "code": "res-all",
                            "canonical_code": "res-all",
                            "param": "",
                            "parameter_key": "",
                            "min_val": "15",
                            "max_val": "15",
                            "resolved_text": "All Resistances +15",
                        }
                    ],
                }
            ],
        }
        new_entry = {
            "properties": [
                {
                    "code": "oskill",
                    "canonical_code": "oskill",
                    "param": "Clay Golem",
                    "parameter_key": "75",
                    "min_val": "30",
                    "max_val": "30",
                    "resolved_text": "+30 점토 골렘",
                },
                {
                    "code": "str",
                    "canonical_code": "str",
                    "param": "",
                    "parameter_key": "",
                    "min_val": "15",
                    "max_val": "20",
                    "resolved_text": "힘 +15-20",
                },
            ],
            "rune_properties": [
                {
                    "rune": "움",
                    "properties": [
                        {
                            "code": "res-all",
                            "canonical_code": "res-all",
                            "param": "",
                            "parameter_key": "",
                            "min_val": "15",
                            "max_val": "15",
                            "resolved_text": "모든 저항 +15",
                        }
                    ],
                }
            ],
        }

        rows = runeword_compare_rows(new_entry, old_entry)
        self.assertEqual(["same", "changed", "separator", "same"], [row["status"] for row in rows])

    def test_stat_row_item_type_uses_item_type_code(self):
        from d2lib.wiki.comparison import comparison_stat_row_entries

        old_entry = {
            "base_item": "전쟁 건틀릿",
            "item_type": "Gloves",
            "item_type_code": "glov",
            "lvl_req": "30",
            "raw_row": {"item": "xhg"},
        }
        new_entry = {
            "base_item": "오우거 건틀릿",
            "item_type": "장갑",
            "item_type_code": "glov",
            "lvl_req": "30",
            "raw_row": {"item": "uhg"},
        }
        rows = {row["key"]: row for row in comparison_stat_row_entries(new_entry, "set", old_entry)}
        self.assertEqual("changed", rows["base_item"]["status"])
        self.assertEqual("same", rows["item_type"]["status"])

        helm_entry = dict(new_entry, item_type="투구", item_type_code="helm", raw_row={"item": "uhm"})
        helm_rows = {row["key"]: row for row in comparison_stat_row_entries(helm_entry, "set", old_entry)}
        self.assertEqual("changed", helm_rows["item_type"]["status"])

    def test_set_bonus_comparison_separators_keep_first_slots_and_align_fcode(self):
        from d2lib.services.resolver import PropertyResolverService
        from d2lib.wiki.comparison import set_bonus_comparison

        class DummyRepo:
            def __init__(self, tables, strings):
                self.tables = tables
                self.strings = {k.lower(): v for k, v in strings.items()}

            def get_excel_table(self, name):
                return list(self.tables.get(name, []))

            def get_string(self, key):
                return self.strings.get(str(key).lower(), str(key))

        tables = {
            "properties": [
                {"code": "att%", "func1": "1", "stat1": "item_tohit_percent"},
                {"code": "mag%", "func1": "1", "stat1": "item_magicbonus"},
                {"code": "res-all", "func1": "3", "stat1": "fireresist", "stat2": "coldresist", "stat3": "lightresist", "stat4": "poisonresist"},
                {"code": "allskills", "func1": "1", "stat1": "item_allskills"},
                {"code": "swing3", "func1": "1", "stat1": "item_fasterattackrate"},
                {"code": "hp", "func1": "1", "stat1": "maxhp"},
                {"code": "gold%", "func1": "1", "stat1": "item_goldbonus"},
                {"code": "stam", "func1": "1", "stat1": "maxstamina"},
            ],
            "itemstatcost": [
                {"Stat": "item_tohit_percent", "descfunc": "2", "descval": "1", "descstrpos": "ModStr1e"},
                {"Stat": "item_magicbonus", "descfunc": "2", "descval": "1", "descstrpos": "ModStr2f"},
                {"Stat": "fireresist", "dgrp": "1", "dgrpfunc": "1", "dgrpval": "2", "dgrpstrpos": "strModAllResistances"},
                {"Stat": "coldresist", "dgrp": "1", "dgrpfunc": "1", "dgrpval": "2", "dgrpstrpos": "strModAllResistances"},
                {"Stat": "lightresist", "dgrp": "1", "dgrpfunc": "1", "dgrpval": "2", "dgrpstrpos": "strModAllResistances"},
                {"Stat": "poisonresist", "dgrp": "1", "dgrpfunc": "1", "dgrpval": "2", "dgrpstrpos": "strModAllResistances"},
                {"Stat": "item_allskills", "descfunc": "1", "descval": "1", "descstrpos": "ModStr3k"},
                {"Stat": "item_fasterattackrate", "descfunc": "4", "descval": "1", "descstrpos": "ModStr4m"},
                {"Stat": "maxhp", "descfunc": "1", "descval": "1", "descstrpos": "ModStr1c"},
                {"Stat": "item_goldbonus", "descfunc": "2", "descval": "1", "descstrpos": "ModStr1w"},
                {"Stat": "maxstamina", "descfunc": "1", "descval": "1", "descstrpos": "ModStr5a"},
            ],
        }
        strings = {
            "ModStr1e": "Bonus to Attack Rating",
            "ModStr2f": "Better Chance of Getting Magic Items",
            "strModAllResistances": "All Resistances",
            "ModStr3k": "to All Skills",
            "ModStr4m": "Increased Attack Speed",
            "ModStr1c": "to Life",
            "ModStr1w": "Extra Gold from Monsters",
            "ModStr5a": "Maximum Stamina",
        }
        resolver = PropertyResolverService(DummyRepo(tables, strings), property_groups=[])
        rt_row = {
            "PCode2a": "att%", "PMin2a": "150", "PMax2a": "150",
            "PCode3a": "mag%", "PMin3a": "50", "PMax3a": "50",
            "FCode1": "res-all", "FMin1": "50", "FMax1": "50",
            "FCode2": "stam", "FMin2": "100", "FMax2": "100",
            "FCode3": "gold%", "FMin3": "100", "FMax3": "100",
            "FCode4": "swing3", "FMin4": "30", "FMax4": "30",
            "FCode5": "hp", "FMin5": "100", "FMax5": "100",
            "FCode6": "allskills", "FMin6": "1", "FMax6": "1",
        }
        bk_row = {
            "PCode2a": "att%", "PMin2a": "150", "PMax2a": "150",
            "PCode3a": "mag%", "PMin3a": "100", "PMax3a": "100",
            "FCode1": "res-all", "FMin1": "50", "FMax1": "50",
            "FCode2": "gold%", "FMin2": "100", "FMax2": "100",
            "FCode3": "swing3", "FMin3": "30", "FMax3": "30",
            "FCode4": "hp", "FMin4": "100", "FMax4": "100",
            "FCode5": "allskills", "FMin5": "3", "FMax5": "3",
        }
        rows = set_bonus_comparison("Test Set", bk_row, rt_row, resolver, resolver)
        self.assertTrue(all(not (r["old"] or r["new"]) for r in rows if r["is_separator"]))
        data_rows = [r for r in rows if not r["is_separator"]]
        by_new = {r["new"]: r for r in data_rows if r["new"]}
        self.assertEqual("same", by_new["150% Bonus to Attack Rating"]["status"])
        self.assertEqual("changed", by_new["100% Better Chance of Getting Magic Items"]["status"])
        self.assertEqual("same", by_new["All Resistances +50"]["status"])
        self.assertEqual("same", by_new["100% Extra Gold from Monsters"]["status"])
        self.assertEqual("same", by_new["+30% Increased Attack Speed"]["status"])
        self.assertEqual("same", by_new["+100 to Life"]["status"])
        self.assertEqual("changed", by_new["+3 to All Skills"]["status"])
        self.assertEqual("+1 to All Skills", by_new["+3 to All Skills"]["old"])
        removed = [r for r in data_rows if r["status"] == "removed"]
        self.assertEqual(["+100 Maximum Stamina"], [r["old"] for r in removed])

    def test_runeword_star_name_and_duplicate_unique_disambiguation(self):
        from d2lib.wiki.item_helpers import assign_disambiguated_identities, index_items_by_identity

        bk_mosaic = {"id": "Runeword173", "name": "Mosaic", "raw_row": {"Name": "Runeword173", "*Rune Name": "Mosaic"}}
        bt_hustle_w = {"id": "Runeword173", "name": "Hustle", "raw_row": {"Name": "Runeword173", "*Rune Name": "Hustle (weapon)"}}
        bt_mosaic = {"id": "Runeword174", "name": "Mosaic", "raw_row": {"Name": "Runeword174", "*Rune Name": "Mosaic"}}
        self.assertEqual(item_identity(bk_mosaic, "runeword"), item_identity(bt_mosaic, "runeword"))
        self.assertNotEqual(item_identity(bk_mosaic, "runeword"), item_identity(bt_hustle_w, "runeword"))

        new_uniques = [
            {"id": "Azurewrath", "raw_row": {"index": "Azurewrath", "code": "crs"}},
            {"id": "Azurewrath", "raw_row": {"index": "Azurewrath", "code": "7cr"}},
            {"id": "Rainbow Facet", "raw_row": {"index": "Rainbow Facet", "code": "jew", "prop1": "dmg-ltng", "prop4": "death-skill"}},
            {"id": "Rainbow Facet", "raw_row": {"index": "Rainbow Facet", "code": "jew", "prop1": "dmg-cold", "prop4": "levelup-skill"}},
            {"id": "Shaftstop", "raw_row": {"index": "Shaftstop", "code": "uhn"}},
        ]
        old_uniques = [
            {"id": "Azurewrath", "raw_row": {"index": "Azurewrath", "code": "crs"}},
            {"id": "Azurewrath", "raw_row": {"index": "Azurewrath", "code": "7cr"}},
            {"id": "Rainbow Facet", "raw_row": {"index": "Rainbow Facet", "code": "jew", "prop1": "dmg-ltng", "prop4": "death-skill"}},
            {"id": "Rainbow Facet", "raw_row": {"index": "Rainbow Facet", "code": "jew", "prop1": "dmg-cold", "prop4": "levelup-skill"}},
            {"id": "Shaftstop", "raw_row": {"index": "Shaftstop", "code": "xhn"}},
        ]
        assign_disambiguated_identities(new_uniques, old_uniques, "unique")
        old_idx = index_items_by_identity(old_uniques, "unique")
        self.assertEqual(5, len(old_idx))
        for item in new_uniques:
            self.assertIn(item_identity(item, "unique"), old_idx)
        self.assertEqual("unique|shaftstop", item_identity(new_uniques[-1], "unique"))
        used = {}
        s1 = item_slug(new_uniques[2], "unique", "Rainbow Facet", used)
        s2 = item_slug(new_uniques[3], "unique", "Rainbow Facet", used)
        self.assertNotEqual(s1, s2)
        self.assertIn("cold-levelup", s2)

    def test_aura_randclassskill_rune_diffs_and_no_mark_on_same_highlight(self):
        from d2lib.services.resolver import PropertyResolverService
        from d2lib.wiki.renderers import highlight_comparison

        class SkillRepo:
            def __init__(self, tables, strings):
                self.tables = tables
                self.strings = {k.lower(): v for k, v in strings.items()}

            def get_excel_table(self, name):
                return list(self.tables.get(name, []))

            def get_string(self, key):
                return self.strings.get(str(key).lower(), str(key))

        base_tables = {
            "properties": [
                {"code": "aura", "func1": "22", "stat1": "item_aura"},
                {"code": "randclassskill2", "func1": "36", "stat1": "item_addclassskills", "val1": "2"},
            ],
            "itemstatcost": [
                {"Stat": "item_aura", "descfunc": "16", "descstrpos": "ModStrAura"},
            ],
            "skilldesc": [],
            "charstats": [],
        }
        strings = {
            "ModStrAura": "Level %d %s Aura When Equipped",
            "chronicleRandomClassSkillLevel": "+%d to a Random Class' Skill Levels",
        }
        bt_res = PropertyResolverService(SkillRepo({**base_tables, "skills": [{"skill": "Magic Conviction", "*Id": "376"}]}, strings), property_groups=[])
        bk_res = PropertyResolverService(SkillRepo({**base_tables, "skills": [{"skill": "Magic Conviction", "*Id": "431"}]}, strings), property_groups=[])

        old_u = {
            "base_item": "Staff", "item_type": "Staves", "lvl_req": "60",
            "properties": [
                bt_res.resolve_property("aura", "376", "3", "5"),
                bt_res.resolve_property("randclassskill2", "2", "0", "6"),
            ],
        }
        new_u = {
            "base_item": "Staff", "item_type": "Staves", "lvl_req": "60",
            "properties": [
                bk_res.resolve_property("aura", "431", "3", "5"),
                bk_res.resolve_property("randclassskill2", "", "0", "7"),
            ],
        }
        self.assertTrue(entries_match(new_u, old_u))
        self.assertEqual("unchanged", item_comparison_context(new_u, "unique", old_u)["state"])

        rw_old = {
            "runes": ["Pul", "Vex"], "base_items": ["Helms"], "required_level": "55",
            "properties": [],
            "rune_properties": [{"rune": "Pul", "properties": [{"code": "ac%", "canonical_code": "ac%", "param": "", "min_val": "30", "max_val": "30", "resolved_text": "+30% Enhanced Defense"}]}],
        }
        rw_new = {
            "runes": ["Pul", "Vex"], "base_items": ["Helms"], "required_level": "55",
            "properties": [],
            "rune_properties": [{"rune": "Pul", "properties": [{"code": "ac%", "canonical_code": "ac%", "param": "", "min_val": "50", "max_val": "50", "resolved_text": "+50% Enhanced Defense"}]}],
        }
        self.assertFalse(entries_match(rw_new, rw_old))
        self.assertEqual("modified", item_comparison_context(rw_new, "runeword", rw_old)["state"])
        self.assertEqual("Body Armor", str(highlight_comparison("Body Armor", "Armor", "new", "same")))


if __name__ == "__main__":
    unittest.main()

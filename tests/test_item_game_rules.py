"""Item and affix text checked against items the game made (BKDiablo, D2R 3.4.95032).

The values come from issues #209-#213: items made offline by cube recipes, then
read from the save and photographed. Each test names the D2MOO rule the code
follows.
"""
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from d2lib.columns import leading_values
from d2lib.repository import D2Repository
from d2lib.services.items import ItemAnalyzerService
from d2lib.services.references import ReferenceAnalyzerService
from d2lib.services.resolver import PropertyResolverService


class TestLeadingColumns(unittest.TestCase):
    def test_columns_after_the_first_empty_one_are_ignored(self):
        row = {"itype1": "", "itype2": "ring", "itype3": "amul"}
        self.assertEqual(((), ("ring", "amul")), leading_values(row, "itype{i}", 3))
        row = {"itype1": "weap", "itype2": "ring", "itype3": "", "itype4": "circ"}
        self.assertEqual((("weap", "ring"), ("circ",)), leading_values(row, "itype{i}", 4))


class TestItemsMatchTheGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bk_dir = ROOT_DIR / "mods" / "BKDiablo" / "bkdiablo.mpq" / "data"
        if not bk_dir.exists():
            raise unittest.SkipTest("BKDiablo data not checked out")
        repo = D2Repository(str(bk_dir))
        cls.resolver = PropertyResolverService(repo)
        cls.items = ItemAnalyzerService(repo, cls.resolver)
        cls.references = ReferenceAnalyzerService(repo, cls.resolver)
        cls.uniques = {row["index"]: row for row in repo.get_excel_table("uniqueitems") if row.get("index")}
        cls.sets = {row["index"]: row for row in repo.get_excel_table("setitems") if row.get("index")}

    def unique(self, name):
        return [prop["resolved_text"] for prop in self.items.analyze_unique(self.uniques[name])["properties"]]

    def set_item(self, name):
        return [prop["resolved_text"] for prop in self.items.analyze_set_item(self.sets[name])["properties"]]

    def affix(self, table, name, item_type):
        _, tiers = self.references.affix_groups(table)[name.casefold()]
        return next(
            tier for tier in tiers
            if tier.spawnable and any(item_type in label for label in tier.item_types.values())
        )

    def test_values_beyond_the_save_field_become_its_largest_value(self):
        # #209: a value outside Save Bits / Save Add is kept as the largest value the field holds.
        self.assertIn("+479 to Life", self.unique("The Grim Reaper"))
        self.assertIn("+63% Damage Taken Goes To Mana", self.set_item("Arcanna's Head"))
        self.assertIn("+420-511% Enhanced Defense", self.set_item("Arctic Furs"))
        self.assertIn("+50-95 to Dexterity", self.unique("Spectral Claws"))
        self.assertIn("63% Increased Chance of Blocking", self.unique("Swordguard"))
        # 63 / 8 per level: +708 Defense at level 90.
        self.assertIn("+7.875/lvl Defense (Based on Character Level)", self.unique("Umbral Disk"))
        # Cold length has 8 bits: 255 frames.
        self.assertTrue(any("Cold Length: 10.2 seconds" in text for text in self.unique("Baranar's Star")))

    def test_reversed_or_missing_bounds_roll_like_the_game(self):
        # #210, ITEMMODS_PropertyFunc01: reversed bounds swap, an empty bound is 0.
        self.assertIn("+10-100 to Holy Bolt", self.unique("Spellsteel"))
        self.assertIn("+2-3 to Bow and Crossbow Skills (Amazon Only)", self.unique("Lycander's Aim"))
        self.assertIn("+0-20 to Mana after each Kill", self.set_item("Yang"))

    def test_rows_the_game_ignores_have_no_line(self):
        # #210: an unknown skill, an unknown property code, a 0 value.
        self.assertFalse(any("bonespear" in text.lower() for text in self.unique("Darkforge Spawn")))
        self.assertFalse(any("Unknown property" in text for text in self.set_item("Death's Touch")))
        self.assertFalse(any("Monster Defense Per Hit" in text for text in self.unique("Guardian Angel")))
        self.assertNotIn("Prevent Monster Heal", self.unique("Messerschmidt's Reaver"))

    def test_item_text_follows_the_game(self):
        # #211: D2R's "item proc text" for Mark of the Bear and Wolf.
        self.assertIn(
            "Werebear strikes grant Mark for 180 seconds. Mark of the Bear: +25% Attack Speed, "
            "Physical Damage Received Reduced by 20%",
            self.unique("Earthshifter"),
        )
        self.assertIn(
            "Werewolf strikes grant Mark for 180 seconds. Mark of the Wolf: 30% Bonus to Attack Rating, "
            "Increase Maximum Life 40%",
            self.unique("The Cranium Basher"),
        )
        self.assertIn("Fire Resist -50 to +50%", self.set_item("Unstable Manifestation"))

    def test_affix_properties_stop_at_the_first_empty_column(self):
        # #212, ITEMMODS_AssignProperty: cold-len in mod3 after an empty mod2 does nothing, so the
        # length is the dmg-cold roll (game: Frost 46, Icicle 89, Glacier 111, Winter 212 frames).
        for name, length in (("of Frost", "0.04-2 seconds"), ("of the Icicle", "2.04-4 seconds"),
                             ("of the Glacier", "4.04-6 seconds"), ("of Winter", "6.04-10.2 seconds")):
            tier = self.affix("magicsuffix", name, "(weap)" if name != "of Winter" else "(mele)")
            self.assertIn(f"Cold Length: {length}", tier.properties, name)

    def test_affix_item_types_stop_at_the_first_empty_column(self):
        # #213, ITEMMODS_CanItemHaveMagicAffix: an empty itype1 means no item type.
        _, tiers = self.references.affix_groups("magicprefix")["drake's"]
        gapped = [tier for tier in tiers if not tier.item_types]
        self.assertTrue(gapped)
        self.assertFalse(any(tier.spawnable for tier in gapped))


if __name__ == "__main__":
    unittest.main()

import html
import json
import os
import re
import struct
import sys
import tempfile
import unittest


SCRIPT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from cli.generate_wiki import run as generate_wiki
from d2lib.services.recipes import RecipePresentationBuilder
from d2lib.wiki import AreaFarmingDataBuilder, ItemIconExporter, MediaWikiPublisher, WikiContentBuilder, WikiGenerator, WikiOutputWriter, WikiRoutes
from d2lib.wiki.comparison import affix_card_contexts


class TestWikiGenerator(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        self.item_db = os.path.join(self.root, "item_db")
        self.old_item_db = os.path.join(self.root, "old_item_db")
        self.skill_trees = os.path.join(self.root, "skill_trees")
        self.game_data = os.path.join(self.root, "mod")
        self.retail_data = os.path.join(self.root, "retail")
        self.output = os.path.join(self.root, "wiki")
        self._write_fixture_data()
        self._write_area_fixture_data()
        self._write_report_fixture_data()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_corruption_summaries_group_equivalent_rarities(self):
        outcomes = [{"label": "Add 1 socket", "detail": "", "chance": "80%", "range": ""}]
        summaries = [
            {
                "title": f"Gloves ({rarity}) + Standard of Heroes",
                "inputs": [f"Gloves ({rarity})", "Standard of Heroes"],
                "material": "Standard of Heroes",
                "outcomes": outcomes,
                "filter_tags": "gloves",
                "search_text": "",
            }
            for rarity in ("Crafted", "Magic", "Rare")
        ]
        summaries.append(
            {
                "title": "Gloves (Unique) + Standard of Heroes",
                "inputs": ["Gloves (Unique)", "Standard of Heroes"],
                "material": "Standard of Heroes",
                "outcomes": [{"label": "Brick", "detail": "", "chance": "30%", "range": ""}],
                "filter_tags": "gloves",
                "search_text": "",
            }
        )

        grouped = RecipePresentationBuilder._group_corruption_equivalent_summaries(summaries)
        titles = [summary["title"] for summary in grouped]

        self.assertEqual(2, len(grouped))
        self.assertIn("Gloves (Crafted, Magic, Rare) + Standard of Heroes", titles)
        self.assertIn("Gloves (Unique) + Standard of Heroes", titles)

    def test_corruption_summaries_group_equivalent_materials(self):
        outcomes = [{"label": "Add 1 socket", "detail": "", "chance": "80%", "range": ""}]
        standard = [
            {
                "title": "Gloves (Crafted, Magic, Rare, Set) + Standard of Heroes",
                "inputs": ["Gloves (Crafted, Magic, Rare, Set)", "Standard of Heroes"],
                "material": "Standard of Heroes",
                "outcomes": outcomes,
                "filter_tags": "gloves",
                "search_text": "",
            },
            {
                "title": "Annihilus + Hellfire Ashes",
                "inputs": ["Annihilus", "Hellfire Ashes"],
                "material": "Hellfire Ashes",
                "outcomes": outcomes,
                "filter_tags": "annihilus",
                "search_text": "",
            },
        ]
        divine = [
            {
                "title": "Gloves (Crafted, Magic, Rare, Set) + The Divine Standard",
                "inputs": ["Gloves (Crafted, Magic, Rare, Set)", "The Divine Standard"],
                "material": "The Divine Standard",
                "outcomes": outcomes,
                "filter_tags": "gloves",
                "search_text": "",
            },
            {
                "title": "Crown of Ages + The Divine Standard",
                "inputs": ["Crown of Ages", "The Divine Standard"],
                "material": "The Divine Standard",
                "outcomes": outcomes,
                "filter_tags": "named-uniques",
                "search_text": "",
            },
        ]

        combined, remaining_standard, remaining_divine = RecipePresentationBuilder._group_corruption_material_equivalent_summaries(standard, divine)

        self.assertEqual(["Gloves (Crafted, Magic, Rare, Set) + Standard of Heroes or The Divine Standard"], [summary["title"] for summary in combined])
        self.assertEqual(["Annihilus + Hellfire Ashes"], [summary["title"] for summary in remaining_standard])
        self.assertEqual(["Crown of Ages + The Divine Standard"], [summary["title"] for summary in remaining_divine])

    def test_corruption_summaries_group_equivalent_target_families(self):
        outcomes = [{"label": "Add 1 socket", "detail": "", "chance": "80%", "range": ""}]
        summaries = [
            {
                "title": f"{target} (Crafted, Magic, Rare, Set) + Standard of Heroes or The Divine Standard",
                "inputs": [f"{target} (Crafted, Magic, Rare, Set)", "Standard of Heroes or The Divine Standard"],
                "material": "Standard of Heroes or The Divine Standard",
                "outcomes": outcomes,
                "filter_tags": tag,
                "search_text": "",
            }
            for target, tag in (("Armor", "armor"), ("Boots", "boots"), ("Gloves", "gloves"))
        ]
        summaries.append(
            {
                "title": "Belt (Crafted, Magic, Rare, Set) + Standard of Heroes or The Divine Standard",
                "inputs": ["Belt (Crafted, Magic, Rare, Set)", "Standard of Heroes or The Divine Standard"],
                "material": "Standard of Heroes or The Divine Standard",
                "outcomes": outcomes,
                "filter_tags": "belts",
                "search_text": "",
            }
        )

        grouped = RecipePresentationBuilder._group_corruption_target_equivalent_summaries(summaries)
        by_title = {summary["title"]: summary for summary in grouped}

        self.assertIn("Armor, Boots, Gloves (Crafted, Magic, Rare, Set) + Standard of Heroes or The Divine Standard", by_title)
        self.assertEqual("armor|boots|gloves", by_title["Armor, Boots, Gloves (Crafted, Magic, Rare, Set) + Standard of Heroes or The Divine Standard"]["filter_tags"])
        self.assertIn("Belt (Crafted, Magic, Rare, Set) + Standard of Heroes or The Divine Standard", by_title)

    def test_corruption_filter_tags_include_high_level_groups(self):
        self.assertIn("wearables", RecipePresentationBuilder._corruption_filter_tags({"inputs": ["Gloves (Unique)"]}))
        self.assertIn("wearables", RecipePresentationBuilder._corruption_filter_tags({"inputs": ["Belt (Unique)"]}))
        self.assertIn("charms", RecipePresentationBuilder._corruption_filter_tags({"inputs": ["Annihilus"]}))
        self.assertIn("jewelry", RecipePresentationBuilder._corruption_filter_tags({"inputs": ["Ring (Unique)"]}))

    def test_wiki_output_writer_preserves_data_without_global_merc_equip_rewrite(self):
        source_dir = os.path.join(self.root, "report_source")
        os.makedirs(source_dir, exist_ok=True)
        source_path = os.path.join(source_dir, "merc_equip.html")
        with open(source_path, "w", encoding="utf-8") as f:
            f.write("<h1>Added Merc Equip Runewords</h1><p>Base Item: Merc Equip</p>")

        writer = WikiOutputWriter(self.output)
        writer.write_text("data/example.json", '{"label": "Merc Equip"}')
        writer.copy_asset(source_path, "reports/items/merc_equip.html")

        with open(os.path.join(self.output, "data", "example.json"), "r", encoding="utf-8") as f:
            data_file = f.read()
        with open(os.path.join(self.output, "reports", "items", "merc_equip.html"), "r", encoding="utf-8") as f:
            copied_report = f.read()

        self.assertEqual('{"label": "Merc Equip"}', data_file)
        self.assertEqual("<h1>Added Merc Equip Runewords</h1><p>Base Item: Merc Equip</p>", copied_report)

    def test_item_taxonomy_and_analyzer_resolve_merc_equip_helm_from_itemtypes(self):
        from d2lib.repository import D2Repository
        from d2lib.services.item_types import ItemTypeTaxonomy
        from d2lib.services.items import ItemAnalyzerService

        game_data = os.path.join(self.root, "taxonomy_data")
        excel_dir = os.path.join(game_data, "global", "excel")
        str_dir = os.path.join(game_data, "local", "lng", "strings")
        os.makedirs(excel_dir, exist_ok=True)
        os.makedirs(str_dir, exist_ok=True)
        with open(os.path.join(excel_dir, "itemtypes.txt"), "w", encoding="utf-8", newline="") as f:
            f.write("ItemType\tCode\tEquiv1\tEquiv2\tUICategory\tRunewordCategory1\n")
            f.write("Armor\tarmo\t\t\t\t\n")
            f.write("Mercenary\tmerc\tarmo\t\t\tr_hel\n")
            f.write("Merc Equip\thelm\tarmo\tmerc\thelms\t\n")
        with open(os.path.join(str_dir, "item-names.json"), "w", encoding="utf-8") as f:
            f.write('[{"Key":"helms","enUS":"Helms","deDE":"Helme"},{"Key":"r_hel","enUS":"Helmet","deDE":"Helm"}]')

        repo = D2Repository(game_data)
        taxonomy = ItemTypeTaxonomy(repo)
        stub_resolver = type(
            "StubResolver",
            (),
            {
                "resolve_properties": lambda *a, **k: [],
                "resolve_property": lambda self, code, param="", min_v="", max_v="": {
                    "code": code,
                    "param": param,
                    "min_val": min_v,
                    "max_val": max_v,
                    "resolved_text": "",
                },
            },
        )()
        analyzer = ItemAnalyzerService(repo, stub_resolver)
        runeword = analyzer.analyze_runeword({"Name": "Runeword51", "Rune1": "r09", "itype1": "helm"})

        self.assertEqual("Helmet", taxonomy.label("helm"))
        self.assertEqual("Helms", taxonomy.category({"type": "helm"}))
        self.assertEqual(["Helmet"], runeword["base_items"])
        self.assertNotIn("Merc Equip", runeword["base_items"])

    def _write_json(self, root, relative_path, payload):
        full_path = os.path.join(root, relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            json.dump(payload, f)

    def _write_tsv(self, root, relative_path, fieldnames, rows):
        full_path = os.path.join(root, relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8", newline="") as f:
            f.write("\t".join(fieldnames) + "\n")
            for row in rows:
                f.write("\t".join(str(row.get(field, "")) for field in fieldnames) + "\n")

    def _write_ds1_with_objects(self, root, relative_path, object_ids):
        full_path = os.path.join(root, relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        ints = [
            18,  # version
            0,  # stored width, actual width is +1
            0,  # stored height, actual height is +1
            0,  # act
            0,  # substitution method
            0,  # file count
            0,  # wall layers
            1,  # floor layers
            0,  # floor stream cell
            0,  # shadow stream cell
            len(object_ids),
        ]
        for object_id in object_ids:
            ints.extend([2, object_id, 0, 0, 0])
        with open(full_path, "wb") as f:
            f.write(struct.pack(f"<{len(ints)}i", *ints))

    def _write_test_sprite(self, root, relative_path):
        full_path = os.path.join(root, relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        width = 2
        height = 2
        header = bytearray(40)
        header[0:4] = b"SpA1"
        header[6:8] = width.to_bytes(2, "little")
        header[8:10] = height.to_bytes(2, "little")
        header[12:16] = height.to_bytes(4, "little")
        pixels = bytes(
            [
                110, 110, 110, 255,
                175, 175, 175, 255,
                80, 80, 80, 255,
                140, 140, 140, 255,
            ]
        )
        with open(full_path, "wb") as f:
            f.write(bytes(header) + pixels)

    def _write_fixture_data(self):
        uniques = [
            {
                "display_name": "Twin Item",
                "base_item": "First Base",
                "item_type": "Helm",
                "lvl_req": "10",
                "raw_row": {"code": "7gm", "lvl": "85", "lvl req": "10"},
                "properties": [{"code": "dmg", "param": "", "resolved_text": "+10 Damage"}],
            },
            {
                "display_name": "Twin Item",
                "base_item": "Second Base",
                "item_type": "Helm",
                "lvl_req": "20",
                "raw_row": {"code": "7gm", "lvl": "90", "lvl req": "20"},
                "properties": [{"code": "dmg", "param": "", "resolved_text": "+20 Damage"}],
            },
            {
                "display_name": "Twin Item",
                "base_item": "Second Base",
                "item_type": "Helm",
                "lvl_req": "30",
                "raw_row": {"code": "7gm", "lvl": "80", "lvl req": "30"},
                "properties": [{"code": "dmg", "param": "", "resolved_text": "+30 Damage"}],
            },
        ]
        old_uniques = [
            {
                "display_name": "Twin Item",
                "base_item": "First Base",
                "item_type": "Helm",
                "lvl_req": "10",
                "properties": [{"code": "dmg", "param": "", "resolved_text": "+5 Damage"}],
            }
        ]
        sets = [
            {
                "display_name": "Set Blade",
                "base_item": "Short Sword",
                "item_type": "Sword",
                "lvl_req": "12",
                "raw_row": {"set": "Practice Set", "item": "7gm", "lvl": "85"},
                "properties": [{"code": "ias", "param": "", "resolved_text": "+10% Increased Attack Speed"}],
            },
            {
                "display_name": "Set Cap",
                "base_item": "Cap",
                "item_type": "Helm",
                "lvl_req": "8",
                "raw_row": {"set": "Practice Set"},
                "properties": [],
            },
            {
                "display_name": "Set Belt",
                "base_item": "Belt",
                "item_type": "Belt",
                "lvl_req": "15",
                "raw_row": {"set": "Practice Set"},
                "properties": [
                    {"code": "res-all", "param": "", "resolved_text": "All Resistances +5"},
                    {"code": "hp", "param": "", "resolved_text": "+20 to Life"},
                ],
            }
        ]
        runewords = [
            {
                "name": "Practice",
                "runes": ["Tal Rune", "Eth Rune"],
                "base_items": ["Helm"],
                "raw_row": {"Rune1": "r07", "Rune2": "r05"},
                "properties": [
                    {"code": "dmg", "param": "", "resolved_text": "+25% Enhanced Damage"},
                    {"code": "ac", "param": "", "resolved_text": "+150 Defense"},
                    {"code": "mana/lvl", "param": "", "resolved_text": "+5 to Mana per Level"},
                    {"code": "res-all", "param": "", "resolved_text": "All Resistances +20"},
                    {"code": "balance3", "param": "", "resolved_text": "30% Faster Hit Recovery"},
                    {"code": "aura", "param": "Holy Shock", "resolved_text": "Level 15 Holy Shock Aura When Equipped"},
                ],
                "rune_properties": [
                    {
                        "rune": "El",
                        "properties": [
                            {"code": "att", "param": "", "resolved_text": "+50 to Attack Rating"},
                            {"code": "openwounds", "param": "", "resolved_text": "25% Chance of Open Wounds"},
                        ],
                    }
                ],
            }
        ]
        old_runewords = [
            {
                "name": "Practice",
                "runes": ["Tal", "Eth"],
                "base_items": ["Sword"],
                "properties": [{"code": "dmg", "param": "", "resolved_text": "+20% Enhanced Damage"}],
                "rune_properties": [
                    {
                        "rune": "Eth",
                        "properties": [
                            {"code": "openwounds", "param": "", "resolved_text": "25% Chance of Open Wounds"},
                            {"code": "att", "param": "", "resolved_text": "+50 to Attack Rating"},
                        ],
                    }
                ],
            }
        ]

        self._write_json(self.item_db, "uniques/others/helms.json", uniques)
        self._write_json(self.old_item_db, "uniques/others/helms.json", old_uniques)
        self._write_json(self.item_db, "sets/normal/swords.json", sets)
        self._write_json(self.item_db, "runewords/weapons.json", runewords)
        self._write_json(self.old_item_db, "runewords/weapons.json", old_runewords)
        self._write_json(
            self.game_data,
            "data/hd/items/items.json",
            [{"r05": {"asset": "r05"}}, {"r07": {"asset": "r07"}}],
        )
        self._write_test_sprite(self.game_data, "data/hd/global/ui/items/misc/r05.sprite")
        self._write_test_sprite(self.game_data, "data/hd/global/ui/items/misc/r07.sprite")

        os.makedirs(self.skill_trees, exist_ok=True)
        with open(os.path.join(self.skill_trees, "amazon_skills.md"), "w", encoding="utf-8") as f:
            f.write(
                "# Amazon Skill Tree\n\n"
                "## Magic Arrow\n\n"
                "> Work in Progress\n\n"
                "| Effect | Scaling | L1 | L10 | L20 | L20+10 | Limit |\n"
                "| --- | --- | --- | --- | --- | --- | --- |\n"
                "| Damage | Linear (+1) | +1 | +10 | +20 | +30 | -- |\n"
            )

        excel_root = os.path.join(self.game_data, "data", "global", "excel")
        self._write_tsv(
            excel_root,
            "itemtypes.txt",
            ["ItemType", "Code", "Equiv1", "Equiv2", "UICategory", "RunewordCategory1", "RunewordCategory2", "MaxSockets1", "MaxSockets2", "MaxSockets3", "StaffMods", "Class"],
            [
                {"ItemType": "Weapon", "Code": "weap", "RunewordCategory1": "r_mis", "RunewordCategory2": "r_mel"},
                {"ItemType": "Any Armor", "Code": "armo", "RunewordCategory1": "r_arm"},
                {"ItemType": "Helm", "Code": "helm", "Equiv1": "armo", "UICategory": "helms", "RunewordCategory1": "r_hel"},
                {"ItemType": "Belt", "Code": "belt", "Equiv1": "armo", "UICategory": "belts"},
                {"ItemType": "Melee Weapon", "Code": "mele", "Equiv1": "weap", "RunewordCategory1": "r_mel"},
                {"ItemType": "Blunt", "Code": "blun", "Equiv1": "mele"},
                {"ItemType": "Mace", "Code": "mace", "Equiv1": "blun", "UICategory": "maces"},
                {"ItemType": "Hammer", "Code": "hamm", "Equiv1": "blun", "UICategory": "maces", "MaxSockets1": "3", "MaxSockets2": "4", "MaxSockets3": "6"},
                {"ItemType": "Circlet", "Code": "circ", "Equiv1": "helm", "UICategory": "circl"},
                {"ItemType": "Pelt", "Code": "pelt", "Equiv1": "armo", "UICategory": "druid", "StaffMods": "dru", "Class": "dru"},
            ],
        )
        self._write_tsv(
            excel_root,
            "runes.txt",
            ["Name", "*Rune Name", "complete", "itype1", "itype2", "Rune1", "Rune2", "T1Code1"],
            [
                {"Name": "Runeword1", "*Rune Name": "Practice", "complete": "1", "itype1": "mele", "itype2": "hamm", "Rune1": "r07", "Rune2": "r05", "T1Code1": "dmg"}
            ],
        )
        self._write_tsv(
            excel_root,
            "weapons.txt",
            [
                "name",
                "namestr",
                "code",
                "type",
                "level",
                "levelreq",
                "mindam",
                "maxdam",
                "1or2handed",
                "2handed",
                "2handmindam",
                "2handmaxdam",
                "reqstr",
                "reqdex",
                "gemsockets",
                "normcode",
                "ubercode",
                "ultracode",
                "speed",
                "durability",
                "auto prefix",
            ],
            [
                {
                    "name": "Thunder Maul",
                    "namestr": "7gm",
                    "code": "7gm",
                    "type": "hamm",
                    "level": "85",
                    "levelreq": "65",
                    "2handed": "1",
                    "2handmindam": "65",
                    "2handmaxdam": "255",
                    "reqstr": "253",
                    "gemsockets": "6",
                    "normcode": "7gm",
                    "ubercode": "7gm",
                    "ultracode": "7gm",
                    "speed": "20",
                    "durability": "60",
                }
            ],
        )
        self._write_tsv(
            excel_root,
            "qualityitems.txt",
            [
                "mod1code",
                "mod1param",
                "mod1min",
                "mod1max",
                "mod2code",
                "mod2param",
                "mod2min",
                "mod2max",
                "armor",
                "weapon",
                "shield",
                "scepter",
                "wand",
                "staff",
                "bow",
                "boots",
                "gloves",
                "belt",
            ],
            [{"mod1code": "reduce-ac", "mod1param": "0", "mod1min": "5", "mod1max": "30", "weapon": "1"}],
        )
        self._write_tsv(
            excel_root,
            "properties.txt",
            ["code", "func1", "*Tooltip"],
            [
                {"code": "reduce-ac", "func1": "1", "*Tooltip": "-#% Target Defense"},
                {"code": "cast2", "func1": "1", "*Tooltip": "+#% Faster Cast Rate"},
                {"code": "res-all", "func1": "1", "*Tooltip": "All Resistances +#"},
                {"code": "pierce", "func1": "1", "stat1": "item_pierce", "*Tooltip": "Piercing Attack", "*Min": "Min %", "*Max": "Max %"},
            ],
        )
        self._write_tsv(
            excel_root,
            "automagic.txt",
            ["Name", "group", "mod1code", "mod1min", "mod1max", "itype1"],
            [{"Name": "Piercing Test", "group": "307", "mod1code": "pierce", "mod1min": "33", "mod1max": "33", "itype1": "pelt"}],
        )
        self._write_tsv(
            excel_root,
            "armor.txt",
            [
                "name", "namestr", "code", "type", "level", "levelreq", "minac", "maxac",
                "reqstr", "reqdex", "gemsockets", "normcode", "ubercode", "ultracode",
                "durability", "auto prefix", "magic lvl"
            ],
            [
                {
                    "name": "Diadem", "namestr": "Diadem", "code": "ci3", "type": "circ",
                    "level": "85", "levelreq": "64", "minac": "50", "maxac": "60",
                    "gemsockets": "3", "normcode": "ci3", "ubercode": "ci3", "ultracode": "ci3",
                    "durability": "20", "magic lvl": "18",
                },
                {
                    "name": "Wolf Head", "namestr": "Wolf Head", "code": "dr1", "type": "pelt",
                    "level": "4", "levelreq": "3", "minac": "8", "maxac": "11",
                    "gemsockets": "3", "normcode": "dr1", "ubercode": "dr1", "ultracode": "dr1",
                    "durability": "20", "auto prefix": "307",
                },
            ],
        )
        self._write_tsv(
            excel_root,
            "misc.txt",
            ["name", "namestr", "code", "type", "level", "levelreq", "stackable", "maxstack", "cost", "description", "UICatOverride", "quest"],
            [
                {"name": "Amethyst", "namestr": "Amethyst", "code": "gsw", "type": "gem2", "level": "12", "levelreq": "0", "cost": "500"},
                {"name": "Crafting Tablet", "namestr": "Crafting Tablet", "code": "pct", "type": "misc", "level": "1", "cost": "1000", "UICatOverride": "Crafting"},
                {"name": "Blood Crafting Tablet", "namestr": "Blood Crafting Tablet", "code": "bct", "type": "misc", "level": "1", "cost": "1000", "UICatOverride": "Crafting"},
                {"name": "Caster Crafting Tablet", "namestr": "Caster Crafting Tablet", "code": "cct", "type": "misc", "level": "1", "cost": "1000", "UICatOverride": "Crafting"},
                {"name": "Safety Crafting Tablet", "namestr": "Safety Crafting Tablet", "code": "sct", "type": "misc", "level": "1", "cost": "1000", "UICatOverride": "Crafting"},
                {"name": "Standard of Heroes", "namestr": "Standard of Heroes", "code": "std", "type": "spot", "level": "1", "cost": "1000", "UICatOverride": "uberm"},
                {"name": "Brick", "namestr": "Brick", "code": "brk", "type": "spot", "level": "1", "cost": "1000", "UICatOverride": "Crafting"},
            ],
        )
        self._write_tsv(
            excel_root,
            "setitems.txt",
            ["index", "set", "item", "*ItemName", "rarity", "lvl", "lvl req", "spawnable"],
            [
                {"index": "Bright Circlet", "set": "Practice Set", "item": "ci3", "*ItemName": "Diadem", "rarity": "20", "lvl": "40", "lvl req": "30", "spawnable": "1"},
                {"index": "Dim Circlet", "set": "Practice Set", "item": "ci3", "*ItemName": "Diadem", "rarity": "1", "lvl": "80", "lvl req": "65", "spawnable": "1"},
            ],
        )
        self._write_tsv(
            excel_root,
            "uniqueitems.txt",
            ["index", "code", "*ItemName", "rarity", "lvl", "lvl req", "spawnable"],
            [
                {"index": "Thunder One", "code": "7gm", "*ItemName": "Thunder Maul", "rarity": "3", "lvl": "85", "lvl req": "70", "spawnable": "1"},
                {"index": "Thunder Two", "code": "7gm", "*ItemName": "Thunder Maul", "rarity": "1", "lvl": "90", "lvl req": "80", "spawnable": "1"},
            ],
        )
        self._write_tsv(
            excel_root,
            "treasureclassex.txt",
            ["Treasure Class", "group", "level", "Picks", "NoDrop", "Unique", "Set", "Item1", "Prob1", "Item2", "Prob2"],
            [
                {
                    "Treasure Class": "Act Test",
                    "group": "7",
                    "level": "85",
                    "Picks": "1",
                    "NoDrop": "100",
                    "Unique": "800",
                    "Set": "800",
                    "Item1": "ci3",
                    "Prob1": "1",
                    "Item2": "Nested Test",
                    "Prob2": "2",
                },
                {
                    "Treasure Class": "Nested Test",
                    "group": "7",
                    "level": "80",
                    "Picks": "1",
                    "Item1": "gsw",
                    "Prob1": "3",
                },
            ],
        )
        self._write_tsv(
            excel_root,
            "gems.txt",
            [
                "name", "code",
                "weaponMod1Code", "weaponMod1Param", "weaponMod1Min", "weaponMod1Max",
                "helmMod1Code", "helmMod1Param", "helmMod1Min", "helmMod1Max",
                "shieldMod1Code", "shieldMod1Param", "shieldMod1Min", "shieldMod1Max",
            ],
            [
                {
                    "name": "Amethyst", "code": "gsw",
                    "weaponMod1Code": "cast2", "weaponMod1Min": "3", "weaponMod1Max": "3",
                    "helmMod1Code": "res-all", "helmMod1Min": "12", "helmMod1Max": "12",
                    "shieldMod1Code": "reduce-ac", "shieldMod1Min": "5", "shieldMod1Max": "5",
                }
            ],
        )
        self._write_tsv(
            excel_root,
            "cubemain.txt",
            [
                "description", "enabled", "input 1", "input 2", "input 3", "input 4", "output", "output b",
                "mod 1", "mod 1 param", "mod 1 min", "mod 1 max",
                "mod 2", "mod 2 min", "mod 2 max", "value"
            ],
            [
                {"description": "1 magic amulet + power crafting tablet -> hit power amulet", "enabled": "1", "input 1": "amu,mag", "input 2": "pct", "output": "amu", "mod 1": "mag"},
                {"description": "1 Magic Axe + Blood Crafting Tablet -> Blood Weapon", "enabled": "1", "input 1": "weap,mag,noe", "input 2": "bct", "output": "usetype,crf", "mod 1": "lifesteal", "mod 1 min": "2", "mod 1 max": "4"},
                {"description": "1 Magic Axe + Blood Crafting Tablet -> Blood Weapon", "enabled": "1", "input 1": "weap,mag,eth", "input 2": "bct", "output": "usetype,crf", "mod 1": "lifesteal", "mod 1 min": "2", "mod 1 max": "4"},
                {"description": "1 Magic Belt + Blood Crafting Tablet -> Blood Belt", "enabled": "1", "input 1": "belt,mag,noe", "input 2": "bct", "output": "usetype,crf", "mod 1": "lifesteal", "mod 1 min": "2", "mod 1 max": "4"},
                {"description": "1 Magic Axe + 1 Jewel + Ort Rune + 1 Perfect Ruby -> Blood Weapon", "enabled": "1", "input 1": "weap,mag,noe", "input 2": "jew", "input 3": "r09", "input 4": "gsw", "output": "usetype,crf", "mod 1": "lifesteal", "mod 1 min": "2", "mod 1 max": "4"},
                {"description": "1 Magic Axe + Caster Crafting Tablet -> Caster Weapon", "enabled": "1", "input 1": "weap,mag,noe", "input 2": "cct", "output": "usetype,crf", "mod 1": "regen-mana", "mod 1 min": "4", "mod 1 max": "10"},
                {"description": "1 Magic Axe + Safety Crafting Tablet -> Safety Weapon", "enabled": "1", "input 1": "weap,mag,noe", "input 2": "sct", "output": "usetype,crf", "mod 1": "red-dmg", "mod 1 min": "1", "mod 1 max": "4"},
                {"description": "1 Magic Axe + Power Crafting Tablet -> Hit Power Weapon", "enabled": "1", "input 1": "weap,mag,noe", "input 2": "pct", "output": "usetype,crf", "mod 1": "gethit-skill", "mod 1 min": "1", "mod 1 max": "5"},
                {"description": "1 Magic Axe + 1 Jewel + Fal Rune + 1 Ascended Ruby -> Ascended Blood Weapon", "enabled": "1", "input 1": "weap,mag,noe", "input 2": "jew", "input 3": "r19", "input 4": "gsw", "output": "usetype,crf", "mod 1": "lifesteal", "mod 1 min": "3", "mod 1 max": "6"},
                {"description": "1 amn + standard gem -> thul rune", "enabled": "1", "input 1": "r11", "input 2": "gsw", "output": "r10"},
                {"description": "Unique Corruptor", "enabled": "1", "input 1": "amu,uni", "input 2": "std", "output": "useitem", "output b": "std", "mod 1": "corruption2", "mod 1 min": "1", "mod 1 max": "1000", "value": "0"},
                {"description": "Brick", "enabled": "1", "input 1": "amu,uni", "input 2": "std", "output": "usetype,rar", "output b": "brk", "mod 1": "corruption2", "mod 1 min": "1001", "mod 1 max": "1001", "value": "300"},
                {"description": "Amulet", "enabled": "1", "input 1": "amu,uni", "input 2": "std", "output": "useitem", "mod 1": "corruption2", "mod 1 min": "1001", "mod 1 max": "1001", "mod 2": "sock", "mod 2 min": "1", "mod 2 max": "1", "value": "1000"},
                {"description": "Brick", "enabled": "1", "input 1": "any,set", "input 2": "std", "output": "usetype,rar", "output b": "brk", "mod 1": "corruption2", "mod 1 min": "1001", "mod 1 max": "1001", "value": "300"},
                {"description": "Set Weapon", "enabled": "1", "input 1": "weap,set", "input 2": "std", "output": "useitem", "mod 1": "corruption2", "mod 1 min": "1001", "mod 1 max": "1001", "mod 2": "sock", "mod 2 min": "1", "mod 2 max": "1", "value": "580"},
                {"description": "Set Weapon", "enabled": "1", "input 1": "weap,set", "input 2": "std", "output": "useitem", "mod 1": "corruption2", "mod 1 min": "1001", "mod 1 max": "1001", "mod 2": "sock", "mod 2 min": "2", "mod 2 max": "2", "value": "1000"},
                {"description": "1 Socket"},
            ],
        )
        self._write_tsv(
            os.path.join(self.retail_data, "global", "excel"),
            "misc.txt",
            ["name", "namestr", "code", "type", "level", "levelreq", "stackable", "maxstack", "cost", "description", "UICatOverride", "quest"],
            [{"name": "Amethyst", "namestr": "Amethyst", "code": "gsw", "type": "gem2", "level": "12", "cost": "300"}],
        )
        self._write_tsv(
            os.path.join(self.retail_data, "global", "excel"),
            "cubemain.txt",
            ["description", "enabled", "input 1", "input 2", "output", "mod 1", "mod 1 param"],
            [
                {"description": "1 amn + standard gem -> thul rune", "enabled": "1", "input 1": "r11", "input 2": "gsw", "output": "r10"},
                {"description": "removed retail recipe", "enabled": "1", "input 1": "amu", "output": "rin"},
            ],
        )
        self._write_tsv(
            os.path.join(self.retail_data, "global", "excel"),
            "skills.txt",
            ["skill", "charclass", "Param1"],
            [{"skill": "Magic Arrow", "charclass": "ama", "Param1": "1"}, {"skill": "Removed Skill", "charclass": "ama", "Param1": "1"}],
        )
        self._write_tsv(
            excel_root,
            "skills.txt",
            ["skill", "charclass", "Param1"],
            [{"skill": "Magic Arrow", "charclass": "ama", "Param1": "2"}, {"skill": "New Skill", "charclass": "ama", "Param1": "1"}],
        )
        self._write_tsv(os.path.join(self.retail_data, "global", "excel"), "missiles.txt", ["Missile", "Vel"], [{"Missile": "arrow", "Vel": "10"}])
        self._write_tsv(excel_root, "missiles.txt", ["Missile", "Vel"], [{"Missile": "arrow", "Vel": "20"}])
        self._write_tsv(os.path.join(self.retail_data, "global", "excel"), "charstats.txt", ["class", "str"], [{"class": "Amazon", "str": "20"}, {"class": "Druid", "str": "15"}])
        self._write_tsv(excel_root, "charstats.txt", ["class", "str"], [{"class": "Amazon", "str": "25"}, {"class": "Druid", "str": "15"}])
        self._write_tsv(os.path.join(self.retail_data, "global", "excel"), "properties.txt", ["code", "func1", "*Tooltip"], [{"code": "old-prop", "func1": "1"}])
        self._write_tsv(os.path.join(self.retail_data, "global", "excel"), "itemstatcost.txt", ["Stat", "descfunc"], [{"Stat": "old-stat", "descfunc": "1"}])
        self._write_tsv(excel_root, "itemstatcost.txt", ["Stat", "descfunc"], [{"Stat": "new-stat", "descfunc": "1"}])
        self._write_tsv(os.path.join(self.retail_data, "global", "excel"), "gamble.txt", ["name"], [{"name": "old gamble"}])
        self._write_tsv(excel_root, "gamble.txt", ["name"], [{"name": "new gamble"}])

    def _write_area_fixture_data(self):
        excel_root = os.path.join(self.game_data, "data", "global", "excel")
        level_fields = [
            "Name",
            "*StringName",
            "Id",
            "Act",
            "DrlgType",
            "MonLvl(H)",
            "MonLvlEx(H)",
            "MonDen(H)",
            "MonUMin(H)",
            "MonUMax(H)",
            "SizeX",
            "SizeY",
            "NumMon",
            "nmon1",
            "nmon2",
            "LevelName",
        ]
        self._write_tsv(
            excel_root,
            "levels.txt",
            level_fields,
            [
                {
                    "Name": "Cold Cave",
                    "*StringName": "Cold Cave",
                    "Id": "10",
                    "Act": "0",
                    "DrlgType": "1",
                    "MonLvl(H)": "82",
                    "MonLvlEx(H)": "87",
                    "MonDen(H)": "5000",
                    "MonUMin(H)": "10",
                    "MonUMax(H)": "12",
                    "SizeX": "200",
                    "SizeY": "200",
                    "NumMon": "2",
                    "nmon1": "coldbeast",
                    "nmon2": "firebeast",
                    "LevelName": "Cold Cave",
                },
                {
                    "Name": "Fallback Field",
                    "*StringName": "Fallback Field",
                    "Id": "11",
                    "Act": "1",
                    "DrlgType": "2",
                    "MonLvl(H)": "82",
                    "MonDen(H)": "1000",
                    "MonUMin(H)": "2",
                    "MonUMax(H)": "4",
                    "SizeX": "200",
                    "SizeY": "200",
                    "NumMon": "1",
                    "nmon1": "stonebeast",
                    "LevelName": "Fallback Field",
                },
                {
                    "Name": "Act 5 - Hell 1",
                    "*StringName": "Abaddon",
                    "Id": "12",
                    "Act": "4",
                    "DrlgType": "1",
                    "MonLvl(H)": "87",
                    "MonDen(H)": "900",
                    "MonUMin(H)": "4",
                    "MonUMax(H)": "4",
                    "SizeX": "40",
                    "SizeY": "40",
                    "NumMon": "1",
                    "nmon1": "firebeast",
                    "LevelName": "Hell1",
                },
                {
                    "Name": "Act 3 - Kurast 1",
                    "*StringName": "Lower Kurast",
                    "Id": "79",
                    "Act": "2",
                    "DrlgType": "3",
                    "MonLvl(H)": "80",
                    "MonDen(H)": "1200",
                    "MonUMin(H)": "2",
                    "MonUMax(H)": "4",
                    "SizeX": "200",
                    "SizeY": "200",
                    "NumMon": "1",
                    "nmon1": "firebeast",
                    "LevelName": "Lower Kurast",
                },
                {
                    "Name": "Act 1 - Cave 2 Treasure",
                    "*StringName": "Cave Level 2",
                    "Id": "13",
                    "Act": "0",
                    "DrlgType": "1",
                    "MonLvl(H)": "80",
                    "MonDen(H)": "900",
                    "MonUMin(H)": "1",
                    "MonUMax(H)": "2",
                    "SizeX": "24",
                    "SizeY": "24",
                    "NumMon": "1",
                    "nmon1": "stonebeast",
                    "LevelName": "Cave Level 2",
                },
            ],
        )

        monster_fields = [
            "Id",
            "NameStr",
            "MinGrp",
            "MaxGrp",
            "Rarity",
            "TreasureClass(H)",
            "TreasureClassUnique(H)",
            "ResDm(H)",
            "ResMa(H)",
            "ResFi(H)",
            "ResLi(H)",
            "ResCo(H)",
            "ResPo(H)",
        ]
        self._write_tsv(
            excel_root,
            "monstats.txt",
            monster_fields,
            [
                {
                    "Id": "coldbeast",
                    "NameStr": "Cold Beast",
                    "MinGrp": "2",
                    "MaxGrp": "4",
                    "Rarity": "1",
                    "TreasureClass(H)": "Act Test",
                    "ResCo(H)": "100",
                },
                {
                    "Id": "firebeast",
                    "NameStr": "Fire Beast",
                    "MinGrp": "1",
                    "MaxGrp": "3",
                    "Rarity": "2",
                    "TreasureClassUnique(H)": "Nested Test",
                    "ResFi(H)": "115",
                },
                {
                    "Id": "stonebeast",
                    "NameStr": "Stone Beast",
                    "MinGrp": "1",
                    "MaxGrp": "2",
                    "Rarity": "1",
                    "ResDm(H)": "100",
                },
            ],
        )
        self._write_tsv(
            os.path.join(self.retail_data, "global", "excel"),
            "monstats.txt",
            monster_fields,
            [
                {
                    "Id": "coldbeast",
                    "NameStr": "Cold Beast",
                    "MinGrp": "1",
                    "MaxGrp": "2",
                    "Rarity": "1",
                    "ResCo(H)": "80",
                },
                {
                    "Id": "firebeast",
                    "NameStr": "Fire Beast",
                    "MinGrp": "1",
                    "MaxGrp": "3",
                    "Rarity": "2",
                    "ResFi(H)": "115",
                },
            ],
        )
        self._write_tsv(
            excel_root,
            "superuniques.txt",
            ["Name", "TC(H)", "TC(H) Desecrated"],
            [{"Name": "Practice Boss", "TC(H)": "Act Test", "TC(H) Desecrated": "Nested Test"}],
        )
        maze_fields = ["Name", "Level", "Rooms", "Rooms(N)", "Rooms(H)", "SizeX", "SizeY", "Merge"]
        self._write_tsv(
            excel_root,
            "lvlmaze.txt",
            maze_fields,
            [
                {
                    "Name": "Cold Cave",
                    "Level": "10",
                    "Rooms": "2",
                    "Rooms(H)": "4",
                    "SizeX": "24",
                    "SizeY": "24",
                    "Merge": "500",
                }
            ],
        )
        object_fields = ["Class", "Name", "*Description", "*ID", "InitFn", "PopulateFn"]
        self._write_tsv(
            excel_root,
            "objects.txt",
            object_fields,
            [
                {
                    "Class": "SpecialChest100",
                    "Name": "chest",
                    "*Description": "Super Chest",
                    "*ID": "455",
                    "InitFn": "57",
                },
                {
                    "Class": "ConsolationChest",
                    "Name": "chest",
                    "*Description": "sparklychest",
                    "*ID": "397",
                    "InitFn": "57",
                },
                {
                    "Class": "PlaceUniqueChest",
                    "Name": "chest",
                    "*Description": "Places a Unique Chest",
                    "*ID": "584",
                    "InitFn": "79",
                },
                {
                    "Class": "PlainChest",
                    "Name": "chest",
                    "*Description": "Plain Chest",
                    "*ID": "100",
                    "InitFn": "0",
                },
            ],
        )
        self._write_tsv(
            excel_root,
            "objpreset.txt",
            ["Index", "Act", "ObjectClass"],
            [
                {"Index": "111", "Act": "1", "ObjectClass": "ConsolationChest"},
                {"Index": "2", "Act": "3", "ObjectClass": "PlaceUniqueChest"},
            ],
        )
        lvlprest_fields = ["Name", "Def", "LevelId", "File1", "File2", "File3", "File4", "File5", "File6"]
        self._write_tsv(
            excel_root,
            "lvlprest.txt",
            lvlprest_fields,
            [
                {
                    "Name": "Cold Cave Chest Room",
                    "Def": "1",
                    "LevelId": "10",
                    "File1": "Act1/Test/Super.ds1",
                },
                {
                    "Name": "Fallback Plain Room",
                    "Def": "2",
                    "LevelId": "11",
                    "File1": "Act1/Test/Plain.ds1",
                },
                {
                    "Name": "Lower Kurast Camp",
                    "Def": "3",
                    "LevelId": "0",
                    "File1": "Act3/Kurast/SlumsCamp.ds1",
                },
                {
                    "Name": "Act 1 - Cave Treasure 2",
                    "Def": "4",
                    "LevelId": "13",
                    "File1": "Act1/Caves/CaveRoom2.ds1",
                },
            ],
        )
        self._write_ds1_with_objects(
            os.path.join(self.game_data, "data", "global", "tiles"),
            os.path.join("Act1", "Test", "Super.ds1"),
            [455],
        )
        self._write_ds1_with_objects(
            os.path.join(self.game_data, "data", "global", "tiles"),
            os.path.join("Act1", "Test", "Plain.ds1"),
            [100],
        )
        self._write_ds1_with_objects(
            os.path.join(self.game_data, "data", "global", "tiles"),
            os.path.join("Act3", "Kurast", "SlumsCamp.ds1"),
            [2],
        )
        self._write_ds1_with_objects(
            os.path.join(self.game_data, "data", "global", "tiles"),
            os.path.join("Act1", "Caves", "CaveRoom2.ds1"),
            [111],
        )
        self._write_json(
            self.game_data,
            "data/local/lng/strings/levels.json",
            [{"Key": "Hell1", "enUS": "Abaddon"}],
        )

    def _write_report_fixture_data(self):
        report_root = os.path.join(self.root, "item_diff_report_retail_bk")
        os.makedirs(os.path.join(report_root, "assets"), exist_ok=True)
        with open(os.path.join(report_root, "index.html"), "w", encoding="utf-8") as f:
            f.write("<!doctype html><title>Item Report</title>")
        with open(os.path.join(report_root, "diff.json"), "w", encoding="utf-8") as f:
            json.dump({"schema": "test"}, f)
        with open(os.path.join(report_root, "assets", "report.css"), "w", encoding="utf-8") as f:
            f.write("body { color: black; }")

    def _generate(self):
        generator = WikiGenerator(
            self.item_db,
            self.skill_trees,
            self.output,
            old_item_db_dir=self.old_item_db,
            old_label="Retail",
            new_label="BKDiablo",
            game_data_dir=self.game_data,
            retail_data_dir=self.retail_data,
        )
        generator.generate()
        return generator

    def test_route_builder_uses_pretty_paths(self):
        self.assertEqual("runewords/", WikiRoutes.route_from_output_path("runewords/index.html"))
        self.assertEqual("../", WikiRoutes.site_root_for_output_path("runewords/index.html"))
        self.assertEqual("runewords/index.html", WikiRoutes.runewords_index_output_path())
        self.assertEqual("areas/index.html", WikiRoutes.areas_index_output_path())
        self.assertEqual("bases/index.html", WikiRoutes.bases_index_output_path())
        self.assertEqual("recipes/index.html", WikiRoutes.recipes_index_output_path())
        self.assertEqual("recipes/crafting/index.html", WikiRoutes.recipes_crafting_output_path())
        self.assertEqual("recipes/corruptions/index.html", WikiRoutes.recipes_corruptions_output_path())
        self.assertEqual("recipes/pierce/index.html", WikiRoutes.recipes_pierce_output_path())
        self.assertEqual("recipes/reforge-upgrade/index.html", WikiRoutes.recipes_reforge_upgrade_output_path())
        self.assertEqual("recipes/materials/index.html", WikiRoutes.recipes_materials_output_path())
        self.assertEqual("recipes/raw/index.html", WikiRoutes.recipes_raw_output_path())
        self.assertEqual("bestiary/index.html", WikiRoutes.bestiary_index_output_path())
        self.assertEqual("misc/index.html", WikiRoutes.misc_index_output_path())
        self.assertEqual("gems-runes/index.html", WikiRoutes.gems_runes_index_output_path())
        self.assertEqual("mechanics/index.html", WikiRoutes.mechanics_output_path())
        self.assertEqual("drops/index.html", WikiRoutes.drops_index_output_path())

    def test_wiki_content_builder_produces_shared_page_model(self):
        site = WikiGenerator(
            self.item_db,
            self.skill_trees,
            self.output,
            old_item_db_dir=self.old_item_db,
            old_label="Retail",
            new_label="BKDiablo",
            game_data_dir=self.game_data,
            retail_data_dir=self.retail_data,
        ).build_site()

        pages_by_kind = {page["kind"]: page for page in site["pages"]}
        self.assertIn("bases_index", pages_by_kind)
        self.assertIn("recipes_crafting", pages_by_kind)
        self.assertIn("misc_index", pages_by_kind)
        self.assertNotIn("item", pages_by_kind)
        self.assertTrue(any(entry["path"] == "bases/" for entry in site["manifest"]))
        self.assertTrue(any(data_file["relative_path"] == "data/items.json" for data_file in site["data_files"]))
        self.assertTrue(any(data_file["relative_path"] == "data/sets.json" for data_file in site["data_files"]))
        self.assertTrue(any(data_file["relative_path"] == "data/runewords.json" for data_file in site["data_files"]))

        base_page = pages_by_kind["bases_index"]
        self.assertIn("bases_data", base_page["payload"])
        self.assertIn("families", base_page["payload"]["bases_data"])
        self.assertTrue(any(family["members"] for family in base_page["payload"]["bases_data"]["families"]))

        crafting_page = pages_by_kind["recipes_crafting"]
        self.assertIn("sections", crafting_page["payload"]["page"])
        self.assertTrue(any(section["rows"] for section in crafting_page["payload"]["page"]["sections"]))

    def test_mediawiki_export_preserves_grouped_content_and_manifest(self):
        site = WikiGenerator(
            self.item_db,
            self.skill_trees,
            self.output,
            old_item_db_dir=self.old_item_db,
            old_label="Retail",
            new_label="BKDiablo",
            game_data_dir=self.game_data,
            retail_data_dir=self.retail_data,
        ).build_site()
        mediawiki_output = os.path.join(self.root, "mediawiki")

        MediaWikiPublisher(mediawiki_output).publish(site)

        with open(os.path.join(mediawiki_output, "bases.wiki"), "r", encoding="utf-8") as f:
            bases_page = f.read()
        self.assertIn("= Base Items =", bases_page)
        self.assertIn("Thunder Maul", bases_page)
        self.assertIn('{| class="wikitable"', bases_page)

        with open(os.path.join(mediawiki_output, "recipes__crafting.wiki"), "r", encoding="utf-8") as f:
            crafting_page = f.read()
        self.assertIn("Blood", crafting_page)
        self.assertIn("Weapon", crafting_page)
        self.assertIn("Fixed Properties", crafting_page)

        with open(os.path.join(mediawiki_output, "sets.wiki"), "r", encoding="utf-8") as f:
            sets_page = f.read()
        self.assertIn("Practice Set", sets_page)
        self.assertIn("Set Blade", sets_page)

        with open(os.path.join(mediawiki_output, "items.wiki"), "r", encoding="utf-8") as f:
            all_items_page = f.read()
        self.assertIn("== All Items ==", all_items_page)
        self.assertIn("__TOC__", all_items_page)
        self.assertIn("* [[#Uniques|Uniques]]", all_items_page)
        self.assertIn("* [[#Sets|Sets]]", all_items_page)
        self.assertIn("* [[#Runewords|Runewords]]", all_items_page)
        self.assertIn("=== Uniques ===", all_items_page)
        self.assertIn("=== Sets ===", all_items_page)
        self.assertIn("=== Runewords ===", all_items_page)
        self.assertIn("== Twin Item ==", all_items_page)
        self.assertIn("== Set Blade ==", all_items_page)
        self.assertIn("== Practice ==", all_items_page)
        self.assertIn("Base Type: Helm", all_items_page)
        self.assertNotIn("Merc Equip", all_items_page)
        self.assertIn("! Retail !! BK", all_items_page)
        self.assertIn('<b> Twin Item </b><br />Base Type:', all_items_page)
        self.assertIn("<b>Properties</b><br />", all_items_page)
        self.assertIn('class="wiki-diff-row is-changed"', all_items_page)
        self.assertIn("color:", all_items_page)
        self.assertNotIn("background:", all_items_page)
        self.assertNotIn("!! Status", all_items_page)
        self.assertFalse(os.path.exists(os.path.join(mediawiki_output, "items__unique__twin-item.wiki")))

        with open(os.path.join(mediawiki_output, "manifest.json"), "r", encoding="utf-8") as f:
            manifest = json.load(f)
        manifest_by_route = {entry["route"]: entry for entry in manifest}
        self.assertEqual("bases.wiki", manifest_by_route["bases/"]["mediawiki_path"])
        self.assertEqual("recipes__crafting.wiki", manifest_by_route["recipes/crafting/"]["mediawiki_path"])
        self.assertNotIn("items/unique/twin-item/", manifest_by_route)

    def test_rune_icon_exporter_has_ci_safe_fallback(self):
        writer = WikiOutputWriter(self.output)
        exporter = ItemIconExporter(
            writer,
            game_data_dir=os.path.join(self.root, "missing-game-data"),
            retail_data_dir=os.path.join(self.root, "missing-retail-data"),
            image_format="png",
        )

        icon_src = exporter.export_icon(output_key="rune-r08", item_code="r08", icon_key="r08")

        self.assertEqual("assets/item-icons/rune-r08.png", icon_src)
        with open(os.path.join(self.output, icon_src), "rb") as f:
            self.assertEqual(b"\x89PNG\r\n\x1a\n", f.read(8))

    def test_generation_writes_pretty_routes_and_manifest(self):
        self._generate()
        expected_paths = [
            os.path.join(self.output, "items", "index.html"),
            os.path.join(self.output, "runewords", "index.html"),
            os.path.join(self.output, "classes", "amazon", "index.html"),
            os.path.join(self.output, "areas", "index.html"),
            os.path.join(self.output, "bases", "index.html"),
            os.path.join(self.output, "recipes", "index.html"),
            os.path.join(self.output, "recipes", "crafting", "index.html"),
            os.path.join(self.output, "recipes", "corruptions", "index.html"),
            os.path.join(self.output, "recipes", "pierce", "index.html"),
            os.path.join(self.output, "recipes", "reforge-upgrade", "index.html"),
            os.path.join(self.output, "recipes", "materials", "index.html"),
            os.path.join(self.output, "recipes", "raw", "index.html"),
            os.path.join(self.output, "bestiary", "index.html"),
            os.path.join(self.output, "misc", "index.html"),
            os.path.join(self.output, "gems-runes", "index.html"),
            os.path.join(self.output, "mechanics", "index.html"),
            os.path.join(self.output, "drops", "index.html"),
            os.path.join(self.output, "drops", "sources", "index.html"),
            os.path.join(self.output, "references", "index.html"),
            os.path.join(self.output, "references", "affixes", "index.html"),
            os.path.join(self.output, "references", "automagic", "index.html"),
            os.path.join(self.output, "references", "raw-coverage", "index.html"),
            os.path.join(self.output, "data", "areas.json"),
            os.path.join(self.output, "assets", "locales", "areas", "enUS.json"),
            os.path.join(self.output, "data", "drop-weights.json"),
            os.path.join(self.output, "data", "drop-sources.json"),
            os.path.join(self.output, "assets", "locales", "drops", "enUS.json"),
            os.path.join(self.output, "data", "misc.json"),
            os.path.join(self.output, "data", "gems-runes.json"),
            os.path.join(self.output, "assets", "locales", "misc", "enUS.json"),
            os.path.join(self.output, "data", "references-affixes.json"),
            os.path.join(self.output, "data", "references-raw-coverage.json"),
            os.path.join(self.output, "data", "recipes-overview.json"),
            os.path.join(self.output, "data", "recipes-crafting.json"),
            os.path.join(self.output, "data", "recipes-raw.json"),
            os.path.join(self.output, "reports", "index.html"),
            os.path.join(self.output, "reports", "items", "retail-bk", "index.html"),
            os.path.join(self.output, "reports", "items", "retail-bk", "diff.json"),
            os.path.join(self.output, "reports", "items", "retail-bk", "assets", "report.css"),
        ]
        for path in expected_paths:
            self.assertTrue(os.path.exists(path), path)
        self.assertFalse(os.path.exists(os.path.join(self.output, "items", "set", "set-blade", "index.html")))

        with open(os.path.join(self.output, "manifest.json"), "r", encoding="utf-8") as f:
            manifest = json.load(f)
        manifest_paths = {entry["path"] for entry in manifest}
        self.assertNotIn("items/unique/twin-item/", manifest_paths)
        self.assertNotIn("items/unique/twin-item-second-base/", manifest_paths)
        self.assertIn("items/", manifest_paths)
        self.assertIn("runewords/", manifest_paths)
        self.assertIn("areas/", manifest_paths)
        self.assertIn("bases/", manifest_paths)
        self.assertIn("recipes/", manifest_paths)
        self.assertIn("recipes/crafting/", manifest_paths)
        self.assertIn("recipes/corruptions/", manifest_paths)
        self.assertIn("recipes/pierce/", manifest_paths)
        self.assertIn("recipes/reforge-upgrade/", manifest_paths)
        self.assertIn("recipes/materials/", manifest_paths)
        self.assertIn("recipes/raw/", manifest_paths)
        self.assertIn("bestiary/", manifest_paths)
        self.assertIn("misc/", manifest_paths)
        self.assertIn("gems-runes/", manifest_paths)
        self.assertIn("mechanics/", manifest_paths)
        self.assertIn("drops/", manifest_paths)
        self.assertIn("drops/sources/", manifest_paths)
        self.assertIn("references/", manifest_paths)
        self.assertIn("references/affixes/", manifest_paths)
        self.assertIn("references/affixes/cards/", manifest_paths)
        self.assertIn("references/automagic/", manifest_paths)
        self.assertIn("references/raw-coverage/", manifest_paths)
        self.assertIn("reports/", manifest_paths)
        self.assertIn("reports/items/retail-bk/", manifest_paths)

    def test_area_farming_data_schema_and_calculations(self):
        rows = AreaFarmingDataBuilder(self.game_data).build()
        cold_cave = next(row for row in rows if row["display_name"] == "Cold Cave")
        fallback = next(row for row in rows if row["display_name"] == "Fallback Field")
        lower_kurast = next(row for row in rows if row["display_name"] == "Lower Kurast")
        cave_level_2 = next(row for row in rows if row["display_name"] == "Cave Level 2")

        self.assertEqual(
            {
                "display_name",
                "internal_name",
                "level_id",
                "act_id",
                "act",
                "area_level",
                "champion_level",
                "unique_level",
                "can_drop_top_tier",
                "monster_density",
                "maze_rooms",
                "maze_chunk_width",
                "maze_chunk_height",
                "maze_chunk_tiles",
                "estimated_area_tiles",
                "maze_source",
                "elite_min",
                "elite_max",
                "elite_avg",
                "possible_immunities",
                "immunity_counts",
                "immunity_labels",
                "immunity_descriptions",
                "has_super_chest",
                "super_chest_count",
                "super_chest_sources",
                "monster_pool",
                "farm_score",
                "search_text",
            },
            set(cold_cave.keys()),
        )
        self.assertEqual(0, cold_cave["act_id"])
        self.assertEqual("Act 1", cold_cave["act"])
        self.assertEqual(2, lower_kurast["act_id"])
        self.assertEqual("Act 3", lower_kurast["act"])
        self.assertEqual(87, cold_cave["area_level"])
        self.assertEqual(89, cold_cave["champion_level"])
        self.assertEqual(90, cold_cave["unique_level"])
        self.assertTrue(cold_cave["can_drop_top_tier"])
        self.assertEqual(4, cold_cave["maze_rooms"])
        self.assertEqual(24, cold_cave["maze_chunk_width"])
        self.assertEqual(24, cold_cave["maze_chunk_height"])
        self.assertEqual(576, cold_cave["maze_chunk_tiles"])
        self.assertEqual(2304, cold_cave["estimated_area_tiles"])
        self.assertEqual("lvlmaze", cold_cave["maze_source"])
        self.assertEqual(40000, fallback["estimated_area_tiles"])
        self.assertEqual("levels", fallback["maze_source"])
        self.assertEqual(11, cold_cave["elite_avg"])
        self.assertEqual(["cold", "fire"], cold_cave["possible_immunities"])
        self.assertEqual({"cold": "Cold", "fire": "Fire"}, cold_cave["immunity_labels"])
        self.assertEqual(
            {"cold": "Immune to Cold", "fire": "Immune to Fire"},
            cold_cave["immunity_descriptions"],
        )
        self.assertTrue(cold_cave["has_super_chest"])
        self.assertEqual(1, cold_cave["super_chest_count"])
        self.assertEqual("SpecialChest100", cold_cave["super_chest_sources"][0]["object_class"])
        self.assertEqual("super", cold_cave["super_chest_sources"][0]["chest_kind"])
        self.assertFalse(fallback["has_super_chest"])
        self.assertTrue(lower_kurast["has_super_chest"])
        self.assertEqual("PlaceUniqueChest", lower_kurast["super_chest_sources"][0]["object_class"])
        self.assertEqual("super", lower_kurast["super_chest_sources"][0]["chest_kind"])
        self.assertTrue(cave_level_2["has_super_chest"])
        self.assertEqual("ConsolationChest", cave_level_2["super_chest_sources"][0]["object_class"])
        self.assertEqual("sparkly", cave_level_2["super_chest_sources"][0]["chest_kind"])
        self.assertEqual(82, fallback["area_level"])
        self.assertIn("physical", fallback["possible_immunities"])
        self.assertIn("Abaddon", [row["display_name"] for row in rows])
        self.assertNotIn("Hell1", [row["display_name"] for row in rows])
        self.assertGreater(cold_cave["farm_score"], fallback["farm_score"])
        self.assertEqual(
            {"id", "name", "min_group", "max_group", "rarity", "immunities", "resistances"},
            set(cold_cave["monster_pool"][0].keys()),
        )

    def test_item_index_json_schema_and_ordering(self):
        self._generate()
        with open(os.path.join(self.output, "data", "items.json"), "r", encoding="utf-8") as f:
            items_data = json.load(f)
        with open(os.path.join(self.output, "assets", "locales", "items", "enUS.json"), "r", encoding="utf-8") as f:
            items_strings = json.load(f)

        all_entries = [
            entry
            for fam in ("unique", "set", "runeword")
            for entry in items_data["families"].get(fam, [])
        ]
        self.assertEqual(
            ["Twin Item", "Twin Item", "Twin Item", "Set Belt", "Set Blade", "Set Cap", "Practice"],
            [items_strings.get(row["name_key"], row["fallback_name"]) for row in all_entries],
        )
        first_unique = all_entries[0]
        self.assertEqual("modified", first_unique["status"])
        self.assertEqual("added", all_entries[1]["status"])
        self.assertEqual("items/", first_unique["href"])
        self.assertEqual("sets/#practice-set", all_entries[4]["href"])
        self.assertEqual(["+10 Damage"], [items_strings[k] for k in first_unique["preview_fx_keys"]])
        self.assertEqual(85, first_unique["drop_level"])
        self.assertEqual(85, first_unique["item_level"])
        self.assertEqual(85, first_unique["base_level"])
        self.assertEqual(90, all_entries[1]["drop_level"])

        practice = all_entries[-1]
        self.assertEqual("runeword", practice["family"])
        self.assertEqual("items/", practice["href"])
        self.assertEqual(["helm"], practice["category_codes"])
        self.assertEqual(["Tal Rune", "Eth Rune"], practice["rune_fallbacks"])
        self.assertTrue(any("Holy Shock" in items_strings.get(r["new_fx_key"], "") for r in practice["comparison"]["property_rows"]))

    def test_templates_render_item_and_index_pages(self):
        self._generate()
        with open(os.path.join(self.output, "items", "index.html"), "r", encoding="utf-8") as f:
            items_page = f.read()
        with open(os.path.join(self.output, "runewords", "index.html"), "r", encoding="utf-8") as f:
            runewords_index_page = f.read()
        with open(os.path.join(self.output, "sets", "index.html"), "r", encoding="utf-8") as f:
            sets_index_page = f.read()
        with open(os.path.join(self.output, "data", "items.json"), "r", encoding="utf-8") as f:
            items_data = json.load(f)
        with open(os.path.join(self.output, "data", "sets.json"), "r", encoding="utf-8") as f:
            sets_data = json.load(f)
        with open(os.path.join(self.output, "data", "runewords.json"), "r", encoding="utf-8") as f:
            runewords_data = json.load(f)
        with open(os.path.join(self.output, "assets", "locales", "items", "enUS.json"), "r", encoding="utf-8") as f:
            items_strings = json.load(f)
        with open(os.path.join(self.output, "assets", "site.css"), "r", encoding="utf-8") as f:
            site_css = f.read()
        with open(os.path.join(self.output, "assets", "site.js"), "r", encoding="utf-8") as f:
            site_js = f.read()

        self.assertIn('data-items-url="../data/items.json"', items_page)
        self.assertIn('data-items-strings-root="../assets/locales/items/"', items_page)
        self.assertIn("assets/items.js", items_page)
        self.assertIn('id="item-drop-level-filter"', items_page)
        self.assertIn('<option value="85">85+</option>', items_page)
        self.assertIn('<option value="90">90+</option>', items_page)
        self.assertNotIn('<option value="60">60+</option>', items_page)
        self.assertNotIn('<option value="75">75+</option>', items_page)
        self.assertIn('data-filter-family="runeword"', items_page)
        self.assertIn("Search items, runewords, runes", items_page)
        self.assertIn('style="color:var(--q-runeword)"', items_page)
        self.assertNotIn('Loading item index', items_page)
        self.assertIn("Twin Item", items_strings.values())

        self.assertIn("Runewords", runewords_index_page)
        self.assertIn('data-runewords-url="../data/runewords.json"', runewords_index_page)
        self.assertIn("assets/items.js", runewords_index_page)
        self.assertIn("data-runewords-toolbar", runewords_index_page)
        self.assertIn('id="runeword-prefix-filter"', runewords_index_page)
        self.assertIn('id="runeword-base-filter"', runewords_index_page)
        self.assertIn('<option value="helm">Helms</option>', runewords_index_page)
        self.assertEqual(["Helm", "Sword"], WikiContentBuilder._runeword_base_filter_terms(["Helm", "Helm", "Sword"]))
        self.assertNotIn("All Shields", WikiContentBuilder._runeword_base_filter_terms(["Shield", "Voodoo Heads"]))
        self.assertNotIn("All Weapons", WikiContentBuilder._runeword_base_filter_terms(["Swords", "Wand"]))
        self.assertIn("data-rune-selector", runewords_index_page)
        self.assertIn('data-rune-option data-rune-code="r07"', runewords_index_page)
        self.assertIn('id="runeword-selected-count"', runewords_index_page)
        self.assertNotIn("Merc Equip", runewords_index_page)
        practice_rw = runewords_data["runewords"][0]
        self.assertEqual("Practice", items_strings.get(practice_rw["name_key"], practice_rw["fallback_name"]))
        self.assertEqual(["r07", "r05"], practice_rw["rune_codes"])
        self.assertEqual(["helm"], practice_rw["base_filter_codes"])
        self.assertTrue(any("Holy Shock" in items_strings.get(r.get("new_fx_key", ""), "") for r in practice_rw["comparison"]["property_rows"]))

        self.assertIn('id="sets-root"', sets_index_page)
        self.assertIn('data-sets-url="../data/sets.json"', sets_index_page)
        self.assertIn("assets/items.js", sets_index_page)
        practice_set = sets_data["sets"][0]
        self.assertEqual("practice-set", practice_set["anchor"])
        self.assertIn("practice-set-set-blade", [m["set_anchor"] for m in practice_set["members"]])
        self.assertIn("Set Blade", [items_strings.get(m["name_key"], m["fallback_name"]) for m in practice_set["members"]])
        self.assertEqual(85, next(m["drop_level"] for m in practice_set["members"] if m["set_anchor"] == "practice-set-set-blade"))
        self.assertEqual(1, len(items_data["families"]["runeword"]))
        self.assertIn(".item-drop-level", site_css)
        self.assertIn(".inline-stat-link", site_css)
        self.assertIn("scroll-margin-top: calc(var(--mast-h, 72px) + 46px)", site_css)
        self.assertNotIn("is-focused-piece", site_css)
        self.assertNotIn("is-focused-set", site_css)
        self.assertNotIn("scrollSetPieceHashIntoView", site_js)
        self.assertNotIn("prepend(setBlock)", site_js)
        self.assertIn("function areaMonsterImmunities(area)", site_js)
        self.assertIn("const immunities = areaMonsterImmunities(area);", site_js)
        self.assertIn('<summary>${escapeHtml(tUi("areas.more_monsters", "+{count} more", { count: hiddenMonsters.length }))}</summary>', site_js)
        self.assertIn(".area-monster-more", site_css)

        with open(os.path.join(self.output, "areas", "index.html"), "r", encoding="utf-8") as f:
            areas_page = f.read()
        self.assertIn('data-areas-url="../data/areas.json"', areas_page)
        self.assertIn('data-areas-strings-root="../assets/locales/areas/"', areas_page)
        self.assertIn("assets/areas.js", areas_page)
        self.assertIn('<option value="0">Act 1</option>', areas_page)
        self.assertIn('<option value="87">87+</option>', areas_page)
        self.assertIn('data-avoid-immunity="fire"', areas_page)
        self.assertIn('id="area-card-root"', areas_page)
        self.assertIn("Area Farming Guide", areas_page)
        self.assertIn("Monster Density", areas_page)
        self.assertNotIn("Farm Score", areas_page)
        self.assertNotIn("<th>Score</th>", areas_page)
        self.assertNotIn("<th>Levels</th>", areas_page)
        self.assertNotIn("area-top-tier-filter", areas_page)
        self.assertNotIn("Top-tier capable", areas_page)
        self.assertIn("How This Is Calculated", areas_page)
        self.assertIn("Map size is estimated from layout data", areas_page)
        self.assertIn("Super chest presence is detected", areas_page)
        with open(os.path.join(self.output, "data", "areas.json"), "r", encoding="utf-8") as f:
            area_payload = json.load(f)
        area_rows = area_payload["areas"]
        with open(os.path.join(self.output, "assets", "locales", "areas", "enUS.json"), "r", encoding="utf-8") as f:
            area_strings = json.load(f)
        self.assertEqual("Cold Cave", area_strings[area_rows[0]["name_key"]])
        self.assertTrue(area_rows[0]["has_super_chest"])

        with open(os.path.join(self.output, "reports", "index.html"), "r", encoding="utf-8") as f:
            reports_page = f.read()
        self.assertIn("<h2>BKDiablo vs Retail</h2>", reports_page)
        self.assertIn("<h3>Item Diff</h3>", reports_page)
        self.assertIn("reports/items/retail-bk/", reports_page)

        with open(os.path.join(self.output, "data", "recipes.json"), "r", encoding="utf-8") as f:
            recipes_data = json.load(f)
        with open(os.path.join(self.output, "assets", "locales", "recipes", "enUS.json"), "r", encoding="utf-8") as f:
            recipes_strings = json.load(f)

        with open(os.path.join(self.output, "recipes", "index.html"), "r", encoding="utf-8") as f:
            recipes_page = f.read()
        self.assertIn("Cube recipes, grouped by what they do.", recipes_page)
        self.assertIn('id="recipes-root"', recipes_page)
        self.assertIn('data-recipes-url="../data/recipes.json"', recipes_page)
        self.assertIn("assets/recipes.js", recipes_page)
        overview_hrefs = {card["href"] for card in recipes_data["overview"]["cards"]}
        for expected_href in ("crafting/", "corruptions/", "pierce/", "reforge-upgrade/", "materials/", "raw/"):
            self.assertIn(expected_href, overview_hrefs)

        with open(os.path.join(self.output, "recipes", "crafting", "index.html"), "r", encoding="utf-8") as f:
            crafting_page = f.read()
        self.assertIn("Crafting", crafting_page)
        self.assertIn("assets/recipes.js", crafting_page)
        crafting_texts = " ".join(
            [recipes_strings.get(sec["title_key"], "") for sec in recipes_data["crafting"]["sections"]]
            + [
                recipes_strings.get(row["item_type_key"], "")
                for sec in recipes_data["crafting"]["sections"]
                for row in sec["rows"]
            ]
        )
        for token in ("Blood", "Caster", "Safety", "Hit Power", "Classic", "Tablet", "Ascended", "Weapons", "Belts"):
            self.assertIn(token, crafting_texts)

        with open(os.path.join(self.output, "recipes", "corruptions", "index.html"), "r", encoding="utf-8") as f:
            corruptions_page = f.read()
        self.assertIn("Corruptions", corruptions_page)
        self.assertIn("assets/recipes.js", corruptions_page)
        corr_sections = recipes_data["corruptions"].get("sections") or []
        corr_summaries = [s for sec in corr_sections for s in sec.get("summaries", [])]
        corr_texts = " ".join(
            [recipes_strings.get(s["title_key"], "") for s in corr_summaries]
            + [
                f"{recipes_strings.get(o['chance_key'], '')} {recipes_strings.get(o['label_key'], '')}"
                for s in corr_summaries
                for o in s.get("outcomes", [])
            ]
        )
        for token in ("30%", "70%", "Socketed (1)", "Weapons (Set) + Standard of Heroes", "28%", "42%"):
            self.assertIn(token, corr_texts)
        self.assertNotIn("Any Item (Set) + Standard of Heroes", corr_texts)
        corr_filter_vals = {f["value"] for f in recipes_data["corruptions"].get("filters", [])}
        for absent_tag in ("gloves", "boots", "belts"):
            self.assertNotIn(absent_tag, corr_filter_vals)

        with open(os.path.join(self.output, "recipes", "materials", "index.html"), "r", encoding="utf-8") as f:
            materials_page = f.read()
        self.assertIn("Runes and Materials", materials_page)
        self.assertIn("assets/recipes.js", materials_page)
        mat_texts = " ".join(
            recipes_strings.get(row["description_key"], "")
            for sec in recipes_data["materials"]["sections"]
            for row in sec["rows"]
        )
        self.assertIn("Amn Rune + Amethyst \u2192 Thul Rune", mat_texts)

        with open(os.path.join(self.output, "recipes", "raw", "index.html"), "r", encoding="utf-8") as f:
            raw_recipes_page = f.read()
        self.assertIn("Raw Cube Rows", raw_recipes_page)
        self.assertIn("assets/recipes.js", raw_recipes_page)
        raw_texts = " ".join(
            f"{recipes_strings.get(row['description_key'], '')} "
            + " ".join(recipes_strings.get(k, "") for k in row.get("inputs_keys", []))
            for row in recipes_data["raw"]["rows"]
        )
        self.assertIn("1 amn + standard gem -> thul rune", raw_texts)
        self.assertIn("1 Magic Axe + Blood Crafting Tablet -> Blood Weapon", raw_texts)

        with open(os.path.join(self.output, "data", "recipes-crafting.json"), "r", encoding="utf-8") as f:
            crafting_data = json.load(f)
        self.assertIn("sections", crafting_data)
        self.assertTrue(any(section["family"] == "Blood" for section in crafting_data["sections"]))

        with open(os.path.join(self.output, "misc", "index.html"), "r", encoding="utf-8") as f:
            misc_page = f.read()
        self.assertIn('data-misc-url="../data/misc.json"', misc_page)
        self.assertIn("assets/misc.js", misc_page)
        self.assertIn("Crafting Tablet", misc_page)

        with open(os.path.join(self.output, "gems-runes", "index.html"), "r", encoding="utf-8") as f:
            gems_runes_page = f.read()
        self.assertIn('data-gems-runes-url="../data/gems-runes.json"', gems_runes_page)
        self.assertIn("assets/misc.js", gems_runes_page)
        self.assertIn("Amethyst", gems_runes_page)

        with open(os.path.join(self.output, "data", "misc.json"), "r", encoding="utf-8") as f:
            misc_data = json.load(f)
        with open(os.path.join(self.output, "data", "gems-runes.json"), "r", encoding="utf-8") as f:
            gems_data = json.load(f)
        with open(os.path.join(self.output, "assets", "locales", "misc", "enUS.json"), "r", encoding="utf-8") as f:
            misc_strings = json.load(f)

        misc_keys = {g["category_key"] for g in misc_data["groups"]}
        self.assertIn("crafting", misc_keys)
        self.assertIn("uberm", misc_keys)
        self.assertNotIn("gems", misc_keys)
        self.assertEqual("Crafting", misc_strings["cat.label.crafting"])
        self.assertEqual("Uber Materials", misc_strings["cat.label.uberm"])

        gems_by_cat = {g["category_key"]: g for g in gems_data["groups"]}
        self.assertIn("gems", gems_by_cat)
        self.assertEqual("Gems", misc_strings["cat.label.gems"])
        amethyst = next(m for m in gems_by_cat["gems"]["members"] if m["code"] == "gsw")
        self.assertEqual("Amethyst", misc_strings[amethyst["name_key"]])
        self.assertEqual("Weapons", misc_strings["slot.label.weapon"])
        weapon_slot = next(s for s in amethyst["socket_slots"] if s["slot"] == "weapon")
        self.assertEqual("+3% Faster Cast Rate", misc_strings[weapon_slot["current_fx_key"]])

        with open(os.path.join(self.output, "bestiary", "index.html"), "r", encoding="utf-8") as f:
            bestiary_page = f.read()
        self.assertIn("Changed", bestiary_page)
        self.assertIn("BKDiablo Only", bestiary_page)

        with open(os.path.join(self.output, "mechanics", "index.html"), "r", encoding="utf-8") as f:
            mechanics_page = f.read()
        self.assertIn("Difficulty Scaling", mechanics_page)
        self.assertIn("Experience Curve Changes", mechanics_page)
        self.assertLess(
            mechanics_page.index("Difficulty Scaling"),
            mechanics_page.index("Experience Curve Changes"),
        )
        self.assertNotIn("Skill & Missile Changes", mechanics_page)
        self.assertNotIn("Character, Item, and Economy Systems", mechanics_page)

        with open(os.path.join(self.output, "drops", "index.html"), "r", encoding="utf-8") as f:
            drops_page = f.read()
        with open(os.path.join(self.output, "drops", "sources", "index.html"), "r", encoding="utf-8") as f:
            drop_sources_page = f.read()
        with open(os.path.join(self.output, "references", "index.html"), "r", encoding="utf-8") as f:
            references_page = f.read()
        with open(os.path.join(self.output, "references", "affixes", "index.html"), "r", encoding="utf-8") as f:
            affixes_page = f.read()
        with open(os.path.join(self.output, "references", "automagic", "index.html"), "r", encoding="utf-8") as f:
            automagic_page = f.read()
        with open(os.path.join(self.output, "references", "raw-coverage", "index.html"), "r", encoding="utf-8") as f:
            raw_coverage_page = f.read()
        self.assertIn("Conditional Odds", drops_page)
        self.assertIn('href="../drops/" class="is-active"', drops_page)
        self.assertNotIn('href="../drops/sources/"', drops_page)
        self.assertNotIn("Drop Sources", drops_page)
        self.assertIn('data-drops-filter="set"', drops_page)
        self.assertIn('data-drops-filter="unique"', drops_page)
        self.assertIn('data-drops-url="../data/drop-weights.json"', drops_page)
        self.assertIn('assets/drops.js', drops_page)
        self.assertNotIn("source explorer", drops_page)
        self.assertIn("Drop Sources", drop_sources_page)
        self.assertIn('data-drop-sources-url="../../data/drop-sources.json"', drop_sources_page)
        self.assertIn('assets/drops.js', drop_sources_page)

        with open(os.path.join(self.output, "data", "drop-weights.json"), "r", encoding="utf-8") as f:
            drop_weights_data = json.load(f)
        with open(os.path.join(self.output, "data", "drop-sources.json"), "r", encoding="utf-8") as f:
            drop_sources_data = json.load(f)
        with open(os.path.join(self.output, "assets", "locales", "drops", "enUS.json"), "r", encoding="utf-8") as f:
            drops_strings = json.load(f)

        weight_groups = {g["id"]: g for g in drop_weights_data["groups"]}
        self.assertEqual("Thunder Two", drops_strings[weight_groups["unique-7gm"]["candidates"][1]["name_key"]])
        self.assertEqual("Bright Circlet", drops_strings[weight_groups["set-ci3"]["candidates"][0]["name_key"]])
        self.assertAlmostEqual(95.238, weight_groups["set-ci3"]["candidates"][0]["chance"], places=2)

        by_tc = {row["name"]: row for row in drop_sources_data["rows"]}
        self.assertEqual(2, drop_sources_data["summary"]["total_treasure_classes"])
        self.assertIn("Nested Test", [entry["label_key"] for entry in by_tc["Act Test"]["entries"]])
        self.assertIn("Act Test", [source["name_key"] for source in by_tc["Nested Test"]["sources"]])
        self.assertIn("Cold Beast", [drops_strings.get(source["name_key"], source["name_key"]) for source in by_tc["Act Test"]["sources"]])
        self.assertIn("Practice Boss", [drops_strings.get(source["name_key"], source["name_key"]) for source in by_tc["Act Test"]["sources"]])
        self.assertEqual("Diadem", drops_strings["base.ci3"])
        self.assertEqual("Amethyst", drops_strings["base.gsw"])

        with open(os.path.join(self.output, "data", "references.json"), "r", encoding="utf-8") as f:
            refs_data = json.load(f)
        with open(os.path.join(self.output, "assets", "locales", "references", "enUS.json"), "r", encoding="utf-8") as f:
            refs_strings = json.load(f)

        self.assertIn("References", references_page)
        self.assertIn('id="references-root"', references_page)
        self.assertIn('data-references-url="../data/references.json"', references_page)
        self.assertIn("assets/references.js", references_page)
        self.assertIn("affixes", [e["slug"] for e in refs_data["index_entries"]])
        self.assertIn("automagic", [e["slug"] for e in refs_data["index_entries"]])
        self.assertIn("monster-specials", [e["slug"] for e in refs_data["index_entries"]])

        self.assertIn('id="references-root"', affixes_page)
        self.assertIn("assets/references.js", affixes_page)
        self.assertIn('id="references-root"', automagic_page)
        self.assertIn("assets/references.js", automagic_page)
        self.assertIn('id="references-root"', raw_coverage_page)
        self.assertIn("assets/references.js", raw_coverage_page)

        affix_func_texts = " ".join(
            refs_strings.get(r["name_key"], "")
            for s in refs_data["affixes_by_function"]["sections"]
            for r in s["rows"]
        )
        self.assertNotIn("Piercing Test", affix_func_texts)
        automagic_cards = [
            card
            for s in refs_data["affix_cards_pages"]["automagic"]["sections"]
            for card in s["cards"]
        ]
        automagic_texts = " ".join(
            [refs_strings.get(c["title_key"], "") for c in automagic_cards]
            + [refs_strings.get(p["new_key"], "") for c in automagic_cards for p in c["property_rows"]]
        )
        self.assertIn("Piercing Test", automagic_texts)
        self.assertIn("Piercing Attack", automagic_texts)
        self.assertNotIn("qualityitems.txt", affix_func_texts)
        self.assertEqual("Drop Sources", refs_strings.get(next(r["coverage_key"] for r in refs_data["coverage"]["rows"] if r["table"] == "treasureclassex"), ""))

        for relative_path, expected_text in [
            (os.path.join("bases", "index.html"), "Base Items"),
            (os.path.join("recipes", "index.html"), "Cube Recipes"),
            (os.path.join("bestiary", "index.html"), "Monster Bestiary"),
            (os.path.join("misc", "index.html"), "Materials"),
            (os.path.join("gems-runes", "index.html"), "Gems &amp; Runes"),
            (os.path.join("mechanics", "index.html"), "Mechanics"),
            (os.path.join("drops", "index.html"), "Drops"),
        ]:
            with open(os.path.join(self.output, relative_path), "r", encoding="utf-8") as f:
                page = f.read()
            self.assertIn(expected_text, page)
            self.assertIn('href="../drops/"', page)

        with open(os.path.join(self.output, "bases", "index.html"), "r", encoding="utf-8") as f:
            bases_page = f.read()
        with open(os.path.join(self.output, "data", "bases.json"), "r", encoding="utf-8") as f:
            bases_data = json.load(f)
        with open(os.path.join(self.output, "assets", "locales", "bases", "enUS.json"), "r", encoding="utf-8") as f:
            bases_strings = json.load(f)
        self.assertIn('data-bases-toolbar', bases_page)
        self.assertIn('id="bases-root"', bases_page)
        self.assertIn('data-bases-url="../data/bases.json"', bases_page)
        self.assertIn('data-bases-strings-root="../assets/locales/bases/"', bases_page)
        self.assertIn("assets/bases.js", bases_page)
        self.assertIn('id="base-group-filter"', bases_page)
        self.assertIn('id="base-category-filter"', bases_page)
        self.assertIn('id="base-tier-filter"', bases_page)
        self.assertNotIn("runeword-before-after", bases_page)

        self.assertIn('id="gems-runes-root"', gems_runes_page)
        self.assertIn("assets/misc.js", gems_runes_page)
        self.assertIn('"slot.label.weapon": "Weapons"', gems_runes_page)
        self.assertNotIn("runeword-before-after", gems_runes_page)
        self.assertIn('id="base-min-sockets-filter"', bases_page)
        self.assertIn('id="base-roll-filter"', bases_page)
        self.assertIn('id="base-two-handed-filter"', bases_page)
        self.assertNotIn('id="base-auto-roll-filter"', bases_page)
        self.assertNotIn('id="base-superior-filter"', bases_page)
        self.assertIn('<option value="hamm">Hammer</option>', bases_page)
        self.assertIn('<option value="mele">Melee</option>', bases_page)
        self.assertIn('<option value="normal">Normal</option>', bases_page)
        self.assertIn('<option value="exceptional">Exceptional</option>', bases_page)
        self.assertIn('<option value="elite">Elite</option>', bases_page)
        self.assertIn('<option value="20">20</option>', bases_page)
        self.assertNotIn('<option value="0">0</option>', bases_page)
        self.assertIn('<option value="6">6 sockets</option>', bases_page)
        self.assertNotIn('<option value="7">', bases_page)

        tmaul_members = [m for f in bases_data["families"] for m in f["members"] if m["code"] == "7gm"]
        self.assertEqual(["normal", "exceptional", "elite"], [m["tier_key"] for m in tmaul_members])
        tmaul = tmaul_members[0]
        self.assertEqual("Thunder Maul", bases_strings[tmaul["name_key"]])
        self.assertEqual(6, tmaul["sockets"])
        self.assertEqual(["hamm", "blun", "mele", "weap"], tmaul["type_codes"])
        self.assertEqual(["Hammer", "Blunt", "Melee", "Weapons"], [bases_strings[f"type.{c.lower()}"] for c in tmaul["visible_type_codes"]])
        self.assertTrue(tmaul["two_handed_only"])
        self.assertEqual(20, tmaul["speed"])
        self.assertEqual(85, tmaul["level"])
        self.assertEqual(65, tmaul["level_req"])
        diadem = next(m for f in bases_data["families"] for m in f["members"] if m["code"] == "ci3")
        self.assertEqual(18, diadem["magic_level"])
        tmaul_stats = {row["key"]: row for row in tmaul["comparison"]["stat_rows"]}
        self.assertEqual("33-180", tmaul_stats["two_hand_damage"]["old"])
        self.assertEqual("65-255", tmaul_stats["two_hand_damage"]["new"])
        tmaul_fx = " ".join(bases_strings[k] for k in (*tmaul["inherent_fx_keys"], *tmaul["auto_prefix_fx_keys"], *tmaul["quality_bonus_fx_keys"]))
        self.assertIn("+50% Damage to Undead", tmaul_fx)
        self.assertIn("-5-30% Target Defense", tmaul_fx)
        all_fx_values = " ".join(bases_strings.values())
        self.assertIn("33% Piercing Attack", all_fx_values)
        self.assertIn("Druid", all_fx_values)

    def test_affixes_compare_both_baselines_and_keep_duplicate_tiers(self):
        bt_data = os.path.join(self.root, "bt")
        fields = [
            "Name", "spawnable", "level", "itype1", "itype2", "etype1", "group", "version", "mod1code", "mod1param", "mod1min", "mod1max",
            "mod2code", "mod2min", "mod2max", "frequency", "rare",
        ]

        def tier(name, damage, *, param="", duration="", level="5"):
            return {
                # The game reads item types up to the first empty column, so they start at itype1.
                "Name": name, "spawnable": "1", "level": level, "itype1": "test", "etype1": "amul",
                "group": "333", "version": "100", "frequency": "2", "mod1code": "dmg-pois",
                "mod1param": param, "mod1min": damage, "mod1max": damage,
                "mod2code": "pois-len" if duration else "", "mod2min": duration, "mod2max": duration,
            }

        shared = tier("of Test Venom", "10", param="75")
        for root, rows in (
            (self.game_data, [tier("of Test Venom", "30", duration="75", level="15"), shared, shared, tier("of New Venom", "5")]),
            (self.retail_data, [shared, tier("of Test Venom", "15", param="50", level="15"), tier("of Old Venom", "5")]),
            (bt_data, [shared, tier("of Test Venom", "20", param="50", level="15")]),
        ):
            excel = os.path.join(root, "data", "global", "excel")
            self._write_tsv(excel, "itemtypes.txt", ["Code", "ItemType", "Equiv1"], [
                {"Code": "test", "ItemType": "Test type"},
                {"Code": "old", "ItemType": "Old type"},
                {"Code": "ring", "ItemType": "Ring", "Equiv1": "test"},
                {"Code": "amul", "ItemType": "Amulet", "Equiv1": "test"},
            ])
            self._write_tsv(excel, "misc.txt", ["code", "name", "type", "auto prefix"], [
                {"code": "rin", "name": "Ring", "type": "ring", "auto prefix": "333"},
                {"code": "amu", "name": "Amulet", "type": "amul", "auto prefix": "333"},
            ])
            if root != self.game_data:
                rows[1]["itype2"] = "old"
                if root == self.retail_data:
                    rows[-1]["rare"] = "1"
            else:
                rows[0]["rare"] = "1"
            self._write_tsv(excel, "magicsuffix.txt", fields, rows)
            self._write_tsv(excel, "magicprefix.txt", fields, [
                dict(tier("Test Prefix", "10", param="75"), frequency="0", rare="1"),
            ])
            automatic = next(row for row in rows if row["level"] == "15")
            self._write_tsv(excel, "automagic.txt", fields, [dict(automatic, Name="Test Automatic Roll")])
            self._write_tsv(excel, "properties.txt", ["code", "func1"], [
                {"code": "dmg-pois", "func1": "15"}, {"code": "pois-len", "func1": "1"},
            ])

        generate_wiki(
            self.item_db, self.skill_trees, self.output, old_item_db_dir=self.old_item_db,
            game_data_dir=self.game_data, retail_data_dir=self.retail_data,
            bt_item_db_dir=self.old_item_db, bt_data_dir=bt_data,
        )
        for root, baseline, damage, counterpart in (
            (self.output, "Retail", 15, "../../compare-bt/references/affixes/index.html"),
            (os.path.join(self.output, "compare-bt"), "BTDiablo", 20, "../../../references/affixes/index.html"),
        ):
            with open(os.path.join(root, "references", "affixes", "cards", "index.html"), encoding="utf-8") as handle:
                html = handle.read()
            with open(os.path.join(root, "data", "references.json"), encoding="utf-8") as handle:
                refs_data = json.load(handle)
            with open(os.path.join(self.output, "assets", "locales", "references", "enUS.json"), encoding="utf-8") as handle:
                refs_strings = json.load(handle)

            card_counterpart = "../" + counterpart.replace("/affixes/", "/affixes/cards/")
            self.assertIn(f'href="{card_counterpart}" data-comparison-link', html)
            self.assertIn('data-affix-view="cards"', html)
            self.assertIn(f'data-old-label="{baseline}"', html)
            self.assertIn('data-new-label="BKDiablo"', html)
            self.assertIn('id="references-root"', html)
            self.assertIn("<h1>Affix Cards</h1>", html)
            self.assertIn('references/affixes/?view=function', html)
            with open(os.path.join(root, "references", "affixes", "index.html"), encoding="utf-8") as handle:
                default_page = handle.read()
            self.assertIn('data-affix-view="function" data-affix-default-entry', default_page)
            self.assertIn('data-search-filter-control="affixKind"', default_page)
            self.assertIn('references/affixes/cards/?view=cards', default_page)
            self.assertNotIn('data-affix-index=', default_page)
            self.assertNotIn("data-comparison-link", default_page)
            with open(os.path.join(root, "references", "affixes-by-function", "index.html"), encoding="utf-8") as handle:
                function_page = handle.read()
            self.assertIn("<h1>Affixes by Function</h1>", function_page)
            self.assertIn('id="references-root"', function_page)
            self.assertNotIn("data-comparison-link", function_page)
            self.assertIn('<option value="prefix">Prefixes</option>', function_page)
            self.assertIn('<option value="suffix">Suffixes</option>', function_page)
            self.assertIn('id="affix-rare-filter" type="checkbox"', function_page)

            # Automagic: the function view is the default entry, cards move to automagic/cards/.
            with open(os.path.join(root, "references", "automagic", "index.html"), encoding="utf-8") as handle:
                automagic_default = handle.read()
            self.assertIn('data-reference-slug="automagic-by-function"', automagic_default)
            self.assertIn('data-affix-view="function" data-affix-default-entry', automagic_default)
            self.assertIn('references/automagic/cards/?view=cards', automagic_default)
            self.assertNotIn('data-search-filter-control="affixKind"', automagic_default)
            self.assertIn('href="../../references/automagic/" class="is-active"', automagic_default)
            self.assertTrue(os.path.isfile(os.path.join(root, "references", "automagic", "cards", "index.html")))
            self.assertFalse(os.path.exists(os.path.join(root, "references", "automagic-by-function")))
            self.assertIn("automagic_by_function", refs_data)

            af = refs_data["affixes_by_function"]
            self.assertEqual(1, len(af["sections"]))
            poison_sec = af["sections"][0]
            self.assertEqual("Poison Damage", refs_strings.get(poison_sec["title_key"]))
            self.assertEqual(["Suffix"], sorted({r["kind"] for r in poison_sec["rows"]}))
            fn_excludes = [refs_strings.get(k, "") for r in poison_sec["rows"] for k in r["excludes_keys"]]
            self.assertIn("Amulet (amul)", fn_excludes)
            self.assertEqual({"test": "Test type (test)"}, {it["code"]: refs_strings.get(it["label_key"], "") for it in af["item_types"]})
            self.assertEqual(1, sum(1 for r in poison_sec["rows"] if r["can_roll_on_rares"]))
            self.assertEqual(3, sum(1 for r in poison_sec["rows"] if not r["can_roll_on_rares"]))
            fn_names = [refs_strings.get(r["name_key"], "") for r in poison_sec["rows"]]
            self.assertNotIn("of Old Venom", fn_names)
            self.assertNotIn("Test Prefix", fn_names)

            with open(os.path.join(root, "data", "references-affixes-by-function.json"), encoding="utf-8") as handle:
                poison, = json.load(handle)["sections"]
            self.assertEqual("Poison Damage", poison["title"])
            self.assertEqual(
                [5, 5, 5, 15],
                [int(row["level"]) for row in poison["rows"]],
            )
            self.assertIn('id="affix-changes-filter"', html)
            self.assertIn('id="affix-rare-filter"', html)
            self.assertIn('id="affix-disabled-filter"', html)

            affixes_bundle = refs_data["affix_cards_pages"]["affixes"]
            all_affix_cards = [c for sec in affixes_bundle["sections"] for c in sec["cards"]]
            venom_cards = [
                c for c in all_affix_cards
                if c["family"] == "magicsuffix" and refs_strings.get(c["title_key"]) == "of Test Venom"
            ]
            self.assertEqual(3, len(venom_cards))
            for roll, status in zip(venom_cards, ("changed", "unchanged", "added")):
                self.assertEqual(status, roll["status"])
                stats_text = " ".join(refs_strings.get(r["new_key"], "") or refs_strings.get(r["old_key"], "") for r in roll["stat_rows"])
                props_text = " ".join(refs_strings.get(r["new_key"], "") or refs_strings.get(r["old_key"], "") for r in roll["property_rows"])
                self.assertIn("Affix level", stats_text)
                self.assertIn("poison damage", props_text.lower())
                self.assertNotIn("Group 333", stats_text)
                self.assertNotIn("Version 100", stats_text)
            affix_type_codes = [it["code"] for it in affixes_bundle["item_types"]]
            self.assertEqual(1, affix_type_codes.count("test"))
            self.assertIn("old", affix_type_codes)
            self.assertNotIn("amul", affix_type_codes)
            self.assertNotIn("ring", affix_type_codes)
            with open(os.path.join(root, "data", "references-affixes.json"), encoding="utf-8") as handle:
                prefix, suffix, *_ = json.load(handle)["sections"]
            self.assertEqual("Unchanged", prefix["comparison_rows"][0]["status"])
            settings = prefix["comparison_rows"][0]["new"][0]["settings"]
            self.assertIn("Disabled (zero weight)", settings)
            self.assertNotIn("Can roll on rares", settings)
            disabled, = affix_card_contexts(prefix["comparison_rows"][0])
            self.assertFalse(disabled["affix_spawnable"])
            affixes = {row["label"]: row for row in suffix["comparison_rows"]}
            self.assertEqual("Added", affixes["of New Venom"]["status"])
            self.assertEqual("Changed", affixes["of Test Venom"]["status"])
            self.assertEqual([True, False, True], [tier["changed"] for tier in affixes["of Test Venom"]["new"]])
            self.assertEqual({"test": "Test type (test)"}, affixes["of Test Venom"]["new"][0]["item_types"])
            changed, shared, added = affix_card_contexts(affixes["of Test Venom"])
            self.assertEqual("old|test", changed["item_type"])
            self.assertTrue(changed["affix_spawnable"])
            self.assertEqual("test", changed["rare_item_types"])
            self.assertEqual("test", shared["item_type"])
            self.assertIsNone(shared["rare_item_types"])
            self.assertNotIn("Old type", shared["search_text"])
            expected_old_poison = (damage * 50 + 128) // 256
            self.assertIn({
                "old": f"+{expected_old_poison} poison damage over 2 seconds",
                "new": "+9 poison damage over 3 seconds",
                "status": "changed",
            }, changed["property_rows"])
            self.assertIn({"old": "Affix level 15", "new": "Affix level 15", "status": "same"}, changed["stat_rows"])
            self.assertTrue(all(row["status"] == "same" for row in shared["stat_rows"] + shared["property_rows"]))
            self.assertTrue(all(row["status"] == "added" for row in added["stat_rows"] + added["property_rows"]))
            if baseline == "Retail":
                self.assertEqual("Removed", affixes["of Old Venom"]["status"])
                removed, = affix_card_contexts(affixes["of Old Venom"])
                self.assertIsNone(removed["rare_item_types"])
                self.assertTrue(removed["affix_spawnable"])

            with open(os.path.join(root, "references", "automagic", "cards", "index.html"), encoding="utf-8") as handle:
                automagic_html = handle.read()
            self.assertIn('<h1>Automagic</h1>', automagic_html)
            self.assertIn('data-affix-index="automagic rolls"', automagic_html)
            self.assertIn('id="affix-disabled-filter"', automagic_html)
            self.assertIn('id="affix-rare-filter"', automagic_html)
            self.assertIn('id="references-root"', automagic_html)
            self.assertIn(f'data-old-label="{baseline}"', automagic_html)
            self.assertIn(f'href="../{counterpart.replace("/affixes/", "/automagic/cards/")}" data-comparison-link', automagic_html)
            auto_bundle = refs_data["affix_cards_pages"]["automagic"]
            auto_type_codes = {it["code"] for it in auto_bundle["item_types"]}
            self.assertIn("test", auto_type_codes)
            self.assertIn("old", auto_type_codes)
            affix_card_titles = [refs_strings.get(c["title_key"], "") for c in all_affix_cards]
            self.assertNotIn("Test Automatic Roll", affix_card_titles)
            with open(os.path.join(root, "data", "references-automagic.json"), encoding="utf-8") as handle:
                automatic = json.load(handle)["sections"][0]["comparison_rows"][0]
            self.assertIn({
                "old": f"+{expected_old_poison} poison damage over 2 seconds",
                "new": "+9 poison damage over 3 seconds",
                "status": "changed",
            }, affix_card_contexts(automatic)[0]["property_rows"])

    def test_stale_files_are_removed(self):
        os.makedirs(self.output, exist_ok=True)
        # A previous build leaves the ownership marker behind.
        with open(os.path.join(self.output, ".bt-bkdiff-output"), "w", encoding="utf-8") as f:
            f.write("")
        stale_path = os.path.join(self.output, "stale.html")
        with open(stale_path, "w", encoding="utf-8") as f:
            f.write("stale")
        self._generate()
        self.assertFalse(os.path.exists(stale_path))

    def test_runewords_sets_and_drop_weights_localize_names_with_stable_ids(self):
        self._write_json(
            self.game_data,
            "data/local/lng/strings/item-names.json",
            [
                {"Key": "7gm", "enUS": "Localized Thunder Maul"},
                {"Key": "McAuley's Folly", "enUS": "Sander's Folly"},
                {"Key": "Mindrend", "enUS": "Skull Splitter"},
                {"Key": "Thunder One", "enUS": "천둥 망치"},
                {"Key": "Aldur's Gauntlet", "enUS": "Aldur's Rhythm"},
            ],
        )
        excel_root = os.path.join(self.game_data, "data", "global", "excel")
        retail_excel = os.path.join(self.retail_data, "global", "excel")
        sets_row = [{"index": "McAuley's Folly", "name": "McAuley's Folly", "version": "0"}]
        self._write_tsv(excel_root, "sets.txt", ["index", "name", "version"], sets_row)
        self._write_tsv(retail_excel, "sets.txt", ["index", "name", "version"], sets_row)
        self._write_tsv(
            excel_root,
            "uniqueitems.txt",
            ["index", "code", "*ItemName", "rarity", "lvl", "lvl req", "spawnable"],
            [
                {"index": "Mindrend", "code": "7gm", "*ItemName": "Thunder Maul", "rarity": "3", "lvl": "85", "lvl req": "70", "spawnable": "1"},
                {"index": "Thunder One", "code": "7gm", "*ItemName": "Thunder Maul", "rarity": "1", "lvl": "90", "lvl req": "80", "spawnable": "1"},
            ],
        )
        self._write_tsv(
            excel_root,
            "setitems.txt",
            ["index", "set", "item", "*ItemName", "rarity", "lvl", "lvl req", "spawnable"],
            [
                {"index": "Aldur's Gauntlet", "set": "McAuley's Folly", "item": "ci3", "*ItemName": "Diadem", "rarity": "20", "lvl": "40", "lvl req": "30", "spawnable": "1"},
                {"index": "Dim Circlet", "set": "McAuley's Folly", "item": "ci3", "*ItemName": "Diadem", "rarity": "1", "lvl": "80", "lvl req": "65", "spawnable": "1"},
            ],
        )
        self._write_json(
            self.item_db,
            "sets/normal/swords.json",
            [
                {
                    "id": "McAuley's Boots",
                    "display_name": "Sander's Riprap",
                    "base_item": "Diadem",
                    "item_type": "Helm",
                    "lvl_req": "20",
                    "raw_row": {"set": "McAuley's Folly", "item": "ci3", "lvl": "20"},
                    "properties": [{"code": "dex", "param": "", "resolved_text": "+10 to Dexterity"}],
                }
            ],
        )
        self._write_json(
            self.item_db,
            "runewords/weapons.json",
            [
                {
                    "id": "Runeword56",
                    "name": "Revenge",
                    "runes": ["Tal Rune", "Eth Rune"],
                    "base_items": ["Helm"],
                    "raw_row": {"Rune1": "r07", "Rune2": "r05"},
                    "properties": [{"code": "dmg", "param": "", "resolved_text": "+10% Enhanced Damage"}],
                    "rune_properties": [],
                },
                {
                    "id": "Runeword185",
                    "name": "Revenge",
                    "runes": ["Tal Rune", "Eth Rune"],
                    "base_items": ["Helm"],
                    "raw_row": {"Rune1": "r07", "Rune2": "r05"},
                    "properties": [{"code": "dmg", "param": "", "resolved_text": "+20% Enhanced Damage"}],
                    "rune_properties": [],
                },
            ],
        )
        self._write_json(
            self.old_item_db,
            "runewords/weapons.json",
            [
                {
                    "id": "Runeword185",
                    "name": "Revenge",
                    "runes": ["Tal Rune", "Eth Rune"],
                    "base_items": ["Helm"],
                    "raw_row": {"Rune1": "r07", "Rune2": "r05"},
                    "properties": [{"code": "dmg", "param": "", "resolved_text": "+20% Enhanced Damage"}],
                    "rune_properties": [],
                }
            ],
        )

        generator = WikiGenerator(
            self.item_db,
            self.skill_trees,
            self.output,
            old_item_db_dir=self.old_item_db,
            old_label="Retail",
            new_label="BKDiablo",
            game_data_dir=self.game_data,
            retail_data_dir=self.retail_data,
        )
        site = generator.build_site()
        generator.generate()

        pages_by_kind = {page["kind"]: page for page in site["pages"]}
        runeword_rows = pages_by_kind["runewords_index"]["payload"]["runewords_data"]["runewords"]
        self.assertEqual(["added", "unchanged"], sorted(row["status"] for row in runeword_rows))

        with open(os.path.join(self.output, "data", "items.json"), "r", encoding="utf-8") as f:
            items_data = json.load(f)
        with open(os.path.join(self.output, "data", "sets.json"), "r", encoding="utf-8") as f:
            sets_data = json.load(f)
        with open(os.path.join(self.output, "assets", "locales", "items", "enUS.json"), "r", encoding="utf-8") as f:
            items_strings = json.load(f)
        set_entry = next(
            entry for entry in items_data["families"]["set"]
            if items_strings.get(entry["name_key"], entry["fallback_name"]) == "Sander's Riprap"
        )
        self.assertEqual("sets/#mcauleys-folly", set_entry["href"])
        self.assertEqual("Sander's Folly", items_strings[set_entry["set_name_key"]])
        set_row = next(r for r in set_entry["comparison"]["stat_rows"] if r["key"] == "set")
        self.assertEqual("Sander's Folly", items_strings[set_row["new_key"]])

        mc_set = next(s for s in sets_data["sets"] if s["anchor"] == "mcauleys-folly")
        self.assertEqual("Sander's Folly", items_strings[mc_set["name_key"]])
        self.assertIn("mcauleys-folly-mcauleys-boots", [m["set_anchor"] for m in mc_set["members"]])

        with open(os.path.join(self.output, "data", "drop-weights.json"), "r", encoding="utf-8") as f:
            drop_groups = {group["id"]: group for group in json.load(f)["groups"]}
        with open(os.path.join(self.output, "assets", "locales", "drops", "enUS.json"), "r", encoding="utf-8") as f:
            drops_strings = json.load(f)
        unique_group = drop_groups["unique-7gm"]
        set_group = drop_groups["set-ci3"]
        self.assertEqual("Localized Thunder Maul", drops_strings[unique_group["base_name_key"]])
        self.assertEqual("Diadem", drops_strings[set_group["base_name_key"]])
        self.assertEqual(
            [("Mindrend", "Skull Splitter"), ("Thunder One", "천둥 망치")],
            [(cand["id"], drops_strings[cand["name_key"]]) for cand in unique_group["candidates"]],
        )
        self.assertEqual(
            [("Aldur's Gauntlet", "Aldur's Rhythm"), ("Dim Circlet", "Dim Circlet")],
            [(cand["id"], drops_strings[cand["name_key"]]) for cand in set_group["candidates"]],
        )

    def test_item_icon_exporter_derives_hd_sprite_tier_from_excel_tables(self):
        root = os.path.join(self.root, "sprite_tier_test")
        game_data = os.path.join(root, "game")
        excel_dir = os.path.join(game_data, "data", "global", "excel")
        out_dir = os.path.join(root, "out")
        os.makedirs(excel_dir, exist_ok=True)
        self._write_tsv(
            excel_dir,
            "weapons.txt",
            ["name", "code", "normcode", "ubercode", "ultracode"],
            [
                {"name": "Alpha Sword", "code": "a01", "normcode": "a01", "ubercode": "b02", "ultracode": "c03"},
                {"name": "Beta Sword", "code": "b02", "normcode": "a01", "ubercode": "b02", "ultracode": "c03"},
                {"name": "Gamma Sword", "code": "c03", "normcode": "a01", "ubercode": "b02", "ultracode": "c03"},
                {"name": "Short Staff", "code": "sst", "normcode": "sst", "ubercode": "8ss", "ultracode": "6ss"},
                {"name": "Jo Staff", "code": "8ss", "normcode": "sst", "ubercode": "8ss", "ultracode": "6ss"},
                {"name": "Walking Stick", "code": "6ss", "normcode": "sst", "ubercode": "8ss", "ultracode": "6ss"},
            ],
        )
        self._write_json(
            game_data,
            "data/hd/items/uniques.json",
            [{"Test Sprite Blade": {"normal": "weapon/norm_blade", "uber": "weapon/uber_blade", "ultra": "weapon/ultra_blade"}}],
        )

        def write_colored_sprite(rel_path: str, rgba: bytes):
            full = os.path.join(game_data, rel_path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            header = bytearray(40)
            header[:4] = b"SpA1"
            header[6:8] = (2).to_bytes(2, "little")
            header[8:10] = (2).to_bytes(2, "little")
            header[12:16] = (2).to_bytes(4, "little")
            with open(full, "wb") as f:
                f.write(bytes(header) + (rgba * 4))

        write_colored_sprite("data/hd/global/ui/items/weapon/weapon/norm_blade.sprite", b"\xff\x00\x00\xff")
        write_colored_sprite("data/hd/global/ui/items/weapon/weapon/uber_blade.sprite", b"\x00\xff\x00\xff")
        write_colored_sprite("data/hd/global/ui/items/weapon/weapon/ultra_blade.sprite", b"\x00\x00\xff\xff")

        exporter = ItemIconExporter(
            WikiOutputWriter(out_dir),
            game_data_dir=game_data,
            retail_data_dir=os.path.join(root, "missing_retail"),
        )
        self.assertEqual("normal", exporter._item_code_tier("a01"))
        self.assertEqual("uber", exporter._item_code_tier("b02"))
        self.assertEqual("ultra", exporter._item_code_tier("c03"))
        self.assertEqual("normal", exporter._item_code_tier("sst"))
        self.assertEqual("uber", exporter._item_code_tier("8ss"))
        self.assertEqual("ultra", exporter._item_code_tier("6ss"))

        norm_icon = exporter.export_icon(output_key="unique-Test Sprite Blade", item_code="a01", quality_family="unique", quality_key="Test Sprite Blade")
        uber_icon = exporter.export_icon(output_key="unique-Test Sprite Blade", item_code="b02", quality_family="unique", quality_key="Test Sprite Blade")
        # Separate quality keys verify distinct PNG payloads are chosen by base tier rather than cached output_key.
        norm_bytes_path = os.path.join(out_dir, norm_icon)
        uber_Direct = exporter.export_icon("test-sprite-uber-b02", item_code="b02", quality_family="unique", quality_key="Test Sprite Blade")
        ultra_Direct = exporter.export_icon("test-sprite-ultra-c03", item_code="c03", quality_family="unique", quality_key="Test Sprite Blade")
        with open(norm_bytes_path, "rb") as f1, open(os.path.join(out_dir, uber_Direct), "rb") as f2, open(os.path.join(out_dir, ultra_Direct), "rb") as f3:
            b_norm, b_uber, b_ultra = f1.read(), f2.read(), f3.read()
        self.assertNotEqual(b_norm, b_uber)
        self.assertNotEqual(b_norm, b_ultra)
        self.assertNotEqual(b_uber, b_ultra)
        self.assertTrue(uber_icon)

    def test_bases_page_dynamic_sockets_and_localization_in_kokr(self):
        root = os.path.join(self.root, "kokr_bases")
        game_data = os.path.join(root, "game")
        retail_data = os.path.join(root, "retail")
        excel_dir = os.path.join(game_data, "data", "global", "excel")
        strings_dir = os.path.join(game_data, "data", "local", "lng", "strings")
        os.makedirs(excel_dir, exist_ok=True)
        os.makedirs(strings_dir, exist_ok=True)
        os.makedirs(os.path.join(retail_data, "global", "excel"), exist_ok=True)

        self._write_tsv(
            excel_dir,
            "itemtypes.txt",
            ["ItemType", "Code", "Equiv1", "Equiv2", "StorePage", "UICategory", "RunewordCategory1", "RunewordCategory2", "MaxSockets1", "MaxSockets2", "MaxSockets3"],
            [
                {"ItemType": "Weapon", "Code": "weap", "StorePage": "weap", "RunewordCategory1": "r_mis", "RunewordCategory2": "r_mel"},
                {"ItemType": "Melee Weapon", "Code": "mele", "Equiv1": "weap", "StorePage": "weap", "RunewordCategory1": "r_mel"},
                {"ItemType": "Blunt", "Code": "blun", "Equiv1": "mele", "StorePage": "weap", "RunewordCategory1": "r_mel"},
                {"ItemType": "Mace", "Code": "mace", "Equiv1": "blun", "StorePage": "weap", "UICategory": "maces", "MaxSockets1": "8", "MaxSockets2": "8", "MaxSockets3": "8"},
            ],
        )
        self._write_tsv(
            excel_dir,
            "weapons.txt",
            ["name", "namestr", "code", "type", "level", "levelreq", "mindam", "maxdam", "reqstr", "reqdex", "gemsockets", "normcode", "ubercode", "ultracode", "speed", "durability"],
            [
                {"name": "Mace", "namestr": "mac", "code": "mac", "type": "mace", "level": "8", "levelreq": "1", "mindam": "3", "maxdam": "10", "gemsockets": "2", "normcode": "mac", "ubercode": "9ma", "ultracode": "7ma", "speed": "-25", "durability": "60"},
                {"name": "Flanged Mace", "namestr": "9ma", "code": "9ma", "type": "mace", "level": "30", "levelreq": "25", "mindam": "15", "maxdam": "23", "gemsockets": "4", "normcode": "mac", "ubercode": "9ma", "ultracode": "7ma", "speed": "0", "durability": "60"},
                {"name": "Reinforced Mace", "namestr": "7ma", "code": "7ma", "type": "mace", "level": "60", "levelreq": "47", "mindam": "41", "maxdam": "49", "gemsockets": "8", "normcode": "mac", "ubercode": "9ma", "ultracode": "7ma", "speed": "15", "durability": "60"},
            ],
        )
        self._write_tsv(excel_dir, "armor.txt", ["name", "code", "type"], [])
        self._write_tsv(excel_dir, "automagic.txt", ["Name", "group"], [])
        self._write_tsv(excel_dir, "qualityitems.txt", ["mod1code"], [])
        self._write_tsv(excel_dir, "properties.txt", ["code", "func1", "stat1"], [{"code": "dmg-undead", "func1": "1", "stat1": "item_undeaddamage_percent"}])
        self._write_tsv(excel_dir, "itemstatcost.txt", ["Stat", "descpriority", "descfunc", "descval", "descstrpos", "descstrneg"], [
            {"Stat": "item_undeaddamage_percent", "descpriority": "108", "descfunc": "19", "descval": "", "descstrpos": "ModStr4f", "descstrneg": "ModStr4f"},
        ])
        self._write_json(strings_dir, "item-names.json", [
            {"Key": "mac", "koKR": "철퇴"},
            {"Key": "9ma", "koKR": "플랜지드 메이스"},
            {"Key": "7ma", "koKR": "레인포스드 메이스"},
            {"Key": "maces", "koKR": "철퇴"},
            {"Key": "r_mel", "koKR": "근접"},
            {"Key": "StrGemX3", "koKR": "무기:"},
        ])
        self._write_json(strings_dir, "item-modifiers.json", [
            {"Key": "ModStr4f", "koKR": "언데드에게 주는 피해 %+d%%"},
        ])
        self._write_json(strings_dir, "ui.json", [
            {"Key": "LootFilterNormalQuality", "koKR": "보통"},
            {"Key": "LootFilterExceptionalQuality", "koKR": "특급"},
            {"Key": "LootFilterEliteQuality", "koKR": "정예"},
        ])

        from d2lib.repository import D2Repository

        out_dir = os.path.join(root, "out")
        builder = WikiContentBuilder("", "", out_dir, game_data_dir=game_data, retail_data_dir=retail_data, locale="koKR")
        builder._repo = D2Repository(game_data, locale="koKR")
        builder._retail_repo = D2Repository(retail_data, locale="koKR")
        from d2lib.services.item_types import ItemTypeTaxonomy
        from d2lib.wiki.renderers import HtmlWikiRenderer
        builder._taxonomy = ItemTypeTaxonomy(builder._repo)
        builder._history = {"items": {}}
        builder._history_aliases = {}
        builder._write_bases_pages()
        bases_page_dto = next(p for p in builder.site["pages"] if p["output_path"] == "bases/index.html")
        ko_bases = HtmlWikiRenderer().render_page(bases_page_dto, builder.site)
        self.assertIn('<option value="normal">보통</option>', ko_bases)
        self.assertIn('<option value="exceptional">특급</option>', ko_bases)
        self.assertIn('<option value="elite">정예</option>', ko_bases)
        self.assertIn('<option value="-25">-25</option>', ko_bases)
        self.assertIn('<option value="0">0</option>', ko_bases)
        self.assertIn('<option value="15">15</option>', ko_bases)
        self.assertIn('<option value="8">8 홈</option>', ko_bases)
        bases_strings = builder.site["domain_strings"]["bases"]
        self.assertEqual("보통", bases_strings["tier.normal"])
        self.assertEqual("특급", bases_strings["tier.exceptional"])
        self.assertEqual("정예", bases_strings["tier.elite"])
        self.assertIn("언데드에게 주는 피해 +50%", bases_strings.values())
        files_ko = {df["relative_path"]: df["content"] for df in builder.site["data_files"]}
        bases_data = json.loads(files_ko["data/bases.json"])
        members = [m for fam in bases_data["families"] for m in fam["members"]]
        self.assertTrue(any(m["tier_key"] == "normal" and m["speed"] == -25 for m in members))
        self.assertTrue(any(m["tier_key"] == "elite" and m["speed"] == 15 for m in members))

    def test_items_index_perf_seo_and_a11y_attributes(self):
        from d2lib.wiki.renderers import WikiRenderer

        renderer = WikiRenderer()
        items_html = renderer.render(
            "items_index.html",
            title="Items",
            site_root="../",
            old_label="Retail",
            new_label="BKDiablo",
            family_counts={"unique": 1, "set": 0, "runeword": 0},
            item_groups=[],
            drop_level_breakpoints=[1, 45],
            items_strings_json="{}",
        )
        # SEO meta description + non-blocking font preload + deferred scripts
        self.assertIn('<meta name="description"', items_html)
        self.assertIn('<link rel="preload" as="style" href="https://fonts.googleapis.com/', items_html)
        self.assertIn('site.js?v=20261224-nav1" defer></script>', items_html)
        self.assertIn('assets/items.js', items_html)
        self.assertIn('data-items-url="../data/items.json"', items_html)
        self.assertNotIn("<noscript><details>", items_html)
        # Accessibility: sequential heading hierarchy & labeled filter selects
        self.assertNotIn("<h4>", items_html)
        self.assertIn('<label class="filter-heading" for="item-group-filter">', items_html)
        self.assertIn('<label class="filter-heading" for="item-type-filter">', items_html)
        self.assertIn('<label class="filter-heading" for="item-drop-level-filter">', items_html)

    def test_retail_excel_discovery_and_cwd_relative_cli_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            retail_root = os.path.join(tmp, "retail")
            os.makedirs(os.path.join(retail_root, "global", "excel"), exist_ok=True)
            with open(os.path.join(retail_root, "global", "excel", "uniqueitems.txt"), "w", encoding="utf-8") as handle:
                handle.write("index\tcode\n")
            with open(os.path.join(retail_root, "global", "excel", "armor.txt"), "w", encoding="utf-8") as handle:
                handle.write("name\tcode\n")

            from d2lib.wiki.generator import WikiContentBuilder
            from cli.generate_wiki import _resolve_cli_path

            builder = WikiContentBuilder(None, "", os.path.join(tmp, "out"), game_data_dir=retail_root, retail_data_dir=retail_root)
            self.assertEqual(["armor", "uniqueitems"], builder._available_excel_tables())

            fake_repo = os.path.join(tmp, "repo")
            # Explicit relative path resolves against CWD, not scripts_root
            self.assertEqual(
                os.path.normpath(os.path.abspath("data/retail")),
                _resolve_cli_path("data/retail", "data/retail", fake_repo),
            )
            # Omitted CLI arg falls back to repo_root/default_rel
            self.assertEqual(
                os.path.normpath(os.path.join(fake_repo, "data/retail")),
                _resolve_cli_path(None, "data/retail", fake_repo),
            )



if __name__ == "__main__":
    unittest.main()

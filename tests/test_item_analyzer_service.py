import os
import sys
import unittest


SCRIPT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from d2lib.services import BaseItemAnalyzerService, ItemAnalyzerService, SkillAnalyzerService


class FakeRepo:
    def __init__(self):
        self.tables = {
            "armor": [],
            "weapons": [],
            "misc": [],
            "itemtypes": [
                {"Code": "mele", "ItemType": "Melee Weapon", "RunewordCategory1": "r_mel"},
                {"Code": "helm", "ItemType": "Merc Equip", "RunewordCategory1": "r_hel"},
            ],
            "sets": [],
            "gems": [
                {
                    "code": "r30",
                    "weaponMod1Code": "crush",
                    "weaponMod1Param": "",
                    "weaponMod1Min": "20",
                    "weaponMod1Max": "20",
                    "weaponMod2Code": "addxp",
                    "weaponMod2Param": "",
                    "weaponMod2Min": "2",
                    "weaponMod2Max": "2",
                },
                {
                    "code": "r03",
                    "weaponMod1Code": "mana-kill",
                    "weaponMod1Param": "",
                    "weaponMod1Min": "2",
                    "weaponMod1Max": "2",
                },
            ],
        }
        self.strings = {
            "r30": "•••Ber Rune (30)•••",
            "r30l": "Ber",
            "r03": "Tir Rune (3)",
            "r03l": "Tir",
            "melee weapon": "Melee Weapon",
            "merc equip": "Merc Equip",
            "r_hel": "Helm",
        }

    def get_excel_table(self, table_name):
        return self.tables.get(table_name, [])

    def get_string(self, key):
        return self.strings.get(str(key).lower(), key)


class FakeResolver:
    def resolve_property(self, code, param, min_val, max_val):
        return {
            "code": code,
            "param": param,
            "min_val": min_val,
            "max_val": max_val,
            "resolved_text": {
                "crush": "20% Chance of Crushing Blow",
                "addxp": "+2% to Experience Gained",
                "mana-kill": "+2 to Mana after each Kill",
            }.get(code, ""),
        }


class TestItemAnalyzerService(unittest.TestCase):
    def test_runewords_use_clean_short_rune_names(self):
        analyzer = ItemAnalyzerService(FakeRepo(), FakeResolver())
        runeword = analyzer.analyze_runeword(
            {
                "*Rune Name": "Practice",
                "Rune1": "r30",
                "Rune2": "r03",
                "itype1": "mele",
            }
        )

        self.assertEqual(["Ber", "Tir"], runeword["runes"])
        self.assertEqual(
            [
                {
                    "rune": "Ber",
                    "socket_group": "weapon",
                    "properties": [
                        {
                            "code": "crush",
                            "param": "",
                            "min_val": "20",
                            "max_val": "20",
                            "resolved_text": "20% Chance of Crushing Blow",
                        },
                        {
                            "code": "addxp",
                            "param": "",
                            "min_val": "2",
                            "max_val": "2",
                            "resolved_text": "+2% to Experience Gained",
                        },
                    ],
                },
                {
                    "rune": "Tir",
                    "socket_group": "weapon",
                    "properties": [
                        {
                            "code": "mana-kill",
                            "param": "",
                            "min_val": "2",
                            "max_val": "2",
                            "resolved_text": "+2 to Mana after each Kill",
                        }
                    ],
                },
            ],
            runeword["rune_properties"],
        )

    def test_runeword_base_items_normalize_merc_equip_to_helm(self):
        analyzer = ItemAnalyzerService(FakeRepo(), FakeResolver())
        runeword = analyzer.analyze_runeword(
            {
                "*Rune Name": "Practice",
                "Rune1": "r30",
                "itype1": "helm",
            }
        )

        self.assertEqual(["Helm"], runeword["base_items"])
        self.assertNotIn("Merc Equip", runeword["base_items"])

    def test_base_item_and_skill_services_derive_localized_classes_from_charstats(self):
        repo = FakeRepo()
        repo.tables.update({
            "charstats": [
                {"class": "Sorceress"},
                {"class": "Expansion"},
                {"class": "Cleric"},
            ],
            "itemtypes": [
                {"Code": "cace", "ItemType": "Mace", "Class": "cle", "StaffMods": "cle"},
                {"Code": "orb", "ItemType": "Orb", "Class": "sor", "StaffMods": "sor"},
                {"Code": "unk", "ItemType": "Relic", "Class": "xyz", "StaffMods": "xyz"},
            ],
            "weapons": [
                {"name": "Cleric Mace", "namestr": "Cleric Mace", "code": "c1", "type": "cace", "normcode": "c1", "ubercode": "c1", "ultracode": "c1", "mindam": "2", "maxdam": "5", "gemsockets": "2"},
                {"name": "Sorceress Orb", "namestr": "Sorceress Orb", "code": "o1", "type": "orb", "normcode": "o1", "ubercode": "o1", "ultracode": "o1", "mindam": "1", "maxdam": "3", "gemsockets": "1"},
                {"name": "Mystery Relic", "namestr": "Mystery Relic", "code": "u1", "type": "unk", "normcode": "u1", "ubercode": "u1", "ultracode": "u1", "mindam": "1", "maxdam": "2", "gemsockets": "1"},
            ],
            "skills": [
                {"skill": "Smite Evil", "charclass": "cle", "skilldesc": "smite"},
                {"skill": "Fireball", "charclass": "sor", "skilldesc": "fball"},
            ],
            "skilldesc": [
                {"skilldesc": "smite", "str name": "Smite Evil"},
                {"skilldesc": "fball", "str name": "Fireball"},
            ],
        })
        repo.strings.update({
            "sorceress": "원소술사",
            "cleric": "Kleriker",
        })

        families = {family["name"]: family["members"][0] for family in BaseItemAnalyzerService(repo, FakeResolver()).analyze_base_items()}
        self.assertEqual("Kleriker", families["Cleric Mace"]["class_restriction"])
        self.assertEqual("Kleriker", families["Cleric Mace"]["staffmod_class"])
        self.assertEqual("원소술사", families["Sorceress Orb"]["class_restriction"])
        self.assertEqual("xyz", families["Mystery Relic"]["class_restriction"])

        skill_service = SkillAnalyzerService(repo)
        self.assertEqual("Kleriker", skill_service.generate_skill_tree("cle")["class_name"])
        self.assertEqual("원소술사", skill_service.generate_skill_tree("sor")["class_name"])
        self.assertEqual("XYZ", skill_service.generate_skill_tree("xyz")["class_name"])
        self.assertNotIn("exp", skill_service.class_map)

    def test_runeword_and_set_names_resolve_from_strings_with_stable_ids(self):
        repo = FakeRepo()
        repo.tables["armor"] = [{"code": "uap", "name": "Light Plate", "namestr": "uap", "type": "tors"}]
        repo.tables["itemtypes"].append({"Code": "tors", "ItemType": "Armor"})
        repo.tables["sets"] = [
            {"index": "McAuley's Folly", "name": "McAuley's Folly", "version": "0"},
            {"index": "Fallback Set", "name": "Fallback Set", "version": "100"},
        ]
        repo.strings.update({
            "runeword64": "Judgement",
            "runeword171": "Hysteria",
            "runeword172": "Mania",
            "runeword56": "Revenge",
            "runeword185": "Revenge",
            "mcauley's folly": "Sander's Folly",
            "mcauley's boots": "Sander's Riprap",
            "uap": "Light Plate",
            "armor": "Armor",
        })

        analyzer = ItemAnalyzerService(repo, FakeResolver())

        hysteria = analyzer.analyze_runeword({"Name": "Runeword171", "*Rune Name": "Hustle (armor)", "Rune1": "r03", "itype1": "helm"})
        mania = analyzer.analyze_runeword({"Name": "Runeword172", "*Rune Name": "Hustle (weapon)", "Rune1": "r03", "itype1": "mele"})
        judgement = analyzer.analyze_runeword({"Name": "Runeword64", "*Rune Name": "Judgment", "Rune1": "r03", "itype1": "mele"})
        missing_str = analyzer.analyze_runeword({"Name": "Runeword999", "*Rune Name": "Future Word", "Rune1": "r03", "itype1": "mele"})
        no_comment = analyzer.analyze_runeword({"Name": "Runeword998", "Rune1": "r03", "itype1": "mele"})
        dup_a = analyzer.analyze_runeword({"Name": "Runeword56", "*Rune Name": "Revenge", "Rune1": "r03"})
        dup_b = analyzer.analyze_runeword({"Name": "Runeword185", "*Rune Name": "Revenge", "Rune1": "r03", "itype1": "mele"})

        self.assertEqual(("Runeword171", "Hysteria"), (hysteria["id"], hysteria["name"]))
        self.assertEqual(("Runeword172", "Mania"), (mania["id"], mania["name"]))
        self.assertEqual(("Runeword64", "Judgement"), (judgement["id"], judgement["name"]))
        self.assertEqual(("Runeword999", "Future Word"), (missing_str["id"], missing_str["name"]))
        self.assertEqual(("Runeword998", "Runeword998"), (no_comment["id"], no_comment["name"]))
        self.assertNotEqual(dup_a["id"], dup_b["id"])
        self.assertEqual(("Revenge", "Revenge"), (dup_a["name"], dup_b["name"]))

        ko_repo = FakeRepo()
        ko_repo.strings["runeword171"] = "광기"
        ko_hysteria = ItemAnalyzerService(ko_repo, FakeResolver()).analyze_runeword(
            {"Name": "Runeword171", "*Rune Name": "Hustle (armor)", "Rune1": "r03"}
        )
        self.assertEqual(("Runeword171", "광기"), (ko_hysteria["id"], ko_hysteria["name"]))

        set_item = analyzer.analyze_set_item({"index": "McAuley's Boots", "set": "McAuley's Folly", "item": "uap", "lvl req": "20"})
        fallback_set_item = analyzer.analyze_set_item({"index": "Missing Item", "set": "Fallback Set", "item": "uap", "lvl req": "10"})
        self.assertEqual("Sander's Folly", set_item["set_name"])
        self.assertEqual("Sander's Riprap", set_item["display_name"])
        self.assertEqual("Fallback Set", fallback_set_item["set_name"])


class TestTaxonomyAndMiscLocalization(unittest.TestCase):
    class _StubRepo:
        def __init__(self, tables, strings):
            self.tables = tables
            self.strings = {k.lower(): v for k, v in strings.items()}

        def get_excel_table(self, name):
            return list(self.tables.get(name, []))

        def get_string(self, key):
            return self.strings.get(str(key).lower(), str(key))

        def load_tsv(self, file_path):
            return []

    class _StubResolver:
        def resolve_properties(self, row, prefix="", count=0, **kwargs):
            return [f"{prefix}{row.get(f'{prefix}Code1', 'prop')}"] if row.get(f"{prefix}Code1") else []

        def resolve_property(self, code, param="", min_val="", max_val=""):
            return {"code": code, "param": param, "min_val": min_val, "max_val": max_val, "resolved_text": code}

    @staticmethod
    def _base_tables():
        return {
            "itemtypes": [
                {"ItemType": "Armor", "Code": "armo", "Equiv1": "", "Equiv2": "", "UICategory": "", "RunewordCategory1": ""},
                {"ItemType": "Weapon", "Code": "weap", "Equiv1": "", "Equiv2": "", "UICategory": "", "RunewordCategory1": ""},
                {"ItemType": "Mercenary", "Code": "merc", "Equiv1": "armo", "Equiv2": "", "UICategory": "", "RunewordCategory1": "r_hel"},
                {"ItemType": "Merc Equip", "Code": "helm", "Equiv1": "armo", "Equiv2": "merc", "UICategory": "helms", "RunewordCategory1": ""},
                {"ItemType": "Sword", "Code": "swor", "Equiv1": "weap", "Equiv2": "", "UICategory": "sword", "RunewordCategory1": "r_mel"},
                {"ItemType": "Belt", "Code": "belt", "Equiv1": "armo", "Equiv2": "", "UICategory": "belts", "RunewordCategory1": "r_blt"},
                {"ItemType": "Custom Relic Type", "Code": "xrel", "Equiv1": "", "Equiv2": "", "UICategory": "xrelic", "RunewordCategory1": ""},
                {"ItemType": "Rune", "Code": "rune", "Equiv1": "", "Equiv2": "", "UICategory": "", "RunewordCategory1": ""},
                {"ItemType": "Gem", "Code": "gem", "Equiv1": "", "Equiv2": "", "UICategory": "", "RunewordCategory1": ""},
                {"ItemType": "Potion", "Code": "poti", "Equiv1": "", "Equiv2": "", "UICategory": "potis", "RunewordCategory1": ""},
                {"ItemType": "Stamina Potion", "Code": "spot", "Equiv1": "poti", "Equiv2": "", "UICategory": "potis", "RunewordCategory1": ""},
                {"ItemType": "Healing Potion", "Code": "hpot", "Equiv1": "", "Equiv2": "", "UICategory": "potis", "RunewordCategory1": ""},
                {"ItemType": "Key", "Code": "key", "Equiv1": "", "Equiv2": "", "UICategory": "keysr", "RunewordCategory1": ""},
            ],
            "armor": [
                {"name": "Cap", "code": "cap", "normcode": "cap", "ubercode": "", "ultracode": "", "type": "helm", "minac": "3", "maxac": "5", "spawnable": "1"},
            ],
            "weapons": [
                {"name": "Short Sword", "code": "ssd", "normcode": "ssd", "ubercode": "", "ultracode": "", "type": "swor", "spawnable": "1"},
            ],
            "misc": [
                {"name": "El Rune", "code": "r01", "type": "rune", "spawnable": "1", "UICatOverride": ""},
                {"name": "Perfect Ruby", "code": "gpr", "type": "gem", "spawnable": "1", "UICatOverride": ""},
                {"name": "Terrorize Token", "code": "tok", "type": "ques", "spawnable": "1", "UICatOverride": "terrt"},
                {"name": "Token of Absolution", "code": "toa", "type": "ques", "spawnable": "1", "UICatOverride": "absol"},
                {"name": "Custom Idol", "code": "xid", "type": "ques", "spawnable": "1", "UICatOverride": "xcust"},
                {"name": "Greater Healing Potion", "code": "hp4", "type": "hpot", "spawnable": "1", "UICatOverride": "Null"},
                {"name": "Invisible Token", "code": "inv", "type": "key", "spawnable": "1", "UICatOverride": "dns"},
                {"name": "(B)Crafting Tablet", "code": "bct", "type": "spot", "quest": "", "useable": "0", "spawnable": "1", "UICatOverride": ""},
                {"name": "Stamina Potion", "code": "vps", "type": "spot", "quest": "", "useable": "1", "spawnable": "1", "UICatOverride": ""},
                {"name": "Pandemonium Key", "code": "pk1", "type": "spot", "quest": "", "useable": "0", "spawnable": "1", "UICatOverride": "uberm"},
                {"name": "Relic Coin", "code": "xrc", "type": "xrel", "quest": "", "spawnable": "1", "UICatOverride": ""},
            ],
            "gems": [
                {
                    "code": "r01",
                    "weaponMod1Code": "att",
                    "helmMod1Code": "light",
                    "shieldMod1Code": "res-pois",
                },
                {
                    "code": "gpr",
                    "weaponMod1Code": "fire-min",
                    "helmMod1Code": "hp",
                    "shieldMod1Code": "res-fire",
                },
            ],
            "uniqueitems": [
                {"index": "Biggin's Bonnet", "code": "cap", "lvl req": "3"},
            ],
            "runes": [
                {"Name": "Runeword99", "Rune1": "r01", "itype1": "helm", "T1Code1": "ac"},
            ],
            "setitems": [],
        }

    def test_multilocale_export_groups_runeword_bases_and_misc_categories(self):
        from d2lib.services.items import ItemAnalyzerService
        from d2lib.services.misc import MiscAnalyzerService
        from d2lib.wiki.comparison import gem_rune_comparison_context

        locales = {
            "enUS": {
                "Armor": "Armor",
                "Weapon": "Weapon",
                "helms": "Helms",
                "belts": "Belts",
                "Belt": "Belt",
                "sword": "Swords",
                "r_hel": "Helmet",
                "r_mel": "Melee",
                "r_blt": "Waist",
                "r01": "El Rune",
                "r01L": "El",
                "gpr": "Perfect Ruby",
                "potis": "Potions",
                "keysr": "Keys",
                "terrt": "Terrorize Tokens",
                "absol": "Essence / Token of Absolution",
                "uberm": "Uber Materials",
                "xcust": "Custom Misc",
                "xrelic": "Relics",
                "StrGemX1": "Helms:",
                "StrGemX2": "Shields:",
                "StrGemX3": "Weapons:",
                "StrGemX4": "Armor:",
            },
            "deDE": {
                "Armor": "Rüstung",
                "Weapon": "Waffe",
                "helms": "Helme",
                "belts": "Gürtel",
                "Belt": "Gürtel",
                "sword": "Schwerter",
                "r_hel": "Helm",
                "r_mel": "Nahkampf",
                "r_blt": "Gurt",
                "r01": "El-Rune",
                "r01L": "El",
                "gpr": "Perfekter Rubin",
                "potis": "Tränke",
                "keysr": "Schlüssel",
                "terrt": "Schreckenszeichen",
                "absol": "Essenz / Zeichen der Absolution",
                "uberm": "Über-Materialien",
                "xcust": "Benutzerdefiniert",
                "xrelic": "Relikte",
                "StrGemX1": "Helme:",
                "StrGemX2": "Schilde:",
                "StrGemX3": "Waffen:",
                "StrGemX4": "Rüstungen:",
            },
            "koKR": {
                "Armor": "방어구",
                "Weapon": "무기",
                "helms": "투구",
                "belts": "허리띠",
                "Belt": "허리띠",
                "sword": "검",
                "r_hel": "투구",
                "r_mel": "근접",
                "r_blt": "벨트",
                "r01": "엘 룬",
                "r01L": "엘",
                "gpr": "완벽한 루비",
                "potis": "물약",
                "keysr": "열쇠",
                "terrt": "공포의 마수 토큰",
                "absol": "정수 / 면죄의 징표",
                "uberm": "우버 재료",
                "xcust": "사용자 지정",
                "xrelic": "유물",
                "StrGemX1": "투구:",
                "StrGemX2": "방패:",
                "StrGemX3": "무기:",
                "StrGemX4": "갑옷:",
            },
        }
        tables = self._base_tables()

        for locale, strings in locales.items():
            with self.subTest(locale=locale):
                repo = self._StubRepo(tables, strings)
                resolver = self._StubResolver()
                analyzer = ItemAnalyzerService(repo, resolver)

                self.assertEqual(strings["r_hel"], analyzer.get_item_category("cap"))
                self.assertEqual(("armor", "helms", strings["helms"]), analyzer.get_unique_export_groups({"code": "cap"}))
                base_families = BaseItemAnalyzerService(repo, resolver).analyze_base_items()
                cap_family = next(f for f in base_families if f["members"][0]["code"] == "cap")
                self.assertEqual(strings["Armor"], cap_family["group"])
                self.assertEqual(strings["helms"], cap_family["members"][0]["loot_category"])
                rw_group = analyzer.get_runeword_export_group({"Name": "Runeword99", "itype1": "helm"})
                self.assertEqual(("r_hel", "helm", strings["r_hel"]), rw_group)
                custom_rw_group = analyzer.get_runeword_export_group({"Name": "RunewordBelt", "itype1": "belt"})
                self.assertEqual(("r_blt", "belt", strings["Belt"]), custom_rw_group)
                rw_dto = analyzer.analyze_runeword({"Name": "Runeword99", "Rune1": "r01", "itype1": "helm", "T1Code1": "ac"})
                self.assertEqual([strings["r_hel"]], rw_dto["base_items"])

                misc_service = MiscAnalyzerService(repo, resolver)
                groups = misc_service.analyze_misc_items()
                by_key = {g["category_key"]: g for g in groups}
                self.assertIn("runes", by_key)
                self.assertIn("gems", by_key)
                self.assertEqual(strings["terrt"], by_key["terrt"]["category"])
                self.assertEqual(strings["absol"], by_key["absol"]["category"])
                self.assertEqual(strings["xcust"], by_key["xcust"]["category"])
                self.assertEqual(strings["xrelic"], by_key["xrelic"]["category"])
                self.assertIn("xrc", [m["code"] for m in by_key["xrelic"]["members"]])
                self.assertEqual("Crafting Materials", by_key["crafting"]["category"])
                self.assertIn("bct", [m["code"] for m in by_key["crafting"]["members"]])
                potis_codes = [m["code"] for m in by_key["potis"]["members"]]
                self.assertIn("hp4", potis_codes)
                self.assertIn("vps", potis_codes)
                self.assertNotIn("bct", potis_codes)
                self.assertEqual(strings["uberm"], by_key["uberm"]["category"])
                self.assertIn("pk1", [m["code"] for m in by_key["uberm"]["members"]])
                self.assertIn("inv", [m["code"] for m in by_key["keysr"]["members"]])

                rune_item = by_key["runes"]["members"][0]
                ctx = gem_rune_comparison_context(rune_item, None)
                expected_slots = [
                    strings["StrGemX3"].rstrip(":").strip(),
                    f"{strings['StrGemX4'].rstrip(':').strip()}/{strings['StrGemX1'].rstrip(':').strip()}",
                    strings["StrGemX2"].rstrip(":").strip(),
                ]
                self.assertEqual(expected_slots, [row["label"] for row in ctx["property_rows"]])

    def test_should_include_item_filters_blank_separator_rows_but_keeps_synthetic_test_rows(self):
        from d2lib.wiki.item_helpers import should_include_item

        self.assertFalse(
            should_include_item(
                {
                    "id": "Expansion",
                    "base_item": "Expansion",
                    "item_type": "Miscellaneous",
                    "properties": [],
                    "raw_row": {"index": "Expansion", "code": ""},
                },
                "unique",
            )
        )
        self.assertFalse(
            should_include_item(
                {
                    "id": "Expansion",
                    "base_item": "확장팩",
                    "item_type": "기타",
                    "properties": [],
                    "raw_row": {"index": "Expansion", "item": ""},
                },
                "set",
            )
        )
        self.assertTrue(
            should_include_item(
                {
                    "id": "Set Cap",
                    "base_item": "Cap",
                    "item_type": "Helm",
                    "properties": [],
                    "raw_row": {"set": "Practice Set"},
                },
                "set",
            )
        )

    def test_base_item_analyzer_localizes_tiers_speeds_and_undead_bonus(self):
        from d2lib.services.items import BaseItemAnalyzerService

        class RecordingResolver:
            def __init__(self, strings):
                self.strings = {k.lower(): v for k, v in strings.items()}
                self.calls = []

            def resolve_property(self, code, param="", min_val="", max_val=""):
                self.calls.append((code, param, min_val, max_val))
                if code == "dmg-undead":
                    tmpl = self.strings.get("modstr4f", "%+d%% Damage to Undead")
                    return {
                        "code": code,
                        "param": param,
                        "min_val": min_val,
                        "max_val": max_val,
                        "resolved_text": tmpl.replace("%+d", f"+{min_val}").replace("%%", "%"),
                    }
                return {"code": code, "param": param, "min_val": min_val, "max_val": max_val, "resolved_text": ""}

        tables = {
            "itemtypes": [
                {"ItemType": "Armor", "Code": "armo", "Equiv1": "", "Equiv2": "", "StorePage": "armo", "UICategory": "", "RunewordCategory1": ""},
                {"ItemType": "Helm", "Code": "helm", "Equiv1": "armo", "Equiv2": "", "StorePage": "armo", "UICategory": "helms", "RunewordCategory1": ""},
                {"ItemType": "Weapon", "Code": "weap", "Equiv1": "", "Equiv2": "", "StorePage": "weap", "UICategory": "", "RunewordCategory1": "r_mis", "RunewordCategory2": "r_mel"},
                {"ItemType": "Melee Weapon", "Code": "mele", "Equiv1": "weap", "Equiv2": "", "StorePage": "weap", "UICategory": "", "RunewordCategory1": "r_mel"},
                {"ItemType": "Blunt", "Code": "blun", "Equiv1": "mele", "Equiv2": "", "StorePage": "weap", "UICategory": "", "RunewordCategory1": "r_mel"},
                {"ItemType": "Mace", "Code": "mace", "Equiv1": "blun", "Equiv2": "", "StorePage": "weap", "UICategory": "maces", "RunewordCategory1": ""},
            ],
            "armor": [
                {"name": "Cap", "namestr": "cap", "code": "cap", "type": "helm", "normcode": "cap", "ubercode": "", "ultracode": "", "minac": "3", "maxac": "5", "mindam": "0", "maxdam": "0", "speed": "0", "gemsockets": "2"},
                {"name": "Buckler", "namestr": "buc", "code": "shd", "type": "helm", "normcode": "shd", "ubercode": "", "ultracode": "", "minac": "10", "maxac": "20", "mindam": "4", "maxdam": "10", "speed": "0", "gemsockets": "1"},
            ],
            "weapons": [
                {"name": "Mace", "namestr": "mac", "code": "mac", "type": "mace", "normcode": "mac", "ubercode": "9ma", "ultracode": "7ma", "mindam": "3", "maxdam": "10", "speed": "-20", "gemsockets": "2"},
                {"name": "Flanged Mace", "namestr": "9ma", "code": "9ma", "type": "mace", "normcode": "mac", "ubercode": "9ma", "ultracode": "7ma", "mindam": "15", "maxdam": "23", "speed": "-10", "gemsockets": "3"},
                {"name": "Reinforced Mace", "namestr": "7ma", "code": "7ma", "type": "mace", "normcode": "mac", "ubercode": "9ma", "ultracode": "7ma", "mindam": "41", "maxdam": "49", "speed": "20", "gemsockets": "4"},
            ],
            "automagic": [],
            "qualityitems": [],
            "charstats": [],
        }
        locales = {
            "enUS": {
                "Armor": "Armor",
                "Weapon": "Weapon",
                "LootFilterNormalQuality": "Normal",
                "LootFilterExceptionalQuality": "Exceptional",
                "LootFilterEliteQuality": "Elite",
                "ModStr4f": "%+d%% Damage to Undead",
                "StrGemX3": "Weapons:",
                "maces": "Maces",
                "helms": "Helms",
            },
            "deDE": {
                "Armor": "Rüstung",
                "Weapon": "Waffe",
                "LootFilterNormalQuality": "Normal",
                "LootFilterExceptionalQuality": "Außergewöhnlich",
                "LootFilterEliteQuality": "Elite",
                "ModStr4f": "%+d%% Schaden gegen Untote",
                "StrGemX3": "Waffen:",
                "maces": "Streitkolben",
                "helms": "Helme",
            },
            "koKR": {
                "Armor": "방어구",
                "Weapon": "무기",
                "LootFilterNormalQuality": "보통",
                "LootFilterExceptionalQuality": "특급",
                "LootFilterEliteQuality": "정예",
                "ModStr4f": "언데드에게 주는 피해 %+d%%",
                "StrGemX3": "무기:",
                "maces": "철퇴",
                "helms": "투구",
            },
        }

        for locale, strings in locales.items():
            with self.subTest(locale=locale):
                repo = self._StubRepo(tables, strings)
                resolver = RecordingResolver(strings)
                families = BaseItemAnalyzerService(repo, resolver).analyze_base_items()
                mace_family = next(fam for fam in families if fam["members"][0]["code"] == "mac")
                members = mace_family["members"]

                self.assertEqual(["normal", "exceptional", "elite"], [m["tier_key"] for m in members])
                self.assertEqual(
                    [strings["LootFilterNormalQuality"], strings["LootFilterExceptionalQuality"], strings["LootFilterEliteQuality"]],
                    [m["tier"] for m in members],
                )
                self.assertEqual([-20, -10, 20], [m["speed"] for m in members])
                for m in members:
                    self.assertNotIn("speed_label", m)
                    self.assertNotIn("speed_key", m)
                self.assertEqual(
                    [
                        {"key": "normal", "label": strings["LootFilterNormalQuality"]},
                        {"key": "exceptional", "label": strings["LootFilterExceptionalQuality"]},
                        {"key": "elite", "label": strings["LootFilterEliteQuality"]},
                    ],
                    BaseItemAnalyzerService.tier_options(families),
                )
                cap_family = next(fam for fam in families if fam["members"][0]["code"] == "cap")
                self.assertEqual(
                    [{"key": "normal", "label": strings["LootFilterNormalQuality"]}],
                    BaseItemAnalyzerService.tier_options([cap_family]),
                )
                self.assertEqual(
                    [{"key": "-20", "label": "-20"}, {"key": "-10", "label": "-10"}, {"key": "20", "label": "20"}],
                    BaseItemAnalyzerService.speed_options(families),
                )
                expected_undead = strings["ModStr4f"].replace("%+d", "+50").replace("%%", "%")
                self.assertEqual([expected_undead], members[0]["inherent_stats"])
                self.assertIn(("dmg-undead", "", "50", "50"), resolver.calls)

    def test_base_item_collapses_structured_mods_with_localized_spacing(self):
        from d2lib.services.items import BaseItemAnalyzerService

        class SpacedKoreanResolver:
            def resolve_property(self, code, param="", min_val="", max_val=""):
                range_s = f"{min_val} - {max_val}" if min_val != max_val else str(min_val)
                if code == "dmg-mag":
                    text = f"마법 피해 {range_s} 추가"
                elif code == "ac%":
                    text = f"방어력 +{range_s}% 증가"
                elif code == "dur%":
                    text = f"최대 내구도 {range_s}% 증가"
                else:
                    text = f"{code} {range_s}"
                return {"code": code, "param": param, "min_val": min_val, "max_val": max_val, "resolved_text": text}

        tables = {
            "itemtypes": [
                {"ItemType": "Armor", "Code": "armo", "Equiv1": "", "Equiv2": "", "StorePage": "armo", "UICategory": "armor"},
            ],
            "armor": [
                {
                    "name": "Cap", "namestr": "cap", "code": "cap", "type": "armo",
                    "normcode": "cap", "ubercode": "", "ultracode": "",
                    "minac": "3", "maxac": "5", "gemsockets": "2", "auto prefix": "900",
                },
            ],
            "weapons": [],
            "automagic": [
                {"group": "900", "itype1": "armo", "mod1code": "dmg-mag", "mod1param": "", "mod1min": "3", "mod1max": "5"},
                {"group": "900", "itype1": "armo", "mod1code": "dmg-mag", "mod1param": "", "mod1min": "6", "mod1max": "10"},
                {"group": "900", "itype1": "armo", "mod1code": "dmg-mag", "mod1param": "", "mod1min": "11", "mod1max": "20"},
            ],
            "qualityitems": [
                {"armor": "1", "mod1code": "ac%", "mod1param": "", "mod1min": "5", "mod1max": "15", "mod2code": ""},
                {"armor": "1", "mod1code": "ac%", "mod1param": "", "mod1min": "16", "mod1max": "50", "mod2code": ""},
                {
                    "armor": "1",
                    "mod1code": "ac%", "mod1param": "", "mod1min": "5", "mod1max": "15",
                    "mod2code": "dur%", "mod2param": "", "mod2min": "10", "mod2max": "15",
                },
            ],
            "charstats": [],
        }
        repo = self._StubRepo(tables, {"Armor": "갑옷", "LootFilterNormalQuality": "보통"})
        families = BaseItemAnalyzerService(repo, SpacedKoreanResolver()).analyze_base_items()
        member = families[0]["members"][0]
        self.assertEqual(["마법 피해 3 - 20 추가"], member["auto_prefix_summary"])
        self.assertEqual(
            [
                "방어력 +5 - 50% 증가",
                "방어력 +5 - 15% 증가 / 최대 내구도 10 - 15% 증가",
            ],
            member["quality_bonus_summary"],
        )

    def test_misc_emerald_poison_consolidated_and_zhtw_colon_stripped(self):
        from d2lib.services.misc import MiscAnalyzerService
        from d2lib.services.resolver import PropertyResolverService

        tables = {
            "itemtypes": [
                {"Code": "gem4", "ItemType": "Perfect Gem", "Equiv1": "gem", "UICategory": "gems"},
                {"Code": "gem", "ItemType": "Gem", "Equiv1": "misc", "UICategory": "gems"},
            ],
            "armor": [],
            "weapons": [],
            "misc": [
                {"name": "Perfect Emerald", "namestr": "gpg", "code": "gpg", "type": "gem4", "level": "18", "quest": "", "spawnable": "1"},
                {"name": "Flawless Emerald", "namestr": "glg", "code": "glg", "type": "gem4", "level": "15", "quest": "", "spawnable": "1"},
            ],
            "gems": [
                {
                    "name": "Perfect Emerald", "code": "gpg",
                    "weaponMod1Code": "pois-min", "weaponMod1Param": "0", "weaponMod1Min": "307", "weaponMod1Max": "307",
                    "weaponMod2Code": "pois-max", "weaponMod2Param": "0", "weaponMod2Min": "307", "weaponMod2Max": "307",
                    "weaponMod3Code": "pois-len", "weaponMod3Param": "0", "weaponMod3Min": "125", "weaponMod3Max": "125",
                    "helmMod1Code": "dex", "helmMod1Param": "0", "helmMod1Min": "20", "helmMod1Max": "20",
                    "shieldMod1Code": "",
                },
                {
                    "name": "Flawless Emerald", "code": "glg",
                    "weaponMod1Code": "pois-min", "weaponMod1Param": "0", "weaponMod1Min": "101", "weaponMod1Max": "101",
                    "weaponMod2Code": "pois-max", "weaponMod2Param": "0", "weaponMod2Min": "101", "weaponMod2Max": "101",
                    "weaponMod3Code": "pois-len", "weaponMod3Param": "0", "weaponMod3Min": "152", "weaponMod3Max": "152",
                    "helmMod1Code": "",
                    "shieldMod1Code": "",
                },
            ],
            "properties": [
                {"code": "dmg-pois", "func1": "15", "stat1": "poisonmindam", "stat2": "poisonmaxdam", "stat3": "poisonlength"},
                {"code": "dex", "func1": "1", "stat1": "dexterity"},
            ],
            "itemstatcost": [
                {"Stat": "dexterity", "descfunc": "19", "descstrpos": "ModStr1b"},
            ],
            "charstats": [],
            "skills": [],
            "skilldesc": [],
            "monstats": [],
            "montype": [],
            "runes": [],
        }
        strings = {
            "gpg": "完美綠寶石",
            "gems": "寶石",
            "StrGemX1": "頭盔：",
            "StrGemX2": "盾牌：",
            "StrGemX3": "武器：",
            "StrGemX4": "護甲：",
            "strModPoisonDamage": "%+d poison damage over %d seconds",
            "ModStr1b": "%+d to Dexterity",
        }
        repo = self._StubRepo(tables, strings)
        repo.locale = "zhTW"
        resolver = PropertyResolverService(repo, property_groups=[])
        groups = MiscAnalyzerService(repo, resolver).analyze_misc_items()
        members_by_code = {m["code"]: m for m in groups[0]["members"]}
        self.assertIn("武器", members_by_code["gpg"]["socket_effects"])
        self.assertEqual(["+150 poison damage over 5 seconds"], members_by_code["gpg"]["socket_effects"]["武器"])
        self.assertIn("護甲/頭盔", members_by_code["gpg"]["socket_effects"])
        self.assertEqual(["+60 poison damage over 6 seconds"], members_by_code["glg"]["socket_effects"]["武器"])
        self.assertEqual(
            "+100 poison damage over 7 seconds",
            resolver.resolve_property("dmg-pois", "179", "143", "143")["resolved_text"],
        )

    def test_base_runeword_set_item_and_misc_regression_fixes(self):
        from d2lib.services.misc import MiscAnalyzerService
        from d2lib.services.resolver import PropertyResolverService
        from d2lib.wiki.comparison import base_item_comparison_context, item_comparison_context

        tables = {
            "itemtypes": [
                {"Code": "armo", "ItemType": "Armor"},
                {"Code": "tors", "ItemType": "Body Armor", "Equiv1": "armo"},
                {"Code": "boot", "ItemType": "Boots", "Equiv1": "armo", "MaxSockets1": "1", "MaxSockets2": "2", "MaxSockets3": "3", "MaxSocketsLevelThreshold1": "48", "MaxSocketsLevelThreshold2": "74"},
                {"Code": "shld", "ItemType": "Shield", "Equiv1": "armo"},
                {"Code": "ashd", "ItemType": "Auric Shields", "Equiv1": "shld"},
                {"Code": "pala", "ItemType": "Paladin Item", "Equiv1": "clas"},
                {"Code": "circ", "ItemType": "Circlet", "Equiv1": "armo"},
                {"Code": "weap", "ItemType": "Weapon"},
                {"Code": "swor", "ItemType": "Sword", "Equiv1": "weap"},
                {"Code": "hamm", "ItemType": "Hammer", "Equiv1": "weap"},
                {"Code": "hpot", "ItemType": "Healing Potion", "UICategory": "potis"},
                {"Code": "rpot", "ItemType": "Rejuv Potion", "UICategory": "potis"},
                {"Code": "play", "ItemType": "Player Body Part"},
            ],
            "armor": [
                {"name": "Boots", "namestr": "lbt", "code": "lbt", "normcode": "lbt", "type": "boot", "minac": "2", "maxac": "3", "mindam": "5", "maxdam": "10", "gemsockets": "3", "nodurability": "0", "durability": "12", "spawnable": "1"},
                {"name": "Gilded Shield", "namestr": "pa9", "code": "pa9", "normcode": "pa9", "type": "ashd", "minac": "144", "maxac": "168", "mindam": "20", "maxdam": "28", "gemsockets": "4", "durability": "50", "spawnable": "1"},
                {"name": "Circlet", "namestr": "ci0", "code": "ci0", "normcode": "ci0", "ubercode": "ci2", "ultracode": "ci3", "type": "circ", "minac": "20", "maxac": "30", "gemsockets": "2", "spawnable": "1"},
                {"name": "Coronet", "namestr": "ci1", "code": "ci1", "normcode": "ci1", "ubercode": "ci2", "ultracode": "ci3", "type": "circ", "minac": "30", "maxac": "40", "gemsockets": "2", "spawnable": "1"},
                {"name": "Tiara", "namestr": "ci2", "code": "ci2", "normcode": "ci1", "ubercode": "ci2", "ultracode": "ci3", "type": "circ", "minac": "40", "maxac": "50", "gemsockets": "3", "spawnable": "1"},
                {"name": "Diadem", "namestr": "ci3", "code": "ci3", "normcode": "ci1", "ubercode": "ci2", "ultracode": "ci3", "type": "circ", "minac": "50", "maxac": "60", "gemsockets": "3", "spawnable": "1"},
            ],
            "weapons": [
                {"name": "Phase Blade", "namestr": "7cr", "code": "7cr", "normcode": "7cr", "type": "swor", "mindam": "31", "maxdam": "35", "gemsockets": "6", "nodurability": "1", "durability": "1", "spawnable": "1"},
                {"name": "Hellforge Hammer", "namestr": "hfh", "code": "hfh", "normcode": "hfh", "type": "hamm", "mindam": "6", "maxdam": "15", "quest": "25", "spawnable": "0"},
                {"name": "Wirt's Leg", "namestr": "leg", "code": "leg", "normcode": "leg", "type": "hamm", "mindam": "2", "maxdam": "8", "spawnable": ""},
            ],
            "qualityitems": [
                {"armor": "1", "boots": "0", "weapon": "1", "mod1code": "ease", "mod1param": "0", "mod1min": "-5", "mod1max": "-25"},
                {"armor": "1", "boots": "1", "weapon": "0", "mod1code": "red-dmg", "mod1param": "0", "mod1min": "1", "mod1max": "2"},
            ],
            "gems": [
                {"code": "r07", "weaponMod1Code": "pois-min", "weaponMod1Min": "10", "weaponMod1Max": "10", "helmMod1Code": "res-pois", "helmMod1Min": "30", "helmMod1Max": "30", "shieldMod1Code": "res-pois", "shieldMod1Min": "35", "shieldMod1Max": "35"},
                {"code": "r26", "weaponMod1Code": "str", "weaponMod1Min": "10", "weaponMod1Max": "10", "helmMod1Code": "hp", "helmMod1Min": "20", "helmMod1Max": "20", "shieldMod1Code": "res-fire-max", "shieldMod1Min": "5", "shieldMod1Max": "5"},
            ],
            "sets": [{"index": "Civerb's Vestments", "name": "Civerb's Vestments"}],
            "setitems": [
                {"index": "Civerb's Ward", "set": "Civerb's Vestments", "item": "pa9", "add func": "1", "aprop1a": "hp", "amin1a": "50", "amax1a": "50", "aprop2a": "res-pois", "amin2a": "40", "amax2a": "40"},
                {"index": "Civerb's Icon", "set": "Civerb's Vestments", "item": "pa9", "add func": "2"},
                {"index": "Civerb's Cudgel", "set": "Civerb's Vestments", "item": "7cr", "add func": "", "aprop1a": "str", "amin1a": "15", "amax1a": "15"},
            ],
            "misc": [
                {"name": "Full Rejuvenation Potion", "namestr": "rvl", "code": "rvl", "type": "rpot", "quest": "0", "spawnable": "1", "level": "1"},
                {"name": "Healing Potion", "namestr": "hpo", "code": "hpo", "type": "hpot", "quest": "", "spawnable": "0", "UICatOverride": "Null", "level": "1"},
                {"name": "Ear", "namestr": "ear", "code": "ear", "type": "play", "quest": "", "spawnable": "0", "level": "1"},
            ],
            "properties": [
                {"code": "ease", "func1": "1", "stat1": "item_req_percent"},
                {"code": "red-dmg", "func1": "1", "stat1": "normal_damage_reduction"},
                {"code": "res-pois", "func1": "1", "stat1": "poisonresist"},
                {"code": "res-fire-max", "func1": "1", "stat1": "maxfireresist"},
                {"code": "hp", "func1": "1", "stat1": "maxhp"},
                {"code": "str", "func1": "1", "stat1": "strength"},
            ],
            "itemstatcost": [
                {"Stat": "item_req_percent", "descfunc": "2", "descval": "2", "descstrpos": "ModStrReq"},
                {"Stat": "normal_damage_reduction", "descfunc": "3", "descval": "2", "descstrpos": "ModStrRedDmg"},
                {"Stat": "poisonresist", "descfunc": "2", "descval": "2", "descstrpos": "ModStrResPois"},
                {"Stat": "maxfireresist", "descfunc": "4", "descval": "1", "descstrpos": "ModStrMaxFire"},
                {"Stat": "maxhp", "descfunc": "1", "descval": "1", "descstrpos": "ModStrLife"},
                {"Stat": "strength", "descfunc": "1", "descval": "1", "descstrpos": "ModStrStr"},
            ],
            "automagic": [], "charstats": [], "skills": [], "skilldesc": [], "monstats": [], "montype": [], "runes": [],
        }
        strings = {
            "ModStrReq": "Requirements", "ModStrRedDmg": "Damage Reduced by", "ModStrResPois": "Poison Resist",
            "ModStrMaxFire": "to Maximum Fire Resist", "ModStrLife": "to Life", "ModStrStr": "to Strength",
            "StrGemX1": "Helms:", "StrGemX2": "Shields:", "StrGemX3": "Weapons:", "StrGemX4": "Armor:",
            "r07L": "Tal", "r26L": "Vex", "potis": "Potions", "rvl": "Full Rejuvenation Potion", "ear": "Ear",
        }
        repo = self._StubRepo(tables, strings)
        resolver = PropertyResolverService(repo, property_groups=[])
        families = BaseItemAnalyzerService(repo, resolver).analyze_base_items()
        members = {m["code"]: m for f in families for m in f["members"]}
        self.assertEqual({"1-48": 1, "49-74": 2, "75+": 3}, members["lbt"]["max_sockets_by_ilvl"])
        self.assertNotIn("Requirements -25--5%", members["lbt"]["quality_bonus_summary"])
        self.assertEqual(["Damage Reduced by 1-2"], members["lbt"]["quality_bonus_summary"])
        self.assertEqual(0, members["7cr"]["durability"])
        self.assertNotIn("hfh", members)
        self.assertNotIn("leg", members)
        self.assertEqual("smite_damage", base_item_comparison_context(members["pa9"], None)["stat_rows"][1]["key"])
        self.assertEqual("kick_damage", base_item_comparison_context(members["lbt"], None)["stat_rows"][1]["key"])
        ci_by_head = {f["members"][0]["code"]: [m["code"] for m in f["members"]] for f in families if f["members"][0]["code"] in ("ci0", "ci1")}
        self.assertEqual({"ci0": ["ci0"], "ci1": ["ci1", "ci2", "ci3"]}, ci_by_head)

        svc = ItemAnalyzerService(repo, resolver)
        spirit = svc.analyze_runeword({"Name": "Runeword130", "*Rune Name": "Spirit", "Rune1": "r07", "itype1": "shld", "itype2": "swor"})
        self.assertEqual(["shield", "weapon"], [rp["socket_group"] for rp in spirit["rune_properties"]])
        exile = svc.analyze_runeword({"Name": "Runeword37", "*Rune Name": "Exile", "Rune1": "r26", "itype1": "pala"})
        # Single-slot runewords must still carry socket_group so comparison keys
        # stay stable against multi-slot runewords (no false removed+added).
        self.assertEqual("shield", exile["rune_properties"][0]["socket_group"])
        self.assertEqual("+5% to Maximum Fire Resist", exile["rune_properties"][0]["properties"][0]["resolved_text"])

        cudgel = svc.analyze_set_item(tables["setitems"][2])
        self.assertEqual(["+15 to Strength"], [p["resolved_text"] for p in cudgel["properties"]])
        self.assertIsNone(cudgel["partial_set_properties"])
        ward = svc.analyze_set_item(tables["setitems"][0])
        ctx = item_comparison_context(ward, "set", None)
        prop_texts = [r["new"] for r in ctx["property_rows"]]
        self.assertIn("+50 to Life (With Civerb's Icon)", prop_texts)
        self.assertIn("Poison Resist 40% (With Civerb's Cudgel)", prop_texts)

        misc_groups = MiscAnalyzerService(repo, resolver).analyze_misc_items()
        misc_by_code = {m["code"]: g["category_key"] for g in misc_groups for m in g["members"]}
        self.assertEqual("potis", misc_by_code.get("rvl"))
        self.assertEqual("other", misc_by_code.get("ear"))
        self.assertNotIn("hpo", misc_by_code)


if __name__ == "__main__":
    unittest.main()

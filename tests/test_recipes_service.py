from __future__ import annotations

import os
import sys
import tempfile
import unittest
from typing import Dict, List

SCRIPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts"))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from d2lib.services.recipes import CubeAnalyzerService, RecipePresentationBuilder
from d2lib.wiki.mediawiki import MediaWikiRenderer


class FrozenRecipeRepo:
    """In-memory D2RepositoryProtocol fake backed purely by frozen test tables and strings."""

    def __init__(self, tables: Dict[str, List[Dict[str, str]]], strings: Dict[str, str], locale: str = "enUS"):
        self._tables = tables
        self.locale = locale
        self.strings = {k.lower(): v for k, v in strings.items()}

    def get_excel_table(self, table_name: str) -> List[Dict[str, str]]:
        return self._tables.get(table_name, [])

    def get_string(self, key: str) -> str:
        if not key:
            return ""
        return self.strings.get(key.lower(), key)

    def load_tsv(self, _file_path: str) -> List[Dict[str, str]]:
        return []


def _frozen_tables() -> Dict[str, List[Dict[str, str]]]:
    return {
        "itemtypes": [
            {"ItemType": "Weapon", "Code": "weap", "RunewordCategory1": "r_mis", "RunewordCategory2": "r_mel"},
            {"ItemType": "Melee Weapon", "Code": "mele", "Equiv1": "weap", "RunewordCategory1": "r_mel"},
            {"ItemType": "Sword", "Code": "swor", "Equiv1": "mele", "UICategory": "sword"},
            {"ItemType": "Bow", "Code": "bow", "Equiv1": "weap", "UICategory": "bows"},
            {"ItemType": "Crossbow", "Code": "xbow", "Equiv1": "weap", "UICategory": "xbows"},
            {"ItemType": "2Handed Melee Weapon", "Code": "2han", "BodyLoc1": "rarm"},
            {"ItemType": "Any Armor", "Code": "armo", "RunewordCategory1": "r_arm"},
            {"ItemType": "Body Armor", "Code": "tors", "Equiv1": "armo", "UICategory": "armor"},
            {"ItemType": "Boots", "Code": "boot", "Equiv1": "armo", "UICategory": "boots"},
            {"ItemType": "Gloves", "Code": "glov", "Equiv1": "armo", "UICategory": "glove"},
            {"ItemType": "Any Shield", "Code": "shld", "Equiv1": "armo", "Equiv2": "seco", "RunewordCategory1": "r_off"},
            {"ItemType": "Miscellaneous", "Code": "misc"},
            {"ItemType": "Merc Equip", "Code": "merc", "Equiv1": "armo", "RunewordCategory1": "r_hel"},
            {"ItemType": "Amulet", "Code": "amul", "Equiv1": "misc", "Equiv2": "merc", "UICategory": "amule"},
            {"ItemType": "Ring", "Code": "ring", "Equiv1": "misc", "Equiv2": "merc", "UICategory": "rings"},
            {"ItemType": "Charm", "Code": "char", "Equiv1": "misc", "UICategory": "charm"},
            {"ItemType": "Small Charm", "Code": "scha", "Equiv1": "char", "UICategory": "charm"},
            {"ItemType": "Large Charm", "Code": "mcha", "Equiv1": "char", "UICategory": "charm"},
            {"ItemType": "Grand Charm", "Code": "lcha", "Equiv1": "char", "UICategory": "charm"},
            {"ItemType": "Socket Filler", "Code": "sock"},
            {"ItemType": "Gem", "Code": "gem", "Equiv1": "sock"},
            {"ItemType": "Ruby Gem", "Code": "gemr", "Equiv1": "gem"},
            {"ItemType": "Emerald Gem", "Code": "geme", "Equiv1": "gem"},
            {"ItemType": "Jewel", "Code": "jewl", "Equiv1": "sock"},
            {"ItemType": "Rune", "Code": "rune", "Equiv1": "sock"},
            {"ItemType": "Special Item", "Code": "spot", "Equiv1": "misc"},
            {"ItemType": "Potion", "Code": "poti", "Equiv1": "misc"},
        ],
        "weapons": [
            {"name": "Two-Handed Sword", "namestr": "2hs", "code": "2hs", "type": "swor", "type2": "2han", "level": "10", "levelreq": "0"},
        ],
        "runes": [
            {"Name": "Runeword1", "complete": "1", "itype1": "shld"},
        ],
        "armor": [
            {"name": "Breast Plate", "namestr": "brs", "code": "brs", "type": "tors", "level": "18", "levelreq": "0"},
        ],
        "misc": [
            {"name": "Amulet", "namestr": "amu", "code": "amu", "type": "amul", "level": "1", "levelreq": "0"},
            {"name": "Ring", "namestr": "rin", "code": "rin", "type": "ring", "level": "1", "levelreq": "0"},
            {"name": "Small Charm", "namestr": "cm1", "code": "cm1", "type": "scha", "level": "1", "levelreq": "0"},
            {"name": "Grand Charm", "namestr": "cm3", "code": "cm3", "type": "lcha", "level": "1", "levelreq": "0"},
            {"name": "Jewel", "namestr": "jew", "code": "jew", "type": "jewl", "level": "1", "levelreq": "0"},
            {"name": "Eth Rune", "namestr": "r05", "code": "r05", "type": "rune", "level": "15", "levelreq": "15"},
            {"name": "Ral Rune", "namestr": "r08", "code": "r08", "type": "rune", "level": "19", "levelreq": "19"},
            {"name": "Amn Rune", "namestr": "r11", "code": "r11", "type": "rune", "level": "25", "levelreq": "25"},
            {"name": "Thul Rune", "namestr": "r10", "code": "r10", "type": "rune", "level": "23", "levelreq": "23"},
            {"name": "Lem Rune", "namestr": "r20", "code": "r20", "type": "rune", "level": "43", "levelreq": "43"},
            {"name": "Perfect Ruby", "namestr": "gpr", "code": "gpr", "type": "gemr", "level": "18", "levelreq": "18"},
            {"name": "Ascended Ruby", "namestr": "gar", "code": "gar", "type": "gemr", "level": "60", "levelreq": "60"},
            {"name": "Standard of Heroes", "namestr": "std", "code": "std", "type": "spot", "level": "1", "levelreq": "0"},
            {"name": "Divine Standard", "namestr": "dsd", "code": "dsd", "type": "spot", "level": "1", "levelreq": "0"},
            {"name": "Hellfire Ashes", "namestr": "tds", "code": "tds", "type": "spot", "level": "1", "levelreq": "0"},
            {"name": "Brick", "namestr": "brk", "code": "brk", "type": "spot", "level": "1", "levelreq": "0"},
            {"name": "Larzuk Hammer", "namestr": "lmr", "code": "lmr", "type": "spot", "level": "1", "levelreq": "0"},
            {"name": "Charsi Malus", "namestr": "mls", "code": "mls", "type": "spot", "level": "1", "levelreq": "0"},
            {"name": "Blood Tablet", "namestr": "bct", "code": "bct", "type": "spot", "level": "1", "levelreq": "0"},
            {"name": "Thawing Potion", "namestr": "wms", "code": "wms", "type": "poti", "level": "1", "levelreq": "0"},
            {"name": "Eastern Shard", "namestr": "xa2", "code": "xa2", "type": "spot", "level": "1", "levelreq": "0"},
            {"name": "Staff of Kings", "namestr": "msf", "code": "msf", "type": "spot", "quest": "2"},
            {"name": "Horadric Staff", "namestr": "hst", "code": "hst", "type": "spot", "quest": "2"},
        ],
        "uniqueitems": [
            {"index": "Annihilus", "code": "cm1", "prop1": "allskills", "min1": "1", "max1": "1"},
            {"index": "PreCrafted Cold Rupture", "code": "cm3", "prop1": "pierce-immunity-cold", "min1": "300", "max1": "300"},
            {
                "index": "Crafted Cold Rupture",
                "code": "cm3",
                "prop1": "pierce-immunity-cold",
                "min1": "300",
                "max1": "300",
                "prop2": "res-cold",
                "min2": "-70",
                "max2": "-70",
                "prop3": "Gelid-Affix1",
                "min3": "1",
                "max3": "1",
            },
        ],
        "magicprefix": [
            {"Name": "Unused"},
            {"Name": "Gelid", "mod1code": "pierce-cold", "mod1min": "1", "mod1max": "3"},
        ],
        "magicsuffix": [{"Name": "Unused"}],
        "properties": [
            {"code": "lifesteal", "func1": "1", "stat1": "lifedrainmindam"},
            {"code": "red-dmg%", "func1": "1", "stat1": "damageresist"},
            {"code": "res-curse", "func1": "1", "stat1": "curse_resistance"},
            {"code": "hp%", "func1": "1", "stat1": "item_maxhp_percent"},
            {"code": "res-all", "func1": "1", "stat1": "fireresist"},
            {"code": "ethereal", "func1": "1", "stat1": "ethereal"},
            {"code": "sock", "func1": "14", "stat1": "item_numsockets", "*Tooltip": "Socketed (#)"},
            {"code": "corruption1", "func1": "1", "stat1": "corrupted"},
            {"code": "corruption2", "func1": "1", "stat1": "corruptordesc"},
            {"code": "augmented1", "func1": "1", "stat1": "augmented"},
            {"code": "mag%", "func1": "1", "stat1": "item_magicbonus"},
            {"code": "gold%", "func1": "1", "stat1": "item_goldbonus"},
            {"code": "pierce-cold", "func1": "1", "stat1": "passive_cold_pierce"},
            {"code": "pierce-dmg", "func1": "1", "stat1": "passive_dmg_pierce"},
            {"code": "pierce-immunity-cold", "func1": "1", "stat1": "item_pierce_cold_immunity"},
            {"code": "res-cold", "func1": "1", "stat1": "coldresist"},
            {"code": "rep-dur", "func1": "17", "stat1": "item_replenish_durability"},
        ],
        "itemstatcost": [
            {"Stat": "lifedrainmindam", "descfunc": "7", "descval": "1", "descstrpos": "ModStr2l", "descstrneg": "ModStr2l"},
            {"Stat": "damageresist", "descfunc": "2", "descval": "1", "descstrpos": "ModStr2u", "descstrneg": "ModStr2u"},
            {"Stat": "curse_resistance", "descfunc": "2", "descval": "2", "descstrpos": "ModCurseRes", "descstrneg": "ModCurseRes"},
            {"Stat": "item_maxhp_percent", "descfunc": "2", "descval": "1", "descstrpos": "ModMaxLifePct", "descstrneg": "ModMaxLifePct"},
            {"Stat": "fireresist", "descfunc": "2", "descval": "1", "descstrpos": "ModStr2x", "descstrneg": "ModStr2x"},
            {"Stat": "item_magicbonus", "descfunc": "2", "descval": "1", "descstrpos": "ModStr2m", "descstrneg": "ModStr2m"},
            {"Stat": "item_goldbonus", "descfunc": "2", "descval": "1", "descstrpos": "ModStr2n", "descstrneg": "ModStr2n"},
            {"Stat": "passive_cold_pierce", "descfunc": "2", "descval": "1", "descstrpos": "Moditemenrescoldsk", "descstrneg": "Moditemenrescoldsk"},
            {"Stat": "passive_dmg_pierce", "descfunc": "2", "descval": "1", "descstrpos": "ModStrDamPierce", "descstrneg": "ModStrDamPierce"},
            {"Stat": "item_pierce_cold_immunity", "descfunc": "3", "descval": "0", "descstrpos": "ModColdSunder", "descstrneg": "ModColdSunder"},
            {"Stat": "coldresist", "descfunc": "2", "descval": "1", "descstrpos": "ModStrColdRes", "descstrneg": "ModStrColdRes"},
            {"Stat": "item_replenish_durability", "descfunc": "1", "descval": "1", "descstrpos": "ModStre9t", "descstrneg": "ModStre9t"},
            {"Stat": "ethereal"},
            {"Stat": "augmented"},
        ],
        "charstats": [{"class": "Amazon", "str": "20"}],
        # Opaque row IDs (`row_01`, ...) guarantee zero classification reliance on English descriptions.
        "cubemain": [
            {
                "description": "row_01_sup_sock",
                "enabled": "1",
                "input 1": "weap,hiq,nos",
                "input 2": "lmr",
                "output": "useitem",
                "mod 1": "sock",
                "mod 1 min": "4",
                "mod 1 max": "4",
            },
            {
                "description": "row_02_hi_sock",
                "enabled": "1",
                "input 1": "tors,hi,nos",
                "input 2": "lmr",
                "output": "useitem",
                "mod 1": "sock",
                "mod 1 min": "3",
                "mod 1 max": "3",
            },
            {
                "description": "row_03_asc_safety_missing_gem",
                "enabled": "1",
                "input 1": "tors,mag,noe",
                "input 2": "jew",
                "input 3": "r20",
                "input 4": "geg",
                "output": "usetype,crf",
                "mod 1": "hp%",
                "mod 1 min": "10",
                "mod 1 max": "20",
                "mod 2": "res-curse",
                "mod 2 min": "10",
                "mod 2 max": "10",
                "mod 3": "red-dmg%",
                "mod 3 min": "5",
                "mod 3 max": "15",
            },
            {
                "description": "row_04_asc_blood_with_pierce_dmg",
                "enabled": "1",
                "input 1": "weap,mag,noe",
                "input 2": "jew",
                "input 3": "r20",
                "input 4": "gar",
                "input 5": "r05",
                "input 6": "mls",
                "output": "usetype,crf",
                "mod 1": "lifesteal",
                "mod 1 min": "3",
                "mod 1 max": "6",
                "mod 2": "pierce-dmg",
                "mod 2 min": "2",
                "mod 2 max": "5",
                "mod 3": "ethereal",
                "mod 3 min": "1",
                "mod 3 max": "1",
            },
            {
                "description": "row_05_tablet_blood",
                "enabled": "1",
                "input 1": "amul,mag",
                "input 2": "bct",
                "output": "usetype,crf",
                "mod 1": "lifesteal",
                "mod 1 min": "2",
                "mod 1 max": "4",
            },
            {
                "description": "row_06_pierce_mod",
                "enabled": "1",
                "input 1": "ring,mag",
                "input 2": "r20",
                "input 3": "gpr",
                "input 4": "xa2",
                "output": "useitem,pre=1",
                "mod 1": "pierce-cold",
                "mod 1 min": "1",
                "mod 1 max": "3",
            },
            {
                "description": "row_07_pierce_sunder",
                "enabled": "1",
                "input 1": "PreCrafted Cold Rupture",
                "input 2": "r20",
                "input 3": "gpr",
                "input 4": "xa2",
                "output": "Crafted Cold Rupture",
            },
            {
                "description": "row_08_corrupt_2han_parent_brick",
                "enabled": "1",
                "input 1": "weap,rar",
                "input 2": "std",
                "output": "usetype,rar",
                "output b": "brk",
                "mod 1": "corruption1",
                "value": "300",
            },
            {
                "description": "row_09_corrupt_2han_sock",
                "enabled": "1",
                "input 1": "2han,rar",
                "input 2": "std",
                "output": "useitem",
                "mod 1": "corruption2",
                "mod 2": "sock",
                "mod 2 min": "2",
                "mod 2 max": "2",
                "value": "1000",
            },
            {
                "description": "row_10_corrupt_shld_std_brick",
                "enabled": "1",
                "input 1": "shld,uni",
                "input 2": "std",
                "output": "usetype,rar",
                "output b": "brk",
                "mod 1": "corruption2",
                "value": "300",
            },
            {
                "description": "row_10_corrupt_shld_std",
                "enabled": "1",
                "input 1": "shld,uni",
                "input 2": "std",
                "output": "useitem",
                "mod 1": "corruption2",
                "mod 2": "sock",
                "mod 2 min": "1",
                "mod 2 max": "1",
                "value": "1000",
            },
            {
                "description": "row_11_corrupt_shld_dsd_brick",
                "enabled": "1",
                "input 1": "shld,uni",
                "input 2": "dsd",
                "output": "usetype,rar",
                "output b": "dsd",
                "mod 1": "corruption2",
                "value": "300",
            },
            {
                "description": "row_11_corrupt_shld_dsd",
                "enabled": "1",
                "input 1": "shld,uni",
                "input 2": "dsd",
                "output": "useitem",
                "mod 1": "corruption2",
                "mod 2": "sock",
                "mod 2 min": "1",
                "mod 2 max": "1",
                "value": "1000",
            },
            {
                "description": "row_12_corrupt_anni_tds_multi",
                "enabled": "1",
                "input 1": "Annihilus",
                "input 2": "tds",
                "output": "useitem",
                "mod 1": "corruption2",
                "mod 2": "mag%",
                "mod 2 min": "7",
                "mod 2 max": "7",
                "mod 4": "gold%",
                "mod 4 min": "10",
                "mod 4 max": "10",
                "value": "1000",
            },
            {
                "description": "row_13_upgrade_tier",
                "enabled": "1",
                "input 1": "weap,bas,uni",
                "input 2": "mls",
                "output": "useitem,mod,exc",
            },
            {
                "description": "row_14_rune_ladder_eth_potion",
                "enabled": "1",
                "input 1": "r05,qty=3",
                "input 2": "wms",
                "output": "r08",
            },
            {
                "description": "row_15_quest_op28",
                "enabled": "1",
                "input 1": "msf",
                "output": "hst",
                "op": "28",
            },
            {
                "description": "row_16_repair",
                "enabled": "1",
                "input 1": "weap,noe",
                "input 2": "r08",
                "output": "useitem,rep,qty=500",
            },
            {
                "description": "row_17_augment",
                "enabled": "1",
                "input 1": "tors",
                "input 2": "std",
                "output": "useitem",
                "mod 1": "augmented1",
                "mod 2": "mag%",
                "mod 2 min": "15",
                "mod 2 max": "15",
                "mod 3": "gold%",
                "mod 3 min": "30",
                "mod 3 max": "30",
            },
        ],
    }


def _locale_strings(locale: str) -> Dict[str, str]:
    catalogs = {
        "enUS": {
            "LootFilterInferiorRarity": "Inferior",
            "LootFilterNormalQuality": "Normal",
            "LootFilterExceptionalQuality": "Exceptional",
            "LootFilterEliteQuality": "Elite",
            "LootFilterSuperiorRarity": "Superior",
            "LootFilterMagicRarity": "Magic",
            "LootFilterRareRarity": "Rare",
            "LootFilterSetRarity": "Set",
            "LootFilterUniqueRarity": "Unique",
            "strethereal": "Ethereal (Cannot be Repaired)",
            "Socketable": "Socketed (%i)",
            "StrGemX3": "Weapons:",
            "armor": "Armor",
            "shlds": "Shields",
            "r_arm": "Body Armor",
            "r_off": "Offhand",
            "amule": "Amulets",
            "rings": "Rings",
            "charm": "Charms",
            "2han": "2Handed",
            "r05": "Eth Rune",
            "r08": "Ral Rune",
            "r20": "Lem Rune",
            "gpr": "Perfect Ruby",
            "gar": "Ascended Ruby",
            "std": "Standard of Heroes",
            "dsd": "The Divine Standard",
            "tds": "Hellfire Ashes",
            "brk": "Brick",
            "lmr": "Larzuk's Hammer",
            "mls": "Charsi's Malus",
            "bct": "Blood Crafting Tablet",
            "wms": "Thawing Potion",
            "xa2": "Eastern Shard",
            "msf": "Staff of Kings",
            "hst": "Horadric Staff",
            "PreCrafted Cold Rupture": "PreCrafted Cold Rupture",
            "Crafted Cold Rupture": "Crafted Cold Rupture",
            "Annihilus": "Annihilus",
            "Gelid": "Gelid",
            "ModStr2l": "Life Stolen Per Hit",
            "ModStr2u": "Damage Reduced",
            "ModCurseRes": "Curse Resistance",
            "ModMaxLifePct": "Increase Maximum Life",
            "ModStr2x": "All Resistances",
            "ModStr2m": "Better Chance of Getting Magic Items",
            "ModStr2n": "Extra Gold from Monsters",
            "Moditemenrescoldsk": "to Enemy Cold Resistance",
            "ModStrDamPierce": "to Enemy Physical Resistance",
            "ModColdSunder": "Monster Cold Immunity is Sundered",
            "ModStrColdRes": "Cold Resist",
            "ModStre9t": "Repairs Durability",
        },
        "deDE": {
            "LootFilterInferiorRarity": "Minderwertig",
            "LootFilterNormalQuality": "Normal",
            "LootFilterExceptionalQuality": "Außergewöhnlich",
            "LootFilterEliteQuality": "Elite",
            "LootFilterSuperiorRarity": "Hochwertig",
            "LootFilterMagicRarity": "Magisch",
            "LootFilterRareRarity": "Selten",
            "LootFilterSetRarity": "Set",
            "LootFilterUniqueRarity": "Einzigartig",
            "strethereal": "Ätherisch (Reparatur nicht möglich.)",
            "Socketable": "Gesockelt (%i)",
            "StrGemX3": "Waffen:",
            "armor": "Rüstung",
            "shlds": "Schilde",
            "r_arm": "Körperschutz",
            "r_off": "Nebenhand",
            "amule": "Amulette",
            "rings": "Ringe",
            "charm": "Zauber",
            "2han": "Zweihändig",
            "r05": "Eth-Rune",
            "r08": "Ral-Rune",
            "r20": "Lem-Rune",
            "gpr": "Perfekter Rubin",
            "gar": "Aufgestiegener Rubin",
            "std": "Standarte der Helden",
            "dsd": "Der göttliche Standard",
            "tds": "Höllenfeuer Asche",
            "brk": "Ziegel",
            "lmr": "Larzuks Hammer",
            "mls": "Charsis Malus",
            "bct": "Blut-Handwerkstafel",
            "wms": "Auftauelixier",
            "xa2": "Östlicher Splitter",
            "msf": "Stab der Könige",
            "hst": "Horadrim-Stab",
            "PreCrafted Cold Rupture": "Vorgefertigter Kältebruch",
            "Crafted Cold Rupture": "Gefertigter Kältebruch",
            "Annihilus": "Vernichtikus",
            "Gelid": "Eisig",
            "ModStr2l": "Abgesaugtes Leben pro Treffer",
            "ModStr2u": "Schaden reduziert",
            "ModCurseRes": "Fluchwiderstand",
            "ModMaxLifePct": "Maximales Leben erhöhen",
            "ModStr2x": "Alle Widerstände",
            "ModStr2m": "Bessere Chance, magischen Gegenstand zu erhalten",
            "ModStr2n": "Extragold von Monstern",
            "Moditemenrescoldsk": "zu Kältewiderstand des Feindes",
            "ModStrDamPierce": "zu physischem Widerstand des Feindes",
            "ModColdSunder": "Kälteimmunität durchbrochen",
            "ModStrColdRes": "Kältewiderstand",
            "ModStre9t": "Repariert Haltbarkeit",
        },
        "koKR": {
            "LootFilterInferiorRarity": "저급",
            "LootFilterNormalQuality": "보통",
            "LootFilterExceptionalQuality": "특급",
            "LootFilterEliteQuality": "정예",
            "LootFilterSuperiorRarity": "고급",
            "LootFilterMagicRarity": "마법",
            "LootFilterRareRarity": "희귀",
            "LootFilterSetRarity": "세트",
            "LootFilterUniqueRarity": "고유",
            "strethereal": "무형 (수리 불가)",
            "Socketable": "홈 있음 (%i)",
            "StrGemX3": "무기:",
            "armor": "갑옷",
            "shlds": "방패",
            "r_arm": "갑옷",
            "r_off": "보조 무기",
            "amule": "목걸이",
            "rings": "반지",
            "charm": "부적",
            "2han": "양손 무기",
            "r05": "에드 룬",
            "r08": "랄 룬",
            "r20": "렘 룬",
            "gpr": "최상급 루비",
            "gar": "승천한 루비",
            "std": "영웅들의 깃발",
            "dsd": "신성한 표준",
            "tds": "지옥 파이어 재",
            "brk": "벽돌",
            "lmr": "라르주크 망치",
            "mls": "찰시의 말루스",
            "bct": "혈액 제작 석판",
            "wms": "해빙 물약",
            "xa2": "동쪽 조각",
            "msf": "왕의 지팡이",
            "hst": "호라드림의 지팡이",
            "PreCrafted Cold Rupture": "제작 전 냉기 파괴",
            "Crafted Cold Rupture": "제작된 냉기 파괴",
            "Annihilus": "애니힐러스",
            "Gelid": "혹한의",
            "ModStr2l": "적중당 생명력 훔침",
            "ModStr2u": "피해 감소",
            "ModCurseRes": "저주 저항",
            "ModMaxLifePct": "최대 생명력 증가",
            "ModStr2x": "모든 저항",
            "ModStr2m": "마법 아이템 발견 확률 증가",
            "ModStr2n": "괴물에게서 얻는 금화 증가",
            "Moditemenrescoldsk": "적의 냉기 저항 감소",
            "ModStrDamPierce": "적의 물리 저항 감소",
            "ModColdSunder": "괴물의 냉기 면역이 파괴됨",
            "ModStrColdRes": "냉기 저항",
            "ModStre9t": "내구도 회복",
        },
    }
    return catalogs[locale]


class TestRecipesServiceMultiLocale(unittest.TestCase):
    def _build_bundle(self, locale: str):
        repo = FrozenRecipeRepo(_frozen_tables(), _locale_strings(locale), locale=locale)
        analyzer = CubeAnalyzerService(repo)
        raw = analyzer.analyze_raw_recipes()
        groups = analyzer.analyze_all_recipes()
        pages = RecipePresentationBuilder(analyzer, raw, groups).build()
        return analyzer, raw, groups, pages

    def test_recipe_ids_are_cubemain_row_indexes(self):
        def row(desc, inp, out, enabled="1"):
            return {"description": desc, "enabled": enabled, "version": "100", "numinputs": "1", "input 1": inp, "output": out}

        tables = _frozen_tables()
        # Descriptions repeat in cubemain; the game identifies a recipe by its row.
        tables["cubemain"] = [
            row("Socket Item", "amu", "useitem"),
            row("Disabled", "amu", "rin", enabled="0"),
            row("Socket Item", "rin", "useitem"),
        ]
        analyzer = CubeAnalyzerService(FrozenRecipeRepo(tables, _locale_strings("enUS")))
        recipes = analyzer.analyze_raw_recipes()
        self.assertEqual([("0", 0), ("2", 2)], [(r["id"], r["row_index"]) for r in recipes])
        self.assertTrue(all("status" not in r for r in recipes))

        pages = RecipePresentationBuilder(analyzer, recipes, analyzer.analyze_all_recipes()).build()
        self.assertEqual([0, 2], [r["row"] for r in pages["raw"]["rows"]])

    def test_rune_table_short_names_and_bullet_cleanup(self):
        from d2lib.domain.recipes import clean_recipe_display_text
        from d2lib.services.recipes import is_shorthand_item_name

        def row(desc, inputs, out):
            r = {"description": desc, "enabled": "1", "version": "100", "numinputs": str(len(inputs)), "output": out}
            for i, tok in enumerate(inputs, start=1):
                r[f"input {i}"] = tok
            return r

        tables = _frozen_tables()
        tables["misc"] = tables["misc"] + [
            {"name": "Scroll of Town Portal", "namestr": "tsc", "code": "tsc", "type": "scro", "level": "1", "levelreq": "0"},
        ]
        tables["cubemain"] = [
            row("3 Eth -> Thul", ["r05,qty=3"], "r10"),
            row("Thul + Ruby -> Eth", ["r10", "gpr"], "r05"),
            row("Amn + Ruby -> Thul", ["r11", "gpr"], "r10"),
        ]
        strings = dict(_locale_strings("enUS"), tsc="TP", r10="\u2022\u2022\u2022Thul Rune (10)\u2022\u2022\u2022")
        analyzer = CubeAnalyzerService(FrozenRecipeRepo(tables, strings))
        raw = analyzer.analyze_raw_recipes()
        pages = RecipePresentationBuilder(analyzer, raw, analyzer.analyze_all_recipes()).build()

        table = {entry["code"]: entry for entry in pages["materials"]["rune_table"]}
        self.assertEqual({"r05", "r10", "r11"}, set(table))
        self.assertEqual(2, len(table["r10"]["made_from"]))    # 3 Eth -> Thul, Amn + Ruby -> Thul
        self.assertEqual(1, len(table["r10"]["breaks_into"]))  # Thul + Ruby -> Eth
        self.assertEqual(1, len(table["r05"]["made_from"]))    # Thul + Ruby -> Eth
        self.assertEqual([], table["r05"]["breaks_into"])
        self.assertEqual([], table["r11"]["made_from"])
        self.assertEqual(1, len(table["r11"]["breaks_into"]))  # Amn + Ruby -> Thul

        # BK's enUS loot-filter short name falls back to the item's full name.
        self.assertEqual("Scroll of Town Portal", analyzer.get_item_name("tsc"))
        for short in ("TP", "FULL", "35%", "A", "\u2022FULL\u2022"):
            self.assertTrue(is_shorthand_item_name(short), short)
        for full in ("Scroll of Town Portal", "\ub9c8\uc744 \ucc28\uc6d0\ubb38", "\u0420\u0443\u043d\u0430"):
            self.assertFalse(is_shorthand_item_name(full), full)

        self.assertEqual("Thul Rune (10)", clean_recipe_display_text(table["r10"]["label"]))
        self.assertEqual("Zod Rune (33) + Perfect Ruby", clean_recipe_display_text("\u2022\u2022\u2022Zod Rune  (33)\u2022\u2022\u2022 + \u2022 Perfect Ruby"))

    def test_cube_op_conditions_follow_d2moo_semantics(self):
        tables = _frozen_tables()
        tables["itemstatcost"] = tables["itemstatcost"] + [
            {"*ID": "12", "Stat": "level"},
            {"*ID": "7", "Stat": "maxhp", "ValShift": "8", "descstrpos": "hp_label"},
            {"*ID": "0", "Stat": "strength", "descstrpos": "str_label"},
        ]
        strings = dict(_locale_strings("enUS"), hp_label="Life", str_label="Strength")
        analyzer = CubeAnalyzerService(FrozenRecipeRepo(tables, strings))

        def cond(op, param, value):
            return analyzer._format_op_condition({"op": op, "param": param, "value": value})

        self.assertEqual(("player", "Character Level 20+"), cond("3", "12", "20"))
        self.assertEqual(("player", "Character Level 20+"), cond("7", "12", "20"))
        self.assertEqual(("player", "Character Level <= 20"), cond("8", "12", "20"))
        self.assertEqual(("player", "Strength (base) >= 50"), cond("7", "0", "50"))
        self.assertEqual(("player", "Strength (bonus) = 5"), cond("14", "0", "5"))
        # value is compared after >> ValShift (maxhp ValShift 8: 25600 -> 100).
        self.assertEqual(("item", "Life >= 100"), cond("15", "7", "25600"))
        self.assertEqual(("item", "Strength (base) <= 50"), cond("20", "0", "50"))
        self.assertEqual(("item", "Strength (bonus) != 3"), cond("25", "0", "3"))
        for op in ("1", "2", "27", "28", "29"):
            self.assertEqual(("", ""), cond(op, "0", "1"))

    def test_unified_qualifier_hi_hiq_and_misc_item_type_names(self):
        for locale, sup_label, amul_label, ring_label in (
            ("enUS", "Superior", "Amulets", "Rings"),
            ("deDE", "Hochwertig", "Amulette", "Ringe"),
            ("koKR", "고급", "목걸이", "반지"),
        ):
            repo = FrozenRecipeRepo(_frozen_tables(), _locale_strings(locale), locale=locale)
            analyzer = CubeAnalyzerService(repo)
            self.assertEqual(analyzer.resolve_token("weap,hiq,nos"), f"{analyzer.get_item_name('weap')} ({sup_label}, unsocketed)")
            self.assertEqual(analyzer.resolve_token("tors,hi,nos"), f"{analyzer.get_item_name('tors')} ({sup_label}, unsocketed)")
            self.assertEqual(amul_label, analyzer.get_item_name("amul"))
            self.assertEqual(ring_label, analyzer.get_item_name("ring"))
            self.assertIn("mele", analyzer._item_type_ancestors("2han"))
            self.assertIn("weap", analyzer._item_type_ancestors("2han"))

    def test_code_driven_classification_and_cross_locale_invariance(self):
        baseline_counts = None
        for locale in ("enUS", "deDE", "koKR"):
            analyzer, raw, groups, pages = self._build_bundle(locale)
            group_by_id = {g["id"]: g for g in groups}

            # Every group and card count is identical across enUS/deDE/koKR.
            snapshot = (
                {g["id"]: len(g["recipes"]) for g in groups},
                [(s["id"], len(s["rows"])) for s in pages["crafting"]["sections"]],
                [(s["id"], len(s["summaries"])) for s in pages["corruptions"]["sections"]],
                [(f["filter_tags"], f["id"]) for f in pages["pierce"]["families"]],
                [(s["id"], len(s["rows"])) for s in pages["reforge_upgrade"]["sections"]],
            )
            if baseline_counts is None:
                baseline_counts = snapshot
            else:
                self.assertEqual(baseline_counts, snapshot)

            # Ascended Safety with missing gem code 'geg' still classifies under Ascended Safety, NOT Jewel.
            craft_titles = [s["title"] for s in pages["crafting"]["sections"]]
            self.assertIn("Ascended Safety", craft_titles)
            self.assertIn("Ascended Blood", craft_titles)
            self.assertIn("Tablet Blood", craft_titles)
            self.assertFalse(any("Jewel" in t for t in craft_titles))

            # Ascended Blood with pierce-dmg goes to ascended-crafting, NOT pierce-amulets; Ethereal variant from mod.
            self.assertEqual(2, len(group_by_id["ascended-crafting"]["recipes"]))
            self.assertEqual(2, len(group_by_id["pierce-amulets"]["recipes"]))
            asc_blood = next(s for s in pages["crafting"]["sections"] if s["title"] == "Ascended Blood")
            eth_variant = asc_blood["rows"][0]["variants"][0]["variant"]
            self.assertIn(analyzer.state_label("eth"), eth_variant)

            # Eth rune + potion ladder classifies into runes (never false-matched by 'eth').
            self.assertEqual(1, len(group_by_id["runes"]["recipes"]))
            # Quest op=28 classifies into portals-quests.
            self.assertEqual(1, len(group_by_id["portals-quests"]["recipes"]))

            # Raw descriptions remain opaque keys on raw_page, while player pages render generated localized titles.
            self.assertIn("row_14_rune_ladder_eth_potion", [r["description"] for r in pages["raw"]["rows"]])
            rune_row = next(s["rows"][0] for s in pages["materials"]["sections"] if s["id"] == "rune-ladders")
            self.assertNotIn("row_14_rune_ladder_eth_potion", rune_row["description"])
            self.assertIn("\u2192", rune_row["description"])

    def test_corruptions_sections_tags_and_multimod_localization(self):
        expected_sections = {
            "enUS": ("Standard of Heroes or The Divine Standard", "Standard of Heroes", "Hellfire Ashes", "Brick", "Socketed (2)", "Offhand"),
            "deDE": ("Standarte der Helden / Der göttliche Standard", "Standarte der Helden", "Höllenfeuer Asche", "Ziegel", "Gesockelt (2)", "Nebenhand"),
            "koKR": ("영웅들의 깃발 / 신성한 표준", "영웅들의 깃발", "지옥 파이어 재", "벽돌", "홈 있음 (2)", "보조 무기"),
        }
        for locale, (comb_title, std_title, tds_title, brick_lbl, sock2_lbl, offhand_lbl) in expected_sections.items():
            _analyzer, _raw, _groups, pages = self._build_bundle(locale)
            corruptions = pages["corruptions"]
            sections_by_id = {s["id"]: s for s in corruptions["sections"]}
            self.assertIn("either-standard-corruptions", sections_by_id)
            self.assertIn("standard-corruptions", sections_by_id)
            self.assertIn("material-tds", sections_by_id)

            self.assertEqual(comb_title, sections_by_id["either-standard-corruptions"]["title"])
            self.assertEqual(std_title, sections_by_id["standard-corruptions"]["title"])
            self.assertEqual(tds_title, sections_by_id["material-tds"]["title"])

            # shld (Offhand/Nebenhand/보조 무기) must tag as 'shields', NOT 'named-uniques', and merge std+dsd brick details.
            offhand_card = sections_by_id["either-standard-corruptions"]["summaries"][0]
            self.assertIn(offhand_lbl, offhand_card["title"])
            self.assertIn("shields", offhand_card["filter_tags"].split("|"))
            self.assertNotIn("named-uniques", offhand_card["filter_tags"].split("|"))
            brick_detail = offhand_card["outcomes"][0]["detail"]
            self.assertNotIn("corruption2", brick_detail)
            self.assertIn(brick_lbl, brick_detail)
            self.assertIn(_locale_strings(locale)["dsd"], brick_detail)

            # 2han inherits parent Brick from weap via dynamically inferred parents + shows localized Brick & Socketed(2).
            std_card = sections_by_id["standard-corruptions"]["summaries"][0]
            outcome_labels = [o["label"] for o in std_card["outcomes"]]
            self.assertIn(brick_lbl, outcome_labels)
            self.assertIn(sock2_lbl, outcome_labels)

            # tdS Annihilus card tagged as 'charms' and includes BOTH mod 2 (mag%) AND mod 4 (gold%) localized.
            tds_card = sections_by_id["material-tds"]["summaries"][0]
            self.assertIn("charms", tds_card["filter_tags"].split("|"))
            tds_label = tds_card["outcomes"][0]["label"]
            self.assertIn(_locale_strings(locale)["ModStr2m"], tds_label)
            self.assertIn(_locale_strings(locale)["ModStr2n"], tds_label)

            # MediaWiki renderer outputs dynamic localized corruption sections including Hellfire Ashes.
            mw_text = "\n".join(MediaWikiRenderer()._render_recipes_corruptions({"page": corruptions}, {}))
            self.assertIn(f"== {tds_title} ==", mw_text)
            self.assertIn(brick_lbl, mw_text)

    def test_pierce_unique_sunder_and_augment_titles_localized(self):
        for locale in ("enUS", "deDE", "koKR"):
            _analyzer, _raw, _groups, pages = self._build_bundle(locale)
            pierce_rows = pages["pierce"]["families"]
            self.assertEqual(2, len(pierce_rows))
            for row in pierce_rows:
                self.assertEqual("gelid", row["filter_tags"])
                self.assertEqual(_locale_strings(locale)["Gelid"], row["family"])
                self.assertNotIn("Unknown property", row["property"])
            sunder_row = next(r for r in pierce_rows if _locale_strings(locale)["Crafted Cold Rupture"] in r["result"])
            self.assertIn(_locale_strings(locale)["ModColdSunder"], sunder_row["property"])
            self.assertIn(_locale_strings(locale)["ModStrColdRes"], sunder_row["property"])

            # Augments appear condensed in augments section and not duplicated into reforge section.
            sec_by_id = {s["id"]: s for s in pages["reforge_upgrade"]["sections"]}
            self.assertIn("augments", sec_by_id)
            self.assertNotIn("reforge", sec_by_id)
            aug_title = sec_by_id["augments"]["rows"][0]["description"]
            self.assertNotIn("row_17_augment", aug_title)
            self.assertIn(_locale_strings(locale)["ModStr2m"], aug_title)


class TestRecipesBugFixesBatch3(unittest.TestCase):
    """Frozen regression tests for #86 (corruptions) and #87 (socketing, pierce, resolve_output, raw)."""

    def test_op18_named_unique_duplicate_amulet_brick_and_dsd_refund(self):
        tables = _frozen_tables()
        tables["itemtypes"].extend([
            {"ItemType": "Small Shield", "Code": "shie", "Equiv1": "shld"},
            {"ItemType": "Paladin Shield", "Code": "ashd", "Equiv1": "shld"},
        ])
        tables["armor"].append({"name": "Zakarum Shield", "namestr": "pac", "code": "pac", "type": "ashd", "level": "61"})
        tables["weapons"].append({"name": "Hydra Bow", "namestr": "6lw", "code": "6lw", "type": "bow", "level": "85"})
        tables["misc"].append({"name": "Zod Rune", "namestr": "r33", "code": "r33", "type": "rune", "level": "69", "levelreq": "69"})
        tables["uniqueitems"].extend([
            {"index": "Windforce", "code": "6lw", "prop1": "allskills", "min1": "1", "max1": "1"},
            {"index": "Dragonscale", "code": "pac", "prop1": "allskills", "min1": "1", "max1": "1"},
            {"index": "The Cranium Basher", "code": "pac", "prop1": "allskills", "min1": "1", "max1": "1"},
        ])
        tables["cubemain"] = [
            # Parent brick rows for weapons & armor uniques (op=16, val=300)
            {"description": "Brick", "enabled": "1", "input 1": "weap,uni", "input 2": "dsd", "op": "16", "param": "369", "value": "300", "output": "usetype,rar", "output b": "dsd", "mod 1": "corruption2"},
            {"description": "Brick", "enabled": "1", "input 1": "armo,uni", "input 2": "dsd", "op": "16", "param": "369", "value": "300", "output": "usetype,rar", "output b": "dsd", "mod 1": "corruption2"},
            # Named unique op=18 exact roll val=1000
            {"description": "Windforce", "enabled": "1", "input 1": "Windforce", "input 2": "dsd", "op": "18", "param": "369", "value": "1000", "output": "useitem", "output b": "dsd", "output c": "r33", "mod 1": "corruption2", "mod 2": "sock", "mod 2 min": "6", "mod 2 max": "6"},
            # Duplicate op=18 val=1000 sharing in1="Dragonscale"
            {"description": "Dragonscale", "enabled": "1", "input 1": "Dragonscale", "input 2": "dsd", "op": "18", "param": "369", "value": "1000", "output": "useitem", "output b": "dsd", "output c": "r33", "mod 1": "corruption2", "mod 2": "sock", "mod 2 min": "3", "mod 2 max": "3"},
            {"description": "The Cranium Basher", "enabled": "1", "input 1": "Dragonscale", "input 2": "dsd", "op": "18", "param": "369", "value": "1000", "output": "useitem", "output b": "dsd", "output c": "r33", "mod 1": "corruption2", "mod 2": "sock", "mod 2 min": "6", "mod 2 max": "6"},
            # Child weapon subtype so weap,uni is suppressed as parent-only
            {"description": "Bow Sock", "enabled": "1", "input 1": "bow,uni", "input 2": "dsd", "op": "16", "param": "369", "value": "1000", "output": "useitem", "output b": "dsd", "mod 1": "corruption2", "mod 2": "sock", "mod 2 min": "1", "mod 2 max": "1"},
            {"description": "Armor Sock", "enabled": "1", "input 1": "tors,uni", "input 2": "dsd", "op": "16", "param": "369", "value": "1000", "output": "useitem", "output b": "dsd", "mod 1": "corruption2", "mod 2": "sock", "mod 2 min": "1", "mod 2 max": "1"},
            # amu,uni inherits Brick from amul,uni, and std (consumable) stays separate from dsd (refunded via output b)
            {"description": "Brick", "enabled": "1", "input 1": "amul,uni", "input 2": "std", "op": "16", "param": "369", "value": "300", "output": "usetype,rar", "output b": "brk", "mod 1": "corruption2"},
            {"description": "Amulet", "enabled": "1", "input 1": "amu,uni", "input 2": "std", "op": "16", "param": "369", "value": "1000", "output": "useitem", "mod 1": "corruption2", "mod 2": "sock", "mod 2 min": "1", "mod 2 max": "1"},
            {"description": "Brick", "enabled": "1", "input 1": "amul,uni", "input 2": "dsd", "op": "16", "param": "369", "value": "300", "output": "usetype,rar", "output b": "dsd", "mod 1": "corruption2"},
            {"description": "Amulet", "enabled": "1", "input 1": "amu,uni", "input 2": "dsd", "op": "16", "param": "369", "value": "1000", "output": "useitem", "output b": "dsd", "mod 1": "corruption2", "mod 2": "sock", "mod 2 min": "1", "mod 2 max": "1"},
        ]
        strings = dict(_locale_strings("enUS"))
        strings.update({
            "shie": "Shields",
            "ashd": "Paladin Shields",
            "r33": "Zod Rune",
            "Windforce": "Windforce",
            "Dragonscale": "Dragonscale",
            "The Cranium Basher": "The Cranium Basher",
        })
        repo = FrozenRecipeRepo(tables, strings, locale="enUS")
        analyzer = CubeAnalyzerService(repo)
        raw = analyzer.analyze_raw_recipes()
        groups = analyzer.analyze_all_recipes()
        pages = RecipePresentationBuilder(analyzer, raw, groups).build()

        sections = {s["id"]: s for s in pages["corruptions"]["sections"]}
        self.assertIn("standard-corruptions", sections)
        self.assertIn("divine-corruptions", sections)
        self.assertNotIn("either-standard-corruptions", sections)

        divine_cards = {c["title"]: c for c in sections["divine-corruptions"]["summaries"]}
        wf = divine_cards["Windforce + The Divine Standard"]
        self.assertEqual(
            [
                ("30%", "Brick", "1-300"),
                ("69.9%", "Successful corruption roll", "301-999"),
                ("0.1%", "Socketed (6)", "1000"),
            ],
            [(o["chance"], o["label"], o["range"]) for o in wf["outcomes"]],
        )
        self.assertEqual("+ The Divine Standard, Zod Rune", wf["outcomes"][2]["detail"])

        ds = divine_cards["Dragonscale + The Divine Standard"]
        self.assertEqual(4, len(ds["outcomes"]))
        self.assertEqual(("0%", "Socketed (6)", "1000"), (ds["outcomes"][3]["chance"], ds["outcomes"][3]["label"], ds["outcomes"][3]["range"]))
        self.assertIn("Duplicate roll 1000 (The Cranium Basher)", ds["outcomes"][3]["detail"])

        # amu,uni inherits 30% Brick from amul,uni, suppresses Amulets (Unique), and separates std vs dsd
        self.assertNotIn("Amulets (Unique) + Standard of Heroes", {c["title"] for c in sections["standard-corruptions"]["summaries"]})
        self.assertNotIn("Amulets (Unique) + The Divine Standard", divine_cards)
        std_amu = next(c for c in sections["standard-corruptions"]["summaries"] if c["title"].startswith("Amulet (Unique)"))
        dsd_amu = divine_cards["Amulet (Unique) + The Divine Standard"]
        self.assertEqual([("30%", "Brick", "1-300"), ("70%", "Socketed (1)", "301-1000")], [(o["chance"], o["label"], o["range"]) for o in std_amu["outcomes"]])
        self.assertEqual("", std_amu["outcomes"][1]["detail"])
        self.assertEqual("+ The Divine Standard", dsd_amu["outcomes"][1]["detail"])

    def test_socketing_tiers_pierce_tiers_op_conditions_dyes_and_raw_filtering(self):
        tables = _frozen_tables()
        tables["itemtypes"].extend([
            {"ItemType": "Helmet", "Code": "helm", "Equiv1": "armo"},
            {"ItemType": "Bow Quiver", "Code": "bowq", "Equiv1": "misc"},
        ])
        tables["properties"].extend([
            {"code": "att", "func1": "1", "stat1": "tohit"},
            {"code": "levelreq", "func1": "1", "stat1": "item_levelreq", "*Tooltip": "Required Level: #"},
            {"code": "mag%/lvl", "func1": "1", "stat1": "item_find_magic_perlevel"},
            {"code": "dyewhite1", "func1": "1", "stat1": "dyewhite"},
            {"code": "dyeblack1", "func1": "1", "stat1": "dyeblack"},
            {"code": "dyed1", "func1": "1", "stat1": "dyed"},
            {"code": "state", "func1": "1", "stat1": "state"},
        ])
        tables["itemstatcost"].extend([
            {"*ID": "12", "Stat": "level"},
            {"*ID": "371", "Stat": "dyewhite", "descfunc": "3", "descval": "", "descstrpos": "dw1", "descstrneg": "dw1"},
            {"*ID": "372", "Stat": "dyeblack", "descfunc": "3", "descval": "", "descstrpos": "db1", "descstrneg": "db1"},
            {"*ID": "373", "Stat": "dyed", "descfunc": "0", "descval": "", "descstrpos": "dyed", "descstrneg": "dyed"},
            {"Stat": "tohit", "descfunc": "1", "descval": "1", "descstrpos": "ModStr1e"},
            {"Stat": "item_levelreq"},
            {"Stat": "item_find_magic_perlevel", "descfunc": "2", "descval": "1", "descstrpos": "ModStr2m"},
            {"Stat": "state", "descfunc": "1", "descval": "1", "descstrpos": "ModState"},
        ])
        tables["misc"].extend([
            {"name": "Arrows", "namestr": "aqv", "code": "aqv", "type": "bowq", "level": "1"},
            {"name": "Scroll of Town Portal", "namestr": "tsc", "code": "tsc", "type": "misc", "level": "1"},
            {"name": "Chipped Amethyst", "namestr": "gcv", "code": "gcv", "type": "gem", "level": "1"},
            {"name": "El Rune", "namestr": "r01", "code": "r01", "type": "rune", "level": "11"},
            {"name": "Black Dye", "namestr": "db1", "code": "db1", "type": "spot", "level": "1"},
            {"name": "Dye Cleanser", "namestr": "1dr", "code": "1dr", "type": "spot", "level": "1"},
        ])
        tables["magicprefix"].extend([
            {"Name": "Gelid", "mod1code": "pierce-cold", "mod1min": "1", "mod1max": "1"},
            {"Name": "Gelid", "mod1code": "pierce-cold", "mod1min": "1", "mod1max": "2"},
            {"Name": "Gelid", "mod1code": "pierce-cold", "mod1min": "1", "mod1max": "3"},
            {"Name": "Gelid", "mod1code": "pierce-cold", "mod1min": "1", "mod1max": "4"},
            {"Name": "Gelid", "mod1code": "pierce-cold", "mod1min": "2", "mod1max": "8"},
        ])
        tables["cubemain"] = [
            # Larzuk 3 tiers for torsos: Normal/Inf/Sup=6, Mag=1-2, Rare/Set/Uni/Crf=1
            {"description": "Armor", "enabled": "1", "input 1": "tors,nor,nos", "input 2": "lmr", "output": "useitem", "mod 1": "sock", "mod 1 min": "6", "mod 1 max": "6"},
            {"description": "Armor Sup", "enabled": "1", "input 1": "tors,hiq,nos", "input 2": "lmr", "output": "useitem", "mod 1": "sock", "mod 1 min": "6", "mod 1 max": "6"},
            {"description": "Armor Mag", "enabled": "1", "input 1": "tors,mag,nos", "input 2": "lmr", "output": "useitem", "mod 1": "sock", "mod 1 min": "1", "mod 1 max": "2"},
            {"description": "Armor Uni", "enabled": "1", "input 1": "tors,uni,nos", "input 2": "lmr", "output": "useitem", "mod 1": "sock", "mod 1 min": "1", "mod 1 max": "1"},
            # Pierce 5 tiers + sunder
            {"description": "Gelid SC", "enabled": "1", "input 1": "cm1,mag", "input 2": "r20", "input 3": "gpr", "input 4": "xa2", "output": "useitem,pre=2", "mod 1": "pierce-cold", "mod 1 min": "1", "mod 1 max": "1"},
            {"description": "Gelid Ring", "enabled": "1", "input 1": "ring,mag", "input 2": "r20", "input 3": "gpr", "input 4": "xa2", "output": "useitem,pre=3", "mod 1": "pierce-cold", "mod 1 min": "1", "mod 1 max": "2"},
            {"description": "Gelid Amul", "enabled": "1", "input 1": "amu,mag", "input 2": "r20", "input 3": "gpr", "input 4": "xa2", "output": "useitem,pre=4", "mod 1": "pierce-cold", "mod 1 min": "1", "mod 1 max": "3"},
            {"description": "Gelid Weapon", "enabled": "1", "input 1": "weap,mag", "input 2": "r20", "input 3": "gpr", "input 4": "xa2", "output": "useitem,pre=5", "mod 1": "pierce-cold", "mod 1 min": "1", "mod 1 max": "4"},
            {"description": "Gelid Armor", "enabled": "1", "input 1": "tors,mag", "input 2": "r20", "input 3": "gpr", "input 4": "xa2", "output": "useitem,pre=6", "mod 1": "pierce-cold", "mod 1 min": "2", "mod 1 max": "8"},
            {"description": "Gelid Sunder", "enabled": "1", "input 1": "PreCrafted Cold Rupture", "input 2": "r20", "input 3": "gpr", "input 4": "xa2", "output": "Crafted Cold Rupture"},
            # Arrows op=3 level 25+ & 40+
            {"description": "Arrows 25", "enabled": "1", "op": "3", "param": "12", "value": "25", "input 1": "aqv", "input 2": "tsc", "output": "aqv", "mod 1": "sock", "mod 1 min": "2", "mod 1 max": "2", "mod 2": "mag%/lvl", "mod 2 min": "4", "mod 2 max": "4"},
            {"description": "Arrows 40", "enabled": "1", "op": "3", "param": "12", "value": "40", "input 1": "aqv", "input 2": "tsc", "output": "aqv", "mod 1": "sock", "mod 1 min": "3", "mod 1 max": "3", "mod 2": "mag%/lvl", "mod 2 min": "4", "mod 2 max": "4"},
            # Dye apply & Remove Black
            {"description": "Black", "enabled": "1", "op": "16", "param": "373", "value": "0", "input 1": "tors", "input 2": "db1", "output": "useitem", "mod 1": "state", "mod 1 param": "234", "mod 1 min": "1", "mod 1 max": "1", "mod 2": "dyeblack1", "mod 2 min": "1", "mod 2 max": "1", "mod 3": "dyed1", "mod 3 min": "1", "mod 3 max": "1"},
            {"description": "Remove Black", "enabled": "1", "op": "18", "param": "372", "value": "1", "input 1": "tors", "input 2": "1dr", "output": "useitem", "mod 1": "state", "mod 1 param": "234", "mod 1 min": "-1", "mod 1 max": "-1", "mod 2": "dyeblack1", "mod 2 min": "-1", "mod 2 max": "-1", "mod 3": "dyed1", "mod 3 min": "-1", "mod 3 max": "-1"},
            # Tempered weapon with several output mods
            {"description": "Tempered Weapon", "enabled": "1", "input 1": "weap,tmp", "input 2": "r01", "input 3": "gcv", "output": "useitem", "mod 1": "levelreq", "mod 1 min": "2", "mod 1 max": "2", "mod 2": "att", "mod 2 min": "30", "mod 2 max": "50"},
        ]
        strings = dict(_locale_strings("enUS"))
        strings.update({
            "LootFilterTemperedRarity": "Tempered",
            "helm": "Helmet",
            "aqv": "Arrows",
            "tsc": "Scroll of Town Portal",
            "gcv": "Chipped Amethyst",
            "r01": "El Rune",
            "db1": "Dyed: Black",
            "1dr": "Dye Cleanser",
            "dw1": "Dyed: White",
            "dyed": "dyed",
            "ModStr1e": "to Attack Rating",
            "StrItemLevelReq": "Required Level:",
            "ModState": "Grants State:",
        })
        repo = FrozenRecipeRepo(tables, strings, locale="enUS")
        analyzer = CubeAnalyzerService(repo)
        raw = analyzer.analyze_raw_recipes()
        groups = analyzer.analyze_all_recipes()
        pages = RecipePresentationBuilder(analyzer, raw, groups).build()

        # No [Extra: anywhere in raw outputs or pierce results
        for r in raw:
            self.assertFalse(any("[Extra:" in out for out in r["outputs"]), r)

        # Larzuk split into 3 distinct tiers (6, 1-2, 1)
        sock_sec = next(s for s in pages["reforge_upgrade"]["sections"] if s["id"] == "sockets")
        lmr_rows = [r for r in sock_sec["rows"] if "Larzuk" in r["description"]]
        self.assertEqual(3, len(lmr_rows))
        self.assertEqual(
            {"Socketed (1)", "Socketed (1-2)", "Socketed (6)"},
            {r["description"].split(":", 1)[0] for r in lmr_rows},
        )

        # Pierce preserves 5 distinct tiers + sunder and includes (Magic) qualifier without [Extra:
        pierce_rows = pages["pierce"]["families"]
        self.assertEqual(6, len(pierce_rows))
        self.assertEqual(["1% to Enemy Cold Resistance", "1-2% to Enemy Cold Resistance", "1-3% to Enemy Cold Resistance", "1-4% to Enemy Cold Resistance", "2-8% to Enemy Cold Resistance"], [r["property"] for r in pierce_rows[:5]])
        self.assertIn("Rings (Magic)", pierce_rows[1]["item_types"])
        self.assertNotIn("[Extra:", pierce_rows[0]["result"])

        # Arrows op=3 Level requirement, Remove Black vs Black, Tempered Weapon multi-mod
        raw_by_desc = {r["description"]: r for r in raw}
        self.assertIn("Requires: Character Level 40+", raw_by_desc["Arrows 40"]["inputs"])
        self.assertIn("Socketed (3)", raw_by_desc["Arrows 40"]["outputs"][0])
        self.assertEqual(["Armor (Not Dyed)", "Dyed: Black"], raw_by_desc["Black"]["inputs"])
        self.assertIn("Dyed: Black", raw_by_desc["Black"]["outputs"][0])
        self.assertEqual(["Armor (Dyed: Black)", "Dye Cleanser"], raw_by_desc["Remove Black"]["inputs"])
        self.assertIn("Removes Dyed: Black", raw_by_desc["Remove Black"]["outputs"][0])
        self.assertIn("Required Level: 2", raw_by_desc["Tempered Weapon"]["outputs"][0])
        self.assertIn("+30-50 to Attack Rating", raw_by_desc["Tempered Weapon"]["outputs"][0])

        # A blank enabled cell is disabled; the raw page lists every enabled row.
        self.assertFalse(CubeAnalyzerService._is_enabled_recipe_row({"description": "x", "enabled": "", "input 1": "amu", "output": "rin"}))
        raw_descs = [r["description"] for r in pages["raw"]["rows"]]
        self.assertEqual(15, len(raw_descs))

    def test_holiday_gift_recipes_group_label_and_sort_numerically(self):
        tables = _frozen_tables()
        tables["misc"].extend([
            {"name": "Event Gift", "namestr": "gft", "code": "gft", "type": "spot"},
            {"name": "Event Gift 1", "namestr": "gft", "code": "y01", "type": "spot"},
            {"name": "Event Gift 100", "namestr": "gft", "code": "y00", "type": "spot"},
            {"name": "Event Gift z01", "namestr": "gft", "code": "z01", "type": "spot"},
        ])
        tables["cubemain"] = [
            {"description": "Seasonal Gift z01", "enabled": "1", "input 1": "z01", "output": "r08"},
            {"description": "Seasonal Gift 100", "enabled": "1", "input 1": "y00", "output": "r08"},
            {"description": "Seasonal Gift 1", "enabled": "1", "input 1": "y01", "output": "r08"},
        ]
        strings = _locale_strings("enUS")
        strings["gft"] = "Holiday Gift"
        repo = FrozenRecipeRepo(tables, strings, locale="enUS")
        analyzer = CubeAnalyzerService(repo)
        groups = analyzer.analyze_all_recipes()
        raw = analyzer.analyze_raw_recipes()
        pages = RecipePresentationBuilder(analyzer, raw, groups).build()

        gift_group = next(g for g in groups if g["id"] == "holiday-gifts")
        self.assertEqual(["Seasonal Gift 1", "Seasonal Gift 100", "Seasonal Gift z01"], [r["description"] for r in gift_group["recipes"]])

        gift_sec = next(s for s in pages["materials"]["sections"] if s["id"] == "holiday-gifts")
        titles = [r["description"] for r in gift_sec["rows"]]
        self.assertEqual(3, len(titles))
        self.assertIn("Holiday Gift \u2014 Gift #1 \u2192", titles[0])
        self.assertIn("Holiday Gift \u2014 Gift #100 \u2192", titles[1])
        self.assertIn("Holiday Gift \u2014 Uber Gift #101 (z01) \u2192", titles[2])


if __name__ == "__main__":
    unittest.main()

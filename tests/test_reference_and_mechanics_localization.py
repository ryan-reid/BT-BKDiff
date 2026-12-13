import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.repository import strip_d2_formatting
from d2lib.services.base import _summarize_excel_diff
from d2lib.services.drops import DropSourceAnalyzerService
from d2lib.services.mechanics import MechanicsAnalyzerService
from d2lib.services.references import REFERENCE_GROUPS, ReferenceAnalyzerService
from d2lib.services.resolver import PropertyResolverService
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.renderers import HtmlWikiRenderer


class _FakeRepo:
    def __init__(self, tables: dict, strings: dict | None = None):
        self.mpq_path = ""
        self._tables = tables
        self.strings = {k.lower(): v for k, v in (strings or {}).items()}

    def get_excel_table(self, table_name: str):
        return list(self._tables.get(table_name, []))

    def get_string(self, key: str) -> str:
        if not key:
            return ""
        return strip_d2_formatting(self.strings.get(key.lower(), key))

    def load_tsv(self, file_path: str):
        return []


class TestReferenceAndMechanicsLocalization(unittest.TestCase):
    def test_fixed_reference_columns_and_localization(self):
        tables = {
            "charstats": [
                {"class": "Amazon", "StrAllSkills": "ModStr3a", "StrClassOnly": "AmaOnly"},
                {"class": "Sorceress", "StrAllSkills": "ModStr3d", "StrClassOnly": "SorOnly"},
            ],
            "monstats": [
                {"Id": "roguehire", "*hcIdx": "271", "NameStr": "Rogue", "MonStatsEx": "rogue1", "MonProp": ""},
                {"Id": "fallenshaman1", "*hcIdx": "18", "NameStr": "FallenShaman", "MonStatsEx": "fallshaman", "MonProp": "FallenShaman"},
            ],
            "weapons": [
                {"code": "hbw", "name": "Hunter's Bow", "namestr": "hbw"},
            ],
            "armor": [],
            "misc": [
                {"code": "rin", "name": "Ring", "namestr": "rin"},
            ],
            "skills": [
                {"skill": "Fire Arrow", "charclass": "ama", "skilldesc": "fire arrow", "srvstfunc": "1"},
            ],
            "skilldesc": [
                {"skilldesc": "fire arrow", "str name": "Skillname8", "desctexta1": "StrSkill1", "desccalca1": "10", "desctexta2": "StrSkill2", "desccalca2": "20"},
            ],
            "shrines": [
                {
                    "Name": "Gem Shrine",
                    "*Shrine Type": "Gem",
                    "*Effect": "Upgrade a gem",
                    "Code": "18",
                    "Arg0": "1",
                    "Arg1": "2",
                    "Duration in frames": "3000",
                    "reset time in minutes": "5",
                    "rarity": "3",
                    "StringName": "ShrId18",
                    "StringPhrase": "ShrMsg18",
                    "LevelMin": "1",
                }
            ],
            "hireling": [
                {
                    "Hireling": "Rogue Scout",
                    "Act": "1",
                    "Difficulty": "2",
                    "HireDesc": "strhirespecial1",
                    "Version": "100",
                    "Id": "2",
                    "Class": "271",
                    "Level": "36",
                    "Gold": "1500",
                    "Skill1": "Fire Arrow",
                }
            ],
            "monlvl": [
                {"Level": "85", "L-AC": "10", "L-TH": "20", "L-HP": "30", "AC(H)": "100", "TH(H)": "200", "HP(H)": "300"},
            ],
            "npc": [
                {"npc": "Charsi", "buy mult": "100", "sell mult": "50", "rep mult": "25"},
            ],
            "gamble": [
                {"name": "ring", "code": "rin"},
            ],
            "inventory": [
                {"class": "Amazon", "invLeft": "320"},
            ],
            "states": [
                {"state": "freeze", "*ID": "1", "group": "2"},
            ],
            "overlay": [
                {"overlay": "frozen", "Filename": "frz", "version": "100", "*Frames": "16"},
            ],
            "monpreset": [
                {"Act": "1", "Place": "fallenshaman1"},
            ],
            "objects": [
                {"Name": "CairnStone", "*ID": "17", "Class": "CairnStone", "Token": "C0"},
            ],
            "missiles": [
                {"Missile": "firearrow", "*ID": "9", "Skill": "Fire Arrow"},
            ],
            "monseq": [
                {"sequence": "bearattack", "mode": "A1", "frame": "4", "dir": "1", "event": "1"},
            ],
            "superuniques": [
                {"Name": "Bishibosh", "Class": "fallenshaman1", "Mod1": "8"},
            ],
            "monstats2": [
                {"Id": "fallshaman", "Height": "3"},
            ],
            "monprop": [
                {"Id": "FallenShaman", "prop1": "res-fire", "min1": "25", "max1": "25"},
            ],
        }
        strings_de = {
            "Amazon": "Amazone",
            "Sorceress": "Zauberin",
            "Rogue": "[fs]Jägerin",
            "FallenShaman": "Gefallenen-Schamane",
            "rin": "Der Ring",
            "ShrId18": "Edelstein-Schrein",
            "ShrMsg18": "Ein wundervoller Edelstein!",
            "Skillname8": "Feuerpfeil",
            "StrSkill1": "Feuerschaden",
            "StrSkill2": "Angriffswert",
            "strhirespecial1": "Feuerpfeil",
            "strCreateGameNightmareText": "Qual",
            "Bishibosh": "Bishibosh DE",
            "res-fire": "Feuer-Widerstand",
            "ModStr1a": "%+d%% Feuer-Widerstand",
        }
        repo = _FakeRepo(tables, strings_de)
        service = ReferenceAnalyzerService(repo, PropertyResolverService(repo))
        pages = {page["slug"]: page for page in service.build_pages(tables.keys())}

        shrines_row = next(s for s in pages["states-shrines"]["sections"] if s["table"] == "shrines")["rows"][0]
        self.assertEqual(shrines_row["label"], "Edelstein-Schrein")
        shrine_fields = {f["label"]: f["value"] for f in shrines_row["fields"]}
        self.assertEqual(shrine_fields["StringName"], "Edelstein-Schrein")
        self.assertEqual(shrine_fields["StringPhrase"], "Ein wundervoller Edelstein!")
        self.assertEqual(shrine_fields["Duration in frames"], "3000")
        self.assertIn("ShrId18", shrines_row["search_text"])

        states_fields = {f["label"]: f["value"] for f in next(s for s in pages["states-shrines"]["sections"] if s["table"] == "states")["rows"][0]["fields"]}
        self.assertEqual(states_fields["*ID"], "1")
        overlay_fields = {f["label"]: f["value"] for f in next(s for s in pages["states-shrines"]["sections"] if s["table"] == "overlay")["rows"][0]["fields"]}
        self.assertEqual(overlay_fields["*Frames"], "16")

        economy = {s["table"]: s["rows"][0] for s in pages["economy"]["sections"]}
        self.assertEqual(economy["hireling"]["label"], "Jägerin · Feuerpfeil · Qual")
        hire_fields = {f["label"]: f["value"] for f in economy["hireling"]["fields"]}
        self.assertEqual(hire_fields["Hireling"], "Jägerin")
        self.assertEqual(hire_fields["Difficulty"], "Qual")
        self.assertEqual(hire_fields["Skill1"], "Feuerpfeil")
        self.assertEqual({f["label"]: f["value"] for f in economy["npc"]["fields"]}["buy mult"], "100")
        self.assertEqual(economy["gamble"]["label"], "Der Ring")
        self.assertEqual(economy["inventory"]["label"], "Amazone")

        monsters = {s["table"]: s["rows"][0] for s in pages["monster-specials"]["sections"] if s["rows"]}
        self.assertEqual({f["label"]: f["value"] for f in monsters["monlvl"]["fields"]}["AC(H)"], "100")
        self.assertEqual(monsters["superuniques"]["label"], "Bishibosh DE")
        self.assertEqual(monsters["monstats2"]["label"], "Gefallenen-Schamane")
        self.assertEqual(monsters["monprop"]["label"], "Gefallenen-Schamane")

        areas = {s["table"]: s["rows"][0] for s in pages["area-structure"]["sections"] if s["rows"]}
        self.assertEqual(areas["monpreset"]["label"], "Act 1 · Gefallenen-Schamane")
        self.assertEqual({f["label"]: f["value"] for f in areas["objects"]["fields"]}["*ID"], "17")

        skills_support = {s["table"]: s["rows"][0] for s in pages["skill-support"]["sections"] if s["rows"]}
        self.assertEqual(skills_support["skills"]["label"], "Feuerpfeil")
        self.assertEqual({f["label"]: f["value"] for f in skills_support["skills"]["fields"]}["charclass"], "Amazone")
        self.assertEqual(skills_support["skilldesc"]["label"], "Feuerpfeil")
        self.assertEqual({f["label"]: f["value"] for f in skills_support["missiles"]["fields"]}["*ID"], "9")
        self.assertEqual({f["label"]: f["value"] for f in skills_support["missiles"]["fields"]}["Skill"], "Feuerpfeil")
        self.assertEqual(skills_support["monseq"]["label"], "bearattack")
        self.assertEqual({f["label"]: f["value"] for f in skills_support["monseq"]["fields"]}["frame"], "4")

        # Sanity check that every table config in REFERENCE_GROUPS was exercised
        configured = {t["name"] for g in REFERENCE_GROUPS for t in g["tables"]}
        self.assertTrue({"shrines", "hireling", "monlvl", "npc", "gamble", "states", "overlay", "monpreset", "objects", "missiles", "monseq"} <= configured)

    def test_mechanics_localizes_difficulty_names_with_fallback(self):
        bk_tables = {
            "experience": [],
            "difficultylevels": [{"Name": "Normal", "ResistPenalty": "0"}, {"Name": "Hell", "ResistPenalty": "-140"}],
        }
        rt_tables = {
            "experience": [],
            "difficultylevels": [{"Name": "Normal", "ResistPenalty": "0"}, {"Name": "Hell", "ResistPenalty": "-100"}],
        }
        bk_repo = _FakeRepo(
            bk_tables,
            {
                "strCreateGameNormalText": "Pain",
                "strCreateGameNightmareText": "Agony",
                "strCreateGameHellText": "Insanity",
            },
        )
        rt_repo = _FakeRepo(rt_tables, {})
        summary = MechanicsAnalyzerService(bk_repo, rt_repo).analyze_mechanics()
        self.assertEqual(len(summary["difficulty_changes"]), 1)
        self.assertEqual(summary["difficulty_changes"][0]["difficulty"], "Insanity")
        self.assertEqual(summary["difficulty_changes"][0]["difficulty_id"], "hell")

        # Falls back cleanly when strCreateGame*Text keys are absent
        fallback_repo = _FakeRepo(bk_tables, {})
        fallback_summary = MechanicsAnalyzerService(fallback_repo, rt_repo).analyze_mechanics()
        self.assertEqual(fallback_summary["difficulty_changes"][0]["difficulty"], "Hell")

    def test_affix_comparison_canonical_order_and_status_across_locales(self):
        from d2lib.wiki.comparison import affix_card_contexts

        def make_tables(dmg_min: str, dmg_max: str, white_code: str, white_val: str):
            return {
                "charstats": [],
                "monstats": [],
                "weapons": [],
                "armor": [],
                "misc": [],
                "skills": [],
                "skilldesc": [],
                "montype": [],
                "itemtypes": [
                    {"Code": "weap", "ItemType": "Weapon"},
                ],
                "properties": [
                    {"code": "att", "stat1": "tohit", "func1": "1"},
                    {"code": "dmg%", "stat1": "dmgpercent", "func1": "5"},
                    {"code": "mag%", "stat1": "magic_find", "func1": "1"},
                    {"code": "red-dmg", "stat1": "normal_damage_reduction", "func1": "1"},
                ],
                "itemstatcost": [
                    {"Stat": "tohit", "descfunc": "1", "descval": "1", "descstrpos": "ModStr1c"},
                    {"Stat": "dmgpercent", "descfunc": "4", "descval": "1", "descstrpos": "strModEnhancedDamage"},
                    {"Stat": "magic_find", "descfunc": "4", "descval": "1", "descstrpos": "ModStrMF"},
                    {"Stat": "normal_damage_reduction", "descfunc": "1", "descval": "2", "descstrpos": "ModStrDR"},
                ],
                "magicprefix": [
                    {
                        "Name": "Master's",
                        "spawnable": "1",
                        "rare": "1",
                        "level": "56",
                        "levelreq": "48",
                        "itype1": "weap",
                        "frequency": "5",
                        "group": "105",
                        "version": "100",
                        "mod1code": "att",
                        "mod1param": "",
                        "mod1min": "151",
                        "mod1max": "250",
                        "mod2code": "dmg%",
                        "mod2param": "",
                        "mod2min": dmg_min,
                        "mod2max": dmg_max,
                    },
                    {
                        "Name": "White",
                        "spawnable": "1",
                        "rare": "1",
                        "level": "14",
                        "levelreq": "14",
                        "itype1": "weap",
                        "frequency": "3",
                        "group": "201",
                        "version": "100",
                        "mod1code": white_code,
                        "mod1param": "",
                        "mod1min": white_val,
                        "mod1max": white_val,
                    },
                ],
                "magicsuffix": [],
                "automagic": [],
            }

        en_strings = {
            "Master's": "Master's",
            "White": "White",
            "Weapon": "Weapons",
            "ModStr1c": "to Attack Rating",
            "strModEnhancedDamage": "Enhanced Damage",
            "ModStrMF": "Better Chance of Getting Magic Items",
            "ModStrDR": "Damage Reduced by",
        }
        # Reversed property alphabetical sort in Korean, plus slightly different base vs target text for same code
        ko_base_strings = {
            "Master's": "달인의",
            "White": "하얀",
            "Weapon": "무기",
            "ModStr1c": "명중률",
            "strModEnhancedDamage": "피해 증가",
            "ModStrMF": "마법 아이템 발견 확률 증가",
            "ModStrDR": "적에게 받는 피해 감소",
        }
        ko_new_strings = dict(ko_base_strings, ModStrDR="피해 감소")

        base_tables = make_tables("101", "150", "red-dmg", "5")
        new_tables = make_tables("201", "250", "red-dmg", "5")

        def run_compare(base_str, new_str):
            base_repo = _FakeRepo(base_tables, base_str)
            new_repo = _FakeRepo(new_tables, new_str)
            base_svc = ReferenceAnalyzerService(base_repo, PropertyResolverService(base_repo))
            new_svc = ReferenceAnalyzerService(new_repo, PropertyResolverService(new_repo))
            rows = {r["label"]: r for r in new_svc._compare_affixes("magicprefix", base_svc)}
            return rows

        en_rows = run_compare(en_strings, en_strings)
        ko_rows = run_compare(ko_base_strings, ko_new_strings)

        # Canonical signatures keep White as Unchanged even though Korean baseline vs target wording differed
        self.assertEqual("Unchanged", en_rows["White"]["status"])
        self.assertEqual("Unchanged", ko_rows["하얀"]["status"])

        # Canonical property ordering keeps Master's aligned as 2 rows (att same, dmg% changed) in all locales
        self.assertEqual("Changed", en_rows["Master's"]["status"])
        self.assertEqual("Changed", ko_rows["달인의"]["status"])
        en_card, = affix_card_contexts(en_rows["Master's"])
        ko_card, = affix_card_contexts(ko_rows["달인의"])
        self.assertEqual([r["status"] for r in en_card["property_rows"]], [r["status"] for r in ko_card["property_rows"]])
        self.assertEqual(["same", "changed"], [r["status"] for r in ko_card["property_rows"]])

    def test_monprop_nm_hell_monai_monumod_names_affix_key_alignment_removed_spawnable_and_classic_legacy(self):
        from d2lib.wiki.comparison import affix_card_contexts

        tables = {
            "itemtypes": [
                {"Code": "weap", "ItemType": "Weapons"},
                {"Code": "orb", "ItemType": "Orb"},
            ],
            "properties": [
                {"code": "cast2", "func1": "1", "stat1": "item_fastercastrate"},
                {"code": "knock", "func1": "1", "stat1": "item_knockback"},
                {"code": "fade", "func1": "1", "stat1": "fade"},
                {"code": "dmg%", "func1": "5", "stat1": "dmgpercent"},
                {"code": "att", "func1": "1", "stat1": "tohit"},
            ],
            "itemstatcost": [
                {"Stat": "item_fastercastrate", "descfunc": "4", "descval": "1", "descstrpos": "ModStr4c"},
                {"Stat": "item_knockback", "descfunc": "3", "descval": "0", "descstrpos": "ModStrKb"},
                {"Stat": "fade", "descfunc": "3", "descval": "0", "descstrpos": "ModStrFade"},
                {"Stat": "dmgpercent", "descfunc": "4", "descval": "1", "descstrpos": "strModEnhancedDamage"},
                {"Stat": "tohit", "descfunc": "1", "descval": "1", "descstrpos": "ModStr1c"},
            ],
            "monstats": [
                {"Id": "mephisto", "NameStr": "Mephisto", "MonProp": "mephisto"},
                {"Id": "bloodraven", "NameStr": "Blood Raven", "MonProp": "bloodraven"},
                {"Id": "irongolem", "NameStr": "Iron Golem", "MonProp": "irongolem"},
            ],
            "monprop": [
                {"Id": "mephisto", "prop1 (N)": "cast2", "min1 (N)": "15", "max1 (N)": "15", "prop1 (H)": "cast2", "min1 (H)": "30", "max1 (H)": "30"},
                {"Id": "bloodraven", "prop1 (H)": "knock", "min1 (H)": "1", "max1 (H)": "1", "chance1 (H)": "50"},
                {"Id": "irongolem", "prop1": "fade", "min1": "16", "max1": "16", "prop1 (N)": "fade", "min1 (N)": "16", "max1 (N)": "16", "prop1 (H)": "fade", "min1 (H)": "16", "max1 (H)": "16"},
            ],
            "monai": [{"AI": "Skeleton", "*aip1": "Approach Enemy"}],
            "monumod": [{"uniquemod": "auraenchanted", "id": "30", "enabled": "1"}],
            "magicprefix": [
                {"Name": "Jagged", "version": "0", "spawnable": "1", "frequency": "9", "level": "1", "itype1": "weap", "mod1code": "dmg%", "mod1min": "1", "mod1max": "20"},
                {"Name": "Jagged", "version": "1", "spawnable": "1", "frequency": "9", "level": "1", "itype1": "weap", "mod1code": "dmg%", "mod1min": "10", "mod1max": "20"},
                {"Name": "Arcing", "version": "100", "spawnable": "0", "frequency": "1", "level": "60", "levelreq": "50", "itype1": "weap", "etype1": "orb", "mod1code": "att", "mod1min": "10", "mod1max": "20"},
            ],
            "magicsuffix": [],
            "automagic": [],
        }
        old_tables = {
            **tables,
            "magicprefix": [
                {"Name": "Arcing", "version": "100", "spawnable": "1", "rare": "1", "frequency": "1", "level": "60", "levelreq": "50", "itype1": "weap", "mod1code": "att", "mod1min": "10", "mod1max": "20"},
            ],
            "magicsuffix": [
                {"Name": "of Amplify Damage", "version": "100", "spawnable": "1", "frequency": "1", "level": "5", "itype1": "weap", "mod1code": "att", "mod1min": "5", "mod1max": "5"},
                {"Name": "of Broken", "version": "100", "spawnable": "0", "frequency": "0", "level": "5", "itype1": "weap", "mod1code": "att", "mod1min": "5", "mod1max": "5"},
            ],
        }
        strings = {
            "ModStr4c": "Faster Cast Rate", "ModStrKb": "Knockback", "ModStrFade": "Fade Visual",
            "strModEnhancedDamage": "Enhanced Damage", "ModStr1c": "to Attack Rating",
            "Mephisto": "Mephisto", "Blood Raven": "Blood Raven", "Iron Golem": "Iron Golem",
            "strCreateGameNormalText": "Normal", "strCreateGameNightmareText": "Nightmare", "strCreateGameHellText": "Hell",
        }
        new_svc = ReferenceAnalyzerService(_FakeRepo(tables, strings))
        old_svc = ReferenceAnalyzerService(_FakeRepo(old_tables, strings))
        pages = {p["slug"]: p for p in new_svc.build_pages(tables.keys(), baseline=old_svc)}
        ms = {s["table"]: s["rows"] for s in pages["monster-specials"]["sections"]}

        meph_props = [p["text"] for p in next(r for r in ms["monprop"] if r["label"] == "Mephisto")["properties"]]
        self.assertEqual(["Nightmare: +15% Faster Cast Rate", "Hell: +30% Faster Cast Rate"], meph_props)
        raven_props = [p["text"] for p in next(r for r in ms["monprop"] if r["label"] == "Blood Raven")["properties"]]
        self.assertEqual(["Hell: Knockback (50%)"], raven_props)
        golem_props = [p["text"] for p in next(r for r in ms["monprop"] if r["label"] == "Iron Golem")["properties"]]
        self.assertEqual(["Fade Visual Effect (Level 16)"], golem_props)

        self.assertEqual("Skeleton", ms["monai"][0]["label"])
        self.assertEqual("auraenchanted", ms["monumod"][0]["label"])

        jagged_tiers = new_svc.affix_groups("magicprefix")["jagged"][1]
        self.assertEqual([(False, "0", "1"), (True, "1", "10")], [(t.spawnable, t.identity["version"], t.property_signatures[0][2]) for t in jagged_tiers])

        pfx_rows = {r["label"]: r for r in next(s for s in pages["affixes"]["sections"] if s["table"] == "magicprefix")["comparison_rows"]}
        arc_card, = affix_card_contexts(pfx_rows["Arcing"])
        self.assertEqual(
            [
                {"old": "Item types · Weapons (weap)", "new": "Item types · Weapons (weap)", "status": "same"},
                {"old": "", "new": "Excludes · Orb (orb)", "status": "added"},
                {"old": "Spawnable", "new": "Disabled", "status": "changed"},
                {"old": "Can roll on rares", "new": "", "status": "removed"},
                {"old": "Affix level 60", "new": "Affix level 60", "status": "same"},
                {"old": "Required level 50", "new": "Required level 50", "status": "same"},
                {"old": "Weight 1", "new": "Weight 1", "status": "same"},
            ],
            arc_card["stat_rows"],
        )

        sfx_rows = {r["label"]: r for r in next(s for s in pages["affixes"]["sections"] if s["table"] == "magicsuffix")["comparison_rows"]}
        amp_card, = affix_card_contexts(sfx_rows["of Amplify Damage"])
        broken_card, = affix_card_contexts(sfx_rows["of Broken"])
        self.assertTrue(amp_card["affix_spawnable"])
        self.assertFalse(broken_card["affix_spawnable"])

    def test_drop_sources_resolves_uniques_quoted_gold_normal_nm_sources_and_guaranteed_picks(self):
        tables = {
            "weapons": [],
            "armor": [],
            "misc": [{"code": "gld", "name": "Gold", "namestr": "gld", "type": "gold"}],
            "uniqueitems": [{"index": "Annihilus", "code": "cm1"}],
            "setitems": [{"index": "Tal Rasha's Adjudication", "item": "amu"}],
            "monstats": [
                {"Id": "diablo", "NameStr": "Diablo", "TreasureClass": "DiabloNorm", "TreasureClass(N)": "DiabloNM", "TreasureClass(H)": "DiabloHell"},
            ],
            "superuniques": [
                {"Name": "The Countess", "TC": "Countess", "TC(N)": "Countess (N)", "TC(H)": "Countess (H)"},
            ],
            "treasureclassex": [
                {"Treasure Class": "ROP (H)", "Picks": "1", "Item1": "Annihilus", "Prob1": "1", "Item2": "Tal Rasha's Adjudication", "Prob2": "1"},
                {"Treasure Class": "Act 1 (H) Citem A", "Picks": "1", "Item1": '"gld,mul=1280"', "Prob1": "11"},
                {"Treasure Class": "Countess", "Picks": "-2", "Item1": "Countess Rune", "Prob1": "1", "Item2": "Countess Item", "Prob2": "2"},
                {"Treasure Class": "Countess (N)", "Picks": "-2", "Item1": "Countess Rune (N)", "Prob1": "1"},
                {"Treasure Class": "Countess (H)", "Picks": "-2", "Item1": "Countess Rune (H)", "Prob1": "1"},
                {"Treasure Class": "Countess Rune", "Picks": "1", "Item1": '"gld,mul=100"', "Prob1": "1"},
                {"Treasure Class": "Countess Item", "Picks": "1", "Item1": '"gld,mul=100"', "Prob1": "1"},
                {"Treasure Class": "Countess Rune (N)", "Picks": "1", "Item1": '"gld,mul=200"', "Prob1": "1"},
                {"Treasure Class": "Countess Rune (H)", "Picks": "1", "Item1": '"gld,mul=300"', "Prob1": "1"},
                {"Treasure Class": "DiabloNorm", "Picks": "1", "Item1": '"gld,mul=50"', "Prob1": "1"},
                {"Treasure Class": "DiabloNM", "Picks": "1", "Item1": '"gld,mul=150"', "Prob1": "1"},
                {"Treasure Class": "DiabloHell", "Picks": "1", "Item1": "ROP (H)", "Prob1": "1"},
            ],
        }
        strings = {"gld": "Gold", "Annihilus": "Annihilus", "Tal Rasha's Adjudication": "Tal Rasha's Adjudication", "Diablo": "Diablo", "The Countess": "The Countess"}
        data = DropSourceAnalyzerService(_FakeRepo(tables, strings)).analyze_drop_sources()
        by_tc = {row["name"]: row for row in data["rows"]}

        self.assertEqual([("item", "Unique", "Annihilus"), ("item", "Set", "Tal Rasha's Adjudication")], [(e["kind"], e["source"], e["label"]) for e in by_tc["ROP (H)"]["entries"]])
        self.assertEqual(9, data["summary"]["direct_item_refs"])

        gold_entry = by_tc["Act 1 (H) Citem A"]["entries"][0]
        self.assertEqual(("gld", "item", "Gold", "mul=1280"), (gold_entry["code"], gold_entry["kind"], gold_entry["label"], gold_entry["modifiers"]))

        self.assertEqual([("Diablo", "Normal")], [(s["name"], s["label"]) for s in by_tc["DiabloNorm"]["sources"]])
        self.assertEqual([("Diablo", "Nightmare")], [(s["name"], s["label"]) for s in by_tc["DiabloNM"]["sources"]])
        self.assertEqual([("The Countess", "Normal")], [(s["name"], s["label"]) for s in by_tc["Countess"]["sources"]])
        self.assertEqual([("The Countess", "Nightmare")], [(s["name"], s["label"]) for s in by_tc["Countess (N)"]["sources"]])

        self.assertTrue(by_tc["Countess"]["guaranteed_picks"])
        self.assertEqual("Nested parent, count 1", by_tc["Countess Rune (H)"]["sources"][0]["label"])
        self.assertEqual("Nested parent, weight 1", by_tc["ROP (H)"]["sources"][0]["label"])

        html_out = HtmlWikiRenderer().render_page(
            {
                "kind": "drop_sources",
                "title": "Drop Sources",
                "output_path": "drops/sources/index.html",
                "template_name": "drop_sources.html",
                "category": "index",
                "source_files": [],
                "payload": {"summary": data["summary"]},
            },
            {"old_label": "Retail", "new_label": "BKDiablo", "locale": "enUS", "site_root": "../../", "ui_strings": WikiTranslator("enUS").strings},
        )
        self.assertIn('data-drop-sources-url="../../data/drop-sources.json"', html_out)
        self.assertIn("assets/drops.js", html_out)
        self.assertIn("<strong>12</strong>", html_out)

    def test_mechanics_includes_added_exp_skips_expansion_disambiguates_gamble_and_balances_summary(self):
        bk_tables = {
            "experience": [
                {"Level": "MaxLvl", "Amazon": "125", "ExpRatio": "10"},
                {"Level": "99", "Amazon": "3540000000", "ExpRatio": "61"},
                {"Level": "100", "Amazon": "3560000000", "ExpRatio": "113"},
                {"Level": "101", "Amazon": "3580000000", "ExpRatio": "101"},
            ],
            "difficultylevels": [],
            "charstats": [
                {"class": "Amazon", "str": "25"},
                {"class": "Expansion", "item10count": "1"},
            ],
            "gamble": [
                {"name": "Cestus", "code": "ces"},
                {"name": "Cestus", "code": "ces"},
                {"name": "Claws", "code": "clw"},
            ],
            "skills": [],
            "missiles": [],
            "properties": [],
            "itemstatcost": [],
        }
        rt_tables = {
            "experience": [
                {"Level": "MaxLvl", "Amazon": "99", "ExpRatio": "10"},
                {"Level": "99", "Amazon": "3837739017", "ExpRatio": "5"},
            ],
            "difficultylevels": [],
            "charstats": [
                {"class": "Amazon", "str": "20"},
                {"class": "Expansion", "item10count": ""},
            ],
            "gamble": [
                {"name": "Cestus", "code": "ces"},
            ],
            "skills": [],
            "missiles": [],
            "properties": [],
            "itemstatcost": [],
        }
        summary = MechanicsAnalyzerService(_FakeRepo(bk_tables), _FakeRepo(rt_tables)).analyze_mechanics()

        exp_levels_in_order = [row["level"] for row in summary["experience_changes"]]
        self.assertEqual(["MaxLvl", "99", "99", "100", "100", "101", "101"], exp_levels_in_order)
        added_100 = [r for r in summary["experience_changes"] if r["level"] == "100" and r["property"] == "Amazon"]
        self.assertEqual([{"level": "100", "property": "Amazon", "retail": "—", "bk": "3560000000"}], added_100)

        self.assertEqual(["amazon"], [c["name"] for c in summary["charstat_changes"]])
        self.assertEqual(["cestus (ces) #2", "claws (clw)"], sorted(c["name"] for c in summary["gamble_changes"]))

        synthetic_diff = {
            "filename": "skills.txt",
            "key_used": "skill",
            "added_cols": [],
            "removed_cols": [],
            "added_rows": [f"add-{i}" for i in range(30)],
            "removed_rows": [f"rem-{i}" for i in range(10)],
            "modified_rows": {f"mod-{i}": {"Param1": {"bk_new": "2", "bt_old": "1"}} for i in range(30)},
        }
        balanced = _summarize_excel_diff(synthetic_diff, limit=24)
        self.assertEqual(24, len(balanced))
        self.assertEqual({"added", "removed", "modified"}, {r["status"] for r in balanced})
        self.assertGreater(sum(1 for r in balanced if r["status"] == "modified"), 0)


if __name__ == "__main__":
    unittest.main()

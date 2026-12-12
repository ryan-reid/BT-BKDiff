import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.data.mercenaries import load_hireling_records, resolve_mercenary_strings
from d2lib.domain.mercenaries import compare_mercenaries, scale_hireling_stats
from d2lib.repository import strip_d2_formatting
from d2lib.wiki.generator import WikiContentBuilder
from d2lib.wiki.renderers import HtmlWikiRenderer


class _FakeMercRepo:
    def __init__(self, tables: dict, strings: dict | None = None, locale: str = "enUS"):
        self.mpq_path = ""
        self.locale = locale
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


def _sample_hireling_tables():
    monstats = [
        {"*hcIdx": "271", "NameStr": "Rogue"},
        {"*hcIdx": "338", "NameStr": "DesertMerc"},
        {"*hcIdx": "359", "NameStr": "Iron Wolf"},
        {"*hcIdx": "560", "NameStr": "Barbarian"},
        {"*hcIdx": "561", "NameStr": "Barbarian"},
    ]
    skills = [
        {"skill": "Fire Arrow", "skilldesc": "fire arrow"},
        {"skill": "Jab", "skilldesc": "jab"},
        {"skill": "Prayer", "skilldesc": "prayer"},
        {"skill": "Fire Bolt", "skilldesc": "fire bolt"},
        {"skill": "Bash", "skilldesc": "bash"},
        {"skill": "Frenzy", "skilldesc": "frenzy"},
    ]
    skilldesc = [
        {"skilldesc": "fire arrow", "str name": "Skillname8"},
        {"skilldesc": "jab", "str name": "Skillname11"},
        {"skilldesc": "prayer", "str name": "Skillname100"},
        {"skilldesc": "fire bolt", "str name": "Skillname37"},
        {"skilldesc": "bash", "str name": "Skillname127"},
        {"skilldesc": "frenzy", "str name": "Skillname148"},
    ]
    hireling_rows = [
        # Intentionally unordered + corrupted *SubType comments to prove comment-agnostic grouping
        {
            "Hireling": "Barbarian",
            "*SubType": "Garbage Comment Alpha",
            "Version": "100",
            "Id": "24",
            "Class": "561",
            "Act": "5",
            "Difficulty": "1",
            "Level": "58",
            "HP": "1020",
            "HP/Lvl": "20",
            "Defense": "500",
            "Def/Lvl": "10",
            "Str": "100",
            "Str/Lvl": "8",
            "Dex": "80",
            "Dex/Lvl": "8",
            "AR": "500",
            "AR/Lvl": "10",
            "Dmg-Min": "39",
            "Dmg-Max": "43",
            "Dmg/Lvl": "8",
            "ResistFire": "100",
            "ResistFire/Lvl": "4",
            "ResistCold": "100",
            "ResistCold/Lvl": "4",
            "ResistLightning": "100",
            "ResistLightning/Lvl": "4",
            "ResistPoison": "100",
            "ResistPoison/Lvl": "4",
            "HireDesc": "",
            "Skill1": "Bash",
            "Level1": "10",
            "LvlPerLvl1": "0",
            "Chance1": "50",
            "ChancePerLvl1": "0",
        },
        # Duplicate Act 5 male/female NPC variant with identical stats (Id=25) -> must collapse
        {
            "Hireling": "Barbarian",
            "*SubType": "Garbage Comment Beta",
            "Version": "100",
            "Id": "25",
            "Class": "561",
            "Act": "5",
            "Difficulty": "1",
            "Level": "58",
            "HP": "1020",
            "HP/Lvl": "20",
            "Defense": "500",
            "Def/Lvl": "10",
            "Str": "100",
            "Str/Lvl": "8",
            "Dex": "80",
            "Dex/Lvl": "8",
            "AR": "500",
            "AR/Lvl": "10",
            "Dmg-Min": "39",
            "Dmg-Max": "43",
            "Dmg/Lvl": "8",
            "ResistFire": "100",
            "ResistFire/Lvl": "4",
            "ResistCold": "100",
            "ResistCold/Lvl": "4",
            "ResistLightning": "100",
            "ResistLightning/Lvl": "4",
            "ResistPoison": "100",
            "ResistPoison/Lvl": "4",
            "HireDesc": "",
            "Skill1": "Bash",
            "Level1": "10",
            "LvlPerLvl1": "0",
            "Chance1": "50",
            "ChancePerLvl1": "0",
        },
        # Act 5 Frenzy without HireDesc
        {
            "Hireling": "Barbarian",
            "*SubType": "Ignored",
            "Version": "100",
            "Id": "36",
            "Class": "560",
            "Act": "5",
            "Difficulty": "1",
            "Level": "58",
            "HP": "1020",
            "HP/Lvl": "20",
            "Defense": "500",
            "Def/Lvl": "10",
            "Str": "100",
            "Str/Lvl": "8",
            "Dex": "80",
            "Dex/Lvl": "8",
            "AR": "500",
            "AR/Lvl": "10",
            "Dmg-Min": "39",
            "Dmg-Max": "43",
            "Dmg/Lvl": "8",
            "ResistFire": "100",
            "ResistFire/Lvl": "4",
            "ResistCold": "100",
            "ResistCold/Lvl": "4",
            "ResistLightning": "100",
            "ResistLightning/Lvl": "4",
            "ResistPoison": "100",
            "ResistPoison/Lvl": "4",
            "HireDesc": "",
            "Skill1": "Frenzy",
            "Level1": "10",
            "LvlPerLvl1": "0",
            "Chance1": "50",
            "ChancePerLvl1": "0",
        },
        # Act 3 misspelled Hireling="Eastern Sorceror" must resolve from monstats NameStr="Iron Wolf"
        {
            "Hireling": "Eastern Sorceror",
            "*SubType": "Corrupted*Comment",
            "Version": "100",
            "Id": "15",
            "Class": "359",
            "Act": "3",
            "Difficulty": "1",
            "Level": "49",
            "HP": "534",
            "HP/Lvl": "15",
            "Defense": "400",
            "Def/Lvl": "10",
            "Str": "80",
            "Str/Lvl": "8",
            "Dex": "90",
            "Dex/Lvl": "8",
            "AR": "400",
            "AR/Lvl": "10",
            "Dmg-Min": "18",
            "Dmg-Max": "24",
            "Dmg/Lvl": "8",
            "ResistFire": "100",
            "ResistFire/Lvl": "4",
            "ResistCold": "100",
            "ResistCold/Lvl": "4",
            "ResistLightning": "100",
            "ResistLightning/Lvl": "4",
            "ResistPoison": "100",
            "ResistPoison/Lvl": "4",
            "HireDesc": "strhirespecial7",
            "Skill1": "Fire Bolt",
            "Level1": "10",
            "LvlPerLvl1": "0",
            "Chance1": "50",
            "ChancePerLvl1": "0",
        },
        # Act 2 Normal + Hell Combat/Prayer sharing HireDesc=skillname99 despite different *SubType names
        {
            "Hireling": "Desert Mercenary",
            "*SubType": "Prayer-Normal",
            "Version": "100",
            "Id": "6",
            "Class": "338",
            "Act": "2",
            "Difficulty": "1",
            "Level": "75",
            "HP": "1430",
            "HP/Lvl": "10",
            "Defense": "600",
            "Def/Lvl": "10",
            "Str": "150",
            "Str/Lvl": "8",
            "Dex": "120",
            "Dex/Lvl": "8",
            "AR": "800",
            "AR/Lvl": "10",
            "Dmg-Min": "48",
            "Dmg-Max": "55",
            "Dmg/Lvl": "8",
            "ResistFire": "100",
            "ResistFire/Lvl": "4",
            "ResistCold": "100",
            "ResistCold/Lvl": "4",
            "ResistLightning": "100",
            "ResistLightning/Lvl": "4",
            "ResistPoison": "100",
            "ResistPoison/Lvl": "4",
            "HireDesc": "skillname99",
            "Skill1": "Jab",
            "Skill2": "Prayer",
            "Level1": "10",
            "LvlPerLvl1": "0",
            "Chance1": "50",
            "ChancePerLvl1": "0",
            "Level2": "12",
            "LvlPerLvl2": "0",
            "Chance2": "50",
            "ChancePerLvl2": "0",
        },
        {
            "Hireling": "Desert Mercenary",
            "*SubType": "Comb-Hell",
            "Version": "100",
            "Id": "12",
            "Class": "338",
            "Act": "2",
            "Difficulty": "3",
            "Level": "75",
            "HP": "1430",
            "HP/Lvl": "10",
            "Defense": "600",
            "Def/Lvl": "10",
            "Str": "150",
            "Str/Lvl": "8",
            "Dex": "120",
            "Dex/Lvl": "8",
            "AR": "800",
            "AR/Lvl": "10",
            "Dmg-Min": "48",
            "Dmg-Max": "55",
            "Dmg/Lvl": "8",
            "ResistFire": "100",
            "ResistFire/Lvl": "4",
            "ResistCold": "100",
            "ResistCold/Lvl": "4",
            "ResistLightning": "100",
            "ResistLightning/Lvl": "4",
            "ResistPoison": "100",
            "ResistPoison/Lvl": "4",
            "HireDesc": "skillname99",
            "Skill1": "Jab",
            "Skill2": "Prayer",
            "Level1": "10",
            "LvlPerLvl1": "0",
            "Chance1": "50",
            "ChancePerLvl1": "0",
            "Level2": "12",
            "LvlPerLvl2": "0",
            "Chance2": "50",
            "ChancePerLvl2": "0",
        },
        # Act 1 Rogue
        {
            "Hireling": "Rogue Scout",
            "*SubType": "Unused-Comment",
            "Version": "100",
            "Id": "0",
            "Class": "271",
            "Act": "1",
            "Difficulty": "1",
            "Level": "67",
            "HP": "900",
            "HP/Lvl": "10",
            "Defense": "744",
            "Def/Lvl": "10",
            "Str": "100",
            "Str/Lvl": "8",
            "Dex": "130",
            "Dex/Lvl": "8",
            "AR": "900",
            "AR/Lvl": "10",
            "Dmg-Min": "25",
            "Dmg-Max": "27",
            "Dmg/Lvl": "8",
            "ResistFire": "100",
            "ResistFire/Lvl": "4",
            "ResistCold": "100",
            "ResistCold/Lvl": "4",
            "ResistLightning": "100",
            "ResistLightning/Lvl": "4",
            "ResistPoison": "100",
            "ResistPoison/Lvl": "4",
            "HireDesc": "strhirespecial1",
            "Skill1": "Fire Arrow",
            "Level1": "20",
            "LvlPerLvl1": "0",
            "Chance1": "50",
            "ChancePerLvl1": "0",
        },
    ]
    return {
        "hireling": hireling_rows,
        "monstats": monstats,
        "skills": skills,
        "skilldesc": skilldesc,
    }


class TestMercenaryProgression(unittest.TestCase):
    def test_growth_units_and_rounding(self):
        source = {
            "Version": "100",
            "Class": "271",
            "Act": "1",
            "Difficulty": "1",
            "Level": "67",
            "HP": "900",
            "HP/Lvl": "30",
            "Defense": "744",
            "Def/Lvl": "23",
            "Dmg-Min": "30",
            "Dmg/Lvl": "6",
            "ResistFire": "100",
            "ResistFire/Lvl": "5",
            "Skill1": "Fire Arrow",
            "Level1": "22",
            "LvlPerLvl1": "10",
            "Chance1": "25",
            "ChancePerLvl1": "2",
        }
        records = load_hireling_records(_FakeMercRepo({"hireling": [source]}))
        self.assertEqual(len(records), 1)
        result = scale_hireling_stats(records[0], 80)
        assert result is not None
        for field, expected in {
            "hp": 1290,
            "defense": 1043,
            "dmg_min": 39,
            "resist_fire": 116,
        }.items():
            self.assertEqual(result["stats"][field], expected)
        self.assertEqual(result["skills"][0]["level"], 26)
        self.assertEqual(result["skills"][0]["chance"], 31)
        self.assertIsNone(scale_hireling_stats(None, 80))

    def test_classic_rows_do_not_leak_into_expansion(self):
        rows = [
            {
                "Hireling": "Rogue Scout",
                "*SubType": "Fire - Normal",
                "Class": "271",
                "Act": "1",
                "Difficulty": "1",
                "HireDesc": "strhirespecial1",
                "Level": "25",
                "Version": "0",
                "HP": "221",
            },
            {
                "Hireling": "Rogue Scout",
                "*SubType": "Fire - Normal",
                "Class": "271",
                "Act": "1",
                "Difficulty": "1",
                "HireDesc": "strhirespecial1",
                "Level": "67",
                "Version": "100",
                "HP": "900",
            },
        ]
        records = load_hireling_records(_FakeMercRepo({"hireling": rows}))
        report = compare_mercenaries(records, records)
        self.assertEqual(report.summary["total"], 1)
        self.assertEqual(report.groups[0]["types"][0]["breakpoints"][0]["level"], 67)

    def test_growth_only_changes_are_counted(self):
        base = {
            "Hireling": "Rogue Scout",
            "*SubType": "Fire - Normal",
            "Class": "271",
            "Act": "1",
            "Difficulty": "1",
            "HireDesc": "strhirespecial1",
            "Level": "67",
            "Version": "100",
            "HP": "900",
            "HP/Lvl": "30",
        }
        cur_records = load_hireling_records(_FakeMercRepo({"hireling": [dict(base, **{"HP/Lvl": "40"})]}))
        old_records = load_hireling_records(_FakeMercRepo({"hireling": [base]}))
        report = compare_mercenaries(cur_records, old_records)
        bp = report.groups[0]["types"][0]["breakpoints"][0]
        self.assertEqual(bp["status"], "changed")
        self.assertEqual(bp["changed_fields"], ["hp_per_lvl"])

    def test_structured_grouping_domain_is_locale_neutral(self):
        tables = _sample_hireling_tables()
        strings_de = {
            "Rogue": "[fs]Jägerin",
            "DesertMerc": "Wüstensöldner",
            "Iron Wolf": "Eisenwolf",
            "Barbarian": "Barbar",
            "strhirespecial1": "Feuerpfeil",
            "strhirespecial7": "Feuer",
            "skillname99": "Gebet",
            "Skillname8": "Feuerpfeil",
            "Skillname11": "Stoß",
            "Skillname100": "Gebet",
            "Skillname37": "Feuerblitz",
            "Skillname127": "Hieb",
            "Skillname148": "Raserei",
            "strCreateGameNormalText": "Schmerz",
            "strCreateGameNightmareText": "Qual",
            "strCreateGameHellText": "Wahnsinn",
        }
        repo_en = _FakeMercRepo(tables, locale="enUS")
        repo_de = _FakeMercRepo(tables, strings_de, locale="deDE")

        report_en = compare_mercenaries(load_hireling_records(repo_en), load_hireling_records(repo_en))
        report_de = compare_mercenaries(load_hireling_records(repo_de), load_hireling_records(repo_de))

        # Business domain output must be 100% invariant across locales.
        self.assertEqual(report_en.to_dict(), report_de.to_dict())

        # 7 input rows collapse to 6 unique rows (Id=24 & Id=25 merged) across 5 types.
        self.assertEqual(report_en.summary["total"], 6)
        self.assertEqual(report_en.summary["types"], 5)

        groups = list(report_en.groups)
        self.assertEqual([g["act"] for g in groups], [1, 2, 3, 5])
        self.assertEqual([g["name_key"] for g in groups], ["Rogue", "DesertMerc", "Iron Wolf", "Barbarian"])

        act2 = next(t for g in groups for t in g["types"] if t["name_key"] == "DesertMerc")
        self.assertEqual(act2["id"], "desertmerc-skillname99")
        self.assertEqual(act2["variant_name_key"], "skillname99")
        self.assertEqual([o["difficulty_key"] for o in act2["offers"]], ["normal", "hell"])
        self.assertEqual(act2["preview"]["difficulty_id"], "3")
        self.assertEqual(
            [s["name_key"] for s in act2["preview"]["current"]["skills"]],
            ["Skillname11", "Skillname100"],
        )

        act5_variants = [t["variant_name_key"] for g in groups if g["act"] == 5 for t in g["types"]]
        self.assertEqual(sorted(act5_variants), ["Skillname127", "Skillname148"])

        de_strings = resolve_mercenary_strings(repo_de, report_en.string_keys)
        self.assertEqual(de_strings["Rogue"], "Jägerin")
        self.assertEqual(de_strings["DesertMerc"], "Wüstensöldner")
        self.assertEqual(de_strings["Iron Wolf"], "Eisenwolf")
        self.assertEqual(de_strings["Skillname11"], "Stoß")
        self.assertEqual(de_strings["strCreateGameNormalText"], "Schmerz")
        self.assertEqual(de_strings["strCreateGameHellText"], "Wahnsinn")

    def test_presentation_emits_locale_neutral_json_string_packs_and_shells(self):
        tables = _sample_hireling_tables()
        strings_de = {
            "Rogue": "[fs]Jägerin",
            "DesertMerc": "Wüstensöldner",
            "Iron Wolf": "Eisenwolf",
            "Barbarian": "Barbar",
            "strhirespecial1": "Feuerpfeil",
            "strhirespecial7": "Feuer",
            "skillname99": "Gebet",
            "Skillname8": "Feuerpfeil",
            "Skillname11": "Stoß",
            "Skillname100": "Gebet",
            "Skillname37": "Feuerblitz",
            "Skillname127": "Hieb",
            "Skillname148": "Raserei",
            "strCreateGameNormalText": "Schmerz",
            "strCreateGameNightmareText": "Qual",
            "strCreateGameHellText": "Wahnsinn",
        }
        repo = _FakeMercRepo(tables, strings_de, locale="deDE")
        builder = WikiContentBuilder("", "", "", locale="deDE", repo=repo, retail_repo=repo)
        builder._write_mercenary_pages()

        data_files = {df["relative_path"]: df["content"] for df in builder.site["data_files"]}
        self.assertIn("data/mercenaries.json", data_files)
        self.assertIn("assets/locales/mercenaries/deDE.json", data_files)

        merc_json = json.loads(data_files["data/mercenaries.json"])
        self.assertNotIn("Eastern Sorceror", data_files["data/mercenaries.json"])
        self.assertEqual(merc_json["summary"]["types"], 5)

        de_pack = json.loads(data_files["assets/locales/mercenaries/deDE.json"])
        self.assertEqual(de_pack["Iron Wolf"], "Eisenwolf")

        merc_index = next(p for p in builder.site["pages"] if p["output_path"] == "mercenaries/index.html")
        rendered_index = HtmlWikiRenderer().render_page(merc_index, builder.site)
        self.assertIn('data-mercenaries-url="../data/mercenaries.json"', rendered_index)
        self.assertIn('assets/mercenaries.js', rendered_index)
        self.assertIn('<script id="merc-strings"', rendered_index)

        act2_detail = next(
            p for p in builder.site["pages"] if p["output_path"] == "mercenaries/desertmerc-skillname99/index.html"
        )
        rendered_detail = HtmlWikiRenderer().render_page(act2_detail, builder.site)
        self.assertIn('data-mercenary-id="desertmerc-skillname99"', rendered_detail)
        self.assertIn("Wüstensöldner", rendered_detail)


if __name__ == "__main__":
    unittest.main()

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.data.monsters import load_monsters_tables, resolve_monster_strings
from d2lib.domain.monsters import compare_monsters, scale_monster_hp
from d2lib.repository import strip_d2_formatting
from d2lib.wiki.generator import WikiContentBuilder
from d2lib.wiki.mediawiki import MediaWikiRenderer
from d2lib.wiki.publication import empty_wiki_site
from d2lib.wiki.renderers import HtmlWikiRenderer


class _FakeBestiaryRepo:
    def __init__(self, tables: dict, strings: dict | None = None, locale: str = "enUS"):
        self.mpq_path = ""
        self.locale = locale
        self._tables = tables
        self.strings = {k.lower(): v for k, v in (strings or {}).items()}
        self.fallback_to_en_keys = set()

    def get_excel_table(self, table_name: str):
        return list(self._tables.get(table_name, []))

    def get_string(self, key: str) -> str:
        if not key:
            return ""
        val = self.strings.get(key.lower(), "")
        return strip_d2_formatting(val) if val else ""

    def load_tsv(self, file_path: str):
        return []


def _sample_bestiary_tables():
    levels = [
        {"LevelName": "Cold Cave", "mon1": "coldbeast", "nmon1": "stonebeast", "umon1": "0"},
        {"LevelName": "Unused Cavern", "mon1": "0"},
    ]
    monlvl = [
        {"Level": "75", "L-HP": "200", "L-HP(N)": "300", "L-HP(H)": "400"},
    ]
    monstats_bk = [
        {
            "Id": "coldbeast",
            "NameStr": "Cold Beast",
            "boss": "0",
            "noRatio": "0",
            "Level": "10",
            "Level(N)": "45",
            "Level(H)": "75",
            "minHP": "50",
            "maxHP": "60",
            "MinHP(H)": "100",
            "MaxHP(H)": "120",
            "ResCo(H)": "110",
            "ResFi(H)": "50",
        },
        {
            "Id": "stonebeast",
            "NameStr": "Stone Beast",
            "boss": "0",
            "noRatio": "1",
            "Level": "12",
            "Level(N)": "48",
            "Level(H)": "85",
            "MinHP(H)": "900",
            "MaxHP(H)": "1100",
            "ResDm(H)": "100",
        },
        {
            "Id": "boss_only",
            "NameStr": "Act Boss",
            "boss": "1",
            "noRatio": "0",
            "Level(H)": "75",
            "MinHP(H)": "500",
            "MaxHP(H)": "500",
        },
        {
            "Id": "unused_mob",
            "NameStr": "Unused Mob",
            "boss": "0",
            "Level(H)": "50",
            "MinHP(H)": "100",
            "MaxHP(H)": "100",
        },
    ]
    monstats_rt = [
        dict(monstats_bk[0], **{"MinHP(H)": "80"}),
    ]
    return (
        {"levels": levels, "monlvl": monlvl, "monstats": monstats_bk},
        {"levels": levels, "monlvl": monlvl, "monstats": monstats_rt},
    )


class TestMonstersSlice(unittest.TestCase):
    def test_scale_monster_hp_handles_ratios_and_none(self):
        self.assertIsNone(scale_monster_hp(None, None, 75, False, 400))
        self.assertEqual(scale_monster_hp(100, None, 75, True, 400), {"min": 100, "max": 100})
        self.assertEqual(scale_monster_hp(100, 120, 75, False, 400), {"min": 400, "max": 480})

    def test_compare_monsters_is_locale_neutral_and_tracks_scaling_immunities_and_diffs(self):
        bk_tbls, rt_tbls = _sample_bestiary_tables()
        ko_strings = {
            "Cold Beast": "냉기 야수",
            "Stone Beast": "돌 야수",
            "Act Boss": "막 보스",
            "Cold Cave": "얼음 동굴",
            "strScaryMonDesc2": "냉기 면역",
            "strScaryMonDesc5": "물리 면역",
            "cold": "냉기",
            "strModPhys": "물리",
        }
        rep_en = compare_monsters(
            load_monsters_tables(_FakeBestiaryRepo(bk_tbls, locale="enUS")),
            load_monsters_tables(_FakeBestiaryRepo(rt_tbls, locale="enUS")),
        )
        rep_ko = compare_monsters(
            load_monsters_tables(_FakeBestiaryRepo(bk_tbls, ko_strings, locale="koKR")),
            load_monsters_tables(_FakeBestiaryRepo(rt_tbls, ko_strings, locale="koKR")),
        )

        # Pure Business output is 100% locale-neutral.
        self.assertEqual(rep_en.to_dict(), rep_ko.to_dict())

        by_id = {m["id"]: m for m in rep_en.monsters}
        self.assertEqual(set(by_id), {"coldbeast", "stonebeast", "boss_only"})

        cold = by_id["coldbeast"]
        self.assertEqual(cold["immunities_hell"], ["cold"])
        self.assertEqual(cold["hp_hell"], {"min": 400, "max": 480})
        self.assertEqual(cold["spawn_area_keys"], ["Cold Cave"])
        self.assertEqual(cold["status"], "modified")
        self.assertEqual(cold["changed_fields"], ["MinHP(H)"])

        stone = by_id["stonebeast"]
        self.assertEqual(stone["immunities_hell"], ["physical"])
        self.assertEqual(stone["hp_hell"], {"min": 900, "max": 1100})
        self.assertEqual(stone["status"], "added")

        boss = by_id["boss_only"]
        self.assertTrue(boss["is_boss"])
        self.assertEqual(boss["hp_hell"], {"min": 2000, "max": 2000})

        resolved_ko = resolve_monster_strings(
            _FakeBestiaryRepo(bk_tbls, ko_strings, locale="koKR"),
            rep_en.string_keys,
            rep_en.immunity_codes,
        )
        self.assertEqual(resolved_ko["Cold Cave"], "얼음 동굴")
        self.assertEqual(resolved_ko["immunity.label.cold"], "냉기 면역")
        self.assertEqual(resolved_ko["immunity.label.physical"], "물리 면역")

    def test_presentation_emits_bestiary_json_string_packs_shell_and_mediawiki(self):
        bk_tbls, rt_tbls = _sample_bestiary_tables()
        ko_strings = {
            "Cold Beast": "냉기 야수",
            "Cold Cave": "얼음 동굴",
            "strScaryMonDesc2": "냉기 면역",
            "strScaryMonDesc5": "물리 면역",
        }
        bk_repo = _FakeBestiaryRepo(bk_tbls, ko_strings, locale="koKR")
        rt_repo = _FakeBestiaryRepo(rt_tbls, ko_strings, locale="koKR")

        builder = WikiContentBuilder("", "", "", locale="koKR", repo=bk_repo, retail_repo=rt_repo)
        count = builder._write_bestiary_pages()
        self.assertEqual(count, 3)

        data_files = {df["relative_path"]: df["content"] for df in builder.site["data_files"]}
        self.assertIn("data/bestiary.json", data_files)
        self.assertIn("assets/locales/bestiary/koKR.json", data_files)
        self.assertNotIn("얼음 동굴", data_files["data/bestiary.json"])

        ko_pack = json.loads(data_files["assets/locales/bestiary/koKR.json"])
        self.assertEqual(ko_pack["Cold Cave"], "얼음 동굴")
        self.assertEqual(ko_pack["immunity.label.cold"], "냉기 면역")

        page = next(p for p in builder.site["pages"] if p["output_path"] == "bestiary/index.html")
        rendered = HtmlWikiRenderer().render_page(page, builder.site)
        self.assertIn('data-bestiary-url="../data/bestiary.json"', rendered)
        self.assertIn('assets/bestiary.js', rendered)
        self.assertIn("냉기 면역", rendered)
        self.assertIn("얼음 동굴", rendered)

        wikitext = MediaWikiRenderer().render_page(page, empty_wiki_site("Retail", "BKDiablo", locale="koKR"))
        self.assertIn("냉기 면역", wikitext)
        self.assertIn("냉기 야수", wikitext)


if __name__ == "__main__":
    unittest.main()

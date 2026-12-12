import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.data.mechanics import load_mechanics_tables, resolve_mechanics_strings
from d2lib.domain.mechanics import compare_mechanics
from d2lib.repository import strip_d2_formatting
from d2lib.wiki.generator import WikiContentBuilder
from d2lib.wiki.renderers import HtmlWikiRenderer


class _FakeMechRepo:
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


def _sample_mechanics_tables():
    bk = {
        "experience": [
            {"Level": "MaxLvl", "Amazon": "125", "ExpRatio": "10"},
            {"Level": "99", "Amazon": "3540000000", "ExpRatio": "61"},
            {"Level": "100", "Amazon": "3560000000", "ExpRatio": "113"},
        ],
        "difficultylevels": [
            {"Name": "Normal", "ResistPenalty": "0"},
            {"Name": "Nightmare", "ResistPenalty": "-50"},
            {"Name": "Hell", "ResistPenalty": "-140"},
        ],
    }
    rt = {
        "experience": [
            {"Level": "MaxLvl", "Amazon": "99", "ExpRatio": "10"},
            {"Level": "99", "Amazon": "3837739017", "ExpRatio": "5"},
            {"Level": "98", "Amazon": "3200000000", "ExpRatio": ""},
        ],
        "difficultylevels": [
            {"Name": "Normal", "ResistPenalty": "0"},
            {"Name": "Nightmare", "ResistPenalty": "-50"},
            {"Name": "Hell", "ResistPenalty": "-100"},
        ],
    }
    return bk, rt


class TestMechanicsSlice(unittest.TestCase):
    def test_compare_mechanics_is_locale_neutral_and_handles_add_modify_remove(self):
        bk_tbls, rt_tbls = _sample_mechanics_tables()
        de_strings = {
            "strCreateGameNormalText": "Schmerz",
            "strCreateGameNightmareText": "Qual",
            "strCreateGameHellText": "Wahnsinn",
        }

        bk_en = _FakeMechRepo(bk_tbls, locale="enUS")
        rt_en = _FakeMechRepo(rt_tbls, locale="enUS")
        bk_de = _FakeMechRepo(bk_tbls, de_strings, locale="deDE")
        rt_de = _FakeMechRepo(rt_tbls, de_strings, locale="deDE")

        rep_en = compare_mechanics(load_mechanics_tables(bk_en), load_mechanics_tables(rt_en))
        rep_de = compare_mechanics(load_mechanics_tables(bk_de), load_mechanics_tables(rt_de))

        self.assertEqual(rep_en.to_dict(), rep_de.to_dict())
        payload = rep_en.to_dict()
        self.assertEqual(payload["schema_version"], 1)

        # Experience order: MaxLvl first, then 98 (removed), 99 (changed), 100 (added)
        exp_levels = [r["level"] for r in payload["experience_changes"]]
        self.assertEqual(exp_levels, ["MaxLvl", "98", "99", "99", "100", "100"])

        added_100 = next(r for r in payload["experience_changes"] if r["level"] == "100" and r["property"] == "Amazon")
        self.assertEqual(added_100["status"], "added")
        self.assertIsNone(added_100["baseline"])
        self.assertEqual(added_100["current"], "3560000000")

        removed_98 = next(r for r in payload["experience_changes"] if r["level"] == "98")
        self.assertEqual(removed_98["status"], "removed")
        self.assertEqual(removed_98["baseline"], "3200000000")
        self.assertIsNone(removed_98["current"])

        # Difficulty scaling keeps canonical id + string key (never localized prose)
        self.assertEqual(len(payload["difficulty_changes"]), 1)
        diff_row = payload["difficulty_changes"][0]
        self.assertEqual(diff_row["difficulty_id"], "hell")
        self.assertEqual(diff_row["difficulty_name_key"], "strCreateGameHellText")
        self.assertEqual(diff_row["baseline"], "-100")
        self.assertEqual(diff_row["current"], "-140")

        resolved_de = resolve_mechanics_strings(bk_de, rep_en.string_keys)
        self.assertEqual(resolved_de["strCreateGameHellText"], "Wahnsinn")

        resolved_fallback = resolve_mechanics_strings(_FakeMechRepo(bk_tbls), rep_en.string_keys)
        self.assertEqual(resolved_fallback["strCreateGameHellText"], "Hell")

    def test_presentation_emits_mechanics_json_string_pack_and_thin_shell(self):
        bk_tbls, rt_tbls = _sample_mechanics_tables()
        de_strings = {"strCreateGameHellText": "Wahnsinn"}
        bk_repo = _FakeMechRepo(bk_tbls, de_strings, locale="deDE")
        rt_repo = _FakeMechRepo(rt_tbls, de_strings, locale="deDE")

        builder = WikiContentBuilder("", "", "", locale="deDE", repo=bk_repo, retail_repo=rt_repo)
        builder._write_mechanics_pages()

        data_files = {df["relative_path"]: df["content"] for df in builder.site["data_files"]}
        self.assertIn("data/mechanics.json", data_files)
        self.assertIn("assets/locales/mechanics/deDE.json", data_files)

        mech_json = json.loads(data_files["data/mechanics.json"])
        self.assertEqual(mech_json["summary"]["difficulty_changes"], 1)
        self.assertNotIn("Wahnsinn", data_files["data/mechanics.json"])

        de_pack = json.loads(data_files["assets/locales/mechanics/deDE.json"])
        self.assertEqual(de_pack["strCreateGameHellText"], "Wahnsinn")

        page = next(p for p in builder.site["pages"] if p["output_path"] == "mechanics/index.html")
        rendered = HtmlWikiRenderer().render_page(page, builder.site)
        self.assertIn('data-mechanics-url="../data/mechanics.json"', rendered)
        self.assertIn('assets/mechanics.js', rendered)
        self.assertIn('<script id="mechanics-strings"', rendered)


if __name__ == "__main__":
    unittest.main()

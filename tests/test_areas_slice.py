import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.data.areas import load_areas_tables, resolve_area_strings
from d2lib.domain.areas import analyze_areas, derive_area_level_breakpoints
from d2lib.repository import strip_d2_formatting
from d2lib.wiki.generator import WikiContentBuilder
from d2lib.wiki.locale_slots import SlottedPage
from d2lib.wiki.renderers import HtmlWikiRenderer


class _FakeAreaRepo:
    def __init__(self, tables: dict, strings: dict | None = None, locale: str = "enUS"):
        self.mpq_path = ""
        self.locale = locale
        self._tables = tables
        self.exact_strings = dict(strings or {})
        self.strings = {k.lower(): v for k, v in (strings or {}).items()}
        self.fallback_to_en_keys = set()

    def get_excel_table(self, table_name: str):
        return list(self._tables.get(table_name, []))

    def get_string(self, key: str) -> str:
        if not key:
            return ""
        val = self.exact_strings.get(key) or self.strings.get(key.lower(), "")
        return strip_d2_formatting(val) if val else ""

    def load_tsv(self, file_path: str):
        return []


def _write_ds1(path: Path, objects: list[tuple[int, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<3i", 3, 0, 0) + struct.pack("<i", 0)
    streams = b"\x00" * (1 * 1 * 5 * 4)
    obj_count = struct.pack("<i", len(objects))
    obj_bytes = b"".join(struct.pack("<5i", obj_type, obj_id, 0, 0, 0) for obj_type, obj_id in objects)
    path.write_bytes(header + streams + obj_count + obj_bytes)


def _sample_area_tables():
    return {
        "levels": [
            {
                "Id": "10",
                "Name": "Act 1 - Cold Cave",
                "LevelName": "Cold Cave",
                "Act": "0",
                "DrlgType": "1",
                "MonLvlEx(H)": "85",
                "MonDen(H)": "4000",
                "MonUMin(H)": "6",
                "MonUMax(H)": "8",
                "nmon1": "coldbeast",
                "mon1": "firebeast",
                "umon1": "firebeast",
            },
            {
                "Id": "88",
                "Name": "Act 3 - Kurast 1",
                "LevelName": "Kurast Bazaar",
                "*StringName": "Kurast Bazaar",
                "Act": "2",
                "DrlgType": "3",
                "MonLvlEx(H)": "68",
                "MonDen(H)": "1200",
                "MonUMin(H)": "2",
                "MonUMax(H)": "4",
                "SizeX(H)": "20",
                "SizeY(H)": "30",
                "mon1": "stonebeast",
            },
            {
                "Id": "90",
                "Name": "Act 3 - Swampy Pit 3",
                "LevelName": "",
                "*StringName": "Swampy Pit Level 3",
                "Act": "2",
                "DrlgType": "2",
                "MonLvlEx(H)": "83",
                "MonDen(H)": "900",
                "MonUMin(H)": "1",
                "MonUMax(H)": "3",
                "SizeX(H)": "-1",
                "SizeY(H)": "-1",
                "nmon1": "stonebeast",
            },
            {
                "Id": "1",
                "Name": "Town",
                "LevelName": "Rogue Encampment",
                "Act": "0",
                "MonLvlEx(H)": "0",
                "MonDen(H)": "0",
            },
        ],
        "monstats": [
            {"Id": "coldbeast", "NameStr": "Cold Beast", "MinGrp": "3", "MaxGrp": "5", "Rarity": "1", "ResCo(H)": "110"},
            {"Id": "firebeast", "NameStr": "Fire Beast", "MinGrp": "2", "MaxGrp": "4", "Rarity": "1", "ResFi(H)": "100"},
            {"Id": "stonebeast", "NameStr": "Stone Beast", "MinGrp": "1", "MaxGrp": "2", "Rarity": "2", "ResDm(H)": "100"},
        ],
        "lvlmaze": [
            {"Level": "10", "Rooms(H)": "6", "SizeX": "16", "SizeY": "16"},
            {"Level": "90", "Rooms(H)": "99", "SizeX": "24", "SizeY": "24"},
        ],
        "objects": [
            {"*ID": "397", "Class": "ConsolationChest", "Name": "SparklyChest", "*Description": '"Sparkly"', "InitFn": "57"},
            {"*ID": "580", "Class": "PlaceUniqueChest", "Name": "SuperChest", "*Description": '"Super"', "InitFn": "0"},
        ],
        "objpreset": [
            {"Act": "3", "Index": "2", "ObjectClass": "PlaceUniqueChest"},
        ],
        "lvlprest": [
            {
                "Def": "880",
                "LevelId": "0",
                "Name": "Kurast Slums",
                "File1": "Act3/Kurast/Slums16x16_1.ds1",
            },
            {
                "Def": "900",
                "LevelId": "90",
                "Name": "Swampy Chest",
                "File1": "Act3/Jungle/SwampyA.ds1",
                "File2": "Act3/Jungle/SwampyB.ds1",
            },
        ],
        "weapons": [{"level": "68"}],
        "armor": [],
        "uniqueitems": [{"lvl": "87", "spawnable": "1", "enabled": "1"}],
        "setitems": [],
    }


def _locale_strings(locale: str) -> dict:
    if locale == "deDE":
        return {
            "Cold Cave": "Kalte Höhle",
            "Kurast Bazaar": "Basar von Kurast",
            "Swampy Pit Level 3": "Sumpfloch Level 3",
            "Cold Beast": "Kältebestie",
            "Stone Beast": "Steinbestie",
            "SparklyChest": "Glitzernde Truhe",
            "SuperChest": "Supertruhe",
            "Act1": "Akt 1",
            "Act3": "Akt 3",
            "strskltree23": "Kälte",
            "Physical": "Körperschäden",
            "strModPhys": "Körperschäden",
            "strScaryMonDesc2": "Immun gegen Kälte",
            "strScaryMonDesc5": "Immun gegen Körperschäden",
        }
    return {
        "Cold Cave": "Cold Cave",
        "Kurast Bazaar": "Kurast Bazaar",
        "Swampy Pit Level 3": "Swampy Pit Level 3",
        "Cold Beast": "Cold Beast",
        "Stone Beast": "Stone Beast",
        "SparklyChest": "Sparkly Chest",
        "SuperChest": "Super Chest",
        "Act1": "Act 1",
        "Act3": "Act 3",
        "strskltree23": "Cold",
        "strModPhys": "Physical",
        "strScaryMonDesc2": "Immune to Cold",
        "strScaryMonDesc5": "Immune to Physical",
    }


class TestAreasSlice(unittest.TestCase):
    def test_analyze_areas_is_locale_neutral_and_handles_chests_maze_and_nmon(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game_dir = root / "bk"
            ext_layout = root / "layout_env"
            _write_ds1(game_dir / "data" / "global" / "tiles" / "Act3" / "Kurast" / "Slums16x16_1.ds1", [(2, 2), (2, 2)])
            _write_ds1(ext_layout / "global" / "tiles" / "Act3" / "Jungle" / "SwampyA.ds1", [(2, 397)])
            _write_ds1(ext_layout / "global" / "tiles" / "Act3" / "Jungle" / "SwampyB.ds1", [(2, 397)])

            tables = _sample_area_tables()
            repo_en = _FakeAreaRepo(tables, _locale_strings("enUS"), locale="enUS")
            repo_de = _FakeAreaRepo(tables, _locale_strings("deDE"), locale="deDE")

            prev_env = os.environ.get("D2R_LAYOUT_DATA_DIR")
            try:
                os.environ["D2R_LAYOUT_DATA_DIR"] = str(ext_layout)
                t_en = load_areas_tables(repo_en, str(game_dir), retail_data_dir=str(root / "missing"))
                t_de = load_areas_tables(repo_de, str(game_dir), retail_data_dir=str(root / "missing"))
            finally:
                if prev_env is None:
                    os.environ.pop("D2R_LAYOUT_DATA_DIR", None)
                else:
                    os.environ["D2R_LAYOUT_DATA_DIR"] = prev_env

            rep_en = analyze_areas(t_en)
            rep_de = analyze_areas(t_de)
            # Business output is strictly locale-neutral
            self.assertEqual(rep_en.to_dict(), rep_de.to_dict())

            by_id = {a.level_id: a for a in rep_en.areas}
            self.assertEqual(set(by_id), {10, 88, 90})

            # nmon overrides mon/umon -> coldbeast only (no fire immunity from firebeast)
            self.assertEqual(by_id[10].possible_immunities, ("cold",))
            self.assertEqual([m.id for m in by_id[10].monster_pool], ["coldbeast"])
            self.assertEqual(by_id[10].maze_source, "lvlmaze")
            self.assertEqual(by_id[10].estimated_area_tiles, 6 * 16 * 16)
            self.assertTrue(by_id[10].can_drop_top_tier)

            # Dynamic Kurast slot 1 maps via objpreset (Act=3, Index=2) -> PlaceUniqueChest (2 instances)
            self.assertTrue(by_id[88].has_super_chest)
            self.assertEqual(by_id[88].super_chest_count, 2)
            self.assertEqual(by_id[88].super_chest_sources[0].chest_kind, "super")
            self.assertFalse(by_id[88].can_drop_top_tier)

            # DrlgType=2 ignores stale lvlmaze, negative sizes clamp to 0, File1..2 variants max=1 chest
            self.assertEqual(by_id[90].maze_source, "levels")
            self.assertEqual(by_id[90].estimated_area_tiles, 0)
            self.assertEqual(by_id[90].name_key, "Swampy Pit Level 3")
            self.assertEqual(by_id[90].super_chest_count, 1)
            self.assertEqual(by_id[90].super_chest_sources[0].chest_kind, "sparkly")

            self.assertEqual(rep_en.summary.total_areas, 3)
            self.assertEqual(rep_en.summary.super_chest_areas, 2)
            self.assertEqual(rep_en.summary.sparkly_chest_areas, 1)
            self.assertEqual(rep_en.summary.top_tier_drop_level, 87)
            self.assertEqual(derive_area_level_breakpoints([68, 42, 55, 55, 0]), [42, 55, 68])

            strings_de = resolve_area_strings(
                repo_de,
                rep_en.string_keys,
                rep_en.act_ids,
                rep_en.immunity_codes,
                area_name_chains=rep_en.area_name_chains(),
            )
            self.assertEqual(strings_de["Cold Cave"], "Kalte Höhle")
            self.assertEqual(strings_de["Swampy Pit Level 3"], "Sumpfloch Level 3")
            self.assertEqual(strings_de["act.label.0"], "Akt 1")
            self.assertEqual(strings_de["immunity.element.cold"], "Kälte")
            self.assertEqual(strings_de["immunity.label.cold"], "Immun gegen Kälte")

    def test_presentation_emits_areas_json_string_packs_and_unique_locale_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game_dir = root / "bk"
            (game_dir / "data" / "global" / "excel").mkdir(parents=True, exist_ok=True)
            tables = _sample_area_tables()

            repo_en = _FakeAreaRepo(tables, _locale_strings("enUS"), locale="enUS")
            repo_de = _FakeAreaRepo(tables, _locale_strings("deDE"), locale="deDE")

            builder_en = WikiContentBuilder(
                None, "", str(root / "out_en"),
                game_data_dir=str(game_dir),
                retail_data_dir=str(root / "missing"),
                locale="enUS",
                repo=repo_en,
            )
            count = builder_en._write_areas_pages()
            self.assertEqual(count, 3)

            data_files = {df["relative_path"]: df["content"] for df in builder_en.site["data_files"]}
            self.assertIn("data/areas.json", data_files)
            self.assertIn("assets/locales/areas/enUS.json", data_files)
            self.assertNotIn("Kalte Höhle", data_files["data/areas.json"])

            builder_de = WikiContentBuilder(
                None, "", str(root / "out_de"),
                game_data_dir=str(game_dir),
                retail_data_dir=str(root / "missing"),
                locale="deDE",
                repo=repo_de,
            )
            builder_de._write_areas_pages()
            de_files = {df["relative_path"]: df["content"] for df in builder_de.site["data_files"]}
            de_strings = json.loads(de_files["assets/locales/areas/deDE.json"])
            self.assertEqual(de_strings["Cold Cave"], "Kalte Höhle")
            self.assertEqual(de_strings["act.label.0"], "Akt 1")

            renderer = HtmlWikiRenderer()
            packed_en = dict(renderer.render_packed_pages(builder_en.site, primary=True))["areas/index.html"]
            packed_de = dict(renderer.render_packed_pages(builder_de.site, primary=False))["areas/index.html"]

            self.assertIsInstance(packed_en, SlottedPage)
            self.assertIsInstance(packed_de, SlottedPage)
            self.assertEqual(set(packed_en.values), set(packed_de.values))
            self.assertIn('data-areas-url="../data/areas.json"', packed_en.html or "")
            self.assertIn("assets/areas.js", packed_en.html or "")


if __name__ == "__main__":
    unittest.main()

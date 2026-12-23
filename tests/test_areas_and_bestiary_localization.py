import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from d2lib.repository import (
    D2Repository,
    damage_type_options,
    resolve_act_name,
    resolve_element_name,
    resolve_immunity_label,
)
from d2lib.services.monsters import MonsterAnalyzerService
from d2lib.wiki.builders import (
    AreaFarmingDataBuilder,
    ItemIconExporter,
    derive_area_level_breakpoints,
    derive_item_drop_level_breakpoints,
)
from d2lib.wiki import WikiOutputWriter
from d2lib.wiki.generator import WikiGenerator
from d2lib.wiki.mediawiki import MediaWikiRenderer
from d2lib.wiki.publication import empty_wiki_site


def _write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(fieldnames) + "\n")
        for row in rows:
            f.write("\t".join(str(row.get(col, "")) for col in fieldnames) + "\n")


def _write_strings(root: Path, filename: str, entries: list[dict[str, str]]) -> None:
    str_dir = root / "data" / "local" / "lng" / "strings"
    str_dir.mkdir(parents=True, exist_ok=True)
    (str_dir / filename).write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")


def _write_ds1(path: Path, objects: list[tuple[int, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ints = [18, 0, 0, 0, 0, 0, 0, 1, 0, 0, len(objects)]
    for obj_type, obj_id in objects:
        ints.extend([obj_type, obj_id, 0, 0, 0])
    path.write_bytes(struct.pack(f"<{len(ints)}i", *ints))


class _FrozenRepo:
    """Strictly in-memory frozen D2 repository with no external disk fallback."""

    def __init__(self, tables: dict[str, list[dict[str, str]]], strings: dict[str, str]) -> None:
        self._tables = tables
        self.strings = {k.lower(): v for k, v in strings.items()}

    def get_excel_table(self, table_name: str) -> list[dict[str, str]]:
        return list(self._tables.get(table_name, []))

    def get_string(self, key: str) -> str:
        return self.strings.get(str(key or "").lower(), str(key or ""))

    def load_tsv(self, file_path: str) -> list[dict[str, str]]:
        return []


def _locale_strings(locale: str) -> dict[str, str]:
    by_locale = {
        "enUS": {
            "Act1": "Act 1",
            "Act3": "Act 3",
            "Act5": "Act 5",
            "strskltree25": "Fire",
            "strskltree23": "Cold",
            "strskltree24": "Lightning",
            "strskltree17": "Poison",
            "strbsmagic": "Magic",
            "strScaryMonDesc1": "Immune to Fire",
            "strScaryMonDesc2": "Immune to Cold",
            "strScaryMonDesc3": "Immune to Lightning",
            "strScaryMonDesc4": "Immune to Poison",
            "strScaryMonDesc5": "Immune to Physical",
            "strScaryMonDesc6": "Immune to Magic",
            "Cold Cave": "Cold Cave",
            "Lower Kurast": "Lower Kurast",
            "coldbeast": "Cold Beast",
            "stonebeast": "Stone Beast",
            "chest": "Chest",
        },
        "deDE": {
            "Act1": "Akt 1",
            "Act3": "Akt 3",
            "Act5": "Akt 5",
            "strskltree25": "Feuer",
            "strskltree23": "Kälte",
            "strskltree24": "Blitz",
            "strskltree17": "Gift",
            "strbsmagic": "Magie",
            "strScaryMonDesc1": "Immun gegen Feuer",
            "strScaryMonDesc2": "Immun gegen Kälte",
            "strScaryMonDesc3": "Immun gegen Blitze",
            "strScaryMonDesc4": "Immun gegen Gift",
            "strScaryMonDesc5": "Immun gegen Körperschäden",
            "strScaryMonDesc6": "Immun gegen Magie",
            "Cold Cave": "Kalte Höhle",
            "Lower Kurast": "Unter-Kurast",
            "coldbeast": "Kältebestie",
            "stonebeast": "Steinbestie",
            "chest": "Truhe",
        },
        "koKR": {
            "Act1": "1막",
            "Act3": "3막",
            "Act5": "5막",
            "strskltree25": "화염",
            "strskltree23": "냉기",
            "strskltree24": "번개",
            "strskltree17": "독",
            "strbsmagic": "마법",
            "strScaryMonDesc1": "화염 면역",
            "strScaryMonDesc2": "냉기 면역",
            "strScaryMonDesc3": "번개 면역",
            "strScaryMonDesc4": "독 면역",
            "strScaryMonDesc5": "물리 면역",
            "strScaryMonDesc6": "마법 면역",
            "Cold Cave": "얼음 동굴",
            "Lower Kurast": "하부 쿠라스트",
            "coldbeast": "얼음 야수",
            "stonebeast": "돌 야수",
            "chest": "궤짝",
        },
    }
    return by_locale[locale]


def _frozen_tables() -> dict[str, list[dict[str, str]]]:
    return {
        "levels": [
            {
                "Id": "10",
                "Name": "Act 1 - Cold Cave",
                "LevelName": "Cold Cave",
                "Act": "0",
                "DrlgType": "1",
                "MonLvl(H)": "42",
                "MonLvlEx(H)": "68",
                "MonDen(H)": "4000",
                "MonUMin(H)": "6",
                "MonUMax(H)": "8",
                "SizeX": "80",
                "SizeY": "80",
                "nmon1": "coldbeast",
                "nmon2": "stonebeast",
            },
            {
                "Id": "88",
                "Name": "Act 3 - Kurast 1",
                "LevelName": "Lower Kurast",
                "Act": "2",
                "DrlgType": "3",
                "MonLvl(H)": "55",
                "MonLvlEx(H)": "55",
                "MonDen(H)": "1200",
                "MonUMin(H)": "2",
                "MonUMax(H)": "4",
                "SizeX": "100",
                "SizeY": "100",
                "nmon1": "stonebeast",
            },
        ],
        "monstats": [
            {
                "Id": "coldbeast",
                "NameStr": "coldbeast",
                "Level": "20",
                "Level(N)": "45",
                "Level(H)": "68",
                "MinHP(H)": "100",
                "MaxHP(H)": "150",
                "MinGrp": "2",
                "MaxGrp": "4",
                "Rarity": "1",
                "ResCo(H)": "100",
            },
            {
                "Id": "stonebeast",
                "NameStr": "stonebeast",
                "Level": "15",
                "Level(N)": "40",
                "Level(H)": "55",
                "MinHP(H)": "90",
                "MaxHP(H)": "120",
                "MinGrp": "1",
                "MaxGrp": "2",
                "Rarity": "1",
                "ResDm(H)": "105",
            },
        ],
        "weapons": [{"code": "7gm", "level": "68"}],
        "armor": [],
        "uniqueitems": [],
        "setitems": [],
        "objects": [
            {"*ID": "397", "Class": "ConsolationChest", "Name": "chest", "*Description": "sparklychest", "InitFn": "57"},
            {"*ID": "584", "Class": "PlaceUniqueChest", "Name": "chest", "*Description": "unique chest", "InitFn": "79"},
        ],
        "objpreset": [
            {"Act": "3", "Index": "2", "ObjectClass": "PlaceUniqueChest"},
        ],
        "lvlprest": [
            {"Def": "1", "LevelId": "0", "Name": "Act 3 - Slums 16x16", "File1": "Act3/Kurast/Slums16x16_1.ds1"},
        ],
        "lvlmaze": [],
        "monstats2": [],
    }


class TestAreasAndBestiaryLocalization(unittest.TestCase):
    def test_builders_module_has_no_hardcoded_local_machine_path(self):
        builders_path = Path(SCRIPT_DIR) / "d2lib" / "wiki" / "builders.py"
        content = builders_path.read_text(encoding="utf-8")
        self.assertNotIn("DEFAULT_RETAIL_DATA_DIR", content)
        self.assertNotIn("E:\\Games", content)
        self.assertNotIn("Diablo II Resurrected", content)

    def test_act_element_and_immunity_localization_helpers_across_locales(self):
        for locale, expected_act, expected_phys, expected_immune in (
            ("enUS", "Act 1", "Physical", "Immune to Physical"),
            ("deDE", "Akt 1", "Körperschäden", "Immun gegen Körperschäden"),
            ("koKR", "1막", "물리", "물리 면역"),
        ):
            repo = _FrozenRepo({}, _locale_strings(locale))
            self.assertEqual(expected_act, resolve_act_name(repo, 0))
            self.assertEqual(expected_act, resolve_act_name(repo, "0"))
            self.assertEqual("Unknown", resolve_act_name(repo, None))
            self.assertEqual(expected_phys, resolve_element_name(repo, "physical"))
            self.assertEqual(expected_phys, resolve_element_name(repo, "phys"))
            self.assertEqual(expected_immune, resolve_immunity_label(repo, "physical"))
            options = {opt["code"]: opt for opt in damage_type_options(repo)}
            self.assertEqual(expected_phys, options["physical"]["label"])
            self.assertEqual(expected_immune, options["physical"]["immunity_label"])

    def test_bestiary_uses_canonical_immunity_codes_and_localized_labels(self):
        tables = _frozen_tables()
        for locale, expected_cold, expected_phys, expected_area in (
            ("enUS", "Immune to Cold", "Immune to Physical", "Cold Cave"),
            ("deDE", "Immun gegen Kälte", "Immun gegen Körperschäden", "Kalte Höhle"),
            ("koKR", "냉기 면역", "물리 면역", "얼음 동굴"),
        ):
            repo = _FrozenRepo(tables, _locale_strings(locale))
            groups = MonsterAnalyzerService(repo).analyze_monsters()
            by_id = {m["id"]: m for m in groups[0]["monsters"]}
            self.assertEqual(["cold"], by_id["coldbeast"]["immunities_hell"])
            self.assertEqual([expected_cold], by_id["coldbeast"]["immunity_labels_hell"])
            self.assertEqual([expected_area], by_id["coldbeast"]["spawn_areas"])
            self.assertEqual(["physical"], by_id["stonebeast"]["immunities_hell"])
            self.assertEqual([expected_phys], by_id["stonebeast"]["immunity_labels_hell"])
            self.assertEqual({"physical", "magic", "fire", "lightning", "cold", "poison"}, set(by_id["coldbeast"]["resists_hell"]))

            wikitext = MediaWikiRenderer().render_page(
                {
                    "kind": "bestiary_index",
                    "title": "Bestiary",
                    "output_path": "bestiary/index.html",
                    "template_name": "bestiary_index.html",
                    "category": "index",
                    "source_files": [],
                    "payload": {"groups": groups},
                },
                empty_wiki_site("Retail", "BKDiablo", locale=locale),
            )
            self.assertIn(expected_cold, wikitext)
            self.assertIn(expected_phys, wikitext)

    def test_areas_builder_localizes_acts_immunities_and_derives_kurast_and_score_dynamically(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game_dir = root / "mod"
            _write_ds1(game_dir / "data" / "global" / "tiles" / "act3" / "kurast" / "slums16x16_1.ds1", [(2, 2)])
            repo_de = _FrozenRepo(_frozen_tables(), _locale_strings("deDE"))

            builder = AreaFarmingDataBuilder(str(game_dir), repository=repo_de, retail_data_dir=str(root / "missing_retail"))
            resolved_path = builder._resolve_ds1_path("Act3/Kurast/Slums16x16_1.ds1")
            self.assertIsNotNone(resolved_path)
            self.assertTrue(resolved_path.lower().endswith("slums16x16_1.ds1"))

            areas = builder.build()
            by_id = {a["level_id"]: a for a in areas}
            self.assertEqual(0, by_id[10]["act_id"])
            self.assertEqual("Akt 1", by_id[10]["act"])
            self.assertEqual(["cold", "physical"], by_id[10]["possible_immunities"])
            self.assertEqual({"cold": "Kälte", "physical": "Körperschäden"}, by_id[10]["immunity_labels"])
            self.assertEqual(
                {"cold": "Immun gegen Kälte", "physical": "Immun gegen Körperschäden"},
                by_id[10]["immunity_descriptions"],
            )
            # Dynamic can_drop_top_tier & score on non-85+ levels (max=68)
            self.assertTrue(by_id[10]["can_drop_top_tier"])
            self.assertFalse(by_id[88]["can_drop_top_tier"])
            self.assertGreater(by_id[10]["farm_score"], by_id[88]["farm_score"])
            # Kurast Act 3 preset mapped dynamically to Id=88 from levels.txt
            self.assertEqual(2, by_id[88]["act_id"])
            self.assertEqual("Akt 3", by_id[88]["act"])
            self.assertTrue(by_id[88]["has_super_chest"])
            self.assertEqual("PlaceUniqueChest", by_id[88]["super_chest_sources"][0]["object_class"])

    def test_dynamic_level_breakpoints_and_env_configured_layout_dir(self):
        self.assertEqual([42, 55, 68], derive_area_level_breakpoints([68, 42, 55, 55, 0]))
        self.assertEqual([70, 75, 80, 85], derive_area_level_breakpoints(range(67, 86)))
        self.assertEqual([20, 40], derive_item_drop_level_breakpoints([20, 40, 0]))
        large_levels = [10, 20, 30, 40, 50, 60, 70, 75, 80, 85, 86, 87, 88, 90, 96, 99, 110]
        self.assertEqual(
            derive_item_drop_level_breakpoints(large_levels),
            sorted(set(derive_item_drop_level_breakpoints(large_levels))),
        )
        self.assertIn(110, derive_item_drop_level_breakpoints(large_levels))
        self.assertNotIn(10, derive_item_drop_level_breakpoints(large_levels))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game_dir = root / "mod"
            ext_layout = root / "external_d2r"
            _write_ds1(ext_layout / "global" / "tiles" / "Act3" / "Kurast" / "Slums16x16_1.ds1", [(2, 2)])
            repo = _FrozenRepo(_frozen_tables(), _locale_strings("enUS"))

            prev_layout = os.environ.get("D2R_LAYOUT_DATA_DIR")
            prev_data = os.environ.get("D2R_DATA_DIR")
            try:
                os.environ.pop("D2R_LAYOUT_DATA_DIR", None)
                os.environ.pop("D2R_DATA_DIR", None)
                no_layout = {a["level_id"]: a for a in AreaFarmingDataBuilder(str(game_dir), repository=repo, retail_data_dir=str(root / "missing_retail")).build()}
                self.assertFalse(no_layout[88]["has_super_chest"])

                os.environ["D2R_LAYOUT_DATA_DIR"] = str(ext_layout)
                with_env = {a["level_id"]: a for a in AreaFarmingDataBuilder(str(game_dir), repository=repo, retail_data_dir=str(root / "missing_retail")).build()}
                self.assertTrue(with_env[88]["has_super_chest"])

                exporter = ItemIconExporter(
                    WikiOutputWriter(str(root / "wiki_out")),
                    game_data_dir=str(root / "missing_mod"),
                    retail_data_dir=str(root / "missing_retail"),
                    image_format="png",
                )
                self.assertTrue(exporter.export_icon(output_key="rune-r01", item_code="r01", icon_key="r01").endswith(".png"))
            finally:
                if prev_layout is None:
                    os.environ.pop("D2R_LAYOUT_DATA_DIR", None)
                else:
                    os.environ["D2R_LAYOUT_DATA_DIR"] = prev_layout
                if prev_data is None:
                    os.environ.pop("D2R_DATA_DIR", None)
                else:
                    os.environ["D2R_DATA_DIR"] = prev_data

    def test_wiki_generator_renders_localized_areas_bestiary_and_dynamic_breakpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game_dir = root / "mod"
            retail_dir = root / "retail"
            item_db = root / "item_db"
            old_item_db = root / "old_item_db"
            skill_trees = root / "skills"
            out_dir = root / "wiki"
            excel = game_dir / "data" / "global" / "excel"
            r_excel = retail_dir / "global" / "excel"

            tables = _frozen_tables()
            _write_tsv(excel / "levels.txt", list(tables["levels"][0].keys()), tables["levels"])
            _write_tsv(excel / "monstats.txt", ["Id", "NameStr", "Level", "Level(N)", "Level(H)", "MinHP(H)", "MaxHP(H)", "MinGrp", "MaxGrp", "Rarity", "ResCo(H)", "ResDm(H)"], tables["monstats"])
            _write_tsv(r_excel / "monstats.txt", ["Id", "NameStr"], [{"Id": "coldbeast", "NameStr": "coldbeast"}])
            _write_tsv(excel / "objects.txt", ["*ID", "Class", "Name", "*Description", "InitFn"], tables["objects"])
            _write_tsv(excel / "objpreset.txt", ["Act", "Index", "ObjectClass"], tables["objpreset"])
            _write_tsv(excel / "lvlprest.txt", ["Def", "LevelId", "Name", "File1"], tables["lvlprest"])
            _write_tsv(excel / "lvlmaze.txt", ["Level"], [])
            _write_tsv(excel / "monstats2.txt", ["Id"], [])
            _write_tsv(excel / "weapons.txt", ["name", "namestr", "code", "type", "level", "levelreq", "mindam", "maxdam", "reqstr", "reqdex", "gemsockets", "normcode", "ubercode", "ultracode", "speed", "durability"], [
                {"name": "Axe", "namestr": "hax", "code": "hax", "type": "axe", "level": "52", "levelreq": "30", "mindam": "5", "maxdam": "10", "gemsockets": "2", "normcode": "hax", "ubercode": "hax", "ultracode": "hax", "speed": "0", "durability": "20"}
            ])
            _write_tsv(excel / "armor.txt", ["name", "code", "type"], [])
            _write_tsv(excel / "misc.txt", ["name", "code", "type", "cost"], [])
            _write_tsv(excel / "itemtypes.txt", ["ItemType", "Code", "Equiv1", "UICategory"], [{"ItemType": "Axe", "Code": "axe", "UICategory": "axes"}])
            _write_tsv(excel / "properties.txt", ["code", "func1"], [])
            _write_tsv(excel / "itemstatcost.txt", ["Stat", "descfunc"], [])
            _write_tsv(excel / "cubemain.txt", ["description", "enabled"], [])
            _write_tsv(excel / "skills.txt", ["skill", "charclass"], [])
            _write_tsv(excel / "missiles.txt", ["Missile"], [])
            _write_tsv(excel / "charstats.txt", ["class"], [])
            _write_tsv(excel / "gamble.txt", ["name"], [])
            _write_tsv(excel / "gems.txt", ["name", "code"], [])
            _write_tsv(excel / "sets.txt", ["index", "name", "version"], [])
            _write_tsv(excel / "setitems.txt", ["index", "set", "item", "rarity", "lvl", "spawnable"], [])
            _write_tsv(excel / "uniqueitems.txt", ["index", "code", "rarity", "lvl", "spawnable"], [])
            _write_tsv(excel / "runes.txt", ["Name", "complete"], [])
            _write_tsv(excel / "superuniques.txt", ["Name"], [])
            _write_tsv(excel / "treasureclassex.txt", ["Treasure Class"], [])
            _write_tsv(excel / "automagic.txt", ["Name", "group"], [])
            _write_tsv(excel / "magicprefix.txt", ["Name", "group", "spawnable"], [])
            _write_tsv(excel / "magicsuffix.txt", ["Name", "group", "spawnable"], [])
            _write_tsv(excel / "qualityitems.txt", ["mod1code"], [])
            _write_tsv(excel / "hireling.txt", ["Hireling", "Version", "Level"], [])
            _write_tsv(excel / "experience.txt", ["Level"], [])
            _write_tsv(excel / "difficultylevels.txt", ["Name"], [])
            for tbl in ("weapons", "armor", "misc", "skills", "missiles", "charstats", "properties", "itemstatcost", "gamble", "cubemain", "sets", "hireling", "experience", "difficultylevels", "automagic", "magicprefix", "magicsuffix"):
                _write_tsv(r_excel / f"{tbl}.txt", ["id"], [])

            ko_entries = [{"Key": k, "koKR": v} for k, v in _locale_strings("koKR").items()]
            _write_strings(game_dir, "localized.json", ko_entries)
            _write_ds1(game_dir / "data" / "global" / "tiles" / "Act3" / "Kurast" / "Slums16x16_1.ds1", [(2, 2)])

            (item_db / "uniques").mkdir(parents=True, exist_ok=True)
            (item_db / "uniques" / "axes.json").write_text(
                json.dumps([{"id": "Test Axe", "display_name": "테스트 도끼", "base_item": "Axe", "item_type": "Axe", "lvl_req": "30", "raw_row": {"code": "hax", "lvl": "52"}, "properties": []}]),
                encoding="utf-8",
            )
            (old_item_db / "uniques").mkdir(parents=True, exist_ok=True)
            skill_trees.mkdir(parents=True, exist_ok=True)

            WikiGenerator(
                str(item_db),
                str(skill_trees),
                str(out_dir),
                old_item_db_dir=str(old_item_db),
                game_data_dir=str(game_dir),
                retail_data_dir=str(retail_dir),
                locale="koKR",
            ).generate()

            areas_html = (out_dir / "areas" / "index.html").read_text(encoding="utf-8")
            self.assertIn('<option value="0">1막</option>', areas_html)
            self.assertIn('<option value="2">3막</option>', areas_html)
            self.assertIn('<option value="55">55+</option>', areas_html)
            self.assertIn('<option value="68">68+</option>', areas_html)
            self.assertNotIn('<option value="85">85+</option>', areas_html)
            self.assertIn('data-avoid-immunity="physical"><span class="dot"></span>물리', areas_html)
            self.assertIn('data-areas-url="../data/areas.json"', areas_html)
            self.assertIn('assets/areas.js', areas_html)
            self.assertIn("물리 면역", areas_html)

            bestiary_html = (out_dir / "bestiary" / "index.html").read_text(encoding="utf-8")
            self.assertIn("냉기 면역", bestiary_html)
            self.assertIn("물리 면역", bestiary_html)
            self.assertIn("얼음 동굴", bestiary_html)
            # Reachable from the nav (marked active here) and from a home card.
            self.assertIn('href="../bestiary/" class="is-active">몬스터 도감</a>', bestiary_html)
            home_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('class="portal" href="bestiary/"', home_html)

            # Big strings packs load once from assets/locales/<section>/ instead of being
            # repeated in every page of the section.
            # No class landing page: Skills goes to the first class; classes/ forwards there.
            first_class = sorted(p.parent.name for p in out_dir.glob("classes/*/index.html"))[0]
            classes_index = (out_dir / "classes" / "index.html").read_text(encoding="utf-8")
            self.assertIn(f'content="0; url=../classes/{first_class}/"', classes_index)
            self.assertIn(f'href="classes/{first_class}/"', home_html)

            for section, page, script_id in (
                ("recipes", "recipes/index.html", "recipes-strings"),
                ("references", "references/index.html", "references-strings"),
                ("items", "items/index.html", "items-strings"),
                ("skills", f"classes/{first_class}/index.html", "skills-strings"),
            ):
                html = (out_dir / page).read_text(encoding="utf-8")
                self.assertIn(f'<script id="{script_id}" type="application/json">{{}}</script>', html, page)
                self.assertTrue((out_dir / "assets" / "locales" / section / "koKR.json").is_file(), section)

            # Header search: one entry list, names per locale.
            search_rows = json.loads((out_dir / "data" / "search-index.json").read_text(encoding="utf-8"))
            ko_names = json.loads((out_dir / "assets" / "locales" / "search" / "koKR.json").read_text(encoding="utf-8"))
            self.assertTrue(search_rows)
            self.assertEqual({row[0] for row in search_rows}, set(ko_names))

            items_html = (out_dir / "items" / "index.html").read_text(encoding="utf-8")
            self.assertIn('<option value="52">52+</option>', items_html)
            self.assertNotIn('<option value="60">60+</option>', items_html)
            self.assertNotIn('<option value="85">85+</option>', items_html)

    def test_bestiary_includes_bosses_reads_lowercase_minhp_and_applies_monlvl_scaling(self):
        tables = {
            "levels": [
                {
                    "Id": "10",
                    "Name": "Act 1 - Cold Cave",
                    "LevelName": "Cold Cave",
                    "Act": "0",
                    "nmon1": "doomknight2",
                }
            ],
            "monstats": [
                {
                    "Id": "doomknight2",
                    "NameStr": "AbyssKnight",
                    "Level": "27",
                    "Level(N)": "57",
                    "Level(H)": "84",
                    "minHP": "129",
                    "maxHP": "172",
                    "MinHP(N)": "120",
                    "MaxHP(N)": "150",
                    "MinHP(H)": "120",
                    "MaxHP(H)": "150",
                    "noRatio": "",
                    "boss": "",
                },
                {
                    "Id": "baalcrab",
                    "NameStr": "Baal",
                    "Level": "60",
                    "Level(N)": "75",
                    "Level(H)": "99",
                    "minHP": "6336",
                    "maxHP": "6336",
                    "MinHP(N)": "6336",
                    "MaxHP(N)": "6336",
                    "MinHP(H)": "6336",
                    "MaxHP(H)": "6336",
                    "noRatio": "",
                    "boss": "1",
                },
                {
                    "Id": "fixedmob",
                    "NameStr": "FixedBoss",
                    "Level": "50",
                    "Level(N)": "70",
                    "Level(H)": "90",
                    "minHP": "200",
                    "maxHP": "300",
                    "MinHP(N)": "400",
                    "MaxHP(N)": "500",
                    "MinHP(H)": "1000",
                    "MaxHP(H)": "1200",
                    "noRatio": "1",
                    "boss": "1",
                },
                {
                    "Id": "baalcrabstairs",
                    "NameStr": "Baal",
                    "Level": "60",
                    "Level(N)": "70",
                    "Level(H)": "96",
                    "minHP": "",
                    "maxHP": "",
                    "MinHP(N)": "",
                    "MaxHP(N)": "",
                    "MinHP(H)": "",
                    "MaxHP(H)": "",
                    "noRatio": "",
                    "boss": "1",
                },
            ],
            "monlvl": [
                {"Level": "27", "L-HP": "113", "L-HP(N)": "1000", "L-HP(H)": "1000"},
                {"Level": "57", "L-HP": "300", "L-HP(N)": "1241", "L-HP(H)": "3000"},
                {"Level": "60", "L-HP": "418", "L-HP(N)": "1300", "L-HP(H)": "4000"},
                {"Level": "75", "L-HP": "600", "L-HP(N)": "1856", "L-HP(H)": "5000"},
                {"Level": "84", "L-HP": "732", "L-HP(N)": "2163", "L-HP(H)": "6067"},
                {"Level": "99", "L-HP": "964", "L-HP(N)": "2675", "L-HP(H)": "7792"},
            ],
            "monstats2": [],
        }
        strings = {"Cold Cave": "Cold Cave", "AbyssKnight": "Abyss Knight", "Baal": "Baal", "FixedBoss": "Fixed Boss"}
        groups = MonsterAnalyzerService(_FrozenRepo(tables, strings)).analyze_monsters()
        by_id = {m["id"]: m for m in groups[0]["monsters"]}

        self.assertEqual({"doomknight2", "baalcrab", "fixedmob", "baalcrabstairs"}, set(by_id))
        self.assertFalse(by_id["doomknight2"]["is_boss"])
        self.assertTrue(by_id["baalcrab"]["is_boss"])
        self.assertTrue(by_id["fixedmob"]["is_boss"])
        self.assertEqual("145-194", by_id["doomknight2"]["hp_norm"])
        self.assertEqual("1489-1861", by_id["doomknight2"]["hp_nm"])
        self.assertEqual("7280-9100", by_id["doomknight2"]["hp_hell"])
        self.assertEqual("26484", by_id["baalcrab"]["hp_norm"])
        self.assertEqual("117596", by_id["baalcrab"]["hp_nm"])
        self.assertEqual("493701", by_id["baalcrab"]["hp_hell"])
        self.assertEqual("1000-1200", by_id["fixedmob"]["hp_hell"])
        self.assertEqual("-", by_id["baalcrabstairs"]["hp_norm"])
        self.assertEqual("-", by_id["baalcrabstairs"]["hp_hell"])

    def test_areas_excludes_umon_handles_negative_and_drlg2_sizes_and_counts_chests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game_dir = root / "mod"
            _write_ds1(game_dir / "data" / "global" / "tiles" / "act3" / "kurast" / "slums16x16_1.ds1", [(2, 2), (2, 2), (2, 2)])
            for variant in range(1, 7):
                _write_ds1(game_dir / "data" / "global" / "tiles" / "act3" / "jungle" / f"dungrm{variant}a.ds1", [(2, 111)])

            tables = {
                "levels": [
                    {
                        "Id": "102",
                        "Name": "Act 3 - Mephisto 3",
                        "LevelName": "Durance of Hate Level 3",
                        "Act": "2",
                        "DrlgType": "2",
                        "MonLvl(H)": "83",
                        "MonDen(H)": "500",
                        "MonUMin(H)": "2",
                        "MonUMax(H)": "4",
                        "SizeX(H)": "22",
                        "SizeY(H)": "31",
                        "nmon1": "coldbeast",
                        "umon1": "poisonfetish",
                    },
                    {
                        "Id": "111",
                        "Name": "Act 5 - Barricade 1",
                        "LevelName": "Frigid Highlands",
                        "Act": "4",
                        "DrlgType": "3",
                        "MonLvl(H)": "81",
                        "MonDen(H)": "1200",
                        "MonUMin(H)": "3",
                        "MonUMax(H)": "5",
                        "SizeX(H)": "-1",
                        "SizeY(H)": "-1",
                        "nmon1": "coldbeast",
                    },
                    {
                        "Id": "79",
                        "Name": "Act 3 - Kurast 1",
                        "LevelName": "Lower Kurast",
                        "Act": "2",
                        "DrlgType": "3",
                        "MonLvl(H)": "80",
                        "MonDen(H)": "1200",
                        "SizeX": "80",
                        "SizeY": "64",
                        "nmon1": "coldbeast",
                    },
                    {
                        "Id": "90",
                        "Name": "Act 3 - Dungeon 1 Treasure",
                        "LevelName": "Swampy Pit Level 3",
                        "Act": "2",
                        "DrlgType": "2",
                        "MonLvl(H)": "80",
                        "MonDen(H)": "1200",
                        "SizeX(H)": "40",
                        "SizeY(H)": "40",
                        "nmon1": "coldbeast",
                    },
                ],
                "lvlmaze": [
                    {"Level": "102", "Rooms(H)": "18", "SizeX": "12", "SizeY": "12"},
                    {"Level": "90", "Rooms(H)": "4", "SizeX": "14", "SizeY": "14"},
                ],
                "monstats": [
                    {"Id": "coldbeast", "NameStr": "coldbeast", "ResCo(H)": "100"},
                    {"Id": "poisonfetish", "NameStr": "poisonfetish", "ResPo(H)": "100"},
                ],
                "weapons": [{"code": "7gm", "level": "83"}],
                "armor": [],
                "uniqueitems": [],
                "setitems": [],
                "objects": [
                    {"*ID": "397", "Class": "ConsolationChest", "Name": "chest", "*Description": "sparklychest", "InitFn": "57"},
                    {"*ID": "584", "Class": "PlaceUniqueChest", "Name": "chest", "*Description": "unique chest", "InitFn": "79"},
                ],
                "objpreset": [
                    {"Act": "3", "Index": "2", "ObjectClass": "PlaceUniqueChest"},
                    {"Act": "3", "Index": "111", "ObjectClass": "ConsolationChest"},
                ],
                "lvlprest": [
                    {"Def": "618", "LevelId": "0", "Name": "Act 3 - Slums 16x16", "File1": "Act3/Kurast/Slums16x16_1.ds1"},
                    {
                        "Def": "703",
                        "LevelId": "90",
                        "Name": "Act 3 - Dungeon Treasure 1",
                        "File1": "Act3/Jungle/DungRm1A.ds1",
                        "File2": "Act3/Jungle/DungRm2A.ds1",
                        "File3": "Act3/Jungle/DungRm3A.ds1",
                        "File4": "Act3/Jungle/DungRm4A.ds1",
                        "File5": "Act3/Jungle/DungRm5A.ds1",
                        "File6": "Act3/Jungle/DungRm6A.ds1",
                    },
                ],
                "monstats2": [],
            }
            strings = {
                **_locale_strings("enUS"),
                "Durance of Hate Level 3": "Durance of Hate Level 3",
                "Frigid Highlands": "Frigid Highlands",
                "Swampy Pit Level 3": "Swampy Pit Level 3",
                "poisonfetish": "Poison Fetish",
            }
            builder = AreaFarmingDataBuilder(str(game_dir), repository=_FrozenRepo(tables, strings), retail_data_dir=str(root / "missing_retail"))
            areas = {a["level_id"]: a for a in builder.build()}

            # Normal-only umon1 not mixed into Hell nmon1 area
            self.assertEqual(["cold"], areas[102]["possible_immunities"])
            self.assertEqual(["coldbeast"], [m["id"] for m in areas[102]["monster_pool"]])
            # DrlgType=2 ignores stale lvlmaze
            self.assertEqual("levels", areas[102]["maze_source"])
            self.assertEqual(682, areas[102]["estimated_area_tiles"])
            # Negative SizeX(H)/SizeY(H) yields 0 instead of 1
            self.assertEqual(0, areas[111]["estimated_area_tiles"])
            self.assertEqual(0, areas[111]["maze_rooms"])
            self.assertEqual(0, areas[111]["maze_chunk_width"])
            # 3 chests in one ds1 counts as 3; 6 mutually exclusive File1..6 variants of 1 chest counts as 1
            self.assertEqual(3, areas[79]["super_chest_count"])
            self.assertEqual(1, areas[90]["super_chest_count"])

    def test_compare_bt_areas_preserves_retail_super_chests_and_icon_base_fallback(self):
        from cli import generate_wiki as generate_wiki_cli

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bk_dir = root / "bk"
            bt_dir = root / "bt"
            retail_dir = root / "retail"
            out_dir = root / "wiki"
            skill_trees = root / "skills"
            skill_trees.mkdir(parents=True, exist_ok=True)
            item_db = root / "item_db"
            bt_item_db = root / "bt_item_db"
            (item_db / "uniques").mkdir(parents=True, exist_ok=True)
            (bt_item_db / "uniques").mkdir(parents=True, exist_ok=True)
            (item_db / "uniques" / "misc.json").write_text("[]", encoding="utf-8")
            (bt_item_db / "uniques" / "misc.json").write_text("[]", encoding="utf-8")

            tables = _frozen_tables()
            for base_dir in (bk_dir / "data", retail_dir, bt_dir):
                excel = base_dir / "global" / "excel"
                _write_tsv(excel / "levels.txt", list(tables["levels"][0].keys()), tables["levels"])
                _write_tsv(excel / "monstats.txt", ["Id", "NameStr", "Level", "Level(N)", "Level(H)", "MinHP(H)", "MaxHP(H)", "MinGrp", "MaxGrp", "Rarity", "ResCo(H)", "ResDm(H)"], tables["monstats"])
                _write_tsv(excel / "objects.txt", ["*ID", "Class", "Name", "*Description", "InitFn"], tables["objects"])
                _write_tsv(excel / "objpreset.txt", ["Act", "Index", "ObjectClass"], tables["objpreset"])
                _write_tsv(excel / "lvlprest.txt", ["Def", "LevelId", "Name", "File1"], tables["lvlprest"])
                _write_tsv(excel / "lvlmaze.txt", ["Level"], [])
                _write_tsv(excel / "monstats2.txt", ["Id"], [])
                _write_tsv(excel / "monlvl.txt", ["Level"], [])
                _write_tsv(excel / "weapons.txt", ["code", "level", "name", "namestr", "type"], [{"code": "7gm", "level": "68", "name": "Axe", "namestr": "7gm", "type": "axe"}])
                _write_tsv(excel / "armor.txt", ["code", "name", "type"], [])
                _write_tsv(excel / "misc.txt", ["code", "name", "type"], [])
                _write_tsv(excel / "itemtypes.txt", ["ItemType", "Code", "Equiv1", "UICategory"], [{"ItemType": "Axe", "Code": "axe", "UICategory": "axes"}])
                _write_tsv(excel / "properties.txt", ["code", "func1"], [])
                _write_tsv(excel / "itemstatcost.txt", ["Stat", "descfunc"], [])
                _write_tsv(excel / "cubemain.txt", ["description", "enabled"], [])
                _write_tsv(excel / "skills.txt", ["skill", "charclass"], [])
                _write_tsv(excel / "missiles.txt", ["Missile"], [])
                _write_tsv(excel / "charstats.txt", ["class"], [])
                _write_tsv(excel / "gamble.txt", ["name"], [])
                _write_tsv(excel / "gems.txt", ["name", "code"], [])
                _write_tsv(excel / "sets.txt", ["index", "name", "version"], [])
                _write_tsv(excel / "setitems.txt", ["index", "set", "item", "rarity", "lvl", "spawnable"], [])
                _write_tsv(excel / "uniqueitems.txt", ["index", "code", "rarity", "lvl", "spawnable"], [])
                _write_tsv(excel / "runes.txt", ["Name", "complete"], [])
                _write_tsv(excel / "superuniques.txt", ["Name"], [])
                _write_tsv(excel / "treasureclassex.txt", ["Treasure Class"], [])
                _write_tsv(excel / "automagic.txt", ["Name", "group"], [])
                _write_tsv(excel / "magicprefix.txt", ["Name", "group", "spawnable"], [])
                _write_tsv(excel / "magicsuffix.txt", ["Name", "group", "spawnable"], [])
                _write_tsv(excel / "qualityitems.txt", ["mod1code"], [])
                _write_tsv(excel / "hireling.txt", ["Hireling", "Version", "Level"], [])
                _write_tsv(excel / "experience.txt", ["Level"], [])
                _write_tsv(excel / "difficultylevels.txt", ["Name"], [])
            # Tiles only live in retail_dir (neither bk nor bt has .ds1 tiles)
            _write_ds1(retail_dir / "global" / "tiles" / "Act3" / "Kurast" / "Slums16x16_1.ds1", [(2, 2)])
            _write_strings(bk_dir, "localized.json", [{"Key": k, "enUS": v} for k, v in _locale_strings("enUS").items()])

            generate_wiki_cli.run(
                item_db_dir=str(item_db),
                skill_tree_dir=str(skill_trees),
                output_dir=str(out_dir),
                old_item_db_dir=str(item_db),
                game_data_dir=str(bk_dir),
                retail_data_dir=str(retail_dir),
                bt_item_db_dir=str(bt_item_db),
                bt_data_dir=str(bt_dir),
                locale="enUS",
            )

            retail_areas = {a["level_id"]: a for a in json.loads((out_dir / "data" / "areas.json").read_text(encoding="utf-8"))["areas"]}
            bt_areas = {a["level_id"]: a for a in json.loads((out_dir / "compare-bt" / "data" / "areas.json").read_text(encoding="utf-8"))["areas"]}
            self.assertTrue(retail_areas[88]["has_super_chest"])
            self.assertTrue(bt_areas[88]["has_super_chest"])

            # ItemIconExporter (#92): base-item PNG fallback when unique-<key>.png and HD sprites are absent
            repo_icons = root / "repo_icons"
            repo_icons.mkdir()
            fake_base_png = ItemIconExporter._png_rgba(1, 1, b"\x01\x02\x03\xff")
            (repo_icons / "ulb.png").write_bytes(fake_base_png)
            exporter = ItemIconExporter(
                WikiOutputWriter(str(root / "icon_out")),
                game_data_dir=str(root / "missing_mod"),
                retail_data_dir=str(root / "missing_retail"),
                repo_icon_dir=str(repo_icons),
                image_format="png",
            )
            icon_rel = exporter.export_icon(
                output_key="unique-Merman's Sprocket",
                item_code="ulb",
                quality_family="unique",
                quality_key="Merman's Sprocket",
            )
            self.assertEqual("assets/item-icons/unique-merman-s-sprocket.png", icon_rel)
            self.assertEqual(fake_base_png, (root / "icon_out" / icon_rel).read_bytes())

            # HD quality override sprite still takes precedence over base-item repo PNG
            hd_mod = root / "hd_mod"
            hd_manifest = hd_mod / "data" / "hd" / "items" / "uniques.json"
            hd_manifest.parent.mkdir(parents=True, exist_ok=True)
            hd_manifest.write_text(json.dumps([{"Merman's Sprocket": {"normal": "boot_custom"}}]), encoding="utf-8")
            sprite_path = hd_mod / "data" / "hd" / "global" / "ui" / "items" / "armor" / "boot_custom.sprite"
            sprite_path.parent.mkdir(parents=True, exist_ok=True)
            hdr = bytearray(40)
            hdr[:4] = b"SpA1"
            hdr[6:8] = (2).to_bytes(2, "little")
            hdr[8:10] = (2).to_bytes(2, "little")
            hdr[12:16] = (2).to_bytes(4, "little")
            sprite_path.write_bytes(bytes(hdr) + (b"\x00\xff\x00\xff" * 4))
            hd_exporter = ItemIconExporter(
                WikiOutputWriter(str(root / "hd_icon_out")),
                game_data_dir=str(hd_mod),
                retail_data_dir=str(root / "missing_retail"),
                repo_icon_dir=str(repo_icons),
            )
            hd_rel = hd_exporter.export_icon(
                output_key="unique-Merman's Sprocket",
                item_code="ulb",
                quality_family="unique",
                quality_key="Merman's Sprocket",
            )
            self.assertNotEqual(fake_base_png, (root / "hd_icon_out" / hd_rel).read_bytes())


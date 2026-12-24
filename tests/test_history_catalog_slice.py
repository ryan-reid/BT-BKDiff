from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List

SCRIPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts"))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from d2lib.data.catalog import ItemIconTablesRecord, load_item_icon_tables_record, load_item_tier_tables
from d2lib.data.history import (
    HistoricalRepository,
    PRESENTATION_FALLBACK_TABLES,
    load_history_config,
    load_history_config_record,
    load_presentation_fallback_tables,
    parse_history_table,
)
from d2lib.domain.catalog import PORTAL_SPECS, build_catalog_report
from d2lib.domain.history import (
    build_availability_diff,
    collect_shared_set_bonus_specs,
    comparison_has_changes,
    summarize_history_artifact,
)
from d2lib.wiki.builders import ItemIconExporter
from d2lib.wiki.generator import WikiGenerator
from d2lib.wiki.routes import WikiRoutes
from d2lib.wiki.history_comparison import availability_rows, with_shared_set_bonuses


class _StubRepo:
    def __init__(self, tables: Dict[str, List[Dict[str, str]]], strings: Dict[str, str]) -> None:
        self._tables = tables
        self.strings = {k.lower(): v for k, v in strings.items()}
        self.canonical_strings = dict(self.strings)
        self.locale = "enUS"

    def get_excel_table(self, name: str) -> List[Dict[str, str]]:
        return [dict(r) for r in self._tables.get(name, [])]

    def get_string(self, key: str) -> str:
        return self.strings.get(key.lower(), key)


class TestHistoryCatalogSlice(unittest.TestCase):
    def test_backend_history_and_catalog_loaders(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp, "item-history.json")
            cfg_path.write_text(json.dumps({"aliases": {"old": "new"}, "other": 42}), encoding="utf-8")
            cfg = load_history_config(cfg_path)
            self.assertEqual({"old": "new"}, cfg["aliases"])
            rec = load_history_config_record(cfg_path)
            self.assertEqual((("old", "new"),), rec.aliases)

            raw_tsv = "name\tcode\tnormcode\tubercode\nCap\tcap\tcap\txap\n".encode("utf-8")
            parsed = parse_history_table(raw_tsv)
            self.assertEqual(1, len(parsed))
            self.assertEqual("xap", parsed[0]["ubercode"])

            repo = _StubRepo(
                tables={
                    "weapons": [{"code": "hbw", "normcode": "hbw"}],
                    "armor": [{"code": "cap", "normcode": "cap"}],
                    "skills": [{"skill": "Fire Arrow"}],
                },
                strings={"Str": "String"},
            )
            tier_tables = load_item_tier_tables(repo)
            self.assertEqual(1, len(tier_tables["weapons"]))
            icon_record = load_item_icon_tables_record(repo)
            self.assertIsInstance(icon_record, ItemIconTablesRecord)
            self.assertEqual(2, len(icon_record.all_rows()))

            fb = load_presentation_fallback_tables(repo)
            self.assertEqual({"skills": [{"skill": "Fire Arrow"}]}, fb)
            self.assertIn("skills", PRESENTATION_FALLBACK_TABLES)

            hist_repo = HistoricalRepository({"weapons": [{"code": "hbw"}]}, {"hbw": "Hunter's Bow"})
            self.assertEqual([{"code": "hbw"}], hist_repo.get_excel_table("weapons"))

    def test_business_history_and_catalog_domain_functions(self):
        diff = build_availability_diff(
            {"enabled": "1", "rarity": "5"},
            {"enabled": "0", "rarity": ""},
            current_present=True,
            baseline_present=True,
        )
        by_field = {row["field"]: row for row in diff}
        self.assertEqual("bool_yes", by_field["enabled"]["new_kind"])
        self.assertEqual("bool_no", by_field["enabled"]["old_kind"])
        self.assertEqual("changed", by_field["enabled"]["status"])
        self.assertEqual("unspecified", by_field["rarity"]["old_kind"])
        self.assertEqual("changed", by_field["rarity"]["status"])

        specs = collect_shared_set_bonus_specs(
            {"raw_row": {"set": "Arctic"}},
            {"Arctic": {"PCode2a": "dmg", "PMin2a": "4", "PMax2a": "8", "FCode1": "str", "FMin1": "10"}},
        )
        self.assertEqual(2, len(specs))
        self.assertEqual("pieces", specs[0]["kind"])
        self.assertEqual("full", specs[1]["kind"])
        self.assertTrue(comparison_has_changes({"stat_rows": [{"status": "changed"}]}))
        self.assertFalse(comparison_has_changes({"stat_rows": [{"status": "same"}]}))

        summary = summarize_history_artifact({
            "source_revision": "abc123",
            "items": {
                "unique:Shako": {"events": [{"commit": "c1"}], "gaps": []},
                "base:cap": {"events": [], "gaps": [{"commit": "g1"}]},
            },
        })
        d = summary.to_dict()
        self.assertEqual("abc123", d["source_revision"])
        self.assertEqual(2, d["item_count"])
        self.assertEqual(1, d["items_with_events"])
        self.assertEqual(1, d["event_count"])
        self.assertEqual(1, d["gap_count"])
        self.assertEqual({"unique": 1, "base": 1}, d["family_counts"])

        catalog = build_catalog_report(
            {
                "unique": 10,
                "set": 5,
                "runeword": 4,
                "total_items": 19,
                "class_count": 7,
                "area_count": 30,
                "base_family_count": 20,
                "recipe_count": 50,
                "monster_count": 40,
                "misc_count": 15,
                "gem_rune_count": 25,
                "drop_weight_count": 12,
                "reference_count": 9,
            },
            [{"comparison": "BK vs Retail", "source_kind": "item_diff", "source_dir": "item-diff", "href": "reports/items/retail-bk/"}],
        ).to_dict()
        self.assertEqual(len(PORTAL_SPECS), len(catalog["portals"]))
        self.assertEqual(15, catalog["counts"]["unique_plus_set"])
        portals = {p["id"]: p for p in catalog["portals"]}
        # The Items page lists uniques, sets and runewords, so its card counts all three.
        self.assertEqual(19, portals["items"]["count"])
        # The Bestiary has a home card (it used to be reachable only from patch notes).
        self.assertEqual(("bestiary/", 40), (portals["bestiary"]["href"], portals["bestiary"]["count"]))
        self.assertEqual(1, len(catalog["report_groups"]))
        self.assertEqual(6, len(catalog["patch_notes_cards"]))

    def test_presentation_builders_and_history_comparison_helpers(self):
        class _Resolver:
            def resolve_property(self, code, param, minimum, maximum):
                return {"code": code, "param": param, "resolved_text": f"{minimum}-{maximum} {code}"}

        enriched = with_shared_set_bonuses(
            {"raw_row": {"set": "Arctic"}, "properties": []},
            {"Arctic": {"PCode2a": "str", "PMin2a": "2", "PMax2a": "4"}},
            _Resolver(),
        )
        self.assertEqual("shared-PCode2a", enriched["properties"][0]["code"])
        avail = availability_rows({"enabled": "1"}, {"enabled": "0"})
        self.assertEqual("No", avail[1]["old"])
        self.assertEqual("Yes", avail[1]["new"])

        with tempfile.TemporaryDirectory() as tmp:
            repo = _StubRepo(tables={"weapons": [{"code": "u01", "normcode": "b01", "ubercode": "u01"}], "armor": []}, strings={})
            exporter = ItemIconExporter(
                writer=None,
                game_data_dir=tmp,
                retail_data_dir=tmp,
                repository=repo,
                emit_assets=False,
            )
            self.assertEqual("uber", exporter._item_code_tier("u01"))

    def test_wiki_generator_emits_byte_identical_catalog_and_history_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk = Path(tmp, "bk")
            rt = Path(tmp, "rt")
            for root in (bk, rt):
                excel = root / "data" / "global" / "excel"
                strings = root / "data" / "local" / "lng" / "strings"
                excel.mkdir(parents=True, exist_ok=True)
                strings.mkdir(parents=True, exist_ok=True)
                (excel / "charstats.txt").write_text("class\nAmazon\n", encoding="utf-8")
                (excel / "weapons.txt").write_text("name\tcode\ttype\tlevel\nShort Sword\tssd\tswor\t1\n", encoding="utf-8")
                (excel / "itemtypes.txt").write_text("ItemType\tCode\nSword\tswor\n", encoding="utf-8")
                (strings / "item-names.json").write_text(
                    json.dumps([{"Key": "ssd", "enUS": "Short Sword", "koKR": "쇼트 소드"}], ensure_ascii=False),
                    encoding="utf-8",
                )

            out_dirs = {}
            for loc in ("enUS", "koKR"):
                out = Path(tmp, f"out_{loc}")
                WikiGenerator(
                    item_db_dir=None,
                    skill_tree_dir="",
                    output_dir=str(out),
                    game_data_dir=str(bk),
                    retail_data_dir=str(rt),
                    locale=loc,
                ).generate()
                out_dirs[loc] = out

            for rel in ("data/catalog.json", "data/history-summary.json"):
                self.assertEqual(
                    (out_dirs["enUS"] / rel).read_text(encoding="utf-8"),
                    (out_dirs["koKR"] / rel).read_text(encoding="utf-8"),
                    f"{rel} must be byte-identical across enUS and koKR",
                )
            from cli import generate_wiki
            multi_out = Path(tmp, "multi_wiki")
            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=str(multi_out),
                game_data_dir=str(bk),
                retail_data_dir=str(rt),
                locales=["enUS", "koKR"],
            )
            self.assertRegex((multi_out / WikiRoutes.home_output_path()).read_text(encoding="utf-8"), r'<h1 data-t="\d+">')
            self.assertRegex((multi_out / WikiRoutes.patch_notes_output_path()).read_text(encoding="utf-8"), r'<h1 data-t="\d+">')
            self.assertRegex((multi_out / WikiRoutes.reports_index_output_path()).read_text(encoding="utf-8"), r'<h1 data-t="\d+">')
            self.assertTrue((multi_out / "assets" / "locales" / "koKR.json").is_file())
            self.assertIn("koKR.json", os.listdir(multi_out / "assets" / "locales"))


if __name__ == "__main__":
    unittest.main()

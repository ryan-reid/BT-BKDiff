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

from d2lib.data.recipes import (
    RecipesTablesRecord,
    load_recipes_tables,
    resolve_recipes_strings,
)
from d2lib.data.references import (
    ReferencesTablesRecord,
    load_references_tables,
    resolve_references_strings,
)
from d2lib.domain.recipes import align_recipe_strings, normalize_recipes_report
from d2lib.domain.references import (
    CORE_RAW_TABLE_COVERAGE,
    align_reference_strings,
    normalize_references_report,
)
from d2lib.repository import strip_d2_formatting
from d2lib.services.recipes import CubeAnalyzerService, RecipePresentationBuilder
from d2lib.services.references import ReferenceAnalyzerService
from d2lib.services.resolver import PropertyResolverService
from d2lib.wiki.affix_functions import AFFIX_FUNCTIONS_SLUG, affix_function_groups
from d2lib.wiki.comparison import affix_card_contexts
from d2lib.wiki.generator import WikiGenerator


class _FakeMultiLocaleRepo:
    def __init__(
        self,
        tables: Dict[str, List[Dict[str, str]]],
        strings: Dict[str, str],
        canonical_strings: Dict[str, str],
        locale: str = "enUS",
    ) -> None:
        self.mpq_path = ""
        self._tables = tables
        self.locale = locale
        self.strings = {k.lower(): v for k, v in strings.items()}
        self.canonical_strings = {k.lower(): v for k, v in canonical_strings.items()}

    def get_excel_table(self, table_name: str) -> List[Dict[str, str]]:
        return [dict(row) for row in self._tables.get(table_name, [])]

    def get_string(self, key: str) -> str:
        if not key:
            return ""
        val = self.strings.get(key.lower(), "")
        if not val:
            val = self.canonical_strings.get(key.lower(), key)
        return strip_d2_formatting(val)

    def get_canonical_string(self, key: str) -> str:
        if not key:
            return ""
        return strip_d2_formatting(self.canonical_strings.get(key.lower(), key))

    def load_tsv(self, _file_path: str) -> List[Dict[str, str]]:
        return []


def _sample_tables() -> Dict[str, List[Dict[str, str]]]:
    return {
        "itemtypes": [
            {"ItemType": "Any Armor", "Code": "armo"},
            {"ItemType": "Body Armor", "Code": "tors", "Equiv1": "armo"},
            {"ItemType": "Helm", "Code": "helm", "Equiv1": "armo"},
            {"ItemType": "Ring", "Code": "ring"},
            {"ItemType": "Rune", "Code": "rune"},
            {"ItemType": "Gem", "Code": "gem"},
            {"ItemType": "Jewel", "Code": "jewl"},
        ],
        "armor": [
            {"name": "Breast Plate", "namestr": "brs", "code": "brs", "type": "tors", "level": "18"},
            {"name": "Cap", "namestr": "cap", "code": "cap", "type": "helm", "level": "1"},
        ],
        "weapons": [],
        "misc": [
            {"name": "Ring", "namestr": "rin", "code": "rin", "type": "ring", "level": "1"},
            {"name": "Tal Rune", "namestr": "r07", "code": "r07", "type": "rune", "level": "17"},
            {"name": "Perfect Ruby", "namestr": "gpr", "code": "gpr", "type": "gem", "level": "18"},
            {"name": "Jewel", "namestr": "jew", "code": "jew", "type": "jewl", "level": "1"},
        ],
        "properties": [
            {"code": "str", "*done": "1", "stat1": "strength", "func1": "1"},
            {"code": "pierce-cold", "*done": "1", "stat1": "passive_cold_pierce", "func1": "1"},
        ],
        "itemstatcost": [
            {"Stat": "strength", "descstrpos": "ModStr1a", "descfunc": "1"},
            {"Stat": "passive_cold_pierce", "descstrpos": "ModColdPierce", "descfunc": "19", "descpriority": "80"},
        ],
        "cubemain": [
            {
                "description": "Blood Body Armor",
                "enabled": "1",
                "input 1": "tors,mag",
                "input 2": "r07",
                "input 3": "gpr",
                "input 4": "jew",
                "output": "usetype,crf",
                "mod 1": "str",
                "mod 1 min": "5",
                "mod 1 max": "10",
            },
            {
                "description": "Disabled Dummy",
                "enabled": "",
                "input 1": "rin",
                "output": "rin",
            },
        ],
        "magicprefix": [
            {
                "Name": "Strong",
                "spawnable": "1",
                "level": "5",
                "itype1": "ring",
                "frequency": "1",
                "rare": "1",
                "mod1code": "str",
                "mod1min": "3",
                "mod1max": "5",
            }
        ],
        "magicsuffix": [
            {
                "Name": "of the Bear",
                "spawnable": "1",
                "level": "10",
                "itype1": "helm",
                "etype1": "ring",
                "frequency": "1",
                "rare": "0",
                "mod1code": "str",
                "mod1min": "6",
                "mod1max": "9",
            }
        ],
        "automagic": [
            {
                "Name": "AutoMight",
                "spawnable": "1",
                "level": "4",
                "itype1": "tors",
                "frequency": "1",
                "rare": "1",
                "mod1code": "str",
                "mod1min": "1",
                "mod1max": "2",
            }
        ],
        "charstats": [{"class": "Amazon"}],
        "shrines": [
            {"Name": "Gem Shrine", "Code": "18", "StringName": "ShrGem", "StringPhrase": "ShrGemMsg", "LevelMin": "1"}
        ],
    }


def _sample_locales():
    en = {
        "brs": "Breast Plate",
        "cap": "Cap",
        "rin": "Ring",
        "r07": "Tal Rune",
        "gpr": "Perfect Ruby",
        "jew": "Jewel",
        "torso": "Body Armor",
        "tors": "Body Armor",
        "helm": "Helm",
        "ring": "Ring",
        "ModStr1a": "to Strength",
        "ModColdPierce": "-%d%% to Enemy Cold Resistance",
        "Strong": "Strong",
        "of the Bear": "of the Bear",
        "AutoMight": "AutoMight",
        "ShrGem": "Gem Shrine",
        "ShrGemMsg": "May your gems shine",
    }
    ko = {
        "brs": "브레스트 플레이트",
        "cap": "캡",
        "rin": "반지",
        "r07": "탈 룬",
        "gpr": "최상급 루비",
        "jew": "주얼",
        "tors": "갑옷",
        "helm": "투구",
        "ring": "반지",
        "ModStr1a": "힘",
        "ModColdPierce": "적의 냉기 저항력 -%d%%",
        "Strong": "강력한",
        "of the Bear": "곰의",
        "AutoMight": "자동 힘",
        "ShrGem": "보석 성소",
        "ShrGemMsg": "보석이 빛나기를",
    }
    return en, ko


class TestRecipesReferencesSlice(unittest.TestCase):
    def test_backend_records_are_frozen_and_filter_disabled_rows(self):
        tables = _sample_tables()
        en, ko = _sample_locales()
        repo = _FakeMultiLocaleRepo(tables, ko, en, locale="koKR")

        rec_tables = load_recipes_tables(repo)
        self.assertIsInstance(rec_tables, RecipesTablesRecord)
        self.assertEqual(1, len(rec_tables.enabled_recipes))
        self.assertEqual("Blood Body Armor", rec_tables.enabled_recipes[0].as_dict()["description"])

        ref_tables = load_references_tables(repo, available_tables=["magicprefix", "shrines", "cubemain"])
        self.assertIsInstance(ref_tables, ReferencesTablesRecord)
        self.assertEqual(("cubemain", "magicprefix", "shrines"), ref_tables.available_tables)
        self.assertEqual(1, len(ref_tables.rows_for("magicprefix")))

        resolved_rec = resolve_recipes_strings(
            repo,
            [],
            aligned_strings={"rec:abc": "탈 룬"},
            fallbacks={"rec:abc": "Tal Rune"},
        )
        self.assertEqual("탈 룬", resolved_rec["rec:abc"])

        resolved_ref = resolve_references_strings(
            repo,
            [],
            aligned_strings={"ref:123": "강력한"},
            fallbacks={"ref:123": "Strong"},
        )
        self.assertEqual("강력한", resolved_ref["ref:123"])

    def test_business_recipes_byte_identical_across_locales(self):
        tables = _sample_tables()
        en, ko = _sample_locales()
        canon_repo = _FakeMultiLocaleRepo(tables, en, en, locale="enUS")
        ko_repo = _FakeMultiLocaleRepo(tables, ko, en, locale="koKR")

        def _run(repo):
            svc = CubeAnalyzerService(repo, repo)
            groups = svc.analyze_all_recipes()
            raw = svc.analyze_raw_recipes(include_removed=False)
            pages = RecipePresentationBuilder(svc, raw, groups).build()
            return svc, groups, pages

        _, canon_groups, canon_pages = _run(canon_repo)
        _, ko_groups, ko_pages = _run(ko_repo)

        canon_report = normalize_recipes_report(canon_pages, canon_groups, tables=load_recipes_tables(canon_repo))
        ko_from_canon = normalize_recipes_report(canon_pages, canon_groups, tables=load_recipes_tables(ko_repo))

        canon_json = json.dumps(canon_report.to_dict(), sort_keys=True)
        ko_json = json.dumps(ko_from_canon.to_dict(), sort_keys=True)
        self.assertEqual(canon_json, ko_json)
        self.assertNotIn('"search_text"', canon_json)
        self.assertNotIn('"raw_row"', canon_json)
        self.assertEqual(1, canon_report.summary["raw_rows"])

        aligned_ko = align_recipe_strings(canon_pages, ko_pages, canon_groups, ko_groups)
        self.assertTrue(any("탈 룬" in val for val in aligned_ko.values()))

    def test_business_references_byte_identical_and_core_coverage(self):
        self.assertIn("cubemain", CORE_RAW_TABLE_COVERAGE)
        self.assertEqual("Cube Recipes", CORE_RAW_TABLE_COVERAGE["cubemain"])

        tables = _sample_tables()
        en, ko = _sample_locales()
        canon_repo = _FakeMultiLocaleRepo(tables, en, en, locale="enUS")
        ko_repo = _FakeMultiLocaleRepo(tables, ko, en, locale="koKR")

        def _collect(repo):
            res = PropertyResolverService(repo)
            svc = ReferenceAnalyzerService(repo, res)
            table_names = sorted(tables.keys())
            pages = svc.build_pages(table_names, baseline=svc)
            cov = svc.build_coverage(pages, table_names, CORE_RAW_TABLE_COVERAGE)
            aff = next(p for p in pages if p["slug"] == "affixes")
            fg = affix_function_groups(svc)
            pages.insert(pages.index(aff) + 1, {
                "slug": AFFIX_FUNCTIONS_SLUG,
                "title": "Affixes by Function",
                "description": "Browse spawnable prefixes and suffixes by effect, sorted by roll range.",
                "sections": fg,
                "row_count": sum(len(g["rows"]) for g in fg),
                "source_tables": aff["source_tables"],
            })
            cards = {
                p["slug"]: {
                    "source_tables": p["source_tables"],
                    "sections": [
                        {
                            "table": s["table"],
                            "title": s["title"],
                            "item_types": {
                                c: lbl
                                for r in s["comparison_rows"]
                                for roll in r["old"] + r["new"]
                                for c, lbl in roll["item_types"].items()
                            },
                            "cards": [
                                {"family": s["table"], **card}
                                for r in s["comparison_rows"]
                                for card in affix_card_contexts(r)
                            ],
                        }
                        for s in p["sections"]
                        if "comparison_rows" in s
                    ],
                }
                for p in pages
                if p["slug"] in ("affixes", "automagic")
            }
            return pages, cov, cards

        canon_pages, canon_cov, canon_cards = _collect(canon_repo)
        ko_pages, ko_cov, ko_cards = _collect(ko_repo)

        report = normalize_references_report(
            canon_pages,
            canon_cov,
            canon_affix_cards_by_slug=canon_cards,
            tables=load_references_tables(canon_repo, available_tables=tables.keys()),
        )
        serialized = json.dumps(report.to_dict(), sort_keys=True)
        self.assertNotIn("search_text", serialized)
        self.assertEqual(report.coverage["total_tables"], len(tables))
        self.assertEqual(2, report.summary["affix_card_count"])
        self.assertEqual(1, report.summary["automagic_card_count"])

        aligned_ko = align_reference_strings(
            canon_pages,
            ko_pages,
            ko_cov,
            canon_affix_cards_by_slug=canon_cards,
            loc_affix_cards_by_slug=ko_cards,
        )
        self.assertTrue(any("강력한" in val for val in aligned_ko.values()))
        self.assertTrue(any("곰의" in val for val in aligned_ko.values()))

    def test_wiki_generator_emits_byte_identical_json_and_locale_packs(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk_dir = os.path.join(tmp, "bk")
            rt_dir = os.path.join(tmp, "rt")
            tables = _sample_tables()
            en, ko = _sample_locales()
            str_entries = [
                {"Key": k, "enUS": en[k], "koKR": ko.get(k, en[k])}
                for k in en
            ]
            for root in (bk_dir, rt_dir):
                excel_dir = os.path.join(root, "data", "global", "excel")
                strings_dir = os.path.join(root, "data", "local", "lng", "strings")
                os.makedirs(excel_dir, exist_ok=True)
                os.makedirs(strings_dir, exist_ok=True)
                for tbl, rows in tables.items():
                    headers = list(rows[0].keys()) if rows else ["name", "code"]
                    lines = ["\t".join(headers)] + [
                        "\t".join(str(r.get(h, "")) for h in headers) for r in rows
                    ]
                    Path(excel_dir, f"{tbl}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
                Path(strings_dir, "item-names.json").write_text(
                    json.dumps(str_entries, ensure_ascii=False), encoding="utf-8"
                )

            outputs = {}
            for loc in ("enUS", "koKR"):
                out_dir = os.path.join(tmp, f"out_{loc}")
                WikiGenerator(
                    item_db_dir=None,
                    skill_tree_dir="",
                    output_dir=out_dir,
                    game_data_dir=bk_dir,
                    retail_data_dir=rt_dir,
                    locale=loc,
                ).generate()
                outputs[loc] = out_dir

            for rel in ("data/recipes.json", "data/references.json"):
                self.assertEqual(
                    Path(outputs["enUS"], rel).read_text(encoding="utf-8"),
                    Path(outputs["koKR"], rel).read_text(encoding="utf-8"),
                    f"{rel} must be byte-identical across enUS and koKR",
                )

            for loc in ("enUS", "koKR"):
                self.assertTrue(Path(outputs[loc], "assets", "locales", "recipes", f"{loc}.json").is_file())
                self.assertTrue(Path(outputs[loc], "assets", "locales", "references", f"{loc}.json").is_file())

            ko_rec_strings = json.loads(
                Path(outputs["koKR"], "assets", "locales", "recipes", "koKR.json").read_text(encoding="utf-8")
            )
            ko_ref_strings = json.loads(
                Path(outputs["koKR"], "assets", "locales", "references", "koKR.json").read_text(encoding="utf-8")
            )
            self.assertTrue(any("탈 룬" in v for v in ko_rec_strings.values()))
            self.assertTrue(any("강력한" in v for v in ko_ref_strings.values()))

            en_affixes = Path(outputs["enUS"], "references", "affixes", "index.html").read_text(encoding="utf-8")
            self.assertIn('data-affix-view="function" data-affix-default-entry', en_affixes)
            self.assertIn('assets/references.js', en_affixes)
            en_recipes = Path(outputs["enUS"], "recipes", "crafting", "index.html").read_text(encoding="utf-8")
            self.assertIn('id="recipes-root"', en_recipes)
            self.assertIn('assets/recipes.js', en_recipes)


if __name__ == "__main__":
    unittest.main()

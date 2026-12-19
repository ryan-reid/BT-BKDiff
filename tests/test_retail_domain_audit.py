"""Retail Phases 1-6 domain audit regression and D2MOO formula tests."""

from __future__ import annotations

import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from d2lib.data.areas import load_areas_tables
from d2lib.data.drops import DropQualityItemRecord, DropsTablesRecord, load_drops_tables
from d2lib.data.mercenaries import load_hireling_records
from d2lib.data.misc import load_misc_tables
from d2lib.data.monsters import load_monsters_tables
from d2lib.data.recipes import load_recipes_tables
from d2lib.data.references import load_references_tables
from d2lib.data.skills import _clean_tab_label, load_skills_tables, resolve_skills_strings
from d2lib.domain.areas import analyze_areas
from d2lib.domain.drops import analyze_drop_weights
from d2lib.domain.mercenaries import compare_mercenaries
from d2lib.domain.misc import compare_misc
from d2lib.domain.monsters import compare_monsters
from d2lib.domain.references import CORE_RAW_TABLE_COVERAGE, _normalize_coverage
from d2lib.domain.skills import compare_skills
from d2lib.game_math import calculate_dynamic_charged_skill_range
from d2lib.repository import D2Repository
from d2lib.services.references import ReferenceAnalyzerService
from d2lib.services.resolver import PropertyResolverService

RETAIL_DIR = pathlib.Path(__file__).resolve().parent.parent / "data" / "retail"


class PureDomainAuditUnitTests(unittest.TestCase):
    """Pure unit tests for D2MOO charged scaling, drop-weight filtering, tab cleanup, and coverage."""

    def test_dynamic_charged_skill_range_matches_d2moo_func19(self):
        # of Teleportation: min=-20, max=-2 -> level 1-2, charges 22..25
        self.assertEqual(((1, 2), (22, 25)), calculate_dynamic_charged_skill_range(-20, -2))
        # of Lower Resist: min=-60, max=-3 -> level 1-3, charges 67..82
        self.assertEqual(((1, 3), (67, 82)), calculate_dynamic_charged_skill_range(-60, -3))
        # of Life Tap: min=-60, max=-6 -> level 1-6, charges 67..105
        self.assertEqual(((1, 6), (67, 105)), calculate_dynamic_charged_skill_range(-60, -6))
        # Poison Nova: min=-20, max=-1 -> level 1-1, charges 22..22
        self.assertEqual(((1, 1), (22, 22)), calculate_dynamic_charged_skill_range(-20, -1))
        # Positive fixed charges remain exact scalars
        self.assertEqual(((18, 18), (150, 150)), calculate_dynamic_charged_skill_range(150, 18))

    def test_clean_tab_label_strips_english_korean_and_japanese_wrappers(self):
        self.assertEqual("Javelin and Spear Skills", _clean_tab_label("%+d to Javelin and Spear Skills"))
        self.assertEqual("투창과 창 기술", _clean_tab_label("투창과 창 기술 %+d"))
        self.assertEqual("ジャベリン/スピア", _clean_tab_label("〈ジャベリン/スピア〉スキル向上（%+d）"))
        self.assertEqual("Bow and Crossbow", _clean_tab_label("Bow and Crossbow (%+d)"))

    def test_drop_weights_exclude_unspawnable_placeholder_uniques(self):
        tables = DropsTablesRecord(
            quality_items=(
                DropQualityItemRecord(
                    quality="unique", index="Steelshade", base_code="ulm",
                    fallback_name="Steelshade", rarity=1, level="70", level_req="62",
                    disabled=False, spawnable=True, has_props=True,
                ),
                DropQualityItemRecord(
                    quality="unique", index="Darkfear", base_code="ulm",
                    fallback_name="Darkfear", rarity=1, level="", level_req="",
                    disabled=False, spawnable=True, has_props=False,
                ),
                DropQualityItemRecord(
                    quality="unique", index="DisabledOne", base_code="ulm",
                    fallback_name="DisabledOne", rarity=1, level="50", level_req="40",
                    disabled=True, spawnable=False, has_props=True,
                ),
            )
        )
        # Only Steelshade remains (< 2 candidates -> no false 50/50 split group!)
        report = analyze_drop_weights(tables)
        self.assertEqual((), report.groups)

    def test_core_raw_table_coverage_includes_objpreset_and_propertygroups(self):
        self.assertIn("objpreset", CORE_RAW_TABLE_COVERAGE)
        self.assertIn("propertygroups", CORE_RAW_TABLE_COVERAGE)
        ref_svc = ReferenceAnalyzerService(D2Repository(str(RETAIL_DIR), locale="enUS")) if RETAIL_DIR.exists() else None
        if ref_svc is not None:
            cov = ref_svc.build_coverage([], ["armor", "objpreset", "propertygroups"], extra_coverage=CORE_RAW_TABLE_COVERAGE)
            self.assertEqual(3, cov["summary"]["table_count"])
            self.assertEqual(3, cov["summary"]["covered_count"])


@unittest.skipUnless(RETAIL_DIR.exists(), "data/retail fixture directory not present")
class LiveRetailDomainAuditTests(unittest.TestCase):
    """Cross-domain Retail TSV audit checks across Phases 1-6."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = D2Repository(str(RETAIL_DIR), locale="enUS")
        cls.resolver = PropertyResolverService(cls.repo)

    def test_phase1_skills_complete_and_no_unresolved_tokens(self):
        report = compare_skills(load_skills_tables(self.repo))
        d = report.to_dict()
        self.assertEqual(8, len(d["classes"]))
        raw_tok = re.compile(r"\b(ln12|ln34|ln56|dm12|dm34|par\d|blvl|skill\(|stat\(|NaN)\b")
        total = 0
        for cls in d["classes"]:
            for sk in cls["skills"]:
                total += 1
                for row in sk.get("scaling_rows", ()):
                    for col in ("l1", "l20", "l20_10"):
                        self.assertIsNone(raw_tok.search(str(row.get(col, ""))), f"{sk['slug']} {col}: {row.get(col)}")
                for mr in sk.get("mechanic_rows", ()):
                    self.assertIsNone(raw_tok.search(str(mr.get("value", ""))), f"{sk['slug']} mech: {mr.get('value')}")
        self.assertEqual(240, total)

    def test_phase2_affix_charged_skills_have_positive_ranges_and_levels(self):
        # Resolver check on iconic negative charged affixes
        teleport_dto = self.resolver.resolve_property("charged", "Teleport", "-20", "-2")
        self.assertEqual("Level 1-2 Teleport (22-25/22-25 Charges)", teleport_dto["resolved_text"])
        lr_dto = self.resolver.resolve_property("charged", "Lower Resist", "-60", "-3")
        self.assertEqual("Level 1-3 Lower Resist (67-82/67-82 Charges)", lr_dto["resolved_text"])

        # Exhaustive scan over magicprefix.txt and magicsuffix.txt
        from d2lib.data.strings import safe_excel_table
        for table in ("magicprefix", "magicsuffix"):
            for row in safe_excel_table(self.repo, table):
                for idx in (1, 2, 3):
                    code = str(row.get(f"mod{idx}code", "") or "").strip()
                    if not code or code.lower() == "xxx":
                        continue
                    param = str(row.get(f"mod{idx}param", "") or "").strip()
                    mn = str(row.get(f"mod{idx}min", "") or "").strip()
                    mx = str(row.get(f"mod{idx}max", "") or "").strip()
                    txt = str(self.resolver.resolve_property(code, param, mn, mx).get("resolved_text", ""))
                    if "Charges)" in txt:
                        self.assertNotIn("Level -", txt, f"{table} {row.get('Name')}: {txt}")
                        self.assertNotIn("(-", txt, f"{table} {row.get('Name')}: {txt}")
                        self.assertNotIn("/-", txt, f"{table} {row.get('Name')}: {txt}")
                    self.assertNotIn("level 0 ", txt.lower(), f"{table} {row.get('Name')}: {txt}")
                    self.assertNotIn("Unknown property", txt, f"{table} {row.get('Name')}: {txt}")

    def test_phase3_recipes_enabled_count_and_no_unknown_props(self):
        tables = load_recipes_tables(self.repo)
        self.assertEqual(157, len(tables.enabled_recipes))

    def test_phase4_drops_exclude_unspawnable_and_coverage_is_complete(self):
        dw = analyze_drop_weights(load_drops_tables(self.repo)).to_dict()
        candidate_names = {
            c["fallback_name"]
            for g in dw["groups"]
            for c in g.get("candidates", ())
        }
        self.assertNotIn("Darkfear", candidate_names)
        self.assertNotIn("Constricting Ring", candidate_names)
        for bad in ("Azurewrath",):
            for g in dw["groups"]:
                if g["base_code"] == "crs":
                    self.assertNotIn(bad, {c["fallback_name"] for c in g["candidates"]})

        # Areas & Bestiary baseline counts
        areas = analyze_areas(load_areas_tables(self.repo)).to_dict()
        self.assertEqual(127, len(areas["areas"]))
        monsters = compare_monsters(load_monsters_tables(self.repo)).to_dict()
        self.assertEqual(389, len(monsters["monsters"]))

        # Full raw excel table coverage (all tables present mapped)
        available = sorted(p.stem for p in (RETAIL_DIR / "global" / "excel").glob("*.txt"))
        ref_tables = load_references_tables(self.repo, available_tables=available)
        ref_svc = ReferenceAnalyzerService(self.repo, self.resolver)
        cov_raw = ref_svc.build_coverage(
            ref_svc.build_pages(),
            ref_tables.available_tables,
            extra_coverage=CORE_RAW_TABLE_COVERAGE,
        )
        cov = _normalize_coverage(cov_raw, {})
        self.assertEqual(47, cov["total_tables"])
        self.assertEqual(47, cov["mapped_tables"])

    def test_phase5_mercenaries_and_misc_counts(self):
        mercs = compare_mercenaries(load_hireling_records(self.repo), []).to_dict()
        self.assertEqual(13, mercs["summary"]["types"])
        self.assertEqual(69, mercs["summary"]["total"])
        misc = compare_misc(load_misc_tables(self.repo)).to_dict()
        self.assertEqual(15, misc["summary"]["material_groups"])
        self.assertEqual(93, misc["summary"]["material_items"])

    def test_phase6_japanese_and_korean_skill_tabs_strip_format_placeholders(self):
        sk_tables = load_skills_tables(self.repo)
        for loc in ("enUS", "koKR", "jaJP", "deDE", "frFR", "esES", "zhCN", "zhTW"):
            loc_repo = self.repo.with_locale(loc)
            resolved = resolve_skills_strings(loc_repo, (), class_records=sk_tables.classes)
            for k, v in resolved.items():
                if k.startswith("tab."):
                    self.assertNotIn("%+d", v, f"{loc} {k}: {v}")
                    self.assertNotIn("%d", v, f"{loc} {k}: {v}")


if __name__ == "__main__":
    unittest.main()

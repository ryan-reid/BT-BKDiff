"""Strict gate tests for the single-pass wiki analysis pipeline."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cli import generate_wiki
from cli.smoke_test_wiki import verify_wiki_output
from d2lib.wiki.analysis import AnalysisCounters

ANALYSIS_STAT_KEYS = tuple(AnalysisCounters().as_dict())


class TestSingleAnalysisPipeline(unittest.TestCase):
    def test_multi_locale_build_repeats_zero_analysis_and_translates_all_families(self):
        from test_publish_instrumentation import _seed_multi_entity_dataset

        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            bt = os.path.join(tmp, "bt_data")
            out_single = os.path.join(tmp, "out_single")
            out_multi = os.path.join(tmp, "out_multi")

            _seed_multi_entity_dataset(bk, variant="bk")
            _seed_multi_entity_dataset(rt, variant="rt")
            _seed_multi_entity_dataset(bt, variant="bt")

            generate_wiki.reset_build_stats()
            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=out_single,
                game_data_dir=bk,
                retail_data_dir=rt,
                bt_data_dir=bt,
                locales=["enUS"],
            )
            single_stats = generate_wiki.get_build_stats()

            generate_wiki.reset_build_stats()
            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=out_multi,
                game_data_dir=bk,
                retail_data_dir=rt,
                bt_data_dir=bt,
                locales=["enUS", "koKR", "deDE", "jaJP"],
                locale_workers=3,
            )
            multi_stats = generate_wiki.get_build_stats()

            # Every analysis counter and primary_html_renders must be strictly identical
            # between a 1-locale build and a 4-locale Retail+BT build.
            for key in ANALYSIS_STAT_KEYS + ("primary_html_renders",):
                self.assertEqual(
                    single_stats[key],
                    multi_stats[key],
                    f"Counter {key!r} differed between 1-locale and 4-locale builds",
                )

            self.assertEqual(1, multi_stats["analysis_runs"])
            self.assertEqual(1, multi_stats["history_collect_calls"])
            self.assertEqual(1, multi_stats["revision_analysis_calls"])
            self.assertEqual(2, multi_stats["primary_html_renders"])
            self.assertEqual(0, multi_stats["html_alignment_calls"])
            self.assertEqual(0, multi_stats["revision_html_alignment_calls"])
            self.assertGreater(multi_stats["slot_alignment_calls"], 0)
            # 3 secondary locales * 2 baselines (Retail + BT)
            self.assertEqual(6, multi_stats["route_render_calls"])

            summary = verify_wiki_output(out_multi, require_bt=True)
            self.assertTrue(summary["has_bt"])

            ko_pack = json.loads(Path(out_multi, "assets", "locales", "koKR.json").read_text(encoding="utf-8"))
            de_pack = json.loads(Path(out_multi, "assets", "locales", "deDE.json").read_text(encoding="utf-8"))
            ko_values = "\n".join(ko_pack["s"].values())
            de_values = "\n".join(de_pack["s"].values())

            # Real localized strings must be present in sparse packs across page families.
            for expected_ko in (
                "테스트 고유",
                "수수께끼",
                "전승",
                "산더의 어리석음",
                "시곤의 완벽한 철갑",
                "선더 마울",
                "견고한",
                "마법 화살",
                "안다리엘",
                "두리엘",
            ):
                self.assertIn(expected_ko, ko_values)
            self.assertTrue(ko_pack["ui"].get("status.modified"))
            self.assertNotEqual(ko_pack["ui"].get("status.modified"), de_pack["ui"].get("status.modified"))
            self.assertIn("아이템", ko_values)
            self.assertIn("Gegenstände", de_values)


if __name__ == "__main__":
    unittest.main()

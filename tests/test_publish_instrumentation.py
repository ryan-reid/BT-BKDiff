"""Tests for publish-pipeline instrumentation (wiki pipeline 5/6)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cli import generate_wiki


class TestPublishInstrumentation(unittest.TestCase):
    def test_build_stats_track_route_render_and_dom_alignment(self):
        from test_multilocale_wiki_build import _seed_frozen_dataset

        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            _seed_frozen_dataset(bk, variant="bk")
            _seed_frozen_dataset(rt, variant="rt")

            generate_wiki.reset_build_stats()
            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=os.path.join(tmp, "out"),
                game_data_dir=bk,
                retail_data_dir=rt,
                locales=["enUS", "koKR", "deDE"],
                locale_workers=1,
            )

        stats = generate_wiki.get_build_stats()
        # Two secondary locales still collect slot values (not route HTML), and
        # all pages now use slot alignment with zero HTML DOM alignment.
        self.assertEqual(2, stats["route_render_calls"])
        self.assertEqual(0, stats["html_alignment_calls"])
        self.assertGreater(stats["slot_alignment_calls"], 0)


if __name__ == "__main__":
    unittest.main()

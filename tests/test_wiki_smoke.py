"""End-to-end wiki smoke and revision-slot parity tests (wiki pipeline 6/6)."""

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cli import generate_wiki
from cli.smoke_test_wiki import verify_wiki_output
from d2lib.repository import D2Repository
from d2lib.wiki.history import HistoryCollector
from d2lib.wiki.history_comparison import write_history_comparisons
from d2lib.wiki.locale_packs import LocalePackBuilder, PACK_SCHEMA_VERSION
from d2lib.wiki.publication import WikiSiteRecordingWriter, empty_wiki_site


def _write_table_tsv(directory: Path, name: str, rows: list[dict]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    fields = sorted({k for row in rows for k in row}) or ["name", "empty"]
    with (directory / f"{name}.txt").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


class TestWikiSmokeAndParity(unittest.TestCase):
    def test_multilocale_retail_and_bt_smoke_verification_and_zero_dom_alignment(self):
        from test_publish_instrumentation import _seed_multi_entity_dataset

        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            bt = os.path.join(tmp, "bt_data")
            out = os.path.join(tmp, "out")
            _seed_multi_entity_dataset(bk, variant="bk")
            _seed_multi_entity_dataset(rt, variant="rt")
            _seed_multi_entity_dataset(bt, variant="bt")

            generate_wiki.reset_build_stats()
            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=out,
                game_data_dir=bk,
                retail_data_dir=rt,
                bt_data_dir=bt,
                locales=["enUS", "koKR", "deDE"],
                locale_workers=2,
            )

            stats = generate_wiki.get_build_stats()
            self.assertEqual(1, stats["analysis_runs"])
            self.assertEqual(1, stats["history_collect_calls"])
            self.assertEqual(1, stats["revision_analysis_calls"])
            self.assertEqual(2, stats["primary_html_renders"])
            self.assertEqual(4, stats["route_render_calls"])
            self.assertEqual(0, stats["html_alignment_calls"])
            self.assertGreater(stats["slot_alignment_calls"], 0)
            self.assertEqual(0, stats["revision_html_alignment_calls"])

            summary = verify_wiki_output(out, require_bt=True)
            self.assertTrue(summary["has_bt"])
            self.assertEqual(PACK_SCHEMA_VERSION, summary["manifest"]["schema"])
            self.assertGreaterEqual(summary["retail_pages"], 14)
            self.assertGreaterEqual(summary["bt_pages"], 14)

            # Corrupting pack version or injecting an unresolved slot marker must fail smoke checks.
            ko_pack_path = Path(out) / "assets" / "locales" / "koKR.json"
            original_ko = ko_pack_path.read_text(encoding="utf-8")
            bad_ko = json.loads(original_ko)
            bad_ko["version"] = "000000000000"
            ko_pack_path.write_text(json.dumps(bad_ko), encoding="utf-8")
            with self.assertRaises(AssertionError):
                verify_wiki_output(out, require_bt=True)
            ko_pack_path.write_text(original_ko, encoding="utf-8")

            index_path = Path(out) / "index.html"
            original_index = index_path.read_text(encoding="utf-8")
            index_path.write_text(original_index + "\ue000wiki-locale-0\ue001", encoding="utf-8")
            with self.assertRaises(AssertionError):
                verify_wiki_output(out, require_bt=True)

    def test_revision_history_fragments_align_via_slots_with_zero_dom_alignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            excel = root / "game" / "data" / "global" / "excel"
            strings_dir = root / "game" / "data" / "local" / "lng" / "strings"
            cache = Path(tmp) / "cache"
            root.mkdir()
            strings_dir.mkdir(parents=True)
            (strings_dir / "item-names.json").write_text(
                json.dumps([
                    {"Key": "UniqueAxe", "enUS": "Axe of Testing", "koKR": "시험의 도끼"},
                    {"Key": "ModStr1", "enUS": "%+d to Strength", "koKR": "힘 +%d"},
                ]),
                encoding="utf-8",
            )

            def git(*args):
                return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE).decode().strip()

            git("init", "-b", "main")
            git("config", "user.name", "Smoke test")
            git("config", "user.email", "smoke@example.test")
            git("config", "commit.gpgsign", "false")
            git("config", "core.hooksPath", str(Path(tmp) / "no-hooks"))

            tables = {
                "weapons": [{"code": "axe", "name": "Hand Axe", "type": "axe", "mindam": "3", "maxdam": "6", "reqstr": "20"}],
                "armor": [],
                "misc": [],
                "itemtypes": [{"Code": "axe", "Equiv1": "weap"}, {"Code": "weap"}],
                "uniqueitems": [{"index": "UniqueAxe", "code": "axe", "spawnable": "1", "prop1": "str", "min1": "5", "max1": "5"}],
                "setitems": [],
                "sets": [],
                "runes": [],
                "gems": [],
                "properties": [{"code": "str", "stat1": "strength", "func1": "1"}],
                "itemstatcost": [{"Stat": "strength", "descstrpos": "ModStr1"}],
                "automagic": [],
                "qualityitems": [],
                "skills": [],
            }
            for name, rows in tables.items():
                _write_table_tsv(excel, name, rows)
            git("add", "-A")
            git("commit", "-m", "Initial release", "--quiet")

            tables["uniqueitems"][0].update(min1="12", max1="12")
            _write_table_tsv(excel, "uniqueitems", tables["uniqueitems"])
            git("add", "-A")
            git("commit", "-m", "Buff strength", "--quiet")

            collector = HistoryCollector(root / "game", cache)
            artifact = collector.collect()

            def build_revisions(locale, mode):
                repo = D2Repository(str(root / "game"), locale=locale)
                site = empty_wiki_site("Retail", "BKDiablo", locale=locale)
                writer = WikiSiteRecordingWriter(site)
                items = {
                    "unique": [{
                        "id": "UniqueAxe",
                        "display_name": repo.get_string("UniqueAxe"),
                        "raw_row": tables["uniqueitems"][0],
                        "history": artifact["items"]["unique:UniqueAxe"],
                    }],
                    "set": [],
                    "runeword": [],
                }
                write_history_comparisons(collector, artifact, repo, items, [], [], writer, "Retail", revision_slots=mode)
                return {
                    df["relative_path"].rsplit("/", 1)[-1]: df["content"]
                    for df in site["data_files"]
                }

            builder = LocalePackBuilder("enUS", ["enUS", "koKR"])
            builder.set_primary_revisions(build_revisions("enUS", "primary"))
            slot_calls, html_calls = builder.align_locale_revisions("koKR", build_revisions("koKR", "secondary"))
            self.assertGreater(slot_calls, 0)
            self.assertEqual(0, html_calls)

            packed = builder.finalize()
            ko_strings = json.loads(packed["locale_packs"]["koKR.json"])["s"]
            rev_json = next(iter(packed["revisions"].values()))
            rev_payload = json.loads(rev_json)
            self.assertEqual("시험의 도끼", ko_strings[str(rev_payload["title_tid"])])
            for rev in rev_payload["revisions"]:
                self.assertNotIn("slots", rev)
                self.assertNotIn("\ue000wiki-locale-", rev["html"])
                self.assertIn("data-th=", rev["html"])


if __name__ == "__main__":
    unittest.main()

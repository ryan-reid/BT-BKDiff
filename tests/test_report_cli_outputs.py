import os
import json
import sys
import tempfile
import unittest


SCRIPT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from cli import compare_all_excel, compare_item_db, compare_override_files


def run_cli(main_func, args):
    old_argv = sys.argv[:]
    try:
        sys.argv = [main_func.__module__] + args
        main_func()
    finally:
        sys.argv = old_argv


def markdown_files_under(root):
    found = []
    for current_root, _, files in os.walk(root):
        for filename in files:
            if filename.lower().endswith(".md"):
                found.append(os.path.relpath(os.path.join(current_root, filename), root))
    return found


class TestReportCliOutputs(unittest.TestCase):
    def test_excel_comparison_exports_json_and_html_without_markdown(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            old_dir = os.path.join(temp_dir, "old")
            new_dir = os.path.join(temp_dir, "new")
            out_dir = os.path.join(temp_dir, "report")
            os.makedirs(old_dir)
            os.makedirs(new_dir)
            os.makedirs(out_dir)

            with open(os.path.join(out_dir, "SUMMARY.md"), "w", encoding="utf-8") as f:
                f.write("stale markdown")
            with open(os.path.join(old_dir, "gems.txt"), "w", encoding="utf-8") as f:
                f.write("name\tweaponMod1Code\nBer Rune\tdmg-undead\n")
            with open(os.path.join(new_dir, "gems.txt"), "w", encoding="utf-8") as f:
                f.write("name\tweaponMod1Code\nBer Rune\tdmg-norm\n")

            run_cli(
                compare_all_excel.main,
                ["--new-dir", new_dir, "--old-dir", old_dir, "--out", out_dir],
            )

            self.assertTrue(os.path.exists(os.path.join(out_dir, "gems.html")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "gems.json")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "summary.json")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "index.html")))
            self.assertEqual([], markdown_files_under(out_dir))

            with open(os.path.join(out_dir, "summary.json"), "r", encoding="utf-8") as f:
                summary = json.load(f)
            self.assertEqual("gems.html", summary["files"][0]["report_name"])

    def test_item_comparison_exports_json_and_html_without_markdown(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            old_db = os.path.join(temp_dir, "old_db")
            new_db = os.path.join(temp_dir, "new_db")
            out_dir = os.path.join(temp_dir, "report")
            os.makedirs(os.path.join(old_db, "uniques"))
            os.makedirs(os.path.join(new_db, "uniques"))
            os.makedirs(os.path.join(out_dir, "nested"))

            with open(os.path.join(out_dir, "SUMMARY.md"), "w", encoding="utf-8") as f:
                f.write("stale markdown")
            with open(os.path.join(out_dir, "nested", "old.md"), "w", encoding="utf-8") as f:
                f.write("stale markdown")

            old_item = {
                "id": "sample-helm",
                "name": "Sample Helm",
                "display_name": "Sample Helm",
                "base_item": "Cap",
                "item_type": "Helm",
                "lvl_req": "3",
                "properties": [{"resolved_text": "+5 to Life"}],
                "raw_row": {},
            }
            new_item = dict(old_item)
            new_item["lvl_req"] = "12"
            new_item["properties"] = [{"resolved_text": "+15 to Life"}]

            with open(os.path.join(old_db, "uniques", "helms.json"), "w", encoding="utf-8") as f:
                json.dump([old_item], f)
            with open(os.path.join(new_db, "uniques", "helms.json"), "w", encoding="utf-8") as f:
                json.dump([new_item], f)

            run_cli(
                compare_item_db.main,
                ["--new-db", new_db, "--old-db", old_db, "--out", out_dir],
            )

            self.assertTrue(os.path.exists(os.path.join(out_dir, "diff.json")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "index.html")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "ADDED.html")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "MODIFIED.html")))
            self.assertEqual([], markdown_files_under(out_dir))

    def test_json_override_scope_and_diff_rendering(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            from pathlib import Path
            root = Path(temp_dir)
            new = root / "new"
            old = root / "old"
            new.mkdir()
            old.mkdir()
            (new / "table.txt").write_text("ignored")
            (new / "added.json").write_text('{"value": "<script>"}')
            (new / "changed.json").write_text('{"value": 2}')
            (old / "changed.json").write_text('{"value": 1}')
            report = compare_override_files.compare_files(str(new), str(old), str(root / "out"))
            self.assertEqual(len(report["files"]), 2)
            for record in report["files"]:
                page = (root / "out" / record["diff_href"]).read_text(encoding="utf-8")
                self.assertIn('class="added"', page)
                self.assertIn("Retail (Old / Base)", page)
                if record["status"] == "modified":
                    self.assertIn('class="removed"', page)
                else:
                    self.assertIn("&lt;script&gt;", page)
                    self.assertNotIn("<script>", page)

    def test_override_file_comparison_maps_mod_data_paths_to_retail_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            new_root = os.path.join(temp_dir, "mod")
            old_root = os.path.join(temp_dir, "retail")
            out_dir = os.path.join(temp_dir, "report")

            new_file = os.path.join(new_root, "data", "hd", "global", "excel", "desecratedzones.json")
            old_file = os.path.join(old_root, "hd", "global", "excel", "desecratedzones.json")
            os.makedirs(os.path.dirname(new_file))
            os.makedirs(os.path.dirname(old_file))
            with open(new_file, "w", encoding="utf-8") as f:
                json.dump({"name": "desecratedzones", "enabled": True}, f)
            with open(old_file, "w", encoding="utf-8") as f:
                json.dump({"name": "desecratedzones", "enabled": False}, f)

            run_cli(
                compare_override_files.main,
                ["--new-root", new_root, "--old-root", old_root, "--out", out_dir],
            )

            self.assertTrue(os.path.exists(os.path.join(out_dir, "index.html")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "summary.json")))
            with open(os.path.join(out_dir, "summary.json"), "r", encoding="utf-8") as f:
                summary = json.load(f)

            self.assertEqual("bt-bkdiff.override-file-diff.v1", summary["schema"])
            self.assertEqual("modified", summary["files"][0]["status"])
            self.assertEqual("hd/global/excel/desecratedzones.json", summary["files"][0]["old_path"])
            self.assertTrue(summary["files"][0]["diff_href"].endswith(".html"))

    def test_item_comparison_preserves_duplicate_uniques_and_matches_runeword_star_names(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            old_db = os.path.join(temp_dir, "old_db")
            new_db = os.path.join(temp_dir, "new_db")
            out_dir = os.path.join(temp_dir, "report")
            for sub in ("uniques", "runewords"):
                os.makedirs(os.path.join(old_db, sub))
                os.makedirs(os.path.join(new_db, sub))

            old_uniques = [
                {"id": "Azurewrath", "display_name": "Azurewrath", "base_item": "Crystal Sword", "item_type": "Sword", "lvl_req": "13", "properties": [{"code": "dmg%", "param": "", "min_val": "100", "max_val": "100", "resolved_text": "+100% Enhanced Damage"}], "raw_row": {"index": "Azurewrath", "code": "crs"}},
                {"id": "Azurewrath", "display_name": "Azurewrath", "base_item": "Phase Blade", "item_type": "Sword", "lvl_req": "85", "properties": [{"code": "dmg%", "param": "", "min_val": "230", "max_val": "230", "resolved_text": "+230% Enhanced Damage"}], "raw_row": {"index": "Azurewrath", "code": "7cr"}},
            ]
            new_uniques = [
                old_uniques[0],
                {**old_uniques[1], "properties": [{"code": "dmg%", "param": "", "min_val": "250", "max_val": "250", "resolved_text": "+250% Enhanced Damage"}]},
            ]
            old_runewords = [
                {"id": "Runeword174", "name": "Mosaic", "base_items": ["Weapons"], "runes": ["Mal", "Gul", "Amn"], "required_level": "53", "properties": [{"code": "dmg%", "param": "", "min_val": "200", "max_val": "200", "resolved_text": "+200% Enhanced Damage"}], "raw_row": {"Name": "Runeword174", "*Rune Name": "Mosaic", "Rune1": "r23", "itype1": "weap"}},
            ]
            new_runewords = [
                {"id": "Runeword173", "name": "Mosaic", "base_items": ["Weapons"], "runes": ["Mal", "Gul", "Amn"], "required_level": "53", "properties": [{"code": "dmg%", "param": "", "min_val": "200", "max_val": "200", "resolved_text": "+200% Enhanced Damage"}], "raw_row": {"Name": "Runeword173", "*Rune Name": "Mosaic", "Rune1": "r23", "itype1": "weap"}},
            ]

            with open(os.path.join(old_db, "uniques", "swords.json"), "w", encoding="utf-8") as f:
                json.dump(old_uniques, f)
            with open(os.path.join(new_db, "uniques", "swords.json"), "w", encoding="utf-8") as f:
                json.dump(new_uniques, f)
            with open(os.path.join(old_db, "runewords", "weapons.json"), "w", encoding="utf-8") as f:
                json.dump(old_runewords, f)
            with open(os.path.join(new_db, "runewords", "weapons.json"), "w", encoding="utf-8") as f:
                json.dump(new_runewords, f)

            run_cli(compare_item_db.main, ["--new-db", new_db, "--old-db", old_db, "--out", out_dir])
            with open(os.path.join(out_dir, "diff.json"), "r", encoding="utf-8") as f:
                report = json.load(f)
            self.assertEqual({"uniques": {"added": 0, "removed": 0, "modified": 1}, "sets": {"added": 0, "removed": 0, "modified": 0}, "runewords": {"added": 0, "removed": 0, "modified": 0}}, report["type_counts"])
            self.assertIn("unique|azurewrath|7cr", report["diff"]["modified"])


if __name__ == "__main__":
    unittest.main()

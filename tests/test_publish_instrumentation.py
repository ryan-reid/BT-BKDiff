"""Tests for publish-pipeline instrumentation (wiki pipeline 5/6)."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cli import generate_wiki
from d2lib.wiki.locale_packs import PACK_SCHEMA_VERSION


def _seed_multi_entity_dataset(root: str, *, variant: str) -> None:
    from test_multilocale_wiki_build import _seed_frozen_dataset, _write_strings, _write_tsv

    _seed_frozen_dataset(root, variant=variant)
    excel_dir = os.path.join(root, "data", "global", "excel")
    strings_dir = os.path.join(root, "data", "local", "lng", "strings")

    existing_strings = json.loads(Path(strings_dir, "item-names.json").read_text(encoding="utf-8"))
    existing_strings.extend([
        {"Key": "Runeword5", "enUS": "Lore", "koKR": "전승"},
        {"Key": "Sigon's Complete Steel", "enUS": "Sigon's Complete Steel", "koKR": "시곤의 완벽한 철갑"},
        {"Key": "Sigon's Visor", "enUS": "Sigon's Visor", "koKR": "시곤의 바이저"},
        {"Key": "Sigon's Guard", "enUS": "Sigon's Guard", "koKR": "시곤의 방패"},
        {"Key": "SturdyPrefix", "enUS": "Sturdy", "koKR": "견고한"},
        {"Key": "StrongPrefix", "enUS": "Strong", "koKR": "강력한"},
        {"Key": "AutoPrefixOne", "enUS": "Blessed", "koKR": "축복받은"},
        {"Key": "AutoPrefixTwo", "enUS": "Courageous", "koKR": "용감한"},
        {"Key": "AndarielMon", "enUS": "Andariel", "koKR": "안다리엘"},
        {"Key": "DurielMon", "enUS": "Duriel", "koKR": "두리엘"},
    ])
    _write_strings(strings_dir, existing_strings)

    rw_str_val = {"bk": "25", "bt": "20", "rt": "15"}[variant]
    _write_tsv(
        excel_dir,
        "runes.txt",
        ["Name", "*Rune Name", "complete", "itype1", "Rune1", "T1Code1", "T1Min1", "T1Max1"],
        [
            {"Name": "Runeword4", "*Rune Name": "Enigma", "complete": "1", "itype1": "helm", "Rune1": "r07", "T1Code1": "str", "T1Min1": rw_str_val, "T1Max1": rw_str_val},
            {"Name": "Runeword5", "*Rune Name": "Lore", "complete": "1", "itype1": "helm", "Rune1": "r07", "T1Code1": "str", "T1Min1": "5", "T1Max1": "5"},
        ],
    )
    _write_tsv(
        excel_dir,
        "sets.txt",
        ["index", "name", "version"],
        [
            {"index": "McAuley's Folly", "name": "McAuley's Folly", "version": "0"},
            {"index": "Sigon's Complete Steel", "name": "Sigon's Complete Steel", "version": "0"},
        ],
    )
    set_str_val = {"bk": "15", "bt": "10", "rt": "5"}[variant]
    _write_tsv(
        excel_dir,
        "setitems.txt",
        ["index", "set", "item", "lvl req", "prop1", "min1", "max1"],
        [
            {"index": "McAuley's Boots", "set": "McAuley's Folly", "item": "cap", "lvl req": "20", "prop1": "str", "min1": set_str_val, "max1": set_str_val},
            {"index": "Sigon's Visor", "set": "Sigon's Complete Steel", "item": "cap", "lvl req": "6", "prop1": "str", "min1": "5", "max1": "5"},
            {"index": "Sigon's Guard", "set": "Sigon's Complete Steel", "item": "cap", "lvl req": "6", "prop1": "str", "min1": "8", "max1": "8"},
        ],
    )
    _write_tsv(
        excel_dir,
        "magicprefix.txt",
        ["Name", "version", "spawnable", "rare", "level", "maxlevel", "levelreq", "frequency", "group", "itype1", "mod1code", "mod1param", "mod1min", "mod1max"],
        [
            {"Name": "SturdyPrefix", "version": "100", "spawnable": "1", "rare": "1", "level": "1", "maxlevel": "99", "levelreq": "1", "frequency": "1", "group": "1", "itype1": "helm", "mod1code": "str", "mod1param": "", "mod1min": "1", "mod1max": "3"},
            {"Name": "StrongPrefix", "version": "100", "spawnable": "1", "rare": "1", "level": "5", "maxlevel": "99", "levelreq": "3", "frequency": "1", "group": "2", "itype1": "helm", "mod1code": "str", "mod1param": "", "mod1min": "4" if variant == "bk" else "2", "mod1max": "6"},
        ],
    )
    _write_tsv(
        excel_dir,
        "automagic.txt",
        ["Name", "version", "spawnable", "rare", "level", "maxlevel", "levelreq", "frequency", "group", "itype1", "mod1code", "mod1param", "mod1min", "mod1max"],
        [
            {"Name": "AutoPrefixOne", "version": "100", "spawnable": "1", "rare": "1", "level": "1", "maxlevel": "99", "levelreq": "1", "frequency": "1", "group": "10", "itype1": "helm", "mod1code": "str", "mod1param": "", "mod1min": "1", "mod1max": "2"},
            {"Name": "AutoPrefixTwo", "version": "100", "spawnable": "1", "rare": "1", "level": "3", "maxlevel": "99", "levelreq": "2", "frequency": "1", "group": "11", "itype1": "helm", "mod1code": "str", "mod1param": "", "mod1min": "3" if variant == "bk" else "2", "mod1max": "4"},
        ],
    )
    _write_tsv(
        excel_dir,
        "monstats.txt",
        ["Id", "NameStr", "boss", "Level", "Level(N)", "Level(H)", "minHP(H)", "maxHP(H)", "ResFi(H)"],
        [
            {"Id": "andariel", "NameStr": "AndarielMon", "boss": "1", "Level": "12", "Level(N)": "49", "Level(H)": "75", "minHP(H)": "1000", "maxHP(H)": "1200", "ResFi(H)": "100"},
            {"Id": "duriel", "NameStr": "DurielMon", "boss": "1", "Level": "22", "Level(N)": "55", "Level(H)": "88", "minHP(H)": "2000", "maxHP(H)": "2400", "ResFi(H)": "100"},
        ],
    )
    _write_tsv(
        excel_dir,
        "cubemain.txt",
        ["description", "enabled", "version", "numinputs", "input 1", "input 2", "output", "value", "mod 1", "mod 1 min", "mod 1 max"],
        [
            {"description": "Corrupt Cap", "enabled": "1", "version": "100", "numinputs": "2", "input 1": "cap", "input 2": "r07", "output": "brk", "value": "25", "mod 1": "", "mod 1 min": "", "mod 1 max": ""},
            {"description": "Corrupt Maul", "enabled": "1", "version": "100", "numinputs": "2", "input 1": "7gm", "input 2": "r07", "output": "brk", "value": "50", "mod 1": "", "mod 1 min": "", "mod 1 max": ""},
        ],
    )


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
        # Analysis executes once; secondary locales use slot alignment with zero HTML DOM alignment.
        self.assertEqual(1, stats["analysis_runs"])
        self.assertEqual(1, stats["history_collect_calls"])
        self.assertEqual(1, stats["revision_analysis_calls"])
        self.assertEqual(1, stats["primary_html_renders"])
        self.assertEqual(2, stats["route_render_calls"])
        self.assertEqual(0, stats["html_alignment_calls"])
        self.assertGreater(stats["slot_alignment_calls"], 0)

    def test_multi_entity_slot_alignment_and_manifest_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            out_dir = os.path.join(tmp, "out")
            _seed_multi_entity_dataset(bk, variant="bk")
            _seed_multi_entity_dataset(rt, variant="rt")

            generate_wiki.reset_build_stats()
            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=out_dir,
                game_data_dir=bk,
                retail_data_dir=rt,
                locales=["enUS", "koKR", "deDE"],
                locale_workers=2,
            )

            stats = generate_wiki.get_build_stats()
            self.assertEqual(1, stats["analysis_runs"])
            self.assertEqual(1, stats["history_collect_calls"])
            self.assertEqual(1, stats["revision_analysis_calls"])
            self.assertEqual(1, stats["primary_html_renders"])
            self.assertEqual(2, stats["route_render_calls"])
            self.assertEqual(0, stats["html_alignment_calls"])
            self.assertGreater(stats["slot_alignment_calls"], 0)

            manifest_path = Path(out_dir) / "assets" / "locales" / "manifest.json"
            self.assertTrue(manifest_path.is_file(), "manifest.json must be written")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(PACK_SCHEMA_VERSION, manifest["schema"])
            self.assertEqual("enUS", manifest["default"])
            locale_codes = [entry["code"] for entry in manifest["locales"]]
            self.assertIn("koKR", locale_codes)
            self.assertIn("deDE", locale_codes)

            for rel_path in (
                "runewords/index.html",
                "sets/index.html",
                "gems-runes/index.html",
                "references/affixes/index.html",
                "references/affixes/cards/index.html",
                "references/automagic/index.html",
                "bestiary/index.html",
                "recipes/corruptions/index.html",
            ):
                page = Path(out_dir) / rel_path
                self.assertTrue(page.is_file(), f"Missing page {rel_path}")
                html = page.read_text(encoding="utf-8")
                self.assertTrue(
                    "data-t=" in html or "data-ta=" in html,
                    f"Expected slot stamps on {rel_path}",
                )


if __name__ == "__main__":
    unittest.main()

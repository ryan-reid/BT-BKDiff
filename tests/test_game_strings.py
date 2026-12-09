"""Direct unit tests for the game-string catalog (wiki pipeline 3/6)."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from d2lib.strings import GameStringCatalog


def _write_mod_strings(root: Path, filename: str, entries: list) -> None:
    d = root / "data" / "local" / "lng" / "strings"
    d.mkdir(parents=True, exist_ok=True)
    (d / filename).write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")


def _write_supp_strings(root: Path, filename: str, entries: list) -> None:
    d = root / "local" / "lng" / "strings"
    d.mkdir(parents=True, exist_ok=True)
    (d / filename).write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")


class TestGameStringCatalog(unittest.TestCase):
    def test_load_get_and_mod_over_retail_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "mod"
            supp = Path(tmp) / "supp"
            _write_mod_strings(mod, "item-names.json", [
                {"Key": "ModKey", "enUS": "Mod EN", "deDE": "Mod DE"},
                {"Key": "Shared", "enUS": "Mod Shared", "deDE": ""},
            ])
            _write_supp_strings(supp, "item-names.json", [
                {"Key": "Shared", "enUS": "Retail Shared", "deDE": "Retail DE"},
                {"Key": "RetailOnly", "enUS": "Retail Only", "deDE": "Nur Retail"},
            ])

            cat = GameStringCatalog(str(mod), str(supp), "deDE")
            self.assertEqual("Mod DE", cat.get("ModKey"))
            # Blank deDE falls back to Mod enUS, and Mod wins over Retail for "Shared".
            self.assertEqual("Mod Shared", cat.get("Shared"))
            self.assertIn("shared", cat.fallback_to_en_keys)
            self.assertEqual("Nur Retail", cat.get("RetailOnly"))
            self.assertEqual("Mod EN", cat.get_canonical("ModKey"))

    def test_empty_supplemental_path_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "mod"
            _write_mod_strings(mod, "item-names.json", [{"Key": "k", "enUS": "v"}])
            cat = GameStringCatalog(str(mod), "", "enUS")
            self.assertEqual("v", cat.get("k"))
            self.assertEqual("v", cat.get_canonical("k"))

    def test_get_falls_back_to_key_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            cat = GameStringCatalog(str(Path(tmp) / "none"), "", "enUS")
            self.assertEqual("unknown", cat.get("unknown"))


if __name__ == "__main__":
    unittest.main()

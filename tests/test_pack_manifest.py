"""Tests for versioned pack metadata (wiki pipeline 5/6)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from d2lib.wiki.locale_packs import PACK_SCHEMA_VERSION, build_pack_manifest


class TestPackManifest(unittest.TestCase):
    def test_manifest_includes_schema_version_and_locales(self):
        manifest = build_pack_manifest("enUS", ["enUS", "koKR", "deDE"], "abc123def456")
        self.assertEqual(PACK_SCHEMA_VERSION, manifest["schema"])
        self.assertEqual("abc123def456", manifest["version"])
        self.assertEqual("enUS", manifest["default"])
        self.assertEqual(["enUS", "koKR", "deDE"], [loc["code"] for loc in manifest["locales"]])
        self.assertEqual("ko", manifest["locales"][1]["html_lang"])
        self.assertEqual("de", manifest["locales"][2]["html_lang"])

    def test_manifest_locale_labels_are_present(self):
        manifest = build_pack_manifest("enUS", ["enUS"], "v1")
        self.assertTrue(manifest["locales"][0]["label"])
        self.assertEqual("en", manifest["locales"][0]["html_lang"])


if __name__ == "__main__":
    unittest.main()

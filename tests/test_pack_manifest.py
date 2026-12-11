"""Tests for versioned pack metadata (wiki pipeline 5/6 & 6/6)."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from d2lib.wiki.locale_packs import LocalePackBuilder, PACK_SCHEMA_VERSION, build_pack_manifest
from d2lib.wiki.locale_slots import LocaleSlots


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

    def test_finalized_packs_and_pages_carry_schema_and_version(self):
        primary = LocaleSlots(primary=True)
        en_html = f'<html><body data-locale="enUS"><h1>{primary("Items", "title")}</h1></body></html>'
        ko = LocaleSlots(primary=False)
        ko("아이템", "title")

        builder = LocalePackBuilder("enUS", ["enUS", "koKR"])
        builder.set_primary_slots("retail:items/index.html", en_html, primary.values)
        builder.align_locale_slots("retail:items/index.html", "koKR", ko.values)
        packed = builder.finalize()

        manifest = json.loads(packed["locale_packs"]["manifest.json"])
        en_pack = json.loads(packed["locale_packs"]["enUS.json"])
        ko_pack = json.loads(packed["locale_packs"]["koKR.json"])
        self.assertEqual(PACK_SCHEMA_VERSION, en_pack["schema"])
        self.assertEqual(PACK_SCHEMA_VERSION, ko_pack["schema"])
        self.assertEqual(manifest["version"], en_pack["version"])
        self.assertEqual(manifest["version"], ko_pack["version"])
        self.assertIn(f'data-locale-schema="{PACK_SCHEMA_VERSION}"', packed["pages"]["retail:items/index.html"])
        self.assertIn(f'data-locale-v="{manifest["version"]}"', packed["pages"]["retail:items/index.html"])


if __name__ == "__main__":
    unittest.main()

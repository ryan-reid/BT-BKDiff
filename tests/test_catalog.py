"""Tests for the locale translation catalog (wiki pipeline 3/6)."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from d2lib.wiki.catalog import CatalogMessage, TranslationCatalog


def _write_catalog(root: Path, locale: str, entries: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{locale}.json").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")


class TestTranslationCatalog(unittest.TestCase):
    def _catalog(self, tmp: str, entries: dict, locale: str = "enUS"):
        root = Path(tmp) / "locales"
        _write_catalog(root, "enUS", entries)
        return TranslationCatalog(locale, str(root))

    def test_resolve_and_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"nav.home": "Home", "footer.text": "{new_label} Wiki"})
            cat = TranslationCatalog("enUS", str(root))

            msg = cat.message("nav.home")
            self.assertIsInstance(msg, CatalogMessage)
            self.assertEqual("catalog:enUS.json", msg.source)
            self.assertFalse(msg.is_formatted)
            self.assertEqual("Home", cat.resolve("nav.home"))

            footer = cat.message("footer.text")
            self.assertTrue(footer.is_formatted)
            self.assertEqual(("new_label",), footer.placeholders())
            self.assertEqual("BKDiablo Wiki", cat.resolve("footer.text", new_label="BKDiablo"))

    def test_locale_override_and_enus_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"nav.home": "Home", "nav.items": "Items"})
            _write_catalog(root, "deDE", {"nav.home": "Start"})  # nav.items missing → fallback
            cat = TranslationCatalog("deDE", str(root))

            self.assertEqual("Start", cat.resolve("nav.home"))
            self.assertEqual("Items", cat.resolve("nav.items"))
            self.assertIn("nav.items", cat.fallback_keys)
            self.assertEqual(1, cat.fallback_count())

    def test_case_sensitive_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"Key": "Upper", "key": "lower"})
            cat = TranslationCatalog("enUS", str(root))
            self.assertEqual("Upper", cat.resolve("Key"))
            self.assertEqual("lower", cat.resolve("key"))

    def test_missing_key_tracked_and_returned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"nav.home": "Home"})
            cat = TranslationCatalog("enUS", str(root))
            self.assertEqual("nav.unknown", cat.resolve("nav.unknown"))
            self.assertIn("nav.unknown", cat.missing_keys)
            self.assertEqual(1, cat.missing_count())

    def test_safe_interpolation_leaves_unknown_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"msg": "{greeting} {name}"})
            cat = TranslationCatalog("enUS", str(root))
            # Unknown placeholder is left verbatim rather than raising.
            self.assertEqual("{greeting} Alice", cat.resolve("msg", name="Alice"))

    def test_malformed_placeholders_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"bad": "unclosed {brace", "ok": "{name} fine"})
            cat = TranslationCatalog("enUS", str(root))
            malformed = cat.malformed_placeholders()
            self.assertIn("bad", malformed)
            self.assertNotIn("ok", malformed)

    def test_add_game_string_preserves_source_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {})
            cat = TranslationCatalog("enUS", str(root))
            cat.add_game_string("stat.str_req", "Strength", "ItemStats1e")
            msg = cat.message("stat.str_req")
            self.assertEqual("game:ItemStats1e", msg.source)
            self.assertEqual("Strength", cat.resolve("stat.str_req"))

    def test_diagnostics_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"a": "A"})
            _write_catalog(root, "koKR", {"a": "아"})
            cat = TranslationCatalog("koKR", str(root))
            cat.resolve("a")
            cat.resolve("missing")
            diag = cat.diagnostics()
            self.assertEqual("koKR", diag["locale"])
            self.assertEqual(0, diag["fallback_count"])
            self.assertEqual(["missing"], diag["missing_keys"])


    def test_plural_variants(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {
                "items.found.one": "{count} item found",
                "items.found.other": "{count} items found",
            })
            cat = TranslationCatalog("enUS", str(root))
            self.assertEqual("1 item found", cat.resolve_plural("items.found", 1))
            self.assertEqual("5 items found", cat.resolve_plural("items.found", 5))

    def test_formatted_message_reorders_arguments_by_locale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"greeting": "{salutation} {name}"})
            _write_catalog(root, "jaJP", {"greeting": "{name} {salutation}"})
            cat = TranslationCatalog("jaJP", str(root))
            # Translators can reorder named arguments without touching the template shape.
            self.assertEqual("Alice Hello", cat.resolve("greeting", salutation="Hello", name="Alice"))

    def test_positional_placeholders_are_flagged_not_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"pos": "hello {}", "idx": "{0} items", "named": "{n} items"})
            cat = TranslationCatalog("enUS", str(root))
            self.assertEqual((), cat.message("pos").placeholders())
            self.assertEqual((), cat.message("idx").placeholders())
            self.assertEqual(("n",), cat.message("named").placeholders())
            malformed = cat.malformed_placeholders()
            self.assertIn("pos", malformed)
            self.assertIn("idx", malformed)
            self.assertNotIn("named", malformed)

    def test_validate_required_reports_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "locales"
            _write_catalog(root, "enUS", {"present": "ok"})
            cat = TranslationCatalog("enUS", str(root))
            missing = cat.validate_required(["present", "absent.one", "absent.two"])
            self.assertEqual({"absent.one": "missing", "absent.two": "missing"}, missing)


if __name__ == "__main__":
    unittest.main()

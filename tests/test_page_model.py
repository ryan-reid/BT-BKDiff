"""Tests for page models with stable translation bindings (wiki pipeline 4/6)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from d2lib.wiki.page_model import Binding, PageModel, build_item_index_model, build_item_page_model


def _make_model(**overrides):
    model = PageModel(
        identity="unique|test-item",
        family="unique",
        route="items/",
        status="modified",
        sort_key="test item",
        filter_keys=("weapon", ""),
        revision_id="Test Item",
    )
    for key, value in overrides.items():
        setattr(model, key, value)
    return model


class TestPageModel(unittest.TestCase):
    def test_stable_fields_are_locale_neutral(self):
        entry = {
            "id": "Test Item",
            "canonical_name": "Test Item",
            "display_name": "Test Item",
            "item_type_code": "weap",
            "raw_row": {"index": "Test Item"},
        }
        model = build_item_page_model(entry, "unique", route="items/", status="unchanged")
        stable = model.stable()
        self.assertEqual("unique|test-item", stable["identity"])
        self.assertEqual("items/", stable["route"])
        self.assertEqual("unchanged", stable["status"])
        self.assertEqual("test item", stable["sort_key"])
        self.assertEqual(["weap", ""], stable["filter_keys"])
        self.assertEqual("Test Item", stable["revision_id"])
        # No localized labels leak into the stable model.
        self.assertNotIn("title", stable)
        self.assertNotIn("display_name", stable)

    def test_bindings_enumerable_and_duplicate_raises(self):
        model = _make_model()
        model.add_binding(("unique|test-item", "title"), "Test Item", "text")
        model.add_binding(("unique|test-item", "property", 0), "+1 Strength", "text")
        model.add_binding(("unique|test-item", "property", 1), "+5 Defense", "text")

        bindings = model.collect_bindings()
        self.assertEqual(3, len(bindings))
        self.assertEqual(("unique|test-item", "property", 0), bindings[0].key)
        self.assertEqual("+1 Strength", bindings[0].value)

        with self.assertRaises(ValueError):
            model.add_binding(("unique|test-item", "title"), "Duplicate", "text")

    def test_unresolved_required_bindings(self):
        model = _make_model(required_bindings=(
            ("unique|test-item", "title"),
            ("unique|test-item", "summary"),
        ))
        model.add_binding(("unique|test-item", "title"), "Test Item")
        self.assertEqual([("unique|test-item", "summary")], model.unresolved())

    def test_build_model_binds_localized_labels(self):
        entry = {
            "id": "Test Item",
            "display_name": "Test Item",
            "item_type_code": "weap",
            "raw_row": {"index": "Test Item"},
            "properties": [
                {"resolved_text": "+1 Strength"},
                {"resolved_text": ""},
                {"resolved_text": "+5 Defense"},
            ],
        }
        model = build_item_page_model(entry, "unique")
        bound = {b.key: b.value for b in model.collect_bindings()}
        self.assertEqual("Test Item", bound[("unique|test-item", "title")])
        self.assertEqual("+1 Strength", bound[("unique|test-item", "property", 0)])
        self.assertEqual("+5 Defense", bound[("unique|test-item", "property", 2)])

    def test_stable_facts_identical_across_localized_labels(self):
        base = {
            "id": "Test Item",
            "item_type_code": "weap",
            "raw_row": {"index": "Test Item"},
            "properties": [{"resolved_text": "+1 Strength"}],
        }
        en = build_item_page_model({**base, "canonical_name": "Test Item", "display_name": "Test Item"}, "unique")
        ko = build_item_page_model({**base, "canonical_name": "Test Item", "display_name": "테스트 아이템"}, "unique")
        self.assertEqual(en.stable(), ko.stable())
        en_bound = {b.key: b.value for b in en.collect_bindings()}
        ko_bound = {b.key: b.value for b in ko.collect_bindings()}
        self.assertNotEqual(en_bound, ko_bound)

    def test_index_model_splits_stable_from_localized(self):
        en_entry = {
            "identity": "unique|test-item",
            "title": "Test Item",
            "summary": "A test item",
            "search_text": "test item",
            "href": "items/",
            "status": "modified",
            "item_group": "weapon",
            "item_type": "melee",
            "drop_level_label": "Level 10",
            "properties": ["+1 Strength", "+5 Defense"],
            "history": {"id": "unique:Test Item", "coverage": "complete"},
        }
        ko_entry = {**en_entry, "title": "테스트 아이템", "summary": "테스트 아이템 요약"}
        en = build_item_index_model(en_entry, "unique")
        ko = build_item_index_model(ko_entry, "unique")

        # Stable facts are identical regardless of the localized labels.
        self.assertEqual(en.stable(), ko.stable())
        self.assertEqual("unique|test-item", en.stable()["identity"])
        self.assertEqual("modified", en.stable()["status"])
        self.assertEqual(("weapon",), en.stable()["filter_keys"][0])
        self.assertEqual("unique:Test Item", en.stable()["revision_id"])

        # Bindings carry the localized text.
        en_bound = {b.key: b.value for b in en.collect_bindings()}
        ko_bound = {b.key: b.value for b in ko.collect_bindings()}
        self.assertEqual("Test Item", en_bound[("unique|test-item", "title")])
        self.assertEqual("테스트 아이템", ko_bound[("unique|test-item", "title")])
        self.assertEqual("+1 Strength", en_bound[("unique|test-item", "property", 0)])


if __name__ == "__main__":
    unittest.main()

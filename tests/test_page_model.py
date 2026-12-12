"""Tests for page models with stable translation bindings (wiki pipeline 4/6)."""

import json
import os
import sys
import tempfile
import typing
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from d2lib.wiki.page_model import Binding, PageModel, _event_stable, build_item_index_model, build_item_page_model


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

    def test_index_model_captures_revision_and_comparison(self):
        entry = {
            "identity": "unique|test-item",
            "title": "Test Item",
            "href": "items/",
            "status": "modified",
            "item_group": "weapon",
            "item_type": "melee",
            "properties": [],
            "history": {
                "id": "unique:Test Item",
                "coverage": "complete",
                "first": {"kind": "added", "commit": "abc123", "short_commit": "abc", "url": "https://x/abc", "release": "1.0", "date": "Jan 1", "timestamp": 1},
                "last_change": {"kind": "changed", "commit": "def456", "short_commit": "def", "url": "https://x/def", "release": "1.1", "date": "Feb 2", "timestamp": 2},
            },
            "stat_rows": [{"label": "Defense", "old": "10", "new": "12", "status": "changed"}],
            "property_rows": [{"label": "Strength", "old": "", "new": "+1", "status": "added"}],
        }
        model = build_item_index_model(entry, "unique")
        stable = model.stable()
        self.assertEqual("complete", stable["revision"]["coverage"])
        self.assertEqual("abc123", stable["revision"]["first"]["commit"])
        self.assertNotIn("date", stable["revision"]["first"])  # dates are presentation
        self.assertEqual(
            [["stat_rows", 0, "changed"], ["property_rows", 0, "added"]],
            stable["comparison_statuses"],
        )
        bound = {b.key: b.value for b in model.collect_bindings()}
        self.assertEqual("Defense", bound[("unique|test-item", "stat_rows", 0, "label")])
        self.assertEqual("12", bound[("unique|test-item", "stat_rows", 0, "new")])
        self.assertEqual("+1", bound[("unique|test-item", "property_rows", 0, "new")])

    def test_multilocale_builds_yield_identical_stable_models(self):
        from test_multilocale_wiki_build import _seed_frozen_dataset
        from d2lib.wiki.generator import WikiGenerator

        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            _seed_frozen_dataset(bk, variant="bk")
            _seed_frozen_dataset(rt, variant="rt")

            stable_by_locale = {}
            for locale in ("enUS", "koKR", "deDE"):
                site = WikiGenerator(
                    item_db_dir=None,
                    skill_tree_dir="",
                    output_dir=os.path.join(tmp, "out", locale),
                    old_item_db_dir=None,
                    game_data_dir=bk,
                    retail_data_dir=rt,
                    locale=locale,
                ).build_site()
                index_content = next(
                    df["content"] for df in site.get("data_files", [])
                    if df.get("relative_path") == "data/items-index.json"
                )
                index = json.loads(index_content)
                stable = []
                for entry in index:
                    family = str(entry.get("identity", "")).split("|")[0]
                    stable.append(build_item_index_model(entry, family).stable())
                stable_by_locale[locale] = stable

        self.assertEqual(stable_by_locale["enUS"], stable_by_locale["koKR"])
        self.assertEqual(stable_by_locale["enUS"], stable_by_locale["deDE"])

    def test_collect_bindings_sorts_int_segments_numerically_and_handles_mixed_types(self):
        model = _make_model()
        for idx in (10, 2, 0, 1):
            model.add_binding(("unique|test-item", "property", idx), f"prop {idx}", "text")
        model.add_binding(("unique|test-item", "mixed", "extra"), "extra", "text")
        model.add_binding(("unique|test-item", "mixed", True), "flag", "text")
        model.add_binding(("unique|test-item", "mixed", 2), "num", "text")

        keys = [b.key for b in model.collect_bindings()]
        self.assertEqual(
            [
                ("unique|test-item", "mixed", 2),
                ("unique|test-item", "mixed", True),
                ("unique|test-item", "mixed", "extra"),
                ("unique|test-item", "property", 0),
                ("unique|test-item", "property", 1),
                ("unique|test-item", "property", 2),
                ("unique|test-item", "property", 10),
            ],
            keys,
        )

    def test_event_stable_type_hints_resolve(self):
        hints = typing.get_type_hints(_event_stable)
        self.assertIn("event", hints)
        self.assertIn("return", hints)

    def test_build_item_page_model_without_canonical_name_stays_locale_neutral(self):
        base = {
            "id": "Test Item",
            "item_type_code": "weap",
            "raw_row": {"index": "Test Item"},
        }
        en = build_item_page_model({**base, "display_name": "Test Item"}, "unique")
        ko = build_item_page_model({**base, "display_name": "테스트 아이템"}, "unique")
        self.assertEqual(en.stable(), ko.stable())
        self.assertEqual((("unique|test-item", "title"),), en.required_bindings)
        self.assertEqual([], en.unresolved())

    def test_stable_deep_copies_nested_revision_dicts(self):
        model = build_item_index_model(
            {
                "identity": "unique|test-item",
                "title": "Test Item",
                "history": {
                    "id": "unique:Test Item",
                    "coverage": "complete",
                    "first": {"kind": "added", "commit": "abc123", "short_commit": "abc", "url": "", "release": "1.0"},
                },
            },
            "unique",
        )
        stable = model.stable()
        stable["revision"]["first"]["commit"] = "mutated"
        self.assertEqual("abc123", model.revision["first"]["commit"])

    def test_index_model_required_bindings_and_search_attr_kind(self):
        model = build_item_index_model(
            {
                "identity": "unique|test-item",
                "title": "Test Item",
                "search_text": "test item",
            },
            "unique",
        )
        self.assertEqual((("unique|test-item", "title"),), model.required_bindings)
        self.assertEqual([], model.unresolved())
        self.assertEqual("attr", model.bindings[("unique|test-item", "search")].kind)


if __name__ == "__main__":
    unittest.main()

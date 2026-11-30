import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

from d2lib.services.item_data import ItemDataService


class _FakeRepo:
    def __init__(self, weapons=()):
        self._weapons = list(weapons)

    def get_excel_table(self, name):
        if name == "weapons":
            return self._weapons
        return []

    def get_string(self, key):
        return {"WandName": "Wand"}.get(key, key)


class TestItemDataService(unittest.TestCase):
    def test_constructs_one_resolver_and_one_taxonomy(self):
        repo = _FakeRepo()
        with mock.patch("d2lib.services.item_data.PropertyResolverService") as resolver_cls, \
             mock.patch("d2lib.services.item_data.ItemTypeTaxonomy") as taxonomy_cls:
            ItemDataService(repo)
        self.assertEqual(resolver_cls.call_count, 1)
        self.assertEqual(taxonomy_cls.call_count, 1)

    def test_base_item_name_resolves_from_namestr(self):
        repo = _FakeRepo(weapons=[{"code": "wnd", "namestr": "WandName", "name": "Wand"}])
        svc = ItemDataService(repo)
        self.assertEqual(svc.base_item_name("wnd"), "Wand")
        self.assertEqual(svc.base_item_name("missing"), "")

    def test_canonical_resolver_is_cached(self):
        repo = _FakeRepo()
        svc = ItemDataService(repo)
        with mock.patch("d2lib.services.item_data.PropertyResolverService") as resolver_cls:
            first = svc.canonical_resolver()
            second = svc.canonical_resolver()
        self.assertIs(first, second)


if __name__ == "__main__":
    unittest.main()

"""Tests for the locale-neutral item domain layer (wiki pipeline 2/6)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from d2lib.domain.items import (
    domain_analysis_calls,
    get_item_domain_service,
    reset_domain_cache,
)
from d2lib.models import ItemPropertySignature
from d2lib.repository import D2Repository
from d2lib.services.items import ItemAnalyzerService
from d2lib.services.resolver import PropertyResolverService, load_property_groups
from d2lib.wiki.item_helpers import item_identity


def _retail() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "retail"


def _retail_available() -> bool:
    return (_retail() / "global" / "excel" / "uniqueitems.txt").is_file()


def _dsig(dsig):
    return (
        dsig["kind"],
        dsig["code"],
        dsig["param"],
        dsig["min_val"],
        dsig["max_val"],
        dsig["resolved_text"],
        tuple(dsig["numeric_values"]),
    )


def _prop_sig(prop):
    sig = ItemPropertySignature.build(prop)
    return (sig.kind, sig.code, sig.param, sig.min_val, sig.max_val, sig.resolved_text, tuple(sig.numeric_values))


class TestItemDomain(unittest.TestCase):
    def setUp(self):
        reset_domain_cache()

    def tearDown(self):
        reset_domain_cache()

    def test_analysis_is_locale_neutral_and_cached_once(self):
        if not _retail_available():
            self.skipTest("pinned retail data not available")
        retail = str(_retail())
        en = D2Repository(retail, locale="enUS")
        ko = D2Repository(retail, locale="koKR")
        de = D2Repository(retail, locale="deDE")

        rec_en = get_item_domain_service(en).analyze()
        rec_ko = get_item_domain_service(ko).analyze()
        rec_de = get_item_domain_service(de).analyze()

        self.assertIs(get_item_domain_service(en), get_item_domain_service(ko))
        self.assertEqual(rec_en, rec_ko)
        self.assertEqual(rec_en, rec_de)
        # One domain analysis for three locales on the same source snapshot.
        self.assertEqual(1, domain_analysis_calls())

    def test_domain_facts_match_item_analyzer(self):
        if not _retail_available():
            self.skipTest("pinned retail data not available")
        retail = str(_retail())
        repo = D2Repository(retail, locale="enUS")
        resolver = PropertyResolverService(repo, load_property_groups(repo))
        analyzer = ItemAnalyzerService(repo, resolver)
        domain = get_item_domain_service(repo).analyze()

        methods = {
            "unique": analyzer.analyze_unique,
            "set": analyzer.analyze_set_item,
            "runeword": analyzer.analyze_runeword,
        }
        checked = 0
        for family, records in domain.items():
            for rec in records:
                row = repo.get_excel_table(rec["source_table"])[rec["source_order"]]
                localized = methods[family](row)

                self.assertEqual(
                    rec["base_identity"],
                    item_identity(localized, family),
                    f"{family} base identity mismatch",
                )
                self.assertEqual(
                    [_prop_sig(p) for p in localized["properties"]],
                    [_dsig(d) for d in rec["properties"]],
                    f"{family} {rec['identity']} property signatures",
                )

                if family in ("unique", "set"):
                    raw_col = "code" if family == "unique" else "item"
                    self.assertEqual(rec["base_code"], str(localized["raw_row"].get(raw_col, "")).strip())
                    self.assertEqual(rec["item_type_code"], localized["item_type_code"])
                    self.assertEqual(rec["level_req"], str(localized["lvl_req"]))
                else:
                    self.assertEqual(rec["required_level"], localized["required_level"])
                    raw_runes = [
                        str(localized["raw_row"].get(f"Rune{i}", "")).strip()
                        for i in range(1, 7)
                        if str(localized["raw_row"].get(f"Rune{i}", "")).strip() not in ("", "xxx")
                    ]
                    self.assertEqual(rec["runes"], raw_runes)
                checked += 1

        self.assertGreater(checked, 500)

    def test_multi_locale_build_analyzes_each_source_once(self):
        from test_multilocale_wiki_build import _seed_frozen_dataset
        from d2lib.wiki.generator import WikiGenerator

        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            _seed_frozen_dataset(bk, variant="bk")
            _seed_frozen_dataset(rt, variant="rt")

            for locale in ("enUS", "koKR", "deDE"):
                WikiGenerator(
                    item_db_dir=None,
                    skill_tree_dir="",
                    output_dir=os.path.join(tmp, "out", locale),
                    old_item_db_dir=None,
                    game_data_dir=bk,
                    retail_data_dir=rt,
                    locale=locale,
                ).build_site()

        # BK and Retail are each analyzed once, not once per locale.
        self.assertEqual(2, domain_analysis_calls())

    def test_bt_variant_reuses_bk_domain_analysis(self):
        from test_multilocale_wiki_build import _seed_frozen_dataset
        from cli import generate_wiki

        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            bt = os.path.join(tmp, "bt_data")
            _seed_frozen_dataset(bk, variant="bk")
            _seed_frozen_dataset(rt, variant="rt")
            _seed_frozen_dataset(bt, variant="bt")

            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=os.path.join(tmp, "wiki"),
                game_data_dir=bk,
                retail_data_dir=rt,
                bt_data_dir=bt,
                locales=["enUS", "koKR"],
                locale_workers=1,
            )

        # BK is analyzed once and reused by both Retail and BTDiablo variants
        # across locales; Retail and BT are each analyzed once.
        self.assertEqual(3, domain_analysis_calls())

    def test_analysis_is_order_independent(self):
        from test_multilocale_wiki_build import _seed_frozen_dataset

        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            bt = os.path.join(tmp, "bt_data")
            _seed_frozen_dataset(bk, variant="bk")
            _seed_frozen_dataset(rt, variant="rt")
            _seed_frozen_dataset(bt, variant="bt")

            reset_domain_cache()
            a = get_item_domain_service(D2Repository(bk)).analyze()
            b = get_item_domain_service(D2Repository(rt)).analyze()
            c = get_item_domain_service(D2Repository(bt)).analyze()

            reset_domain_cache()
            c2 = get_item_domain_service(D2Repository(bt)).analyze()
            a2 = get_item_domain_service(D2Repository(bk)).analyze()
            b2 = get_item_domain_service(D2Repository(rt)).analyze()

        self.assertEqual(a, a2)
        self.assertEqual(b, b2)
        self.assertEqual(c, c2)
        # The frozen dataset varies gameplay values per source, so BK/Retail/BT
        # must remain distinct (no cross-contamination between sources).
        self.assertNotEqual(a["unique"], b["unique"])
        self.assertNotEqual(a["unique"], c["unique"])

    def test_set_to_members_relationship_matches_source(self):
        if not _retail_available():
            self.skipTest("pinned retail data not available")
        repo = D2Repository(str(_retail()), locale="enUS")
        service = get_item_domain_service(repo)

        expected = {}
        for row in repo.get_excel_table("setitems"):
            s_id = str(row.get("set", "")).strip()
            if s_id:
                expected.setdefault(s_id, []).append(str(row.get("index", "")).strip())

        got = {
            s_id: [str(r.get("index", "")).strip() for r in rows]
            for s_id, rows in service.set_members_by_set.items()
        }
        self.assertEqual(expected, got)
        self.assertTrue(got, "retail set data should have set→members relationships")

    def test_domain_name_key_matches_history_revision_key(self):
        from d2lib.wiki.history import KEYS

        # The domain record's name_key must be the same source column history
        # uses for revision identity (stable row identities through rendering).
        family_to_table = {"unique": "uniqueitems", "set": "setitems", "runeword": "runes"}
        self.assertEqual("index", KEYS["uniqueitems"])
        self.assertEqual("index", KEYS["setitems"])
        self.assertEqual("Name", KEYS["runes"])

        if not _retail_available():
            self.skipTest("pinned retail data not available")
        repo = D2Repository(str(_retail()), locale="enUS")
        domain = get_item_domain_service(repo).analyze()
        for family, table in family_to_table.items():
            record = domain[family][0]
            row = repo.get_excel_table(record["source_table"])[record["source_order"]]
            self.assertEqual(record["name_key"], str(row.get(KEYS[table], "")).strip(), family)

    def test_domain_entries_match_parity(self):
        from test_multilocale_wiki_build import _seed_frozen_dataset
        from d2lib.domain.comparison import domain_entries_match
        from d2lib.wiki.comparison import entries_match

        def _localize(repo):
            from d2lib.services.items import ItemAnalyzerService
            from d2lib.services.resolver import PropertyResolverService, load_property_groups

            resolver = PropertyResolverService(repo, load_property_groups(repo))
            analyzer = ItemAnalyzerService(repo, resolver)
            domain = get_item_domain_service(repo).analyze()
            methods = {"unique": analyzer.analyze_unique, "set": analyzer.analyze_set_item, "runeword": analyzer.analyze_runeword}
            items = {f: [] for f in ("unique", "set", "runeword")}
            for family in ("unique", "set", "runeword"):
                for rec in domain[family]:
                    row = repo.get_excel_table(rec["source_table"])[rec["source_order"]]
                    items[family].append(dict(methods[family](row)))
            return domain, items

        with tempfile.TemporaryDirectory() as tmp:
            bk = os.path.join(tmp, "bk_data")
            rt = os.path.join(tmp, "rt_data")
            _seed_frozen_dataset(bk, variant="bk")
            _seed_frozen_dataset(rt, variant="rt")

            bk_domain, bk_items = _localize(D2Repository(bk))
            rt_domain, rt_items = _localize(D2Repository(rt))

            checked = 0
            for family in ("unique", "set", "runeword"):
                self.assertEqual(len(bk_domain[family]), len(rt_domain[family]), family)
                for i in range(len(bk_domain[family])):
                    expected = entries_match(bk_items[family][i], rt_items[family][i])
                    got = domain_entries_match(bk_domain[family][i], rt_domain[family][i], family)
                    self.assertEqual(expected, got, f"{family} {bk_domain[family][i]['identity']}")
                    checked += 1
            self.assertGreater(checked, 0)

    def test_identities_are_unique_within_each_family(self):
        if not _retail_available():
            self.skipTest("pinned retail data not available")
        repo = D2Repository(str(_retail()), locale="enUS")
        domain = get_item_domain_service(repo).analyze()
        for family, records in domain.items():
            identities = [rec["identity"] for rec in records]
            self.assertEqual(len(identities), len(set(identities)), f"{family} has duplicate identities")
            self.assertTrue(all(rec.get("base_identity") for rec in records), family)

    def test_rootless_fake_repos_do_not_collide_in_cache(self):
        class _FakeRepo:
            def __init__(self, uniques):
                self._tables = {"uniqueitems": uniques}

            def get_excel_table(self, table_name):
                return list(self._tables.get(table_name, []))

        repo_a = _FakeRepo([{"index": "First Fake Unique", "code": "cap", "lvl": "1", "lvl req": "1"}])
        repo_b = _FakeRepo([{"index": "Second Fake Unique", "code": "cap", "lvl": "2", "lvl req": "2"}])

        svc_a = get_item_domain_service(repo_a)
        svc_b = get_item_domain_service(repo_b)

        self.assertIsNot(svc_a, svc_b)
        self.assertEqual(["unique|first-fake-unique"], [r["base_identity"] for r in svc_a.analyze()["unique"]])
        self.assertEqual(["unique|second-fake-unique"], [r["base_identity"] for r in svc_b.analyze()["unique"]])


if __name__ == "__main__":
    unittest.main()

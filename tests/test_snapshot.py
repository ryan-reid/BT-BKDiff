"""Tests for the locale-neutral table snapshot / typed row adapter layer.

Covers GitHub issue #120 acceptance criteria: parse-once-per-snapshot across
locales, provenance + content fingerprint + schema version, blank-vs-zero and
duplicate-row preservation, missing-table / optional-column handling, and
pilot-DTO parity with the legacy repository path.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from d2lib.repository import D2Repository
from d2lib.snapshot import (
    PILOT_KEY_COLUMNS,
    SCHEMA_VERSION,
    SourceSnapshot,
    TableRow,
    get_source_snapshot,
    parse_tsv_bytes,
    reset_source_snapshots,
)


def _write_tsv(root: Path, rel_path: str, headers, rows) -> Path:
    """Write a TSV file under ``root`` and return its absolute path."""
    path = root / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(str(h) for h in headers)]
    for row in rows:
        lines.append("\t".join(str(row.get(h, "")) for h in headers))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _make_repo(mod_dir: str, supp_dir: str = "", locale: str = "enUS") -> D2Repository:
    """Build a D2Repository without loading string catalogs (isolated + fast)."""
    repo = D2Repository.__new__(D2Repository)
    repo.mpq_path = os.path.abspath(mod_dir)
    repo.locale = locale
    repo.repo_root = os.path.abspath(mod_dir)
    repo.supplemental_path = os.path.abspath(supp_dir) if supp_dir else ""
    repo.strings = {}
    repo.exact_strings = {}
    repo.canonical_strings = {}
    repo.exact_canonical_strings = {}
    repo.fallback_to_en_keys = set()
    repo.excel_cache = {}
    repo.excel_sources = {}
    repo._snapshot_cache = None
    return repo


class TestParseTsv(unittest.TestCase):
    def test_blank_vs_zero_and_duplicate_rows_are_preserved(self):
        text = "code\tmin\tmax\ncap\t\t0\ncap\t0\t0\ncap\t\t5\n"
        headers, rows, malformed = parse_tsv_bytes(text.encode("utf-8"))

        self.assertEqual(("code", "min", "max"), headers)
        self.assertEqual(3, len(rows))
        self.assertEqual(0, malformed)

        # Blank is distinct from explicit zero.
        self.assertTrue(rows[0].is_blank("min"))
        self.assertFalse(rows[0].is_blank("max"))
        self.assertEqual("0", rows[0]["max"])
        self.assertEqual("", rows[0]["min"])

        # Duplicate rows are preserved in source order.
        self.assertEqual("0", rows[1]["min"])
        self.assertEqual("5", rows[2]["max"])

    def test_int_value_distinguishes_blank_and_unparseable(self):
        row = TableRow({"level": "12", "blank": "", "junk": "abc", "zero": "0"})
        self.assertEqual(12, row.int_value("level"))
        self.assertEqual(0, row.int_value("zero"))
        self.assertIsNone(row.int_value("blank"))
        self.assertIsNone(row.int_value("junk"))
        self.assertEqual(-1, row.int_value("blank", default=-1))

    def test_malformed_row_is_counted_but_row_content_is_kept(self):
        text = "code\tmin\ncap\t1\nhat\t2\t3\n"
        headers, rows, malformed = parse_tsv_bytes(text.encode("utf-8"))
        self.assertEqual(2, len(rows))
        self.assertEqual(1, malformed)


class TestSourceSnapshot(unittest.TestCase):
    def setUp(self):
        reset_source_snapshots()

    def tearDown(self):
        reset_source_snapshots()

    def test_missing_table_and_missing_optional_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mod"
            _write_tsv(root, "data/global/excel/armor.txt", ["code", "name"], [{"code": "cap", "name": "Cap"}])

            snap = SourceSnapshot(str(root))
            missing = snap.table("doesnotexist")
            self.assertFalse(missing.found)
            self.assertEqual([], missing.rows)
            self.assertEqual("", missing.fingerprint)
            self.assertEqual("", missing.source_path)

            # A column absent from the header reads back as "" (not KeyError).
            armor = snap.table("armor")
            self.assertIsNone(armor.rows[0].get("level"))
            self.assertEqual([""], armor.column("level"))
            self.assertNotIn("level", armor.headers)

    def test_parse_once_per_snapshot_and_shared_across_locales(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "mod"
            _write_tsv(mod, "data/global/excel/armor.txt", ["code", "name"], [{"code": "cap", "name": "Cap"}])
            _write_tsv(mod, "data/global/excel/weapons.txt", ["code", "name"], [{"code": "wnd", "name": "Wand"}])

            repo_en = _make_repo(str(mod), locale="enUS")
            repo_ko = _make_repo(str(mod), locale="koKR")
            repo_de = _make_repo(str(mod), locale="deDE")

            for repo in (repo_en, repo_ko, repo_de):
                self.assertEqual("cap", repo.get_excel_table("armor")[0]["code"])
                self.assertEqual("wnd", repo.get_excel_table("weapons")[0]["code"])

            snap = get_source_snapshot(str(mod))
            self.assertEqual(1, snap.read_counts["armor"])
            self.assertEqual(1, snap.parse_counts["armor"])
            self.assertEqual(1, snap.read_counts["weapons"])
            self.assertEqual(1, snap.parse_counts["weapons"])

    def test_locale_list_change_keeps_read_and_parse_counts_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "mod"
            _write_tsv(mod, "data/global/excel/armor.txt", ["code"], [{"code": "cap"}])

            snap = get_source_snapshot(str(mod))

            # Simulate building with one locale first, then three locales.
            for _locales in (["enUS"], ["enUS", "koKR", "deDE", "frFR"]):
                for loc in _locales:
                    _make_repo(str(mod), locale=loc).get_excel_table("armor")
                self.assertEqual(1, snap.read_counts["armor"])
                self.assertEqual(1, snap.parse_counts["armor"])

    def test_provenance_fingerprint_and_schema_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mod"
            path = _write_tsv(root, "data/global/excel/armor.txt", ["code"], [{"code": "cap"}])

            snap = SourceSnapshot(str(root))
            table = snap.table("armor")

            self.assertTrue(table.found)
            self.assertEqual(os.path.abspath(str(path)), table.source_path)
            self.assertEqual("mod", table.source_kind)
            self.assertEqual(SCHEMA_VERSION, table.schema_version)
            self.assertEqual(64, len(table.fingerprint))

            identity = table.identity()
            self.assertEqual(SCHEMA_VERSION, identity["schema_version"])
            self.assertEqual("armor", identity["table"])
            self.assertEqual(table.source_path, identity["source_path"])
            self.assertEqual(table.fingerprint, identity["fingerprint"])
            self.assertEqual(["code"], identity["header"])
            self.assertEqual(1, identity["row_count"])

    def test_content_change_triggers_reparse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mod"
            path = _write_tsv(root, "data/global/excel/armor.txt", ["code"], [{"code": "cap"}])
            snap = SourceSnapshot(str(root))

            first = snap.table("armor")
            first_fp = first.fingerprint

            # Rewrite with different content (size changes, forcing a stat miss).
            path.write_text("code\tname\ncap\tCap\n", encoding="utf-8")
            second = snap.table("armor")

            self.assertNotEqual(first_fp, second.fingerprint)
            self.assertEqual(["cap"], second.column("code"))
            self.assertEqual(2, snap.parse_counts["armor"])
            self.assertEqual(2, snap.read_counts["armor"])

    def test_empty_mod_file_falls_through_to_supplemental(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "mod"
            supp = Path(tmp) / "supp"
            # Mod file exists but has no data rows; legacy behavior falls through.
            _write_tsv(mod, "data/global/excel/armor.txt", ["code", "name"], [])
            supp_path = _write_tsv(supp, "global/excel/armor.txt", ["code", "name"], [{"code": "cap", "name": "Cap"}])

            snap = SourceSnapshot(str(mod), str(supp))
            table = snap.table("armor")

            self.assertTrue(table.found)
            self.assertEqual("supplemental", table.source_kind)
            self.assertEqual(os.path.abspath(str(supp_path)), table.source_path)
            self.assertEqual("cap", table.rows[0]["code"])

    def test_registry_returns_same_instance(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIs(get_source_snapshot(tmp), get_source_snapshot(tmp))


class TestPilotDtoParity(unittest.TestCase):
    def setUp(self):
        reset_source_snapshots()

    def tearDown(self):
        reset_source_snapshots()

    def _seed_pilot_tables(self, root: Path):
        _write_tsv(root, "data/global/excel/armor.txt", ["name", "namestr", "code", "type", "level", "minac", "maxac"],
                   [{"name": "Cap", "namestr": "cap", "code": "cap", "type": "helm", "level": "1", "minac": "3", "maxac": "5"}])
        _write_tsv(root, "data/global/excel/weapons.txt", ["name", "code", "type", "mindam", "maxdam", "speed"],
                   [{"name": "Wand", "code": "wnd", "type": "wand", "mindam": "2", "maxdam": "4", "speed": "0"}])
        _write_tsv(root, "data/global/excel/misc.txt", ["name", "code", "type", "levelreq"],
                   [{"name": "Tal Rune", "code": "r07", "type": "rune", "levelreq": "17"}])
        _write_tsv(root, "data/global/excel/itemtypes.txt", ["ItemType", "Code", "Equiv1", "MaxSockets1"],
                   [{"ItemType": "Armor", "Code": "armo", "MaxSockets1": "4"}])
        _write_tsv(root, "data/global/excel/uniqueitems.txt", ["index", "code", "lvl", "prop1", "min1", "max1"],
                   [{"index": "Test Unique", "code": "wnd", "lvl": "10", "prop1": "str", "min1": "5", "max1": "5"}])
        _write_tsv(root, "data/global/excel/setitems.txt", ["index", "set", "item", "lvl req", "prop1", "min1", "max1"],
                   [{"index": "Test Set Item", "set": "Test Set", "item": "cap", "lvl req": "3", "prop1": "str", "min1": "2", "max1": "2"}])
        _write_tsv(root, "data/global/excel/sets.txt", ["index", "name", "version"],
                   [{"index": "Test Set", "name": "Test Set", "version": "0"}])
        _write_tsv(root, "data/global/excel/runes.txt", ["Name", "complete", "itype1", "Rune1"],
                   [{"Name": "Runeword4", "complete": "1", "itype1": "helm", "Rune1": "r07"}])
        _write_tsv(root, "data/global/excel/properties.txt", ["code", "func1", "stat1"],
                   [{"code": "str", "func1": "1", "stat1": "strength"}])
        _write_tsv(root, "data/global/excel/itemstatcost.txt", ["Stat", "descstrpos"],
                   [{"Stat": "strength", "descstrpos": "strModRedDmgPct"}])

    def test_adapter_and_snapshot_agree_for_all_pilot_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "mod"
            self._seed_pilot_tables(mod)
            repo = _make_repo(str(mod))

            for table_name, key_col in PILOT_KEY_COLUMNS.items():
                adapter_rows = repo.get_excel_table(table_name)
                snapshot = repo.get_table_snapshot(table_name)
                self.assertTrue(snapshot.found, table_name)
                self.assertEqual(key_col, snapshot.primary_key, table_name)
                self.assertEqual(
                    [dict(r) for r in adapter_rows],
                    [dict(r) for r in snapshot.as_dicts()],
                    table_name,
                )
                self.assertEqual(snapshot.source_path, repo.excel_sources[table_name])

    def test_pilot_dtos_preserve_concrete_gameplay_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "mod"
            self._seed_pilot_tables(mod)
            repo = _make_repo(str(mod))

            armor = repo.get_table_snapshot("armor")
            self.assertEqual("cap", armor.rows[0]["code"])
            self.assertEqual("3", armor.rows[0]["minac"])
            self.assertEqual("5", armor.rows[0]["maxac"])

            unique = repo.get_table_snapshot("uniqueitems")
            self.assertEqual("str", unique.rows[0]["prop1"])
            self.assertEqual("5", unique.rows[0]["min1"])

    def test_parse_identity_is_independent_of_translation_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "mod"
            self._seed_pilot_tables(mod)

            # Same source root, two locales: fingerprints and identities match.
            en = _make_repo(str(mod), locale="enUS").get_table_snapshot("armor")
            ko = _make_repo(str(mod), locale="koKR").get_table_snapshot("armor")
            self.assertEqual(en.fingerprint, ko.fingerprint)
            self.assertEqual(en.identity(), ko.identity())
            self.assertNotIn("locale", en.identity())


class TestLoadTsvCompatibility(unittest.TestCase):
    def setUp(self):
        reset_source_snapshots()

    def tearDown(self):
        reset_source_snapshots()

    def test_load_tsv_returns_plain_dict_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_tsv(Path(tmp), "armor.txt", ["code", "min"], [{"code": "cap", "min": "1"}])
            repo = _make_repo(tmp)
            rows = repo.load_tsv(str(path))
            self.assertEqual(1, len(rows))
            self.assertIsInstance(rows[0], dict)
            self.assertEqual("cap", rows[0]["code"])
            self.assertEqual("1", rows[0]["min"])

    def test_load_tsv_missing_file_returns_empty(self):
        repo = _make_repo(tempfile.gettempdir())
        self.assertEqual([], repo.load_tsv(os.path.join(tempfile.gettempdir(), "nope_missing_file.txt")))


if __name__ == "__main__":
    unittest.main()

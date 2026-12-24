import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from d2lib.services.comparison import ExcelComparisonService


class ExcelComparisonKeyTests(unittest.TestCase):
    def test_table_without_requested_key_falls_back_to_first_column(self):
        # treasureclassex-style table: no ``code`` column at all.
        new = [{"Treasure Class": "Act 1 H2H A", "Picks": "1"}, {"Treasure Class": "Act 1 H2H B", "Picks": "2"}]
        old = [{"Treasure Class": "Act 1 H2H A", "Picks": "3"}]
        diff = ExcelComparisonService.compare_tables(new, old, "code", "treasureclassex.txt")
        self.assertEqual("Treasure Class", diff["key_used"])
        self.assertEqual(["act 1 h2h b"], diff["added_rows"])
        self.assertEqual({"act 1 h2h a": {"Picks": {"bk_new": "1", "bt_old": "3"}}}, diff["modified_rows"])

    def test_duplicate_keys_are_compared_by_occurrence_instead_of_collapsing(self):
        new = [{"description": "Socket", "op": "1"}, {"description": "Socket", "op": "2"}, {"description": "", "op": "9"}]
        old = [{"description": "Socket", "op": "1"}, {"description": "Socket", "op": "5"}]
        diff = ExcelComparisonService.compare_tables(new, old, "description", "cubemain.txt")
        self.assertEqual([], diff["added_rows"])
        self.assertEqual({"socket#2": {"op": {"bk_new": "2", "bt_old": "5"}}}, diff["modified_rows"])

    def test_code_column_preferred_when_mapped_key_missing(self):
        new = [{"name": "Thing", "code": "abc", "x": "1"}]
        old = [{"name": "Thing", "code": "abc", "x": "2"}]
        diff = ExcelComparisonService.compare_tables(new, old, "missing", "misc.txt")
        self.assertEqual("code", diff["key_used"])
        self.assertIn("abc", diff["modified_rows"])


if __name__ == "__main__":
    unittest.main()

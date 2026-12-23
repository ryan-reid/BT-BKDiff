import os
import re
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.wiki.published_files import AUDIT_ONLY_DATA_FILES, prune_audit_files

WIKI_DIR = Path(__file__).resolve().parents[1] / "scripts" / "d2lib"


class PublishedFilesTest(unittest.TestCase):
    def test_no_page_asset_or_template_references_an_audit_only_file(self):
        sources = list((WIKI_DIR / "wiki_assets").glob("*.js")) + list((WIKI_DIR / "wiki_templates").glob("*.html"))
        for source in sources:
            text = source.read_text(encoding="utf-8")
            for name in AUDIT_ONLY_DATA_FILES:
                self.assertIsNone(
                    re.search(r"data/" + re.escape(name), text),
                    f"{source.name} loads {name}; it must stay in the published site",
                )

    def test_prune_removes_only_listed_files(self):
        with tempfile.TemporaryDirectory() as root:
            for data_dir in ("data", "compare-bt/data"):
                os.makedirs(os.path.join(root, data_dir))
                for name in ("items.json", "references-affixes.json", "item-history.json"):
                    Path(root, data_dir, name).write_text("{}", encoding="utf-8")
            removed = prune_audit_files(root)
            self.assertEqual(sorted(removed), [
                "compare-bt/data/item-history.json",
                "compare-bt/data/references-affixes.json",
                "data/item-history.json",
                "data/references-affixes.json",
            ])
            self.assertTrue(Path(root, "data", "items.json").is_file())


if __name__ == "__main__":
    unittest.main()

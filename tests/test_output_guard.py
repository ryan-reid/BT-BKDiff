import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from d2lib.wiki.output_guard import OUTPUT_MARKER, UnsafeOutputDirError
from d2lib.wiki.renderers import WikiOutputWriter


class OutputGuardTests(unittest.TestCase):
    def test_refuses_foreign_non_empty_directory_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "notes.txt").write_text("mine", encoding="utf-8")
            with self.assertRaises(UnsafeOutputDirError):
                WikiOutputWriter(tmp)
            self.assertTrue(Path(tmp, "notes.txt").exists())

    def test_refuses_directory_with_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".git").mkdir()
            with self.assertRaises(UnsafeOutputDirError):
                WikiOutputWriter(tmp)

    def test_empty_directory_is_cleaned_and_marked_then_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "wiki")
            writer = WikiOutputWriter(out)
            writer.write_text("index.html", "a")
            writer.write_text("old/page.html", "b")
            writer.remove_stale_files()
            self.assertTrue(Path(out, OUTPUT_MARKER).exists())

            writer = WikiOutputWriter(out)
            writer.write_text("index.html", "a")
            writer.remove_stale_files()
            self.assertTrue(Path(out, "index.html").exists())
            self.assertFalse(Path(out, "old").exists())

    def test_legacy_build_without_marker_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "index.html").write_text("old build", encoding="utf-8")
            Path(tmp, "stale.html").write_text("x", encoding="utf-8")
            writer = WikiOutputWriter(tmp)
            writer.write_text("index.html", "new")
            writer.remove_stale_files()
            self.assertFalse(Path(tmp, "stale.html").exists())


if __name__ == "__main__":
    unittest.main()

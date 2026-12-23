import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.wiki.search_index import build_search_entries, index_rows, localized_names


PAYLOADS = {
    "items": {"families": {"unique": [{"name_key": "Windforce", "fallback_name": "Windforce"}]}},
    "sets": {"sets": [{
        "anchor": "aldurs-beacon", "name_key": "Aldur's Beacon", "fallback_name": "Aldur's Beacon",
        "members": [{"name_key": "Aldur's Advance", "fallback_name": "Aldur's Advance"}],
    }]},
    "runewords": {"runewords": [{"name_key": "Runeword33", "fallback_name": "Enigma"}]},
    "bases": {"families": [{"members": [{"name_key": "pa4", "fallback_name": "Aerin Shield"}]}]},
    "gems": {"groups": [{"members": [{"name_key": "r30", "fallback_name": "\u2022\u2022\u2022Ber Rune (30)\u2022\u2022\u2022"}]}]},
    "skills": {"classes": [{
        "class_slug": "sorceress", "name_key": "class.sor", "fallback_name": "Sorceress",
        "skills": [{"slug": "frozen-orb", "name_key": "skillname64", "fallback_name": "Frozen Orb"}],
    }]},
    "bestiary": {"monsters": [{"name_key": "baal"}, {"name_key": "baal"}]},
    "areas": {"areas": [{"name_key": "Rift Level 3"}]},
}


class SearchIndexTest(unittest.TestCase):
    def test_entries_cover_each_section_with_target_urls(self):
        rows = {row[0]: row for row in index_rows(build_search_entries(PAYLOADS))}
        self.assertEqual(rows["unique:Windforce"][2], "items/?q=")
        self.assertEqual(rows["set:aldurs-beacon"][2], "sets/#aldurs-beacon")
        self.assertEqual(rows["set_item:Aldur's Advance"][2], "sets/#aldurs-beacon")
        self.assertEqual(rows["runeword:Runeword33"][2], "runewords/?q=")
        self.assertEqual(rows["base:pa4"][2], "bases/?q=")
        self.assertEqual(rows["class:sorceress"][2], "classes/sorceress/")
        self.assertEqual(rows["skill:sorceress/frozen-orb"][2], "classes/sorceress/#frozen-orb")
        self.assertEqual(rows["area:Rift Level 3"][2], "areas/?q=")
        self.assertEqual(sum(1 for key in rows if key.startswith("monster:")), 1, "duplicate rows collapse")

    def test_names_resolve_through_section_packs_and_drop_bullets(self):
        entries = build_search_entries(PAYLOADS)
        names = localized_names(entries, {
            "items": {"Runeword33": "수수께끼"},
            "misc": {"r30": "\u2022\u2022\u2022베르 룬 (30)\u2022\u2022\u2022"},
            "bestiary": {"baal": "바알"},
        })
        self.assertEqual(names["runeword:Runeword33"], "수수께끼")
        self.assertEqual(names["gem:r30"], "베르 룬 (30)")
        self.assertEqual(names["monster:baal"], "바알")
        self.assertEqual(names["unique:Windforce"], "Windforce", "falls back to the English name")


if __name__ == "__main__":
    unittest.main()

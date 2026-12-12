"""Tests for the locale-neutral skill/class domain layer (wiki pipeline 2/6)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from d2lib.domain.skills import (
    get_skill_domain_service,
    reset_skill_domain_cache,
    skill_domain_analysis_calls,
)
from d2lib.repository import D2Repository, get_charstats_class_rows


def _retail() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "retail"


def _retail_available() -> bool:
    return (_retail() / "global" / "excel" / "skills.txt").is_file()


class TestSkillDomain(unittest.TestCase):
    def setUp(self):
        reset_skill_domain_cache()

    def tearDown(self):
        reset_skill_domain_cache()

    def test_skills_by_class_is_locale_neutral_and_cached_once(self):
        if not _retail_available():
            self.skipTest("pinned retail data not available")
        retail = str(_retail())
        en = D2Repository(retail, locale="enUS")
        ko = D2Repository(retail, locale="koKR")
        de = D2Repository(retail, locale="deDE")

        rec_en = get_skill_domain_service(en).analyze()
        rec_ko = get_skill_domain_service(ko).analyze()
        rec_de = get_skill_domain_service(de).analyze()

        self.assertIs(get_skill_domain_service(en), get_skill_domain_service(ko))
        self.assertEqual(rec_en, rec_ko)
        self.assertEqual(rec_en, rec_de)
        self.assertEqual(1, skill_domain_analysis_calls())

    def test_class_codes_and_grouping_match_source_tables(self):
        if not _retail_available():
            self.skipTest("pinned retail data not available")
        retail = str(_retail())
        repo = D2Repository(retail, locale="enUS")
        records = get_skill_domain_service(repo).analyze()

        expected_classes = [
            str(row.get("class", "")).strip()[:3].casefold()
            for row in get_charstats_class_rows(repo)
        ]
        self.assertEqual(expected_classes, records["class_codes"])

        # skills_by_class must group every non-expansion skill by its charclass,
        # preserving source order.
        grouped = {}
        for row in repo.get_excel_table("skills"):
            name = str(row.get("skill", "")).strip()
            if not name or name.casefold() == "expansion":
                continue
            cc = str(row.get("charclass", "")).strip().lower()
            if cc:
                grouped.setdefault(cc, []).append(name)
        self.assertEqual(grouped, records["skills_by_class"])

        # Every class code has at least one skill.
        for cc in records["class_codes"]:
            self.assertIn(cc, records["skills_by_class"], cc)
            self.assertTrue(records["skills_by_class"][cc], cc)

    def test_rootless_fake_repos_do_not_collide_in_cache(self):
        class _FakeRepo:
            def __init__(self, skill_name):
                self._tables = {
                    "charstats": [{"class": "Amazon", "StrClassOnly": "ama"}],
                    "skills": [{"skill": skill_name, "*Id": "6", "charclass": "ama"}],
                }

            def get_excel_table(self, table_name):
                return list(self._tables.get(table_name, []))

        repo_a = _FakeRepo("Fake Arrow")
        repo_b = _FakeRepo("Fake Bolt")

        svc_a = get_skill_domain_service(repo_a)
        svc_b = get_skill_domain_service(repo_b)

        self.assertIsNot(svc_a, svc_b)
        self.assertEqual({"ama": ["Fake Arrow"]}, svc_a.analyze()["skills_by_class"])
        self.assertEqual({"ama": ["Fake Bolt"]}, svc_b.analyze()["skills_by_class"])


if __name__ == "__main__":
    unittest.main()

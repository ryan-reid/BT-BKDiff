"""Tests for the 3-layer Skills & Class Trees vertical slice."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))

from d2lib.data.skills import load_skills_tables, resolve_skills_strings
from d2lib.domain.skills import compare_skills
from d2lib.repository import D2Repository
from d2lib.services.skills import SkillAnalyzerService
from d2lib.wiki.generator import WikiContentBuilder
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.mediawiki import MediaWikiRenderer
from d2lib.wiki.renderers import HtmlWikiRenderer


def _write_tsv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(headers)]
    lines.extend("\t".join(row) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_strings(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def _build_fixture_repo(root: Path, *, mod: bool) -> None:
    excel = root / "data" / "global" / "excel"
    _write_tsv(
        excel / "charstats.txt",
        ["class", "StrSkillTab1", "StrSkillTab2", "StrSkillTab3"],
        [
            ["Paladin", "StrSklTabItem3", "StrSklTabItem2", "StrSklTabItem1"],
        ],
    )
    _write_tsv(
        excel / "skills.txt",
        [
            "skill", "charclass", "skilldesc", "srvdofunc", "srvmissile",
            "reqlevel", "maxlvl", "mana", "lvlmana", "manashift", "EType",
            "EMin", "EMinLev1", "EMinLev2", "EMinLev3", "EMinLev4", "EMinLev5",
            "EMax", "EMaxLev1", "EMaxLev2", "EMaxLev3", "EMaxLev4", "EMaxLev5",
            "HitShift", "EDmgSymPerCalc", "Param1", "*Param1 desc",
        ],
        [
            [
                "Holy Bolt", "pal", "holy bolt", "1", "holybolt",
                "6", "20", "2" if mod else "4", "0", "8", "mag",
                "16" if mod else "8", "4", "4", "6", "6", "8",
                "24" if mod else "12", "5", "5", "7", "7", "9",
                "8", "skill('Blessed Hammer'.blvl) * par1", "50" if mod else "25", "Synergy Magic Bonus",
            ],
            [
                "Blessed Hammer", "pal", "blessed hammer", "1", "blessedhammer",
                "18", "20", "5", "0", "8", "mag",
                "12", "4", "4", "4", "4", "4",
                "16", "4", "4", "4", "4", "4",
                "8", "", "", "",
            ],
        ],
    )
    _write_tsv(
        excel / "skilldesc.txt",
        [
            "skilldesc", "SkillPage", "str name", "str short", "str long",
            "descline1", "desctexta1", "desccalca1", "desccalcb1",
            "dsc3line1", "dsc3texta1", "dsc3textb1", "dsc3calca1",
        ],
        [
            [
                "holy bolt", "3", "Skillname102", "SkillSD102", "SkillLD102",
                "3", "StrSkill1", "enma", "exma",
                "76", "SkillSynDamage", "Blessed Hammer", "par1",
            ],
            [
                "blessed hammer", "3", "Skillname112", "SkillSD112", "SkillLD112",
                "3", "StrSkill1", "enma", "exma",
                "", "", "", "",
            ],
        ],
    )
    _write_tsv(
        excel / "missiles.txt",
        ["Missile", "Range", "SrcDamage", "HitFlags", "ResultFlags"],
        [
            ["holybolt", "50" if mod else "35", "128", "0", "0"],
            ["blessedhammer", "40", "128", "0", "0"],
        ],
    )
    _write_tsv(excel / "states.txt", ["state"], [["none"]])
    _write_tsv(excel / "itemstatcost.txt", ["Stat"], [["maxhp"]])
    _write_tsv(excel / "monstats.txt", ["Id"], [["skeleton1"]])
    _write_tsv(excel / "monstats2.txt", ["Id"], [["skeleton1"]])
    _write_tsv(excel / "monprop.txt", ["Id"], [["none"]])
    _write_tsv(excel / "pettype.txt", ["pet type"], [["none"]])
    _write_tsv(excel / "properties.txt", ["code"], [["ac"]])
    _write_tsv(excel / "itemtypes.txt", ["Code", "ItemType"], [["swor", "Sword"]])
    _write_tsv(excel / "monlvl.txt", ["Level", "HP"], [["1", "100"]])
    _write_tsv(excel / "weapons.txt", ["name", "code", "type", "HitClass"], [["Short Sword", "ssd", "swor", "1hss"]])

    strings_dir = root / "data" / "local" / "lng" / "strings"
    _write_strings(strings_dir / "skills.json", [
        {"Key": "Skillname102", "enUS": "Holy Bolt", "koKR": "신성한 빛줄기"},
        {"Key": "SkillSD102", "enUS": "Holy magic bolt", "koKR": "신성한 마법 빛줄기"},
        {"Key": "SkillLD102", "enUS": "Fires a bolt of holy energy.", "koKR": "신성한 빛줄기를 발사합니다."},
        {"Key": "Skillname112", "enUS": "Blessed Hammer", "koKR": "축복받은 망치"},
        {"Key": "SkillSD112", "enUS": "Magic hammer", "koKR": "마법 망치"},
        {"Key": "SkillLD112", "enUS": "Summons an ethereal hammer.", "koKR": "망치를 소환합니다."},
        {"Key": "SkillSynDamage", "enUS": "+%d%% Magic Damage per Level", "koKR": "레벨당 마법 피해 +%d%%"},
        {"Key": "StrSkill1", "enUS": "Magic Damage: %d-%d", "koKR": "마법 피해: %d-%d"},
        {"Key": "StrSklTabItem3", "enUS": "+%d to Combat Skills", "koKR": "전투 기술 +%d"},
        {"Key": "StrSklTabItem2", "enUS": "+%d to Offensive Auras", "koKR": "공격 오라 +%d"},
        {"Key": "StrSklTabItem1", "enUS": "+%d to Defensive Auras", "koKR": "방어 오라 +%d"},
    ])
    _write_strings(strings_dir / "ui.json", [
        {"Key": "Paladin", "enUS": "Paladin", "koKR": "성기사"},
        {"Key": "strChrMagStr", "enUS": "Magic", "koKR": "마법"},
    ])


class TestSkillsSlice(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="skills_slice_"))
        self.mod_dir = self.root / "mod"
        self.base_dir = self.root / "retail"
        self.out_en = self.root / "out_en"
        self.out_ko = self.root / "out_ko"
        _build_fixture_repo(self.mod_dir, mod=True)
        _build_fixture_repo(self.base_dir, mod=False)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_compare_skills_is_locale_neutral(self) -> None:
        repo_en = D2Repository(str(self.mod_dir), locale="enUS")
        base_en = D2Repository(str(self.base_dir), locale="enUS")
        repo_ko = D2Repository(str(self.mod_dir), locale="koKR")
        base_ko = D2Repository(str(self.base_dir), locale="koKR")

        an_en = SkillAnalyzerService(repo_en, self_only=True)
        an_ko = SkillAnalyzerService(repo_ko, self_only=True)
        cls_en, _ = an_en.extract_classic_effects_and_labels()
        cls_ko, _ = an_ko.extract_classic_effects_and_labels()

        rep_en = compare_skills(load_skills_tables(repo_en), load_skills_tables(base_en), classic_by_skill=cls_en, calc_analyzer=an_en)
        rep_ko = compare_skills(load_skills_tables(repo_ko), load_skills_tables(base_ko), classic_by_skill=cls_ko, calc_analyzer=an_ko)

        payload_en = rep_en.to_dict()
        payload_ko = rep_ko.to_dict()
        self.assertEqual(payload_en, payload_ko)

        serialized = json.dumps(payload_en)
        self.assertNotIn("성기사", serialized)
        self.assertNotIn("신성한 빛줄기", serialized)

        pal = payload_en["classes"][0]
        self.assertEqual("pal", pal["class_id"])
        hb = next(s for s in pal["skills"] if s["slug"] == "holy-bolt")
        self.assertEqual("modified", hb["display_status"])
        self.assertIsNotNone(hb["damage"])
        self.assertTrue(any(r["key"] == "mana" and r["old"] == "2" or r["new"] == "2" for r in hb["facts"]))
        self.assertTrue(any(r["key"] == "par1" and r["old"] == "25" and r["new"] == "50" for r in hb["formula_rows"]))
        self.assertGreater(len(hb["classic_effects"]), 0)

    def test_resolve_skills_strings_handles_koKR(self) -> None:
        repo_ko = D2Repository(str(self.mod_dir), locale="koKR")
        base_ko = D2Repository(str(self.base_dir), locale="koKR")
        an_ko = SkillAnalyzerService(repo_ko, self_only=True)
        cls_ko, eff_labels = an_ko.extract_classic_effects_and_labels()
        report = compare_skills(load_skills_tables(repo_ko), load_skills_tables(base_ko), classic_by_skill=cls_ko, calc_analyzer=an_ko)

        strings = resolve_skills_strings(
            repo_ko,
            report.string_keys,
            tooltip_keys=report.tooltip_keys,
            class_records=report.class_records,
            element_codes=report.element_codes,
            synergy_effect_specs=report.synergy_effect_specs,
            classic_effect_labels=eff_labels,
            string_fallbacks=dict(report.string_fallbacks),
            fallback_repos=(base_ko,),
        )

        self.assertEqual("성기사", strings["class.pal"])
        self.assertEqual("전투 기술", strings["tab.pal.1"])
        self.assertEqual("신성한 빛줄기", strings["Skillname102"])
        self.assertEqual("신성한 빛줄기를 발사합니다.", strings["tt:SkillLD102"])
        self.assertEqual("마법", strings["elem.mag"])
        self.assertIn("레벨당 마법 피해 +50%", strings.values())
        self.assertEqual("마법 피해", strings["eff:holy-bolt:1"])

    def test_generator_writes_skills_json_slotted_page_parity_and_mediawiki(self) -> None:
        def _build(out_dir: Path, locale: str):
            builder = WikiContentBuilder(
                "",
                "",
                str(out_dir),
                game_data_dir=str(self.mod_dir),
                retail_data_dir=str(self.base_dir),
                locale=locale,
            )
            builder._repo = D2Repository(str(self.mod_dir), locale=locale)
            builder._retail_repo = D2Repository(str(self.base_dir), locale=locale)
            builder._translator = WikiTranslator(locale, repo=builder._repo)
            entries, payload, s_strings, s_json = builder._write_skills_pages()
            builder._write_page(
                title=f"Classes | {builder.new_label} Data Wiki",
                output_path="classes/index.html",
                template_name="classes_index.html",
                category="index",
                source_files=[],
                classes=entries,
                skills_data_url="data/skills.json",
                skills_data=payload,
                skills_strings=s_strings,
                skills_strings_json=s_json,
            )
            return builder

        builder_en = _build(self.out_en, "enUS")
        builder_ko = _build(self.out_ko, "koKR")

        files_en = {df["relative_path"]: df["content"] for df in builder_en.site["data_files"]}
        files_ko = {df["relative_path"]: df["content"] for df in builder_ko.site["data_files"]}
        self.assertEqual(json.loads(files_en["data/skills.json"]), json.loads(files_ko["data/skills.json"]))

        locale_ko = json.loads(files_ko["assets/locales/skills/koKR.json"])
        self.assertEqual("성기사", locale_ko["class.pal"])
        self.assertEqual(locale_ko, builder_ko.site["domain_strings"]["skills"])

        packed_en = dict(HtmlWikiRenderer().render_packed_pages(builder_en.site, primary=True))
        packed_ko = dict(HtmlWikiRenderer().render_packed_pages(builder_ko.site, primary=False))
        for p_path in ("classes/index.html", "classes/paladin/index.html", "classes/paladin/cards/index.html"):
            self.assertIn(p_path, packed_en)
            self.assertIsNotNone(packed_en[p_path].html)
            self.assertIsNone(packed_ko[p_path].html)
            self.assertEqual(set(packed_en[p_path].values), set(packed_ko[p_path].values), msg=p_path)

        renderer = MediaWikiRenderer()
        compact_dto = next(p for p in builder_en.site["pages"] if p["output_path"] == "classes/paladin/index.html")
        cards_dto = next(p for p in builder_en.site["pages"] if p["output_path"] == "classes/paladin/cards/index.html")
        self.assertIn("== Holy Bolt ==", renderer.render_page(compact_dto, builder_en.site))
        self.assertIn("== Holy Bolt ==", renderer.render_page(cards_dto, builder_en.site))


if __name__ == "__main__":
    unittest.main()

"""Tests for the 3-layer Bases vertical slice (Backend -> Business -> Presentation)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))

from d2lib.data.bases import load_bases_tables, resolve_bases_strings
from d2lib.domain.bases import BLUNT_INHERENT_MODS, compare_bases, fx_key_for_mods
from d2lib.repository import D2Repository
from d2lib.services.item_types import ItemTypeTaxonomy
from d2lib.services.resolver import PropertyResolverService, resolve_property_sequence
from d2lib.wiki.generator import WikiContentBuilder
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
        excel / "itemtypes.txt",
        ["ItemType", "Code", "Equiv1", "Equiv2", "StorePage", "UICategory", "Class", "StaffMods", "MaxSockets1", "MaxSockets2", "MaxSockets3"],
        [
            ["Armor", "armo", "", "", "armo", "armor", "", "", "2", "3", "4"],
            ["Helm", "helm", "armo", "", "armo", "hlms", "", "", "2", "2", "3"],
            ["Primal Helm", "phlm", "helm", "", "armo", "hlms", "bar", "bar", "2", "3", "3"],
            ["Weapons", "weap", "", "", "weap", "weap", "", "", "3", "4", "6"],
            ["Blunt", "blun", "weap", "", "weap", "mace", "", "", "3", "4", "6"],
            ["Hammer", "hamm", "blun", "", "weap", "mace", "", "", "3", "4", "6"],
        ],
    )
    _write_tsv(
        excel / "charstats.txt",
        ["class"],
        [["Amazon"], ["Sorceress"], ["Necromancer"], ["Paladin"], ["Barbarian"], ["Druid"], ["Assassin"]],
    )
    armor_rows = [
        ["Cap", "cap", "cap", "armo", "cap", "xap", "uap", "invcap", "1", "1", "0", "3", "5", "1", "20", "0", "2", "0"],
        ["War Hat", "xap", "xap", "armo", "cap", "xap", "uap", "invcap", "1", "22", "20", "45" if mod else "35", "55", "2", "20", "0", "2", "900"],
        ["Jawbone Cap", "fhl", "fhl", "phlm", "fhl", "", "", "invfhl", "1", "33", "25", "10", "15", "3", "35", "10", "3", "0"],
    ]
    _write_tsv(
        excel / "armor.txt",
        ["name", "namestr", "code", "type", "normcode", "ubercode", "ultracode", "invfile", "spawnable", "level", "levelreq", "minac", "maxac", "reqstr", "durability", "magic lvl", "gemsockets", "auto prefix"],
        armor_rows,
    )
    weapon_rows = [
        ["Maul", "mac", "mac", "hamm", "mac", "7ma", "", "invmac", "1", "21", "15", "60", "30", "43", "10", "1", "0", "6", "10", "1", "6"],
        ["Thunder Maul", "7ma", "7ma", "hamm", "mac", "7ma", "", "inv7ma", "1", "85", "65", "100", "55" if mod else "33", "255" if mod else "180", "20", "1", "0", "0", "0", "0", "6"],
    ]
    _write_tsv(
        excel / "weapons.txt",
        ["name", "namestr", "code", "type", "normcode", "ubercode", "ultracode", "invfile", "spawnable", "level", "levelreq", "reqstr", "2handmindam", "2handmaxdam", "speed", "2handed", "1or2handed", "mindam", "maxdam", "magic lvl", "gemsockets"],
        weapon_rows,
    )
    _write_tsv(
        excel / "automagic.txt",
        ["group", "itype1", "etype1", "mod1code", "mod1param", "mod1min", "mod1max"],
        [
            ["900", "armo", "", "ac%", "", "10", "20"],
            ["900", "armo", "", "ac%", "", "21", "40"],
        ],
    )
    _write_tsv(
        excel / "qualityitems.txt",
        ["armor", "weapon", "mod1code", "mod1param", "mod1min", "mod1max", "mod2code", "mod2param", "mod2min", "mod2max"],
        [
            ["1", "0", "ac%", "", "5", "15", "", "", "", ""],
            ["0", "1", "dmg%", "", "5", "15", "", "", "", ""],
        ],
    )
    _write_tsv(
        excel / "properties.txt",
        ["code", "func1", "stat1"],
        [
            ["ac%", "1", "item_armor_percent"],
            ["dmg%", "1", "item_maxdamage_percent"],
        ],
    )
    _write_tsv(
        excel / "itemstatcost.txt",
        ["Stat", "descfunc", "descval", "descstrpos", "descstrneg", "descstr2"],
        [
            ["item_armor_percent", "4", "1", "ModStr1c", "ModStr1c", ""],
            ["item_maxdamage_percent", "4", "1", "ModStr1a", "ModStr1a", ""],
        ],
    )

    strings_dir = root / "data" / "local" / "lng" / "strings"
    _write_strings(strings_dir / "item-names.json", [
        {"Key": "cap", "enUS": "Cap", "koKR": "모자"},
        {"Key": "xap", "enUS": "War Hat", "koKR": "워 햇"},
        {"Key": "fhl", "enUS": "Jawbone Cap", "koKR": "죠본 캡"},
        {"Key": "mac", "enUS": "Maul", "koKR": "마울"},
        {"Key": "7ma", "enUS": "Thunder Maul", "koKR": "선더 마울"},
    ])
    _write_strings(strings_dir / "item-modifiers.json", [
        {"Key": "ModStr1c", "enUS": "Enhanced Defense", "koKR": "방어력 증가"},
        {"Key": "ModStr1a", "enUS": "Enhanced Damage", "koKR": "피해 증가"},
        {"Key": "ModStr4f", "enUS": "%+d%% Damage to Undead", "koKR": "언데드에게 주는 피해 %+d%%"},
    ])
    _write_strings(strings_dir / "ui.json", [
        {"Key": "armor", "enUS": "Armor", "koKR": "방어구"},
        {"Key": "StrGemX3", "enUS": "Weapons:", "koKR": "무기:"},
        {"Key": "hlms", "enUS": "Helms", "koKR": "투구"},
        {"Key": "mace", "enUS": "Maces", "koKR": "철퇴"},
        {"Key": "Barbarian", "enUS": "Barbarian", "koKR": "야만용사"},
        {"Key": "LootFilterNormalQuality", "enUS": "Normal", "koKR": "보통"},
        {"Key": "LootFilterExceptionalQuality", "enUS": "Exceptional", "koKR": "특급"},
        {"Key": "LootFilterEliteQuality", "enUS": "Elite", "koKR": "정예"},
    ])


class TestBasesSlice(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="bases_slice_"))
        self.mod_dir = self.root / "mod"
        self.base_dir = self.root / "retail"
        self.out_en = self.root / "out_en"
        self.out_ko = self.root / "out_ko"
        _build_fixture_repo(self.mod_dir, mod=True)
        _build_fixture_repo(self.base_dir, mod=False)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_compare_bases_is_locale_neutral(self) -> None:
        repo_en = D2Repository(str(self.mod_dir), locale="enUS")
        base_en = D2Repository(str(self.base_dir), locale="enUS")
        repo_ko = D2Repository(str(self.mod_dir), locale="koKR")
        base_ko = D2Repository(str(self.base_dir), locale="koKR")

        payload_en = compare_bases(load_bases_tables(repo_en), load_bases_tables(base_en)).to_dict()
        payload_ko = compare_bases(load_bases_tables(repo_ko), load_bases_tables(base_ko)).to_dict()

        self.assertEqual(payload_en, payload_ko)
        self.assertEqual(1, payload_en["schema_version"])
        serialized = json.dumps(payload_en)
        self.assertNotIn("모자", serialized)
        self.assertNotIn("선더 마울", serialized)
        self.assertEqual(["normal", "exceptional"], payload_en["filters"]["tier_keys"])
        self.assertEqual([10, 20], payload_en["filters"]["speeds"])
        self.assertEqual(["bar"], payload_en["filters"]["class_codes"])

    def test_resolve_bases_strings_handles_koKR_and_blunt_undead_fallback(self) -> None:
        repo_ko = D2Repository(str(self.mod_dir), locale="koKR")
        base_ko = D2Repository(str(self.base_dir), locale="koKR")
        report = compare_bases(load_bases_tables(repo_ko), load_bases_tables(base_ko))
        resolver = PropertyResolverService(repo_ko)
        taxonomy = ItemTypeTaxonomy(repo_ko)

        all_types = {
            c
            for fam in report.families
            for m in fam.members
            for c in (m.type_code, *m.visible_type_codes)
            if c
        }
        strings = resolve_bases_strings(
            repo_ko,
            report.string_keys,
            type_codes=all_types,
            loot_category_specs=report.loot_category_specs,
            fx_specs=report.fx_specs,
            resolve_props=lambda raw: [
                dto["resolved_text"]
                for dto in resolve_property_sequence(resolver, raw)
                if dto.get("resolved_text")
            ],
            resolve_type_label=taxonomy.label,
            fallback_repos=(base_ko,),
        )

        self.assertEqual("모자", strings["cap"])
        self.assertEqual("선더 마울", strings["7ma"])
        self.assertEqual("보통", strings["tier.normal"])
        self.assertEqual("특급", strings["tier.exceptional"])
        self.assertEqual("정예", strings["tier.elite"])
        self.assertEqual("방어구", strings["group.armor"])
        self.assertEqual("무기", strings["group.weapons"])
        self.assertEqual("야만용사", strings["class.bar"])
        self.assertEqual("투구", strings["loot.hlms"])
        self.assertEqual("철퇴", strings["loot.mace"])
        blunt_key = fx_key_for_mods(BLUNT_INHERENT_MODS)
        self.assertEqual("언데드에게 주는 피해 +50%", strings[blunt_key])

    def test_generator_writes_bases_json_slotted_page_parity_and_mediawiki(self) -> None:
        def _build(out_dir: Path, locale: str):
            builder = WikiContentBuilder("", "", str(out_dir), game_data_dir=str(self.mod_dir), retail_data_dir=str(self.base_dir), locale=locale)
            builder._repo = D2Repository(str(self.mod_dir), locale=locale)
            builder._retail_repo = D2Repository(str(self.base_dir), locale=locale)
            builder._taxonomy = ItemTypeTaxonomy(builder._repo)
            builder._history = {"items": {}}
            builder._history_aliases = {}
            builder._write_bases_pages()
            return builder

        builder_en = _build(self.out_en, "enUS")
        builder_ko = _build(self.out_ko, "koKR")

        files_en = {df["relative_path"]: df["content"] for df in builder_en.site["data_files"]}
        files_ko = {df["relative_path"]: df["content"] for df in builder_ko.site["data_files"]}
        data_en = json.loads(files_en["data/bases.json"])
        data_ko = json.loads(files_ko["data/bases.json"])
        self.assertEqual(data_en, data_ko)

        locale_ko = json.loads(files_ko["assets/locales/bases/koKR.json"])
        self.assertEqual("선더 마울", locale_ko["7ma"])
        self.assertEqual(locale_ko, builder_ko.site["domain_strings"]["bases"])

        packed_en = dict(HtmlWikiRenderer().render_packed_pages(builder_en.site, primary=True))
        packed_ko = dict(HtmlWikiRenderer().render_packed_pages(builder_ko.site, primary=False))
        self.assertIn("bases/index.html", packed_en)
        self.assertIsNotNone(packed_en["bases/index.html"].html)
        self.assertIsNone(packed_ko["bases/index.html"].html)
        self.assertEqual(set(packed_en["bases/index.html"].values), set(packed_ko["bases/index.html"].values))

        bases_dto = next(p for p in builder_en.site["pages"] if p["output_path"] == "bases/index.html")
        wiki_text = MediaWikiRenderer().render_page(bases_dto, builder_en.site)
        self.assertIn("== Maul ==", wiki_text)
        self.assertIn("| Thunder Maul || Hammer || Exceptional || 65 || 6 || 20", wiki_text)


if __name__ == "__main__":
    unittest.main()

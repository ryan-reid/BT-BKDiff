"""Tests for the 3-layer Items (Uniques, Sets, Runewords) vertical slice."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))

from d2lib.data.items import load_items_tables, resolve_items_strings
from d2lib.domain.items import collapse_raw_props_pure, compare_items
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
            ["Shield", "shld", "armo", "", "armo", "shld", "", "", "2", "3", "4"],
            ["Weapons", "weap", "", "", "weap", "weap", "", "", "3", "4", "6"],
            ["Sword", "swor", "weap", "", "weap", "swor", "", "", "3", "4", "6"],
            ["Ring", "ring", "", "", "", "ring", "", "", "0", "0", "0"],
            ["Jewel", "jewl", "", "", "", "jewl", "", "", "0", "0", "0"],
            ["Runes", "rune", "", "", "", "rune", "", "", "0", "0", "0"],
        ],
    )
    _write_tsv(
        excel / "armor.txt",
        ["name", "namestr", "code", "type", "normcode", "ubercode", "ultracode", "invfile", "spawnable", "level", "levelreq", "minac", "maxac", "reqstr", "durability", "magic lvl", "gemsockets"],
        [
            ["Cap", "cap", "cap", "helm", "cap", "xap", "uap", "invcap", "1", "1", "0", "3", "5", "1", "20", "0", "2"],
            ["Small Shield", "sml", "sml", "shld", "sml", "", "", "invsml", "1", "5", "0", "8", "10", "22", "16", "0", "2"],
        ],
    )
    _write_tsv(
        excel / "weapons.txt",
        ["name", "namestr", "code", "type", "normcode", "ubercode", "ultracode", "invfile", "spawnable", "level", "levelreq", "reqstr", "mindam", "maxdam", "2handmindam", "2handmaxdam", "speed", "2handed", "1or2handed", "magic lvl", "gemsockets"],
        [
            ["Long Sword", "lsd", "lsd", "swor", "lsd", "", "", "invlsd", "1", "20", "15", "55", "3", "19", "0", "0", "-10", "0", "0", "0", "4"],
        ],
    )
    _write_tsv(
        excel / "misc.txt",
        ["name", "namestr", "code", "type", "invfile", "spawnable", "level", "levelreq"],
        [
            ["Ring", "rin", "rin", "ring", "invrin", "1", "1", "0"],
            ["Jewel", "jew", "jew", "jewl", "invjew", "1", "1", "0"],
            ["El Rune", "r01", "r01", "rune", "invr01", "1", "11", "11"],
            ["Eld Rune", "r02", "r02", "rune", "invr02", "1", "11", "11"],
        ],
    )
    _write_tsv(
        excel / "gems.txt",
        [
            "name", "letter", "code", "transform",
            "weaponMod1Code", "weaponMod1Param", "weaponMod1Min", "weaponMod1Max",
            "helmMod1Code", "helmMod1Param", "helmMod1Min", "helmMod1Max",
            "shieldMod1Code", "shieldMod1Param", "shieldMod1Min", "shieldMod1Max",
        ],
        [
            ["El Rune", "r01L", "r01", "0", "ac", "", "15", "15", "ac", "", "15", "15", "ac", "", "25" if mod else "15", "25" if mod else "15"],
            ["Eld Rune", "r02L", "r02", "0", "dmg-pois", "75", "10", "10", "ac%", "", "10", "10", "block", "", "7", "7"],
        ],
    )
    _write_tsv(
        excel / "uniqueitems.txt",
        [
            "index", "enabled", "lvl", "lvl req", "code", "invtransform", "chrtransform",
            "prop1", "par1", "min1", "max1",
            "prop2", "par2", "min2", "max2",
            "prop3", "par3", "min3", "max3",
        ],
        [
            ["Biggin's Bonnet", "1", "3", "3", "cap", " inv", "", "ac", "", "20" if mod else "14", "20" if mod else "14", "pois-min", "", "12", "12", "pois-len", "", "75", "75"],
            ["Rainbow Facet", "1", "85", "49", "jew", "", "", "dmg-cold", "", "24", "38", "pierce-cold", "", "5", "5", "death-skill", "59", "100", "43"],
            ["Rainbow Facet", "1", "85", "49", "jew", "", "", "dmg-ltng", "", "1", "74", "pierce-ltng", "", "5", "5", "levelup-skill", "48", "100", "41"],
        ],
    )
    _write_tsv(
        excel / "sets.txt",
        ["index", "name", "PCode2a", "PParam2a", "PMin2a", "PMax2a", "FCode1", "FParam1", "FMin1", "FMax1"],
        [
            ["Angelic Raiment", "Angelic Raiment", "ac", "", "40" if mod else "20", "40" if mod else "20", "res-all", "", "25", "25"],
        ],
    )
    _write_tsv(
        excel / "setitems.txt",
        [
            "index", "set", "item", "lvl", "lvl req", "add func",
            "prop1", "par1", "min1", "max1",
            "aprop1a", "apar1a", "amin1a", "amax1a",
            "aprop2a", "apar2a", "amin2a", "amax2a",
        ],
        [
            ["Angelic Mantle", "Angelic Raiment", "cap", "17", "12", "1", "ac", "", "50", "50", "hp", "", "20", "20", "", "", "", ""],
            ["Angelic Halo", "Angelic Raiment", "rin", "17", "12", "2", "hp", "", "20", "20", "attack%", "", "100" if mod else "50", "100" if mod else "50", "", "", "", ""],
        ],
    )
    _write_tsv(
        excel / "runes.txt",
        [
            "Name", "Rune Name", "complete", "itype1", "itype2",
            "Rune1", "Rune2",
            "T1Code1", "T1Param1", "T1Min1", "T1Max1",
        ],
        [
            ["Runeword1", "Steelwind", "1", "swor", "shld", "r01", "r02", "dmg%", "", "45" if mod else "20", "45" if mod else "20"],
        ],
    )
    _write_tsv(
        excel / "properties.txt",
        ["code", "func1", "stat1"],
        [
            ["ac", "1", "armorclass"],
            ["ac%", "1", "item_armor_percent"],
            ["dmg%", "1", "item_maxdamage_percent"],
            ["hp", "1", "maxhp"],
            ["block", "1", "toblock"],
            ["attack%", "1", "item_tohit_percent"],
            ["res-all", "1", "fireresist"],
            ["dmg-cold", "1", "coldmindam"],
            ["pierce-cold", "1", "passive_cold_pierce"],
            ["dmg-ltng", "1", "lightmindam"],
            ["pierce-ltng", "1", "passive_ltng_pierce"],
            ["dmg-pois", "1", "poisonmindam"],
        ],
    )
    _write_tsv(
        excel / "itemstatcost.txt",
        ["Stat", "descfunc", "descval", "descstrpos", "descstrneg", "descstr2"],
        [
            ["armorclass", "1", "1", "ModStr1b", "ModStr1b", ""],
            ["item_armor_percent", "4", "1", "ModStr1c", "ModStr1c", ""],
            ["item_maxdamage_percent", "4", "1", "ModStr1a", "ModStr1a", ""],
            ["maxhp", "1", "1", "ModStr1u", "ModStr1u", ""],
            ["toblock", "4", "1", "ModStr2b", "ModStr2b", ""],
            ["item_tohit_percent", "4", "1", "ModStr2c", "ModStr2c", ""],
            ["fireresist", "4", "1", "ModStr1r", "ModStr1r", ""],
            ["coldmindam", "1", "1", "ModStrCold", "ModStrCold", ""],
            ["passive_cold_pierce", "4", "1", "ModStrPierceCold", "ModStrPierceCold", ""],
            ["lightmindam", "1", "1", "ModStrLtng", "ModStrLtng", ""],
            ["passive_ltng_pierce", "4", "1", "ModStrPierceLtng", "ModStrPierceLtng", ""],
            ["poisonmindam", "1", "1", "ModStrPois", "ModStrPois", ""],
        ],
    )

    strings_dir = root / "data" / "local" / "lng" / "strings"
    _write_strings(strings_dir / "item-names.json", [
        {"Key": "cap", "enUS": "Cap", "koKR": "모자"},
        {"Key": "rin", "enUS": "Ring", "koKR": "반지"},
        {"Key": "jew", "enUS": "Jewel", "koKR": "주얼"},
        {"Key": "lsd", "enUS": "Long Sword", "koKR": "롱 소드"},
        {"Key": "sml", "enUS": "Small Shield", "koKR": "스몰 실드"},
        {"Key": "Biggin's Bonnet", "enUS": "Biggin's Bonnet", "koKR": "비긴의 보닛"},
        {"Key": "Rainbow Facet", "enUS": "Rainbow Facet", "koKR": "무지개 자락"},
        {"Key": "Angelic Raiment", "enUS": "Angelic Raiment", "koKR": "천사의 예복"},
        {"Key": "Angelic Mantle", "enUS": "Angelic Mantle", "koKR": "천사의 망토"},
        {"Key": "Angelic Halo", "enUS": "Angelic Halo", "koKR": "천사의 후광"},
        {"Key": "Runeword1", "enUS": "Steelwind", "koKR": "강철바람"},
    ])
    _write_strings(strings_dir / "item-runes.json", [
        {"Key": "r01", "enUS": "El Rune", "koKR": "엘 룬"},
        {"Key": "r01L", "enUS": "El", "koKR": "엘"},
        {"Key": "r02", "enUS": "Eld Rune", "koKR": "엘드 룬"},
        {"Key": "r02L", "enUS": "Eld", "koKR": "엘드"},
    ])
    _write_strings(strings_dir / "item-modifiers.json", [
        {"Key": "ModStr1b", "enUS": "Defense", "koKR": "방어력"},
        {"Key": "ModStr1c", "enUS": "Enhanced Defense", "koKR": "방어력 증가"},
        {"Key": "ModStr1a", "enUS": "Enhanced Damage", "koKR": "피해 증가"},
        {"Key": "ModStr1u", "enUS": "to Life", "koKR": "생명력"},
        {"Key": "ModStr2b", "enUS": "Increased Chance of Blocking", "koKR": "막기 확률 증가"},
        {"Key": "ModStr2c", "enUS": "Bonus to Attack Rating", "koKR": "명중률 보너스"},
        {"Key": "ModStr1r", "enUS": "All Resistances", "koKR": "모든 저항"},
        {"Key": "ModStrCold", "enUS": "Cold Damage", "koKR": "냉기 피해"},
        {"Key": "ModStrPierceCold", "enUS": "Enemy Cold Resistance", "koKR": "적 냉기 저항"},
        {"Key": "ModStrLtng", "enUS": "Lightning Damage", "koKR": "번개 피해"},
        {"Key": "ModStrPierceLtng", "enUS": "Enemy Lightning Resistance", "koKR": "적 번개 저항"},
        {"Key": "ModStrPois", "enUS": "Poison Damage", "koKR": "독 피해"},
    ])
    _write_strings(strings_dir / "ui.json", [
        {"Key": "armor", "enUS": "Armor", "koKR": "방어구"},
        {"Key": "weapons", "enUS": "Weapons", "koKR": "무기"},
        {"Key": "accessories", "enUS": "Accessories", "koKR": "장신구"},
        {"Key": "StrGemX3", "enUS": "Weapons:", "koKR": "무기:"},
        {"Key": "StrGemX1", "enUS": "Helms:", "koKR": "투구:"},
        {"Key": "StrGemX2", "enUS": "Shields:", "koKR": "방패:"},
        {"Key": "hlms", "enUS": "Helms", "koKR": "투구"},
        {"Key": "shld", "enUS": "Shields", "koKR": "방패"},
        {"Key": "swor", "enUS": "Swords", "koKR": "검"},
        {"Key": "ring", "enUS": "Rings", "koKR": "반지"},
        {"Key": "jewl", "enUS": "Jewels", "koKR": "주얼"},
    ])


class TestItemsSlice(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="items_slice_"))
        self.mod_dir = self.root / "mod"
        self.base_dir = self.root / "retail"
        self.out_en = self.root / "out_en"
        self.out_ko = self.root / "out_ko"
        _build_fixture_repo(self.mod_dir, mod=True)
        _build_fixture_repo(self.base_dir, mod=False)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_compare_items_is_locale_neutral_and_handles_facets_sets_runewords(self) -> None:
        repo_en = D2Repository(str(self.mod_dir), locale="enUS")
        base_en = D2Repository(str(self.base_dir), locale="enUS")
        repo_ko = D2Repository(str(self.mod_dir), locale="koKR")
        base_ko = D2Repository(str(self.base_dir), locale="koKR")

        rep_en = compare_items(load_items_tables(repo_en), load_items_tables(base_en))
        rep_ko = compare_items(load_items_tables(repo_ko), load_items_tables(base_ko))

        self.assertEqual(rep_en.items_payload(), rep_ko.items_payload())
        self.assertEqual(rep_en.sets_payload(), rep_ko.sets_payload())
        self.assertEqual(rep_en.runewords_payload(), rep_ko.runewords_payload())

        items_payload = rep_en.items_payload()
        serialized = json.dumps([items_payload, rep_en.sets_payload(), rep_en.runewords_payload()])
        self.assertNotIn("비긴", serialized)
        self.assertNotIn("강철바람", serialized)
        self.assertNotIn("천사", serialized)

        # Rainbow Facet duplicate disambiguation
        uniques = {u["identity"]: u for u in items_payload["families"]["unique"]}
        facet_ids = [uid for uid in uniques if "rainbow-facet" in uid]
        self.assertEqual(2, len(facet_ids))
        self.assertIn("unique|rainbow-facet|jew:cold-die", uniques)
        self.assertIn("unique|rainbow-facet|jew:ltng-levelup", uniques)

        # Poison collapsing turns pois-min + pois-len into dmg-pois
        biggins = uniques["unique|biggins-bonnet"]
        self.assertEqual("modified", biggins["status"])
        self.assertGreaterEqual(len(biggins["comparison"]["property_rows"]), 2)

        # Partial set bonuses preserve add func partner and count metadata
        sets_payload = rep_en.sets_payload()
        self.assertEqual(1, len(sets_payload["sets"]))
        angelic = sets_payload["sets"][0]
        self.assertEqual("modified", angelic["status"])
        partial_rows = {
            m["name_key"]: [r for r in m["comparison"]["property_rows"] if r.get("new_partial_kind")]
            for m in angelic["members"]
        }
        self.assertEqual("partner", partial_rows["Angelic Mantle"][0]["new_partial_kind"])
        self.assertEqual("Angelic Halo", partial_rows["Angelic Mantle"][0]["new_partner_key"])
        self.assertEqual("count", partial_rows["Angelic Halo"][0]["new_partial_kind"])
        self.assertEqual(2, partial_rows["Angelic Halo"][0]["new_partial_count"])

        # Multi-slot runeword weapon vs shield rune effects
        rws = rep_en.runewords_payload()["runewords"]
        self.assertEqual(1, len(rws))
        steelwind = rws[0]
        self.assertEqual(["r01", "r02"], steelwind["rune_codes"])
        rune_slots = {r["new_slot_group"] for r in steelwind["comparison"]["rune_property_rows"]}
        self.assertIn("weapon", rune_slots)
        self.assertIn("shield", rune_slots)

        # Pure poison collapsing directly verifies single unified slot output
        collapsed = collapse_raw_props_pure(load_items_tables(repo_en).uniques[0].raw_props)
        self.assertEqual(["ac", "dmg-pois"], [p.code for p in collapsed])

    def test_resolve_items_strings_handles_koKR(self) -> None:
        repo_ko = D2Repository(str(self.mod_dir), locale="koKR")
        base_ko = D2Repository(str(self.base_dir), locale="koKR")
        report = compare_items(load_items_tables(repo_ko), load_items_tables(base_ko))
        resolver = PropertyResolverService(repo_ko)
        taxonomy = ItemTypeTaxonomy(repo_ko)

        strings = resolve_items_strings(
            repo_ko,
            report.string_keys,
            rune_codes=report.rune_codes,
            type_codes=report.type_codes,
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

        self.assertEqual("비긴의 보닛", strings["Biggin's Bonnet"])
        self.assertEqual("천사의 예복", strings["Angelic Raiment"])
        self.assertEqual("강철바람", strings["Runeword1"])
        self.assertEqual("엘", strings["rune.short.r01"])
        self.assertEqual("엘 룬", strings["rune.full.r01"])
        self.assertEqual("무기", strings["slot.weapon"])
        self.assertEqual("방패", strings["slot.shield"])
        self.assertEqual("투구", strings["loot.hlms"])
        self.assertEqual("검", strings["type.swor"])
        self.assertTrue(any(k.startswith("fx:") and v for k, v in strings.items()))

    def test_generator_writes_items_json_slotted_page_parity_and_mediawiki(self) -> None:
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
            builder._taxonomy = ItemTypeTaxonomy(builder._repo)
            builder._history = {"items": {}}
            builder._history_aliases = {}
            builder._write_items_pages()
            return builder

        builder_en = _build(self.out_en, "enUS")
        builder_ko = _build(self.out_ko, "koKR")

        files_en = {df["relative_path"]: df["content"] for df in builder_en.site["data_files"]}
        files_ko = {df["relative_path"]: df["content"] for df in builder_ko.site["data_files"]}

        for rel in ("data/items.json", "data/sets.json", "data/runewords.json"):
            self.assertEqual(json.loads(files_en[rel]), json.loads(files_ko[rel]), msg=rel)

        locale_ko = json.loads(files_ko["assets/locales/items/koKR.json"])
        self.assertEqual("비긴의 보닛", locale_ko["Biggin's Bonnet"])
        self.assertEqual(locale_ko, builder_ko.site["domain_strings"]["items"])

        packed_en = dict(HtmlWikiRenderer().render_packed_pages(builder_en.site, primary=True))
        packed_ko = dict(HtmlWikiRenderer().render_packed_pages(builder_ko.site, primary=False))
        for page_path in ("items/index.html", "sets/index.html", "runewords/index.html"):
            self.assertIn(page_path, packed_en)
            self.assertIsNotNone(packed_en[page_path].html)
            self.assertIsNone(packed_ko[page_path].html)
            self.assertEqual(set(packed_en[page_path].values), set(packed_ko[page_path].values), msg=page_path)

        renderer = MediaWikiRenderer()
        items_dto = next(p for p in builder_en.site["pages"] if p["output_path"] == "items/index.html")
        sets_dto = next(p for p in builder_en.site["pages"] if p["output_path"] == "sets/index.html")
        rw_dto = next(p for p in builder_en.site["pages"] if p["output_path"] == "runewords/index.html")

        items_wiki = renderer.render_page(items_dto, builder_en.site)
        sets_wiki = renderer.render_page(sets_dto, builder_en.site)
        rw_wiki = renderer.render_page(rw_dto, builder_en.site)

        self.assertIn("Biggin's Bonnet", items_wiki)
        self.assertIn("Angelic Raiment", sets_wiki)
        self.assertIn("Steelwind", rw_wiki)

    def test_retail_audit_bug_fixes_across_uniques_sets_and_runewords(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mod"
            excel = root / "data" / "global" / "excel"
            _write_tsv(
                excel / "itemtypes.txt",
                ["ItemType", "Code", "Equiv1", "Equiv2", "StorePage", "UICategory", "MaxSockets1", "MaxSockets2", "MaxSockets3"],
                [
                    ["Weapons", "weap", "", "", "weap", "weap", "3", "4", "6"],
                    ["Sword", "swor", "weap", "", "weap", "swor", "3", "4", "6"],
                    ["Axe", "axe", "weap", "", "weap", "axe", "3", "4", "6"],
                    ["Scepter", "scep", "weap", "", "weap", "scep", "2", "3", "5"],
                    ["Armor", "armo", "", "", "armo", "armor", "2", "3", "4"],
                    ["Helm", "helm", "armo", "", "armo", "hlms", "2", "2", "3"],
                    ["Belt", "belt", "armo", "", "armo", "belt", "0", "0", "0"],
                    ["Ring", "ring", "", "", "", "ring", "0", "0", "0"],
                    ["Charm", "char", "", "", "", "char", "0", "0", "0"],
                    ["Runes", "rune", "", "", "", "rune", "0", "0", "0"],
                ],
            )
            _write_tsv(
                excel / "weapons.txt",
                ["name", "namestr", "code", "type", "spawnable", "level", "levelreq", "mindam", "maxdam", "invwidth", "invheight", "gemsockets"],
                [
                    ["Tulwar", "9fc", "9fc", "swor", "1", "37", "25", "16", "35", "2", "3", "2"],
                    ["Mighty Scepter", "7sc", "7sc", "scep", "1", "62", "46", "40", "52", "1", "3", "2"],
                    ["Caduceus", "7ws", "7ws", "scep", "1", "85", "66", "37", "43", "2", "3", "5"],
                    ["Gothic Axe", "9ga", "9ga", "axe", "1", "46", "25", "18", "70", "2", "4", "6"],
                    ["Crystal Sword", "crs", "crs", "swor", "1", "11", "0", "5", "15", "2", "3", "6"],
                    ["Phase Blade", "7cr", "7cr", "swor", "1", "73", "54", "31", "35", "2", "3", "6"],
                ],
            )
            _write_tsv(
                excel / "armor.txt",
                ["name", "namestr", "code", "type", "spawnable", "level", "levelreq", "minac", "maxac", "invwidth", "invheight", "gemsockets"],
                [
                    ["Armet", "ulm", "ulm", "helm", "1", "68", "51", "105", "149", "2", "2", "2"],
                    ["Battle Belt", "ztb", "ztb", "belt", "1", "49", "25", "37", "42", "2", "1", "0"],
                ],
            )
            _write_tsv(
                excel / "misc.txt",
                ["name", "namestr", "code", "type", "spawnable", "level", "levelreq"],
                [
                    ["Ring", "rin", "rin", "ring", "1", "1", "0"],
                    ["Grand Charm", "cm3", "cm3", "char", "1", "1", "0"],
                    ["El Rune", "r01", "r01", "rune", "1", "11", "11"],
                ],
            )
            _write_tsv(excel / "gems.txt", ["name", "letter", "code"], [])
            _write_tsv(
                excel / "skills.txt",
                ["skill", "*Id", "reqlevel", "charclass", "skilldesc"],
                [
                    ["Holy Bolt", "101", "6", "pal", "holy bolt"],
                    ["Blizzard", "59", "24", "sor", "blizzard"],
                ],
            )
            _write_tsv(
                excel / "skilldesc.txt",
                ["skilldesc", "str name"],
                [["holy bolt", "skillname101"], ["blizzard", "skillname59"]],
            )
            _write_tsv(
                excel / "propertygroups.txt",
                ["code", "PickMode", "Prop1", "ModMin1", "ModMax1"],
                [["skilltab-war", "1", "ac", "10", "10"]],
            )
            _write_tsv(
                excel / "properties.txt",
                ["code", "func1", "stat1"],
                [
                    ["ac", "1", "armorclass"],
                    ["sock", "14", "item_numsockets"],
                    ["hit-skill", "15", "item_skillonhit"],
                    ["gethit-skill", "15", "item_skillongethit"],
                    ["ethereal", "23", ""],
                    ["dmg%", "7", ""],
                    ["res-cold", "1", "coldresist"],
                ],
            )
            _write_tsv(
                excel / "itemstatcost.txt",
                ["Stat", "descfunc", "descval", "descstrpos", "descstrneg"],
                [
                    ["armorclass", "19", "1", "ModStr1i", "ModStr1i"],
                    ["coldresist", "19", "1", "ModStr1k", "ModStr1k"],
                    ["item_skillonhit", "15", "", "ItemExpansiveChanc1", "ItemExpansiveChanc1"],
                    ["item_skillongethit", "15", "", "ItemExpansiveChanc2", "ItemExpansiveChanc2"],
                ],
            )
            _write_tsv(
                excel / "uniqueitems.txt",
                [
                    "index", "spawnable", "lvl", "lvl req", "code",
                    "prop1", "par1", "min1", "max1",
                    "prop2", "par2", "min2", "max2",
                ],
                [
                    ["Blade of Ali Baba", "1", "43", "35", "9fc", "sock", "3", "", "", "", "", "", ""],
                    ["Heaven's Light", "1", "69", "61", "7sc", "sock", "", "1", "3", "", "", "", ""],
                    ["Astreon's Iron Ward", "1", "68", "60", "7ws", "ac", "", "10", "10", "", "", "", ""],
                    ["Boneslayer Blade", "1", "50", "42", "9ga", "gethit-skill", "101", "50", "0", "", "", "", ""],
                    ["Snowclash", "1", "49", "42", "ztb", "gethit-skill", "59", "5", "0", "", "", "", ""],
                    ["Rogue's Bow", "1", "27", "20", "9fc", "ac", "", "5", "5", "roguesbow-affix1", "", "1", "1"],
                    ["Cold Rupture", "", "69", "75", "cm3", "res-cold", "", "-90", "-70", "", "", "", ""],
                    ["Azurewrath", "0", "18", "13", "crs", "ac", "", "5", "5", "", "", "", ""],
                    ["Azurewrath", "1", "87", "85", "7cr", "ac", "", "10", "10", "", "", "", ""],
                    ["Constricting Ring", "0", "95", "95", "rin", "ac", "", "1", "1", "", "", "", ""],
                    ["Darkfear", "", "", "", "ulm", "", "", "", "", "", "", "", ""],
                ],
            )
            _write_tsv(
                excel / "sets.txt",
                ["index", "name", "FCode1", "FParam1", "FMin1", "FMax1"],
                [["Griswold's Legacy", "Griswold's Legacy", "ac", "", "50", "50"]],
            )
            _write_tsv(
                excel / "setitems.txt",
                ["index", "set", "item", "lvl", "lvl req", "add func", "prop1", "par1", "min1", "max1"],
                [["Griswold's Redemption", "Griswold's Legacy", "7ws", "44", "53", "2", "sock", "", "3", "6"]],
            )
            _write_tsv(
                excel / "runes.txt",
                ["Name", "*Rune Name", "complete", "itype1", "Rune1", "T1Code1", "T1Min1", "T1Max1", "T1Code2", "T1Min2", "T1Max2"],
                [["Runeword39", "Famine", "1", "axe", "r01", "dmg%", "270", "320", "ethereal", "1", "1"]],
            )
            strings = root / "data" / "local" / "lng" / "strings"
            _write_strings(strings / "item-modifiers.json", [
                {"Key": "ModStr1i", "enUS": "%+d Defense"},
                {"Key": "ModStr1k", "enUS": "Cold Resist %+d%%"},
                {"Key": "Socketable", "enUS": "Socketed (%d)"},
                {"Key": "ItemExpansiveChanc1", "enUS": "%d%% Chance to cast level %d %s on striking"},
                {"Key": "ItemExpansiveChanc2", "enUS": "%d%% Chance to cast level %d %s when struck"},
                {"Key": "strModEnhancedDamage", "enUS": "+%d%% Enhanced Damage"},
                {"Key": "Strethereal", "enUS": "Ethereal (Cannot be Repaired)"},
            ])
            _write_strings(strings / "skills.json", [
                {"Key": "skillname101", "enUS": "Holy Bolt"},
                {"Key": "skillname59", "enUS": "Blizzard"},
            ])

            repo = D2Repository(str(root), locale="enUS")
            tables = load_items_tables(repo)
            report = compare_items(tables, None)
            resolver = PropertyResolverService(repo)
            strings_out = resolve_items_strings(
                repo,
                report.string_keys,
                rune_codes=report.rune_codes,
                type_codes=report.type_codes,
                loot_category_specs=report.loot_category_specs,
                fx_specs=report.fx_specs,
                resolve_props=lambda raw: [
                    dto["resolved_text"]
                    for dto in resolve_property_sequence(resolver, raw)
                    if dto.get("resolved_text")
                ],
            )

            uniques_by_id = {u["identity"]: u for u in report.items_by_family["unique"]}
            # spawnable=0 and empty rows excluded; blank-spawnable Sunder preserved; single Azurewrath remains
            self.assertIn("unique|cold-rupture", uniques_by_id)
            self.assertIn("unique|azurewrath", uniques_by_id)
            self.assertNotIn("unique|azurewrath|crs", uniques_by_id)
            self.assertNotIn("unique|constricting-ring", uniques_by_id)
            self.assertNotIn("unique|darkfear", uniques_by_id)

            # Sockets capped by base gemsockets (Ali Baba 3->2, Heaven's Light 1-3->1-2, Griswold's Redemption 3-6->3-5)
            self.assertEqual(["Socketed (2)"], [strings_out[r["new_fx_key"]] for r in uniques_by_id["unique|blade-of-ali-baba"]["comparison"]["property_rows"]])
            self.assertEqual(["Socketed (1-2)"], [strings_out[r["new_fx_key"]] for r in uniques_by_id["unique|heavens-light"]["comparison"]["property_rows"]])

            # lvl_req = max(item.lvl_req, base.level_req)
            self.assertEqual("66", uniques_by_id["unique|astreons-iron-ward"]["lvl_req"])
            gris = report.items_by_family["set"][0]
            self.assertEqual("66", gris["lvl_req"])
            self.assertEqual(["Socketed (3-5)"], [strings_out[r["new_fx_key"]] for r in gris["comparison"]["property_rows"]])

            # Dynamic CTC levels (max=0) calculated from drop_level + skill reqlevel
            self.assertEqual(["50% Chance to cast level 12-20 Holy Bolt when struck"], [strings_out[r["new_fx_key"]] for r in uniques_by_id["unique|boneslayer-blade"]["comparison"]["property_rows"]])
            self.assertEqual(["5% Chance to cast level 7-19 Blizzard when struck"], [strings_out[r["new_fx_key"]] for r in uniques_by_id["unique|snowclash"]["comparison"]["property_rows"]])

            # Missing Retail propertygroup omitted cleanly
            self.assertEqual(["+5 Defense"], [strings_out[r["new_fx_key"]] for r in uniques_by_id["unique|rogues-bow"]["comparison"]["property_rows"]])

            # Runeword drops invalid ethereal property
            famine = report.runewords[0]
            self.assertEqual(["+270-320% Enhanced Damage"], [strings_out[r["new_fx_key"]] for r in famine["comparison"]["property_rows"]])



if __name__ == "__main__":
    unittest.main()

from contextlib import ExitStack
import hashlib
import html.parser
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts"))

from cli import generate_wiki
from d2lib.repository import D2Repository
from d2lib.wiki.generator import WikiGenerator
from d2lib.wiki.history_comparison import (
    resolve_history_strings,
    write_history_comparisons,
)
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.publication import WikiSiteRecordingWriter, empty_wiki_site


class _AssetAndTagParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.html_lang: str = ""
        self.body_attrs: Dict[str, str] = {}
        self.asset_urls: List[str] = []
        self.stamped_ids: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.html_lang = attr_map.get("lang", "")
        elif tag == "body":
            self.body_attrs = attr_map
        elif tag == "link" and "stylesheet" in attr_map.get("rel", ""):
            if attr_map.get("href"):
                self.asset_urls.append(attr_map["href"])
        elif tag in ("script", "img") and attr_map.get("src"):
            self.asset_urls.append(attr_map["src"])
        for tid_attr in ("data-t", "data-th"):
            if attr_map.get(tid_attr):
                self.stamped_ids.append(attr_map[tid_attr])
        if attr_map.get("data-ta"):
            for pair in attr_map["data-ta"].split(","):
                if ":" in pair:
                    self.stamped_ids.append(pair.split(":", 1)[1])


def _write_tsv(directory: str, filename: str, headers: List[str], rows: List[Dict[str, str]]) -> None:
    os.makedirs(directory, exist_ok=True)
    lines = ["\t".join(headers)]
    for row in rows:
        lines.append("\t".join(str(row.get(col, "")) for col in headers))
    Path(directory, filename).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_strings(strings_dir: str, entries: List[Dict[str, str]]) -> None:
    os.makedirs(strings_dir, exist_ok=True)
    Path(strings_dir, "item-names.json").write_text(
        json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _seed_frozen_dataset(root: str, *, variant: str) -> None:
    """Create a self-contained frozen BK/Retail/BT dataset with enUS and koKR strings."""
    excel_dir = os.path.join(root, "data", "global", "excel")
    strings_dir = os.path.join(root, "data", "local", "lng", "strings")

    strings = [
        {"Key": "armor", "enUS": "Armor", "koKR": "갑옷"},
        {"Key": "helms", "enUS": "Helms", "koKR": "투구"},
        {"Key": "maces", "enUS": "Maces", "koKR": "철퇴"},
        {"Key": "tors_name", "enUS": "Armor", "koKR": "갑옷"},
        {"Key": "helm_name", "enUS": "Helm", "koKR": "투구"},
        {"Key": "hamm_name", "enUS": "Hammer", "koKR": "해머"},
        {"Key": "blun_name", "enUS": "Blunt", "koKR": "둔기"},
        {"Key": "mele_name", "enUS": "Melee", "koKR": "근접"},
        {"Key": "ama_cls", "enUS": "Amazon", "koKR": "아마존"},
        {"Key": "LootFilterNormalQuality", "enUS": "Normal", "koKR": "보통"},
        {"Key": "runes", "enUS": "Runes", "koKR": "룬"},
        {"Key": "gems", "enUS": "Gems", "koKR": "보석"},
        {"Key": "StrGemX1", "enUS": "Helms:", "koKR": "투구:"},
        {"Key": "StrGemX2", "enUS": "Shields:", "koKR": "방패:"},
        {"Key": "StrGemX3", "enUS": "Weapons:", "koKR": "무기:"},
        {"Key": "StrGemX4", "enUS": "Armor:", "koKR": "갑옷:"},
        {"Key": "ModStr4f", "enUS": "%+d%% Damage to Undead", "koKR": "언데드에게 주는 피해 +%d%%"},
        {"Key": "strModRedDmgPct", "enUS": "Physical Damage Received Reduced by %d%%", "koKR": "받는 물리 피해 %d%% 감소"},
        {"Key": "cap", "enUS": "Cap", "koKR": "캡"},
        {"Key": "7gm", "enUS": "Thunder Maul", "koKR": "선더 마울"},
        {"Key": "r07", "enUS": "Tal Rune", "koKR": "탈 룬"},
        {"Key": "r07L", "enUS": "Tal", "koKR": "탈"},
        {"Key": "McAuley's Folly", "enUS": "Sander's Folly", "koKR": "산더의 어리석음"},
        {"Key": "McAuley's Boots", "enUS": "Sander's Riprap", "koKR": "산더의 부츠"},
        {"Key": "Test Unique", "enUS": "Test Unique", "koKR": "테스트 고유"},
        {"Key": "Runeword4", "enUS": "Enigma", "koKR": "수수께끼"},
        {"Key": "MagicArrowName", "enUS": "Magic Arrow", "koKR": "마법 화살"},
        {"Key": "MultipleShotName", "enUS": "Multiple Shot", "koKR": "다발 사격"},
        {"Key": "strSkillDesc", "enUS": "Fires a magic arrow", "koKR": "마법 화살 발사"},
    ]
    _write_strings(strings_dir, strings)

    _write_tsv(
        excel_dir,
        "itemtypes.txt",
        ["ItemType", "Code", "Equiv1", "StorePage", "UICategory", "MaxSockets1", "MaxSockets2", "MaxSockets3", "RunewordCategory1"],
        [
            {"ItemType": "Armor", "Code": "armo", "StorePage": "armo", "RunewordCategory1": "r_arm"},
            {"ItemType": "tors_name", "Code": "tors", "Equiv1": "armo", "StorePage": "armo", "UICategory": "helms", "RunewordCategory1": "r_arm"},
            {"ItemType": "helm_name", "Code": "helm", "Equiv1": "armo", "StorePage": "armo", "UICategory": "helms", "MaxSockets1": "2", "MaxSockets2": "2", "MaxSockets3": "2", "RunewordCategory1": "r_hel"},
            {"ItemType": "Weapon", "Code": "weap", "StorePage": "weap", "RunewordCategory1": "r_mel"},
            {"ItemType": "mele_name", "Code": "mele", "Equiv1": "weap", "StorePage": "weap", "RunewordCategory1": "r_mel"},
            {"ItemType": "blun_name", "Code": "blun", "Equiv1": "mele", "StorePage": "weap", "RunewordCategory1": "r_mel"},
            {"ItemType": "hamm_name", "Code": "hamm", "Equiv1": "blun", "StorePage": "weap", "UICategory": "maces", "MaxSockets1": "6", "MaxSockets2": "6", "MaxSockets3": "6"},
            {"ItemType": "Rune", "Code": "rune"},
        ],
    )
    _write_tsv(
        excel_dir,
        "armor.txt",
        ["name", "namestr", "code", "normcode", "type", "level", "levelreq", "reqstr", "minac", "maxac", "gemsockets", "speed"],
        [
            {"name": "Cap", "namestr": "cap", "code": "cap", "normcode": "cap", "type": "helm", "level": "1", "levelreq": "1", "minac": "3", "maxac": "5", "gemsockets": "2", "speed": "0"},
        ],
    )
    _write_tsv(
        excel_dir,
        "weapons.txt",
        ["name", "namestr", "code", "normcode", "type", "level", "levelreq", "reqstr", "mindam", "maxdam", "2handmindam", "2handmaxdam", "2handed", "gemsockets", "speed"],
        [
            {"name": "Thunder Maul", "namestr": "7gm", "code": "7gm", "normcode": "7gm", "type": "hamm", "level": "85", "levelreq": "65", "reqstr": "253", "2handmindam": "65" if variant == "bk" else "33", "2handmaxdam": "255" if variant == "bk" else "180", "2handed": "1", "gemsockets": "6", "speed": "20"},
        ],
    )
    _write_tsv(
        excel_dir,
        "misc.txt",
        ["name", "namestr", "code", "type", "level", "levelreq", "cost"],
        [
            {"name": "Tal Rune", "namestr": "r07", "code": "r07", "type": "rune", "level": "17", "levelreq": "17", "cost": "100"},
        ],
    )
    _write_tsv(
        excel_dir,
        "gems.txt",
        ["name", "code", "weaponMod1Code", "weaponMod1Min", "weaponMod1Max", "helmMod1Code", "helmMod1Min", "helmMod1Max", "shieldMod1Code", "shieldMod1Min", "shieldMod1Max"],
        [
            {"name": "Tal", "code": "r07", "weaponMod1Code": "str", "weaponMod1Min": "1", "weaponMod1Max": "1", "helmMod1Code": "str", "helmMod1Min": "1", "helmMod1Max": "1", "shieldMod1Code": "str", "shieldMod1Min": "1", "shieldMod1Max": "1"},
        ],
    )
    _write_tsv(
        excel_dir,
        "charstats.txt",
        ["class", "StrClassOnly", "StrAllSkills", "StrSkillTab1", "StrSkillTab2", "StrSkillTab3"],
        [{"class": "Amazon", "StrClassOnly": "ama_cls"}],
    )
    _write_tsv(
        excel_dir,
        "properties.txt",
        ["code", "func1", "stat1", "*Tooltip"],
        [
            {"code": "str", "func1": "1", "stat1": "strength", "*Tooltip": "+# to Strength"},
            {"code": "red-dmg%", "func1": "1", "stat1": "damageresist", "*Tooltip": "+#% DR"},
            {"code": "dmg-undead", "func1": "1", "stat1": "item_undeaddamage_percent", "*Tooltip": "+#% Damage to Undead"},
        ],
    )
    _write_tsv(
        excel_dir,
        "itemstatcost.txt",
        ["Stat", "descstrpos"],
        [
            {"Stat": "strength", "descstrpos": "strModRedDmgPct"},
            {"Stat": "damageresist", "descstrpos": "strModRedDmgPct"},
        ],
    )
    _write_tsv(
        excel_dir,
        "skilldesc.txt",
        ["skilldesc", "str name", "str short"],
        [
            {"skilldesc": "magic_arrow", "str name": "MagicArrowName", "str short": "strSkillDesc"},
            {"skilldesc": "multiple_shot", "str name": "MultipleShotName"},
        ],
    )
    _write_tsv(
        excel_dir,
        "skills.txt",
        ["skill", "*Id", "charclass", "skilldesc"],
        [
            # Same required level, opposite localized name order, different card markup.
            {"skill": "Magic Arrow", "*Id": "6", "charclass": "ama", "skilldesc": "magic_arrow"},
            {"skill": "Multiple Shot", "*Id": "12", "charclass": "ama", "skilldesc": "multiple_shot"},
        ],
    )
    _write_tsv(excel_dir, "sets.txt", ["index", "name", "version"], [{"index": "McAuley's Folly", "name": "McAuley's Folly", "version": "0"}])

    set_str_val = {"bk": "15", "bt": "10", "rt": "5"}[variant]
    _write_tsv(
        excel_dir,
        "setitems.txt",
        ["index", "set", "item", "lvl req", "prop1", "min1", "max1"],
        [{"index": "McAuley's Boots", "set": "McAuley's Folly", "item": "cap", "lvl req": "20", "prop1": "str", "min1": set_str_val, "max1": set_str_val}],
    )
    dr_val = {"bk": "20", "bt": "15", "rt": "10"}[variant]
    _write_tsv(
        excel_dir,
        "uniqueitems.txt",
        ["index", "code", "lvl", "lvl req", "prop1", "min1", "max1"],
        [{"index": "Test Unique", "code": "7gm", "lvl": "85", "lvl req": "65", "prop1": "red-dmg%", "min1": dr_val, "max1": dr_val}],
    )
    rw_str_val = {"bk": "25", "bt": "20", "rt": "15"}[variant]
    _write_tsv(
        excel_dir,
        "runes.txt",
        ["Name", "*Rune Name", "complete", "itype1", "Rune1", "T1Code1", "T1Min1", "T1Max1"],
        [{"Name": "Runeword4", "*Rune Name": "Enigma", "complete": "1", "itype1": "helm", "Rune1": "r07", "T1Code1": "str", "T1Min1": rw_str_val, "T1Max1": rw_str_val}],
    )
    for extra in (
        "automagic", "qualityitems", "magicprefix", "magicsuffix", "levels",
        "monstats", "treasureclassex", "superuniques", "cubemain",
        "experience", "difficultylevels", "missiles", "gamble",
    ):
        _write_tsv(excel_dir, f"{extra}.txt", ["col1", "col2"], [])


def _parse_html_file(path: Path) -> _AssetAndTagParser:
    parser = _AssetAndTagParser()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


class TestMultiLocaleWikiBuild(unittest.TestCase):
    def test_parse_locales_deduplicates_and_preserves_primary_order(self):
        self.assertEqual(["enUS"], generate_wiki.parse_locales())
        self.assertEqual(["frFR"], generate_wiki.parse_locales("frFR", " , "))
        self.assertEqual(
            ["enUS", "koKR", "deDE"],
            generate_wiki.parse_locales("enUS", " enUS, koKR , deDE, kokr "),
        )
        all_locales = generate_wiki.parse_locales("enUS", "all")
        self.assertEqual(13, len(all_locales))
        self.assertEqual("enUS", all_locales[0])

    def test_direct_repo_multilocale_build_without_item_db_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk_data = os.path.join(tmp, "bk_data")
            rt_data = os.path.join(tmp, "rt_data")
            out_dir = os.path.join(tmp, "out")
            _seed_frozen_dataset(bk_data, variant="bk")
            _seed_frozen_dataset(rt_data, variant="rt")

            site = WikiGenerator(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=out_dir,
                old_item_db_dir=None,
                game_data_dir=bk_data,
                retail_data_dir=rt_data,
                locale="koKR",
            ).build_site()

            self.assertEqual("koKR", site["locale"])
            self.assertEqual("ko", site["html_lang"])

            data_files_by_path = {df["relative_path"]: df["content"] for df in site["data_files"]}
            items_data = json.loads(data_files_by_path["data/items.json"])
            items_strings = json.loads(data_files_by_path["assets/locales/items/koKR.json"])
            sets_data = json.loads(data_files_by_path["data/sets.json"])
            by_family = {fam: entries[0] for fam, entries in items_data["families"].items() if entries}
            self.assertEqual({"unique", "set", "runeword"}, set(by_family))
            self.assertEqual("테스트 고유", items_strings[by_family["unique"]["name_key"]])
            self.assertEqual("산더의 부츠", items_strings[by_family["set"]["name_key"]])
            self.assertEqual("수수께끼", items_strings[by_family["runeword"]["name_key"]])
            self.assertEqual("modified", by_family["unique"]["status"])
            self.assertEqual("modified", by_family["set"]["status"])
            self.assertEqual("modified", by_family["runeword"]["status"])

            self.assertEqual("산더의 어리석음", items_strings[sets_data["sets"][0]["name_key"]])

    def test_multilocale_cli_run_compare_bt_shared_assets_and_pruning(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk_data = os.path.join(tmp, "bk_data")
            rt_data = os.path.join(tmp, "rt_data")
            bt_data = os.path.join(tmp, "bt_data")
            out_dir = os.path.join(tmp, "wiki")
            _seed_frozen_dataset(bk_data, variant="bk")
            _seed_frozen_dataset(rt_data, variant="rt")
            _seed_frozen_dataset(bt_data, variant="bt")

            # Seed stale artifacts including a removed deDE locale folder.
            stale_paths = [
                Path(out_dir, "stale_root.html"),
                Path(out_dir, "deDE", "dropped.html"),
                Path(out_dir, "koKR", "stale_ko.html"),
                Path(out_dir, "koKR", "compare-bt", "stale_bt.html"),
            ]
            for stale in stale_paths:
                stale.parent.mkdir(parents=True, exist_ok=True)
                stale.write_text("stale", encoding="utf-8")
            # A previous build leaves the ownership marker behind.
            Path(out_dir, ".bt-bkdiff-output").write_text("", encoding="utf-8")

            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=out_dir,
                game_data_dir=bk_data,
                retail_data_dir=rt_data,
                bt_data_dir=bt_data,
                locales=["enUS", "koKR", "frFR"],
            )

            for stale in stale_paths:
                self.assertFalse(stale.exists(), f"Expected stale path pruned: {stale}")

            # Canonical single site: shared assets & locale packs live once at root, no duplicated locale trees.
            self.assertFalse(Path(out_dir, "koKR").exists())
            self.assertFalse(Path(out_dir, "deDE").exists())
            self.assertTrue(Path(out_dir, "assets", "site.css").is_file())
            self.assertTrue(Path(out_dir, "assets", "i18n.js").is_file())
            self.assertTrue(Path(out_dir, "assets", "site.js").is_file())
            self.assertTrue(Path(out_dir, "assets", "history.js").is_file())
            self.assertTrue(Path(out_dir, "assets", "locales", "manifest.json").is_file())
            self.assertTrue(Path(out_dir, "assets", "locales", "enUS.json").is_file())
            self.assertTrue(Path(out_dir, "assets", "locales", "koKR.json").is_file())
            self.assertTrue(Path(out_dir, "assets", "locales", "frFR.json").is_file())
            self.assertFalse(Path(out_dir, "compare-bt", "assets").exists())

            # Locale metadata & asset roots on canonical Retail + compare-bt trees.
            en_home = _parse_html_file(Path(out_dir, "index.html"))
            en_items = _parse_html_file(Path(out_dir, "items", "index.html"))
            bt_home = _parse_html_file(Path(out_dir, "compare-bt", "index.html"))
            bt_items = _parse_html_file(Path(out_dir, "compare-bt", "items", "index.html"))

            self.assertEqual("en", en_home.html_lang)
            self.assertEqual("enUS", en_home.body_attrs.get("data-locale"))
            self.assertEqual("", en_home.body_attrs.get("data-asset-root"))
            self.assertEqual("../", en_items.body_attrs.get("data-asset-root"))
            self.assertEqual("../", bt_home.body_attrs.get("data-asset-root"))
            self.assertEqual("../../", bt_items.body_attrs.get("data-asset-root"))

            en_pack = json.loads(Path(out_dir, "assets", "locales", "enUS.json").read_text(encoding="utf-8"))
            ko_pack = json.loads(Path(out_dir, "assets", "locales", "koKR.json").read_text(encoding="utf-8"))

            # Verify every local asset URL and stamped translation ID resolves cleanly on every HTML page.
            out_root = Path(out_dir)
            html_files = [p for p in out_root.rglob("*.html") if "reports" not in p.relative_to(out_root).parts]
            self.assertGreater(len(html_files), 0)
            for html_file in html_files:
                parsed = _parse_html_file(html_file)
                for raw_url in parsed.asset_urls:
                    clean_url = raw_url.split("?", 1)[0].split("#", 1)[0]
                    if not clean_url or clean_url.startswith(("http://", "https://", "data:")):
                        continue
                    resolved = (html_file.parent / clean_url).resolve()
                    self.assertTrue(
                        resolved.is_file(),
                        f"Broken asset reference '{raw_url}' in {html_file} -> {resolved}",
                    )
                for tid in parsed.stamped_ids:
                    self.assertIn(tid, en_pack["s"], f"Dangling translation ID '{tid}' in {html_file}")

            # Verify localized strings inside static koKR locale pack & domain string packs.
            ko_values = set(ko_pack["s"].values())
            ko_items = json.loads(Path(out_dir, "assets", "locales", "items", "koKR.json").read_text(encoding="utf-8"))
            ko_skills = json.loads(Path(out_dir, "assets", "locales", "skills", "koKR.json").read_text(encoding="utf-8"))
            self.assertTrue(Path(out_dir, "data", "skills.json").is_file())
            self.assertEqual("테스트 고유", ko_items["Test Unique"])
            self.assertEqual("산더의 부츠", ko_items["McAuley's Boots"])
            self.assertEqual("수수께끼", ko_items["Runeword4"])
            self.assertEqual("산더의 어리석음", ko_items["McAuley's Folly"])
            self.assertIn("다발 사격", ko_skills.values())
            self.assertIn("areas.sparkly_chest", ko_pack["ui"])

    def test_history_comparison_locale_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp, "cache")
            cache_dir.mkdir(parents=True, exist_ok=True)
            bk_data = os.path.join(tmp, "bk_data")
            _seed_frozen_dataset(bk_data, variant="bk")

            tables_tsv = {
                "weapons": Path(bk_data, "data", "global", "excel", "weapons.txt").read_bytes(),
                "armor": Path(bk_data, "data", "global", "excel", "armor.txt").read_bytes(),
                "misc": Path(bk_data, "data", "global", "excel", "misc.txt").read_bytes(),
                "uniqueitems": Path(bk_data, "data", "global", "excel", "uniqueitems.txt").read_bytes(),
                "setitems": Path(bk_data, "data", "global", "excel", "setitems.txt").read_bytes(),
                "sets": Path(bk_data, "data", "global", "excel", "sets.txt").read_bytes(),
                "runes": Path(bk_data, "data", "global", "excel", "runes.txt").read_bytes(),
                "itemtypes": Path(bk_data, "data", "global", "excel", "itemtypes.txt").read_bytes(),
                "gems": Path(bk_data, "data", "global", "excel", "gems.txt").read_bytes(),
                "properties": Path(bk_data, "data", "global", "excel", "properties.txt").read_bytes(),
                "itemstatcost": Path(bk_data, "data", "global", "excel", "itemstatcost.txt").read_bytes(),
                "skilldesc": Path(bk_data, "data", "global", "excel", "skilldesc.txt").read_bytes(),
                "skills": Path(bk_data, "data", "global", "excel", "skills.txt").read_bytes(),
            }
            blob_map = {name: hashlib.sha1(content).hexdigest() for name, content in tables_tsv.items()}
            blob_bytes = {blob: tables_tsv[name] for name, blob in blob_map.items()}
            sha = "abc1234"

            class _StubCollector:
                def __init__(self) -> None:
                    self.config = {"excel_path": "data/global/excel"}
                    self.excel_path = "data/global/excel"
                    self.revision_traversals = 0

                @staticmethod
                def canonical(identity: str) -> str:
                    return identity

                def git(self, *args: Any, binary: bool = False):
                    cmd = args[0]
                    if cmd == "rev-list":
                        self.revision_traversals += 1
                        return f"{sha}\n"
                    if cmd == "ls-tree":
                        return "\n".join(
                            f"100644 blob {blob}\tdata/global/excel/{name}.txt"
                            for name, blob in blob_map.items()
                        )
                    if cmd == "cat-file" and args[1] == "blob":
                        return blob_bytes[args[2]] if binary else blob_bytes[args[2]].decode("utf-8")
                    return b"" if binary else ""

                def cached(self, filename: str, builder):
                    target = cache_dir / filename
                    if target.exists():
                        return json.loads(target.read_text(encoding="utf-8"))
                    value = builder()
                    target.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
                    return value

            collector = _StubCollector()
            artifact = {
                "source_revision": sha,
                "items": {
                    "unique:Test Unique": {
                        "id": "unique:Test Unique",
                        "coverage": "full",
                        "events": [
                            {
                                "commit": sha,
                                "short_commit": sha[:7],
                                "date": "2026-01-01",
                                "timestamp": "2026-01-01T00:00:00Z",
                                "url": "",
                                "release": "",
                                "kind": "added",
                            }
                        ],
                        "gaps": [],
                    }
                },
            }

            outputs: Dict[str, Dict[str, Any]] = {}
            bundles: Dict[str, Any] = {}
            shared = {}
            for locale in ("enUS", "koKR"):
                repo = D2Repository(bk_data, locale=locale)
                site = empty_wiki_site("Retail", "BKDiablo", locale=locale)
                writer = WikiSiteRecordingWriter(site)
                items = {
                    "unique": [
                        {
                            "id": "Test Unique",
                            "display_name": "Test Unique" if locale == "enUS" else "테스트 고유",
                            "history": dict(artifact["items"]["unique:Test Unique"]),
                        }
                    ],
                    "set": [],
                    "runeword": [],
                }
                bundle = write_history_comparisons(
                    collector, artifact, repo, items, [], [], writer, "Retail",
                    shared=shared, multi_locale=True,
                )
                rev_path = items["unique"][0]["history"]["revisions_path"]
                rev_file = next(df for df in site["data_files"] if df["relative_path"] == rev_path)
                outputs[locale] = {"path": rev_path, "content": rev_file["content"]}
                bundles[locale] = bundle

                bt_site = empty_wiki_site("BTDiablo", "BKDiablo", locale=locale)
                write_history_comparisons(
                    collector, artifact, repo, items, [], [], WikiSiteRecordingWriter(bt_site), "BTDiablo",
                    shared=shared, multi_locale=True,
                )
                bt_revision = json.loads(bt_site["data_files"][0]["content"])
                self.assertEqual(json.loads(rev_file["content"]), bt_revision)

            # True 1-pass: git history traversed exactly once across both locales and baselines.
            self.assertEqual(1, collector.revision_traversals)
            self.assertTrue(outputs["enUS"]["path"].startswith("assets/item-revisions/"))
            self.assertEqual(outputs["enUS"]["path"], outputs["koKR"]["path"])
            self.assertEqual(outputs["enUS"]["content"], outputs["koKR"]["content"])

            payload = json.loads(outputs["enUS"]["content"])
            self.assertEqual(2, payload["schema_version"])
            self.assertNotIn("html", payload["revisions"][0])

            ko_repo = D2Repository(bk_data, locale="koKR")
            ko_strings = resolve_history_strings(ko_repo, bundles["koKR"], WikiTranslator("koKR", repo=ko_repo))
            self.assertEqual("테스트 고유", ko_strings[payload["title_key"]])
            prop_keys = [
                row["new_key"]
                for row in payload["revisions"][0]["comparison"]["property_rows"]
                if row.get("new_key")
            ]
            self.assertIn("받는 물리 피해 20% 감소", [ko_strings.get(k) for k in prop_keys])

            cache_files = sorted(p.name for p in cache_dir.glob("revisions-v2-*.json"))
            self.assertEqual(1, len(cache_files), f"Expected single locale-neutral revision cache, got {cache_files}")
            self.assertEqual([], sorted(p.name for p in cache_dir.glob("presentation-*.json")))

    def test_repository_with_locale_shares_excel_cache_and_matches_fresh_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk_data = os.path.join(tmp, "bk_data")
            _seed_frozen_dataset(bk_data, variant="bk")

            repo_en = D2Repository(bk_data, locale="enUS")
            weapons_en = repo_en.get_excel_table("weapons")
            repo_ko = repo_en.with_locale("koKR")
            fresh_ko = D2Repository(bk_data, locale="koKR")

            self.assertIs(repo_en, repo_en.with_locale("enUS"))
            self.assertEqual("koKR", repo_ko.locale)
            self.assertEqual(fresh_ko.strings, repo_ko.strings)
            self.assertEqual(fresh_ko.exact_strings, repo_ko.exact_strings)
            self.assertEqual(fresh_ko.canonical_strings, repo_ko.canonical_strings)
            self.assertEqual(fresh_ko.exact_canonical_strings, repo_ko.exact_canonical_strings)
            self.assertEqual(fresh_ko.fallback_to_en_keys, repo_ko.fallback_to_en_keys)
            self.assertIs(repo_ko.get_excel_table("weapons"), weapons_en)

            # Tables first loaded after the view exists are shared too.
            armor_ko = repo_ko.get_excel_table("armor")
            self.assertIs(repo_en.get_excel_table("armor"), armor_ko)

    def test_multilocale_build_runs_domain_analysis_once_and_emits_all_domain_locale_packs(self):
        import d2lib.domain.areas as domain_areas
        import d2lib.domain.bases as domain_bases
        import d2lib.domain.catalog as domain_catalog
        import d2lib.domain.drops as domain_drops
        import d2lib.domain.items as domain_items
        import d2lib.domain.mechanics as domain_mechanics
        import d2lib.domain.mercenaries as domain_mercenaries
        import d2lib.domain.misc as domain_misc
        import d2lib.domain.monsters as domain_monsters
        import d2lib.domain.recipes as domain_recipes
        import d2lib.domain.references as domain_references
        import d2lib.domain.skills as domain_skills

        targets = [
            ("d2lib.domain.bases.compare_bases", domain_bases.compare_bases),
            ("d2lib.domain.items.compare_items", domain_items.compare_items),
            ("d2lib.domain.misc.compare_misc", domain_misc.compare_misc),
            ("d2lib.domain.mercenaries.compare_mercenaries", domain_mercenaries.compare_mercenaries),
            ("d2lib.domain.monsters.compare_monsters", domain_monsters.compare_monsters),
            ("d2lib.domain.areas.analyze_areas", domain_areas.analyze_areas),
            ("d2lib.domain.mechanics.compare_mechanics", domain_mechanics.compare_mechanics),
            ("d2lib.domain.drops.analyze_drop_weights", domain_drops.analyze_drop_weights),
            ("d2lib.domain.drops.analyze_drop_sources", domain_drops.analyze_drop_sources),
            ("d2lib.domain.skills.compare_skills", domain_skills.compare_skills),
            ("d2lib.domain.recipes.normalize_recipes_report", domain_recipes.normalize_recipes_report),
            ("d2lib.domain.references.normalize_references_report", domain_references.normalize_references_report),
            ("d2lib.domain.catalog.build_catalog_report", domain_catalog.build_catalog_report),
        ]
        all_domains = (
            "areas", "bases", "bestiary", "drops", "history", "items", "mechanics",
            "mercenaries", "misc", "recipes", "references", "skills",
        )

        with tempfile.TemporaryDirectory() as tmp:
            bk_data = os.path.join(tmp, "bk_data")
            rt_data = os.path.join(tmp, "rt_data")
            bt_data = os.path.join(tmp, "bt_data")
            out_single = os.path.join(tmp, "wiki_single")
            out_bt = os.path.join(tmp, "wiki_bt")
            _seed_frozen_dataset(bk_data, variant="bk")
            _seed_frozen_dataset(rt_data, variant="rt")
            _seed_frozen_dataset(bt_data, variant="bt")

            with ExitStack() as stack:
                spies = [
                    (name, stack.enter_context(patch(name, wraps=orig)))
                    for name, orig in targets
                ]
                generate_wiki.run(
                    item_db_dir=None,
                    skill_tree_dir="",
                    output_dir=out_single,
                    game_data_dir=bk_data,
                    retail_data_dir=rt_data,
                    locales=["enUS", "koKR", "frFR"],
                )
                for name, mock_fn in spies:
                    self.assertEqual(
                        1,
                        mock_fn.call_count,
                        f"Expected single-pass call_count=1 for {name}, got {mock_fn.call_count}",
                    )
                    mock_fn.reset_mock()

                generate_wiki.run(
                    item_db_dir=None,
                    skill_tree_dir="",
                    output_dir=out_bt,
                    game_data_dir=bk_data,
                    retail_data_dir=rt_data,
                    bt_data_dir=bt_data,
                    locales=["enUS", "koKR", "frFR"],
                )
                for name, mock_fn in spies:
                    self.assertEqual(
                        2,
                        mock_fn.call_count,
                        f"Expected BT+Retail single-pass call_count=2 for {name}, got {mock_fn.call_count}",
                    )

            for loc in ("enUS", "koKR", "frFR"):
                for domain in all_domains:
                    pack_path = Path(out_bt, "assets", "locales", domain, f"{loc}.json")
                    self.assertTrue(pack_path.is_file(), f"Missing domain locale pack: {pack_path}")
                    parsed = json.loads(pack_path.read_text(encoding="utf-8"))
                    self.assertIsInstance(parsed, dict, f"Expected JSON dict in {pack_path}")

    def test_overlay_shared_bk_cache_matches_fresh_recipes_and_references_strings(self):
        from d2lib.services.recipes import CubeAnalyzerService, RecipePresentationBuilder
        from d2lib.services.references import ReferenceAnalyzerService
        from d2lib.services.skills import SkillAnalyzerService
        from d2lib.wiki import affix_functions, generator as wiki_generator, overlay_templates
        from d2lib.wiki.slices import skills_and_refs

        with tempfile.TemporaryDirectory() as tmp:
            bk_data = os.path.join(tmp, "bk_data")
            rt_data = os.path.join(tmp, "rt_data")
            bt_data = os.path.join(tmp, "bt_data")
            out_dir = os.path.join(tmp, "wiki")
            _seed_frozen_dataset(bk_data, variant="bk")
            _seed_frozen_dataset(rt_data, variant="rt")
            _seed_frozen_dataset(bt_data, variant="bt")

            in_overlay = False
            overlay_calls = 0
            overlay_service_calls: Dict[str, int] = {}

            def _make_spy(name: str, orig):
                def _spy(*args, **kwargs):
                    if in_overlay:
                        overlay_service_calls[name] = overlay_service_calls.get(name, 0) + 1
                    return orig(*args, **kwargs)
                return _spy

            orig_overlay = wiki_generator.WikiContentBuilder.build_locale_overlay

            def _wrap_overlay(self_builder, *args, **kwargs):
                nonlocal in_overlay, overlay_calls
                overlay_calls += 1
                prev = in_overlay
                in_overlay = True
                try:
                    return orig_overlay(self_builder, *args, **kwargs)
                finally:
                    in_overlay = prev

            spy_specs = [
                (SkillAnalyzerService, "extract_classic_effects_and_labels"),
                (CubeAnalyzerService, "analyze_all_recipes"),
                (CubeAnalyzerService, "analyze_raw_recipes"),
                (RecipePresentationBuilder, "build"),
                (ReferenceAnalyzerService, "build_pages"),
                (affix_functions, "affix_function_groups"),
                (skills_and_refs, "affix_function_groups"),
                (overlay_templates, "affix_function_groups"),
                (wiki_generator, "analyze_history_comparisons"),
            ]

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(wiki_generator.WikiContentBuilder, "build_locale_overlay", _wrap_overlay)
                )
                for target_obj, attr in spy_specs:
                    label = f"{target_obj.__name__ if isinstance(target_obj, type) else target_obj.__name__}.{attr}"
                    orig_fn = getattr(target_obj, attr)
                    stack.enter_context(patch.object(target_obj, attr, _make_spy(label, orig_fn)))

                generate_wiki.run(
                    item_db_dir=None,
                    skill_tree_dir="",
                    output_dir=out_dir,
                    game_data_dir=bk_data,
                    retail_data_dir=rt_data,
                    bt_data_dir=bt_data,
                    locales=["enUS", "koKR", "frFR"],
                )

            # 2 secondary locales (koKR, frFR) x 2 baselines (Retail, BT) = 4 overlay passes.
            self.assertEqual(4, overlay_calls)
            self.assertEqual(
                {},
                overlay_service_calls,
                f"Secondary locale overlays must run zero legacy services, got: {overlay_service_calls}",
            )

            fresh_site = WikiGenerator(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=os.path.join(tmp, "fresh_ko"),
                game_data_dir=bk_data,
                retail_data_dir=rt_data,
                locale="koKR",
            ).build_site()
            for domain in ("skills", "recipes", "references"):
                packed = json.loads(
                    Path(out_dir, "assets", "locales", domain, "koKR.json").read_text(encoding="utf-8")
                )
                fresh = fresh_site["domain_strings"][domain]
                self.assertEqual(
                    set(fresh.keys()),
                    set(packed.keys()),
                    f"Key mismatch in {domain}: missing={set(fresh) - set(packed)}, extra={set(packed) - set(fresh)}",
                )
                for key, val in fresh.items():
                    self.assertEqual(val, packed.get(key), f"Mismatch in {domain} key {key!r}")


if __name__ == "__main__":
    unittest.main()

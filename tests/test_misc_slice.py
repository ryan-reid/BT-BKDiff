import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.data.misc import load_misc_tables, resolve_misc_strings
from d2lib.domain.misc import compare_misc
from d2lib.repository import strip_d2_formatting
from d2lib.services.resolver import PropertyResolverService, resolve_property_sequence
from d2lib.wiki.generator import WikiContentBuilder
from d2lib.wiki.locale_slots import SlottedPage
from d2lib.wiki.mediawiki import MediaWikiRenderer
from d2lib.wiki.publication import empty_wiki_site
from d2lib.wiki.renderers import HtmlWikiRenderer


class _FakeMiscRepo:
    def __init__(self, tables: dict, strings: dict | None = None, locale: str = "enUS"):
        self.mpq_path = ""
        self.locale = locale
        self._tables = tables
        self.exact_strings = dict(strings or {})
        self.strings = {k.lower(): v for k, v in (strings or {}).items()}
        self.fallback_to_en_keys = set()

    def get_excel_table(self, table_name: str):
        return list(self._tables.get(table_name, []))

    def get_string(self, key: str) -> str:
        if not key:
            return ""
        val = self.exact_strings.get(key) or self.strings.get(key.lower(), "")
        return strip_d2_formatting(val) if val else ""

    def load_tsv(self, file_path: str):
        return []


def _sample_misc_tables():
    itemtypes = [
        {"Code": "shrd", "ItemType": "Shard", "Equiv1": "terrt", "UICategory": ""},
        {"Code": "terrt", "ItemType": "Shards & Tokens", "Equiv1": "", "UICategory": "terrt"},
    ]
    properties = [
        {"code": "dex", "func1": "1", "stat1": "dexterity"},
    ]
    itemstatcost = [
        {"Stat": "dexterity", "descfunc": "1", "descval": "1", "descstrpos": "ModStr1b", "descstrneg": "ModStr1b"},
    ]
    bk_misc = [
        {
            "name": "Perfect Emerald",
            "namestr": "gpg",
            "code": "gpg",
            "type": "gem4",
            "level": "18",
            "levelreq": "18",
            "cost": "1500",
            "spawnable": "1",
        },
        {
            "name": "El Rune",
            "namestr": "r01",
            "code": "r01",
            "type": "rune",
            "level": "11",
            "levelreq": "11",
            "stackable": "1",
            "maxstack": "100",
            "cost": "200",
            "spawnable": "1",
        },
        {
            "name": "Crafting Tablet",
            "namestr": "bct",
            "code": "bct",
            "type": "spot",
            "useable": "0",
            "level": "1",
            "cost": "500",
            "spawnable": "1",
        },
        {
            "name": "Terror Shard",
            "namestr": "sh1",
            "code": "sh1",
            "type": "shrd",
            "level": "75",
            "cost": "0",
            "spawnable": "1",
        },
        {
            "name": "Hidden Stub",
            "namestr": "hp0",
            "code": "hp0",
            "type": "hpot",
            "UICatOverride": "null",
            "spawnable": "0",
        },
    ]
    rt_misc = [
        dict(bk_misc[0], level="15", cost="1200"),
        dict(bk_misc[2]),
    ]
    bk_gems = [
        {
            "code": "gpg",
            "weaponMod1Code": "dex",
            "weaponMod1Min": "15",
            "weaponMod1Max": "15",
            "helmMod1Code": "dex",
            "helmMod1Min": "12",
            "helmMod1Max": "12",
        },
        {
            "code": "r01",
            "shieldMod1Code": "dex",
            "shieldMod1Min": "5",
            "shieldMod1Max": "5",
        },
    ]
    rt_gems = [
        {
            "code": "gpg",
            "weaponMod1Code": "dex",
            "weaponMod1Min": "10",
            "weaponMod1Max": "10",
            "helmMod1Code": "dex",
            "helmMod1Min": "12",
            "helmMod1Max": "12",
        },
    ]
    return (
        {"itemtypes": itemtypes, "properties": properties, "itemstatcost": itemstatcost, "misc": bk_misc, "gems": bk_gems},
        {"itemtypes": itemtypes, "properties": properties, "itemstatcost": itemstatcost, "misc": rt_misc, "gems": rt_gems},
    )


def _locale_strings(locale: str) -> dict:
    if locale == "zhTW":
        return {
            "gpg": "完美綠寶石",
            "r01": "1號符文 艾爾",
            "bct": "製作石板",
            "sh1": "恐懼裂片",
            "gems": "寶石",
            "runes": "符文",
            "terrt": "裂片與代幣",
            "StrGemX1": "頭盔：",
            "StrGemX2": "盾牌：",
            "StrGemX3": "武器：",
            "StrGemX4": "護甲：",
            "ModStr1b": "%+d 點敏捷",
        }
    return {
        "gpg": "Perfect Emerald",
        "r01": "El Rune",
        "bct": "Crafting Tablet",
        "sh1": "Terror Shard",
        "gems": "Gems",
        "runes": "Runes",
        "terrt": "Shards & Tokens",
        "StrGemX1": "Helms:",
        "StrGemX2": "Shields:",
        "StrGemX3": "Weapons:",
        "StrGemX4": "Armor:",
        "ModStr1b": "%+d to Dexterity",
    }


class TestMiscSlice(unittest.TestCase):
    def test_compare_misc_is_locale_neutral_and_tracks_categories_and_socket_diffs(self):
        bk_tbls, rt_tbls = _sample_misc_tables()
        t_en = load_misc_tables(_FakeMiscRepo(bk_tbls, _locale_strings("enUS"), locale="enUS"))
        t_rt_en = load_misc_tables(_FakeMiscRepo(rt_tbls, _locale_strings("enUS"), locale="enUS"))
        t_zh = load_misc_tables(_FakeMiscRepo(bk_tbls, _locale_strings("zhTW"), locale="zhTW"))
        t_rt_zh = load_misc_tables(_FakeMiscRepo(rt_tbls, _locale_strings("zhTW"), locale="zhTW"))

        rep_en = compare_misc(t_en, t_rt_en)
        rep_zh = compare_misc(t_zh, t_rt_zh)
        self.assertEqual(rep_en.to_dict(), rep_zh.to_dict())

        mat_by_cat = {g.category_key: g for g in rep_en.material_groups}
        gem_by_cat = {g.category_key: g for g in rep_en.gem_rune_groups}
        self.assertEqual(set(mat_by_cat), {"crafting", "terrt"})
        self.assertEqual(set(gem_by_cat), {"runes", "gems"})

        all_codes = {m.code for g in (*rep_en.material_groups, *rep_en.gem_rune_groups) for m in g.members}
        self.assertNotIn("hp0", all_codes)

        emerald = next(m for m in gem_by_cat["gems"].members if m.code == "gpg")
        self.assertEqual(emerald.status, "modified")
        self.assertEqual(emerald.comparison_state, "modified")
        weapon_slot = next(s for s in emerald.socket_slots if s.slot == "weapon")
        helm_slot = next(s for s in emerald.socket_slots if s.slot == "helm")
        self.assertEqual(weapon_slot.status, "changed")
        self.assertEqual(helm_slot.status, "same")
        self.assertNotEqual(weapon_slot.current_fx_key, weapon_slot.baseline_fx_key)

        repo_zh = _FakeMiscRepo(bk_tbls, _locale_strings("zhTW"), locale="zhTW")
        resolver_zh = PropertyResolverService(repo_zh, property_groups=[])
        strings_zh = resolve_misc_strings(
            repo_zh,
            rep_en.string_keys,
            category_specs=rep_en.category_specs,
            fx_specs=rep_en.fx_specs,
            resolve_props=lambda raw: [
                dto["resolved_text"]
                for dto in resolve_property_sequence(resolver_zh, raw)
                if dto.get("resolved_text")
            ],
        )
        self.assertEqual(strings_zh["gpg"], "完美綠寶石")
        self.assertEqual(strings_zh["cat.label.gems"], "寶石")
        self.assertEqual(strings_zh["slot.label.weapon"], "武器")
        self.assertEqual(strings_zh["slot.label.helm"], "護甲/頭盔")
        self.assertEqual(strings_zh[weapon_slot.current_fx_key], "+15 點敏捷")
        self.assertEqual(strings_zh[weapon_slot.baseline_fx_key], "+10 點敏捷")

    def test_presentation_emits_misc_and_gems_json_string_packs_and_slotted_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bk_tbls, rt_tbls = _sample_misc_tables()
            repo_en = _FakeMiscRepo(bk_tbls, _locale_strings("enUS"), locale="enUS")
            rt_en = _FakeMiscRepo(rt_tbls, _locale_strings("enUS"), locale="enUS")
            repo_zh = _FakeMiscRepo(bk_tbls, _locale_strings("zhTW"), locale="zhTW")
            rt_zh = _FakeMiscRepo(rt_tbls, _locale_strings("zhTW"), locale="zhTW")

            builder_en = WikiContentBuilder(
                None, "", str(root / "out_en"),
                game_data_dir="", retail_data_dir="", locale="enUS",
                repo=repo_en, retail_repo=rt_en,
            )
            mat_count, gem_count = builder_en._write_misc_and_gems_pages()
            self.assertEqual((mat_count, gem_count), (2, 2))

            files_en = {df["relative_path"]: df["content"] for df in builder_en.site["data_files"]}
            self.assertIn("data/misc.json", files_en)
            self.assertIn("data/gems-runes.json", files_en)
            self.assertIn("assets/locales/misc/enUS.json", files_en)
            self.assertNotIn("完美綠寶石", files_en["data/gems-runes.json"])

            builder_zh = WikiContentBuilder(
                None, "", str(root / "out_zh"),
                game_data_dir="", retail_data_dir="", locale="zhTW",
                repo=repo_zh, retail_repo=rt_zh,
            )
            builder_zh._write_misc_and_gems_pages()
            files_zh = {df["relative_path"]: df["content"] for df in builder_zh.site["data_files"]}
            zh_pack = json.loads(files_zh["assets/locales/misc/zhTW.json"])
            self.assertEqual(zh_pack["gpg"], "完美綠寶石")
            self.assertEqual(zh_pack["slot.label.shield"], "盾牌")

            renderer = HtmlWikiRenderer()
            packed_en = dict(renderer.render_packed_pages(builder_en.site, primary=True))
            packed_zh = dict(renderer.render_packed_pages(builder_zh.site, primary=False))

            for path in ("misc/index.html", "gems-runes/index.html"):
                self.assertIsInstance(packed_en[path], SlottedPage)
                self.assertIsInstance(packed_zh[path], SlottedPage)
                self.assertEqual(set(packed_en[path].values), set(packed_zh[path].values))
                self.assertIn("assets/misc.js", packed_en[path].html or "")

            misc_page = next(p for p in builder_zh.site["pages"] if p["output_path"] == "misc/index.html")
            mw = MediaWikiRenderer().render_page(misc_page, empty_wiki_site("Retail", "BKDiablo", locale="zhTW"))
            self.assertIn("製作石板", mw)
            self.assertIn("恐懼裂片", mw)

    def test_runes_sort_by_rune_code_number_within_same_level(self):
        bk_tbls, rt_tbls = _sample_misc_tables()
        bk_tbls["misc"].extend([
            {"name": "Nef Rune", "namestr": "r04", "code": "r04", "type": "rune", "level": "13", "levelreq": "13", "spawnable": "1"},
            {"name": "Tir Rune", "namestr": "r03", "code": "r03", "type": "rune", "level": "13", "levelreq": "13", "spawnable": "1"},
        ])
        report = compare_misc(
            load_misc_tables(_FakeMiscRepo(bk_tbls, _locale_strings("enUS"), locale="enUS")),
            load_misc_tables(_FakeMiscRepo(rt_tbls, _locale_strings("enUS"), locale="enUS")),
        )
        runes_group = next(g for g in report.gem_rune_groups if g.category_key == "runes")
        self.assertEqual(["r01", "r03", "r04"], [m.code for m in runes_group.members])

    def test_holiday_gifts_group_separately_and_sort_naturally(self):
        bk_tbls, rt_tbls = _sample_misc_tables()
        bk_tbls["misc"].extend([
            {"name": "Event Gift z01", "namestr": "gft", "code": "z01", "type": "spot", "level": "1", "levelreq": "0", "spawnable": "1"},
            {"name": "Event Gift 100", "namestr": "gft", "code": "y00", "type": "spot", "level": "1", "levelreq": "0", "spawnable": "1"},
            {"name": "Event Gift 1", "namestr": "gft", "code": "y01", "type": "spot", "level": "1", "levelreq": "0", "spawnable": "1"},
            {"name": "Event Gift", "namestr": "gft", "code": "gft", "type": "spot", "level": "1", "levelreq": "0", "spawnable": "1"},
        ])
        report = compare_misc(
            load_misc_tables(_FakeMiscRepo(bk_tbls, _locale_strings("enUS"), locale="enUS")),
            load_misc_tables(_FakeMiscRepo(rt_tbls, _locale_strings("enUS"), locale="enUS")),
        )
        mat_by_cat = {g.category_key: g for g in report.material_groups}
        self.assertIn("holiday_gifts", mat_by_cat)
        self.assertEqual(["gft", "y01", "y00", "z01"], [m.code for m in mat_by_cat["holiday_gifts"].members])
        self.assertEqual(["bct"], [m.code for m in mat_by_cat["crafting"].members])


if __name__ == "__main__":
    unittest.main()

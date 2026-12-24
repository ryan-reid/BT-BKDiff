import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.data.drops import load_drops_tables, resolve_drops_strings
from d2lib.domain.drops import TreasureClassEntry, analyze_drop_sources, analyze_drop_weights, parse_item_group_token
from d2lib.repository import strip_d2_formatting
from d2lib.wiki.generator import WikiContentBuilder
from d2lib.wiki.locale_slots import SlottedPage
from d2lib.wiki.mediawiki import MediaWikiRenderer
from d2lib.wiki.publication import empty_wiki_site
from d2lib.wiki.renderers import HtmlWikiRenderer


class _FakeDropsRepo:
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


def _sample_drops_tables():
    return {
        "weapons": [
            {"code": "7gm", "namestr": "7gm", "name": "Thunder Maul", "type": "hamm"},
        ],
        "armor": [
            {"code": "ci3", "namestr": "", "name": "Diadem", "type": "circ"},
        ],
        "misc": [
            {"code": "gld", "namestr": "gld", "name": "Gold", "type": "gold"},
        ],
        "uniqueitems": [
            {"index": "Mindrend", "code": "7gm", "rarity": "3", "lvl": "85", "lvl req": "70", "spawnable": "1"},
            {"index": "Thunder One", "code": "7gm", "rarity": "1", "lvl": "90", "lvl req": "80", "spawnable": "1"},
            {"index": "DisabledPick", "code": "7gm", "rarity": "99", "disabled": "1", "spawnable": "1"},
            {"index": "SoloUnique", "code": "ci3", "rarity": "1", "spawnable": "1"},
        ],
        "setitems": [
            {"index": "Bright Circlet", "item": "ci3", "rarity": "20", "lvl": "40", "lvl req": "30", "spawnable": "1"},
            {"index": "Dim Circlet", "item": "ci3", "rarity": "1", "lvl": "80", "lvl req": "65", "spawnable": "1"},
        ],
        "treasureclassex": [
            {
                "Treasure Class": "Countess",
                "group": "1",
                "level": "12",
                "Picks": "-2",
                "NoDrop": "0",
                "Unique": "800",
                "Item1": "Countess Rune",
                "Prob1": "2",
                "Item2": "Bright Circlet",
                "Prob2": "1",
            },
            {
                "Treasure Class": "Countess Rune",
                "Picks": "1",
                "Item1": '"gld,mul=1280"',
                "Prob1": "3",
                "Item2": "Mindrend",
                "Prob2": "1",
            },
        ],
        "monstats": [
            {"Id": "diablo", "NameStr": "Diablo", "TreasureClass(H)": "Countess"},
        ],
        "superuniques": [
            {"Name": "The Countess", "TC(H)": "Countess"},
        ],
    }


def _locale_strings(locale: str) -> dict:
    if locale == "koKR":
        return {
            "7gm": "천둥 망치",
            "Diadem": "다이어뎀",
            "gld": "골드",
            "Mindrend": "해골 분쇄기",
            "Thunder One": "천둥 일격",
            "Bright Circlet": "빛나는 서클릿",
            "Diablo": "디아블로",
            "The Countess": "백작",
        }
    return {
        "7gm": "Thunder Maul",
        "gld": "Gold",
        "Mindrend": "Skull Splitter",
        "Thunder One": "Thunder One",
        "Bright Circlet": "Bright Circlet",
        "Diablo": "Diablo",
        "The Countess": "The Countess",
    }


class TestDropsSlice(unittest.TestCase):
    def test_analyze_drop_weights_and_sources_are_locale_neutral(self):
        tables = _sample_drops_tables()
        t_en = load_drops_tables(_FakeDropsRepo(tables, _locale_strings("enUS"), locale="enUS"))
        t_ko = load_drops_tables(_FakeDropsRepo(tables, _locale_strings("koKR"), locale="koKR"))

        w_en = analyze_drop_weights(t_en)
        w_ko = analyze_drop_weights(t_ko)
        self.assertEqual(w_en.to_dict(), w_ko.to_dict())

        s_en = analyze_drop_sources(t_en)
        s_ko = analyze_drop_sources(t_ko)
        self.assertEqual(s_en.to_dict(), s_ko.to_dict())

        self.assertEqual(w_en.summary.set_pools, 1)
        self.assertEqual(w_en.summary.unique_pools, 1)
        self.assertEqual(w_en.summary.total_pools, 2)

        by_id = {g.id: g for g in w_en.groups}
        # DisabledPick is ignored so total rarity = 3 + 1 = 4 (75.0% / 25.0%)
        self.assertEqual(by_id["unique-7gm"].total_weight, 4)
        self.assertEqual([c.id for c in by_id["unique-7gm"].candidates], ["Mindrend", "Thunder One"])
        self.assertAlmostEqual(by_id["unique-7gm"].candidates[0].chance, 75.0)
        # SoloUnique ignored because <2 candidates
        self.assertNotIn("unique-ci3", by_id)

        by_tc = {r.name: r for r in s_en.rows}
        self.assertTrue(by_tc["Countess"].guaranteed_picks)
        self.assertEqual(by_tc["Countess Rune"].entries[0].code, "gld")
        self.assertEqual(by_tc["Countess Rune"].entries[0].modifiers, "mul=1280")
        self.assertEqual(by_tc["Countess Rune"].entries[0].source_kind, "misc")
        self.assertEqual(by_tc["Countess Rune"].parents[0].name_key, "Countess")
        self.assertTrue(by_tc["Countess Rune"].parents[0].guaranteed)
        self.assertEqual(by_tc["Countess"].monster_sources[0].label, "Hell")
        self.assertEqual(by_tc["Countess"].superunique_sources[0].label, "Hell")

        merged_keys = set(w_en.string_keys) | set(s_en.string_keys)
        merged_chains = {c[0]: c for c in (*s_en.base_item_chains, *w_en.base_item_chains)}
        strings_ko = resolve_drops_strings(
            _FakeDropsRepo(tables, _locale_strings("koKR"), locale="koKR"),
            merged_keys,
            base_item_chains=tuple(merged_chains.values()),
            fallbacks=dict(w_en.item_fallbacks),
        )
        self.assertEqual(strings_ko["base.7gm"], "천둥 망치")
        self.assertEqual(strings_ko["base.ci3"], "다이어뎀")
        self.assertEqual(strings_ko["base.gld"], "골드")
        self.assertEqual(strings_ko["Mindrend"], "해골 분쇄기")
        self.assertEqual(strings_ko["Dim Circlet"], "Dim Circlet")
        self.assertEqual(strings_ko["Diablo"], "디아블로")
        self.assertEqual(strings_ko["The Countess"], "백작")

    def test_presentation_emits_json_string_packs_unique_slots_and_mediawiki(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tables = _sample_drops_tables()
            repo_en = _FakeDropsRepo(tables, _locale_strings("enUS"), locale="enUS")
            repo_ko = _FakeDropsRepo(tables, _locale_strings("koKR"), locale="koKR")

            builder_en = WikiContentBuilder(
                None, "", str(root / "out_en"),
                game_data_dir="",
                retail_data_dir="",
                locale="enUS",
                repo=repo_en,
            )
            pool_count = builder_en._write_drops_pages()
            self.assertEqual(pool_count, 2)

            files_en = {df["relative_path"]: df["content"] for df in builder_en.site["data_files"]}
            self.assertIn("data/drop-weights.json", files_en)
            self.assertIn("data/drop-sources.json", files_en)
            self.assertIn("assets/locales/drops/enUS.json", files_en)
            self.assertNotIn("해골 분쇄기", files_en["data/drop-weights.json"])
            self.assertNotIn("백작", files_en["data/drop-sources.json"])

            builder_ko = WikiContentBuilder(
                None, "", str(root / "out_ko"),
                game_data_dir="",
                retail_data_dir="",
                locale="koKR",
                repo=repo_ko,
            )
            builder_ko._write_drops_pages()
            files_ko = {df["relative_path"]: df["content"] for df in builder_ko.site["data_files"]}
            ko_pack = json.loads(files_ko["assets/locales/drops/koKR.json"])
            self.assertEqual(ko_pack["base.7gm"], "천둥 망치")
            self.assertEqual(ko_pack["Mindrend"], "해골 분쇄기")

            renderer = HtmlWikiRenderer()
            packed_en = dict(renderer.render_packed_pages(builder_en.site, primary=True))
            packed_ko = dict(renderer.render_packed_pages(builder_ko.site, primary=False))

            for path in ("drops/index.html", "drops/sources/index.html"):
                self.assertIsInstance(packed_en[path], SlottedPage)
                self.assertIsInstance(packed_ko[path], SlottedPage)
                self.assertEqual(set(packed_en[path].values), set(packed_ko[path].values))
                self.assertIn("assets/drops.js", packed_en[path].html or "")

            self.assertIn('data-drops-url="../data/drop-weights.json"', packed_en["drops/index.html"].html or "")
            self.assertIn('data-drop-sources-url="../../data/drop-sources.json"', packed_en["drops/sources/index.html"].html or "")

            drops_page = next(p for p in builder_ko.site["pages"] if p["output_path"] == "drops/index.html")
            wikitext = MediaWikiRenderer().render_page(drops_page, empty_wiki_site("Retail", "BKDiablo", locale="koKR"))
            self.assertIn("천둥 망치", wikitext)
            self.assertIn("해골 분쇄기 (75.0%)", wikitext)


class TestItemGroupTokens(unittest.TestCase):
    def test_parse_item_group_token(self):
        self.assertEqual(("bow", 45), parse_item_group_token("bow45"))
        self.assertEqual(("weap", 3), parse_item_group_token("weap3"))
        self.assertEqual(("armo", 87), parse_item_group_token("armo87"))
        # Not a multiple of 3, not a type+level shape, or a treasure class name.
        self.assertEqual(("", 0), parse_item_group_token("bow44"))
        self.assertEqual(("", 0), parse_item_group_token("gld"))
        self.assertEqual(("", 0), parse_item_group_token("Andariel Essence (H)"))

    def test_token_fields_only_serialized_for_item_groups(self):
        base = dict(slot=1, raw="x", code="x", kind="token", label_key="x", prob="1", modifiers="", source_kind="token")
        self.assertNotIn("token_type", TreasureClassEntry(**base).to_dict())
        token = TreasureClassEntry(**{**base, "token_type": "bow", "token_level": 45}).to_dict()
        self.assertEqual(("bow", 45), (token["token_type"], token["token_level"]))


if __name__ == "__main__":
    unittest.main()

import html.parser
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts"))
sys.path.insert(0, os.path.dirname(__file__))

from cli import generate_wiki
from d2lib.repository import D2Repository
from d2lib.wiki.generator import WikiGenerator
from d2lib.wiki.i18n import ALL_D2R_LOCALES, DEFAULT_LOCALES_DIR, WikiTranslator, locale_display_name
from d2lib.wiki.publication import WikiSiteRecordingWriter, empty_wiki_site
from d2lib.wiki.renderers import HtmlWikiRenderer, WikiRenderer
from test_multilocale_wiki_build import _seed_frozen_dataset


class _LinkAndI18nParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.locale_options: List[Dict[str, str]] = []
        self.comparison_links: List[Dict[str, str]] = []
        self.script_srcs: List[str] = []
        self.body_attrs: Dict[str, str] = {}
        self.html_lang: str = ""
        self.i18n_json: str = ""
        self._in_i18n = False

    def handle_starttag(self, tag: str, attrs: List[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.html_lang = attr_map.get("lang", "")
        elif tag == "body":
            self.body_attrs = attr_map
        elif tag == "a" and "data-locale-option" in attr_map:
            self.locale_options.append({
                "locale": attr_map.get("data-locale-option", ""),
                "href": attr_map.get("href", ""),
                "lang": attr_map.get("lang", ""),
                "active": str("is-active" in attr_map.get("class", "")),
            })
        elif tag == "a" and "data-comparison-link" in attr_map:
            self.comparison_links.append({
                "href": attr_map.get("href", ""),
                "active": str("is-active" in attr_map.get("class", "")),
            })
        elif tag == "script":
            if attr_map.get("src"):
                self.script_srcs.append(attr_map["src"])
            if attr_map.get("id") == "wiki-i18n":
                self._in_i18n = True

    def handle_data(self, data: str) -> None:
        if self._in_i18n:
            self.i18n_json += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_i18n:
            self._in_i18n = False


class _StubD2Repo:
    def __init__(self, strings: Dict[str, str]) -> None:
        self.strings = {k.lower(): v for k, v in strings.items()}

    def get_string(self, key: str) -> str:
        return self.strings.get(key.lower(), key)


class TestWikiUII18n(unittest.TestCase):
    def test_translator_reuses_d2_keys_and_falls_back_cleanly(self):
        repo = _StubD2Repo({
            "ItemStats1e": "Benötigte Stärke: %d",
            "ItemStats1h": "Verteidigung： %d",
            "ItemStats1p": "Benötigte Stufe: %d",
            "Runewords": "Runenworte",
        })
        de_tr = WikiTranslator("deDE", repo=repo)
        self.assertEqual("Benötigte Stärke", de_tr.t("stat.str_req"))
        self.assertEqual("Verteidigung", de_tr.t("stat.defense"))
        self.assertEqual("Benötigte Stufe", de_tr.stat_label({"key": "level_req", "label": "Level Requirement"}))
        self.assertEqual("Runenworte", de_tr.t("nav.runewords"))

        # Compact enUS defaults are preserved even when repo provides ItemStats keys
        en_repo = _StubD2Repo({"ItemStats1h": "Defense: %d", "ItemStats1e": "Required Strength: %d"})
        en_tr = WikiTranslator("enUS", repo=en_repo)
        self.assertEqual("Def", en_tr.stat_label({"key": "defense", "label": "Def"}))
        self.assertEqual("Level Requirement", en_tr.stat_label({"key": "level_req", "label": "Level Requirement"}))

        # Unknown locale without a bundled JSON file reuses D2_UI_STRING_KEYS and falls back cleanly
        sv_tr = WikiTranslator("svSE", repo=repo)
        self.assertEqual("Benötigte Stärke", sv_tr.t("stat.str_req"))
        self.assertEqual("Runenworte", sv_tr.t("nav.runewords"))

        xx_tr = WikiTranslator("xxXX", repo=_StubD2Repo({}))
        self.assertEqual("Runewords", xx_tr.t("nav.runewords"))
        self.assertEqual("CustomMod Only", xx_tr.t("status.mod_only", new_label="CustomMod"))
        self.assertEqual("missing.ui.key", xx_tr.t("missing.ui.key"))
        self.assertEqual("Fallback Text", xx_tr.t_or("missing.ui.key", "Fallback Text"))
        self.assertEqual("한국어", locale_display_name("koKR"))

        # Curated data/wiki_locales/<loc>.json overrides D2R UI quirks cleanly
        quirky_repo = _StubD2Repo({
            "StrSklTree25": " del fuoco\n   Magie",
            "MiniPanelHireinv": "傭兵物品欄",
            "StrSklTree17": "ポイズン/",
        })
        self.assertEqual("Fuoco", WikiTranslator("itIT", repo=quirky_repo).t("merc.stat.fire"))
        self.assertEqual("傭兵", WikiTranslator("zhTW", repo=quirky_repo).t("nav.mercenaries"))
        self.assertEqual("毒", WikiTranslator("jaJP", repo=quirky_repo).t("merc.stat.poison"))

    def test_all_d2r_locales_have_complete_valid_ui_catalogs(self):
        placeholder_re = re.compile(r"\{[a-zA-Z0-9_]+\}")
        en_path = Path(DEFAULT_LOCALES_DIR, "enUS.json")
        self.assertTrue(en_path.is_file())
        en_data = json.loads(en_path.read_text(encoding="utf-8-sig"))
        en_keys = set(en_data.keys())

        for loc in ALL_D2R_LOCALES:
            loc_path = Path(DEFAULT_LOCALES_DIR, f"{loc}.json")
            self.assertTrue(loc_path.is_file(), f"Missing UI catalog for {loc}: {loc_path}")
            loc_data = json.loads(loc_path.read_text(encoding="utf-8-sig"))
            self.assertEqual(en_keys, set(loc_data.keys()), f"Key mismatch in {loc}.json")
            non_en_diff = 0
            for key, en_val in en_data.items():
                val = loc_data[key]
                self.assertIsInstance(val, str, f"Non-string value in {loc}.json[{key}]")
                self.assertTrue(val.strip(), f"Empty value in {loc}.json[{key}]")
                self.assertEqual(
                    sorted(placeholder_re.findall(en_val)),
                    sorted(placeholder_re.findall(val)),
                    f"Placeholder mismatch in {loc}.json[{key}]: {en_val!r} vs {val!r}",
                )
                if loc != "enUS" and val != en_val:
                    non_en_diff += 1
            if loc != "enUS":
                ratio = non_en_diff / len(en_keys)
                self.assertGreater(ratio, 0.90, f"Low translation coverage in {loc}.json: {ratio:.1%}")

    def test_custom_new_label_eliminates_hardcoded_bk_strings(self):
        renderer = WikiRenderer()
        history_macro = renderer.environment.get_template("history.html").make_module({"new_label": "AscendedMod"}).item_history
        history_html = history_macro({"coverage": "unavailable"})
        self.assertIn("AscendedMod history", history_html)
        self.assertNotIn("BK history", history_html)

        revision_html = renderer.render(
            "history_revision.html",
            comparison={"stat_rows": [], "property_rows": []},
            is_first=False,
            prev_date="2026-01-01",
            this_date="2026-02-01",
            reason="Missing snapshot.",
            new_label="AscendedMod",
            old_label="Retail",
        )
        self.assertIn("AscendedMod At · 2026-02-01", revision_html)
        self.assertIn("No current AscendedMod stats have been substituted.", revision_html)
        self.assertNotIn("BK At", revision_html)
        self.assertNotIn("current BK stats", revision_html)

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
                old_label="Retail",
                new_label="AscendedMod",
                game_data_dir=bk_data,
                retail_data_dir=rt_data,
                locale="enUS",
            ).build_site()

            html_renderer = HtmlWikiRenderer()
            base_rendered = html_renderer.render_page(
                next(p for p in site["pages"] if p["output_path"] == "index.html"),
                site,
            )
            self.assertIn("Explore AscendedMod source revisions over time.", base_rendered)
            self.assertNotIn("Explore BK source revisions", base_rendered)

            affixes_page = next((p for p in site["pages"] if p["output_path"] == "references/affixes/index.html"), None)
            if affixes_page is not None:
                affixes_rendered = html_renderer.render_page(affixes_page, site)
                self.assertNotIn("rares in BKDiablo", affixes_rendered)

    def test_translated_chrome_and_js_catalog_in_kokr_and_dede(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk_data = os.path.join(tmp, "bk_data")
            rt_data = os.path.join(tmp, "rt_data")
            out_dir = os.path.join(tmp, "out")
            _seed_frozen_dataset(bk_data, variant="bk")
            _seed_frozen_dataset(rt_data, variant="rt")

            html_renderer = HtmlWikiRenderer()
            for locale, expected_nav, expected_runeword_heading, expected_stat in (
                ("koKR", "사냥터", "룬어", "요구 레벨"),
                ("deDE", "Gebiete", "Runenworte", "Benötigte Stufe"),
            ):
                site = WikiGenerator(
                    item_db_dir=None,
                    skill_tree_dir="",
                    output_dir=out_dir,
                    new_label="AscendedMod",
                    game_data_dir=bk_data,
                    retail_data_dir=rt_data,
                    locale=locale,
                ).build_site()

                items_dto = next(p for p in site["pages"] if p["output_path"] == "items/index.html")
                items_html = html_renderer.render_page(items_dto, site)
                self.assertIn(expected_nav, items_html)
                self.assertIn(expected_runeword_heading, items_html)
                self.assertIn('id="items-strings"', items_html)
                self.assertIn('<option value="all">', items_html)

                parsed = _LinkAndI18nParser()
                parsed.feed(items_html)
                i18n_payload = json.loads(parsed.i18n_json)
                self.assertEqual(expected_stat, i18n_payload["stat.level_req"])
                self.assertEqual(
                    WikiTranslator(locale).t("status.mod_only", new_label="AscendedMod"),
                    i18n_payload["status.mod_only"],
                )
                self.assertIn("areas.sparkly_chest", i18n_payload)
                self.assertIn("history.dialog_title", i18n_payload)

    def test_multilocale_language_switcher_links_and_single_locale_omission(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk_data = os.path.join(tmp, "bk_data")
            rt_data = os.path.join(tmp, "rt_data")
            bt_data = os.path.join(tmp, "bt_data")
            _seed_frozen_dataset(bk_data, variant="bk")
            _seed_frozen_dataset(rt_data, variant="rt")
            _seed_frozen_dataset(bt_data, variant="bt")

            # Add magicprefix row so references/affixes/index.html renders too.
            for root in (bk_data, rt_data, bt_data):
                Path(root, "data", "global", "excel", "magicprefix.txt").write_text(
                    "Name\tspawnable\tlevel\titype1\tfrequency\trare\tmod1code\tmod1min\tmod1max\n"
                    "Sturdy\t1\t5\thelm\t1\t1\tstr\t1\t3\n",
                    encoding="utf-8",
                )

            # Single-locale build omits language switcher and locale packs completely.
            single_out = Path(tmp, "single_wiki")
            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=str(single_out),
                game_data_dir=bk_data,
                retail_data_dir=rt_data,
                locales=["enUS"],
            )
            single_home = _LinkAndI18nParser()
            single_home.feed((single_out / "index.html").read_text(encoding="utf-8"))
            self.assertEqual([], single_home.locale_options)
            self.assertFalse((single_out / "assets" / "locales" / "manifest.json").exists())

            # Multi-locale --compare-bt build produces one canonical site + static locale packs.
            multi_out = Path(tmp, "multi_wiki")
            generate_wiki.run(
                item_db_dir=None,
                skill_tree_dir="",
                output_dir=str(multi_out),
                game_data_dir=bk_data,
                retail_data_dir=rt_data,
                bt_data_dir=bt_data,
                locales=["enUS", "deDE", "koKR"],
            )

            self.assertFalse((multi_out / "deDE").exists())
            self.assertFalse((multi_out / "koKR").exists())

            html_files = [
                p for p in multi_out.rglob("*.html")
                if "reports" not in p.relative_to(multi_out).parts
            ]
            self.assertGreater(len(html_files), 0)
            for html_file in html_files:
                parsed = _LinkAndI18nParser()
                parsed.feed(html_file.read_text(encoding="utf-8"))
                self.assertEqual(["enUS", "deDE", "koKR"], [opt["locale"] for opt in parsed.locale_options], f"Missing switcher in {html_file}")
                self.assertEqual(["?lang=enUS", "?lang=deDE", "?lang=koKR"], [opt["href"] for opt in parsed.locale_options])
                self.assertTrue(any("assets/i18n.js" in src for src in parsed.script_srcs), f"Missing i18n.js in {html_file}")

            # Verify affix functions page retains switcher even when comparison_bar block is cleared.
            affix_page = multi_out / "references" / "affixes" / "index.html"
            self.assertTrue(affix_page.is_file())
            affix_parsed = _LinkAndI18nParser()
            affix_parsed.feed(affix_page.read_text(encoding="utf-8"))
            self.assertEqual(3, len(affix_parsed.locale_options))
            self.assertEqual([], affix_parsed.comparison_links)

            # Verify static locale packs hold real localized UI + item translations and matching pack version.
            manifest = json.loads((multi_out / "assets" / "locales" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(["enUS", "deDE", "koKR"], [loc["code"] for loc in manifest["locales"]])
            self.assertTrue(manifest.get("version"))
            for html_file in html_files:
                parsed = _LinkAndI18nParser()
                parsed.feed(html_file.read_text(encoding="utf-8"))
                self.assertEqual(manifest["version"], parsed.body_attrs.get("data-locale-v"), f"Missing data-locale-v in {html_file}")
                if "classes" in html_file.relative_to(multi_out).parts and html_file.parent.name != "classes":
                    i18n_idx = next(i for i, src in enumerate(parsed.script_srcs) if "assets/i18n.js" in src)
                    skills_idx = next(i for i, src in enumerate(parsed.script_srcs) if "assets/skills.js" in src)
                    self.assertLess(i18n_idx, skills_idx, f"Expected i18n.js before skills.js in {html_file}")
            de_pack = json.loads((multi_out / "assets" / "locales" / "deDE.json").read_text(encoding="utf-8"))
            ko_pack = json.loads((multi_out / "assets" / "locales" / "koKR.json").read_text(encoding="utf-8"))
            self.assertEqual(WikiTranslator("deDE").t("status.modified"), de_pack["ui"]["status.modified"])
            self.assertEqual(WikiTranslator("koKR").t("status.modified"), ko_pack["ui"]["status.modified"])
            self.assertIn("Runenworte", set(de_pack["s"].values()))
            self.assertIn("사냥터", set(ko_pack["s"].values()))
            de_items_pack = json.loads((multi_out / "assets" / "locales" / "items" / "deDE.json").read_text(encoding="utf-8"))
            ko_items_pack = json.loads((multi_out / "assets" / "locales" / "items" / "koKR.json").read_text(encoding="utf-8"))
            self.assertEqual("Test Unique", de_items_pack["Test Unique"])
            self.assertEqual("테스트 고유", ko_items_pack["Test Unique"])


class TestJsUiKeysRegistered(unittest.TestCase):
    """Keys the browser JS looks up must be shipped in the runtime UI pack (JS_UI_KEYS)."""

    # tUi("ns.key", ...) calls (any quote style) and label arrays such as
    # ["ns.key", "English fallback"] or ["id", "ns.key", "English fallback"].
    _KEY = r"([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)"
    _CALL_RE = re.compile(r"tUi\(\s*[\"'`]" + _KEY + r"[\"'`]")
    _PAIR_RE = re.compile(r"[\[,]\s*[\"']" + _KEY + r"[\"']\s*,\s*[\"']")

    def test_every_js_ui_key_is_registered_and_translated(self):
        from d2lib.wiki.i18n import JS_UI_KEYS

        assets = Path(__file__).resolve().parents[1] / "scripts" / "d2lib" / "wiki_assets"
        used: Dict[str, str] = {}
        for path in sorted(assets.glob("*.js")):
            text = path.read_text(encoding="utf-8")
            for key in self._CALL_RE.findall(text) + self._PAIR_RE.findall(text):
                used.setdefault(key, path.name)
        en = json.loads(Path(DEFAULT_LOCALES_DIR, "enUS.json").read_text(encoding="utf-8"))
        unregistered = sorted(f"{key} ({src})" for key, src in used.items() if key not in set(JS_UI_KEYS))
        untranslated = sorted(f"{key} ({src})" for key, src in used.items() if key not in en)
        # Unregistered keys silently fall back to English in every locale.
        self.assertEqual([], unregistered)
        self.assertEqual([], untranslated)


if __name__ == "__main__":
    unittest.main()

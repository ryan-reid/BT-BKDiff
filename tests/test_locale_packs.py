import json
import os
import sys
import unittest
from jinja2 import DictLoader
from markupsafe import Markup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts"))

from cli import generate_wiki
from d2lib.wiki.i18n import ALL_D2R_LOCALES
from d2lib.wiki.locale_packs import LocalePackBuilder, parse_html, serialize_doc
from d2lib.wiki.locale_slots import LocaleSlotEnvironment, LocaleSlots


class TestLocalePacks(unittest.TestCase):
    def test_direct_slots_keep_source_identity_and_fallback_for_equal_english_text(self):
        primary = LocaleSlots(primary=True)
        first = primary("Damage", "property-one")
        second = primary("Damage", "property-two")
        tooltip = primary('Roll "value"', "tooltip")
        highlight = primary(Markup("<strong>Damage:</strong> 5"), "roll", kind="html")
        markup = f'<p title="{tooltip}"><span>{first}</span> {second}<small>{highlight}</small></p>'
        localized = LocaleSlots(primary=False)
        localized("Damage", "property-one")
        localized("Schaden", "property-two")
        localized('Wert "würfeln"', "tooltip")
        localized(Markup("<strong>Schaden:</strong> <mark>5</mark>"), "roll", kind="html")

        builder = LocalePackBuilder("enUS", ["enUS", "deDE"])
        builder.set_primary_slots("page", markup, primary.values)
        builder.align_locale_slots("page", "deDE", localized.values)
        packed = builder.finalize()
        doc = parse_html(packed["pages"]["page"])
        main = doc.children[0]
        unchanged, translated, roll = [child for child in main.children if hasattr(child, "tag")]
        strings = json.loads(packed["locale_packs"]["deDE.json"])["s"]
        self.assertEqual("Damage", unchanged.children[0].text)
        self.assertNotIn("data-t", unchanged.attr_dict())
        self.assertEqual(" Schaden", strings[translated.attr_dict()["data-t"]])
        self.assertEqual('Wert "würfeln"', strings[main.attr_dict()["data-ta"].split(":")[1]])
        self.assertEqual("<strong>Schaden:</strong> <mark>5</mark>", strings[roll.attr_dict()["data-th"]])

    def test_secondary_template_collects_values_without_rendering_markup(self):
        env = LocaleSlotEnvironment(loader=DictLoader({
            "base": '<main>{{ only_for_html() }}{% block content %}{% endblock %}</main>',
            "page": '{% extends "base" %}{% block content %}'
                    '{% for row in rows %}<p>{{ locale_slot(row.name, row.code) }}</p>{% endfor %}'
                    '{% endblock %}',
        }))
        slots = LocaleSlots(primary=False)
        markup = env.get_template("page").render(rows=[{"name": "Example", "code": "abc"}], locale_slot=slots)
        self.assertEqual("", markup)
        self.assertEqual({("text", "abc"): "Example"}, slots.values)

    def test_reuses_balanced_markup_and_parses_changed_or_unbalanced_markup(self):
        reusable = '<div class="invariant"><span title="fixed">The same source markup for every locale</span></div>'
        changed = '<div class="localized"><span>New locale content</span></div>'
        # This block is longer than the reuse threshold but has an unmatched
        # closing tag that could affect a different parent.
        unbalanced = f'<section><div>{"x" * 100}</section>'
        primary = parse_html(reusable + unbalanced + reusable, capture_fragments=True)
        localized = parse_html(reusable + changed + reusable, reuse_fragments=primary.fragments)

        self.assertIs(primary.children[0], localized.children[0])
        self.assertIs(localized.children[0], localized.children[2])
        self.assertIsNone(primary.children[1].source_markup)
        self.assertEqual(serialize_doc(parse_html(reusable + changed + reusable)), serialize_doc(localized))

    def test_repeated_start_tags_keep_attributes_entities_and_raw_markup(self):
        inline = '<span title="A &amp; B">Text &amp; value</span><br data-note="a>b"/>'
        source = f'{inline}<svg><g><path d="M0 0"/></g></svg>{inline}<script>if (a < b) f()</script>{inline}'
        expected = inline.replace('a>b"/>', 'a&gt;b">')
        self.assertEqual(
            f'{expected}<svg><g><path d="M0 0"/></g></svg>{expected}<script>if (a < b) f()</script>{expected}',
            serialize_doc(parse_html(source)),
        )

    def test_parse_locales_expands_all_d2r_locales(self):
        expanded = generate_wiki.parse_locales("enUS", "all")
        self.assertEqual(list(ALL_D2R_LOCALES), expanded)
        self.assertEqual(13, len(expanded))
        self.assertEqual("enUS", expanded[0])

    def test_dom_alignment_stamps_attributes_inline_promotion_and_deduplicates(self):
        en_html = (
            '<!doctype html><html lang="en"><head><title>Items | BKDiablo Wiki</title></head>'
            '<body data-locale="enUS">'
            '<nav aria-label="Primary"><a href="items/" title="Browse Items">Items</a><span> / </span><a href="sets/" title="Browse Items">Sets</a></nav>'
            '<p class="badge">Common Label</p>'
            '<div class="sp-cell">Defense <span>+10</span></div>'
            '<p class="mixed">Note: <strong>Important</strong> item</p>'
            '<p class="same">SharedToken</p>'
            '<p class="dupe1">Repeated String</p>'
            '<p class="dupe2">Repeated String</p>'
            '<button data-revisions-path="data/item-revisions/enus/deadbeef1234.json" title="History">History</button>'
            '</body></html>'
        )
        de_html = (
            '<!doctype html><html lang="de"><head><title>Gegenstände | BKDiablo Wiki</title></head>'
            '<body data-locale="deDE">'
            '<nav aria-label="Primär"><a href="items/" title="Gegenstände durchsuchen">Gegenstände</a><span> / </span><a href="sets/" title="Gegenstände durchsuchen">Sets</a></nav>'
            '<p class="badge">Häufige Bezeichnung</p>'
            '<div class="sp-cell">Verteidigung <span>+10</span></div>'
            '<p class="mixed">Hinweis: <strong>Wichtiger</strong> Gegenstand</p>'
            '<p class="same">SharedToken</p>'
            '<p class="dupe1">Wiederholte Zeichenkette</p>'
            '<p class="dupe2">Wiederholte Zeichenkette</p>'
            '<button data-revisions-path="data/item-revisions/dede/deadbeef1234.json" title="Verlauf">Verlauf</button>'
            '</body></html>'
        )
        ko_html = (
            '<!doctype html><html lang="ko"><head><title>아이템 | BKDiablo Wiki</title></head>'
            '<body data-locale="koKR">'
            '<nav aria-label="기본"><a href="items/" title="아이템 찾아보기">아이템</a><span> / </span><a href="sets/" title="아이템 찾아보기">세트</a></nav>'
            '<p class="badge">공통 라벨</p>'
            '<div class="sp-cell">방어력 <mark>+10</mark></div>'
            '<p class="mixed">참고: <mark>중요한</mark> <strong>아이템</strong></p>'
            '<p class="same">SharedToken</p>'
            '<p class="dupe1">반복 문자열</p>'
            '<p class="dupe2">반복 문자열</p>'
            '<button data-revisions-path="data/item-revisions/kokr/deadbeef1234.json" title="기록">기록</button>'
            '</body></html>'
        )

        builder = LocalePackBuilder("enUS", ["enUS", "deDE", "koKR"])
        builder.register_ui_catalog("enUS", {"nav.items": "Items"})
        builder.register_ui_catalog("deDE", {"nav.items": "Gegenstände"})
        builder.register_ui_catalog("koKR", {"nav.items": "아이템"})
        builder.set_primary_html("retail:items/index.html", en_html)
        builder.align_locale_html("retail:items/index.html", "deDE", de_html)
        builder.align_locale_html("retail:items/index.html", "koKR", ko_html)

        result = builder.finalize()
        stamped = result["pages"]["retail:items/index.html"]
        en_pack = json.loads(result["locale_packs"]["enUS.json"])
        de_pack = json.loads(result["locale_packs"]["deDE.json"])
        ko_pack = json.loads(result["locale_packs"]["koKR.json"])
        manifest = json.loads(result["locale_packs"]["manifest.json"])

        self.assertEqual("enUS", manifest["default"])
        self.assertEqual(result["pack_version"], manifest["version"])
        self.assertRegex(result["pack_version"], r"^[0-9a-f]{12}$")
        self.assertEqual(["enUS", "deDE", "koKR"], [loc["code"] for loc in manifest["locales"]])
        self.assertIn(f'data-locale-v="{result["pack_version"]}"', stamped)

        # Unchanged element ("SharedToken") gets no data-t stamp
        self.assertIn('<p class="same">SharedToken</p>', stamped)

        # Revision paths normalize to shared assets/item-revisions/<hash>.json
        self.assertIn('data-revisions-path="assets/item-revisions/deadbeef1234.json"', stamped)
        self.assertNotIn("data/item-revisions/enus/", stamped)

        # Deduplication: .dupe1 and .dupe2 share the exact same data-t ID
        doc = parse_html(stamped)
        dupes = [el for el in doc.by_id.values() if "dupe1" in el.classes() or "dupe2" in el.classes()]
        self.assertEqual(2, len(dupes))
        tid_dupe1 = dupes[0].attr_dict()["data-t"]
        tid_dupe2 = dupes[1].attr_dict()["data-t"]
        self.assertEqual(tid_dupe1, tid_dupe2)
        self.assertEqual("Repeated String", en_pack["s"][tid_dupe1])
        self.assertEqual("Wiederholte Zeichenkette", de_pack["s"][tid_dupe1])
        self.assertEqual("반복 문자열", ko_pack["s"][tid_dupe1])

        # Inline <mark> mismatch on <p class="mixed"> auto-promoted to data-th and preserved deDE
        mixed = next(el for el in doc.by_id.values() if "mixed" in el.classes())
        mixed_th = mixed.attr_dict()["data-th"]
        self.assertIn("Hinweis: <strong>Wichtiger</strong> Gegenstand", de_pack["s"][mixed_th])
        self.assertIn("<mark>중요한</mark>", ko_pack["s"][mixed_th])

        # Sparse pack: deDE keeps primary fallback when a string matches enUS; enUS has all strings
        self.assertEqual(result["string_count"], len(en_pack["s"]))

        # Atomic .sp-cell carries data-th directly
        sp_cell = next(el for el in doc.by_id.values() if "sp-cell" in el.classes())
        self.assertIn("data-th", sp_cell.attr_dict())
        self.assertEqual("방어력 <mark>+10</mark>", ko_pack["s"][sp_cell.attr_dict()["data-th"]])

        # Attributes stamped with data-ta
        nav = next(el for el in doc.by_id.values() if el.tag == "nav")
        self.assertTrue(nav.attr_dict()["data-ta"].startswith("aria-label:"))
        nav_tid = nav.attr_dict()["data-ta"].split(":", 1)[1]
        self.assertEqual("기본", ko_pack["s"][nav_tid])

    def test_structural_block_mismatch_raises_value_error(self):
        builder = LocalePackBuilder("enUS", ["enUS", "koKR"])
        builder.set_primary_html("retail:test.html", "<div><p>Hello</p></div>")
        with self.assertRaises(ValueError):
            builder.align_locale_html("retail:test.html", "koKR", "<div><ul><li>Hello</li></ul></div>")

    def test_areas_and_revisions_tid_stamping(self):
        builder = LocalePackBuilder("enUS", ["enUS", "koKR"])
        en_areas = [{
            "level_id": 108,
            "display_name": "Chaos Sanctuary",
            "act": "Act IV",
            "immunity_labels": {"fire": "FI"},
            "immunity_descriptions": {"fire": "Fire Immune"},
            "monster_pool": [{"id": "oblivionknight", "name": "Oblivion Knight", "immunities": ["cold"]}],
        }]
        ko_areas = [{
            "level_id": 108,
            "display_name": "혼돈의 성역",
            "act": "4막",
            "immunity_labels": {"fire": "화염"},
            "immunity_descriptions": {"fire": "화염 면역"},
            "monster_pool": [{"id": "oblivionknight", "name": "망각의 기사", "immunities": ["cold"]}],
        }]
        en_rev = json.dumps({
            "title": "Harlequin Crest",
            "family": "unique",
            "old_label": "Retail",
            "revisions": [{"html": '<div class="sp-cell">+2 To All Skills</div>'}],
        })
        ko_rev = json.dumps({
            "title": "할리퀸 관모",
            "family": "unique",
            "old_label": "Retail",
            "revisions": [{"html": '<div class="sp-cell">모든 기술 +2</div>'}],
        })

        builder.set_primary_areas("retail", en_areas)
        builder.align_locale_areas("retail", "koKR", ko_areas)
        builder.set_primary_revisions({"deadbeef.json": en_rev})
        builder.align_locale_revisions("koKR", {"deadbeef.json": ko_rev})

        final = builder.finalize()
        ko_s = json.loads(final["locale_packs"]["koKR.json"])["s"]
        stamped_areas = json.loads(final["areas"]["retail"])
        area = stamped_areas[0]
        self.assertEqual("혼돈의 성역", ko_s[str(area["display_name_tid"])])
        self.assertEqual("4막", ko_s[str(area["act_tid"])])
        self.assertEqual("화염", ko_s[str(area["immunity_labels_tid"]["fire"])])
        self.assertEqual("화염 면역", ko_s[str(area["immunity_descriptions_tid"]["fire"])])
        self.assertEqual("망각의 기사", ko_s[str(area["monster_pool"][0]["name_tid"])])

        stamped_rev = json.loads(final["revisions"]["deadbeef.json"])
        self.assertEqual("할리퀸 관모", ko_s[str(stamped_rev["title_tid"])])
        rev_doc = parse_html(stamped_rev["revisions"][0]["html"])
        rev_cell = next(el for el in rev_doc.by_id.values() if "sp-cell" in el.classes())
        self.assertEqual("모든 기술 +2", ko_s[rev_cell.attr_dict()["data-th"]])
        self.assertEqual(stamped_rev["revisions"][0]["html"], serialize_doc(rev_doc))


if __name__ == "__main__":
    unittest.main()

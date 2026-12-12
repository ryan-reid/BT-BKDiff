import json
import os
import sys
import unittest
from jinja2 import DictLoader
from markupsafe import Markup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts"))

from cli import generate_wiki
from markupsafe import Markup

from d2lib.wiki.i18n import ALL_D2R_LOCALES
from d2lib.wiki.locale_packs import LocalePackBuilder, parse_html, serialize_doc
from d2lib.wiki.locale_slots import LocaleSlots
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

    def test_slot_alignment_stamps_attributes_and_deduplicates(self):
        def render(loc: str, *, primary: bool):
            slots = LocaleSlots(primary=primary)
            titles = {
                "enUS": ("Browse Items", "Items", "Sets", "Repeated String", "Defense <span>+10</span>", "Primary", "History"),
                "deDE": ("Gegenstände durchsuchen", "Gegenstände", "Sets", "Wiederholte Zeichenkette", "Verteidigung <span>+10</span>", "Primär", "Verlauf"),
                "koKR": ("아이템 찾아보기", "아이템", "세트", "반복 문자열", "방어력 <mark>+10</mark>", "기본", "기록"),
            }[loc]
            nav_aria = slots(titles[5], "nav", "aria-label")
            item_title = slots(titles[0], "items", "title")
            set_title = slots(titles[0], "sets", "title")
            item_text = slots(titles[1], "items", "text")
            set_text = slots(titles[2], "sets", "text")
            cell_html = slots(Markup(titles[4]), "cell", 0, kind="html")
            same_text = slots("SharedToken", "same")
            d1_text = slots(titles[3], "dupe1")
            d2_text = slots(titles[3], "dupe2")
            btn_title = slots(titles[6], "btn", "title")
            btn_text = slots(titles[6], "btn", "text")
            rev_slug = {"enUS": "enus", "deDE": "dede", "koKR": "kokr"}[loc]
            html_str = ""
            if primary:
                html_str = (
                    f'<!doctype html><html lang="en"><head><title>Items</title></head>'
                    f'<body data-locale="enUS">'
                    f'<nav aria-label="{nav_aria}"><a href="items/" title="{item_title}">{item_text}</a><a href="sets/" title="{set_title}">{set_text}</a></nav>'
                    f'<div class="sp-cell">{cell_html}</div>'
                    f'<p class="same">{same_text}</p>'
                    f'<p class="dupe1">{d1_text}</p>'
                    f'<p class="dupe2">{d2_text}</p>'
                    f'<button data-revisions-path="data/item-revisions/{rev_slug}/deadbeef1234.json" title="{btn_title}">{btn_text}</button>'
                    f'</body></html>'
                )
            return html_str, slots.values

        builder = LocalePackBuilder("enUS", ["enUS", "deDE", "koKR"])
        builder.register_ui_catalog("enUS", {"nav.items": "Items"})
        builder.register_ui_catalog("deDE", {"nav.items": "Gegenstände"})
        builder.register_ui_catalog("koKR", {"nav.items": "아이템"})
        en_html, en_slots = render("enUS", primary=True)
        _, de_slots = render("deDE", primary=False)
        _, ko_slots = render("koKR", primary=False)
        builder.set_primary_slots("retail:items/index.html", en_html, en_slots)
        builder.align_locale_slots("retail:items/index.html", "deDE", de_slots)
        builder.align_locale_slots("retail:items/index.html", "koKR", ko_slots)

        result = builder.finalize()
        stamped = result["pages"]["retail:items/index.html"]
        en_pack = json.loads(result["locale_packs"]["enUS.json"])
        de_pack = json.loads(result["locale_packs"]["deDE.json"])
        ko_pack = json.loads(result["locale_packs"]["koKR.json"])
        manifest = json.loads(result["locale_packs"]["manifest.json"])

        self.assertEqual("enUS", manifest["default"])
        self.assertEqual(result["pack_version"], manifest["version"])
        self.assertIn(f'data-locale-v="{result["pack_version"]}"', stamped)
        self.assertIn('<p class="same">SharedToken</p>', stamped)
        self.assertIn('data-revisions-path="assets/item-revisions/deadbeef1234.json"', stamped)
        self.assertNotIn("data/item-revisions/enus/", stamped)

        doc = parse_html(stamped)
        dupes = [el for el in doc.by_id.values() if "dupe1" in el.classes() or "dupe2" in el.classes()]
        self.assertEqual(2, len(dupes))
        self.assertEqual(dupes[0].attr_dict()["data-t"], dupes[1].attr_dict()["data-t"])
        tid = dupes[0].attr_dict()["data-t"]
        self.assertEqual("Repeated String", en_pack["s"][tid])
        self.assertEqual("Wiederholte Zeichenkette", de_pack["s"][tid])
        self.assertEqual("반복 문자열", ko_pack["s"][tid])

        sp_cell = next(el for el in doc.by_id.values() if "sp-cell" in el.classes())
        self.assertEqual("방어력 <mark>+10</mark>", ko_pack["s"][sp_cell.attr_dict()["data-th"]])

        nav = next(el for el in doc.by_id.values() if el.tag == "nav")
        nav_tid = nav.attr_dict()["data-ta"].split(":", 1)[1]
        self.assertEqual("기본", ko_pack["s"][nav_tid])

    def test_missing_revision_slots_raises_value_error(self):
        builder = LocalePackBuilder("enUS", ["enUS", "koKR"])
        bad_rev = json.dumps({"title": "X", "revisions": [{"html": "<div>Hello</div>"}]})
        with self.assertRaises(ValueError):
            builder.set_primary_revisions({"bad.json": bad_rev})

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
        en_rev_slots = LocaleSlots(primary=True)
        en_cell_marker = en_rev_slots(Markup("+2 To All Skills"), "cell", 0, kind="html")
        ko_rev_slots = LocaleSlots(primary=False)
        ko_rev_slots(Markup("모든 기술 +2"), "cell", 0, kind="html")

        en_rev = json.dumps({
            "title": "Harlequin Crest",
            "family": "unique",
            "old_label": "Retail",
            "revisions": [{
                "html": f'<div class="sp-cell">{en_cell_marker}</div>',
                "slots": [[list(k), v] for k, v in en_rev_slots.values.items()],
            }],
        })
        ko_rev = json.dumps({
            "title": "할리퀸 관모",
            "family": "unique",
            "old_label": "Retail",
            "revisions": [{
                "slots": [[list(k), v] for k, v in ko_rev_slots.values.items()],
            }],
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

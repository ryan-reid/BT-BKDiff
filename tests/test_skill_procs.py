import os
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from d2lib.repository import D2Repository
from d2lib.services.skill_comparison import SkillComparisonService
from d2lib.domain.skill_procs import classify_skill_procs
from d2lib.services.skills import SkillAnalyzerService
from d2lib.wiki.comparison import skill_card_context, skill_classic_context
from d2lib.wiki.generator import WikiContentBuilder
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.renderers import WikiRenderer


class _StubRepo:
    def __init__(self, tables, strings=None):
        self.tables = tables
        self.strings = strings or {}

    def get_excel_table(self, name):
        return self.tables.get(name, [])

    def get_string(self, key):
        return self.strings.get(str(key).lower(), str(key))


class TestSkillProcClassifierSynthetic(unittest.TestCase):
    def _classify(self, skill_row, skills=None, missiles=None):
        skills_list = skills or [skill_row]
        missiles_list = missiles or []
        skills_map = {str(r["skill"]).lower(): r for r in skills_list if r.get("skill")}
        missiles_map = {str(r["Missile"]).lower(): r for r in missiles_list if r.get("Missile")}
        return classify_skill_procs(skill_row, skills_map, missiles_map)

    def test_standard_melee_and_leap_attack_trigger_all_three(self):
        for name, do in [("Fury", "13"), ("Zeal", "13"), ("Smite", "150"), ("Leap Attack", "78"), ("Bash", "2"), ("Jab", "7"), ("Dragon Talon", "42")]:
            res = self._classify({"skill": name, "srvdofunc": do})
            self.assertTrue(res["melee_splash"]["triggers"], name)
            self.assertTrue(res["on_striking"]["triggers"], name)
            self.assertTrue(res["on_attack"]["triggers"], name)
            self.assertEqual("Yes", res["melee_splash"]["text"], name)

    def test_initial_melee_only_skills_mark_initial_hit(self):
        for name, do in [("Charged Strike", "11"), ("Lightning Strike", "14"), ("Dragon Tail", "50"), ("Rabies", "121")]:
            res = self._classify({"skill": name, "srvdofunc": do})
            self.assertTrue(res["melee_splash"]["triggers"], name)
            self.assertTrue(res["on_striking"]["triggers"], name)
            self.assertTrue(res["on_attack"]["triggers"], name)
            self.assertEqual("Yes (initial melee hit)", res["melee_splash"]["text"], name)
            self.assertEqual("Yes (initial melee hit)", res["on_striking"]["text"], name)
            self.assertEqual("Yes", res["on_attack"]["text"], name)

    def test_whirlwind_blocks_all_three_due_to_uninterruptable(self):
        res = self._classify({"skill": "Whirlwind", "srvdofunc": "76", "SrcDam": "128"})
        self.assertFalse(res["melee_splash"]["triggers"])
        self.assertFalse(res["on_striking"]["triggers"])
        self.assertFalse(res["on_attack"]["triggers"])
        self.assertEqual("No (uninterruptable)", res["melee_splash"]["text"])
        self.assertEqual("No (uninterruptable)", res["on_striking"]["text"])
        self.assertEqual("No (uninterruptable)", res["on_attack"]["text"])

    def test_blade_shield_triggers_on_attack_only(self):
        res = self._classify({"skill": "Blade Shield", "srvdofunc": "54", "SrcDam": "96", "ResultFlags": "32"})
        self.assertFalse(res["melee_splash"]["triggers"])
        self.assertFalse(res["on_striking"]["triggers"])
        self.assertTrue(res["on_attack"]["triggers"])
        self.assertEqual("No (ResultFlags=32)", res["melee_splash"]["text"])
        self.assertEqual("No (ResultFlags=32)", res["on_striking"]["text"])
        self.assertEqual("Yes", res["on_attack"]["text"])

    def test_blade_sentinel_and_blade_fury_and_double_throw(self):
        sentinel = self._classify({"skill": "Blade Sentinel", "srvdofunc": "44", "SrcDam": "96"})
        self.assertEqual((False, False, False), (sentinel["melee_splash"]["triggers"], sentinel["on_striking"]["triggers"], sentinel["on_attack"]["triggers"]))

        fury_row = {"skill": "Blade Fury", "srvdofunc": "48", "SrcDam": "96", "srvmissile": "bladefragment1"}
        fury = self._classify(fury_row, missiles=[{"Missile": "bladefragment1", "Skill": "Blade Fury"}])
        self.assertEqual((False, True, False), (fury["melee_splash"]["triggers"], fury["on_striking"]["triggers"], fury["on_attack"]["triggers"]))
        self.assertEqual("Yes (blade missile)", fury["on_striking"]["text"])

        dt = self._classify({"skill": "Double Throw", "srvdofunc": "74", "SrcDam": "128"})
        self.assertEqual((False, True, False), (dt["melee_splash"]["triggers"], dt["on_striking"]["triggers"], dt["on_attack"]["triggers"]))

    def test_warlock_rotw_skills_classified(self):
        cleave = self._classify({"skill": "Cleave", "srvdofunc": "164", "SrcDam": "128"})
        for k in ("melee_splash", "on_striking", "on_attack", "on_kill"):
            self.assertTrue(cleave[k]["triggers"], k)
            self.assertEqual("Yes", cleave[k]["text"], k)

        mirrored = self._classify({"skill": "Mirrored Blades", "srvdofunc": "166", "range": "both", "SrcDam": "128"})
        self.assertEqual((True, True, True, True), (
            mirrored["melee_splash"]["triggers"],
            mirrored["on_striking"]["triggers"],
            mirrored["on_attack"]["triggers"],
            mirrored["on_kill"]["triggers"],
        ))
        self.assertEqual("Yes (melee weapon)", mirrored["melee_splash"]["text"])
        self.assertEqual("Yes (melee or ranged)", mirrored["on_striking"]["text"])
        self.assertEqual("Yes (melee weapon)", mirrored["on_attack"]["text"])

        echo = self._classify(
            {"skill": "Echoing Strike", "srvdofunc": "166", "srvmissilea": "echoingstrike", "SrcDam": "116"},
            missiles=[{"Missile": "echoingstrike", "Skill": "Echoing Strike", "MissileSkill": "1", "pSrvHitFunc": "34", "pSrvDmgFunc": "16", "HitFlags": "128", "ResultFlags": "4"}],
        )
        self.assertEqual((False, False, False, True), (
            echo["melee_splash"]["triggers"],
            echo["on_striking"]["triggers"],
            echo["on_attack"]["triggers"],
            echo["on_kill"]["triggers"],
        ))
        self.assertEqual("No (HitFlags=128)", echo["on_striking"]["text"])

        warp = self._classify(
            {"skill": "Blade Warp", "srvdofunc": "166", "srvmissilea": "bladewarp", "warp": "1", "EMin": "8", "EMax": "10"},
            missiles=[{"Missile": "bladewarp", "Skill": "Blade Warp", "pSrvHitFunc": "42", "HitFlags": "32", "ResultFlags": "5"}],
        )
        self.assertEqual((False, True, False, True), (
            warp["melee_splash"]["triggers"],
            warp["on_striking"]["triggers"],
            warp["on_attack"]["triggers"],
            warp["on_kill"]["triggers"],
        ))
        self.assertEqual("Yes (warp explosion)", warp["on_striking"]["text"])

        bane = self._classify({"skill": "Hex Bane", "srvdofunc": "23", "passiveitype": "weap", "EMin": "9", "EMax": "16"})
        self.assertFalse(bane["on_kill"]["triggers"])
        self.assertEqual("No (weapon buff)", bane["on_kill"]["text"])

        blocked_missile = self._classify(
            {"skill": "Blocked Bolt", "srvdofunc": "8", "srvmissile": "bbolt", "SrcDam": "128"},
            missiles=[{"Missile": "bbolt", "Skill": "Blocked Bolt", "pSrvHitFunc": "1", "HitFlags": "128"}],
        )
        self.assertFalse(blocked_missile["on_striking"]["triggers"])
        self.assertEqual("No (HitFlags=128)", blocked_missile["on_striking"]["text"])

        plain_collide = self._classify(
            {"skill": "Plain Nova", "srvdofunc": "22", "srvmissilea": "plainnova", "SrcDam": "128"},
            missiles=[{"Missile": "plainnova", "Skill": "Plain Nova", "pSrvDoFunc": "1", "SrcDamage": "1", "HitFlags": "128"}],
        )
        self.assertTrue(plain_collide["on_striking"]["triggers"])
        self.assertEqual("Yes (nova missiles)", plain_collide["on_striking"]["text"])

    def test_spells_passives_buffs_never_trigger(self):
        for row, missiles in [
            ({"skill": "Fire Ball", "srvdofunc": "8", "srvmissile": "fireball", "calc3": "0"}, [{"Missile": "fireball", "Skill": "Fire Ball"}]),
            ({"skill": "Nova", "srvdofunc": "22", "srvmissile": "nova"}, [{"Missile": "nova", "Skill": "Nova"}]),
            ({"skill": "Shock Wave", "srvdofunc": "8", "srvmissile": "shockwave", "calc3": "0"}, [{"Missile": "shockwave", "Skill": "Shock Wave"}]),
            ({"skill": "Werebear", "srvdofunc": "116", "SrcDam": "128"}, []),
            ({"skill": "Critical Strike", "srvdofunc": ""}, []),
            ({"skill": "Holy Bolt", "srvdofunc": "8", "srvmissile": "holybolt"}, [{"Missile": "holybolt", "Skill": "Holy Bolt"}]),
        ]:
            res = self._classify(row, missiles=missiles)
            self.assertEqual((False, False, False), (res["melee_splash"]["triggers"], res["on_striking"]["triggers"], res["on_attack"]["triggers"]), row["skill"])


class TestSkillProcLiveDataComparisonAndRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bk_dir = ROOT_DIR / "mods" / "BKDiablo" / "bkdiablo.mpq"
        retail_dir = ROOT_DIR / "data" / "retail"
        if not (bk_dir.exists() and retail_dir.exists()):
            raise unittest.SkipTest("Live BKDiablo / Retail data directories not present")
        cls.service = SkillComparisonService(D2Repository(str(bk_dir)), D2Repository(str(retail_dir)))

    def test_live_retail_vs_bk_proc_comparisons(self):
        def by_key(skill_name):
            card = self.service.compare(skill_name.lower())
            return card, {r["key"]: r for r in card["proc_rows"]}

        _, ww = by_key("Whirlwind")
        for k in ("melee_splash", "on_striking", "on_attack"):
            self.assertEqual(("No (uninterruptable)", "No (uninterruptable)"), (ww[k]["old"], ww[k]["new"]))

        _, bs = by_key("Blade Shield")
        self.assertEqual("No (ResultFlags=32)", bs["melee_splash"]["new"])
        self.assertEqual("No (ResultFlags=32)", bs["on_striking"]["new"])
        self.assertEqual("Yes", bs["on_attack"]["new"])

        ms_card, ms = by_key("Multiple Shot")
        self.assertEqual(("Yes (center 2 arrows only)", "Yes (all arrows)"), (ms["on_striking"]["old"], ms["on_striking"]["new"]))
        self.assertEqual("changed", ms["on_striking"]["status"])
        self.assertEqual("1", ms_card["proc_flags"]["on_striking"])

        for skill_name in ("Exploding Arrow", "Freezing Arrow"):
            _, rows = by_key(skill_name)
            self.assertEqual(("Yes (arrow hit)", "Yes (all arrows)"), (rows["on_striking"]["old"], rows["on_striking"]["new"]), skill_name)

        _, fc = by_key("Fire Claws")
        self.assertEqual(("Yes", "No"), (fc["melee_splash"]["old"], fc["melee_splash"]["new"]))
        self.assertEqual(("Yes", "Yes (nova missiles)"), (fc["on_striking"]["old"], fc["on_striking"]["new"]))
        self.assertEqual(("Yes", "No"), (fc["on_attack"]["old"], fc["on_attack"]["new"]))

        ps_card, ps = by_key("Power Strike")
        self.assertEqual(("Yes", "No"), (ps["melee_splash"]["old"], ps["melee_splash"]["new"]))
        self.assertEqual(("Yes", "No (SrcDamage=-1)"), (ps["on_striking"]["old"], ps["on_striking"]["new"]))
        self.assertEqual(("Yes", "No"), (ps["on_attack"]["old"], ps["on_attack"]["new"]))
        self.assertEqual("0", ps_card["proc_flags"]["on_striking"])

        cleave_card, cleave = by_key("Cleave")
        self.assertEqual("Yes", cleave["melee_splash"]["new"])
        self.assertEqual("Yes", cleave["on_striking"]["new"])
        self.assertEqual("Yes", cleave["on_attack"]["new"])
        self.assertEqual("Yes", cleave["on_kill"]["new"])
        self.assertEqual("1", cleave_card["proc_flags"]["melee_splash"])

        echo_card, echo = by_key("Echoing Strike")
        self.assertEqual("No", echo["melee_splash"]["new"])
        self.assertEqual("No (HitFlags=128)", echo["on_striking"]["new"])
        self.assertEqual("No", echo["on_attack"]["new"])
        self.assertEqual("Yes", echo["on_kill"]["new"])
        self.assertEqual("0", echo_card["proc_flags"]["on_striking"])

        mirror_card, mirror = by_key("Mirrored Blades")
        self.assertEqual("Yes (melee weapon)", mirror["melee_splash"]["new"])
        self.assertEqual("Yes (melee or ranged)", mirror["on_striking"]["new"])
        self.assertEqual("Yes (melee weapon)", mirror["on_attack"]["new"])
        self.assertEqual("Yes", mirror["on_kill"]["new"])
        self.assertEqual("1", mirror_card["proc_flags"]["melee_splash"])

        warp_card, warp = by_key("Blade Warp")
        self.assertEqual("No", warp["melee_splash"]["new"])
        self.assertEqual("Yes (warp explosion)", warp["on_striking"]["new"])
        self.assertEqual("No", warp["on_attack"]["new"])
        self.assertEqual("Yes", warp["on_kill"]["new"])
        self.assertEqual("1", warp_card["proc_flags"]["on_striking"])

        bane_card, bane = by_key("Hex Bane")
        self.assertEqual("No (weapon buff)", bane["on_kill"]["new"])
        self.assertEqual("0", bane_card["proc_flags"]["on_kill"])

    def test_class_template_renders_proc_section_attributes_and_filters(self):
        ww = self.service.compare("whirlwind")
        frenzy = self.service.compare("frenzy")
        translator = WikiTranslator("enUS")
        rendered = WikiRenderer().render(
            "class.html",
            page={"class_name": "Barbarian", "skills": [ww, frenzy]},
            item_entries={"skill": [skill_card_context(ww, t=translator.t), skill_card_context(frenzy, t=translator.t)]},
            item_section_titles={"skill": "Skills"},
            old_label="Retail",
            new_label="BKDiablo",
            site_root="../../",
        )
        self.assertIn(">Proc &amp; hit triggers</div>", rendered)
        self.assertIn('id="skill-proc-splash"', rendered)
        self.assertIn('id="skill-proc-striking"', rendered)
        self.assertIn('id="skill-proc-attack"', rendered)
        self.assertIn('id="whirlwind" data-skill-card data-proc-splash="0" data-proc-striking="0" data-proc-attack="0"', rendered)
        self.assertIn('id="frenzy" data-skill-card data-proc-splash="1" data-proc-striking="1" data-proc-attack="1"', rendered)

    def test_classic_skill_context_and_template_rendering(self):
        barb_page = next(p for p in self.service.class_pages() if p["class_id"] == "bar")
        analyzer = SkillAnalyzerService(self.service.current.repo, self_only=True)
        translator = WikiTranslator("enUS")
        classic = skill_classic_context("bar", analyzer, t=translator.t)
        classic_skills = classic["skills"]
        barbarian_skills = [r for r in self.service.current.repo.get_excel_table('skills') if r.get('charclass') == 'bar']
        self.assertEqual(len(barbarian_skills), len(classic_skills))
        self.assertEqual(3, len(classic["groups"]))

        by_name = {s["name"]: s for s in classic_skills}
        ww = by_name["Whirlwind"]
        self.assertFalse(ww["work_in_progress"])
        self.assertGreater(len(ww["effects"]), 0)
        self.assertIn("l20_soft10", ww["effects"][0])
        self.assertIn("formula", ww["effects"][0])
        self.assertEqual("No (uninterruptable)", ww["proc_rows"][0]["value"])
        self.assertTrue(ww["proc_blocked_notable"])

        frenzy = by_name["Frenzy"]
        self.assertEqual("1", frenzy["proc_flags"]["melee_splash"])
        self.assertEqual("1", frenzy["proc_flags"]["on_striking"])
        self.assertEqual("1", frenzy["proc_flags"]["on_attack"])
        self.assertEqual("1", frenzy["proc_flags"]["on_kill"])
        self.assertGreater(len(frenzy["synergies"]), 0)

        rendered = WikiRenderer().render(
            "class_compact.html",
            page=barb_page,
            classic_skills=classic_skills,
            classic_groups=classic["groups"],
            skill_view="compact",
            old_label="Retail",
            new_label="BKDiablo",
            site_root="../../",
        )
        self.assertIn('<span class="skill-icon"><svg aria-hidden="true"><use href="#i-bolt"/></svg></span>', rendered)
        self.assertIn('<table class="scale-table">', rendered)
        self.assertIn('L20 +10 Soft (Max Syn)', rendered)
        self.assertIn('<th class="formula-col">Formula</th>', rendered)
        self.assertIn('Proc &amp; hit triggers', rendered)
        self.assertIn('Mechanics &amp; notes', rendered)
        self.assertIn('<dl class="mech-list">', rendered)
        self.assertIn('is-cat-delivery', rendered)
        self.assertIn('1st hit pierces up to 4× (5 impacts, each spawns a chain &amp; procs On Striking)', rendered)
        self.assertIn('classes/barbarian/cards/', rendered)
        self.assertIn('class="synergy-chip', rendered)
        self.assertIn('No Procs', rendered)
        self.assertIn('class="slvl-pill is-proc">Splash</span>', rendered)
        self.assertIn('<details class="jump-panel" open>', rendered)
        self.assertIn('class="jump-panel-summary"', rendered)

    def test_class_switcher_preserves_view_and_marks_active_class(self):
        class_pages = self.service.class_pages()
        barb_page = next(p for p in class_pages if p["class_id"] == "bar")
        translator = WikiTranslator("enUS")

        builder = WikiContentBuilder(old_label="Retail", new_label="BKDiablo", locale="enUS")
        builder._translator = translator
        builder._write_class_pages(class_pages[:2])

        compact_page = next(p for p in builder.site["pages"] if p["template_name"] == "class_compact.html")
        cards_page = next(p for p in builder.site["pages"] if p["template_name"] == "class.html")
        self.assertEqual(2, len(compact_page["payload"]["class_nav"]))
        self.assertEqual(compact_page["payload"]["class_nav"], cards_page["payload"]["class_nav"])

        class_nav = [
            {
                "slug": p["class_slug"],
                "name": p["class_name"],
                "compact_href": f"classes/{p['class_slug']}/",
                "cards_href": f"classes/{p['class_slug']}/cards/",
            }
            for p in class_pages
        ]
        renderer = WikiRenderer()
        compact_html = renderer.render(
            "class_compact.html",
            page=barb_page,
            class_nav=class_nav,
            classic_skills=[],
            classic_groups=[],
            skill_view="compact",
            old_label="Retail",
            new_label="BKDiablo",
            site_root="../../",
        )
        self.assertIn('class="comparison-toggle class-switcher"', compact_html)
        self.assertIn('<a href="../../classes/amazon/">Amazon</a>', compact_html)
        self.assertIn('<a href="../../classes/barbarian/" class="is-active" aria-current="page">Barbarian</a>', compact_html)

        cards_html = renderer.render(
            "class.html",
            page=barb_page,
            class_nav=class_nav,
            item_entries={"skill": []},
            item_section_titles={"skill": "Skills"},
            skill_view="cards",
            old_label="Retail",
            new_label="BKDiablo",
            site_root="../../",
        )
        self.assertIn('class="comparison-toggle class-switcher"', cards_html)
        self.assertIn('<a href="../../classes/amazon/cards/">Amazon</a>', cards_html)
        self.assertIn('<a href="../../classes/barbarian/cards/" class="is-active" aria-current="page">Barbarian</a>', cards_html)


if __name__ == "__main__":
    unittest.main()

"""Skill values checked against in-game D2R tooltips (BKDiablo, D2R 3.4.95032).

The readings come from issues #194-#207, taken in the game's skill tree with
every skill at the level shown and synergy skills at 20 (``with_synergies``
uses each synergy skill's cap, 20). Each test names the D2MOO function or data
guide entry the code follows.
"""
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from d2lib.repository import D2Repository
from d2lib.services.skills import SkillAnalyzerService


class TestSkillValuesMatchTheGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bk_dir = ROOT_DIR / "mods" / "BKDiablo" / "bkdiablo.mpq" / "data"
        if not bk_dir.exists():
            raise unittest.SkipTest("BKDiablo data not checked out")
        cls.svc = SkillAnalyzerService(D2Repository(str(bk_dir)), self_only=True)

    def value(self, skill, calc, lvl=20, *, synergies=True):
        s = self.svc.skills[skill.lower()]
        desc = self.svc.skilldesc[s["skilldesc"].lower()]
        return float(self.svc.resolve_calc(calc, s, lvl, lvl, desc, with_synergies=synergies))

    def test_lightning_minimum_of_one_ignores_synergies(self):
        # #207, D2MOO SKILLS_GetMinElemDamage: the synergy only applies when the minimum
        # is above 1 or grows with level. The maximum always gets it.
        for skill, game in (("Power Strike", (1, 4522)), ("Lightning", (1, 1904)), ("Charged Strike", (1, 3026)),
                            ("Chain Lightning", (1, 1798)), ("Lightning Sentry", (1, 4082))):
            self.assertEqual(game, (self.value(skill, "enma"), self.value(skill, "exma")), skill)
        # Holy Shock's tooltip maximum is exma * (100 + par6) / 100.
        self.assertEqual((1, 1310), (self.value("Holy Shock", "enma"), self.value("Holy Shock", "exma*((100+par6)/100)")))

    def test_edmn_and_edns_include_the_synergy(self):
        # #201, D2MOO cases 17/18 and 38/39 call SKILLS_GetMin/MaxElemDamage.
        self.assertEqual((1, 1547), (self.value("Shock Field", "edmn"), self.value("Shock Field", "edmx")))
        self.assertEqual((1404, 1900), (self.value("Holy Fire", "edns*par5/256"), self.value("Holy Fire", "edxs*par5/256")))

    def test_freeze_and_stun_length_include_elensympercalc(self):
        # #196, D2MOO SKILLS_GetElementalLength.
        for skill, seconds in (("Ice Blast", 20.4), ("Ice Arrow", 11.6), ("Freezing Arrow", 4.0), ("Stun", 9.04)):
            self.assertAlmostEqual(seconds, self.value(skill, "edln") / 25, places=2, msg=skill)

    def test_masteries_read_their_passivestat(self):
        # #197, D2MOO D2Common_11032: crit is the *_crit passivecalc (dm56 here), not Param1/2.
        for skill, crit, attack in (("Claw Mastery", 21, 220), ("Blade Mastery", 29, 192), ("Throwing Mastery", 42, 240)):
            self.assertEqual(crit, self.value(skill, "macr", synergies=False), skill)
            self.assertEqual(attack, self.value(skill, "math", synergies=False), skill)

    def test_attack_rating_uses_tohitcalc(self):
        # #198, D2MOO case 20 and the D2R guide: ToHitCalc overrides ToHit / LevToHit.
        self.assertEqual(1600, self.value("Valkyrie", "toht"))
        self.assertEqual(210, self.value("Stun", "toht"))
        self.assertEqual(200, self.value("Blade Fury", "toht"))

    def test_magic_arrow_level_bonus_counts_without_synergies(self):
        # #202, D2MOO SKILLS_GetMinPhysDamage evaluates DmgSymPerCalc at the total level.
        self.assertEqual(2, self.value("Magic Arrow", "pnma", 1, synergies=False))
        self.assertEqual(213, self.value("Magic Arrow", "pnma", 20, synergies=False))

    def test_cleave_and_leap_attack_follow_the_games_compiler(self):
        # #203 / #204, D2MOO Fog/src/Calc.cpp.
        self.assertEqual(360, self.value("Cleave", "clc5*pa10", synergies=False))
        self.assertEqual(400, self.value("Leap Attack", "clc1"))

    def test_fire_wall_length(self):
        # #205: 7 / 21 / 45 frames at 1 / 8 / 20, shown as 4.6 / 14 / 30 yards.
        for lvl, frames in ((1, 7), (8, 21), (20, 45)):
            self.assertEqual(frames, self.value("Fire Wall", "m1rn", lvl, synergies=False))

    def test_other_skills_identifiers_use_that_skills_level(self):
        # #206: skill('Demonic Mastery'.ln21) is 0 with no points in it, not this skill's level.
        base = self.value("Summon Goatman", "ln56", 8, synergies=False)
        self.assertEqual(base, self.value("Summon Goatman", "ln56 + skill('Demonic Mastery'.ln21)", 8, synergies=False))
        # Params are constants whatever the level (Death Sentry's radius reads a monster skill).
        self.assertGreater(self.value("Death Sentry", "skill('mon death sentry'.par3)", 1, synergies=False), 0)


if __name__ == "__main__":
    unittest.main()

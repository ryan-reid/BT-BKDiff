"""Missile damage symbols follow D2MOO MISSILE_GetMin/MaxElemDamage.

missiles.txt names its per-level elemental columns MinELev1..5 / MaxELev1..5
(skills.txt uses EMinLev / EMaxLev), the missile's own EDmgSymPerCalc is the
synergy, and skilldesc m#nm / m#xm are elemental damage plus mastery.
"""
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from d2lib.services.skills import SkillAnalyzerService, _level_damage_root


def _bolt(**extra):
    # Shaped like BK's fistoftheheavensbolt.
    row = {
        "Missile": "testbolt", "Skill": "Test Strike", "EType": "mag", "HitShift": "8",
        "MinDamage": "", "MaxDamage": "",
        "EMin": "40", "EMax": "50",
        "MinELev1": "6", "MinELev2": "10", "MinELev3": "16", "MinELev4": "32", "MinELev5": "48",
        "MaxELev1": "6", "MaxELev2": "10", "MaxELev3": "16", "MaxELev4": "32", "MaxELev5": "48",
        "EDmgSymPerCalc": "skill('Test Synergy'.blvl)*7",
    }
    row.update(extra)
    return row


def _service(*, self_only, missile=None, skill_extra=None):
    svc = object.__new__(SkillAnalyzerService)
    svc.self_only = self_only
    skill = {
        "skill": "Test Strike", "skilldesc": "test strike", "maxlvl": "20",
        "EMin": "1", "EMax": "2", "HitShift": "8",
        # The skill's own synergy must never reach its missile's damage.
        "EDmgSymPerCalc": "skill('Other Synergy'.blvl)*100",
    }
    skill.update(skill_extra or {})
    svc.skills = {
        "test strike": skill,
        "test synergy": {"skill": "Test Synergy", "maxlvl": "20"},
        "other synergy": {"skill": "Other Synergy", "maxlvl": "20"},
    }
    svc.missiles = {"testbolt": missile or _bolt()}
    svc.skilldesc = {"test strike": {"skilldesc": "test strike", "descmissile1": "testbolt"}}
    return svc, skill, svc.skilldesc["test strike"]


class TestMissileElementalDamage(unittest.TestCase):
    def test_level_columns_are_chosen_per_table(self):
        self.assertEqual("MinELev", _level_damage_root({"Missile": "x"}, "EMin"))
        self.assertEqual("MaxELev", _level_damage_root({"Missile": "x"}, "EMax"))
        self.assertEqual("MinLevDam", _level_damage_root({"Missile": "x"}, "MinDamage"))
        # Regression: skills.txt rows keep EMinLev / EMaxLev.
        self.assertEqual("EMinLev", _level_damage_root({"skill": "x"}, "EMin"))
        self.assertEqual("EMaxLev", _level_damage_root({"skill": "x"}, "EMax"))
        self.assertEqual("MinLevDam", _level_damage_root({"skill": "x"}, "MinDam"))

    def test_missile_damage_follows_level_brackets(self):
        svc, _, _ = _service(self_only=True)
        m = svc.missiles["testbolt"]
        # Levels 2-8 add MinELev1, 9-16 MinELev2, 17-22 MinELev3, 23-28 MinELev4, 29+ MinELev5.
        expected = {1: 40, 8: 40 + 7 * 6, 9: 40 + 7 * 6 + 10, 20: 40 + 7 * 6 + 8 * 10 + 4 * 16,
                    29: 40 + 7 * 6 + 8 * 10 + 6 * 16 + 6 * 32 + 48}
        for lvl, dmg in expected.items():
            self.assertEqual(dmg, svc.get_dam_generic(m, lvl, "EMin"), f"level {lvl}")
        # Skill rows still read EMinLev.
        skill_row = {"skill": "s", "EMin": "5", "EMinLev1": "2", "MinELev1": "99"}
        self.assertEqual(5 + 7 * 2, svc.get_dam_generic(skill_row, 8, "EMin"))

    def test_m1en_uses_missile_levels_and_missile_synergy(self):
        svc, skill, desc = _service(self_only=True)
        self.assertEqual(226.0, svc.get_skill_val(skill, 20, 20, "m1en", desc))
        self.assertEqual(236.0, svc.get_skill_val(skill, 20, 20, "m1ex", desc))
        # With synergies the missile's own formula applies (Test Synergy at 20 -> +140%),
        # truncated before the shift: 226 + int(226 * 1.4) = 542. The skill's +2000% is ignored.
        self.assertEqual(542.0, svc.get_skill_val(skill, 20, 20, "m1en", desc, with_synergies=True))
        self.assertEqual(566.0, svc.get_skill_val(skill, 20, 20, "m1ex", desc, with_synergies=True))
        # eo/ey stay in 1/256 units.
        self.assertEqual(226.0 * 256, svc.get_skill_val(skill, 20, 20, "m1eo", desc))

    def test_normal_mode_applies_missile_synergy(self):
        svc, skill, desc = _service(self_only=False)
        # blvl 20 for every referenced skill: +140% from the missile, not +2000% from the skill.
        self.assertEqual(542.0, svc.get_skill_val(skill, 20, 20, "m1en", desc))

    def test_nm_xm_are_elemental_not_physical(self):
        # Shaped like abysscenter: no physical columns at all.
        svc, skill, desc = _service(self_only=True, missile=_bolt(EMin="20", EMax="40", EDmgSymPerCalc=""))
        self.assertEqual(20.0, svc.get_skill_val(skill, 1, 1, "m1nm", desc))
        self.assertEqual(40.0, svc.get_skill_val(skill, 1, 1, "m1xm", desc))
        self.assertAlmostEqual(20 * 25 / 12, float(svc.resolve_calc("(m1nm*25)/12", skill, 1, 1, desc)), places=1)

    def test_display_symbols_match_game_calc(self):
        svc, skill, desc = _service(self_only=False)
        scenario = {"testsynergy": 20, "othersynergy": 20}  # keys as get_display_skill_level normalises them
        self.assertEqual(226.0, svc.resolve_display_symbol("m1en", skill, 20, 20, desc, scenario, use_synergy=False))
        self.assertEqual(542.0, svc.resolve_display_symbol("m1en", skill, 20, 20, desc, scenario))
        self.assertEqual(566.0, svc.resolve_display_symbol("m1ex", skill, 20, 20, desc, scenario))
        self.assertEqual(542.0 * 256, svc.resolve_display_symbol("m1eo", skill, 20, 20, desc, scenario))

    def test_bracket_text_shows_missile_level_steps(self):
        svc, skill, desc = _service(self_only=True)
        text = svc._fmt_damage_brackets(svc.missiles["testbolt"], "EMin", "EMax", hitshift_delta=-8)
        self.assertIn("40–50", text)
        self.assertIn("+6", text)
        self.assertIn("+48", text)
        formula = svc.format_effect_formula("m1en", "m1ex", skill, desc, is_range=True)
        self.assertIn("+16", formula)
        self.assertIn("Test Synergy", formula)
        self.assertNotIn("Other Synergy", formula)

    def test_elemental_and_physical_synergies_are_not_mixed(self):
        # Magic Arrow / Blood Boil / Colossal Volcano carry both formulas.
        svc, _, _ = _service(self_only=False)
        row = {"skill": "Both", "DmgSymPerCalc": "50", "EDmgSymPerCalc": "10"}
        self.assertAlmostEqual(1.10, svc.get_synergy_mult(row, 1))
        self.assertAlmostEqual(1.50, svc.get_synergy_mult(row, 1, elemental=False))


if __name__ == "__main__":
    unittest.main()

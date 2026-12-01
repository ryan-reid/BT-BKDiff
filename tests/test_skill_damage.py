import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts"))
from d2lib.services.skill_damage import skill_damage_preview


class TestSkillDamagePreview(unittest.TestCase):
    """Damage preview mirrors D2MOO D2Common skill damage (see module docstring)."""

    def _synergy_skill(self, charclass="sor"):
        return {"skill": "Synergy", "charclass": charclass, "maxlvl": "20"}

    def test_elemental_damage_with_synergy(self):
        # EMin=10, EMax=20; level bands 1,2,3,4,5 / 2,3,4,5,6; HitShift 8.
        skill = {
            "skill": "Test Bolt", "charclass": "sor", "maxlvl": "20", "EType": "fire",
            "HitShift": "8", "EMin": "10", "EMax": "20",
            "EMinLev1": "1", "EMinLev2": "2", "EMinLev3": "3", "EMinLev4": "4", "EMinLev5": "5",
            "EMaxLev1": "2", "EMaxLev2": "3", "EMaxLev3": "4", "EMaxLev4": "5", "EMaxLev5": "6",
            "EDmgSymPerCalc": "skill('Synergy'.blvl)*par8", "Param8": "10",
        }
        skills = {"test bolt": skill, "synergy": self._synergy_skill()}
        preview = skill_damage_preview(skill, skills)
        self.assertIsNotNone(preview)
        self.assertEqual(preview["cap"], 20)
        self.assertEqual(len(preview["components"]), 1)
        component = preview["components"][0]
        self.assertEqual(component["label"], "Fire")
        self.assertEqual(component["code"], "fire")

        # Level 1: base 10-20, <<8, +200% synergy, >>8  => 30-60 (max) / 10-20 (none).
        self.assertEqual(component["presets"]["max"][0], [30, 60])
        self.assertEqual(component["presets"]["none"][0], [10, 20])
        # Level 20: min base 10+7*1+8*2+4*3=45, max base 20+7*2+8*3+4*4=74.
        self.assertEqual(component["presets"]["max"][19], [135, 222])
        self.assertEqual(component["presets"]["none"][19], [45, 74])

    def test_physical_damage_shifts_after_synergy(self):
        # Physical damage applies the synergy before << HitShift (D2MOO).
        skill = {
            "skill": "Test Swing", "charclass": "bar", "maxlvl": "20",
            "HitShift": "8", "MinDam": "5", "MaxDam": "10",
            "MinLevDam1": "1", "MinLevDam2": "1", "MinLevDam3": "1", "MinLevDam4": "1", "MinLevDam5": "1",
            "MaxLevDam1": "1", "MaxLevDam2": "1", "MaxLevDam3": "1", "MaxLevDam4": "1", "MaxLevDam5": "1",
            "DmgSymPerCalc": "skill('Synergy'.blvl)*par8", "Param8": "10",
        }
        skills = {"test swing": skill, "synergy": self._synergy_skill("bar")}
        preview = skill_damage_preview(skill, skills)
        component = preview["components"][0]
        self.assertEqual(component["label"], "Physical")
        # Level 20: base 5+19=24 (min) / 10+19=29 (max); +200% => 72 / 87.
        self.assertEqual(component["presets"]["max"][19], [72, 87])
        self.assertEqual(component["presets"]["none"][19], [24, 29])

    def test_par_pa_token_convention(self):
        # par1..par9 for Param1..9, pa10..pa20 for Param10..20 (mod's calc tokens).
        skill = {
            "skill": "Test Hex", "charclass": "bar", "maxlvl": "20", "EType": "mag",
            "HitShift": "8", "EMin": "1", "EMax": "1",
            "EMinLev1": "0", "EMinLev2": "0", "EMinLev3": "0", "EMinLev4": "0", "EMinLev5": "0",
            "EMaxLev1": "0", "EMaxLev2": "0", "EMaxLev3": "0", "EMaxLev4": "0", "EMaxLev5": "0",
            "EDmgSymPerCalc": "(skill('Synergy'.blvl)*pa10)+(par9)", "Param9": "5", "Param10": "10",
        }
        skills = {"test hex": skill, "synergy": self._synergy_skill("bar")}
        preview = skill_damage_preview(skill, skills)
        component = preview["components"][0]
        # bonus = 20*10 + 5 = 205 (%). At level 1 the min (base 1 <<8 = 256) is
        # NOT > 256 and EMinLev1 is 0, so D2MOO skips the synergy for min:
        #   min = 256 >> 8 = 1; max = (256 + 256*205/100) >> 8 = 780 >> 8 = 3.
        self.assertEqual(component["presets"]["max"][0], [1, 3])

    def test_no_damage_fields_returns_none(self):
        skill = {"skill": "Passive", "charclass": "bar", "maxlvl": "20"}
        self.assertIsNone(skill_damage_preview(skill, {"passive": skill}))

    def test_one_sided_damage_field_is_not_a_damage_range(self):
        # Inner Sight repurposes EMin/EMinLev for defense reduction with no EMax.
        skill = {
            "skill": "Inner Sight", "charclass": "ama", "maxlvl": "20", "EType": "mag",
            "HitShift": "8", "EMin": "40", "EMax": "",
            "EMinLev1": "25", "EMinLev2": "45", "EMinLev3": "60", "EMinLev4": "80", "EMinLev5": "100",
        }
        self.assertIsNone(skill_damage_preview(skill, {"inner sight": skill}))

    def test_missing_synergy_is_omitted(self):
        skill = {
            "skill": "Broken", "charclass": "bar", "maxlvl": "20", "EType": "fire",
            "HitShift": "8", "EMin": "10", "EMax": "20",
            "EMinLev1": "1", "EMinLev2": "1", "EMinLev3": "1", "EMinLev4": "1", "EMinLev5": "1",
            "EMaxLev1": "1", "EMaxLev2": "1", "EMaxLev3": "1", "EMaxLev4": "1", "EMaxLev5": "1",
            "EDmgSymPerCalc": "skill('Missing'.blvl)*par8", "Param8": "10",
        }
        preview = skill_damage_preview(skill, {"broken": skill})
        # Synergy references a skill that does not exist → component is omitted.
        self.assertFalse(preview["components"])
        self.assertIn("Fire", preview["omitted"])


if __name__ == "__main__":
    unittest.main()

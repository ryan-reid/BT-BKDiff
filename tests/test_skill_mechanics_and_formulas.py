import re
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from d2lib.repository import D2Repository
from d2lib.services.skills import SkillAnalyzerService, _convert_ternaries
from d2lib.wiki.comparison import skill_classic_context
from d2lib.wiki.routes import WikiRoutes


class TestTernaryAndRouteHelpers(unittest.TestCase):
    def test_convert_ternaries_handles_nested_divisors_min_and_additive(self):
        cases = [
            ("(lvl >= 10)?7:((lvl>=5)?6:5)", 1, 5),
            ("(lvl >= 10)?7:((lvl>=5)?6:5)", 5, 6),
            ("(lvl >= 10)?7:((lvl>=5)?6:5)", 12, 7),
            ("((lvl < 5) ? 0 : ((lvl-4) * 10))+0*12", 1, 0),
            ("((lvl < 5) ? 0 : ((lvl-4) * 10))+0*12", 20, 160),
            ("((1 < 1) ? 1 : 1)/(2)", 1, 0.5),
            ("min(lvl > 5 ? 10 : 5, 8)", 3, 5),
            ("min(lvl > 5 ? 10 : 5, 8)", 10, 8),
            ("((lvl > 4)?2:1)+((lvl > 4)?3:0)", 2, 1),
            ("((lvl > 4)?2:1)+((lvl > 4)?3:0)", 5, 5),
        ]
        for expr, lvl, expected in cases:
            py_expr = _convert_ternaries(expr)
            val = eval(py_expr, {"__builtins__": None}, {"lvl": lvl, "min": min, "max": max})
            self.assertEqual(expected, val, f"{expr} @ lvl={lvl} -> {py_expr}")

    def test_class_default_and_cards_routes(self):
        self.assertEqual("classes/warlock/index.html", WikiRoutes.class_output_path("warlock"))
        self.assertEqual("classes/warlock/cards/index.html", WikiRoutes.class_cards_output_path("warlock"))


class TestLiveFormulasAndMechanics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bk_dir = ROOT_DIR / "mods" / "BKDiablo" / "bkdiablo.mpq" / "data"
        if not bk_dir.exists():
            raise unittest.SkipTest("Live BKDiablo data directory not present")
        cls.repo = D2Repository(str(bk_dir))
        cls.analyzer = SkillAnalyzerService(cls.repo, self_only=True)

    def test_zero_complex_and_zero_unexpanded_formulas_across_all_classes(self):
        raw_pat = re.compile(
            r"(?<!['.])\b(?:"
            r"ln\d+|dm\d+|par\d+|clc\d+|pst\d+|ast\d+|manc|mapi|mair|edln|toht|usmc|enma|exma|pnma|pxma|"
            r"m\d(?:en|ex|eo|ey|nm|xm|rn)|mps|macr|madm|math|accr|enms|exms|edns|edxs|edmn|edmx"
            r")\b(?!')"
        )
        by_class_skill = {}
        for abbr in ("ama", "sor", "nec", "pal", "bar", "dru", "ass", "war"):
            tree = self.analyzer.generate_skill_tree(abbr)
            for sk in tree["skills"]:
                by_class_skill[sk["name"]] = sk["effects"]
                for ef in sk["effects"]:
                    self.assertNotEqual("Complex", ef.get("scaling"), f"{sk['name']} | {ef.get('label')}")
                    formula = ef.get("formula", "")
                    self.assertTrue(formula, f"Empty formula on {sk['name']} | {ef.get('label')}")
                    self.assertIsNone(raw_pat.search(formula), f"Unexpanded token in {sk['name']}: {formula}")

        med = {e["label"]: e for e in by_class_skill["Meditation"]}
        self.assertEqual("+300%", med["Mana Recovery Rate"]["l1"])
        zeal = {e["label"]: e for e in by_class_skill["Zeal"]}
        self.assertEqual("+160%", zeal["Damage"]["l20"])
        fw = {e["label"]: e for e in by_class_skill["Flame Wave"]}
        self.assertEqual("3.00s", fw["Duration"]["l1"])
        self.assertEqual("(7+68) / 25", fw["Duration"]["formula"])
        fwall = {e["label"]: e for e in by_class_skill["Fire Wall"]}
        self.assertEqual("6.00y", fwall["Range"]["l1"])

    def test_hidden_mechanics_across_classes(self):
        mechs = {}
        for abbr in ("ama", "sor", "nec", "pal", "bar", "dru", "ass", "war"):
            ctx = skill_classic_context(abbr, self.analyzer)
            for sk in ctx["skills"]:
                mechs[sk["name"]] = {m["label"]: m["value"] for m in sk.get("mechanic_rows", [])}

        self.assertEqual(
            "Up to 5 hits (100% \u2192 50% \u2192 25% \u2192 12.5% \u2192 6.25%, 1st hit pierces & procs On Striking)",
            mechs["Double Throw"]["Bounce Chain"],
        )
        self.assertIn("triggers On Striking", mechs["Fire Arrow"]["On-Hit Nova"])
        self.assertIn("triggers On Striking", mechs["Poison Strike"]["On-Hit Nova"])
        self.assertIn("Triggers Nova ring", mechs["Thunder Storm"]["On-Hit Nova"])
        self.assertNotIn("triggers On Striking", mechs["Thunder Storm"]["On-Hit Nova"])
        self.assertIn("Strike Rate", mechs["Thunder Storm"])

        self.assertEqual("Every 2 frames (0.08s, 12.5/s)", mechs["Hurricane"]["Tick Rate"])
        self.assertEqual("Every 5 frames (0.20s, 5/s)", mechs["Blade Shield"]["Tick Rate"])
        self.assertEqual("Every 25 frames (1.00s, 1/s)", mechs["Holy Fire"]["Pulse Rate"])
        self.assertEqual("1 (L1) \u2192 3 (L20 hard) \u2192 5 (L20 +10 soft)", mechs["Bone Spear"]["Projectiles"])
        self.assertEqual("75% 1H / 37.5% 2H (SrcDam 96/128, Half2HSrc)", mechs["Blade Fury"]["Weapon Damage"])
        self.assertEqual("Every 5 frames (0.20s, 5/s)", mechs["Blade Fury"]["Fire Rate"])
        self.assertEqual("Damages all monster types (not Undead/Demon only)", mechs["Holy Bolt"]["Target Filter"])
        self.assertIn("HitFlags=64", mechs["Eldritch Blast"]["Elemental Leech"])
        self.assertEqual("Every 30 frames (1.20s, 0.83/s)", mechs["Eldritch Blast"]["Tick Rate"])
        self.assertEqual("Pulls enemies toward center (ResultFlags=64)", mechs["Abyss"]["Pull Effect"])
        self.assertEqual("20 frames (0.80s)", mechs["Meteor"]["Impact Delay"])


if __name__ == "__main__":
    unittest.main()

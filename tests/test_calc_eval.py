import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from d2lib.calc_eval import eval_d2_calc, try_eval_d2_calc
from d2lib.domain import skills as domain_skills
from d2lib.services import skill_comparison


class CalcEvalTests(unittest.TestCase):
    def test_integer_division_truncates_toward_zero(self):
        self.assertEqual(3, eval_d2_calc("7/2"))
        self.assertEqual(-3, eval_d2_calc("-7/2"))
        self.assertEqual(1, eval_d2_calc("(14+12)/25"))

    def test_comparisons_count_as_zero_or_one(self):
        self.assertEqual(10, eval_d2_calc("(6>5)*10"))
        self.assertEqual(0, eval_d2_calc("(4>5)*10"))
        self.assertEqual(-1, eval_d2_calc("-(2==2)"))

    def test_try_eval_returns_none_on_bad_input(self):
        self.assertIsNone(try_eval_d2_calc("__import__('os')"))
        self.assertIsNone(try_eval_d2_calc("1 +"))
        # The game divides by zero as 0 and reads a formula that does not compile as 0.
        self.assertEqual(0.0, try_eval_d2_calc("1/0"))
        self.assertEqual(0, eval_d2_calc("1 +"))

    def test_all_formula_engines_share_semantics(self):
        for expr in ("(14+12)/25", "(6>5)*10+7/2"):
            expected = float(eval_d2_calc(expr))
            self.assertEqual(expected, domain_skills._safe_eval_arith(expr))
            self.assertEqual(expected, skill_comparison._safe_eval_arith(expr))


if __name__ == "__main__":
    unittest.main()

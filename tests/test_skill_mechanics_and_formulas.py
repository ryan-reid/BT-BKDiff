import re
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from d2lib.repository import D2Repository
from d2lib.domain.skill_mechanics import extract_skill_mechanics
from d2lib.calc_eval import eval_d2_calc
from d2lib.services.skills import SkillAnalyzerService
from d2lib.wiki.comparison import skill_classic_context
from d2lib.wiki.routes import WikiRoutes


class TestTernaryAndRouteHelpers(unittest.TestCase):
    def test_calc_evaluator_follows_the_games_compiler(self):
        # D2MOO Fog/src/Calc.cpp: precedence table, unclosed brackets, compile errors.
        cases = [
            ("(lvl >= 10)?7:((lvl>=5)?6:5)", 1, 5),
            ("(lvl >= 10)?7:((lvl>=5)?6:5)", 5, 6),
            ("(lvl >= 10)?7:((lvl>=5)?6:5)", 12, 7),
            ("((lvl < 5) ? 0 : ((lvl-4) * 10))+0*12", 1, 0),
            ("((lvl < 5) ? 0 : ((lvl-4) * 10))+0*12", 20, 160),
            ("((1 < 1) ? 1 : 1)/(2)", 1, 0),
            ("((lvl > 4)?2:1)+((lvl > 4)?3:0)", 2, 1),
            ("((lvl > 4)?2:1)+((lvl > 4)?3:0)", 5, 5),
            # "? :" is resolved before a following "+": Cleave's arc is 30 * 12 = 360 at 20.
            ("(lvl >= 20) ? 20 : lvl +10", 20, 30),
            ("(lvl >= 20) ? 20 : lvl +10", 1, 11),
            # "?" binds before an unbracketed comparison: lvl > (5 ? 10 : 5).
            ("min(lvl > 5 ? 10 : 5, 8)", 3, 0),
            # Unclosed "(": evaluation stops at it (Leap Attack keeps only Leap's part).
            ("220+(lvl*20", 20, 400),
            # Unclosed function: min is never applied (Fire Ball is not capped at 5).
            ("min(5,1+lvl/5", 17, 4),
            ("min(5,1+lvl/5", 25, 6),
            ("min(5,1+lvl/5)", 25, 5),
            # A ")" with nothing open does not compile: the game reads 0.
            ("lvl+2)", 3, 0),
            ("lvl/0", 3, 0),
            ("-lvl/2", 7, -3),
        ]
        for expr, lvl, expected in cases:
            val = eval_d2_calc(expr.replace("lvl", str(lvl)))
            self.assertEqual(expected, val, f"{expr} @ lvl={lvl}")

    def test_blank_elevlen_brackets_add_nothing(self):
        # D2MOO SKILLS_GetElementalLength reads blank ELevLen2/3 as 0, so a
        # skill with only ELevLen1 stops gaining duration after level 8.
        svc = object.__new__(SkillAnalyzerService)
        row = {"ELen": "25", "ELevLen1": "25", "ELevLen2": "", "ELevLen3": ""}
        self.assertEqual(25 + 7 * 25, svc.get_elen_generic(row, 8))
        self.assertEqual(200, svc.get_elen_generic(row, 20))
        self.assertEqual(200, svc.get_elen_generic(row, 30))
        self.assertEqual("25 + [+25/lvl (2–8), +0 (9+)]", svc._fmt_elen(row))

        full = {"ELen": "10", "ELevLen1": "1", "ELevLen2": "2", "ELevLen3": "3"}
        # 7*1 (2-8) + 8*2 (9-16) + 4*3 (17-20)
        self.assertEqual(10 + 7 + 16 + 12, svc.get_elen_generic(full, 20))

    def test_normal_and_self_only_modes_apply_hitshift_to_damage_symbols(self):
        # D2MOO case 17/18: edmn = (EMin << HitShift) >> 8, so HitShift 7 halves it.
        row = {"skill": "Shift Test", "EMin": "44", "EMax": "46", "HitShift": "7"}
        normal = object.__new__(SkillAnalyzerService)
        normal.self_only = False
        self_only = object.__new__(SkillAnalyzerService)
        self_only.self_only = True
        for svc in (normal, self_only):
            self.assertEqual(22, svc.get_skill_val(row, 1, 1, "edmn"))
            self.assertEqual(23, svc.get_skill_val(row, 1, 1, "edmx"))
            self.assertEqual(44 * 128, svc.get_skill_val(row, 1, 1, "edns"))

    def test_class_default_and_cards_routes(self):
        self.assertEqual("classes/warlock/index.html", WikiRoutes.class_output_path("warlock"))
        self.assertEqual("classes/warlock/cards/index.html", WikiRoutes.class_cards_output_path("warlock"))

    def test_synthetic_split_chain_and_nova_activator_guard(self):
        skill_row = {"skill": "Test Split", "srvmissile": "prim", "SrcDam": "128"}
        skills_tbl = {"test split": skill_row}
        missiles_tbl = {
            "prim": {
                "Missile": "prim",
                "pSrvHitFunc": "20",
                "Pierce": "0",
                "sHitPar1": "12",
                "HitSubMissile1": "child",
                "Skill": "Test Split",
            },
            "child": {
                "Missile": "child",
                "CollideKill": "1",
                "SrcDamage": "64",
            },
        }
        raw = extract_skill_mechanics(skill_row, skills_tbl, missiles_tbl)
        mechs = {m["label"]: (m["category"], m["value"]) for m in raw}
        self.assertEqual(("delivery", "Splits into bolts on impact (8y search) & procs On Striking"), mechs["Delivery"])
        self.assertEqual(("delivery", "Bolts stop on first target (CollideKill=1), do not chain/re-split, triggers On Striking"), mechs["Split"])

        nova_skill = {"skill": "Nova Split", "srvmissile": "prim_n", "SrcDam": "128"}
        nova_tbl = {"nova split": nova_skill}
        nova_missiles = {
            "prim_n": {"Missile": "prim_n", "pSrvHitFunc": "20", "Pierce": "1", "HitSubMissile1": "act", "Skill": "Nova Split"},
            "act": {"Missile": "act", "pSrvHitFunc": "5", "HitSubMissile1": "ring"},
            "ring": {"Missile": "ring", "Range": "6"},
        }
        nova_mechs = {m["label"]: (m["category"], m["value"]) for m in extract_skill_mechanics(nova_skill, nova_tbl, nova_missiles)}
        self.assertEqual("delivery", nova_mechs["Delivery"][0])
        self.assertIn("Spawns nova ring on hit", nova_mechs["Delivery"][1])
        self.assertNotIn("Pierce", nova_mechs)
        self.assertNotIn("Split", nova_mechs)

    def test_synthetic_mechanics_are_data_driven_not_hardcoded(self):
        class _MiniAnalyzer:
            def resolve_calc(self, expr, row, lvl, blvl, with_synergies=False):
                text = re.sub(r"\bblvl\b", str(blvl), str(expr))
                return eval_d2_calc(re.sub(r"\blvl\b", str(lvl), text))

        mini = _MiniAnalyzer()

        # Non-summon skill with stale petmax (like Energy Shield petmax=74) must not emit Summon Cap.
        stale_row = {"skill": "Synthetic Shield", "srvdofunc": "23", "petmax": "74", "Param1": "999999"}
        stale_mechs = {m["label"]: m["value"] for m in extract_skill_mechanics(stale_row, {}, {}, analyzer=mini)}
        self.assertNotIn("Summon Cap", stale_mechs)
        self.assertEqual("Permanent (999,999f / ~11.1h)", stale_mechs["Duration"])

        # Renamed / retuned synergy-gated summon cap parses dynamically.
        syn_cap_row = {
            "skill": "Renamed Demon",
            "srvdofunc": "56",
            "summon": "demon1",
            "pettype": "demon",
            "petmax": "(skill('Custom Mastery'.blvl)>=12)?4:((skill('Custom Mastery'.blvl)>=6)?2:1)",
        }
        syn_cap_mechs = {m["label"]: m["value"] for m in extract_skill_mechanics(syn_cap_row, {}, {}, analyzer=mini)}
        self.assertEqual("1 \u2192 2 \u2192 4 max (at 0 / 6 / 12 hard Custom Mastery)", syn_cap_mechs["Summon Cap"])

        # Renamed sumskill with passivestat1=item_splashonhit detects Summon Splash dynamically.
        splash_owner = {"skill": "Renamed Companion", "sumskill2": "Custom Pet Splash"}
        splash_skills = {
            "renamed companion": splash_owner,
            "custom pet splash": {
                "skill": "Custom Pet Splash",
                "passivestat1": "item_splashonhit",
                "srvmissilea": "custom_splash_m",
            },
        }
        splash_missiles = {
            "custom_splash_m": {"Missile": "custom_splash_m", "SrcDamage": "96", "Range": "8", "NextDelay": "4"}
        }
        splash_mechs = {
            m["label"]: m["value"]
            for m in extract_skill_mechanics(splash_owner, splash_skills, splash_missiles, analyzer=mini)
        }
        self.assertEqual("75% melee splash (8f travel, 4f NextDelay)", splash_mechs["Summon Splash"])

        # Renamed Sanctuary-like aura and heal-pulsing aura are driven by aurastate/aurastat, not skill name.
        sanc_row = {
            "skill": "Renamed Cleansing",
            "aura": "1",
            "aurastate": "sanctuary",
            "perdelay": "25",
            "ResultFlags": "11",
            "aurastat2": "hitpoints",
        }
        sanc_mechs = {m["label"]: m["value"] for m in extract_skill_mechanics(sanc_row, {}, {}, analyzer=mini)}
        self.assertEqual("Pulses every 25f (1.00s, 1/s)", sanc_mechs["Rate"])
        self.assertEqual("Knocks back Undead & bypasses Undead physical immunity (ResultFlags=11)", sanc_mechs["Knockback"])

        # Disabled/zero SrcDam falls back to 128 in SUnitDmg, so Half2HSrc reports 100% 1H / 50% 2H (never 0%).
        disabled_sd_row = {"skill": "Half2H Test", "srvmissile": "h2h_m", "SrcDam": "*96"}
        disabled_sd_missiles = {"h2h_m": {"Missile": "h2h_m", "Half2HSrc": "1"}}
        disabled_sd_mechs = {
            m["label"]: m["value"]
            for m in extract_skill_mechanics(disabled_sd_row, {}, disabled_sd_missiles, analyzer=mini)
        }
        self.assertEqual("100% 1H / 50% 2H (SrcDam 128/128, Half2HSrc)", disabled_sd_mechs["Weapon Dmg"])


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
        # m1rn reads the missile's Range formula one level lower: 7 frames -> 4.67 yards at 1 (#205).
        self.assertEqual("4.67y", fwall["Range"]["l1"])

    def test_hidden_mechanics_across_classes(self):
        mechs = {}
        cats = {}
        raw_by_name = {}
        cat_order = {"delivery": 0, "damage": 1, "timing": 2, "effect": 3}
        raw_mech_tokens = ("min(", "max(", "lvl+", "ln12", "ln34", "dm12", "par1", "par2", "par3", "skill(", "blvl(")
        for abbr in ("ama", "sor", "nec", "pal", "bar", "dru", "ass", "war"):
            ctx = skill_classic_context(abbr, self.analyzer)
            for sk in ctx["skills"]:
                rows = sk.get("mechanic_rows", [])
                labels = [m["label"] for m in rows]
                self.assertEqual(len(labels), len(set(labels)), f"Duplicate mechanic labels on {sk['name']}: {labels}")
                orders = [cat_order[m["category"]] for m in rows]
                self.assertEqual(orders, sorted(orders), f"Unsorted mechanic categories on {sk['name']}: {rows}")
                for mr in rows:
                    val_low = mr["value"].lower()
                    for tok in raw_mech_tokens:
                        self.assertNotIn(tok, val_low, f"Unexpanded token {tok!r} on {sk['name']} | {mr['label']}: {mr['value']}")
                mechs[sk["name"]] = {m["label"]: m["value"] for m in rows}
                cats[sk["name"]] = {m["label"]: m["category"] for m in rows}
                raw_row = self.analyzer.skills.get(sk["name"].lower()) or {}
                if raw_row:
                    raw_by_name[sk["name"]] = raw_row

        for sk_name, raw_row in raw_by_name.items():
            if not (raw_row.get("pettype") or "").strip() and not (raw_row.get("summon") or "").strip():
                self.assertNotIn("Summon Cap", mechs[sk_name], f"Unexpected Summon Cap on non-summon skill {sk_name}")

        # Delivery: Chain, Pierce, Split, Projectiles, Multi-Hit, special Delivery
        self.assertEqual(
            "5-hit chain per impact (100% \u2192 50% \u2192 25% \u2192 12.5% \u2192 6.25%, 10y search); "
            "1st hit pierces up to 4\u00d7 (5 impacts, each spawns a chain & procs On Striking)",
            mechs["Double Throw"]["Chain"],
        )
        self.assertEqual("delivery", cats["Double Throw"]["Chain"])
        self.assertEqual(
            "Up to 5 impacts (4 pierces via Pierce%); each splits into bolts (10y search) & procs On Striking",
            mechs["Lightning Fury"]["Pierce"],
        )
        self.assertEqual(
            "Bolts pass through all targets (CollideKill=0, no NextDelay), do not chain/re-split, skill dmg only (SrcDamage=-1, no On Striking)",
            mechs["Lightning Fury"]["Split"],
        )
        self.assertIn("5 \u2192 9 \u2192 11 (L1 / L20 / L20+10) hits, 16.7y jump search", mechs["Chain Lightning"]["Chain"])
        self.assertIn("Melee hit + 2 \u2192 21 \u2192 31 (L1 / L20 / L20+10) jumps, 13.3y 1st jump, 16.7y chain", mechs["Lightning Strike"]["Chain"])
        self.assertIn("Up to 6 \u2192 25 \u2192 35 (L1 / L20 / L20+10) bolts in 13.3y", mechs["Fist of the Heavens"]["Split"])
        self.assertIn("3 \u2192 7 \u2192 9 (L1 / L20 / L20+10) bolts on melee hit", mechs["Charged Strike"]["Split"])
        self.assertIn("bursts into 16 bolts on expiry", mechs["Frozen Orb"]["Delivery"])
        self.assertIn("4.7y radius", mechs["Exploding Arrow"]["Pierce"])
        self.assertIn("3.3y radius", mechs["Freezing Arrow"]["Pierce"])
        self.assertIn("on-hit nova", mechs["Fire Arrow"]["Pierce"])
        self.assertIn("fire patch", mechs["Immolation Arrow"]["Pierce"])
        self.assertIn("poison cloud", mechs["Plague Javelin"]["Pierce"])
        self.assertIn("trails poison cloud", mechs["Poison Javelin"]["Pierce"])
        for sk_name in ("Multiple Shot", "Guided Arrow", "Teeth"):
            self.assertEqual("Up to 5 hits (4 pierces via Pierce%)", mechs[sk_name]["Pierce"], sk_name)
        for sk_name in ("Bone Spear", "Lightning", "Blessed Hammer"):
            self.assertEqual("Passes through all targets in path (CollideKill=0, no NextDelay)", mechs[sk_name]["Delivery"], sk_name)
        self.assertEqual("Passes through all targets in path (CollideKill=0)", mechs["Ring of Fire"]["Delivery"])
        self.assertEqual("3 rapid strikes per attack", mechs["Jab"]["Multi-Hit"])
        self.assertIn("poison contagion", mechs["Rabies"]["Delivery"])
        self.assertIn("rolls through small/medium", mechs["Molten Boulder"]["Delivery"])
        self.assertIn("lingering cloud", mechs["Miasma Bolt"]["Delivery"])
        self.assertEqual("1 \u2192 3 \u2192 5 (L1 / L20 / L20+10)", mechs["Bone Spear"]["Projectiles"])
        self.assertEqual("2 \u2192 21 \u2192 24 (L1 / L20 / L20+10)", mechs["Multiple Shot"]["Projectiles"])
        self.assertEqual("10 \u2192 15 hits (0 \u2192 20 hard Mirrored Blades); hits 2+ deal 10% damage", mechs["Echoing Strike"]["Multi-Hit"])
        self.assertNotIn("Split", mechs["Poison Strike"])
        self.assertNotIn("Pierce", mechs["Poison Strike"])
        self.assertIn("4f \u2192 20f travel at L1\u2013L20", mechs["Fire Arrow"]["Delivery"])
        self.assertIn("4f \u2192 20f travel at L1\u2013L20", mechs["Cold Arrow"]["Delivery"])
        self.assertIn("triggers On Striking", mechs["Fire Arrow"]["Delivery"])
        self.assertIn("triggers On Striking", mechs["Poison Strike"]["Delivery"])
        self.assertIn("Triggers Nova ring (15f travel, 3f NextDelay)", mechs["Thunder Storm"]["Delivery"])
        self.assertNotIn("triggers On Striking", mechs["Thunder Storm"]["Delivery"])

        # Damage & Summon mechanics
        self.assertIn("75% melee splash", mechs["Valkyrie"]["Summon Splash"])
        self.assertEqual("3 max", mechs["Valkyrie"]["Summon Cap"])
        self.assertIn("75% melee splash", mechs["Clay Golem"]["Summon Splash"])
        self.assertEqual("3 max", mechs["Clay Golem"]["Summon Cap"])
        self.assertEqual("6 max", mechs["Lightning Sentry"]["Summon Cap"])
        self.assertEqual("6 Hydras (18 heads max)", mechs["Hydra"]["Summon Cap"])
        self.assertEqual("1 \u2192 2 \u2192 3 max (at 0 / 5 / 10 hard Demonic Mastery)", mechs["Summon Goatman"]["Summon Cap"])
        self.assertEqual("75% 1H / 37.5% 2H (SrcDam 96/128, Half2HSrc)", mechs["Blade Sentinel"]["Weapon Dmg"])
        self.assertEqual("90.6% (SrcDam 116/128)", mechs["Fan of Blades"]["Weapon Dmg"])

        # Timing: consolidated Rate + Permanent Duration + NextDelay + Delays
        self.assertEqual("Ticks every 2f (0.08s, 12.5/s)", mechs["Hurricane"]["Rate"])
        self.assertEqual("Ticks every 5f (0.20s, 5/s)", mechs["Blade Shield"]["Rate"])
        self.assertEqual("Pulses every 25f (1.00s, 1/s)", mechs["Holy Fire"]["Rate"])
        self.assertEqual("Ticks every 30f (1.20s, 0.83/s)", mechs["Eldritch Blast"]["Rate"])
        self.assertEqual("Strikes every 175f (7.00s) \u2192 37f (1.48s) \u2192 23f (0.92s) (L1 / L20 / L20+10)", mechs["Thunder Storm"]["Rate"])
        for sk_name in ("Enchant", "Revive", "Werewolf", "Fade", "Holy Shield", "Battle Orders", "Energy Shield", "Hex: Purge"):
            self.assertEqual("Permanent (999,999f / ~11.1h)", mechs[sk_name]["Duration"], sk_name)
            self.assertEqual("timing", cats[sk_name]["Duration"], sk_name)
        self.assertNotIn("Summon Cap", mechs["Energy Shield"])
        self.assertNotIn("NextDelay", mechs["Battle Orders"])
        self.assertNotIn("NextDelay", mechs["Battle Command"])
        self.assertEqual("20f (0.80s)", mechs["Meteor"]["Impact Delay"])

        # Effect: Hit Rule, Knockback, Pull, Target Filter, Leech
        self.assertEqual("Always hits & unblockable (shield damage, ignores Defense)", mechs["Smite"]["Hit Rule"])
        self.assertEqual("Built-in knockback (ResultFlags & 8)", mechs["Smite"]["Knockback"])
        self.assertEqual("Knocks back all monster types & bypasses Undead physical immunity (ResultFlags=11)", mechs["Sanctuary"]["Knockback"])
        self.assertNotIn("Knockback", mechs["Bash"])
        self.assertEqual("Pulls enemies toward center (ResultFlags=64)", mechs["Abyss"]["Pull"])
        self.assertEqual("Damages all monster types (not Undead/Demon only)", mechs["Holy Bolt"]["Target Filter"])
        self.assertEqual("Damages all monster types (not Undead/Demon only)", mechs["Fist of the Heavens"]["Target Filter"])
        self.assertIn("HitFlags=64", mechs["Eldritch Blast"]["Leech"])

    def test_sanctuary_aurafilter_controls_undead_vs_all_monsters(self):
        base_row = {
            "skill": "Sanctuary",
            "aura": "1",
            "aurastate": "sanctuary",
            "perdelay": "25",
            "ResultFlags": "11",
            "passivestat1": "skill_bypass_undead",
        }
        rt_mechs = {
            row["label"]: row["value"]
            for row in extract_skill_mechanics(
                {**base_row, "aurafilter": "59270"},
                {},
                {},
            )
        }
        self.assertEqual(
            "Knocks back Undead & bypasses Undead physical immunity (ResultFlags=11)",
            rt_mechs["Knockback"],
        )

        bk_mechs = {
            row["label"]: row["value"]
            for row in extract_skill_mechanics(
                {**base_row, "aurafilter": "42882"},
                {},
                {},
            )
        }
        self.assertEqual(
            "Knocks back all monster types & bypasses Undead physical immunity (ResultFlags=11)",
            bk_mechs["Knockback"],
        )

        all_no_bypass = {
            row["label"]: row["value"]
            for row in extract_skill_mechanics(
                {**base_row, "aurafilter": "42882", "passivestat1": ""},
                {},
                {},
            )
        }
        self.assertEqual(
            "Knocks back all monster types (ResultFlags=11)",
            all_no_bypass["Knockback"],
        )

    def test_d2_integer_division_and_step_scaling(self):
        from d2lib.services.skills import SkillAnalyzerService, _eval_d2_calc_expr

        self.assertEqual(1, _eval_d2_calc_expr("min(1+(1/5),5)"))
        self.assertEqual(3, _eval_d2_calc_expr("min(1+(10/5),5)"))
        self.assertEqual(5, _eval_d2_calc_expr("min(1+(20/5),5)"))
        self.assertEqual(5, _eval_d2_calc_expr("min(((1/5)+1)*5,25)"))
        self.assertEqual(15, _eval_d2_calc_expr("min(((10/5)+1)*5,25)"))
        self.assertEqual(25, _eval_d2_calc_expr("min(((20/5)+1)*5,25)"))
        self.assertEqual(0, _eval_d2_calc_expr("min((1/2)*5,50)"))
        self.assertEqual(25, _eval_d2_calc_expr("min((10/2)*5,50)"))
        self.assertEqual(50, _eval_d2_calc_expr("min((20/2)*5,50)"))
        self.assertEqual(5, _eval_d2_calc_expr("(2+10/3)"))
        self.assertEqual(8, _eval_d2_calc_expr("(2+20/3)"))
        # Float operand preserves fractional display division
        self.assertAlmostEqual(14.8, _eval_d2_calc_expr("370/25.0"), places=4)
        self.assertAlmostEqual(3.3333, _eval_d2_calc_expr("10/3.0"), places=3)

        class _StubRepo:
            locale = "enUS"
            canonical_strings = {}

            def get_excel_table(self, name):
                if name == "skills":
                    return [
                        {"skill": "Deadeye", "skilldesc": "deadeye", "charclass": "ama", "Param2": "25"},
                        {"skill": "Cold Arrow", "skilldesc": "coldarrow", "charclass": "ama", "Param1": "100", "Param2": "30"},
                    ]
                if name == "skilldesc":
                    return [
                        {
                            "skilldesc": "deadeye",
                            "descline1": "74",
                            "desctexta1": "StrSkill89",
                            "desccalca1": "min(((lvl/5)+1)*5,par2)",
                            "desccalcb1": "",
                        },
                        {
                            "skilldesc": "coldarrow",
                            "descline1": "36",
                            "desctexta1": "StrSkillColdLengthSingular",
                            "desccalca1": "100 + 30*(lvl - 1)",
                            "desccalcb1": "25",
                        },
                    ]
                return []

            def get_string(self, key):
                return {
                    "strskill89": "+%d%% Faster Run/Walk",
                    "strskillcoldlengthsingular": "Cold Duration: %d seconds",
                }.get(key.lower(), key)

        svc = SkillAnalyzerService(_StubRepo(), self_only=True)
        deadeye = svc._compute_descline_effects(svc.skills["deadeye"], svc.skilldesc["deadeye"], canonical_for_math=True)[0]
        self.assertEqual("5%", deadeye["l1"])
        self.assertEqual("15%", deadeye["l10"])
        self.assertEqual("25%", deadeye["l20"])
        self.assertNotIn("(+0%", deadeye["scaling"])

        cold = svc._compute_descline_effects(svc.skills["cold arrow"], svc.skilldesc["coldarrow"], canonical_for_math=True)[0]
        self.assertEqual("4.00s", cold["l1"])
        self.assertEqual("14.80s", cold["l10"])
        self.assertEqual("26.80s", cold["l20"])


if __name__ == "__main__":
    unittest.main()

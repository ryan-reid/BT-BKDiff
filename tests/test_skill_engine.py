import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from d2lib.skill_engine import (
    FIXED_POINT_SCALE,
    FROZEN_ORB_DEFAULT_ANGLE_STEP,
    FROZEN_ORB_DIRECTIONS,
    HITFLAGS_LEECH,
    HITFLAGS_NO_TRIGGERED_EVENTS,
    LEVEL_BRACKETS,
    PASSTHROUGH_SRVDOFUNCS,
    PERMANENT_DURATION_FRAMES,
    PERMANENT_DURATION_HOURS_DIVISOR,
    PIERCE_MAX_IMPACTS,
    PIERCE_MAX_PIERCES,
    PSRVDOFUNC_ORB,
    PSRVDOFUNC_POISON_CONTAGION,
    PSRVHITFUNC_ALLY_WARCRY,
    PSRVHITFUNC_BOULDER,
    PSRVHITFUNC_BOULDER_EMERGE,
    PSRVHITFUNC_CHAIN,
    PSRVHITFUNC_ORB,
    PSRVHITFUNC_SPLIT,
    RESULTFLAGS_BLOCKS_DMG_EVENT,
    RESULTFLAGS_KNOCKBACK,
    RESULTFLAGS_PULL,
    SRVDOFUNC_ELDRITCH,
    SRVDOFUNC_SMITE,
    SRVDOFUNC_UNINTERRUPTABLE,
    THROW_SRVDOFUNCS,
    cell_value,
    is_disabled_cell,
    lookup_record,
    parse_int,
)


class TestDisabledCell(unittest.TestCase):
    """A leading ``*`` comments out (disables) a cell value in BKDiablo data."""

    def test_star_prefix_is_disabled(self):
        self.assertTrue(is_disabled_cell("*12"))
        self.assertTrue(is_disabled_cell("*"))

    def test_whitespace_tolerated(self):
        self.assertTrue(is_disabled_cell("  *12  "))

    def test_ordinary_values_not_disabled(self):
        self.assertFalse(is_disabled_cell("12"))
        self.assertFalse(is_disabled_cell(""))
        self.assertFalse(is_disabled_cell(None))


class TestParseInt(unittest.TestCase):
    def test_disabled_parses_to_zero_not_default(self):
        # A commented-out SrcDam=*96 must read as 0 (no weapon damage), never as
        # the 128 "full weapon damage" default.
        self.assertEqual(parse_int("*96", 128), 0)
        self.assertEqual(parse_int("*12", 0), 0)

    def test_empty_uses_default(self):
        self.assertEqual(parse_int("", 128), 128)
        self.assertEqual(parse_int("", 0), 0)

    def test_numeric_parsing(self):
        self.assertEqual(parse_int("96", 128), 96)
        self.assertEqual(parse_int("12.5"), 12)
        self.assertEqual(parse_int("-5"), -5)

    def test_non_numeric_uses_default(self):
        self.assertEqual(parse_int("abc", 7), 7)


class TestCellValue(unittest.TestCase):
    def test_strips_and_defaults(self):
        self.assertEqual(cell_value({"a": " x "}, "a"), "x")
        self.assertEqual(cell_value({}, "a"), "")
        self.assertEqual(cell_value(None, "a"), "")

    def test_disabled_value_keeps_star(self):
        # Raw string comparisons must still treat "*12" as distinct from "12".
        self.assertEqual(cell_value({"pSrvHitFunc": "*12"}, "pSrvHitFunc"), "*12")


class TestLookupRecord(unittest.TestCase):
    def test_case_insensitive(self):
        self.assertEqual(lookup_record({"foo": {"id": 1}}, "FOO"), ("foo", {"id": 1}))

    def test_alias_fallback(self):
        self.assertEqual(
            lookup_record({"foo": {"id": 1}}, "BAR", {"bar": "foo"}),
            ("foo", {"id": 1}),
        )

    def test_missing_and_empty(self):
        self.assertEqual(lookup_record({}, "x"), ("x", None))
        self.assertEqual(lookup_record({}, ""), ("", None))


class TestEngineConstants(unittest.TestCase):
    """Regression-lock the engine registry so the numbers cannot drift silently."""

    def test_fixed_point_and_duration(self):
        self.assertEqual(FIXED_POINT_SCALE, 128)
        self.assertEqual(PERMANENT_DURATION_FRAMES, 900000)
        self.assertEqual(PERMANENT_DURATION_HOURS_DIVISOR, 90000)

    def test_pierce_and_orb(self):
        self.assertEqual(PIERCE_MAX_IMPACTS, 5)
        self.assertEqual(PIERCE_MAX_PIERCES, 4)
        self.assertEqual(FROZEN_ORB_DIRECTIONS, 64)
        self.assertEqual(FROZEN_ORB_DEFAULT_ANGLE_STEP, 4)

    def test_level_brackets(self):
        self.assertEqual(LEVEL_BRACKETS, (8, 16, 22, 28))

    def test_flag_bits(self):
        self.assertEqual(RESULTFLAGS_KNOCKBACK, 8)
        self.assertEqual(RESULTFLAGS_BLOCKS_DMG_EVENT, 32)
        self.assertEqual(RESULTFLAGS_PULL, 64)
        self.assertEqual(HITFLAGS_LEECH, 64)
        self.assertEqual(HITFLAGS_NO_TRIGGERED_EVENTS, 128)

    def test_function_ids(self):
        self.assertEqual(SRVDOFUNC_SMITE, "150")
        self.assertEqual(SRVDOFUNC_ELDRITCH, "166")
        self.assertEqual(SRVDOFUNC_UNINTERRUPTABLE, "76")
        self.assertEqual(PSRVHITFUNC_SPLIT, "20")
        self.assertEqual(PSRVHITFUNC_CHAIN, "12")
        self.assertEqual(PSRVHITFUNC_ALLY_WARCRY, "18")
        self.assertEqual(PSRVHITFUNC_ORB, "29")
        self.assertEqual(PSRVHITFUNC_BOULDER, "47")
        self.assertEqual(PSRVHITFUNC_BOULDER_EMERGE, "48")
        self.assertEqual(PSRVDOFUNC_ORB, "15")
        self.assertEqual(PSRVDOFUNC_POISON_CONTAGION, "30")
        self.assertEqual(THROW_SRVDOFUNCS, {"3", "5", "74"})
        self.assertEqual(PASSTHROUGH_SRVDOFUNCS, {"", "0", "8", "19", "73", "154"})


if __name__ == "__main__":
    unittest.main()

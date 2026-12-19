"""Pre-resistance skill damage estimates straight from the skill table.

The math mirrors D2MOO (ThePhrozenKeep/D2MOO) D2Common skill damage:

* ``SKILLS_CalculateDamageBonusByLevel`` (D2Skills.cpp) — per-level damage
  increments step through bands at levels 8/16/22/28.
* ``SKILLS_GetMinElemDamage`` / ``SKILLS_GetMaxElemDamage`` — elemental
  damage is ``(EMin + level bonus) << HitShift``, then the synergy bonus
  (``EDmgSymPerCalc``) is applied with ``DATATBLS_ApplyRatio(x, bonus, 100)``,
  then displayed as ``value >> 8`` (8.8 fixed point).
* ``SKILLS_GetMinPhysDamage`` / ``SKILLS_GetMaxPhysDamage`` — physical damage
  applies the synergy *before* the ``<< HitShift``.

Values are returned in display units (already ``>> 8``). Gear and mastery
investment are treated as zero; synergy hard points are either each skill's
``maxlvl`` cap (preset "max") or zero (preset "none").
"""

from __future__ import annotations

import ast
import operator
import re
from typing import Any, Dict, List, Optional

from d2lib.repository import normalize_d2_value
from d2lib.skill_engine import LEVEL_BRACKETS


ELEMENTS = {
    "fire": "Fire",
    "ltng": "Lightning",
    "cold": "Cold",
    "frze": "Cold",
    "mag": "Magic",
    "phys": "Physical",
}

SKILL_VALUE = re.compile(r"\bskill\('([^']+)'\.([a-z0-9]+)\)", re.I)
MAGIC_MASTERY = re.compile(r"\bstat\('passive_mag_mastery'\.accr\)", re.I)

# D2R skills.txt "lnXY" linear shorthand → (base Param, per-level Param).
# The two-digit codes for Params 9+ are 91→(9,10), 21→(11,12), 43→(13,14),
# 65→(15,16), 87→(17,18), 92→(19,20).
LINEAR_PARAMETERS = {
    "ln12": (1, 2), "ln34": (3, 4), "ln56": (5, 6), "ln78": (7, 8),
    "ln91": (9, 10), "ln21": (11, 12), "ln43": (13, 14), "ln65": (15, 16),
    "ln87": (17, 18), "ln92": (19, 20),
}


def _divide(numerator: int, denominator: int) -> int:
    """C-style integer division (truncation toward zero), like D2MOO's calc."""
    if denominator == 0:
        raise ZeroDivisionError
    result = abs(numerator) // abs(denominator)
    return -result if (numerator < 0) != (denominator < 0) else result


def _evaluate(node: ast.AST, inputs: Dict[str, int]) -> int:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.Name) and node.id in inputs:
        return inputs[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        result = _evaluate(node.operand, inputs)
        return -result if isinstance(node.op, ast.USub) else result
    if isinstance(node, ast.BinOp):
        operation = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: _divide,
        }.get(type(node.op))
        if operation:
            return operation(_evaluate(node.left, inputs), _evaluate(node.right, inputs))
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"min", "max"}
        and len(node.args) == 2
        and not node.keywords
    ):
        operation = min if node.func.id == "min" else max
        return operation(*(_evaluate(arg, inputs) for arg in node.args))
    raise ValueError("Unsupported damage expression")


def _integer(row: Dict[str, Any], field: str) -> int:
    return int(normalize_d2_value(row.get(field)) or 0)


def _formula_inputs(row: Dict[str, Any], level: int) -> Dict[str, int]:
    inputs: Dict[str, int] = {"lvl": level, "blvl": level}
    parameters = {index: _integer(row, f"Param{index}") for index in range(1, 21)}
    # par1..par9 for Param1..9, pa10..pa20 for Param10..20 — matches the mod's
    # actual calc tokens (e.g. "par8", "par9", "pa10").
    for index, value in parameters.items():
        inputs[f"{'par' if index < 10 else 'pa'}{index}"] = value
    for symbol, (base, increment) in LINEAR_PARAMETERS.items():
        inputs[symbol] = parameters[base] + (level - 1) * parameters[increment] if level else 0
    return inputs


def _synergy(formula: str, row: Dict[str, Any], skills: Dict[str, Dict[str, Any]], level: int, max_synergies: bool) -> int:
    inputs = _formula_inputs(row, level)

    def skill_value(match: re.Match) -> str:
        key = match.group(1).casefold()
        symbol = match.group(2).lower()
        if key == str(row.get("skill", "")).casefold():
            return str(inputs[symbol])
        other = skills.get(key, {})
        cap = _integer(other, "maxlvl")
        if cap < 1 or str(other.get("charclass", "")).casefold() != str(row.get("charclass", "")).casefold():
            raise ValueError("Missing or unavailable synergy skill")
        # A synergy reference reads the other skill's base level (blvl), which
        # is the hard points invested there: its cap for "max", zero for "none".
        return str(_formula_inputs(other, cap if max_synergies else 0)[symbol])

    formula = SKILL_VALUE.sub(skill_value, formula)
    # The preview has no gear or mastery investment.
    formula = MAGIC_MASTERY.sub("0", formula)
    return _evaluate(ast.parse(formula.lower(), mode="eval").body, inputs)


def _scaled(level: int, base: int, increments: List[int]) -> int:
    previous = 1
    for boundary, increment in zip((*LEVEL_BRACKETS, level), increments):
        base += max(0, min(level, boundary) - previous) * increment
        previous = boundary
    return base


def skill_damage_preview(skill: Optional[Dict[str, Any]], skills: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Build per-level damage for the two synergy presets used by the static wiki."""
    if not skill:
        return None
    try:
        cap = _integer(skill, "maxlvl")
        shift = _integer(skill, "HitShift")
        if not 1 <= cap <= 99 or not 0 <= shift <= 8:
            return None
    except ValueError:
        return None

    components: List[Dict[str, Any]] = []
    omitted: List[str] = []
    for code, label, minimum, maximum, min_levels, max_levels, formula_field, elemental in (
        ("phys", "Physical", "MinDam", "MaxDam", "MinLevDam", "MaxLevDam", "DmgSymPerCalc", False),
        (str(skill.get("EType")), ELEMENTS.get(str(skill.get("EType"))), "EMin", "EMax", "EMinLev", "EMaxLev", "EDmgSymPerCalc", True),
    ):
        try:
            ranges = [
                (_integer(skill, field), [_integer(skill, f"{prefix}{i}") for i in range(1, 6)])
                for field, prefix in ((minimum, min_levels), (maximum, max_levels))
            ]
            if not all(base or any(increments) for base, increments in ranges):
                continue
            if not label or (not elemental and skill.get("kick") == "1"):
                raise ValueError("Damage requires a different calculation")
            formula = normalize_d2_value(skill.get(formula_field))
            presets: Dict[str, List[List[int]]] = {}
            for preset, max_synergies in (("max", True), ("none", False)):
                results: List[List[int]] = []
                for level in range(1, cap + 1):
                    bonus = _synergy(formula, skill, skills, level, max_synergies) if formula else 0
                    values: List[int] = []
                    for index, (base, increments) in enumerate(ranges):
                        damage = _scaled(level, base, increments)
                        if elemental:
                            damage <<= shift
                        # Elemental min damage only gets the synergy bonus when it
                        # has a non-trivial value (D2MOO: nDamage > 256 || EMinLev[0]).
                        if not elemental or index == 1 or damage > 256 or increments[0]:
                            damage += _divide(damage * bonus, 100)
                        if not elemental:
                            damage <<= shift
                        values.append(damage >> 8)
                    results.append(values)
                presets[preset] = results
            components.append({"label": label, "code": code, "presets": presets})
        except (ValueError, SyntaxError, ZeroDivisionError, ArithmeticError, KeyError):
            omitted.append(label or {"pois": "Poison", "burn": "Burn"}.get(str(skill.get("EType")), "Elemental"))
    if not components and not omitted:
        return None
    return {"cap": cap, "components": components, "omitted": omitted}

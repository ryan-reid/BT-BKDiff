"""Shared Diablo II numeric conversions and constants.

Single source of truth for bitrate, frame-rate, HitShift/ValShift scaling, and
D2R parameter-pair parsing. Import from here instead of re-deriving these
numbers in individual services.
"""

from __future__ import annotations

from typing import Optional, Tuple

# 1 point of damage = 256 bits; poison/damage bitrates are stored in 1/256 units.
POISON_BITRATE_DIVISOR = 256
# The game engine runs at 25 frames per second.
FRAMES_PER_SECOND = 25


def calculate_poison_damage_total(bitrate: float, frames: int) -> float:
    """Convert raw D2 poison bitrate (1/256 per frame) over `frames` into total damage."""
    if frames <= 0:
        return float(bitrate)
    return (float(bitrate) * int(frames)) / POISON_BITRATE_DIVISOR


def round_poison_damage_total(bitrate: int, frames: int) -> int:
    """Round D2 poison bitrate * frames / 256 to displayed total poison damage."""
    if frames <= 0:
        return int(bitrate)
    total = (int(bitrate) * int(frames) + (POISON_BITRATE_DIVISOR // 2)) // POISON_BITRATE_DIVISOR
    if bitrate > 0 and total == 0:
        return 1
    return total


def format_poison_duration_seconds(frames: int) -> str:
    """Format poison duration frames (25 frames/sec) as displayed seconds."""
    if frames >= FRAMES_PER_SECOND:
        return str(frames // FRAMES_PER_SECOND)
    seconds = frames / FRAMES_PER_SECOND
    return f"{seconds:.3f}".rstrip("0").rstrip(".") or "0"


def apply_hitshift(value: float, hit_shift: int) -> float:
    """Apply a D2 HitShift/ValShift scaling (multiply by 2**shift)."""
    return float(value) * (2.0 ** int(hit_shift))


def parse_param_pair(digits: str) -> Tuple[int, int]:
    """Resolve D2 skills.txt two-digit Param pair encoding (D2R 91->9/10 and 21->11/12)."""
    clean = str(digits or "").strip()
    if clean == "91":
        return (9, 10)
    if clean == "21":
        return (11, 12)
    if len(clean) >= 2:
        return (int(clean[0]), int(clean[1:]))
    return (0, 0)


def _c_div(numerator: int, denominator: int) -> int:
    """Integer division truncating toward zero, as in C."""
    q = abs(numerator) // abs(denominator)
    return q if (numerator >= 0) == (denominator > 0) else -q


def diminishing_return(level: int, start: int, cap: int) -> int:
    """D2 diminishing-returns formula (D2Common_11033), capped at ``cap``.

    ``start + (cap - start) * (110 * level / (level + 6)) / 100`` in integer
    arithmetic, matching the game's C code (the intermediate division is done
    before multiplying by ``cap - start``).
    """
    start = int(start)
    cap = int(cap)
    inner = _c_div(110 * int(level), int(level) + 6)
    value = start + _c_div((cap - start) * inner, 100)
    # The game clamps only from above (D2Common_11033), so a decreasing curve
    # (cap < start) evaluates to ``cap``, exactly as in game.
    return value if value <= cap else cap


def calculate_dynamic_ctc_skill_level_range(
    drop_level: int,
    skill_reqlevel: int,
    *,
    max_ilvl: int = 99,
    max_skill_level: int = 20,
) -> Tuple[int, int]:
    """Return ``(min_slvl, max_slvl)`` for D2 ``func 11`` dynamic CTC procs (``max == 0``).

    Matches D2 1.10+ ``PROPERTIES_AssignFunc11``: when ``max == 0``, the spawned
    skill level scales with item level as ``(ilvl - reqlevel) // 4 + 1``, clamped
    between ``1`` and ``max_skill_level`` (20).
    """
    lo = min(max_skill_level, max(1, (int(drop_level) - int(skill_reqlevel)) // 4 + 1))
    hi = min(max_skill_level, max(1, (int(max_ilvl) - int(skill_reqlevel)) // 4 + 1))
    return (lo, hi) if lo <= hi else (hi, lo)


def calculate_rolled_armor_defense(
    base_minac: int,
    base_maxac: int,
    *,
    ed_min: int = 0,
    ed_max: int = 0,
    plus_ac_min: int = 0,
    plus_ac_max: int = 0,
    ethereal: bool = False,
) -> Optional[Tuple[int, int]]:
    """Return rolled ``(min_def, max_def)`` for armor following D2MOO rules.

    When an item has non-zero ``% Enhanced Defense`` (``ac%``), D2 fixes the
    base armor class at ``maxac + 1`` before applying ethereal (``* 1.5``),
    ``%ED``, and flat ``+Defense`` (``ac``).
    """
    b_min = int(base_minac)
    b_max = int(base_maxac)
    if b_min <= 0 and b_max <= 0:
        return None
    if ed_min != 0 or ed_max != 0:
        raw_lo = raw_hi = b_max + 1
    else:
        raw_lo, raw_hi = (b_min, b_max) if b_min <= b_max else (b_max, b_min)
    if ethereal:
        raw_lo = (raw_lo * 150) // 100
        raw_hi = (raw_hi * 150) // 100
    ed_lo, ed_hi = (int(ed_min), int(ed_max)) if int(ed_min) <= int(ed_max) else (int(ed_max), int(ed_min))
    ac_lo, ac_hi = (int(plus_ac_min), int(plus_ac_max)) if int(plus_ac_min) <= int(plus_ac_max) else (int(plus_ac_max), int(plus_ac_min))
    out_lo = max(0, (raw_lo * (100 + ed_lo)) // 100 + ac_lo)
    out_hi = max(0, (raw_hi * (100 + ed_hi)) // 100 + ac_hi)
    return (out_lo, out_hi) if out_lo <= out_hi else (out_hi, out_lo)


def calculate_rolled_weapon_damage(
    base_min: int,
    base_max: int,
    *,
    ed_min: int = 0,
    ed_max: int = 0,
    flat_min_lo: int = 0,
    flat_min_hi: int = 0,
    flat_max_lo: int = 0,
    flat_max_hi: int = 0,
    ethereal: bool = False,
) -> Optional[Tuple[Tuple[int, int], Tuple[int, int]]]:
    """Return ``((min_lo, min_hi), (max_lo, max_hi))`` rolled weapon damage per D2MOO.

    Ethereal (``* 1.5`` floored) applies to base weapon damage prior to ``dmg%``,
    and flat ``dmg-min`` / ``dmg-max`` / ``dmg-norm`` add afterward.
    """
    raw_min = int(base_min)
    raw_max = int(base_max)
    if raw_min <= 0 and raw_max <= 0:
        return None
    b_min = (raw_min * 150) // 100 if ethereal else raw_min
    b_max = (raw_max * 150) // 100 if ethereal else raw_max
    ed_lo, ed_hi = (int(ed_min), int(ed_max)) if int(ed_min) <= int(ed_max) else (int(ed_max), int(ed_min))
    fmin_lo, fmin_hi = (int(flat_min_lo), int(flat_min_hi)) if int(flat_min_lo) <= int(flat_min_hi) else (int(flat_min_hi), int(flat_min_lo))
    fmax_lo, fmax_hi = (int(flat_max_lo), int(flat_max_hi)) if int(flat_max_lo) <= int(flat_max_hi) else (int(flat_max_hi), int(flat_max_lo))
    min_lo = max(0, (b_min * (100 + ed_lo)) // 100 + fmin_lo)
    min_hi = max(0, (b_min * (100 + ed_hi)) // 100 + fmin_hi)
    max_lo = max(0, (b_max * (100 + ed_lo)) // 100 + fmax_lo)
    max_hi = max(0, (b_max * (100 + ed_hi)) // 100 + fmax_hi)
    return (
        (min_lo, min_hi) if min_lo <= min_hi else (min_hi, min_lo),
        (max_lo, max_hi) if max_lo <= max_hi else (max_hi, max_lo),
    )


def calculate_rolled_requirement(
    base_req: int,
    *,
    ease_min: int = 0,
    ease_max: int = 0,
    ethereal: bool = False,
) -> Tuple[int, int]:
    """Return rolled ``(min_req, max_req)`` after ``ease`` (% requirements) and ethereal.

    Matches D2MOO ``ITEMS_CheckRequirements``: the % bonus is taken from the
    *base* requirement with C (truncate-toward-zero) division, and the
    ethereal -10 is applied afterwards. Negative results display as 0.
    """
    base = int(base_req)
    if base <= 0:
        return (0, 0)
    eth_delta = -10 if ethereal else 0

    def _rolled(ease: int) -> int:
        return max(0, base + _c_div(base * int(ease), 100) + eth_delta)

    r1 = _rolled(ease_min)
    r2 = _rolled(ease_max)
    return (r1, r2) if r1 <= r2 else (r2, r1)


def calculate_shield_block(
    base_block: int,
    block_factor: int,
    *,
    bonus_block: int = 0,
) -> int:
    """Return D2 shield Chance to Block capped at 75% (``base + CharStats.BlockFactor + bonus``)."""
    return min(75, max(0, int(base_block) + int(block_factor) + int(bonus_block)))


def calculate_dynamic_charged_skill_range(
    raw_charges: int,
    raw_level: int,
) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """Return ``((lvl_lo, lvl_hi), (chg_lo, chg_hi))`` per D2MOO ``ITEMS_SetItemChargedSkill`` (func 19).

    In ``magicprefix.txt`` and ``magicsuffix.txt``, negative values denote dynamic
    skill level range ``1..abs(raw_level)`` and level-scaled charge count
    ``abs(raw_charges) + (abs(raw_charges) * sLvl) // 8``.
    """
    lvl_i = int(raw_level)
    chg_i = int(raw_charges)
    if lvl_i < 0:
        lvl_lo, lvl_hi = 1, abs(lvl_i)
    elif lvl_i == 0:
        lvl_lo = lvl_hi = 1
    else:
        lvl_lo = lvl_hi = lvl_i

    if chg_i < 0:
        base = abs(chg_i)
        chg_lo = base + (base * lvl_lo) // 8
        chg_hi = base + (base * lvl_hi) // 8
    else:
        chg_lo = chg_hi = max(0, chg_i)
    return (lvl_lo, lvl_hi), (chg_lo, chg_hi)
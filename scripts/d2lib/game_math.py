"""Shared Diablo II numeric conversions and constants.

Single source of truth for bitrate, frame-rate, HitShift/ValShift scaling, and
D2R parameter-pair parsing. Import from here instead of re-deriving these
numbers in individual services.
"""

from __future__ import annotations

from typing import Tuple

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


def diminishing_return(level: int, start: int, cap: int) -> int:
    """D2 diminishing-returns formula (D2Common_11033), capped at ``cap``.

    ``start + (cap - start) * (110 * level / (level + 6)) / 100`` in integer
    arithmetic, matching the game's C code (the intermediate division is done
    before multiplying by ``cap - start``).
    """
    start = int(start)
    cap = int(cap)
    inner = (110 * int(level)) // (int(level) + 6)
    value = start + ((cap - start) * inner) // 100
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

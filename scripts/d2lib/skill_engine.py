"""Engine function IDs and game constants shared by the skill services.

Diablo II reads most skill behavior from ``skills.txt`` / ``missiles.txt``, but
the *meaning* of several numeric cells is baked into the game binary: a
``srvdofunc`` / ``pSrvHitFunc`` / ``pSrvDoFunc`` / ``pSrvDmgFunc`` id dispatches
to a specific engine routine, and ``ResultFlags`` / ``HitFlags`` bits gate fixed
behaviors. Those ids and bits cannot be recovered from the spreadsheets, so they
live here as named constants — a single registry with a source citation instead
of magic string/number literals scattered across ``skill_procs.py`` and
``skill_mechanics.py``.

Sources (see also ``.agents/skills/d2-data-specialist``):
- D2MOO (ThePhrozenKeep/D2MOO), decompiled 1.10f server logic:
  ``D2Game/src/SKILLS`` dispatches ``srvdofunc``;
  ``D2Game/src/MISSILES/MissMode.cpp`` dispatches ``pSrvHitFunc`` /
  ``pSrvDoFunc`` / ``pSrvDmgFunc``; ``D2Game/src/UNIT/SUnitDmg.cpp`` evaluates
  ``ResultFlags`` / ``HitFlags`` and weapon ``SrcDam`` scaling.
- D2R-RotW-DataGuide (ThePhrozenKeep/D2R-RotW-DataGuide) for column meanings,
  e.g. ``SrcDam``/``SrcDamage`` are weapon-damage ratios in 128ths.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Tuple

# --------------------------------------------------------------------------
# Cell-value convention: a leading ``*`` disables (comments out) a cell.
# BKDiablo follows the D2 txt-modding convention of prefixing a value with ``*``
# to turn it off — e.g. ``pSrvHitFunc='*12'`` on Royal Strike's chain-lightning
# missile. The game ignores such cells; the skill services must read them as
# "off", never as the number that follows the ``*``.
# --------------------------------------------------------------------------

DISABLED_CELL_PREFIX = "*"


def is_disabled_cell(value: Any) -> bool:
    """Return True when ``value`` is a ``*``-prefixed (disabled) cell."""
    return str(value or "").strip().startswith(DISABLED_CELL_PREFIX)


def cell_value(row: Optional[Mapping[str, Any]], field: str) -> str:
    """Return a stripped string cell value; disabled cells keep their ``*``."""
    return str((row or {}).get(field, "") or "").strip()


def parse_int(raw: Any, default: int = 0) -> int:
    """Parse an integer cell; a ``*``-prefixed (disabled) cell parses to ``0``.

    Matches D2's ``atoi("*...") == 0`` behavior rather than falling back to a
    contextual non-zero default (callers whose engine rule treats ``0`` itself
    as a fallback — such as ``skills.txt`` ``SrcDam=0 -> 128`` in ``SUnitDmg``
    — apply ``or FIXED_POINT_SCALE`` explicitly).
    """
    text = str(raw or "").strip()
    if is_disabled_cell(text):
        return 0
    if not text:
        return default
    try:
        return int(float(text))
    except (ValueError, TypeError):
        return default


def lookup_record(
    table: Mapping[str, Mapping[str, Any]],
    requested: str,
    aliases: Optional[Mapping[str, str]] = None,
) -> Tuple[str, Optional[Mapping[str, Any]]]:
    """Case-insensitive table lookup with an optional alias map."""
    key = str(requested or "").strip().lower()
    if not key:
        return "", None
    if key not in table and aliases:
        key = aliases.get(key, key)
    return key, table.get(key)


# --------------------------------------------------------------------------
# srvdofunc: server "do function" id from skills.txt (D2Game SKILLS dispatch).
# --------------------------------------------------------------------------

# Player-attack functions that produce a melee damage event (on striking / on
# attack / on kill) and can carry melee splash.
MELEE_SRVDOFUNCS = frozenset({
    "1", "2", "7", "9", "11", "13", "14", "32", "34", "35",
    "42", "46", "50", "52", "64", "67", "70", "78", "79",
    "120", "121", "122", "150", "164",
})
# Melee functions whose melee_splash / on-striking event fires only on the
# initial weapon hit, not on any secondary bolts/nova it spawns.
INITIAL_MELEE_ONLY_SRVDOFUNCS = frozenset({"11", "14", "50", "121"})
# Missile-emitting functions evaluated through their primary missile row.
MISSILE_SRVDOFUNCS = frozenset({"", "0", "3", "5", "8", "10", "12", "22", "48", "74"})
# Thrown-weapon functions (carry the thrown weapon's damage on striking).
THROW_SRVDOFUNCS = frozenset({"3", "5", "74"})
# Projectile / beam functions evaluated for straight pass-through delivery
# when CollideKill != 1 and CollideType == 3.
PASSTHROUGH_SRVDOFUNCS = frozenset({"", "0", "8", "19", "73", "154"})
# RotW/BKDiablo custom functions whose proc behavior is not yet engine-verified
# (D2MOO 1.10f predates them). Populate as each is confirmed.
UNVERIFIED_ROTW_SRVDOFUNCS: frozenset[str] = frozenset()
# Functions that spawn a minion or trap (their kills belong to the pet, not the
# player).
MINION_TRAP_SRVDOFUNCS = frozenset({
    "16", "31", "44", "45", "49", "56", "57", "58", "114", "115", "119", "144",
})
# Decoy / wall functions (no kill credit).
DECOY_WALL_SRVDOFUNCS = frozenset({"15", "60", "62"})
# Functions that never generate a kill event (buffs, curses, teleports, etc.).
NON_KILLING_SRVDOFUNCS = frozenset({
    "6", "25", "27", "30", "47", "59", "61", "65", "69", "71",
    "72", "75", "77", "82", "116", "155", "157", "158", "159", "161",
})

# Individual srvdofunc ids referenced by name elsewhere.
SRVDOFUNC_JAB = "7"               # 3 fixed strikes per attack
SRVDOFUNC_FAN = "8"               # multi-projectile fan (calc1 = projectile count)
SRVDOFUNC_CHARGED_STRIKE = "11"   # melee hit + charged bolt burst
SRVDOFUNC_STRAFE = "12"           # auto-targeted bow volley
SRVDOFUNC_LIGHTNING_STRIKE = "14" # melee hit + chain lightning
SRVDOFUNC_COLD_ARMOR = "18"       # retaliation (cold EMin/EMax) or buff otherwise
SRVDOFUNC_STATIC_FIELD = "20"     # percentage life reduction; cannot kill
SRVDOFUNC_NOVA = "22"             # expanding nova ring
SRVDOFUNC_WEAPON_BUFF = "23"      # enchant/self-buff state setter (passiveitype checks weapon buffs)
SRVDOFUNC_BLADE_FURY = "48"       # blade fragment missile
SRVDOFUNC_BLADE_SHIELD = "54"     # damage event blocked by ResultFlags=32
SRVDOFUNC_CORPSE_EXPLOSION = "55" # player-scored kill on explosion
SRVDOFUNC_UNINTERRUPTABLE = "76"  # Whirlwind (STATE_UNINTERRUPTABLE)
SRVDOFUNC_REDEMPTION = "82"       # corpse-consuming aura pulse
SRVDOFUNC_RABIES = "121"          # melee hit + poison contagion
SRVDOFUNC_ARMAGEDDON = "124"      # periodic Hurricane / Armageddon storm
SRVDOFUNC_HYDRA = "144"           # spawns 3 head pets per cast
SRVDOFUNC_SMITE = "150"           # always hits, shield damage, unblockable
SRVDOFUNC_CLEAVE = "164"          # melee cleave arc (calc5/calc6)
SRVDOFUNC_ELDRITCH = "166"        # RotW multi-hit / warp / echo strike

# --------------------------------------------------------------------------
# pSrvHitFunc / pSrvDoFunc: per-missile function ids from missiles.txt
# (D2Game/src/MISSILES/MissMode.cpp dispatch).
# --------------------------------------------------------------------------

# pSrvHitFunc — what a missile does when it hits a target.
PSRVHITFUNC_POISON_CLOUD = "2"        # trailing poison cloud
PSRVHITFUNC_EXPLOSION = "4"           # area explosion on impact
PSRVHITFUNC_NOVA = "5"                # on-hit nova ring (HitSubMissile1)
PSRVHITFUNC_FULL_DAMAGE_TARGETS = "7" # Holy Bolt-style target filter (sHitPar2)
PSRVHITFUNC_FIRE_PATCH = "9"          # lingering fire patch
PSRVHITFUNC_CHAIN = "12"              # chain lightning bounce
PSRVHITFUNC_IMPACT_DELAY = "14"       # meteor-style delayed impact
PSRVHITFUNC_ALLY_WARCRY = "18"        # SrvHit18 ally-buff wave (NextDelay omitted in UI as non-damaging)
PSRVHITFUNC_SPLIT = "20"              # split into bolts / pierce-chain (Lightning Fury)
PSRVHITFUNC_AREA_BOLTS = "22"         # release area bolts (Fist of the Heavens)
PSRVHITFUNC_ORB = "29"                # Frozen Orb expiry burst (SrvHit29_FrozenOrb)
PSRVHITFUNC_LINGERING_CLOUD = "41"    # lingering damage cloud
PSRVHITFUNC_BOULDER = "47"            # SrvHit47_MoltenBoulder (rolling boulder impact)
PSRVHITFUNC_BOULDER_EMERGE = "48"     # SrvHit48_MoltenBoulderEmerge (initial emerging projectile)

# pSrvDoFunc — per-frame "do" behavior of a missile.
PSRVDOFUNC_NORMAL = "1"             # standard projectile damage / pass-through
PSRVDOFUNC_POISON_TRAIL = "2"       # trail a poison cloud
PSRVDOFUNC_ORB = "15"               # orb that sprays shards in flight
PSRVDOFUNC_POISON_CONTAGION = "30"  # periodic poison spread (Rabies)

# --------------------------------------------------------------------------
# ResultFlags / HitFlags bit masks (D2Game/src/UNIT/SUnitDmg.cpp; the skill
# proc classifier evaluates them against D2MOO's damage-event code).
# --------------------------------------------------------------------------

RESULTFLAGS_KNOCKBACK = 8            # built-in knockback (Undead bypass on Sanctuary)
RESULTFLAGS_BLOCKS_DMG_EVENT = 32    # suppresses on-striking / on-kill events
RESULTFLAGS_PULL = 64                # pulls enemies toward center

HITFLAGS_FORCE_SRC_EVENT = 32        # force a source-damage event
HITFLAGS_LEECH = 64                  # magic damage feeds Life & Mana Steal
HITFLAGS_NO_TRIGGERED_EVENTS = 128   # blocks Chance-to-Cast triggered events

# --------------------------------------------------------------------------
# Game constants used to format skill mechanics (see D2MOO / DataGuide).
# --------------------------------------------------------------------------

# Weapon-damage ratio stored in 128ths (SrcDam / SrcDamage / SrcMissDmg).
FIXED_POINT_SCALE = 128
# "Permanent" buff duration in frames (D2 aura / shout convention).
PERMANENT_DURATION_FRAMES = 900000
# Frames -> hours divisor for the "~11.1h" permanent-duration note.
PERMANENT_DURATION_HOURS_DIVISOR = 90000
# A piercing missile hits at most this many times (impact + pierces).
PIERCE_MAX_IMPACTS = 5
PIERCE_MAX_PIERCES = PIERCE_MAX_IMPACTS - 1
# Frozen Orb: SrvHit29_FrozenOrb iterates a 64-entry radial direction table
# (xOffsets[64] / yOffsets[64]) with angular step ``max(sHitPar1, 1)``
# (default 4); total expiry bolts = 64 // step.
FROZEN_ORB_DIRECTIONS = 64
FROZEN_ORB_DEFAULT_ANGLE_STEP = 4
# Jab always performs 3 strikes per attack (engine-hardcoded).
JAB_STRIKES = 3
# Hydra spawns 3 head pets per cast against petmax.
HYDRA_HEADS_PER_CAST = 3
# Per-level damage/effect increments step through these level breakpoints.
LEVEL_BRACKETS = (8, 16, 22, 28)

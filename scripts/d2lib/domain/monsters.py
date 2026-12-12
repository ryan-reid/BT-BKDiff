"""Pure Business layer for Bestiary / Monster scaling and baseline comparison.

Accepts :class:`~d2lib.data.monsters.MonstersTablesRecord` inputs and emits a
locale-neutral JSON-serializable report. Zero ``repo``, zero ``locale``, and
zero localized prose or display glyphs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from d2lib.data.monsters import (
    MONSTER_TRACKED_DIFF_COLUMNS,
    MonsterLevelScalingRecord,
    MonsterRecord,
    MonstersTablesRecord,
)


def scale_monster_hp(
    min_val: Optional[int],
    max_val: Optional[int],
    level: int,
    no_ratio: bool,
    monlvl_mult: Optional[int],
) -> Optional[Dict[str, int]]:
    """Compute scaled monster HP bounds using ``monlvl`` multipliers."""
    if min_val is None and max_val is None:
        return None
    lo = max_val if min_val is None else min_val
    hi = min_val if max_val is None else max_val
    assert lo is not None and hi is not None

    if not no_ratio and level > 0 and monlvl_mult is not None and monlvl_mult > 0:
        lo = (lo * monlvl_mult) // 100
        hi = (hi * monlvl_mult) // 100

    return {"min": lo, "max": hi}


def _row_changed(cur_norm: Dict[str, str], old_norm: Dict[str, str]) -> bool:
    for col in set(cur_norm) | set(old_norm):
        if cur_norm.get(col, "") != old_norm.get(col, ""):
            return True
    return False


def _changed_tracked_fields(cur_rec: MonsterRecord, old_rec: Optional[MonsterRecord]) -> List[str]:
    if old_rec is None:
        return []
    cur_tracked = cur_rec.tracked_dict()
    old_tracked = old_rec.tracked_dict()
    return [
        col
        for col in MONSTER_TRACKED_DIFF_COLUMNS
        if cur_tracked.get(col, "") != old_tracked.get(col, "")
    ]


@dataclass(frozen=True)
class BestiaryComparisonReport:
    """Complete locale-neutral domain output for the Bestiary / Monsters slice."""

    schema_version: int
    summary: Dict[str, int]
    string_keys: Tuple[str, ...]
    immunity_codes: Tuple[str, ...]
    monsters: Tuple[Dict[str, Any], ...]

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serializable locale-neutral dictionary."""
        return {
            "schema_version": self.schema_version,
            "summary": dict(self.summary),
            "string_keys": list(self.string_keys),
            "immunity_codes": list(self.immunity_codes),
            "monsters": list(self.monsters),
        }


def compare_monsters(
    current: MonstersTablesRecord,
    baseline: Optional[MonstersTablesRecord] = None,
) -> BestiaryComparisonReport:
    """Analyze spawnable/boss monsters, Hell immunities, HP scaling, and diffs."""
    monlvl_by_level: Dict[int, MonsterLevelScalingRecord] = {
        rec.level: rec for rec in current.monlvl
    }
    max_monlvl = max(monlvl_by_level) if monlvl_by_level else 0

    has_baseline = baseline is not None and len(baseline.monsters) > 0
    baseline_by_id: Dict[str, MonsterRecord] = (
        {rec.monster_id: rec for rec in baseline.monsters}
        if has_baseline and baseline is not None
        else {}
    )

    monsters_out: List[Dict[str, Any]] = []
    string_key_set: set[str] = set()
    immunity_code_set: set[str] = set()
    added_count = 0
    modified_count = 0
    unchanged_count = 0
    boss_count = 0

    for rec in current.monsters:
        if not rec.spawn_area_keys and not rec.is_boss:
            continue

        lvl_norm_row = (
            monlvl_by_level.get(rec.level_norm) or monlvl_by_level.get(min(rec.level_norm, max_monlvl))
            if monlvl_by_level and rec.level_norm > 0
            else None
        )
        lvl_nm_row = (
            monlvl_by_level.get(rec.level_nm) or monlvl_by_level.get(min(rec.level_nm, max_monlvl))
            if monlvl_by_level and rec.level_nm > 0
            else None
        )
        lvl_hell_row = (
            monlvl_by_level.get(rec.level_hell) or monlvl_by_level.get(min(rec.level_hell, max_monlvl))
            if monlvl_by_level and rec.level_hell > 0
            else None
        )

        hp_norm = scale_monster_hp(
            rec.min_hp_norm,
            rec.max_hp_norm,
            rec.level_norm,
            rec.no_ratio,
            lvl_norm_row.hp_norm_mult if lvl_norm_row is not None else None,
        )
        hp_nm = scale_monster_hp(
            rec.min_hp_nm,
            rec.max_hp_nm,
            rec.level_nm,
            rec.no_ratio,
            lvl_nm_row.hp_nm_mult if lvl_nm_row is not None else None,
        )
        hp_hell = scale_monster_hp(
            rec.min_hp_hell,
            rec.max_hp_hell,
            rec.level_hell,
            rec.no_ratio,
            lvl_hell_row.hp_hell_mult if lvl_hell_row is not None else None,
        )

        resists_hell = rec.resists_dict()
        immunities_hell = [code for code, val in rec.resists_hell if val >= 100]
        immunity_code_set.update(immunities_hell)

        if rec.name_key:
            string_key_set.add(rec.name_key)
        sorted_area_keys = sorted(rec.spawn_area_keys, key=lambda key: key.casefold())
        string_key_set.update(k for k in sorted_area_keys if k)

        if not has_baseline:
            status = "unchanged"
            changed_fields: List[str] = []
        else:
            old_rec = baseline_by_id.get(rec.monster_id)
            if old_rec is None:
                status = "added"
                changed_fields = []
            elif _row_changed(rec.normalized_row_dict(), old_rec.normalized_row_dict()):
                status = "modified"
                changed_fields = _changed_tracked_fields(rec, old_rec)
            else:
                status = "unchanged"
                changed_fields = []

        if status == "added":
            added_count += 1
        elif status == "modified":
            modified_count += 1
        else:
            unchanged_count += 1
        if rec.is_boss:
            boss_count += 1

        monsters_out.append(
            {
                "id": rec.monster_id,
                "name_key": rec.name_key,
                "is_boss": rec.is_boss,
                "level_norm": rec.level_norm,
                "level_nm": rec.level_nm,
                "level_hell": rec.level_hell,
                "hp_norm": hp_norm,
                "hp_nm": hp_nm,
                "hp_hell": hp_hell,
                "resists_hell": resists_hell,
                "immunities_hell": immunities_hell,
                "spawn_area_keys": sorted_area_keys,
                "status": status,
                "changed_fields": changed_fields,
            }
        )

    monsters_out.sort(key=lambda m: (m["name_key"].casefold(), m["id"].casefold()))

    return BestiaryComparisonReport(
        schema_version=1,
        summary={
            "total": len(monsters_out),
            "added": added_count,
            "modified": modified_count,
            "unchanged": unchanged_count,
            "bosses": boss_count,
        },
        string_keys=tuple(sorted(string_key_set)),
        immunity_codes=tuple(sorted(immunity_code_set)),
        monsters=tuple(monsters_out),
    )

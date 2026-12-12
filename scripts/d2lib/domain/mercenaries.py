"""Pure Business layer for mercenary progression math and Retail/BK/BT comparisons.

Accepts typed :class:`~d2lib.data.mercenaries.HirelingRecord` inputs and produces
a locale-neutral domain model serializable to JSON. Contains ZERO ``repo`` calls,
ZERO ``locale`` arguments, and ZERO localized prose or HTML.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from d2lib.data.mercenaries import HIRELING_STAT_COLUMNS, HirelingRecord, HirelingSkillRecord
from d2lib.utils import slugify

#: Progression scaling rules per D2R DataGuide (#hirelingtxt):
#: (base_field, growth_rate_field, divisor). Resistances exclude difficulty penalties/caps.
STAT_GROWTH_RULES: Tuple[Tuple[str, str, int], ...] = (
    ("hp", "hp_per_lvl", 1),
    ("defense", "def_per_lvl", 1),
    ("ar", "ar_per_lvl", 1),
    ("str", "str_per_lvl", 8),
    ("dex", "dex_per_lvl", 8),
    ("dmg_min", "dmg_per_lvl", 8),
    ("dmg_max", "dmg_per_lvl", 8),
    ("resist_fire", "resist_fire_per_lvl", 4),
    ("resist_cold", "resist_cold_per_lvl", 4),
    ("resist_lightning", "resist_lightning_per_lvl", 4),
    ("resist_poison", "resist_poison_per_lvl", 4),
)

SKILL_LEVEL_DIVISOR = 32
SKILL_CHANCE_DIVISOR = 4

_STAT_FIELD_ORDER: Tuple[str, ...] = tuple(field for field, _ in HIRELING_STAT_COLUMNS)


def _variant_identity(record: HirelingRecord) -> Tuple[str, str]:
    """Return ``(canonical_variant_key, variant_name_key)`` for grouping."""
    if record.hire_desc_key:
        return record.hire_desc_key.casefold(), record.hire_desc_key
    if record.skills:
        first_skill = record.skills[0]
        return first_skill.skill_id.casefold(), first_skill.name_key
    prefix, sep, _ = record.subtype_raw.rpartition("-")
    legacy = prefix.strip() if sep else record.subtype_raw.strip()
    return legacy.casefold(), legacy


def _difficulty_sort_key(difficulty_id: str, difficulty_key: str) -> Tuple[int, str]:
    return (int(difficulty_id) if difficulty_id.isdigit() else 99, difficulty_key)


def _preview_difficulty_priority(difficulty_id: str) -> int:
    return {"3": 0, "2": 1, "1": 2}.get(str(difficulty_id or ""), 3)


def _serialize_stats(stat_map: Dict[str, Optional[int]]) -> Dict[str, Optional[int]]:
    return {field: stat_map.get(field) for field in _STAT_FIELD_ORDER}


def _serialize_skill(skill: HirelingSkillRecord) -> Dict[str, Any]:
    return {
        "slot": skill.slot,
        "id": skill.skill_id,
        "name_key": skill.name_key,
        "level": skill.level,
        "lvl_per_lvl": skill.lvl_per_lvl,
        "chance": skill.chance,
        "chance_per_lvl": skill.chance_per_lvl,
        "mode": skill.mode,
    }


def scale_hireling_stats(record: Optional[HirelingRecord], target_level: int) -> Optional[Dict[str, Any]]:
    """Apply D2R expansion growth units to project one hireling breakpoint to ``target_level``."""
    if record is None:
        return None
    delta = target_level - record.level
    if delta < 0:
        raise ValueError("Target level precedes the hireling breakpoint")

    scaled_stats = record.stat_dict()
    for base_field, rate_field, divisor in STAT_GROWTH_RULES:
        base_val = scaled_stats.get(base_field)
        if base_val is not None:
            rate_val = scaled_stats.get(rate_field) or 0
            scaled_stats[base_field] = base_val + (delta * rate_val) // divisor

    scaled_skills: List[Dict[str, Any]] = []
    for skill in record.skills:
        lvl = (
            skill.level + (delta * (skill.lvl_per_lvl or 0)) // SKILL_LEVEL_DIVISOR
            if skill.level is not None
            else None
        )
        chance = (
            skill.chance + (delta * (skill.chance_per_lvl or 0)) // SKILL_CHANCE_DIVISOR
            if skill.chance is not None
            else None
        )
        scaled_skills.append(
            {
                "slot": skill.slot,
                "id": skill.skill_id,
                "name_key": skill.name_key,
                "level": lvl,
                "lvl_per_lvl": skill.lvl_per_lvl,
                "chance": chance,
                "chance_per_lvl": skill.chance_per_lvl,
                "mode": skill.mode,
            }
        )

    return {
        "level": target_level,
        "stats": _serialize_stats(scaled_stats),
        "skills": scaled_skills,
    }


def _diff_records(current: Optional[HirelingRecord], baseline: Optional[HirelingRecord]) -> Tuple[str, List[str]]:
    if current is not None and baseline is None:
        return "added", []
    if baseline is not None and current is None:
        return "removed", []
    assert current is not None and baseline is not None

    cur_stats = current.stat_dict()
    old_stats = baseline.stat_dict()
    changed: List[str] = [
        field for field in _STAT_FIELD_ORDER if cur_stats.get(field) != old_stats.get(field)
    ]

    cur_by_slot = {skill.slot: skill for skill in current.skills}
    old_by_slot = {skill.slot: skill for skill in baseline.skills}
    for slot in range(1, 7):
        cur_sk = cur_by_slot.get(slot)
        old_sk = old_by_slot.get(slot)
        if cur_sk is None and old_sk is None:
            continue
        cur_vals = (
            (cur_sk.skill_id, cur_sk.mode, cur_sk.chance, cur_sk.chance_per_lvl, cur_sk.level, cur_sk.lvl_per_lvl)
            if cur_sk is not None
            else (None, None, None, None, None, None)
        )
        old_vals = (
            (old_sk.skill_id, old_sk.mode, old_sk.chance, old_sk.chance_per_lvl, old_sk.level, old_sk.lvl_per_lvl)
            if old_sk is not None
            else (None, None, None, None, None, None)
        )
        for attr_name, c_val, o_val in zip(
            ("id", "mode", "chance", "chance_per_lvl", "level", "lvl_per_lvl"),
            cur_vals,
            old_vals,
        ):
            if c_val != o_val:
                changed.append(f"skill{slot}.{attr_name}")

    return ("changed" if changed else "unchanged"), changed


def _serialize_side_snapshot(record: Optional[HirelingRecord]) -> Optional[Dict[str, Any]]:
    if record is None:
        return None
    return {
        "level": record.level,
        "stats": _serialize_stats(record.stat_dict()),
        "skills": [_serialize_skill(skill) for skill in record.skills],
    }


def _dedupe_expansion_records(records: Iterable[HirelingRecord]) -> Dict[Tuple[int, str, str, str, int], HirelingRecord]:
    indexed: Dict[Tuple[int, str, str, str, int], HirelingRecord] = {}
    for rec in records:
        if rec.version != 100:
            continue
        if not (rec.class_id or rec.hireling_raw):
            continue
        group_key = rec.class_id or rec.group_name_key.casefold()
        variant_key, _ = _variant_identity(rec)
        key = (rec.act, group_key, variant_key, rec.difficulty_id, rec.level)
        indexed.setdefault(key, rec)
    return indexed


@dataclass(frozen=True)
class MercenaryComparisonReport:
    """Complete locale-neutral domain output for the mercenary comparison view."""

    schema_version: int
    preview_level: int
    summary: Dict[str, int]
    string_keys: Tuple[str, ...]
    groups: Tuple[Dict[str, Any], ...]

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serializable locale-neutral dictionary."""
        return {
            "schema_version": self.schema_version,
            "preview_level": self.preview_level,
            "summary": dict(self.summary),
            "string_keys": list(self.string_keys),
            "groups": list(self.groups),
        }


def compare_mercenaries(
    current_records: Sequence[HirelingRecord],
    baseline_records: Sequence[HirelingRecord],
    *,
    preview_level: int = 80,
) -> MercenaryComparisonReport:
    """Group, scale, and diff expansion hireling records against a baseline."""
    current_map = _dedupe_expansion_records(current_records)
    baseline_map = _dedupe_expansion_records(baseline_records)

    def _row_sort_key(item_key: Tuple[int, str, str, str, int]) -> Tuple[int, str, str, int, int]:
        act_num, group_id, var_key, diff_id, lvl = item_key
        return (act_num, group_id, var_key, int(diff_id) if diff_id.isdigit() else 99, lvl)

    paired_rows: List[Tuple[Tuple[int, str, str], HirelingRecord, Optional[HirelingRecord], Optional[HirelingRecord], str, List[str]]] = []
    for key in sorted(set(current_map) | set(baseline_map), key=_row_sort_key):
        cur = current_map.get(key)
        old = baseline_map.get(key)
        primary = cur or old
        assert primary is not None
        status, changed_fields = _diff_records(cur, old)
        act_num, group_id, var_key, _, _ = key
        paired_rows.append(((act_num, group_id, var_key), primary, cur, old, status, changed_fields))

    by_type: Dict[Tuple[int, str, str], List[Tuple[HirelingRecord, Optional[HirelingRecord], Optional[HirelingRecord], str, List[str]]]] = {}
    for type_key, primary, cur, old, status, changed_fields in paired_rows:
        by_type.setdefault(type_key, []).append((primary, cur, old, status, changed_fields))

    def _type_sort_key(
        entry: Tuple[
            Tuple[int, str, str],
            List[Tuple[HirelingRecord, Optional[HirelingRecord], Optional[HirelingRecord], str, List[str]]],
        ],
    ) -> Tuple[int, str, str, str]:
        (act_num, class_key, var_key), items = entry
        first = items[0][0]
        return (act_num, first.group_name_key.casefold(), var_key, class_key)

    used_ids: set[str] = set()
    string_key_set: set[str] = set()
    type_entries: List[Dict[str, Any]] = []
    total_rows = 0
    changed_rows = 0
    added_rows = 0
    removed_rows = 0

    for (act_num, class_key, var_key), type_items in sorted(by_type.items(), key=_type_sort_key):
        type_items.sort(
            key=lambda item: (
                int(item[0].difficulty_id) if item[0].difficulty_id.isdigit() else 99,
                item[0].level,
            )
        )
        first = type_items[0][0]
        _, variant_name_key = _variant_identity(first)
        if first.group_name_key:
            string_key_set.add(first.group_name_key)
        if variant_name_key:
            string_key_set.add(variant_name_key)

        base_id = slugify(f"{first.group_name_key}-{var_key}")
        merc_id = base_id
        if merc_id in used_ids:
            suffix = slugify(class_key) if class_key else str(len(used_ids) + 1)
            merc_id = f"{base_id}-{suffix}"
            while merc_id in used_ids:
                merc_id = f"{base_id}-{len(used_ids) + 1}"
        used_ids.add(merc_id)

        # Build offers per difficulty seen for this mercenary type.
        by_diff: Dict[Tuple[str, str, str], List[Tuple[HirelingRecord, Optional[HirelingRecord]]]] = {}
        for primary, cur, old, _, _ in type_items:
            dkey = (primary.difficulty_id, primary.difficulty_key, primary.difficulty_name_key)
            by_diff.setdefault(dkey, []).append((primary, cur))
            if primary.difficulty_name_key:
                string_key_set.add(primary.difficulty_name_key)

        offers: List[Dict[str, Any]] = []
        for (diff_id, diff_slug, diff_name_key), diff_items in sorted(
            by_diff.items(),
            key=lambda item: _difficulty_sort_key(item[0][0], item[0][1]),
        ):
            seen_skills: Dict[str, str] = {}
            for _, cur_rec in diff_items:
                if cur_rec is None:
                    continue
                for sk in cur_rec.skills:
                    seen_skills.setdefault(sk.skill_id, sk.name_key)
                    if sk.name_key:
                        string_key_set.add(sk.name_key)
            offers.append(
                {
                    "difficulty_id": diff_id,
                    "difficulty_key": diff_slug,
                    "difficulty_name_key": diff_name_key,
                    "available": any(cur_rec is not None for _, cur_rec in diff_items),
                    "skills": [
                        {"id": sid, "name_key": nkey}
                        for sid, nkey in seen_skills.items()
                    ],
                }
            )

        # Level 80 preview picks highest hiring difficulty present in current (3 -> 2 -> 1).
        chosen_primary = min(
            (primary for primary, cur, _, _, _ in type_items if cur is not None),
            key=lambda rec: _preview_difficulty_priority(rec.difficulty_id),
            default=first,
        )
        chosen_diff_id = chosen_primary.difficulty_id
        cur_preview_rec = max(
            (
                cur
                for _, cur, _, _, _ in type_items
                if cur is not None and cur.difficulty_id == chosen_diff_id and cur.level <= preview_level
            ),
            key=lambda rec: rec.level,
            default=None,
        )
        old_preview_rec = max(
            (
                old
                for _, _, old, _, _ in type_items
                if old is not None and old.difficulty_id == chosen_diff_id and old.level <= preview_level
            ),
            key=lambda rec: rec.level,
            default=None,
        )
        preview = {
            "level": preview_level,
            "difficulty_id": chosen_diff_id,
            "difficulty_key": chosen_primary.difficulty_key,
            "difficulty_name_key": chosen_primary.difficulty_name_key,
            "current": scale_hireling_stats(cur_preview_rec, preview_level),
            "baseline": scale_hireling_stats(old_preview_rec, preview_level),
        }

        breakpoints: List[Dict[str, Any]] = []
        type_changed = False
        for primary, cur, old, status, changed_fields in type_items:
            total_rows += 1
            if status != "unchanged":
                changed_rows += 1
                type_changed = True
            if status == "added":
                added_rows += 1
            elif status == "removed":
                removed_rows += 1

            for side_rec in (cur, old):
                if side_rec is not None:
                    for sk in side_rec.skills:
                        if sk.name_key:
                            string_key_set.add(sk.name_key)

            breakpoints.append(
                {
                    "level": primary.level,
                    "difficulty_id": primary.difficulty_id,
                    "difficulty_key": primary.difficulty_key,
                    "difficulty_name_key": primary.difficulty_name_key,
                    "status": status,
                    "changed_fields": changed_fields,
                    "current": _serialize_side_snapshot(cur),
                    "baseline": _serialize_side_snapshot(old),
                }
            )

        type_entries.append(
            {
                "id": merc_id,
                "act": act_num,
                "class_id": first.class_id,
                "name_key": first.group_name_key,
                "variant_key": var_key,
                "variant_name_key": variant_name_key,
                "status": "changed" if type_changed else "unchanged",
                "offers": offers,
                "preview": preview,
                "breakpoints": breakpoints,
            }
        )

    grouped_map: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}
    for entry in type_entries:
        grouped_map.setdefault((entry["act"], entry["name_key"].casefold()), []).append(entry)

    groups: Tuple[Dict[str, Any], ...] = tuple(
        {
            "act": act_num,
            "name_key": group_types[0]["name_key"],
            "types": group_types,
        }
        for (act_num, _), group_types in sorted(
            grouped_map.items(),
            key=lambda item: (item[0][0], item[0][1]),
        )
    )

    summary = {
        "total": total_rows,
        "changed": changed_rows,
        "added": added_rows,
        "removed": removed_rows,
        "types": len(type_entries),
    }
    return MercenaryComparisonReport(
        schema_version=1,
        preview_level=preview_level,
        summary=summary,
        string_keys=tuple(sorted(string_key_set)),
        groups=groups,
    )

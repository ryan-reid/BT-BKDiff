"""Pure Business layer for Mechanics comparisons (experience & difficulty scaling).

Accepts :class:`~d2lib.data.mechanics.MechanicsTablesRecord` inputs and emits
a locale-neutral, JSON-serializable report. Zero ``repo``, zero ``locale``,
zero localized prose or display glyphs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from d2lib.data.mechanics import DifficultyLevelRecord, ExperienceRowRecord, MechanicsTablesRecord


def _experience_sort_key(entry: Dict[str, Any]) -> Tuple[int, int, str]:
    lvl_text = str(entry.get("level", "")).strip()
    if lvl_text.lower() == "maxlvl":
        return (0, 0, "")
    if lvl_text.isdigit():
        return (1, int(lvl_text), "")
    return (2, 0, lvl_text.lower())


def _ordered_columns(cur_vals: Dict[str, str], old_vals: Dict[str, str]) -> List[str]:
    ordered = list(cur_vals.keys())
    seen = set(ordered)
    for col in old_vals:
        if col not in seen:
            ordered.append(col)
            seen.add(col)
    return ordered


def _compare_experience(
    current_rows: Tuple[ExperienceRowRecord, ...],
    baseline_rows: Tuple[ExperienceRowRecord, ...],
) -> List[Dict[str, Any]]:
    cur_by_key: Dict[str, ExperienceRowRecord] = {}
    for rec in current_rows:
        cur_by_key.setdefault(rec.level.lower(), rec)
    old_by_key: Dict[str, ExperienceRowRecord] = {}
    for rec in baseline_rows:
        old_by_key.setdefault(rec.level.lower(), rec)

    changes: List[Dict[str, Any]] = []
    for key in sorted(set(cur_by_key) | set(old_by_key)):
        cur_rec = cur_by_key.get(key)
        old_rec = old_by_key.get(key)
        if cur_rec is not None and old_rec is not None:
            cur_vals = cur_rec.value_dict()
            old_vals = old_rec.value_dict()
            display_lvl = cur_rec.level or old_rec.level or key
            for col in _ordered_columns(cur_vals, old_vals):
                c_val = cur_vals.get(col, "")
                o_val = old_vals.get(col, "")
                if c_val != o_val:
                    changes.append(
                        {
                            "level": display_lvl,
                            "property": col,
                            "baseline": o_val or None,
                            "current": c_val or None,
                            "status": "changed",
                        }
                    )
        elif cur_rec is not None:
            for col, val in cur_rec.values:
                if val:
                    changes.append(
                        {
                            "level": cur_rec.level,
                            "property": col,
                            "baseline": None,
                            "current": val,
                            "status": "added",
                        }
                    )
        elif old_rec is not None:
            for col, val in old_rec.values:
                if val:
                    changes.append(
                        {
                            "level": old_rec.level,
                            "property": col,
                            "baseline": val,
                            "current": None,
                            "status": "removed",
                        }
                    )

    changes.sort(key=_experience_sort_key)
    return changes


def _compare_difficulty_levels(
    current_rows: Tuple[DifficultyLevelRecord, ...],
    baseline_rows: Tuple[DifficultyLevelRecord, ...],
) -> Tuple[List[Dict[str, Any]], set[str]]:
    cur_by_id: Dict[str, DifficultyLevelRecord] = {}
    for rec in current_rows:
        cur_by_id.setdefault(rec.difficulty_id, rec)
    old_by_id: Dict[str, DifficultyLevelRecord] = {}
    for rec in baseline_rows:
        old_by_id.setdefault(rec.difficulty_id, rec)

    diff_order = {"normal": 0, "nightmare": 1, "hell": 2}
    changes: List[Dict[str, Any]] = []
    string_keys: set[str] = set()

    for diff_id in sorted(
        set(cur_by_id) & set(old_by_id),
        key=lambda did: (diff_order.get(did, 99), did),
    ):
        cur_rec = cur_by_id[diff_id]
        old_rec = old_by_id[diff_id]
        cur_vals = cur_rec.value_dict()
        old_vals = old_rec.value_dict()
        for col in _ordered_columns(cur_vals, old_vals):
            c_val = cur_vals.get(col, "")
            o_val = old_vals.get(col, "")
            if c_val != o_val:
                if cur_rec.name_key:
                    string_keys.add(cur_rec.name_key)
                changes.append(
                    {
                        "difficulty_id": diff_id,
                        "difficulty_name_key": cur_rec.name_key,
                        "property": col,
                        "baseline": o_val or None,
                        "current": c_val or None,
                        "status": "changed",
                    }
                )

    return changes, string_keys


@dataclass(frozen=True)
class MechanicsComparisonReport:
    """Complete locale-neutral domain output for Mechanics & Progression."""

    schema_version: int
    summary: Dict[str, int]
    string_keys: Tuple[str, ...]
    difficulty_changes: Tuple[Dict[str, Any], ...]
    experience_changes: Tuple[Dict[str, Any], ...]

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serializable locale-neutral dictionary."""
        return {
            "schema_version": self.schema_version,
            "summary": dict(self.summary),
            "string_keys": list(self.string_keys),
            "difficulty_changes": list(self.difficulty_changes),
            "experience_changes": list(self.experience_changes),
        }


def compare_mechanics(
    current: MechanicsTablesRecord,
    baseline: Optional[MechanicsTablesRecord],
) -> MechanicsComparisonReport:
    """Compare current and baseline mechanics tables cleanly without locale coupling."""
    if baseline is None or (not baseline.experience and not baseline.difficulty_levels):
        return MechanicsComparisonReport(
            schema_version=1,
            summary={"difficulty_changes": 0, "experience_changes": 0},
            string_keys=(),
            difficulty_changes=(),
            experience_changes=(),
        )

    exp_changes = _compare_experience(current.experience, baseline.experience) if baseline.experience else []
    diff_changes, string_keys = (
        _compare_difficulty_levels(current.difficulty_levels, baseline.difficulty_levels)
        if baseline.difficulty_levels
        else ([], set())
    )

    return MechanicsComparisonReport(
        schema_version=1,
        summary={
            "difficulty_changes": len(diff_changes),
            "experience_changes": len(exp_changes),
        },
        string_keys=tuple(sorted(string_keys)),
        difficulty_changes=tuple(diff_changes),
        experience_changes=tuple(exp_changes),
    )

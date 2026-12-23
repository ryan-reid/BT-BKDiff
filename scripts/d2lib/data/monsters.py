"""Backend loader for ``monstats.txt``, ``monlvl.txt``, and ``levels.txt``.

Strict Backend boundary: parses raw TSV rows into immutable, locale-neutral
DTOs and resolves referenced string-table / immunity keys. Contains zero
HP-scaling math, diffing logic, or HTML/UI formatting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import (
    DAMAGE_TYPES,
    D2RepositoryProtocol,
    normalize_d2_value,
    resolve_element_name,
    resolve_immunity_label,
)

MONSTER_TRACKED_DIFF_COLUMNS: Tuple[str, ...] = (
    "Level(H)",
    "MinHP(H)",
    "MaxHP(H)",
    "ResDm(H)",
    "ResMa(H)",
    "ResFi(H)",
    "ResLi(H)",
    "ResCo(H)",
    "ResPo(H)",
    "Velocity",
    "Run",
    "A1MinD(H)",
    "A1MaxD(H)",
    "A2MinD(H)",
    "A2MaxD(H)",
)


@dataclass(frozen=True)
class MonsterLevelScalingRecord:
    """One parsed row from ``monlvl.txt`` (Normal/NM/Hell HP multipliers)."""

    level: int
    hp_norm_mult: Optional[int]
    hp_nm_mult: Optional[int]
    hp_hell_mult: Optional[int]


@dataclass(frozen=True)
class MonsterRecord:
    """Typed, locale-neutral representation of one ``monstats.txt`` entry."""

    monster_id: str
    name_key: str
    is_boss: bool
    no_ratio: bool
    level_norm: int
    level_nm: int
    level_hell: int
    min_hp_norm: Optional[int]
    max_hp_norm: Optional[int]
    min_hp_nm: Optional[int]
    max_hp_nm: Optional[int]
    min_hp_hell: Optional[int]
    max_hp_hell: Optional[int]
    resists_hell: Tuple[Tuple[str, int], ...]
    spawn_area_keys: Tuple[str, ...]
    normalized_row: Tuple[Tuple[str, str], ...]
    tracked_values: Tuple[Tuple[str, str], ...]
    # (area key, MonLvlEx(N), MonLvlEx(H)) for each area whose NM/Hell spawn
    # list (``nmon1..25``) contains this monster.
    nm_hell_spawn_levels: Tuple[Tuple[str, int, int], ...] = ()

    def resists_dict(self) -> Dict[str, int]:
        return dict(self.resists_hell)

    def normalized_row_dict(self) -> Dict[str, str]:
        return dict(self.normalized_row)

    def tracked_dict(self) -> Dict[str, str]:
        return dict(self.tracked_values)


@dataclass(frozen=True)
class MonstersTablesRecord:
    """Parsed bestiary source tables for one repository snapshot."""

    monsters: Tuple[MonsterRecord, ...]
    monlvl: Tuple[MonsterLevelScalingRecord, ...]


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value) if value else default
    except (TypeError, ValueError):
        return default


def _to_int_optional(value: Any) -> Optional[int]:
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _first_int_in_columns(row: Dict[str, str], columns: Tuple[str, ...]) -> Optional[int]:
    for col in columns:
        raw = row.get(col)
        if str(raw if raw is not None else "").strip() != "":
            val = _to_int_optional(raw)
            if val is not None:
                return val
    return None


def _first_positive_int(row: Dict[str, str], columns: Tuple[str, ...]) -> Optional[int]:
    for col in columns:
        val = _to_int_optional(row.get(col))
        if val is not None and val > 0:
            return val
    return None


def load_monsters_tables(repo: Optional[D2RepositoryProtocol]) -> MonstersTablesRecord:
    """Parse ``monstats``, ``monlvl``, and ``levels`` spawn mappings into immutable DTOs."""
    if repo is None:
        return MonstersTablesRecord(monsters=(), monlvl=())

    spawn_areas_by_id: Dict[str, List[str]] = {}
    seen_areas_by_id: Dict[str, set[str]] = {}
    nm_hell_levels_by_id: Dict[str, List[Tuple[str, int, int]]] = {}
    for l_row in safe_excel_table(repo, "levels"):
        level_key = str(l_row.get("LevelName", "")).strip()
        if not level_key:
            continue
        nm_area_level = _to_int(l_row.get("MonLvlEx(N)"))
        hell_area_level = _to_int(l_row.get("MonLvlEx(H)"))
        nm_seen: set[str] = set()
        for i in range(1, 26):
            m_id = str(l_row.get(f"nmon{i}", "")).strip()
            if m_id and m_id != "0" and m_id not in nm_seen:
                nm_seen.add(m_id)
                nm_hell_levels_by_id.setdefault(m_id, []).append(
                    (level_key, nm_area_level, hell_area_level)
                )
        for prefix in ("mon", "nmon", "umon"):
            for i in range(1, 26):
                m_id = str(l_row.get(f"{prefix}{i}", "")).strip()
                if m_id and m_id != "0":
                    seen = seen_areas_by_id.setdefault(m_id, set())
                    if level_key not in seen:
                        seen.add(level_key)
                        spawn_areas_by_id.setdefault(m_id, []).append(level_key)

    monlvl_records: List[MonsterLevelScalingRecord] = []
    for row in safe_excel_table(repo, "monlvl"):
        lvl = _to_int_optional(row.get("Level"))
        if lvl is None:
            continue
        monlvl_records.append(
            MonsterLevelScalingRecord(
                level=lvl,
                hp_norm_mult=_first_positive_int(row, ("L-HP", "HP")),
                hp_nm_mult=_first_positive_int(row, ("L-HP(N)", "HP(N)")),
                hp_hell_mult=_first_positive_int(row, ("L-HP(H)", "HP(H)")),
            )
        )

    monster_records: List[MonsterRecord] = []
    for row in safe_excel_table(repo, "monstats"):
        m_id = str(row.get("Id", "")).strip()
        if not m_id:
            continue

        name_key = str(row.get("NameStr", "")).strip() or m_id
        is_boss = str(row.get("boss", "")).strip() == "1"
        no_ratio = str(row.get("noRatio", "")).strip() == "1"

        resists_hell = tuple(
            (damage_type, _to_int(row.get(column)))
            for damage_type, column in DAMAGE_TYPES
        )
        normalized_row = tuple(
            (str(col), normalize_d2_value(val))
            for col, val in row.items()
        )
        tracked_values = tuple(
            (col, normalize_d2_value(row.get(col, "")))
            for col in MONSTER_TRACKED_DIFF_COLUMNS
        )

        monster_records.append(
            MonsterRecord(
                monster_id=m_id,
                name_key=name_key,
                is_boss=is_boss,
                no_ratio=no_ratio,
                level_norm=_to_int(row.get("Level")),
                level_nm=_to_int(row.get("Level(N)")),
                level_hell=_to_int(row.get("Level(H)")),
                min_hp_norm=_first_int_in_columns(row, ("minHP", "MinHP")),
                max_hp_norm=_first_int_in_columns(row, ("maxHP", "MaxHP")),
                min_hp_nm=_first_int_in_columns(row, ("MinHP(N)",)),
                max_hp_nm=_first_int_in_columns(row, ("MaxHP(N)",)),
                min_hp_hell=_first_int_in_columns(row, ("MinHP(H)",)),
                max_hp_hell=_first_int_in_columns(row, ("MaxHP(H)",)),
                resists_hell=resists_hell,
                spawn_area_keys=tuple(spawn_areas_by_id.get(m_id, ())),
                normalized_row=normalized_row,
                tracked_values=tracked_values,
                nm_hell_spawn_levels=tuple(nm_hell_levels_by_id.get(m_id, ())),
            )
        )

    return MonstersTablesRecord(
        monsters=tuple(monster_records),
        monlvl=tuple(monlvl_records),
    )


def resolve_monster_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    immunity_codes: Iterable[str] = (),
    *,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve monster names, spawn area names, and immunity labels into one map."""
    resolved = resolve_string_keys(repo, string_keys, fallback_repos=fallback_repos)
    str_repo = repo or next((r for r in fallback_repos if r is not None), None)
    codes = sorted({str(c).strip() for c in immunity_codes if str(c).strip()} | {dt for dt, _ in DAMAGE_TYPES})
    for code in codes:
        resolved[f"immunity.label.{code}"] = resolve_immunity_label(str_repo, code)
        resolved[f"immunity.element.{code}"] = resolve_element_name(str_repo, code)
    return resolved

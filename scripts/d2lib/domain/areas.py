"""Pure Business layer for area farming metrics, monster pools, and super chests.

Accepts :class:`~d2lib.data.areas.AreasTablesRecord` inputs and emits a
locale-neutral JSON-serializable report. Zero ``repo``, zero ``locale``, and
zero localized prose, UI markup, or search blobs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

from d2lib.data.areas import (
    AreaLevelRecord,
    AreaMazeRecord,
    AreaMonsterRecord,
    AreaObjectRecord,
    AreasTablesRecord,
)

_KURAST_PRESET_PATHS: Tuple[Tuple[str, str], ...] = (
    ("1", "act3/kurast/slums"),
    ("2", "act3/kurast/burbs"),
    ("3", "act3/kurast/metro"),
)
_KURAST_NAME_RE = re.compile(r"\bkurast\s+([123])\b", re.IGNORECASE)


def derive_area_level_breakpoints(area_levels: Iterable[int], *, max_options: int = 8) -> List[int]:
    """Derive dynamic area minimum-level filter breakpoints from ``levels.txt``."""
    distinct = sorted({int(value) for value in area_levels if int(value) > 0})
    if not distinct or len(distinct) <= max_options:
        return distinct

    multiples5 = [value for value in distinct if value % 5 == 0]
    if distinct[-1] not in multiples5:
        multiples5.append(distinct[-1])
    if 2 <= len(multiples5) <= max_options:
        return sorted(multiples5)

    multiples10 = [value for value in distinct if value % 10 == 0]
    if distinct[-1] not in multiples10:
        multiples10.append(distinct[-1])
    if 2 <= len(multiples10) <= max_options:
        return sorted(multiples10)

    step = max(1, (len(distinct) - 1) // max(1, max_options - 1))
    return sorted({distinct[index] for index in range(0, len(distinct), step)} | {distinct[-1]})


@dataclass(frozen=True)
class AreaMonsterPoolEntry:
    """Locale-neutral monster summary entry within one area's Hell pool."""

    id: str
    name_key: str
    min_group: int
    max_group: int
    rarity: int
    immunities: Tuple[str, ...]
    resistances: Tuple[Tuple[str, int], ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name_key": self.name_key,
            "min_group": self.min_group,
            "max_group": self.max_group,
            "rarity": self.rarity,
            "immunities": list(self.immunities),
            "resistances": dict(self.resistances),
        }


@dataclass(frozen=True)
class AreaSuperChestSource:
    """One verified sparkly/super chest preset placement within an area."""

    object_id: int
    object_class: str
    object_name_key: str
    chest_kind: str
    description: str
    file: str
    count: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "object_id": self.object_id,
            "object_class": self.object_class,
            "object_name_key": self.object_name_key,
            "chest_kind": self.chest_kind,
            "description": self.description,
            "file": self.file,
            "count": self.count,
        }


@dataclass(frozen=True)
class AreaFarmingRecord:
    """Complete locale-neutral farming record for one farmable area."""

    level_id: int
    internal_name: str
    name_key: str
    level_name_key: str
    string_name_key: str
    act_id: Optional[int]
    area_level: int
    champion_level: int
    unique_level: int
    can_drop_top_tier: bool
    monster_density: int
    maze_rooms: int
    maze_chunk_width: int
    maze_chunk_height: int
    maze_chunk_tiles: int
    estimated_area_tiles: int
    maze_source: str
    elite_min: int
    elite_max: int
    elite_avg: float
    possible_immunities: Tuple[str, ...]
    immunity_counts: Tuple[Tuple[str, int], ...]
    has_super_chest: bool
    super_chest_count: int
    super_chest_sources: Tuple[AreaSuperChestSource, ...]
    monster_pool: Tuple[AreaMonsterPoolEntry, ...]
    farm_score: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "level_id": self.level_id,
            "internal_name": self.internal_name,
            "name_key": self.name_key,
            "level_name_key": self.level_name_key,
            "string_name_key": self.string_name_key,
            "act_id": self.act_id,
            "area_level": self.area_level,
            "champion_level": self.champion_level,
            "unique_level": self.unique_level,
            "can_drop_top_tier": self.can_drop_top_tier,
            "monster_density": self.monster_density,
            "maze_rooms": self.maze_rooms,
            "maze_chunk_width": self.maze_chunk_width,
            "maze_chunk_height": self.maze_chunk_height,
            "maze_chunk_tiles": self.maze_chunk_tiles,
            "estimated_area_tiles": self.estimated_area_tiles,
            "maze_source": self.maze_source,
            "elite_min": self.elite_min,
            "elite_max": self.elite_max,
            "elite_avg": self.elite_avg,
            "possible_immunities": list(self.possible_immunities),
            "immunity_counts": dict(self.immunity_counts),
            "has_super_chest": self.has_super_chest,
            "super_chest_count": self.super_chest_count,
            "super_chest_sources": [s.to_dict() for s in self.super_chest_sources],
            "monster_pool": [m.to_dict() for m in self.monster_pool],
            "farm_score": self.farm_score,
        }


@dataclass(frozen=True)
class AreasSummary:
    """High-level locale-neutral counts for farmable areas."""

    total_areas: int
    super_chest_areas: int
    sparkly_chest_areas: int
    top_tier_drop_level: int
    max_area_level: int

    def to_dict(self) -> Dict[str, int]:
        return {
            "total_areas": self.total_areas,
            "super_chest_areas": self.super_chest_areas,
            "sparkly_chest_areas": self.sparkly_chest_areas,
            "top_tier_drop_level": self.top_tier_drop_level,
            "max_area_level": self.max_area_level,
        }


@dataclass(frozen=True)
class AreasReport:
    """Complete locale-neutral domain output for the Areas farming slice."""

    schema_version: int
    summary: AreasSummary
    act_ids: Tuple[int, ...]
    level_breakpoints: Tuple[int, ...]
    immunity_codes: Tuple[str, ...]
    string_keys: Tuple[str, ...]
    areas: Tuple[AreaFarmingRecord, ...]

    def area_name_chains(self) -> Tuple[Tuple[str, str, str], ...]:
        """Return unique ``(level_name_key, string_name_key, internal_name)`` resolution chains."""
        seen: set[Tuple[str, str, str]] = set()
        chains: List[Tuple[str, str, str]] = []
        for area in self.areas:
            chain = (area.level_name_key, area.string_name_key, area.internal_name)
            if chain not in seen:
                seen.add(chain)
                chains.append(chain)
        return tuple(chains)

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serializable locale-neutral dictionary."""
        return {
            "schema_version": self.schema_version,
            "summary": self.summary.to_dict(),
            "act_ids": list(self.act_ids),
            "level_breakpoints": list(self.level_breakpoints),
            "immunity_codes": list(self.immunity_codes),
            "string_keys": list(self.string_keys),
            "areas": [area.to_dict() for area in self.areas],
        }


def _positive(value: int) -> int:
    return value if value > 0 else 0


def _maze_info(
    level_rec: AreaLevelRecord,
    maze_rec: Optional[AreaMazeRecord],
) -> Tuple[int, int, int, int, int, str]:
    drlg_type = level_rec.drlg_type
    if maze_rec is not None and (not drlg_type or drlg_type == "1"):
        rooms = _positive(maze_rec.rooms_hell) or _positive(maze_rec.rooms)
        chunk_width = _positive(maze_rec.size_x)
        chunk_height = _positive(maze_rec.size_y)
        chunk_tiles = chunk_width * chunk_height if chunk_width > 0 and chunk_height > 0 else 0
        estimated_area_tiles = rooms * chunk_tiles if rooms > 0 and chunk_tiles > 0 else 0
        return (
            rooms if estimated_area_tiles > 0 else 0,
            chunk_width if chunk_tiles > 0 else 0,
            chunk_height if chunk_tiles > 0 else 0,
            chunk_tiles,
            estimated_area_tiles,
            "lvlmaze",
        )

    width = _positive(level_rec.size_x_hell) or _positive(level_rec.size_x)
    height = _positive(level_rec.size_y_hell) or _positive(level_rec.size_y)
    chunk_tiles = width * height if width > 0 and height > 0 else 0
    return (
        1 if chunk_tiles > 0 else 0,
        width if chunk_tiles > 0 else 0,
        height if chunk_tiles > 0 else 0,
        chunk_tiles,
        chunk_tiles,
        "levels",
    )


def _monster_pool_ids(level_rec: AreaLevelRecord) -> List[str]:
    source_groups = (
        (level_rec.nmon_ids,)
        if level_rec.nmon_ids
        else (level_rec.mon_ids, level_rec.umon_ids)
    )
    ids: List[str] = []
    seen: set[str] = set()
    for group in source_groups:
        for monster_id in group:
            if monster_id and monster_id not in seen:
                seen.add(monster_id)
                ids.append(monster_id)
    return ids


def _super_chest_catalog(
    objects: Tuple[AreaObjectRecord, ...],
) -> Tuple[Dict[str, Dict[str, Any]], Dict[int, Dict[str, Any]]]:
    """Identify engine-true sparkly/special chests via InitFn=57 or PlaceUniqueChest."""
    by_class: Dict[str, Dict[str, Any]] = {}
    by_id: Dict[int, Dict[str, Any]] = {}
    for obj in objects:
        if obj.init_fn != "57" and obj.object_class.lower() != "placeuniquechest":
            continue
        class_label = obj.object_class or f"Object {obj.object_id}"
        chest_kind = (
            "sparkly"
            if (obj.object_id == 397 or obj.object_class.lower() == "consolationchest")
            else "super"
        )
        entry: Dict[str, Any] = {
            "object_id": obj.object_id,
            "object_class": class_label,
            "object_name_key": obj.name_key or class_label,
            "chest_kind": chest_kind,
            "description": obj.description,
        }
        if obj.object_class:
            by_class[obj.object_class.lower()] = entry
        if obj.object_id > 0:
            by_id[obj.object_id] = entry
    return by_class, by_id


def _dynamic_kurast_preset_level_ids(levels: Tuple[AreaLevelRecord, ...]) -> List[Tuple[str, int]]:
    """Derive Act 3 outdoor Kurast preset level IDs dynamically from levels."""
    by_slot: Dict[str, int] = {}
    for row in levels:
        if row.act_id != 2:
            continue
        if row.drlg_type and row.drlg_type != "3":
            continue
        match = _KURAST_NAME_RE.search(row.internal_name)
        if not match or row.level_id <= 0:
            continue
        by_slot.setdefault(match.group(1), row.level_id)
    return [(path, by_slot[slot]) for slot, path in _KURAST_PRESET_PATHS if slot in by_slot]


def _resolve_preset_super_chest_object(
    ds1_object_id: int,
    act_id: Optional[int],
    preset_map: Dict[Tuple[int, int], str],
    objects_by_class: Dict[str, Dict[str, Any]],
    objects_by_id: Dict[int, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if act_id is not None and preset_map:
        key = (act_id + 1, ds1_object_id)
        if key in preset_map:
            return objects_by_class.get(preset_map[key])
    return objects_by_id.get(ds1_object_id)


def _collect_super_chests_by_level_id(
    tables: AreasTablesRecord,
) -> Tuple[Dict[int, Tuple[AreaSuperChestSource, ...]], Dict[int, int]]:
    if not tables.has_layout_roots:
        return {}, {}

    objects_by_class, objects_by_id = _super_chest_catalog(tables.objects)
    if not objects_by_class and not objects_by_id:
        return {}, {}

    preset_map: Dict[Tuple[int, int], str] = {
        (entry.act_number, entry.index): entry.object_class
        for entry in tables.obj_presets
    }
    kurast_preset_ids = _dynamic_kurast_preset_level_ids(tables.levels)
    level_act_by_id: Dict[int, int] = {
        lvl.level_id: lvl.act_id
        for lvl in tables.levels
        if lvl.level_id > 0 and lvl.act_id is not None
    }

    chests_by_level_id: Dict[int, List[AreaSuperChestSource]] = {}
    preset_max_counts: Dict[Tuple[int, str], int] = {}
    seen: set[Tuple[int, int, str]] = set()

    for preset in tables.presets:
        level_ids: List[int] = []
        if preset.level_id > 0:
            level_ids.append(preset.level_id)
        preset_text = " ".join(f.file_path for f in preset.files).lower()
        for token, k_level_id in kurast_preset_ids:
            if token in preset_text and k_level_id not in level_ids:
                level_ids.append(k_level_id)
        if not level_ids:
            continue

        for file_rec in preset.files:
            if not file_rec.typed_objects:
                continue
            for level_id in level_ids:
                act_id = level_act_by_id.get(level_id)
                per_object_counts: Dict[int, int] = {}
                sources_by_id: Dict[int, Dict[str, Any]] = {}
                variant_total = 0
                for object_type, ds1_object_id in file_rec.typed_objects:
                    if object_type != 2:
                        continue
                    source = _resolve_preset_super_chest_object(
                        ds1_object_id,
                        act_id,
                        preset_map,
                        objects_by_class,
                        objects_by_id,
                    )
                    if not source:
                        continue
                    obj_id = int(source["object_id"])
                    variant_total += 1
                    per_object_counts[obj_id] = per_object_counts.get(obj_id, 0) + 1
                    sources_by_id.setdefault(obj_id, source)
                if variant_total <= 0:
                    continue
                preset_count_key = (level_id, preset.preset_key)
                if variant_total > preset_max_counts.get(preset_count_key, 0):
                    preset_max_counts[preset_count_key] = variant_total
                for obj_id, source in sources_by_id.items():
                    source_key = (level_id, obj_id, file_rec.file_path)
                    if source_key in seen:
                        continue
                    seen.add(source_key)
                    chests_by_level_id.setdefault(level_id, []).append(
                        AreaSuperChestSource(
                            object_id=obj_id,
                            object_class=str(source["object_class"]),
                            object_name_key=str(source["object_name_key"]),
                            chest_kind=str(source["chest_kind"]),
                            description=str(source["description"]),
                            file=file_rec.file_path,
                            count=per_object_counts[obj_id],
                        )
                    )

    frozen_sources: Dict[int, Tuple[AreaSuperChestSource, ...]] = {
        level_id: tuple(sorted(sources, key=lambda src: (src.object_class, src.file)))
        for level_id, sources in chests_by_level_id.items()
    }
    counts_by_level_id: Dict[int, int] = {}
    for (level_id, _preset_key), preset_count in preset_max_counts.items():
        counts_by_level_id[level_id] = counts_by_level_id.get(level_id, 0) + preset_count
    return frozen_sources, counts_by_level_id


def _derive_top_tier_level(tables: AreasTablesRecord, max_unique_level: int) -> int:
    if max_unique_level <= 0:
        return 0
    candidates: List[int] = [
        lvl for lvl in tables.base_item_levels if 0 < lvl <= max_unique_level
    ]
    for item in tables.quality_items:
        if item.disabled or not item.spawnable or not item.enabled:
            continue
        if 0 < item.level <= max_unique_level:
            candidates.append(item.level)
    return max(candidates) if candidates else max_unique_level


def _compute_farm_score(
    *,
    area_level: int,
    monster_density: int,
    elite_avg: float,
    possible_immunity_count: int,
    min_area_level: int,
    max_area_level: int,
    max_density: int,
    max_elite_avg: float,
) -> int:
    if max_area_level > min_area_level:
        area_level_score = 40.0 * (area_level - min_area_level) / (max_area_level - min_area_level)
    else:
        area_level_score = 40.0
    density_score = 35 * monster_density / max_density
    elite_score = 25 * elite_avg / max_elite_avg
    immunity_penalty = 3 * possible_immunity_count
    return round(area_level_score + density_score + elite_score - immunity_penalty)


def _is_farmable_area(
    *,
    level_id: int,
    area_level: int,
    monster_density: int,
    elite_max: int,
    monster_pool_len: int,
) -> bool:
    return (
        level_id > 0
        and area_level > 0
        and (monster_density > 0 or elite_max > 0 or monster_pool_len > 0)
    )


def analyze_areas(tables: AreasTablesRecord) -> AreasReport:
    """Compute locale-neutral Hell area farming metrics from parsed Backend tables."""
    monsters_by_id: Dict[str, AreaMonsterRecord] = {
        rec.monster_id: rec for rec in tables.monsters
    }
    maze_by_level_id: Dict[int, AreaMazeRecord] = {
        rec.level_id: rec for rec in tables.mazes
    }
    chests_by_level_id, chest_counts_by_level_id = _collect_super_chests_by_level_id(tables)

    drafts: List[Dict[str, Any]] = []
    for lvl in tables.levels:
        area_level = lvl.mon_lvl_ex_hell or lvl.mon_lvl_hell
        monster_pool_entries: List[AreaMonsterPoolEntry] = []
        for m_id in _monster_pool_ids(lvl):
            m_rec = monsters_by_id.get(m_id)
            if m_rec is None:
                continue
            immunities = tuple(dt for dt, val in m_rec.resists_hell if val >= 100)
            monster_pool_entries.append(
                AreaMonsterPoolEntry(
                    id=m_rec.monster_id,
                    name_key=m_rec.name_key,
                    min_group=m_rec.min_group,
                    max_group=m_rec.max_group,
                    rarity=m_rec.rarity,
                    immunities=immunities,
                    resistances=m_rec.resists_hell,
                )
            )

        if not _is_farmable_area(
            level_id=lvl.level_id,
            area_level=area_level,
            monster_density=lvl.mon_den_hell,
            elite_max=lvl.mon_u_max_hell,
            monster_pool_len=len(monster_pool_entries),
        ):
            continue

        immunity_counts_map: Dict[str, int] = {}
        for m_entry in monster_pool_entries:
            for code in m_entry.immunities:
                immunity_counts_map[code] = immunity_counts_map.get(code, 0) + 1
        possible_immunities = tuple(sorted(immunity_counts_map))
        immunity_counts = tuple(
            (code, immunity_counts_map[code]) for code in possible_immunities
        )

        rooms, chunk_w, chunk_h, chunk_tiles, est_tiles, maze_source = _maze_info(
            lvl, maze_by_level_id.get(lvl.level_id)
        )
        super_chests = chests_by_level_id.get(lvl.level_id, ())
        super_chest_count = chest_counts_by_level_id.get(lvl.level_id, len(super_chests))
        name_key = lvl.level_name_key or lvl.string_name_key or lvl.internal_name or "Unknown Area"

        drafts.append(
            {
                "lvl": lvl,
                "name_key": name_key,
                "area_level": area_level,
                "champion_level": area_level + 2 if area_level else 0,
                "unique_level": area_level + 3 if area_level else 0,
                "elite_avg": (lvl.mon_u_min_hell + lvl.mon_u_max_hell) / 2,
                "possible_immunities": possible_immunities,
                "immunity_counts": immunity_counts,
                "maze": (rooms, chunk_w, chunk_h, chunk_tiles, est_tiles, maze_source),
                "super_chests": super_chests,
                "super_chest_count": super_chest_count,
                "monster_pool": tuple(monster_pool_entries),
            }
        )

    if not drafts:
        return AreasReport(
            schema_version=1,
            summary=AreasSummary(
                total_areas=0,
                super_chest_areas=0,
                sparkly_chest_areas=0,
                top_tier_drop_level=0,
                max_area_level=0,
            ),
            act_ids=(),
            level_breakpoints=(),
            immunity_codes=(),
            string_keys=(),
            areas=(),
        )

    min_area_level = min(d["area_level"] for d in drafts)
    max_area_level = max(d["area_level"] for d in drafts)
    max_unique_level = max(d["unique_level"] for d in drafts)
    top_tier_level = _derive_top_tier_level(tables, max_unique_level)
    max_density = max(max(d["lvl"].mon_den_hell for d in drafts), 1)
    max_elite_avg = max(max(d["elite_avg"] for d in drafts), 1)

    records: List[AreaFarmingRecord] = []
    string_keys: set[str] = set()
    act_ids_set: set[int] = set()
    immunity_codes_set: set[str] = set()
    super_chest_areas = 0
    sparkly_chest_areas = 0

    for d in drafts:
        lvl: AreaLevelRecord = d["lvl"]
        rooms, chunk_w, chunk_h, chunk_tiles, est_tiles, maze_source = d["maze"]
        super_chests: Tuple[AreaSuperChestSource, ...] = d["super_chests"]
        super_chest_count: int = d["super_chest_count"]
        monster_pool: Tuple[AreaMonsterPoolEntry, ...] = d["monster_pool"]
        possible_immunities: Tuple[str, ...] = d["possible_immunities"]

        score = _compute_farm_score(
            area_level=d["area_level"],
            monster_density=lvl.mon_den_hell,
            elite_avg=d["elite_avg"],
            possible_immunity_count=len(possible_immunities),
            min_area_level=min_area_level,
            max_area_level=max_area_level,
            max_density=max_density,
            max_elite_avg=max_elite_avg,
        )
        can_drop_top_tier = bool(d["unique_level"] >= top_tier_level) if top_tier_level else False
        has_super_chest = super_chest_count > 0
        if has_super_chest:
            super_chest_areas += 1
            if any(src.chest_kind == "sparkly" for src in super_chests):
                sparkly_chest_areas += 1

        if lvl.act_id is not None and lvl.act_id >= 0:
            act_ids_set.add(lvl.act_id)
        immunity_codes_set.update(possible_immunities)
        for key in (lvl.level_name_key, lvl.string_name_key, lvl.internal_name, d["name_key"]):
            if key:
                string_keys.add(key)
        for m_entry in monster_pool:
            if m_entry.name_key:
                string_keys.add(m_entry.name_key)
        for src in super_chests:
            if src.object_name_key:
                string_keys.add(src.object_name_key)

        records.append(
            AreaFarmingRecord(
                level_id=lvl.level_id,
                internal_name=lvl.internal_name,
                name_key=d["name_key"],
                level_name_key=lvl.level_name_key,
                string_name_key=lvl.string_name_key,
                act_id=lvl.act_id,
                area_level=d["area_level"],
                champion_level=d["champion_level"],
                unique_level=d["unique_level"],
                can_drop_top_tier=can_drop_top_tier,
                monster_density=lvl.mon_den_hell,
                maze_rooms=rooms,
                maze_chunk_width=chunk_w,
                maze_chunk_height=chunk_h,
                maze_chunk_tiles=chunk_tiles,
                estimated_area_tiles=est_tiles,
                maze_source=maze_source,
                elite_min=lvl.mon_u_min_hell,
                elite_max=lvl.mon_u_max_hell,
                elite_avg=d["elite_avg"],
                possible_immunities=possible_immunities,
                immunity_counts=d["immunity_counts"],
                has_super_chest=has_super_chest,
                super_chest_count=super_chest_count,
                super_chest_sources=super_chests,
                monster_pool=monster_pool,
                farm_score=score,
            )
        )

    records.sort(
        key=lambda rec: (
            -rec.farm_score,
            -rec.area_level,
            -rec.monster_density,
            (rec.name_key or rec.internal_name).casefold(),
            rec.level_id,
        )
    )

    breakpoints = tuple(derive_area_level_breakpoints(rec.area_level for rec in records))
    return AreasReport(
        schema_version=1,
        summary=AreasSummary(
            total_areas=len(records),
            super_chest_areas=super_chest_areas,
            sparkly_chest_areas=sparkly_chest_areas,
            top_tier_drop_level=top_tier_level,
            max_area_level=max_area_level,
        ),
        act_ids=tuple(sorted(act_ids_set)),
        level_breakpoints=breakpoints,
        immunity_codes=tuple(sorted(immunity_codes_set)),
        string_keys=tuple(sorted(string_keys)),
        areas=tuple(records),
    )

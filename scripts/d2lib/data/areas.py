"""Backend loader for area tables and binary ``.ds1`` preset objects.

Strict Backend boundary: parses ``levels.txt``, ``monstats.txt``, ``lvlmaze.txt``,
``lvlprest.txt``, ``objpreset.txt``, ``objects.txt``, item-level bounds, and
``.ds1`` binary object streams into immutable, locale-neutral DTOs, and resolves
referenced D2R string-table, act, and immunity keys. Contains zero farm-score
heuristics, zero breakpoints math, zero diffing, and zero HTML/UI concerns.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import (
    DAMAGE_TYPES,
    D2RepositoryProtocol,
    resolve_act_name,
    resolve_element_name,
    resolve_immunity_label,
    resolve_localized_string,
)

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


@dataclass(frozen=True)
class AreaLevelRecord:
    """Typed, locale-neutral representation of one ``levels.txt`` row."""

    level_id: int
    internal_name: str
    level_name_key: str
    string_name_key: str
    act_id: Optional[int]
    drlg_type: str
    mon_lvl_ex_hell: int
    mon_lvl_hell: int
    mon_den_hell: int
    mon_u_min_hell: int
    mon_u_max_hell: int
    size_x_hell: int
    size_y_hell: int
    size_x: int
    size_y: int
    nmon_ids: Tuple[str, ...]
    mon_ids: Tuple[str, ...]
    umon_ids: Tuple[str, ...]


@dataclass(frozen=True)
class AreaMonsterRecord:
    """Typed, locale-neutral ``monstats.txt`` subset needed by area summaries."""

    monster_id: str
    name_key: str
    min_group: int
    max_group: int
    rarity: int
    resists_hell: Tuple[Tuple[str, int], ...]


@dataclass(frozen=True)
class AreaMazeRecord:
    """Typed, locale-neutral representation of one ``lvlmaze.txt`` row."""

    level_id: int
    rooms_hell: int
    rooms: int
    size_x: int
    size_y: int


@dataclass(frozen=True)
class AreaObjectRecord:
    """Typed representation of one ``objects.txt`` entry."""

    object_id: int
    object_class: str
    name_key: str
    description: str
    init_fn: str


@dataclass(frozen=True)
class AreaObjPresetRecord:
    """Typed representation of one ``objpreset.txt`` entry."""

    act_number: int
    index: int
    object_class: str


@dataclass(frozen=True)
class AreaPresetFileRecord:
    """One ``lvlprest.txt`` ``File1..6`` entry and its parsed ``.ds1`` objects."""

    file_path: str
    typed_objects: Tuple[Tuple[int, int], ...]


@dataclass(frozen=True)
class AreaPresetRecord:
    """Typed representation of one ``lvlprest.txt`` preset row."""

    preset_key: str
    level_id: int
    name: str
    files: Tuple[AreaPresetFileRecord, ...]


@dataclass(frozen=True)
class AreaQualityItemRecord:
    """Typed ``uniqueitems.txt`` / ``setitems.txt`` level & spawnability record."""

    level: int
    disabled: bool
    spawnable: bool
    enabled: bool


@dataclass(frozen=True)
class AreasTablesRecord:
    """Parsed area-farming source tables for one repository snapshot."""

    levels: Tuple[AreaLevelRecord, ...] = ()
    monsters: Tuple[AreaMonsterRecord, ...] = ()
    mazes: Tuple[AreaMazeRecord, ...] = ()
    objects: Tuple[AreaObjectRecord, ...] = ()
    obj_presets: Tuple[AreaObjPresetRecord, ...] = ()
    presets: Tuple[AreaPresetRecord, ...] = ()
    base_item_levels: Tuple[int, ...] = ()
    quality_items: Tuple[AreaQualityItemRecord, ...] = ()
    has_layout_roots: bool = False


def _to_int(value: Any) -> int:
    try:
        return int(str(value or "").strip())
    except ValueError:
        return 0


def _parse_act_id(value: Optional[str]) -> Optional[int]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        act = int(text)
    except ValueError:
        return None
    return act if act >= 0 else None


def _configured_data_dirs(*env_vars: str) -> List[str]:
    """Return deduplicated D2R data directories configured via environment variables."""
    dirs: List[str] = []
    seen: set[str] = set()
    for var in env_vars:
        value = os.environ.get(var, "").strip()
        if not value:
            continue
        norm = os.path.normcase(os.path.abspath(value))
        if norm not in seen:
            seen.add(norm)
            dirs.append(value)
    return dirs


def _tiles_root(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    if os.path.basename(os.path.normpath(path)).lower() == "tiles":
        return path
    direct = os.path.join(path, "global", "tiles")
    if os.path.isdir(direct):
        return direct
    nested = os.path.join(path, "data", "global", "tiles")
    if os.path.isdir(nested):
        return nested
    return direct


def discover_layout_roots(
    game_data_dir: str = "",
    *,
    layout_data_dir: Optional[str] = None,
    retail_data_dir: Optional[str] = None,
) -> List[str]:
    """Discover existing ``global/tiles`` directories in priority order."""
    candidates: List[Optional[str]] = []
    if game_data_dir:
        candidates.extend([
            os.path.join(game_data_dir, "data", "global", "tiles"),
            os.path.join(game_data_dir, "global", "tiles"),
        ])
    candidates.extend([
        _tiles_root(layout_data_dir),
        *[_tiles_root(path) for path in _configured_data_dirs("D2R_LAYOUT_DATA_DIR", "D2R_DATA_DIR")],
        _tiles_root(retail_data_dir)
        if retail_data_dir
        else os.path.join(REPO_ROOT, "data", "retail", "global", "tiles"),
    ])
    roots: List[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate and os.path.isdir(candidate):
            normalized = os.path.normcase(os.path.abspath(candidate))
            if normalized not in seen:
                seen.add(normalized)
                roots.append(candidate)
    return roots


def build_ds1_index(layout_roots: Sequence[str]) -> Dict[str, str]:
    """Index lowercase relative ``.ds1`` paths across ``layout_roots``."""
    index: Dict[str, str] = {}
    for root in layout_roots:
        for current_root, _, files in os.walk(root):
            for filename in files:
                if not filename.lower().endswith(".ds1"):
                    continue
                full_path = os.path.join(current_root, filename)
                rel_path = os.path.relpath(full_path, root).replace("\\", "/").lower()
                index.setdefault(rel_path, full_path)
    return index


def read_ds1_objects(data: bytes) -> List[Tuple[int, int, int, int, int]]:
    """Parse raw object placement records ``(type, id, x, y, flags)`` from a ``.ds1`` file."""
    def read_int(offset: int) -> Tuple[int, int]:
        return struct.unpack_from("<i", data, offset)[0], offset + 4

    def read_cstr(offset: int) -> int:
        end = data.index(0, offset)
        return end + 1

    offset = 0
    version, offset = read_int(offset)
    width, offset = read_int(offset)
    height, offset = read_int(offset)
    width += 1
    height += 1

    if version >= 8:
        _, offset = read_int(offset)

    subst_method = 0
    if version >= 10:
        subst_method, offset = read_int(offset)

    if version >= 3:
        file_count, offset = read_int(offset)
        for _ in range(file_count):
            offset = read_cstr(offset)

    if 9 <= version <= 13:
        offset += 8

    num_walls = 0
    num_floors = 1
    if version >= 4:
        num_walls, offset = read_int(offset)
        if version >= 16:
            num_floors, offset = read_int(offset)

    num_shadows = 1
    num_substitutions = 1 if version >= 10 and subst_method in (1, 2) else 0
    stream_count = num_walls * 2 + num_floors + num_shadows + num_substitutions if version >= 4 else 5
    offset += stream_count * width * height * 4

    objects: List[Tuple[int, int, int, int, int]] = []
    if version >= 3 and offset + 4 <= len(data):
        object_count, offset = read_int(offset)
        for _ in range(object_count):
            object_type, offset = read_int(offset)
            object_id, offset = read_int(offset)
            x, offset = read_int(offset)
            y, offset = read_int(offset)
            flags, offset = read_int(offset)
            objects.append((object_type, object_id, x, y, flags))
    return objects


def _read_ds1_typed_objects(ds1_path: str) -> Tuple[Tuple[int, int], ...]:
    try:
        with open(ds1_path, "rb") as handle:
            data = handle.read()
        objects = read_ds1_objects(data)
        return tuple((object_type, object_id) for object_type, object_id, _, _, _ in objects)
    except (OSError, ValueError, struct.error):
        return ()


def _column_values(row: Mapping[str, str], prefix: str) -> Tuple[str, ...]:
    values: List[str] = []
    for index in range(1, 26):
        val = str(row.get(f"{prefix}{index}", "")).strip()
        if val:
            values.append(val)
    return tuple(values)


def load_areas_tables(
    repo: Optional[D2RepositoryProtocol],
    game_data_dir: str = "",
    *,
    layout_data_dir: Optional[str] = None,
    retail_data_dir: Optional[str] = None,
) -> AreasTablesRecord:
    """Load and parse all TSV tables and ``.ds1`` preset objects for area analysis."""
    if repo is None:
        return AreasTablesRecord()

    levels: List[AreaLevelRecord] = []
    for row in safe_excel_table(repo, "levels"):
        levels.append(
            AreaLevelRecord(
                level_id=_to_int(row.get("Id")),
                internal_name=str(row.get("Name", "")).strip(),
                level_name_key=str(row.get("LevelName", "")).strip(),
                string_name_key=str(row.get("*StringName", "")).strip(),
                act_id=_parse_act_id(row.get("Act")),
                drlg_type=str(row.get("DrlgType", "")).strip(),
                mon_lvl_ex_hell=_to_int(row.get("MonLvlEx(H)")),
                mon_lvl_hell=_to_int(row.get("MonLvl(H)")),
                mon_den_hell=_to_int(row.get("MonDen(H)")),
                mon_u_min_hell=_to_int(row.get("MonUMin(H)")),
                mon_u_max_hell=_to_int(row.get("MonUMax(H)")),
                size_x_hell=_to_int(row.get("SizeX(H)")),
                size_y_hell=_to_int(row.get("SizeY(H)")),
                size_x=_to_int(row.get("SizeX")),
                size_y=_to_int(row.get("SizeY")),
                nmon_ids=_column_values(row, "nmon"),
                mon_ids=_column_values(row, "mon"),
                umon_ids=_column_values(row, "umon"),
            )
        )

    monsters: List[AreaMonsterRecord] = []
    for row in safe_excel_table(repo, "monstats"):
        monster_id = str(row.get("Id", "")).strip()
        if not monster_id:
            continue
        monsters.append(
            AreaMonsterRecord(
                monster_id=monster_id,
                name_key=str(row.get("NameStr", "")).strip() or monster_id,
                min_group=_to_int(row.get("MinGrp")),
                max_group=_to_int(row.get("MaxGrp")),
                rarity=_to_int(row.get("Rarity")),
                resists_hell=tuple(
                    (damage_type, _to_int(row.get(column)))
                    for damage_type, column in DAMAGE_TYPES
                ),
            )
        )

    mazes: List[AreaMazeRecord] = []
    for row in safe_excel_table(repo, "lvlmaze"):
        level_id = _to_int(row.get("Level"))
        if not level_id:
            continue
        mazes.append(
            AreaMazeRecord(
                level_id=level_id,
                rooms_hell=_to_int(row.get("Rooms(H)")),
                rooms=_to_int(row.get("Rooms")),
                size_x=_to_int(row.get("SizeX")),
                size_y=_to_int(row.get("SizeY")),
            )
        )

    objects: List[AreaObjectRecord] = []
    for row in safe_excel_table(repo, "objects"):
        objects.append(
            AreaObjectRecord(
                object_id=_to_int(row.get("*ID")),
                object_class=str(row.get("Class", "")).strip(),
                name_key=str(row.get("Name", "")).strip(),
                description=str(row.get("*Description", "")).strip().strip('"'),
                init_fn=str(row.get("InitFn", "")).strip(),
            )
        )

    obj_presets: List[AreaObjPresetRecord] = []
    for row in safe_excel_table(repo, "objpreset"):
        act_number = _to_int(row.get("Act"))
        index_raw = str(row.get("Index", "")).strip()
        object_class = str(row.get("ObjectClass", "")).strip().lower()
        if act_number <= 0 or not index_raw.isdigit() or not object_class:
            continue
        obj_presets.append(
            AreaObjPresetRecord(
                act_number=act_number,
                index=int(index_raw),
                object_class=object_class,
            )
        )

    layout_roots = discover_layout_roots(
        game_data_dir,
        layout_data_dir=layout_data_dir,
        retail_data_dir=retail_data_dir,
    )
    ds1_index = build_ds1_index(layout_roots) if layout_roots else {}
    ds1_objects_cache: Dict[str, Tuple[Tuple[int, int], ...]] = {}

    presets: List[AreaPresetRecord] = []
    if layout_roots:
        for row_idx, row in enumerate(safe_excel_table(repo, "lvlprest")):
            preset_key = str(row.get("Def", "")).strip() or str(row.get("Name", "")).strip() or f"row:{row_idx}"
            file_records: List[AreaPresetFileRecord] = []
            for idx in range(1, 7):
                raw_file = str(row.get(f"File{idx}", "")).strip()
                if not raw_file:
                    continue
                ds1_key = raw_file.replace("\\", "/").lstrip("/").lower()
                ds1_path = ds1_index.get(ds1_key)
                typed_objects: Tuple[Tuple[int, int], ...] = ()
                if ds1_path:
                    if ds1_path not in ds1_objects_cache:
                        ds1_objects_cache[ds1_path] = _read_ds1_typed_objects(ds1_path)
                    typed_objects = ds1_objects_cache[ds1_path]
                file_records.append(
                    AreaPresetFileRecord(
                        file_path=raw_file.replace("\\", "/"),
                        typed_objects=typed_objects,
                    )
                )
            presets.append(
                AreaPresetRecord(
                    preset_key=preset_key,
                    level_id=_to_int(row.get("LevelId")),
                    name=str(row.get("Name", "")).strip(),
                    files=tuple(file_records),
                )
            )

    base_item_levels: List[int] = []
    for table_name in ("weapons", "armor"):
        for row in safe_excel_table(repo, table_name):
            level = _to_int(row.get("level"))
            if level > 0:
                base_item_levels.append(level)

    quality_items: List[AreaQualityItemRecord] = []
    for table_name in ("uniqueitems", "setitems"):
        for row in safe_excel_table(repo, table_name):
            quality_items.append(
                AreaQualityItemRecord(
                    level=_to_int(row.get("lvl")),
                    disabled=str(row.get("disabled", "")).strip() in {"1", "true", "TRUE"},
                    spawnable=str(row.get("spawnable", "1")).strip() != "0",
                    enabled=str(row.get("enabled", "1")).strip() != "0",
                )
            )

    return AreasTablesRecord(
        levels=tuple(levels),
        monsters=tuple(monsters),
        mazes=tuple(mazes),
        objects=tuple(objects),
        obj_presets=tuple(obj_presets),
        presets=tuple(presets),
        base_item_levels=tuple(base_item_levels),
        quality_items=tuple(quality_items),
        has_layout_roots=bool(layout_roots),
    )


def _resolve_area_chain_name(
    repos: Sequence[D2RepositoryProtocol],
    level_name_key: str,
    string_name_key: str,
    internal_name: str,
) -> str:
    """Resolve an area display name across ``LevelName``, ``*StringName``, and ``Name``."""
    if level_name_key:
        for candidate_repo in repos:
            text = resolve_localized_string(candidate_repo, level_name_key)
            if text:
                return text
    if string_name_key:
        for candidate_repo in repos:
            text = resolve_localized_string(candidate_repo, string_name_key)
            if text:
                return text
        return string_name_key
    if internal_name:
        for candidate_repo in repos:
            text = resolve_localized_string(candidate_repo, internal_name)
            if text:
                return text
        return internal_name
    return level_name_key or "Unknown Area"


def resolve_area_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    act_ids: Iterable[int] = (),
    immunity_codes: Iterable[str] = (),
    *,
    area_name_chains: Iterable[Tuple[str, str, str]] = (),
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve all area names, monster names, chest names, act labels, and immunity labels."""
    chains = tuple(area_name_chains)
    all_keys: set[str] = {str(k).strip() for k in string_keys if str(k).strip()}
    for lvl_key, str_key, int_name in chains:
        for part in (lvl_key, str_key, int_name):
            if str(part or "").strip():
                all_keys.add(str(part).strip())

    resolved = resolve_string_keys(repo, all_keys, fallback_repos=fallback_repos)
    repos = [r for r in (repo, *fallback_repos) if r is not None]
    for level_name_key, string_name_key, internal_name in chains:
        primary_key = level_name_key or string_name_key or internal_name
        if not primary_key:
            continue
        resolved[primary_key] = _resolve_area_chain_name(
            repos,
            level_name_key,
            string_name_key,
            internal_name,
        )

    str_repo = repos[0] if repos else None
    for act_id in sorted({int(a) for a in act_ids if a is not None and int(a) >= 0}):
        resolved[f"act.label.{act_id}"] = resolve_act_name(str_repo, act_id)

    codes = sorted(
        {str(c).strip() for c in immunity_codes if str(c).strip()}
        | {dt for dt, _ in DAMAGE_TYPES}
    )
    for code in codes:
        resolved[f"immunity.label.{code}"] = resolve_immunity_label(str_repo, code)
        resolved[f"immunity.element.{code}"] = resolve_element_name(str_repo, code)
    return resolved

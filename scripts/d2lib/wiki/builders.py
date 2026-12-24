from __future__ import annotations
import binascii
import csv
import json
import os
import re
import struct
import zlib
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlencode
import io
import warnings

try:  # Pillow encodes the published icons as WebP; without it they stay PNG.
    from PIL import Image as _PILImage, features as _pil_features

    _WEBP_AVAILABLE = bool(_pil_features.check("webp"))
except ImportError:  # pragma: no cover - depends on the environment
    _PILImage = None
    _WEBP_AVAILABLE = False

from d2lib.data.areas import (
    build_ds1_index,
    discover_layout_roots,
    load_areas_tables,
    read_ds1_objects,
    resolve_area_strings,
)
from d2lib.data.catalog import load_item_tier_tables
from d2lib.domain.areas import analyze_areas, derive_area_level_breakpoints
from d2lib.repository import (
    D2Repository,
    D2RepositoryProtocol,
    resolve_act_name,
)
from d2lib.models import BaseItemFamilyDTO, MiscGroupDTO

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def _configured_data_dirs(*env_vars: str) -> List[str]:
    """Returns deduplicated D2R data directories explicitly configured via environment variables."""
    dirs: List[str] = []
    seen = set()
    for var in env_vars:
        value = os.environ.get(var, "").strip()
        if not value:
            continue
        norm = os.path.normcase(os.path.abspath(value))
        if norm not in seen:
            seen.add(norm)
            dirs.append(value)
    return dirs


def _nearest_breakpoint_value(target: int, distinct: List[int]) -> int:
    multiples = [value for value in distinct if value % 5 == 0]
    snap = min(multiples, key=lambda value: (abs(value - target), value), default=None)
    if snap is not None and abs(snap - target) <= 5:
        return snap
    return min(distinct, key=lambda value: (abs(value - target), value))


def derive_item_drop_level_breakpoints(drop_levels: Iterable[int], *, max_dense_options: int = 8) -> List[int]:
    """Derives dynamic item drop-level filter breakpoints from analyzed unique and set items."""
    values = sorted(int(value) for value in drop_levels if int(value) > 0)
    distinct = sorted(set(values))
    if not distinct or len(distinct) <= max_dense_options:
        return distinct

    count = len(values)
    p50 = values[int((count - 1) * 0.50)]
    p75 = values[int((count - 1) * 0.75)]
    p90 = values[int((count - 1) * 0.90)]
    p75_tail = [value for value in distinct if value >= p75]
    tail_start = p75 if len(p75_tail) <= max_dense_options else p90
    tail = [value for value in distinct if value >= tail_start]
    anchor_targets = [p50, (p50 + tail_start) // 2] if tail_start == p75 else [p50, p75]
    anchors = [
        candidate
        for candidate in (_nearest_breakpoint_value(target, distinct) for target in anchor_targets)
        if candidate < tail_start - 4
    ]
    return sorted(set(anchors + tail))


class AreaFarmingDataBuilder:
    """Compatibility facade delegating area loading/analysis to Backend + Business layers."""

    _read_ds1_objects = staticmethod(read_ds1_objects)

    def __init__(
        self,
        game_data_dir: str,
        layout_data_dir: Optional[str] = None,
        repository: Optional[D2RepositoryProtocol] = None,
        retail_data_dir: Optional[str] = None,
    ):
        self.game_data_dir = game_data_dir
        self.layout_data_dir = layout_data_dir
        self.retail_data_dir = retail_data_dir
        self.repository: D2RepositoryProtocol = repository or D2Repository(game_data_dir)
        self.layout_roots = discover_layout_roots(
            game_data_dir,
            layout_data_dir=layout_data_dir,
            retail_data_dir=retail_data_dir,
        )
        self._ds1_index: Optional[Dict[str, str]] = None

    def _resolve_ds1_path(self, ds1_file: str) -> Optional[str]:
        if self._ds1_index is None:
            self._ds1_index = build_ds1_index(self.layout_roots)
        key = ds1_file.replace("\\", "/").lstrip("/").lower()
        return self._ds1_index.get(key)

    def build(self) -> List[Dict[str, Any]]:
        tables = load_areas_tables(
            self.repository,
            self.game_data_dir,
            layout_data_dir=self.layout_data_dir,
            retail_data_dir=self.retail_data_dir,
        )
        report = analyze_areas(tables)
        if not report.areas:
            return []

        strings = resolve_area_strings(
            self.repository,
            report.string_keys,
            report.act_ids,
            report.immunity_codes,
            area_name_chains=report.area_name_chains(),
        )
        rows: List[Dict[str, Any]] = []
        for area in report.areas:
            display_name = strings.get(area.name_key, area.name_key or "Unknown Area")
            act_label = (
                strings.get(f"act.label.{area.act_id}", resolve_act_name(self.repository, area.act_id))
                if area.act_id is not None and area.act_id >= 0
                else "Unknown"
            )
            immunity_labels = {
                code: strings.get(f"immunity.element.{code}", code)
                for code in area.possible_immunities
            }
            immunity_descriptions = {
                code: strings.get(f"immunity.label.{code}", code)
                for code in area.possible_immunities
            }
            super_chests = [
                {
                    "object_id": src.object_id,
                    "object_class": src.object_class,
                    "object_name": strings.get(src.object_name_key, src.object_name_key),
                    "chest_kind": src.chest_kind,
                    "description": src.description,
                    "file": src.file,
                    "count": src.count,
                }
                for src in area.super_chest_sources
            ]
            monster_pool = [
                {
                    "id": m.id,
                    "name": strings.get(m.name_key, m.name_key),
                    "min_group": m.min_group,
                    "max_group": m.max_group,
                    "rarity": m.rarity,
                    "immunities": list(m.immunities),
                    "resistances": dict(m.resistances),
                }
                for m in area.monster_pool
            ]
            monsters_text = " ".join(
                f"{m['id']} {m['name']} {' '.join(m['immunities'])}" for m in monster_pool
            )
            immunity_terms = " ".join([*immunity_labels.values(), *immunity_descriptions.values()])
            chest_text = " ".join(
                f"{'sparkly chest' if s['chest_kind'] == 'sparkly' else 'super chest'} {s['object_name']} {s['object_class']} {s['description']} {s['file']}"
                for s in super_chests
            )
            maze_text = (
                f"rooms {area.maze_rooms} "
                f"chunk {area.maze_chunk_width}x{area.maze_chunk_height} "
                f"tiles {area.estimated_area_tiles}"
            )
            search_text = (
                f"{display_name} {act_label} {area.internal_name} {area.string_name_key} "
                f"{area.level_name_key} {monsters_text} {immunity_terms} {chest_text} {maze_text}"
            )
            rows.append({
                "display_name": display_name,
                "internal_name": area.internal_name,
                "level_id": area.level_id,
                "act_id": area.act_id,
                "act": act_label,
                "area_level": area.area_level,
                "champion_level": area.champion_level,
                "unique_level": area.unique_level,
                "can_drop_top_tier": area.can_drop_top_tier,
                "monster_density": area.monster_density,
                "maze_rooms": area.maze_rooms,
                "maze_chunk_width": area.maze_chunk_width,
                "maze_chunk_height": area.maze_chunk_height,
                "maze_chunk_tiles": area.maze_chunk_tiles,
                "estimated_area_tiles": area.estimated_area_tiles,
                "maze_source": area.maze_source,
                "elite_min": area.elite_min,
                "elite_max": area.elite_max,
                "elite_avg": area.elite_avg,
                "possible_immunities": list(area.possible_immunities),
                "immunity_counts": dict(area.immunity_counts),
                "immunity_labels": immunity_labels,
                "immunity_descriptions": immunity_descriptions,
                "has_super_chest": area.has_super_chest,
                "super_chest_count": area.super_chest_count,
                "super_chest_sources": super_chests,
                "monster_pool": monster_pool,
                "farm_score": area.farm_score,
                "search_text": search_text,
            })

        return sorted(
            rows,
            key=lambda r: (-r["farm_score"], -r["area_level"], -r["monster_density"], r["display_name"].lower()),
        )


class ItemIconExporter:
    # Largest box an item icon is drawn in (site.css: .misc-item-icon / .base-item-icon,
    # 38x50; card, set and rune icons are smaller). Icons are stored at up to
    # ICON_DENSITY x that box; HD sprites (up to ~175x350) are box-downscaled to fit.
    ICON_DISPLAY_BOX = (38, 50)
    ICON_DENSITY = 2
    WEBP_OPTIONS = {"quality": 90, "alpha_quality": 100, "method": 4}  # method 6: ~3% smaller, 60x slower

    def __init__(
        self,
        writer: Any, # WikiOutputWriter
        game_data_dir: str,
        retail_data_dir: str,
        output_prefix: str = "assets/item-icons",
        repository: Optional[D2RepositoryProtocol] = None,
        emit_assets: bool = True,
        repo_icon_dir: Optional[str] = None,
        image_format: Optional[str] = None,
    ):
        self.writer = writer
        if image_format is None:
            image_format = "webp" if _WEBP_AVAILABLE else "png"
            if not _WEBP_AVAILABLE and emit_assets:
                warnings.warn("Pillow with WebP support is not installed; item icons are written as PNG", stacklevel=2)
        if image_format not in ("png", "webp"):
            raise ValueError(f"Unsupported icon format {image_format!r}")
        if image_format == "webp" and not _WEBP_AVAILABLE:
            raise RuntimeError("WebP icons need Pillow with WebP support (pip install -r requirements.txt)")
        self.image_format = image_format
        self.game_data_dir = game_data_dir
        self.retail_data_dir = retail_data_dir
        self.output_prefix = output_prefix
        self.emit_assets = emit_assets
        self.repo_icon_dir = (
            repo_icon_dir
            if repo_icon_dir is not None
            else os.path.join(REPO_ROOT, "docs", "wiki", "assets", "item-icons")
        )
        self._written: set[str] = set()
        self._item_asset_maps = [self._load_item_asset_map(path) for path in self._hd_item_manifest_paths()]
        self._unique_asset_maps = [self._load_quality_asset_map(path) for path in self._hd_quality_manifest_paths("uniques.json")]
        self._set_asset_maps = [self._load_quality_asset_map(path) for path in self._hd_quality_manifest_paths("sets.json")]
        self._item_tiers = self._load_item_tiers(repository)

    def attach_base_item_icons(self, families: List[BaseItemFamilyDTO]) -> None:
        for family in families:
            for item in family["members"]:
                item["icon_src"] = self.export_icon(
                    output_key=str(item.get("code", "") or item.get("icon_key", "")),
                    item_code=str(item.get("code", "")),
                    icon_key=str(item.get("icon_key", "")),
                )

    def attach_misc_item_icons(self, groups: List[MiscGroupDTO]) -> None:
        for group in groups:
            for item in group["members"]:
                item["icon_src"] = self.export_icon(
                    output_key=str(item.get("code", "") or item.get("icon_key", "")),
                    item_code=str(item.get("code", "")),
                    icon_key=str(item.get("icon_key", "")),
                )

    def export_icon(
        self,
        output_key: str,
        item_code: str = "",
        icon_key: str = "",
        quality_family: str = "",
        quality_key: str = "",
    ) -> str:
        item_code = item_code.strip()
        icon_key = icon_key.strip()
        quality_family = quality_family.strip()
        quality_key = quality_key.strip()
        if not output_key and not item_code and not icon_key and not quality_key:
            return ""

        relative_path = (
            f"{self.output_prefix}/{self._safe_icon_name(output_key or item_code or icon_key or quality_key)}.{self.image_format}"
        )
        if relative_path not in self._written:
            png_bytes = self._icon_png_bytes(item_code, icon_key, quality_family, quality_key, output_key=output_key)
            if not png_bytes:
                return ""
            if self.emit_assets:
                png_bytes = self._fit_icon_png(png_bytes)
                if self.image_format == "webp":
                    png_bytes = self._png_to_webp(png_bytes)
                self.writer.write_bytes(relative_path, png_bytes)
            self._written.add(relative_path)

        return relative_path

    def _icon_png_bytes(
        self,
        item_code: str,
        icon_key: str,
        quality_family: str = "",
        quality_key: str = "",
        output_key: str = "",
    ) -> Optional[bytes]:
        # Priority 1: Check for pre-existing icons in the repo (docs/wiki/assets/item-icons/)
        # This ensures GitHub Actions builds use the high-quality icons we've tracked.
        repo_icon_name = self._safe_icon_name(output_key or item_code or icon_key or quality_key)
        repo_icon_path = os.path.join(self.repo_icon_dir, f"{repo_icon_name}.png")
        if os.path.isfile(repo_icon_path):
            try:
                with open(repo_icon_path, "rb") as f:
                    return f.read()
            except OSError:
                pass

        # Priority 2: Try to decode from HD game assets
        hd_sprite_path = self._find_quality_hd_sprite(quality_family, quality_key, item_code)
        if not hd_sprite_path:
            hd_sprite_path = self._find_hd_sprite(item_code)
        if hd_sprite_path:
            hd_png = self._sprite_to_png(hd_sprite_path)
            if hd_png:
                return hd_png

        # Priority 3: Try to decode from classic DC6 assets
        dc6_path = self._find_dc6(icon_key)
        if dc6_path:
            return self._dc6_to_png(dc6_path)

        # Priority 4: Try to decode from standard sprite assets
        sprite_path = self._find_sprite(icon_key)
        if sprite_path:
            return self._sprite_to_png(sprite_path)

        # Priority 4b: Fall back to committed base-item PNG in docs/wiki/assets/item-icons/{item_code}.png
        base_icon_name = self._safe_icon_name(item_code) if item_code else ""
        if base_icon_name and base_icon_name != repo_icon_name:
            base_icon_path = os.path.join(self.repo_icon_dir, f"{base_icon_name}.png")
            if os.path.isfile(base_icon_path):
                try:
                    with open(base_icon_path, "rb") as f:
                        return f.read()
                except OSError:
                    pass

        # Priority 5: Procedural fallback for runes
        if re.fullmatch(r"r\d{2}", item_code.lower()):
            return self._fallback_rune_png(item_code)

        return None

    def _fallback_rune_png(self, rune_code: str) -> bytes:
        number = int(rune_code[1:]) if rune_code[1:].isdigit() else 0
        width = 34
        height = 34
        pixels = bytearray(width * height * 4)
        bg = (255, 255, 255, 0)
        edge = (54, 51, 48, 255)
        stone = (145, 142, 136, 255)
        light = (188, 185, 178, 255)
        shadow = (84, 80, 76, 255)
        mark = (43, 42, 40, 255)

        for y in range(height):
            for x in range(width):
                index = (y * width + x) * 4
                color = bg
                cx = abs(x - 16.5)
                cy = abs(y - 16.5)
                if (cx / 14.5) + (cy / 15.5) <= 1:
                    color = stone
                    if x + y < 24:
                        color = light
                    if x + y > 42:
                        color = shadow
                if (cx / 15.5) + (cy / 16.5) <= 1 and (cx / 13.5) + (cy / 14.5) > 1:
                    color = edge
                pixels[index : index + 4] = bytes(color)

        strokes = [
            ((16, 8), (16, 26)),
            ((10, 14), (23, 14)),
            ((11, 22), (23, 10)),
            ((10, 10), (24, 24)),
            ((9, 20), (16, 10)),
            ((17, 10), (25, 20)),
        ]
        for bit, stroke in enumerate(strokes):
            if number & (1 << bit):
                self._draw_line_rgba(pixels, width, height, stroke[0], stroke[1], mark)

        return self._png_rgba(width, height, bytes(pixels))

    @staticmethod
    def _draw_line_rgba(
        pixels: bytearray,
        width: int,
        height: int,
        start: Tuple[int, int],
        end: Tuple[int, int],
        color: Tuple[int, int, int, int],
    ) -> None:
        x0, y0 = start
        x1, y1 = end
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            for oy in (-1, 0, 1):
                for ox in (-1, 0, 1):
                    x = x0 + ox
                    y = y0 + oy
                    if 0 <= x < width and 0 <= y < height:
                        index = (y * width + x) * 4
                        if pixels[index + 3]:
                            pixels[index : index + 4] = bytes(color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def _find_quality_hd_sprite(self, family: str, quality_key: str, item_code: str) -> Optional[str]:
        family = family.strip().lower()
        quality_key = self._quality_asset_key(quality_key)
        if not family or not quality_key:
            return None

        maps = self._unique_asset_maps if family == "unique" else self._set_asset_maps if family == "set" else []
        for asset_map in maps:
            variants = asset_map.get(quality_key, {})
            if not variants:
                continue

            tier = self._item_code_tier(item_code)
            for variant in [tier, "normal", "uber", "ultra"]:
                asset = variants.get(variant, "").strip()
                if not asset:
                    continue
                sprite_path = self._find_hd_sprite_by_asset(asset)
                if sprite_path:
                    return sprite_path
        return None

    def _find_hd_sprite(self, item_code: str) -> Optional[str]:
        item_code = item_code.lower().strip()
        if not item_code:
            return None

        for asset_map in self._item_asset_maps:
            asset = asset_map.get(item_code, "").strip()
            if not asset:
                continue
            sprite_path = self._find_hd_sprite_by_asset(asset)
            if sprite_path:
                return sprite_path
        return None

    def _find_hd_sprite_by_asset(self, asset: str) -> Optional[str]:
        asset_parts = [part for part in asset.replace("\\", "/").split("/") if part]
        for ui_root in self._hd_item_ui_roots():
            for group in ("weapon", "armor", "misc"):
                candidate = os.path.join(ui_root, group, *asset_parts) + ".sprite"
                if os.path.isfile(candidate):
                    return candidate
        return None

    def _hd_item_manifest_paths(self) -> List[str]:
        candidates = [
            os.path.join(self.game_data_dir, "data", "hd", "items", "items.json"),
            os.path.join(self.retail_data_dir, "hd", "items", "items.json"),
            *[
                os.path.join(data_dir, "hd", "items", "items.json")
                for data_dir in _configured_data_dirs("D2R_RETAIL_DATA_DIR", "D2R_DATA_DIR")
            ],
        ]
        return [path for path in candidates if os.path.isfile(path)]

    def _hd_quality_manifest_paths(self, filename: str) -> List[str]:
        candidates = [
            os.path.join(self.game_data_dir, "data", "hd", "items", filename),
            os.path.join(self.retail_data_dir, "hd", "items", filename),
            *[
                os.path.join(data_dir, "hd", "items", filename)
                for data_dir in _configured_data_dirs("D2R_RETAIL_DATA_DIR", "D2R_DATA_DIR")
            ],
        ]
        return [path for path in candidates if os.path.isfile(path)]

    def _hd_item_ui_roots(self) -> List[str]:
        candidates = [
            os.path.join(self.game_data_dir, "data", "hd", "global", "ui", "items"),
            os.path.join(self.retail_data_dir, "hd", "global", "ui", "items"),
            *[
                os.path.join(data_dir, "hd", "global", "ui", "items")
                for data_dir in _configured_data_dirs("D2R_RETAIL_DATA_DIR", "D2R_DATA_DIR")
            ],
        ]
        return [path for path in candidates if os.path.isdir(path)]

    @staticmethod
    def _load_item_asset_map(path: str) -> Dict[str, str]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                rows = json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}

        assets: Dict[str, str] = {}
        if not isinstance(rows, list):
            return assets

        for row in rows:
            if not isinstance(row, dict):
                continue
            for code, payload in row.items():
                if isinstance(payload, dict):
                    asset = str(payload.get("asset", "")).strip()
                    if asset:
                        assets[str(code).lower()] = asset
        return assets

    @staticmethod
    def _load_quality_asset_map(path: str) -> Dict[str, Dict[str, str]]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                rows = json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}

        assets: Dict[str, Dict[str, str]] = {}
        if not isinstance(rows, list):
            return assets

        for row in rows:
            if not isinstance(row, dict):
                continue
            for key, payload in row.items():
                if not isinstance(payload, dict):
                    continue
                variants = {
                    variant: str(payload.get(variant, "")).strip()
                    for variant in ("normal", "uber", "ultra")
                    if str(payload.get(variant, "")).strip()
                }
                if variants:
                    assets[ItemIconExporter._quality_asset_key(str(key))] = variants
        return assets

    @staticmethod
    def _quality_asset_key(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")

    @staticmethod
    def _read_excel_rows(path: str) -> List[Dict[str, str]]:
        csv.field_size_limit(1000000)
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
                return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
        except OSError:
            return []

    def _load_item_tiers(self, repository: Optional[D2RepositoryProtocol]) -> Dict[str, str]:
        fallback_dirs = (
            self.game_data_dir,
            self.retail_data_dir,
            *_configured_data_dirs("D2R_RETAIL_DATA_DIR", "D2R_DATA_DIR"),
        )
        tables = load_item_tier_tables(repository, fallback_dirs=fallback_dirs)
        rows: List[Dict[str, str]] = [
            *tables.get("weapons", []),
            *tables.get("armor", []),
        ]

        tiers: Dict[str, str] = {}
        # Pass 1: infer tier from normcode / ubercode / ultracode relationships.
        for row in rows:
            norm = str(row.get("normcode") or "").strip().lower()
            uber = str(row.get("ubercode") or "").strip().lower()
            ultra = str(row.get("ultracode") or "").strip().lower()
            if norm:
                tiers.setdefault(norm, "normal")
            if uber and uber != norm:
                tiers[uber] = "uber"
            if ultra and ultra != norm and ultra != uber:
                tiers[ultra] = "ultra"

        # Pass 2: each row's own code takes precedence for standalone items (norm == uber == ultra).
        for row in rows:
            code = str(row.get("code") or "").strip().lower()
            if not code:
                continue
            norm = str(row.get("normcode") or "").strip().lower()
            uber = str(row.get("ubercode") or "").strip().lower()
            ultra = str(row.get("ultracode") or "").strip().lower()
            if norm and code == norm:
                tiers[code] = "normal"
            elif ultra and code == ultra:
                tiers[code] = "ultra"
            elif uber and code == uber:
                tiers[code] = "uber"
        return tiers

    def _item_code_tier(self, item_code: str) -> str:
        code = item_code.strip().lower()
        if not code:
            return "normal"
        return self._item_tiers.get(code, "normal")

    def _find_dc6(self, icon_key: str) -> Optional[str]:
        filename = f"{icon_key.lower()}.dc6"
        for item_dir in self._classic_item_dirs():
            candidate = os.path.join(item_dir, filename)
            if os.path.isfile(candidate):
                return candidate
        return None

    def _classic_item_dirs(self) -> List[str]:
        candidates = [
            os.path.join(self.game_data_dir, "data", "global", "items"),
            os.path.join(self.retail_data_dir, "global", "items"),
            *[
                os.path.join(data_dir, "global", "items")
                for data_dir in _configured_data_dirs("D2R_RETAIL_DATA_DIR", "D2R_DATA_DIR")
            ],
        ]
        return [path for path in candidates if os.path.isdir(path)]

    def _find_sprite(self, icon_key: str) -> Optional[str]:
        filename = f"{icon_key.lower()}.sprite"
        roots = [
            os.path.join(self.game_data_dir, "data", "hd", "global", "ui", "items"),
            os.path.join(self.retail_data_dir, "hd", "global", "ui", "items"),
        ]
        for root in roots:
            if not os.path.isdir(root):
                continue
            for current_root, _, files in os.walk(root):
                lower_files = {filename.lower(): filename for filename in files}
                if filename in lower_files:
                    return os.path.join(current_root, lower_files[filename])
        return None

    def _dc6_to_png(self, path: str) -> Optional[bytes]:
        try:
            with open(path, "rb") as f:
                data = f.read()
            if len(data) < 60:
                return None

            directions, frames = struct.unpack_from("<2I", data, 16)
            if directions < 1 or frames < 1:
                return None

            frame_offset = struct.unpack_from("<I", data, 24)[0]
            if frame_offset + 32 > len(data):
                return None

            _, width, height, _, _, _, _, encoded_length = struct.unpack_from("<8I", data, frame_offset)
            if width <= 0 or height <= 0:
                return None

            palette = self._palette_bytes(path)
            if not palette:
                return None

            pixels = bytearray(width * height * 4)
            x = 0
            y = height - 1
            pos = frame_offset + 32
            end = min(len(data), pos + encoded_length)

            while pos < end and y >= 0:
                command = data[pos]
                pos += 1

                if command == 0x80:
                    x = 0
                    y -= 1
                elif command & 0x80:
                    x += command & 0x7F
                else:
                    count = command
                    for color_index in data[pos : pos + count]:
                        if x < width and y >= 0:
                            palette_index = color_index * 3
                            pixel_index = (y * width + x) * 4
                            pixels[pixel_index] = palette[palette_index + 2]
                            pixels[pixel_index + 1] = palette[palette_index + 1]
                            pixels[pixel_index + 2] = palette[palette_index]
                            pixels[pixel_index + 3] = 255
                        x += 1
                    pos += count

            trimmed_width, trimmed_height, trimmed_pixels = self._trim_transparent_rgba(width, height, bytes(pixels))
            return self._png_rgba(trimmed_width, trimmed_height, trimmed_pixels)
        except (OSError, struct.error, IndexError, ValueError):
            return None

    def _palette_bytes(self, dc6_path: str) -> Optional[bytes]:
        item_dir = os.path.dirname(dc6_path)
        candidates = [
            os.path.join(self.retail_data_dir, "global", "palette", "act1", "pal.dat"),
            *[
                os.path.join(data_dir, "global", "palette", "act1", "pal.dat")
                for data_dir in _configured_data_dirs("D2R_RETAIL_DATA_DIR", "D2R_DATA_DIR")
            ],
            os.path.join(item_dir, "..", "palette", "grey.dat"),
        ]
        for candidate in candidates:
            normalized = os.path.abspath(candidate)
            if os.path.isfile(normalized):
                with open(normalized, "rb") as f:
                    palette = f.read(768)
                if len(palette) == 768:
                    return palette
        return None

    def _sprite_to_png(self, path: str) -> Optional[bytes]:
        try:
            with open(path, "rb") as f:
                data = f.read()
            if len(data) < 40 or data[:4] != b"SpA1":
                return None
            width = int.from_bytes(data[6:8], "little")
            height = int.from_bytes(data[12:16], "little")
            cell_height = int.from_bytes(data[8:10], "little")
            if width <= 0 or height <= 0:
                height = cell_height
            pixel_count = width * height * 4
            if width <= 0 or height <= 0 or len(data) < 40 + pixel_count:
                return None
            trimmed_width, trimmed_height, trimmed_pixels = self._trim_transparent_rgba(
                width,
                height,
                data[40 : 40 + pixel_count],
            )
            return self._png_rgba(trimmed_width, trimmed_height, trimmed_pixels)
        except OSError:
            return None

    @staticmethod
    def _trim_transparent_rgba(width: int, height: int, rgba: bytes, padding: int = 2) -> Tuple[int, int, bytes]:
        min_x = width
        min_y = height
        max_x = -1
        max_y = -1

        for y in range(height):
            for x in range(width):
                if rgba[((y * width + x) * 4) + 3] == 0:
                    continue
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)

        if max_x < min_x or max_y < min_y:
            return width, height, rgba

        min_x = max(0, min_x - padding)
        min_y = max(0, min_y - padding)
        max_x = min(width - 1, max_x + padding)
        max_y = min(height - 1, max_y + padding)
        trimmed_width = max_x - min_x + 1
        trimmed_height = max_y - min_y + 1
        trimmed = bytearray(trimmed_width * trimmed_height * 4)

        for y in range(trimmed_height):
            src_start = (((min_y + y) * width) + min_x) * 4
            src_end = src_start + (trimmed_width * 4)
            dest_start = y * trimmed_width * 4
            trimmed[dest_start : dest_start + (trimmed_width * 4)] = rgba[src_start:src_end]

        return trimmed_width, trimmed_height, bytes(trimmed)

    @classmethod
    def _png_to_webp(cls, png_bytes: bytes) -> bytes:
        with _PILImage.open(io.BytesIO(png_bytes)) as image:
            image = image.convert("RGBA")
            out = io.BytesIO()
            image.save(out, "WEBP", **cls.WEBP_OPTIONS)
            return out.getvalue()

    @classmethod
    def _fit_icon_png(cls, png_bytes: bytes) -> bytes:
        """Downscale an icon by the largest whole factor that keeps ICON_DENSITY x its display size.

        Only PNGs in the exporter's own format (8-bit RGBA, unfiltered rows) are decoded;
        anything else is returned unchanged.
        """
        decoded = cls._decode_rgba_png(png_bytes)
        if decoded is None:
            return png_bytes
        width, height, rgba = decoded
        box_w, box_h = (side * cls.ICON_DENSITY for side in cls.ICON_DISPLAY_BOX)
        factor = int(max(width / box_w, height / box_h))
        if factor < 2:
            return png_bytes
        return cls._png_rgba(*cls._box_downscale_rgba(width, height, rgba, factor))

    @staticmethod
    def _decode_rgba_png(png_bytes: bytes) -> Optional[Tuple[int, int, bytes]]:
        if png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        pos, width, height, idat = 8, 0, 0, []
        try:
            while pos + 8 <= len(png_bytes):
                length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
                kind = png_bytes[pos + 4 : pos + 8]
                payload = png_bytes[pos + 8 : pos + 8 + length]
                pos += 12 + length
                if kind == b"IHDR":
                    width, height, depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", payload)
                    if (depth, color_type, interlace) != (8, 6, 0):
                        return None
                elif kind == b"IDAT":
                    idat.append(payload)
            raw = zlib.decompress(b"".join(idat))
        except (struct.error, zlib.error):
            return None
        stride = width * 4
        if not width or not height or len(raw) != height * (stride + 1):
            return None
        rows = []
        for row in range(height):
            start = row * (stride + 1)
            if raw[start] != 0:
                return None
            rows.append(raw[start + 1 : start + 1 + stride])
        return width, height, b"".join(rows)

    @staticmethod
    def _box_downscale_rgba(width: int, height: int, rgba: bytes, factor: int) -> Tuple[int, int, bytes]:
        """Average factor x factor blocks; colour is alpha-weighted so edges don't darken."""
        out_w, out_h = width // factor, height // factor
        out = bytearray(out_w * out_h * 4)
        stride = width * 4
        cells = factor * factor
        for oy in range(out_h):
            rows = [rgba[(oy * factor + dy) * stride : (oy * factor + dy + 1) * stride] for dy in range(factor)]
            for ox in range(out_w):
                red = green = blue = alpha = 0
                x0 = ox * factor * 4
                for row in rows:
                    for i in range(x0, x0 + factor * 4, 4):
                        a = row[i + 3]
                        if a:
                            alpha += a
                            red += row[i] * a
                            green += row[i + 1] * a
                            blue += row[i + 2] * a
                if alpha:
                    o = (oy * out_w + ox) * 4
                    half = alpha // 2
                    out[o] = (red + half) // alpha
                    out[o + 1] = (green + half) // alpha
                    out[o + 2] = (blue + half) // alpha
                    out[o + 3] = (alpha + cells // 2) // cells
        return out_w, out_h, bytes(out)

    @staticmethod
    def _png_rgba(width: int, height: int, rgba: bytes) -> bytes:
        def chunk(kind: bytes, payload: bytes) -> bytes:
            crc = binascii.crc32(kind + payload) & 0xFFFFFFFF
            return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

        rows = []
        stride = width * 4
        for row_index in range(height):
            start = row_index * stride
            rows.append(b"\x00" + rgba[start : start + stride])

        header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
            + chunk(b"IEND", b"")
        )

    @staticmethod
    def _safe_icon_name(icon_key: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_-]+", "-", icon_key.strip().lower()).strip("-") or "item"
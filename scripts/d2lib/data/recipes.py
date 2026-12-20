"""Backend TSV loader and string-catalog resolver for Cube Recipes.

Strict Backend boundary: reads ``cubemain.txt`` and supporting item/property/string
tables into frozen typed DTOs without gameplay grouping, comparison logic, or HTML/UI text.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import D2RepositoryProtocol

RECIPE_TABLES: Tuple[str, ...] = (
    "cubemain",
    "itemtypes",
    "misc",
    "weapons",
    "armor",
    "gems",
    "runes",
    "properties",
    "itemstatcost",
    "skills",
    "states",
    "uniqueitems",
    "setitems",
    "charstats",
    "magicprefix",
    "magicsuffix",
)


@dataclass(frozen=True)
class RecipeRowRecord:
    """Immutable raw ``cubemain.txt`` row snapshot."""

    row_index: int
    fields: Tuple[Tuple[str, str], ...]

    def as_dict(self) -> Dict[str, str]:
        return dict(self.fields)


@dataclass(frozen=True)
class RecipesTablesRecord:
    """Typed, locale-neutral snapshot of raw TSV tables used for Cube Recipes."""

    tables: Tuple[Tuple[str, Tuple[Tuple[Tuple[str, str], ...], ...]], ...] = ()
    enabled_recipes: Tuple[RecipeRowRecord, ...] = ()

    def table_rows(self, table_name: str) -> List[Dict[str, str]]:
        target = str(table_name or "").strip().lower()
        for name, rows in self.tables:
            if name == target:
                return [dict(row) for row in rows]
        return []


def _is_enabled_row(row: Mapping[str, object]) -> bool:
    enabled = str(row.get("enabled", "") or "").strip().lower()
    if enabled not in {"1", "true", "yes", "y"}:
        return False
    desc = str(row.get("description", "") or "").strip()
    in1 = str(row.get("input 1", "") or "").strip()
    output = str(row.get("output", "") or "").strip()
    return bool(desc or in1 or output)


def _freeze_row(row: Mapping[str, object]) -> Tuple[Tuple[str, str], ...]:
    return tuple(
        (str(k), str(v).strip())
        for k, v in row.items()
        if k is not None and str(v or "").strip()
    )


def load_recipes_tables(repo: Optional[D2RepositoryProtocol]) -> RecipesTablesRecord:
    """Load recipe-related Excel tables into immutable DTOs with zero prose localization."""
    if repo is None:
        return RecipesTablesRecord()

    frozen_tables: List[Tuple[str, Tuple[Tuple[Tuple[str, str], ...], ...]]] = []
    enabled_rows: List[RecipeRowRecord] = []

    for table_name in RECIPE_TABLES:
        raw_rows = safe_excel_table(repo, table_name)
        frozen_rows = tuple(_freeze_row(row) for row in raw_rows)
        frozen_tables.append((table_name, frozen_rows))
        if table_name == "cubemain":
            for idx, row in enumerate(raw_rows, start=1):
                if _is_enabled_row(row):
                    enabled_rows.append(RecipeRowRecord(row_index=idx, fields=_freeze_row(row)))

    return RecipesTablesRecord(
        tables=tuple(frozen_tables),
        enabled_recipes=tuple(enabled_rows),
    )


def resolve_recipes_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    aligned_strings: Optional[Mapping[str, str]] = None,
    fallback_repos: Sequence[D2RepositoryProtocol] = (),
    fallbacks: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    """Resolve recipe D2R string keys and merge pre-aligned localized recipe prose."""
    resolved = resolve_string_keys(
        repo,
        string_keys,
        fallbacks=fallbacks,
        fallback_repos=fallback_repos,
    )
    if aligned_strings:
        for key, value in aligned_strings.items():
            clean_key = str(key or "").strip()
            clean_val = str(value or "").strip()
            if clean_key and clean_val:
                resolved[clean_key] = clean_val
            elif clean_key and clean_key not in resolved and fallbacks and fallbacks.get(clean_key):
                resolved[clean_key] = str(fallbacks[clean_key])
    return resolved

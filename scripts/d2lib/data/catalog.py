"""Backend TSV loader and string resolver for Catalog indexes and icon tiers.

Strict Backend boundary: reads ``weapons`` / ``armor`` TSVs (via repository or explicit
data directories) into frozen DTOs and resolves catalog strings without gameplay math or
HTML/template concerns.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
import os
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import D2RepositoryProtocol


@dataclass(frozen=True)
class ItemIconTablesRecord:
    """Immutable snapshot of ``weapons`` and ``armor`` rows for tier lookup."""

    weapons: Tuple[Tuple[Tuple[str, str], ...], ...] = ()
    armor: Tuple[Tuple[Tuple[str, str], ...], ...] = ()

    def all_rows(self) -> List[Dict[str, str]]:
        return [dict(row) for row in (*self.weapons, *self.armor)]


@dataclass(frozen=True)
class CatalogCountsRecord:
    """Typed container capturing raw entity counts fed into catalog indexing."""

    unique: int = 0
    set: int = 0
    runeword: int = 0
    class_count: int = 0
    area_count: int = 0
    base_family_count: int = 0
    recipe_count: int = 0
    monster_count: int = 0
    misc_count: int = 0
    gem_rune_count: int = 0
    drop_weight_count: int = 0
    reference_count: int = 0


def _read_excel_rows(path: str) -> List[Dict[str, str]]:
    csv.field_size_limit(1000000)
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
            return list(csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE))
    except OSError:
        return []


def _load_table_from_dirs(table_name: str, fallback_dirs: Sequence[str]) -> List[Dict[str, str]]:
    for base_dir in fallback_dirs:
        if not base_dir:
            continue
        for rel in (
            os.path.join("data", "global", "excel", f"{table_name}.txt"),
            os.path.join("global", "excel", f"{table_name}.txt"),
        ):
            candidate = os.path.join(base_dir, rel)
            if os.path.isfile(candidate):
                return _read_excel_rows(candidate)
    return []


def load_item_tier_tables(
    repository: Optional[D2RepositoryProtocol],
    *,
    fallback_dirs: Sequence[str] = (),
) -> Dict[str, List[Dict[str, str]]]:
    """Load ``weapons`` and ``armor`` rows from repository or configured Excel dirs."""
    result: Dict[str, List[Dict[str, str]]] = {}
    for table_name in ("weapons", "armor"):
        if repository is not None:
            result[table_name] = safe_excel_table(repository, table_name)
        else:
            result[table_name] = _load_table_from_dirs(table_name, fallback_dirs)
    return result


def load_item_icon_tables_record(
    repository: Optional[D2RepositoryProtocol],
    *,
    fallback_dirs: Sequence[str] = (),
) -> ItemIconTablesRecord:
    """Load ``weapons`` and ``armor`` rows into an immutable ``ItemIconTablesRecord``."""
    raw = load_item_tier_tables(repository, fallback_dirs=fallback_dirs)
    return ItemIconTablesRecord(
        weapons=tuple(tuple((str(k), str(v or "")) for k, v in row.items()) for row in raw.get("weapons", ())),
        armor=tuple(tuple((str(k), str(v or "")) for k, v in row.items()) for row in raw.get("armor", ())),
    )


def resolve_catalog_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    fallbacks: Optional[Mapping[str, str]] = None,
    fallback_repos: Sequence[D2RepositoryProtocol] = (),
) -> Dict[str, str]:
    """Resolve localized string keys used by catalog pages."""
    return resolve_string_keys(
        repo,
        string_keys,
        fallbacks=fallbacks,
        fallback_repos=fallback_repos,
    )

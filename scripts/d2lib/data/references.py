"""Backend TSV loader and string-catalog resolver for References & Affixes.

Strict Backend boundary: reads reference Excel tables into frozen typed DTOs
without diffing, HTML generation, or wiki chrome strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import D2RepositoryProtocol

REFERENCE_TABLES: Tuple[str, ...] = (
    "magicprefix",
    "magicsuffix",
    "automagic",
    "superuniques",
    "monprop",
    "monai",
    "monumod",
    "monlvl",
    "monstats",
    "monstats2",
    "hireling",
    "npc",
    "gamble",
    "inventory",
    "states",
    "shrines",
    "overlay",
    "lvlmaze",
    "lvlprest",
    "lvlwarp",
    "monpreset",
    "objects",
    "skills",
    "skilldesc",
    "missiles",
    "monseq",
    "itemtypes",
    "misc",
    "weapons",
    "armor",
    "properties",
    "itemstatcost",
    "charstats",
)


@dataclass(frozen=True)
class ReferenceTableRecord:
    """Immutable snapshot of one raw Excel reference table."""

    table_name: str
    rows: Tuple[Tuple[Tuple[str, str], ...], ...] = ()

    def as_dicts(self) -> List[Dict[str, str]]:
        return [dict(row) for row in self.rows]


@dataclass(frozen=True)
class ReferencesTablesRecord:
    """Typed, locale-neutral snapshot of all raw TSV tables used for References."""

    tables: Tuple[ReferenceTableRecord, ...] = ()
    available_tables: Tuple[str, ...] = ()

    def rows_for(self, table_name: str) -> List[Dict[str, str]]:
        target = str(table_name or "").strip().lower()
        for record in self.tables:
            if record.table_name == target:
                return record.as_dicts()
        return []


def _freeze_row(row: Mapping[str, object]) -> Tuple[Tuple[str, str], ...]:
    return tuple(
        (str(k), str(v).strip())
        for k, v in row.items()
        if k is not None and str(v or "").strip()
    )


def load_references_tables(
    repo: Optional[D2RepositoryProtocol],
    *,
    available_tables: Iterable[str] = (),
) -> ReferencesTablesRecord:
    """Load reference-related Excel tables into immutable DTOs without resolving prose."""
    available = tuple(sorted({str(name).strip() for name in available_tables if str(name).strip()}))
    if repo is None:
        return ReferencesTablesRecord(available_tables=available)

    records: List[ReferenceTableRecord] = []
    for table_name in REFERENCE_TABLES:
        raw_rows = safe_excel_table(repo, table_name)
        frozen_rows = tuple(_freeze_row(row) for row in raw_rows)
        records.append(ReferenceTableRecord(table_name=table_name, rows=frozen_rows))

    return ReferencesTablesRecord(
        tables=tuple(records),
        available_tables=available,
    )


def load_reference_item_type_rows(
    repo: Optional[D2RepositoryProtocol],
) -> Tuple[Tuple[str, ...], Tuple[Tuple[str, str], ...]]:
    """Return ``(itemtype_codes, non_quest_base_type_namestrs)`` for localized type-name lookup."""
    if repo is None:
        return (), ()
    codes = tuple(
        str(row["Code"])
        for row in safe_excel_table(repo, "itemtypes")
        if row.get("Code")
    )
    base_rows: List[Tuple[str, str]] = []
    for table in ("misc", "armor", "weapons"):
        for row in safe_excel_table(repo, table):
            if row.get("quest") not in (None, "", "0"):
                continue
            code = str(row.get("type", "") or "")
            if code:
                base_rows.append((code, str(row.get("namestr", "") or "")))
    return codes, tuple(base_rows)


def resolve_references_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    aligned_strings: Optional[Mapping[str, str]] = None,
    fallback_repos: Sequence[D2RepositoryProtocol] = (),
    fallbacks: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    """Resolve reference D2R string keys and merge pre-aligned localized reference prose."""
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

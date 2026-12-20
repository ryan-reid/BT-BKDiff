"""Backend loader for drop tables (items, ``treasureclassex.txt``, monsters, superuniques).

Strict Backend boundary: parses raw TSV rows into immutable, locale-neutral
DTOs and resolves referenced string-table keys. Contains zero drop-weight
odds math, zero graph reversal/linking logic, and zero HTML/UI formatting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import D2RepositoryProtocol, resolve_localized_string

MONSTER_TC_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("TreasureClass", "Normal"),
    ("TreasureClassChamp", "Normal Champion"),
    ("TreasureClassUnique", "Normal Unique"),
    ("TreasureClassQuest", "Normal Quest"),
    ("TreasureClassDesecrated", "Normal Desecrated"),
    ("TreasureClassDesecratedChamp", "Normal Desecrated Champion"),
    ("TreasureClassDesecratedUnique", "Normal Desecrated Unique"),
    ("TreasureClassHerald", "Normal Herald"),
    ("TreasureClass(N)", "Nightmare"),
    ("TreasureClassChamp(N)", "Nightmare Champion"),
    ("TreasureClassUnique(N)", "Nightmare Unique"),
    ("TreasureClassQuest(N)", "Nightmare Quest"),
    ("TreasureClassDesecrated(N)", "Nightmare Desecrated"),
    ("TreasureClassDesecratedChamp(N)", "Nightmare Desecrated Champion"),
    ("TreasureClassDesecratedUnique(N)", "Nightmare Desecrated Unique"),
    ("TreasureClassHerald(N)", "Nightmare Herald"),
    ("TreasureClass(H)", "Hell"),
    ("TreasureClassChamp(H)", "Hell Champion"),
    ("TreasureClassUnique(H)", "Hell Unique"),
    ("TreasureClassQuest(H)", "Hell Quest"),
    ("TreasureClassDesecrated(H)", "Hell Desecrated"),
    ("TreasureClassDesecratedChamp(H)", "Hell Desecrated Champion"),
    ("TreasureClassDesecratedUnique(H)", "Hell Desecrated Unique"),
    ("TreasureClassHerald(H)", "Hell Herald"),
)

SUPERUNIQUE_TC_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("TC", "Normal"),
    ("TC Desecrated", "Normal Desecrated"),
    ("TC(N)", "Nightmare"),
    ("TC(N) Desecrated", "Nightmare Desecrated"),
    ("TC(H)", "Hell"),
    ("TC(H) Desecrated", "Hell Desecrated"),
)


@dataclass(frozen=True)
class DropBaseItemRecord:
    """Typed base item entry from ``weapons.txt``, ``armor.txt``, or ``misc.txt``."""

    code: str
    namestr: str
    raw_name: str
    source_kind: str
    item_type: str


@dataclass(frozen=True)
class DropQualityItemRecord:
    """Typed quality item entry from ``setitems.txt`` or ``uniqueitems.txt``."""

    quality: str
    index: str
    base_code: str
    fallback_name: str
    rarity: int
    level: str
    level_req: str
    disabled: bool
    spawnable: bool
    has_props: bool = True


@dataclass(frozen=True)
class TreasureClassEntryRaw:
    """One ``Item1..Item10`` / ``Prob1..Prob10`` slot in ``treasureclassex.txt``."""

    slot: int
    raw: str
    prob: str


@dataclass(frozen=True)
class TreasureClassRecord:
    """Typed representation of one ``treasureclassex.txt`` row."""

    name: str
    group: str
    level: str
    picks: str
    no_drop: str
    quality_weights: Tuple[Tuple[str, str], ...]
    entries: Tuple[TreasureClassEntryRaw, ...]


@dataclass(frozen=True)
class DropMonsterTcRecord:
    """Typed monster-to-TreasureClass references from ``monstats.txt``."""

    monster_id: str
    name_key: str
    tc_links: Tuple[Tuple[str, str], ...]


@dataclass(frozen=True)
class DropSuperUniqueTcRecord:
    """Typed superunique-to-TreasureClass references from ``superuniques.txt``."""

    name_key: str
    tc_links: Tuple[Tuple[str, str], ...]


@dataclass(frozen=True)
class DropsTablesRecord:
    """Parsed drop-system source tables for one repository snapshot."""

    base_items: Tuple[DropBaseItemRecord, ...] = ()
    quality_items: Tuple[DropQualityItemRecord, ...] = ()
    treasure_classes: Tuple[TreasureClassRecord, ...] = ()
    monsters: Tuple[DropMonsterTcRecord, ...] = ()
    superuniques: Tuple[DropSuperUniqueTcRecord, ...] = ()


def _to_int(value: str) -> int:
    try:
        return int(str(value or "").strip() or "0")
    except ValueError:
        return 0


def load_drops_tables(repo: Optional[D2RepositoryProtocol]) -> DropsTablesRecord:
    """Load and normalize all drop-system TSV tables into immutable DTOs."""
    if repo is None:
        return DropsTablesRecord()

    base_items: List[DropBaseItemRecord] = []
    for table_name, source_kind in (("weapons", "weapon"), ("armor", "armor"), ("misc", "misc")):
        for row in safe_excel_table(repo, table_name):
            code = str(row.get("code", "")).strip()
            if not code:
                continue
            base_items.append(
                DropBaseItemRecord(
                    code=code,
                    namestr=str(row.get("namestr", "") or "").strip(),
                    raw_name=str(row.get("name", "") or "").strip(),
                    source_kind=source_kind,
                    item_type=str(row.get("type", "") or "").strip(),
                )
            )

    quality_items: List[DropQualityItemRecord] = []
    for table_name, quality, base_col in (
        ("setitems", "set", "item"),
        ("uniqueitems", "unique", "code"),
    ):
        for row in safe_excel_table(repo, table_name):
            index_name = str(row.get("index", "") or "").strip()
            base_code = str(row.get(base_col, "") or "").strip()
            fallback_name = index_name or str(row.get("*ItemName", "") or base_code).strip()
            spawnable = (
                str(row.get("spawnable", "") or "").strip() == "1"
                if "spawnable" in row
                else True
            )
            has_prop_cols = any(f"prop{i}" in row for i in range(1, 13))
            has_props = (not has_prop_cols) or any(
                str(row.get(f"prop{i}", "") or "").strip() not in ("", "xxx", "0")
                for i in range(1, 13)
            )
            quality_items.append(
                DropQualityItemRecord(
                    quality=quality,
                    index=index_name,
                    base_code=base_code,
                    fallback_name=fallback_name,
                    rarity=_to_int(row.get("rarity", "")),
                    level=str(row.get("lvl", "") or "").strip(),
                    level_req=str(row.get("lvl req", "") or "").strip(),
                    disabled=str(row.get("disabled", "") or "").strip() in {"1", "true", "TRUE"},
                    spawnable=spawnable,
                    has_props=has_props,
                )
            )

    treasure_classes: List[TreasureClassRecord] = []
    for row in safe_excel_table(repo, "treasureclassex"):
        name = str(row.get("Treasure Class", "") or "").strip()
        if not name:
            continue
        q_weights: List[Tuple[str, str]] = []
        for field in ("Unique", "Set", "Rare", "Magic"):
            val = str(row.get(field, "") or "").strip()
            if val and val != "0":
                q_weights.append((field.lower(), val))
        entries: List[TreasureClassEntryRaw] = []
        for idx in range(1, 11):
            raw = str(row.get(f"Item{idx}", "") or "").strip()
            if not raw:
                continue
            entries.append(
                TreasureClassEntryRaw(
                    slot=idx,
                    raw=raw,
                    prob=str(row.get(f"Prob{idx}", "") or "").strip(),
                )
            )
        treasure_classes.append(
            TreasureClassRecord(
                name=name,
                group=str(row.get("group", "") or "").strip(),
                level=str(row.get("level", "") or "").strip(),
                picks=str(row.get("Picks", "") or "").strip(),
                no_drop=str(row.get("NoDrop", "") or "").strip(),
                quality_weights=tuple(q_weights),
                entries=tuple(entries),
            )
        )

    monsters: List[DropMonsterTcRecord] = []
    for row in safe_excel_table(repo, "monstats"):
        monster_id = str(row.get("Id", "") or "").strip()
        name_key = str(row.get("NameStr", "") or "").strip() or monster_id
        links: List[Tuple[str, str]] = []
        for field, _ in MONSTER_TC_FIELDS:
            tc_name = str(row.get(field, "") or "").strip()
            if tc_name:
                links.append((field, tc_name))
        if links:
            monsters.append(
                DropMonsterTcRecord(
                    monster_id=monster_id,
                    name_key=name_key,
                    tc_links=tuple(links),
                )
            )

    superuniques: List[DropSuperUniqueTcRecord] = []
    for row in safe_excel_table(repo, "superuniques"):
        raw_name = str(
            row.get("Name", "")
            or row.get("Superunique", "")
            or row.get("Class", "")
        ).strip()
        if not raw_name:
            continue
        links = []
        for field, _ in SUPERUNIQUE_TC_FIELDS:
            tc_name = str(row.get(field, "") or "").strip()
            if tc_name:
                links.append((field, tc_name))
        if links:
            superuniques.append(
                DropSuperUniqueTcRecord(
                    name_key=raw_name,
                    tc_links=tuple(links),
                )
            )

    return DropsTablesRecord(
        base_items=tuple(base_items),
        quality_items=tuple(quality_items),
        treasure_classes=tuple(treasure_classes),
        monsters=tuple(monsters),
        superuniques=tuple(superuniques),
    )


def _resolve_base_chain_name(
    repos: Sequence[D2RepositoryProtocol],
    code: str,
    namestr: str,
    raw_name: str,
) -> str:
    for candidate_key in (namestr, raw_name):
        clean = str(candidate_key or "").strip()
        if not clean:
            continue
        for candidate_repo in repos:
            text = resolve_localized_string(candidate_repo, clean)
            if text:
                return text
    return str(raw_name or namestr or code).strip()


def resolve_drops_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    base_item_chains: Iterable[Tuple[str, str, str]] = (),
    fallbacks: Optional[Mapping[str, str]] = None,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve drop candidate, base item, TC entry, monster, and superunique strings."""
    chains = tuple(base_item_chains)
    all_keys: set[str] = {str(k).strip() for k in string_keys if str(k).strip()}
    for code, namestr, raw_name in chains:
        for part in (namestr, raw_name):
            if str(part or "").strip():
                all_keys.add(str(part).strip())

    resolved = resolve_string_keys(
        repo,
        all_keys,
        fallbacks=fallbacks,
        fallback_repos=fallback_repos,
    )
    repos = [r for r in (repo, *fallback_repos) if r is not None]
    for code, namestr, raw_name in chains:
        clean_code = str(code or "").strip()
        if clean_code:
            resolved[f"base.{clean_code}"] = _resolve_base_chain_name(
                repos,
                clean_code,
                namestr,
                raw_name,
            )
    return resolved

"""Backend loader for ``misc.txt``, ``gems.txt``, and ``itemtypes.txt``.

Strict Backend boundary: parses raw TSV rows into immutable, locale-neutral
DTOs and resolves referenced string-table keys, slot labels, and category
labels. Contains zero category heuristics, zero diffing, and zero HTML/UI
formatting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import D2RepositoryProtocol, normalize_d2_value, resolve_localized_string


@dataclass(frozen=True)
class MiscItemTypeRecord:
    """Typed ``itemtypes.txt`` subset needed for misc UI-category resolution."""

    code: str
    equiv1: str
    equiv2: str
    ui_category: str
    item_type_name: str


@dataclass(frozen=True)
class MiscPropSlotRaw:
    """One raw modifier slot ``(code, param, min, max)`` from ``gems.txt``."""

    code: str
    param: str
    min_val: str
    max_val: str


@dataclass(frozen=True)
class GemRecord:
    """Typed representation of one ``gems.txt`` row."""

    code: str
    weapon_mods: Tuple[MiscPropSlotRaw, ...]
    helm_mods: Tuple[MiscPropSlotRaw, ...]
    shield_mods: Tuple[MiscPropSlotRaw, ...]


@dataclass(frozen=True)
class MiscRawRecord:
    """Typed, locale-neutral representation of one ``misc.txt`` row."""

    code: str
    name_key: str
    raw_name: str
    desc_key: str
    icon_key: str
    type_code: str
    ui_cat_override: str
    useable: str
    quest: str
    spawnable: str
    level: int
    level_req: int
    stackable: bool
    max_stack: int
    cost: int
    normalized_row: Tuple[Tuple[str, str], ...]

    def normalized_row_dict(self) -> Dict[str, str]:
        return dict(self.normalized_row)


@dataclass(frozen=True)
class MiscTablesRecord:
    """Parsed misc/gem/rune source tables for one repository snapshot."""

    items: Tuple[MiscRawRecord, ...] = ()
    gems: Tuple[GemRecord, ...] = ()
    item_types: Tuple[MiscItemTypeRecord, ...] = ()


def _to_int(value: str) -> int:
    try:
        return int(str(value or "").strip() or "0")
    except ValueError:
        return 0


def _read_gem_slots(row: Dict[str, str], prefix: str) -> Tuple[MiscPropSlotRaw, ...]:
    slots: List[MiscPropSlotRaw] = []
    for index in range(1, 4):
        code = str(row.get(f"{prefix}{index}Code", "") or "").strip()
        if not code or code == "0":
            continue
        slots.append(
            MiscPropSlotRaw(
                code=code,
                param=str(row.get(f"{prefix}{index}Param", "") or "").strip(),
                min_val=str(row.get(f"{prefix}{index}Min", "") or "").strip(),
                max_val=str(row.get(f"{prefix}{index}Max", "") or "").strip(),
            )
        )
    return tuple(slots)


def load_misc_tables(repo: Optional[D2RepositoryProtocol]) -> MiscTablesRecord:
    """Load and normalize ``misc.txt``, ``gems.txt``, and ``itemtypes.txt``."""
    if repo is None:
        return MiscTablesRecord()

    item_types: List[MiscItemTypeRecord] = []
    for row in safe_excel_table(repo, "itemtypes"):
        code = str(row.get("Code", "") or "").strip()
        if not code:
            continue
        item_types.append(
            MiscItemTypeRecord(
                code=code,
                equiv1=str(row.get("Equiv1", "") or "").strip(),
                equiv2=str(row.get("Equiv2", "") or "").strip(),
                ui_category=str(row.get("UICategory", "") or "").strip(),
                item_type_name=str(row.get("ItemType", "") or "").strip(),
            )
        )

    gems: List[GemRecord] = []
    for row in safe_excel_table(repo, "gems"):
        code = str(row.get("code", "") or "").strip()
        if not code:
            continue
        gems.append(
            GemRecord(
                code=code,
                weapon_mods=_read_gem_slots(row, "weaponMod"),
                helm_mods=_read_gem_slots(row, "helmMod"),
                shield_mods=_read_gem_slots(row, "shieldMod"),
            )
        )

    items: List[MiscRawRecord] = []
    for row in safe_excel_table(repo, "misc"):
        code = str(row.get("code", "") or "").strip()
        if not code or code == "0":
            continue
        raw_name = str(row.get("name", "") or "").strip()
        name_key = str(row.get("namestr", "") or raw_name or code).strip()
        normalized_row = tuple(
            (str(col), normalize_d2_value(val))
            for col, val in row.items()
        )
        items.append(
            MiscRawRecord(
                code=code,
                name_key=name_key,
                raw_name=raw_name,
                desc_key=str(row.get("description", "") or "").strip(),
                icon_key=str(row.get("invfile", "") or "").strip(),
                type_code=str(row.get("type", "") or "").strip(),
                ui_cat_override=str(row.get("UICatOverride", "") or "").strip(),
                useable=str(row.get("useable", "") or "").strip(),
                quest=str(row.get("quest", "") or "").strip(),
                spawnable=str(row.get("spawnable", "") or "").strip(),
                level=_to_int(row.get("level", "")),
                level_req=_to_int(row.get("levelreq", "")),
                stackable=str(row.get("stackable", "") or "").strip() == "1",
                max_stack=_to_int(row.get("maxstack", "")),
                cost=_to_int(row.get("cost", "")),
                normalized_row=normalized_row,
            )
        )

    return MiscTablesRecord(
        items=tuple(items),
        gems=tuple(gems),
        item_types=tuple(item_types),
    )


def _resolve_socket_slot_labels(repo: Optional[D2RepositoryProtocol]) -> Dict[str, str]:
    def _pick(key: str, default: str) -> str:
        val = resolve_localized_string(repo, key) if repo is not None else ""
        return (val or default).rstrip(":： ").strip()

    weapon = _pick("StrGemX3", "Weapons")
    armor = _pick("StrGemX4", "Armor")
    helm = _pick("StrGemX1", "Helms")
    shield = _pick("StrGemX2", "Shields")
    return {
        "slot.label.weapon": weapon,
        "slot.label.helm": f"{armor}/{helm}",
        "slot.label.shield": shield,
    }


def resolve_misc_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    category_specs: Iterable[Tuple[str, str, str]] = (),
    fx_specs: Iterable[Tuple[str, Tuple[Tuple[str, str, str, str], ...]]] = (),
    resolve_props: Optional[Callable[[Tuple[Tuple[str, str, str, str], ...]], Sequence[str]]] = None,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve misc item names, descriptions, category labels, slot labels, and socket effects."""
    resolved = resolve_string_keys(repo, string_keys, fallback_repos=fallback_repos)
    repos = [r for r in (repo, *fallback_repos) if r is not None]
    primary_repo = repos[0] if repos else None

    resolved.update(_resolve_socket_slot_labels(primary_repo))

    for cat_key, raw_label_key, fallback_label in category_specs:
        clean_cat = str(cat_key or "").strip()
        if not clean_cat:
            continue
        winner = ""
        clean_raw = str(raw_label_key or "").strip()
        if clean_raw:
            for candidate_repo in repos:
                text = resolve_localized_string(candidate_repo, clean_raw)
                if text:
                    winner = text
                    break
        resolved[f"cat.label.{clean_cat}"] = winner or str(fallback_label or clean_cat)

    if resolve_props is not None:
        for fx_key, raw_props in fx_specs:
            if not fx_key or not raw_props:
                continue
            texts = [str(t).strip() for t in resolve_props(raw_props) if str(t or "").strip()]
            if texts:
                resolved[fx_key] = "; ".join(texts)

    return resolved

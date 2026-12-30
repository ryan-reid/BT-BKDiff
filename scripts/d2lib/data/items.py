"""Backend loader for ``uniqueitems.txt``, ``sets.txt``, ``setitems.txt``, ``runes.txt``, and base/gem lookups.

Strict Backend boundary: parses raw TSV rows (or pre-exported item JSON DB
records) into immutable, locale-neutral DTOs and resolves referenced string
keys, rune names, item type labels, loot categories, and property strings.
Contains zero item filtering heuristics, identity disambiguation, set alignment,
or HTML/UI prose.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from d2lib.columns import leading_values
from d2lib.data.bases import load_charstats_block_factors
from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import D2RepositoryProtocol, resolve_localized_string


@dataclass(frozen=True)
class ItemPropSlotRaw:
    """One raw or JSON-captured property slot."""

    code: str
    param: str
    min_val: str
    max_val: str
    pre_resolved_text: str = ""
    canonical_code: str = ""
    parameter_key: str = ""
    numeric_values: Tuple[float, ...] = ()
    raw_prop_present: bool = True

    def as_tuple(self) -> Tuple[str, str, str, str]:
        return (self.code, self.param, self.min_val, self.max_val)


@dataclass(frozen=True)
class ItemPartialBonusRaw:
    """One partial set bonus from legacy JSON or pre-parsed set item data."""

    count: int
    partner_id: str
    partner_name_fallback: str
    props: Tuple[ItemPropSlotRaw, ...]


@dataclass(frozen=True)
class ItemRuneEffectRaw:
    """One rune socket-effect group from ``gems.txt`` or legacy runeword JSON."""

    rune_code: str
    rune_fallback: str
    socket_group: str
    slot_label_fallback: str
    props: Tuple[ItemPropSlotRaw, ...]


@dataclass(frozen=True)
class BaseLookupRecord:
    """Minimal base-item fields needed to classify and resolve uniques/sets/runewords."""

    code: str
    name_key: str
    fallback_name: str
    type_code: str
    type2_code: str
    level: int
    level_req: int
    gem_sockets: int
    source_table: str
    inv_width: int = 0
    inv_height: int = 0
    defense_min: int = 0
    defense_max: int = 0
    min_dam: int = 0
    max_dam: int = 0
    two_hand_min_dam: int = 0
    two_hand_max_dam: int = 0
    req_str: int = 0
    req_dex: int = 0
    block: int = 0
    is_2handed: bool = False
    is_1or2handed: bool = False


@dataclass(frozen=True)
class ItemTypeMetaRecord:
    """Minimal ``itemtypes.txt`` fields needed for item/runeword classification."""

    code: str
    item_type_name: str
    equiv1: str
    equiv2: str
    ui_category: str
    store_page: str
    runeword_cat1: str
    runeword_cat2: str
    max_sockets_1: int
    max_sockets_2: int
    max_sockets_3: int
    magic: str
    rare: str
    class_code: str = ""


@dataclass(frozen=True)
class GemSocketModsRecord:
    """Minimal ``gems.txt`` row for runeword rune effects."""

    code: str
    weapon_mods: Tuple[ItemPropSlotRaw, ...]
    helm_mods: Tuple[ItemPropSlotRaw, ...]
    shield_mods: Tuple[ItemPropSlotRaw, ...]


@dataclass(frozen=True)
class UniqueItemRawRecord:
    """Typed, locale-neutral representation of one ``uniqueitems`` record."""

    index: str
    name_key: str
    fallback_name: str
    base_code: str
    fallback_base_name: str
    fallback_item_type: str
    fallback_type_code: str
    icon_key: str
    lvl: int
    lvl_req: str
    disabled: bool
    raw_props: Tuple[ItemPropSlotRaw, ...]
    raw_prop_codes: Tuple[str, ...]
    has_raw_code_col: bool
    has_raw_lvl_req: bool
    spawnable: str = ""
    has_spawnable_col: bool = False


@dataclass(frozen=True)
class SetDefinitionRawRecord:
    """Typed, locale-neutral representation of one ``sets.txt`` row."""

    index: str
    name_key: str
    fallback_name: str
    version: str
    piece_bonuses: Tuple[Tuple[int, Tuple[ItemPropSlotRaw, ...]], ...]
    full_bonuses: Tuple[ItemPropSlotRaw, ...]


@dataclass(frozen=True)
class SetItemRawRecord:
    """Typed, locale-neutral representation of one ``setitems`` record."""

    index: str
    name_key: str
    fallback_name: str
    set_id: str
    fallback_set_name: str
    base_code: str
    fallback_base_name: str
    fallback_item_type: str
    fallback_type_code: str
    icon_key: str
    lvl: int
    lvl_req: str
    add_func: str
    raw_props: Tuple[ItemPropSlotRaw, ...]
    raw_aprops: Tuple[Tuple[int, Tuple[ItemPropSlotRaw, ...]], ...]
    pre_partial_bonuses: Tuple[ItemPartialBonusRaw, ...]
    raw_prop_codes: Tuple[str, ...]
    has_raw_item_col: bool
    has_raw_lvl_req: bool


@dataclass(frozen=True)
class RunewordRawRecord:
    """Typed, locale-neutral representation of one ``runes`` record."""

    name_key: str
    star_name: str
    fallback_name: str
    complete: bool
    rune_codes: Tuple[str, ...]
    fallback_runes: Tuple[str, ...]
    itypes: Tuple[str, ...]
    etypes: Tuple[str, ...]
    fallback_base_items: Tuple[str, ...]
    fallback_required_level: str
    raw_props: Tuple[ItemPropSlotRaw, ...]
    pre_rune_effects: Tuple[ItemRuneEffectRaw, ...]
    has_raw_runes_col: bool
    has_raw_itypes_col: bool
    has_required_level_field: bool


@dataclass(frozen=True)
class ItemsTablesRecord:
    """Parsed item tables for one repository snapshot."""

    uniques: Tuple[UniqueItemRawRecord, ...] = ()
    sets: Tuple[SetDefinitionRawRecord, ...] = ()
    set_items: Tuple[SetItemRawRecord, ...] = ()
    runewords: Tuple[RunewordRawRecord, ...] = ()
    bases: Tuple[BaseLookupRecord, ...] = ()
    item_types: Tuple[ItemTypeMetaRecord, ...] = ()
    gems: Tuple[GemSocketModsRecord, ...] = ()
    from_json: bool = False
    skill_reqlevels: Tuple[Tuple[str, int], ...] = ()
    property_group_codes: Tuple[str, ...] = ()
    block_factors: Tuple[Tuple[str, int], ...] = ()


def _to_int(value: Any, default: int = 0) -> int:
    try:
        text = str(value or "").strip()
        return int(text) if text else default
    except (ValueError, TypeError):
        return default


def _read_prop_slots(
    row: Dict[str, str],
    code_fmt: str,
    param_fmt: str,
    min_fmt: str,
    max_fmt: str,
    count: int,
) -> Tuple[ItemPropSlotRaw, ...]:
    slots: List[ItemPropSlotRaw] = []
    for idx in range(1, count + 1):
        code = str(row.get(code_fmt.format(i=idx), "") or "").strip()
        if not code or code == "xxx":
            continue
        slots.append(
            ItemPropSlotRaw(
                code=code,
                param=str(row.get(param_fmt.format(i=idx), "") or "").strip(),
                min_val=str(row.get(min_fmt.format(i=idx), "") or "").strip(),
                max_val=str(row.get(max_fmt.format(i=idx), "") or "").strip(),
            )
        )
    return tuple(slots)


def _read_pair_slots(
    row: Dict[str, str], prefix_c: str, prefix_p: str, prefix_mn: str, prefix_mx: str, count: int,
    *, stop_at_empty: bool = False,
) -> Tuple[ItemPropSlotRaw, ...]:
    slots: List[ItemPropSlotRaw] = []
    for idx in range(1, count + 1):
        code = str(row.get(f"{prefix_c}{idx}", "") or "").strip()
        if not code and stop_at_empty:
            break
        if not code or code == "xxx":
            continue
        slots.append(
            ItemPropSlotRaw(
                code=code,
                param=str(row.get(f"{prefix_p}{idx}", "") or "").strip(),
                min_val=str(row.get(f"{prefix_mn}{idx}", "") or "").strip(),
                max_val=str(row.get(f"{prefix_mx}{idx}", "") or "").strip(),
            )
        )
    return tuple(slots)


def _load_support_tables(
    repo: Optional[D2RepositoryProtocol],
) -> Tuple[Tuple[BaseLookupRecord, ...], Tuple[ItemTypeMetaRecord, ...], Tuple[GemSocketModsRecord, ...], Tuple[SetDefinitionRawRecord, ...]]:
    if repo is None:
        return (), (), (), ()

    # itemtypes.txt (merge duplicate codes with non-empty values)
    merged_types: Dict[str, Dict[str, str]] = {}
    type_order: List[str] = []
    for row in safe_excel_table(repo, "itemtypes"):
        code = str(row.get("Code", "") or "").strip()
        if not code:
            continue
        if code in merged_types:
            merged = dict(merged_types[code])
            for k, v in row.items():
                if str(v or "").strip():
                    merged[k] = v
            merged_types[code] = merged
        else:
            merged_types[code] = dict(row)
            type_order.append(code)

    item_types = tuple(
        ItemTypeMetaRecord(
            code=code,
            item_type_name=str(merged_types[code].get("ItemType", "") or "").strip(),
            equiv1=str(merged_types[code].get("Equiv1", "") or "").strip(),
            equiv2=str(merged_types[code].get("Equiv2", "") or "").strip(),
            ui_category=str(merged_types[code].get("UICategory", "") or "").strip(),
            store_page=str(merged_types[code].get("StorePage", "") or "").strip(),
            runeword_cat1=str(merged_types[code].get("RunewordCategory1", "") or "").strip(),
            runeword_cat2=str(merged_types[code].get("RunewordCategory2", "") or "").strip(),
            max_sockets_1=_to_int(merged_types[code].get("MaxSockets1")),
            max_sockets_2=_to_int(merged_types[code].get("MaxSockets2")),
            max_sockets_3=_to_int(merged_types[code].get("MaxSockets3")),
            magic=str(merged_types[code].get("Magic", "") or "").strip(),
            rare=str(merged_types[code].get("Rare", "") or "").strip(),
            class_code=str(merged_types[code].get("Class", "") or "").strip(),
        )
        for code in type_order
    )

    # armor + weapons + misc -> base lookup
    bases_list: List[BaseLookupRecord] = []
    for table_name in ("armor", "weapons", "misc"):
        for row in safe_excel_table(repo, table_name):
            code = str(row.get("code", "") or "").strip()
            if not code:
                continue
            name_key = str(row.get("namestr") or row.get("name") or code).strip()
            fallback_name = str(row.get("name") or name_key or code).strip()
            bases_list.append(
                BaseLookupRecord(
                    code=code,
                    name_key=name_key,
                    fallback_name=fallback_name,
                    type_code=str(row.get("type", "") or "").strip(),
                    type2_code=str(row.get("type2", "") or "").strip(),
                    level=_to_int(row.get("level")),
                    level_req=_to_int(row.get("levelreq")),
                    gem_sockets=_to_int(row.get("gemsockets")),
                    source_table=table_name,
                    inv_width=_to_int(row.get("invwidth")),
                    inv_height=_to_int(row.get("invheight")),
                    defense_min=_to_int(row.get("minac")),
                    defense_max=_to_int(row.get("maxac")),
                    min_dam=_to_int(row.get("mindam")),
                    max_dam=_to_int(row.get("maxdam")),
                    two_hand_min_dam=_to_int(row.get("2handmindam")),
                    two_hand_max_dam=_to_int(row.get("2handmaxdam")),
                    req_str=_to_int(row.get("reqstr")),
                    req_dex=_to_int(row.get("reqdex")),
                    block=_to_int(row.get("block")),
                    is_2handed=str(row.get("2handed", "") or "").strip() == "1",
                    is_1or2handed=str(row.get("1or2handed", "") or "").strip() == "1",
                )
            )

    gems_list: List[GemSocketModsRecord] = []
    for row in safe_excel_table(repo, "gems"):
        code = str(row.get("code", "") or "").strip()
        if not code:
            continue
        gems_list.append(
            GemSocketModsRecord(
                code=code,
                weapon_mods=_read_prop_slots(row, "weaponMod{i}Code", "weaponMod{i}Param", "weaponMod{i}Min", "weaponMod{i}Max", 3),
                helm_mods=_read_prop_slots(row, "helmMod{i}Code", "helmMod{i}Param", "helmMod{i}Min", "helmMod{i}Max", 3),
                shield_mods=_read_prop_slots(row, "shieldMod{i}Code", "shieldMod{i}Param", "shieldMod{i}Min", "shieldMod{i}Max", 3),
            )
        )

    sets_list: List[SetDefinitionRawRecord] = []
    for row in safe_excel_table(repo, "sets"):
        idx = str(row.get("index", "") or "").strip()
        name_key = str(row.get("name", "") or "").strip()
        if not idx and not name_key:
            continue
        piece_bonuses: List[Tuple[int, Tuple[ItemPropSlotRaw, ...]]] = []
        for count in range(2, 6):
            p_slots: List[ItemPropSlotRaw] = []
            for suffix in ("a", "b"):
                code = str(row.get(f"PCode{count}{suffix}", "") or "").strip()
                if not code or code.lower() == "xxx":
                    continue
                p_slots.append(
                    ItemPropSlotRaw(
                        code=code,
                        param=str(row.get(f"PParam{count}{suffix}", "") or "").strip(),
                        min_val=str(row.get(f"PMin{count}{suffix}", "") or "").strip(),
                        max_val=str(row.get(f"PMax{count}{suffix}", "") or "").strip(),
                    )
                )
            if p_slots:
                piece_bonuses.append((count, tuple(p_slots)))
        full_bonuses = _read_pair_slots(row, "FCode", "FParam", "FMin", "FMax", 8)
        sets_list.append(
            SetDefinitionRawRecord(
                index=idx or name_key,
                name_key=name_key or idx,
                fallback_name=name_key or idx,
                version=str(row.get("version", "0") or "0").strip(),
                piece_bonuses=tuple(piece_bonuses),
                full_bonuses=full_bonuses,
            )
        )

    return tuple(bases_list), item_types, tuple(gems_list), tuple(sets_list)


def _load_extra_lookup_tables(
    repo: Optional[D2RepositoryProtocol],
) -> Tuple[Tuple[Tuple[str, int], ...], Tuple[str, ...]]:
    """Load lowercase skill reqlevels and propertygroup codes for item domain rules."""
    if repo is None:
        return (), ()
    req_pairs: Dict[str, int] = {}
    for row in safe_excel_table(repo, "skills"):
        req_val = _to_int(row.get("reqlevel"))
        sid = str(row.get("*Id", "") or "").strip()
        sname = str(row.get("skill", "") or "").strip().lower()
        if sid:
            req_pairs[sid.lower()] = req_val
        if sname:
            req_pairs[sname] = req_val
    pg_codes = tuple(
        sorted({
            code
            for row in safe_excel_table(repo, "propertygroups")
            if (code := str(row.get("code", "") or "").strip().lower())
        })
    )
    return tuple(sorted(req_pairs.items())), pg_codes


def load_items_tables(repo: Optional[D2RepositoryProtocol]) -> ItemsTablesRecord:
    """Load and normalize ``uniqueitems``, ``sets``, ``setitems``, ``runes``, and support tables."""
    if repo is None:
        return ItemsTablesRecord()

    bases, item_types, gems, sets = _load_support_tables(repo)
    skill_reqlevels, property_group_codes = _load_extra_lookup_tables(repo)
    block_factors = load_charstats_block_factors(repo)

    uniques: List[UniqueItemRawRecord] = []
    for row in safe_excel_table(repo, "uniqueitems"):
        if str(row.get("disabled", "") or "").strip() == "1":
            continue
        idx = str(row.get("index", "") or "").strip()
        raw_props = _read_prop_slots(row, "prop{i}", "par{i}", "min{i}", "max{i}", 12)
        uniques.append(
            UniqueItemRawRecord(
                index=idx,
                name_key=idx,
                fallback_name=idx,
                base_code=str(row.get("code", "") or "").strip(),
                fallback_base_name="",
                fallback_item_type="",
                fallback_type_code="",
                icon_key=str(row.get("invfile", "") or "").strip(),
                lvl=_to_int(row.get("lvl")),
                lvl_req=str(row.get("lvl req", "0") or "0").strip(),
                disabled=False,
                raw_props=raw_props,
                raw_prop_codes=tuple(p.code.lower() for p in raw_props),
                has_raw_code_col=("code" in row),
                has_raw_lvl_req=("lvl req" in row),
                spawnable=str(row.get("spawnable", "") or "").strip(),
                has_spawnable_col=("spawnable" in row),
            )
        )

    set_items: List[SetItemRawRecord] = []
    for row in safe_excel_table(repo, "setitems"):
        idx = str(row.get("index", "") or "").strip()
        raw_props = _read_prop_slots(row, "prop{i}", "par{i}", "min{i}", "max{i}", 9)
        raw_aprops: List[Tuple[int, Tuple[ItemPropSlotRaw, ...]]] = []
        for i in range(1, 6):
            ap_list: List[ItemPropSlotRaw] = []
            for suffix in ("a", "b"):
                code = str(row.get(f"aprop{i}{suffix}", "") or "").strip()
                if code and code not in ("xxx", "0"):
                    ap_list.append(
                        ItemPropSlotRaw(
                            code=code,
                            param=str(row.get(f"apar{i}{suffix}", "") or "").strip(),
                            min_val=str(row.get(f"amin{i}{suffix}", "") or "").strip(),
                            max_val=str(row.get(f"amax{i}{suffix}", "") or "").strip(),
                        )
                    )
            if ap_list:
                raw_aprops.append((i, tuple(ap_list)))
        set_id = str(row.get("set", "") or "").strip()
        set_items.append(
            SetItemRawRecord(
                index=idx,
                name_key=idx,
                fallback_name=idx,
                set_id=set_id,
                fallback_set_name=set_id,
                base_code=str(row.get("item", "") or "").strip(),
                fallback_base_name="",
                fallback_item_type="",
                fallback_type_code="",
                icon_key=str(row.get("invfile", "") or "").strip(),
                lvl=_to_int(row.get("lvl")),
                lvl_req=str(row.get("lvl req", "0") or "0").strip(),
                add_func=str(row.get("add func", "") or "").strip(),
                raw_props=raw_props,
                raw_aprops=tuple(raw_aprops),
                pre_partial_bonuses=(),
                raw_prop_codes=tuple(p.code.lower() for p in raw_props),
                has_raw_item_col=("item" in row),
                has_raw_lvl_req=("lvl req" in row),
            )
        )

    runewords: List[RunewordRawRecord] = []
    for row in safe_excel_table(repo, "runes"):
        if str(row.get("complete", "") or "").strip() != "1":
            continue
        rw_key = str(row.get("Name", "") or "").strip()
        star_name = str(row.get("*Rune Name", "") or "").strip()
        rune_codes = tuple(
            v
            for i in range(1, 7)
            if (v := str(row.get(f"Rune{i}", "") or "").strip()) and v != "xxx"
        )
        # The game reads a runeword's types and properties up to the first empty column.
        itypes = leading_values(row, "itype{i}", 6)[0]
        etypes = leading_values(row, "etype{i}", 3)[0]
        raw_props = _read_pair_slots(row, "T1Code", "T1Param", "T1Min", "T1Max", 7, stop_at_empty=True)
        runewords.append(
            RunewordRawRecord(
                name_key=rw_key,
                star_name=star_name,
                fallback_name=star_name or rw_key or "Unknown",
                complete=True,
                rune_codes=rune_codes,
                fallback_runes=(),
                itypes=itypes,
                etypes=etypes,
                fallback_base_items=(),
                fallback_required_level="",
                raw_props=raw_props,
                pre_rune_effects=(),
                has_raw_runes_col=True,
                has_raw_itypes_col=True,
                has_required_level_field=False,
            )
        )

    return ItemsTablesRecord(
        uniques=tuple(uniques),
        sets=sets,
        set_items=tuple(set_items),
        runewords=tuple(runewords),
        bases=bases,
        item_types=item_types,
        gems=gems,
        from_json=False,
        skill_reqlevels=skill_reqlevels,
        property_group_codes=property_group_codes,
        block_factors=block_factors,
    )


def _json_prop_to_slot(prop: Dict[str, Any]) -> ItemPropSlotRaw:
    has_struct = any(k in prop for k in ("min_val", "max_val", "numeric_values", "parameter_key"))
    return ItemPropSlotRaw(
        code=str(prop.get("code", "") or "").strip(),
        param=str(prop.get("param", "") or "").strip(),
        min_val=str(prop.get("min_val", "") or "").strip(),
        max_val=str(prop.get("max_val", "") or "").strip(),
        pre_resolved_text=str(prop.get("resolved_text", "") or "").strip(),
        canonical_code=str(prop.get("canonical_code", "") or "").strip(),
        parameter_key=str(prop.get("parameter_key", "") or "").strip(),
        numeric_values=tuple(float(v) for v in (prop.get("numeric_values") or ())),
        raw_prop_present=has_struct,
    )


def load_items_tables_from_json(
    item_db_dir: str,
    repo: Optional[D2RepositoryProtocol] = None,
) -> ItemsTablesRecord:
    """Load pre-exported item JSON fixtures together with repo support tables."""
    bases, item_types, gems, sets = _load_support_tables(repo)
    skill_reqlevels, property_group_codes = _load_extra_lookup_tables(repo)
    block_factors = load_charstats_block_factors(repo)

    uniques: List[UniqueItemRawRecord] = []
    set_items: List[SetItemRawRecord] = []
    runewords: List[RunewordRawRecord] = []

    if item_db_dir and os.path.isdir(item_db_dir):
        for root, _, files in os.walk(item_db_dir):
            for filename in sorted(files):
                if not filename.endswith(".json"):
                    continue
                full_path = os.path.join(root, filename)
                rel_path = os.path.relpath(full_path, item_db_dir).replace("\\", "/")
                with open(full_path, "r", encoding="utf-8") as handle:
                    payload = json.load(handle)

                if rel_path.startswith("uniques/"):
                    family = "unique"
                elif rel_path.startswith("sets/"):
                    family = "set"
                elif rel_path.startswith("runewords/"):
                    family = "runeword"
                else:
                    continue

                for entry in payload:
                    raw_row = entry.get("raw_row") or {}
                    if family == "unique":
                        idx = str(entry.get("id") or raw_row.get("index") or "").strip()
                        display_name = str(entry.get("display_name") or "").strip()
                        props = tuple(_json_prop_to_slot(p) for p in (entry.get("properties") or []))
                        has_prop_cols = any(f"prop{i}" in raw_row for i in range(1, 13))
                        raw_prop_codes = (
                            tuple(
                                str(raw_row.get(f"prop{i}", "")).strip().lower()
                                for i in range(1, 13)
                                if str(raw_row.get(f"prop{i}", "")).strip() not in ("", "xxx")
                            )
                            if has_prop_cols
                            else tuple(p.code.lower() for p in props if p.code)
                        )
                        uniques.append(
                            UniqueItemRawRecord(
                                index=idx,
                                name_key=idx or display_name,
                                fallback_name=display_name or idx,
                                base_code=str(raw_row.get("code", "") or "").strip(),
                                fallback_base_name=str(entry.get("base_item") or "").strip(),
                                fallback_item_type=str(entry.get("item_type") or "").strip(),
                                fallback_type_code=str(entry.get("item_type_code") or "").strip(),
                                icon_key=str(raw_row.get("invfile", "") or "").strip(),
                                lvl=_to_int(raw_row.get("lvl")),
                                lvl_req=str(raw_row.get("lvl req") if "lvl req" in raw_row else entry.get("lvl_req", "")).strip(),
                                disabled=False,
                                raw_props=props,
                                raw_prop_codes=raw_prop_codes,
                                has_raw_code_col=("code" in raw_row),
                                has_raw_lvl_req=("lvl req" in raw_row),
                                spawnable=str(raw_row.get("spawnable", "") or "").strip(),
                                has_spawnable_col=("spawnable" in raw_row),
                            )
                        )
                    elif family == "set":
                        idx = str(entry.get("id") or raw_row.get("index") or "").strip()
                        display_name = str(entry.get("display_name") or "").strip()
                        set_id = str(raw_row.get("set", "") or "").strip() or "Unknown Set"
                        props = tuple(_json_prop_to_slot(p) for p in (entry.get("properties") or []))
                        partials: List[ItemPartialBonusRaw] = []
                        for group in entry.get("partial_set_properties") or []:
                            partials.append(
                                ItemPartialBonusRaw(
                                    count=_to_int(group.get("count")),
                                    partner_id=str(group.get("partner_id") or "").strip(),
                                    partner_name_fallback=str(group.get("partner_name") or "").strip(),
                                    props=tuple(_json_prop_to_slot(p) for p in (group.get("properties") or [])),
                                )
                            )
                        has_prop_cols = any(f"prop{i}" in raw_row for i in range(1, 13))
                        raw_prop_codes = (
                            tuple(
                                str(raw_row.get(f"prop{i}", "")).strip().lower()
                                for i in range(1, 13)
                                if str(raw_row.get(f"prop{i}", "")).strip() not in ("", "xxx")
                            )
                            if has_prop_cols
                            else tuple(p.code.lower() for p in props if p.code)
                        )
                        set_items.append(
                            SetItemRawRecord(
                                index=idx,
                                name_key=idx or display_name,
                                fallback_name=display_name or idx,
                                set_id=set_id,
                                fallback_set_name=str(entry.get("set_name") or set_id).strip(),
                                base_code=str(raw_row.get("item", "") or "").strip(),
                                fallback_base_name=str(entry.get("base_item") or "").strip(),
                                fallback_item_type=str(entry.get("item_type") or "").strip(),
                                fallback_type_code=str(entry.get("item_type_code") or "").strip(),
                                icon_key=str(raw_row.get("invfile", "") or "").strip(),
                                lvl=_to_int(raw_row.get("lvl")),
                                lvl_req=str(raw_row.get("lvl req") if "lvl req" in raw_row else entry.get("lvl_req", "")).strip(),
                                add_func=str(raw_row.get("add func", "") or "").strip(),
                                raw_props=props,
                                raw_aprops=(),
                                pre_partial_bonuses=tuple(partials),
                                raw_prop_codes=raw_prop_codes,
                                has_raw_item_col=("item" in raw_row),
                                has_raw_lvl_req=("lvl req" in raw_row),
                            )
                        )
                    else:
                        rw_key = str(entry.get("id") or raw_row.get("Name") or "").strip()
                        star_name = str(raw_row.get("*Rune Name", "") or "").strip()
                        rw_name = str(entry.get("name") or star_name or rw_key or "Unknown").strip()
                        rune_codes = tuple(
                            v
                            for i in range(1, 7)
                            if (v := str(raw_row.get(f"Rune{i}", "") or "").strip()) and v != "xxx"
                        )
                        itypes = tuple(
                            v
                            for i in range(1, 7)
                            if (v := str(raw_row.get(f"itype{i}", "") or "").strip()) and v != "xxx"
                        )
                        etypes = tuple(
                            v
                            for i in range(1, 4)
                            if (v := str(raw_row.get(f"etype{i}", "") or "").strip()) and v != "xxx"
                        )
                        props = tuple(_json_prop_to_slot(p) for p in (entry.get("properties") or []))
                        pre_runes: List[ItemRuneEffectRaw] = []
                        for r_eff in entry.get("rune_properties") or []:
                            pre_runes.append(
                                ItemRuneEffectRaw(
                                    rune_code="",
                                    rune_fallback=str(r_eff.get("rune") or "").strip(),
                                    socket_group=str(r_eff.get("socket_group") or "").strip().lower(),
                                    slot_label_fallback=str(r_eff.get("slot_label") or "").strip(),
                                    props=tuple(_json_prop_to_slot(p) for p in (r_eff.get("properties") or [])),
                                )
                            )
                        runewords.append(
                            RunewordRawRecord(
                                name_key=rw_key,
                                star_name=star_name,
                                fallback_name=rw_name,
                                complete=True,
                                rune_codes=rune_codes,
                                fallback_runes=tuple(str(r).strip() for r in (entry.get("runes") or []) if str(r).strip()),
                                itypes=itypes,
                                etypes=etypes,
                                fallback_base_items=tuple(str(b).strip() for b in (entry.get("base_items") or []) if str(b).strip()),
                                fallback_required_level=str(entry.get("required_level", "") or "").strip(),
                                raw_props=props,
                                pre_rune_effects=tuple(pre_runes),
                                has_raw_runes_col=any(f"Rune{i}" in raw_row for i in range(1, 7)),
                                has_raw_itypes_col=any(f"itype{i}" in raw_row for i in range(1, 7)),
                                has_required_level_field=("required_level" in entry),
                            )
                        )

    return ItemsTablesRecord(
        uniques=tuple(uniques),
        sets=sets,
        set_items=tuple(set_items),
        runewords=tuple(runewords),
        bases=bases,
        item_types=item_types,
        gems=gems,
        from_json=True,
        skill_reqlevels=skill_reqlevels,
        property_group_codes=property_group_codes,
        block_factors=block_factors,
    )


def _fallback_type_labels_from_repos(repos: Sequence[D2RepositoryProtocol]) -> Dict[str, str]:
    by_code: Dict[str, str] = {}
    for candidate_repo in repos:
        for row in safe_excel_table(candidate_repo, "itemtypes"):
            code = str(row.get("Code", "") or "").strip()
            if not code:
                continue
            code_l = code.lower()
            if code_l in by_code:
                continue
            raw_item_type = str(row.get("ItemType", "") or "").strip()
            ui_cat = str(row.get("UICategory", "") or "").strip()
            text = (
                (resolve_localized_string(candidate_repo, raw_item_type) if raw_item_type else "")
                or (resolve_localized_string(candidate_repo, ui_cat) if ui_cat else "")
                or raw_item_type
                or code
            )
            by_code[code_l] = text
    return by_code


def resolve_items_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    rune_codes: Iterable[str] = (),
    type_codes: Iterable[str] = (),
    loot_category_specs: Iterable[Tuple[str, str]] = (),
    fx_specs: Iterable[Tuple[str, ItemPropSlotRaw]] = (),
    string_fallbacks: Optional[Mapping[str, str]] = None,
    resolve_props: Optional[Callable[[Tuple[Tuple[str, str, str, str], ...]], Sequence[str]]] = None,
    resolve_type_label: Optional[Callable[[str], str]] = None,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve item/set/runeword/base names, rune names, groups, loot categories, type labels, and properties."""
    resolved = resolve_string_keys(repo, string_keys, fallbacks=string_fallbacks, fallback_repos=fallback_repos)
    repos = [r for r in (repo, *fallback_repos) if r is not None]

    # Groups
    armor_label = ""
    weapons_label = ""
    acc_label = ""
    for candidate_repo in repos:
        if not armor_label:
            armor_label = resolve_localized_string(candidate_repo, "armor")
        if not weapons_label:
            raw_wep = resolve_localized_string(candidate_repo, "StrGemX3")
            if raw_wep:
                weapons_label = raw_wep.rstrip(":： ").strip()
        if not acc_label:
            acc_label = resolve_localized_string(candidate_repo, "accessories")
    resolved["group.armor"] = armor_label or "Armor"
    resolved["group.weapons"] = weapons_label or "Weapons"
    resolved["group.accessories"] = acc_label or "Accessories"
    resolved["group.other"] = "Other"

    # Runeword multi-slot labels (weapon / helm / shield)
    def _pick_slot(key: str, default: str) -> str:
        for candidate_repo in repos:
            val = resolve_localized_string(candidate_repo, key)
            if val:
                return val.rstrip(":： ").strip()
        return default

    resolved["slot.weapon"] = _pick_slot("StrGemX3", "Weapons")
    armor_slot = _pick_slot("StrGemX4", "Armor")
    helm_slot = _pick_slot("StrGemX1", "Helms")
    resolved["slot.helm"] = f"{armor_slot}/{helm_slot}"
    resolved["slot.shield"] = _pick_slot("StrGemX2", "Shields")

    # Rune names (short + full)
    base_name_keys_by_code: Dict[str, str] = {}
    for candidate_repo in repos:
        for row in safe_excel_table(candidate_repo, "misc"):
            c = str(row.get("code", "") or "").strip()
            if c and c not in base_name_keys_by_code:
                base_name_keys_by_code[c] = str(row.get("namestr") or row.get("name") or c).strip()

    for raw_rc in sorted({str(c or "").strip() for c in rune_codes if str(c or "").strip()}):
        short_winner = ""
        full_winner = ""
        name_key = base_name_keys_by_code.get(raw_rc, raw_rc)
        for candidate_repo in repos:
            if not short_winner:
                s = resolve_localized_string(candidate_repo, f"{raw_rc}L")
                if s:
                    short_winner = s
            if not full_winner:
                f_str = resolve_localized_string(candidate_repo, raw_rc) or resolve_localized_string(candidate_repo, name_key)
                if f_str:
                    full_winner = f_str
        resolved[f"rune.full.{raw_rc}"] = full_winner or raw_rc
        resolved[f"rune.short.{raw_rc}"] = short_winner or full_winner or raw_rc

    # Loot categories
    for ui_code, fallback_label in loot_category_specs:
        clean_ui = str(ui_code or "").strip()
        if not clean_ui:
            continue
        if clean_ui == "other":
            resolved["loot.other"] = "Other"
            continue
        winner = ""
        for candidate_repo in repos:
            text = resolve_localized_string(candidate_repo, clean_ui)
            if text:
                winner = text
                break
        resolved[f"loot.{clean_ui}"] = winner or str(fallback_label or clean_ui)

    # Item type labels
    clean_types = sorted({str(c or "").strip() for c in type_codes if str(c or "").strip()})
    if clean_types:
        fallback_type_map = {} if resolve_type_label is not None else _fallback_type_labels_from_repos(repos)
        for code in clean_types:
            label = ""
            if resolve_type_label is not None:
                label = str(resolve_type_label(code) or "").strip()
            if not label:
                label = fallback_type_map.get(code.lower(), "")
            resolved[f"type.{code.lower()}"] = label or code

    # Pre-resolved or resolver-evaluated properties
    for fx_key, slot in fx_specs:
        if not fx_key:
            continue
        if slot.pre_resolved_text:
            resolved[fx_key] = slot.pre_resolved_text
            continue
        if resolve_props is not None and slot.code:
            texts = [str(t).strip() for t in resolve_props((slot.as_tuple(),)) if str(t or "").strip()]
            if texts:
                resolved[fx_key] = texts[0]

    return resolved

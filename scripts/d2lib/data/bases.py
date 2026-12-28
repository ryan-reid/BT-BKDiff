"""Backend loader for ``armor.txt``, ``weapons.txt``, ``itemtypes.txt``, ``automagic.txt``, and ``qualityitems.txt``.

Strict Backend boundary: parses raw TSV rows into immutable, locale-neutral
DTOs and resolves referenced string-table keys, group/tier/class/loot-category
labels, item type labels, and property effect keys. Contains zero spawnability
or family-grouping rules, zero diffing, and zero HTML/UI formatting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from d2lib.columns import leading_values
from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import (
    D2RepositoryProtocol,
    get_class_name_maps,
    resolve_localized_string,
)

QUALITY_FLAG_COLUMNS: Tuple[str, ...] = (
    "armor",
    "weapon",
    "shield",
    "scepter",
    "wand",
    "staff",
    "bow",
    "boots",
    "gloves",
    "belt",
)

TIER_STRING_KEYS: Dict[str, Tuple[str, str]] = {
    "normal": ("LootFilterNormalQuality", "Normal"),
    "exceptional": ("LootFilterExceptionalQuality", "Exceptional"),
    "elite": ("LootFilterEliteQuality", "Elite"),
}

_BLUNT_UNDEAD_RAW: Tuple[Tuple[str, str, str, str], ...] = (("dmg-undead", "", "50", "50"),)


@dataclass(frozen=True)
class BaseItemTypeRecord:
    """Typed ``itemtypes.txt`` row used by base-item analysis."""

    code: str
    item_type_name: str
    equiv1: str
    equiv2: str
    ui_category: str
    store_page: str
    body_loc1: str
    class_code: str
    staff_mods_code: str
    max_sockets_1: int
    max_sockets_2: int
    max_sockets_3: int
    threshold_1: int
    threshold_2: int
    runeword_cat1: str
    runeword_cat2: str
    magic: str
    rare: str
    normal: str


@dataclass(frozen=True)
class BaseModRaw:
    """One raw modifier tuple ``(code, param, min, max)``."""

    code: str
    param: str
    min_val: str
    max_val: str

    def as_tuple(self) -> Tuple[str, str, str, str]:
        return (self.code, self.param, self.min_val, self.max_val)


@dataclass(frozen=True)
class AutomagicRawRecord:
    """Typed representation of one ``automagic.txt`` row."""

    group: str
    included_types: Tuple[str, ...]
    excluded_types: Tuple[str, ...]
    mods: Tuple[BaseModRaw, ...]


@dataclass(frozen=True)
class QualityItemRawRecord:
    """Typed representation of one ``qualityitems.txt`` row."""

    flags: Tuple[str, ...]
    mods: Tuple[BaseModRaw, ...]


@dataclass(frozen=True)
class BaseItemRawRecord:
    """Typed, locale-neutral representation of one ``armor.txt`` or ``weapons.txt`` row."""

    code: str
    source_table: str
    name_key: str
    raw_name: str
    icon_key: str
    type_code: str
    type2_code: str
    norm_code: str
    uber_code: str
    ultra_code: str
    quest: str
    has_spawnable_col: bool
    spawnable: str
    level: int
    level_req: int
    str_req: int
    dex_req: int
    block: int
    magic_level: int
    speed: int
    durability: int
    gem_sockets: int
    auto_prefix: str
    has_minac: bool
    defense_min: Optional[int]
    defense_max: Optional[int]
    raw_mindam: Optional[int]
    raw_maxdam: Optional[int]
    two_hand_damage_min: Optional[int]
    two_hand_damage_max: Optional[int]
    throw_damage_min: Optional[int]
    throw_damage_max: Optional[int]
    is_2handed: bool
    is_1or2handed: bool
    inv_width: int = 0
    inv_height: int = 0


@dataclass(frozen=True)
class BaseTablesRecord:
    """Parsed base-item source tables for one repository snapshot."""

    armor: Tuple[BaseItemRawRecord, ...] = ()
    weapons: Tuple[BaseItemRawRecord, ...] = ()
    item_types: Tuple[BaseItemTypeRecord, ...] = ()
    automagic: Tuple[AutomagicRawRecord, ...] = ()
    quality_items: Tuple[QualityItemRawRecord, ...] = ()
    block_factors: Tuple[Tuple[str, int], ...] = ()


def _to_int(value: Any) -> int:
    try:
        text = str(value or "").strip()
        return int(text) if text else 0
    except (ValueError, TypeError):
        return 0


def _opt_int(row: Dict[str, str], col: str) -> Optional[int]:
    raw = str(row.get(col, "") or "").strip()
    if not raw:
        return None
    return _to_int(raw)


def _read_mods(row: Dict[str, str], max_slots: int, *, stop_at_empty: bool = False) -> Tuple[BaseModRaw, ...]:
    mods: List[BaseModRaw] = []
    for i in range(1, max_slots + 1):
        code = str(row.get(f"mod{i}code", "") or "").strip()
        if not code and stop_at_empty:
            break
        if not code or code == "xxx":
            continue
        mods.append(
            BaseModRaw(
                code=code,
                param=str(row.get(f"mod{i}param", "") or "").strip(),
                min_val=str(row.get(f"mod{i}min", "") or "").strip(),
                max_val=str(row.get(f"mod{i}max", "") or "").strip(),
            )
        )
    return tuple(mods)


def parse_base_item_row(row: Dict[str, str], source_table: str = "") -> Optional[BaseItemRawRecord]:
    """Parse one raw ``armor.txt`` or ``weapons.txt`` dictionary into ``BaseItemRawRecord``."""
    code = str(row.get("code", "") or "").strip()
    if not code:
        return None
    name_key = str(row.get("namestr") or row.get("name") or code).strip()
    raw_name = str(row.get("name") or row.get("namestr") or code).strip()
    has_minac = "minac" in row
    table_name = source_table or ("armor" if has_minac else "weapons")

    return BaseItemRawRecord(
        code=code,
        source_table=table_name,
        name_key=name_key,
        raw_name=raw_name,
        icon_key=str(row.get("invfile", "") or "").strip(),
        type_code=str(row.get("type", "") or "").strip(),
        type2_code=str(row.get("type2", "") or "").strip(),
        norm_code=str(row.get("normcode", "") or "").strip(),
        uber_code=str(row.get("ubercode", "") or "").strip(),
        ultra_code=str(row.get("ultracode", "") or "").strip(),
        quest=str(row.get("quest", "") or "").strip(),
        has_spawnable_col=("spawnable" in row),
        spawnable=str(row.get("spawnable", "") or "").strip(),
        level=_to_int(row.get("level")),
        level_req=_to_int(row.get("levelreq")),
        str_req=_to_int(row.get("reqstr")),
        dex_req=_to_int(row.get("reqdex")),
        block=_to_int(row.get("block")),
        magic_level=_to_int(row.get("magic lvl")),
        speed=_to_int(row.get("speed")),
        durability=0 if str(row.get("nodurability", "") or "").strip() == "1" else _to_int(row.get("durability")),
        gem_sockets=_to_int(row.get("gemsockets")),
        auto_prefix=str(row.get("auto prefix", "") or "").strip(),
        has_minac=has_minac,
        defense_min=_to_int(row.get("minac")) if has_minac else None,
        defense_max=_to_int(row.get("maxac")) if "maxac" in row else None,
        raw_mindam=_opt_int(row, "mindam"),
        raw_maxdam=_opt_int(row, "maxdam"),
        two_hand_damage_min=_opt_int(row, "2handmindam"),
        two_hand_damage_max=_opt_int(row, "2handmaxdam"),
        throw_damage_min=_opt_int(row, "minmisdam"),
        throw_damage_max=_opt_int(row, "maxmisdam"),
        is_2handed=str(row.get("2handed", "") or "").strip() == "1",
        is_1or2handed=str(row.get("1or2handed", "") or "").strip() == "1",
        inv_width=_to_int(row.get("invwidth")),
        inv_height=_to_int(row.get("invheight")),
    )


def _parse_item_type_rows(rows: List[Dict[str, str]]) -> Tuple[BaseItemTypeRecord, ...]:
    merged_rows: Dict[str, Dict[str, str]] = {}
    order: List[str] = []
    for row in rows:
        code = str(row.get("Code", "") or "").strip()
        if not code:
            continue
        if code in merged_rows:
            merged = dict(merged_rows[code])
            for key, value in row.items():
                if str(value or "").strip():
                    merged[key] = value
            merged_rows[code] = merged
        else:
            merged_rows[code] = dict(row)
            order.append(code)

    result: List[BaseItemTypeRecord] = []
    for code in order:
        row = merged_rows[code]
        t1_raw = str(row.get("MaxSocketsLevelThreshold1") or row.get("MaxSocketsLevelThresholdOne") or "25").strip()
        t2_raw = str(row.get("MaxSocketsLevelThreshold2") or row.get("MaxSocketsLevelThresholdTwo") or "40").strip()
        result.append(
            BaseItemTypeRecord(
                code=code,
                item_type_name=str(row.get("ItemType", "") or "").strip(),
                equiv1=str(row.get("Equiv1", "") or "").strip(),
                equiv2=str(row.get("Equiv2", "") or "").strip(),
                ui_category=str(row.get("UICategory", "") or "").strip(),
                store_page=str(row.get("StorePage", "") or "").strip(),
                body_loc1=str(row.get("BodyLoc1", "") or "").strip(),
                class_code=str(row.get("Class", "") or "").strip(),
                staff_mods_code=str(row.get("StaffMods", "") or "").strip(),
                max_sockets_1=_to_int(row.get("MaxSockets1")),
                max_sockets_2=_to_int(row.get("MaxSockets2")),
                max_sockets_3=_to_int(row.get("MaxSockets3")),
                threshold_1=_to_int(t1_raw or "25"),
                threshold_2=_to_int(t2_raw or "40"),
                runeword_cat1=str(row.get("RunewordCategory1", "") or "").strip(),
                runeword_cat2=str(row.get("RunewordCategory2", "") or "").strip(),
                magic=str(row.get("Magic", "") or "").strip(),
                rare=str(row.get("Rare", "") or "").strip(),
                normal=str(row.get("Normal", "") or "").strip(),
            )
        )
    return tuple(result)


def load_charstats_block_factors(repo: Optional[D2RepositoryProtocol]) -> Tuple[Tuple[str, int], ...]:
    """Extract per-class 3-letter code -> ``BlockFactor`` pairs from ``charstats.txt``."""
    if repo is None:
        return ()
    factors: List[Tuple[str, int]] = []
    seen: set[str] = set()
    for row in safe_excel_table(repo, "charstats"):
        cls_name = str(row.get("class", "") or "").strip()
        if not cls_name or cls_name.casefold() == "expansion":
            continue
        abbr = cls_name[:3].casefold()
        if abbr in seen:
            continue
        seen.add(abbr)
        factors.append((abbr, _to_int(row.get("BlockFactor"))))
    return tuple(factors)


def load_bases_tables(repo: Optional[D2RepositoryProtocol]) -> BaseTablesRecord:
    """Load and normalize ``armor.txt``, ``weapons.txt``, ``itemtypes.txt``, ``automagic.txt``, ``qualityitems.txt``, and ``charstats.txt``."""
    if repo is None:
        return BaseTablesRecord()

    item_types = _parse_item_type_rows(safe_excel_table(repo, "itemtypes"))
    block_factors = load_charstats_block_factors(repo)

    armor: List[BaseItemRawRecord] = []
    for row in safe_excel_table(repo, "armor"):
        parsed = parse_base_item_row(row, "armor")
        if parsed is not None:
            armor.append(parsed)

    weapons: List[BaseItemRawRecord] = []
    for row in safe_excel_table(repo, "weapons"):
        parsed = parse_base_item_row(row, "weapons")
        if parsed is not None:
            weapons.append(parsed)

    automagic: List[AutomagicRawRecord] = []
    for row in safe_excel_table(repo, "automagic"):
        group = str(row.get("group", "") or "").strip()
        # Automagic is a magic affix: the game stops at the first empty column.
        mods = _read_mods(row, 3, stop_at_empty=True)
        included, ignored_types = leading_values(row, "itype{i}", 7)
        excluded = leading_values(row, "etype{i}", 5)[0]
        if not included and ignored_types:
            # itype1 is empty, so the game gives this row no item type: it applies to nothing
            # (an empty list would read as "every type").
            continue
        automagic.append(
            AutomagicRawRecord(
                group=group,
                included_types=included,
                excluded_types=excluded,
                mods=mods,
            )
        )

    quality_items: List[QualityItemRawRecord] = []
    for row in safe_excel_table(repo, "qualityitems"):
        flags = tuple(col for col in QUALITY_FLAG_COLUMNS if str(row.get(col, "") or "").strip() == "1")
        mods = _read_mods(row, 2)
        if flags or mods:
            quality_items.append(QualityItemRawRecord(flags=flags, mods=mods))

    return BaseTablesRecord(
        armor=tuple(armor),
        weapons=tuple(weapons),
        item_types=item_types,
        automagic=tuple(automagic),
        quality_items=tuple(quality_items),
        block_factors=block_factors,
    )


def _resolve_blunt_undead_fallback(repos: Sequence[D2RepositoryProtocol]) -> str:
    for candidate_repo in repos:
        mod_str = resolve_localized_string(candidate_repo, "ModStr4f")
        if mod_str:
            return mod_str.replace("%+d", "+50").replace("%d", "50").replace("%%", "%")
    return "+50% Damage to Undead"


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


def resolve_bases_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    type_codes: Iterable[str] = (),
    loot_category_specs: Iterable[Tuple[str, str]] = (),
    fx_specs: Iterable[Tuple[str, Tuple[Tuple[str, str, str, str], ...]]] = (),
    resolve_props: Optional[Callable[[Tuple[Tuple[str, str, str, str], ...]], Sequence[str]]] = None,
    resolve_type_label: Optional[Callable[[str], str]] = None,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve base-item names, tiers, groups, classes, loot categories, type labels, and property effects."""
    resolved = resolve_string_keys(repo, string_keys, fallback_repos=fallback_repos)
    repos = [r for r in (repo, *fallback_repos) if r is not None]

    # Tiers
    for tier_key, (str_key, fallback) in TIER_STRING_KEYS.items():
        winner = ""
        for candidate_repo in repos:
            text = resolve_localized_string(candidate_repo, str_key)
            if text:
                winner = text
                break
        resolved[f"tier.{tier_key}"] = winner or fallback

    # Families/Filter groups
    armor_label = ""
    weapons_label = ""
    for candidate_repo in repos:
        if not armor_label:
            armor_label = resolve_localized_string(candidate_repo, "armor")
        if not weapons_label:
            raw_wep = resolve_localized_string(candidate_repo, "StrGemX3")
            if raw_wep:
                weapons_label = raw_wep.rstrip(":： ").strip()
    resolved["group.armor"] = armor_label or "Armor"
    resolved["group.weapons"] = weapons_label or "Weapons"

    # Character class restriction & staffmod names from charstats.txt
    class_names: Dict[str, str] = {}
    for candidate_repo in repos:
        _, by_abbr = get_class_name_maps(candidate_repo)
        for abbr, label in by_abbr.items():
            if abbr and label:
                class_names.setdefault(abbr.casefold(), label)
    for abbr, label in class_names.items():
        resolved[f"class.{abbr}"] = label

    # Loot categories (UICategory)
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
    clean_type_codes = sorted({str(c or "").strip() for c in type_codes if str(c or "").strip()})
    if clean_type_codes:
        fallback_type_map = {} if resolve_type_label is not None else _fallback_type_labels_from_repos(repos)
        for code in clean_type_codes:
            label = ""
            if resolve_type_label is not None:
                label = str(resolve_type_label(code) or "").strip()
            if not label:
                label = fallback_type_map.get(code.lower(), "")
            resolved[f"type.{code.lower()}"] = label or code

    # Pre-resolved property / inherent / auto-prefix / superior mod lines
    for fx_key, raw_mods in fx_specs:
        if not fx_key or not raw_mods:
            continue
        texts: List[str] = []
        if resolve_props is not None:
            texts = [str(t).strip() for t in resolve_props(raw_mods) if str(t or "").strip()]
        if raw_mods == _BLUNT_UNDEAD_RAW and (
            not texts or texts[0].startswith("Unknown property")
        ):
            texts = [_resolve_blunt_undead_fallback(repos)]
        if texts:
            resolved[fx_key] = " / ".join(texts)

    return resolved

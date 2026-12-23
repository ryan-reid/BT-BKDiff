"""Pure, locale-neutral Business domain rules and comparisons for Base Items.

Strict Business boundary: consumes immutable Backend DTOs (`BaseTablesRecord`),
applies Diablo II base-item family linking, socket capacity, weapon/armor
damage mode rules, quality/automagic collapsing, and baseline diffing.
Contains zero ``D2Repository`` calls, zero locale parameters, zero pre-baked
``search_text``, and zero HTML/UI strings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha1
import json
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.bases import (
    AutomagicRawRecord,
    BaseItemRawRecord,
    BaseItemTypeRecord,
    BaseTablesRecord,
)
from d2lib.domain.properties import collapse_raw_properties
from d2lib.game_math import calculate_shield_block

SCHEMA_VERSION = 1

HIDDEN_TYPE_CODES: frozenset[str] = frozenset({"ac5", "clas"})
TIER_ORDER: Tuple[str, ...] = ("normal", "exceptional", "elite")
BLUNT_INHERENT_MODS: Tuple[Tuple[str, str, str, str], ...] = (("dmg-undead", "", "50", "50"),)

_SPECIFIC_ARMOR_QUALITY_COLS: Dict[str, str] = {
    "shld": "shield",
    "shie": "shield",
    "ashd": "shield",
    "boot": "boots",
    "glov": "gloves",
    "belt": "belt",
}

_SPECIFIC_WEAPON_QUALITY_COLS: Dict[str, str] = {
    "scep": "scepter",
    "wand": "wand",
    "staf": "staff",
    "bow": "bow",
    "xbow": "bow",
}

RawModTuple = Tuple[str, str, str, str]
RawModGroup = Tuple[RawModTuple, ...]


def fx_key_for_mods(mods: RawModGroup) -> str:
    """Return a deterministic locale-neutral hash key for a collapsed modifier group."""
    payload = json.dumps(mods, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return f"fx:{sha1(payload).hexdigest()[:12]}"


def type_chain(
    item_types_by_code: Mapping[str, BaseItemTypeRecord],
    *codes: str,
) -> Tuple[str, ...]:
    """Walk ``Equiv1`` -> ``Equiv2`` inheritance without cycles or duplicates."""
    result: List[str] = []

    def _visit(raw_code: str) -> None:
        code = str(raw_code or "").strip()
        if not code or code in result:
            return
        result.append(code)
        rec = item_types_by_code.get(code)
        if rec is None:
            return
        _visit(rec.equiv1)
        _visit(rec.equiv2)

    for code in codes:
        _visit(code)
    return tuple(result)


def is_spawnable_base(row: BaseItemRawRecord) -> bool:
    """Return True when a base armor/weapon row is non-quest and spawnable."""
    if row.quest and row.quest != "0":
        return False
    if row.has_spawnable_col and row.spawnable != "1":
        return False
    return True


def quality_columns_for_item_type(chain: Sequence[str]) -> frozenset[str]:
    """Map an ``itemtypes`` inheritance chain to matching ``qualityitems.txt`` flag columns."""
    chain_set = set(chain)
    columns: set[str] = set()
    specific_armor = {col for code, col in _SPECIFIC_ARMOR_QUALITY_COLS.items() if code in chain_set}
    if specific_armor:
        columns.update(specific_armor)
    elif "armo" in chain_set:
        columns.add("armor")

    specific_weapon = {col for code, col in _SPECIFIC_WEAPON_QUALITY_COLS.items() if code in chain_set}
    if specific_weapon:
        columns.update(specific_weapon)
    elif "weap" in chain_set:
        columns.add("weapon")
    return frozenset(columns)


def _automagic_row_applies(rec: AutomagicRawRecord, chain_set: set[str]) -> bool:
    if rec.included_types and not any(code in chain_set for code in rec.included_types):
        return False
    if rec.excluded_types and any(code in chain_set for code in rec.excluded_types):
        return False
    return True


def collapse_mod_groups(
    mod_groups: Sequence[Sequence[RawModTuple]],
) -> Tuple[RawModGroup, ...]:
    """Collapse single-mod integer ranges sharing ``(code, param)`` keys in first-seen order."""
    range_groups: Dict[Tuple[str, str], List[Any]] = {}
    passthrough: List[RawModGroup] = []
    seen_passthrough: set[RawModGroup] = set()

    for mods in mod_groups:
        if not mods:
            continue
        if len(mods) == 1:
            raw_code, raw_param, raw_min, raw_max = mods[0]
            code = str(raw_code or "").strip()
            param = str(raw_param or "").strip()
            min_s = str(raw_min or "").strip()
            max_s = str(raw_max or "").strip()
            if min_s or max_s:
                eff_min = min_s or max_s
                eff_max = max_s or min_s
                try:
                    v_min = int(eff_min)
                    v_max = int(eff_max)
                except ValueError:
                    v_min = v_max = None
                if v_min is not None and v_max is not None:
                    lo, hi = (v_min, v_max) if v_min <= v_max else (v_max, v_min)
                    key = (code.casefold(), param.casefold())
                    if key not in range_groups:
                        range_groups[key] = [code, param, lo, hi]
                    else:
                        range_groups[key][2] = min(range_groups[key][2], lo)
                        range_groups[key][3] = max(range_groups[key][3], hi)
                    continue
            single_group: RawModGroup = ((code, param, min_s, max_s),)
            if code and single_group not in seen_passthrough:
                passthrough.append(single_group)
                seen_passthrough.add(single_group)
            continue

        normalized_group = tuple(
            (
                str(c or "").strip(),
                str(p or "").strip(),
                str(mn or "").strip(),
                str(mx or "").strip(),
            )
            for c, p, mn, mx in mods
            if str(c or "").strip()
        )
        if normalized_group and normalized_group not in seen_passthrough:
            passthrough.append(normalized_group)
            seen_passthrough.add(normalized_group)

    result: List[RawModGroup] = []
    seen_result: set[RawModGroup] = set()
    for code, param, lo, hi in range_groups.values():
        entry: RawModGroup = ((code, param, str(lo), str(hi)),)
        if entry not in seen_result:
            result.append(entry)
            seen_result.add(entry)
    for entry in passthrough:
        if entry not in seen_result:
            result.append(entry)
            seen_result.add(entry)
    return tuple(result)


@dataclass(frozen=True)
class BaseItemAnalysis:
    """Computed locale-neutral attributes for a single base item row."""

    code: str
    name_key: str
    fallback_name: str
    icon_key: str
    tier_key: str
    type_code: str
    type_codes: Tuple[str, ...]
    visible_type_codes: Tuple[str, ...]
    loot_category_key: str
    loot_category_fallback: str
    class_restriction_code: str
    staffmod_class_code: str
    level: int
    level_req: int
    defense_min: Optional[int]
    defense_max: Optional[int]
    damage_min: Optional[int]
    damage_max: Optional[int]
    two_hand_damage_min: Optional[int]
    two_hand_damage_max: Optional[int]
    throw_damage_min: Optional[int]
    throw_damage_max: Optional[int]
    damage_kind: str
    two_handed_only: bool
    str_req: int
    dex_req: int
    block: int
    sockets: int
    max_sockets_by_ilvl: Dict[str, int]
    magic_level: int
    speed: int
    durability: int
    is_weapon: bool
    inherent_mods: Tuple[RawModGroup, ...]
    auto_prefix_raw_mods: Tuple[RawModGroup, ...]
    auto_prefix_collapsed_mods: Tuple[RawModGroup, ...]
    quality_bonus_raw_mods: Tuple[RawModGroup, ...]
    quality_bonus_collapsed_mods: Tuple[RawModGroup, ...]


@dataclass(frozen=True)
class BaseFamilyAnalysis:
    """Computed Normal/Exceptional/Elite base-item family."""

    id: str
    head_code: str
    name_key: str
    fallback_name: str
    group_key: str
    class_codes: Tuple[str, ...]
    max_sockets: int
    fastest_speed: int
    members: Tuple[BaseItemAnalysis, ...]


@dataclass(frozen=True)
class BaseStatDiff:
    """One scalar/range comparison row for a base item."""

    key: str
    old: Optional[str]
    new: Optional[str]
    status: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "old": self.old,
            "new": self.new,
            "status": self.status,
        }


@dataclass(frozen=True)
class BasePropertyDiff:
    """One inherent/auto-prefix/superior comparison row referencing ``fx:`` keys."""

    key: str
    show_label: bool
    old_fx_key: Optional[str]
    new_fx_key: Optional[str]
    status: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "show_label": self.show_label,
            "old_fx_key": self.old_fx_key,
            "new_fx_key": self.new_fx_key,
            "status": self.status,
        }


@dataclass(frozen=True)
class BaseMemberComparison:
    """Structured diff comparing current base item against baseline."""

    state: str
    stat_rows: Tuple[BaseStatDiff, ...]
    property_rows: Tuple[BasePropertyDiff, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "stat_rows": [r.to_dict() for r in self.stat_rows],
            "property_rows": [r.to_dict() for r in self.property_rows],
        }


@dataclass(frozen=True)
class BaseMemberReport:
    """JSON-serializable base item member report."""

    code: str
    name_key: str
    fallback_name: str
    icon_key: str
    tier_key: str
    type_code: str
    type_codes: Tuple[str, ...]
    visible_type_codes: Tuple[str, ...]
    loot_category_key: str
    class_restriction_code: str
    staffmod_class_code: str
    level: int
    level_req: int
    defense_min: Optional[int]
    defense_max: Optional[int]
    damage_min: Optional[int]
    damage_max: Optional[int]
    two_hand_damage_min: Optional[int]
    two_hand_damage_max: Optional[int]
    throw_damage_min: Optional[int]
    throw_damage_max: Optional[int]
    damage_kind: str
    two_handed_only: bool
    str_req: int
    dex_req: int
    block: int
    sockets: int
    max_sockets_by_ilvl: Dict[str, int]
    magic_level: int
    speed: int
    durability: int
    is_weapon: bool
    inherent_fx_keys: Tuple[str, ...]
    auto_prefix_fx_keys: Tuple[str, ...]
    quality_bonus_fx_keys: Tuple[str, ...]
    comparison: BaseMemberComparison
    block_by_class: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "name_key": self.name_key,
            "fallback_name": self.fallback_name,
            "icon_key": self.icon_key,
            "icon_src": "",
            "tier_key": self.tier_key,
            "type_code": self.type_code,
            "type_codes": list(self.type_codes),
            "visible_type_codes": list(self.visible_type_codes),
            "loot_category_key": self.loot_category_key,
            "class_restriction_code": self.class_restriction_code,
            "staffmod_class_code": self.staffmod_class_code,
            "level": self.level,
            "level_req": self.level_req,
            "defense_min": self.defense_min,
            "defense_max": self.defense_max,
            "damage_min": self.damage_min,
            "damage_max": self.damage_max,
            "two_hand_damage_min": self.two_hand_damage_min,
            "two_hand_damage_max": self.two_hand_damage_max,
            "throw_damage_min": self.throw_damage_min,
            "throw_damage_max": self.throw_damage_max,
            "damage_kind": self.damage_kind,
            "two_handed_only": self.two_handed_only,
            "str_req": self.str_req,
            "dex_req": self.dex_req,
            "block": self.block,
            "block_by_class": dict(self.block_by_class),
            "sockets": self.sockets,
            "max_sockets_by_ilvl": dict(self.max_sockets_by_ilvl),
            "magic_level": self.magic_level,
            "speed": self.speed,
            "durability": self.durability,
            "is_weapon": self.is_weapon,
            "inherent_fx_keys": list(self.inherent_fx_keys),
            "auto_prefix_fx_keys": list(self.auto_prefix_fx_keys),
            "quality_bonus_fx_keys": list(self.quality_bonus_fx_keys),
            "comparison": self.comparison.to_dict(),
        }


@dataclass(frozen=True)
class BaseFamilyReport:
    """JSON-serializable base item family report."""

    id: str
    head_code: str
    name_key: str
    fallback_name: str
    group_key: str
    class_codes: Tuple[str, ...]
    max_sockets: int
    fastest_speed: int
    members: Tuple[BaseMemberReport, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "head_code": self.head_code,
            "name_key": self.name_key,
            "fallback_name": self.fallback_name,
            "group_key": self.group_key,
            "class_codes": list(self.class_codes),
            "max_sockets": self.max_sockets,
            "fastest_speed": self.fastest_speed,
            "members": [m.to_dict() for m in self.members],
        }


@dataclass(frozen=True)
class BasesReport:
    """Top-level locale-neutral Business report for ``data/bases.json``."""

    families: Tuple[BaseFamilyReport, ...]
    groups: Tuple[str, ...]
    tier_keys: Tuple[str, ...]
    speeds: Tuple[int, ...]
    class_codes: Tuple[str, ...]
    type_codes: Tuple[str, ...]
    max_sockets: int
    string_keys: Tuple[str, ...]
    loot_category_specs: Tuple[Tuple[str, str], ...]
    fx_specs: Tuple[Tuple[str, RawModGroup], ...]
    all_member_comparisons: Dict[str, BaseMemberComparison]

    def to_dict(self) -> Dict[str, Any]:
        members = [m for f in self.families for m in f.members]
        return {
            "schema_version": SCHEMA_VERSION,
            "summary": {
                "family_count": len(self.families),
                "member_count": len(members),
                "modified_members": sum(1 for m in members if m.comparison.state == "modified"),
                "added_members": sum(1 for m in members if m.comparison.state == "added"),
                "unchanged_members": sum(1 for m in members if m.comparison.state == "unchanged"),
                "armor_families": sum(1 for f in self.families if f.group_key == "armor"),
                "weapon_families": sum(1 for f in self.families if f.group_key == "weapons"),
                "max_sockets": self.max_sockets,
            },
            "filters": {
                "groups": list(self.groups),
                "tier_keys": list(self.tier_keys),
                "speeds": list(self.speeds),
                "class_codes": list(self.class_codes),
                "type_codes": list(self.type_codes),
                "max_sockets": self.max_sockets,
            },
            "families": [f.to_dict() for f in self.families],
        }


def analyze_base_item(
    row: BaseItemRawRecord,
    tier_key: str,
    tables: BaseTablesRecord,
    *,
    item_types_by_code: Optional[Mapping[str, BaseItemTypeRecord]] = None,
    automagic_by_group: Optional[Mapping[str, Sequence[AutomagicRawRecord]]] = None,
) -> BaseItemAnalysis:
    """Compute pure D2 base-item mechanics for a single parsed base row."""
    if item_types_by_code is None:
        item_types_by_code = {t.code: t for t in tables.item_types}
    if automagic_by_group is None:
        grouped: Dict[str, List[AutomagicRawRecord]] = {}
        for rec in tables.automagic:
            if rec.group:
                grouped.setdefault(rec.group, []).append(rec)
        automagic_by_group = grouped

    chain = type_chain(item_types_by_code, row.type_code, row.type2_code)
    chain_set = set(chain)
    visible_types = tuple(c for c in chain if c not in HIDDEN_TYPE_CODES)
    item_type = item_types_by_code.get(row.type_code)

    loot_category_key = "other"
    loot_category_fallback = "Other"
    for code in chain:
        t_rec = item_types_by_code.get(code)
        if t_rec and t_rec.ui_category:
            loot_category_key = t_rec.ui_category
            loot_category_fallback = t_rec.item_type_name or t_rec.ui_category
            break

    class_restriction_code = ""
    for code in chain:
        t_rec = item_types_by_code.get(code)
        if t_rec and t_rec.class_code:
            class_restriction_code = t_rec.class_code.casefold()
            break

    staffmod_class_code = ""
    for code in chain:
        t_rec = item_types_by_code.get(code)
        if t_rec and t_rec.staff_mods_code:
            staffmod_class_code = t_rec.staff_mods_code.casefold()
            break

    inv_cap = (row.inv_width * row.inv_height) if (row.inv_width > 0 and row.inv_height > 0) else 0
    base_sockets = min(row.gem_sockets, inv_cap) if inv_cap > 0 else row.gem_sockets
    type_sockets = (
        (item_type.max_sockets_1, item_type.max_sockets_2, item_type.max_sockets_3)
        if item_type is not None
        else (0, 0, 0)
    )
    t1 = item_type.threshold_1 if item_type is not None else 25
    t2 = item_type.threshold_2 if item_type is not None else 40
    # D2MOO ITEMS_GetMaxSockets: the item type's MaxSocketsN caps sockets even
    # when it is 0 (that type cannot be socketed in that ilvl range). Only an
    # unknown item type leaves the base's own GemSockets uncapped.
    def _cap(type_cap: int) -> int:
        return min(base_sockets, max(0, type_cap)) if item_type is not None else base_sockets

    max_sockets_by_ilvl = {
        f"1-{t1}": _cap(type_sockets[0]),
        f"{t1 + 1}-{t2}": _cap(type_sockets[1]),
        f"{t2 + 1}+": _cap(type_sockets[2]),
    }
    sockets = max(max_sockets_by_ilvl.values())

    inherent_mods: Tuple[RawModGroup, ...] = (BLUNT_INHERENT_MODS,) if "blun" in chain_set else ()

    auto_prefix_raw: List[RawModGroup] = []
    if row.auto_prefix and row.auto_prefix != "0":
        for p_row in automagic_by_group.get(row.auto_prefix, ()):
            if not _automagic_row_applies(p_row, chain_set):
                continue
            collapsed_mods = collapse_raw_properties([mod.as_tuple() for mod in p_row.mods])
            for mod_tuple in collapsed_mods:
                if mod_tuple and mod_tuple[0]:
                    auto_prefix_raw.append((mod_tuple,))
    auto_prefix_collapsed = collapse_mod_groups(auto_prefix_raw)

    quality_cols = quality_columns_for_item_type(chain)
    quality_raw: List[RawModGroup] = []
    if quality_cols:
        for q_row in tables.quality_items:
            if not q_row.mods or not any(flag in quality_cols for flag in q_row.flags):
                continue
            quality_raw.append(tuple(m.as_tuple() for m in q_row.mods))
    quality_collapsed = collapse_mod_groups(quality_raw)

    two_handed_only = row.is_2handed and not row.is_1or2handed
    if row.has_minac:
        if chain_set & {"shld", "shie", "ashd"}:
            damage_kind = "smite"
        elif "boot" in chain_set:
            damage_kind = "kick"
        else:
            damage_kind = ""
    else:
        damage_kind = "weapon"

    clean_tier = str(tier_key or "normal").strip().lower() or "normal"
    return BaseItemAnalysis(
        code=row.code,
        name_key=row.name_key,
        fallback_name=row.raw_name or row.name_key or row.code,
        icon_key=row.icon_key,
        tier_key=clean_tier,
        type_code=row.type_code,
        type_codes=chain,
        visible_type_codes=visible_types,
        loot_category_key=loot_category_key,
        loot_category_fallback=loot_category_fallback,
        class_restriction_code=class_restriction_code,
        staffmod_class_code=staffmod_class_code,
        level=row.level,
        level_req=row.level_req,
        defense_min=row.defense_min,
        defense_max=row.defense_max,
        damage_min=None if two_handed_only else row.raw_mindam,
        damage_max=None if two_handed_only else row.raw_maxdam,
        two_hand_damage_min=row.two_hand_damage_min,
        two_hand_damage_max=row.two_hand_damage_max,
        throw_damage_min=row.throw_damage_min,
        throw_damage_max=row.throw_damage_max,
        damage_kind=damage_kind,
        two_handed_only=two_handed_only,
        str_req=row.str_req,
        dex_req=row.dex_req,
        block=row.block,
        sockets=sockets,
        max_sockets_by_ilvl=max_sockets_by_ilvl,
        magic_level=row.magic_level,
        speed=row.speed,
        durability=row.durability,
        is_weapon=(row.defense_min is None),
        inherent_mods=inherent_mods,
        auto_prefix_raw_mods=tuple(auto_prefix_raw),
        auto_prefix_collapsed_mods=auto_prefix_collapsed,
        quality_bonus_raw_mods=tuple(quality_raw),
        quality_bonus_collapsed_mods=quality_collapsed,
    )


def analyze_base_families(tables: BaseTablesRecord) -> Tuple[BaseFamilyAnalysis, ...]:
    """Group spawnable base armor/weapons into Normal/Exceptional/Elite families."""
    all_rows = tables.armor + tables.weapons
    code_to_row: Dict[str, BaseItemRawRecord] = {r.code: r for r in all_rows if r.code}
    item_types_by_code = {t.code: t for t in tables.item_types}
    automagic_by_group: Dict[str, List[AutomagicRawRecord]] = {}
    for rec in tables.automagic:
        if rec.group:
            automagic_by_group.setdefault(rec.group, []).append(rec)

    seen_codes: set[str] = set()
    families: List[BaseFamilyAnalysis] = []

    for row in all_rows:
        code = row.code
        if not code or code in seen_codes or not is_spawnable_base(row):
            continue
        norm_code = row.norm_code
        if norm_code and norm_code != code and norm_code in code_to_row:
            continue

        member_codes = [code]
        for upgrade_code in (row.uber_code, row.ultra_code):
            if not upgrade_code or upgrade_code not in code_to_row or upgrade_code in seen_codes:
                continue
            upgrade_row = code_to_row[upgrade_code]
            if not is_spawnable_base(upgrade_row):
                continue
            upgrade_norm = upgrade_row.norm_code
            if upgrade_norm and upgrade_norm != code and upgrade_norm in code_to_row:
                continue
            member_codes.append(upgrade_code)

        members: List[BaseItemAnalysis] = []
        for idx, m_code in enumerate(member_codes):
            seen_codes.add(m_code)
            tier_key = TIER_ORDER[idx] if idx < len(TIER_ORDER) else "unknown"
            members.append(
                analyze_base_item(
                    code_to_row[m_code],
                    tier_key,
                    tables,
                    item_types_by_code=item_types_by_code,
                    automagic_by_group=automagic_by_group,
                )
            )

        if not members:
            continue
        head = members[0]
        group_key = "armor" if any(m.defense_min is not None for m in members) else "weapons"
        class_codes = tuple(
            sorted(
                {
                    c
                    for m in members
                    for c in (m.class_restriction_code, m.staffmod_class_code)
                    if c
                }
            )
        )
        max_sockets = max(m.sockets for m in members)
        fastest_speed = min((m.speed for m in members), default=0)
        families.append(
            BaseFamilyAnalysis(
                id=f"{group_key}:{head.code}",
                head_code=head.code,
                name_key=head.name_key,
                fallback_name=head.fallback_name,
                group_key=group_key,
                class_codes=class_codes,
                max_sockets=max_sockets,
                fastest_speed=fastest_speed,
                members=tuple(members),
            )
        )

    families.sort(key=lambda fam: (fam.fallback_name.casefold(), fam.head_code))
    return tuple(families)


def _range_text(item: Optional[BaseItemAnalysis], min_attr: str, max_attr: str) -> Optional[str]:
    if item is None:
        return None
    min_v = getattr(item, min_attr)
    max_v = getattr(item, max_attr)
    if min_v is None or max_v is None or (int(min_v) == 0 and int(max_v) == 0):
        return None
    return f"{min_v}-{max_v}"


def compare_base_member(
    item: BaseItemAnalysis,
    old_item: Optional[BaseItemAnalysis],
) -> BaseMemberComparison:
    """Compare one current base item against an optional baseline base item."""
    stat_rows: List[BaseStatDiff] = []

    def _add_stat(stat_key: str, old_v: Optional[str], new_v: Optional[str]) -> None:
        if old_v is None and new_v is None:
            return
        if old_v == new_v:
            status = "same"
        elif old_v is None:
            status = "added"
        elif new_v is None:
            status = "removed"
        else:
            status = "changed"
        stat_rows.append(BaseStatDiff(key=stat_key, old=old_v, new=new_v, status=status))

    _add_stat("defense", _range_text(old_item, "defense_min", "defense_max"), _range_text(item, "defense_min", "defense_max"))

    damage_kind = item.damage_kind or (old_item.damage_kind if old_item else "")
    if not damage_kind:
        is_armor_like = (item.defense_min is not None) or (old_item is not None and old_item.defense_min is not None)
        chain_set = set(item.type_codes or (old_item.type_codes if old_item else ()))
        if is_armor_like:
            if chain_set & {"shld", "shie", "ashd"}:
                damage_kind = "smite"
            elif "boot" in chain_set:
                damage_kind = "kick"

    primary_damage_key = {
        "smite": "smite_damage",
        "kick": "kick_damage",
    }.get(damage_kind, "one_hand_damage")

    has_damage = False
    for stat_key, min_attr, max_attr in (
        (primary_damage_key, "damage_min", "damage_max"),
        ("two_hand_damage", "two_hand_damage_min", "two_hand_damage_max"),
        ("throw_damage", "throw_damage_min", "throw_damage_max"),
    ):
        old_damage = _range_text(old_item, min_attr, max_attr)
        new_damage = _range_text(item, min_attr, max_attr)
        if min_attr == "damage_min":
            if old_item is not None and old_item.two_handed_only:
                old_damage = None
            if item.two_handed_only:
                new_damage = None
        _add_stat(stat_key, old_damage, new_damage)
        has_damage = has_damage or (old_damage is not None) or (new_damage is not None)

    for stat_key, attr in (
        ("level", "level"),
        ("level_req", "level_req"),
        ("str_req", "str_req"),
        ("dex_req", "dex_req"),
        ("max_sockets", "sockets"),
    ):
        _add_stat(stat_key, str(getattr(old_item, attr)) if old_item is not None else None, str(getattr(item, attr)))

    old_block = old_item.block if old_item is not None else 0
    new_block = item.block
    if old_block or new_block:
        _add_stat("block", str(old_block) if old_item is not None else None, str(new_block))

    if has_damage and item.defense_min is None:
        _add_stat("speed", str(old_item.speed) if old_item is not None else None, str(item.speed))

    property_rows: List[BasePropertyDiff] = []

    def _add_prop_group(prop_key: str, old_groups: Sequence[RawModGroup], new_groups: Sequence[RawModGroup]) -> None:
        old_keys = [fx_key_for_mods(g) for g in old_groups]
        new_keys = [fx_key_for_mods(g) for g in new_groups]
        for idx in range(max(len(old_keys), len(new_keys))):
            o = old_keys[idx] if idx < len(old_keys) else None
            n = new_keys[idx] if idx < len(new_keys) else None
            status = "same" if o == n else "added" if (n and not o) else "removed" if (o and not n) else "changed"
            property_rows.append(
                BasePropertyDiff(
                    key=prop_key,
                    show_label=(idx == 0),
                    old_fx_key=o,
                    new_fx_key=n,
                    status=status,
                )
            )

    _add_prop_group("inherent", old_item.inherent_mods if old_item is not None else (), item.inherent_mods)
    _add_prop_group("auto_prefix", old_item.auto_prefix_collapsed_mods if old_item is not None else (), item.auto_prefix_collapsed_mods)
    _add_prop_group("superior_bonuses", old_item.quality_bonus_collapsed_mods if old_item is not None else (), item.quality_bonus_collapsed_mods)

    has_changes = any(r.status != "same" for r in (*stat_rows, *property_rows))
    state = "added" if old_item is None else "modified" if has_changes else "unchanged"
    return BaseMemberComparison(
        state=state,
        stat_rows=tuple(stat_rows),
        property_rows=tuple(property_rows),
    )


def compare_bases(
    current: BaseTablesRecord,
    baseline: Optional[BaseTablesRecord] = None,
) -> BasesReport:
    """Build a complete, locale-neutral Base Items comparison report."""
    current_families = analyze_base_families(current)
    baseline_families = analyze_base_families(baseline) if baseline is not None else ()
    baseline_by_code: Dict[str, BaseItemAnalysis] = {
        m.code: m for fam in baseline_families for m in fam.members
    }

    string_keys: set[str] = set()
    type_codes_seen: set[str] = set()
    filter_type_codes: set[str] = set()
    loot_specs: Dict[str, str] = {}
    fx_map: Dict[str, RawModGroup] = {}
    present_tiers: set[str] = set()
    present_speeds: set[int] = set()
    present_groups: set[str] = set()
    present_classes: set[str] = set()
    max_sockets = 0

    def _register_mods(groups: Sequence[RawModGroup]) -> Tuple[str, ...]:
        keys: List[str] = []
        for g in groups:
            key = fx_key_for_mods(g)
            fx_map.setdefault(key, g)
            keys.append(key)
        return tuple(keys)

    family_reports: List[BaseFamilyReport] = []
    all_member_comparisons: Dict[str, BaseMemberComparison] = {}
    block_factors_map = dict(current.block_factors)

    for fam in current_families:
        present_groups.add(fam.group_key)
        present_classes.update(fam.class_codes)
        max_sockets = max(max_sockets, fam.max_sockets)

        member_reports: List[BaseMemberReport] = []
        for item in fam.members:
            if item.name_key:
                string_keys.add(item.name_key)
            if item.type_code:
                type_codes_seen.add(item.type_code)
            for tc in item.visible_type_codes:
                type_codes_seen.add(tc)
                filter_type_codes.add(tc)
            if item.loot_category_key:
                loot_specs.setdefault(item.loot_category_key, item.loot_category_fallback)
            if item.tier_key:
                present_tiers.add(item.tier_key)
            if item.is_weapon:
                present_speeds.add(item.speed)

            inherent_keys = _register_mods(item.inherent_mods)
            auto_keys = _register_mods(item.auto_prefix_collapsed_mods)
            quality_keys = _register_mods(item.quality_bonus_collapsed_mods)

            old_item = baseline_by_code.get(item.code)
            if old_item is not None:
                _register_mods(old_item.inherent_mods)
                _register_mods(old_item.auto_prefix_collapsed_mods)
                _register_mods(old_item.quality_bonus_collapsed_mods)

            comp = compare_base_member(item, old_item)
            all_member_comparisons[item.code] = comp

            block_by_class: Dict[str, int] = {}
            if item.block > 0 and block_factors_map:
                if item.class_restriction_code and item.class_restriction_code in block_factors_map:
                    block_by_class[item.class_restriction_code] = calculate_shield_block(
                        item.block,
                        block_factors_map[item.class_restriction_code],
                    )
                else:
                    block_by_class = {
                        cls_code: calculate_shield_block(item.block, factor)
                        for cls_code, factor in current.block_factors
                    }

            member_reports.append(
                BaseMemberReport(
                    code=item.code,
                    name_key=item.name_key,
                    fallback_name=item.fallback_name,
                    icon_key=item.icon_key,
                    tier_key=item.tier_key,
                    type_code=item.type_code,
                    type_codes=item.type_codes,
                    visible_type_codes=item.visible_type_codes,
                    loot_category_key=item.loot_category_key,
                    class_restriction_code=item.class_restriction_code,
                    staffmod_class_code=item.staffmod_class_code,
                    level=item.level,
                    level_req=item.level_req,
                    defense_min=item.defense_min,
                    defense_max=item.defense_max,
                    damage_min=item.damage_min,
                    damage_max=item.damage_max,
                    two_hand_damage_min=item.two_hand_damage_min,
                    two_hand_damage_max=item.two_hand_damage_max,
                    throw_damage_min=item.throw_damage_min,
                    throw_damage_max=item.throw_damage_max,
                    damage_kind=item.damage_kind,
                    two_handed_only=item.two_handed_only,
                    str_req=item.str_req,
                    dex_req=item.dex_req,
                    block=item.block,
                    sockets=item.sockets,
                    max_sockets_by_ilvl=item.max_sockets_by_ilvl,
                    magic_level=item.magic_level,
                    speed=item.speed,
                    durability=item.durability,
                    is_weapon=item.is_weapon,
                    inherent_fx_keys=inherent_keys,
                    auto_prefix_fx_keys=auto_keys,
                    quality_bonus_fx_keys=quality_keys,
                    comparison=comp,
                    block_by_class=block_by_class,
                )
            )

        family_reports.append(
            BaseFamilyReport(
                id=fam.id,
                head_code=fam.head_code,
                name_key=fam.name_key,
                fallback_name=fam.fallback_name,
                group_key=fam.group_key,
                class_codes=fam.class_codes,
                max_sockets=fam.max_sockets,
                fastest_speed=fam.fastest_speed,
                members=tuple(member_reports),
            )
        )

    tier_order_idx = {key: idx for idx, key in enumerate(TIER_ORDER)}
    ordered_tiers = tuple(sorted(present_tiers, key=lambda k: (tier_order_idx.get(k, len(TIER_ORDER)), k)))

    return BasesReport(
        families=tuple(family_reports),
        groups=tuple(sorted(present_groups)),
        tier_keys=ordered_tiers,
        speeds=tuple(sorted(present_speeds)),
        class_codes=tuple(sorted(present_classes)),
        type_codes=tuple(sorted(filter_type_codes)),
        max_sockets=max_sockets,
        string_keys=tuple(sorted(string_keys)),
        loot_category_specs=tuple(sorted(loot_specs.items())),
        fx_specs=tuple(sorted(fx_map.items())),
        all_member_comparisons=all_member_comparisons,
    )

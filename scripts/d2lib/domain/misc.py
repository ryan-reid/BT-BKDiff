"""Pure Business layer for Miscellaneous items, Materials, Gems, and Runes.

Accepts :class:`~d2lib.data.misc.MiscTablesRecord` inputs and emits a
locale-neutral JSON-serializable report. Zero ``repo``, zero ``locale``, and
zero localized prose, HTML markup, or search blobs.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from d2lib.data.misc import (
    GemRecord,
    MiscItemTypeRecord,
    MiscPropSlotRaw,
    MiscRawRecord,
    MiscTablesRecord,
)
from d2lib.utils import slugify

_SENTINEL_UI_CATEGORIES = frozenset({"", "null", "dns", "quest", "misc"})
_GEM_RUNE_CATEGORIES = frozenset({"runes", "gems"})

CATEGORY_META: Dict[str, Dict[str, Any]] = {
    "runes": {
        "order": 10,
        "summary": "Rune progression and runeword components, including changed socket effects.",
    },
    "gems": {
        "order": 20,
        "summary": "Socketable gems, skulls, quartz, and ascended tiers with armor, helm, shield, and weapon effects.",
    },
    "crafting": {
        "order": 30,
        "summary": "Core crafting inputs such as tablets, stones, sigils, herbs, and special crafting materials.",
    },
    "terrt": {
        "order": 40,
        "summary": "Directional tokens and shards used by crafting and endgame recipe families.",
    },
    "absol": {
        "order": 50,
        "summary": "Token and essence materials used for respec and boss-derived progression recipes.",
    },
    "uberm": {
        "order": 60,
        "summary": "Pandemonium keys, organs, standards, and endgame quest materials.",
    },
    "keysr": {
        "order": 70,
        "summary": "Stackable keys and special access keys.",
    },
    "scrlt": {
        "order": 80,
        "summary": "Town portal, identify, and knowledge scroll items.",
    },
    "potis": {
        "order": 90,
        "summary": "Potions, elixirs, dyes, and consumables players may carry or convert.",
    },
    "charm": {
        "order": 100,
        "summary": "Charms surfaced in miscellaneous item data.",
    },
    "jewel": {
        "order": 102,
        "summary": "Jewels surfaced in miscellaneous item data.",
    },
    "amule": {
        "order": 104,
        "summary": "Amulets surfaced in miscellaneous item data.",
    },
    "rings": {
        "order": 106,
        "summary": "Rings surfaced in miscellaneous item data.",
    },
    "body": {
        "order": 110,
        "summary": "Body-part style drops used as recipe ingredients or progression materials.",
    },
    "ammo": {
        "order": 120,
        "summary": "Arrows, bolts, gold, torches, and other stackable utility items.",
    },
    "holiday_gifts": {
        "order": 125,
        "summary": "Seasonal Holiday Gift containers dropped in Hell / Insanity and opened via the Horadric Cube.",
    },
    "quest": {
        "order": 130,
        "summary": "Campaign and progression items present in miscellaneous item data.",
    },
    "other": {
        "order": 900,
        "summary": "Additional misc items that do not match a narrower category code.",
    },
}


@dataclass(frozen=True)
class MiscStatDiff:
    """Comparison row for one scalar field (``level``, ``level_req``, ``cost``)."""

    key: str
    old: str
    new: str
    status: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "key": self.key,
            "old": self.old,
            "new": self.new,
            "status": self.status,
        }


@dataclass(frozen=True)
class MiscSocketSlotDiff:
    """Comparison row for one gem/rune socket slot (``weapon``, ``helm``, ``shield``)."""

    slot: str
    current_fx_key: Optional[str]
    baseline_fx_key: Optional[str]
    status: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slot": self.slot,
            "current_fx_key": self.current_fx_key,
            "baseline_fx_key": self.baseline_fx_key,
            "status": self.status,
        }


@dataclass(frozen=True)
class MiscItemSummary:
    """Complete locale-neutral item summary within the Misc / Gems & Runes slice."""

    code: str
    name_key: str
    fallback_name: str
    desc_key: str
    icon_key: str
    type_code: str
    category_key: str
    level: int
    level_req: int
    stackable: bool
    max_stack: int
    cost: int
    status: str
    comparison_state: str
    stat_diffs: Tuple[MiscStatDiff, ...]
    socket_slots: Tuple[MiscSocketSlotDiff, ...]
    source_category: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "name_key": self.name_key,
            "fallback_name": self.fallback_name,
            "desc_key": self.desc_key,
            "icon_key": self.icon_key,
            "type_code": self.type_code,
            "category_key": self.category_key,
            "level": self.level,
            "level_req": self.level_req,
            "stackable": self.stackable,
            "max_stack": self.max_stack,
            "cost": self.cost,
            "status": self.status,
            "comparison_state": self.comparison_state,
            "stat_diffs": [s.to_dict() for s in self.stat_diffs],
            "socket_slots": [s.to_dict() for s in self.socket_slots],
            "source_category": self.source_category,
        }


@dataclass(frozen=True)
class MiscGroupSummary:
    """Grouped collection of misc items or gems/runes sharing one category."""

    category_key: str
    anchor: str
    order: int
    summary_fallback: str
    source_categories: Tuple[str, ...]
    members: Tuple[MiscItemSummary, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category_key": self.category_key,
            "anchor": self.anchor,
            "order": self.order,
            "summary_fallback": self.summary_fallback,
            "source_categories": list(self.source_categories),
            "members": [m.to_dict() for m in self.members],
        }


@dataclass(frozen=True)
class MiscComparisonReport:
    """Complete locale-neutral domain output for Materials and Gems & Runes."""

    schema_version: int
    summary: Dict[str, int]
    string_keys: Tuple[str, ...]
    category_specs: Tuple[Tuple[str, str, str], ...]
    fx_specs: Tuple[Tuple[str, Tuple[Tuple[str, str, str, str], ...]], ...]
    material_groups: Tuple[MiscGroupSummary, ...]
    gem_rune_groups: Tuple[MiscGroupSummary, ...]

    def materials_payload(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "summary": {
                "groups": len(self.material_groups),
                "items": sum(len(g.members) for g in self.material_groups),
            },
            "groups": [g.to_dict() for g in self.material_groups],
        }

    def gems_runes_payload(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "summary": {
                "groups": len(self.gem_rune_groups),
                "items": sum(len(g.members) for g in self.gem_rune_groups),
            },
            "groups": [g.to_dict() for g in self.gem_rune_groups],
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "summary": dict(self.summary),
            "string_keys": list(self.string_keys),
            "category_specs": [list(spec) for spec in self.category_specs],
            "fx_keys": [key for key, _ in self.fx_specs],
            "material_groups": [g.to_dict() for g in self.material_groups],
            "gem_rune_groups": [g.to_dict() for g in self.gem_rune_groups],
        }


def _is_quest_row(rec: MiscRawRecord) -> bool:
    return bool(rec.quest) and rec.quest != "0"


def _is_admitted_misc_item(rec: MiscRawRecord) -> bool:
    if rec.spawnable == "0" and not _is_quest_row(rec):
        if rec.ui_cat_override.lower() in ("null", "dns") or rec.type_code.lower() in ("hpot", "mpot"):
            return False
    return True


def _type_chain(type_code: str, item_types_by_code: Dict[str, MiscItemTypeRecord]) -> List[str]:
    result: List[str] = []

    def visit(code: str) -> None:
        clean = str(code or "").strip()
        if not clean or clean in result:
            return
        result.append(clean)
        rec = item_types_by_code.get(clean)
        if rec is not None:
            visit(rec.equiv1)
            visit(rec.equiv2)

    visit(type_code)
    return result


def _ui_category_code(type_code: str, item_types_by_code: Dict[str, MiscItemTypeRecord]) -> str:
    for code in _type_chain(type_code, item_types_by_code):
        rec = item_types_by_code.get(code)
        if rec is not None and rec.ui_category:
            return rec.ui_category
    return ""


def _resolve_category_spec(
    rec: MiscRawRecord,
    item_types_by_code: Dict[str, MiscItemTypeRecord],
    ui_fallback_labels: Dict[str, str],
) -> Tuple[str, str, str]:
    """Return ``(category_key, raw_label_key, fallback_label)``."""
    ui_raw = rec.ui_cat_override.strip()
    ui = ui_raw.lower()
    type_lower = rec.type_code.strip().lower()
    code_lower = rec.code.strip().lower()
    is_rune = rec.type_code == "rune"
    is_gem = rec.type_code.startswith("gem")
    is_quest = _is_quest_row(rec)

    if ui not in _SENTINEL_UI_CATEGORIES:
        fallback = ui_fallback_labels.get(ui_raw, ui_raw)
        return ui, ui_raw, fallback or ui_raw
    if is_rune:
        return "runes", "runes", "Runes"
    if is_gem:
        return "gems", "gems", "Gems"
    if rec.name_key.strip().lower() == "gft" or code_lower == "gft":
        return "holiday_gifts", "", "Holiday Gifts"
    if type_lower == "herb" or (type_lower == "spot" and rec.useable != "1"):
        return "crafting", "", "Crafting Materials"

    itemtype_ui = _ui_category_code(rec.type_code, item_types_by_code)
    if itemtype_ui and itemtype_ui.lower() not in _SENTINEL_UI_CATEGORIES:
        fallback = ui_fallback_labels.get(itemtype_ui, itemtype_ui)
        return itemtype_ui, itemtype_ui, fallback

    if type_lower in ("book", "scro"):
        return "scrlt", "scrlt", "Scrolls and Tomes"
    if type_lower == "key":
        return "keysr", "keysr", "Keys"
    if type_lower in ("hpot", "mpot", "wpot", "apot", "rpot", "elix"):
        return "potis", "potis", "Potions"
    if type_lower in ("amul", "ring", "jewl", "cjwl", "chms", "scha", "mcha", "lcha", "csch"):
        mapped = {
            "amul": "amule",
            "ring": "rings",
            "jewl": "jewel",
            "cjwl": "jewel",
        }.get(type_lower, "charm")
        return mapped, mapped, ui_fallback_labels.get(mapped, mapped)
    if type_lower == "body":
        return "body", "", "Monster Parts"
    if type_lower in ("bowq", "xboq", "gold", "torc"):
        return "ammo", "ammo", "Ammunition"
    if is_quest or type_lower == "ques" or code_lower in ("box", "tr1", "mss"):
        return "quest", "", "Quest Items"
    return "other", "", "Other Materials"


def _fx_key_for_slots(slots: Tuple[MiscPropSlotRaw, ...]) -> str:
    payload = "|".join(f"{s.code},{s.param},{s.min_val},{s.max_val}" for s in slots)
    return "fx:" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def _register_fx(
    slots: Tuple[MiscPropSlotRaw, ...],
    fx_registry: Dict[str, Tuple[Tuple[str, str, str, str], ...]],
) -> Optional[str]:
    if not slots:
        return None
    key = _fx_key_for_slots(slots)
    if key not in fx_registry:
        fx_registry[key] = tuple((s.code, s.param, s.min_val, s.max_val) for s in slots)
    return key


def _rows_differ(cur: MiscRawRecord, old: MiscRawRecord) -> bool:
    cur_norm = cur.normalized_row_dict()
    old_norm = old.normalized_row_dict()
    for col in set(cur_norm) | set(old_norm):
        if cur_norm.get(col, "") != old_norm.get(col, ""):
            return True
    return False


def compare_misc(
    current: MiscTablesRecord,
    baseline: Optional[MiscTablesRecord] = None,
) -> MiscComparisonReport:
    """Categorize misc items, compute gem/rune socket diffs, and compare vs baseline."""
    item_types_by_code: Dict[str, MiscItemTypeRecord] = {
        rec.code: rec for rec in current.item_types
    }
    ui_fallback_labels: Dict[str, str] = {}
    for rec in current.item_types:
        if rec.ui_category and rec.ui_category not in ui_fallback_labels:
            ui_fallback_labels[rec.ui_category] = rec.item_type_name or rec.ui_category

    cur_gems_by_code: Dict[str, GemRecord] = {g.code: g for g in current.gems}
    has_baseline = baseline is not None and (len(baseline.items) > 0 or len(baseline.gems) > 0)
    old_items_by_code: Dict[str, MiscRawRecord] = (
        {item.code: item for item in baseline.items} if baseline is not None else {}
    )
    old_gems_by_code: Dict[str, GemRecord] = (
        {g.code: g for g in baseline.gems} if baseline is not None else {}
    )

    fx_registry: Dict[str, Tuple[Tuple[str, str, str, str], ...]] = {}
    string_keys: set[str] = set()
    category_spec_map: Dict[str, Tuple[str, str, str]] = {}
    source_categories: Dict[str, set[str]] = {}
    grouped_members: Dict[str, List[MiscItemSummary]] = {}

    for rec in current.items:
        if not _is_admitted_misc_item(rec):
            continue
        cat_key, raw_label_key, cat_fallback = _resolve_category_spec(
            rec, item_types_by_code, ui_fallback_labels
        )
        category_spec_map[cat_key] = (cat_key, raw_label_key, cat_fallback)

        is_rune = rec.type_code == "rune"
        is_gem = rec.type_code.startswith("gem")
        is_quest = _is_quest_row(rec)
        source_category = (
            rec.ui_cat_override
            or ("rune" if is_rune else "gem" if is_gem else "quest" if is_quest else rec.type_code or "other")
        )
        source_categories.setdefault(cat_key, set()).add(source_category)

        old_rec = old_items_by_code.get(rec.code)
        if not has_baseline:
            row_status = "unchanged"
        elif old_rec is None:
            row_status = "added"
        elif _rows_differ(rec, old_rec):
            row_status = "modified"
        else:
            row_status = "unchanged"

        stat_diffs: List[MiscStatDiff] = []
        for stat_key, attr in (("level", "level"), ("level_req", "level_req"), ("cost", "cost")):
            old_val = str(getattr(old_rec, attr)) if old_rec is not None else ""
            new_val = str(getattr(rec, attr))
            diff_status = (
                "added"
                if new_val and not old_val
                else "same"
                if old_val == new_val
                else "changed"
            )
            stat_diffs.append(
                MiscStatDiff(key=stat_key, old=old_val, new=new_val, status=diff_status)
            )

        cur_gem = cur_gems_by_code.get(rec.code)
        old_gem = old_gems_by_code.get(rec.code) if old_rec is not None else None
        socket_slots: List[MiscSocketSlotDiff] = []
        for slot_key, attr in (
            ("weapon", "weapon_mods"),
            ("helm", "helm_mods"),
            ("shield", "shield_mods"),
        ):
            cur_mods = getattr(cur_gem, attr, ()) if cur_gem is not None else ()
            old_mods = getattr(old_gem, attr, ()) if old_gem is not None else ()
            cur_fx = _register_fx(cur_mods, fx_registry)
            old_fx = _register_fx(old_mods, fx_registry)
            slot_status = (
                "added"
                if cur_fx and not old_fx
                else "same"
                if cur_fx == old_fx
                else "changed"
            )
            socket_slots.append(
                MiscSocketSlotDiff(
                    slot=slot_key,
                    current_fx_key=cur_fx,
                    baseline_fx_key=old_fx,
                    status=slot_status,
                )
            )

        has_changes = any(
            d.status != "same" for d in (*stat_diffs, *socket_slots)
        )
        comparison_state = (
            "added"
            if old_rec is None
            else "modified"
            if has_changes
            else "unchanged"
        )

        if rec.name_key:
            string_keys.add(rec.name_key)
        if rec.desc_key:
            string_keys.add(rec.desc_key)

        item_summary = MiscItemSummary(
            code=rec.code,
            name_key=rec.name_key,
            fallback_name=rec.raw_name or rec.name_key or rec.code,
            desc_key=rec.desc_key,
            icon_key=rec.icon_key,
            type_code=rec.type_code,
            category_key=cat_key,
            level=rec.level,
            level_req=rec.level_req,
            stackable=rec.stackable,
            max_stack=rec.max_stack,
            cost=rec.cost,
            status=row_status,
            comparison_state=comparison_state,
            stat_diffs=tuple(stat_diffs),
            socket_slots=tuple(socket_slots),
            source_category=source_category,
        )
        grouped_members.setdefault(cat_key, []).append(item_summary)

    ordered_groups: List[MiscGroupSummary] = []
    for cat_key, members in sorted(
        grouped_members.items(),
        key=lambda entry: (
            CATEGORY_META.get(entry[0], {"order": 150})["order"],
            entry[0].casefold(),
        ),
    ):
        def _member_sort_key(member: MiscItemSummary) -> Tuple[Any, ...]:
            if cat_key == "runes":
                code_l = member.code.strip().lower()
                if code_l.startswith("r") and code_l[1:].isdigit():
                    return (0, int(code_l[1:]), member.level, member.fallback_name.casefold(), member.name_key.casefold(), member.code)
                return (1, 0, member.level, member.fallback_name.casefold(), member.name_key.casefold(), member.code)
            if cat_key == "holiday_gifts":
                code_l = member.code.strip().lower()
                if code_l == "gft":
                    return (0, 0, member.fallback_name.casefold(), member.code)
                if code_l == "y00":
                    return (1, 100, member.fallback_name.casefold(), member.code)
                if code_l.startswith("y") and code_l[1:].isdigit():
                    return (1, int(code_l[1:]), member.fallback_name.casefold(), member.code)
                if code_l.startswith("z") and code_l[1:].isdigit():
                    return (2, int(code_l[1:]), member.fallback_name.casefold(), member.code)
                return (3, 0, member.fallback_name.casefold(), member.code)
            return (member.level, member.fallback_name.casefold(), member.name_key.casefold(), member.code)

        sorted_members = tuple(sorted(members, key=_member_sort_key))
        meta = CATEGORY_META.get(cat_key, {})
        ordered_groups.append(
            MiscGroupSummary(
                category_key=cat_key,
                anchor=slugify(cat_key),
                order=int(meta.get("order", 150)),
                summary_fallback=str(meta.get("summary") or CATEGORY_META["other"]["summary"]),
                source_categories=tuple(sorted(source_categories.get(cat_key, ()))),
                members=sorted_members,
            )
        )

    material_groups = tuple(g for g in ordered_groups if g.category_key not in _GEM_RUNE_CATEGORIES)
    gem_rune_groups = tuple(g for g in ordered_groups if g.category_key in _GEM_RUNE_CATEGORIES)
    category_specs = tuple(category_spec_map[k] for k in sorted(category_spec_map))
    fx_specs = tuple(sorted(fx_registry.items(), key=lambda pair: pair[0]))

    return MiscComparisonReport(
        schema_version=1,
        summary={
            "material_groups": len(material_groups),
            "material_items": sum(len(g.members) for g in material_groups),
            "gem_rune_groups": len(gem_rune_groups),
            "gem_rune_items": sum(len(g.members) for g in gem_rune_groups),
            "total_items": sum(len(g.members) for g in ordered_groups),
        },
        string_keys=tuple(sorted(string_keys)),
        category_specs=category_specs,
        fx_specs=fx_specs,
        material_groups=material_groups,
        gem_rune_groups=gem_rune_groups,
    )

"""Pure, locale-neutral Business domain rules and comparisons for Items (Uniques, Sets, Runewords).

Strict Business boundary: consumes immutable Backend DTOs (``ItemsTablesRecord``),
applies Diablo II inclusion rules, Rainbow Facet & multi-instance identity
disambiguation, poison property collapsing, ``add func`` partial-set rules,
runeword multi-slot socket effects, and baseline diffing.
Contains zero ``D2Repository`` calls, zero locale parameters, zero pre-baked
``search_text``, and zero HTML/UI strings.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha1
import json
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from d2lib.data.items import (
    BaseLookupRecord,
    GemSocketModsRecord,
    ItemPartialBonusRaw,
    ItemPropSlotRaw,
    ItemRuneEffectRaw,
    ItemsTablesRecord,
    ItemTypeMetaRecord,
    RunewordRawRecord,
    SetDefinitionRawRecord,
    SetItemRawRecord,
    UniqueItemRawRecord,
)
from d2lib.game_math import (
    calculate_dynamic_ctc_skill_level_range,
    calculate_rolled_armor_defense,
    calculate_rolled_requirement,
    calculate_rolled_weapon_damage,
    calculate_shield_block,
)
from d2lib.domain.properties import MISSING_PROPERTY_GROUP_FALLBACKS, collapse_raw_properties
from d2lib.utils import slugify

SCHEMA_VERSION = 1

_FACET_ELEMENT_RE = re.compile(r"^(?:dmg|pierce|extra)-(ltng|cold|fire|pois|mag)$")
_BOOLEAN_RUNE_MOD_CODES = frozenset({
    "ignore-ac", "indestruct", "knock", "nofreeze", "noheal", "half-freeze", "ethereal", "rip",
})

_WEAPON_GROUP_TYPES = frozenset({
    "weap", "mele", "miss", "swor", "axe", "mace", "club", "hamm",
    "scep", "wand", "staf", "bow", "xbow", "spea", "pole", "knif",
    "jave", "tkni", "taxe", "h2h", "h2h2", "orb", "abow", "aspe", "ajav",
    "amaz", "assn", "sorc",
})
_SHIELD_GROUP_TYPES = frozenset({"shld", "shie", "ashd", "head", "grim", "pala", "necr"})
_HELM_GROUP_TYPES = frozenset({"tors", "helm", "circ", "pelt", "phlm", "armo", "barb", "drui"})


def _parse_int_safe(value: Any, default: int = 0) -> int:
    try:
        text = str(value or "").strip()
        return int(text) if text else default
    except (ValueError, TypeError):
        return default


def fx_key_for_prop(prop: ItemPropSlotRaw) -> str:
    """Return a deterministic locale-neutral ``fx:`` key for a single property slot."""
    payload = json.dumps(
        [prop.code, prop.param, prop.min_val, prop.max_val, prop.pre_resolved_text],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return f"fx:{sha1(payload).hexdigest()[:12]}"


def collapse_raw_props_pure(
    raw_props: Sequence[ItemPropSlotRaw],
    *,
    preserve_slots: bool = False,
) -> Tuple[ItemPropSlotRaw, ...]:
    """Collapse split poison, equal attributes, and fixed elemental tuples via ``collapse_raw_properties``."""
    entries = list(raw_props)
    if any(p.pre_resolved_text for p in entries):
        return tuple(entries)
    collapsed = collapse_raw_properties(
        [(p.code, p.param, p.min_val, p.max_val) for p in entries],
        preserve_slots=preserve_slots,
    )
    return tuple(
        ItemPropSlotRaw(code=code, param=param, min_val=mn, max_val=mx)
        for code, param, mn, mx in collapsed
    )


def _slot_int_bounds(slot: ItemPropSlotRaw) -> Tuple[int, int]:
    lo_s = slot.min_val.strip() or slot.max_val.strip()
    hi_s = slot.max_val.strip() or slot.min_val.strip()
    lo = _parse_int_safe(lo_s, 0)
    hi = _parse_int_safe(hi_s, 0)
    return (lo, hi) if lo <= hi else (hi, lo)


def _item_class_restriction_code(
    base: Optional[BaseLookupRecord],
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
) -> str:
    if base is None:
        return ""
    for code in type_chain(item_types_by_code, base.type_code, base.type2_code):
        rec = item_types_by_code.get(code)
        if rec and rec.class_code:
            return rec.class_code.casefold()
    return ""


def _compute_rolled_item_stats(
    base: Optional[BaseLookupRecord],
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
    props: Sequence[ItemPropSlotRaw],
    block_factors: Mapping[str, int],
) -> Dict[str, Any]:
    """Compute rolled defense, damage, requirements, and per-class block from base + intrinsic properties."""
    if base is None:
        return {}

    ethereal = False
    ac_pct_lo = ac_pct_hi = 0
    ac_flat_lo = ac_flat_hi = 0
    dmg_pct_lo = dmg_pct_hi = 0
    flat_min_lo = flat_min_hi = 0
    flat_max_lo = flat_max_hi = 0
    ease_lo = ease_hi = 0
    block_lo = block_hi = 0

    for slot in props:
        code_l = slot.code.strip().lower()
        lo, hi = _slot_int_bounds(slot)
        if code_l == "ethereal":
            ethereal = True
        elif code_l == "ac%":
            ac_pct_lo += lo
            ac_pct_hi += hi
        elif code_l == "ac":
            ac_flat_lo += lo
            ac_flat_hi += hi
        elif code_l == "dmg%":
            dmg_pct_lo += lo
            dmg_pct_hi += hi
        elif code_l == "dmg-min":
            flat_min_lo += lo
            flat_min_hi += hi
        elif code_l == "dmg-max":
            flat_max_lo += lo
            flat_max_hi += hi
        elif code_l == "dmg-norm":
            raw_min = _parse_int_safe(slot.min_val.strip(), 0)
            raw_max = _parse_int_safe(slot.max_val.strip(), 0)
            flat_min_lo += raw_min
            flat_min_hi += raw_min
            flat_max_lo += raw_max
            flat_max_hi += raw_max
        elif code_l == "ease":
            ease_lo += lo
            ease_hi += hi
        elif code_l == "block":
            block_lo += lo
            block_hi += hi

    out: Dict[str, Any] = {}
    if ethereal:
        out["ethereal"] = True

    rolled_def = calculate_rolled_armor_defense(
        base.defense_min,
        base.defense_max,
        ed_min=ac_pct_lo,
        ed_max=ac_pct_hi,
        plus_ac_min=ac_flat_lo,
        plus_ac_max=ac_flat_hi,
        ethereal=ethereal,
    )
    if rolled_def is not None:
        out["defense"] = [rolled_def[0], rolled_def[1]]

    if base.source_table == "weapons":
        two_handed_only = base.is_2handed and not base.is_1or2handed
        if not two_handed_only and (base.min_dam > 0 or base.max_dam > 0):
            dmg_1h = calculate_rolled_weapon_damage(
                base.min_dam,
                base.max_dam,
                ed_min=dmg_pct_lo,
                ed_max=dmg_pct_hi,
                flat_min_lo=flat_min_lo,
                flat_min_hi=flat_min_hi,
                flat_max_lo=flat_max_lo,
                flat_max_hi=flat_max_hi,
                ethereal=ethereal,
            )
            if dmg_1h is not None:
                out["one_hand_damage"] = {
                    "min": [dmg_1h[0][0], dmg_1h[0][1]],
                    "max": [dmg_1h[1][0], dmg_1h[1][1]],
                }

        if base.two_hand_min_dam > 0 or base.two_hand_max_dam > 0:
            dmg_2h = calculate_rolled_weapon_damage(
                base.two_hand_min_dam,
                base.two_hand_max_dam,
                ed_min=dmg_pct_lo,
                ed_max=dmg_pct_hi,
                flat_min_lo=flat_min_lo,
                flat_min_hi=flat_min_hi,
                flat_max_lo=flat_max_lo,
                flat_max_hi=flat_max_hi,
                ethereal=ethereal,
            )
            if dmg_2h is not None:
                out["two_hand_damage"] = {
                    "min": [dmg_2h[0][0], dmg_2h[0][1]],
                    "max": [dmg_2h[1][0], dmg_2h[1][1]],
                }

    if base.req_str > 0:
        req_str = calculate_rolled_requirement(
            base.req_str,
            ease_min=ease_lo,
            ease_max=ease_hi,
            ethereal=ethereal,
        )
        out["str_req"] = [req_str[0], req_str[1]]

    if base.req_dex > 0:
        req_dex = calculate_rolled_requirement(
            base.req_dex,
            ease_min=ease_lo,
            ease_max=ease_hi,
            ethereal=ethereal,
        )
        out["dex_req"] = [req_dex[0], req_dex[1]]

    if base.block > 0 and block_factors:
        class_code = _item_class_restriction_code(base, item_types_by_code)
        target_classes = (
            [(class_code, block_factors[class_code])]
            if (class_code and class_code in block_factors)
            else list(block_factors.items())
        )
        out["block_by_class"] = {
            cls_code: [
                calculate_shield_block(base.block, factor, bonus_block=block_lo),
                calculate_shield_block(base.block, factor, bonus_block=block_hi),
            ]
            for cls_code, factor in target_classes
        }

    return out


def _aggregate_rune_slots(slot_lists: Sequence[Tuple[ItemPropSlotRaw, ...]]) -> Tuple[ItemPropSlotRaw, ...]:
    """Sum numeric additive rune modifiers and deduplicate boolean flags within one socket group."""
    order: List[Tuple[str, str]] = []
    grouped: Dict[Tuple[str, str], List[ItemPropSlotRaw]] = {}
    for props in slot_lists:
        for slot in props:
            code_l = slot.code.strip().lower()
            param_l = (slot.parameter_key or slot.param).strip().lower()
            key = (code_l, param_l)
            if key not in grouped:
                order.append(key)
                grouped[key] = []
            grouped[key].append(slot)

    result: List[ItemPropSlotRaw] = []
    for key in order:
        slots = grouped[key]
        if len(slots) == 1:
            result.append(slots[0])
            continue
        code_l, _ = key
        if code_l in _BOOLEAN_RUNE_MOD_CODES:
            result.append(slots[0])
            continue
        if any(s.pre_resolved_text for s in slots):
            result.extend(slots)
            continue
        # Sum integer min/max bounds safely
        try:
            lo_sum = 0
            hi_sum = 0
            for s in slots:
                mn_s = s.min_val.strip() or s.max_val.strip()
                mx_s = s.max_val.strip() or s.min_val.strip()
                if not mn_s:
                    raise ValueError("missing numeric value")
                lo_sum += int(mn_s)
                hi_sum += int(mx_s)
            template = slots[0]
            result.append(
                replace(
                    template,
                    min_val=str(lo_sum),
                    max_val=str(hi_sum),
                )
            )
        except ValueError:
            result.extend(slots)
    return tuple(result)


_CTC_PROP_CODES = frozenset({
    "hit-skill", "gethit-skill", "att-skill",
    "kill-skill", "death-skill", "levelup-skill",
})


def _valid_prop_slots(
    raw_props: Sequence[ItemPropSlotRaw],
    missing_pg_codes: Iterable[str] = (),
) -> Tuple[ItemPropSlotRaw, ...]:
    missing_set = frozenset(missing_pg_codes)
    collapsed = collapse_raw_props_pure(raw_props)
    result: List[ItemPropSlotRaw] = []
    for p in collapsed:
        c = p.code.strip()
        if not c or c.lower() == "xxx" or c == "0" or c.startswith("*"):
            continue
        if missing_set and c.lower() in missing_set:
            continue
        result.append(p)
    return tuple(result)


def _base_max_sockets(
    base: Optional[BaseLookupRecord],
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
) -> int:
    if base is None:
        return 0
    cap = base.gem_sockets
    if base.inv_width > 0 and base.inv_height > 0:
        cap = min(cap, base.inv_width * base.inv_height)
    t_rec = item_types_by_code.get(base.type_code)
    if t_rec is not None:
        # The item type caps sockets even when every MaxSocketsN is 0 (D2MOO ITEMS_GetMaxSockets).
        cap = min(cap, max(t_rec.max_sockets_1, t_rec.max_sockets_2, t_rec.max_sockets_3))
    return max(0, cap)


def _normalize_item_props(
    props: Tuple[ItemPropSlotRaw, ...],
    *,
    base_max_sockets: int,
    drop_level: int,
    skill_reqlevels: Mapping[str, int],
) -> Tuple[ItemPropSlotRaw, ...]:
    normalized: List[ItemPropSlotRaw] = []
    for slot in props:
        if not slot.pre_resolved_text:
            code_l = slot.code.strip().lower()
            if code_l == "sock" and base_max_sockets > 0:
                par_clean = slot.param.strip()
                min_clean = slot.min_val.strip()
                max_clean = slot.max_val.strip()
                if par_clean and not min_clean and not max_clean:
                    try:
                        slot = replace(slot, param=str(min(int(par_clean), base_max_sockets)))
                    except ValueError:
                        pass
                elif min_clean or max_clean:
                    try:
                        lo = min(int(min_clean or max_clean), base_max_sockets)
                        hi = min(int(max_clean or min_clean), base_max_sockets)
                        if lo > hi:
                            lo, hi = hi, lo
                        slot = replace(slot, min_val=str(lo), max_val=str(hi))
                    except ValueError:
                        pass
            elif code_l in _CTC_PROP_CODES and slot.max_val.strip() == "0" and drop_level > 0:
                skill_req = skill_reqlevels.get(slot.param.strip().lower(), 0)
                lo, hi = calculate_dynamic_ctc_skill_level_range(drop_level, skill_req)
                lvl_text = str(lo) if lo == hi else f"{lo}-{hi}"
                slot = replace(slot, max_val=lvl_text)
        normalized.append(slot)
    return tuple(normalized)


def type_chain(
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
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


def _ui_category_code(base: Optional[BaseLookupRecord], item_types_by_code: Mapping[str, ItemTypeMetaRecord]) -> str:
    if base is None:
        return ""
    for code in type_chain(item_types_by_code, base.type_code, base.type2_code):
        rec = item_types_by_code.get(code)
        if rec and rec.ui_category:
            return rec.ui_category
    return ""


def _group_code_for_type(
    type_code: str,
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
    *,
    type2_code: str = "",
) -> str:
    chain = set(type_chain(item_types_by_code, type_code, type2_code))
    rec = item_types_by_code.get(type_code)
    store_page = rec.store_page.lower() if rec else ""
    if "weap" in chain or store_page == "weap":
        return "weapons"
    if "armo" in chain or store_page == "armo":
        return "armor"
    if rec and (rec.magic == "1" or rec.rare == "1"):
        return "accessories"
    return "other"


def _group_code_for_ui_code(
    ui_code: str,
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
) -> str:
    clean = str(ui_code or "").strip()
    if clean:
        for rec in item_types_by_code.values():
            if rec.ui_category == clean:
                g = _group_code_for_type(rec.code, item_types_by_code)
                if g != "other":
                    return g
    return "other"


def _runeword_itype_codes(
    runewords: Sequence[RunewordRawRecord],
) -> Set[str]:
    return {code for rw in runewords if rw.complete for code in rw.itypes if code}


def runeword_socket_group(
    type_code: str,
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
) -> str:
    """Resolve socket group (``weapon`` / ``helm`` / ``shield``) for a runeword itype."""
    chain = type_chain(item_types_by_code, type_code)
    cats: Set[str] = set()
    for code in chain:
        rec = item_types_by_code.get(code)
        if rec:
            if rec.runeword_cat1:
                cats.add(rec.runeword_cat1)
            if rec.runeword_cat2:
                cats.add(rec.runeword_cat2)
    if cats & {"r_mel", "r_mis"}:
        return "weapon"
    if "r_off" in cats:
        return "shield"
    if cats & {"r_arm", "r_hel"}:
        return "helm"
    chain_set = set(chain)
    if chain_set & _WEAPON_GROUP_TYPES:
        return "weapon"
    if chain_set & _SHIELD_GROUP_TYPES:
        return "shield"
    if chain_set & _HELM_GROUP_TYPES:
        return "helm"
    return ""


def _matching_bases_for_runeword(
    rw: RunewordRawRecord,
    tables: ItemsTablesRecord,
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
) -> List[BaseLookupRecord]:
    if not rw.itypes:
        return []
    included = set(rw.itypes)
    excluded = set(rw.etypes)
    sockets = len(rw.rune_codes)
    matched: List[BaseLookupRecord] = []
    for base in tables.bases:
        chain_set = set(type_chain(item_types_by_code, base.type_code, base.type2_code))
        capacity = _base_max_sockets(base, item_types_by_code)
        if (chain_set & included) and not (chain_set & excluded) and capacity >= sockets:
            matched.append(base)
    return matched


def _runeword_term_codes(
    rw: RunewordRawRecord,
    matching_bases: Sequence[BaseLookupRecord],
    rw_itype_codes: Set[str],
    item_types_by_code: Mapping[str, ItemTypeMetaRecord],
) -> Tuple[str, ...]:
    terms: Set[str] = {c.lower() for c in rw.itypes if c}
    for base in matching_bases:
        for code in type_chain(item_types_by_code, base.type_code, base.type2_code):
            if code in rw_itype_codes and code:
                terms.add(code.lower())
        if base.type_code:
            terms.add(base.type_code.lower())
    return tuple(sorted(terms))


def _should_include_unique(u: UniqueItemRawRecord) -> bool:
    if u.has_spawnable_col and u.spawnable == "0":
        return False
    raw_id = (u.index or "").strip().lower()
    if raw_id in {"charm blank", "blank charm", "expansion"}:
        return False
    if u.has_raw_code_col:
        code_l = (u.base_code or "").strip().lower()
        if not code_l or code_l == "expansion":
            return False
        if not u.raw_props and u.lvl <= 0:
            return False
    elif u.raw_props:
        return True
    elif not u.index:
        title_l = (u.fallback_name or "").strip().lower()
        base_l = (u.fallback_base_name or "").strip().lower()
        type_l = (u.fallback_item_type or "").strip().lower()
        if title_l == "blank charm" or (base_l == "expansion" and type_l in {"expansion", "miscellaneous"}):
            return False
    return True


def _should_include_set_item(s: SetItemRawRecord) -> bool:
    if s.raw_props:
        return True
    raw_id = (s.index or "").strip().lower()
    if raw_id in {"charm blank", "blank charm", "expansion"}:
        return False
    if s.has_raw_item_col:
        code_l = (s.base_code or "").strip().lower()
        if not code_l or code_l == "expansion":
            return False
    elif not s.index:
        title_l = (s.fallback_name or "").strip().lower()
        base_l = (s.fallback_base_name or "").strip().lower()
        type_l = (s.fallback_item_type or "").strip().lower()
        if title_l == "blank charm" or (base_l == "expansion" and type_l in {"expansion", "miscellaneous"}):
            return False
    return True


def _should_include_runeword(rw: RunewordRawRecord) -> bool:
    has_props = bool(rw.raw_props)
    has_runes = bool(rw.rune_codes) or bool(rw.fallback_runes)
    if has_props or has_runes:
        return True
    if rw.has_raw_itypes_col or rw.name_key:
        if not rw.itypes or all(t.lower() == "expansion" for t in rw.itypes):
            return False
    else:
        if not rw.fallback_base_items or all(b.lower() == "expansion" for b in rw.fallback_base_items):
            return False
    return True


def duplicate_discriminator(code: str, prop_codes: Sequence[str]) -> str:
    """Extract disambiguation suffix for duplicate item names (e.g. Rainbow Facets)."""
    clean_code = (code or "").strip().lower()
    element = ""
    trigger = ""
    for prop_code in prop_codes:
        m = _FACET_ELEMENT_RE.match(prop_code)
        if m and not element:
            element = m.group(1)
        elif prop_code == "death-skill" and not trigger:
            trigger = "die"
        elif prop_code == "levelup-skill" and not trigger:
            trigger = "levelup"
    if element and trigger:
        return f"{clean_code}:{element}-{trigger}" if clean_code else f"{element}-{trigger}"
    if clean_code:
        return clean_code
    return "+".join(sorted(prop_codes))


def _base_identity(family: str, *, key: str, star_name: str, fallback_name: str, fallback_base: str, fallback_type: str, lvl_req: str) -> str:
    if family == "runeword" and star_name:
        return f"runeword|{slugify(star_name)}"
    if key:
        return f"{family}|{slugify(key)}"
    return f"{family}|{slugify(fallback_name)}|{slugify(fallback_base)}|{slugify(fallback_type)}|{slugify(lvl_req)}"


def _assign_identities(
    records: Sequence[Any],
    peer_records: Sequence[Any],
    family: str,
    extractor,
) -> Tuple[List[str], List[str]]:
    new_bases = [extractor(r)["base_id"] for r in records]
    peer_bases = [extractor(r)["base_id"] for r in peer_records]
    dup_ids = {k for k, v in Counter(new_bases).items() if v > 1} | {
        k for k, v in Counter(peer_bases).items() if v > 1
    }

    def _finish(items: Sequence[Any]) -> List[str]:
        seen: set[str] = set()
        out: List[str] = []
        for item in items:
            meta = extractor(item)
            bid = meta["base_id"]
            if bid not in dup_ids:
                final_id = bid
            else:
                disc = duplicate_discriminator(meta["disc_code"], meta["prop_codes"])
                root = f"{bid}|{disc}" if disc else bid
                final_id = root
                suffix = 2
                while final_id in seen:
                    final_id = f"{root}#{suffix}"
                    suffix += 1
            seen.add(final_id)
            out.append(final_id)
        return out

    return _finish(records), _finish(peer_records)


def _nearest_breakpoint_value(target: int, distinct: List[int]) -> int:
    multiples = [value for value in distinct if value % 5 == 0]
    snap = min(multiples, key=lambda value: (abs(value - target), value), default=None)
    if snap is not None and abs(snap - target) <= 5:
        return snap
    return min(distinct, key=lambda value: (abs(value - target), value))


def derive_drop_level_breakpoints(drop_levels: Iterable[int], *, max_dense_options: int = 8) -> Tuple[int, ...]:
    """Derive dynamic drop-level filter breakpoints from analyzed unique and set items."""
    values = sorted(int(value) for value in drop_levels if int(value) > 0)
    distinct = sorted(set(values))
    if not distinct or len(distinct) <= max_dense_options:
        return tuple(distinct)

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
    return tuple(sorted(set(anchors + tail)))


def _prop_signature(slot: ItemPropSlotRaw) -> Tuple[Any, ...]:
    code = (slot.canonical_code or slot.code or "").strip().lower()
    param = (slot.parameter_key or slot.param or "").strip().lower()
    if slot.raw_prop_present:
        if code.startswith("randclassskill") and not (slot.parameter_key or "").strip():
            return ("struct", code, "", "", "", "", slot.numeric_values)
        return ("struct", code, param, slot.min_val.strip(), slot.max_val.strip(), "", ())
    return ("text", code, param, "", "", slot.pre_resolved_text.strip(), ())


def _prop_status(old_slot: Optional[ItemPropSlotRaw], new_slot: Optional[ItemPropSlotRaw]) -> str:
    if old_slot is not None and new_slot is not None:
        return "changed" if _prop_signature(old_slot) != _prop_signature(new_slot) else "same"
    if new_slot is not None:
        return "added"
    if old_slot is not None:
        return "removed"
    return "same"


def _prop_occurrence_map(
    slots: Sequence[ItemPropSlotRaw],
    *,
    scope_prefix: str = "",
) -> Dict[Tuple[str, str, int], ItemPropSlotRaw]:
    counts: Dict[Tuple[str, str], int] = {}
    out: Dict[Tuple[str, str, int], ItemPropSlotRaw] = {}
    for slot in slots:
        code = slot.code.strip() or "unknown"
        if slot.parameter_key:
            param = slot.parameter_key.strip().lower()
        else:
            param = slot.param.strip()
        scoped_code = f"{scope_prefix}{code}" if scope_prefix else code
        base_key = (scoped_code, param)
        counts[base_key] = counts.get(base_key, 0) + 1
        out[(scoped_code, param, counts[base_key])] = slot
    return out


@dataclass(frozen=True)
class ItemsHistoryTarget:
    """Locale-neutral lookup metadata so Presentation can attach git revision history."""

    identity: str
    family: str
    lookup_key: str
    lookup_code: str
    prop_codes: Tuple[str, ...]
    has_prop_cols: bool
    fallback_title: str


@dataclass(frozen=True)
class ItemsReport:
    """Complete locale-neutral Business report for Items, Sets, and Runewords."""

    items_by_family: Dict[str, Tuple[Dict[str, Any], ...]]
    sets: Tuple[Dict[str, Any], ...]
    runewords: Tuple[Dict[str, Any], ...]
    drop_level_breakpoints: Tuple[int, ...]
    item_groups: Tuple[Tuple[str, Tuple[str, ...]], ...]
    runeword_rune_codes: Tuple[str, ...]
    runeword_base_codes: Tuple[str, ...]
    string_keys: Tuple[str, ...]
    rune_codes: Tuple[str, ...]
    type_codes: Tuple[str, ...]
    loot_category_specs: Tuple[Tuple[str, str], ...]
    fx_specs: Tuple[Tuple[str, ItemPropSlotRaw], ...]
    current_fx_keys: frozenset[str]
    history_targets: Tuple[ItemsHistoryTarget, ...]
    string_fallbacks: Tuple[Tuple[str, str], ...] = ()

    def items_payload(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "summary": {
                "unique": len(self.items_by_family.get("unique", ())),
                "set": len(self.items_by_family.get("set", ())),
                "runeword": len(self.items_by_family.get("runeword", ())),
                "total": sum(len(v) for v in self.items_by_family.values()),
            },
            "filters": {
                "drop_level_breakpoints": list(self.drop_level_breakpoints),
                "groups": [
                    {"code": g_code, "type_codes": list(t_codes)}
                    for g_code, t_codes in self.item_groups
                ],
            },
            "families": {
                fam: list(entries)
                for fam, entries in self.items_by_family.items()
            },
        }

    def sets_payload(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "summary": {
                "set_count": len(self.sets),
                "member_count": sum(s.get("member_count", 0) for s in self.sets),
            },
            "sets": list(self.sets),
        }

    def runewords_payload(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "summary": {
                "runeword_count": len(self.runewords),
                "modified_count": sum(1 for r in self.runewords if r.get("status") == "modified"),
                "added_count": sum(1 for r in self.runewords if r.get("status") == "added"),
            },
            "filters": {
                "rune_codes": list(self.runeword_rune_codes),
                "base_codes": list(self.runeword_base_codes),
            },
            "runewords": list(self.runewords),
        }


def compare_items(
    current: ItemsTablesRecord,
    baseline: Optional[ItemsTablesRecord] = None,
    *,
    base_stats_by_code: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
) -> ItemsReport:
    """Compute a complete, locale-neutral report for Uniques, Sets, and Runewords."""
    base_tables = baseline if baseline is not None else ItemsTablesRecord()
    cur_types = {t.code: t for t in current.item_types}
    base_types = {t.code: t for t in base_tables.item_types}
    cur_bases = {b.code: b for b in current.bases}
    base_bases = {b.code: b for b in base_tables.bases}
    cur_gems = {g.code: g for g in current.gems}
    base_gems = {g.code: g for g in base_tables.gems}
    cur_skill_reqs = dict(current.skill_reqlevels)
    base_skill_reqs = dict(base_tables.skill_reqlevels)
    cur_block_factors = dict(current.block_factors)
    base_block_factors = dict(base_tables.block_factors)
    cur_missing_pg = (
        frozenset(MISSING_PROPERTY_GROUP_FALLBACKS) - frozenset(current.property_group_codes)
        if current.property_group_codes
        else frozenset()
    )
    base_missing_pg = (
        frozenset(MISSING_PROPERTY_GROUP_FALLBACKS) - frozenset(base_tables.property_group_codes)
        if base_tables.property_group_codes
        else frozenset()
    )

    cur_sets_by_id: Dict[str, SetDefinitionRawRecord] = {}
    for s in current.sets:
        if s.index and s.index not in cur_sets_by_id:
            cur_sets_by_id[s.index] = s
        if s.name_key and s.name_key not in cur_sets_by_id:
            cur_sets_by_id[s.name_key] = s

    base_sets_by_id: Dict[str, SetDefinitionRawRecord] = {}
    for s in base_tables.sets:
        if s.index and s.index not in base_sets_by_id:
            base_sets_by_id[s.index] = s
        if s.name_key and s.name_key not in base_sets_by_id:
            base_sets_by_id[s.name_key] = s

    # Map set_id -> ordered set items for add_func=1 partner resolution
    def _group_set_items(items: Sequence[SetItemRawRecord]) -> Dict[str, List[SetItemRawRecord]]:
        grouped: Dict[str, List[SetItemRawRecord]] = {}
        for item in items:
            grouped.setdefault(item.set_id, []).append(item)
        return grouped

    cur_set_members_all = _group_set_items(current.set_items)
    base_set_members_all = _group_set_items(base_tables.set_items)

    # Filter spawnable/valid items
    cur_uniques = [u for u in current.uniques if _should_include_unique(u)]
    base_uniques = [u for u in base_tables.uniques if _should_include_unique(u)]
    cur_set_items = [s for s in current.set_items if _should_include_set_item(s)]
    base_set_items = [s for s in base_tables.set_items if _should_include_set_item(s)]
    cur_runewords = [r for r in current.runewords if _should_include_runeword(r)]
    base_runewords = [r for r in base_tables.runewords if _should_include_runeword(r)]

    # Assign disambiguated identities
    def _extract_u(u: UniqueItemRawRecord) -> Dict[str, Any]:
        return {
            "base_id": _base_identity(
                "unique", key=u.index, star_name="", fallback_name=u.fallback_name,
                fallback_base=u.fallback_base_name, fallback_type=u.fallback_item_type, lvl_req=u.lvl_req,
            ),
            "disc_code": u.base_code or u.fallback_base_name,
            "prop_codes": u.raw_prop_codes or tuple(p.code.lower() for p in u.raw_props if p.code),
        }

    def _extract_s(s: SetItemRawRecord) -> Dict[str, Any]:
        return {
            "base_id": _base_identity(
                "set", key=s.index, star_name="", fallback_name=s.fallback_name,
                fallback_base=s.fallback_base_name, fallback_type=s.fallback_item_type, lvl_req=s.lvl_req,
            ),
            "disc_code": s.base_code or s.fallback_base_name,
            "prop_codes": s.raw_prop_codes or tuple(p.code.lower() for p in s.raw_props if p.code),
        }

    def _extract_rw(rw: RunewordRawRecord) -> Dict[str, Any]:
        return {
            "base_id": _base_identity(
                "runeword", key=rw.name_key or rw.fallback_name, star_name=rw.star_name, fallback_name=rw.fallback_name,
                fallback_base="", fallback_type="", lvl_req=rw.fallback_required_level,
            ),
            "disc_code": rw.itypes[0] if rw.itypes else (rw.fallback_base_items[0] if rw.fallback_base_items else ""),
            "prop_codes": tuple(p.code.lower() for p in rw.raw_props if p.code),
        }

    cur_u_ids, base_u_ids = _assign_identities(cur_uniques, base_uniques, "unique", _extract_u)
    cur_s_ids, base_s_ids = _assign_identities(cur_set_items, base_set_items, "set", _extract_s)
    cur_rw_ids, base_rw_ids = _assign_identities(cur_runewords, base_runewords, "runeword", _extract_rw)

    string_keys: Set[str] = set()
    string_fallbacks_map: Dict[str, str] = {}
    rune_codes_seen: Set[str] = set()
    type_codes_seen: Set[str] = set()
    loot_specs: Dict[str, str] = {}
    fx_map: Dict[str, ItemPropSlotRaw] = {}
    current_fx_keys: Set[str] = set()
    history_targets: List[ItemsHistoryTarget] = []

    def _reg_str(key: str, fallback: str = "") -> None:
        if key:
            string_keys.add(key)
            if fallback and fallback != key:
                string_fallbacks_map.setdefault(key, fallback)

    def _reg_fx(slot: Optional[ItemPropSlotRaw], *, is_current: bool) -> Optional[str]:
        if slot is None or not slot.code:
            return None
        key = fx_key_for_prop(slot)
        fx_map.setdefault(key, slot)
        if is_current:
            current_fx_keys.add(key)
        return key

    cur_rw_itype_codes = _runeword_itype_codes(cur_runewords)

    # Analyze single snapshot record helpers
    def _analyze_unique_or_set(
        rec: Any,
        family: str,
        bases_map: Mapping[str, BaseLookupRecord],
        types_map: Mapping[str, ItemTypeMetaRecord],
        sets_map: Mapping[str, SetDefinitionRawRecord],
        members_by_set: Mapping[str, List[SetItemRawRecord]],
        skill_reqs: Mapping[str, int],
        missing_pg: frozenset[str],
        block_factors: Optional[Mapping[str, int]] = None,
    ) -> Dict[str, Any]:
        base = bases_map.get(rec.base_code)
        t_code = (base.type_code if base else "") or rec.fallback_type_code
        t_rec = types_map.get(t_code) if t_code else None
        props = _valid_prop_slots(rec.raw_props, missing_pg)
        partials: List[Dict[str, Any]] = []

        if family == "set":
            set_id = rec.set_id
            if rec.raw_aprops:
                partners = [m for m in members_by_set.get(set_id, ()) if m.index != rec.index]
                merged_props = list(props)
                for idx_num, slot_group in rec.raw_aprops:
                    valid_ap = _valid_prop_slots(slot_group, missing_pg)
                    if not valid_ap:
                        continue
                    if rec.add_func in ("", "0"):
                        merged_props.extend(valid_ap)
                    elif rec.add_func == "1":
                        partner_rec = partners[idx_num - 1] if (idx_num - 1) < len(partners) else None
                        p_id = partner_rec.index if partner_rec else ""
                        partials.append({
                            "kind": "partner",
                            "partner_id": p_id,
                            "partner_key": p_id,
                            "partner_fallback": partner_rec.fallback_name if partner_rec else p_id,
                            "count": 2,
                            "props": valid_ap,
                        })
                    else:
                        partials.append({
                            "kind": "count",
                            "partner_id": "",
                            "partner_key": "",
                            "partner_fallback": "",
                            "count": idx_num + 1,
                            "props": valid_ap,
                        })
                props = tuple(merged_props)
            elif rec.pre_partial_bonuses:
                for pb in rec.pre_partial_bonuses:
                    valid_ap = _valid_prop_slots(pb.props, missing_pg)
                    if not valid_ap:
                        continue
                    if pb.partner_id:
                        partials.append({
                            "kind": "partner",
                            "partner_id": pb.partner_id,
                            "partner_key": pb.partner_id,
                            "partner_fallback": pb.partner_name_fallback or pb.partner_id,
                            "count": 2,
                            "props": valid_ap,
                        })
                    else:
                        partials.append({
                            "kind": "count",
                            "partner_id": "",
                            "partner_key": "",
                            "partner_fallback": "",
                            "count": pb.count,
                            "props": valid_ap,
                        })

            set_def = sets_map.get(set_id)
            set_name_key = (set_def.name_key if set_def else "") or set_id
            set_fallback = rec.fallback_set_name or set_name_key
        else:
            set_id = ""
            set_name_key = ""
            set_fallback = ""

        # Categories/groups
        if base is not None:
            ui_cat = _ui_category_code(base, types_map)
            cat_code = ui_cat or base.type_code.lower() or "other"
            grp_code = _group_code_for_type(base.type_code, types_map, type2_code=base.type2_code)
            ui_fallback = (types_map.get(cat_code).item_type_name if cat_code in types_map else "") or cat_code
        else:
            fb_type = rec.fallback_item_type or "Item"
            cat_code = slugify(fb_type) or "other"
            grp_code = "other"
            ui_fallback = fb_type

        base_name_key = base.name_key if base else ""
        base_fallback = (base.fallback_name if base else "") or rec.fallback_base_name or rec.base_code or "Unknown base"
        item_type_code = t_code.lower() if t_code else ""
        item_type_fallback = (t_rec.item_type_name if t_rec else "") or rec.fallback_item_type or item_type_code or "Miscellaneous"

        item_level = rec.lvl
        base_level = base.level if base else 0
        drop_level = max(item_level, base_level) if (rec.base_code or base_level) else 0
        base_max_sock = _base_max_sockets(base, types_map)
        props = _normalize_item_props(
            props,
            base_max_sockets=base_max_sock,
            drop_level=drop_level,
            skill_reqlevels=skill_reqs,
        )
        for pb in partials:
            pb["props"] = _normalize_item_props(
                pb["props"],
                base_max_sockets=base_max_sock,
                drop_level=drop_level,
                skill_reqlevels=skill_reqs,
            )

        if base is not None:
            raw_lvl_req = _parse_int_safe(rec.lvl_req, 0)
            eff_lvl_req = str(max(raw_lvl_req, base.level_req))
        else:
            eff_lvl_req = rec.lvl_req or "0"

        rolled_stats = _compute_rolled_item_stats(base, types_map, props, block_factors or {})

        return {
            "raw": rec,
            "name_key": rec.name_key,
            "fallback_name": rec.fallback_name,
            "base_code": rec.base_code,
            "base_name_key": base_name_key,
            "base_fallback": base_fallback,
            "item_type_code": item_type_code,
            "item_type_fallback": item_type_fallback,
            "loot_category_code": cat_code,
            "loot_category_fallback": ui_fallback,
            "group_code": grp_code,
            "lvl_req": eff_lvl_req,
            "item_level": item_level,
            "base_level": base_level,
            "drop_level": drop_level,
            "set_id": set_id,
            "set_name_key": set_name_key,
            "set_fallback": set_fallback,
            "props": props,
            "partials": partials,
            "rolled_stats": rolled_stats,
        }

    def _analyze_runeword_one(
        rw: RunewordRawRecord,
        tables: ItemsTablesRecord,
        bases_map: Mapping[str, BaseLookupRecord],
        types_map: Mapping[str, ItemTypeMetaRecord],
        gems_map: Mapping[str, GemSocketModsRecord],
        missing_pg: frozenset[str],
    ) -> Dict[str, Any]:
        props = tuple(
            p
            for p in _valid_prop_slots(rw.raw_props, missing_pg)
            if p.code.strip().lower() != "ethereal"
        )
        if rw.has_raw_itypes_col and rw.itypes:
            base_type_codes = tuple(c for c in rw.itypes if c)
            base_type_fallbacks = tuple((types_map[c].item_type_name if c in types_map else c) for c in base_type_codes)
        else:
            base_type_codes = tuple(slugify(b) for b in rw.fallback_base_items if b)
            base_type_fallbacks = rw.fallback_base_items

        if rw.has_required_level_field:
            req_lvl = rw.fallback_required_level
        elif rw.rune_codes:
            lvl_vals = [bases_map[rc].level_req for rc in rw.rune_codes if rc in bases_map]
            req_lvl = str(max(lvl_vals)) if lvl_vals else rw.fallback_required_level
        else:
            req_lvl = rw.fallback_required_level

        # Rune effects: either computed from gems.txt (TSV) or preserved from JSON pre_rune_effects
        rune_effects: List[Dict[str, Any]] = []
        if rw.pre_rune_effects:
            for eff in rw.pre_rune_effects:
                valid_rp = _valid_prop_slots(eff.props)
                if not valid_rp:
                    continue
                rune_effects.append({
                    "socket_group": eff.socket_group,
                    "slot_label_fallback": eff.slot_label_fallback,
                    "props": valid_rp,
                    "multi_slot": bool(eff.slot_label_fallback),
                })
        elif rw.itypes and rw.rune_codes:
            socket_groups: List[str] = []
            for tc in rw.itypes:
                grp = runeword_socket_group(tc, types_map)
                if grp and grp not in socket_groups:
                    socket_groups.append(grp)
            multi_slot = len(socket_groups) > 1
            for grp in socket_groups:
                grp_slots: List[Tuple[ItemPropSlotRaw, ...]] = []
                for rc in rw.rune_codes:
                    gem = gems_map.get(rc)
                    if gem is None:
                        continue
                    raw_slots = {
                        "weapon": gem.weapon_mods,
                        "helm": gem.helm_mods,
                        "shield": gem.shield_mods,
                    }.get(grp, ())
                    valid_rp = _valid_prop_slots(raw_slots, missing_pg)
                    if valid_rp:
                        grp_slots.append(valid_rp)
                aggregated_rp = _aggregate_rune_slots(grp_slots)
                if aggregated_rp:
                    rune_effects.append({
                        "socket_group": grp,
                        "slot_label_fallback": "",
                        "props": aggregated_rp,
                        "multi_slot": multi_slot,
                    })

        matching = _matching_bases_for_runeword(rw, tables, types_map)
        if matching:
            cat_codes = sorted({uc for b in matching if (uc := _ui_category_code(b, types_map))})
            grp_codes = sorted({_group_code_for_type(b.type_code, types_map, type2_code=b.type2_code) for b in matching})
            if not cat_codes:
                cat_codes = sorted({c.lower() for c in rw.itypes if c})
                grp_codes = sorted({_group_code_for_type(c, types_map) for c in rw.itypes if c})
        elif rw.itypes:
            cat_codes = sorted({c.lower() for c in rw.itypes if c})
            grp_codes = sorted({_group_code_for_type(c, types_map) for c in rw.itypes if c})
        else:
            fb = rw.fallback_base_items[0] if rw.fallback_base_items else "Runeword"
            fb_slug = slugify(fb) or "other"
            cat_codes = [fb_slug]
            grp_codes = [_group_code_for_ui_code(fb_slug, types_map)]

        filter_codes = _runeword_term_codes(rw, matching, cur_rw_itype_codes, types_map)
        if not filter_codes:
            seen_fc: List[str] = []
            for fb in rw.fallback_base_items:
                sc = slugify(fb)
                if sc and sc not in seen_fc:
                    seen_fc.append(sc)
            filter_codes = tuple(seen_fc)

        return {
            "raw": rw,
            "name_key": rw.name_key,
            "fallback_name": rw.fallback_name,
            "rune_codes": rw.rune_codes,
            "rune_fallbacks": rw.fallback_runes or rw.rune_codes,
            "base_type_codes": base_type_codes,
            "base_type_fallbacks": base_type_fallbacks,
            "filter_codes": filter_codes,
            "required_level": req_lvl,
            "props": props,
            "rune_effects": rune_effects,
            "group_codes": tuple(grp_codes) or ("other",),
            "category_codes": tuple(cat_codes) or ("other",),
        }

    # Build baseline indices
    base_u_analyzed = {
        uid: _analyze_unique_or_set(rec, "unique", base_bases, base_types, base_sets_by_id, base_set_members_all, base_skill_reqs, base_missing_pg, base_block_factors)
        for uid, rec in zip(base_u_ids, base_uniques)
    }
    base_s_analyzed = {
        sid: _analyze_unique_or_set(rec, "set", base_bases, base_types, base_sets_by_id, base_set_members_all, base_skill_reqs, base_missing_pg, base_block_factors)
        for sid, rec in zip(base_s_ids, base_set_items)
    }
    base_rw_analyzed = {
        rwid: _analyze_runeword_one(rec, base_tables, base_bases, base_types, base_gems, base_missing_pg)
        for rwid, rec in zip(base_rw_ids, base_runewords)
    }

    def _register_us_metadata(info: Dict[str, Any], *, is_current: bool) -> None:
        _reg_str(info["name_key"], info.get("fallback_name", ""))
        _reg_str(info["base_name_key"], info.get("base_fallback", ""))
        if info["item_type_code"]:
            type_codes_seen.add(info["item_type_code"])
        if info["loot_category_code"] and info["loot_category_code"] != "other":
            loot_specs.setdefault(info["loot_category_code"], info["loot_category_fallback"])
        if info["set_name_key"]:
            _reg_str(info["set_name_key"], info.get("set_fallback", ""))
        for pb in info["partials"]:
            if pb["partner_key"]:
                _reg_str(pb["partner_key"], pb.get("partner_fallback", ""))
        for p in info["props"]:
            _reg_fx(p, is_current=is_current)
        for pb in info["partials"]:
            for p in pb["props"]:
                _reg_fx(p, is_current=is_current)

    def _compare_us_props(
        cur_info: Dict[str, Any],
        old_info: Optional[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        def _collect(info: Optional[Dict[str, Any]]) -> Dict[Tuple[str, str, int], Tuple[ItemPropSlotRaw, Dict[str, Any]]]:
            if info is None:
                return {}
            occ: Dict[Tuple[str, str], int] = {}
            out: Dict[Tuple[str, str, int], Tuple[ItemPropSlotRaw, Dict[str, Any]]] = {}
            for p in info["props"]:
                code = p.code.strip() or "unknown"
                param = (p.parameter_key or p.param).strip().lower() if p.parameter_key else p.param.strip()
                bk = (code, param)
                occ[bk] = occ.get(bk, 0) + 1
                out[(code, param, occ[bk])] = (p, {"kind": "", "partner_key": "", "partner_fallback": "", "count": 0})
            for pb in info["partials"]:
                for p in pb["props"]:
                    code = p.code.strip() or "unknown"
                    param = (p.parameter_key or p.param).strip().lower() if p.parameter_key else p.param.strip()
                    if pb["kind"] == "partner" and pb["partner_id"]:
                        ck = f"partial-item-{slugify(pb['partner_id'])}-{code}"
                    else:
                        ck = f"partial-{pb['count']}-{code}"
                    bk = (ck, param)
                    occ[bk] = occ.get(bk, 0) + 1
                    out[(ck, param, occ[bk])] = (p, pb)
            return out

        new_map = _collect(cur_info)
        old_map = _collect(old_info)
        all_keys = list(new_map.keys()) + [k for k in old_map if k not in new_map]
        rows: List[Dict[str, Any]] = []
        for k in all_keys:
            o_slot, o_meta = old_map.get(k, (None, {}))
            n_slot, n_meta = new_map.get(k, (None, {}))
            o_fx = _reg_fx(o_slot, is_current=False)
            n_fx = _reg_fx(n_slot, is_current=True)
            status = _prop_status(o_slot, n_slot)
            old_meta = o_meta if o_slot is not None else n_meta
            new_meta = n_meta if n_slot is not None else o_meta
            rows.append({
                "old_fx_key": o_fx,
                "new_fx_key": n_fx,
                "status": status,
                "old_partial_kind": o_meta.get("kind", "") if o_slot is not None else "",
                "old_partner_key": o_meta.get("partner_key", "") if o_slot is not None else "",
                "old_partner_fallback": o_meta.get("partner_fallback", "") if o_slot is not None else "",
                "old_partial_count": o_meta.get("count", 0) if o_slot is not None else 0,
                "new_partial_kind": n_meta.get("kind", "") if n_slot is not None else "",
                "new_partner_key": n_meta.get("partner_key", "") if n_slot is not None else "",
                "new_partner_fallback": n_meta.get("partner_fallback", "") if n_slot is not None else "",
                "new_partial_count": n_meta.get("count", 0) if n_slot is not None else 0,
                "partial_kind": new_meta.get("kind", "") or old_meta.get("kind", ""),
                "slot_group": "",
            })
        return rows

    def _compare_us_stats(
        cur_info: Dict[str, Any],
        old_info: Optional[Dict[str, Any]],
        family: str,
    ) -> List[Dict[str, Any]]:
        has_old = old_info is not None

        def _row_status(o_present: bool, n_present: bool, same: bool) -> str:
            if n_present and not o_present:
                return "added"
            if o_present and not n_present:
                return "changed"
            return "same" if same else "changed"

        o_code = (old_info["base_code"] if old_info else "").strip().lower()
        n_code = cur_info["base_code"].strip().lower()
        base_same = (n_code == o_code) if (has_old and n_code and o_code) else (
            cur_info["base_fallback"] == old_info["base_fallback"] if has_old else False
        )
        o_base_fb = old_info["base_fallback"] if old_info else ""
        n_base_fb = cur_info["base_fallback"]
        stats: List[Dict[str, Any]] = [
            {
                "key": "base_item",
                "old_key": old_info["base_name_key"] if old_info else "",
                "old_fallback": o_base_fb,
                "new_key": cur_info["base_name_key"],
                "new_fallback": n_base_fb,
                "status": _row_status(bool(o_base_fb), bool(n_base_fb), base_same),
            },
        ]

        o_type_c = (old_info["item_type_code"] if old_info else "").strip().lower()
        n_type_c = cur_info["item_type_code"].strip().lower()
        if base_same and has_old and n_code and o_code:
            type_same = True
        elif has_old and n_type_c and o_type_c:
            type_same = (n_type_c == o_type_c)
        elif has_old:
            type_same = (old_info["item_type_fallback"] == cur_info["item_type_fallback"])
        else:
            type_same = False
        o_type_fb = old_info["item_type_fallback"] if old_info else ""
        n_type_fb = cur_info["item_type_fallback"]
        stats.append({
            "key": "item_type",
            "old_type_code": o_type_c,
            "old_fallback": o_type_fb,
            "new_type_code": n_type_c,
            "new_fallback": n_type_fb,
            "status": _row_status(bool(o_type_fb), bool(n_type_fb), type_same),
        })

        o_lvl = old_info["lvl_req"] if old_info else ""
        n_lvl = cur_info["lvl_req"]
        stats.append({
            "key": "level_req",
            "old": o_lvl,
            "new": n_lvl,
            "status": _row_status(bool(o_lvl), bool(n_lvl), o_lvl == n_lvl),
        })

        if family == "set":
            o_set_fb = old_info["set_fallback"] if old_info else ""
            n_set_fb = cur_info["set_fallback"]
            o_set_id = (old_info["set_id"] if old_info else "").strip().lower()
            n_set_id = cur_info["set_id"].strip().lower()
            set_same = (n_set_id == o_set_id) if (has_old and n_set_id and o_set_id) else (o_set_fb == n_set_fb)
            stats.append({
                "key": "set",
                "old_key": old_info["set_name_key"] if old_info else "",
                "old_fallback": o_set_fb,
                "new_key": cur_info["set_name_key"],
                "new_fallback": n_set_fb,
                "status": _row_status(bool(o_set_fb), bool(n_set_fb), set_same),
            })

        return stats

    def _build_us_entry(
        identity: str,
        family: str,
        cur_info: Dict[str, Any],
        old_info: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        _register_us_metadata(cur_info, is_current=True)
        if old_info is not None:
            _register_us_metadata(old_info, is_current=False)
        stat_rows = _compare_us_stats(cur_info, old_info, family)
        prop_rows = _compare_us_props(cur_info, old_info)
        has_changes = any(r["status"] != "same" for r in (*stat_rows, *prop_rows))
        state = "added" if old_info is None else "modified" if has_changes else "unchanged"
        raw = cur_info["raw"]
        history_targets.append(
            ItemsHistoryTarget(
                identity=identity,
                family=family,
                lookup_key=raw.index or raw.fallback_name,
                lookup_code=raw.base_code,
                prop_codes=raw.raw_prop_codes,
                has_prop_cols=not current.from_json,
                fallback_title=raw.fallback_name or raw.index or "Unknown Item",
            )
        )
        base_code = cur_info["base_code"]
        b_stats = [dict(r) for r in (base_stats_by_code or {}).get(base_code, ())]
        set_anchor = f"{slugify(cur_info['set_id'])}-{slugify(raw.index or raw.fallback_name or 'item')}" if family == "set" else ""
        href = f"sets/#{slugify(cur_info['set_id'])}" if (family == "set" and cur_info["set_id"]) else ("sets/" if family == "set" else "items/")
        preview_keys = tuple(fx for p in cur_info["props"][:5] if (fx := _reg_fx(p, is_current=True)))
        return {
            "identity": identity,
            "family": family,
            "name_key": cur_info["name_key"],
            "fallback_name": cur_info["fallback_name"],
            "card_quality": family,
            "href": href,
            "icon_key": raw.icon_key,
            "quality_key": raw.index or cur_info["fallback_name"],
            "icon_src": "",
            "base_code": base_code,
            "base_name_key": cur_info["base_name_key"],
            "base_fallback": cur_info["base_fallback"],
            "item_type_code": cur_info["item_type_code"],
            "item_type_fallback": cur_info["item_type_fallback"],
            "loot_category_code": cur_info["loot_category_code"],
            "group_codes": [cur_info["group_code"]],
            "category_codes": [cur_info["loot_category_code"]],
            "lvl_req": cur_info["lvl_req"],
            "drop_level": cur_info["drop_level"],
            "item_level": cur_info["item_level"],
            "base_level": cur_info["base_level"],
            "set_id": cur_info["set_id"],
            "set_anchor": set_anchor,
            "set_name_key": cur_info["set_name_key"],
            "set_fallback": cur_info["set_fallback"],
            "status": state,
            "base_stats": b_stats,
            "rolled_stats": dict(cur_info.get("rolled_stats") or {}),
            "preview_fx_keys": list(preview_keys),
            "comparison": {
                "state": state,
                "stat_rows": stat_rows,
                "property_rows": prop_rows,
                "rune_property_rows": [],
            },
        }

    def _sort_key_us(entry: Dict[str, Any]) -> Tuple[str, str]:
        return ((entry["fallback_name"] or entry["name_key"] or entry["identity"]).lower(), entry["identity"])

    unique_entries = sorted(
        (
            _build_us_entry(
                uid,
                "unique",
                _analyze_unique_or_set(rec, "unique", cur_bases, cur_types, cur_sets_by_id, cur_set_members_all, cur_skill_reqs, cur_missing_pg, cur_block_factors),
                base_u_analyzed.get(uid),
            )
            for uid, rec in zip(cur_u_ids, cur_uniques)
        ),
        key=_sort_key_us,
    )

    set_entries_raw = [
        _build_us_entry(
            sid,
            "set",
            _analyze_unique_or_set(rec, "set", cur_bases, cur_types, cur_sets_by_id, cur_set_members_all, cur_skill_reqs, cur_missing_pg, cur_block_factors),
            base_s_analyzed.get(sid),
        )
        for sid, rec in zip(cur_s_ids, cur_set_items)
    ]
    set_entries = sorted(set_entries_raw, key=_sort_key_us)

    # Runewords analysis + comparison
    def _build_rw_entry(identity: str, rw: RunewordRawRecord) -> Dict[str, Any]:
        cur_info = _analyze_runeword_one(rw, current, cur_bases, cur_types, cur_gems, cur_missing_pg)
        old_info = base_rw_analyzed.get(identity)

        _reg_str(cur_info["name_key"], cur_info.get("fallback_name", ""))
        for rc in cur_info["rune_codes"]:
            rune_codes_seen.add(rc)
        for tc in (*cur_info["base_type_codes"], *cur_info["filter_codes"], *cur_info["category_codes"]):
            type_codes_seen.add(tc)
        if old_info is not None:
            _reg_str(old_info["name_key"], old_info.get("fallback_name", ""))
            for rc in old_info["rune_codes"]:
                rune_codes_seen.add(rc)
            for tc in (*old_info["base_type_codes"], *old_info["filter_codes"]):
                type_codes_seen.add(tc)

        has_old = old_info is not None

        def _rw_status(o_present: bool, n_present: bool, same: bool) -> str:
            if n_present and not o_present:
                return "added"
            if o_present and not n_present:
                return "changed"
            return "same" if same else "changed"

        o_rcodes = tuple(c.lower() for c in (old_info["rune_codes"] if old_info else ()))
        n_rcodes = tuple(c.lower() for c in cur_info["rune_codes"])
        runes_same = (n_rcodes == o_rcodes) if (has_old and o_rcodes and n_rcodes) else (
            (old_info["rune_fallbacks"] == cur_info["rune_fallbacks"]) if has_old else False
        )
        o_tcodes = tuple(c.lower() for c in (old_info["raw"].itypes if old_info and old_info["raw"].itypes else (old_info["base_type_codes"] if old_info else ())))
        n_tcodes = tuple(c.lower() for c in (rw.itypes if rw.itypes else cur_info["base_type_codes"]))
        types_same = (n_tcodes == o_tcodes) if (has_old and o_tcodes and n_tcodes) else (
            (old_info["base_type_fallbacks"] == cur_info["base_type_fallbacks"]) if has_old else False
        )

        o_r_fb = " + ".join(old_info["rune_fallbacks"]) if old_info else ""
        n_r_fb = " + ".join(cur_info["rune_fallbacks"])
        o_b_fb = ", ".join(old_info["base_type_fallbacks"]) if old_info else ""
        n_b_fb = ", ".join(cur_info["base_type_fallbacks"])
        o_lvl = old_info["required_level"] if old_info else ""
        n_lvl = cur_info["required_level"]

        stat_rows = [
            {
                "key": "runes",
                "old_codes": list(old_info["rune_codes"]) if old_info else [],
                "old_fallbacks": list(old_info["rune_fallbacks"]) if old_info else [],
                "new_codes": list(cur_info["rune_codes"]),
                "new_fallbacks": list(cur_info["rune_fallbacks"]),
                "status": _rw_status(bool(o_r_fb), bool(n_r_fb), runes_same),
            },
            {
                "key": "base_items",
                "old_type_codes": list(old_info["base_type_codes"]) if old_info else [],
                "old_fallbacks": list(old_info["base_type_fallbacks"]) if old_info else [],
                "new_type_codes": list(cur_info["base_type_codes"]),
                "new_fallbacks": list(cur_info["base_type_fallbacks"]),
                "status": _rw_status(bool(o_b_fb), bool(n_b_fb), types_same),
            },
            {
                "key": "required_level",
                "old": o_lvl,
                "new": n_lvl,
                "status": _rw_status(bool(o_lvl), bool(n_lvl), o_lvl == n_lvl),
            },
        ]

        # Main runeword properties
        new_pmap = _prop_occurrence_map(cur_info["props"])
        old_pmap = _prop_occurrence_map(old_info["props"]) if old_info is not None else {}
        all_pkeys = list(new_pmap.keys()) + [k for k in old_pmap if k not in new_pmap]
        prop_rows: List[Dict[str, Any]] = []
        for pk in all_pkeys:
            o_slot = old_pmap.get(pk)
            n_slot = new_pmap.get(pk)
            prop_rows.append({
                "old_fx_key": _reg_fx(o_slot, is_current=False),
                "new_fx_key": _reg_fx(n_slot, is_current=True),
                "status": _prop_status(o_slot, n_slot),
                "partial_kind": "",
                "slot_group": "",
            })

        # Runeword rune socket properties
        def _rune_occ_map(effs: Sequence[Dict[str, Any]]) -> Dict[Tuple[str, str, int], Tuple[ItemPropSlotRaw, str, bool, str]]:
            counts: Dict[Tuple[str, str], int] = {}
            out: Dict[Tuple[str, str, int], Tuple[ItemPropSlotRaw, str, bool, str]] = {}
            for eff in effs:
                grp = eff["socket_group"]
                for p in eff["props"]:
                    code = p.code.strip() or "unknown"
                    param = p.parameter_key.strip().lower() if p.parameter_key else p.param.strip()
                    ck = f"{grp}:{code}" if grp else code
                    bk = (ck, param)
                    counts[bk] = counts.get(bk, 0) + 1
                    out[(ck, param, counts[bk])] = (p, grp, eff["multi_slot"], eff["slot_label_fallback"])
            return out

        new_rmap = _rune_occ_map(cur_info["rune_effects"])
        old_rmap = _rune_occ_map(old_info["rune_effects"]) if old_info is not None else {}
        all_rkeys = list(new_rmap.keys()) + [k for k in old_rmap if k not in new_rmap]
        rune_prop_rows: List[Dict[str, Any]] = []
        for rk in all_rkeys:
            o_slot, o_grp, o_ms, o_sl = old_rmap.get(rk, (None, "", False, ""))
            n_slot, n_grp, n_ms, n_sl = new_rmap.get(rk, (None, "", False, ""))
            rune_prop_rows.append({
                "old_fx_key": _reg_fx(o_slot, is_current=False),
                "new_fx_key": _reg_fx(n_slot, is_current=True),
                "status": _prop_status(o_slot, n_slot),
                "old_slot_group": o_grp if o_ms else "",
                "old_slot_fallback": o_sl if o_ms else "",
                "new_slot_group": n_grp if n_ms else "",
                "new_slot_fallback": n_sl if n_ms else "",
            })

        has_changes = any(r["status"] != "same" for r in (*stat_rows, *prop_rows, *rune_prop_rows))
        state = "added" if old_info is None else "modified" if has_changes else "unchanged"

        history_targets.append(
            ItemsHistoryTarget(
                identity=identity,
                family="runeword",
                lookup_key=rw.name_key or rw.fallback_name,
                lookup_code="",
                prop_codes=(),
                has_prop_cols=not current.from_json,
                fallback_title=rw.fallback_name or rw.name_key or "Unknown Runeword",
            )
        )
        preview_keys = tuple(fx for p in cur_info["props"][:5] if (fx := _reg_fx(p, is_current=True)))
        return {
            "identity": identity,
            "family": "runeword",
            "name_key": cur_info["name_key"],
            "fallback_name": cur_info["fallback_name"],
            "card_quality": "runeword",
            "href": "items/",
            "icon_src": "",
            "rune_codes": list(cur_info["rune_codes"]),
            "rune_fallbacks": list(cur_info["rune_fallbacks"]),
            "base_type_codes": list(cur_info["base_type_codes"]),
            "base_type_fallbacks": list(cur_info["base_type_fallbacks"]),
            "base_filter_codes": list(cur_info["filter_codes"]),
            "required_level": cur_info["required_level"],
            "group_codes": list(cur_info["group_codes"]),
            "category_codes": list(cur_info["category_codes"]),
            "drop_level": 0,
            "status": state,
            "preview_fx_keys": list(preview_keys),
            "comparison": {
                "state": state,
                "stat_rows": stat_rows,
                "property_rows": prop_rows,
                "rune_property_rows": rune_prop_rows,
            },
        }

    runeword_entries = sorted(
        (_build_rw_entry(rwid, rw) for rwid, rw in zip(cur_rw_ids, cur_runewords)),
        key=_sort_key_us,
    )

    # Sets page: group current set members by set_id & align shared set bonuses
    set_members_by_id: Dict[str, List[Dict[str, Any]]] = {}
    for entry in set_entries:
        set_members_by_id.setdefault(entry["set_id"] or "Unknown Set", []).append(entry)

    def _align_set_bonuses(rt_slots: Sequence[ItemPropSlotRaw], bk_slots: Sequence[ItemPropSlotRaw]) -> List[Dict[str, Any]]:
        rt_valid = _valid_prop_slots(rt_slots, base_missing_pg)
        bk_valid = _valid_prop_slots(bk_slots, cur_missing_pg)
        rt_sigs = [_prop_signature(p) for p in rt_valid]
        bk_sigs = [_prop_signature(p) for p in bk_valid]

        def _tier_match_key(p: ItemPropSlotRaw) -> Tuple[str, str]:
            code = (p.canonical_code or p.code or "").strip().lower()
            param = (p.parameter_key or p.param or "").strip().lower()
            if code in {"dmg-pois", "dmg-cold"}:
                return (code, "")
            return (code, param)

        rt_keys = [_tier_match_key(p) for p in rt_valid]
        bk_keys = [_tier_match_key(p) for p in bk_valid]
        matched_rt: Dict[int, int] = {}
        used_rt: Set[int] = set()

        for b_idx, b_prop in enumerate(bk_valid):
            b_sig = bk_sigs[b_idx]
            for r_idx, r_prop in enumerate(rt_valid):
                if r_idx in used_rt:
                    continue
                if rt_sigs[r_idx] == b_sig or (b_prop.pre_resolved_text and b_prop.pre_resolved_text == r_prop.pre_resolved_text):
                    matched_rt[b_idx] = r_idx
                    used_rt.add(r_idx)
                    break

        for b_idx in range(len(bk_valid)):
            if b_idx in matched_rt or not bk_keys[b_idx][0]:
                continue
            for r_idx in range(len(rt_valid)):
                if r_idx not in used_rt and rt_keys[r_idx] == bk_keys[b_idx]:
                    matched_rt[b_idx] = r_idx
                    used_rt.add(r_idx)
                    break

        aligned: List[Dict[str, Any]] = []
        for b_idx, b_prop in enumerate(bk_valid):
            n_fx = _reg_fx(b_prop, is_current=True)
            if b_idx in matched_rt:
                r_idx = matched_rt[b_idx]
                r_prop = rt_valid[r_idx]
                o_fx = _reg_fx(r_prop, is_current=False)
                row_status = "same" if rt_sigs[r_idx] == bk_sigs[b_idx] else "changed"
                aligned.append({"is_separator": False, "is_full_set": False, "bonus_count": 0, "old_fx_key": o_fx, "new_fx_key": n_fx, "status": row_status})
            else:
                aligned.append({"is_separator": False, "is_full_set": False, "bonus_count": 0, "old_fx_key": None, "new_fx_key": n_fx, "status": "added"})

        for r_idx, r_prop in enumerate(rt_valid):
            if r_idx not in used_rt:
                o_fx = _reg_fx(r_prop, is_current=False)
                aligned.append({"is_separator": False, "is_full_set": False, "bonus_count": 0, "old_fx_key": o_fx, "new_fx_key": None, "status": "removed"})
        return aligned

    set_families: List[Tuple[Tuple[str, str], Dict[str, Any]]] = []
    for set_id, members in set_members_by_id.items():
        bk_def = cur_sets_by_id.get(set_id)
        rt_def = base_sets_by_id.get(set_id)
        name_key = (bk_def.name_key if bk_def else "") or set_id
        fallback_name = (bk_def.fallback_name if bk_def else "") or set_id
        _reg_str(name_key, fallback_name)

        bk_pieces = dict(bk_def.piece_bonuses) if bk_def else {}
        rt_pieces = dict(rt_def.piece_bonuses) if rt_def else {}
        bonus_diffs: List[Dict[str, Any]] = []
        for count in range(2, 6):
            aligned_tier = _align_set_bonuses(rt_pieces.get(count, ()), bk_pieces.get(count, ()))
            if aligned_tier:
                bonus_diffs.append({
                    "is_separator": True,
                    "is_full_set": False,
                    "bonus_count": count,
                    "old_fx_key": None,
                    "new_fx_key": None,
                    "status": "same",
                })
                bonus_diffs.extend(aligned_tier)
        aligned_full = _align_set_bonuses(rt_def.full_bonuses if rt_def else (), bk_def.full_bonuses if bk_def else ())
        if aligned_full:
            bonus_diffs.append({
                "is_separator": True,
                "is_full_set": True,
                "bonus_count": 0,
                "old_fx_key": None,
                "new_fx_key": None,
                "status": "same",
            })
            bonus_diffs.extend(aligned_full)

        set_status = (
            "added"
            if rt_def is None
            else "modified"
            if (any(b["status"] != "same" for b in bonus_diffs) or any(m["comparison"]["state"] == "modified" for m in members))
            else "unchanged"
        )
        set_families.append((
            (name_key.casefold(), set_id.casefold()),
            {
                "id": set_id,
                "anchor": slugify(set_id),
                "name_key": name_key,
                "fallback_name": fallback_name,
                "status": set_status,
                "member_count": len(members),
                "set_bonuses": bonus_diffs,
                "members": members,
            },
        ))

    ordered_sets = tuple(row for _, row in sorted(set_families, key=lambda pair: pair[0]))

    # Drop level breakpoints from uniques + sets
    drop_breakpoints = derive_drop_level_breakpoints(
        e.get("drop_level", 0) for e in (*unique_entries, *set_entries)
    )

    # Filter group/type summary
    group_map: Dict[str, Set[str]] = {}
    for entry in (*unique_entries, *set_entries, *runeword_entries):
        g_list = entry.get("group_codes") or []
        c_list = entry.get("category_codes") or []
        for g in g_list:
            group_map.setdefault(g, set())
        if len(g_list) == 1:
            for c in c_list:
                group_map[g_list[0]].add(c)
                if c not in cur_types:
                    type_codes_seen.add(c)
                elif c != "other":
                    loot_specs.setdefault(c, cur_types[c].item_type_name or c)

    item_groups = tuple(
        (g, tuple(sorted(types)))
        for g, types in sorted(group_map.items())
    )

    def _rune_sort(code: str) -> Tuple[int, str]:
        m = re.search(r"\d+", code)
        return (int(m.group(0)) if m else 999, code)

    ordered_runes = tuple(sorted(rune_codes_seen, key=_rune_sort))
    rw_base_codes = tuple(
        sorted({bc for rw in runeword_entries for bc in rw["base_filter_codes"]})
    )

    return ItemsReport(
        items_by_family={
            "unique": tuple(unique_entries),
            "set": tuple(set_entries),
            "runeword": tuple(runeword_entries),
        },
        sets=ordered_sets,
        runewords=tuple(runeword_entries),
        drop_level_breakpoints=drop_breakpoints,
        item_groups=item_groups,
        runeword_rune_codes=ordered_runes,
        runeword_base_codes=rw_base_codes,
        string_keys=tuple(sorted(string_keys)),
        rune_codes=ordered_runes,
        type_codes=tuple(sorted(type_codes_seen)),
        loot_category_specs=tuple(sorted(loot_specs.items())),
        fx_specs=tuple(sorted(fx_map.items(), key=lambda pair: pair[0])),
        current_fx_keys=frozenset(current_fx_keys),
        history_targets=tuple(history_targets),
        string_fallbacks=tuple(sorted(string_fallbacks_map.items())),
    )

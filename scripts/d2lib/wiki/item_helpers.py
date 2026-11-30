from __future__ import annotations
from collections import Counter
import re
from typing import Any, Dict, List, Sequence

from d2lib.utils import slugify, item_category_to_group

_FACET_ELEMENT_RE = re.compile(r"^(?:dmg|pierce|extra)-(ltng|cold|fire|pois|mag)$")


def item_filter_type(entry: Dict[str, Any], family: str) -> str:
    if family == "runeword":
        base_items = entry.get("base_items", [])
        return str(base_items[0]) if base_items else "Runeword"
    return str(entry.get("item_type", "")).strip() or "Item"


def item_filter_group(entry: Dict[str, Any], family: str) -> str:
    return item_category_to_group(item_filter_type(entry, family))


def should_include_item(entry: Dict[str, Any], family: str) -> bool:
    properties = entry.get("properties", [])
    raw_row = entry.get("raw_row") or {}
    if family == "runeword":
        raw_runes = [
            str(raw_row.get(f"Rune{i}", "")).strip()
            for i in range(1, 7)
            if str(raw_row.get(f"Rune{i}", "")).strip() not in ("", "xxx")
        ]
        raw_props = [
            str(raw_row.get(f"T1Code{i}", "")).strip()
            for i in range(1, 8)
            if str(raw_row.get(f"T1Code{i}", "")).strip() not in ("", "xxx")
        ]
        raw_itypes = [
            str(raw_row.get(f"itype{i}", "")).strip()
            for i in range(1, 7)
            if str(raw_row.get(f"itype{i}", "")).strip() not in ("", "xxx")
        ]
        has_props = bool(properties) or bool(raw_props)
        has_runes = bool([str(r).strip() for r in entry.get("runes", []) if str(r).strip()]) or bool(raw_runes)
        if not has_props and not has_runes:
            if raw_row and (any(k.startswith("itype") for k in raw_row) or "Name" in raw_row):
                if not raw_itypes or all(t.lower() == "expansion" for t in raw_itypes):
                    return False
            else:
                base_items = [str(b).strip() for b in entry.get("base_items", []) if str(b).strip()]
                if not base_items or all(b.lower() == "expansion" for b in base_items):
                    return False
        return True

    if not properties:
        raw_id = str(entry.get("id") or raw_row.get("index") or "").strip().lower()
        if raw_id in {"charm blank", "blank charm", "expansion"}:
            return False
        if "code" in raw_row:
            raw_code = str(raw_row.get("code", "")).strip().lower()
            if not raw_code or raw_code == "expansion":
                return False
        if "item" in raw_row:
            raw_item = str(raw_row.get("item", "")).strip().lower()
            if not raw_item or raw_item == "expansion":
                return False
        if not raw_row and not entry.get("id"):
            title = str(entry.get("display_name") or entry.get("name") or "").strip().lower()
            base_item = str(entry.get("base_item", "")).strip().lower()
            item_type = str(entry.get("item_type", "")).strip().lower()
            if title == "blank charm" or (base_item == "expansion" and item_type in {"expansion", "miscellaneous"}):
                return False
    return True


def item_sort_key(entry: Dict[str, Any]) -> str:
    return (entry.get("canonical_name") or entry.get("display_name") or entry.get("name") or entry.get("id") or "").lower()


def _base_item_identity(entry: Dict[str, Any], family: str) -> str:
    raw_row = entry.get("raw_row") or {}
    if family == "runeword":
        star_name = str(raw_row.get("*Rune Name", "")).strip()
        if star_name:
            return f"runeword|{slugify(star_name)}"
    item_id = entry.get("id")
    if item_id:
        return f"{family}|{slugify(str(item_id))}"
    title = entry.get("display_name") or entry.get("name") or ""
    base_item = entry.get("base_item") or ""
    item_type = entry.get("item_type") or ""
    lvl_req = entry.get("lvl_req") or ""
    return f"{family}|{slugify(str(title))}|{slugify(str(base_item))}|{slugify(str(item_type))}|{slugify(str(lvl_req))}"


def item_identity(entry: Dict[str, Any], family: str) -> str:
    preset = entry.get("_identity")
    if preset:
        return str(preset)
    return _base_item_identity(entry, family)


def duplicate_item_discriminator(entry: Dict[str, Any], family: str = "unique") -> str:
    raw = entry.get("raw_row") or entry
    if not isinstance(raw, dict):
        raw = {}
    code = str(raw.get("code") or raw.get("item") or entry.get("base_item") or "").strip().lower()
    if any(f"prop{i}" in raw for i in range(1, 13)):
        prop_codes = [
            str(raw.get(f"prop{i}", "")).strip().lower()
            for i in range(1, 13)
            if str(raw.get(f"prop{i}", "")).strip() not in ("", "xxx")
        ]
    else:
        prop_codes = [
            str(prop.get("code", "")).strip().lower()
            for prop in entry.get("properties", [])
            if str(prop.get("code", "")).strip()
        ]
    element = ""
    trigger = ""
    for prop_code in prop_codes:
        match = _FACET_ELEMENT_RE.match(prop_code)
        if match and not element:
            element = match.group(1)
        elif prop_code == "death-skill" and not trigger:
            trigger = "die"
        elif prop_code == "levelup-skill" and not trigger:
            trigger = "levelup"
    if element and trigger:
        return f"{code}:{element}-{trigger}" if code else f"{element}-{trigger}"
    if code:
        return code
    return "+".join(sorted(prop_codes))


def _compute_collection_identities(
    entries: Sequence[Dict[str, Any]],
    dup_ids: set[str],
    family: str,
) -> List[str]:
    seen: set[str] = set()
    identities: List[str] = []
    for entry in entries:
        base_id = _base_item_identity(entry, family)
        if base_id not in dup_ids:
            final_id = base_id
        else:
            disc = duplicate_item_discriminator(entry, family)
            root = f"{base_id}|{disc}" if disc else base_id
            final_id = root
            suffix = 2
            while final_id in seen:
                final_id = f"{root}#{suffix}"
                suffix += 1
        seen.add(final_id)
        identities.append(final_id)
    return identities


def assign_disambiguated_identities(
    entries: List[Dict[str, Any]],
    peer_entries: Sequence[Dict[str, Any]],
    family: str,
) -> None:
    new_counts = Counter(_base_item_identity(entry, family) for entry in entries)
    peer_counts = Counter(_base_item_identity(entry, family) for entry in peer_entries)
    dup_ids = {k for k, v in new_counts.items() if v > 1} | {k for k, v in peer_counts.items() if v > 1}
    for entry, final_id in zip(entries, _compute_collection_identities(entries, dup_ids, family)):
        entry["_identity"] = final_id
    for entry, final_id in zip(peer_entries, _compute_collection_identities(peer_entries, dup_ids, family)):
        entry["_identity"] = final_id


def index_items_by_identity(
    entries: Sequence[Dict[str, Any]],
    family: str,
    peer_entries: Sequence[Dict[str, Any]] = (),
) -> Dict[str, Dict[str, Any]]:
    if not peer_entries and entries and all(entry.get("_identity") for entry in entries):
        preset_ids = [str(entry["_identity"]) for entry in entries]
        if len(set(preset_ids)) == len(preset_ids):
            return dict(zip(preset_ids, entries))
    new_counts = Counter(_base_item_identity(entry, family) for entry in entries)
    peer_counts = Counter(_base_item_identity(entry, family) for entry in peer_entries)
    dup_ids = {k for k, v in new_counts.items() if v > 1} | {k for k, v in peer_counts.items() if v > 1}
    identities = _compute_collection_identities(entries, dup_ids, family)
    return dict(zip(identities, entries))


def item_title(entry: Dict[str, Any], family: str) -> str:
    if family == "runeword":
        return entry.get("name", "Unknown Runeword")
    return entry.get("display_name") or entry.get("id") or entry.get("name") or "Unknown Item"


def item_summary(entry: Dict[str, Any], family: str, t=None) -> str:
    def tr(key: str, default: str, **kwargs: Any) -> str:
        if t is None:
            return default.format(**kwargs) if kwargs else default
        return t(key, **kwargs)

    if family == "runeword":
        base_items = ", ".join(entry.get("base_items", [])) or tr("items.unknown_base", "Unknown base")
        runes = " + ".join(entry.get("runes", [])) or tr("items.unknown_runes", "unknown runes")
        socket_count = len(entry.get("runes", []))
        socket_text = tr("items.runeword_socket_prefix", "{count}-socket ", count=socket_count) if socket_count else ""
        return tr("items.runeword_summary", "{runes} in {socket_text}{base_items}.", runes=runes, socket_text=socket_text, base_items=base_items)
    item_type_val = entry.get("item_type", "Item")
    base_item = entry.get("base_item", "Unknown base")
    lvl_req = entry.get("lvl_req", "0")
    return tr("items.item_summary", "{item_type} based on {base_item}. Level requirement {level}.", item_type=item_type_val, base_item=base_item, level=lvl_req)


def item_search_text(entry: Dict[str, Any], family: str) -> str:
    if family == "runeword":
        runes = " ".join(entry.get("runes", []))
        bases = " ".join(entry.get("base_items", []))
        props = " ".join(prop.get("resolved_text", "") for prop in entry.get("properties", []))
        return f"{entry.get('name', '')} {runes} {bases} {props}"
    props = " ".join(prop.get("resolved_text", "") for prop in entry.get("properties", []))
    drop_info = entry.get("drop_info") or {}
    return (
        f"{entry.get('display_name', '')} "
        f"{entry.get('base_item', '')} "
        f"{entry.get('item_type', '')} "
        f"{entry.get('set_name', '')} "
        f"{entry.get('raw_row', {}).get('set', '')} "
        f"{drop_info.get('drop_level', '')} {drop_info.get('label', '')} "
        f"{props}"
    )


def item_slug(entry: Dict[str, Any], family: str, title: str, used_paths: Dict[str, int]) -> str:
    raw_row = entry.get("raw_row") or {}
    if family == "runeword":
        canonical_name = str(raw_row.get("Name") or entry.get("id") or title).strip()
        disambiguator = str(raw_row.get("itype1") or (entry.get("base_items") or [""])[0] or "").strip()
    else:
        canonical_name = str(entry.get("id") or raw_row.get("index") or title).strip()
        disambiguator = str(raw_row.get("code") or raw_row.get("item") or entry.get("base_item") or entry.get("id") or "").strip()

    base_slug = slugify(canonical_name)
    candidate = base_slug
    if candidate in used_paths:
        if family in ("unique", "set"):
            disc = duplicate_item_discriminator(entry, family)
            if ":" in disc:
                disambiguator = disc
        dis_slug = slugify(disambiguator)
        if dis_slug:
            candidate = f"{base_slug}-{dis_slug}"
    root = candidate
    suffix = 2
    while candidate in used_paths:
        candidate = f"{root}-{suffix}"
        suffix += 1
    used_paths[candidate] = 1
    return candidate


def set_item_anchor(entry: Dict[str, Any]) -> str:
    raw_row = entry.get("raw_row") or {}
    set_key = str(raw_row.get("set") or "set").strip()
    item_key = str(entry.get("id") or raw_row.get("index") or entry.get("display_name") or entry.get("name") or "item").strip()
    return f"{slugify(set_key)}-{slugify(item_key)}"

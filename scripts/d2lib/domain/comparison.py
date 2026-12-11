"""Locale-neutral item comparison facts (wiki pipeline 2/6).

Mirrors the locale-neutral matching in :func:`d2lib.wiki.comparison.entries_match`
on top of the cached domain records, so a build can decide *what changed* once
per source pair and localize only the display.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def _sig_tuple(sig: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        sig["kind"],
        sig["code"],
        sig["param"],
        sig["min_val"],
        sig["max_val"],
        sig["resolved_text"],
        tuple(sig["numeric_values"]),
    )


def _entry_property_signatures(record: Dict[str, Any]) -> Tuple[Tuple[Any, ...], Tuple[Any, ...]]:
    main = tuple(_sig_tuple(sig) for sig in record.get("properties", []))
    partial = tuple(
        (
            ("partner", str(group.get("partner_id", "")).strip().lower())
            if group.get("partner_id")
            else int(group.get("count", 0) or 0),
            tuple(_sig_tuple(sig) for sig in group.get("properties", [])),
        )
        for group in (record.get("partial_set_bonuses") or [])
    )
    return main, partial


def _entry_rune_signatures(record: Dict[str, Any]) -> Tuple[Tuple[str, Tuple[Any, ...]], ...]:
    signatures = []
    for rune_entry in record.get("rune_properties", []) or []:
        socket_group = str(rune_entry.get("socket_group") or "").strip().lower()
        for sig in rune_entry.get("properties", []):
            # Structured ("struct") properties always carry a display value; only
            # text-kind fallbacks can resolve to empty text.
            if sig.get("kind") == "text" and not str(sig.get("resolved_text", "")).strip():
                continue
            signatures.append((socket_group, _sig_tuple(sig)))
    return tuple(sorted(signatures))


def _lower(values: List[str]) -> List[str]:
    return [str(v).strip().lower() for v in values]


def domain_entries_match(rec_new: Dict[str, Any], rec_old: Dict[str, Any], family: str) -> bool:
    """Locale-neutral "did this item change" check, mirroring ``entries_match``."""
    if family == "runeword":
        if _lower(rec_new.get("runes", [])) != _lower(rec_old.get("runes", [])):
            return False
        if _lower(rec_new.get("itype_codes", [])) != _lower(rec_old.get("itype_codes", [])):
            return False
        if str(rec_new.get("required_level", "")).strip() != str(rec_old.get("required_level", "")).strip():
            return False
    else:
        new_code = str(rec_new.get("base_code", "")).strip().lower()
        old_code = str(rec_old.get("base_code", "")).strip().lower()
        if new_code and old_code:
            if new_code != old_code:
                return False
            if str(rec_new.get("level_req", "")).strip() != str(rec_old.get("level_req", "")).strip():
                return False
            new_set = str(rec_new.get("set_id", "")).strip().lower()
            old_set = str(rec_old.get("set_id", "")).strip().lower()
            if (new_set or old_set) and new_set != old_set:
                return False
        else:
            # One or both base codes missing: still compare the comparable facts.
            if new_code != old_code:
                return False
            if str(rec_new.get("level_req", "")).strip() != str(rec_old.get("level_req", "")).strip():
                return False
            if str(rec_new.get("item_type_code", "")).strip().lower() != str(rec_old.get("item_type_code", "")).strip().lower():
                return False
            new_set = str(rec_new.get("set_id", "")).strip().lower()
            old_set = str(rec_old.get("set_id", "")).strip().lower()
            if (new_set or old_set) and new_set != old_set:
                return False

    if _entry_property_signatures(rec_new) != _entry_property_signatures(rec_old):
        return False
    if family == "runeword" and _entry_rune_signatures(rec_new) != _entry_rune_signatures(rec_old):
        return False
    return True


def domain_item_diff_state(rec_new: Dict[str, Any], rec_old: Optional[Dict[str, Any]], family: str) -> str:
    """Locale-neutral comparison state: added / modified / unchanged."""
    if rec_old is None:
        return "added"
    if domain_entries_match(rec_new, rec_old, family):
        return "unchanged"
    return "modified"

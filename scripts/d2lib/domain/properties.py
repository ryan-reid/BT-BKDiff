"""Pure, locale-neutral Business property collapsing and group fallback constants."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

MISSING_PROPERTY_GROUP_FALLBACKS: Dict[str, str] = {
    "gelid-affix5": "(Missing Affix 5 data)",
    "incendiary-affix5": "(Missing Affix 5 data)",
    "magnetic-affix5": "(Missing Affix 5 data)",
    "virulent-affix5": "(Missing Affix 5 data)",
    "breaching-affix5": "(Missing Affix 5 data)",
    "mystical-affix5": "(Missing Affix 5 data)",
    "roguesbow-affix1": "(Missing Rogue's Bow Affix 1 data)",
}
_MISSING_PROPERTY_GROUP_FALLBACKS = MISSING_PROPERTY_GROUP_FALLBACKS


def _parse_int_safe(raw: Any, default: int = 0) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


def collapse_raw_properties(
    raw_props: Sequence[Tuple[str, str, str, str]],
    *,
    preserve_slots: bool = False,
) -> List[Tuple[str, str, str, str]]:
    """Combine split poison modifier tuples (`pois-min`, `pois-max`, `pois-len`, `dmg-pois`) into unified `dmg-pois`."""
    entries = [
        (str(code or "").strip(), str(param or "").strip(), str(min_v or "").strip(), str(max_v or "").strip())
        for code, param, min_v, max_v in raw_props
    ]
    codes_lower = [c.lower() for c, _, _, _ in entries]
    has_min_max = "pois-min" in codes_lower or "pois-max" in codes_lower
    len_idx = next((idx for idx, c in enumerate(codes_lower) if c == "pois-len"), None)
    dmg_pois_idx = next((idx for idx, c in enumerate(codes_lower) if c == "dmg-pois"), None)

    if has_min_max and len_idx is not None:
        len_tuple = entries[len_idx]
        frames = _parse_int_safe(len_tuple[2] or len_tuple[3] or len_tuple[1], 0)
        if frames > 0:
            min_tuple = next((entries[i] for i, c in enumerate(codes_lower) if c == "pois-min"), None)
            max_tuple = next((entries[i] for i, c in enumerate(codes_lower) if c == "pois-max"), None)
            raw_min = (min_tuple[2] or min_tuple[3]) if min_tuple else (max_tuple[2] or max_tuple[3] if max_tuple else "0")
            raw_max = (max_tuple[3] or max_tuple[2]) if max_tuple else (min_tuple[3] or min_tuple[2] if min_tuple else raw_min)
            first_idx = min(i for i, c in enumerate(codes_lower) if c in {"pois-min", "pois-max", "pois-len"})
            collapsed: List[Tuple[str, str, str, str]] = []
            for idx, entry in enumerate(entries):
                if codes_lower[idx] in {"pois-min", "pois-max", "pois-len"}:
                    if idx == first_idx:
                        collapsed.append(("dmg-pois", str(frames), raw_min, raw_max))
                    elif preserve_slots:
                        collapsed.append(("", "", "", ""))
                else:
                    collapsed.append(entry)
            return collapsed

    if dmg_pois_idx is not None and len_idx is not None:
        dmg_entry = entries[dmg_pois_idx]
        if _parse_int_safe(dmg_entry[1], 0) <= 0:
            len_tuple = entries[len_idx]
            frames = _parse_int_safe(len_tuple[2] or len_tuple[3] or len_tuple[1], 0)
            if frames > 0:
                collapsed = []
                for idx, entry in enumerate(entries):
                    if idx == dmg_pois_idx:
                        collapsed.append((dmg_entry[0], str(frames), dmg_entry[2], dmg_entry[3]))
                    elif idx == len_idx:
                        if preserve_slots:
                            collapsed.append(("", "", "", ""))
                    else:
                        collapsed.append(entry)
                return collapsed

    return entries

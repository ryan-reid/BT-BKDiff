"""Pure, locale-neutral Business property collapsing and group fallback constants."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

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


def _normalized_bounds(entry: Tuple[str, str, str, str]) -> Tuple[str, str]:
    mn = entry[2] or entry[3]
    mx = entry[3] or entry[2]
    return mn, mx


def _is_fixed_int_entry(entry: Tuple[str, str, str, str]) -> Optional[str]:
    if entry[1]:
        return None
    mn, mx = _normalized_bounds(entry)
    if not mn or mn != mx:
        return None
    try:
        int(mn)
    except ValueError:
        return None
    return mn


def _fold_display_groups(
    entries: Sequence[Tuple[str, str, str, str]],
) -> List[Tuple[str, str, str, str]]:
    """Fold equal str/dex/vit/enr -> ``all-stats`` and fixed elemental min/max triplets."""
    cur = list(entries)

    # 1. Equal (str, dex, vit, enr) -> all-stats
    attr_codes = ("str", "dex", "vit", "enr")
    attr_indices: Dict[str, List[int]] = {c: [] for c in attr_codes}
    for idx, entry in enumerate(cur):
        c_low = entry[0].lower()
        if c_low in attr_indices and not entry[1]:
            attr_indices[c_low].append(idx)
    if all(len(attr_indices[c]) == 1 for c in attr_codes):
        idxs = [attr_indices[c][0] for c in attr_codes]
        bounds = [_normalized_bounds(cur[i]) for i in idxs]
        if bounds[0][0] and all(b == bounds[0] for b in bounds[1:]):
            first_idx = min(idxs)
            drop = set(idxs) - {first_idx}
            cur[first_idx] = ("all-stats", "", bounds[0][0], bounds[0][1])
            cur = [e for i, e in enumerate(cur) if i not in drop]

    # 2. Fixed fire-min + fire-max -> dmg-fire; ltng-min + ltng-max -> dmg-ltng
    for min_code, max_code, target_code in (
        ("fire-min", "fire-max", "dmg-fire"),
        ("ltng-min", "ltng-max", "dmg-ltng"),
    ):
        min_hits = [i for i, e in enumerate(cur) if e[0].lower() == min_code]
        max_hits = [i for i, e in enumerate(cur) if e[0].lower() == max_code]
        if len(min_hits) == 1 and len(max_hits) == 1:
            lo_val = _is_fixed_int_entry(cur[min_hits[0]])
            hi_val = _is_fixed_int_entry(cur[max_hits[0]])
            if lo_val is not None and hi_val is not None:
                first_idx = min(min_hits[0], max_hits[0])
                drop_idx = max(min_hits[0], max_hits[0])
                cur[first_idx] = (target_code, "", lo_val, hi_val)
                cur = [e for i, e in enumerate(cur) if i != drop_idx]

    # 3. Fixed cold-min + cold-max + cold-len -> dmg-cold
    cmin_hits = [i for i, e in enumerate(cur) if e[0].lower() == "cold-min"]
    cmax_hits = [i for i, e in enumerate(cur) if e[0].lower() == "cold-max"]
    clen_hits = [i for i, e in enumerate(cur) if e[0].lower() == "cold-len"]
    if len(cmin_hits) == 1 and len(cmax_hits) == 1 and len(clen_hits) == 1:
        cmin_v = _is_fixed_int_entry(cur[cmin_hits[0]])
        cmax_v = _is_fixed_int_entry(cur[cmax_hits[0]])
        clen_v = _is_fixed_int_entry(cur[clen_hits[0]])
        if cmin_v is not None and cmax_v is not None and clen_v is not None and _parse_int_safe(clen_v, 0) > 0:
            idxs = (cmin_hits[0], cmax_hits[0], clen_hits[0])
            first_idx = min(idxs)
            drop = set(idxs) - {first_idx}
            cur[first_idx] = ("dmg-cold", clen_v, cmin_v, cmax_v)
            cur = [e for i, e in enumerate(cur) if i not in drop]

    return cur


def collapse_raw_properties(
    raw_props: Sequence[Tuple[str, str, str, str]],
    *,
    preserve_slots: bool = False,
    fold_display_groups: Optional[bool] = None,
) -> List[Tuple[str, str, str, str]]:
    """Combine split poison tuples and, for display output, equal attributes and fixed elemental bounds."""
    should_fold = (not preserve_slots) if fold_display_groups is None else bool(fold_display_groups)
    entries = [
        (str(code or "").strip(), str(param or "").strip(), str(min_v or "").strip(), str(max_v or "").strip())
        for code, param, min_v, max_v in raw_props
    ]
    codes_lower = [c.lower() for c, _, _, _ in entries]
    has_min_max = "pois-min" in codes_lower or "pois-max" in codes_lower
    len_idx = next((idx for idx, c in enumerate(codes_lower) if c == "pois-len"), None)
    dmg_pois_idx = next((idx for idx, c in enumerate(codes_lower) if c == "dmg-pois"), None)

    result = entries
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
            result = collapsed
    elif dmg_pois_idx is not None and len_idx is not None:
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
                result = collapsed

    return _fold_display_groups(result) if should_fold else result

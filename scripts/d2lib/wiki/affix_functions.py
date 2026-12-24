from collections import Counter, defaultdict
from difflib import SequenceMatcher
from itertools import zip_longest
from typing import Any, Dict, Iterable, List, Optional, Tuple

from d2lib.models import PropertySignature
from d2lib.repository import resolve_canonical_string, resolve_localized_string
from d2lib.services.item_data import _CanonicalRepoView
from d2lib.services.references import ReferenceAnalyzerService
from d2lib.services.resolver import PropertyResolverService
from d2lib.utils import slugify


AFFIX_FUNCTIONS_SLUG = "affixes-by-function"
AUTOMAGIC_FUNCTIONS_SLUG = "automagic-by-function"

# Function views: pseudo-page slug -> (the card page it pairs with, source tables with row kind,
# anchor prefix). Automagic rows are neither prefix nor suffix, so their kind is empty.
FUNCTION_VIEWS: Dict[str, Tuple[str, Tuple[Tuple[str, str], ...], str]] = {
    AFFIX_FUNCTIONS_SLUG: ("affixes", (("magicprefix", "Prefix"), ("magicsuffix", "Suffix")), "affix-function"),
    AUTOMAGIC_FUNCTIONS_SLUG: ("automagic", (("automagic", ""),), "automagic-function"),
}
FUNCTION_VIEW_TITLES: Dict[str, Tuple[str, str, str]] = {
    AFFIX_FUNCTIONS_SLUG: (
        "Affixes by Function",
        "Browse spawnable prefixes and suffixes by effect, sorted by roll range.",
        "Affixes by Function effect prefix suffix affix level magicprefix magicsuffix",
    ),
    AUTOMAGIC_FUNCTIONS_SLUG: (
        "Automagic by Function",
        "Browse spawnable automatic modifiers by effect, sorted by roll range.",
        "Automagic by Function effect automatic modifier level automagic",
    ),
}

_ELEMENTAL_MERGE_PAIRS: Tuple[Tuple[frozenset[str], str, str], ...] = (
    (frozenset({"firemindam", "firemaxdam"}), "strModFireDamage", "Fire Damage"),
    (frozenset({"lightmindam", "lightmaxdam"}), "strModLightningDamage", "Lightning Damage"),
    (frozenset({"coldmindam", "coldmaxdam"}), "strModColdDamage", "Cold Damage"),
    (frozenset({"magicmindam", "magicmaxdam"}), "strModMagicDamage", "Magic Damage"),
    (frozenset({"poisonmindam", "poisonmaxdam"}), "strskill8", "Poison Damage"),
    (frozenset({"mindamage", "maxdamage"}), "strModMinDamage", "Damage"),
)


def insert_function_view_pages(pages: List[Dict[str, Any]], groups_by_view: Dict[str, List[Dict[str, Any]]]) -> None:
    """Insert each function-view pseudo page right after the card page it pairs with."""
    for view_slug, groups in groups_by_view.items():
        base_slug = FUNCTION_VIEWS[view_slug][0]
        base = next((page for page in pages if page["slug"] == base_slug), None)
        if base is None:
            continue
        title, description, search_text = FUNCTION_VIEW_TITLES[view_slug]
        pages.insert(pages.index(base) + 1, {
            "slug": view_slug,
            "title": title,
            "description": description,
            "sections": groups,
            "row_count": sum(len(group["rows"]) for group in groups),
            "source_tables": base["source_tables"],
            "search_text": search_text,
        })


def _prop_stats(prop: Dict[str, Any], resolver) -> frozenset[str]:
    stats = prop.get("stats") or ()
    if stats:
        return frozenset(str(st) for st in stats if st)
    code = str(prop.get("code", "")).lower()
    definition = resolver.properties.get(code, {})
    return frozenset({definition.get(f"stat{i}", "") for i in range(1, 8)} - {""}) or frozenset({code})


def _prop_label(prop: Dict[str, Any], resolver) -> str:
    label = str(prop.get("label") or "").strip()
    if label:
        return label
    text = str(prop.get("text") or "").strip()
    return resolver.label_from_template(text)


def _prop_sort_key(prop: Dict[str, Any], resolver) -> Tuple[str, Tuple[float, ...], str]:
    label = _prop_label(prop, resolver).casefold()
    numbers = tuple(float(v) for v in (prop.get("numeric_values") or ()))
    text = str(prop.get("text") or "").casefold()
    return label, numbers, text


def _function_title(sorted_details: Tuple[Dict[str, Any], ...], resolver) -> str:
    all_stats = frozenset(st for prop in sorted_details for st in _prop_stats(prop, resolver))
    suppress_stats: set[str] = set()
    if {"coldmindam", "coldmaxdam"} <= all_stats:
        suppress_stats.add("coldlength")
    if {"poisonmindam", "poisonmaxdam"} <= all_stats:
        suppress_stats.add("poisonlength")

    active_pairs = []
    for pair_stats, str_key, fallback_title in _ELEMENTAL_MERGE_PAIRS:
        if pair_stats <= all_stats:
            loc_tpl = resolve_localized_string(resolver.repo, str_key)
            merged_label = resolver.label_from_template(loc_tpl) if loc_tpl else fallback_title
            active_pairs.append((pair_stats, merged_label or fallback_title))

    labels: List[str] = []
    emitted_pairs: set[frozenset[str]] = set()
    for prop in sorted_details:
        p_stats = _prop_stats(prop, resolver)
        if suppress_stats and p_stats <= suppress_stats:
            continue
        matched_pair = next(((pair, mlabel) for pair, mlabel in active_pairs if p_stats & pair), None)
        if matched_pair is not None:
            pair, merged_label = matched_pair
            if pair not in emitted_pairs:
                emitted_pairs.add(pair)
                labels.append(merged_label)
            continue
        if prop.get("is_unknown"):
            labels.append(_prop_label(prop, resolver))
            continue
        label = _prop_label(prop, resolver)
        if label:
            labels.append(label)
    return " + ".join(dict.fromkeys(labels))


def _property_identity(tier, resolver) -> Tuple[Tuple[str, ...], Tuple[Tuple[str, str], ...]]:
    stats: set[str] = set()
    parameters: set[Tuple[str, str]] = set()
    codes = {
        str(prop.get("canonical_code") or str(prop["code"]).lower())
        for prop in tier.property_details
    }
    for prop in tier.property_details:
        code = str(prop.get("canonical_code") or str(prop["code"]).lower())
        if code == "pois-len" and "dmg-pois" in codes:
            continue
        if code == "cold-len" and ("dmg-cold" in codes or {"cold-min", "cold-max"} <= codes):
            continue
        stats.update(_prop_stats(prop, resolver))
        param_key = str(prop.get("parameter_key") or "").strip()
        if param_key:
            parameters.add((code, param_key))
    if {"coldmindam", "coldmaxdam"} <= stats:
        stats.discard("coldlength")
    if {"poisonmindam", "poisonmaxdam"} <= stats:
        stats.discard("poisonlength")
    return tuple(sorted(stats)), tuple(sorted(parameters))


def _canonical_resolver_for(resolver: Any) -> Optional[PropertyResolverService]:
    repo = getattr(resolver, "repo", None)
    if not getattr(repo, "canonical_strings", None):
        return None
    cached = getattr(resolver, "_canonical_resolver_cache", None)
    if cached is not None:
        return cached
    canon_repo = _CanonicalRepoView(repo)
    raw_groups = getattr(resolver, "property_groups", None)
    groups_list = list(raw_groups.values()) if isinstance(raw_groups, dict) else raw_groups
    canon_resolver = PropertyResolverService(canon_repo, property_groups=groups_list)
    try:
        setattr(resolver, "_canonical_resolver_cache", canon_resolver)
    except AttributeError:
        pass
    return canon_resolver


def _canon_prop_sort_key(prop: Dict[str, Any], canon_resolver: Optional[PropertyResolverService], fallback_resolver: Any) -> Tuple[str, Tuple[float, ...], str]:
    if canon_resolver is not None:
        code = str(prop.get("code") or "")
        param = str(prop.get("param") or "")
        min_v = str(prop.get("min_val") or "")
        max_v = str(prop.get("max_val") or "")
        canon_dto = canon_resolver.resolve_property(code, param, min_v, max_v)
        c_code = str(canon_dto.get("canonical_code") or code.lower())
        text = str(canon_dto.get("base_text") or canon_dto.get("resolved_text") or "") if c_code == "dmg-cold" else str(canon_dto.get("resolved_text") or "")
        label = (canon_dto.get("label") or canon_resolver.label_from_template(text)).casefold()
        numbers = tuple(float(v) for v in (prop.get("numeric_values") or ()))
        return label, numbers, text.casefold()
    return _prop_sort_key(prop, fallback_resolver)


def affix_function_groups(
    service: ReferenceAnalyzerService,
    *,
    canon_resolver: Optional[PropertyResolverService] = None,
    include_title_meta: bool = False,
    view_slug: str = AFFIX_FUNCTIONS_SLUG,
):
    _, tables, anchor_prefix = FUNCTION_VIEWS[view_slug]
    groups = defaultdict(list)
    resolver = service.resolver
    if canon_resolver is None:
        canon_resolver = _canonical_resolver_for(resolver)
    for table, kind in tables:
        for raw_key, (name, tiers) in service.affix_groups(table).items():
            canon_name = resolve_canonical_string(resolver.repo, raw_key) if canon_resolver is not None else ""
            if not canon_name:
                canon_name = name
            for tier in tiers:
                if not tier.spawnable:
                    continue
                sorted_details = tuple(sorted(
                    tier.property_details,
                    key=lambda p: _canon_prop_sort_key(p, canon_resolver, resolver),
                ))
                roll_ranges = tuple(prop["text"] for prop in sorted_details)
                roll_numbers = tuple(tuple(float(v) for v in (prop.get("numeric_values") or ())) for prop in sorted_details)
                title = _function_title(sorted_details, resolver)
                if canon_resolver is not None:
                    canon_details = tuple(
                        {
                            **p,
                            **canon_resolver.resolve_property(
                                str(p.get("code") or ""),
                                str(p.get("param") or ""),
                                str(p.get("min_val") or ""),
                                str(p.get("max_val") or ""),
                            ),
                            "text": (
                                canon_resolver.resolve_property(
                                    str(p.get("code") or ""),
                                    str(p.get("param") or ""),
                                    str(p.get("min_val") or ""),
                                    str(p.get("max_val") or ""),
                                ).get("resolved_text")
                                or p.get("text", "")
                            ),
                        }
                        for p in sorted_details
                    )
                    canon_title = _function_title(canon_details, canon_resolver)
                else:
                    canon_title = title
                identity = _property_identity(tier, resolver)
                excludes_map = getattr(tier, "excludes", None) or {}
                excludes = list(excludes_map.values()) if excludes_map else []
                groups[title, identity].append({
                    "level": tier.identity["level"],
                    "roll_ranges": roll_ranges,
                    "_roll_numbers": roll_numbers,
                    "_canon_name": canon_name,
                    "_canon_title": canon_title,
                    "kind": kind,
                    "name": name,
                    "item_types": tier.item_types,
                    "excludes": excludes,
                    "can_roll_on_rares": tier.can_roll_on_rares,
                })

    def sort_key(row):
        level = row["level"]
        return (
            row["_roll_numbers"],
            not level.isdecimal(),
            int(level) if level.isdecimal() else 0,
            row["_canon_name"].casefold(),
            row["kind"],
            tuple(row["item_types"]),
        )

    title_counts = Counter(title for title, _ in groups)
    contexts = {
        identity: " / ".join(dict.fromkeys(
            resolver.skill_tab_classes[param]
            for code, param in identity[1]
            if code == "skilltab" and param in resolver.skill_tab_classes
        ))
        for _, identity in groups
    }
    unqualified_counts = Counter(title for title, identity in groups if not contexts[identity])
    active_canon_resolver = canon_resolver or resolver
    canon_contexts = {
        identity: " / ".join(dict.fromkeys(
            active_canon_resolver.skill_tab_classes[param]
            for code, param in identity[1]
            if code == "skilltab" and param in active_canon_resolver.skill_tab_classes
        ))
        for _, identity in groups
    }
    canon_title_counts = Counter(rows[0]["_canon_title"] for rows in groups.values() if rows)
    canon_unqualified_counts = Counter(
        rows[0]["_canon_title"]
        for (_, identity), rows in groups.items()
        if rows and not canon_contexts[identity]
    )
    def _anchor_for_identity(identity_key: Tuple[Tuple[str, ...], Tuple[Tuple[str, str], ...]]) -> str:
        stats_tuple, params_tuple = identity_key
        parts = [*stats_tuple, *(f"{code}-{param}" for code, param in params_tuple)]
        return f"{anchor_prefix}-{slugify(' '.join(parts))}"

    anchors_by_identity: Dict[Tuple[Tuple[str, ...], Tuple[Tuple[str, str], ...]], str] = {}
    used_anchors: Dict[str, int] = {}
    for _, identity in sorted(groups.keys(), key=lambda pair: pair[1]):
        if identity in anchors_by_identity:
            continue
        base_anchor = _anchor_for_identity(identity)
        count = used_anchors.get(base_anchor, 0) + 1
        used_anchors[base_anchor] = count
        anchors_by_identity[identity] = base_anchor if count == 1 else f"{base_anchor}-{count}"

    result_with_keys: List[Tuple[Tuple[str, str], Dict[str, Any]]] = []
    for (title, identity), rows in groups.items():
        canon_title = rows[0]["_canon_title"] if rows else title
        base_title = title
        ctx = contexts[identity]
        stats, parameters = identity
        detail = ", ".join([*stats, *(f"{code} {param}" for code, param in parameters)])
        if title_counts[title] > 1:
            if ctx:
                title = f"{title} {ctx}"
            elif unqualified_counts[title] > 1:
                title = f"{title} ({detail})"
        if canon_title_counts[canon_title] > 1:
            if canon_contexts[identity]:
                canon_title = f"{canon_title} {canon_contexts[identity]}"
            elif canon_unqualified_counts[canon_title] > 1:
                canon_title = f"{canon_title} ({detail})"
        sorted_rows = [
            {k: v for k, v in row.items() if k not in {"_roll_numbers", "_canon_name", "_canon_title"}}
            for row in sorted(rows, key=sort_key)
        ]
        anchor = anchors_by_identity[identity]
        group_dict: Dict[str, Any] = {"title": title, "anchor": anchor, "rows": sorted_rows}
        if include_title_meta:
            group_dict["_base_title"] = base_title
            group_dict["_context"] = ctx
            group_dict["_detail"] = detail
        result_with_keys.append((
            (canon_title.casefold(), anchor),
            group_dict,
        ))
    return [group for _, group in sorted(result_with_keys, key=lambda pair: pair[0])]


def _affix_tier_match(old, new) -> int:
    if (
        "property_signatures" in old
        and "property_signatures" in new
        and "setting_signatures" in old
        and "setting_signatures" in new
    ):
        if (
            old["property_signatures"] == new["property_signatures"]
            and old["setting_signatures"] == new["setting_signatures"]
        ):
            return 100
    elif old["settings"] == new["settings"] and old["properties"] == new["properties"]:
        return 100

    before, after = old["identity"], new["identity"]
    old_types, new_types = set(before["itype"]), set(after["itype"])
    same_types = bool(old_types and old_types == new_types)
    type_overlap = bool(old_types & new_types)
    property_overlap = bool(set(before["properties"]) & set(after["properties"]))
    same = {field for field, value in before.items() if value and value == after[field]}
    if not (
        ("level" in same and (type_overlap or "group" in same))
        or (same_types and ("levelreq" in same or "group" in same or property_overlap))
        or ({"level", "version"} <= same and property_overlap)
    ):
        return 0

    return (
        10 * same_types + 7 * ("level" in same) + 5 * ("version" in same)
        + 4 * ("group" in same) + 3 * type_overlap + 3 * ("levelreq" in same)
        + 2 * property_overlap + len(same & {"class", "etype", "spawnable"})
    )


def affix_card_contexts(entry: Dict[str, Any], t=None) -> List[Dict[str, Any]]:
    def _visible_settings(roll):
        entries = roll.get("setting_entries")
        if entries:
            return [text for key, text in entries if key not in {"group", "version"}]
        return [
            setting for setting in roll.get("settings", ())
            if not setting.startswith(("Group ", "Version "))
        ]

    def _visible_setting_sigs(roll):
        raw = roll.get("setting_signatures")
        if not raw:
            return None
        return [tuple(sig) for sig in raw if sig and sig[0] not in {"group", "version"}]

    def _align_rows(old_values, new_values, old_sigs, new_sigs, match_key_fn):
        old_keys = [match_key_fn(sig) for sig in old_sigs]
        new_keys = [match_key_fn(sig) for sig in new_sigs]
        rows = []
        for _, old_start, old_end, new_start, new_end in SequenceMatcher(None, old_keys, new_keys).get_opcodes():
            for (o_txt, o_sig), (n_txt, n_sig) in zip_longest(
                zip(old_values[old_start:old_end], old_sigs[old_start:old_end]),
                zip(new_values[new_start:new_end], new_sigs[new_start:new_end]),
                fillvalue=("", ()),
            ):
                if o_txt and n_txt:
                    status = "same" if o_sig == n_sig else "changed"
                elif n_txt:
                    status = "added"
                elif o_txt:
                    status = "removed"
                else:
                    status = "same"
                rows.append({"old": o_txt, "new": n_txt, "status": status})
        return rows

    def comparison_rows(old_roll, new_roll, field):
        old_values, new_values = old_roll.get(field, ()), new_roll.get(field, ())
        if field == "settings":
            old_values, new_values = _visible_settings(old_roll), _visible_settings(new_roll)
            old_sigs = _visible_setting_sigs(old_roll) if old_roll else []
            new_sigs = _visible_setting_sigs(new_roll) if new_roll else []
            if (
                (old_roll.get("setting_signatures") is not None or new_roll.get("setting_signatures") is not None)
                and (not old_roll or (old_sigs is not None and len(old_sigs) == len(old_values)))
                and (not new_roll or (new_sigs is not None and len(new_sigs) == len(new_values)))
            ):
                return _align_rows(
                    old_values,
                    new_values,
                    old_sigs or [],
                    new_sigs or [],
                    lambda sig: sig[0] if sig else "",
                )
        elif field == "properties":
            old_raw_sigs = old_roll.get("property_signatures")
            new_raw_sigs = new_roll.get("property_signatures")
            old_sigs = [PropertySignature.from_dict(sig) for sig in old_raw_sigs] if old_raw_sigs is not None else []
            new_sigs = [PropertySignature.from_dict(sig) for sig in new_raw_sigs] if new_raw_sigs is not None else []
            if (
                (old_raw_sigs is not None or new_raw_sigs is not None)
                and (not old_roll or (old_raw_sigs is not None and len(old_sigs) == len(old_values)))
                and (not new_roll or (new_raw_sigs is not None and len(new_sigs) == len(new_values)))
            ):
                return _align_rows(
                    old_values,
                    new_values,
                    old_sigs,
                    new_sigs,
                    lambda sig: sig.identity,
                )

        rows = []
        for _, old_start, old_end, new_start, new_end in SequenceMatcher(None, old_values, new_values).get_opcodes():
            for old, new in zip_longest(old_values[old_start:old_end], new_values[new_start:new_end], fillvalue=""):
                status = "same" if old == new else "changed" if old and new else "added" if new else "removed"
                rows.append({"old": old, "new": new, "status": status})
        return rows

    def item_type_codes(rolls):
        return "|".join(sorted({code for roll in rolls for code in roll.get("item_types", {})}))

    cards = []
    for old_roll, new_roll in _affix_roll_pairs(entry["old"], entry["new"]):
        status = (
            "Added" if not old_roll else "Removed" if not new_roll
            else "Unchanged" if _affix_tier_match(old_roll, new_roll) == 100 else "Changed"
        )
        rolls = (old_roll, new_roll)
        cards.append({
            "title": entry["label"],
            "summary": t("status." + status.lower()) if t else status,
            "status": status.lower(),
            "search_text": " ".join([
                entry["label"], status,
                *(value for roll in rolls for field in ("settings", "properties") for value in roll.get(field, ())),
            ]),
            "card_quality": "magic",
            "item_type": item_type_codes(rolls),
            "affix_spawnable": bool(new_roll.get("spawnable") or old_roll.get("spawnable")),
            "rare_item_types": item_type_codes([new_roll]) if new_roll.get("can_roll_on_rares") else None,
            "stat_rows": comparison_rows(old_roll, new_roll, "settings"),
            "property_rows": comparison_rows(old_roll, new_roll, "properties"),
        })
    return cards


def _affix_roll_pairs(old, new):
    if len(old) <= 1 and len(new) <= 1:
        return [(old[0] if old else {}, new[0] if new else {})]

    candidates = sorted(
        (-score, old_index, new_index)
        for old_index, old_roll in enumerate(old)
        for new_index, new_roll in enumerate(new)
        if (score := _affix_tier_match(old_roll, new_roll))
    )
    matches = {}
    used_old = set()
    for _, old_index, new_index in candidates:
        if old_index not in used_old and new_index not in matches:
            matches[new_index] = old[old_index]
            used_old.add(old_index)
    pairs = [(matches.get(index, {}), roll) for index, roll in enumerate(new)]
    pairs.extend((roll, {}) for index, roll in enumerate(old) if index not in used_old)

    return pairs

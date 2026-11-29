from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from d2lib.repository import resolve_canonical_string, resolve_localized_string
from d2lib.services.references import ReferenceAnalyzerService
from d2lib.services.resolver import PropertyResolverService
from d2lib.utils import slugify


AFFIX_FUNCTIONS_SLUG = "affixes-by-function"

_ELEMENTAL_MERGE_PAIRS: Tuple[Tuple[frozenset[str], str, str], ...] = (
    (frozenset({"firemindam", "firemaxdam"}), "strModFireDamage", "Fire Damage"),
    (frozenset({"lightmindam", "lightmaxdam"}), "strModLightningDamage", "Lightning Damage"),
    (frozenset({"coldmindam", "coldmaxdam"}), "strModColdDamage", "Cold Damage"),
    (frozenset({"magicmindam", "magicmaxdam"}), "strModMagicDamage", "Magic Damage"),
    (frozenset({"poisonmindam", "poisonmaxdam"}), "strskill8", "Poison Damage"),
    (frozenset({"mindamage", "maxdamage"}), "strModMinDamage", "Damage"),
)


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


class _CanonicalRepoView:
    """Lightweight read-only view exposing canonical enUS strings from an existing repo."""

    def __init__(self, repo: Any) -> None:
        self._repo = repo
        self.mpq_path = getattr(repo, "mpq_path", "")
        self.strings = dict(getattr(repo, "canonical_strings", None) or {})
        self.canonical_strings = self.strings

    def get_excel_table(self, table_name: str) -> List[Dict[str, str]]:
        return self._repo.get_excel_table(table_name)

    def get_string(self, key: str) -> str:
        if not key:
            return ""
        getter = getattr(self._repo, "get_canonical_string", None)
        if callable(getter):
            val = getter(key)
            if val:
                return val
        return self._repo.get_string(key)

    def get_canonical_string(self, key: str) -> str:
        return self.get_string(key)

    def load_tsv(self, file_path: str) -> List[Dict[str, str]]:
        loader = getattr(self._repo, "load_tsv", None)
        return loader(file_path) if callable(loader) else []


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


def affix_function_groups(service: ReferenceAnalyzerService):
    groups = defaultdict(list)
    resolver = service.resolver
    canon_resolver = _canonical_resolver_for(resolver)
    for table, kind in (("magicprefix", "Prefix"), ("magicsuffix", "Suffix")):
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
                excludes = f"Excludes · {', '.join(excludes_map.values())}" if excludes_map else ""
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
        return f"affix-function-{slugify(' '.join(parts))}"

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
        if title_counts[title] > 1:
            if contexts[identity]:
                title = f"{title} {contexts[identity]}"
            elif unqualified_counts[title] > 1:
                stats, parameters = identity
                detail = ", ".join([*stats, *(f"{code} {param}" for code, param in parameters)])
                title = f"{title} ({detail})"
        if canon_title_counts[canon_title] > 1:
            if canon_contexts[identity]:
                canon_title = f"{canon_title} {canon_contexts[identity]}"
            elif canon_unqualified_counts[canon_title] > 1:
                stats, parameters = identity
                detail = ", ".join([*stats, *(f"{code} {param}" for code, param in parameters)])
                canon_title = f"{canon_title} ({detail})"
        sorted_rows = [
            {k: v for k, v in row.items() if k not in {"_roll_numbers", "_canon_name", "_canon_title"}}
            for row in sorted(rows, key=sort_key)
        ]
        anchor = anchors_by_identity[identity]
        result_with_keys.append((
            (canon_title.casefold(), anchor),
            {"title": title, "anchor": anchor, "rows": sorted_rows},
        ))
    return [group for _, group in sorted(result_with_keys, key=lambda pair: pair[0])]

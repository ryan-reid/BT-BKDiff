"""Render historical data through today's analyzers, with no gameplay fallback.

Produces locale-neutral ``schema_version: 2`` structured revision payloads plus a
deduplicated ``string_specs`` catalog so git traversal, historical reconstruction,
and diffing execute once per build and each locale resolves strings only.
"""
from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.bases import parse_base_item_row
from d2lib.data.history import (
    HistoricalRepository,
    PRESENTATION_TABLES,
    load_history_name_keys,
    load_presentation_fallback_tables,
)
from d2lib.domain.bases import analyze_base_item
from d2lib.domain.history import (
    build_availability_diff,
    collect_shared_set_bonus_specs,
    comparison_has_changes,
    digest,
)
from d2lib.repository import resolve_localized_string
from d2lib.services.base import socket_slot_labels
from d2lib.services.item_data import _CanonicalRepoView
from d2lib.services.item_types import ItemTypeTaxonomy
from d2lib.services.items import BaseItemAnalyzerService, ItemAnalyzerService
from d2lib.services.misc import MiscAnalyzerService
from d2lib.services.resolver import (
    PropertyResolverService,
    load_property_groups,
    resolve_property_sequence,
)
from d2lib.utils import slugify
from d2lib.wiki.comparison import (
    _prop_match_param,
    base_item_comparison_context,
    gem_rune_comparison_context,
    item_comparison_context,
    runeword_compare_rows,
)
from d2lib.wiki.history import (
    PRIMARY,
    Snapshot,
    disambiguated_table_keys,
    item_history,
    load_recent_table,
)
from d2lib.wiki.item_helpers import item_title

HISTORY_REVISION_SCHEMA_VERSION = 2

_SLOT_FALLBACK_LABELS: Dict[str, str] = {
    "weapon": "Weapons",
    "helm": "Armor/Helms",
    "shield": "Shields",
}


@dataclass
class HistoryAnalysisBundle:
    """Locale-neutral revision payloads and string localization recipes."""

    source_revision: str
    new_label: str
    revisions_by_identity: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    string_specs: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    targets_meta: Dict[str, Tuple[str, str]] = field(default_factory=dict)


def _hist_key(spec: Mapping[str, Any]) -> str:
    payload = json.dumps(spec, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return f"hist:{hashlib.sha1(payload.encode('utf-8')).hexdigest()[:12]}"


def _register_spec(specs: Dict[str, Dict[str, Any]], spec: Dict[str, Any]) -> str:
    fallback = str(spec.get("fallback") or "")
    # Canonical key excludes fallback prose only when not strictly needed? Including
    # spec content guarantees unique keys for distinct localization recipes.
    key = _hist_key(spec)
    if key not in specs:
        specs[key] = spec
    elif fallback and not specs[key].get("fallback"):
        specs[key] = dict(specs[key], fallback=fallback)
    return key


def _canonical_repo(repo: Any) -> Any:
    if repo is None:
        return None
    locale = str(getattr(repo, "locale", "enUS") or "enUS")
    if locale != "enUS" and getattr(repo, "canonical_strings", None):
        return _CanonicalRepoView(repo)
    return repo


def _prop_spec(prop: Mapping[str, Any], fallback: str = "") -> Dict[str, Any]:
    text = str(fallback or prop.get("resolved_text") or "").strip()
    shared_meta = prop.get("_hist_shared_spec")
    if isinstance(shared_meta, Mapping):
        inner = {
            "kind": "prop",
            "code": str(shared_meta.get("code") or ""),
            "param": str(shared_meta.get("param") or ""),
            "min": str(shared_meta.get("min_val") or ""),
            "max": str(shared_meta.get("max_val") or ""),
            "fallback": str(shared_meta.get("inner_fallback") or ""),
        }
        return {
            "kind": "shared_set",
            "mode": str(shared_meta.get("mode") or "pieces"),
            "count": int(shared_meta.get("count") or 0),
            "prop": inner,
            "fallback": text,
        }
    return {
        "kind": "prop",
        "code": str(prop.get("code") or ""),
        "param": str(prop.get("param") or ""),
        "min": str(prop.get("min_val") or ""),
        "max": str(prop.get("max_val") or ""),
        "fallback": text,
    }


def _extract_source_sequence(source_row: Mapping[str, Any], prefix: str, count: int) -> List[str]:
    values: List[str] = []
    for idx in range(1, count + 1):
        val = str(source_row.get(f"{prefix}{idx}", "") or "").strip()
        if val and val != "xxx":
            values.append(val)
    return values


def _property_spec_occurrence_map(entry: Mapping[str, Any]) -> Dict[Tuple[str, str, int], Dict[str, Any]]:
    occurrences: Dict[Tuple[str, str], int] = {}
    specs: Dict[Tuple[str, str, int], Dict[str, Any]] = {}

    for prop in entry.get("properties", []) or []:
        code = str(prop.get("code", "")).strip() or "unknown"
        param = _prop_match_param(prop)
        base_key = (code, param)
        occurrences[base_key] = occurrences.get(base_key, 0) + 1
        resolved = str(prop.get("resolved_text", "")).strip()
        specs[(code, param, occurrences[base_key])] = _prop_spec(prop, resolved)

    for partial in entry.get("partial_set_properties", []) or []:
        count = int(partial.get("count", 0) or 0)
        partner_id = str(partial.get("partner_id") or "").strip()
        partner_name = str(partial.get("partner_name") or partner_id).strip()
        for prop in partial.get("properties", []) or []:
            code = str(prop.get("code", "")).strip() or "unknown"
            param = _prop_match_param(prop)
            resolved = str(prop.get("resolved_text", "")).strip()
            inner = _prop_spec(prop, resolved)
            if partner_id:
                code_key = f"partial-item-{slugify(partner_id)}-{code}"
                fallback = f"{resolved} (With {partner_name})"
                spec: Dict[str, Any] = {
                    "kind": "partial_partner",
                    "prop": inner,
                    "partner_key": partner_id,
                    "partner_fallback": partner_name,
                    "fallback": fallback,
                }
            else:
                code_key = f"partial-{count}-{code}"
                fallback = f"{resolved} (With {count} Items)"
                spec = {
                    "kind": "partial_items",
                    "prop": inner,
                    "count": count,
                    "fallback": fallback,
                }
            base_key = (code_key, param)
            occurrences[base_key] = occurrences.get(base_key, 0) + 1
            specs[(code_key, param, occurrences[base_key])] = spec

    return specs


def _rune_property_spec_occurrence_map(entry: Mapping[str, Any]) -> Dict[Tuple[str, str, int], Dict[str, Any]]:
    occurrences: Dict[Tuple[str, str], int] = {}
    specs: Dict[Tuple[str, str, int], Dict[str, Any]] = {}
    for rune_entry in entry.get("rune_properties", []) or []:
        socket_group = str(rune_entry.get("socket_group") or "").strip().lower()
        slot_label = str(rune_entry.get("slot_label") or "").strip()
        for prop in rune_entry.get("properties", []) or []:
            code = str(prop.get("code", "")).strip() or "unknown"
            param = _prop_match_param(prop)
            text = str(prop.get("resolved_text", "")).strip()
            if not text:
                continue
            code_key = f"{socket_group}:{code}" if socket_group else code
            display_text = f"{slot_label}: {text}" if socket_group and slot_label else text
            base_key = (code_key, param)
            occurrences[base_key] = occurrences.get(base_key, 0) + 1
            inner = _prop_spec(prop, text)
            if socket_group and slot_label:
                specs[(code_key, param, occurrences[base_key])] = {
                    "kind": "rune_slot_prop",
                    "slot_key": socket_group,
                    "prop": inner,
                    "fallback": display_text,
                }
            else:
                specs[(code_key, param, occurrences[base_key])] = inner
    return specs


def with_shared_set_bonuses(entry, sets, resolver, t=None, *, include_hist_meta: bool = False):
    """Keep shared bonuses visible when they are the reason for a revision."""
    props = list(entry.get("properties", []))
    for spec in collect_shared_set_bonus_specs(entry, sets):
        prop = resolver.resolve_property(spec["code"], spec["param"], spec["min_val"], spec["max_val"])
        inner_text = str(prop.get("resolved_text") or "")
        if spec["kind"] == "pieces":
            text = (
                t("history.shared_set_bonus_pieces", count=spec["count"], text=inner_text)
                if t is not None
                else f"Shared set bonus ({spec['count']} pieces): {inner_text}"
            )
        else:
            text = (
                t("history.shared_set_bonus_full", text=inner_text)
                if t is not None
                else f"Shared set bonus (full set): {inner_text}"
            )
        enriched = dict(prop, code=f"shared-{spec['slot_key']}", resolved_text=text)
        if include_hist_meta:
            enriched["_hist_shared_spec"] = {
                "mode": spec["kind"],
                "count": int(spec["count"]),
                "code": spec["code"],
                "param": spec["param"],
                "min_val": spec["min_val"],
                "max_val": spec["max_val"],
                "inner_fallback": inner_text,
            }
        props.append(enriched)
    return dict(entry, properties=props)


def availability_rows(current, baseline, current_present=True, baseline_present=True, t=None):
    def tr(key, fallback):
        return t(key) if t is not None else fallback

    yes_label = tr("common.yes", "Yes")
    no_label = tr("common.no", "No")
    not_specified_label = tr("history.avail.not_specified", "Not specified")
    present_label = tr("history.avail.present", "Present")
    not_present_label = tr("history.avail.not_present", "Not present")

    def _format(kind, raw):
        if kind == "present":
            return present_label
        if kind == "not_present":
            return not_present_label
        if kind == "missing":
            return "—"
        if kind == "unspecified":
            return not_specified_label
        if kind == "bool_yes":
            return yes_label
        if kind == "bool_no":
            return no_label
        return raw

    return [
        {
            "label": tr(row["i18n_key"], row["fallback_label"]),
            "old": _format(row["old_kind"], row["old_raw"]),
            "new": _format(row["new_kind"], row["new_raw"]),
            "status": row["status"],
        }
        for row in build_availability_diff(
            current,
            baseline,
            current_present=current_present,
            baseline_present=baseline_present,
        )
    ]


def compare_entries(entry, old_entry, family, t=None):
    if family == "misc":
        return gem_rune_comparison_context(entry, old_entry)
    if family == "base":
        return base_item_comparison_context(entry, old_entry)
    comparison = item_comparison_context(entry, family, old_entry, t=t)
    if family == "runeword":
        comparison["property_rows"] = runeword_compare_rows(entry, old_entry, t=t)
    return comparison


def analyze_revision(
    tables,
    strings,
    identity,
    canonical,
    context=None,
    property_groups=None,
    locale="enUS",
    canonical_strings=None,
    t=None,
    *,
    include_hist_meta: bool = False,
):
    matches = [
        (table, row)
        for table, (family, key) in PRIMARY.items()
        for row_key, row in disambiguated_table_keys(table, tables.get(table, []), key)
        if row.get(key)
        and row_key
        and row_key.lower() not in ("expansion", "null")
        and canonical(f"{family}:{row_key}") == identity
    ]

    def get_services():
        if context is not None:
            return context[1:]
        return _revision_services(tables, strings, property_groups, locale, canonical_strings)

    return _analyze_revision(
        matches,
        identity,
        get_services,
        t=t,
        include_hist_meta=include_hist_meta,
    )


def _revision_services(tables, strings, property_groups, locale, canonical_strings):
    # Keep the snapshot's table schema checks. History collection already ran
    # the item fingerprint validations and recorded any coverage gaps.
    Snapshot(tables)
    repo = HistoricalRepository(tables, strings, locale=locale, canonical_strings=canonical_strings)
    resolver = PropertyResolverService(repo, property_groups)
    return ItemAnalyzerService(repo, resolver), BaseItemAnalyzerService(repo, resolver), MiscAnalyzerService(repo, resolver)


def _dedupe_mod_groups_for_summary(
    mod_groups: Sequence[Any],
    base_service: BaseItemAnalyzerService,
) -> List[List[List[str]]]:
    resolver = base_service.resolver
    if resolver is None or not mod_groups:
        return []
    result: List[List[List[str]]] = []
    seen: set[str] = set()
    for mods in mod_groups:
        parts: List[str] = []
        for code, param, min_v, max_v in mods:
            res = resolver.resolve_property(code, param, min_v, max_v)
            stat_text = str(res.get("resolved_text", "") or "").strip()
            if stat_text:
                parts.append(stat_text)
        combined = " / ".join(parts)
        if combined and combined not in seen:
            result.append([list(mod) for mod in mods])
            seen.add(combined)
    return result


def _capture_base_mod_groups(entry: Dict[str, Any], base_service: BaseItemAnalyzerService, row: Dict[str, str]) -> None:
    parsed = parse_base_item_row(row)
    if parsed is None:
        return
    analysis = analyze_base_item(
        parsed,
        "",
        base_service._tables,
        item_types_by_code=base_service._item_types_by_code,
        automagic_by_group=base_service._automagic_by_group,
    )
    entry["_hist_inherent_mods"] = [[list(mod) for mod in grp] for grp in analysis.inherent_mods]
    entry["_hist_auto_prefix_mods"] = _dedupe_mod_groups_for_summary(analysis.auto_prefix_collapsed_mods, base_service)
    entry["_hist_quality_bonus_mods"] = _dedupe_mod_groups_for_summary(analysis.quality_bonus_collapsed_mods, base_service)


def _capture_misc_socket_props(entry: Dict[str, Any], misc_service: MiscAnalyzerService, row: Dict[str, str]) -> None:
    code = str(row.get("code") or "").strip()
    if not code:
        return
    gem_row = None
    for candidate in misc_service._tables.gems:
        if str(candidate.code or "").strip() == code:
            gem_row = candidate
            break
    if gem_row is None:
        return
    entry["_hist_socket_raw_props"] = {
        "weapon": [list(p) for p in gem_row.weapon_mods],
        "helm": [list(p) for p in gem_row.helm_mods],
        "shield": [list(p) for p in gem_row.shield_mods],
    }


def _analyze_revision(matches, identity, get_services, t=None, *, include_hist_meta: bool = False):
    def tr(key, fallback, **kwargs):
        return t(key, **kwargs) if t is not None else (fallback.format(**kwargs) if kwargs else fallback)

    if not matches:
        res: Dict[str, Any] = {
            "status": "absent",
            "reason": tr("history.reason.absent", "This item is not present in this source revision."),
        }
        if include_hist_meta:
            res["reason_key"] = "history.reason.absent"
            res["reason_args"] = {}
        return res
    if len(matches) != 1:
        res = {
            "status": "unavailable",
            "reason": tr("history.reason.duplicate", "This revision contains duplicate item identities."),
        }
        if include_hist_meta:
            res["reason_key"] = "history.reason.duplicate"
            res["reason_args"] = {}
        return res
    table, row = matches[0]
    try:
        service, base_service, misc_service = get_services()
        if table == "misc":
            entry = misc_service.analyze_row(row)
            if entry is None:
                res = {
                    "status": "unavailable",
                    "reason": tr("history.reason.misc_unsurfaced", "This misc item is not surfaced in the comparison."),
                }
                if include_hist_meta:
                    res["reason_key"] = "history.reason.misc_unsurfaced"
                    res["reason_args"] = {}
                return res
            if include_hist_meta:
                _capture_misc_socket_props(entry, misc_service, row)
        elif identity.startswith("base:"):
            entry = base_service._analyze_item(row, "")
            if include_hist_meta:
                _capture_base_mod_groups(entry, base_service, row)
        else:
            method = {
                "uniqueitems": service.analyze_unique,
                "setitems": service.analyze_set_item,
                "runes": service.analyze_runeword,
            }[table]
            entry = method(row)
            if table == "setitems":
                entry = with_shared_set_bonuses(
                    entry,
                    service.sets,
                    service.resolver,
                    t=t,
                    include_hist_meta=include_hist_meta,
                )
            if table in ("uniqueitems", "setitems"):
                code = row.get("code" if table == "uniqueitems" else "item")
                base = service.weapons.get(code) or service.armor.get(code) or service.misc.get(code)
                if base:
                    entry["history_base"] = base_service._analyze_item(base, "")
                    if include_hist_meta:
                        _capture_base_mod_groups(entry["history_base"], base_service, base)
        return {"status": "available", "entry": entry, "source_row": row}
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        err_text = str(exc)
        res = {
            "status": "unavailable",
            "reason": tr(
                "history.reason.reconstruct_failed",
                "Stats cannot be reconstructed for this revision: {error}",
                error=err_text,
            ),
        }
        if include_hist_meta:
            res["reason_key"] = "history.reason.reconstruct_failed"
            res["reason_args"] = {"error": err_text}
        return res


def _stat_value_spec(
    stat_key: str,
    entry: Optional[Mapping[str, Any]],
    source_row: Optional[Mapping[str, Any]],
    family: str,
    fallback: str,
) -> Optional[Dict[str, Any]]:
    if not fallback or not entry:
        return None
    src = source_row or {}
    if stat_key == "base_item":
        code = str(src.get("code" if family == "unique" else "item") or src.get("code") or src.get("item") or "").strip()
        if code:
            return {"kind": "base_code", "code": code, "fallback": fallback}
    elif stat_key == "item_type":
        type_code = str(entry.get("item_type_code") or "").strip()
        if type_code:
            return {"kind": "type_code", "code": type_code, "fallback": fallback}
    elif stat_key == "set":
        set_id = str(src.get("set") or "").strip()
        if set_id:
            return {"kind": "set_id", "set_id": set_id, "fallback": fallback}
    elif stat_key == "runes":
        codes = _extract_source_sequence(src, "Rune", 6)
        if codes:
            return {"kind": "rune_list", "codes": codes, "fallback": fallback}
    elif stat_key == "base_items":
        codes = _extract_source_sequence(src, "itype", 6)
        if codes:
            return {"kind": "type_list", "codes": codes, "fallback": fallback}
    return None


def _base_prop_group_specs(entry: Optional[Mapping[str, Any]], prop_key: str, fallback_list: Sequence[str]) -> List[Optional[Dict[str, Any]]]:
    if not entry:
        return []
    mods_field = {
        "inherent": "_hist_inherent_mods",
        "auto_prefix": "_hist_auto_prefix_mods",
        "superior_bonuses": "_hist_quality_bonus_mods",
    }.get(prop_key)
    raw_groups = list(entry.get(mods_field) or ()) if mods_field else []
    specs: List[Optional[Dict[str, Any]]] = []
    for idx, fb in enumerate(fallback_list):
        if not fb:
            specs.append(None)
        elif idx < len(raw_groups) and raw_groups[idx]:
            specs.append({
                "kind": "prop_mod_group",
                "mods": raw_groups[idx],
                "fallback": str(fb),
            })
        else:
            specs.append(None)
    return specs


def _structure_comparison(
    comparison: Mapping[str, Any],
    new_entry: Mapping[str, Any],
    new_src: Mapping[str, Any],
    old_entry: Optional[Mapping[str, Any]],
    old_src: Optional[Mapping[str, Any]],
    family: str,
    string_specs: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    out_stat_rows: List[Dict[str, Any]] = []
    for row in comparison.get("stat_rows", []) or []:
        stat_key = str(row.get("key") or "")
        old_val = str(row.get("old") or "")
        new_val = str(row.get("new") or "")
        item_row: Dict[str, Any] = {
            "key": stat_key,
            "label": str(row.get("label") or ""),
            "old": old_val,
            "new": new_val,
            "status": str(row.get("status") or "same"),
        }
        old_spec = _stat_value_spec(stat_key, old_entry, old_src, family, old_val)
        new_spec = _stat_value_spec(stat_key, new_entry, new_src, family, new_val)
        if old_spec is not None:
            item_row["old_key"] = _register_spec(string_specs, old_spec)
        if new_spec is not None:
            item_row["new_key"] = _register_spec(string_specs, new_spec)
        out_stat_rows.append(item_row)

    out_prop_rows: List[Dict[str, Any]] = []
    raw_prop_rows = list(comparison.get("property_rows", []) or [])
    if family == "misc":
        old_raw_sock = (old_entry or {}).get("_hist_socket_raw_props") or {}
        new_raw_sock = new_entry.get("_hist_socket_raw_props") or {}
        for row in raw_prop_rows:
            slot_key = str(row.get("key") or "")
            old_val = str(row.get("old") or "")
            new_val = str(row.get("new") or "")
            item_row = {
                "key": slot_key,
                "label": str(row.get("label") or _SLOT_FALLBACK_LABELS.get(slot_key, "")),
                "old": old_val,
                "new": new_val,
                "status": str(row.get("status") or "same"),
            }
            if slot_key in _SLOT_FALLBACK_LABELS:
                item_row["label_key"] = _register_spec(
                    string_specs,
                    {"kind": "slot_label", "slot_key": slot_key, "fallback": _SLOT_FALLBACK_LABELS[slot_key]},
                )
            if old_val and old_raw_sock.get(slot_key):
                item_row["old_key"] = _register_spec(
                    string_specs,
                    {"kind": "prop_seq_join", "mods": old_raw_sock[slot_key], "sep": "; ", "fallback": old_val},
                )
            if new_val and new_raw_sock.get(slot_key):
                item_row["new_key"] = _register_spec(
                    string_specs,
                    {"kind": "prop_seq_join", "mods": new_raw_sock[slot_key], "sep": "; ", "fallback": new_val},
                )
            out_prop_rows.append(item_row)
    elif family == "base":
        groups_by_key = {
            "inherent": (
                (old_entry or {}).get("inherent_stats") or [],
                new_entry.get("inherent_stats") or [],
            ),
            "auto_prefix": (
                (old_entry or {}).get("auto_prefix_summary") or [],
                new_entry.get("auto_prefix_summary") or [],
            ),
            "superior_bonuses": (
                (old_entry or {}).get("quality_bonus_summary") or [],
                new_entry.get("quality_bonus_summary") or [],
            ),
        }
        group_specs: Dict[str, Tuple[List[Optional[Dict[str, Any]]], List[Optional[Dict[str, Any]]]]] = {
            gk: (
                _base_prop_group_specs(old_entry, gk, o_list),
                _base_prop_group_specs(new_entry, gk, n_list),
            )
            for gk, (o_list, n_list) in groups_by_key.items()
        }
        group_idx: Dict[str, int] = defaultdict(int)
        for row in raw_prop_rows:
            pk = str(row.get("key") or "")
            idx = group_idx[pk]
            group_idx[pk] += 1
            old_val = str(row.get("old") or "")
            new_val = str(row.get("new") or "")
            item_row = {
                "key": pk,
                "label": str(row.get("label") or ""),
                "old": old_val,
                "new": new_val,
                "status": str(row.get("status") or "same"),
            }
            o_specs, n_specs = group_specs.get(pk, ([], []))
            if idx < len(o_specs) and o_specs[idx] is not None:
                item_row["old_key"] = _register_spec(string_specs, o_specs[idx])
            if idx < len(n_specs) and n_specs[idx] is not None:
                item_row["new_key"] = _register_spec(string_specs, n_specs[idx])
            out_prop_rows.append(item_row)
    else:
        old_prop_specs = _property_spec_occurrence_map(old_entry or {})
        new_prop_specs = _property_spec_occurrence_map(new_entry)
        ordered_keys = list(new_prop_specs.keys()) + [k for k in old_prop_specs if k not in new_prop_specs]
        ordered_specs: List[Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]] = [
            (old_prop_specs.get(k), new_prop_specs.get(k)) for k in ordered_keys
        ]
        if family == "runeword":
            old_rune_specs = _rune_property_spec_occurrence_map(old_entry or {})
            new_rune_specs = _rune_property_spec_occurrence_map(new_entry)
            rune_keys = list(new_rune_specs.keys()) + [k for k in old_rune_specs if k not in new_rune_specs]
            if rune_keys:
                ordered_specs.append((None, None))
                ordered_specs.extend(
                    (old_rune_specs.get(k), new_rune_specs.get(k)) for k in rune_keys
                )

        for idx, row in enumerate(raw_prop_rows):
            status = str(row.get("status") or "same")
            if status == "separator":
                out_prop_rows.append({"status": "separator"})
                continue
            old_val = str(row.get("old") or "")
            new_val = str(row.get("new") or "")
            item_row = {
                "label": str(row.get("label") or ""),
                "old": old_val,
                "new": new_val,
                "status": status,
            }
            if idx < len(ordered_specs):
                old_spec, new_spec = ordered_specs[idx]
                if old_spec is not None and old_val:
                    item_row["old_key"] = _register_spec(string_specs, old_spec)
                if new_spec is not None and new_val:
                    item_row["new_key"] = _register_spec(string_specs, new_spec)
            out_prop_rows.append(item_row)

    return {
        "stat_rows": out_stat_rows,
        "property_rows": out_prop_rows,
    }


def _collect_targets(collector, artifact, items, bases, misc_groups) -> Dict[str, Tuple[Any, str, str, str]]:
    """Return mapping identity -> (record, family, title_fallback, lookup_key)."""
    targets: Dict[str, Tuple[Any, str, str, str]] = {}
    for family, entries in items.items():
        for entry in entries:
            record = entry["history"]
            if record.get("events"):
                lookup_key = str(entry.get("id") or "").strip()
                targets[record["id"]] = (record, family, item_title(entry, family), lookup_key)
    for group in bases:
        for entry in group["members"]:
            record = entry.get("history") or item_history(artifact, "base", entry, collector.config.get("aliases"))
            if record.get("events"):
                code = str(entry.get("code") or "").strip()
                targets[record["id"]] = (record, "base", entry["name"], code)
    for group in misc_groups:
        for entry in group["members"]:
            record = entry.get("history") or item_history(artifact, "base", entry, collector.config.get("aliases"))
            if record.get("events"):
                code = str(entry.get("code") or "").strip()
                targets[record["id"]] = (record, "misc", entry["name"], code)
    return targets


def _title_spec(family: str, lookup_key: str, fallback: str) -> Optional[Dict[str, Any]]:
    if not lookup_key:
        return None
    if family in ("base", "misc"):
        return {"kind": "base_code", "code": lookup_key, "fallback": fallback}
    return {"kind": "d2_key", "key": lookup_key, "fallback": fallback}


def _build_history_bundle(collector, artifact, repo, targets, new_label) -> HistoryAnalysisBundle:
    canon_repo = _canonical_repo(repo)
    property_groups = load_property_groups(canon_repo)

    # Coalesce change and coverage gap events that share a commit.
    requests: Dict[str, set[str]] = defaultdict(set)
    revisions: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for identity, (record, _, _, _) in targets.items():
        by_commit: Dict[str, Dict[str, Any]] = {}
        for event in record["events"] + record.get("gaps", []):
            sha = event["commit"]
            point = by_commit.setdefault(
                sha,
                {k: event.get(k) for k in ("commit", "short_commit", "date", "timestamp", "url", "release")},
            )
            point.setdefault("kinds", [])
            kind = event.get("kind", "source_gap")
            if kind not in point["kinds"]:
                point["kinds"].append(kind)
        revisions[identity] = by_commit
        for sha in by_commit:
            requests[sha].add(identity)

    order = collector.git("rev-list", "--first-parent", artifact["source_revision"]).splitlines()
    source_files = [Path(__file__), Path(__file__).with_name("history.py")]
    source_files += list(Path(__file__).parents[1].joinpath("services").glob("*.py"))
    analyzer_version = digest([p.read_text(encoding="utf-8") for p in sorted(source_files)])
    canonical_strings = getattr(canon_repo, "canonical_strings", None) or getattr(canon_repo, "strings", None) or {}
    property_groups_version = digest(property_groups)
    strings_version = digest(canonical_strings)
    fallback_tables = load_presentation_fallback_tables(canon_repo)
    presentation_fallback_version = digest(fallback_tables)

    analyzed_by_sha: Dict[str, Dict[str, Any]] = {}
    recent_tables: Dict[str, Any] = {}
    for sha in order:
        if sha not in requests:
            continue
        identities = sorted(requests[sha])
        cache_key = digest([
            HISTORY_REVISION_SCHEMA_VERSION,
            sha,
            identities,
            analyzer_version,
            strings_version,
            property_groups_version,
            presentation_fallback_version,
            collector.config,
        ])

        def build():
            tables: Dict[str, Any] = {}
            for line in collector.git("ls-tree", "-r", sha, "--", collector.excel_path).splitlines():
                name = Path(line.split("\t", 1)[1]).stem
                if name in PRESENTATION_TABLES:
                    blob = line.split()[2]
                    tables[name] = load_recent_table(collector, recent_tables, name, blob)
            for fb_name, fb_rows in fallback_tables.items():
                if fb_name not in tables:
                    tables[fb_name] = fb_rows
            services = _revision_services(tables, canon_repo.strings, property_groups, "enUS", canonical_strings)
            matches: Dict[str, List[Tuple[str, Dict[str, str]]]] = defaultdict(list)
            for table, (family, key) in PRIMARY.items():
                for row_key, row in disambiguated_table_keys(table, tables.get(table, []), key):
                    if row.get(key) and row_key and row_key.lower() not in ("expansion", "null"):
                        matches[collector.canonical(f"{family}:{row_key}")].append((table, row))
            return {
                identity: _analyze_revision(
                    matches[identity],
                    identity,
                    lambda: services,
                    t=None,
                    include_hist_meta=True,
                )
                for identity in identities
            }

        try:
            analyzed_by_sha[sha] = collector.cached(f"revisions-v2-{cache_key}.json", build)
        except (ValueError, UnicodeError) as exc:
            err_text = str(exc)
            analyzed_by_sha[sha] = {
                identity: {
                    "status": "unavailable",
                    "reason": err_text,
                    "reason_key": "history.reason.reconstruct_failed",
                    "reason_args": {"error": err_text},
                }
                for identity in identities
            }

    bundle = HistoryAnalysisBundle(
        source_revision=str(artifact.get("source_revision") or ""),
        new_label=new_label,
    )
    for identity, (_, family, title_fb, lookup_key) in targets.items():
        bundle.targets_meta[identity] = (family, title_fb)
        t_spec = _title_spec(family, lookup_key, title_fb)
        title_key = _register_spec(bundle.string_specs, t_spec) if t_spec is not None else ""

        chronological = [sha for sha in reversed(order) if sha in revisions[identity]]
        points: List[Dict[str, Any]] = []
        prev_available = None
        prev_available_sha = None
        for sha in chronological:
            result = analyzed_by_sha.get(sha, {}).get(
                identity,
                {
                    "status": "unavailable",
                    "reason_key": "history.reason.not_analyzed",
                    "reason_args": {},
                },
            )
            structured_comparison = None
            structured_base_comparison = None
            availability: List[Dict[str, Any]] = []
            is_first = False
            this_date = revisions[identity][sha].get("date", "")
            prev_date = ""
            if result["status"] == "available":
                entry = result["entry"]
                src_row = result.get("source_row") or {}
                if prev_available is None:
                    is_first = True
                    comparison = compare_entries(entry, {}, family, t=None)
                    structured_comparison = _structure_comparison(
                        comparison, entry, src_row, None, None, family, bundle.string_specs,
                    )
                else:
                    prev_entry = prev_available["entry"]
                    prev_src = prev_available.get("source_row") or {}
                    prev_date = revisions[identity][prev_available_sha].get("date", "")
                    comparison = compare_entries(entry, prev_entry, family, t=None)
                    base_comparison = None
                    if entry.get("history_base") and prev_entry.get("history_base"):
                        base_comparison = base_item_comparison_context(
                            entry["history_base"], prev_entry["history_base"],
                        )
                    availability_raw = build_availability_diff(
                        src_row,
                        prev_src,
                        current_present=True,
                        baseline_present=True,
                    )
                    if not comparison_has_changes(comparison, base_comparison, availability_raw):
                        continue
                    structured_comparison = _structure_comparison(
                        comparison, entry, src_row, prev_entry, prev_src, family, bundle.string_specs,
                    )
                    if base_comparison is not None:
                        structured_base_comparison = _structure_comparison(
                            base_comparison,
                            entry["history_base"],
                            {},
                            prev_entry["history_base"],
                            {},
                            "base",
                            bundle.string_specs,
                        )
                    availability = availability_raw
                prev_available = result
                prev_available_sha = sha
            elif result["status"] == "absent":
                prev_available = None
                prev_available_sha = None

            point = dict(revisions[identity][sha])
            point["status"] = result["status"]
            point["is_first"] = is_first
            point["prev_date"] = prev_date
            point["reason_key"] = result.get("reason_key")
            point["reason_args"] = result.get("reason_args") or {}
            point["comparison"] = structured_comparison
            point["base_comparison"] = structured_base_comparison
            point["availability"] = availability
            points.append(point)

        payload: Dict[str, Any] = {
            "schema_version": HISTORY_REVISION_SCHEMA_VERSION,
            "id": identity,
            "family": family,
            "title": title_fb,
            "new_label": new_label,
            "revisions": points,
        }
        if title_key:
            payload["title_key"] = title_key
        bundle.revisions_by_identity[identity] = payload

    return bundle


def analyze_history_comparisons(
    collector,
    artifact,
    repo,
    items,
    bases,
    misc_groups,
    new_label: str = "BKDiablo",
    shared: Optional[dict] = None,
) -> Optional[HistoryAnalysisBundle]:
    """Build (or reuse via ``shared``) a locale-neutral ``HistoryAnalysisBundle``."""
    if not artifact.get("items"):
        return None
    targets = _collect_targets(collector, artifact, items, bases, misc_groups)
    if not targets:
        return HistoryAnalysisBundle(
            source_revision=str(artifact.get("source_revision") or ""),
            new_label=new_label,
        )
    if shared is None:
        return _build_history_bundle(collector, artifact, repo, targets, new_label)
    selection = frozenset((identity, family) for identity, (_, family, _, _) in targets.items())
    cache_key = ("history-bundle-v2", artifact.get("source_revision"), new_label, selection)
    if cache_key not in shared:
        shared[cache_key] = _build_history_bundle(collector, artifact, repo, targets, new_label)
    return shared[cache_key]


def emit_history_revision_files(
    bundle: Optional[HistoryAnalysisBundle],
    collector,
    artifact,
    items,
    bases,
    misc_groups,
    writer,
    *,
    multi_locale: bool = False,
    locale: str = "enUS",
    emit_files: bool = True,
) -> None:
    """Attach ``revisions_path`` on item records and write v2 revision JSON files once."""
    if bundle is None or not artifact.get("items"):
        return
    targets = _collect_targets(collector, artifact, items, bases, misc_groups)
    locale_slug = slugify(locale) or "enus"
    for identity, (record, _, _, _) in targets.items():
        if identity not in bundle.revisions_by_identity:
            continue
        filename = f"{digest(identity)[:24]}.json"
        if multi_locale:
            path = f"assets/item-revisions/{filename}"
        else:
            path = f"data/item-revisions/{locale_slug}/{filename}"
        record["revisions_path"] = path
        if emit_files:
            writer.write_text(
                path,
                json.dumps(bundle.revisions_by_identity[identity], ensure_ascii=False, separators=(",", ":")),
            )


def _resolve_key_with_fallbacks(repos: Sequence[Any], key: str, fallback: str) -> str:
    clean_key = str(key or "").strip()
    if not clean_key:
        return fallback
    for repo in repos:
        if repo is None:
            continue
        val = resolve_localized_string(repo, clean_key)
        if val:
            return val
        direct = repo.get_string(clean_key)
        if direct and direct != clean_key:
            return direct
    return fallback


def resolve_history_strings(
    repo,
    bundle: Optional[HistoryAnalysisBundle],
    translator=None,
    *,
    resolver=None,
    taxonomy=None,
    fallback_repos: Sequence[Any] = (),
) -> Dict[str, str]:
    """Resolve only the deduplicated string specs referenced by ``bundle`` for ``repo.locale``."""
    if bundle is None or not bundle.string_specs:
        return {}
    all_repos = tuple(r for r in (repo, *fallback_repos) if r is not None)
    if resolver is None and repo is not None:
        resolver = PropertyResolverService(repo, load_property_groups(repo))
    if taxonomy is None and repo is not None:
        taxonomy = ItemTypeTaxonomy(repo)

    base_name_keys, set_name_keys = load_history_name_keys(all_repos)
    slot_labels = socket_slot_labels(repo) if repo is not None else dict(_SLOT_FALLBACK_LABELS)

    def _tr(key: str, fallback: str, **kwargs: Any) -> str:
        if translator is not None:
            return translator.t(key, **kwargs)
        return fallback.format(**kwargs) if kwargs else fallback

    def _resolve_single_prop(spec: Mapping[str, Any]) -> str:
        fallback = str(spec.get("fallback") or "")
        code = str(spec.get("code") or "").strip()
        if not code or resolver is None:
            return fallback
        dto = resolver.resolve_property(
            code,
            str(spec.get("param") or ""),
            str(spec.get("min") or ""),
            str(spec.get("max") or ""),
        )
        text = str(dto.get("resolved_text") or "").strip()
        if not text or text.startswith("Unknown property"):
            return fallback
        return text

    def _resolve_spec(spec: Mapping[str, Any]) -> str:
        kind = str(spec.get("kind") or "")
        fallback = str(spec.get("fallback") or "")
        if kind == "d2_key":
            return _resolve_key_with_fallbacks(all_repos, str(spec.get("key") or ""), fallback)
        if kind == "base_code":
            code = str(spec.get("code") or "").strip()
            name_key = base_name_keys.get(code, "")
            if name_key:
                return _resolve_key_with_fallbacks(all_repos, name_key, fallback)
            return fallback
        if kind == "type_code":
            code = str(spec.get("code") or "").strip()
            if code and taxonomy is not None:
                lbl = str(taxonomy.label(code) or "").strip()
                if lbl and lbl != code:
                    return lbl
            return fallback
        if kind == "type_list":
            codes = spec.get("codes") or ()
            if not codes or taxonomy is None:
                return fallback
            return ", ".join(str(taxonomy.label(str(c)) or c) for c in codes)
        if kind == "rune_list":
            codes = spec.get("codes") or ()
            if not codes:
                return fallback
            parts: List[str] = []
            for raw_code in codes:
                code = str(raw_code).strip()
                short = _resolve_key_with_fallbacks(all_repos, f"{code}L", "")
                if not short:
                    name_key = base_name_keys.get(code, "")
                    short = _resolve_key_with_fallbacks(all_repos, name_key, code) if name_key else code
                parts.append(short)
            return " + ".join(parts)
        if kind == "set_id":
            set_id = str(spec.get("set_id") or "").strip()
            name_key = set_name_keys.get(set_id, set_id)
            return _resolve_key_with_fallbacks(all_repos, name_key, fallback)
        if kind == "slot_label":
            slot_key = str(spec.get("slot_key") or "")
            return slot_labels.get(slot_key, fallback)
        if kind == "prop":
            return _resolve_single_prop(spec)
        if kind == "prop_mod_group":
            mods = spec.get("mods") or ()
            if not mods or resolver is None:
                return fallback
            parts = []
            for mod in mods:
                if len(mod) < 4:
                    continue
                c, p, mn, mx = str(mod[0]), str(mod[1]), str(mod[2]), str(mod[3])
                if (c, p, mn, mx) == ("dmg-undead", "", "50", "50"):
                    cand = _resolve_single_prop({"code": c, "param": p, "min": mn, "max": mx, "fallback": ""})
                    if not cand:
                        mod_str = _resolve_key_with_fallbacks(all_repos, "ModStr4f", "")
                        cand = (
                            mod_str.replace("%+d", "+50").replace("%d", "50").replace("%%", "%")
                            if mod_str
                            else "+50% Damage to Undead"
                        )
                    parts.append(cand)
                else:
                    res = resolver.resolve_property(c, p, mn, mx)
                    txt = str(res.get("resolved_text") or "").strip()
                    if txt:
                        parts.append(txt)
            return " / ".join(parts) if parts else fallback
        if kind == "prop_seq_join":
            mods = spec.get("mods") or ()
            if not mods or resolver is None:
                return fallback
            sep = str(spec.get("sep") or "; ")
            seq = resolve_property_sequence(
                resolver,
                [(str(m[0]), str(m[1]), str(m[2]), str(m[3])) for m in mods if len(m) >= 4],
            )
            texts = [str(d.get("resolved_text") or "").strip() for d in seq if d.get("resolved_text")]
            return sep.join(texts) if texts else fallback
        if kind == "partial_items":
            inner_text = _resolve_spec(spec.get("prop") or {})
            suffix = _tr("items.with_items", f"(With {spec.get('count', 0)} Items)", count=int(spec.get("count") or 0))
            return f"{inner_text} {suffix}" if inner_text else fallback
        if kind == "partial_partner":
            inner_text = _resolve_spec(spec.get("prop") or {})
            partner = _resolve_key_with_fallbacks(
                all_repos,
                str(spec.get("partner_key") or ""),
                str(spec.get("partner_fallback") or ""),
            )
            suffix = _tr("items.with_partner", f"(With {partner})", partner=partner)
            return f"{inner_text} {suffix}" if inner_text else fallback
        if kind == "shared_set":
            inner_text = _resolve_spec(spec.get("prop") or {})
            if not inner_text:
                return fallback
            if spec.get("mode") == "full":
                return _tr("history.shared_set_bonus_full", f"Shared set bonus (full set): {inner_text}", text=inner_text)
            count = int(spec.get("count") or 0)
            return _tr(
                "history.shared_set_bonus_pieces",
                f"Shared set bonus ({count} pieces): {inner_text}",
                count=count,
                text=inner_text,
            )
        if kind == "rune_slot_prop":
            inner_text = _resolve_spec(spec.get("prop") or {})
            if not inner_text:
                return fallback
            slot_key = str(spec.get("slot_key") or "")
            label = slot_labels.get(slot_key, _SLOT_FALLBACK_LABELS.get(slot_key, ""))
            return f"{label}: {inner_text}" if label else inner_text
        return fallback

    resolved: Dict[str, str] = {}
    for key, spec in bundle.string_specs.items():
        value = _resolve_spec(spec)
        if value:
            resolved[key] = value
    return resolved


def write_history_comparisons(
    collector,
    artifact,
    repo,
    items,
    bases,
    misc_groups,
    writer,
    old_label,
    new_label: str = "BKDiablo",
    shared: Optional[dict] = None,
    *,
    multi_locale: bool = False,
    emit_files: bool = True,
) -> Optional[HistoryAnalysisBundle]:
    """Analyze once (via ``shared``) and write locale-neutral v2 revision JSON files."""
    del old_label  # Revision payloads are baseline-independent across Retail/BT.
    bundle = analyze_history_comparisons(
        collector,
        artifact,
        repo,
        items,
        bases,
        misc_groups,
        new_label=new_label,
        shared=shared,
    )
    if bundle is None:
        return None
    locale = str(getattr(repo, "locale", None) or "enUS").strip() or "enUS"
    emit_history_revision_files(
        bundle,
        collector,
        artifact,
        items,
        bases,
        misc_groups,
        writer,
        multi_locale=multi_locale,
        locale=locale,
        emit_files=emit_files,
    )
    return bundle

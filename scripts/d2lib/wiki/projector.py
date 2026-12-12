"""Non-mutating locale projection for the single-analysis wiki pipeline.

Projects canonical ``enUS`` :class:`~d2lib.wiki.analysis.AnalyzedWikiBuild`
structures into any target locale (including ``enUS``) purely from localized
string catalogs, cached :class:`PropertyResolverService`,
:class:`WikiTranslator`, and :class:`ItemTypeTaxonomy` — without re-running
any gameplay analysis, TSV comparison, git history traversal, or HTML DOM diffing.
"""

from __future__ import annotations

import copy
import json
import re
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from d2lib.repository import (
    D2RepositoryProtocol,
    get_class_name_maps,
    resolve_act_name,
    resolve_difficulty_name,
    resolve_element_name,
    resolve_immunity_label,
    resolve_localized_string,
)
from d2lib.services.base import socket_slot_labels
from d2lib.services.item_types import ItemTypeTaxonomy, is_loot_filter_shorthand
from d2lib.services.items import BaseItemAnalyzerService, _collapse_base_mod_groups
from d2lib.services.recipes import CubeAnalyzerService, RecipePresentationBuilder
from d2lib.services.references import REFERENCE_GROUPS, ReferenceAnalyzerService
from d2lib.services.resolver import PropertyResolverService, resolve_property_sequence
from d2lib.services.skill_comparison import BASE_FIELDS, SkillSource, _class_skill_tabs, synergy_entries
from d2lib.services.skills import SkillAnalyzerService, _COLD_DURATION_KEYS, _POISON_DURATION_KEYS, _PRINTF_TOKEN_RE, _PLACEHOLDER_STRIP_RE
from d2lib.utils import slugify
from d2lib.wiki.affix_functions import AFFIX_FUNCTIONS_SLUG, _function_title, affix_function_groups
from d2lib.wiki.analysis import AnalyzedWikiBuild, BaselineAnalysis
from d2lib.wiki.comparison import _skill_oneliner
from d2lib.wiki.history import digest
from d2lib.wiki.history_comparison import project_history_revisions
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.page_model import build_item_index_model
from d2lib.wiki.publication import WikiSiteDTO, WikiSiteRecordingWriter, empty_wiki_site
from d2lib.wiki.routes import ITEM_FAMILIES

_CANON_ACT_KEY = {
    1: "areas.act_1",
    2: "areas.act_2",
    3: "areas.act_3",
    4: "areas.act_4",
    5: "areas.act_5",
}
_CANON_ACT_LABELS = {
    1: "Act 1",
    2: "Act 2",
    3: "Act 3",
    4: "Act 4",
    5: "Act 5",
}
_IMMUNITY_KEYS = {
    "fire": "Fi",
    "cold": "Co",
    "lightning": "Li",
    "poison": "Po",
    "physical": "Ph",
    "magic": "Ma",
}
_DIFFICULTY_CANON_TO_ID = {
    "normal": "1",
    "nightmare": "2",
    "hell": "3",
}
_SPAWN_TEXT_KEYS = {
    "spawnable": ("affixes.spawn_spawnable", "Spawnable"),
    "disabled_classic_legacy": ("affixes.spawn_disabled_classic", "Disabled (Classic legacy)"),
    "disabled_zero_weight": ("affixes.spawn_disabled_zero_weight", "Disabled (zero weight)"),
}


class _CachedIconExporterProxy:
    """Reuses icon paths already exported during :func:`analyze_wiki_build`."""

    def __init__(self, base_exporter: Any, cache: Dict[str, str]):
        self._base = base_exporter
        self._cache = cache

    def attach_base_item_icons(self, families: List[Dict[str, Any]]) -> None:
        for fam in families:
            for item in fam["members"]:
                code = str(item.get("code", "") or item.get("icon_key", ""))
                item["icon_src"] = self.export_icon(
                    output_key=code,
                    item_code=str(item.get("code", "")),
                    icon_key=str(item.get("icon_key", "")),
                )

    def attach_misc_item_icons(self, groups: List[Dict[str, Any]]) -> None:
        for grp in groups:
            for item in grp["members"]:
                code = str(item.get("code", "") or item.get("icon_key", ""))
                item["icon_src"] = self.export_icon(
                    output_key=code,
                    item_code=str(item.get("code", "")),
                    icon_key=str(item.get("icon_key", "")),
                )

    def export_entry_icon(self, entry: Dict[str, Any], family: str) -> str:
        existing = str(entry.get("icon_src") or "")
        if existing:
            return existing
        if family == "runeword":
            return ""
        ident = str(entry.get("identity") or entry.get("name") or "")
        cached = self._cache.get(f"{family}:{ident}")
        if cached is not None:
            return cached
        prev_emit = self._base.emit_assets
        self._base.emit_assets = False
        try:
            return self._base.export_entry_icon(entry, family)
        finally:
            self._base.emit_assets = prev_emit

    def export_icon(
        self,
        output_key: str,
        item_code: str = "",
        icon_key: str = "",
        quality_family: str = "",
        quality_key: str = "",
    ) -> str:
        if not output_key and not item_code and not icon_key and not quality_key:
            return ""
        if item_code and item_code.lower().startswith("r") and item_code[1:].isdigit():
            cached = self._cache.get(f"rune:{item_code}")
            if cached is not None:
                return cached
        rel = f"{self._base.output_prefix}/{self._base._safe_icon_name(output_key or item_code or icon_key or quality_key)}.png"
        if rel in self._base._written:
            return rel
        prev_emit = self._base.emit_assets
        self._base.emit_assets = False
        try:
            return self._base.export_icon(
                output_key=output_key,
                item_code=item_code,
                icon_key=icon_key,
                quality_family=quality_family,
                quality_key=quality_key,
            )
        finally:
            self._base.emit_assets = prev_emit


class LocaleProjectionContext:
    """Lightweight per-locale projection state sharing immutable snapshots."""

    def __init__(
        self,
        analyzed: AnalyzedWikiBuild,
        baseline: BaselineAnalysis,
        locale: str,
        *,
        shared_bk: Optional[Dict[str, Any]] = None,
    ):
        self.analyzed = analyzed
        self.baseline = baseline
        self.locale = str(locale or analyzed.primary_locale or "enUS").strip() or "enUS"

        if shared_bk is not None and self.locale in shared_bk:
            bk_bundle = shared_bk[self.locale]
            self.bk_repo = bk_bundle["bk_repo"]
            self.bk_resolver = bk_bundle["bk_resolver"]
            self.translator = bk_bundle["translator"]
            self.taxonomy = bk_bundle["taxonomy"]
            self.bk_classes = bk_bundle["bk_classes"]
            self.bk_base_names = bk_bundle["bk_base_names"]
            self.bk_skill_names = bk_bundle["bk_skill_names"]
            self.bk_ref_item_types = bk_bundle["bk_ref_item_types"]
            self.bk_set_item_names = bk_bundle["bk_set_item_names"]
            self.bk_tree_tabs = bk_bundle["bk_tree_tabs"]
        else:
            self.bk_repo = (
                analyzed.bk_repo.with_locale(self.locale)
                if analyzed.bk_repo is not None and hasattr(analyzed.bk_repo, "with_locale")
                else analyzed.bk_repo
            )
            self.bk_resolver = PropertyResolverService(self.bk_repo) if self.bk_repo is not None else None
            self.translator = WikiTranslator(self.locale, repo=self.bk_repo)
            self.taxonomy = ItemTypeTaxonomy(self.bk_repo) if self.bk_repo is not None else None
            _, self.bk_classes = get_class_name_maps(self.bk_repo) if self.bk_repo is not None else ({}, {})
            self.bk_base_names = _build_base_code_names(self.bk_repo)
            self.bk_skill_names = _build_localized_skill_names(self.bk_repo, analyzed.bk_skilldesc_raw_by_name)
            self.bk_ref_item_types = _build_ref_item_type_names(self.bk_repo, self.taxonomy)
            self.bk_set_item_names = _build_set_item_localized_names(self.bk_repo)
            self.bk_tree_tabs = _class_skill_tabs(self.bk_repo) if self.bk_repo is not None else {}
            if shared_bk is not None:
                shared_bk[self.locale] = {
                    "bk_repo": self.bk_repo,
                    "bk_resolver": self.bk_resolver,
                    "translator": self.translator,
                    "taxonomy": self.taxonomy,
                    "bk_classes": self.bk_classes,
                    "bk_base_names": self.bk_base_names,
                    "bk_skill_names": self.bk_skill_names,
                    "bk_ref_item_types": self.bk_ref_item_types,
                    "bk_set_item_names": self.bk_set_item_names,
                    "bk_tree_tabs": self.bk_tree_tabs,
                }

        self.old_repo = (
            baseline.old_repo.with_locale(self.locale)
            if baseline.old_repo is not None and hasattr(baseline.old_repo, "with_locale")
            else baseline.old_repo
        )
        self.old_resolver = PropertyResolverService(self.old_repo) if self.old_repo is not None else None
        self.old_taxonomy = ItemTypeTaxonomy(self.old_repo) if self.old_repo is not None else None

        _, self.old_classes = get_class_name_maps(self.old_repo) if self.old_repo is not None else ({}, {})
        self.combined_classes: Dict[str, str] = dict(self.bk_classes)
        for cc, label in self.old_classes.items():
            self.combined_classes.setdefault(cc, label)

        self.old_base_names = _build_base_code_names(self.old_repo)
        self.old_skill_names = _build_localized_skill_names(self.old_repo) if self.old_repo is not None else {}
        self.old_ref_item_types = _build_ref_item_type_names(self.old_repo, self.old_taxonomy)
        self.old_set_item_names = _build_set_item_localized_names(self.old_repo)


def _build_base_code_names(repo: Optional[D2RepositoryProtocol]) -> Dict[str, str]:
    if repo is None:
        return {}
    mapping: Dict[str, str] = {}
    for table in ("weapons", "armor", "misc"):
        for row in repo.get_excel_table(table):
            code = str(row.get("code", "")).strip()
            if not code:
                continue
            key = str(row.get("namestr") or row.get("name") or code).strip()
            name = resolve_localized_string(repo, key) or str(row.get("name") or code)
            mapping[code] = name
    return mapping


def _build_localized_skill_names(
    repo: Optional[D2RepositoryProtocol],
    skilldescs_by_name: Optional[Dict[str, Dict[str, str]]] = None,
) -> Dict[str, str]:
    if repo is None:
        return {}
    if skilldescs_by_name is None:
        skilldescs_by_name = {
            str(r.get("skilldesc", "")).strip().lower(): r
            for r in repo.get_excel_table("skilldesc")
            if r.get("skilldesc")
        }
    mapping: Dict[str, str] = {}
    for row in repo.get_excel_table("skills"):
        sid = str(row.get("skill", "")).strip()
        if not sid:
            continue
        desc_key = str(row.get("skilldesc", "")).strip().lower()
        dr = skilldescs_by_name.get(desc_key, {}) if desc_key else {}
        str_name = str(dr.get("str name", "")).strip()
        loc = (
            (resolve_localized_string(repo, str_name) if str_name else "")
            or resolve_localized_string(repo, sid)
            or sid
        )
        mapping[sid.casefold()] = loc
        # Also index enUS canonical display name for fast reverse mapping
        canon = str(repo.get_canonical_string(str_name or sid) or sid).strip()
        if canon:
            mapping.setdefault(f"canon:{canon.casefold()}", loc)
    return mapping


def _build_set_item_localized_names(repo: Optional[D2RepositoryProtocol]) -> Dict[str, str]:
    if repo is None:
        return {}
    mapping: Dict[str, str] = {}
    for row in repo.get_excel_table("setitems"):
        idx = str(row.get("index", "")).strip()
        if not idx:
            continue
        loc = resolve_localized_string(repo, idx) or idx
        mapping[idx] = loc
        mapping[idx.casefold()] = loc
    return mapping


def _build_ref_item_type_names(
    repo: Optional[D2RepositoryProtocol],
    taxonomy: Optional[ItemTypeTaxonomy],
) -> Dict[str, str]:
    if repo is None or taxonomy is None:
        return {}
    names = {
        row["Code"]: taxonomy.label(row["Code"])
        for row in repo.get_excel_table("itemtypes")
        if row.get("Code")
    }
    base_names: Dict[str, set[str]] = {}
    unresolved_types: set[str] = set()
    for table in ("misc", "armor", "weapons"):
        for row in repo.get_excel_table(table):
            if row.get("quest") not in (None, "", "0"):
                continue
            code = row.get("type", "")
            key = row.get("namestr", "")
            display_name = repo.get_string(key)
            if not code:
                continue
            if not key or not display_name or display_name == key:
                unresolved_types.add(code)
            else:
                base_names.setdefault(code, set()).add(display_name)
    for code, display_names in base_names.items():
        if len(display_names) == 1 and code not in unresolved_types:
            candidate = next(iter(display_names))
            if candidate and not is_loot_filter_shorthand(candidate):
                names[code] = candidate
    return names


def _format_ref_type_with_code(
    names_map: Dict[str, str],
    taxonomy: Optional[ItemTypeTaxonomy],
    code: str,
    fallback: str = "",
) -> str:
    label = names_map.get(code) or (taxonomy.label(code) if taxonomy is not None else "") or fallback or code
    if not label:
        return ""
    suffix = f" ({code})"
    if label.endswith(suffix):
        return label
    return f"{label}{suffix}"


def _resolve_raw_props(
    raw_row: Dict[str, Any],
    prefix: str,
    count: int,
    resolver: Optional[PropertyResolverService],
    fallback_props: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    param_prefix: Optional[str] = None,
    min_prefix: Optional[str] = None,
    max_prefix: Optional[str] = None,
) -> Optional[List[Dict[str, Any]]]:
    if resolver is None:
        return None
    p_pref = param_prefix or (prefix.replace("prop", "par") if "prop" in prefix else prefix.replace("Code", "Param"))
    mn_pref = min_prefix or (prefix.replace("prop", "min") if "prop" in prefix else prefix.replace("Code", "Min"))
    mx_pref = max_prefix or (prefix.replace("prop", "max") if "prop" in prefix else prefix.replace("Code", "Max"))
    tuples: List[Tuple[str, str, str, str]] = []
    if raw_row:
        for i in range(1, count + 1):
            code = str(raw_row.get(f"{prefix}{i}", "") or "").strip()
            if not code or code == "xxx":
                continue
            param = str(raw_row.get(f"{p_pref}{i}", "") or "").strip()
            min_v = str(raw_row.get(f"{mn_pref}{i}", "") or "").strip()
            max_v = str(raw_row.get(f"{mx_pref}{i}", "") or "").strip()
            tuples.append((code, param, min_v, max_v))
    if not tuples and fallback_props:
        tuples = [
            (
                str(p.get("code", "") or "").strip(),
                str(p.get("param", "") or "").strip(),
                str(p.get("min_val", "") or "").strip(),
                str(p.get("max_val", "") or "").strip(),
            )
            for p in fallback_props
            if str(p.get("code", "") or "").strip()
        ]
    if not tuples:
        return []
    return list(resolve_property_sequence(resolver, tuples))


def _localized_socket_slot_label(
    repo: Optional[D2RepositoryProtocol],
    socket_group: str,
    fallback: str,
) -> str:
    if repo is None:
        return fallback
    sg = str(socket_group or "").strip().lower()
    if sg == "weapon":
        val = (resolve_localized_string(repo, "StrGemX3") or "").rstrip(":： ").strip()
        return val or fallback
    if sg == "armor":
        val = (resolve_localized_string(repo, "StrGemX1") or "").rstrip(":： ").strip()
        return val or fallback
    if sg == "shield":
        val = (resolve_localized_string(repo, "StrGemX2") or "").rstrip(":： ").strip()
        return val or fallback
    if sg == "weapons / armor":
        w = (resolve_localized_string(repo, "StrGemX3") or "Weapons").rstrip(":： ").strip()
        a = (resolve_localized_string(repo, "StrGemX1") or "Armor / Helm").rstrip(":： ").strip()
        return f"{w} / {a}"
    if sg == "weapons / shields":
        w = (resolve_localized_string(repo, "StrGemX3") or "Weapons").rstrip(":： ").strip()
        s = (resolve_localized_string(repo, "StrGemX2") or "Shields").rstrip(":： ").strip()
        return f"{w} / {s}"
    if sg == "armor / shields":
        a = (resolve_localized_string(repo, "StrGemX1") or "Armor / Helm").rstrip(":： ").strip()
        s = (resolve_localized_string(repo, "StrGemX2") or "Shields").rstrip(":： ").strip()
        return f"{a} / {s}"
    if sg in {"all", "all sockets"}:
        w = (resolve_localized_string(repo, "StrGemX3") or "").rstrip(":： ").strip()
        a = (resolve_localized_string(repo, "StrGemX1") or "").rstrip(":： ").strip()
        s = (resolve_localized_string(repo, "StrGemX2") or "").rstrip(":： ").strip()
        if w and a and s:
            return f"{w} / {a} / {s}"
    return fallback


def _project_item_list(
    entries: List[Dict[str, Any]],
    family: str,
    repo: Optional[D2RepositoryProtocol],
    resolver: Optional[PropertyResolverService],
    taxonomy: Optional[ItemTypeTaxonomy],
    base_names: Dict[str, str],
    set_item_names: Dict[str, str],
    gem_mods_by_code: Dict[str, Dict[str, str]],
    identities: Optional[List[str]] = None,
    use_item_db: bool = False,
) -> List[Dict[str, Any]]:
    rw_slot_labels = socket_slot_labels(repo) if (repo is not None and family == "runeword") else {}
    projected: List[Dict[str, Any]] = []
    for idx, entry in enumerate(entries):
        out = dict(entry)
        if identities and idx < len(identities) and identities[idx]:
            out["_identity"] = identities[idx]
        if use_item_db:
            projected.append(out)
            continue
        raw = entry.get("raw_row") or {}
        rune_codes: List[str] = []
        if repo is not None:
            if family in ("unique", "set"):
                key = str(raw.get("index") or entry.get("canonical_name") or entry.get("name") or "").strip()
                if key:
                    loc_name = resolve_localized_string(repo, key)
                    if loc_name:
                        out["name"] = loc_name
                        if "display_name" in out:
                            out["display_name"] = loc_name
                if family == "set" and raw.get("set"):
                    loc_set = resolve_localized_string(repo, str(raw["set"]).strip())
                    if loc_set:
                        out["set_name"] = loc_set
                        if "set" in out:
                            out["set"] = loc_set
                base_code = str(raw.get("item" if family == "set" else "code", "") or entry.get("code", "")).strip()
                if base_code and base_code in base_names:
                    out["base_item"] = base_names[base_code]
                    out["base_name"] = base_names[base_code]
            elif family == "runeword":
                key = str(raw.get("Name") or entry.get("canonical_name") or entry.get("name") or "").strip()
                if key:
                    loc_name = resolve_localized_string(repo, key)
                    if loc_name:
                        out["name"] = loc_name
                        if "display_name" in out:
                            out["display_name"] = loc_name
                if raw:
                    rune_codes = [
                        str(raw.get(f"Rune{i}", "") or "").strip()
                        for i in range(1, 7)
                        if str(raw.get(f"Rune{i}", "") or "").strip() not in ("", "xxx")
                    ]
                    if rune_codes:
                        out["runes"] = [repo.get_string(f"{rc}L") or base_names.get(rc, rc) for rc in rune_codes]
                    itypes = [
                        str(raw.get(f"itype{i}", "") or "").strip()
                        for i in range(1, 7)
                        if str(raw.get(f"itype{i}", "") or "").strip() not in ("", "xxx")
                    ]
                    if itypes and taxonomy is not None:
                        out["base_items"] = [taxonomy.label(tcode) for tcode in itypes]
            if taxonomy is not None and entry.get("item_type_code"):
                out["item_type"] = taxonomy.label(str(entry["item_type_code"]))

        if resolver is not None:
            if family == "unique":
                res_props = _resolve_raw_props(raw, "prop", 12, resolver, entry.get("properties"))
                if res_props is not None:
                    out["properties"] = res_props
            elif family == "set":
                res_props = _resolve_raw_props(raw, "prop", 9, resolver, entry.get("properties"))
                if res_props is not None:
                    if raw and str(raw.get("add func", "") or "").strip() in ("", "0"):
                        for i in range(1, 6):
                            raw_piece_props = [
                                (
                                    str(raw.get(f"aprop{i}{suffix}", "") or "").strip(),
                                    str(raw.get(f"apar{i}{suffix}", "") or "").strip(),
                                    str(raw.get(f"amin{i}{suffix}", "") or "").strip(),
                                    str(raw.get(f"amax{i}{suffix}", "") or "").strip(),
                                )
                                for suffix in ("a", "b")
                                if str(raw.get(f"aprop{i}{suffix}", "") or "").strip()
                                and str(raw.get(f"aprop{i}{suffix}", "") or "").strip() not in ("xxx", "0")
                            ]
                            if raw_piece_props:
                                res_props.extend(resolve_property_sequence(resolver, raw_piece_props))
                    out["properties"] = res_props
                if entry.get("partial_set_properties"):
                    loc_partials = []
                    for p_entry in entry["partial_set_properties"]:
                        pe = dict(p_entry)
                        pid = str(pe.get("partner_id") or "").strip()
                        if pid:
                            pe["partner_name"] = set_item_names.get(pid, pe.get("partner_name", pid))
                        sub_tuples = [
                            (
                                str(pr.get("code", "")),
                                str(pr.get("param", "")),
                                str(pr.get("min_val", "")),
                                str(pr.get("max_val", "")),
                            )
                            for pr in pe.get("properties", [])
                            if str(pr.get("code", "")).strip()
                        ]
                        pe["properties"] = list(resolve_property_sequence(resolver, sub_tuples)) if sub_tuples else []
                        loc_partials.append(pe)
                    out["partial_set_properties"] = loc_partials
            elif family == "runeword":
                res_props = _resolve_raw_props(raw, "T1Code", 7, resolver, entry.get("properties"))
                if res_props is not None:
                    out["properties"] = res_props
                if entry.get("rune_properties"):
                    canon_to_loc_rune: Dict[str, str] = {}
                    if repo is not None and rune_codes:
                        for rc in rune_codes:
                            r_key = f"{rc}L"
                            loc_r = repo.get_string(r_key) or base_names.get(rc, rc)
                            canon_r = str(repo.get_canonical_string(r_key) or "").strip()
                            if canon_r:
                                canon_to_loc_rune.setdefault(canon_r.casefold(), loc_r)
                            canon_to_loc_rune.setdefault(rc.casefold(), loc_r)
                    loc_rune_props = []
                    for re_entry in entry["rune_properties"]:
                        re_out = dict(re_entry)
                        orig_rune = str(re_out.get("rune") or "").strip()
                        if orig_rune and orig_rune.casefold() in canon_to_loc_rune:
                            re_out["rune"] = canon_to_loc_rune[orig_rune.casefold()]
                        if re_entry.get("slot_label"):
                            sg = str(re_out.get("socket_group") or "").strip().lower()
                            if sg in rw_slot_labels:
                                re_out["slot_label"] = rw_slot_labels[sg]
                        sub_tuples = [
                            (
                                str(pr.get("code", "")),
                                str(pr.get("param", "")),
                                str(pr.get("min_val", "")),
                                str(pr.get("max_val", "")),
                            )
                            for pr in re_out.get("properties", [])
                            if str(pr.get("code", "")).strip()
                        ]
                        re_out["properties"] = list(resolve_property_sequence(resolver, sub_tuples)) if sub_tuples else []
                        loc_rune_props.append(re_out)
                    out["rune_properties"] = loc_rune_props
        projected.append(out)
    return projected


def _project_base_item(
    item: Dict[str, Any],
    repo: Optional[D2RepositoryProtocol],
    resolver: Optional[PropertyResolverService],
    taxonomy: Optional[ItemTypeTaxonomy],
    type_chains: Dict[str, List[str]],
    class_names: Dict[str, str],
) -> Dict[str, Any]:
    out = dict(item)
    if repo is not None and item.get("_raw_name_key"):
        loc_name = resolve_localized_string(repo, str(item["_raw_name_key"]))
        if loc_name:
            out["name"] = loc_name
    if repo is not None:
        out["tier"] = BaseItemAnalyzerService.tier_label(repo, str(item.get("tier_key") or "normal"))
    if taxonomy is not None and item.get("loot_category_key") and item.get("loot_category_key") != "other":
        out["loot_category"] = taxonomy.category_label(str(item["loot_category_key"]))
    chain = list(item.get("type_codes") or ()) or type_chains.get(str(item.get("code", "")), [])
    if taxonomy is not None and chain:
        out["type"] = taxonomy.label(str(chain[0]))
        cats: List[str] = []
        seen: set[str] = set()
        for code in chain:
            if code in {"ac5", "clas"}:
                continue
            lbl = taxonomy.label(code)
            if lbl and lbl.lower() not in seen:
                cats.append(lbl)
                seen.add(lbl.lower())
        if cats:
            out["type_categories"] = cats
    cr_code = str(item.get("class_restriction_code") or "").strip().lower()
    if cr_code and cr_code in class_names:
        out["class_restriction"] = class_names[cr_code]
    sm_code = str(item.get("staffmod_class_code") or "").strip().lower()
    if sm_code and sm_code in class_names:
        out["staffmod_class"] = class_names[sm_code]
    chain_for_inherent = type_chains.get(str(item.get("code", "")), []) or item.get("type_codes", [])
    if item.get("inherent_stats") and "blun" in chain_for_inherent:
        undead_text = ""
        if resolver is not None:
            res = resolver.resolve_property("dmg-undead", "", "50", "50")
            candidate = str(res.get("resolved_text", "") or "").strip()
            if candidate and not candidate.startswith("Unknown property"):
                undead_text = candidate
        if not undead_text and repo is not None:
            mod_str = resolve_localized_string(repo, "ModStr4f")
            if mod_str:
                undead_text = mod_str.replace("%+d", "+50").replace("%d", "50").replace("%%", "%")
        out["inherent_stats"] = [undead_text or "+50% Damage to Undead"]
    if resolver is not None:
        if "_raw_auto_prefix_mod_groups" in item:
            out["auto_prefix_summary"] = _collapse_base_mod_groups(
                item["_raw_auto_prefix_mod_groups"],
                resolver,
            )
        if "_raw_quality_bonus_mod_groups" in item:
            out["quality_bonus_summary"] = _collapse_base_mod_groups(
                item["_raw_quality_bonus_mod_groups"],
                resolver,
            )
    return out


def _project_base_families(
    families: List[Dict[str, Any]],
    ctx: LocaleProjectionContext,
) -> List[Dict[str, Any]]:
    out_families: List[Dict[str, Any]] = []
    for fam in families:
        members = [
            _project_base_item(
                m,
                ctx.bk_repo,
                ctx.bk_resolver,
                ctx.taxonomy,
                ctx.analyzed.bk_base_type_chains,
                ctx.bk_classes,
            )
            for m in fam.get("members", [])
        ]
        f_out = dict(fam)
        f_out["members"] = members
        if members:
            f_out["name"] = members[0]["name"]
        group_key = fam.get("group_key")
        if ctx.taxonomy is not None and group_key:
            f_out["group"] = ctx.taxonomy.group_label(str(group_key))
        class_tags = BaseItemAnalyzerService._family_class_tags(members)
        f_out["class_tags"] = class_tags
        f_out["summary"] = BaseItemAnalyzerService._family_summary(
            members,
            str(f_out.get("group") or ""),
            class_tags,
            int(f_out.get("max_sockets") or 0),
        )
        f_out["search_text"] = BaseItemAnalyzerService._family_search_text(
            members,
            str(f_out.get("group") or ""),
            class_tags,
        )
        out_families.append(f_out)
    return out_families


def _project_misc_groups(
    groups: List[Dict[str, Any]],
    repo: Optional[D2RepositoryProtocol],
    resolver: Optional[PropertyResolverService],
    translator: WikiTranslator,
    gem_mods: Dict[str, Dict[str, str]],
    taxonomy: Optional[ItemTypeTaxonomy] = None,
) -> List[Dict[str, Any]]:
    slot_labels = (
        socket_slot_labels(repo)
        if repo is not None
        else {"weapon": "Weapons", "helm": "Armor/Helms", "shield": "Shields"}
    )
    slot_cols = (
        ("weapon", "weaponMod"),
        ("helm", "helmMod"),
        ("shield", "shieldMod"),
    )
    misc_namestr_by_code: Dict[str, str] = {}
    if repo is not None:
        for row in repo.get_excel_table("misc"):
            m_code = str(row.get("code", "")).strip()
            if m_code and m_code not in misc_namestr_by_code:
                misc_namestr_by_code[m_code] = str(row.get("namestr") or row.get("name") or "").strip()
    out_groups: List[Dict[str, Any]] = []
    for grp in groups:
        g_out = dict(grp)
        ckey = str(grp.get("category_key") or "").strip()
        if ckey:
            fallback_cat = str(grp.get("category") or "")
            if ckey in {"runes", "gems", "scrlt", "keysr", "potis", "ammo"}:
                loc_cat = (resolve_localized_string(repo, ckey) if repo is not None else "") or fallback_cat
            elif ckey in {"crafting", "body", "quest", "other"}:
                loc_cat = fallback_cat
            else:
                loc_cat = (
                    (resolve_localized_string(repo, ckey) if repo is not None else "")
                    or (taxonomy.category_label(ckey) if taxonomy is not None else "")
                    or fallback_cat
                )
            g_out["category"] = loc_cat
        new_members: List[Dict[str, Any]] = []
        for m in grp.get("members", []):
            mo = dict(m)
            raw = m.get("raw_row") or {}
            code = str(m.get("code") or "").strip()
            if repo is not None:
                key = str(raw.get("namestr") or raw.get("name") or misc_namestr_by_code.get(code) or code).strip()
                if key:
                    loc_name = resolve_localized_string(repo, key)
                    if loc_name:
                        mo["name"] = loc_name
            gem_row = gem_mods.get(code)
            if resolver is not None and gem_row:
                socket_effects: Dict[str, List[str]] = {}
                socket_effects_by_slot: Dict[str, List[str]] = {}
                for slot_key, col_pref in slot_cols:
                    slot_label = slot_labels[slot_key]
                    tuples = []
                    for i in range(1, 4):
                        mc = str(gem_row.get(f"{col_pref}{i}Code", "") or "").strip()
                        if not mc or mc == "0":
                            continue
                        mp = str(gem_row.get(f"{col_pref}{i}Param", "") or "").strip()
                        mn = str(gem_row.get(f"{col_pref}{i}Min", "") or "").strip()
                        mx = str(gem_row.get(f"{col_pref}{i}Max", "") or "").strip()
                        tuples.append((mc, mp, mn, mx))
                    if tuples:
                        resolved = resolve_property_sequence(resolver, tuples)
                        lines = [str(p.get("resolved_text") or "").strip() for p in resolved if str(p.get("resolved_text") or "").strip()]
                        if lines:
                            socket_effects_by_slot[slot_key] = lines
                            socket_effects[slot_label] = lines
                mo["socket_slot_labels"] = dict(slot_labels)
                if socket_effects:
                    mo["socket_effects"] = socket_effects
                    mo["socket_effects_by_slot"] = socket_effects_by_slot
            new_members.append(mo)
        g_out["members"] = new_members
        out_groups.append(g_out)
    return out_groups


def _resolve_skill_tooltip(
    desc_row: Dict[str, str],
    repo: Optional[D2RepositoryProtocol],
    fallback: str,
) -> str:
    if repo is None or not desc_row:
        return fallback
    long_key = str(desc_row.get("str long", "")).strip()
    if long_key:
        txt = resolve_localized_string(repo, long_key)
        if txt:
            return txt
    short_key = str(desc_row.get("str short", "")).strip()
    if short_key:
        txt = resolve_localized_string(repo, short_key)
        if txt:
            return txt
    return fallback


def _format_generic_skill_label(text: str) -> str:
    if not text:
        return ""
    s = str(text).strip()
    colon_idx = s.find(":")
    pct_idx = s.find("%")
    if colon_idx != -1 and (pct_idx == -1 or colon_idx < pct_idx):
        return re.sub(r"\s+", " ", s[:colon_idx]).strip(" :-").strip()
    cleaned = _PLACEHOLDER_STRIP_RE.sub("", s.replace("%%", "%"))
    return re.sub(r"\s+", " ", cleaned).strip(": -").strip()


def _project_class_pages(
    class_pages: List[Dict[str, Any]],
    ctx: LocaleProjectionContext,
) -> List[Dict[str, Any]]:
    old_skilldescs = (
        {
            str(r.get("skilldesc", "")).strip().lower(): r
            for r in ctx.old_repo.get_excel_table("skilldesc")
            if r.get("skilldesc")
        }
        if ctx.old_repo is not None
        else {}
    )
    old_skills_by_id = (
        {
            str(r.get("skill", "")).strip().casefold(): r
            for r in ctx.old_repo.get_excel_table("skills")
            if r.get("skill")
        }
        if ctx.old_repo is not None
        else {}
    )
    bk_skill_source = SkillSource(ctx.bk_repo) if ctx.bk_repo is not None else None
    old_skill_source = SkillSource(ctx.old_repo) if ctx.old_repo is not None else None
    fact_i18n_by_canon = {label: f"skills.fact.{field.casefold()}" for field, label in BASE_FIELDS}
    fact_i18n_by_canon["Missile range"] = "skills.fact.missile_range"
    fact_i18n_by_canon["Skill tree page"] = "skills.fact.skill_tree_page"
    proc_i18n_by_key = {
        "melee_splash": ("skills.fact.proc_melee_splash", "Melee Splash"),
        "on_striking": ("skills.fact.proc_on_striking", "Chance to Cast on Striking"),
        "on_attack": ("skills.fact.proc_on_attack", "Chance to Cast on Attack"),
        "on_kill": ("skills.fact.proc_on_kill", "Chance to Cast on Kill"),
    }
    # Canonical -> localized skill lookup for quick synergy/ref translation.
    elem_map = {
        "fire": ("Fire", "fire"),
        "cold": ("Cold", "cold"),
        "ltng": ("Lightning", "ltng"),
        "lightning": ("Lightning", "ltng"),
        "pois": ("Poison", "pois"),
        "poison": ("Poison", "pois"),
        "mag": ("Magic", "mag"),
        "magic": ("Magic", "mag"),
        "phys": ("Physical", "phys"),
        "physical": ("Physical", "phys"),
        "stun": ("Stun", "stun"),
    }
    canon_elem_to_code = {en.casefold(): code for _, (en, code) in elem_map.items()}

    out_pages: List[Dict[str, Any]] = []
    for page in class_pages:
        p_out = dict(page)
        cid = str(page.get("class_id") or "").strip().lower()
        if cid in ctx.combined_classes:
            p_out["class_name"] = ctx.combined_classes[cid]

        tabs_out = dict(ctx.bk_tree_tabs.get(cid[:3].casefold()) or page.get("tree_tabs") or {})
        p_out["tree_tabs"] = tabs_out

        out_skills: List[Dict[str, Any]] = []
        for skill in page.get("skills", []):
            so = dict(skill)
            sid = str(skill.get("id") or "").strip()
            sid_low = sid.lower()
            raw_bk = ctx.analyzed.bk_skill_raw_by_id.get(sid.casefold(), {})
            bk_desc_key = str(raw_bk.get("skilldesc", "")).strip().lower()
            desc_bk = ctx.analyzed.bk_skilldesc_raw_by_name.get(bk_desc_key, {})
            raw_old = old_skills_by_id.get(sid.casefold(), {})
            old_desc_key = str(raw_old.get("skilldesc", "")).strip().lower()
            desc_old = old_skilldescs.get(old_desc_key, {})

            loc_name = ctx.bk_skill_names.get(sid.casefold()) or ctx.old_skill_names.get(sid.casefold()) or skill.get("name", "")
            so["name"] = loc_name

            if skill.get("tooltip"):
                tp = dict(skill["tooltip"])
                tp["label"] = ctx.translator.t_or(
                    "skills.fact.tooltip_description",
                    str(tp.get("label") or "In-game description"),
                )
                tp["old"] = _resolve_skill_tooltip(desc_old, ctx.old_repo, str(tp.get("old") or ""))
                tp["new"] = _resolve_skill_tooltip(desc_bk, ctx.bk_repo, str(tp.get("new") or ""))
                so["tooltip"] = tp

            if skill.get("facts"):
                new_facts = []
                for fact in skill["facts"]:
                    fo = dict(fact)
                    canon_label = str(fo.get("label") or "")
                    if canon_label == "Damage element":
                        old_code = canon_elem_to_code.get(str(fo.get("old") or "").strip().casefold(), "")
                        new_code = canon_elem_to_code.get(str(fo.get("new") or "").strip().casefold(), "")
                        if old_code and ctx.old_repo is not None:
                            fo["old"] = resolve_element_name(ctx.old_repo, old_code)
                        if new_code and ctx.bk_repo is not None:
                            fo["new"] = resolve_element_name(ctx.bk_repo, new_code)
                    if canon_label in fact_i18n_by_canon:
                        fo["label"] = ctx.translator.t_or(fact_i18n_by_canon[canon_label], canon_label)
                    elif canon_label.endswith(" · Full-damage targets"):
                        rec_prefix = canon_label[: -len(" · Full-damage targets")]
                        fo["label"] = ctx.translator.t("skills.fact.full_damage_targets", record=rec_prefix)
                    elif canon_label.endswith(" · Ally healing"):
                        rec_prefix = canon_label[: -len(" · Ally healing")]
                        fo["label"] = ctx.translator.t("skills.fact.ally_healing", record=rec_prefix)
                    new_facts.append(fo)
                so["facts"] = new_facts

            if skill.get("proc_rows"):
                proc_out = []
                for prow in skill["proc_rows"]:
                    po = dict(prow)
                    pkey = str(prow.get("key") or "")
                    if pkey in proc_i18n_by_key:
                        i18n_key, fallback_lbl = proc_i18n_by_key[pkey]
                        po["label"] = ctx.translator.t_or(i18n_key, str(po.get("label") or fallback_lbl))
                    proc_out.append(po)
                so["proc_rows"] = proc_out

            if skill.get("damage"):
                dmg = dict(skill["damage"])
                for side_key, repo in (("old", ctx.old_repo), ("new", ctx.bk_repo)):
                    if isinstance(dmg.get(side_key), dict) and repo is not None:
                        side = dict(dmg[side_key])
                        if isinstance(side.get("components"), list):
                            side["components"] = [
                                {**c, "label": resolve_element_name(repo, str(c.get("code") or ""))}
                                for c in side["components"]
                            ]
                        dmg[side_key] = side
                so["damage"] = dmg

            if skill.get("references"):
                refs_out = []
                for ref in skill["references"]:
                    ro = dict(ref)
                    canon_ref = str(ref.get("name") or "").strip()
                    loc_ref = ctx.bk_skill_names.get(f"canon:{canon_ref.casefold()}") or ctx.bk_skill_names.get(canon_ref.casefold())
                    if loc_ref:
                        ro["name"] = loc_ref
                    refs_out.append(ro)
                so["references"] = refs_out

            if skill.get("synergy_rows"):
                before_syn: Dict[Tuple[str, str], Tuple[str, str]] = {}
                after_syn: Dict[Tuple[str, str], Tuple[str, str]] = {}
                if raw_old and ctx.old_repo is not None and old_skill_source is not None:
                    snap_old = {
                        "records": {
                            f"skills:{sid_low}": {"row": raw_old},
                            **({f"skilldesc:{old_desc_key}": {"row": desc_old}} if old_desc_key else {}),
                        }
                    }
                    before_syn = synergy_entries(snap_old, sid_low, ctx.old_repo, source=old_skill_source)
                if raw_bk and ctx.bk_repo is not None and bk_skill_source is not None:
                    snap_bk = {
                        "records": {
                            f"skills:{sid_low}": {"row": raw_bk},
                            **({f"skilldesc:{bk_desc_key}": {"row": desc_bk}} if bk_desc_key else {}),
                        }
                    }
                    after_syn = synergy_entries(snap_bk, sid_low, ctx.bk_repo, source=bk_skill_source)
                syn_identities = list(dict.fromkeys([*after_syn, *before_syn]))
                if len(syn_identities) == len(skill["synergy_rows"]):
                    syn_out = []
                    for orig_syn, identity in zip(skill["synergy_rows"], syn_identities):
                        sy = dict(orig_syn)
                        lbl_txt = (after_syn.get(identity) or before_syn[identity])[0]
                        if lbl_txt:
                            sy["label"] = lbl_txt
                        sy["old"] = before_syn.get(identity, ("", ""))[1]
                        sy["new"] = after_syn.get(identity, ("", ""))[1]
                        syn_out.append(sy)
                else:
                    syn_out = []
                    for syn in skill["synergy_rows"]:
                        sy = dict(syn)
                        canon_lbl = str(syn.get("label") or "").strip()
                        loc_lbl = ctx.bk_skill_names.get(f"canon:{canon_lbl.casefold()}") or ctx.bk_skill_names.get(canon_lbl.casefold())
                        if loc_lbl:
                            sy["label"] = loc_lbl
                        syn_out.append(sy)
                so["synergy_rows"] = syn_out

            # Rebuild search_text with localized name and tooltip.
            so["search_text"] = " ".join(
                part
                for part in (
                    loc_name,
                    sid,
                    str(so.get("tooltip", {}).get("new") or ""),
                    str(skill.get("search_text") or ""),
                )
                if part
            )
            out_skills.append(so)
        p_out["skills"] = out_skills
        out_pages.append(p_out)
    return out_pages


def _project_classic_contexts(
    classic_contexts: Dict[str, Dict[str, Any]],
    ctx: LocaleProjectionContext,
    class_pages: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Dict[str, Any]]:
    if not classic_contexts:
        return {}
    skill_analyzer = SkillAnalyzerService(ctx.bk_repo) if ctx.bk_repo is not None else None
    canon_tabs_by_class: Dict[str, Dict[str, str]] = {}
    for cp in class_pages or ():
        cid = str(cp.get("class_id") or "").strip().lower()
        if cid:
            canon_tabs_by_class[cid] = dict(cp.get("tree_tabs") or {})
    out_contexts: Dict[str, Dict[str, Any]] = {}
    for cc, classic in classic_contexts.items():
        c_out = dict(classic)
        canon_tabs = canon_tabs_by_class.get(cc.lower(), {})
        loc_tabs = ctx.bk_tree_tabs.get(cc[:3].casefold(), {})
        canon_to_loc_tab = {
            str(canon_lbl).casefold(): loc_tabs[tid]
            for tid, canon_lbl in canon_tabs.items()
            if tid in loc_tabs and canon_lbl
        }

        def _localize_skill(sk: Dict[str, Any]) -> Dict[str, Any]:
            so = dict(sk)
            slug = str(sk.get("slug") or "")
            meta = ctx.analyzed.bk_classic_skill_meta.get(slug, {})
            raw_s = meta.get("raw_row") or {}
            dr = meta.get("desc_row") or {}
            sid = str(meta.get("raw_id") or sk.get("id") or "").strip()
            if sid and sid.casefold() in ctx.bk_skill_names:
                so["name"] = ctx.bk_skill_names[sid.casefold()]
            if ctx.bk_repo is not None and dr:
                loc_desc = _resolve_skill_tooltip(dr, ctx.bk_repo, str(sk.get("description") or ""))
                if loc_desc:
                    so["description"] = loc_desc
            so["oneliner"] = _skill_oneliner(str(so.get("description") or ""))
            if ctx.bk_repo is not None and dr and sk.get("effects"):
                eff_labels: List[str] = []
                for idx in range(1, 7):
                    if not dr.get(f"descline{idx}") or dr.get(f"descline{idx}") == "0":
                        continue
                    tkey = str(dr.get(f"desctexta{idx}", "") or "").lower()
                    raw_txt = ctx.bk_repo.get_string(tkey) or str(dr.get(f"desctexta{idx}", "") or "")
                    if tkey in _POISON_DURATION_KEYS:
                        etype = str(raw_s.get("EType", "") or "").strip().lower()
                        dur = _format_generic_skill_label(resolve_localized_string(ctx.bk_repo, "strskill20") or "Duration")
                        lbl = f"{resolve_element_name(ctx.bk_repo, etype)} {dur}".strip() if etype else dur
                    elif tkey in _COLD_DURATION_KEYS:
                        dur = _format_generic_skill_label(resolve_localized_string(ctx.bk_repo, "strskill20") or "Duration")
                        lbl = f"{resolve_element_name(ctx.bk_repo, 'cold')} {dur}".strip()
                    else:
                        lbl = _format_generic_skill_label(raw_txt)
                    eff_labels.append(lbl)
                new_effects = []
                for e_idx, eff in enumerate(sk.get("effects", [])):
                    eo = dict(eff)
                    if e_idx < len(eff_labels) and eff_labels[e_idx]:
                        eo["effect"] = eff_labels[e_idx]
                    new_effects.append(eo)
                so["effects"] = new_effects
            if sk.get("proc_rows"):
                proc_by_key = {
                    "melee_splash": ("skills.fact.proc_melee_splash", "Melee Splash"),
                    "on_striking": ("skills.fact.proc_on_striking", "Chance to Cast on Striking"),
                    "on_attack": ("skills.fact.proc_on_attack", "Chance to Cast on Attack"),
                    "on_kill": ("skills.fact.proc_on_kill", "Chance to Cast on Kill"),
                }
                proc_by_canon = {v[1].casefold(): v for v in proc_by_key.values()}
                new_procs = []
                for prow in sk["proc_rows"]:
                    po = dict(prow)
                    pkey = str(prow.get("key") or "")
                    canon_lbl = str(prow.get("label") or "")
                    spec = proc_by_key.get(pkey) or proc_by_canon.get(canon_lbl.casefold())
                    if spec is not None:
                        po["label"] = ctx.translator.t_or(spec[0], spec[1])
                    new_procs.append(po)
                so["proc_rows"] = new_procs
            if skill_analyzer is not None and dr and meta.get("syn_specs") and sk.get("synergies"):
                new_syns: List[Dict[str, str]] = []
                for dsc, syn_idx, _lid, _ta, _tb in meta["syn_specs"]:
                    syn_entry = skill_analyzer._format_synergy_effect(dr, dsc, syn_idx, raw_s)
                    if syn_entry:
                        new_syns.append(syn_entry)
                if new_syns:
                    so["synergies"] = new_syns
            search_parts = [
                str(so.get("name") or ""),
                sid,
                str(so.get("description") or ""),
                *(str(eff.get("effect") or "") for eff in so.get("effects", ())),
                *(f"{row.get('label', '')} {row.get('value', '')}" for row in so.get("proc_rows", ())),
                *(f"{row.get('label', '')} {row.get('value', '')}" for row in so.get("mechanic_rows", ())),
                *(f"{syn.get('name', '')} {syn.get('effect', '')}" for syn in so.get("synergies", ())),
            ]
            so["search_text"] = " ".join(p for p in search_parts if p)
            return so

        skill_map: Dict[str, Dict[str, Any]] = {}
        new_skills: List[Dict[str, Any]] = []
        for sk in classic.get("skills", []):
            loc_sk = _localize_skill(sk)
            new_skills.append(loc_sk)
            skill_map[str(loc_sk.get("slug") or "")] = loc_sk
        new_groups = []
        for grp in classic.get("groups", []):
            go = dict(grp)
            orig_title = str(grp.get("title") or "").strip()
            if orig_title.casefold() in canon_to_loc_tab:
                go["title"] = canon_to_loc_tab[orig_title.casefold()]
            go["skills"] = [skill_map.get(str(sk.get("slug") or ""), _localize_skill(sk)) for sk in grp.get("skills", [])]
            new_groups.append(go)
        c_out["skills"] = new_skills
        c_out["groups"] = new_groups
        out_contexts[cc] = c_out
    return out_contexts


def _project_affix_tier(
    tier: Dict[str, Any],
    repo: Optional[D2RepositoryProtocol],
    resolver: Optional[PropertyResolverService],
    loc_item_types: Dict[str, str],
    taxonomy: Optional[ItemTypeTaxonomy],
    loc_classes: Dict[str, str],
    translator: WikiTranslator,
) -> Dict[str, Any]:
    out = dict(tier)
    sigs = tier.get("property_signatures") or []
    if resolver is not None and sigs:
        tuples = [
            (
                str(s.get("code", "")),
                str(s.get("param", "")),
                str(s.get("min_val", "")),
                str(s.get("max_val", "")),
            )
            for s in sigs
            if str(s.get("code", "")).strip()
        ]
        if tuples:
            details = resolver.resolve_property_list(tuples)
            out["properties"] = tuple(str(d.get("resolved_text") or "") for d in details if d.get("resolved_text"))
    item_types = tier.get("item_types") or {}
    if isinstance(item_types, dict):
        loc_it = {code: _format_ref_type_with_code(loc_item_types, taxonomy, code, lbl) for code, lbl in item_types.items()}
        out["item_types"] = loc_it
    else:
        loc_it = {}
    excludes = tier.get("excludes") or {}
    if isinstance(excludes, dict):
        loc_ex = {code: _format_ref_type_with_code(loc_item_types, taxonomy, code, lbl) for code, lbl in excludes.items()}
        out["excludes"] = loc_ex
    else:
        loc_ex = {}

    # Rebuild settings and setting_entries cleanly in target locale.
    new_entries: List[Tuple[str, str]] = []
    new_settings: List[str] = []
    setting_sigs = tier.get("setting_signatures") or []
    if setting_sigs:
        for pair in setting_sigs:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            kind, canon_val = str(pair[0]), str(pair[1])
            if kind == "itype":
                text = f"{translator.t_or('affixes.setting.item_types', 'Item types')} · {', '.join(loc_it.values())}" if loc_it else ""
            elif kind == "etype":
                text = f"{translator.t_or('affixes.setting.excludes', 'Excludes')} · {', '.join(loc_ex.values())}" if loc_ex else ""
            elif kind == "spawnable":
                key_tpl = _SPAWN_TEXT_KEYS.get(canon_val)
                if key_tpl:
                    text = translator.t_or(key_tpl[0], key_tpl[1])
                elif canon_val.startswith("disabled:"):
                    flag = canon_val.split(":", 1)[1]
                    if flag in ("0", ""):
                        text = translator.t_or("affixes.spawn_disabled", "Disabled")
                    else:
                        text = f"{translator.t_or('affixes.setting.spawn_flag', 'Spawn flag')} {flag}"
                else:
                    text = canon_val
            elif kind == "rare":
                text = (
                    translator.t_or("affixes.setting.can_roll_rares", "Can roll on rares")
                    if canon_val == "1"
                    else translator.t_or("affixes.setting.no_rare_rolls", "No rare rolls")
                )
            elif kind == "class":
                cls_lbl = loc_classes.get(canon_val.casefold(), canon_val)
                text = f"{translator.t_or('common.class', 'Class')} {cls_lbl}"
            else:
                text = f"{kind} {canon_val}"
                for orig_k, orig_txt in tier.get("setting_entries", ()):
                    if orig_k == kind:
                        lbl_prefix = translator.t_or(f"affixes.setting.{kind}", orig_txt.rsplit(" ", 1)[0])
                        text = f"{lbl_prefix} {canon_val}"
                        break
            if text:
                new_entries.append((kind, text))
                new_settings.append(text)
        if new_settings:
            out["setting_entries"] = new_entries
            out["settings"] = tuple(new_settings)
    return out


def _project_reference_pages(
    pages: List[Dict[str, Any]],
    coverage: Dict[str, Any],
    ctx: LocaleProjectionContext,
    bk_ref_cache: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    # Build affix lookup by table+enUS label -> raw Name key so affixes localize cleanly.
    raw_name_by_table_label: Dict[Tuple[str, str], str] = {}
    if ctx.bk_repo is not None:
        for table, name_map in ctx.analyzed.canon_affix_rows.items():
            for raw_rows in name_map.values():
                for r in raw_rows:
                    key = str(r.get("Name", "")).strip()
                    canon_lbl = str(ctx.bk_repo.get_canonical_string(key) or key).strip()
                    if canon_lbl and key:
                        raw_name_by_table_label.setdefault((table, canon_lbl.casefold()), key)

    ref_svc: Optional[ReferenceAnalyzerService] = None
    config_by_table: Optional[Dict[str, Dict[str, Any]]] = None

    def _get_ref_svc() -> ReferenceAnalyzerService:
        nonlocal ref_svc
        if ref_svc is None:
            ref_svc = ReferenceAnalyzerService(ctx.bk_repo, ctx.bk_resolver)
        return ref_svc

    out_pages: List[Dict[str, Any]] = []
    for page in pages:
        slug = str(page.get("slug") or "")
        if slug not in ("affixes", "automagic") and bk_ref_cache is not None and slug in bk_ref_cache:
            out_pages.append(bk_ref_cache[slug])
            continue
        p_out = dict(page)
        if slug == AFFIX_FUNCTIONS_SLUG:
            if ctx.bk_repo is not None:
                if (
                    ctx.bk_resolver is not None
                    and not hasattr(ctx.bk_resolver, "_canonical_resolver_cache")
                    and ctx.baseline.recipe_service is not None
                ):
                    ctx.bk_resolver._canonical_resolver_cache = ctx.baseline.recipe_service.resolver
                p_out["sections"] = affix_function_groups(_get_ref_svc())
            if bk_ref_cache is not None:
                bk_ref_cache[slug] = p_out
        elif slug in ("affixes", "automagic"):
            combined_ref_types = {**ctx.old_ref_item_types, **ctx.bk_ref_item_types}
            combined_classes = {**ctx.old_classes, **ctx.bk_classes}
            new_sections = []
            for sec in page.get("sections", []):
                so = dict(sec)
                table = str(sec.get("table") or "")
                if "comparison_rows" in sec:
                    new_comp_rows = []
                    for crow in sec["comparison_rows"]:
                        co = dict(crow)
                        canon_lbl = str(crow.get("label") or "").strip()
                        raw_key = raw_name_by_table_label.get((table, canon_lbl.casefold()), "")
                        if ctx.bk_repo is not None and raw_key:
                            loc_lbl = resolve_localized_string(ctx.bk_repo, raw_key)
                            if loc_lbl:
                                co["label"] = loc_lbl
                        co["old"] = [
                            _project_affix_tier(t, ctx.old_repo, ctx.old_resolver, combined_ref_types, ctx.old_taxonomy, combined_classes, ctx.translator)
                            for t in crow.get("old", [])
                        ]
                        co["new"] = [
                            _project_affix_tier(t, ctx.bk_repo, ctx.bk_resolver, combined_ref_types, ctx.taxonomy, combined_classes, ctx.translator)
                            for t in crow.get("new", [])
                        ]
                        co["search_text"] = " ".join(
                            str(p)
                            for p in (
                                co["label"],
                                canon_lbl,
                                *(p for t in co["old"] + co["new"] for p in (*t.get("properties", ()), *t.get("settings", ()))),
                            )
                            if p
                        )
                        new_comp_rows.append(co)
                    so["comparison_rows"] = new_comp_rows
                new_sections.append(so)
            p_out["sections"] = new_sections
        else:
            # Generic reference sections: re-run ReferenceAnalyzerService._section(config)
            # on the target locale repo + cached resolver for full field & property parity.
            if ctx.bk_repo is not None:
                svc = _get_ref_svc()
                if config_by_table is None:
                    config_by_table = {
                        tbl_cfg["name"]: tbl_cfg
                        for grp_cfg in REFERENCE_GROUPS
                        for tbl_cfg in grp_cfg.get("tables", ())
                        if tbl_cfg.get("name")
                    }
                new_secs = []
                for sec in page.get("sections", []):
                    tbl = str(sec.get("table") or "")
                    cfg = config_by_table.get(tbl)
                    if cfg is not None:
                        new_secs.append(svc._section(cfg))
                    else:
                        new_secs.append(sec)
                p_out["sections"] = new_secs
            if bk_ref_cache is not None:
                bk_ref_cache[slug] = p_out
        out_pages.append(p_out)
    return out_pages, dict(coverage)


def _project_recipes(
    ctx: LocaleProjectionContext,
    bk_recipe_cache: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    service = ctx.baseline.recipe_service
    if service is None:
        return list(ctx.baseline.recipe_groups), dict(ctx.baseline.recipe_pages_data)

    # Shallow-clone the analyzed CubeAnalyzerService keeping all heavy parsed tables
    # and swapping only the lightweight locale repo / resolver / taxonomy / string maps.
    def _init_cube_service_locale(
        base_svc: Any,
        repo: Optional[D2RepositoryProtocol],
        retail_repo: Optional[D2RepositoryProtocol],
        resolver: Optional[PropertyResolverService],
        taxonomy: Optional[ItemTypeTaxonomy],
        cached_maps: Optional[Tuple[Dict[str, Dict[str, str]], Dict[str, Dict[str, str]]]] = None,
    ) -> Any:
        svc = copy.copy(base_svc)
        svc.repo = repo
        svc.retail_repo = retail_repo
        svc.resolver = resolver or base_svc.resolver
        svc.taxonomy = taxonomy or base_svc.taxonomy
        svc._condensed_recipe_ids = set()
        if cached_maps is not None:
            svc.unique_items_by_name, svc.set_items_by_name = cached_maps
        elif repo is not None:
            u_map: Dict[str, Dict[str, str]] = {}
            for r in repo.get_excel_table("uniqueitems"):
                idx = str(r.get("index", "")).strip()
                if not idx:
                    continue
                u_map.setdefault(idx.casefold(), r)
                loc = resolve_localized_string(repo, idx)
                if loc:
                    u_map.setdefault(loc.casefold(), r)
            svc.unique_items_by_name = u_map

            s_map: Dict[str, Dict[str, str]] = {}
            for r in repo.get_excel_table("setitems"):
                idx = str(r.get("index", "")).strip()
                if not idx:
                    continue
                s_map.setdefault(idx.casefold(), r)
                loc = resolve_localized_string(repo, idx)
                if loc:
                    s_map.setdefault(loc.casefold(), r)
            svc.set_items_by_name = s_map
        return svc

    cached_bk_maps = bk_recipe_cache.get("maps") if bk_recipe_cache is not None else None
    loc_svc = _init_cube_service_locale(
        service,
        ctx.bk_repo,
        ctx.old_repo,
        ctx.bk_resolver,
        ctx.taxonomy,
        cached_maps=cached_bk_maps,
    )
    if bk_recipe_cache is not None and cached_bk_maps is None:
        bk_recipe_cache["maps"] = (loc_svc.unique_items_by_name, loc_svc.set_items_by_name)
    active_cache: Optional[Dict[Any, Dict[str, Any]]] = (
        bk_recipe_cache.setdefault("active_by_key", {}) if bk_recipe_cache is not None else None
    )
    old_svc: Optional[Any] = None

    def _proj_recipe(rec: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal old_svc
        raw = rec.get("raw_row") or {}
        if not raw:
            return dict(rec)
        status = rec.get("status")
        if status == "removed" and ctx.old_repo is not None:
            if old_svc is None:
                old_svc = _init_cube_service_locale(service, ctx.old_repo, None, ctx.old_resolver, ctx.old_taxonomy)
            ro = old_svc.analyze_recipe(raw, status=status)
            if rec.get("id"):
                ro["id"] = rec["id"]
            return ro
        cache_key = (str(rec.get("id") or ""), tuple(sorted(raw.items()))) if active_cache is not None else None
        if cache_key is not None and cache_key in active_cache:
            cached_ro = active_cache[cache_key]
            ro = dict(cached_ro)
            ro["status"] = status
            return ro
        ro = loc_svc.analyze_recipe(raw, status=status)
        if rec.get("id"):
            ro["id"] = rec["id"]
        if cache_key is not None:
            active_cache[cache_key] = dict(ro)
        return ro

    loc_raw = [_proj_recipe(r) for r in ctx.baseline.raw_recipes]
    raw_by_group: Dict[str, List[Dict[str, Any]]] = {}
    for rec in loc_raw:
        raw_by_group.setdefault(loc_svc._recipe_group_name(rec), []).append(rec)

    loc_groups: List[Dict[str, Any]] = []
    for grp in ctx.baseline.recipe_groups:
        go = dict(grp)
        gname = str(grp.get("name") or "")
        group_raw = raw_by_group.get(gname, [])
        if gname == "Corruption Recipes":
            go["corruption_summaries"] = loc_svc._corruption_summaries(group_raw)
        go["recipes"] = sorted(loc_svc._display_recipes(gname, group_raw), key=loc_svc._recipe_sort_key)
        loc_groups.append(go)
    active_raw = [r for r in loc_raw if r.get("status") != "removed"]
    pages_data = RecipePresentationBuilder(loc_svc, active_raw, loc_groups).build()
    return loc_groups, pages_data


def _resolve_immunity_label(repo: Optional[D2RepositoryProtocol], translator: WikiTranslator, code: str) -> Tuple[str, str]:
    elem = resolve_element_name(repo, code) if repo is not None else code.title()
    if repo is not None:
        immune_text = resolve_immunity_label(repo, code)
        if immune_text:
            return elem, immune_text
    tpl_key = "areas.immune_to"
    immune_text = translator.t(tpl_key, element=elem)
    if immune_text == tpl_key:
        immune_text = f"Immune to {elem}"
    return elem, immune_text


def _project_areas(areas: List[Dict[str, Any]], ctx: LocaleProjectionContext) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    lvl_map = ctx.analyzed.level_namestr_by_id
    mon_map = ctx.analyzed.mon_namestr_by_id
    for area in areas:
        ao = dict(area)
        lvl_id = str(area.get("level_id") or "").strip()
        nkey = lvl_map.get(lvl_id) or ""
        if ctx.bk_repo is not None and nkey:
            loc_name = resolve_localized_string(ctx.bk_repo, nkey)
            if loc_name:
                ao["display_name"] = loc_name
        act_id = area.get("act_id")
        if ctx.bk_repo is not None and act_id is not None and int(act_id) >= 0:
            ao["act"] = resolve_act_name(ctx.bk_repo, int(act_id))
        elif act_id in _CANON_ACT_KEY:
            ao["act"] = ctx.translator.t_or(_CANON_ACT_KEY[act_id], _CANON_ACT_LABELS[act_id])

        imms = list(area.get("possible_immunities") or [])
        imm_labels: Dict[str, str] = {}
        imm_descs: Dict[str, str] = {}
        for code in imms:
            code_str = str(code)
            elem, desc = _resolve_immunity_label(ctx.bk_repo, ctx.translator, code_str)
            imm_labels[code_str] = elem
            imm_descs[code_str] = desc
        if not imms and isinstance(area.get("immunity_labels"), dict):
            for code_str in area["immunity_labels"]:
                elem, desc = _resolve_immunity_label(ctx.bk_repo, ctx.translator, str(code_str))
                imm_labels[str(code_str)] = elem
                imm_descs[str(code_str)] = desc
        ao["immunity_labels"] = imm_labels
        ao["immunity_descriptions"] = imm_descs

        pool_out = []
        for mob in area.get("monster_pool", []) or []:
            mo = dict(mob)
            mid = str(mob.get("id") or "").strip()
            mn_key = mon_map.get(mid) or ""
            if ctx.bk_repo is not None and mn_key:
                loc_m = resolve_localized_string(ctx.bk_repo, mn_key)
                if loc_m:
                    mo["name"] = loc_m
            pool_out.append(mo)
        ao["monster_pool"] = pool_out

        ao["search_text"] = " ".join(
            part
            for part in (
                str(ao.get("display_name") or ""),
                str(ao.get("internal_name") or ""),
                str(ao.get("act") or ""),
                " ".join(str(m.get("name") or "") for m in pool_out),
                " ".join(imm_labels.values()),
                " ".join(imm_descs.values()),
            )
            if part
        )
        out.append(ao)
    return out


def _project_monsters(groups: List[Dict[str, Any]], ctx: LocaleProjectionContext) -> List[Dict[str, Any]]:
    lvl_map = ctx.analyzed.level_namestr_by_id
    mon_map = ctx.analyzed.mon_namestr_by_id
    out_groups: List[Dict[str, Any]] = []
    for grp in groups:
        go = dict(grp)
        new_monsters: List[Dict[str, Any]] = []
        for mob in grp.get("monsters", []):
            mo = dict(mob)
            mid = str(mob.get("id") or "").strip()
            nkey = mon_map.get(mid) or ""
            if ctx.bk_repo is not None and nkey:
                loc_m = resolve_localized_string(ctx.bk_repo, nkey)
                if loc_m:
                    mo["name"] = loc_m

            imm_codes = list(mob.get("immunities_hell") or [])
            details = []
            labels = []
            for code in imm_codes:
                elem, imm_lbl = _resolve_immunity_label(ctx.bk_repo, ctx.translator, str(code))
                details.append({"code": code, "label": elem, "immunity_label": imm_lbl})
                labels.append(imm_lbl)
            if details:
                mo["immunity_details_hell"] = details
                mo["immunity_labels_hell"] = labels

            spawn_out = []
            for area_name in mob.get("spawn_areas", []) or []:
                akey = lvl_map.get(f"name:{area_name}") or ""
                if ctx.bk_repo is not None and akey:
                    loc_a = resolve_localized_string(ctx.bk_repo, akey)
                    spawn_out.append(loc_a or area_name)
                else:
                    spawn_out.append(area_name)
            mo["spawn_areas"] = spawn_out
            new_monsters.append(mo)
        go["monsters"] = new_monsters
        out_groups.append(go)
    return out_groups


def _project_mercenaries(data: Dict[str, Any], ctx: LocaleProjectionContext) -> Dict[str, Any]:
    if not data:
        return {}
    out = dict(data)

    def _skill_display(skill_code: str, resolver: Optional[PropertyResolverService], repo: Optional[D2RepositoryProtocol]) -> str:
        if not skill_code:
            return ""
        if resolver is not None:
            res = resolver.resolve_skill_name(skill_code)
            if res:
                return res
        return (resolve_localized_string(repo, skill_code) if repo is not None else "") or skill_code

    def _project_row(row: Dict[str, Any]) -> Dict[str, Any]:
        ro = dict(row)
        cur = row.get("current") or {}
        ret = row.get("retail") or {}
        src_row = cur or ret
        src_repo = ctx.bk_repo if cur else ctx.old_repo
        src_resolver = ctx.bk_resolver if cur else ctx.old_resolver

        diff_raw = str(src_row.get("Difficulty") or "").strip()
        diff_slug = str(row.get("difficulty_slug") or "").strip().lower()
        diff_id = str(row.get("difficulty_id") or "").strip() or (
            diff_raw if diff_raw in {"1", "2", "3"} else _DIFFICULTY_CANON_TO_ID.get(diff_slug, "")
        )
        if src_repo is not None and (diff_id or diff_raw):
            ro["difficulty"] = resolve_difficulty_name(src_repo, diff_id or diff_raw)

        if cur:
            ro["current_skills"] = {
                f"Skill{i}": _skill_display(str(cur.get(f"Skill{i}", "") or "").strip(), ctx.bk_resolver, ctx.bk_repo)
                for i in range(1, 7)
                if str(cur.get(f"Skill{i}", "") or "").strip()
            }
        if ret:
            ro["retail_skills"] = {
                f"Skill{i}": _skill_display(str(ret.get(f"Skill{i}", "") or "").strip(), ctx.old_resolver, ctx.old_repo)
                for i in range(1, 7)
                if str(ret.get(f"Skill{i}", "") or "").strip()
            }

        canon_group = str(row.get("canonical_group") or row.get("name") or "").strip()
        variant_key = str(row.get("variant_key") or "").strip()
        if src_repo is not None:
            hire_key = str(src_row.get("Hireling") or "").strip()
            loc_g = (
                (resolve_localized_string(src_repo, canon_group) if canon_group else "")
                or (resolve_localized_string(src_repo, hire_key) if hire_key else "")
            )
            if loc_g:
                ro["name"] = loc_g
            hire_desc = str(src_row.get("HireDesc") or "").strip()
            s1 = str(src_row.get("Skill1") or "").strip()
            if hire_desc:
                ro["variant"] = resolve_localized_string(src_repo, hire_desc) or hire_desc
            elif s1:
                ro["variant"] = _skill_display(s1, src_resolver, src_repo)
            elif variant_key:
                ro["variant"] = resolve_localized_string(src_repo, variant_key) or str(row.get("variant") or variant_key)
        return ro

    out["rows"] = [_project_row(row) for row in data.get("rows", [])]
    if "summary" in data and isinstance(data["summary"], dict):
        out["summary"] = dict(data["summary"])
    return out


def _project_mechanics(summary: Dict[str, Any], ctx: LocaleProjectionContext) -> Dict[str, Any]:
    out = dict(summary)
    if summary.get("difficulty_changes") and ctx.bk_repo is not None:
        new_diffs = []
        for ch in summary["difficulty_changes"]:
            co = dict(ch)
            d_raw = str(ch.get("difficulty") or "").strip().casefold()
            d_key = str(ch.get("difficulty_id") or "").strip() or _DIFFICULTY_CANON_TO_ID.get(d_raw, "")
            if d_key:
                co["difficulty"] = resolve_difficulty_name(ctx.bk_repo, d_key)
            new_diffs.append(co)
        out["difficulty_changes"] = new_diffs
    return out


def _project_drop_weights(groups: List[Dict[str, Any]], ctx: LocaleProjectionContext) -> List[Dict[str, Any]]:
    item_loc_by_canon: Dict[str, str] = {}
    if ctx.bk_repo is not None:
        for fam in ("unique", "set"):
            for entry in ctx.analyzed.bk_items.get(fam, []):
                raw = entry.get("raw_row") or {}
                idx = str(raw.get("index") or entry.get("canonical_name") or "").strip()
                canon = str(entry.get("canonical_name") or entry.get("name") or "").strip()
                if idx and canon:
                    loc = resolve_localized_string(ctx.bk_repo, idx)
                    if loc:
                        item_loc_by_canon[canon.casefold()] = loc
    out_groups: List[Dict[str, Any]] = []
    for grp in groups:
        go = dict(grp)
        bcode = str(grp.get("base_code") or "").strip()
        if bcode and bcode in ctx.bk_base_names:
            go["base_name"] = ctx.bk_base_names[bcode]
        cands_out = []
        for cand in grp.get("candidates", []):
            co = dict(cand)
            cname = str(cand.get("name") or "").strip()
            if cname.casefold() in item_loc_by_canon:
                co["name"] = item_loc_by_canon[cname.casefold()]
            cands_out.append(co)
        go["candidates"] = cands_out
        search_terms = [str(go.get("base_name") or ""), str(grp.get("base_name") or ""), bcode]
        for cand in cands_out:
            for term in (cand.get("id"), cand.get("name")):
                if term and str(term) not in search_terms:
                    search_terms.append(str(term))
        go["search_text"] = " ".join(p for p in search_terms if p)
        out_groups.append(go)
    return out_groups


def _project_drop_sources(data: Dict[str, Any], ctx: LocaleProjectionContext) -> Dict[str, Any]:
    if not data:
        return {}
    out = dict(data)
    mon_map = ctx.analyzed.mon_namestr_by_id
    su_map = ctx.analyzed.su_namestr_by_canon
    new_rows: List[Dict[str, Any]] = []
    for row in data.get("rows", []):
        ro = dict(row)
        entries_out = []
        for ent in row.get("entries", []):
            eo = dict(ent)
            code = str(ent.get("code") or "").strip()
            if ent.get("kind") == "item" and code in ctx.bk_base_names:
                eo["label"] = ctx.bk_base_names[code]
            entries_out.append(eo)
        ro["entries"] = entries_out

        msrc_out = []
        for src in row.get("monster_sources", []):
            so = dict(src)
            mid = str(src.get("id") or "").strip()
            nkey = mon_map.get(mid) or ""
            if ctx.bk_repo is not None and nkey:
                loc = resolve_localized_string(ctx.bk_repo, nkey)
                if loc:
                    so["name"] = loc
            msrc_out.append(so)
        ro["monster_sources"] = msrc_out

        srcs_out = []
        for src in row.get("sources", []):
            so = dict(src)
            canon = str(src.get("name") or "").strip()
            nkey = mon_map.get(f"name:{canon}") or su_map.get(canon) or ""
            if ctx.bk_repo is not None and nkey:
                loc = resolve_localized_string(ctx.bk_repo, nkey)
                if loc:
                    so["name"] = loc
            srcs_out.append(so)
        ro["sources"] = srcs_out

        ro["search_text"] = " ".join(
            part
            for part in (
                str(ro.get("name") or ""),
                str(ro.get("group") or ""),
                str(ro.get("level") or ""),
                " ".join(str(e.get("label") or "") for e in entries_out),
                " ".join(str(e.get("code") or "") for e in entries_out),
                " ".join(str(s.get("name") or "") for s in srcs_out),
            )
            if part
        )
        new_rows.append(ro)
    out["rows"] = new_rows
    return out


def project_wiki_site(
    analyzed: AnalyzedWikiBuild,
    baseline_key: str = "retail",
    locale: Optional[str] = None,
    *,
    output_dir: Optional[str] = None,
    asset_root_prefix: str = "",
    emit_shared_assets: bool = True,
    shared_revisions: Optional[Dict[str, Dict[str, str]]] = None,
    revision_slots: Optional[str] = None,
    bk_cache: Optional[Dict[str, Any]] = None,
    skip_revisions: bool = False,
) -> WikiSiteDTO:
    """Project an :class:`AnalyzedWikiBuild` into a complete localized :class:`WikiSiteDTO`.

    This performs ZERO gameplay analysis, ZERO git history collection, ZERO
    baseline matching, and ZERO DOM parsing.
    """
    from d2lib.wiki.generator import WikiContentBuilder

    if baseline_key not in analyzed.baselines:
        raise KeyError(f"Unknown baseline {baseline_key!r}; expected one of {tuple(analyzed.baselines)}")

    baseline = analyzed.baselines[baseline_key]
    target_locale = str(locale or analyzed.primary_locale or "enUS").strip() or "enUS"
    ctx = LocaleProjectionContext(analyzed, baseline, target_locale, shared_bk=bk_cache)
    bk_bundle = bk_cache.get(target_locale) if bk_cache is not None else None

    site = empty_wiki_site(
        baseline.old_label,
        analyzed.new_label,
        locale=target_locale,
        asset_root_prefix=asset_root_prefix,
    )
    writer = WikiSiteRecordingWriter(site)

    secondary_mode = revision_slots == "secondary"

    # Emit shared assets from canonical analysis once when requested.
    if emit_shared_assets:
        for asset in analyzed.shared_assets:
            if "content_bytes" in asset:
                writer.write_bytes(asset["relative_path"], asset["content_bytes"])
            elif "source_path" in asset:
                writer.copy_asset(asset["source_path"], asset["relative_path"])

    # Emit history artifact once with shared assets (not needed in secondary projection passes).
    if not secondary_mode:
        writer.write_text("data/item-history.json", json.dumps(analyzed.history_artifact, ensure_ascii=True))

    # Shape projected BK data (cached across baselines for the same locale when bk_cache is passed).
    if bk_bundle is not None and "bk_data" in bk_bundle:
        cached_bk = bk_bundle["bk_data"]
        loc_bk_items = {}
        for fam in ITEM_FAMILIES:
            identities = baseline.bk_identities.get(fam) or []
            entries = [dict(e) for e in cached_bk["bk_items"][fam]]
            for idx, entry in enumerate(entries):
                if idx < len(identities) and identities[idx]:
                    entry["_identity"] = identities[idx]
                else:
                    entry.pop("_identity", None)
            loc_bk_items[fam] = entries
        loc_base_families = [
            {**f, "members": [dict(m) for m in f.get("members", ())]}
            for f in cached_bk["base_families"]
        ]
        loc_base_lookup = {item["code"]: item for fam in loc_base_families for item in fam["members"]}
        loc_misc_groups = [
            {**g, "members": [dict(m) for m in g.get("members", ())]}
            for g in cached_bk["misc_groups"]
        ]
        loc_gem_rune_groups = [
            {**g, "members": [dict(m) for m in g.get("members", ())]}
            for g in cached_bk["gem_rune_groups"]
        ]
        loc_classic_contexts = cached_bk["classic_contexts"]
        loc_areas = cached_bk["areas"]
        loc_drop_weight_groups = cached_bk["drop_weight_groups"]
        loc_drop_source_data = cached_bk["drop_source_data"]
    else:
        loc_bk_items = {
            fam: _project_item_list(
                analyzed.bk_items.get(fam, []),
                fam,
                ctx.bk_repo,
                ctx.bk_resolver,
                ctx.taxonomy,
                ctx.bk_base_names,
                ctx.bk_set_item_names,
                analyzed.bk_gem_mods_by_code,
                identities=baseline.bk_identities.get(fam),
                use_item_db=analyzed.use_item_db,
            )
            for fam in ITEM_FAMILIES
        }
        loc_base_families = _project_base_families(analyzed.bk_base_families, ctx)
        loc_base_lookup = {item["code"]: item for fam in loc_base_families for item in fam["members"]}
        loc_misc_groups = _project_misc_groups(
            analyzed.bk_misc_groups,
            ctx.bk_repo,
            ctx.bk_resolver,
            ctx.translator,
            analyzed.bk_gem_mods_by_code,
            taxonomy=ctx.taxonomy,
        )
        loc_gem_rune_groups = _project_misc_groups(
            analyzed.bk_gem_rune_groups,
            ctx.bk_repo,
            ctx.bk_resolver,
            ctx.translator,
            analyzed.bk_gem_mods_by_code,
            taxonomy=ctx.taxonomy,
        )
        loc_classic_contexts = _project_classic_contexts(
            analyzed.bk_classic_contexts,
            ctx,
            class_pages=baseline.skill_class_pages,
        )
        loc_areas = _project_areas(analyzed.bk_areas, ctx)
        loc_drop_weight_groups = _project_drop_weights(analyzed.bk_drop_weight_groups, ctx)
        loc_drop_source_data = _project_drop_sources(analyzed.bk_drop_source_data, ctx)
        if bk_bundle is not None:
            bk_bundle["bk_data"] = {
                "bk_items": {fam: [dict(e) for e in entries] for fam, entries in loc_bk_items.items()},
                "base_families": [
                    {**f, "members": [dict(m) for m in f.get("members", ())]}
                    for f in loc_base_families
                ],
                "misc_groups": [
                    {**g, "members": [dict(m) for m in g.get("members", ())]}
                    for g in loc_misc_groups
                ],
                "gem_rune_groups": [
                    {**g, "members": [dict(m) for m in g.get("members", ())]}
                    for g in loc_gem_rune_groups
                ],
                "classic_contexts": loc_classic_contexts,
                "areas": loc_areas,
                "drop_weight_groups": loc_drop_weight_groups,
                "drop_source_data": loc_drop_source_data,
            }

    if baseline.bk_misc_status_by_code:
        for grp in (*loc_misc_groups, *loc_gem_rune_groups):
            for member in grp.get("members", ()):
                m_code = str(member.get("code") or "").strip()
                if m_code in baseline.bk_misc_status_by_code:
                    member["status"] = baseline.bk_misc_status_by_code[m_code]

    loc_old_items = {
        fam: _project_item_list(
            baseline.old_items.get(fam, []),
            fam,
            ctx.old_repo,
            ctx.old_resolver,
            ctx.old_taxonomy,
            ctx.old_base_names,
            ctx.old_set_item_names,
            baseline.old_gem_mods_by_code,
            use_item_db=baseline.has_old_item_db,
        )
        for fam in ITEM_FAMILIES
    }
    loc_old_base_items = {
        code: _project_base_item(
            item,
            ctx.old_repo,
            ctx.old_resolver,
            ctx.old_taxonomy,
            baseline.old_base_type_chains,
            ctx.old_classes,
        )
        for code, item in baseline.old_base_items.items()
    }
    loc_old_misc_items: Dict[str, Any] = {}
    if baseline.old_misc_items:
        # Project old misc/gem items via a single synthetic group wrapper for uniform localization.
        wrapped = _project_misc_groups(
            [{"members": list(baseline.old_misc_items.values())}],
            ctx.old_repo,
            ctx.old_resolver,
            ctx.translator,
            baseline.old_gem_mods_by_code,
            taxonomy=ctx.old_taxonomy,
        )
        if wrapped:
            loc_old_misc_items = {m["code"]: m for m in wrapped[0]["members"]}

    # Build localized revision titles by history id before emitting revisions.
    proj_title_by_history_id: Dict[str, str] = {}
    if analyzed.history_artifact.get("items") and analyzed.history_targets:
        for fam in ITEM_FAMILIES:
            for proj_rec in loc_bk_items.get(fam, ()):
                hid = str(proj_rec.get("_history_id") or "").strip()
                if hid:
                    loc_t = str(proj_rec.get("display_name") or proj_rec.get("name") or "").strip()
                    if loc_t:
                        proj_title_by_history_id[hid] = loc_t
        for proj_fam in loc_base_families:
            for proj_rec in proj_fam.get("members", ()):
                hid = str(proj_rec.get("_history_id") or "").strip()
                if hid:
                    loc_t = str(proj_rec.get("display_name") or proj_rec.get("name") or "").strip()
                    if loc_t:
                        proj_title_by_history_id[hid] = loc_t
        for proj_grp in loc_gem_rune_groups:
            for proj_rec in proj_grp.get("members", ()):
                hid = str(proj_rec.get("_history_id") or "").strip()
                if hid:
                    loc_t = str(proj_rec.get("display_name") or proj_rec.get("name") or "").strip()
                    if loc_t:
                        proj_title_by_history_id[hid] = loc_t

    # Project history revisions and attach localized/locale-slug paths onto projected records
    # so HTML templates emit matching data-revisions-url attributes without mutating analyzed data.
    locale_slug = slugify(target_locale) or "enus"
    revisions_path_by_history_id: Dict[str, str] = {}
    if analyzed.history_artifact.get("items") and analyzed.history_targets:
        if skip_revisions:
            for identity in analyzed.history_targets:
                revisions_path_by_history_id[identity] = (
                    f"data/item-revisions/{locale_slug}/{digest(identity)[:24]}.json"
                )
        elif shared_revisions is not None:
            for rel_path, content in shared_revisions.items():
                writer.write_text(rel_path, content)
            for identity in analyzed.history_targets:
                revisions_path_by_history_id[identity] = (
                    f"data/item-revisions/{locale_slug}/{digest(identity)[:24]}.json"
                )
        else:
            projected_revs = project_history_revisions(
                analyzed.analyzed_revisions,
                analyzed.history_targets,
                ctx.bk_repo,
                baseline.old_label,
                new_label=analyzed.new_label,
                revision_slots=revision_slots,
                translator=ctx.translator,
                resolver=ctx.bk_resolver,
            )
            if secondary_mode:
                secondary_revs: Dict[str, Dict[str, Any]] = {}
                for identity, (_orig_rec, family, title) in analyzed.history_targets.items():
                    fn = f"{digest(identity)[:24]}.json"
                    revisions_path_by_history_id[identity] = f"data/item-revisions/{locale_slug}/{fn}"
                    loc_title = proj_title_by_history_id.get(identity) or title
                    secondary_revs[fn] = {
                        "title": loc_title,
                        "family": family,
                        "old_label": baseline.old_label,
                        "revisions": projected_revs.get(identity, []),
                    }
                site["secondary_revisions"] = secondary_revs
            else:
                for identity, (_orig_rec, family, title) in analyzed.history_targets.items():
                    rel_path = f"data/item-revisions/{locale_slug}/{digest(identity)[:24]}.json"
                    revisions_path_by_history_id[identity] = rel_path
                    loc_title = proj_title_by_history_id.get(identity) or title
                    writer.write_text(
                        rel_path,
                        json.dumps(
                            {
                                "title": loc_title,
                                "family": family,
                                "old_label": baseline.old_label,
                                "revisions": projected_revs.get(identity, []),
                            },
                            ensure_ascii=False,
                        ),
                    )

    def _attach_revisions_paths(proj_list: Sequence[Dict[str, Any]]) -> None:
        for proj_rec in proj_list:
            hid = str(proj_rec.get("_history_id") or "").strip()
            rpath = revisions_path_by_history_id.get(hid) if hid else None
            if rpath:
                proj_rec["revisions_path"] = rpath
                if isinstance(proj_rec.get("history"), dict):
                    proj_rec["history"] = {**proj_rec["history"], "revisions_path": rpath}

    if revisions_path_by_history_id:
        for fam in ITEM_FAMILIES:
            _attach_revisions_paths(loc_bk_items.get(fam, ()))
        for proj_fam in loc_base_families:
            _attach_revisions_paths(proj_fam.get("members", ()))
        for proj_grp in loc_gem_rune_groups:
            _attach_revisions_paths(proj_grp.get("members", ()))

    bk_recipe_cache = bk_bundle.setdefault("recipe_cache", {}) if bk_bundle is not None else None
    bk_ref_cache = bk_bundle.setdefault("ref_cache", {}) if bk_bundle is not None else None
    loc_class_pages = _project_class_pages(baseline.skill_class_pages, ctx)
    loc_recipe_groups, loc_recipe_pages = _project_recipes(ctx, bk_recipe_cache=bk_recipe_cache)
    loc_monster_groups = _project_monsters(baseline.monster_groups, ctx)
    loc_mechanics_summary = _project_mechanics(baseline.mechanics_summary, ctx)
    loc_mercenary_data = _project_mercenaries(baseline.mercenary_data, ctx)
    loc_ref_pages, loc_ref_coverage = _project_reference_pages(
        baseline.reference_pages,
        baseline.reference_coverage,
        ctx,
        bk_ref_cache=bk_ref_cache,
    )

    # Wire pure presentation shaping using WikiContentBuilder's _write_* methods
    # with zero analyzer service re-executions.
    shaper = WikiContentBuilder(
        item_db_dir=analyzed.item_db_dir,
        skill_tree_dir=analyzed.skill_tree_dir,
        output_dir=output_dir or analyzed.output_dir,
        old_item_db_dir=baseline.old_item_db_dir,
        old_label=baseline.old_label,
        new_label=analyzed.new_label,
        game_data_dir=analyzed.game_data_dir,
        retail_data_dir=baseline.old_data_dir,
        layout_data_dir=analyzed.layout_data_dir,
        locale=target_locale,
        repo=ctx.bk_repo,
        retail_repo=ctx.old_repo,
        asset_root_prefix=asset_root_prefix,
        emit_shared_assets=False,
        shared_revisions=shared_revisions,
        revision_slots=revision_slots,
    )
    shaper.site = site
    shaper.writer = writer
    shaper.manifest = site["manifest"]
    shaper._repo = ctx.bk_repo
    shaper._retail_repo = ctx.old_repo
    shaper._taxonomy = ctx.taxonomy
    shaper._item_data = SimpleNamespace(resolver=ctx.bk_resolver, taxonomy=ctx.taxonomy)
    shaper._retail_item_data = SimpleNamespace(resolver=ctx.old_resolver, taxonomy=ctx.old_taxonomy)
    shaper._translator = ctx.translator
    shaper._history = analyzed.history_artifact
    shaper._history_aliases = analyzed.history_aliases
    shaper._icon_exporter = _CachedIconExporterProxy(analyzed.icon_exporter, analyzed.icon_cache)
    shaper._precomputed_classic_contexts = loc_classic_contexts
    site["ui_strings"] = dict(ctx.translator.strings)

    loc_old_item_index = shaper._index_items(loc_old_items)
    item_entries = shaper._write_item_pages(loc_bk_items, loc_old_item_index, loc_base_lookup, loc_old_base_items)

    # Contract validation against PageModel bindings across unique/set/runeword index entries.
    if not secondary_mode:
        for fam in ITEM_FAMILIES:
            for entry in item_entries.get(fam, []):
                model = build_item_index_model(entry, fam)
                unresolved = model.unresolved()
                if unresolved:
                    raise ValueError(f"Unresolved required PageModel bindings for {fam}:{model.identity}: {unresolved!r}")

    class_entries = shaper._write_class_pages(loc_class_pages, classic_contexts=loc_classic_contexts)
    shaper._write_runeword_index_page(loc_bk_items["runeword"], item_entries["runeword"], loc_old_item_index)
    shaper._write_set_index_page(loc_bk_items["set"], loc_old_item_index["set"], loc_base_lookup, loc_old_base_items)
    shaper._write_base_item_pages(loc_base_families, loc_old_base_items)
    shaper._write_recipe_pages(loc_recipe_groups, loc_recipe_pages)
    shaper._write_bestiary_pages(loc_monster_groups)
    shaper._write_misc_pages(loc_misc_groups)
    shaper._write_gems_runes_pages(loc_gem_rune_groups, loc_old_misc_items)
    shaper._write_mechanics_pages(loc_mechanics_summary)
    shaper._write_mercenary_pages(loc_mercenary_data)
    shaper._write_drop_weight_pages(loc_drop_weight_groups)
    shaper._write_drop_source_pages(loc_drop_source_data)
    shaper._write_reference_pages(loc_ref_pages, loc_ref_coverage)
    report_entries = shaper._publish_reports()
    shaper._write_indexes(
        item_entries,
        class_entries,
        report_entries,
        loc_areas,
        loc_base_families,
        loc_recipe_groups,
        loc_monster_groups,
        loc_misc_groups,
        loc_gem_rune_groups,
        loc_drop_weight_groups,
        loc_ref_pages,
    )
    shaper._write_patch_notes_draft(item_entries, class_entries)
    if not secondary_mode:
        shaper._write_item_index_data(item_entries, loc_bk_items)
    shaper._write_area_index_data(loc_areas)
    if not secondary_mode:
        shaper._write_manifest()
    return site

"""Backwards-compatible service adapter for misc items, gems, and runes."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from d2lib.data.misc import (
    GemRecord,
    MiscPropSlotRaw,
    MiscRawRecord,
    MiscTablesRecord,
    _resolve_socket_slot_labels,
    load_misc_tables,
    resolve_misc_strings,
)
from d2lib.domain.misc import CATEGORY_META, MiscItemSummary, compare_misc
from d2lib.models import MiscGroupDTO, MiscItemDTO
from d2lib.repository import D2RepositoryProtocol, normalize_d2_value, resolve_canonical_string
from d2lib.services.base import socket_slot_labels
from d2lib.services.item_types import ItemTypeTaxonomy
from d2lib.services.resolver import PropertyResolverService, resolve_property_sequence


def _to_int(value: Any) -> int:
    try:
        return int(value) if value else 0
    except (TypeError, ValueError):
        return 0


class MiscAnalyzerService:
    """Compatibility facade delegating misc analysis to Backend + Business layers."""

    CATEGORY_META = CATEGORY_META

    def __init__(
        self,
        repo: D2RepositoryProtocol,
        resolver: Optional[PropertyResolverService] = None,
        retail_repo: Optional[D2RepositoryProtocol] = None,
    ):
        self.repo = repo
        self.resolver = resolver or PropertyResolverService(repo)
        self.retail_repo = retail_repo
        self._tables = load_misc_tables(repo)
        self._baseline_tables = load_misc_tables(retail_repo) if retail_repo is not None else None
        self.misc = repo.get_excel_table("misc")
        self.gems = {row.get("code", "").strip(): row for row in repo.get_excel_table("gems") if row.get("code")}
        self.retail_misc = (
            {row.get("code", "").strip(): row for row in retail_repo.get_excel_table("misc")}
            if retail_repo
            else {}
        )
        self.item_types = {row["Code"]: row for row in repo.get_excel_table("itemtypes") if row.get("Code")}
        self.taxonomy = ItemTypeTaxonomy(repo)
        self._gems_by_code: Dict[str, GemRecord] = {g.code: g for g in self._tables.gems}

    def analyze_misc_items(self) -> List[MiscGroupDTO]:
        report = compare_misc(self._tables, self._baseline_tables)
        fx_lists: Dict[str, List[str]] = {}
        for fx_key, raw_props in report.fx_specs:
            fx_lists[fx_key] = [
                dto["resolved_text"]
                for dto in resolve_property_sequence(self.resolver, raw_props)
                if dto.get("resolved_text")
            ]

        strings = resolve_misc_strings(
            self.repo,
            report.string_keys,
            category_specs=report.category_specs,
            fallback_repos=(self.retail_repo,),
        )
        slot_labels = {
            "weapon": strings["slot.label.weapon"],
            "helm": strings["slot.label.helm"],
            "shield": strings["slot.label.shield"],
        }

        all_groups: List[MiscGroupDTO] = []
        for group in (*report.material_groups, *report.gem_rune_groups):
            cat_label = strings.get(f"cat.label.{group.category_key}", group.category_key)
            members = [
                self._legacy_item_dict(member, strings, fx_lists, slot_labels, cat_label)
                for member in group.members
            ]
            members.sort(
                key=lambda x: (x["level"], (x.get("canonical_name") or x["name"]).casefold(), x["code"])
            )
            all_groups.append(
                {
                    "category_key": group.category_key,
                    "anchor": group.anchor,
                    "category": cat_label,
                    "summary": group.summary_fallback,
                    "order": group.order,
                    "source_categories": list(group.source_categories),
                    "members": members,
                }
            )

        all_groups.sort(
            key=lambda entry: (
                entry["order"],
                (resolve_canonical_string(self.repo, entry["category_key"]) or entry["category"]).casefold(),
                entry["category_key"],
            )
        )
        return all_groups

    def analyze_row(self, row: Dict[str, str]) -> Optional[MiscItemDTO]:
        code = str(row.get("code", "") or "").strip()
        if not code or code == "0":
            return None
        raw_name = str(row.get("name", "") or "").strip()
        name_key = str(row.get("namestr", "") or raw_name or code).strip()
        normalized_row = tuple((str(col), normalize_d2_value(val)) for col, val in row.items())
        raw_rec = MiscRawRecord(
            code=code,
            name_key=name_key,
            raw_name=raw_name,
            desc_key=str(row.get("description", "") or "").strip(),
            icon_key=str(row.get("invfile", "") or "").strip(),
            type_code=str(row.get("type", "") or "").strip(),
            ui_cat_override=str(row.get("UICatOverride", "") or "").strip(),
            useable=str(row.get("useable", "") or "").strip(),
            quest=str(row.get("quest", "") or "").strip(),
            spawnable=str(row.get("spawnable", "") or "").strip(),
            level=_to_int(row.get("level")),
            level_req=_to_int(row.get("levelreq")),
            stackable=str(row.get("stackable", "") or "").strip() == "1",
            max_stack=_to_int(row.get("maxstack")),
            cost=_to_int(row.get("cost")),
            normalized_row=normalized_row,
        )
        single_tables = MiscTablesRecord(
            items=(raw_rec,),
            gems=self._tables.gems,
            item_types=self._tables.item_types,
        )
        report = compare_misc(single_tables, self._baseline_tables)
        groups = (*report.material_groups, *report.gem_rune_groups)
        if not groups:
            return None
        group = groups[0]
        member = group.members[0]
        fx_lists = {
            fx_key: [
                dto["resolved_text"]
                for dto in resolve_property_sequence(self.resolver, raw_props)
                if dto.get("resolved_text")
            ]
            for fx_key, raw_props in report.fx_specs
        }
        strings = resolve_misc_strings(
            self.repo,
            report.string_keys,
            category_specs=report.category_specs,
            fallback_repos=(self.retail_repo,),
        )
        slot_labels = _resolve_socket_slot_labels(self.repo)
        clean_slots = {
            "weapon": slot_labels["slot.label.weapon"],
            "helm": slot_labels["slot.label.helm"],
            "shield": slot_labels["slot.label.shield"],
        }
        cat_label = strings.get(f"cat.label.{group.category_key}", group.category_key)
        return self._legacy_item_dict(member, strings, fx_lists, clean_slots, cat_label)

    def _legacy_item_dict(
        self,
        member: MiscItemSummary,
        strings: Dict[str, str],
        fx_lists: Dict[str, List[str]],
        slot_labels: Dict[str, str],
        cat_label: str,
    ) -> MiscItemDTO:
        effects: Dict[str, List[str]] = {}
        effects_by_slot: Dict[str, List[str]] = {}
        for slot_diff in member.socket_slots:
            if not slot_diff.current_fx_key:
                continue
            slot_effects = fx_lists.get(slot_diff.current_fx_key, [])
            if slot_effects:
                effects_by_slot[slot_diff.slot] = list(slot_effects)
                effects[slot_labels[slot_diff.slot]] = list(slot_effects)

        name = strings.get(member.name_key, member.fallback_name) if member.name_key else member.fallback_name
        canonical_name = resolve_canonical_string(self.repo, member.name_key) or member.fallback_name
        description = self.repo.get_string(member.desc_key) if member.desc_key else ""
        return {
            "code": member.code,
            "name": name,
            "canonical_name": canonical_name,
            "icon_key": member.icon_key,
            "icon_src": "",
            "type": member.type_code,
            "level": member.level,
            "level_req": member.level_req,
            "stackable": member.stackable,
            "max_stack": member.max_stack,
            "cost": member.cost,
            "description": description,
            "category_key": member.category_key,
            "category": cat_label,
            "status": member.status,
            "socket_effects": effects,
            "socket_effects_by_slot": effects_by_slot,
            "socket_slot_labels": dict(slot_labels),
        }

    def _socket_slot_labels(self) -> Dict[str, str]:
        return socket_slot_labels(self.repo)

    def _socket_effects_with_slots(
        self,
        code: str,
    ) -> Tuple[Dict[str, List[str]], Dict[str, List[str]], Dict[str, str]]:
        slot_labels = self._socket_slot_labels()
        gem_rec = self._gems_by_code.get(code)
        if gem_rec is None:
            return {}, {}, slot_labels

        effects: Dict[str, List[str]] = {}
        effects_by_slot: Dict[str, List[str]] = {}
        for slot_key, attr in (
            ("weapon", "weapon_mods"),
            ("helm", "helm_mods"),
            ("shield", "shield_mods"),
        ):
            raw_mods: Tuple[MiscPropSlotRaw, ...] = getattr(gem_rec, attr)
            raw_tuples = [(m.code, m.param, m.min_val, m.max_val) for m in raw_mods]
            slot_effects = [
                dto["resolved_text"]
                for dto in resolve_property_sequence(self.resolver, raw_tuples)
                if dto.get("resolved_text")
            ]
            if slot_effects:
                effects_by_slot[slot_key] = slot_effects
                effects[slot_labels[slot_key]] = slot_effects
        return effects, effects_by_slot, slot_labels

    def _socket_effects_for_item(self, code: str) -> Dict[str, List[str]]:
        effects, _, _ = self._socket_effects_with_slots(code)
        return effects

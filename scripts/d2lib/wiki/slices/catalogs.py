"""Catalog domain slice builders and writers (Bases, Misc/Gems, Items/Sets/Runewords)."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Mapping, Optional, Tuple

from d2lib.repository import resolve_canonical_string
from d2lib.services import PropertyResolverService
from d2lib.services.resolver import resolve_property_sequence
from d2lib.wiki.history import item_history
from d2lib.wiki.routes import ITEM_FAMILIES, WikiRoutes


class _CatalogSlicesMixin:
    """WikiContentBuilder slice methods for bases, misc/gems, and items/sets/runewords."""

    def _analyze_bases_report(self):
        from d2lib.data.bases import load_bases_tables
        from d2lib.domain.bases import compare_bases

        current_tables = load_bases_tables(self._repo)
        baseline_tables = load_bases_tables(self._retail_repo)
        report = compare_bases(current_tables, baseline_tables)
        base_comparison_rows_by_code = {
            code: self._format_item_base_comparison_rows(comp.stat_rows)
            for code, comp in report.all_member_comparisons.items()
        }
        return report, base_comparison_rows_by_code


    def _resolve_bases_slice(self, report, *, include_history: bool = True):
        from d2lib.data.bases import resolve_bases_strings

        cur_resolver = self._item_data.resolver if hasattr(self, "_item_data") else PropertyResolverService(self._repo)
        ret_resolver = (
            self._retail_item_data.resolver
            if hasattr(self, "_retail_item_data")
            else (PropertyResolverService(self._retail_repo) if self._retail_repo is not None else cur_resolver)
        )
        if not hasattr(self, "_taxonomy"):
            from d2lib.services.item_types import ItemTypeTaxonomy
            self._taxonomy = ItemTypeTaxonomy(self._repo)

        current_fx_keys = {
            fx_key
            for fam in report.families
            for member in fam.members
            for fx_key in (
                *member.inherent_fx_keys,
                *member.auto_prefix_fx_keys,
                *member.quality_bonus_fx_keys,
            )
        }
        fx_current = [(k, p) for k, p in report.fx_specs if k in current_fx_keys]
        fx_baseline_only = [(k, p) for k, p in report.fx_specs if k not in current_fx_keys]

        def _make_prop_resolver(res):
            return lambda raw_props: [
                dto["resolved_text"]
                for dto in resolve_property_sequence(res, raw_props)
                if dto.get("resolved_text")
            ]

        all_type_codes = {
            code
            for fam in report.families
            for member in fam.members
            for code in (member.type_code, *member.visible_type_codes)
            if code
        }
        bases_strings = resolve_bases_strings(
            self._repo,
            report.string_keys,
            type_codes=all_type_codes,
            loot_category_specs=report.loot_category_specs,
            fx_specs=fx_current,
            resolve_props=_make_prop_resolver(cur_resolver),
            resolve_type_label=self._taxonomy.label,
            fallback_repos=(self._retail_repo,),
        )
        if fx_baseline_only:
            baseline_fx_strings = resolve_bases_strings(
                self._retail_repo or self._repo,
                (),
                fx_specs=fx_baseline_only,
                resolve_props=_make_prop_resolver(ret_resolver),
            )
            for fx_key, _ in fx_baseline_only:
                if fx_key in baseline_fx_strings:
                    bases_strings[fx_key] = baseline_fx_strings[fx_key]

        base_history_by_code: Dict[str, Dict[str, Any]] = {}
        history_base_groups: List[Dict[str, Any]] = []
        if include_history:
            history_artifact = getattr(self, "_history", {"items": {}})
            history_aliases = getattr(self, "_history_aliases", {})
            for fam in report.families:
                members_for_history = []
                for member in fam.members:
                    record = item_history(history_artifact, "base", {"code": member.code}, history_aliases)
                    base_history_by_code[member.code] = record
                    members_for_history.append({
                        "code": member.code,
                        "name": bases_strings.get(member.name_key, member.fallback_name),
                        "history": record,
                    })
                history_base_groups.append({"members": members_for_history})

        return bases_strings, history_base_groups, base_history_by_code


    def _build_bases_slice(self):
        report, base_comparison_rows_by_code = self._analyze_bases_report()
        bases_strings, history_base_groups, base_history_by_code = self._resolve_bases_slice(report)
        return report, bases_strings, history_base_groups, base_history_by_code, base_comparison_rows_by_code


    @staticmethod
    def _format_item_base_comparison_rows(stat_rows: Any) -> List[Dict[str, str]]:
        labels_by_key = {
            "defense": "Def",
            "one_hand_damage": "One-Hand Damage",
            "smite_damage": "Smite Damage",
            "kick_damage": "Kick Damage",
            "two_hand_damage": "Two-Hand Damage",
            "throw_damage": "Throw Damage",
            "max_sockets": "Max Sockets",
        }
        formatted: List[Dict[str, str]] = []
        for row in stat_rows:
            key = row.get("key") if isinstance(row, dict) else getattr(row, "key", None)
            if key not in labels_by_key:
                continue
            old_v = row.get("old") if isinstance(row, dict) else getattr(row, "old", None)
            new_v = row.get("new") if isinstance(row, dict) else getattr(row, "new", None)
            status = row.get("status", "same") if isinstance(row, dict) else getattr(row, "status", "same")
            formatted.append({
                "key": key,
                "label": labels_by_key[key],
                "old": old_v if old_v is not None else "",
                "new": new_v if new_v is not None else "",
                "status": status,
            })
        return formatted


    def _analyze_misc_report(self):
        from d2lib.data.misc import load_misc_tables
        from d2lib.domain.misc import compare_misc

        current_tables = load_misc_tables(self._repo)
        baseline_tables = load_misc_tables(self._retail_repo)
        return compare_misc(current_tables, baseline_tables)


    def _resolve_misc_slice(self, report, *, include_history: bool = True):
        from d2lib.data.misc import resolve_misc_strings

        cur_resolver = self._item_data.resolver if hasattr(self, "_item_data") else PropertyResolverService(self._repo)
        ret_resolver = (
            self._retail_item_data.resolver
            if hasattr(self, "_retail_item_data")
            else (PropertyResolverService(self._retail_repo) if self._retail_repo is not None else cur_resolver)
        )
        current_fx_keys = {
            slot.current_fx_key
            for group in (*report.material_groups, *report.gem_rune_groups)
            for member in group.members
            for slot in member.socket_slots
            if slot.current_fx_key
        }
        fx_current = [(k, p) for k, p in report.fx_specs if k in current_fx_keys]
        fx_baseline_only = [(k, p) for k, p in report.fx_specs if k not in current_fx_keys]

        def _make_prop_resolver(res):
            return lambda raw_props: [
                dto["resolved_text"]
                for dto in resolve_property_sequence(res, raw_props)
                if dto.get("resolved_text")
            ]

        misc_strings = resolve_misc_strings(
            self._repo,
            report.string_keys,
            category_specs=report.category_specs,
            fx_specs=fx_current,
            resolve_props=_make_prop_resolver(cur_resolver),
            fallback_repos=(self._retail_repo,),
        )
        if fx_baseline_only:
            baseline_fx_strings = resolve_misc_strings(
                self._retail_repo or self._repo,
                (),
                fx_specs=fx_baseline_only,
                resolve_props=_make_prop_resolver(ret_resolver),
            )
            for fx_key, _ in fx_baseline_only:
                if fx_key in baseline_fx_strings:
                    misc_strings[fx_key] = baseline_fx_strings[fx_key]

        gem_history_by_code: Dict[str, Dict[str, Any]] = {}
        history_misc_groups: List[Dict[str, Any]] = []
        if include_history:
            history_artifact = getattr(self, "_history", {"items": {}})
            history_aliases = getattr(self, "_history_aliases", {})
            for group in report.gem_rune_groups:
                members_for_history = []
                for member in group.members:
                    record = item_history(history_artifact, "base", {"code": member.code}, history_aliases)
                    gem_history_by_code[member.code] = record
                    members_for_history.append({
                        "code": member.code,
                        "name": misc_strings.get(member.name_key, member.fallback_name),
                        "history": record,
                    })
                history_misc_groups.append({"members": members_for_history})

        return misc_strings, history_misc_groups, gem_history_by_code


    def _build_misc_slice(self):
        report = self._analyze_misc_report()
        misc_strings, history_misc_groups, gem_history_by_code = self._resolve_misc_slice(report)
        return report, misc_strings, history_misc_groups, gem_history_by_code


    @staticmethod
    def _has_item_db_json(item_db_dir: Optional[str]) -> bool:
        if not item_db_dir or not os.path.isdir(item_db_dir):
            return False
        for subdir in ("uniques", "sets", "runewords"):
            target = os.path.join(item_db_dir, subdir)
            if not os.path.isdir(target):
                continue
            for _, _, files in os.walk(target):
                if any(filename.endswith(".json") for filename in files):
                    return True
        return False


    def _analyze_items_report(self, base_comparison_rows_by_code: Optional[Mapping[str, Any]] = None):
        from d2lib.data.items import (
            ItemsTablesRecord,
            load_items_tables,
            load_items_tables_from_json,
        )
        from d2lib.domain.items import compare_items

        use_item_db = self._has_item_db_json(self.item_db_dir)
        current_tables = (
            load_items_tables_from_json(self.item_db_dir, self._repo)
            if use_item_db
            else load_items_tables(self._repo)
        )
        if self._has_item_db_json(self.old_item_db_dir):
            baseline_tables = load_items_tables_from_json(self.old_item_db_dir, self._retail_repo)
        elif not use_item_db and not self.old_item_db_dir:
            baseline_tables = load_items_tables(self._retail_repo)
        else:
            baseline_tables = ItemsTablesRecord()

        return compare_items(
            current_tables,
            baseline_tables,
            base_stats_by_code=base_comparison_rows_by_code,
        )


    def _resolve_items_slice(self, report, *, include_history: bool = True):
        from d2lib.data.items import resolve_items_strings

        cur_resolver = self._item_data.resolver if hasattr(self, "_item_data") else PropertyResolverService(self._repo)
        ret_resolver = (
            self._retail_item_data.resolver
            if hasattr(self, "_retail_item_data")
            else (PropertyResolverService(self._retail_repo) if self._retail_repo is not None else cur_resolver)
        )
        if not hasattr(self, "_taxonomy"):
            from d2lib.services.item_types import ItemTypeTaxonomy
            self._taxonomy = ItemTypeTaxonomy(self._repo)

        fx_current = [(k, s) for k, s in report.fx_specs if k in report.current_fx_keys]
        fx_baseline_only = [(k, s) for k, s in report.fx_specs if k not in report.current_fx_keys]

        def _make_prop_resolver(res):
            return lambda raw_props: [
                dto["resolved_text"]
                for dto in resolve_property_sequence(res, raw_props)
                if dto.get("resolved_text")
            ]

        all_type_codes = set(report.type_codes) | set(report.runeword_base_codes)
        items_strings = resolve_items_strings(
            self._repo,
            report.string_keys,
            rune_codes=report.rune_codes,
            type_codes=all_type_codes,
            loot_category_specs=report.loot_category_specs,
            fx_specs=fx_current,
            string_fallbacks=dict(report.string_fallbacks),
            resolve_props=_make_prop_resolver(cur_resolver),
            resolve_type_label=self._taxonomy.label,
            fallback_repos=(self._retail_repo,),
        )
        if fx_baseline_only:
            baseline_fx_strings = resolve_items_strings(
                self._retail_repo or self._repo,
                (),
                fx_specs=fx_baseline_only,
                resolve_props=_make_prop_resolver(ret_resolver),
            )
            for fx_key, _ in fx_baseline_only:
                if fx_key in baseline_fx_strings:
                    items_strings[fx_key] = baseline_fx_strings[fx_key]

        history_items_by_family: Dict[str, List[Dict[str, Any]]] = {family: [] for family in ITEM_FAMILIES}
        item_history_by_id: Dict[str, Dict[str, Any]] = {}
        if include_history:
            history_artifact = getattr(self, "_history", {"items": {}})
            history_aliases = getattr(self, "_history_aliases", {})
            for target in report.history_targets:
                if target.family == "runeword":
                    lookup_row: Dict[str, Any] = {"Name": target.lookup_key}
                elif target.family == "set":
                    lookup_row = {"index": target.lookup_key}
                else:
                    lookup_row = {"index": target.lookup_key, "code": target.lookup_code}
                    if target.has_prop_cols:
                        for idx, prop_code in enumerate(target.prop_codes, start=1):
                            lookup_row[f"prop{idx}"] = prop_code
                    else:
                        lookup_row["properties"] = [{"code": pc} for pc in target.prop_codes]
                record = item_history(history_artifact, target.family, lookup_row, history_aliases)
                item_history_by_id[target.identity] = record
                resolved_name = items_strings.get(target.lookup_key, target.fallback_title) or target.fallback_title
                hist_entry: Dict[str, Any] = {"id": target.lookup_key, "history": record}
                if target.family == "runeword":
                    hist_entry["name"] = resolved_name
                else:
                    hist_entry["display_name"] = resolved_name
                history_items_by_family[target.family].append(hist_entry)

        return items_strings, history_items_by_family, item_history_by_id


    def _build_items_slice(self, base_comparison_rows_by_code: Optional[Mapping[str, Any]] = None):
        report = self._analyze_items_report(base_comparison_rows_by_code)
        items_strings, history_items_by_family, item_history_by_id = self._resolve_items_slice(report)
        return report, items_strings, history_items_by_family, item_history_by_id


    def _write_bases_pages(
        self,
        report=None,
        bases_strings: Optional[Dict[str, str]] = None,
        base_history_by_code: Optional[Dict[str, Dict[str, Any]]] = None,
        *,
        emit_data_files: bool = True,
    ) -> int:
        if report is None or bases_strings is None or base_history_by_code is None:
            report, bases_strings, _, base_history_by_code, _ = self._build_bases_slice()

        if not hasattr(self, "_taxonomy"):
            from d2lib.services.item_types import ItemTypeTaxonomy
            self._taxonomy = ItemTypeTaxonomy(self._repo)

        self.site.setdefault("domain_strings", {})["bases"] = bases_strings
        bases_strings_json = (
            json.dumps(bases_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            payload = report.to_dict()
            icon_exporter = self._get_icon_exporter()
            for family in payload["families"]:
                for member in family["members"]:
                    member["icon_src"] = icon_exporter.export_icon(
                        output_key=str(member.get("code", "") or member.get("icon_key", "")),
                        item_code=str(member.get("code", "")),
                        icon_key=str(member.get("icon_key", "")),
                    )
                    member["history"] = self._compact_history(base_history_by_code.get(member["code"]))

            self.writer.write_text("data/bases.json", json.dumps(payload, indent=2))
            self._search_payloads["bases"] = payload
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/bases/{self.locale}.json",
                    json.dumps(bases_strings, ensure_ascii=False),
                )
        else:
            payload = {}

        canon_class_labels = {
            code: resolve_canonical_string(self._repo, code) or code
            for code in report.class_codes
        }
        hidden_type_codes = {"ac5", "clas"} | self._taxonomy.redundant_root_type_codes()
        base_type_codes = [c for c in report.type_codes if c and c not in hidden_type_codes]

        self._write_page(
            title=f"Base Items | {self.new_label} Wiki",
            output_path=WikiRoutes.bases_index_output_path(),
            template_name="bases_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", "armor.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "weapons.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "itemtypes.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "automagic.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "qualityitems.txt"),
            ],
            bases_data=payload,
            bases_strings=bases_strings,
            bases_strings_json=bases_strings_json,
            base_family_count=len(report.families),
            loot_groups=self._taxonomy.loot_group_options(include_accessories=False),
            base_groups=[
                {"key": key, "label": bases_strings.get(f"group.{key}", key.title())}
                for key in report.groups
            ],
            base_classes=[
                {"code": code, "label": bases_strings.get(f"class.{code}", code)}
                for code in sorted(
                    report.class_codes,
                    key=lambda code: (canon_class_labels.get(code, code).casefold(), code),
                )
            ],
            base_tier_options=[
                {"key": key, "label": bases_strings.get(f"tier.{key}", key.title())}
                for key in report.tier_keys
            ],
            base_speed_options=[
                {"key": str(speed), "label": str(speed)}
                for speed in report.speeds
            ],
            base_socket_options=list(range(1, report.max_sockets + 1)),
            base_type_categories=[
                {
                    "code": code,
                    "label": bases_strings.get(f"type.{code.lower()}", self._taxonomy.label(code) or code),
                }
                for code in sorted(
                    base_type_codes,
                    key=lambda code: ((self._taxonomy.canonical_label(code) or code).casefold(), code),
                )
            ],
        )
        return len(report.families)


    def _write_misc_and_gems_pages(
        self,
        report=None,
        misc_strings: Optional[Dict[str, str]] = None,
        gem_history_by_code: Optional[Dict[str, Dict[str, Any]]] = None,
        *,
        emit_data_files: bool = True,
    ) -> Tuple[int, int]:
        if report is None or misc_strings is None or gem_history_by_code is None:
            report, misc_strings, _, gem_history_by_code = self._build_misc_slice()

        self.site.setdefault("domain_strings", {})["misc"] = misc_strings
        misc_strings_json = (
            json.dumps(misc_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            icon_exporter = self._get_icon_exporter()
            icon_by_code: Dict[str, str] = {
                member.code: icon_exporter.export_icon(
                    output_key=member.code or member.icon_key,
                    item_code=member.code,
                    icon_key=member.icon_key,
                )
                for group in (*report.material_groups, *report.gem_rune_groups)
                for member in group.members
            }

            materials_payload = report.materials_payload()
            for group in materials_payload["groups"]:
                for member in group["members"]:
                    member["icon_src"] = icon_by_code.get(member["code"], "")

            gems_payload = report.gems_runes_payload()
            for group in gems_payload["groups"]:
                for member in group["members"]:
                    member["icon_src"] = icon_by_code.get(member["code"], "")
                    member["history"] = self._compact_history(gem_history_by_code.get(member["code"]))

            self.writer.write_text("data/misc.json", json.dumps(materials_payload, indent=2))
            self._search_payloads["misc"] = materials_payload
            self.writer.write_text("data/gems-runes.json", json.dumps(gems_payload, indent=2))
            self._search_payloads["gems"] = gems_payload
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/misc/{self.locale}.json",
                    json.dumps(misc_strings, ensure_ascii=False),
                )
        else:
            materials_payload = {}
            gems_payload = {}

        self._write_page(
            title=f"Materials | {self.new_label} Wiki",
            output_path=WikiRoutes.misc_index_output_path(),
            template_name="misc_index.html",
            category="index",
            source_files=[os.path.join(self.game_data_dir, "data", "global", "excel", "misc.txt")],
            misc_groups_data=materials_payload,
            misc_strings=misc_strings if emit_data_files else {},
            misc_strings_json=misc_strings_json,
        )
        self._write_page(
            title=f"Gems & Runes | {self.new_label} Wiki",
            output_path=WikiRoutes.gems_runes_index_output_path(),
            template_name="gems_runes_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", "misc.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "gems.txt"),
            ],
            misc_groups_data=gems_payload,
            misc_strings=misc_strings if emit_data_files else {},
            misc_strings_json=misc_strings_json,
        )
        return report.summary["material_items"], report.summary["gem_rune_items"]


    def _write_items_pages(
        self,
        report=None,
        items_strings: Optional[Dict[str, str]] = None,
        item_history_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
        *,
        emit_data_files: bool = True,
        rune_icons: Optional[Dict[str, str]] = None,
        return_rune_icons: bool = False,
    ):
        if report is None or items_strings is None or item_history_by_id is None:
            report, items_strings, _, item_history_by_id = self._build_items_slice()

        if not hasattr(self, "_taxonomy"):
            from d2lib.services.item_types import ItemTypeTaxonomy
            self._taxonomy = ItemTypeTaxonomy(self._repo)

        self.site.setdefault("domain_strings", {})["items"] = items_strings
        items_strings_json = self._inline_strings_json(items_strings, emit_data_files)

        if emit_data_files:
            icon_exporter = self._get_icon_exporter()
            rune_icons_map: Dict[str, str] = {
                rc: icon_exporter.export_icon(output_key=f"rune-{rc}", item_code=rc, icon_key=rc)
                for rc in report.rune_codes
            }

            items_payload = report.items_payload()
            items_payload["rune_icons"] = rune_icons_map
            member_icon_by_id: Dict[str, str] = {}
            for fam in ("unique", "set", "runeword"):
                for entry in items_payload["families"].get(fam, []):
                    if fam in ("unique", "set"):
                        q_key = str(entry.get("quality_key") or entry.get("fallback_name") or entry.get("base_code") or "").strip()
                        b_code = str(entry.get("base_code") or "").strip()
                        i_key = str(entry.get("icon_key") or "").strip()
                        icon_src = icon_exporter.export_icon(
                            output_key=f"{fam}-{q_key or b_code or i_key}",
                            item_code=b_code,
                            icon_key=i_key,
                            quality_family=fam,
                            quality_key=q_key,
                        )
                        entry["icon_src"] = icon_src
                        member_icon_by_id[entry["identity"]] = icon_src
                    entry["history"] = self._compact_history(item_history_by_id.get(entry["identity"]))

            sets_payload = report.sets_payload()
            for set_fam in sets_payload["sets"]:
                for member in set_fam["members"]:
                    member["icon_src"] = member_icon_by_id.get(member["identity"], "")
                    member["history"] = self._compact_history(item_history_by_id.get(member["identity"]))

            runewords_payload = report.runewords_payload()
            runewords_payload["rune_icons"] = rune_icons_map
            for rw in runewords_payload["runewords"]:
                rw["history"] = self._compact_history(item_history_by_id.get(rw["identity"]))

            self.writer.write_text("data/items.json", json.dumps(items_payload, indent=2))
            self._search_payloads["items"] = items_payload
            self.writer.write_text("data/sets.json", json.dumps(sets_payload, indent=2))
            self._search_payloads["sets"] = sets_payload
            self.writer.write_text("data/runewords.json", json.dumps(runewords_payload, indent=2))
            self._search_payloads["runewords"] = runewords_payload
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/items/{self.locale}.json",
                    json.dumps(items_strings, ensure_ascii=False),
                )
        else:
            rune_icons_map = dict(rune_icons or {})
            items_payload = {}
            sets_payload = {}
            runewords_payload = {}

        # Build filter shell option lists
        loot_group_options = self._taxonomy.loot_group_options(include_accessories=True)
        groups_by_code: Dict[str, Dict[str, Any]] = {
            g["code"]: {"code": g["code"], "name": g["label"], "types": list(g["types"])}
            for g in loot_group_options
        }
        seen_types_by_group: Dict[str, set[str]] = {
            g["code"]: {t["code"] for t in g["types"]}
            for g in loot_group_options
        }
        for group_code, type_codes in report.item_groups:
            if group_code not in groups_by_code:
                groups_by_code[group_code] = {
                    "code": group_code,
                    "name": self._taxonomy.group_label(group_code),
                    "types": [],
                }
                seen_types_by_group[group_code] = set()
            for type_code in type_codes:
                if type_code not in seen_types_by_group[group_code]:
                    seen_types_by_group[group_code].add(type_code)
                    if type_code in self._taxonomy._ui_to_group:
                        type_label = self._taxonomy.category_label(type_code)
                    elif type_code in self._taxonomy.types:
                        type_label = self._taxonomy.label(type_code)
                    else:
                        type_label = items_strings.get(f"type.{type_code.lower()}", type_code.replace("-", " ").title())
                    groups_by_code[group_code]["types"].append(
                        {"code": type_code, "label": type_label}
                    )

        family_counts = {fam: len(report.items_by_family.get(fam, ())) for fam in ITEM_FAMILIES}
        self._write_page(
            title=f"All Items | {self.new_label} Data Wiki",
            output_path=WikiRoutes.items_index_output_path(),
            template_name="items_index.html",
            category="index",
            source_files=[
                "data/global/excel/uniqueitems.txt",
                "data/global/excel/setitems.txt",
                "data/global/excel/runes.txt",
            ],
            items_data=items_payload,
            items_strings=items_strings if emit_data_files else {},
            items_strings_json=items_strings_json,
            family_counts=family_counts,
            item_groups=list(groups_by_code.values()),
            drop_level_breakpoints=list(report.drop_level_breakpoints),
        )

        # Sets shell page
        self._write_page(
            title=f"Set Items | {self.new_label} Wiki",
            output_path=WikiRoutes.sets_index_output_path(),
            template_name="sets_index.html",
            category="index",
            source_files=["data/global/excel/sets.txt", "data/global/excel/setitems.txt"],
            sets_data=sets_payload,
            items_strings=items_strings if emit_data_files else {},
            items_strings_json=items_strings_json,
            set_count=len(report.sets),
        )

        # Runewords shell page
        rune_options = []
        for rc in report.runeword_rune_codes:
            short_name = items_strings.get(f"rune.short.{rc}", rc)
            full_name = items_strings.get(f"rune.full.{rc}", short_name)
            terms = []
            for t_val in (short_name, full_name, rc):
                if t_val and t_val not in terms:
                    terms.append(t_val)
            rune_options.append({
                "code": rc,
                "name": short_name,
                "icon_src": rune_icons_map.get(rc, ""),
                "filter_terms": "|".join(terms),
            })

        base_sort_order: Dict[str, int] = {
            code: idx for idx, code in enumerate(("tors", "shld", "mele", "miss", "weap", "helm"))
        }

        def _base_option_sort(option: Dict[str, str]) -> Tuple[int, str, str]:
            canon_lbl = self._taxonomy.canonical_label(option["code"]) or option["label"]
            return (base_sort_order.get(option["code"], 20), canon_lbl.casefold(), option["code"])

        base_options = [
            {
                "code": code,
                "label": items_strings.get(f"type.{code.lower()}", self._taxonomy.label(code) or code),
            }
            for code in report.runeword_base_codes
        ]
        self._write_page(
            title=f"Runewords | {self.new_label} Wiki",
            output_path=WikiRoutes.runewords_index_output_path(),
            template_name="runewords_index.html",
            category="index",
            source_files=[os.path.join(self.game_data_dir, "data", "global", "excel", "runes.txt")],
            runewords_data=runewords_payload,
            items_strings=items_strings if emit_data_files else {},
            items_strings_json=items_strings_json,
            runeword_count=len(report.runewords),
            rune_options=rune_options,
            base_options=sorted(base_options, key=_base_option_sort),
        )
        if return_rune_icons:
            return family_counts, rune_icons_map
        return family_counts


    @staticmethod
    def _runeword_base_filter_terms(base_items: List[str]) -> List[str]:
        terms: List[str] = []
        for base_item in base_items:
            base_label = str(base_item).strip()
            if base_label and base_label not in terms:
                terms.append(base_label)
        return terms

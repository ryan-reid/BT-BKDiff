from __future__ import annotations
from dataclasses import dataclass
import json
import html
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlencode

from d2lib.repository import (
    D2Repository,
    D2RepositoryProtocol,
    damage_type_options,
    resolve_act_name,
    resolve_canonical_string,
    resolve_localized_string,
)
from d2lib.services import (
    PropertyResolverService,
    CubeAnalyzerService,
    ReferenceAnalyzerService,
)
from d2lib.services.item_data import ItemDataService, _CanonicalRepoView
from d2lib.services.resolver import load_property_groups, resolve_property_sequence
from d2lib.services.skills import SkillAnalyzerService
from d2lib.services.recipes import RecipePresentationBuilder
from d2lib.models import (
    CubeRecipeGroupDTO,
    MiscGroupDTO,
    MiscItemDTO,
)
from d2lib.utils import slugify
from d2lib.wiki.routes import ITEM_FAMILIES, REPORT_SOURCES, WikiRoutes
from d2lib.wiki.renderers import HtmlWikiRenderer, WikiPublisher
from d2lib.wiki.publication import WikiSiteDTO, WikiSiteRecordingWriter, empty_wiki_site
from d2lib.wiki.history import item_history
from d2lib.wiki.history_cache import WikiHistoryCollector
from d2lib.wiki.history_comparison import write_history_comparisons
from d2lib.wiki.i18n import WikiTranslator
from pathlib import Path
from d2lib.wiki.builders import ItemIconExporter
from d2lib.wiki.affix_functions import AFFIX_FUNCTIONS_SLUG, affix_function_groups
from d2lib.wiki.comparison import affix_card_contexts

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
D2LIB_DIR = os.path.dirname(MODULE_DIR)
REPO_ROOT = os.path.abspath(os.path.join(D2LIB_DIR, "..", ".."))
DEFAULT_GAME_DATA_DIR = os.path.join(REPO_ROOT, "mods", "BKDiablo", "bkdiablo.mpq")


def _normalize_source_files(source_files: List[str]) -> List[str]:
    """Normalize source file paths to repo/data-relative POSIX paths for manifests."""
    normalized: List[str] = []
    for path in source_files:
        p = str(path).replace("\\", "/")
        for marker in ("/data/global/excel/", "/data/", "/global/excel/"):
            idx = p.find(marker)
            if idx != -1:
                p = p[idx + 1:]
                break
        normalized.append(p)
    return normalized


@dataclass
class _CanonicalWikiAnalysis:
    """Locale-neutral Backend tables and Business domain reports shared across locales."""

    repo_primary: D2Repository
    retail_repo_primary: D2Repository
    bk_prop_groups: Any
    retail_prop_groups: Any
    history_config: Dict[str, Any]
    history_collector: WikiHistoryCollector
    history_artifact: Dict[str, Any]
    history_aliases: Dict[str, Any]
    bases_report: Any
    base_comparison_rows_by_code: Dict[str, Any]
    items_report: Any
    misc_report: Any
    mercenaries_report: Any
    monsters_report: Any
    areas_report: Any
    mechanics_report: Any
    drop_weights_report: Any
    drop_sources_report: Any
    skills_report: Any
    classic_eff_labels: Dict[str, str]
    recipes_report: Any
    canon_recipe_groups: List[CubeRecipeGroupDTO]
    canon_recipe_pages: Dict[str, Any]
    references_report: Any
    available_excel_tables: List[str]
    canon_ref_pages: List[Dict[str, Any]]
    canon_ref_coverage: Dict[str, Any]
    canon_ref_cards: Dict[str, Dict[str, Any]]
    report_entries: List[Dict[str, str]]
    rune_icons: Dict[str, str]


class WikiContentBuilder:
    def __init__(
        self,
        item_db_dir: Optional[str] = None,
        skill_tree_dir: str = "",
        output_dir: str = "",
        old_item_db_dir: Optional[str] = None,
        old_label: str = "Retail",
        new_label: str = "BKDiablo",
        game_data_dir: Optional[str] = None,
        retail_data_dir: Optional[str] = None,
        layout_data_dir: Optional[str] = None,
        locale: str = "enUS",
        repo: Optional[D2Repository] = None,
        retail_repo: Optional[D2Repository] = None,
        asset_root_prefix: str = "",
        emit_shared_assets: bool = True,
        shared_revisions: Optional[dict] = None,
    ):
        self.item_db_dir = item_db_dir
        self.skill_tree_dir = skill_tree_dir
        self.output_dir = output_dir
        self.old_item_db_dir = old_item_db_dir
        self.old_label = old_label
        self.new_label = new_label
        self.game_data_dir = game_data_dir or DEFAULT_GAME_DATA_DIR
        self.retail_data_dir = retail_data_dir or os.path.join(REPO_ROOT, "data", "retail")
        self.layout_data_dir = layout_data_dir
        self.locale = str(locale or "enUS").strip() or "enUS"
        self.asset_root_prefix = str(asset_root_prefix or "").strip()
        self.emit_shared_assets = bool(emit_shared_assets)
        self._provided_repo = repo
        self._provided_retail_repo = retail_repo
        self._shared_revisions = shared_revisions
        self._icon_exporter: Optional[ItemIconExporter] = None
        self.site: WikiSiteDTO = empty_wiki_site(
            old_label,
            new_label,
            locale=self.locale,
            asset_root_prefix=self.asset_root_prefix,
        )
        self.writer = WikiSiteRecordingWriter(self.site)
        self.manifest = self.site["manifest"]
        self._repo: Optional[D2Repository] = repo
        self._retail_repo: Optional[D2Repository] = retail_repo

    def _init_runtime(
        self,
        *,
        bk_prop_groups: Any = None,
        retail_prop_groups: Any = None,
    ) -> None:
        self.site = empty_wiki_site(
            self.old_label,
            self.new_label,
            locale=self.locale,
            asset_root_prefix=self.asset_root_prefix,
        )
        self.writer = WikiSiteRecordingWriter(self.site)
        self.manifest = self.site["manifest"]
        self._icon_exporter = None

        # Cached repos — all _load_* and _write_* methods share these instances.
        if self._provided_repo is not None and getattr(self._provided_repo, "locale", self.locale) == self.locale:
            self._repo = self._provided_repo
        else:
            self._repo = D2Repository(self.game_data_dir, locale=self.locale)
        if self._provided_retail_repo is not None and getattr(self._provided_retail_repo, "locale", self.locale) == self.locale:
            self._retail_repo = self._provided_retail_repo
        else:
            self._retail_repo = D2Repository(self.retail_data_dir, locale=self.locale)
        # One resolution facade per repo — resolver + taxonomy + base-item names shared.
        if bk_prop_groups is None:
            bk_prop_groups = load_property_groups(self._repo)
        if retail_prop_groups is None:
            retail_prop_groups = load_property_groups(self._retail_repo) or bk_prop_groups
        self._bk_prop_groups = bk_prop_groups
        self._retail_prop_groups = retail_prop_groups
        self._item_data = ItemDataService(self._repo, bk_prop_groups)
        self._retail_item_data = ItemDataService(self._retail_repo, retail_prop_groups)
        self._taxonomy = self._item_data.taxonomy
        self._translator = WikiTranslator(self.locale, repo=self._repo)
        self.site["ui_strings"] = dict(self._translator.strings)

    def build(self) -> WikiSiteDTO:
        site, _ = self.build_canonical()
        return site

    def build_canonical(self) -> Tuple[WikiSiteDTO, _CanonicalWikiAnalysis]:
        """Run Backend loading and Business domain analysis once and emit the full primary site."""
        self._init_runtime()

        from d2lib.data.history import load_history_config
        from d2lib.domain.history import summarize_history_artifact

        history_config = load_history_config(Path(REPO_ROOT, "data", "item-history.json"))
        history_collector = WikiHistoryCollector(self.game_data_dir, Path(REPO_ROOT, ".cache", "item-history"), history_config)
        self._history = history_collector.collect()
        self._history_aliases = history_config.get("aliases", {})
        self.writer.write_text("data/item-history.json", json.dumps(self._history, ensure_ascii=True))
        self.writer.write_text(
            "data/history-summary.json",
            json.dumps(summarize_history_artifact(self._history).to_dict(), ensure_ascii=True),
        )

        # 1. Analyze every domain once (locale-neutral).
        bases_report, base_comparison_rows_by_code = self._analyze_bases_report()
        items_report = self._analyze_items_report(base_comparison_rows_by_code)
        misc_report = self._analyze_misc_report()
        mercenaries_report = self._analyze_mercenaries_report()
        monsters_report = self._analyze_monsters_report()
        areas_report = self._analyze_areas_report()
        mechanics_report = self._analyze_mechanics_report()
        drop_weights_report, drop_sources_report = self._analyze_drops_reports()
        skills_report, classic_eff_labels = self._analyze_skills_report()
        recipes_report, canon_recipe_groups, canon_recipe_pages = self._analyze_recipes_report()
        (
            references_report,
            available_excel_tables,
            canon_ref_pages,
            canon_ref_coverage,
            canon_ref_cards,
        ) = self._analyze_references_report()

        # 2. Resolve primary-locale strings and history links.
        bases_strings, history_base_groups, base_history_by_code = self._resolve_bases_slice(bases_report)
        items_strings, history_items_by_family, item_history_by_id = self._resolve_items_slice(items_report)
        misc_strings, history_misc_groups, gem_history_by_code = self._resolve_misc_slice(misc_report)
        recipes_strings, recipe_groups, recipe_pages_data = self._resolve_recipes_overlay(
            recipes_report, canon_recipe_groups, canon_recipe_pages,
        )
        references_strings, reference_pages, reference_coverage, reference_card_bundles = self._resolve_references_overlay(
            references_report, available_excel_tables, canon_ref_pages, canon_ref_coverage, canon_ref_cards,
        )
        skills_strings = self._resolve_skills_strings(skills_report, classic_eff_labels)

        write_history_comparisons(
            history_collector, self._history, self._repo, history_items_by_family, history_base_groups,
            history_misc_groups, self.writer, self.old_label, new_label=self.new_label,
            shared=self._shared_revisions,
        )

        # 3. Emit assets, data/*.json, domain string packs, and pages.
        self._write_assets()
        family_counts, rune_icons = self._write_items_pages(
            items_report, items_strings, item_history_by_id, return_rune_icons=True,
        )
        class_entries, skills_payload, skills_strings, skills_strings_json = self._write_skills_pages(
            skills_report, skills_strings,
        )
        base_family_count = self._write_bases_pages(bases_report, bases_strings, base_history_by_code)
        self._write_recipe_pages(recipes_report, recipes_strings, recipe_groups, recipe_pages_data)
        monster_count = self._write_bestiary_pages(monsters_report)
        area_count = self._write_areas_pages(areas_report)
        misc_count, gem_rune_count = self._write_misc_and_gems_pages(misc_report, misc_strings, gem_history_by_code)
        self._write_mechanics_pages(mechanics_report)
        self._write_mercenary_pages(mercenaries_report)
        drop_weight_count = self._write_drops_pages(drop_weights_report, drop_sources_report)
        self._write_reference_pages(
            references_report, references_strings, reference_pages, reference_coverage, reference_card_bundles,
        )
        report_entries = self._publish_reports()
        self._write_indexes(
            family_counts,
            class_entries,
            report_entries,
            area_count,
            base_family_count,
            recipe_groups,
            monster_count,
            misc_count,
            gem_rune_count,
            drop_weight_count,
            reference_pages,
            skills_data=skills_payload,
            skills_strings=skills_strings,
            skills_strings_json=skills_strings_json,
        )
        self._write_patch_notes_draft(family_counts, class_entries)
        self._write_manifest()

        canonical = _CanonicalWikiAnalysis(
            repo_primary=self._repo,
            retail_repo_primary=self._retail_repo,
            bk_prop_groups=self._bk_prop_groups,
            retail_prop_groups=self._retail_prop_groups,
            history_config=history_config,
            history_collector=history_collector,
            history_artifact=self._history,
            history_aliases=self._history_aliases,
            bases_report=bases_report,
            base_comparison_rows_by_code=base_comparison_rows_by_code,
            items_report=items_report,
            misc_report=misc_report,
            mercenaries_report=mercenaries_report,
            monsters_report=monsters_report,
            areas_report=areas_report,
            mechanics_report=mechanics_report,
            drop_weights_report=drop_weights_report,
            drop_sources_report=drop_sources_report,
            skills_report=skills_report,
            classic_eff_labels=classic_eff_labels,
            recipes_report=recipes_report,
            canon_recipe_groups=canon_recipe_groups,
            canon_recipe_pages=canon_recipe_pages,
            references_report=references_report,
            available_excel_tables=available_excel_tables,
            canon_ref_pages=canon_ref_pages,
            canon_ref_coverage=canon_ref_coverage,
            canon_ref_cards=canon_ref_cards,
            report_entries=report_entries,
            rune_icons=rune_icons,
        )
        return self.site, canonical

    def build_locale_overlay(self, canonical: _CanonicalWikiAnalysis) -> WikiSiteDTO:
        """Resolve strings and slotted page contexts for a secondary locale without re-running analysis."""
        if (
            self._provided_repo is None
            or getattr(self._provided_repo, "locale", self.locale) != self.locale
        ) and hasattr(canonical.repo_primary, "with_locale"):
            self._provided_repo = canonical.repo_primary.with_locale(self.locale)
        if (
            (
                self._provided_retail_repo is None
                or getattr(self._provided_retail_repo, "locale", self.locale) != self.locale
            )
            and canonical.retail_repo_primary is not None
            and hasattr(canonical.retail_repo_primary, "with_locale")
        ):
            self._provided_retail_repo = canonical.retail_repo_primary.with_locale(self.locale)
        self._init_runtime(
            bk_prop_groups=canonical.bk_prop_groups,
            retail_prop_groups=canonical.retail_prop_groups,
        )
        self._history = canonical.history_artifact
        self._history_aliases = canonical.history_aliases
        has_history_items = bool(canonical.history_artifact.get("items"))

        bases_strings, history_base_groups, base_history_by_code = self._resolve_bases_slice(
            canonical.bases_report, include_history=has_history_items,
        )
        items_strings, history_items_by_family, item_history_by_id = self._resolve_items_slice(
            canonical.items_report, include_history=has_history_items,
        )
        misc_strings, history_misc_groups, gem_history_by_code = self._resolve_misc_slice(
            canonical.misc_report, include_history=has_history_items,
        )
        recipes_strings, recipe_groups, recipe_pages_data = self._resolve_recipes_overlay(
            canonical.recipes_report, canonical.canon_recipe_groups, canonical.canon_recipe_pages,
        )
        references_strings, reference_pages, reference_coverage, reference_card_bundles = self._resolve_references_overlay(
            canonical.references_report,
            canonical.available_excel_tables,
            canonical.canon_ref_pages,
            canonical.canon_ref_coverage,
            canonical.canon_ref_cards,
        )
        if self.locale == canonical.repo_primary.locale:
            classic_eff_labels = canonical.classic_eff_labels
        elif self._repo is not None:
            _, classic_eff_labels = SkillAnalyzerService(self._repo, self_only=True).extract_classic_effects_and_labels()
        else:
            classic_eff_labels = {}
        skills_strings = self._resolve_skills_strings(canonical.skills_report, classic_eff_labels)

        if has_history_items:
            write_history_comparisons(
                canonical.history_collector,
                canonical.history_artifact,
                self._repo,
                history_items_by_family,
                history_base_groups,
                history_misc_groups,
                self.writer,
                self.old_label,
                new_label=self.new_label,
                shared=self._shared_revisions,
            )

        family_counts = self._write_items_pages(
            canonical.items_report,
            items_strings,
            item_history_by_id,
            emit_data_files=False,
            rune_icons=canonical.rune_icons,
        )
        class_entries, skills_payload, skills_strings, skills_strings_json = self._write_skills_pages(
            canonical.skills_report,
            skills_strings,
            emit_data_files=False,
        )
        base_family_count = self._write_bases_pages(
            canonical.bases_report,
            bases_strings,
            base_history_by_code,
            emit_data_files=False,
        )
        self._write_recipe_pages(
            canonical.recipes_report,
            recipes_strings,
            recipe_groups,
            recipe_pages_data,
            emit_data_files=False,
        )
        monster_count = self._write_bestiary_pages(canonical.monsters_report, emit_data_files=False)
        area_count = self._write_areas_pages(canonical.areas_report, emit_data_files=False)
        misc_count, gem_rune_count = self._write_misc_and_gems_pages(
            canonical.misc_report,
            misc_strings,
            gem_history_by_code,
            emit_data_files=False,
        )
        self._write_mechanics_pages(canonical.mechanics_report, emit_data_files=False)
        self._write_mercenary_pages(canonical.mercenaries_report, emit_data_files=False)
        drop_weight_count = self._write_drops_pages(
            canonical.drop_weights_report,
            canonical.drop_sources_report,
            emit_data_files=False,
        )
        self._write_reference_pages(
            canonical.references_report,
            references_strings,
            reference_pages,
            reference_coverage,
            reference_card_bundles,
            emit_data_files=False,
        )
        self._write_indexes(
            family_counts,
            class_entries,
            canonical.report_entries,
            area_count,
            base_family_count,
            recipe_groups,
            monster_count,
            misc_count,
            gem_rune_count,
            drop_weight_count,
            reference_pages,
            skills_data=skills_payload,
            skills_strings=skills_strings,
            skills_strings_json=skills_strings_json,
            emit_data_files=False,
        )
        self._write_patch_notes_draft(family_counts, class_entries)
        return self.site

    # ── Data loaders ────────────────────────────────────────────────────────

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

    def _analyze_mercenaries_report(self):
        from d2lib.data.mercenaries import load_hireling_records
        from d2lib.domain.mercenaries import compare_mercenaries

        current_records = load_hireling_records(self._repo)
        baseline_records = load_hireling_records(self._retail_repo)
        return compare_mercenaries(current_records, baseline_records)

    def _write_mercenary_pages(
        self,
        report=None,
        *,
        emit_data_files: bool = True,
    ) -> None:
        from d2lib.data.mercenaries import resolve_mercenary_strings

        if report is None:
            report = self._analyze_mercenaries_report()
        payload = report.to_dict()

        merc_strings = resolve_mercenary_strings(
            self._repo,
            report.string_keys,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["mercenaries"] = merc_strings
        merc_strings_json = (
            json.dumps(merc_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            self.writer.write_text("data/mercenaries.json", json.dumps(payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/mercenaries/{self.locale}.json",
                    json.dumps(merc_strings, ensure_ascii=False),
                )

        for group in payload["groups"]:
            for entry in group["types"]:
                init_name = merc_strings.get(entry["name_key"], entry["name_key"])
                init_variant = merc_strings.get(entry["variant_name_key"], entry["variant_name_key"])
                for offer in entry["offers"]:
                    diff_key = offer.get("difficulty_key") or ""
                    if not diff_key:
                        continue
                    diff_name = merc_strings.get(
                        offer.get("difficulty_name_key", ""),
                        offer.get("difficulty_name_key", diff_key),
                    )
                    diff_page_slug = slugify(f"{entry['id']}-{diff_key}")
                    self._write_page(
                        title=f"{init_name} ({init_variant} - {diff_name}) | {self.new_label} Wiki",
                        output_path=WikiRoutes.mercenary_output_path(diff_page_slug),
                        template_name="mercenary.html",
                        category="detail",
                        source_files=[],
                        mercenary_id=entry["id"],
                        difficulty_key=diff_key,
                        mercenary_initial_name=init_name,
                        mercenary_initial_variant=f"{init_variant} - {diff_name}" if diff_name else init_variant,
                        merc_strings_json=merc_strings_json,
                    )

                self._write_page(
                    title=f"{init_name} ({init_variant}) | {self.new_label} Wiki",
                    output_path=WikiRoutes.mercenary_output_path(entry["id"]),
                    template_name="mercenary.html",
                    category="detail",
                    source_files=[],
                    mercenary_id=entry["id"],
                    difficulty_key="",
                    mercenary_initial_name=init_name,
                    mercenary_initial_variant=init_variant,
                    merc_strings_json=merc_strings_json,
                )

        self._write_page(
            title=f"Mercenaries | {self.new_label} Wiki",
            output_path=WikiRoutes.mercenaries_index_output_path(),
            template_name="mercenaries_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", "hireling.txt"),
                os.path.join(self.retail_data_dir, "global", "excel", "hireling.txt"),
            ],
            merc_summary=payload["summary"],
            merc_strings_json=merc_strings_json,
        )

    def _canonical_repo_pair(
        self,
    ) -> Tuple[D2RepositoryProtocol, D2RepositoryProtocol, ItemDataService, ItemDataService]:
        if self.locale == "enUS" or not getattr(self._repo, "canonical_strings", None):
            return self._repo, self._retail_repo, self._item_data, self._retail_item_data
        canon_repo = _CanonicalRepoView(self._repo)
        canon_retail = _CanonicalRepoView(self._retail_repo)
        bk_groups = load_property_groups(canon_repo) or load_property_groups(self._repo)
        retail_groups = load_property_groups(canon_retail) or bk_groups
        return (
            canon_repo,
            canon_retail,
            ItemDataService(canon_repo, bk_groups),
            ItemDataService(canon_retail, retail_groups),
        )

    def _analyze_recipes_report(self):
        from d2lib.data.recipes import load_recipes_tables
        from d2lib.domain.recipes import normalize_recipes_report

        recipes_tables = load_recipes_tables(self._repo)
        canon_repo, canon_retail, canon_item_data, _ = self._canonical_repo_pair()
        canon_service = CubeAnalyzerService(canon_repo, canon_retail, resolver=canon_item_data.resolver)
        canon_groups = canon_service.analyze_all_recipes()
        canon_raw = canon_service.analyze_raw_recipes(include_removed=False)
        canon_pages = RecipePresentationBuilder(canon_service, canon_raw, canon_groups).build()
        report = normalize_recipes_report(canon_pages, canon_groups, tables=recipes_tables)
        return report, canon_groups, canon_pages

    def _resolve_recipes_overlay(
        self,
        report: Any,
        canon_groups: List[CubeRecipeGroupDTO],
        canon_pages: Dict[str, Any],
    ) -> Tuple[Dict[str, str], List[CubeRecipeGroupDTO], Dict[str, Any]]:
        from d2lib.data.recipes import resolve_recipes_strings
        from d2lib.domain.recipes import align_recipe_strings

        if self.locale == "enUS" or not getattr(self._repo, "canonical_strings", None):
            loc_groups = canon_groups
            loc_pages = canon_pages
            aligned = dict(report.canonical_strings)
        else:
            loc_service = CubeAnalyzerService(self._repo, self._retail_repo, resolver=self._item_data.resolver)
            loc_groups = loc_service.analyze_all_recipes()
            loc_raw = loc_service.analyze_raw_recipes(include_removed=False)
            loc_pages = RecipePresentationBuilder(loc_service, loc_raw, loc_groups).build()
            aligned = align_recipe_strings(canon_pages, loc_pages, canon_groups, loc_groups)

        recipes_strings = resolve_recipes_strings(
            self._repo,
            report.string_keys,
            aligned_strings=aligned,
            fallbacks=report.canonical_strings,
        )
        return recipes_strings, loc_groups, loc_pages

    def _build_recipes_slice(self) -> Tuple[Any, Dict[str, str], List[CubeRecipeGroupDTO], Dict[str, Any]]:
        report, canon_groups, canon_pages = self._analyze_recipes_report()
        recipes_strings, loc_groups, loc_pages = self._resolve_recipes_overlay(
            report, canon_groups, canon_pages,
        )
        return report, recipes_strings, loc_groups, loc_pages

    def _collect_reference_views(
        self,
        service: ReferenceAnalyzerService,
        baseline: ReferenceAnalyzerService,
        table_names: List[str],
        core_coverage_spec: Any,
        *,
        card_t=None,
        localize_section_titles: bool = False,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, Dict[str, Any]]]:
        pages = service.build_pages(table_names, baseline=baseline)
        coverage = service.build_coverage(pages, table_names, core_coverage_spec)
        affixes = next(page for page in pages if page["slug"] == "affixes")
        groups = affix_function_groups(service)
        pages.insert(pages.index(affixes) + 1, {
            "slug": AFFIX_FUNCTIONS_SLUG,
            "title": "Affixes by Function",
            "description": "Browse spawnable prefixes and suffixes by effect, sorted by roll range.",
            "sections": groups,
            "row_count": sum(len(group["rows"]) for group in groups),
            "source_tables": affixes["source_tables"],
            "search_text": "Affixes by Function effect prefix suffix affix level magicprefix magicsuffix",
        })
        card_bundles: Dict[str, Dict[str, Any]] = {}
        for page in pages:
            comparison_sections = [s for s in page.get("sections", ()) if "comparison_rows" in s]
            if not comparison_sections:
                continue
            card_bundles[page["slug"]] = {
                "source_tables": list(page.get("source_tables", ()) or ()),
                "sections": [
                    {
                        "table": sec["table"],
                        "title": (
                            self._translator.t_or(f"references.table.{sec['table']}", sec["title"])
                            if localize_section_titles
                            else sec["title"]
                        ),
                        "item_types": {
                            code: label
                            for row in sec["comparison_rows"]
                            for roll in row["old"] + row["new"]
                            for code, label in roll["item_types"].items()
                        },
                        "cards": [
                            {"family": sec["table"], **card}
                            for row in sec["comparison_rows"]
                            for card in affix_card_contexts(row, t=card_t)
                        ],
                    }
                    for sec in comparison_sections
                ],
            }
        return pages, coverage, card_bundles

    def _analyze_references_report(self):
        from d2lib.data.references import load_references_tables
        from d2lib.domain.references import CORE_RAW_TABLE_COVERAGE, normalize_references_report

        table_names = self._available_excel_tables()
        refs_tables = load_references_tables(self._repo, available_tables=table_names)
        canon_repo, canon_retail, canon_item_data, canon_retail_data = self._canonical_repo_pair()
        canon_service = ReferenceAnalyzerService(canon_repo, canon_item_data.resolver)
        canon_baseline = ReferenceAnalyzerService(canon_retail, canon_retail_data.resolver)
        canon_pages, canon_coverage, canon_cards = self._collect_reference_views(
            canon_service,
            canon_baseline,
            table_names,
            CORE_RAW_TABLE_COVERAGE,
            card_t=None,
            localize_section_titles=False,
        )
        report = normalize_references_report(
            canon_pages,
            canon_coverage,
            canon_affix_cards_by_slug=canon_cards,
            tables=refs_tables,
        )
        return report, table_names, canon_pages, canon_coverage, canon_cards

    def _resolve_references_overlay(
        self,
        report: Any,
        table_names: List[str],
        canon_pages: List[Dict[str, Any]],
        canon_coverage: Dict[str, Any],
        canon_cards: Dict[str, Dict[str, Any]],
    ) -> Tuple[Dict[str, str], List[Dict[str, Any]], Dict[str, Any], Dict[str, Dict[str, Any]]]:
        from d2lib.data.references import resolve_references_strings
        from d2lib.domain.references import CORE_RAW_TABLE_COVERAGE, align_reference_strings

        if self.locale == "enUS":
            loc_pages, loc_coverage = canon_pages, canon_coverage
            loc_cards = {
                slug: {
                    **bundle,
                    "sections": [
                        {
                            **sec,
                            "title": self._translator.t_or(f"references.table.{sec['table']}", sec["title"]),
                            "cards": [
                                {"family": sec["table"], **card}
                                for row in next(p for p in loc_pages if p["slug"] == slug)["sections"]
                                if row["table"] == sec["table"]
                                for comp_row in row["comparison_rows"]
                                for card in affix_card_contexts(comp_row, t=self._translator.t)
                            ],
                        }
                        for sec in bundle["sections"]
                    ],
                }
                for slug, bundle in canon_cards.items()
            }
        else:
            loc_service = ReferenceAnalyzerService(self._repo, self._item_data.resolver)
            loc_baseline = ReferenceAnalyzerService(self._retail_repo, self._retail_item_data.resolver)
            loc_pages, loc_coverage, loc_cards = self._collect_reference_views(
                loc_service,
                loc_baseline,
                table_names,
                CORE_RAW_TABLE_COVERAGE,
                card_t=self._translator.t,
                localize_section_titles=True,
            )

        aligned = align_reference_strings(
            canon_pages,
            loc_pages,
            loc_coverage,
            canon_affix_cards_by_slug=canon_cards,
            loc_affix_cards_by_slug=loc_cards,
        )
        references_strings = resolve_references_strings(
            self._repo,
            report.string_keys,
            aligned_strings=aligned,
            fallbacks=report.canonical_strings,
        )
        return references_strings, loc_pages, loc_coverage, loc_cards

    def _build_references_slice(
        self,
    ) -> Tuple[Any, Dict[str, str], List[Dict[str, Any]], Dict[str, Any], Dict[str, Dict[str, Any]]]:
        report, table_names, canon_pages, canon_coverage, canon_cards = self._analyze_references_report()
        references_strings, loc_pages, loc_coverage, loc_cards = self._resolve_references_overlay(
            report, table_names, canon_pages, canon_coverage, canon_cards,
        )
        return report, references_strings, loc_pages, loc_coverage, loc_cards

    def _available_excel_tables(self) -> List[str]:
        for excel_dir in (
            os.path.join(self.game_data_dir, "data", "global", "excel"),
            os.path.join(self.game_data_dir, "global", "excel"),
        ):
            if os.path.isdir(excel_dir):
                return sorted(
                    os.path.splitext(filename)[0]
                    for filename in os.listdir(excel_dir)
                    if filename.lower().endswith(".txt")
                )
        return []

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

    # ── Writers ─────────────────────────────────────────────────────────────

    def _get_icon_exporter(self) -> ItemIconExporter:
        if self._icon_exporter is None:
            self._icon_exporter = ItemIconExporter(
                self.writer,
                self.game_data_dir,
                self.retail_data_dir,
                repository=self._repo,
                emit_assets=self.emit_shared_assets,
            )
        return self._icon_exporter

    def _write_assets(self) -> None:
        if not self.emit_shared_assets:
            return
        ASSET_SOURCE_DIR = os.path.join(MODULE_DIR, "..", "wiki_assets")
        if not os.path.isdir(ASSET_SOURCE_DIR):
            ASSET_SOURCE_DIR = os.path.join(D2LIB_DIR, "wiki_assets")
        for filename in sorted(os.listdir(ASSET_SOURCE_DIR)):
            source_path = os.path.join(ASSET_SOURCE_DIR, filename)
            if os.path.isfile(source_path):
                self.writer.copy_asset(source_path, f"assets/{filename}")

    @staticmethod
    def _compact_history(raw_hist: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        hist = raw_hist or {}
        rev_path = str(hist.get("revisions_path") or "")
        summary: Dict[str, Any] = {
            "coverage": hist.get("coverage", "unavailable"),
            "events_count": len(hist.get("events") or []),
            "gaps_count": len(hist.get("gaps") or []),
            "revisions_file": os.path.basename(rev_path) if rev_path else "",
        }
        for event_key in ("first", "last_change"):
            ev = hist.get(event_key)
            summary[event_key] = (
                {
                    k: ev[k]
                    for k in ("timestamp", "date", "short_commit", "url", "release")
                    if k in ev
                }
                if ev
                else None
            )
        return summary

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

    def _write_recipe_pages(
        self,
        report: Any,
        recipes_strings: Dict[str, str],
        groups: List[CubeRecipeGroupDTO],
        recipe_pages: Dict[str, Any],
        *,
        emit_data_files: bool = True,
    ) -> None:
        self.site.setdefault("domain_strings", {})["recipes"] = recipes_strings
        if emit_data_files:
            self.writer.write_text("data/recipes.json", json.dumps(report.to_dict(), ensure_ascii=True))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/recipes/{self.locale}.json",
                    json.dumps(recipes_strings, ensure_ascii=False),
                )
            self.writer.write_text("data/recipes-overview.json", json.dumps(recipe_pages["overview"], indent=2))
            self.writer.write_text("data/recipes-crafting.json", json.dumps(recipe_pages["crafting"], indent=2))
            self.writer.write_text("data/recipes-all.json", json.dumps(recipe_pages["all"], indent=2))
            self.writer.write_text("data/recipes-raw.json", json.dumps(recipe_pages["raw"], indent=2))

        recipes_strings_json = json.dumps(recipes_strings, ensure_ascii=False) if emit_data_files else "{}"
        common_ctx = {
            "recipes_data_url": "data/recipes.json",
            "recipes_strings_json": recipes_strings_json,
        }
        cubemain_src = [os.path.join(self.game_data_dir, "data", "global", "excel", "cubemain.txt")]
        self._write_page(title=f"Cube Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_index_output_path(), template_name="recipes_index.html", category="index", source_files=cubemain_src, groups=groups, overview=recipe_pages["overview"], recipes_summary=report.summary, **common_ctx)
        self._write_page(title=f"Crafting Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_crafting_output_path(), template_name="recipes_crafting.html", category="index", source_files=cubemain_src, page=recipe_pages["crafting"], **common_ctx)
        self._write_page(title=f"Corruption Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_corruptions_output_path(), template_name="recipes_corruptions.html", category="index", source_files=cubemain_src, page=recipe_pages["corruptions"], **common_ctx)
        self._write_page(title=f"Pierce Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_pierce_output_path(), template_name="recipes_pierce.html", category="index", source_files=cubemain_src, page=recipe_pages["pierce"], **common_ctx)
        self._write_page(title=f"Reforge and Upgrade Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_reforge_upgrade_output_path(), template_name="recipes_reforge_upgrade.html", category="index", source_files=cubemain_src, page=recipe_pages["reforge_upgrade"], **common_ctx)
        self._write_page(title=f"Rune and Material Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_materials_output_path(), template_name="recipes_materials.html", category="index", source_files=cubemain_src, page=recipe_pages["materials"], **common_ctx)
        self._write_page(title=f"All Cube Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_all_output_path(), template_name="recipes_all.html", category="index", source_files=cubemain_src, page=recipe_pages["all"], **common_ctx)
        self._write_page(title=f"Raw Cube Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_raw_output_path(), template_name="recipes_raw.html", category="index", source_files=cubemain_src, page=recipe_pages["raw"], **common_ctx)

    def _analyze_monsters_report(self):
        from d2lib.data.monsters import load_monsters_tables
        from d2lib.domain.monsters import compare_monsters

        current_tables = load_monsters_tables(self._repo)
        baseline_tables = load_monsters_tables(self._retail_repo)
        return compare_monsters(current_tables, baseline_tables)

    def _write_bestiary_pages(
        self,
        report=None,
        *,
        emit_data_files: bool = True,
    ) -> int:
        from d2lib.data.monsters import resolve_monster_strings

        if report is None:
            report = self._analyze_monsters_report()
        payload = report.to_dict() if emit_data_files else {}

        bestiary_strings = resolve_monster_strings(
            self._repo,
            report.string_keys,
            report.immunity_codes,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["bestiary"] = bestiary_strings
        bestiary_strings_json = (
            json.dumps(bestiary_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            self.writer.write_text("data/bestiary.json", json.dumps(payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/bestiary/{self.locale}.json",
                    json.dumps(bestiary_strings, ensure_ascii=False),
                )

        self._write_page(
            title=f"Bestiary | {self.new_label} Wiki",
            output_path=WikiRoutes.bestiary_index_output_path(),
            template_name="bestiary_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", "monstats.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "levels.txt"),
            ],
            bestiary_strings_json=bestiary_strings_json,
            bestiary_data=payload,
            bestiary_strings=bestiary_strings if emit_data_files else {},
        )
        return report.summary["total"]

    def _analyze_areas_report(self):
        from d2lib.data.areas import AreasTablesRecord, load_areas_tables
        from d2lib.domain.areas import analyze_areas

        if os.path.isdir(self.game_data_dir):
            tables = load_areas_tables(
                self._repo,
                self.game_data_dir,
                layout_data_dir=self.layout_data_dir,
                retail_data_dir=self.retail_data_dir,
            )
        else:
            tables = AreasTablesRecord()

        return analyze_areas(tables)

    def _write_areas_pages(
        self,
        report=None,
        *,
        emit_data_files: bool = True,
    ) -> int:
        from d2lib.data.areas import resolve_area_strings

        if report is None:
            report = self._analyze_areas_report()
        payload = report.to_dict() if emit_data_files else {}

        area_strings = resolve_area_strings(
            self._repo,
            report.string_keys,
            report.act_ids,
            report.immunity_codes,
            area_name_chains=report.area_name_chains(),
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["areas"] = area_strings
        areas_strings_json = (
            json.dumps(area_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            self.writer.write_text("data/areas.json", json.dumps(payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/areas/{self.locale}.json",
                    json.dumps(area_strings, ensure_ascii=False),
                )

        area_act_options = [
            {
                "id": act_id,
                "label": area_strings.get(f"act.label.{act_id}", resolve_act_name(self._repo, act_id)),
            }
            for act_id in report.act_ids
        ]
        area_immunity_options = damage_type_options(self._repo)
        self._write_page(
            title=f"Areas | {self.new_label} Data Wiki",
            output_path=WikiRoutes.areas_index_output_path(),
            template_name="areas_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", "levels.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "monstats.txt"),
            ],
            area_count=len(report.areas),
            area_act_options=area_act_options,
            area_level_breakpoints=list(report.level_breakpoints),
            area_immunity_options=area_immunity_options,
            areas_strings_json=areas_strings_json,
        )
        return len(report.areas)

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
            self.writer.write_text("data/gems-runes.json", json.dumps(gems_payload, indent=2))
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

    def _analyze_mechanics_report(self):
        from d2lib.data.mechanics import load_mechanics_tables
        from d2lib.domain.mechanics import compare_mechanics

        current_tables = load_mechanics_tables(self._repo)
        baseline_tables = load_mechanics_tables(self._retail_repo)
        return compare_mechanics(current_tables, baseline_tables)

    def _write_mechanics_pages(
        self,
        report=None,
        *,
        emit_data_files: bool = True,
    ) -> None:
        from d2lib.data.mechanics import resolve_mechanics_strings

        if report is None:
            report = self._analyze_mechanics_report()

        mech_strings = resolve_mechanics_strings(
            self._repo,
            report.string_keys,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["mechanics"] = mech_strings
        mechanics_strings_json = (
            json.dumps(mech_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            payload = report.to_dict()
            self.writer.write_text("data/mechanics.json", json.dumps(payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/mechanics/{self.locale}.json",
                    json.dumps(mech_strings, ensure_ascii=False),
                )

        self._write_page(
            title=f"Mechanics & Progression | {self.new_label} Wiki",
            output_path=WikiRoutes.mechanics_output_path(),
            template_name="mechanics.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", fname)
                for fname in ("experience.txt", "difficultylevels.txt", "skills.txt", "missiles.txt",
                              "charstats.txt", "properties.txt", "itemstatcost.txt", "gamble.txt")
            ],
            mechanics_strings_json=mechanics_strings_json,
        )

    def _analyze_drops_reports(self):
        from d2lib.data.drops import load_drops_tables
        from d2lib.domain.drops import analyze_drop_sources, analyze_drop_weights

        tables = load_drops_tables(self._repo)
        return analyze_drop_weights(tables), analyze_drop_sources(tables)

    def _write_drops_pages(
        self,
        weights_report=None,
        sources_report=None,
        *,
        emit_data_files: bool = True,
    ) -> int:
        from d2lib.data.drops import resolve_drops_strings

        if weights_report is None or sources_report is None:
            weights_report, sources_report = self._analyze_drops_reports()
        weights_payload = weights_report.to_dict() if emit_data_files else {}
        sources_payload = sources_report.to_dict() if emit_data_files else {}

        merged_keys = set(weights_report.string_keys) | set(sources_report.string_keys)
        merged_chains_by_code = {
            chain[0]: chain
            for chain in (*sources_report.base_item_chains, *weights_report.base_item_chains)
        }
        drops_strings = resolve_drops_strings(
            self._repo,
            merged_keys,
            base_item_chains=tuple(merged_chains_by_code.values()),
            fallbacks=dict(weights_report.item_fallbacks),
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["drops"] = drops_strings
        drops_strings_json = (
            json.dumps(drops_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            self.writer.write_text("data/drop-weights.json", json.dumps(weights_payload, indent=2))
            self.writer.write_text("data/drop-sources.json", json.dumps(sources_payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/drops/{self.locale}.json",
                    json.dumps(drops_strings, ensure_ascii=False),
                )

        self._write_page(
            title=f"Drops | {self.new_label} Wiki",
            output_path=WikiRoutes.drops_index_output_path(),
            template_name="drops_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", fname)
                for fname in ("uniqueitems.txt", "setitems.txt", "treasureclassex.txt")
            ],
            set_group_count=weights_report.summary.set_pools,
            unique_group_count=weights_report.summary.unique_pools,
            total_group_count=weights_report.summary.total_pools,
            drops_weights_data=weights_payload,
            drops_strings=drops_strings if emit_data_files else {},
            drops_strings_json=drops_strings_json,
        )
        self._write_page(
            title=f"Drop Sources | {self.new_label} Wiki",
            output_path=WikiRoutes.drop_sources_output_path(),
            template_name="drop_sources.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", fname)
                for fname in (
                    "treasureclassex.txt", "monstats.txt", "superuniques.txt",
                    "weapons.txt", "armor.txt", "misc.txt", "uniqueitems.txt", "setitems.txt",
                )
            ],
            summary=sources_payload.get("summary", {}) if emit_data_files else {},
            drops_sources_data=sources_payload,
            drops_strings=drops_strings if emit_data_files else {},
            drops_strings_json=drops_strings_json,
        )
        return weights_report.summary.total_pools

    def _write_reference_pages(
        self,
        report: Any,
        references_strings: Dict[str, str],
        pages: List[Dict[str, Any]],
        coverage: Dict[str, Any],
        card_bundles: Dict[str, Dict[str, Any]],
        *,
        emit_data_files: bool = True,
    ) -> None:
        self.site.setdefault("domain_strings", {})["references"] = references_strings
        if emit_data_files:
            self.writer.write_text("data/references.json", json.dumps(report.to_dict(), ensure_ascii=True))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/references/{self.locale}.json",
                    json.dumps(references_strings, ensure_ascii=False),
                )
            self.writer.write_text("data/references-raw-coverage.json", json.dumps(coverage, indent=2))

        references_strings_json = json.dumps(references_strings, ensure_ascii=False) if emit_data_files else "{}"
        common_ctx = {
            "references_data_url": "data/references.json",
            "references_strings_json": references_strings_json,
        }
        index_entries = [
            {
                "slug": page["slug"],
                "title": page["title"],
                "description": page["description"],
                "href": WikiRoutes.route_from_output_path(WikiRoutes.reference_output_path(page["slug"])),
                "row_count": page["row_count"],
                "source_tables": page["source_tables"],
                "search_text": page["search_text"],
            }
            for page in pages
            if page["slug"] != AFFIX_FUNCTIONS_SLUG
        ]
        self._write_page(
            title=f"References | {self.new_label} Wiki",
            output_path=WikiRoutes.references_index_output_path(),
            template_name="references_index.html",
            category="index",
            source_files=[],
            pages=index_entries,
            coverage=coverage,
            references_summary=report.summary,
            **common_ctx,
        )

        for page in pages:
            if emit_data_files:
                self.writer.write_text(f"data/references-{page['slug']}.json", json.dumps(page, indent=2))
            source_files = [
                os.path.join(self.game_data_dir, "data", "global", "excel", f"{table}.txt")
                for table in page["source_tables"]
            ]
            if page["slug"] == AFFIX_FUNCTIONS_SLUG:
                for slug in ("affixes", AFFIX_FUNCTIONS_SLUG):
                    function_page = dict(page, title="Affixes", slug="affixes") if slug == "affixes" else page
                    self._write_page(
                        title=f"{function_page['title']} | {self.new_label} Wiki",
                        output_path=WikiRoutes.reference_output_path(slug),
                        template_name="affix_functions.html",
                        category="index",
                        source_files=source_files,
                        page=function_page,
                        reference_slug=AFFIX_FUNCTIONS_SLUG,
                        reference_row_count=page.get("row_count", 0),
                        affix_view="function",
                        affix_default_entry=slug == "affixes",
                        **common_ctx,
                    )
                continue

            is_affix_page = page["slug"] == "affixes"
            display_page = dict(page, title="Affix Cards") if is_affix_page else page
            output_slug = "affixes/cards" if is_affix_page else page["slug"]
            bundle = card_bundles.get(page["slug"])
            card_total = sum(len(sec.get("cards", ())) for sec in bundle.get("sections", ())) if bundle else page.get("row_count", 0)
            self._write_page(
                title=f"{display_page['title']} | {self.new_label} Wiki",
                output_path=WikiRoutes.reference_output_path(output_slug),
                template_name="reference_table.html",
                category="index",
                source_files=source_files,
                page=display_page,
                reference_slug=page["slug"],
                reference_row_count=card_total,
                has_comparison_cards=bool(bundle),
                affix_view="cards" if is_affix_page else None,
                **common_ctx,
            )

        coverage_page = {
            "slug": "raw-coverage",
            "title": "Raw Coverage",
            "description": "Every raw Excel txt table detected in the mod data and whether it is mapped into a generated wiki surface.",
            "sections": [
                {
                    "title": "Raw Tables",
                    "table": "coverage",
                    "row_count": len(coverage.get("rows", [])),
                    "rows": [
                        {
                            "label": row["table"],
                            "fields": [
                                {"label": self._translator.t("references.field_rows"), "value": str(row["row_count"])},
                                {"label": self._translator.t("references.field_coverage"), "value": row["coverage"]},
                                {"label": self._translator.t("references.field_status"), "value": row["status"]},
                            ],
                            "properties": [],
                            "search_text": row["search_text"],
                        }
                        for row in coverage.get("rows", [])
                    ],
                }
            ],
        }
        if emit_data_files:
            self.writer.write_text("data/references-raw-coverage-page.json", json.dumps(coverage_page, indent=2))
        self._write_page(
            title=f"Raw Coverage | {self.new_label} Wiki",
            output_path=WikiRoutes.reference_output_path("raw-coverage"),
            template_name="reference_table.html",
            category="index",
            source_files=[],
            page=coverage_page,
            reference_slug="raw-coverage",
            reference_row_count=len(coverage.get("rows", [])),
            has_comparison_cards=False,
            **common_ctx,
        )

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
        items_strings_json = (
            json.dumps(items_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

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
            self.writer.write_text("data/sets.json", json.dumps(sets_payload, indent=2))
            self.writer.write_text("data/runewords.json", json.dumps(runewords_payload, indent=2))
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

    def _analyze_skills_report(self):
        from d2lib.data.skills import load_skills_tables
        from d2lib.domain.skills import compare_skills

        current_tables = load_skills_tables(self._repo)
        baseline_tables = load_skills_tables(getattr(self, "_retail_repo", None))
        analyzer = SkillAnalyzerService(self._repo, self_only=True) if getattr(self, "_repo", None) else None
        if analyzer is not None:
            classic_by_skill, classic_eff_labels = analyzer.extract_classic_effects_and_labels()
        else:
            classic_by_skill, classic_eff_labels = {}, {}

        report = compare_skills(
            current_tables,
            baseline_tables,
            classic_by_skill=classic_by_skill,
            calc_analyzer=analyzer,
        )
        return report, classic_eff_labels

    def _resolve_skills_strings(self, report, classic_eff_labels: Dict[str, str]) -> Dict[str, str]:
        from d2lib.data.skills import resolve_skills_strings

        return resolve_skills_strings(
            self._repo,
            report.string_keys,
            tooltip_keys=report.tooltip_keys,
            class_records=report.class_records,
            element_codes=report.element_codes,
            synergy_effect_specs=report.synergy_effect_specs,
            classic_effect_labels=classic_eff_labels,
            string_fallbacks=dict(report.string_fallbacks),
            fallback_repos=(getattr(self, "_retail_repo", None),),
        )

    def _build_skills_slice(self):
        report, classic_eff_labels = self._analyze_skills_report()
        skills_strings = self._resolve_skills_strings(report, classic_eff_labels)
        return report, skills_strings

    def _write_skills_pages(
        self,
        report=None,
        skills_strings: Optional[Dict[str, str]] = None,
        *,
        emit_data_files: bool = True,
    ) -> Tuple[List[Dict[str, str]], Dict[str, Any], Dict[str, str], str]:
        if report is None or skills_strings is None:
            report, skills_strings = self._build_skills_slice()

        self.site.setdefault("domain_strings", {})["skills"] = skills_strings
        skills_strings_json = (
            json.dumps(skills_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )
        payload = report.to_dict() if emit_data_files else {}

        if emit_data_files:
            self.writer.write_text("data/skills.json", json.dumps(payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/skills/{self.locale}.json",
                    json.dumps(skills_strings, ensure_ascii=False),
                )

        class_nav = [
            {
                "class_id": cls["class_id"],
                "slug": cls["class_slug"],
                "name": skills_strings.get(cls["name_key"], cls["fallback_name"]),
                "compact_href": WikiRoutes.route_from_output_path(WikiRoutes.class_output_path(cls["class_slug"])),
                "cards_href": WikiRoutes.route_from_output_path(WikiRoutes.class_cards_output_path(cls["class_slug"])),
            }
            for cls in report.classes
        ]

        entries: List[Dict[str, str]] = []
        translator = getattr(self, "_translator", None)
        for cls in report.classes:
            class_id = cls["class_id"]
            class_slug = cls["class_slug"]
            title = skills_strings.get(cls["name_key"], cls["fallback_name"])
            output_path = WikiRoutes.class_output_path(class_slug)
            cards_output_path = WikiRoutes.class_cards_output_path(class_slug)
            href = WikiRoutes.route_from_output_path(output_path)

            self._write_page(
                title=f"{title} | Class Skills",
                output_path=output_path,
                template_name="class_compact.html",
                category="class",
                source_files=cls.get("source_files", []),
                skills_data_url="data/skills.json",
                skills_data=payload,
                skills_strings=skills_strings if emit_data_files else {},
                skills_strings_json=skills_strings_json,
                class_id=class_id,
                class_slug=class_slug,
                class_name=title,
                class_nav=class_nav,
                skill_view="compact",
                skill_count=cls.get("skill_count", len(cls.get("skills", []))),
                has_damage=bool(cls.get("has_damage")),
            )
            self._write_page(
                title=f"{title} | Class Skills (Comparison Cards)",
                output_path=cards_output_path,
                template_name="class.html",
                category="class",
                source_files=cls.get("source_files", []),
                skills_data_url="data/skills.json",
                skills_data=payload,
                skills_strings=skills_strings if emit_data_files else {},
                skills_strings_json=skills_strings_json,
                class_id=class_id,
                class_slug=class_slug,
                class_name=title,
                class_nav=class_nav,
                skill_view="cards",
                skill_count=len(cls.get("skills", [])),
                has_damage=bool(cls.get("has_damage")),
            )
            skill_terms = []
            for sk in cls.get("skills", []):
                sname = skills_strings.get(sk["name_key"], sk["fallback_name"])
                skill_terms.append(sname)
                if sk.get("id") and sk["id"].casefold() != sname.casefold():
                    skill_terms.append(sk["id"])
            skill_count = cls.get("skill_count", len(cls.get("skills", [])))
            entries.append({
                "class_id": class_id,
                "class_slug": class_slug,
                "title": title,
                "href": href,
                "summary": translator.t("classes.skills_count", count=skill_count) if translator else f"{skill_count} skills",
                "search_text": f"{title} {' '.join(skill_terms)}",
            })
        return entries, payload, skills_strings, skills_strings_json

    def _write_class_pages(self, class_pages: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        """Legacy navigation-only stub preserved for unit tests of class switcher links."""
        class_nav = []
        for nav_page in class_pages:
            nav_title = nav_page["class_name"]
            nav_slug = nav_page.get("class_slug") or slugify(nav_page.get("class_id") or nav_title)
            class_nav.append({
                "class_id": nav_page.get("class_id", ""),
                "slug": nav_slug,
                "name": nav_title,
                "compact_href": WikiRoutes.route_from_output_path(WikiRoutes.class_output_path(nav_slug)),
                "cards_href": WikiRoutes.route_from_output_path(WikiRoutes.class_cards_output_path(nav_slug)),
            })
        entries: List[Dict[str, str]] = []
        for page in class_pages:
            title = page["class_name"]
            class_slug = page.get("class_slug") or slugify(page.get("class_id") or title)
            self._write_page(
                title=f"{title} | Class Skills",
                output_path=WikiRoutes.class_output_path(class_slug),
                template_name="class_compact.html",
                category="class",
                source_files=page.get("source_files", []),
                page=page,
                class_nav=class_nav,
                skill_view="compact",
                classic_skills=[],
                classic_groups=[],
            )
            self._write_page(
                title=f"{title} | Class Skills (Comparison Cards)",
                output_path=WikiRoutes.class_cards_output_path(class_slug),
                template_name="class.html",
                category="class",
                source_files=page.get("source_files", []),
                page=page,
                class_nav=class_nav,
                skill_view="cards",
                item_entries={"skill": []},
                item_section_titles={"skill": "Skills"},
            )
            entries.append({"title": title, "href": WikiRoutes.route_from_output_path(WikiRoutes.class_output_path(class_slug)), "summary": "", "search_text": title})
        return entries

    @staticmethod
    def _runeword_base_filter_terms(base_items: List[str]) -> List[str]:
        terms: List[str] = []
        for base_item in base_items:
            base_label = str(base_item).strip()
            if base_label and base_label not in terms:
                terms.append(base_label)
        return terms

    def _write_indexes(
        self,
        family_counts: Dict[str, int],
        class_entries: List[Dict[str, str]],
        report_entries: List[Dict[str, str]],
        area_count: int,
        base_family_count: int,
        recipe_groups: List[CubeRecipeGroupDTO],
        monster_count: int,
        misc_count: int,
        gem_rune_count: int,
        drop_weight_count: int,
        reference_pages: List[Dict[str, Any]],
        *,
        skills_data: Optional[Dict[str, Any]] = None,
        skills_strings: Optional[Dict[str, str]] = None,
        skills_strings_json: str = "{}",
        emit_data_files: bool = True,
    ) -> None:
        from d2lib.domain.catalog import build_catalog_report

        recipe_count = sum(len(g["recipes"]) for g in recipe_groups)
        reference_count = sum(page["slug"] != AFFIX_FUNCTIONS_SLUG for page in reference_pages) + 1
        total_items = sum(family_counts.values())
        if emit_data_files:
            catalog_report = build_catalog_report(
                {
                    "unique": family_counts.get("unique", 0),
                    "set": family_counts.get("set", 0),
                    "runeword": family_counts.get("runeword", 0),
                    "total_items": total_items,
                    "class_count": len(class_entries),
                    "area_count": area_count,
                    "base_family_count": base_family_count,
                    "recipe_count": recipe_count,
                    "monster_count": monster_count,
                    "misc_count": misc_count,
                    "gem_rune_count": gem_rune_count,
                    "drop_weight_count": drop_weight_count,
                    "reference_count": reference_count,
                },
                report_entries,
            )
            self.writer.write_text("data/catalog.json", json.dumps(catalog_report.to_dict(), ensure_ascii=True))

        self._write_page(
            title=f"{self.new_label} Data Wiki",
            output_path=WikiRoutes.home_output_path(),
            template_name="home.html",
            category="index",
            source_files=[],
            item_counts=dict(family_counts),
            class_count=len(class_entries),
            area_count=area_count,
            base_family_count=base_family_count,
            recipe_count=recipe_count,
            monster_count=monster_count,
            misc_count=misc_count,
            gem_rune_count=gem_rune_count,
            drop_weight_count=drop_weight_count,
            reference_count=reference_count,
            total_items=total_items,
            reports=report_entries,
        )

        self._write_page(
            title=f"Classes | {self.new_label} Data Wiki",
            output_path=WikiRoutes.classes_index_output_path(),
            template_name="classes_index.html",
            category="index",
            source_files=[],
            classes=class_entries,
            skills_data_url="data/skills.json",
            skills_data=skills_data or {},
            skills_strings=skills_strings or {},
            skills_strings_json=skills_strings_json,
        )
        self._write_page(title=f"Reports | {self.new_label} Data Wiki", output_path=WikiRoutes.reports_index_output_path(), template_name="reports_index.html", category="index", source_files=[], reports=report_entries)

    def _write_patch_notes_draft(
        self,
        family_counts: Dict[str, int],
        class_entries: List[Dict[str, str]],
    ) -> None:
        self._write_page(
            title=f"Full Patch Notes Draft | {self.new_label} Data Wiki",
            output_path=WikiRoutes.patch_notes_output_path(),
            template_name="patch_notes.html",
            category="patch",
            source_files=[],
            total_items=sum(family_counts.values()),
            class_count=len(class_entries),
        )

    def _publish_reports(self) -> List[Dict[str, str]]:
        reports_root = os.path.normpath(os.path.join(self.output_dir, ".."))
        entries: List[Dict[str, str]] = []
        for report in REPORT_SOURCES:
            source_dir = os.path.join(reports_root, report["source_dir"])
            if not os.path.isdir(source_dir):
                continue
            copied_files = 0
            for root, _, files in os.walk(source_dir):
                for filename in files:
                    if not filename.endswith((".html", ".css", ".json")):
                        continue
                    source_path = os.path.join(root, filename)
                    rel_source = os.path.relpath(source_path, source_dir).replace("\\", "/")
                    output_path = f"{report['output_dir']}/{rel_source}"
                    if rel_source == "index.html":
                        groups = ['<p><a href="../../index.html">All reports</a></p>']
                        labels = {"item_diff": "Item differences", "excel_diff": "Raw table differences", "file_diff": "Override file differences"}
                        for suffix, heading in [("retail-bk", "BK vs Retail"), ("bt-bk", "BK vs BT")]:
                            links = []
                            for other in REPORT_SOURCES:
                                if not other["output_dir"].endswith(suffix) or not os.path.isfile(os.path.join(reports_root, other["source_dir"], "index.html")):
                                    continue
                                label = labels[other["source_kind"]]
                                if other == report:
                                    links.append(f'<li><strong aria-current="page">{label} (current)</strong></li>')
                                else:
                                    target = os.path.relpath(f"{other['output_dir']}/index.html", report["output_dir"]).replace("\\", "/")
                                    links.append(f'<li><a href="{html.escape(target, quote=True)}">{label}</a></li>')
                            if links:
                                groups.append(f'<section><h2>{heading}</h2><ul>' + "".join(links) + '</ul></section>')
                        navigation = '<nav aria-label="Report summaries">' + groups[0] + '<div style="display:flex;flex-wrap:wrap;gap:16px 48px">' + "".join(groups[1:]) + '</div></nav>'
                        with open(source_path, encoding="utf-8") as source:
                            content = source.read()
                        content = re.sub(r'(<main\b[^>]*>)', lambda match: match.group(1) + navigation, content, count=1)
                        self.writer.write_text(output_path, content)
                    else:
                        self.writer.copy_asset(source_path, output_path)
                    copied_files += 1
            if copied_files == 0:
                continue
            href = WikiRoutes.route_from_output_path(f"{report['output_dir']}/index.html")
            entries.append({
                "title": report["title"],
                "href": href,
                "summary": report["description"],
                "source_dir": report["source_dir"],
                "source_kind": report["source_kind"],
                "comparison": "BK vs Retail" if report["output_dir"].endswith("retail-bk") else "BK vs BT",
                "file_count": str(copied_files),
            })
            self.manifest.append({"title": report["title"], "path": href, "category": "report", "sources": [report["source_dir"]]})
        return entries

    def _write_manifest(self) -> None:
        self.writer.write_text("manifest.json", json.dumps(self.manifest, indent=2))

    def _write_page(self, title: str, output_path: str, template_name: str, category: str, source_files: List[str], **context: Any) -> None:
        normalized = output_path.replace("\\", "/")
        normalized_sources = _normalize_source_files(source_files)
        self.site["pages"].append({
            "kind": os.path.splitext(template_name)[0],
            "title": title,
            "output_path": normalized,
            "template_name": template_name,
            "category": category,
            "source_files": normalized_sources,
            "payload": context,
        })
        self.writer.generated_paths.add(normalized)
        self.manifest.append({"title": title, "path": WikiRoutes.route_from_output_path(output_path), "category": category, "sources": normalized_sources})

class WikiGenerator:
    """Compatibility facade for generating the HTML wiki from the shared site DTO."""

    def __init__(
        self,
        item_db_dir: Optional[str] = None,
        skill_tree_dir: str = "",
        output_dir: str = "",
        old_item_db_dir: Optional[str] = None,
        old_label: str = "Retail",
        new_label: str = "BKDiablo",
        game_data_dir: Optional[str] = None,
        retail_data_dir: Optional[str] = None,
        layout_data_dir: Optional[str] = None,
        locale: str = "enUS",
        repo: Optional[D2Repository] = None,
        retail_repo: Optional[D2Repository] = None,
        asset_root_prefix: str = "",
        emit_shared_assets: bool = True,
        shared_revisions: Optional[dict] = None,
    ):
        self.item_db_dir = item_db_dir
        self.skill_tree_dir = skill_tree_dir
        self.output_dir = output_dir
        self.old_item_db_dir = old_item_db_dir
        self.old_label = old_label
        self.new_label = new_label
        self.game_data_dir = game_data_dir
        self.retail_data_dir = retail_data_dir
        self.layout_data_dir = layout_data_dir
        self.locale = locale
        self.repo = repo
        self.retail_repo = retail_repo
        self.asset_root_prefix = asset_root_prefix
        self.emit_shared_assets = emit_shared_assets
        self.shared_revisions = shared_revisions

    def _content_builder(self) -> WikiContentBuilder:
        return WikiContentBuilder(
            self.item_db_dir,
            self.skill_tree_dir,
            self.output_dir,
            old_item_db_dir=self.old_item_db_dir,
            old_label=self.old_label,
            new_label=self.new_label,
            game_data_dir=self.game_data_dir,
            retail_data_dir=self.retail_data_dir,
            layout_data_dir=self.layout_data_dir,
            locale=self.locale,
            repo=self.repo,
            retail_repo=self.retail_repo,
            asset_root_prefix=self.asset_root_prefix,
            emit_shared_assets=self.emit_shared_assets,
            shared_revisions=self.shared_revisions,
        )

    def build_canonical(self) -> Tuple[WikiSiteDTO, _CanonicalWikiAnalysis]:
        return self._content_builder().build_canonical()

    def build_locale_overlay(self, canonical: _CanonicalWikiAnalysis) -> WikiSiteDTO:
        return self._content_builder().build_locale_overlay(canonical)

    def build_site(self) -> WikiSiteDTO:
        return self._content_builder().build()

    def generate(self) -> WikiSiteDTO:
        site = self.build_site()
        WikiPublisher(self.output_dir).publish(site, HtmlWikiRenderer())
        return site

from __future__ import annotations

from dataclasses import dataclass
import html
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from d2lib.models import CubeRecipeGroupDTO
from d2lib.repository import D2Repository
from d2lib.services.item_data import ItemDataService
from d2lib.services.resolver import load_property_groups
from d2lib.wiki.affix_functions import AFFIX_FUNCTIONS_SLUG
from d2lib.wiki.builders import ItemIconExporter
from d2lib.wiki.history_cache import WikiHistoryCollector
from d2lib.wiki.history_comparison import (
    HistoryAnalysisBundle,
    analyze_history_comparisons,
    emit_history_revision_files,
    resolve_history_strings,
)
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.overlay_templates import (
    OverlayTemplateCatalog,
    record_recipes_templates,
    record_references_templates,
    resolve_overlay_templates,
)
from d2lib.wiki.publication import WikiSiteDTO, WikiSiteRecordingWriter, empty_wiki_site
from d2lib.wiki.renderers import HtmlWikiRenderer, WikiPublisher
from d2lib.wiki.routes import REPORT_SOURCES, WikiRoutes
from d2lib.wiki.search_index import SearchEntry, build_search_entries, index_rows, localized_names
from d2lib.wiki.slices import (
    _CatalogSlicesMixin,
    _SkillsAndRefsSlicesMixin,
    _WorldSlicesMixin,
)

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
    history_bundle: Optional[HistoryAnalysisBundle]
    canon_bk_resolver: Any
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
    classic_eff_label_specs: Tuple[Tuple[str, str, str, str], ...]
    recipes_report: Any
    canon_recipe_groups: List[CubeRecipeGroupDTO]
    canon_recipe_pages: Dict[str, Any]
    recipes_templates: OverlayTemplateCatalog
    references_report: Any
    available_excel_tables: List[str]
    canon_ref_pages: List[Dict[str, Any]]
    canon_ref_coverage: Dict[str, Any]
    canon_ref_cards: Dict[str, Dict[str, Any]]
    references_templates: OverlayTemplateCatalog
    report_entries: List[Dict[str, str]]
    rune_icons: Dict[str, str]
    search_entries: List[SearchEntry]


class WikiContentBuilder(_CatalogSlicesMixin, _WorldSlicesMixin, _SkillsAndRefsSlicesMixin):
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
        shared_history: Optional[dict] = None,
        multi_locale: bool = False,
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
        self._search_payloads: Dict[str, Any] = {}
        self._provided_repo = repo
        self._provided_retail_repo = retail_repo
        self._shared_revisions = shared_revisions
        self._shared_history = shared_history
        self.multi_locale = bool(multi_locale)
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
        # Page payloads the canonical build writes, kept for the site-wide search index.
        self._search_payloads: Dict[str, Any] = {}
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

        history_cfg_path = Path(REPO_ROOT, "data", "item-history.json")
        history_cache_key = (os.path.normpath(self.game_data_dir), str(history_cfg_path))
        if self._shared_history is not None and history_cache_key in self._shared_history:
            history_config, history_collector, self._history = self._shared_history[history_cache_key]
        else:
            history_config = load_history_config(history_cfg_path)
            history_collector = WikiHistoryCollector(
                self.game_data_dir,
                Path(REPO_ROOT, ".cache", "item-history"),
                history_config,
            )
            self._history = history_collector.collect()
            if self._shared_history is not None:
                self._shared_history[history_cache_key] = (history_config, history_collector, self._history)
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
        skills_report, classic_eff_labels, classic_eff_label_specs = self._analyze_skills_report()
        recipes_report, canon_recipe_groups, canon_recipe_pages = self._analyze_recipes_report()
        (
            references_report,
            available_excel_tables,
            canon_ref_pages,
            canon_ref_coverage,
            canon_ref_cards,
        ) = self._analyze_references_report()

        # Record locale-neutral overlay templates once during canonical build so
        # secondary locales run zero legacy service calls.
        from d2lib.domain.references import CORE_RAW_TABLE_COVERAGE

        recipes_templates = record_recipes_templates(
            self._repo,
            self._item_data.resolver,
            self._taxonomy,
            canon_recipe_pages,
            canon_recipe_groups,
        )
        references_templates = record_references_templates(
            self._repo,
            self._retail_repo,
            self._item_data.resolver,
            self._retail_item_data.resolver,
            available_excel_tables,
            canon_ref_pages,
            canon_ref_coverage,
            canon_ref_cards,
            self._translator,
            CORE_RAW_TABLE_COVERAGE,
        )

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

        history_bundle = analyze_history_comparisons(
            history_collector,
            self._history,
            self._repo,
            history_items_by_family,
            history_base_groups,
            history_misc_groups,
            new_label=self.new_label,
            shared=self._shared_revisions,
        )
        emit_history_revision_files(
            history_bundle,
            history_collector,
            self._history,
            history_items_by_family,
            history_base_groups,
            history_misc_groups,
            self.writer,
            multi_locale=self.multi_locale,
            locale=self.locale,
            emit_files=(self.emit_shared_assets if self.multi_locale else True),
        )
        hist_str_key = ("history_strings", self.locale, id(history_bundle))
        if self._shared_history is not None and hist_str_key in self._shared_history:
            history_strings = self._shared_history[hist_str_key]
        else:
            history_strings = resolve_history_strings(
                self._repo,
                history_bundle,
                self._translator,
                resolver=self._item_data.resolver,
                taxonomy=self._taxonomy,
                fallback_repos=(self._retail_repo,),
            )
            if self._shared_history is not None:
                self._shared_history[hist_str_key] = history_strings
        self.site.setdefault("domain_strings", {})["history"] = history_strings
        if self.emit_shared_assets:
            self.writer.write_text(
                f"assets/locales/history/{self.locale}.json",
                json.dumps(history_strings, ensure_ascii=False),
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
            # Same number the Recipes page's "All" tab shows.
            len(recipe_pages_data["all"].get("rows", ())),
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
        search_entries = build_search_entries(self._search_payloads)
        self._search_payloads = {}
        self._write_search_index(search_entries)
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
            history_bundle=history_bundle,
            canon_bk_resolver=self._item_data.resolver,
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
            classic_eff_label_specs=classic_eff_label_specs,
            recipes_report=recipes_report,
            canon_recipe_groups=canon_recipe_groups,
            canon_recipe_pages=canon_recipe_pages,
            recipes_templates=recipes_templates,
            references_report=references_report,
            available_excel_tables=available_excel_tables,
            canon_ref_pages=canon_ref_pages,
            canon_ref_coverage=canon_ref_coverage,
            canon_ref_cards=canon_ref_cards,
            references_templates=references_templates,
            report_entries=report_entries,
            rune_icons=rune_icons,
            search_entries=search_entries,
        )
        return self.site, canonical

    def build_locale_overlay(
        self,
        canonical: _CanonicalWikiAnalysis,
        *,
        shared_bk_overlay: Optional[Dict[str, Any]] = None,
    ) -> WikiSiteDTO:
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

        bases_strings, _, base_history_by_code = self._resolve_bases_slice(
            canonical.bases_report, include_history=False,
        )
        items_strings, _, item_history_by_id = self._resolve_items_slice(
            canonical.items_report, include_history=False,
        )
        misc_strings, _, gem_history_by_code = self._resolve_misc_slice(
            canonical.misc_report, include_history=False,
        )
        atom_cache = (
            shared_bk_overlay.setdefault("resolved_atoms", {})
            if shared_bk_overlay is not None
            else None
        )
        if self.locale == canonical.repo_primary.locale:
            recipes_strings = dict(canonical.recipes_report.canonical_strings)
            references_strings = dict(canonical.references_report.canonical_strings)
            classic_eff_labels = canonical.classic_eff_labels
            classic_eff_label_specs: Tuple[Tuple[str, str, str, str], ...] = ()
        else:
            recipes_strings = resolve_overlay_templates(
                canonical.recipes_templates,
                canonical.recipes_report.canonical_strings,
                bk_repo=self._repo,
                retail_repo=self._retail_repo,
                bk_resolver=self._item_data.resolver,
                retail_resolver=self._retail_item_data.resolver,
                bk_taxonomy=self._taxonomy,
                retail_taxonomy=self._retail_item_data.taxonomy,
                translator=self._translator,
                shared_atom_cache=atom_cache,
            )
            references_strings = resolve_overlay_templates(
                canonical.references_templates,
                canonical.references_report.canonical_strings,
                bk_repo=self._repo,
                retail_repo=self._retail_repo,
                bk_resolver=self._item_data.resolver,
                retail_resolver=self._retail_item_data.resolver,
                bk_taxonomy=self._taxonomy,
                retail_taxonomy=self._retail_item_data.taxonomy,
                translator=self._translator,
                shared_atom_cache=atom_cache,
            )
            classic_eff_labels = {}
            classic_eff_label_specs = canonical.classic_eff_label_specs
        recipe_groups = canonical.canon_recipe_groups
        recipe_pages_data = canonical.canon_recipe_pages
        reference_pages = canonical.canon_ref_pages
        reference_coverage = canonical.canon_ref_coverage
        reference_card_bundles = canonical.canon_ref_cards
        skills_strings = self._resolve_skills_strings(
            canonical.skills_report,
            classic_eff_labels,
            classic_effect_label_specs=classic_eff_label_specs,
        )

        if shared_bk_overlay is not None and "history_strings" in shared_bk_overlay:
            history_strings = shared_bk_overlay["history_strings"]
        else:
            history_strings = resolve_history_strings(
                self._repo,
                canonical.history_bundle,
                self._translator,
                resolver=self._item_data.resolver,
                taxonomy=self._taxonomy,
                fallback_repos=(self._retail_repo,),
            )
            if shared_bk_overlay is not None:
                shared_bk_overlay["history_strings"] = history_strings
        self.site.setdefault("domain_strings", {})["history"] = history_strings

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
            # Same number the Recipes page's "All" tab shows.
            len(recipe_pages_data["all"].get("rows", ())),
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
        self._write_search_index(canonical.search_entries, emit_data_files=False)
        return self.site

    # ── Data loaders ────────────────────────────────────────────────────────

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

    def _write_indexes(
        self,
        family_counts: Dict[str, int],
        class_entries: List[Dict[str, str]],
        report_entries: List[Dict[str, str]],
        area_count: int,
        base_family_count: int,
        recipe_count: int,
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

    def _write_search_index(self, entries: List[SearchEntry], *, emit_data_files: bool = True) -> None:
        """Header search: locale-neutral entry list plus this locale's display names."""
        names = localized_names(entries, self.site.get("domain_strings") or {})
        self.site.setdefault("domain_strings", {})["search"] = names
        if emit_data_files:
            self.writer.write_text("data/search-index.json", json.dumps(index_rows(entries), ensure_ascii=False))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/search/{self.locale}.json", json.dumps(names, ensure_ascii=False),
                )

    def _inline_strings_json(self, strings: Dict[str, str], emit_data_files: bool) -> str:
        """Strings pack to embed in a page, or ``"{}"`` when the browser should fetch it.

        A build that writes ``assets/locales/<section>/<locale>.json`` lets pages load that
        file (cached once for every page in the section) instead of repeating the pack in
        each page's HTML. Builds that share another site's assets (emit_shared_assets off)
        still embed their own pack.
        """
        if not emit_data_files or self.emit_shared_assets:
            return "{}"
        return json.dumps(strings, ensure_ascii=False).replace("</", "<\\/")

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
        shared_history: Optional[dict] = None,
        multi_locale: bool = False,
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
        self.shared_history = shared_history
        self.multi_locale = multi_locale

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
            shared_history=self.shared_history,
            multi_locale=self.multi_locale,
        )

    def build_canonical(self) -> Tuple[WikiSiteDTO, _CanonicalWikiAnalysis]:
        return self._content_builder().build_canonical()

    def build_locale_overlay(
        self,
        canonical: _CanonicalWikiAnalysis,
        *,
        shared_bk_overlay: Optional[Dict[str, Any]] = None,
    ) -> WikiSiteDTO:
        return self._content_builder().build_locale_overlay(
            canonical,
            shared_bk_overlay=shared_bk_overlay,
        )

    def build_site(self) -> WikiSiteDTO:
        return self._content_builder().build()

    def generate(self) -> WikiSiteDTO:
        site = self.build_site()
        WikiPublisher(self.output_dir).publish(site, HtmlWikiRenderer())
        return site

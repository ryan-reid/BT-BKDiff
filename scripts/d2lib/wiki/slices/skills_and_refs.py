"""Skills, Classes, Recipes, and References domain slice builders and writers."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from d2lib.models import CubeRecipeGroupDTO
from d2lib.repository import D2RepositoryProtocol
from d2lib.services import CubeAnalyzerService, ReferenceAnalyzerService
from d2lib.services.item_data import ItemDataService, _CanonicalRepoView
from d2lib.services.recipes import RecipePresentationBuilder
from d2lib.services.resolver import load_property_groups
from d2lib.services.skills import SkillAnalyzerService
from d2lib.utils import slugify
from d2lib.wiki.affix_functions import (
    AFFIX_FUNCTIONS_SLUG,
    FUNCTION_VIEWS,
    affix_card_contexts,
    affix_function_groups,
    insert_function_view_pages,
)
from d2lib.wiki.routes import WikiRoutes


class _SkillsAndRefsSlicesMixin:
    """WikiContentBuilder slice methods for skills, classes, recipes, and references."""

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
        canon_service = CubeAnalyzerService(canon_repo, resolver=canon_item_data.resolver)
        canon_groups = canon_service.analyze_all_recipes()
        canon_raw = canon_service.analyze_raw_recipes()
        canon_pages = RecipePresentationBuilder(canon_service, canon_raw, canon_groups).build()
        report = normalize_recipes_report(canon_pages, canon_groups, tables=recipes_tables)
        return report, canon_groups, canon_pages


    def _resolve_recipes_overlay(
        self,
        report: Any,
        canon_groups: List[CubeRecipeGroupDTO],
        canon_pages: Dict[str, Any],
        *,
        shared_bk_overlay: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, str], List[CubeRecipeGroupDTO], Dict[str, Any]]:
        from d2lib.data.recipes import resolve_recipes_strings
        from d2lib.domain.recipes import align_recipe_strings

        if self.locale == "enUS" or not getattr(self._repo, "canonical_strings", None):
            loc_groups = canon_groups
            loc_pages = canon_pages
            aligned = dict(report.canonical_strings)
        else:
            cached_strings = (
                shared_bk_overlay.get("recipes_strings")
                if shared_bk_overlay is not None
                else None
            )
            if cached_strings is not None and all(k in cached_strings for k in report.string_keys):
                return (
                    {k: cached_strings[k] for k in report.string_keys},
                    canon_groups,
                    canon_pages,
                )
            loc_service = CubeAnalyzerService(self._repo, resolver=self._item_data.resolver)
            loc_groups = loc_service.analyze_all_recipes()
            if shared_bk_overlay is not None and "recipes_bk_raw" in shared_bk_overlay:
                loc_raw = shared_bk_overlay["recipes_bk_raw"]
            else:
                loc_raw = loc_service.analyze_raw_recipes()
                if shared_bk_overlay is not None:
                    shared_bk_overlay["recipes_bk_raw"] = loc_raw
            loc_pages = RecipePresentationBuilder(loc_service, loc_raw, loc_groups).build()
            aligned = align_recipe_strings(canon_pages, loc_pages, canon_groups, loc_groups)
            if cached_strings is not None:
                merged_aligned = dict(cached_strings)
                merged_aligned.update(aligned)
                aligned = merged_aligned

        recipes_strings = resolve_recipes_strings(
            self._repo,
            report.string_keys,
            aligned_strings=aligned,
            fallbacks=report.canonical_strings,
        )
        if shared_bk_overlay is not None and self.locale != "enUS":
            merged_cache = dict(shared_bk_overlay.get("recipes_strings") or {})
            merged_cache.update(recipes_strings)
            shared_bk_overlay["recipes_strings"] = merged_cache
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
        skip_comparison_section_rows: bool = False,
        precomputed_pages: Optional[Dict[str, Dict[str, Any]]] = None,
        precomputed_affix_groups: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        canon_resolver: Any = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, Dict[str, Any]]]:
        pages = service.build_pages(
            table_names,
            baseline=baseline,
            skip_comparison_section_rows=skip_comparison_section_rows,
            precomputed_pages=precomputed_pages,
        )
        coverage = service.build_coverage(pages, table_names, core_coverage_spec)
        insert_function_view_pages(pages, {
            view_slug: (
                precomputed_affix_groups[view_slug]
                if precomputed_affix_groups is not None and view_slug in precomputed_affix_groups
                else affix_function_groups(service, canon_resolver=canon_resolver, view_slug=view_slug)
            )
            for view_slug in FUNCTION_VIEWS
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
        *,
        shared_bk_overlay: Optional[Dict[str, Any]] = None,
        canon_resolver: Any = None,
        fast_overlay: bool = False,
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
            refs_bk_cache = shared_bk_overlay.get("refs_bk") if shared_bk_overlay is not None else None
            if refs_bk_cache is not None:
                loc_service = refs_bk_cache["service"]
                precomputed_pages = refs_bk_cache["non_comp_pages"]
                precomputed_affix_groups = refs_bk_cache["affix_groups"]
            else:
                loc_service = ReferenceAnalyzerService(self._repo, self._item_data.resolver)
                precomputed_pages = None
                precomputed_affix_groups = None
            loc_baseline = ReferenceAnalyzerService(self._retail_repo, self._retail_item_data.resolver)
            loc_pages, loc_coverage, loc_cards = self._collect_reference_views(
                loc_service,
                loc_baseline,
                table_names,
                CORE_RAW_TABLE_COVERAGE,
                card_t=self._translator.t,
                localize_section_titles=True,
                skip_comparison_section_rows=fast_overlay,
                precomputed_pages=precomputed_pages,
                precomputed_affix_groups=precomputed_affix_groups,
                canon_resolver=canon_resolver,
            )
            if shared_bk_overlay is not None and refs_bk_cache is None:
                non_comp_pages = {
                    p["slug"]: p
                    for p in loc_pages
                    if p["slug"] not in canon_cards and p["slug"] not in FUNCTION_VIEWS
                }
                shared_bk_overlay["refs_bk"] = {
                    "service": loc_service,
                    "non_comp_pages": non_comp_pages,
                    "affix_groups": {p["slug"]: p["sections"] for p in loc_pages if p["slug"] in FUNCTION_VIEWS},
                }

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


    def _write_recipe_pages(
        self,
        report: Any,
        recipes_strings: Dict[str, str],
        groups: List[CubeRecipeGroupDTO],
        recipe_pages: Dict[str, Any],
        *,
        emit_data_files: bool = True,
    ) -> None:
        from d2lib.domain.recipes import clean_recipe_strings

        recipes_strings = clean_recipe_strings(recipes_strings)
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

        recipes_strings_json = self._inline_strings_json(recipes_strings, emit_data_files)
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

        references_strings_json = self._inline_strings_json(references_strings, emit_data_files)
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
            if page["slug"] not in FUNCTION_VIEWS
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
            if page["slug"] in FUNCTION_VIEWS:
                # The function view is the default entry (references/<base>/); the card view
                # moves to references/<base>/cards/. affixes-by-function/ stays for old links.
                base_slug = FUNCTION_VIEWS[page["slug"]][0]
                base_title = next((p["title"] for p in pages if p["slug"] == base_slug), page["title"])
                output_slugs = (base_slug, page["slug"]) if page["slug"] == AFFIX_FUNCTIONS_SLUG else (base_slug,)
                for slug in output_slugs:
                    function_page = dict(page, title=base_title, slug=base_slug) if slug == base_slug else page
                    self._write_page(
                        title=f"{function_page['title']} | {self.new_label} Wiki",
                        output_path=WikiRoutes.reference_output_path(slug),
                        template_name="affix_functions.html",
                        category="index",
                        source_files=source_files,
                        page=function_page,
                        reference_slug=page["slug"],
                        reference_row_count=page.get("row_count", 0),
                        affix_view="function",
                        affix_default_entry=slug == base_slug,
                        **common_ctx,
                    )
                continue

            is_affix_page = page["slug"] in ("affixes", "automagic")
            display_page = dict(page, title="Affix Cards") if page["slug"] == "affixes" else page
            output_slug = f"{page['slug']}/cards" if is_affix_page else page["slug"]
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


    def _analyze_skills_report(self):
        from d2lib.data.skills import load_skills_tables
        from d2lib.domain.skills import compare_skills

        current_tables = load_skills_tables(self._repo)
        baseline_tables = load_skills_tables(getattr(self, "_retail_repo", None))
        analyzer = SkillAnalyzerService(self._repo, self_only=True) if getattr(self, "_repo", None) else None
        if analyzer is not None:
            classic_by_skill, classic_eff_labels, classic_eff_label_specs = (
                analyzer.extract_classic_effects_labels_and_specs()
            )
        else:
            classic_by_skill, classic_eff_labels, classic_eff_label_specs = {}, {}, ()

        report = compare_skills(
            current_tables,
            baseline_tables,
            classic_by_skill=classic_by_skill,
            calc_analyzer=analyzer,
        )
        return report, classic_eff_labels, classic_eff_label_specs


    def _resolve_skills_strings(
        self,
        report,
        classic_eff_labels: Dict[str, str],
        *,
        classic_effect_label_specs: Tuple[Tuple[str, str, str, str], ...] = (),
    ) -> Dict[str, str]:
        from d2lib.data.skills import resolve_skills_strings

        return resolve_skills_strings(
            self._repo,
            report.string_keys,
            tooltip_keys=report.tooltip_keys,
            class_records=report.class_records,
            element_codes=report.element_codes,
            synergy_effect_specs=report.synergy_effect_specs,
            classic_effect_labels=classic_eff_labels,
            classic_effect_label_specs=classic_effect_label_specs,
            string_fallbacks=dict(report.string_fallbacks),
            fallback_repos=(getattr(self, "_retail_repo", None),),
        )


    def _build_skills_slice(self):
        report, classic_eff_labels, classic_eff_label_specs = self._analyze_skills_report()
        skills_strings = self._resolve_skills_strings(
            report,
            classic_eff_labels,
            classic_effect_label_specs=classic_eff_label_specs if not classic_eff_labels else (),
        )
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
        skills_strings_json = self._inline_strings_json(skills_strings, emit_data_files)
        payload = report.to_dict() if emit_data_files else {}

        if emit_data_files:
            self.writer.write_text("data/skills.json", json.dumps(payload, indent=2))
            self._search_payloads["skills"] = payload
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
        if class_nav:
            self.site["skills_href"] = class_nav[0]["compact_href"]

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

from __future__ import annotations
import json
import html
import os
import re
from typing import Any, Dict, List, Optional, Tuple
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
from d2lib.services.items import ItemAnalyzerService
from d2lib.services.item_data import ItemDataService
from d2lib.services.resolver import load_property_groups, resolve_property_sequence
from d2lib.services.skill_comparison import SkillComparisonService
from d2lib.services.skills import SkillAnalyzerService
from d2lib.services.recipes import RecipePresentationBuilder
from d2lib.models import (
    CubeRecipeGroupDTO,
    MiscGroupDTO,
    SetFamilyDTO,
    MiscItemDTO,
)
from d2lib.utils import slugify
from d2lib.wiki.routes import ITEM_FAMILIES, REPORT_SOURCES, WikiRoutes
from d2lib.wiki.renderers import HtmlWikiRenderer, WikiPublisher, highlight_comparison
from d2lib.wiki.publication import WikiSiteDTO, WikiSiteRecordingWriter, empty_wiki_site
from d2lib.wiki.history import item_history
from d2lib.wiki.history_cache import WikiHistoryCollector
from d2lib.wiki.history_comparison import write_history_comparisons
from d2lib.wiki.i18n import WikiTranslator
from pathlib import Path
from d2lib.wiki.builders import (
    ItemIconExporter,
    derive_item_drop_level_breakpoints,
)
from d2lib.wiki.affix_functions import AFFIX_FUNCTIONS_SLUG, affix_function_groups
from d2lib.wiki.comparison import (
    _rune_property_signature_occurrence_map,
    affix_card_contexts,
    skill_card_context,
    skill_classic_context,
    item_diff_status,
    property_occurrence_map,
    rune_property_comparison_rows,
    rune_property_occurrence_map,
    item_comparison_context,
    set_bonus_comparison,
)
from d2lib.wiki.item_helpers import (
    assign_disambiguated_identities,
    index_items_by_identity,
    item_filter_type,
    should_include_item,
    item_sort_key,
    item_identity,
    item_title,
    item_summary,
    item_search_text,
    set_item_anchor,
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

    def build(self) -> WikiSiteDTO:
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
        bk_prop_groups = load_property_groups(self._repo)
        retail_prop_groups = load_property_groups(self._retail_repo) or bk_prop_groups
        self._item_data = ItemDataService(self._repo, bk_prop_groups)
        self._retail_item_data = ItemDataService(self._retail_repo, retail_prop_groups)
        self._taxonomy = self._item_data.taxonomy
        self._translator = WikiTranslator(self.locale, repo=self._repo)
        self.site["ui_strings"] = dict(self._translator.strings)

        history_config = json.loads(Path(REPO_ROOT, "data", "item-history.json").read_text(encoding="utf-8"))
        history_collector = WikiHistoryCollector(self.game_data_dir, Path(REPO_ROOT, ".cache", "item-history"), history_config)
        self._history = history_collector.collect()
        self._history_aliases = history_config.get("aliases", {})
        self.writer.write_text("data/item-history.json", json.dumps(self._history, ensure_ascii=True))
        use_item_db = self._has_item_db_json(self.item_db_dir)
        items = self._load_items(self.item_db_dir) if use_item_db else self._analyze_items_from_repo(self._repo)
        for family, entries in items.items():
            for entry in entries:
                entry["history"] = item_history(self._history, family, entry.get("raw_row", {}), self._history_aliases)
        if self._has_item_db_json(self.old_item_db_dir):
            old_items = self._load_items(self.old_item_db_dir)
        elif not use_item_db and not self.old_item_db_dir:
            old_items = self._analyze_items_from_repo(self._retail_repo)
        else:
            old_items = {family: [] for family in ITEM_FAMILIES}
        for family in ITEM_FAMILIES:
            assign_disambiguated_identities(items.get(family, []), old_items.get(family, []), family)
        old_item_index = self._index_items(old_items)
        class_pages = self._load_class_pages()
        bases_report, bases_strings, history_base_groups, base_history_by_code, base_comparison_rows_by_code = self._build_bases_slice()
        misc_report, misc_strings, history_misc_groups, gem_history_by_code = self._build_misc_slice()
        write_history_comparisons(history_collector, self._history, self._repo, items, history_base_groups,
                                  history_misc_groups, self.writer, self.old_label, new_label=self.new_label,
                                  shared=self._shared_revisions)

        # Single CubeAnalyzerService for both group summary and raw recipes.
        recipe_service = CubeAnalyzerService(self._repo, self._retail_repo, resolver=self._item_data.resolver)
        recipe_groups = recipe_service.analyze_all_recipes()
        raw_recipes = recipe_service.analyze_raw_recipes(include_removed=False)
        recipe_pages_data = RecipePresentationBuilder(recipe_service, raw_recipes, recipe_groups).build()

        reference_pages, reference_coverage = self._load_reference_pages()

        self._write_assets()
        item_entries = self._write_item_pages(items, old_item_index, base_comparison_rows_by_code)
        class_entries = self._write_class_pages(class_pages)
        self._write_runeword_index_page(items["runeword"], item_entries["runeword"], old_item_index)
        self._write_set_index_page(items["set"], old_item_index["set"], base_comparison_rows_by_code)
        base_family_count = self._write_bases_pages(bases_report, bases_strings, base_history_by_code)
        self._write_recipe_pages(recipe_groups, recipe_pages_data)
        monster_count = self._write_bestiary_pages()
        area_count = self._write_areas_pages()
        misc_count, gem_rune_count = self._write_misc_and_gems_pages(misc_report, misc_strings, gem_history_by_code)
        self._write_mechanics_pages()
        self._write_mercenary_pages()
        drop_weight_count = self._write_drops_pages()
        self._write_reference_pages(reference_pages, reference_coverage)
        report_entries = self._publish_reports()
        self._write_indexes(item_entries, class_entries, report_entries, area_count, base_family_count, recipe_groups, monster_count, misc_count, gem_rune_count, drop_weight_count, reference_pages)
        self._write_patch_notes_draft(item_entries, class_entries)
        self._write_item_index_data(item_entries, items)
        self._write_manifest()
        return self.site

    # ── Data loaders ────────────────────────────────────────────────────────

    def _build_bases_slice(self):
        from d2lib.data.bases import load_bases_tables, resolve_bases_strings
        from d2lib.domain.bases import compare_bases

        current_tables = load_bases_tables(self._repo)
        baseline_tables = load_bases_tables(self._retail_repo)
        report = compare_bases(current_tables, baseline_tables)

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

        history_artifact = getattr(self, "_history", {"items": {}})
        history_aliases = getattr(self, "_history_aliases", {})
        base_history_by_code: Dict[str, Dict[str, Any]] = {}
        history_base_groups: List[Dict[str, Any]] = []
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

        base_comparison_rows_by_code = {
            code: self._format_item_base_comparison_rows(comp.stat_rows)
            for code, comp in report.all_member_comparisons.items()
        }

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

    def _build_misc_slice(self):
        from d2lib.data.misc import load_misc_tables, resolve_misc_strings
        from d2lib.domain.misc import compare_misc

        current_tables = load_misc_tables(self._repo)
        baseline_tables = load_misc_tables(self._retail_repo)
        report = compare_misc(current_tables, baseline_tables)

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

        history_artifact = getattr(self, "_history", {"items": {}})
        history_aliases = getattr(self, "_history_aliases", {})
        gem_history_by_code: Dict[str, Dict[str, Any]] = {}
        history_misc_groups: List[Dict[str, Any]] = []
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

        return report, misc_strings, history_misc_groups, gem_history_by_code

    def _write_mercenary_pages(self) -> None:
        from d2lib.data.mercenaries import load_hireling_records, resolve_mercenary_strings
        from d2lib.domain.mercenaries import compare_mercenaries

        current_records = load_hireling_records(self._repo)
        baseline_records = load_hireling_records(self._retail_repo)
        report = compare_mercenaries(current_records, baseline_records)
        payload = report.to_dict()

        merc_strings = resolve_mercenary_strings(
            self._repo,
            report.string_keys,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["mercenaries"] = merc_strings
        merc_strings_json = json.dumps(merc_strings, ensure_ascii=False).replace("</", "<\\/")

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

    def _load_reference_pages(self) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        table_names = self._available_excel_tables()
        if not hasattr(self, "_item_data"):
            bk_groups = load_property_groups(self._repo)
            self._item_data = ItemDataService(self._repo, bk_groups)
            self._retail_item_data = ItemDataService(
                self._retail_repo,
                load_property_groups(self._retail_repo) or bk_groups,
            )
        service = ReferenceAnalyzerService(self._repo, self._item_data.resolver)
        baseline = ReferenceAnalyzerService(self._retail_repo, self._retail_item_data.resolver)
        pages = service.build_pages(table_names, baseline=baseline)
        coverage = service.build_coverage(pages, table_names, self._core_raw_table_coverage())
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
        return pages, coverage

    @staticmethod
    def _core_raw_table_coverage() -> Dict[str, str]:
        return {
            "armor": "Items, Bases, and References",
            "automagic": "Bases and References",
            "charstats": "Mechanics",
            "cubemain": "Cube Recipes",
            "difficultylevels": "Mechanics",
            "experience": "Mechanics",
            "gamble": "Mechanics and References",
            "gems": "Gems & Runes",
            "hireling": "References",
            "inventory": "References",
            "itemstatcost": "Properties and Mechanics",
            "itemtypes": "Items, Bases, and Recipes",
            "levels": "Areas and Bestiary",
            "lvlmaze": "Areas and References",
            "lvlprest": "Areas and References",
            "lvlwarp": "Areas and References",
            "magicprefix": "Recipes and References",
            "magicsuffix": "Recipes and References",
            "misc": "Materials, Gems & Runes, and Recipes",
            "missiles": "Skills, Mechanics, and References",
            "monai": "References",
            "monpreset": "Areas and References",
            "monprop": "References",
            "monseq": "References",
            "monstats": "Areas, Bestiary, and Drop Sources",
            "monstats2": "Bestiary and References",
            "monumod": "References",
            "npc": "References",
            "objects": "Areas and References",
            "overlay": "References",
            "properties": "Properties, Recipes, and Mechanics",
            "qualityitems": "Bases",
            "runes": "Runewords, Gems & Runes, and Items",
            "setitems": "Items, Sets, and Drops",
            "sets": "Sets",
            "shrines": "References",
            "skilldesc": "Skills and References",
            "skills": "Skills, Mechanics, and References",
            "states": "References",
            "superuniques": "Drop Sources and References",
            "treasureclassex": "Drop Sources",
            "uniqueitems": "Items and Drops",
            "uniqueprefix": "Raw Coverage",
            "weapons": "Items, Bases, and References",
        }

    def _available_excel_tables(self) -> List[str]:
        excel_dir = os.path.join(self.game_data_dir, "data", "global", "excel")
        if not os.path.isdir(excel_dir):
            return []
        return sorted(
            os.path.splitext(filename)[0]
            for filename in os.listdir(excel_dir)
            if filename.lower().endswith(".txt")
        )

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

    def _analyze_items_from_repo(self, repo: Optional[D2RepositoryProtocol]) -> Dict[str, List[Dict[str, Any]]]:
        items: Dict[str, List[Dict[str, Any]]] = {family: [] for family in ITEM_FAMILIES}
        if repo is None:
            return items

        if repo is self._repo:
            resolver = self._item_data.resolver
        elif repo is self._retail_repo:
            resolver = self._retail_item_data.resolver
        else:
            resolver = PropertyResolverService(repo)
        analyzer = ItemAnalyzerService(repo, resolver)

        for row in repo.get_excel_table("uniqueitems"):
            if row.get("disabled") == "1":
                continue
            record = dict(analyzer.analyze_unique(row))
            if should_include_item(record, "unique"):
                items["unique"].append(record)

        for row in repo.get_excel_table("runes"):
            if row.get("complete") != "1":
                continue
            record = dict(analyzer.analyze_runeword(row))
            if should_include_item(record, "runeword"):
                items["runeword"].append(record)

        for row in repo.get_excel_table("setitems"):
            record = dict(analyzer.analyze_set_item(row))
            if should_include_item(record, "set"):
                items["set"].append(record)

        return items

    def _load_items(self, item_db_dir: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
        items: Dict[str, List[Dict[str, Any]]] = {family: [] for family in ITEM_FAMILIES}
        source_dir = item_db_dir or self.item_db_dir
        if not source_dir or not os.path.isdir(source_dir):
            return items

        for root, _, files in os.walk(source_dir):
            for filename in files:
                if not filename.endswith(".json"):
                    continue
                full_path = os.path.join(root, filename)
                rel_path = os.path.relpath(full_path, source_dir).replace("\\", "/")
                with open(full_path, "r", encoding="utf-8") as f:
                    payload = json.load(f)

                if rel_path.startswith("uniques/"):
                    family = "unique"
                elif rel_path.startswith("sets/"):
                    family = "set"
                elif rel_path.startswith("runewords/"):
                    family = "runeword"
                else:
                    continue

                for entry in payload:
                    record = dict(entry)
                    record["_source_rel_path"] = rel_path
                    if should_include_item(record, family):
                        items[family].append(record)

        return items

    def _index_items(self, items: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Dict[str, Dict[str, Any]]]:
        return {
            family: index_items_by_identity(items.get(family, []), family)
            for family in ITEM_FAMILIES
        }

    def _load_class_pages(self) -> List[Dict[str, Any]]:
        translator = getattr(self, "_translator", None)
        t = translator.t if translator is not None else None
        return SkillComparisonService(self._repo, self._retail_repo, t=t).class_pages()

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
    ) -> int:
        if report is None or bases_strings is None or base_history_by_code is None:
            report, bases_strings, _, base_history_by_code, _ = self._build_bases_slice()

        if not hasattr(self, "_taxonomy"):
            from d2lib.services.item_types import ItemTypeTaxonomy
            self._taxonomy = ItemTypeTaxonomy(self._repo)

        self.site.setdefault("domain_strings", {})["bases"] = bases_strings
        bases_strings_json = json.dumps(bases_strings, ensure_ascii=False).replace("</", "<\\/")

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

    def _write_recipe_pages(self, groups: List[CubeRecipeGroupDTO], recipe_pages: Dict[str, Any]) -> None:
        self.writer.write_text("data/recipes-overview.json", json.dumps(recipe_pages["overview"], indent=2))
        self.writer.write_text("data/recipes-crafting.json", json.dumps(recipe_pages["crafting"], indent=2))
        self.writer.write_text("data/recipes-all.json", json.dumps(recipe_pages["all"], indent=2))
        self.writer.write_text("data/recipes-raw.json", json.dumps(recipe_pages["raw"], indent=2))

        cubemain_src = [os.path.join(self.game_data_dir, "data", "global", "excel", "cubemain.txt")]
        self._write_page(title=f"Cube Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_index_output_path(), template_name="recipes_index.html", category="index", source_files=cubemain_src, groups=groups, overview=recipe_pages["overview"])
        self._write_page(title=f"Crafting Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_crafting_output_path(), template_name="recipes_crafting.html", category="index", source_files=cubemain_src, page=recipe_pages["crafting"])
        self._write_page(title=f"Corruption Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_corruptions_output_path(), template_name="recipes_corruptions.html", category="index", source_files=cubemain_src, page=recipe_pages["corruptions"])
        self._write_page(title=f"Pierce Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_pierce_output_path(), template_name="recipes_pierce.html", category="index", source_files=cubemain_src, page=recipe_pages["pierce"])
        self._write_page(title=f"Reforge and Upgrade Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_reforge_upgrade_output_path(), template_name="recipes_reforge_upgrade.html", category="index", source_files=cubemain_src, page=recipe_pages["reforge_upgrade"])
        self._write_page(title=f"Rune and Material Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_materials_output_path(), template_name="recipes_materials.html", category="index", source_files=cubemain_src, page=recipe_pages["materials"])
        self._write_page(title=f"All Cube Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_all_output_path(), template_name="recipes_all.html", category="index", source_files=cubemain_src, page=recipe_pages["all"])
        self._write_page(title=f"Raw Cube Recipes | {self.new_label} Wiki", output_path=WikiRoutes.recipes_raw_output_path(), template_name="recipes_raw.html", category="index", source_files=cubemain_src, page=recipe_pages["raw"])

    def _write_bestiary_pages(self) -> int:
        from d2lib.data.monsters import load_monsters_tables, resolve_monster_strings
        from d2lib.domain.monsters import compare_monsters

        current_tables = load_monsters_tables(self._repo)
        baseline_tables = load_monsters_tables(self._retail_repo)
        report = compare_monsters(current_tables, baseline_tables)
        payload = report.to_dict()

        bestiary_strings = resolve_monster_strings(
            self._repo,
            report.string_keys,
            report.immunity_codes,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["bestiary"] = bestiary_strings
        bestiary_strings_json = json.dumps(bestiary_strings, ensure_ascii=False).replace("</", "<\\/")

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
            bestiary_strings=bestiary_strings,
        )
        return report.summary["total"]

    def _write_areas_pages(self) -> int:
        from d2lib.data.areas import AreasTablesRecord, load_areas_tables, resolve_area_strings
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

        report = analyze_areas(tables)
        payload = report.to_dict()

        area_strings = resolve_area_strings(
            self._repo,
            report.string_keys,
            report.act_ids,
            report.immunity_codes,
            area_name_chains=report.area_name_chains(),
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["areas"] = area_strings
        areas_strings_json = json.dumps(area_strings, ensure_ascii=False).replace("</", "<\\/")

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
    ) -> Tuple[int, int]:
        if report is None or misc_strings is None or gem_history_by_code is None:
            report, misc_strings, _, gem_history_by_code = self._build_misc_slice()

        self.site.setdefault("domain_strings", {})["misc"] = misc_strings
        misc_strings_json = json.dumps(misc_strings, ensure_ascii=False).replace("</", "<\\/")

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

        self._write_page(
            title=f"Materials | {self.new_label} Wiki",
            output_path=WikiRoutes.misc_index_output_path(),
            template_name="misc_index.html",
            category="index",
            source_files=[os.path.join(self.game_data_dir, "data", "global", "excel", "misc.txt")],
            misc_groups_data=materials_payload,
            misc_strings=misc_strings,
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
            misc_strings=misc_strings,
            misc_strings_json=misc_strings_json,
        )
        return report.summary["material_items"], report.summary["gem_rune_items"]

    def _write_mechanics_pages(self) -> None:
        from d2lib.data.mechanics import load_mechanics_tables, resolve_mechanics_strings
        from d2lib.domain.mechanics import compare_mechanics

        current_tables = load_mechanics_tables(self._repo)
        baseline_tables = load_mechanics_tables(self._retail_repo)
        report = compare_mechanics(current_tables, baseline_tables)
        payload = report.to_dict()

        mech_strings = resolve_mechanics_strings(
            self._repo,
            report.string_keys,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["mechanics"] = mech_strings
        mechanics_strings_json = json.dumps(mech_strings, ensure_ascii=False).replace("</", "<\\/")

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

    def _write_drops_pages(self) -> int:
        from d2lib.data.drops import load_drops_tables, resolve_drops_strings
        from d2lib.domain.drops import analyze_drop_sources, analyze_drop_weights

        tables = load_drops_tables(self._repo)
        weights_report = analyze_drop_weights(tables)
        sources_report = analyze_drop_sources(tables)
        weights_payload = weights_report.to_dict()
        sources_payload = sources_report.to_dict()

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
        drops_strings_json = json.dumps(drops_strings, ensure_ascii=False).replace("</", "<\\/")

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
            drops_strings=drops_strings,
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
            summary=sources_payload["summary"],
            drops_sources_data=sources_payload,
            drops_strings=drops_strings,
            drops_strings_json=drops_strings_json,
        )
        return weights_report.summary.total_pools

    def _write_reference_pages(self, pages: List[Dict[str, Any]], coverage: Dict[str, Any]) -> None:
        self.writer.write_text("data/references-raw-coverage.json", json.dumps(coverage, indent=2))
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
        )

        for page in pages:
            self.writer.write_text(f"data/references-{page['slug']}.json", json.dumps(page, indent=2))
            source_files = [
                os.path.join(self.game_data_dir, "data", "global", "excel", f"{table}.txt")
                for table in page["source_tables"]
            ]
            if page["slug"] == AFFIX_FUNCTIONS_SLUG:
                item_types = {
                    code: label
                    for group in page["sections"]
                    for row in group["rows"]
                    for code, label in row["item_types"].items()
                }
                for slug in ("affixes", AFFIX_FUNCTIONS_SLUG):
                    function_page = dict(page, title="Affixes", slug="affixes") if slug == "affixes" else page
                    self._write_page(
                        title=f"{function_page['title']} | {self.new_label} Wiki",
                        output_path=WikiRoutes.reference_output_path(slug),
                        template_name="affix_functions.html",
                        category="index",
                        source_files=source_files,
                        page=function_page,
                        affix_item_types=sorted(
                            item_types.items(),
                            key=lambda item: ((self._taxonomy.canonical_label(item[0]) or item[0]).casefold(), item[0]),
                        ),
                        affix_view="function",
                        affix_default_entry=slug == "affixes",
                    )
                continue
            comparison_sections = [section for section in page["sections"] if "comparison_rows" in section]
            affix_cards = {
                section["table"]: [
                    card
                    for row in section["comparison_rows"]
                    for card in affix_card_contexts(row, t=self._translator.t)
                ]
                for section in comparison_sections
            }
            affix_item_types = {
                code: label
                for section in comparison_sections
                for row in section["comparison_rows"]
                for roll in row["old"] + row["new"]
                for code, label in roll["item_types"].items()
            }
            is_affix_page = page["slug"] == "affixes"
            display_page = dict(page, title="Affix Cards") if is_affix_page else page
            output_slug = "affixes/cards" if is_affix_page else page["slug"]
            self._write_page(
                title=f"{display_page['title']} | {self.new_label} Wiki",
                output_path=WikiRoutes.reference_output_path(output_slug),
                template_name="reference_table.html",
                category="index",
                source_files=source_files,
                page=display_page,
                affix_cards=affix_cards,
                affix_item_types=sorted(
                    affix_item_types.items(),
                    key=lambda item: ((self._taxonomy.canonical_label(item[0]) or item[0]).casefold(), item[0]),
                ),
                item_section_titles={section["table"]: self._translator.t_or(f"references.table.{section['table']}", section["title"]) for section in comparison_sections},
                affix_view="cards" if is_affix_page else None,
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
        self.writer.write_text("data/references-raw-coverage-page.json", json.dumps(coverage_page, indent=2))
        self._write_page(
            title=f"Raw Coverage | {self.new_label} Wiki",
            output_path=WikiRoutes.reference_output_path("raw-coverage"),
            template_name="reference_table.html",
            category="index",
            source_files=[],
            page=coverage_page,
        )

    def _write_item_pages(
        self,
        items: Dict[str, List[Dict[str, Any]]],
        old_item_index: Dict[str, Dict[str, Dict[str, Any]]],
        base_comparison_rows_by_code: Dict[str, List[Dict[str, str]]],
    ) -> Dict[str, List[Dict[str, str]]]:
        page_entries: Dict[str, List[Dict[str, str]]] = {family: [] for family in ITEM_FAMILIES}
        icon_exporter = self._get_icon_exporter()
        drop_base_lookup = self._drop_base_lookup(self._repo)
        bk_sets = self._sets_lookup(self._repo)
        retail_sets = self._sets_lookup(self._retail_repo)

        for family, entries in items.items():
            for entry in sorted(entries, key=item_sort_key):
                title = item_title(entry, family)
                identity = item_identity(entry, family)
                old_entry = old_item_index.get(family, {}).get(identity)
                status = item_diff_status(entry, old_entry)
                if family == "set":
                    set_id = str(entry.get("raw_row", {}).get("set") or "").strip()
                    if set_id and not entry.get("set_name"):
                        entry["set_name"] = self._set_display_name(self._repo, bk_sets, set_id)
                    if old_entry and not old_entry.get("set_name"):
                        old_set_id = str(old_entry.get("raw_row", {}).get("set") or "").strip()
                        if old_set_id:
                            old_entry = {**old_entry, "set_name": self._set_display_name(self._retail_repo, retail_sets, old_set_id)}
                    entry["set_anchor"] = set_item_anchor(entry)
                    href = f"sets/#{slugify(set_id)}" if set_id else "sets/"
                else:
                    href = "items/"
                entry["href"] = href

                icon_src = icon_exporter.export_entry_icon(entry, family)
                entry["icon_src"] = icon_src
                if family == "runeword":
                    entry["rune_requirements"] = self._runeword_rune_requirements(entry, icon_exporter)
                entry["drop_info"] = self._item_drop_info(entry, family, drop_base_lookup)
                comparison = item_comparison_context(entry, family, old_entry, t=self._translator.t)
                base_stats = []
                if family in ("unique", "set"):
                    raw_row = entry.get("raw_row", {})
                    base_code = raw_row.get("code" if family == "unique" else "item", "")
                    base_stats = [dict(row) for row in base_comparison_rows_by_code.get(base_code, ())]
                runes = [
                    {
                        "name": str(rune.get("name", "")).strip(),
                        "code": str(rune.get("code", "")).strip(),
                        "icon_src": str(rune.get("icon_src", "")).strip(),
                    }
                    for rune in entry.get("rune_requirements", [])
                    if str(rune.get("name", "")).strip() or str(rune.get("code", "")).strip()
                ]
                taxonomy = self._taxonomy
                if family == "runeword":
                    matching = taxonomy.matching_bases(entry.get("raw_row", {}))
                    category_codes = sorted({taxonomy.ui_category_code(base) for base in matching if taxonomy.ui_category_code(base)})
                    group_codes = sorted({taxonomy.group_code(base) for base in matching if taxonomy.group_code(base)})
                    if not category_codes:
                        itypes = taxonomy.rules(entry.get("raw_row", {}), "itype")
                        if itypes:
                            category_codes = sorted({code.lower() for code in itypes})
                            group_codes = sorted({taxonomy.group_code({"type": code}) for code in itypes})
                        else:
                            fallback_type = item_filter_type(entry, family)
                            category_codes = [slugify(fallback_type)]
                            group_codes = [taxonomy.group_code_for_ui_code(category_codes[0])]
                else:
                    raw = entry.get("raw_row", {})
                    base = taxonomy.bases.get(raw.get("code") or raw.get("item", ""), {})
                    if base:
                        ui_code = taxonomy.ui_category_code(base)
                        category_codes = [ui_code or base.get("type", "").strip().lower() or "other"]
                        group_codes = [taxonomy.group_code(base)]
                    else:
                        fallback_type = item_filter_type(entry, family)
                        category_codes = [slugify(fallback_type)]
                        group_codes = ["other"]
                if not group_codes:
                    group_codes = sorted({taxonomy.group_code_for_ui_code(code) for code in category_codes})
                page_entries[family].append({
                    "identity": identity,
                    "title": title,
                    "href": href,
                    "summary": item_summary(entry, family, t=self._translator.t),
                    "search_text": item_search_text(entry, family),
                    "status": status,
                    "history": entry["history"],
                    "item_group": "|".join(group_codes),
                    "item_type": "|".join(category_codes),
                    "icon_src": icon_src,
                    "drop_level": entry["drop_info"].get("drop_level", 0),
                    "drop_level_label": entry["drop_info"].get("label", ""),
                    "runes": runes,
                    "properties": [
                        str(prop.get("resolved_text", "")).strip()
                        for prop in entry.get("properties", [])
                        if str(prop.get("resolved_text", "")).strip()
                    ][:5],
                    "base_stats": base_stats,
                    "stat_rows": comparison["stat_rows"],
                    "property_rows": comparison["property_rows"],
                })

        return page_entries

    def _write_class_pages(self, class_pages: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        entries: List[Dict[str, str]] = []
        analyzer = SkillAnalyzerService(self._repo, self_only=True) if getattr(self, "_repo", None) else None
        translator_t = self._translator.t if getattr(self, "_translator", None) else None
        class_nav = []
        for nav_page in class_pages:
            nav_title = nav_page["class_name"]
            nav_slug = nav_page.get("class_slug") or slugify(nav_page.get("class_id") or nav_title)
            class_nav.append({
                "slug": nav_slug,
                "name": nav_title,
                "compact_href": WikiRoutes.route_from_output_path(WikiRoutes.class_output_path(nav_slug)),
                "cards_href": WikiRoutes.route_from_output_path(WikiRoutes.class_cards_output_path(nav_slug)),
            })
        for page in class_pages:
            title = page["class_name"]
            class_slug = page.get("class_slug") or slugify(page.get("class_id") or title)
            output_path = WikiRoutes.class_output_path(class_slug)
            cards_output_path = WikiRoutes.class_cards_output_path(class_slug)
            href = WikiRoutes.route_from_output_path(output_path)
            classic = (
                skill_classic_context(
                    page.get("class_id") or "",
                    analyzer,
                    t=translator_t,
                    tree_tabs=page.get("tree_tabs"),
                )
                if analyzer is not None and page.get("class_id")
                else {"skills": [], "groups": []}
            )
            self._write_page(
                title=f"{title} | Class Skills",
                output_path=output_path,
                template_name="class_compact.html",
                category="class",
                source_files=page["source_files"],
                page=page,
                class_nav=class_nav,
                skill_view="compact",
                classic_skills=classic["skills"],
                classic_groups=classic["groups"],
            )
            self._write_page(
                title=f"{title} | Class Skills (Comparison Cards)",
                output_path=cards_output_path,
                template_name="class.html",
                category="class",
                source_files=page["source_files"],
                page=page,
                class_nav=class_nav,
                skill_view="cards",
                item_entries={"skill": [skill_card_context(skill, t=translator_t) for skill in page["skills"]]},
                item_section_titles={"skill": translator_t("nav.skills") if translator_t else "Skills"},
            )
            skill_terms = []
            for skill in page["skills"]:
                skill_terms.append(skill["name"])
                if skill.get("id") and skill["id"].casefold() != skill["name"].casefold():
                    skill_terms.append(skill["id"])
            skill_count = len(classic["skills"]) if classic["skills"] else len(page["skills"])
            entries.append({
                "title": title,
                "href": href,
                "summary": self._translator.t("classes.skills_count", count=skill_count),
                "search_text": f"{title} {' '.join(skill_terms)}",
            })
        return entries

    def _write_runeword_index_page(
        self,
        runewords: List[Dict[str, Any]],
        page_entries: List[Dict[str, str]],
        old_item_index: Optional[Dict] = None,
    ) -> None:
        entry_by_identity = {entry["identity"]: entry for entry in page_entries if entry.get("identity")}
        href_by_title = {entry["title"]: entry for entry in page_entries}
        icon_exporter = self._get_icon_exporter()
        old_runewords = (old_item_index or {}).get("runeword", {})
        records = []
        rune_options_by_code: Dict[str, Dict[str, str]] = {}
        base_options: Dict[str, Dict[str, str]] = {}

        for entry in sorted(runewords, key=item_sort_key):
            title = item_title(entry, "runeword")
            identity = item_identity(entry, "runeword")
            page_entry = entry_by_identity.get(identity) or href_by_title.get(title, {})
            rune_requirements = entry.get("rune_requirements") or self._runeword_rune_requirements(entry, icon_exporter)
            base_items = entry.get("base_items", [])
            base_filter_codes = self._taxonomy.runeword_term_codes(entry.get("raw_row", {}))
            if base_filter_codes:
                for base_code in base_filter_codes:
                    base_options.setdefault(
                        base_code,
                        {"code": base_code, "label": self._taxonomy.label(base_code) or base_code},
                    )
            else:
                for base_term in self._runeword_base_filter_terms(base_items):
                    base_code = slugify(base_term)
                    if base_code not in base_filter_codes:
                        base_filter_codes.append(base_code)
                    base_options.setdefault(base_code, {"code": base_code, "label": base_term})

            property_preview = [
                str(prop.get("resolved_text", ""))
                for prop in entry.get("properties", [])
                if str(prop.get("resolved_text", "")).strip()
            ][:5]
            searchable_properties = [
                str(prop.get("resolved_text", ""))
                for prop in entry.get("properties", [])
                if str(prop.get("resolved_text", "")).strip()
            ]

            old_entry = old_runewords.get(item_identity(entry, "runeword"))
            comparison = item_comparison_context(entry, "runeword", old_entry, t=self._translator.t)
            comparison["rune_property_rows"] = self._rune_property_rows(entry, old_entry)
            rune_filter_terms = []
            rune_requirement_codes = []
            for rune in rune_requirements:
                rune_name = str(rune.get("name", "")).strip()
                rune_code = str(rune.get("code", "")).strip()
                short_rune_name = resolve_localized_string(self._repo, f"{rune_code}L") if rune_code else ""
                full_rune_name = resolve_localized_string(self._repo, rune_code) if rune_code else ""
                if not short_rune_name:
                    short_rune_name = rune_name
                rune_terms = []
                for term in (rune_name, full_rune_name, short_rune_name, rune_code):
                    if term and term not in rune_filter_terms:
                        rune_filter_terms.append(term)
                    if term and term not in rune_terms:
                        rune_terms.append(term)
                if rune_code:
                    rune_requirement_codes.append(rune_code)
                    if rune_code not in rune_options_by_code:
                        rune_options_by_code[rune_code] = {
                            "code": rune_code,
                            "name": short_rune_name or rune_name or rune_code,
                            "icon_src": str(rune.get("icon_src", "")),
                            "filter_terms": "|".join(rune_terms),
                        }

            records.append({
                "title": title,
                "href": page_entry.get("href", ""),
                "status": page_entry.get("status", "unchanged"),
                "summary": item_summary(entry, "runeword", t=self._translator.t),
                "history": entry.get("history"),
                "base_items": base_items,
                "base_filter_codes": "|".join(base_filter_codes),
                "base_filter_terms": "|".join(base_filter_codes),
                "runes": rune_requirements,
                "rune_filter_terms": "|".join(rune_filter_terms),
                "rune_requirement_codes": "|".join(rune_requirement_codes),
                "properties": property_preview,
                "comparison": comparison,
                "search_text": " ".join([
                    title,
                    " ".join(entry.get("base_items", [])),
                    " ".join(rune["name"] for rune in rune_requirements),
                    " ".join(rune["code"] for rune in rune_requirements),
                    " ".join(searchable_properties),
                    page_entry.get("status", ""),
                ]),
            })

        def rune_option_sort(option: Dict[str, str]) -> Tuple[int, str]:
            match = re.search(r"\d+", option.get("code", ""))
            return (int(match.group(0)) if match else 999, option.get("code", ""))

        base_sort_order: Dict[str, int] = {
            code: idx for idx, code in enumerate(("tors", "shld", "mele", "miss", "weap", "helm"))
        }

        def base_option_sort(option: Dict[str, str]) -> Tuple[int, str, str]:
            canon_lbl = self._taxonomy.canonical_label(option["code"]) or option["label"]
            return (base_sort_order.get(option["code"], 20), canon_lbl.casefold(), option["code"])

        self._write_page(
            title=f"Runewords | {self.new_label} Wiki",
            output_path=WikiRoutes.runewords_index_output_path(),
            template_name="runewords_index.html",
            category="index",
            source_files=[os.path.join(self.game_data_dir, "data", "global", "excel", "runes.txt")],
            runewords=records,
            rune_options=sorted(rune_options_by_code.values(), key=rune_option_sort),
            base_options=sorted(base_options.values(), key=base_option_sort),
        )

    @staticmethod
    def _runeword_base_filter_terms(base_items: List[str]) -> List[str]:
        terms: List[str] = []
        for base_item in base_items:
            base_label = str(base_item).strip()
            if base_label and base_label not in terms:
                terms.append(base_label)
        return terms

    @staticmethod
    def _sets_lookup(repo: D2RepositoryProtocol) -> Dict[str, Dict[str, str]]:
        lookup: Dict[str, Dict[str, str]] = {}
        for row in repo.get_excel_table("sets"):
            index_key = str(row.get("index", "")).strip()
            name_key = str(row.get("name", "")).strip()
            if index_key and index_key not in lookup:
                lookup[index_key] = row
            if name_key and name_key not in lookup:
                lookup[name_key] = row
        return lookup

    @staticmethod
    def _set_display_name(repo: D2RepositoryProtocol, sets_lookup: Dict[str, Dict[str, str]], set_id: str) -> str:
        clean_id = str(set_id or "").strip()
        if not clean_id:
            return ""
        set_row = sets_lookup.get(clean_id, {})
        name_key = str(set_row.get("name") or clean_id).strip()
        return resolve_localized_string(repo, name_key) or name_key or clean_id

    def _write_set_index_page(
        self,
        sets: List[Dict[str, Any]],
        old_item_index: Dict[str, Dict[str, Any]],
        base_comparison_rows_by_code: Dict[str, List[Dict[str, str]]],
    ) -> None:
        set_families: Dict[str, List[Dict[str, Any]]] = {}
        for item in sets:
            set_id = item.get("raw_row", {}).get("set", "Unknown Set")
            set_families.setdefault(set_id, []).append(item)

        resolver_bk = self._item_data.resolver
        resolver_rt = self._retail_item_data.resolver

        retail_sets = self._sets_lookup(self._retail_repo)
        bk_sets = self._sets_lookup(self._repo)

        results_with_keys: List[Tuple[Tuple[str, str], SetFamilyDTO]] = []
        for set_id, members in set_families.items():
            bk_set_row = bk_sets.get(set_id, {})
            rt_set_row = retail_sets.get(set_id, {})
            display_name = self._set_display_name(self._repo, bk_sets, set_id)
            canon_name_key = str(bk_set_row.get("name") or set_id).strip()
            canon_name = resolve_canonical_string(self._repo, canon_name_key) or canon_name_key or display_name

            for item in members:
                if not item.get("set_name"):
                    item["set_name"] = display_name
                old_item = old_item_index.get(item_identity(item, "set"))
                if old_item and not old_item.get("set_name"):
                    old_set_id = str(old_item.get("raw_row", {}).get("set") or "").strip()
                    if old_set_id:
                        old_item = {**old_item, "set_name": self._set_display_name(self._retail_repo, retail_sets, old_set_id)}
                item["comparison"] = item_comparison_context(item, "set", old_item, t=self._translator.t)
                item["summary"] = item_summary(item, "set", t=self._translator.t)
                base_code = item.get("raw_row", {}).get("item", "")
                item["base_stats"] = [dict(row) for row in base_comparison_rows_by_code.get(base_code, ())]

            bonus_diffs = set_bonus_comparison(set_id, bk_set_row, rt_set_row, resolver_bk, resolver_rt)
            status = (
                "added" if not rt_set_row
                else "modified" if any(b["status"] != "same" for b in bonus_diffs) or any(m["comparison"]["state"] == "modified" for m in members)
                else "unchanged"
            )
            search_terms = [display_name]
            if set_id and set_id.casefold() != display_name.casefold():
                search_terms.append(set_id)
            search_terms.extend(m["display_name"] for m in members)
            results_with_keys.append((
                (canon_name.casefold(), set_id.casefold()),
                {
                    "id": set_id,
                    "anchor": slugify(set_id),
                    "name": display_name,
                    "summary": self._translator.t("sets.piece_summary", count=len(members)),
                    "set_bonuses": bonus_diffs,
                    "members": members,
                    "status": status,
                    "search_text": " ".join(search_terms),
                },
            ))

        results: List[SetFamilyDTO] = [
            row for _, row in sorted(results_with_keys, key=lambda pair: pair[0])
        ]

        self._write_page(
            title=f"Set Items | {self.new_label} Wiki",
            output_path=WikiRoutes.sets_index_output_path(),
            template_name="sets_index.html",
            category="index",
            source_files=["data/global/excel/sets.txt", "data/global/excel/setitems.txt"],
            sets=results,
        )

    def _write_indexes(
        self,
        item_entries: Dict[str, List[Dict[str, str]]],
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
    ) -> None:
        self._write_page(
            title=f"{self.new_label} Data Wiki",
            output_path=WikiRoutes.home_output_path(),
            template_name="home.html",
            category="index",
            source_files=[],
            item_counts={family: len(item_entries[family]) for family in ITEM_FAMILIES},
            class_count=len(class_entries),
            area_count=area_count,
            base_family_count=base_family_count,
            recipe_count=sum(len(g["recipes"]) for g in recipe_groups),
            monster_count=monster_count,
            misc_count=misc_count,
            gem_rune_count=gem_rune_count,
            drop_weight_count=drop_weight_count,
            reference_count=sum(page["slug"] != AFFIX_FUNCTIONS_SLUG for page in reference_pages) + 1,
            total_items=sum(len(entries) for entries in item_entries.values()),
            reports=report_entries,
        )

        loot_group_options = self._taxonomy.loot_group_options(include_accessories=True)
        groups_by_code: Dict[str, Dict[str, Any]] = {
            g["code"]: {"code": g["code"], "name": g["label"], "types": list(g["types"])}
            for g in loot_group_options
        }
        seen_types_by_group: Dict[str, set[str]] = {
            g["code"]: {t["code"] for t in g["types"]}
            for g in loot_group_options
        }
        drop_level_breakpoints = derive_item_drop_level_breakpoints(
            int(entry.get("drop_level") or 0)
            for family in ("unique", "set")
            for entry in item_entries[family]
        )
        for entries in item_entries.values():
            for entry in entries:
                entry_groups = [g for g in entry["item_group"].split("|") if g]
                entry_types = [t for t in entry["item_type"].split("|") if t]
                for group in entry_groups:
                    if group not in groups_by_code:
                        groups_by_code[group] = {
                            "code": group,
                            "name": self._taxonomy.group_label(group),
                            "types": [],
                        }
                        seen_types_by_group[group] = set()
                if len(entry_groups) == 1:
                    target_group = entry_groups[0]
                    for type_code in entry_types:
                        if type_code not in seen_types_by_group[target_group]:
                            seen_types_by_group[target_group].add(type_code)
                            if type_code in self._taxonomy._ui_to_group:
                                type_label = self._taxonomy.category_label(type_code)
                            elif type_code in self._taxonomy.types:
                                type_label = self._taxonomy.label(type_code)
                            else:
                                type_label = type_code.replace("-", " ").title()
                            groups_by_code[target_group]["types"].append(
                                {"code": type_code, "label": type_label}
                            )

        self._write_page(
            title=f"All Items | {self.new_label} Data Wiki",
            output_path=WikiRoutes.items_index_output_path(),
            template_name="items_index.html",
            category="index",
            source_files=[],
            item_entries=item_entries,
            family_counts={family: len(item_entries[family]) for family in ITEM_FAMILIES},
            item_groups=list(groups_by_code.values()),
            drop_level_breakpoints=drop_level_breakpoints,
        )

        self._write_page(title=f"Classes | {self.new_label} Data Wiki", output_path=WikiRoutes.classes_index_output_path(), template_name="classes_index.html", category="index", source_files=[], classes=class_entries)
        self._write_page(title=f"Reports | {self.new_label} Data Wiki", output_path=WikiRoutes.reports_index_output_path(), template_name="reports_index.html", category="index", source_files=[], reports=report_entries)

    def _write_patch_notes_draft(
        self,
        item_entries: Dict[str, List[Dict[str, str]]],
        class_entries: List[Dict[str, str]],
    ) -> None:
        self._write_page(
            title=f"Full Patch Notes Draft | {self.new_label} Data Wiki",
            output_path=WikiRoutes.patch_notes_output_path(),
            template_name="patch_notes.html",
            category="patch",
            source_files=[],
            total_items=sum(len(entries) for entries in item_entries.values()),
            class_count=len(class_entries),
        )

    def _write_item_index_data(self, item_entries: Dict[str, List[Dict[str, str]]], items: Dict[str, List[Dict[str, Any]]]) -> None:
        rows = [
            {
                "title": entry["title"],
                "href": entry["href"],
                "history": entry["history"],
                "family": family,
                "status": entry["status"],
                "item_group": entry["item_group"],
                "item_type": entry["item_type"],
                "icon_src": entry.get("icon_src", ""),
                "summary": entry["summary"],
                "search_text": entry["search_text"],
                "drop_level": entry.get("drop_level", 0),
                "drop_level_label": entry.get("drop_level_label", ""),
                "runes": entry.get("runes", []),
                "properties": entry.get("properties", []),
                "stat_rows": entry.get("stat_rows", []),
                "property_rows": entry.get("property_rows", []),
            }
            for family in ITEM_FAMILIES
            for entry in item_entries[family]
        ]
        for item in rows:
            record = item["history"]
            item["history"] = {"id": record["id"], "coverage": record["coverage"]}
            for event_key in ("first", "last_change"):
                event = record.get(event_key)
                item["history"][event_key] = ({k: event[k] for k in ("kind", "timestamp", "date", "commit", "short_commit", "url", "release")} if event else None)
            for key in ("stat_rows", "property_rows"):
                item[key] = [dict(row,
                    old_html=str(highlight_comparison(row.get("old", ""), row.get("new", ""), "old", row.get("status", ""))),
                    new_html=str(highlight_comparison(row.get("new", ""), row.get("old", ""), "new", row.get("status", ""))),
                ) for row in item[key]]
        self.writer.write_text("data/items-index.json", json.dumps(rows, indent=2))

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

    # ── Item page context (needs instance state) ─────────────────────────────

    def _rune_property_rows(
        self,
        entry: Dict[str, Any],
        old_entry: Optional[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        return rune_property_comparison_rows(entry, old_entry)

    @staticmethod
    def _runeword_rune_name(entry: Dict[str, Any], rune_index: int) -> str:
        runes = entry.get("runes", [])
        return str(runes[rune_index]) if rune_index < len(runes) else ""

    def _runeword_rune_requirements(
        self,
        entry: Dict[str, Any],
        icon_exporter: ItemIconExporter,
    ) -> List[Dict[str, str]]:
        requirements = []
        raw_row = entry.get("raw_row", {})
        for index in range(1, 7):
            rune_code = str(raw_row.get(f"Rune{index}", "")).strip()
            if not rune_code or rune_code == "xxx":
                continue
            rune_name = self._runeword_rune_name(entry, len(requirements))
            requirements.append({
                "code": rune_code,
                "name": rune_name or rune_code,
                "icon_src": icon_exporter.export_icon(output_key=f"rune-{rune_code}", item_code=rune_code, icon_key=rune_code),
            })

        if requirements:
            return requirements

        return [{"code": "", "name": str(rune_name), "icon_src": ""} for rune_name in entry.get("runes", [])]

    @staticmethod
    def _drop_base_lookup(repo: D2Repository) -> Dict[str, Dict[str, Any]]:
        lookup: Dict[str, Dict[str, Any]] = {}

        def to_int(value: Any) -> int:
            try:
                return int(str(value).strip() or "0")
            except ValueError:
                return 0

        for table_name in ("weapons", "armor", "misc"):
            for row in repo.get_excel_table(table_name):
                code = str(row.get("code", "")).strip()
                if not code:
                    continue
                name_key = str(row.get("namestr") or row.get("name") or code).strip()
                display_name = repo.get_string(name_key) or str(row.get("name") or name_key or code).strip()
                lookup[code] = {"code": code, "name": display_name, "level": to_int(row.get("level")), "source_table": f"{table_name}.txt"}
        return lookup

    def _item_drop_info(self, entry: Dict[str, Any], family: str, base_lookup: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        if family not in {"unique", "set"}:
            return {}
        raw_row = entry.get("raw_row", {}) or {}
        base_code_column = "code" if family == "unique" else "item"
        base_code = str(raw_row.get(base_code_column, "")).strip()
        base_info = base_lookup.get(base_code, {})

        def to_int(value: Any) -> int:
            try:
                return int(str(value).strip() or "0")
            except ValueError:
                return 0

        item_level = to_int(raw_row.get("lvl"))
        base_level = to_int(base_info.get("level"))
        drop_level = max(item_level, base_level)
        if drop_level <= 0:
            return {}

        parts = []
        if item_level:
            parts.append(self._translator.t("items.drop_item_level", level=item_level))
        if base_level:
            parts.append(self._translator.t("items.drop_base_level", level=base_level))
        detail = f" ({', '.join(parts)})" if parts else ""
        return {
            "drop_level": drop_level,
            "label": f"{drop_level}+{detail}",
            "item_level": item_level,
            "base_level": base_level,
            "base_code": base_code,
            "base_name": base_info.get("name", ""),
        }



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

    def build_site(self) -> WikiSiteDTO:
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
        ).build()

    def generate(self) -> WikiSiteDTO:
        site = self.build_site()
        WikiPublisher(self.output_dir).publish(site, HtmlWikiRenderer())
        return site

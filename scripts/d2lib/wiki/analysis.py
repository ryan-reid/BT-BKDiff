"""Single-pass canonical wiki analysis pipeline.

Runs gameplay analysis, TSV comparison, git history collection, and revision
change detection ONCE per build in the canonical primary locale (``enUS``),
producing an immutable-by-convention :class:`AnalyzedWikiBuild` that
:mod:`d2lib.wiki.projector` projects into every target locale without repeating
any analysis work.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from d2lib.repository import D2Repository, D2RepositoryProtocol, get_class_name_maps
from d2lib.services.base import _status_for_row
from d2lib.services.drops import DropSourceAnalyzerService
from d2lib.services.item_data import ItemDataService
from d2lib.services.item_types import ItemTypeTaxonomy
from d2lib.services.items import BaseItemAnalyzerService, ItemAnalyzerService
from d2lib.services.mechanics import MechanicsAnalyzerService
from d2lib.services.misc import MiscAnalyzerService
from d2lib.services.monsters import MonsterAnalyzerService
from d2lib.services.recipes import CubeAnalyzerService, RecipePresentationBuilder
from d2lib.services.references import REFERENCE_GROUPS, ReferenceAnalyzerService
from d2lib.services.resolver import PropertyResolverService, load_property_groups
from d2lib.services.skill_comparison import SkillComparisonService
from d2lib.services.skills import SkillAnalyzerService
from d2lib.utils import slugify
from d2lib.wiki.affix_functions import AFFIX_FUNCTIONS_SLUG, affix_function_groups
from d2lib.wiki.builders import AreaFarmingDataBuilder, ItemIconExporter
from d2lib.wiki.comparison import skill_classic_context
from d2lib.wiki.history import item_history
from d2lib.wiki.history_cache import WikiHistoryCollector
from d2lib.wiki.history_comparison import (
    analyze_history_revisions,
    collect_revision_targets,
)
from d2lib.wiki.i18n import REPO_ROOT, WikiTranslator
from d2lib.wiki.item_helpers import assign_disambiguated_identities
from d2lib.wiki.publication import WikiSiteRecordingWriter, empty_wiki_site
from d2lib.wiki.routes import ITEM_FAMILIES

DEFAULT_SKILL_CLASSES: Tuple[str, ...] = ("ama", "sor", "nec", "pal", "bar", "dru", "ass")


@dataclass
class AnalysisCounters:
    """Instrumentation counters proving gameplay analysis executes once per build."""

    analysis_runs: int = 0
    history_collect_calls: int = 0
    item_analysis_calls: int = 0
    base_analysis_calls: int = 0
    misc_analysis_calls: int = 0
    skill_analysis_calls: int = 0
    reference_analysis_calls: int = 0
    recipe_analysis_calls: int = 0
    area_analysis_calls: int = 0
    monster_analysis_calls: int = 0
    mercenary_analysis_calls: int = 0
    mechanics_analysis_calls: int = 0
    drop_analysis_calls: int = 0
    revision_analysis_calls: int = 0

    def as_dict(self) -> Dict[str, int]:
        """Return a JSON-serializable dict of all analysis counters."""
        return asdict(self)


@dataclass
class BaselineAnalysis:
    """Canonical ``enUS`` analyzed comparison data for one baseline (retail or bt)."""

    key: str
    old_label: str
    old_repo: D2RepositoryProtocol
    old_item_db_dir: str = ""
    old_data_dir: str = ""
    has_old_item_db: bool = False
    old_items: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    old_item_index: Dict[str, Dict[str, Dict[str, Any]]] = field(default_factory=dict)
    old_base_items: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    old_misc_items: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    skill_class_pages: List[Dict[str, Any]] = field(default_factory=list)
    reference_pages: List[Dict[str, Any]] = field(default_factory=list)
    reference_coverage: Dict[str, Any] = field(default_factory=dict)
    recipe_service: Optional[CubeAnalyzerService] = None
    recipe_groups: List[Dict[str, Any]] = field(default_factory=list)
    raw_recipes: List[Dict[str, Any]] = field(default_factory=list)
    recipe_pages_data: Dict[str, Any] = field(default_factory=dict)
    monster_groups: List[Dict[str, Any]] = field(default_factory=list)
    mercenary_data: Dict[str, Any] = field(default_factory=dict)
    mechanics_summary: Dict[str, Any] = field(default_factory=dict)
    old_gem_mods_by_code: Dict[str, Dict[str, str]] = field(default_factory=dict)
    old_base_type_chains: Dict[str, List[str]] = field(default_factory=dict)
    old_sets_lookup: Dict[str, Dict[str, str]] = field(default_factory=dict)
    canon_item_type_map: Dict[str, str] = field(default_factory=dict)
    bk_identities: Dict[str, List[str]] = field(default_factory=dict)
    bk_misc_status_by_code: Dict[str, str] = field(default_factory=dict)


@dataclass
class AnalyzedWikiBuild:
    """Full canonical ``enUS`` analysis shared across all target locales."""

    bk_repo: D2RepositoryProtocol
    new_label: str
    primary_locale: str
    game_data_dir: str
    retail_data_dir: str
    layout_data_dir: Optional[str]
    item_db_dir: str
    skill_tree_dir: str
    output_dir: str
    use_item_db: bool
    bk_items: Dict[str, List[Dict[str, Any]]]
    bk_base_families: List[Dict[str, Any]]
    bk_base_item_lookup: Dict[str, Dict[str, Any]]
    bk_misc_groups: List[Dict[str, Any]]
    bk_gem_rune_groups: List[Dict[str, Any]]
    bk_areas: List[Dict[str, Any]]
    bk_drop_weight_groups: List[Dict[str, Any]]
    bk_drop_source_data: Dict[str, Any]
    bk_classic_contexts: Dict[str, Dict[str, Any]]
    bk_classic_skill_meta: Dict[str, Dict[str, Any]]
    bk_sets_lookup: Dict[str, Dict[str, str]]
    bk_gem_mods_by_code: Dict[str, Dict[str, str]]
    bk_base_type_chains: Dict[str, List[str]]
    level_namestr_by_id: Dict[str, str]
    mon_namestr_by_id: Dict[str, str]
    su_namestr_by_canon: Dict[str, str]
    bk_skill_raw_by_id: Dict[str, Dict[str, str]]
    bk_skilldesc_raw_by_name: Dict[str, Dict[str, str]]
    canon_affix_rows: Dict[str, Dict[str, List[Dict[str, str]]]]
    history_collector: WikiHistoryCollector
    history_artifact: Dict[str, Any]
    history_aliases: Dict[str, Any]
    history_targets: Dict[str, Any]
    analyzed_revisions: Dict[str, Any]
    shared_assets: List[Dict[str, Any]]
    icon_exporter: ItemIconExporter
    icon_cache: Dict[str, str]
    baselines: Dict[str, BaselineAnalysis]
    counters: AnalysisCounters


def _build_gem_mods_map(repo: Optional[D2RepositoryProtocol]) -> Dict[str, Dict[str, str]]:
    if repo is None:
        return {}
    mapping: Dict[str, Dict[str, str]] = {}
    for row in repo.get_excel_table("gems"):
        code = str(row.get("code", "")).strip()
        if code:
            mapping[code] = row
        name = str(row.get("name", "")).strip()
        if name:
            mapping.setdefault(name.casefold(), row)
    return mapping


def _build_level_namestr_map(repo: Optional[D2RepositoryProtocol]) -> Dict[str, str]:
    if repo is None:
        return {}
    mapping: Dict[str, str] = {}
    for row in repo.get_excel_table("levels"):
        lvl_id = str(row.get("Id", "")).strip()
        lname = str(row.get("LevelName", "") or row.get("Name", "")).strip()
        if lvl_id and lname:
            mapping[lvl_id] = lname
        canon_name = str(repo.get_string(lname) or lname).strip()
        if canon_name and lname:
            mapping.setdefault(f"name:{canon_name}", lname)
    return mapping


def _build_monster_namestr_map(repo: Optional[D2RepositoryProtocol]) -> Tuple[Dict[str, str], Dict[str, str]]:
    if repo is None:
        return {}, {}
    mon_map: Dict[str, str] = {}
    for row in repo.get_excel_table("monstats"):
        mid = str(row.get("Id", "")).strip()
        nstr = str(row.get("NameStr", "") or row.get("Id", "")).strip()
        if mid and nstr:
            mon_map[mid] = nstr
            canon = str(repo.get_string(nstr) or nstr).strip()
            if canon:
                mon_map.setdefault(f"name:{canon}", nstr)
    su_map: Dict[str, str] = {}
    for row in repo.get_excel_table("superuniques"):
        key = str(row.get("Name", "") or row.get("Superunique", "")).strip()
        if key:
            canon = str(repo.get_string(key) or key).strip()
            if canon:
                su_map[canon] = key
    return mon_map, su_map


def _build_type_chain_map(repo: Optional[D2RepositoryProtocol], item_data: Optional[ItemDataService]) -> Dict[str, List[str]]:
    if repo is None or item_data is None:
        return {}
    chains: Dict[str, List[str]] = {}
    for table in ("armor", "weapons", "misc"):
        for row in repo.get_excel_table(table):
            code = str(row.get("code", "")).strip()
            tcode = str(row.get("type", "")).strip()
            if code and tcode:
                chains[code] = list(item_data.taxonomy.chain(tcode))
    return chains


def _build_skill_raw_maps(repo: Optional[D2RepositoryProtocol]) -> Tuple[Dict[str, Dict[str, str]], Dict[str, Dict[str, str]]]:
    if repo is None:
        return {}, {}
    skills: Dict[str, Dict[str, str]] = {}
    for row in repo.get_excel_table("skills"):
        sid = str(row.get("skill", "")).strip()
        if sid:
            skills[sid.casefold()] = row
    skilldescs: Dict[str, Dict[str, str]] = {}
    for row in repo.get_excel_table("skilldesc"):
        sd = str(row.get("skilldesc", "")).strip()
        if sd:
            skilldescs[sd.casefold()] = row
    return skills, skilldescs


def _build_affix_raw_index(repo: Optional[D2RepositoryProtocol]) -> Dict[str, Dict[str, List[Dict[str, str]]]]:
    if repo is None:
        return {}
    indexed: Dict[str, Dict[str, List[Dict[str, str]]]] = {}
    for table in ("magicprefix", "magicsuffix", "automagic"):
        by_name: Dict[str, List[Dict[str, str]]] = {}
        for row in repo.get_excel_table(table):
            name_key = str(row.get("Name", "")).strip()
            if not name_key:
                continue
            by_name.setdefault(name_key.casefold(), []).append(row)
        indexed[table] = by_name
    return indexed


def _canonical_repo(
    provided: Optional[D2RepositoryProtocol],
    data_dir: str,
    primary_locale: str,
) -> D2RepositoryProtocol:
    if provided is not None:
        if getattr(provided, "locale", primary_locale) == primary_locale:
            return provided
        if hasattr(provided, "with_locale"):
            return provided.with_locale(primary_locale)
    return D2Repository(data_dir, locale=primary_locale)


def analyze_wiki_build(
    *,
    item_db_dir: str,
    skill_tree_dir: str,
    output_dir: str,
    old_item_db_dir: str = "",
    old_label: str = "Retail",
    new_label: str = "BKDiablo",
    game_data_dir: Optional[str] = None,
    retail_data_dir: Optional[str] = None,
    layout_data_dir: Optional[str] = None,
    primary_locale: str = "enUS",
    repo: Optional[D2RepositoryProtocol] = None,
    retail_repo: Optional[D2RepositoryProtocol] = None,
    bt_repo: Optional[D2RepositoryProtocol] = None,
    bt_data_dir: Optional[str] = None,
    bt_item_db_dir: str = "",
    bt_old_label: str = "BTDiablo",
    emit_shared_assets: bool = True,
) -> AnalyzedWikiBuild:
    """Analyze BKDiablo, retail (and optional BT) baselines ONCE in ``enUS``."""
    from d2lib.wiki.generator import WikiContentBuilder

    counters = AnalysisCounters(analysis_runs=1)
    resolved_game_dir = game_data_dir or os.path.join(REPO_ROOT, "mods", "BKDiablo")
    resolved_retail_dir = retail_data_dir or os.path.join(REPO_ROOT, "data", "retail")
    clean_primary = str(primary_locale or "enUS").strip() or "enUS"

    bk_canon = _canonical_repo(repo, resolved_game_dir, clean_primary)
    retail_canon = _canonical_repo(retail_repo, resolved_retail_dir, clean_primary)

    # Instantiate a single canonical builder in primary_locale purely to reuse its
    # well-tested canonical analyzer orchestration and asset/icon loading once.
    canon_builder = WikiContentBuilder(
        item_db_dir=item_db_dir,
        skill_tree_dir=skill_tree_dir,
        output_dir=output_dir,
        old_item_db_dir=old_item_db_dir,
        old_label=old_label,
        new_label=new_label,
        game_data_dir=resolved_game_dir,
        retail_data_dir=resolved_retail_dir,
        layout_data_dir=layout_data_dir,
        locale=clean_primary,
        repo=bk_canon,
        retail_repo=retail_canon,
        emit_shared_assets=emit_shared_assets,
    )
    canon_site = empty_wiki_site(old_label, new_label, locale=clean_primary)
    canon_builder.site = canon_site
    canon_builder.writer = WikiSiteRecordingWriter(canon_site)
    canon_builder.manifest = canon_site["manifest"]
    canon_builder._icon_exporter = None
    canon_builder._repo = bk_canon
    canon_builder._retail_repo = retail_canon
    bk_prop_groups = load_property_groups(bk_canon)
    retail_prop_groups = load_property_groups(retail_canon) or bk_prop_groups
    canon_builder._item_data = ItemDataService(bk_canon, bk_prop_groups)
    canon_builder._retail_item_data = ItemDataService(retail_canon, retail_prop_groups)
    canon_builder._taxonomy = canon_builder._item_data.taxonomy
    canon_builder._translator = WikiTranslator(clean_primary, repo=bk_canon)

    # 1. Git history collected strictly ONCE per build.
    history_config_path = Path(REPO_ROOT, "data", "item-history.json")
    history_config = json.loads(history_config_path.read_text(encoding="utf-8")) if history_config_path.is_file() else {}
    history_collector = WikiHistoryCollector(
        resolved_game_dir,
        Path(REPO_ROOT, ".cache", "item-history"),
        history_config,
    )
    history_artifact = history_collector.collect()
    counters.history_collect_calls += 1
    history_aliases = history_config.get("aliases", {})
    canon_builder._history = history_artifact
    canon_builder._history_aliases = history_aliases

    # 2. Canonical BK analysis (runs ONCE regardless of locale count / baseline count).
    use_item_db = canon_builder._has_item_db_json(item_db_dir)
    bk_items = (
        canon_builder._load_items(item_db_dir)
        if use_item_db
        else canon_builder._analyze_items_from_repo(bk_canon)
    )
    counters.item_analysis_calls += 1
    for family, entries in bk_items.items():
        for entry in entries:
            entry["history"] = item_history(history_artifact, family, entry.get("raw_row", {}), history_aliases)

    bk_base_families = canon_builder._load_base_item_families()
    counters.base_analysis_calls += 1
    bk_base_item_lookup = {
        item["code"]: item for fam in bk_base_families for item in fam["members"]
    }

    bk_areas = canon_builder._load_area_entries()
    counters.area_analysis_calls += 1

    bk_misc_groups, bk_gem_rune_groups = canon_builder._load_misc_groups()
    counters.misc_analysis_calls += 1

    bk_drop_weight_groups = canon_builder._load_drop_weight_groups()
    bk_drop_source_data = canon_builder._load_drop_source_data()
    counters.drop_analysis_calls += 1

    # Classic compact skill trees evaluated ONCE via SkillAnalyzerService(self_only=True).
    bk_skill_analyzer = SkillAnalyzerService(bk_canon, self_only=True)
    bk_translator_t = canon_builder._translator.t
    bk_skill_raw_by_id, bk_skilldesc_raw_by_name = _build_skill_raw_maps(bk_canon)
    bk_classic_contexts: Dict[str, Dict[str, Any]] = {}
    bk_classic_skill_meta: Dict[str, Dict[str, Any]] = {}

    # History revision structural analysis computed ONCE per build.
    history_targets = collect_revision_targets(
        history_collector,
        history_artifact,
        bk_items,
        bk_base_families,
        bk_gem_rune_groups,
    )
    for _fam, _entries in bk_items.items():
        for _entry in _entries:
            _hid = (_entry.get("history") or {}).get("id")
            if _hid and _hid in history_targets:
                _entry["_history_id"] = _hid
    for _group in bk_base_families:
        for _entry in _group["members"]:
            _rec = item_history(history_artifact, "base", _entry, history_aliases)
            _hid = _rec.get("id")
            if _hid and _hid in history_targets:
                _entry["_history_id"] = _hid
    for _group in bk_gem_rune_groups:
        for _entry in _group["members"]:
            _hid = (_entry.get("history") or {}).get("id")
            if _hid and _hid in history_targets:
                _entry["_history_id"] = _hid
    analyzed_revisions = analyze_history_revisions(
        history_collector,
        history_artifact,
        bk_canon,
        history_targets,
        new_label,
    )
    counters.revision_analysis_calls += 1

    # Sidecar lookup tables for fast locale projection.
    bk_sets_lookup = WikiContentBuilder._sets_lookup(bk_canon)
    bk_gem_mods_by_code = _build_gem_mods_map(bk_canon)
    bk_base_type_chains = _build_type_chain_map(bk_canon, canon_builder._item_data)
    level_namestr_by_id = _build_level_namestr_map(bk_canon)
    mon_namestr_by_id, su_namestr_by_canon = _build_monster_namestr_map(bk_canon)
    canon_affix_rows = _build_affix_raw_index(bk_canon)

    # Shared icon / static assets.
    canon_builder._write_assets()
    icon_exporter = canon_builder._get_icon_exporter()
    icon_cache: Dict[str, str] = {}
    icon_exporter.attach_base_item_icons(bk_base_families)
    icon_exporter.attach_misc_item_icons(bk_gem_rune_groups)
    for family in ITEM_FAMILIES:
        for entry in bk_items.get(family, []):
            icon_src = icon_exporter.export_entry_icon(entry, family)
            entry.setdefault("icon_src", icon_src)
            ident = str(entry.get("identity") or entry.get("name") or "")
            if ident:
                icon_cache[f"{family}:{ident}"] = icon_src
    # Also pre-warm rune icons (e.g. r01..r33) so secondary locales don't decode them again.
    for code in sorted(bk_gem_mods_by_code):
        if code.lower().startswith("r") and code[1:].isdigit():
            icon_cache[f"rune:{code}"] = icon_exporter.export_icon(code, item_code=code, icon_key=code)
    shared_assets = list(canon_site["assets"])

    # Helper to analyze one baseline against the already-analyzed BK data.
    def analyze_baseline(
        b_key: str,
        b_old_label: str,
        b_old_repo: D2RepositoryProtocol,
        b_old_item_db_dir: str,
        b_old_data_dir: str,
    ) -> BaselineAnalysis:
        has_old_db = canon_builder._has_item_db_json(b_old_item_db_dir)
        if has_old_db:
            old_items = canon_builder._load_items(b_old_item_db_dir)
        elif not use_item_db and not b_old_item_db_dir:
            old_items = canon_builder._analyze_items_from_repo(b_old_repo)
            counters.item_analysis_calls += 1
        else:
            old_items = {family: [] for family in ITEM_FAMILIES}

        # Disambiguate identities identically across locales without mutating
        # primary baseline identities on secondary baselines.
        tmp_bk = {fam: [dict(e) for e in bk_items.get(fam, [])] for fam in ITEM_FAMILIES}
        for fam in ITEM_FAMILIES:
            assign_disambiguated_identities(tmp_bk.get(fam, []), old_items.get(fam, []), fam)
        bk_identities = {
            fam: [str(e.get("_identity") or "") for e in tmp_bk.get(fam, [])]
            for fam in ITEM_FAMILIES
        }
        if b_key == "retail":
            for fam in ITEM_FAMILIES:
                for dst, src in zip(bk_items.get(fam, []), tmp_bk.get(fam, [])):
                    if src.get("_identity"):
                        dst["_identity"] = src["_identity"]
                    if "disambiguated_name" in src:
                        dst["disambiguated_name"] = src["disambiguated_name"]
        old_item_index = canon_builder._index_items(old_items)

        b_prop_groups = load_property_groups(b_old_repo) or bk_prop_groups
        b_item_data = ItemDataService(b_old_repo, b_prop_groups)
        canon_builder._retail_repo = b_old_repo
        canon_builder._retail_item_data = b_item_data
        canon_builder.retail_data_dir = b_old_data_dir
        canon_builder.old_label = b_old_label

        old_base_families = BaseItemAnalyzerService(b_old_repo, b_item_data.resolver).analyze_base_items()
        counters.base_analysis_calls += 1
        old_base_items = {item["code"]: item for fam in old_base_families for item in fam["members"]}

        old_misc_items = {
            item["code"]: item for grp in MiscAnalyzerService(b_old_repo).analyze_misc_items() for item in grp["members"]
        }
        counters.misc_analysis_calls += 1

        skill_class_pages = SkillComparisonService(bk_canon, b_old_repo, t=bk_translator_t).class_pages()
        counters.skill_analysis_calls += 1

        # Build classic compact skill contexts once for all classes seen in BK.
        if not bk_classic_contexts:
            counters.skill_analysis_calls += 1
            bk_skill_by_slug = {
                slugify(str(r.get("skill") or sid)): (str(r.get("skill") or sid).strip(), r)
                for sid, r in bk_skill_raw_by_id.items()
            }
            class_ids = [
                str(p.get("class_id") or "").strip()
                for p in skill_class_pages
                if str(p.get("class_id") or "").strip()
            ] or list(DEFAULT_SKILL_CLASSES)
            tabs_by_class = {
                str(p.get("class_id") or "").strip(): p.get("tree_tabs")
                for p in skill_class_pages
            }
            for cc in class_ids:
                classic = skill_classic_context(cc, bk_skill_analyzer, t=bk_translator_t, tree_tabs=tabs_by_class.get(cc))
                bk_classic_contexts[cc] = classic
                # Cache per-skill raw descline and synergy metadata once (keyed by slug).
                for grp in classic.get("groups", []):
                    for sk in grp.get("skills", []):
                        slug = str(sk.get("slug") or "")
                        raw_pair = bk_skill_by_slug.get(slug)
                        if raw_pair:
                            raw_id, raw_s = raw_pair
                        else:
                            raw_id = str(sk.get("id") or "").strip()
                            raw_s = bk_skill_raw_by_id.get(raw_id.casefold(), {})
                        desc_key = str(raw_s.get("skilldesc", "")).strip().lower()
                        dr = bk_skilldesc_raw_by_name.get(desc_key, {})
                        syn_specs = []
                        if dr:
                            for dsc in ("dsc2", "dsc3"):
                                for i in range(1, 8):
                                    line_id = str(dr.get(f"{dsc}line{i}", "") or "").strip()
                                    if line_id in {"76", "77", "79"}:
                                        syn_specs.append(
                                            (
                                                dsc,
                                                i,
                                                line_id,
                                                str(dr.get(f"{dsc}texta{i}", "") or "").strip(),
                                                str(dr.get(f"{dsc}textb{i}", "") or "").strip(),
                                            )
                                        )
                        bk_classic_skill_meta[slug] = {
                            "raw_id": raw_id,
                            "raw_row": raw_s,
                            "desc_row": dr,
                            "syn_specs": syn_specs,
                        }

        recipe_service = CubeAnalyzerService(bk_canon, b_old_repo, resolver=canon_builder._item_data.resolver)
        recipe_groups = recipe_service.analyze_all_recipes()
        raw_recipes = recipe_service.analyze_raw_recipes(include_removed=True)
        active_recipes = [r for r in raw_recipes if r.get("status") != "removed"]
        recipe_pages_data = RecipePresentationBuilder(recipe_service, active_recipes, recipe_groups).build()
        counters.recipe_analysis_calls += 1

        monster_groups = MonsterAnalyzerService(bk_canon, b_old_repo).analyze_monsters()
        counters.monster_analysis_calls += 1

        mechanics_summary = MechanicsAnalyzerService(bk_canon, b_old_repo).analyze_mechanics()
        counters.mechanics_analysis_calls += 1

        mercenary_data = canon_builder._load_mercenary_data()
        counters.mercenary_analysis_calls += 1

        ref_table_names = canon_builder._available_excel_tables()
        if not ref_table_names:
            ref_table_names = sorted(
                {t["name"] if isinstance(t, dict) else str(t) for grp in REFERENCE_GROUPS for t in grp["tables"]}
            )
        bk_ref_svc = ReferenceAnalyzerService(bk_canon, canon_builder._item_data.resolver)
        old_ref_svc = ReferenceAnalyzerService(b_old_repo, b_item_data.resolver)
        reference_pages = bk_ref_svc.build_pages(ref_table_names, baseline=old_ref_svc)
        reference_coverage = bk_ref_svc.build_coverage(
            reference_pages,
            ref_table_names,
            canon_builder._core_raw_table_coverage(),
        )
        affix_page = next((page for page in reference_pages if page["slug"] == "affixes"), None)
        if affix_page is not None:
            fn_groups = affix_function_groups(bk_ref_svc)
            reference_pages.insert(
                reference_pages.index(affix_page) + 1,
                {
                    "slug": AFFIX_FUNCTIONS_SLUG,
                    "title": "Affixes by Function",
                    "description": "Browse spawnable prefixes and suffixes by effect, sorted by roll range.",
                    "sections": fn_groups,
                    "row_count": sum(len(g["rows"]) for g in fn_groups),
                    "source_tables": affix_page["source_tables"],
                    "search_text": "Affixes by Function effect prefix suffix affix level magicprefix magicsuffix",
                },
            )
        counters.reference_analysis_calls += 1

        old_misc_rows = {
            str(row.get("code", "")).strip(): row
            for row in b_old_repo.get_excel_table("misc")
        }
        bk_misc_status_by_code = {
            str(row.get("code", "")).strip(): _status_for_row(str(row.get("code", "")).strip(), row, old_misc_rows)
            for row in bk_canon.get_excel_table("misc")
            if str(row.get("code", "")).strip() and str(row.get("code", "")).strip() != "0"
        }

        return BaselineAnalysis(
            key=b_key,
            old_label=b_old_label,
            old_repo=b_old_repo,
            old_item_db_dir=b_old_item_db_dir,
            old_data_dir=b_old_data_dir,
            has_old_item_db=has_old_db,
            old_items=old_items,
            old_item_index=old_item_index,
            old_base_items=old_base_items,
            old_misc_items=old_misc_items,
            skill_class_pages=skill_class_pages,
            reference_pages=reference_pages,
            reference_coverage=reference_coverage,
            recipe_service=recipe_service,
            recipe_groups=recipe_groups,
            raw_recipes=raw_recipes,
            recipe_pages_data=recipe_pages_data,
            monster_groups=monster_groups,
            mercenary_data=mercenary_data,
            mechanics_summary=mechanics_summary,
            old_gem_mods_by_code=_build_gem_mods_map(b_old_repo),
            old_base_type_chains=_build_type_chain_map(b_old_repo, b_item_data),
            old_sets_lookup=WikiContentBuilder._sets_lookup(b_old_repo),
            canon_item_type_map=bk_ref_svc._item_type_names(),
            bk_identities=bk_identities,
            bk_misc_status_by_code=bk_misc_status_by_code,
        )

    baselines: Dict[str, BaselineAnalysis] = {
        "retail": analyze_baseline(
            "retail",
            old_label,
            retail_canon,
            old_item_db_dir,
            resolved_retail_dir,
        )
    }

    if bt_repo is not None or bt_data_dir or bt_item_db_dir:
        resolved_bt_dir = bt_data_dir or os.path.join(REPO_ROOT, "mods", "BTDiablo")
        bt_canon = _canonical_repo(bt_repo, resolved_bt_dir, clean_primary)
        baselines["bt"] = analyze_baseline(
            "bt",
            bt_old_label,
            bt_canon,
            bt_item_db_dir,
            resolved_bt_dir,
        )

    return AnalyzedWikiBuild(
        bk_repo=bk_canon,
        new_label=new_label,
        primary_locale=clean_primary,
        game_data_dir=resolved_game_dir,
        retail_data_dir=resolved_retail_dir,
        layout_data_dir=layout_data_dir,
        item_db_dir=item_db_dir,
        skill_tree_dir=skill_tree_dir,
        output_dir=output_dir,
        use_item_db=use_item_db,
        bk_items=bk_items,
        bk_base_families=bk_base_families,
        bk_base_item_lookup=bk_base_item_lookup,
        bk_misc_groups=bk_misc_groups,
        bk_gem_rune_groups=bk_gem_rune_groups,
        bk_areas=bk_areas,
        bk_drop_weight_groups=bk_drop_weight_groups,
        bk_drop_source_data=bk_drop_source_data,
        bk_classic_contexts=bk_classic_contexts,
        bk_classic_skill_meta=bk_classic_skill_meta,
        bk_sets_lookup=bk_sets_lookup,
        bk_gem_mods_by_code=bk_gem_mods_by_code,
        bk_base_type_chains=bk_base_type_chains,
        level_namestr_by_id=level_namestr_by_id,
        mon_namestr_by_id=mon_namestr_by_id,
        su_namestr_by_canon=su_namestr_by_canon,
        bk_skill_raw_by_id=bk_skill_raw_by_id,
        bk_skilldesc_raw_by_name=bk_skilldesc_raw_by_name,
        canon_affix_rows=canon_affix_rows,
        history_collector=history_collector,
        history_artifact=history_artifact,
        history_aliases=history_aliases,
        history_targets=history_targets,
        analyzed_revisions=analyzed_revisions,
        shared_assets=shared_assets,
        icon_exporter=icon_exporter,
        icon_cache=icon_cache,
        baselines=baselines,
        counters=counters,
    )

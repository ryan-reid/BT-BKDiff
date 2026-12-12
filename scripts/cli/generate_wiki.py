import argparse
import gc
import json
import os
import re
import time
import warnings
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple

from d2lib.repository import D2Repository, locale_to_html_lang
from d2lib.wiki import MediaWikiPublisher
from d2lib.wiki.analysis import analyze_wiki_build
from d2lib.wiki.builders import REPO_ROOT as WIKI_REPO_ROOT
from d2lib.wiki.i18n import ALL_D2R_LOCALES, WikiTranslator, locale_display_name
from d2lib.wiki.locale_packs import LocalePackBuilder
from d2lib.wiki.locale_slots import SlottedPage
from d2lib.wiki.projector import project_wiki_site
from d2lib.wiki.renderers import HtmlWikiRenderer, WikiOutputWriter, WikiPublisher, clear_highlight_cache
from d2lib.wiki.routes import WikiRoutes

_REVISIONS_DATA_RE = re.compile(r"^data/item-revisions/[^/]+/([^/]+)$")
_LOCALE_BY_CASEFOLD = {code.casefold(): code for code in ALL_D2R_LOCALES}

#: Publish-pipeline instrumentation aggregated in the coordinator process.
_BUILD_STATS = {
    "analysis_runs": 0,
    "history_collect_calls": 0,
    "item_analysis_calls": 0,
    "base_analysis_calls": 0,
    "misc_analysis_calls": 0,
    "skill_analysis_calls": 0,
    "reference_analysis_calls": 0,
    "recipe_analysis_calls": 0,
    "area_analysis_calls": 0,
    "monster_analysis_calls": 0,
    "mercenary_analysis_calls": 0,
    "mechanics_analysis_calls": 0,
    "drop_analysis_calls": 0,
    "revision_analysis_calls": 0,
    "primary_html_renders": 0,
    "route_render_calls": 0,
    "html_alignment_calls": 0,
    "slot_alignment_calls": 0,
    "revision_html_alignment_calls": 0,
    "revision_slot_alignment_calls": 0,
}


def get_build_stats() -> Dict[str, int]:
    return dict(_BUILD_STATS)


def reset_build_stats() -> None:
    for key in _BUILD_STATS:
        _BUILD_STATS[key] = 0


def parse_locales(locale: str = "enUS", locales: str = "") -> List[str]:
    """Return deduplicated target locales preserving order (first is primary)."""
    raw_items = [part.strip() for part in str(locales or "").split(",") if part.strip()]
    if not raw_items:
        clean_default = str(locale or "enUS").strip() or "enUS"
        raw_items = [clean_default]
    expanded: List[str] = []
    for item in raw_items:
        if item.casefold() == "all":
            expanded.extend(ALL_D2R_LOCALES)
        else:
            expanded.append(_LOCALE_BY_CASEFOLD.get(item.casefold(), item))
    ordered: List[str] = []
    seen = set()
    for item in expanded:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            ordered.append(item)
    return ordered or ["enUS"]


def _split_special_data_files(
    site: Dict[str, Any],
) -> Tuple[Dict[str, str], Optional[List[Dict[str, Any]]], List[Dict[str, str]]]:
    """Separate revision files and areas-index.json from standard site data files."""
    revisions: Dict[str, str] = {}
    areas_data: Optional[List[Dict[str, Any]]] = None
    other_files: List[Dict[str, str]] = []
    for data_file in site.get("data_files", []):
        rel = str(data_file.get("relative_path", "")).replace("\\", "/")
        content = data_file.get("content", "")
        match = _REVISIONS_DATA_RE.match(rel)
        if match:
            revisions[match.group(1)] = content
        elif rel == "data/areas-index.json":
            areas_data = json.loads(content)
        else:
            other_files.append(data_file)
    return revisions, areas_data, other_files


def _write_site_static_outputs(
    writer: WikiOutputWriter,
    site: Dict[str, Any],
    other_data_files: List[Dict[str, str]],
) -> None:
    """Write copied/binary assets and standard data files (excluding packed artifacts)."""
    os.makedirs(writer.output_dir, exist_ok=True)
    writer.generated_paths = set()
    for asset in site.get("assets", []):
        if "source_path" in asset:
            writer.copy_asset(asset["source_path"], asset["relative_path"])
        else:
            writer.write_bytes(asset["relative_path"], asset.get("content_bytes", b""))
    for data_file in other_data_files:
        writer.write_text(data_file["relative_path"], data_file["content"])


@contextmanager
def _defer_cycle_collection():
    # The packer's temporary DOMs have no parent links. Refcounting releases
    # them while we avoid repeatedly walking the much larger canonical DOM.
    enabled = gc.isenabled()
    if enabled:
        gc.disable()
    try:
        yield
    finally:
        if enabled:
            gc.enable()


_BK_ONLY_TEMPLATES = frozenset({
    "areas_index.html",
    "drops_index.html",
    "drop_sources.html",
    "affix_functions.html",
    "class_compact.html",
})


def _is_bk_only_route(output_path: str, template_name: str) -> bool:
    if template_name in _BK_ONLY_TEMPLATES:
        return True
    if template_name == "reference_table.html" and not output_path.startswith(("references/affixes/", "references/automagic/")):
        return True
    return False


def _register_primary_pages(packer, renderer, variant, site, *, capture_bk_only: Optional[Dict[str, Any]] = None):
    tpl_by_path = (
        {p["output_path"]: p["template_name"] for p in site["pages"]}
        if capture_bk_only is not None
        else {}
    )
    for path, page in renderer.render_packed_pages(site, primary=True):
        key = f"{variant}:{path}"
        if not isinstance(page, SlottedPage):
            raise TypeError(f"Expected SlottedPage for primary page {key!r}; HTML DOM alignment is removed")
        packer.set_primary_slots(key, page.html, page.values)
        if capture_bk_only is not None and _is_bk_only_route(path, tpl_by_path.get(path, "")):
            capture_bk_only[path] = page.values


def _register_locale_pages(packer, variant, locale, pages):
    for path, page in pages.items():
        key = f"{variant}:{path}"
        if not isinstance(page, SlottedPage):
            raise TypeError(f"Expected SlottedPage for secondary page {key!r} ({locale!r}); HTML DOM alignment is removed")
        _BUILD_STATS["slot_alignment_calls"] += 1
        packer.align_locale_slots(key, locale, page.values)


def _project_locale_sites(
    analyzed,
    locale: str,
    *,
    target_locales: List[str],
    output_dir: str,
    bt_compare: bool,
    is_primary: bool,
    multi_locale: bool,
):
    revision_slots = ("primary" if is_primary else "secondary") if multi_locale else None
    bk_cache: Dict[str, Any] = {}
    site = project_wiki_site(
        analyzed,
        baseline_key="retail",
        locale=locale,
        output_dir=output_dir,
        emit_shared_assets=is_primary,
        revision_slots=revision_slots,
        bk_cache=bk_cache,
    )
    bt_site = None
    if bt_compare:
        bt_site = project_wiki_site(
            analyzed,
            baseline_key="bt",
            locale=locale,
            output_dir=output_dir,
            asset_root_prefix="../",
            emit_shared_assets=False,
            revision_slots=revision_slots,
            bk_cache=bk_cache,
            skip_revisions=True,
        )
        add_comparison_links(site, bt_site)
        attach_locale_switch(bt_site, target_locales)
    attach_locale_switch(site, target_locales)
    return site, bt_site


def run(
    item_db_dir: Optional[str] = None,
    skill_tree_dir: str = "",
    output_dir: str = "",
    old_item_db_dir: Optional[str] = None,
    game_data_dir: Optional[str] = None,
    retail_data_dir: Optional[str] = None,
    layout_data_dir: Optional[str] = None,
    old_label: str = "Retail",
    new_label: str = "BKDiablo",
    mediawiki_output_dir: Optional[str] = None,
    bt_item_db_dir: Optional[str] = None,
    bt_data_dir: Optional[str] = None,
    locale: str = "enUS",
    locales: Optional[List[str]] = None,
    repo: Optional[D2Repository] = None,
    retail_repo: Optional[D2Repository] = None,
    bt_repo: Optional[D2Repository] = None,
    locale_workers: int = 1,
):
    if locale_workers < 1:
        raise ValueError("Locale worker count must be positive")
    if bt_item_db_dir and not bt_data_dir:
        raise ValueError("BT data path is required when BT item database path is provided")
    bt_compare = bool(bt_data_dir)
    if bt_compare:
        for path in [p for p in (bt_item_db_dir, bt_data_dir) if p]:
            if not os.path.isdir(path):
                raise ValueError(f"Missing BT comparison input: {path}")

    target_locales = parse_locales(locale, ",".join(locales)) if locales is not None else parse_locales(locale)
    multi_locale = len(target_locales) > 1
    primary_locale = target_locales[0]

    if repo is not None and not hasattr(repo, "with_locale") and getattr(repo, "locale", primary_locale) != primary_locale:
        analysis_primary_locale = getattr(repo, "locale", primary_locale) or primary_locale
    else:
        analysis_primary_locale = primary_locale

    started_analysis = time.perf_counter()
    analyzed = analyze_wiki_build(
        item_db_dir=item_db_dir or "",
        skill_tree_dir=skill_tree_dir or "",
        output_dir=output_dir or "",
        old_item_db_dir=old_item_db_dir or "",
        old_label=old_label,
        new_label=new_label,
        game_data_dir=game_data_dir,
        retail_data_dir=retail_data_dir,
        layout_data_dir=layout_data_dir,
        primary_locale=analysis_primary_locale,
        repo=repo,
        retail_repo=retail_repo,
        bt_repo=bt_repo,
        bt_data_dir=bt_data_dir,
        bt_item_db_dir=bt_item_db_dir or "",
        bt_old_label="BTDiablo",
        emit_shared_assets=True,
    )
    for key, val in analyzed.counters.as_dict().items():
        _BUILD_STATS[key] += val
    print(f"Analyzed canonical wiki dataset in {time.perf_counter() - started_analysis:.1f}s", flush=True)

    renderer = HtmlWikiRenderer()

    if not multi_locale:
        site, bt_site = _project_locale_sites(
            analyzed,
            primary_locale,
            target_locales=target_locales,
            output_dir=output_dir,
            bt_compare=bt_compare,
            is_primary=True,
            multi_locale=False,
        )
        preserved = ["compare-bt"] if bt_compare else []
        bt_output = os.path.join(output_dir, "compare-bt") if bt_compare else None

        if bt_compare and bt_site is not None and bt_output is not None:
            WikiPublisher(output_dir).publish(site, renderer, preserved_prefixes=preserved)
            WikiPublisher(bt_output).publish(bt_site, renderer)
            _BUILD_STATS["primary_html_renders"] += 2
        else:
            WikiPublisher(output_dir).publish(site, renderer, preserved_prefixes=preserved)
            _BUILD_STATS["primary_html_renders"] += 1

        if mediawiki_output_dir and site is not None:
            MediaWikiPublisher(mediawiki_output_dir).publish(site)
            print(f"Generated MediaWiki pages in {mediawiki_output_dir}")

        clear_highlight_cache()
        print(f"Generated wiki pages in {output_dir} (locales: {primary_locale})")
        return

    pack_builder = LocalePackBuilder(primary_locale, target_locales)
    retail_writer = WikiOutputWriter(output_dir)
    bt_output = os.path.join(output_dir, "compare-bt") if bt_compare else None
    bt_writer = WikiOutputWriter(bt_output) if bt_output is not None else None

    started = time.perf_counter()
    print(f"Building canonical wiki locale {primary_locale}", flush=True)
    site, bt_site = _project_locale_sites(
        analyzed,
        primary_locale,
        target_locales=target_locales,
        output_dir=output_dir,
        bt_compare=bt_compare,
        is_primary=True,
        multi_locale=True,
    )

    loc_translator = WikiTranslator(primary_locale, resolved_strings=site.get("ui_strings") or None)
    pack_builder.register_ui_catalog(primary_locale, loc_translator.js_catalog(new_label, old_label))

    revisions, areas, other_data_files = _split_special_data_files(site)
    _write_site_static_outputs(retail_writer, site, other_data_files)
    if revisions:
        pack_builder.set_primary_revisions(revisions)
    if areas is not None:
        pack_builder.set_primary_areas("retail", areas)
    retail_primary_vals: Dict[str, Any] = {} if bt_compare else {}
    primary_paths = frozenset(page["output_path"] for page in site["pages"])
    _register_primary_pages(
        pack_builder,
        renderer,
        "retail",
        site,
        capture_bk_only=(retail_primary_vals if bt_compare else None),
    )
    _BUILD_STATS["primary_html_renders"] += 1

    bt_primary_paths = frozenset()
    reusable_bt_paths = frozenset()
    if bt_site is not None and bt_writer is not None:
        bt_revisions, bt_areas, bt_other_files = _split_special_data_files(bt_site)
        _write_site_static_outputs(bt_writer, bt_site, bt_other_files)
        if bt_revisions and not revisions:
            pack_builder.set_primary_revisions(bt_revisions)
            revisions = bt_revisions
        if bt_areas is not None:
            pack_builder.set_primary_areas("bt", bt_areas)
        bt_primary_vals: Dict[str, Any] = {}
        bt_primary_paths = frozenset(page["output_path"] for page in bt_site["pages"])
        _register_primary_pages(pack_builder, renderer, "bt", bt_site, capture_bk_only=bt_primary_vals)
        reusable_bt_paths = frozenset(
            p for p, vals in retail_primary_vals.items() if p in bt_primary_vals and vals == bt_primary_vals[p]
        )
        _BUILD_STATS["primary_html_renders"] += 1
        del bt_revisions, bt_areas, bt_other_files, bt_primary_vals
    del retail_primary_vals

    if mediawiki_output_dir:
        MediaWikiPublisher(mediawiki_output_dir).publish(site)
        print(f"Generated MediaWiki pages in {mediawiki_output_dir}")
    primary_has_revisions = bool(revisions)
    del site, bt_site, revisions, areas, other_data_files
    clear_highlight_cache()
    gc.collect()
    print(f"Completed canonical wiki locale {primary_locale} in {time.perf_counter() - started:.1f}s", flush=True)

    for loc in target_locales[1:]:
        started = time.perf_counter()
        sec_site, sec_bt_site = _project_locale_sites(
            analyzed,
            loc,
            target_locales=target_locales,
            output_dir=output_dir,
            bt_compare=bt_compare,
            is_primary=False,
            multi_locale=True,
        )
        sec_revisions_pre = sec_site.pop("secondary_revisions", None)
        sec_revisions, sec_areas, _ = _split_special_data_files(sec_site)
        if sec_revisions_pre is not None:
            sec_revisions = sec_revisions_pre
        sec_bt_revisions_pre = sec_bt_site.pop("secondary_revisions", None) if sec_bt_site is not None else None
        sec_bt_revisions, sec_bt_areas, _ = (
            _split_special_data_files(sec_bt_site) if sec_bt_site is not None else ({}, None, [])
        )
        if sec_bt_revisions_pre is not None:
            sec_bt_revisions = sec_bt_revisions_pre
        retail_pages = dict(renderer.render_packed_pages(sec_site, primary=False))
        if sec_bt_site is not None:
            bt_pages = dict(
                renderer.render_packed_pages(sec_bt_site, primary=False, skip_paths=reusable_bt_paths)
            )
            for p in reusable_bt_paths:
                if p in retail_pages:
                    bt_pages[p] = retail_pages[p]
        else:
            bt_pages = None

        for label, canonical, translated in (
            ("Retail", primary_paths, retail_pages),
            ("BT", bt_primary_paths, bt_pages),
        ):
            if translated is not None and canonical != translated.keys():
                missing = sorted(canonical - translated.keys())
                extra = sorted(translated.keys() - canonical)
                raise ValueError(f"{label} page path mismatch for '{loc}': missing={missing[:5]}, extra={extra[:5]}")

        loc_translator = WikiTranslator(loc, resolved_strings=sec_site.get("ui_strings") or None)
        pack_builder.register_ui_catalog(loc, loc_translator.js_catalog(new_label, old_label))
        with _defer_cycle_collection():
            if sec_revisions or primary_has_revisions:
                rev_slots, rev_html = pack_builder.align_locale_revisions(
                    loc, sec_revisions or sec_bt_revisions,
                )
                _BUILD_STATS["revision_slot_alignment_calls"] += rev_slots
                _BUILD_STATS["revision_html_alignment_calls"] += rev_html
            if sec_areas is not None:
                pack_builder.align_locale_areas("retail", loc, sec_areas)
            _BUILD_STATS["route_render_calls"] += 1
            _register_locale_pages(pack_builder, "retail", loc, retail_pages)

            if bt_pages is not None:
                if sec_bt_areas is not None:
                    pack_builder.align_locale_areas("bt", loc, sec_bt_areas)
                _BUILD_STATS["route_render_calls"] += 1
                _register_locale_pages(pack_builder, "bt", loc, bt_pages)

        del sec_site, sec_bt_site, retail_pages, bt_pages, sec_revisions, sec_areas, sec_bt_revisions, sec_bt_areas
        clear_highlight_cache()
        print(f"Aligned wiki locale {loc} in {time.perf_counter() - started:.1f}s", flush=True)

    started = time.perf_counter()
    packed = pack_builder.finalize()
    print(f"Packed {len(target_locales)} wiki locales in {time.perf_counter() - started:.1f}s", flush=True)
    for page_key, html_str in packed["pages"].items():
        if page_key.startswith("retail:"):
            retail_writer.write_text(page_key[7:], html_str)
        elif page_key.startswith("bt:") and bt_writer is not None:
            bt_writer.write_text(page_key[3:], html_str)

    for variant_key, areas_json in packed["areas"].items():
        if variant_key == "retail":
            retail_writer.write_text("data/areas-index.json", areas_json)
        elif variant_key == "bt" and bt_writer is not None:
            bt_writer.write_text("data/areas-index.json", areas_json)

    for rev_fn, rev_json in packed["revisions"].items():
        retail_writer.write_text(f"assets/item-revisions/{rev_fn}", rev_json)

    for pack_fn, pack_json in packed["locale_packs"].items():
        retail_writer.write_text(f"assets/locales/{pack_fn}", pack_json)

    if bt_writer is not None:
        bt_writer.remove_stale_files()
    retail_writer.remove_stale_files(preserved_prefixes=["compare-bt"] if bt_compare else None)

    print(
        f"Generated canonical wiki pages in {output_dir} "
        f"(locales: {', '.join(target_locales)}; {packed['string_count']} packed strings)"
    )

def add_comparison_links(retail_site, bt_site):
    """Link counterpart pages relative to each baseline's own site root."""
    for site, other, is_bt in ((retail_site, bt_site, False), (bt_site, retail_site, True)):
        other_paths = {page["output_path"] for page in other["pages"]}
        for page in site["pages"]:
            path = page["output_path"]
            root = WikiRoutes.site_root_for_output_path(path)
            target = path if path in other_paths else "index.html"
            page["payload"]["comparison_switch"] = {
                "active": "bt" if is_bt else "retail",
                "retail": root + ("../" + target if is_bt else path),
                "bt": root + (path if is_bt else "compare-bt/" + target),
            }


def attach_locale_switch(
    site: Dict[str, Any],
    target_locales: List[str],
    active_locale: Optional[str] = None,
) -> None:
    """Attach canonical query-param language switcher options to every page in site."""
    if len(target_locales) <= 1:
        return
    active = active_locale or target_locales[0]
    options = [
        {
            "locale": target_loc,
            "html_lang": locale_to_html_lang(target_loc),
            "label": locale_display_name(target_loc),
            "href": f"?lang={target_loc}",
            "active": target_loc == active,
        }
        for target_loc in target_locales
    ]
    for page in site.get("pages", []):
        page.setdefault("payload", {})["locale_switch"] = {
            "active": active,
            "options": [dict(opt) for opt in options],
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a static HTML/CSS/JS wiki site from game data repositories.")
    parser.add_argument("--item-db", default="", help="Optional legacy path to structured BK item database JSON exports")
    parser.add_argument("--old-item-db", default="", help="Optional legacy path to structured comparison item database JSON exports")
    parser.add_argument("--skill-trees", default="../output/skill_trees", help="Legacy compatibility argument; skills now come directly from game data")
    parser.add_argument("--game-data", default="../mods/BKDiablo/bkdiablo.mpq", help="Path to the BK game data root")
    parser.add_argument("--retail-data", default="../data/retail", help="Path to the Retail game data root")
    parser.add_argument(
        "--layout-data",
        default="",
        help="Optional path to a data root or global/tiles folder for DS1 layout files (defaults to D2R_LAYOUT_DATA_DIR or D2R_DATA_DIR env var if set)",
    )
    parser.add_argument("--out", default="../output/wiki", help="Output directory for generated wiki pages")
    parser.add_argument("--mediawiki-out", default="", help="Optional output directory for generated MediaWiki wikitext files")
    parser.add_argument("--old-label", default="Retail", help="Display label for the comparison source")
    parser.add_argument("--new-label", default="BKDiablo", help="Display label for the current export")
    parser.add_argument("--compare-bt", action="store_true", help="Build Retail and BTDiablo comparisons with a site-wide switch")
    parser.add_argument("--bt-item-db", default="", help="Optional legacy path to structured BT item database JSON exports")
    parser.add_argument("--bt-data", default="../mods/BTDiablo/btdiablo.mpq")
    parser.add_argument("--locale", default="enUS", help="Target string locale code (e.g. enUS, deDE, koKR)")
    parser.add_argument("--locale-workers", type=int, default=1, help="Processes for rendering secondary wiki locales")
    parser.add_argument(
        "--locales",
        default="",
        help="Comma-separated locale codes to build, or 'all' for all D2R locales (builds single canonical site + static locale packs). Overrides --locale when set.",
    )
    args = parser.parse_args()

    script_dir = os.path.dirname(os.path.abspath(__file__))
    scripts_root = os.path.dirname(script_dir)
    item_db_dir = os.path.normpath(os.path.join(scripts_root, args.item_db)) if args.item_db else None
    old_item_db_dir = os.path.normpath(os.path.join(scripts_root, args.old_item_db)) if args.old_item_db else None
    skill_tree_dir = os.path.normpath(os.path.join(scripts_root, args.skill_trees))
    game_data_dir = os.path.normpath(os.path.join(scripts_root, args.game_data))
    retail_data_dir = os.path.normpath(os.path.join(scripts_root, args.retail_data))
    env_layout_data = os.environ.get("D2R_LAYOUT_DATA_DIR", "").strip() or os.environ.get("D2R_DATA_DIR", "").strip()
    layout_data_dir = (
        os.path.normpath(os.path.join(scripts_root, args.layout_data))
        if args.layout_data
        else (os.path.normpath(env_layout_data) if env_layout_data else None)
    )
    output_dir = os.path.normpath(os.path.join(scripts_root, args.out))
    mediawiki_output_dir = os.path.normpath(os.path.join(scripts_root, args.mediawiki_out)) if args.mediawiki_out else None
    target_locales = parse_locales(args.locale, args.locales)

    run(
        item_db_dir,
        skill_tree_dir,
        output_dir,
        old_item_db_dir=old_item_db_dir,
        game_data_dir=game_data_dir,
        retail_data_dir=retail_data_dir,
        layout_data_dir=layout_data_dir,
        old_label=args.old_label,
        new_label=args.new_label,
        mediawiki_output_dir=mediawiki_output_dir,
        bt_item_db_dir=os.path.normpath(os.path.join(scripts_root, args.bt_item_db)) if (args.compare_bt and args.bt_item_db) else None,
        bt_data_dir=os.path.normpath(os.path.join(scripts_root, args.bt_data)) if args.compare_bt else None,
        locale=target_locales[0],
        locales=target_locales,
        locale_workers=args.locale_workers,
    )


if __name__ == "__main__":
    main()

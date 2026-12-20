import argparse
import gc
import json
import os
import re
import time
import warnings
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from d2lib.repository import D2Repository, locale_to_html_lang
from d2lib.wiki import MediaWikiPublisher, WikiGenerator
from d2lib.wiki.builders import REPO_ROOT as WIKI_REPO_ROOT
from d2lib.wiki.generator import DEFAULT_GAME_DATA_DIR
from d2lib.wiki.i18n import ALL_D2R_LOCALES, WikiTranslator, locale_display_name
from d2lib.wiki.locale_packs import LocalePackBuilder
from d2lib.wiki.locale_slots import SlottedPage
from d2lib.wiki.renderers import HtmlWikiRenderer, WikiOutputWriter, WikiPublisher, clear_highlight_cache
from d2lib.wiki.routes import WikiRoutes

_REVISIONS_DATA_RE = re.compile(r"^data/item-revisions/[^/]+/([^/]+)$")
_DOMAIN_STRINGS_RE = re.compile(r"^assets/locales/([^/]+)/[^/]+\.json$")
_LOCALE_BY_CASEFOLD = {code.casefold(): code for code in ALL_D2R_LOCALES}


class _RenderedLocale(NamedTuple):
    ui_strings: Optional[Dict[str, str]]
    domain_strings: Dict[str, Dict[str, str]]
    retail_revisions: Dict[str, str]
    retail_areas: Optional[List[Dict[str, Any]]]
    retail_pages: Dict[str, str | SlottedPage]
    bt_revisions: Dict[str, str]
    bt_areas: Optional[List[Dict[str, Any]]]
    bt_pages: Optional[Dict[str, str | SlottedPage]]


def _merge_domain_strings(
    site: Optional[Dict[str, Any]],
    bt_site: Optional[Dict[str, Any]],
) -> Dict[str, Dict[str, str]]:
    merged_by_domain: Dict[str, Dict[str, str]] = {}
    for source in (bt_site, site):
        if not source:
            continue
        for domain_name, strings_map in (source.get("domain_strings") or {}).items():
            target = merged_by_domain.setdefault(str(domain_name), {})
            for key, value in (strings_map or {}).items():
                clean_key = str(key or "").strip()
                clean_val = str(value or "")
                if clean_key and (clean_key not in target or (clean_val and clean_val != clean_key)):
                    target[clean_key] = clean_val
    return merged_by_domain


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
        elif _DOMAIN_STRINGS_RE.match(rel):
            continue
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


def _build_generator_args(settings: Dict[str, Any], locale: str, *, emit_shared_assets: Optional[bool] = None):
    localized = dict(settings, locale=locale)
    if emit_shared_assets is not None:
        localized["emit_shared_assets"] = emit_shared_assets
    for key in ("repo", "retail_repo"):
        supplied = localized[key]
        if supplied is not None and getattr(supplied, "locale", locale) != locale:
            localized[key] = supplied.with_locale(locale) if hasattr(supplied, "with_locale") else None
    item_db = localized.pop("item_db_dir")
    skill_trees = localized.pop("skill_tree_dir")
    output = localized.pop("output_dir")
    return item_db, skill_trees, output, localized


def _attach_shared_bt_repo(primary_locale: str, options: Dict[str, Any], bt_options: Optional[Dict[str, Any]]):
    if bt_options is None:
        return options, bt_options
    repo = options["repo"]
    if repo is None or getattr(repo, "locale", primary_locale) != primary_locale:
        repo = D2Repository(options["game_data_dir"] or DEFAULT_GAME_DATA_DIR, locale=primary_locale)
    revisions: Dict[str, Any] = {}
    return (
        dict(options, repo=repo, shared_revisions=revisions),
        dict(bt_options, repo=repo, shared_revisions=revisions),
    )


def _build_canonical_sites(primary_locale, *, locales, options, bt_options):
    options, bt_options = _attach_shared_bt_repo(primary_locale, options, bt_options)

    def build(settings, *, emit_shared_assets: bool):
        item_db, skill_trees, output, localized = _build_generator_args(
            settings, primary_locale, emit_shared_assets=emit_shared_assets,
        )
        return WikiGenerator(item_db, skill_trees, output, **localized).build_canonical()

    site, canonical = build(options, emit_shared_assets=True)
    bt_site, bt_canonical = (
        build(bt_options, emit_shared_assets=False) if bt_options is not None else (None, None)
    )
    if bt_site is not None:
        add_comparison_links(site, bt_site)
        attach_locale_switch(bt_site, locales)
    attach_locale_switch(site, locales)
    return site, canonical, bt_site, bt_canonical


def _build_locale_overlay_sites(
    locale,
    *,
    locales,
    options,
    bt_options,
    canonical,
    bt_canonical,
):
    bk_repo = (
        canonical.repo_primary.with_locale(locale)
        if hasattr(canonical.repo_primary, "with_locale")
        else None
    )
    retail_repo = (
        canonical.retail_repo_primary.with_locale(locale)
        if canonical.retail_repo_primary is not None and hasattr(canonical.retail_repo_primary, "with_locale")
        else None
    )
    revisions = {} if bt_options is not None else None
    local_options = dict(options, repo=bk_repo, retail_repo=retail_repo, shared_revisions=revisions)

    item_db, skill_trees, output, localized = _build_generator_args(
        local_options, locale, emit_shared_assets=False,
    )
    site = WikiGenerator(item_db, skill_trees, output, **localized).build_locale_overlay(canonical)

    bt_site = None
    if bt_options is not None and bt_canonical is not None:
        bt_retail_repo = (
            bt_canonical.retail_repo_primary.with_locale(locale)
            if bt_canonical.retail_repo_primary is not None and hasattr(bt_canonical.retail_repo_primary, "with_locale")
            else None
        )
        local_bt_options = dict(
            bt_options, repo=bk_repo, retail_repo=bt_retail_repo, shared_revisions=revisions,
        )
        b_item_db, b_skill_trees, b_output, b_localized = _build_generator_args(
            local_bt_options, locale, emit_shared_assets=False,
        )
        bt_site = WikiGenerator(b_item_db, b_skill_trees, b_output, **b_localized).build_locale_overlay(bt_canonical)
        add_comparison_links(site, bt_site)
        attach_locale_switch(bt_site, locales)

    attach_locale_switch(site, locales)
    return site, bt_site


def _render_secondary_locale(build, locale) -> _RenderedLocale:
    started = time.perf_counter()
    site, bt_site = build(locale)
    renderer = HtmlWikiRenderer()
    revisions, areas, _ = _split_special_data_files(site)
    bt_revisions, bt_areas, _ = _split_special_data_files(bt_site) if bt_site is not None else ({}, None, [])
    result = _RenderedLocale(
        site.get("ui_strings"),
        _merge_domain_strings(site, bt_site),
        revisions,
        areas,
        dict(renderer.render_packed_pages(site, primary=False)),
        bt_revisions if not revisions else {},
        bt_areas,
        dict(renderer.render_packed_pages(bt_site, primary=False)) if bt_site is not None else None,
    )
    print(f"Rendered wiki locale {locale} in {time.perf_counter() - started:.1f}s", flush=True)
    return result


@contextmanager
def _render_secondary_locales(build, locales, workers):
    if workers == 1 or len(locales) <= 1:
        yield ((locale, _render_secondary_locale(build, locale)) for locale in locales)
        return

    # Bound the number of rendered locale overlays in memory and consume them in
    # the requested order, which determines how DOM differences are combined.
    worker_count = min(workers, len(locales))
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        remaining = iter(locales[worker_count:])
        pending = deque(
            (locale, executor.submit(_render_secondary_locale, build, locale))
            for locale in locales[:worker_count]
        )

        def completed_locales():
            while pending:
                locale, future = pending.popleft()
                result = future.result()
                next_locale = next(remaining, None)
                if next_locale is not None:
                    pending.append((next_locale, executor.submit(_render_secondary_locale, build, next_locale)))
                yield locale, result

        yield completed_locales()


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


def _register_primary_pages(packer, renderer, variant, site):
    for path, page in renderer.render_packed_pages(site, primary=True):
        key = f"{variant}:{path}"
        if isinstance(page, SlottedPage):
            packer.set_primary_slots(key, page.html, page.values)
        else:
            packer.set_primary_html(key, page)


def _register_locale_pages(packer, variant, locale, pages):
    for path, page in pages.items():
        key = f"{variant}:{path}"
        if isinstance(page, SlottedPage):
            packer.align_locale_slots(key, locale, page.values)
        else:
            packer.align_locale_html(key, locale, page)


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

    options = dict(
        item_db_dir=item_db_dir, skill_tree_dir=skill_tree_dir, output_dir=output_dir,
        old_item_db_dir=old_item_db_dir, old_label=old_label, new_label=new_label,
        game_data_dir=game_data_dir, retail_data_dir=retail_data_dir, layout_data_dir=layout_data_dir,
        repo=repo, retail_repo=retail_repo,
    )
    bt_layout_data_dir = layout_data_dir or retail_data_dir or os.path.join(WIKI_REPO_ROOT, "data", "retail")
    bt_options = dict(
        options, old_item_db_dir=bt_item_db_dir, old_label="BTDiablo",
        retail_data_dir=bt_data_dir, layout_data_dir=bt_layout_data_dir,
        retail_repo=bt_repo, asset_root_prefix="../", emit_shared_assets=False,
    ) if bt_compare else None

    if not multi_locale:
        primary_loc = target_locales[0]
        single_options, single_bt_options = _attach_shared_bt_repo(primary_loc, options, bt_options)

        def build_single(settings, *, emit_shared_assets: bool):
            item_db, skill_trees, output, localized = _build_generator_args(
                settings, primary_loc, emit_shared_assets=emit_shared_assets,
            )
            return WikiGenerator(item_db, skill_trees, output, **localized).build_site()

        site = build_single(single_options, emit_shared_assets=True)
        bt_site = build_single(single_bt_options, emit_shared_assets=False) if single_bt_options is not None else None
        if bt_site is not None:
            add_comparison_links(site, bt_site)
            attach_locale_switch(bt_site, target_locales)
        attach_locale_switch(site, target_locales)
        preserved = ["compare-bt"] if bt_compare else []
        bt_output = os.path.join(output_dir, "compare-bt") if bt_compare else None

        renderer = HtmlWikiRenderer()
        if bt_compare and bt_site is not None and bt_output is not None:
            merged_domains = _merge_domain_strings(site, bt_site)
            if merged_domains and isinstance(site.get("data_files"), list):
                replaced_paths = {
                    f"assets/locales/{domain_name}/{primary_loc}.json": json.dumps(strings_map, ensure_ascii=False)
                    for domain_name, strings_map in merged_domains.items()
                }
                site["data_files"] = [
                    df for df in site["data_files"] if df.get("relative_path") not in replaced_paths
                ]
                for rel_path, serialized in replaced_paths.items():
                    site["data_files"].append({"relative_path": rel_path, "content": serialized})
            WikiPublisher(output_dir).publish(site, renderer, preserved_prefixes=preserved)
            WikiPublisher(bt_output).publish(bt_site, renderer)
        else:
            WikiPublisher(output_dir).publish(site, renderer, preserved_prefixes=preserved)

        if mediawiki_output_dir and site is not None:
            MediaWikiPublisher(mediawiki_output_dir).publish(site)
            print(f"Generated MediaWiki pages in {mediawiki_output_dir}")

        print(f"Generated wiki pages in {output_dir} (locales: {primary_loc})")
        return

    primary_locale = target_locales[0]
    pack_builder = LocalePackBuilder(primary_locale, target_locales)
    retail_writer = WikiOutputWriter(output_dir)
    bt_output = os.path.join(output_dir, "compare-bt") if bt_compare else None
    bt_writer = WikiOutputWriter(bt_output) if bt_output is not None else None

    started = time.perf_counter()
    print(f"Building canonical wiki locale {primary_locale}", flush=True)
    site, canonical, bt_site, bt_canonical = _build_canonical_sites(
        primary_locale, locales=target_locales, options=options, bt_options=bt_options,
    )
    secondary_locales = target_locales[1:]
    build_overlay = partial(
        _build_locale_overlay_sites,
        locales=target_locales,
        options=options,
        bt_options=bt_options,
        canonical=canonical,
        bt_canonical=bt_canonical,
    )
    with _render_secondary_locales(build_overlay, secondary_locales, locale_workers) as localized_sites:
        loc_translator = WikiTranslator(primary_locale, resolved_strings=site.get("ui_strings") or None)
        pack_builder.register_ui_catalog(primary_locale, loc_translator.js_catalog(new_label, old_label))

        renderer = HtmlWikiRenderer()
        revisions, areas, other_data_files = _split_special_data_files(site)
        _write_site_static_outputs(retail_writer, site, other_data_files)
        for domain_name, strings_map in _merge_domain_strings(site, bt_site).items():
            retail_writer.write_text(
                f"assets/locales/{domain_name}/{primary_locale}.json",
                json.dumps(strings_map, ensure_ascii=False),
            )
        if revisions:
            pack_builder.set_primary_revisions(revisions)
        if areas is not None:
            pack_builder.set_primary_areas("retail", areas)
        primary_paths = frozenset(page["output_path"] for page in site["pages"])
        _register_primary_pages(pack_builder, renderer, "retail", site)

        bt_primary_paths = frozenset()
        if bt_site is not None and bt_writer is not None:
            bt_revisions, bt_areas, bt_other_files = _split_special_data_files(bt_site)
            _write_site_static_outputs(bt_writer, bt_site, bt_other_files)
            if bt_revisions and not revisions:
                pack_builder.set_primary_revisions(bt_revisions)
                revisions = bt_revisions
            if bt_areas is not None:
                pack_builder.set_primary_areas("bt", bt_areas)
            bt_primary_paths = frozenset(page["output_path"] for page in bt_site["pages"])
            _register_primary_pages(pack_builder, renderer, "bt", bt_site)
            del bt_revisions, bt_areas, bt_other_files

        if mediawiki_output_dir:
            MediaWikiPublisher(mediawiki_output_dir).publish(site)
            print(f"Generated MediaWiki pages in {mediawiki_output_dir}")
        primary_has_revisions = bool(revisions)
        del site, bt_site, renderer, revisions, areas, other_data_files
        clear_highlight_cache()
        gc.collect()
        print(f"Completed canonical wiki locale {primary_locale} in {time.perf_counter() - started:.1f}s", flush=True)

        for loc, localized in localized_sites:
            started = time.perf_counter()
            for label, canon_paths, translated in (
                ("Retail", primary_paths, localized.retail_pages), ("BT", bt_primary_paths, localized.bt_pages)
            ):
                if translated is not None and canon_paths != translated.keys():
                    missing = sorted(canon_paths - translated.keys())
                    extra = sorted(translated.keys() - canon_paths)
                    raise ValueError(f"{label} page path mismatch for '{loc}': missing={missing[:5]}, extra={extra[:5]}")

            loc_translator = WikiTranslator(loc, resolved_strings=localized.ui_strings or None)
            pack_builder.register_ui_catalog(loc, loc_translator.js_catalog(new_label, old_label))
            for domain_name, strings_map in localized.domain_strings.items():
                retail_writer.write_text(
                    f"assets/locales/{domain_name}/{loc}.json",
                    json.dumps(strings_map, ensure_ascii=False),
                )
            with _defer_cycle_collection():
                if localized.retail_revisions or primary_has_revisions:
                    pack_builder.align_locale_revisions(loc, localized.retail_revisions or localized.bt_revisions)
                if localized.retail_areas is not None:
                    pack_builder.align_locale_areas("retail", loc, localized.retail_areas)
                _register_locale_pages(pack_builder, "retail", loc, localized.retail_pages)

                if localized.bt_pages is not None:
                    if localized.bt_areas is not None:
                        pack_builder.align_locale_areas("bt", loc, localized.bt_areas)
                    _register_locale_pages(pack_builder, "bt", loc, localized.bt_pages)

            del localized, translated
            print(f"Aligned wiki locale {loc} in {time.perf_counter() - started:.1f}s", flush=True)

    clear_highlight_cache()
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


def _resolve_cli_path(raw: Optional[str], default_rel: Optional[str], repo_root: str) -> Optional[str]:
    """Resolve an explicit CLI path against CWD, or fall back to a repo-root default."""
    if raw is not None and str(raw).strip():
        return os.path.normpath(os.path.abspath(str(raw).strip()))
    if default_rel:
        return os.path.normpath(os.path.join(repo_root, default_rel))
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a static HTML/CSS/JS wiki site from game data repositories.")
    parser.add_argument("--item-db", default=None, help="Optional legacy path to structured BK item database JSON exports")
    parser.add_argument("--old-item-db", default=None, help="Optional legacy path to structured comparison item database JSON exports")
    parser.add_argument("--skill-trees", default=None, help="Legacy compatibility argument; skills now come directly from game data (default: output/skill_trees)")
    parser.add_argument("--game-data", default=None, help="Path to the BK game data root (default: mods/BKDiablo/bkdiablo.mpq)")
    parser.add_argument("--retail-data", default=None, help="Path to the Retail game data root (default: data/retail)")
    parser.add_argument(
        "--layout-data",
        default=None,
        help="Optional path to a data root or global/tiles folder for DS1 layout files (defaults to D2R_LAYOUT_DATA_DIR or D2R_DATA_DIR env var if set)",
    )
    parser.add_argument("--out", default=None, help="Output directory for generated wiki pages (default: output/wiki)")
    parser.add_argument("--mediawiki-out", default=None, help="Optional output directory for generated MediaWiki wikitext files")
    parser.add_argument("--old-label", default="Retail", help="Display label for the comparison source")
    parser.add_argument("--new-label", default="BKDiablo", help="Display label for the current export")
    parser.add_argument("--compare-bt", action="store_true", help="Build Retail and BTDiablo comparisons with a site-wide switch")
    parser.add_argument("--bt-item-db", default=None, help="Optional legacy path to structured BT item database JSON exports")
    parser.add_argument("--bt-data", default=None, help="Path to the BTDiablo game data root (default: mods/BTDiablo/btdiablo.mpq)")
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
    repo_root = os.path.dirname(scripts_root)
    item_db_dir = _resolve_cli_path(args.item_db, None, repo_root)
    old_item_db_dir = _resolve_cli_path(args.old_item_db, None, repo_root)
    skill_tree_dir = _resolve_cli_path(args.skill_trees, "output/skill_trees", repo_root)
    game_data_dir = _resolve_cli_path(args.game_data, "mods/BKDiablo/bkdiablo.mpq", repo_root)
    retail_data_dir = _resolve_cli_path(args.retail_data, "data/retail", repo_root)
    env_layout_data = os.environ.get("D2R_LAYOUT_DATA_DIR", "").strip() or os.environ.get("D2R_DATA_DIR", "").strip()
    layout_data_dir = (
        _resolve_cli_path(args.layout_data, None, repo_root)
        if args.layout_data
        else (os.path.normpath(env_layout_data) if env_layout_data else None)
    )
    output_dir = _resolve_cli_path(args.out, "output/wiki", repo_root)
    mediawiki_output_dir = _resolve_cli_path(args.mediawiki_out, None, repo_root)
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
        bt_item_db_dir=_resolve_cli_path(args.bt_item_db, None, repo_root) if (args.compare_bt and args.bt_item_db) else None,
        bt_data_dir=_resolve_cli_path(args.bt_data, "mods/BTDiablo/btdiablo.mpq", repo_root) if args.compare_bt else None,
        locale=target_locales[0],
        locales=target_locales,
        locale_workers=args.locale_workers,
    )


if __name__ == "__main__":
    main()

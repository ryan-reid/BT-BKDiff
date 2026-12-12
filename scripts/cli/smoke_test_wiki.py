"""Built-site smoke verifier for wiki pipeline parity and pack contracts (wiki pipeline 6/6)."""

from __future__ import annotations

import argparse
import html.parser
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from d2lib.wiki.locale_packs import PACK_SCHEMA_VERSION

_HEX12_RE = re.compile(r"^[0-9a-f]{12}$")
_UNNORMALIZED_REV_RE = re.compile(r"data/item-revisions/[^/]+/")

RETAIL_REQUIRED_ROUTES: tuple[str, ...] = (
    "index.html",
    "items/index.html",
    "runewords/index.html",
    "sets/index.html",
    "bases/index.html",
    "areas/index.html",
    "recipes/index.html",
    "recipes/corruptions/index.html",
    "references/affixes/index.html",
    "references/affixes/cards/index.html",
    "references/automagic/index.html",
    "gems-runes/index.html",
    "bestiary/index.html",
    "classes/index.html",
)

COMPARISON_BAR_ROUTES: tuple[str, ...] = (
    "index.html",
    "items/index.html",
    "runewords/index.html",
    "sets/index.html",
    "bases/index.html",
    "areas/index.html",
    "recipes/index.html",
    "gems-runes/index.html",
    "bestiary/index.html",
    "classes/index.html",
)


class _SmokeHtmlParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.html_lang: str = ""
        self.body_attrs: Dict[str, str] = {}
        self.locale_options: List[str] = []
        self.comparison_links: List[str] = []
        self.revisions_paths: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.html_lang = attr_map.get("lang", "").strip()
        elif tag == "body":
            self.body_attrs = attr_map
        if "data-locale-option" in attr_map:
            self.locale_options.append(attr_map["data-locale-option"])
        if "data-comparison-link" in attr_map and attr_map.get("href"):
            self.comparison_links.append(attr_map["href"])
        if attr_map.get("data-revisions-path"):
            self.revisions_paths.append(attr_map["data-revisions-path"])


def _verify_pack_directory(locales_dir: Path, errors: List[str]) -> Dict[str, Any]:
    manifest_path = locales_dir / "manifest.json"
    if not manifest_path.is_file():
        errors.append(f"Missing locale manifest: {manifest_path}")
        return {}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Invalid manifest JSON {manifest_path}: {exc}")
        return {}

    if manifest.get("schema") != PACK_SCHEMA_VERSION:
        errors.append(f"Expected manifest schema {PACK_SCHEMA_VERSION}, got {manifest.get('schema')!r}")
    version = str(manifest.get("version") or "")
    if not _HEX12_RE.match(version):
        errors.append(f"Expected 12-char hex manifest version, got {version!r}")
    if not manifest.get("default"):
        errors.append("Manifest missing default locale")

    locales = manifest.get("locales")
    if not isinstance(locales, list) or not locales:
        errors.append("Manifest locales must be a non-empty list")
        return manifest

    for entry in locales:
        code = str((entry or {}).get("code") or "").strip()
        if not code:
            errors.append(f"Manifest locale entry missing code: {entry!r}")
            continue
        pack_path = locales_dir / f"{code}.json"
        if not pack_path.is_file():
            errors.append(f"Missing locale pack {pack_path}")
            continue
        try:
            pack_text = pack_path.read_text(encoding="utf-8")
            pack = json.loads(pack_text)
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid locale pack JSON {pack_path}: {exc}")
            continue
        if "\ue000wiki-locale-" in pack_text:
            errors.append(f"Unresolved slot marker in locale pack {pack_path}")
        if pack.get("schema") != PACK_SCHEMA_VERSION:
            errors.append(f"Pack {code}.json schema mismatch: {pack.get('schema')!r} != {PACK_SCHEMA_VERSION}")
        if str(pack.get("version") or "") != version:
            errors.append(f"Pack {code}.json version mismatch: {pack.get('version')!r} != {version!r}")
        if pack.get("locale") != code:
            errors.append(f"Pack {code}.json locale mismatch: {pack.get('locale')!r}")
        if not pack.get("html_lang"):
            errors.append(f"Pack {code}.json missing html_lang")
        if not isinstance(pack.get("ui"), dict):
            errors.append(f"Pack {code}.json ui must be an object")
        if not isinstance(pack.get("s"), dict):
            errors.append(f"Pack {code}.json s must be an object")
    return manifest


def _verify_tree(
    root: Path,
    tree_name: str,
    *,
    asset_root: Path,
    manifest: Dict[str, Any],
    routes: Sequence[str],
    check_comparison: bool,
    errors: List[str],
) -> tuple[int, int]:
    expected_locales = [str(item.get("code") or "") for item in manifest.get("locales", [])]
    expected_version = str(manifest.get("version") or "")
    expected_schema = str(manifest.get("schema") or "")

    checked_pages = 0
    seen_revisions: set[str] = set()

    for rel in routes:
        html_path = root / rel
        if not html_path.is_file():
            errors.append(f"[{tree_name}] Missing required route: {rel}")
            continue
        text = html_path.read_text(encoding="utf-8")
        if "\ue000wiki-locale-" in text:
            errors.append(f"[{tree_name}] Unresolved slot marker found in {rel}")
        if _UNNORMALIZED_REV_RE.search(text):
            errors.append(f"[{tree_name}] Unnormalized revision path found in {rel}")

        parser = _SmokeHtmlParser()
        parser.feed(text)
        checked_pages += 1

        if not parser.html_lang:
            errors.append(f"[{tree_name}] Missing <html lang> in {rel}")
        if manifest:
            if parser.body_attrs.get("data-locale-v") != expected_version:
                errors.append(
                    f"[{tree_name}] data-locale-v mismatch in {rel}: "
                    f"{parser.body_attrs.get('data-locale-v')!r} != {expected_version!r}"
                )
            if parser.body_attrs.get("data-locale-schema") != expected_schema:
                errors.append(
                    f"[{tree_name}] data-locale-schema mismatch in {rel}: "
                    f"{parser.body_attrs.get('data-locale-schema')!r} != {expected_schema!r}"
                )
        if len(expected_locales) > 1 and parser.locale_options != expected_locales:
            errors.append(
                f"[{tree_name}] Locale switcher options mismatch in {rel}: "
                f"{parser.locale_options!r} != {expected_locales!r}"
            )
        if check_comparison and rel in COMPARISON_BAR_ROUTES:
            if len(parser.comparison_links) < 2:
                errors.append(f"[{tree_name}] Expected comparison toggle links in {rel}, got {parser.comparison_links!r}")
            elif tree_name == "retail" and not any("compare-bt" in href for href in parser.comparison_links):
                errors.append(f"[{tree_name}] Missing compare-bt link in {rel}: {parser.comparison_links!r}")
            elif tree_name == "compare-bt" and not any(href.startswith("../") for href in parser.comparison_links):
                errors.append(f"[{tree_name}] Missing return link to retail in {rel}: {parser.comparison_links!r}")

        for rev_rel in parser.revisions_paths:
            seen_revisions.add(rev_rel)

    areas_path = root / "data" / "areas-index.json"
    if not areas_path.is_file():
        errors.append(f"[{tree_name}] Missing data/areas-index.json")
    else:
        areas_text = areas_path.read_text(encoding="utf-8")
        if "\ue000wiki-locale-" in areas_text:
            errors.append(f"[{tree_name}] Unresolved slot marker in data/areas-index.json")
        try:
            areas_json = json.loads(areas_text)
            if not isinstance(areas_json, list):
                errors.append(f"[{tree_name}] data/areas-index.json must be a JSON array")
        except json.JSONDecodeError as exc:
            errors.append(f"[{tree_name}] Invalid JSON in data/areas-index.json: {exc}")

    revisions_dir = asset_root / "assets" / "item-revisions"
    if revisions_dir.is_dir():
        for rev_file in sorted(revisions_dir.glob("*.json")):
            rel_rev = f"assets/item-revisions/{rev_file.name}"
            seen_revisions.add(rel_rev)

    checked_revisions = 0
    for rev_rel in sorted(seen_revisions):
        rev_path = asset_root / rev_rel
        if not rev_path.is_file():
            errors.append(f"[{tree_name}] Referenced revision JSON missing: {rev_rel}")
            continue
        rev_text = rev_path.read_text(encoding="utf-8")
        if "\ue000wiki-locale-" in rev_text:
            errors.append(f"[{tree_name}] Unresolved slot marker in {rev_rel}")
        try:
            payload = json.loads(rev_text)
        except json.JSONDecodeError as exc:
            errors.append(f"[{tree_name}] Invalid revision JSON {rev_rel}: {exc}")
            continue
        for rev in payload.get("revisions", []):
            if isinstance(rev, dict) and "slots" in rev:
                errors.append(f"[{tree_name}] Unstripped 'slots' field in published {rev_rel}")
                break
        checked_revisions += 1

    return checked_pages, checked_revisions


def verify_wiki_output(output_dir: str, *, require_bt: bool = False) -> Dict[str, Any]:
    """Verify built wiki routes, versioned packs, slot cleanup, and comparison baselines."""
    root = Path(output_dir)
    if not root.is_dir():
        raise AssertionError(f"Wiki output directory does not exist: {output_dir}")

    errors: List[str] = []
    manifest = _verify_pack_directory(root / "assets" / "locales", errors)

    bt_root = root / "compare-bt"
    has_bt = bt_root.is_dir()
    if require_bt and not has_bt:
        errors.append(f"Missing compare-bt output tree at {bt_root}")

    retail_pages, revisions_checked = _verify_tree(
        root,
        "retail",
        asset_root=root,
        manifest=manifest,
        routes=RETAIL_REQUIRED_ROUTES,
        check_comparison=has_bt,
        errors=errors,
    )
    bt_pages = 0
    if has_bt:
        bt_pages, _ = _verify_tree(
            bt_root,
            "compare-bt",
            asset_root=root,
            manifest=manifest,
            routes=RETAIL_REQUIRED_ROUTES,
            check_comparison=True,
            errors=errors,
        )

    if errors:
        summary = "\n".join(f" - {msg}" for msg in errors[:30])
        extra = f"\n ... and {len(errors) - 30} more" if len(errors) > 30 else ""
        raise AssertionError(f"Wiki smoke check failed ({len(errors)} issue(s)):\n{summary}{extra}")

    return {
        "manifest": manifest,
        "retail_pages": retail_pages,
        "bt_pages": bt_pages,
        "revisions_checked": revisions_checked,
        "has_bt": has_bt,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke-test built wiki output and locale packs.")
    parser.add_argument("output_dir", help="Path to generated wiki directory (e.g. output/wiki)")
    parser.add_argument("--require-bt", action="store_true", help="Fail if compare-bt output tree is missing")
    args = parser.parse_args(argv)
    try:
        result = verify_wiki_output(args.output_dir, require_bt=args.require_bt)
    except AssertionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    manifest = result["manifest"]
    print(
        f"Smoke test passed: {result['retail_pages']} retail routes, "
        f"{result['bt_pages']} bt routes, {len(manifest.get('locales', []))} packs "
        f"(schema={manifest.get('schema')}, version={manifest.get('version')}), "
        f"{result['revisions_checked']} revision files."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""AST-based architectural boundary enforcement and ratchet tests.

Enforces the strict 3-layer separation:
- Backend (``d2lib/data/``): TSV parsing & string lookup only.
- Business (``d2lib/domain/``): pure locale-neutral domain rules/math over DTOs.
- Presentation (``d2lib/wiki/``): rendering/UI only (ratcheted against legacy TSV reads).
"""

from __future__ import annotations

import ast
import pathlib
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS_D2LIB = REPO_ROOT / "scripts" / "d2lib"

#: Legacy presentation modules still touching raw TSVs; zero remaining in final architecture.
WIKI_EXCEL_TABLE_ALLOWLIST: frozenset[str] = frozenset()

#: Legacy presentation modules still touching raw_row dicts; shrink on each migrated slice.
WIKI_RAW_ROW_ALLOWLIST = frozenset({
    "comparison.py",
    "item_helpers.py",
})


def _imported_roots_and_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names.add(mod)
            if mod:
                names.add(mod.split(".")[0])
            for alias in node.names:
                names.add(alias.name)
    return names


def _all_identifiers(tree: ast.AST) -> set[str]:
    ids: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            ids.add(node.id)
        elif isinstance(node, ast.Attribute):
            ids.add(node.attr)
    return ids


class TestArchitectureBoundaries(unittest.TestCase):
    def test_backend_data_layer_has_no_business_or_presentation_imports(self):
        data_dir = SCRIPTS_D2LIB / "data"
        self.assertTrue(data_dir.is_dir(), "Expected Backend scripts/d2lib/data directory")
        forbidden_prefixes = ("d2lib.domain", "d2lib.services", "d2lib.wiki", "jinja2", "markupsafe", "html")

        for py_file in sorted(data_dir.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            imported = _imported_roots_and_names(tree)
            for mod in imported:
                for prefix in forbidden_prefixes:
                    self.assertFalse(
                        mod == prefix or mod.startswith(f"{prefix}."),
                        f"Backend file {py_file.name} imports forbidden module {mod!r}",
                    )

    def test_business_domain_layer_is_pure_and_locale_neutral(self):
        domain_dir = SCRIPTS_D2LIB / "domain"
        self.assertTrue(domain_dir.is_dir(), "Expected Business scripts/d2lib/domain directory")
        forbidden_modules = ("d2lib.services", "d2lib.wiki", "jinja2", "markupsafe", "html")
        forbidden_symbols = frozenset({
            "D2Repository",
            "get_excel_table",
            "resolve_localized_string",
            "get_string",
        })

        for py_file in sorted(domain_dir.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            imported = _imported_roots_and_names(tree)
            for mod in imported:
                for prefix in forbidden_modules:
                    self.assertFalse(
                        mod == prefix or mod.startswith(f"{prefix}."),
                        f"Business file {py_file.name} imports forbidden module {mod!r}",
                    )
            used_symbols = _all_identifiers(tree)
            overlap = sorted(forbidden_symbols & used_symbols)
            self.assertEqual([], overlap, f"Business file {py_file.name} references forbidden symbols: {overlap}")

            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                    arg_names = [a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)]
                    self.assertNotIn(
                        "locale",
                        arg_names,
                        f"Public Business function {py_file.name}:{node.name} must not accept 'locale'",
                    )

    def test_wiki_presentation_raw_tsv_ratchet(self):
        wiki_dir = SCRIPTS_D2LIB / "wiki"
        for py_file in sorted(wiki_dir.rglob("*.py")):
            text = py_file.read_text(encoding="utf-8")
            if "get_excel_table" in text:
                self.assertIn(
                    py_file.name,
                    WIKI_EXCEL_TABLE_ALLOWLIST,
                    f"Presentation file {py_file.relative_to(wiki_dir)} must not read raw TSVs via get_excel_table",
                )
            if "raw_row" in text:
                self.assertIn(
                    py_file.name,
                    WIKI_RAW_ROW_ALLOWLIST,
                    f"Presentation file {py_file.relative_to(wiki_dir)} must not inspect raw_row TSV dicts",
                )

    def test_active_wiki_generator_slices_never_import_legacy_comparison_or_item_helpers(self):
        wiki_dir = SCRIPTS_D2LIB / "wiki"
        checked = [wiki_dir / "generator.py", wiki_dir / "history.py", *sorted((wiki_dir / "slices").rglob("*.py"))]
        forbidden = ("d2lib.wiki.comparison", "d2lib.wiki.item_helpers")
        for py_file in checked:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            imported = _imported_roots_and_names(tree)
            for mod in imported:
                for bad in forbidden:
                    self.assertFalse(
                        mod == bad or mod.startswith(f"{bad}."),
                        f"Active wiki module {py_file.relative_to(wiki_dir)} imports legacy module {mod!r}",
                    )

    def test_services_never_import_wiki_or_markup(self):
        services_dir = SCRIPTS_D2LIB / "services"
        for py_file in sorted(services_dir.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            imported = _imported_roots_and_names(tree)
            for mod in imported:
                self.assertFalse(
                    mod == "d2lib.wiki" or mod.startswith("d2lib.wiki.") or mod == "markupsafe" or mod.startswith("markupsafe."),
                    f"Service file {py_file.name} imports forbidden presentation module {mod!r}",
                )
            self.assertNotIn("WikiTranslator", imported)
            self.assertNotIn("Markup", imported)

    def test_generator_contains_no_mercenary_parsing_or_math(self):
        wiki_dir = SCRIPTS_D2LIB / "wiki"
        checked_paths = [wiki_dir / "generator.py", *sorted((wiki_dir / "slices").glob("*.py"))]
        text = "\n".join(p.read_text(encoding="utf-8") for p in checked_paths)
        method_names: set[str] = set()
        for py_path in checked_paths:
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    for sub in node.body:
                        if isinstance(sub, ast.FunctionDef):
                            method_names.add(sub.name)
        for legacy in (
            "_load_mercenary_data",
            "_mercenary_stats_at_level",
            "_mercenary_row_meta",
            "_mercenary_repo_context",
            "_load_mechanics_summary",
            "_load_monster_groups",
            "_load_area_entries",
            "_write_area_index_data",
            "_load_drop_weight_groups",
            "_load_drop_source_data",
            "_drop_base_name_lookup",
            "_quality_drop_weight_groups",
            "_load_misc_groups",
            "_load_retail_misc_items",
            "_write_misc_pages",
            "_write_gems_runes_pages",
            "_load_base_item_families",
            "_load_retail_base_items",
            "_write_base_item_pages",
            "_analyze_items_from_repo",
            "_load_items",
            "_write_item_pages",
            "_write_runeword_index_page",
            "_write_set_index_page",
            "_write_item_index_data",
            "_drop_base_lookup",
            "_item_drop_info",
            "_sets_lookup",
            "_set_display_name",
            "_load_class_pages",
            "_load_reference_pages",
            "_core_raw_table_coverage",
        ):
            self.assertNotIn(legacy, method_names, f"Legacy logic {legacy} still lives in generator.py")
        self.assertNotIn("MechanicsAnalyzerService", text)
        self.assertNotIn("MonsterAnalyzerService", text)
        self.assertNotIn("AreaFarmingDataBuilder", text)
        self.assertNotIn("DropSourceAnalyzerService", text)
        self.assertNotIn("MiscAnalyzerService", text)
        self.assertNotIn("BaseItemAnalyzerService", text)
        self.assertNotIn("ItemAnalyzerService", text)
        self.assertNotIn("SkillComparisonService", text)
        self.assertNotIn("skill_card_context", text)
        self.assertNotIn("skill_classic_context", text)
        self.assertNotIn("gem_rune_comparison_context", text)
        self.assertNotIn("base_item_comparison_context", text)
        self.assertNotIn("item_comparison_context", text)
        self.assertNotIn("set_bonus_comparison", text)
        self.assertNotIn("rune_property_comparison_rows", text)
        self.assertNotIn('get_excel_table, "hireling"', text)
        self.assertNotIn('get_excel_table("hireling")', text)

    def test_all_top_level_templates_registered_in_direct_locale_templates(self):
        import sys
        scripts_dir = str(REPO_ROOT / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from d2lib.wiki.locale_slots import DIRECT_LOCALE_TEMPLATES

        partials_and_layouts = frozenset({
            "base.html",
            "components.html",
            "history.html",
            "history_revision.html",
            "item_index_cards.html",
            "affix_comparison.html",
            "affix_view_toggle.html",
        })
        templates_dir = SCRIPTS_D2LIB / "wiki_templates"
        all_templates = {p.name for p in templates_dir.glob("*.html")}
        unregistered = sorted(all_templates - partials_and_layouts - DIRECT_LOCALE_TEMPLATES)
        self.assertEqual(
            [],
            unregistered,
            f"Top-level templates missing from DIRECT_LOCALE_TEMPLATES: {unregistered}",
        )


if __name__ == "__main__":
    unittest.main()

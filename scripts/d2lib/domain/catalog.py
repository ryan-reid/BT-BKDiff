"""Pure, locale-neutral Business rules for Catalog (Home, Reports Index, Patch Notes).

Strict Business boundary: builds the canonical portal registry, entity summary counts,
report link descriptors, and patch-notes card descriptors into ``data/catalog.json``.
Zero ``D2Repository`` calls, zero ``locale`` parameters, zero HTML/UI strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Sequence, Tuple

SCHEMA_VERSION = 1

PORTAL_SPECS: Tuple[Tuple[str, str, str, str, Optional[str]], ...] = (
    ("items", "items/", "nav.items", "home.portal.items", "total_items"),
    ("runewords", "runewords/", "nav.runewords", "home.portal.runewords", "runeword"),
    ("sets", "sets/", "nav.sets", "home.portal.sets", "set"),
    ("bases", "bases/", "bases.heading", "home.portal.bases", "base_family_count"),
    ("recipes", "recipes/", "recipes.heading", "home.portal.recipes", "recipe_count"),
    ("areas", "areas/", "areas.page_title", "home.portal.areas", "area_count"),
    ("bestiary", "bestiary/", "nav.bestiary", "home.portal.bestiary", "monster_count"),
    ("classes", "classes/", "nav.skills", "home.portal.skills", None),
    ("gems_runes", "gems-runes/", "nav.gems_runes", "home.portal.gems", "gem_rune_count"),
    ("misc", "misc/", "nav.misc", "home.portal.misc", "misc_count"),
    ("mechanics", "mechanics/", "nav.mechanics", "home.portal.mechanics", None),
    ("mercenaries", "mercenaries/", "nav.mercenaries", "home.portal.mercenaries", None),
    ("drops", "drops/", "nav.drops", "home.portal.drops", "drop_weight_count"),
    ("references", "references/", "references.heading", "home.portal.references", "reference_count"),
)

PATCH_NOTES_CARDS: Tuple[Tuple[str, str, str, str, str], ...] = (
    ("items", "items/", "nav.items", "patch_notes.items_desc", "patch_notes.view_items"),
    ("recipes", "recipes/", "recipes.heading", "patch_notes.recipes_desc", "patch_notes.view_recipes"),
    ("mechanics", "mechanics/", "nav.mechanics", "patch_notes.mechanics_desc", "patch_notes.view_mechanics"),
    ("classes", "classes/", "patch_notes.classes_heading", "patch_notes.classes_desc", "patch_notes.view_classes"),
    ("bestiary", "bestiary/", "patch_notes.bestiary_heading", "patch_notes.bestiary_desc", "patch_notes.view_bestiary"),
    ("reports", "reports/", "patch_notes.reports_heading", "patch_notes.reports_desc", "patch_notes.view_reports"),
)


@dataclass(frozen=True)
class CatalogReport:
    """Complete locale-neutral Business report for wiki Catalog surfaces."""

    counts: Dict[str, int]
    portals: Tuple[Dict[str, Any], ...]
    report_groups: Tuple[Dict[str, Any], ...]
    patch_notes_cards: Tuple[Dict[str, str], ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "counts": dict(self.counts),
            "portals": list(self.portals),
            "report_groups": list(self.report_groups),
            "patch_notes_cards": list(self.patch_notes_cards),
        }


def build_catalog_report(
    counts: Mapping[str, Any],
    reports: Sequence[Mapping[str, Any]] = (),
) -> CatalogReport:
    """Build a locale-neutral ``CatalogReport`` from raw summary counts and report descriptors."""
    clean_counts = {
        "unique": int(counts.get("unique", 0) or 0),
        "set": int(counts.get("set", 0) or 0),
        "runeword": int(counts.get("runeword", 0) or 0),
        "total_items": int(counts.get("total_items", 0) or 0),
        "class_count": int(counts.get("class_count", 0) or 0),
        "area_count": int(counts.get("area_count", 0) or 0),
        "base_family_count": int(counts.get("base_family_count", 0) or 0),
        "recipe_count": int(counts.get("recipe_count", 0) or 0),
        "monster_count": int(counts.get("monster_count", 0) or 0),
        "misc_count": int(counts.get("misc_count", 0) or 0),
        "gem_rune_count": int(counts.get("gem_rune_count", 0) or 0),
        "drop_weight_count": int(counts.get("drop_weight_count", 0) or 0),
        "reference_count": int(counts.get("reference_count", 0) or 0),
    }
    clean_counts["unique_plus_set"] = clean_counts["unique"] + clean_counts["set"]

    portals = tuple(
        {
            "id": portal_id,
            "href": href,
            "title_key": title_key,
            "ui_prefix": ui_prefix,
            "count": clean_counts.get(count_key) if count_key else None,
        }
        for portal_id, href, title_key, ui_prefix, count_key in PORTAL_SPECS
    )

    by_comparison: Dict[str, list[Dict[str, Any]]] = {}
    for report in reports:
        comp = str(report.get("comparison") or "")
        by_comparison.setdefault(comp, []).append({
            "source_kind": str(report.get("source_kind") or ""),
            "source_dir": str(report.get("source_dir") or ""),
            "href": str(report.get("href") or ""),
            "comparison": comp,
        })

    report_groups = tuple(
        {
            "comparison": comp,
            "reports": by_comparison[comp],
        }
        for comp in ("BK vs Retail", "BK vs BT")
        if comp in by_comparison
    )

    patch_notes_cards = tuple(
        {
            "id": cid,
            "href": href,
            "title_key": title_key,
            "desc_key": desc_key,
            "cta_key": cta_key,
        }
        for cid, href, title_key, desc_key, cta_key in PATCH_NOTES_CARDS
    )

    return CatalogReport(
        counts=clean_counts,
        portals=portals,
        report_groups=report_groups,
        patch_notes_cards=patch_notes_cards,
    )

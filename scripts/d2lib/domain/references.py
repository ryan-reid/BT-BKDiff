"""Pure, locale-neutral Business rules for References, Affixes, and Raw Coverage.

Strict Business boundary: holds ``CORE_RAW_TABLE_COVERAGE``, normalizes reference
tables, affix-by-function groups, affix comparison cards, and raw table coverage
into locale-neutral ``ref:<sha1_12>`` keyed payloads -> ``data/references.json``.
Zero ``D2Repository`` calls, zero ``locale`` parameters, zero HTML/UI strings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha1
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.references import ReferencesTablesRecord

SCHEMA_VERSION = 1

AFFIX_FUNCTIONS_SLUG = "affixes-by-function"
AUTOMAGIC_FUNCTIONS_SLUG = "automagic-by-function"
FUNCTION_VIEW_SLUGS = (AFFIX_FUNCTIONS_SLUG, AUTOMAGIC_FUNCTIONS_SLUG)

CORE_RAW_TABLE_COVERAGE: Dict[str, str] = {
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
    "objpreset": "Areas and References",
    "overlay": "References",
    "properties": "Properties, Recipes, and Mechanics",
    "propertygroups": "Properties, Items, and Recipes",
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


@dataclass(frozen=True)
class ReferencesReport:
    """Complete locale-neutral Business report for References & Affixes."""

    summary: Dict[str, Any]
    index_entries: Tuple[Dict[str, Any], ...]
    coverage: Dict[str, Any]
    affixes_by_function: Dict[str, Any]
    affix_cards_pages: Dict[str, Dict[str, Any]]
    table_pages: Dict[str, Dict[str, Any]]
    string_keys: Tuple[str, ...]
    canonical_strings: Dict[str, str]
    automagic_by_function: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "summary": dict(self.summary),
            "index_entries": list(self.index_entries),
            "coverage": self.coverage,
            "affixes_by_function": self.affixes_by_function,
            "automagic_by_function": self.automagic_by_function,
            "affix_cards_pages": self.affix_cards_pages,
            "table_pages": self.table_pages,
        }


def _ref_key(canonical_text: str) -> str:
    clean = str(canonical_text or "")
    if not clean:
        return ""
    digest = sha1(clean.encode("utf-8")).hexdigest()[:12]
    return f"ref:{digest}"


def _record_pair(
    canon_text: Any,
    loc_text: Any,
    canon_strings: Dict[str, str],
    loc_strings: Optional[Dict[str, str]] = None,
) -> str:
    c_val = str(canon_text or "")
    if not c_val:
        return ""
    sk = _ref_key(c_val)
    canon_strings.setdefault(sk, c_val)
    if loc_strings is not None:
        l_val = str(loc_text or "")
        if sk not in loc_strings or (l_val and l_val != c_val):
            loc_strings[sk] = l_val or c_val
    return sk


def _normalize_affix_functions(
    canon_page: Optional[Mapping[str, Any]],
    loc_page: Optional[Mapping[str, Any]],
    canon_strings: Dict[str, str],
    loc_strings: Optional[Dict[str, str]] = None,
    slug: str = AFFIX_FUNCTIONS_SLUG,
) -> Dict[str, Any]:
    if not canon_page:
        return {"slug": slug, "item_types": [], "sections": [], "row_count": 0}

    loc_sections = {
        sec.get("anchor"): sec
        for sec in (loc_page.get("sections", ()) if loc_page else ())
        if isinstance(sec, Mapping)
    }
    item_type_map: Dict[str, str] = {}
    sections_out: List[Dict[str, Any]] = []
    for c_sec in canon_page.get("sections", ()) or ():
        anchor = str(c_sec.get("anchor", "") or "")
        l_sec = loc_sections.get(anchor, {})
        title_key = _record_pair(c_sec.get("title", ""), l_sec.get("title", ""), canon_strings, loc_strings)
        c_rows = c_sec.get("rows", ()) or ()
        l_rows = l_sec.get("rows", ()) or () if isinstance(l_sec, Mapping) else ()
        rows_out: List[Dict[str, Any]] = []
        for idx, c_row in enumerate(c_rows):
            l_row = l_rows[idx] if idx < len(l_rows) and isinstance(l_rows[idx], Mapping) else {}
            c_types = c_row.get("item_types", {}) or {}
            l_types = l_row.get("item_types", {}) or {}
            type_entries = []
            for code, c_label in c_types.items():
                l_label = l_types.get(code, c_label)
                label_key = _record_pair(c_label, l_label, canon_strings, loc_strings)
                item_type_map.setdefault(code, label_key)
                type_entries.append({"code": code, "label_key": label_key})
            c_ranges = c_row.get("roll_ranges", ()) or ()
            l_ranges = l_row.get("roll_ranges", ()) or ()
            range_keys = [
                _record_pair(
                    c_rng,
                    l_ranges[r_idx] if r_idx < len(l_ranges) else c_rng,
                    canon_strings,
                    loc_strings,
                )
                for r_idx, c_rng in enumerate(c_ranges)
            ]
            c_excludes = c_row.get("excludes", ()) or ()
            l_excludes = l_row.get("excludes", ()) or ()
            exclude_keys = [
                _record_pair(
                    c_ex,
                    l_excludes[e_idx] if e_idx < len(l_excludes) else c_ex,
                    canon_strings,
                    loc_strings,
                )
                for e_idx, c_ex in enumerate(c_excludes)
            ]
            rows_out.append({
                "level": c_row.get("level", ""),
                "roll_range_keys": range_keys,
                "name_key": _record_pair(c_row.get("name", ""), l_row.get("name", ""), canon_strings, loc_strings),
                "kind": str(c_row.get("kind", "") or ""),
                "can_roll_on_rares": bool(c_row.get("can_roll_on_rares")),
                "item_type_codes": [entry["code"] for entry in type_entries],
                "item_types": type_entries,
                "excludes_keys": exclude_keys,
            })
        sections_out.append({
            "anchor": anchor,
            "title_key": title_key,
            "row_count": len(rows_out),
            "rows": rows_out,
        })

    item_types_sorted = [
        {"code": code, "label_key": label_key}
        for code, label_key in sorted(
            item_type_map.items(),
            key=lambda kv: (canon_strings.get(kv[1], kv[0]).casefold(), kv[0]),
        )
    ]
    return {
        "slug": slug,
        "source_tables": list(canon_page.get("source_tables", ()) or ()),
        "row_count": sum(sec["row_count"] for sec in sections_out),
        "item_types": item_types_sorted,
        "sections": sections_out,
    }


def _normalize_affix_cards_page(
    slug: str,
    canon_bundle: Mapping[str, Any],
    loc_bundle: Optional[Mapping[str, Any]],
    canon_strings: Dict[str, str],
    loc_strings: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    canon_sections = canon_bundle.get("sections", ()) or ()
    loc_sections_by_table = {
        sec.get("table"): sec
        for sec in (loc_bundle.get("sections", ()) if loc_bundle else ())
        if isinstance(sec, Mapping)
    }
    sections_out: List[Dict[str, Any]] = []
    item_type_map: Dict[str, str] = {}

    for c_sec in canon_sections:
        table = str(c_sec.get("table", "") or "")
        l_sec = loc_sections_by_table.get(table, {})
        c_types = c_sec.get("item_types", {}) or {}
        l_types = l_sec.get("item_types", {}) or {}
        for code, c_label in c_types.items():
            l_label = l_types.get(code, c_label)
            item_type_map[code] = _record_pair(c_label, l_label, canon_strings, loc_strings)

        c_cards = c_sec.get("cards", ()) or ()
        l_cards = l_sec.get("cards", ()) or () if isinstance(l_sec, Mapping) else ()
        cards_out: List[Dict[str, Any]] = []
        for idx, c_card in enumerate(c_cards):
            l_card = l_cards[idx] if idx < len(l_cards) and isinstance(l_cards[idx], Mapping) else {}
            stat_rows = []
            c_stats = c_card.get("stat_rows", ()) or ()
            l_stats = l_card.get("stat_rows", ()) or ()
            for r_idx, c_row in enumerate(c_stats):
                l_row = l_stats[r_idx] if r_idx < len(l_stats) and isinstance(l_stats[r_idx], Mapping) else {}
                stat_rows.append({
                    "old_key": _record_pair(c_row.get("old", ""), l_row.get("old", ""), canon_strings, loc_strings),
                    "new_key": _record_pair(c_row.get("new", ""), l_row.get("new", ""), canon_strings, loc_strings),
                    "status": str(c_row.get("status", "same") or "same"),
                })

            prop_rows = []
            c_props = c_card.get("property_rows", ()) or ()
            l_props = l_card.get("property_rows", ()) or ()
            for p_idx, c_row in enumerate(c_props):
                l_row = l_props[p_idx] if p_idx < len(l_props) and isinstance(l_props[p_idx], Mapping) else {}
                prop_rows.append({
                    "old_key": _record_pair(c_row.get("old", ""), l_row.get("old", ""), canon_strings, loc_strings),
                    "new_key": _record_pair(c_row.get("new", ""), l_row.get("new", ""), canon_strings, loc_strings),
                    "status": str(c_row.get("status", "same") or "same"),
                })

            cards_out.append({
                "family": str(c_card.get("family", table) or table),
                "title_key": _record_pair(c_card.get("title", ""), l_card.get("title", ""), canon_strings, loc_strings),
                "status": str(c_card.get("status", "unchanged") or "unchanged"),
                "card_quality": str(c_card.get("card_quality", "magic") or "magic"),
                "item_type": str(c_card.get("item_type", "") or ""),
                "affix_spawnable": bool(c_card.get("affix_spawnable")),
                "rare_item_types": c_card.get("rare_item_types"),
                "stat_rows": stat_rows,
                "property_rows": prop_rows,
            })

        sections_out.append({
            "table": table,
            "title_key": _record_pair(c_sec.get("title", table), l_sec.get("title", table), canon_strings, loc_strings),
            "row_count": len(cards_out),
            "cards": cards_out,
        })

    item_types_sorted = [
        {"code": code, "label_key": label_key}
        for code, label_key in sorted(
            item_type_map.items(),
            key=lambda kv: (canon_strings.get(kv[1], kv[0]).casefold(), kv[0]),
        )
    ]
    return {
        "slug": slug,
        "source_tables": list(canon_bundle.get("source_tables", ()) or ()),
        "item_types": item_types_sorted,
        "sections": sections_out,
    }


def _normalize_table_page(
    canon_page: Mapping[str, Any],
    loc_page: Optional[Mapping[str, Any]],
    canon_strings: Dict[str, str],
    loc_strings: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    loc_sections = {
        sec.get("table"): sec
        for sec in (loc_page.get("sections", ()) if loc_page else ())
        if isinstance(sec, Mapping)
    }
    sections_out: List[Dict[str, Any]] = []
    for c_sec in canon_page.get("sections", ()) or ():
        table = str(c_sec.get("table", "") or "")
        l_sec = loc_sections.get(table, {})
        c_rows = c_sec.get("rows", ()) or ()
        l_rows = l_sec.get("rows", ()) or () if isinstance(l_sec, Mapping) else ()
        rows_out: List[Dict[str, Any]] = []
        for idx, c_row in enumerate(c_rows):
            l_row = l_rows[idx] if idx < len(l_rows) and isinstance(l_rows[idx], Mapping) else {}
            c_fields = c_row.get("fields", ()) or ()
            l_fields = l_row.get("fields", ()) or ()
            fields_out = []
            for f_idx, c_f in enumerate(c_fields):
                l_f = l_fields[f_idx] if f_idx < len(l_fields) and isinstance(l_fields[f_idx], Mapping) else {}
                fields_out.append({
                    "label_key": _record_pair(c_f.get("label", ""), l_f.get("label", ""), canon_strings, loc_strings),
                    "value_key": _record_pair(c_f.get("value", ""), l_f.get("value", ""), canon_strings, loc_strings),
                })

            c_props = c_row.get("properties", ()) or ()
            l_props = l_row.get("properties", ()) or ()
            props_out = []
            for p_idx, c_p in enumerate(c_props):
                l_p = l_props[p_idx] if p_idx < len(l_props) and isinstance(l_props[p_idx], Mapping) else {}
                props_out.append({
                    "code": str(c_p.get("code", "") or ""),
                    "text_key": _record_pair(c_p.get("text", ""), l_p.get("text", ""), canon_strings, loc_strings),
                })

            rows_out.append({
                "label_key": _record_pair(c_row.get("label", ""), l_row.get("label", ""), canon_strings, loc_strings),
                "fields": fields_out,
                "properties": props_out,
            })

        sections_out.append({
            "table": table,
            "title_key": _record_pair(c_sec.get("title", ""), l_sec.get("title", ""), canon_strings, loc_strings),
            "row_count": int(c_sec.get("row_count", len(rows_out)) or len(rows_out)),
            "rows": rows_out,
        })

    return {
        "slug": str(canon_page.get("slug", "") or ""),
        "source_tables": list(canon_page.get("source_tables", ()) or ()),
        "row_count": int(canon_page.get("row_count", sum(s["row_count"] for s in sections_out)) or 0),
        "sections": sections_out,
    }


def _normalize_coverage(
    coverage: Mapping[str, Any],
    canon_strings: Dict[str, str],
    loc_strings: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    rows_out = []
    for row in coverage.get("rows", ()) or ():
        cov_text = str(row.get("coverage", "") or "")
        status_text = str(row.get("status", "") or "")
        rows_out.append({
            "table": str(row.get("table", "") or ""),
            "row_count": int(row.get("row_count", 0) or 0),
            "coverage_key": _record_pair(cov_text, cov_text, canon_strings, loc_strings),
            "status_key": _record_pair(status_text, status_text, canon_strings, loc_strings),
        })
    cov_summary = coverage.get("summary", {}) if isinstance(coverage.get("summary"), Mapping) else {}
    total_tables = int(cov_summary.get("table_count", coverage.get("total_tables", len(rows_out))) or len(rows_out))
    mapped_tables = int(cov_summary.get("covered_count", coverage.get("mapped_tables", 0)) or 0)
    return {
        "total_tables": total_tables,
        "mapped_tables": mapped_tables,
        "rows": rows_out,
    }


def normalize_references_report(
    canon_pages: Sequence[Mapping[str, Any]],
    coverage: Mapping[str, Any],
    *,
    canon_affix_cards_by_slug: Optional[Mapping[str, Mapping[str, Any]]] = None,
    tables: Optional[ReferencesTablesRecord] = None,
) -> ReferencesReport:
    """Normalize canonical reference pages and affix comparisons into a ``ReferencesReport``."""
    canon_strings: Dict[str, str] = {}
    cards_bundles = canon_affix_cards_by_slug or {}

    index_entries: List[Dict[str, Any]] = []
    function_pages: Dict[str, Mapping[str, Any]] = {}
    table_pages: Dict[str, Dict[str, Any]] = {}

    for page in canon_pages:
        slug = str(page.get("slug", "") or "")
        if slug in FUNCTION_VIEW_SLUGS:
            function_pages[slug] = page
            continue
        title_key = _record_pair(page.get("title", ""), page.get("title", ""), canon_strings)
        desc_key = _record_pair(page.get("description", ""), page.get("description", ""), canon_strings)
        source_tables = list(page.get("source_tables", ()) or ())
        index_entries.append({
            "slug": slug,
            "title_key": title_key,
            "description_key": desc_key,
            "href": f"references/{slug}/",
            "row_count": int(page.get("row_count", 0) or 0),
            "source_tables": source_tables,
        })
        if slug not in cards_bundles:
            table_pages[slug] = _normalize_table_page(page, None, canon_strings)

    affixes_by_function = _normalize_affix_functions(function_pages.get(AFFIX_FUNCTIONS_SLUG), None, canon_strings)
    automagic_by_function = _normalize_affix_functions(
        function_pages.get(AUTOMAGIC_FUNCTIONS_SLUG), None, canon_strings, slug=AUTOMAGIC_FUNCTIONS_SLUG,
    )
    affix_cards_pages = {
        slug: _normalize_affix_cards_page(slug, bundle, None, canon_strings)
        for slug, bundle in sorted(cards_bundles.items())
    }
    norm_coverage = _normalize_coverage(coverage, canon_strings)

    summary = {
        "page_count": len(index_entries),
        "mapped_tables": norm_coverage["mapped_tables"],
        "total_tables": norm_coverage["total_tables"],
        "available_table_count": len(tables.available_tables) if tables is not None else norm_coverage["total_tables"],
        "affix_function_count": affixes_by_function["row_count"],
        "affix_card_count": sum(sec["row_count"] for sec in affix_cards_pages.get("affixes", {}).get("sections", ())),
        "automagic_card_count": sum(sec["row_count"] for sec in affix_cards_pages.get("automagic", {}).get("sections", ())),
    }

    return ReferencesReport(
        summary=summary,
        index_entries=tuple(index_entries),
        coverage=norm_coverage,
        affixes_by_function=affixes_by_function,
        automagic_by_function=automagic_by_function,
        affix_cards_pages=affix_cards_pages,
        table_pages=table_pages,
        string_keys=tuple(sorted(canon_strings)),
        canonical_strings=canon_strings,
    )


def align_reference_strings(
    canon_pages: Sequence[Mapping[str, Any]],
    loc_pages: Sequence[Mapping[str, Any]],
    coverage: Mapping[str, Any],
    *,
    canon_affix_cards_by_slug: Optional[Mapping[str, Mapping[str, Any]]] = None,
    loc_affix_cards_by_slug: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> Dict[str, str]:
    """Align localized reference and affix strings to canonical ``ref:<sha1_12>`` keys."""
    canon_strings: Dict[str, str] = {}
    loc_strings: Dict[str, str] = {}

    c_by_slug = {str(p.get("slug", "") or ""): p for p in canon_pages}
    l_by_slug = {str(p.get("slug", "") or ""): p for p in loc_pages}
    c_cards = canon_affix_cards_by_slug or {}
    l_cards = loc_affix_cards_by_slug or {}

    for page in canon_pages:
        slug = str(page.get("slug", "") or "")
        if slug in FUNCTION_VIEW_SLUGS:
            continue
        l_page = l_by_slug.get(slug, {})
        _record_pair(page.get("title", ""), l_page.get("title", ""), canon_strings, loc_strings)
        _record_pair(page.get("description", ""), l_page.get("description", ""), canon_strings, loc_strings)
        if slug not in c_cards:
            _normalize_table_page(page, l_page, canon_strings, loc_strings)

    for view_slug in FUNCTION_VIEW_SLUGS:
        _normalize_affix_functions(
            c_by_slug.get(view_slug),
            l_by_slug.get(view_slug),
            canon_strings,
            loc_strings,
            slug=view_slug,
        )
    for slug, bundle in sorted(c_cards.items()):
        _normalize_affix_cards_page(slug, bundle, l_cards.get(slug), canon_strings, loc_strings)
    _normalize_coverage(coverage, canon_strings, loc_strings)

    return {key: loc_strings.get(key, value) for key, value in canon_strings.items()}

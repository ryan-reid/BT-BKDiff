"""Pure, locale-neutral Business normalization and string-alignment rules for Cube Recipes.

Strict Business boundary: consumes canonical and localized recipe presentation models
plus Backend ``RecipesTablesRecord`` DTOs, strips internal sort/search fields, interns
prose under deterministic ``rec:<sha1_12>`` keys, and emits byte-identical
``data/recipes.json`` structures across all locales.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha1
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.recipes import RecipesTablesRecord

SCHEMA_VERSION = 1

_PROSE_STR_FIELDS = frozenset({
    "title",
    "name",
    "label",
    "summary",
    "description",
    "action",
    "item_type",
    "variant",
    "output",
    "property",
    "result",
    "family",
    "system",
    "category",
    "recipe",
    "material",
    "subtitle",
    "detail",
    "range",
    "target",
    "rule",
    "chance",
    "roll",
})

_PROSE_LIST_FIELDS = frozenset({
    "ingredients",
    "inputs",
    "outputs",
    "results",
    "details",
    "notes",
    "fixed_properties",
    "item_types",
})

_IDENTITY_FIELDS = ("id", "slug", "value", "code", "material_code", "target_code", "row")
_DROP_FIELDS = frozenset({"search_text", "raw_row", "corruption_summaries"})


@dataclass(frozen=True)
class RecipesReport:
    """Complete locale-neutral Business report for Cube Recipes."""

    summary: Dict[str, Any]
    groups: Tuple[Dict[str, Any], ...]
    overview: Dict[str, Any]
    crafting: Dict[str, Any]
    corruptions: Dict[str, Any]
    pierce: Dict[str, Any]
    reforge_upgrade: Dict[str, Any]
    materials: Dict[str, Any]
    all_recipes: Dict[str, Any]
    raw: Dict[str, Any]
    string_keys: Tuple[str, ...]
    canonical_strings: Dict[str, str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "summary": dict(self.summary),
            "groups": list(self.groups),
            "overview": self.overview,
            "crafting": self.crafting,
            "corruptions": self.corruptions,
            "pierce": self.pierce,
            "reforge_upgrade": self.reforge_upgrade,
            "materials": self.materials,
            "all": self.all_recipes,
            "raw": self.raw,
        }


_BULLET = "\u2022"


def clean_recipe_display_text(text: str) -> str:
    """Strip BK's loot-filter bullet markers ("•••Ber Rune (30)•••") and doubled spaces."""
    value = str(text or "")
    if _BULLET not in value and "  " not in value:
        return value
    value = value.replace(_BULLET, "")
    value = re.sub(r"[ \t]{2,}", " ", value)
    return re.sub(r"\(\s+", "(", value).strip()


def clean_recipe_strings(strings: Mapping[str, str]) -> Dict[str, str]:
    """Apply :func:`clean_recipe_display_text` to every value of a recipe strings pack."""
    return {key: clean_recipe_display_text(value) for key, value in strings.items()}


def _rec_key(canonical_text: str) -> str:
    clean = str(canonical_text or "")
    if not clean:
        return ""
    digest = sha1(clean.encode("utf-8")).hexdigest()[:12]
    return f"rec:{digest}"


def _intern_text(canonical_text: Any, canon_strings: Dict[str, str]) -> str:
    text = str(canonical_text or "")
    if not text:
        return ""
    key = _rec_key(text)
    canon_strings.setdefault(key, text)
    return key


def _pair_sequence(
    canon_list: Sequence[Any],
    loc_list: Optional[Sequence[Any]],
) -> List[Tuple[Any, Any]]:
    if not isinstance(loc_list, Sequence) or isinstance(loc_list, (str, bytes)):
        return [(item, item) for item in canon_list]
    if not canon_list:
        return []
    first = canon_list[0]
    if isinstance(first, Mapping):
        for id_field in _IDENTITY_FIELDS:
            if any(isinstance(x, Mapping) and x.get(id_field) not in (None, "") for x in canon_list):
                buckets: Dict[Any, List[Mapping[str, Any]]] = {}
                for cand in loc_list:
                    if isinstance(cand, Mapping):
                        buckets.setdefault(cand.get(id_field), []).append(cand)
                paired: List[Tuple[Any, Any]] = []
                matched_buckets = 0
                for item in canon_list:
                    ident = item.get(id_field) if isinstance(item, Mapping) else None
                    queue = buckets.get(ident)
                    if queue:
                        paired.append((item, queue.pop(0)))
                        matched_buckets += 1
                    else:
                        paired.append((item, item))
                if matched_buckets == len(canon_list):
                    return paired
                break
    return [
        (item, loc_list[idx] if idx < len(loc_list) else item)
        for idx, item in enumerate(canon_list)
    ]


def _normalize_node(
    canon_node: Any,
    canon_strings: Dict[str, str],
    loc_node: Any = None,
    loc_strings: Optional[Dict[str, str]] = None,
) -> Any:
    if isinstance(canon_node, Mapping):
        result: Dict[str, Any] = {}
        loc_map = loc_node if isinstance(loc_node, Mapping) else None
        for key, value in canon_node.items():
            if key in _DROP_FIELDS or str(key).startswith("_"):
                continue
            if key in _PROSE_STR_FIELDS and (isinstance(value, str) or value is None):
                canon_val = str(value or "")
                sk = _intern_text(canon_val, canon_strings)
                result[f"{key}_key"] = sk
                if loc_strings is not None and sk:
                    loc_val = str((loc_map.get(key) if loc_map else "") or "")
                    if sk not in loc_strings or (loc_val and loc_val != canon_val):
                        loc_strings[sk] = loc_val or canon_val
            elif key in _PROSE_LIST_FIELDS and isinstance(value, (list, tuple)):
                loc_vals = list(loc_map.get(key) or ()) if loc_map and isinstance(loc_map.get(key), (list, tuple)) else []
                keys_out: List[str] = []
                for idx, entry in enumerate(value):
                    canon_val = str(entry or "")
                    sk = _intern_text(canon_val, canon_strings)
                    keys_out.append(sk)
                    if loc_strings is not None and sk:
                        loc_val = str(loc_vals[idx] if idx < len(loc_vals) else "")
                        if sk not in loc_strings or (loc_val and loc_val != canon_val):
                            loc_strings[sk] = loc_val or canon_val
                result[f"{key}_keys"] = keys_out
            else:
                loc_child = loc_map.get(key) if loc_map else None
                result[key] = _normalize_node(value, canon_strings, loc_child, loc_strings)
        return result

    if isinstance(canon_node, (list, tuple)):
        loc_seq = loc_node if isinstance(loc_node, (list, tuple)) else None
        return [
            _normalize_node(c_item, canon_strings, l_item, loc_strings)
            for c_item, l_item in _pair_sequence(canon_node, loc_seq)
        ]

    return canon_node


def _normalize_groups(
    canon_groups: Sequence[Mapping[str, Any]],
    canon_strings: Dict[str, str],
    loc_groups: Optional[Sequence[Mapping[str, Any]]] = None,
    loc_strings: Optional[Dict[str, str]] = None,
) -> Tuple[Dict[str, Any], ...]:
    out: List[Dict[str, Any]] = []
    for c_group, l_group in _pair_sequence(canon_groups, loc_groups):
        if not isinstance(c_group, Mapping):
            continue
        slim_canon = {
            "id": c_group.get("id", ""),
            "name": c_group.get("name", ""),
            "summary": c_group.get("summary", ""),
            "action": c_group.get("action", ""),
            "order": c_group.get("order", 0),
            "recipe_count": len(c_group.get("recipes", ()) or ()),
        }
        slim_loc = None
        if isinstance(l_group, Mapping):
            slim_loc = {
                "id": l_group.get("id", ""),
                "name": l_group.get("name", ""),
                "summary": l_group.get("summary", ""),
                "action": l_group.get("action", ""),
            }
        out.append(_normalize_node(slim_canon, canon_strings, slim_loc, loc_strings))
    return tuple(out)


def normalize_recipes_report(
    canon_pages: Mapping[str, Any],
    canon_groups: Sequence[Mapping[str, Any]] = (),
    *,
    tables: Optional[RecipesTablesRecord] = None,
) -> RecipesReport:
    """Normalize canonical recipe presentation dicts into a locale-neutral ``RecipesReport``."""
    canon_strings: Dict[str, str] = {}
    groups = _normalize_groups(canon_groups, canon_strings)
    normalized_pages: Dict[str, Any] = {}
    for page_key in (
        "overview",
        "crafting",
        "corruptions",
        "pierce",
        "reforge_upgrade",
        "materials",
        "all",
        "raw",
    ):
        normalized_pages[page_key] = _normalize_node(canon_pages.get(page_key, {}) or {}, canon_strings)

    overview = normalized_pages["overview"]
    counts = (
        (overview.get("counts") or overview.get("stats") or {})
        if isinstance(overview, Mapping)
        else {}
    )
    summary = {
        "total_recipes": int(counts.get("raw_enabled_rows", counts.get("total_recipes", len(normalized_pages["raw"].get("rows", ())))) or 0),
        "craft_recipes": int(counts.get("craft_rows", counts.get("craft_recipes", 0)) or 0),
        "corruption_cards": int(counts.get("corruption_cards", 0) or 0),
        "group_count": int(counts.get("display_groups", counts.get("group_count", len(groups))) or len(groups)),
        "enabled_source_rows": len(tables.enabled_recipes) if tables is not None else int(counts.get("raw_enabled_rows", counts.get("total_recipes", 0)) or 0),
        "all_rows": len(normalized_pages["all"].get("rows", ())),
        "raw_rows": len(normalized_pages["raw"].get("rows", ())),
        "pierce_rows": len(normalized_pages["pierce"].get("families", ())),
    }

    return RecipesReport(
        summary=summary,
        groups=groups,
        overview=overview,
        crafting=normalized_pages["crafting"],
        corruptions=normalized_pages["corruptions"],
        pierce=normalized_pages["pierce"],
        reforge_upgrade=normalized_pages["reforge_upgrade"],
        materials=normalized_pages["materials"],
        all_recipes=normalized_pages["all"],
        raw=normalized_pages["raw"],
        string_keys=tuple(sorted(canon_strings)),
        canonical_strings=canon_strings,
    )


def align_recipe_strings(
    canon_pages: Mapping[str, Any],
    localized_pages: Mapping[str, Any],
    canon_groups: Sequence[Mapping[str, Any]] = (),
    localized_groups: Sequence[Mapping[str, Any]] = (),
) -> Dict[str, str]:
    """Align localized recipe strings to the canonical ``rec:<sha1_12>`` keys."""
    canon_strings: Dict[str, str] = {}
    loc_strings: Dict[str, str] = {}
    _normalize_groups(canon_groups, canon_strings, localized_groups, loc_strings)
    for page_key in (
        "overview",
        "crafting",
        "corruptions",
        "pierce",
        "reforge_upgrade",
        "materials",
        "all",
        "raw",
    ):
        _normalize_node(
            canon_pages.get(page_key, {}) or {},
            canon_strings,
            localized_pages.get(page_key, {}) or {},
            loc_strings,
        )
    return {key: loc_strings.get(key, value) for key, value in canon_strings.items()}

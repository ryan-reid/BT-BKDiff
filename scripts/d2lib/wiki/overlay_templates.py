"""1-pass overlay template recorder and fast multi-locale resolver.

Traces localized string lookups once during ``build_canonical()`` to capture
deterministic template strings with ``\ue010<atom_id>\ue011`` placeholders for
Recipes and References. Secondary locales resolve only the deduplicated atoms
and substitute them into the cached templates — with zero calls to
``CubeAnalyzerService``, ``RecipePresentationBuilder``,
``ReferenceAnalyzerService``, or ``affix_function_groups``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.references import load_reference_item_type_rows
from d2lib.domain.references import _ref_key
from d2lib.repository import resolve_localized_string
from d2lib.services import CubeAnalyzerService, ReferenceAnalyzerService
from d2lib.services.item_types import is_loot_filter_shorthand
from d2lib.services.recipes import RecipePresentationBuilder
from d2lib.wiki.affix_functions import (
    AFFIX_FUNCTIONS_SLUG,
    affix_card_contexts,
    affix_function_groups,
)

_MARKER_PREFIX = "\ue010"
_MARKER_SUFFIX = "\ue011"
_MARKER_RE = re.compile(r"\ue010(a\d+)\ue011")


@dataclass(frozen=True)
class OverlayTemplateCatalog:
    """Locale-neutral template strings and deduplicated localization atom specs."""

    templates: Dict[str, str] = field(default_factory=dict)
    atoms: Dict[str, Tuple[Any, ...]] = field(default_factory=dict)
    affix_function_titles: Tuple[Tuple[str, str, str, str], ...] = ()


class _TemplateRecorder:
    def __init__(self) -> None:
        self._spec_to_id: Dict[Tuple[Any, ...], str] = {}
        self.atoms: Dict[str, Tuple[Any, ...]] = {}
        self._marker_to_spec: Dict[str, Tuple[Any, ...]] = {}

    def record(self, spec: Tuple[Any, ...]) -> str:
        atom_id = self._spec_to_id.get(spec)
        if atom_id is None:
            atom_id = f"a{len(self._spec_to_id)}"
            self._spec_to_id[spec] = atom_id
            self.atoms[atom_id] = spec
        marker = f"{_MARKER_PREFIX}{atom_id}{_MARKER_SUFFIX}"
        self._marker_to_spec[marker] = spec
        return marker

    def spec_for_marker(self, value: str) -> Optional[Tuple[Any, ...]]:
        return self._marker_to_spec.get(value)

    def expand_fallbacks(self, text: str) -> str:
        if _MARKER_PREFIX not in text:
            return text
        return _MARKER_RE.sub(lambda m: str(self.atoms[m.group(1)][-1]) if m.group(1) in self.atoms else "", text)


class _TracingRepo:
    """Wraps a canonical repo, returning deterministic markers from ``get_string``."""

    def __init__(self, base_repo: Any, recorder: _TemplateRecorder, repo_tag: str) -> None:
        self._base = base_repo
        self._recorder = recorder
        self._tag = repo_tag

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)

    def get_string(self, key: str) -> str:
        clean = str(key or "").strip()
        if not clean:
            return ""
        raw = str(self._base.get_string(clean) or "")
        # Match resolve_localized_string semantics: only record when an entry exists.
        exact_map = getattr(self._base, "exact_strings", None)
        strings_map = getattr(self._base, "strings", None)
        has_entry = False
        if isinstance(exact_map, dict) and clean in exact_map:
            has_entry = bool(raw.strip())
        elif isinstance(strings_map, dict):
            if clean.lower() in strings_map or clean in strings_map:
                has_entry = bool(raw.strip())
            else:
                has_entry = bool(raw.strip()) and raw.strip().casefold() != clean.casefold()
        else:
            has_entry = bool(raw.strip()) and raw.strip().casefold() != clean.casefold()
        if not has_entry:
            return raw
        return self._recorder.record(("d2_get", self._tag, clean, raw))


class _TracingTaxonomy:
    def __init__(self, base_taxonomy: Any, recorder: _TemplateRecorder, repo_tag: str) -> None:
        self._base = base_taxonomy
        self._recorder = recorder
        self._tag = repo_tag

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)

    def label(self, type_code: str) -> str:
        fallback = str(self._base.label(type_code) or "")
        clean = str(type_code or "").strip()
        if not clean:
            return fallback
        return self._recorder.record(("tax_label", self._tag, clean, fallback))


class _TracingResolver:
    def __init__(
        self,
        base_resolver: Any,
        tracing_repo: _TracingRepo,
        recorder: _TemplateRecorder,
        repo_tag: str,
    ) -> None:
        self._base = base_resolver
        self.repo = tracing_repo
        self._recorder = recorder
        self._tag = repo_tag
        self._label_spec_by_key: Dict[Tuple[Tuple[str, ...], str], Tuple[Any, ...]] = {}
        self.skill_tab_classes: Dict[str, str] = {
            str(param): recorder.record(("skill_tab_class", repo_tag, str(param), str(label)))
            for param, label in (getattr(base_resolver, "skill_tab_classes", None) or {}).items()
        }

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)

    def resolve_property(self, code: str, param: str = "", min_val: str = "", max_val: str = "") -> Dict[str, Any]:
        dto = dict(self._base.resolve_property(code, param, min_val, max_val))
        raw_text = str(dto.get("resolved_text") or "")
        is_unknown = bool(dto.get("is_unknown")) or raw_text.startswith("Unknown property (")
        if raw_text and not is_unknown:
            dto["resolved_text"] = self._recorder.record((
                "prop_text",
                self._tag,
                str(code or ""),
                str(param or ""),
                str(min_val or ""),
                str(max_val or ""),
                raw_text,
            ))
        base_text = str(dto.get("base_text") or "")
        if base_text and not is_unknown:
            dto["base_text"] = self._recorder.record((
                "prop_base",
                self._tag,
                str(code or ""),
                str(param or ""),
                str(min_val or ""),
                str(max_val or ""),
                base_text,
            ))
        raw_label = str(dto.get("label") or "")
        if raw_label and not is_unknown:
            stats_key = tuple(sorted(str(s) for s in (dto.get("stats") or ()) if s))
            if not stats_key:
                stats_key = (str(dto.get("canonical_code") or code or "").lower(),)
            label_key = (stats_key, raw_label)
            label_spec = self._label_spec_by_key.get(label_key)
            if label_spec is None:
                label_spec = (
                    "prop_label",
                    self._tag,
                    str(code or ""),
                    str(param or ""),
                    str(min_val or ""),
                    str(max_val or ""),
                    raw_label,
                )
                self._label_spec_by_key[label_key] = label_spec
            dto["label"] = self._recorder.record(label_spec)
        return dto

    def resolve_property_list(self, raw_props: Sequence[Tuple[str, str, str, str]]) -> List[Dict[str, Any]]:
        from d2lib.services.resolver import collapse_raw_properties

        resolved: List[Dict[str, Any]] = []
        for code, param, min_val, max_val in collapse_raw_properties(raw_props):
            clean = str(code or "").strip()
            if clean and clean.lower() != "xxx" and clean != "0":
                resolved.append(self.resolve_property(code, param, min_val, max_val))
        return resolved

    def resolve_skill_name(self, skill_ref: str) -> str:
        fallback = str(self._base.resolve_skill_name(skill_ref) or "")
        clean = str(skill_ref or "").strip()
        if not clean or clean == "0":
            return fallback
        skill = self._base._resolve_skill_row(clean)
        if not skill:
            return fallback
        desc_key = skill.get("skilldesc", "").strip().lower()
        str_name_key = self._base.skill_desc.get(desc_key, {}).get("str name", "").strip() if desc_key else ""
        if not str_name_key:
            return fallback
        return self._recorder.record(("skill_name", self._tag, clean, fallback))

    def label_from_template(self, text: str) -> str:
        spec = self._recorder.spec_for_marker(str(text or ""))
        if spec is not None and spec[0] == "d2_get":
            _, tag, key, raw_tpl = spec
            fallback = str(self._base.label_from_template(raw_tpl) or "")
            return self._recorder.record(("d2_tpl_label", tag, key, fallback))
        if spec is not None and spec[0] in ("prop_text", "prop_base"):
            _, tag, code, param, mn, mx, raw_tpl = spec
            fallback = str(self._base.label_from_template(raw_tpl) or "")
            return self._recorder.record(("prop_tpl_label", tag, spec[0], code, param, mn, mx, fallback))
        if spec is not None:
            return str(text)
        return str(self._base.label_from_template(text) or "")


class _TracingTranslator:
    def __init__(self, base_translator: Any, recorder: _TemplateRecorder) -> None:
        self._base = base_translator
        self._recorder = recorder

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)

    def t(self, key: str, **kwargs: Any) -> str:
        fallback = str(self._base.t(key, **kwargs) or "")
        kw_tuple = tuple(sorted((str(k), v) for k, v in kwargs.items()))
        return self._recorder.record(("ui_t", str(key), kw_tuple, fallback))

    def t_or(self, key: str, fallback: str, **kwargs: Any) -> str:
        resolved_fb = str(self._base.t_or(key, fallback, **kwargs) or "")
        kw_tuple = tuple(sorted((str(k), v) for k, v in kwargs.items()))
        return self._recorder.record(("ui_t_or", str(key), str(fallback), kw_tuple, resolved_fb))


class _TracingCubeAnalyzerService(CubeAnalyzerService):
    def __init__(
        self,
        base_repo: Any,
        base_retail_repo: Any,
        base_resolver: Any,
        recorder: _TemplateRecorder,
        base_taxonomy: Any,
    ) -> None:
        self._recorder = recorder
        self._base_repo = base_repo
        tracing_repo = _TracingRepo(base_repo, recorder, "bk")
        tracing_retail = _TracingRepo(base_retail_repo, recorder, "rt") if base_retail_repo is not None else None
        tracing_resolver = _TracingResolver(base_resolver, tracing_repo, recorder, "bk")
        super().__init__(tracing_repo, tracing_retail, resolver=tracing_resolver)
        self.taxonomy = _TracingTaxonomy(base_taxonomy, recorder, "bk")

    def state_label(self, code: str, value: str = "") -> str:
        clean = (code or "").strip().lower()
        if clean == "eth":
            raw_eth = resolve_localized_string(self._base_repo, "strethereal")
            fb = "ethereal"
            if raw_eth:
                short = raw_eth.split(" (", 1)[0].strip()
                if short:
                    fb = short.lower()
            return self._recorder.record(("state_eth", "bk", fb))
        if clean == "noe":
            raw_eth = resolve_localized_string(self._base_repo, "strethereal")
            eth_fb = "ethereal"
            if raw_eth:
                short = raw_eth.split(" (", 1)[0].strip()
                if short:
                    eth_fb = short.lower()
            fb = f"non-{eth_fb}" if eth_fb.isascii() else "non-ethereal"
            return self._recorder.record(("state_noe", "bk", fb))
        if clean == "sock":
            tmpl = resolve_localized_string(self._base_repo, "Socketable")
            if value:
                fb = re.sub(r"%(?:i|d)", value, tmpl) if tmpl else f"Socketed ({value})"
            else:
                fb = "socketed"
                if tmpl:
                    stripped = re.sub(r"\s*\([^)]*%(?:i|d)[^)]*\)", "", tmpl).strip()
                    if stripped:
                        fb = stripped.lower()
            return self._recorder.record(("state_sock", "bk", str(value or ""), fb))
        return super().state_label(code, value)

    def weapons_label(self) -> str:
        fb = (resolve_localized_string(self._base_repo, "StrGemX3") or "").rstrip(":： ").strip() or "Weapons"
        return self._recorder.record(("d2_strip_colon", "bk", "StrGemX3", fb))

    def wearables_label(self) -> str:
        armor_lbl = resolve_localized_string(self._base_repo, "armor")
        fb = "Armor & Wearables" if (not armor_lbl or armor_lbl.lower() == "armor") else armor_lbl
        return self._recorder.record(("wearables_label", "bk", fb))

    def named_uniques_label(self) -> str:
        unique_lbl = resolve_localized_string(self._base_repo, "LootFilterUniqueRarity")
        fb = "Named Uniques" if (not unique_lbl or unique_lbl.lower() == "unique") else unique_lbl
        return self._recorder.record(("named_uniques_label", "bk", fb))

    def _recipe_sort_key(self, recipe: Dict[str, Any]) -> Tuple[int, str, str]:
        status_rank, desc_lower, recipe_id = super()._recipe_sort_key(recipe)
        return (
            status_rank,
            self._recorder.expand_fallbacks(desc_lower).lower(),
            self._recorder.expand_fallbacks(recipe_id),
        )


class _TracingReferenceAnalyzerService(ReferenceAnalyzerService):
    def __init__(
        self,
        base_repo: Any,
        base_resolver: Any,
        recorder: _TemplateRecorder,
        repo_tag: str,
    ) -> None:
        self._recorder = recorder
        self._tag = repo_tag
        self._base_repo = base_repo
        self._base_resolver = base_resolver
        tracing_repo = _TracingRepo(base_repo, recorder, repo_tag)
        tracing_resolver = _TracingResolver(base_resolver, tracing_repo, recorder, repo_tag)
        super().__init__(tracing_repo, tracing_resolver)

    def _item_type_names(self) -> Dict[str, str]:
        if self._item_type_names_cache is not None:
            return self._item_type_names_cache
        base_names = super()._item_type_names()
        # Recover real fallback labels using a plain ReferenceAnalyzerService view.
        real_names: Dict[str, str] = {}
        codes, base_rows = load_reference_item_type_rows(self._base_repo)
        from d2lib.services.item_types import ItemTypeTaxonomy

        tax = ItemTypeTaxonomy(self._base_repo)
        for code in codes:
            real_names[code] = tax.label(code)
        by_type: Dict[str, set[str]] = {}
        unresolved: set[str] = set()
        for code, namestr in base_rows:
            display = self._base_repo.get_string(namestr)
            if not namestr or not display or display == namestr:
                unresolved.add(code)
            else:
                by_type.setdefault(code, set()).add(display)
        for code, displays in by_type.items():
            if len(displays) == 1 and code not in unresolved:
                cand = next(iter(displays))
                if not is_loot_filter_shorthand(cand):
                    real_names[code] = cand
        traced = {
            code: self._recorder.record(("ref_item_type", self._tag, code, real_names.get(code, code)))
            for code in base_names
        }
        self._item_type_names_cache = traced
        return traced


def _extract_catalog(
    aligned_templates: Mapping[str, str],
    recorder: _TemplateRecorder,
    affix_function_titles: Sequence[Tuple[str, str, str, str]] = (),
) -> OverlayTemplateCatalog:
    templates: Dict[str, str] = {}
    used_ids: set[str] = set()
    for key, tpl in aligned_templates.items():
        if _MARKER_PREFIX not in tpl:
            continue
        templates[key] = tpl
        for atom_id in _MARKER_RE.findall(tpl):
            used_ids.add(atom_id)
    for _, base_tpl, ctx_tpl, _ in affix_function_titles:
        for atom_id in _MARKER_RE.findall(base_tpl):
            used_ids.add(atom_id)
        if ctx_tpl:
            for atom_id in _MARKER_RE.findall(ctx_tpl):
                used_ids.add(atom_id)
    atoms = {atom_id: recorder.atoms[atom_id] for atom_id in used_ids if atom_id in recorder.atoms}
    return OverlayTemplateCatalog(
        templates=templates,
        atoms=atoms,
        affix_function_titles=tuple(affix_function_titles),
    )


def record_recipes_templates(
    canon_repo: Any,
    canon_retail: Any,
    bk_resolver: Any,
    bk_taxonomy: Any,
    canon_pages: Mapping[str, Any],
    canon_groups: Sequence[Mapping[str, Any]],
) -> OverlayTemplateCatalog:
    """Trace recipe string lookups once against canonical enUS repos."""
    from d2lib.domain.recipes import align_recipe_strings

    recorder = _TemplateRecorder()
    svc = _TracingCubeAnalyzerService(canon_repo, canon_retail, bk_resolver, recorder, bk_taxonomy)
    traced_groups = svc.analyze_all_recipes()
    traced_raw = svc.analyze_raw_recipes(include_removed=False)
    traced_pages = RecipePresentationBuilder(svc, traced_raw, traced_groups).build()
    aligned = align_recipe_strings(canon_pages, traced_pages, canon_groups, traced_groups)
    return _extract_catalog(aligned, recorder)


def record_references_templates(
    canon_repo: Any,
    canon_retail: Any,
    bk_resolver: Any,
    retail_resolver: Any,
    table_names: List[str],
    canon_pages: List[Dict[str, Any]],
    canon_coverage: Dict[str, Any],
    canon_cards: Dict[str, Dict[str, Any]],
    translator: Any,
    core_coverage_spec: Any,
) -> OverlayTemplateCatalog:
    """Trace reference & affix string lookups once against canonical enUS repos."""
    from d2lib.domain.references import align_reference_strings

    recorder = _TemplateRecorder()
    tracing_translator = _TracingTranslator(translator, recorder)
    service = _TracingReferenceAnalyzerService(canon_repo, bk_resolver, recorder, "bk")
    baseline = _TracingReferenceAnalyzerService(canon_retail, retail_resolver, recorder, "rt")
    pages = service.build_pages(table_names, baseline=baseline, skip_comparison_section_rows=False)
    coverage = service.build_coverage(pages, table_names, core_coverage_spec)
    affixes = next(page for page in pages if page["slug"] == "affixes")
    groups = affix_function_groups(service, canon_resolver=bk_resolver, include_title_meta=True)
    canon_affix_func = next((p for p in canon_pages if p.get("slug") == AFFIX_FUNCTIONS_SLUG), None)
    canon_title_by_anchor = {
        str(s.get("anchor") or ""): str(s.get("title") or "")
        for s in (canon_affix_func.get("sections", ()) if canon_affix_func else ())
    }
    affix_function_titles: List[Tuple[str, str, str, str]] = []
    for g in groups:
        base_title = str(g.pop("_base_title", ""))
        ctx = str(g.pop("_context", ""))
        detail = str(g.pop("_detail", ""))
        canon_title = canon_title_by_anchor.get(str(g.get("anchor") or ""), "")
        if canon_title:
            affix_function_titles.append((_ref_key(canon_title), base_title, ctx, detail))
    pages.insert(pages.index(affixes) + 1, {
        "slug": AFFIX_FUNCTIONS_SLUG,
        "title": "Affixes by Function",
        "description": "Browse spawnable prefixes and suffixes by effect, sorted by roll range.",
        "sections": groups,
        "row_count": sum(len(group["rows"]) for group in groups),
        "source_tables": affixes["source_tables"],
        "search_text": "Affixes by Function effect prefix suffix affix level magicprefix magicsuffix",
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
                    "title": tracing_translator.t_or(f"references.table.{sec['table']}", sec["title"]),
                    "item_types": {
                        code: label
                        for row in sec["comparison_rows"]
                        for roll in row["old"] + row["new"]
                        for code, label in roll["item_types"].items()
                    },
                    "cards": [
                        {"family": sec["table"], **card}
                        for row in sec["comparison_rows"]
                        for card in affix_card_contexts(row, t=tracing_translator.t)
                    ],
                }
                for sec in comparison_sections
            ],
        }
    aligned = align_reference_strings(
        canon_pages,
        pages,
        coverage,
        canon_affix_cards_by_slug=canon_cards,
        loc_affix_cards_by_slug=card_bundles,
    )
    return _extract_catalog(aligned, recorder, affix_function_titles=affix_function_titles)


def _compute_ref_item_type_names(repo: Any, taxonomy: Any) -> Dict[str, str]:
    codes, base_rows = load_reference_item_type_rows(repo)
    names: Dict[str, str] = {code: taxonomy.label(code) for code in codes}
    by_type: Dict[str, set[str]] = {}
    unresolved: set[str] = set()
    for code, namestr in base_rows:
        display = repo.get_string(namestr)
        if not namestr or not display or display == namestr:
            unresolved.add(code)
        else:
            by_type.setdefault(code, set()).add(display)
    for code, displays in by_type.items():
        if len(displays) == 1 and code not in unresolved:
            cand = next(iter(displays))
            if not is_loot_filter_shorthand(cand):
                names[code] = cand
    return names


def resolve_overlay_templates(
    catalog: OverlayTemplateCatalog,
    canonical_strings: Mapping[str, str],
    *,
    bk_repo: Any,
    retail_repo: Any,
    bk_resolver: Any,
    retail_resolver: Any,
    bk_taxonomy: Any,
    retail_taxonomy: Any,
    translator: Any,
    shared_atom_cache: Optional[Dict[Tuple[Any, ...], str]] = None,
) -> Dict[str, str]:
    """Resolve an ``OverlayTemplateCatalog`` for the active locale with zero service calls."""
    if not catalog.templates:
        return dict(canonical_strings)

    repos = {"bk": bk_repo, "rt": retail_repo}
    resolvers = {"bk": bk_resolver, "rt": retail_resolver}
    taxonomies = {"bk": bk_taxonomy, "rt": retail_taxonomy}
    ref_type_names: Dict[str, Dict[str, str]] = {}
    cache = shared_atom_cache if shared_atom_cache is not None else {}

    def _eval_atom(spec: Tuple[Any, ...]) -> str:
        kind = spec[0]
        if kind == "d2_get":
            _, tag, key, fallback = spec
            repo = repos.get(tag)
            if repo is None:
                return str(fallback)
            val = str(repo.get_string(key) or "")
            return val if val.strip() else str(fallback)
        if kind == "d2_strip_colon":
            _, tag, key, fallback = spec
            repo = repos.get(tag)
            if repo is None:
                return str(fallback)
            val = (resolve_localized_string(repo, key) or "").rstrip(":： ").strip()
            return val or str(fallback)
        if kind == "d2_tpl_label":
            _, tag, key, fallback = spec
            repo = repos.get(tag)
            resolver = resolvers.get(tag)
            if repo is None or resolver is None:
                return str(fallback)
            tpl = resolve_localized_string(repo, key)
            return str(resolver.label_from_template(tpl) if tpl else fallback) or str(fallback)
        if kind == "prop_text":
            _, tag, code, param, mn, mx, fallback = spec
            resolver = resolvers.get(tag)
            if resolver is None:
                return str(fallback)
            dto = resolver.resolve_property(code, param, mn, mx)
            val = str(dto.get("resolved_text") or "")
            if not val or dto.get("is_unknown") or val.startswith("Unknown property ("):
                return str(fallback)
            return val
        if kind == "prop_base":
            _, tag, code, param, mn, mx, fallback = spec
            resolver = resolvers.get(tag)
            if resolver is None:
                return str(fallback)
            dto = resolver.resolve_property(code, param, mn, mx)
            val = str(dto.get("base_text") or dto.get("resolved_text") or "")
            if not val or dto.get("is_unknown") or val.startswith("Unknown property ("):
                return str(fallback)
            return val
        if kind == "prop_label":
            _, tag, code, param, mn, mx, fallback = spec
            resolver = resolvers.get(tag)
            if resolver is None:
                return str(fallback)
            dto = resolver.resolve_property(code, param, mn, mx)
            val = str(dto.get("label") or "")
            if not val or dto.get("is_unknown"):
                return str(fallback)
            return val
        if kind == "prop_tpl_label":
            _, tag, inner_kind, code, param, mn, mx, fallback = spec
            resolver = resolvers.get(tag)
            if resolver is None:
                return str(fallback)
            dto = resolver.resolve_property(code, param, mn, mx)
            if dto.get("is_unknown"):
                return str(fallback)
            raw_val = str((dto.get("base_text") or dto.get("resolved_text")) if inner_kind == "prop_base" else dto.get("resolved_text") or "")
            if not raw_val or raw_val.startswith("Unknown property ("):
                return str(fallback)
            return str(resolver.label_from_template(raw_val) or fallback)
        if kind == "skill_name":
            _, tag, skill_ref, fallback = spec
            resolver = resolvers.get(tag)
            if resolver is None:
                return str(fallback)
            return str(resolver.resolve_skill_name(skill_ref) or fallback)
        if kind == "skill_tab_class":
            _, tag, param, fallback = spec
            resolver = resolvers.get(tag)
            if resolver is None:
                return str(fallback)
            return str(getattr(resolver, "skill_tab_classes", {}).get(param, fallback) or fallback)
        if kind == "tax_label":
            _, tag, type_code, fallback = spec
            tax = taxonomies.get(tag)
            if tax is None:
                return str(fallback)
            return str(tax.label(type_code) or fallback)
        if kind == "ref_item_type":
            _, tag, type_code, fallback = spec
            if tag not in ref_type_names:
                repo = repos.get(tag)
                tax = taxonomies.get(tag)
                ref_type_names[tag] = (
                    _compute_ref_item_type_names(repo, tax)
                    if repo is not None and tax is not None
                    else {}
                )
            return str(ref_type_names[tag].get(type_code, fallback))
        if kind == "state_eth":
            _, tag, fallback = spec
            repo = repos.get(tag)
            if repo is None:
                return str(fallback)
            raw_eth = resolve_localized_string(repo, "strethereal")
            if raw_eth:
                short = raw_eth.split(" (", 1)[0].strip()
                if short:
                    return short.lower()
            return "ethereal"
        if kind == "state_noe":
            _, tag, fallback = spec
            repo = repos.get(tag)
            if repo is None:
                return str(fallback)
            raw_eth = resolve_localized_string(repo, "strethereal")
            eth_lbl = "ethereal"
            if raw_eth:
                short = raw_eth.split(" (", 1)[0].strip()
                if short:
                    eth_lbl = short.lower()
            return f"non-{eth_lbl}" if eth_lbl.isascii() else "non-ethereal"
        if kind == "state_sock":
            _, tag, value, fallback = spec
            repo = repos.get(tag)
            if repo is None:
                return str(fallback)
            tmpl = resolve_localized_string(repo, "Socketable")
            if value:
                return re.sub(r"%(?:i|d)", value, tmpl) if tmpl else f"Socketed ({value})"
            if tmpl:
                stripped = re.sub(r"\s*\([^)]*%(?:i|d)[^)]*\)", "", tmpl).strip()
                if stripped:
                    return stripped.lower()
            return "socketed"
        if kind == "wearables_label":
            _, tag, fallback = spec
            repo = repos.get(tag)
            if repo is None:
                return str(fallback)
            armor_lbl = resolve_localized_string(repo, "armor")
            return "Armor & Wearables" if (not armor_lbl or armor_lbl.lower() == "armor") else armor_lbl
        if kind == "named_uniques_label":
            _, tag, fallback = spec
            repo = repos.get(tag)
            if repo is None:
                return str(fallback)
            unique_lbl = resolve_localized_string(repo, "LootFilterUniqueRarity")
            return "Named Uniques" if (not unique_lbl or unique_lbl.lower() == "unique") else unique_lbl
        if kind == "ui_t":
            _, key, kw_tuple, fallback = spec
            return str(translator.t(key, **dict(kw_tuple)) if translator is not None else fallback)
        if kind == "ui_t_or":
            _, key, default_val, kw_tuple, fallback = spec
            return str(translator.t_or(key, default_val, **dict(kw_tuple)) if translator is not None else fallback)
        return ""

    # Only share BK / UI atoms across Retail + BT baselines; retail ("rt") atoms differ by baseline.
    atom_values: Dict[str, str] = {}
    for atom_id, spec in catalog.atoms.items():
        cacheable = (len(spec) >= 2 and spec[1] == "bk") or spec[0] in ("ui_t", "ui_t_or")
        if cacheable and spec in cache:
            atom_values[atom_id] = cache[spec]
        else:
            val = _eval_atom(spec)
            atom_values[atom_id] = val
            if cacheable:
                cache[spec] = val

    def _replace(match: re.Match[str]) -> str:
        return atom_values.get(match.group(1), "")

    resolved = dict(canonical_strings)
    for key, tpl in catalog.templates.items():
        value = _MARKER_RE.sub(_replace, tpl).strip()
        if value:
            resolved[key] = value
    if catalog.affix_function_titles:
        resolved_bases = [
            (
                title_key,
                _MARKER_RE.sub(_replace, base_tpl).strip(),
                _MARKER_RE.sub(_replace, ctx_tpl).strip() if ctx_tpl else "",
                detail,
            )
            for title_key, base_tpl, ctx_tpl, detail in catalog.affix_function_titles
        ]
        title_counts = Counter(base for _, base, _, _ in resolved_bases)
        unqualified_counts = Counter(base for _, base, ctx, _ in resolved_bases if not ctx)
        for title_key, base, ctx, detail in resolved_bases:
            final_title = base
            if title_counts[base] > 1:
                if ctx:
                    final_title = f"{base} {ctx}"
                elif unqualified_counts[base] > 1:
                    final_title = f"{base} ({detail})"
            if final_title:
                resolved[title_key] = final_title
    return resolved

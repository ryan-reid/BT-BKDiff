"""Backend TSV loader and string-catalog resolver for Skills & Class Trees.

Strict Backend boundary: reads ``skills.txt``, ``skilldesc.txt``, ``missiles.txt``,
``states.txt``, ``itemstatcost.txt``, ``monstats.txt``, ``monstats2.txt``,
``monprop.txt``, ``pettype.txt``, ``properties.txt``, ``itemtypes.txt``,
``monlvl.txt``, ``weapons.txt``, and ``charstats.txt`` into frozen typed DTOs
with zero gameplay math, zero diffs, and zero HTML/UI strings.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import (
    D2RepositoryProtocol,
    get_charstats_class_rows,
    get_class_slug_map,
    resolve_element_name,
    resolve_localized_string,
)
from d2lib.utils import slugify

SKILL_TABLE_KEYS: Tuple[Tuple[str, str], ...] = (
    ("skills", "skill"),
    ("skilldesc", "skilldesc"),
    ("missiles", "Missile"),
    ("states", "state"),
    ("itemstatcost", "Stat"),
    ("monstats", "Id"),
    ("monstats2", "Id"),
    ("monprop", "Id"),
    ("pettype", "pet type"),
    ("properties", "code"),
    ("itemtypes", "Code"),
    ("monlvl", "Level"),
)

_POSITIONAL_NUMBER_RE = re.compile(r"%(\+?)([1-9])")
_TOOLTIP_NUMBER_RE = re.compile(r"%\+?d")
_POISON_DURATION_KEYS = frozenset({"strskillpoisonlengthsingular", "strskill63"})
_COLD_DURATION_KEYS = frozenset({"strskillcoldlengthsingular", "strskill13"})
_PLACEHOLDER_STRIP_RE = re.compile(r"%\+?d\s*[-~]\s*%\+?d|-%\+?d|%\+?d(?:%%|%)?|%s")


def _format_generic_skill_label(raw_text: str) -> str:
    if not raw_text:
        return ""
    text = str(raw_text).strip()
    colon_idx = text.find(":")
    pct_idx = text.find("%")
    if colon_idx != -1 and (pct_idx == -1 or colon_idx < pct_idx):
        return re.sub(r"\s+", " ", text[:colon_idx]).strip(" :-").strip()
    cleaned = _PLACEHOLDER_STRIP_RE.sub("", text.replace("%%", "%"))
    return re.sub(r"\s+", " ", cleaned).strip(": -").strip()


def resolve_classic_effect_labels(
    repo: Optional[D2RepositoryProtocol],
    label_specs: Sequence[Tuple[str, str, str, str]],
) -> Dict[str, str]:
    """Resolve classic skill descline effect labels from pre-extracted specs."""
    if repo is None or not label_specs:
        return {}
    labels: Dict[str, str] = {}
    duration_label = _format_generic_skill_label(resolve_localized_string(repo, "strskill20") or "Duration")
    for eff_key, raw_text_key, etype, fallback_label in label_specs:
        if not eff_key:
            continue
        text_key = str(raw_text_key or "").strip().lower()
        if text_key in _POISON_DURATION_KEYS:
            et = str(etype or "").strip().lower()
            label = f"{resolve_element_name(repo, et)} {duration_label}".strip() if et else duration_label
        elif text_key in _COLD_DURATION_KEYS:
            label = f"{resolve_element_name(repo, 'cold')} {duration_label}".strip()
        else:
            loc_tl = (
                resolve_localized_string(repo, text_key)
                or repo.get_string(text_key)
                or raw_text_key
            )
            label = _format_generic_skill_label(loc_tl) or fallback_label
        if label:
            labels[eff_key] = str(label)
    return labels


@dataclass(frozen=True)
class SkillClassRecord:
    """Typed metadata for one playable class in ``charstats.txt``."""

    code: str
    slug: str
    name_key: str
    fallback_name: str
    tab_keys: Tuple[Tuple[str, str], ...] = ()


@dataclass(frozen=True)
class SkillsTablesRecord:
    """Typed, locale-neutral snapshot of all raw TSV tables used for Skills."""

    classes: Tuple[SkillClassRecord, ...] = ()
    tables: Tuple[Tuple[str, Tuple[Tuple[str, Tuple[Tuple[str, str], ...]], ...]], ...] = ()
    aliases: Tuple[Tuple[str, Tuple[Tuple[str, str], ...]], ...] = ()
    weapons: Tuple[Tuple[Tuple[str, str], ...], ...] = ()
    sources: Tuple[Tuple[str, str], ...] = ()


def _clean_tab_label(raw: str) -> str:
    text = str(raw or "").strip()
    text = re.sub(r"^[+-]?%\+?d\s*(?:to\s+)?", "", text, flags=re.I).strip()
    text = re.sub(r"\s*[+-]?%\+?d$", "", text, flags=re.I).strip()
    text = re.sub(r"\s*[（(]\s*[+-]?%\+?[di]\s*[)）]\s*$", "", text, flags=re.I).strip()
    match = re.match(r"^〈([^〉]+)〉", text)
    if match:
        text = match.group(1).strip()
    return text


def _pick_string(repos: Sequence[D2RepositoryProtocol], key: str) -> str:
    clean = str(key or "").strip()
    if not clean:
        return ""
    for candidate in repos:
        val = resolve_localized_string(candidate, clean)
        if val and val.strip() and val.strip().casefold() != clean.casefold():
            return val.strip()
        getter = getattr(candidate, "get_string", None)
        if callable(getter):
            raw = str(getter(clean) or "").strip()
            if raw and raw.casefold() != clean.casefold():
                return raw
    return ""


def _with_plus(val_str: str, include_plus: bool) -> str:
    if include_plus and val_str and not val_str.startswith(("+", "-")):
        return f"+{val_str}"
    return val_str


def load_skills_tables(repo: Optional[D2RepositoryProtocol]) -> SkillsTablesRecord:
    """Load all skill-related Excel tables into immutable DTOs without resolving prose."""
    if repo is None:
        return SkillsTablesRecord()

    class_rows = get_charstats_class_rows(repo)
    slug_map = get_class_slug_map(repo)
    classes: List[SkillClassRecord] = []
    seen_codes: set[str] = set()
    for row in class_rows:
        raw_class = str(row.get("class", "") or "").strip()
        if not raw_class:
            continue
        code = raw_class[:3].casefold()
        if code in seen_codes:
            continue
        seen_codes.add(code)
        tabs: List[Tuple[str, str]] = []
        for idx in (1, 2, 3):
            tab_key = str(row.get(f"StrSkillTab{idx}", "") or "").strip()
            if tab_key:
                tabs.append((str(idx), tab_key))
        classes.append(
            SkillClassRecord(
                code=code,
                slug=slug_map.get(code) or slugify(raw_class),
                name_key=raw_class,
                fallback_name=raw_class,
                tab_keys=tuple(tabs),
            )
        )

    excel_sources = getattr(repo, "excel_sources", {}) or {}
    tables_out: List[Tuple[str, Tuple[Tuple[str, Tuple[Tuple[str, str], ...]], ...]]] = []
    aliases_out: List[Tuple[str, Tuple[Tuple[str, str], ...]]] = []
    sources_out: List[Tuple[str, str]] = []

    for table_name, primary_col in SKILL_TABLE_KEYS:
        rows = safe_excel_table(repo, table_name)
        table_entries: List[Tuple[str, Tuple[Tuple[str, str], ...]]] = []
        seen_keys: set[str] = set()
        alias_map: Dict[str, str] = {}
        for row in rows:
            pk = str(row.get(primary_col, "") or "").strip().lower()
            if not pk:
                continue
            if pk not in seen_keys:
                seen_keys.add(pk)
                table_entries.append((
                    pk,
                    tuple((str(k), str(v or "")) for k, v in row.items()),
                ))
            for id_col in ("*Id", "*ID", "Id", "ID"):
                alias = str(row.get(id_col, "") or "").strip().lower()
                if alias and alias not in alias_map:
                    alias_map[alias] = pk
        tables_out.append((table_name, tuple(table_entries)))
        aliases_out.append((table_name, tuple(sorted(alias_map.items()))))
        src_path = str(excel_sources.get(table_name, "") or "").replace("\\", "/")
        sources_out.append((table_name, src_path))

    weapons = tuple(
        tuple((str(k), str(v or "")) for k, v in row.items())
        for row in safe_excel_table(repo, "weapons")
    )

    return SkillsTablesRecord(
        classes=tuple(classes),
        tables=tuple(tables_out),
        aliases=tuple(aliases_out),
        weapons=weapons,
        sources=tuple(sources_out),
    )


def resolve_skills_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    tooltip_keys: Iterable[str] = (),
    class_records: Sequence[SkillClassRecord] = (),
    element_codes: Iterable[str] = (),
    synergy_effect_specs: Iterable[Tuple[str, str, str, Tuple[str, ...], bool]] = (),
    classic_effect_labels: Optional[Mapping[str, str]] = None,
    classic_effect_label_specs: Sequence[Tuple[str, str, str, str]] = (),
    string_fallbacks: Optional[Mapping[str, str]] = None,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve skill names, tooltips, classes, tabs, elements, synergies, and labels."""
    resolved = resolve_string_keys(
        repo,
        string_keys,
        fallbacks=string_fallbacks,
        fallback_repos=fallback_repos,
    )
    repos = [r for r in (repo, *fallback_repos) if r is not None]

    for raw_tt in sorted({str(k or "").strip() for k in tooltip_keys if str(k or "").strip()}):
        resolved[f"tt:{raw_tt}"] = _pick_string(repos, raw_tt)

    # Class display names + cleaned skill tree tab names
    for cls in class_records:
        cname = _pick_string(repos, cls.name_key) or cls.fallback_name or cls.code
        resolved[f"class.{cls.code}"] = cname
        for idx, tab_key in cls.tab_keys:
            raw_tab = _pick_string(repos, tab_key)
            cleaned = _clean_tab_label(raw_tab)
            if cleaned and cleaned.casefold() != tab_key.casefold():
                resolved[f"tab.{cls.code}.{idx}"] = cleaned

    # Damage element labels
    for raw_el in sorted({str(c or "").strip() for c in element_codes if str(c or "").strip()}):
        label = ""
        for candidate in repos:
            label = resolve_element_name(candidate, raw_el)
            if label:
                break
        resolved[f"elem.{raw_el.casefold()}"] = label or raw_el

    # Formatted synergy chip descriptions
    for syn_key, effect_key, kind, formatted_vals, all_numeric in synergy_effect_specs:
        if not syn_key:
            continue
        if kind == "18":
            resolved[syn_key] = "Listed in tooltip"
            continue
        raw_effect = _pick_string(repos, effect_key) or effect_key
        effect = re.sub(r"^(?:%s|%0)\s*[:：]?\s*", "", raw_effect)
        pos_slots = _POSITIONAL_NUMBER_RE.findall(effect)
        slots = _TOOLTIP_NUMBER_RE.findall(effect)
        vals = list(formatted_vals)
        if all_numeric and vals:
            max_pos = max((int(idx) for _plus, idx in pos_slots), default=0)
            if pos_slots and max_pos <= len(vals):
                text = _POSITIONAL_NUMBER_RE.sub(
                    lambda m: _with_plus(vals[int(m.group(2)) - 1], bool(m.group(1))),
                    effect,
                ).replace("%%", "%")
            elif slots and len(slots) == len(vals):
                val_iter = iter(vals)
                text = _TOOLTIP_NUMBER_RE.sub(
                    lambda m: _with_plus(next(val_iter), "+" in m.group(0)),
                    effect,
                ).replace("%%", "%")
            else:
                text = f"{effect.replace('%%', '%')} · Source inputs: {', '.join(vals)}"
        elif vals:
            text = f"{effect.replace('%%', '%')} · Source inputs: {', '.join(vals)}"
        else:
            text = effect.replace("%%", "%")
        resolved[syn_key] = text

    if classic_effect_labels:
        for eff_key, label in classic_effect_labels.items():
            if eff_key and label:
                resolved[eff_key] = str(label)
    if classic_effect_label_specs:
        for eff_key, label in resolve_classic_effect_labels(repo, classic_effect_label_specs).items():
            if eff_key and label:
                resolved[eff_key] = str(label)

    return resolved

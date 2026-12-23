"""Site-wide search index for the header search box.

The index is split so every locale shares one list of entries:

* ``data/search-index.json`` (written once): ``[[id, kind, url], ...]``. A ``url`` ending in
  ``?q=`` gets the entry's display name appended in the browser, so the target page opens
  filtered to it in the reader's language; other urls (``#anchor``) are used as-is.
* ``assets/locales/search/<locale>.json``: ``{id: display name}`` for that locale.

Entries come from the page payloads the generator already writes, so they carry string keys
(``name_key``) that resolve through the section strings packs, plus an English fallback.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Optional

from d2lib.domain.recipes import clean_recipe_display_text


class SearchEntry(NamedTuple):
    id: str
    kind: str
    url: str
    section: str  # strings pack that resolves name_key
    name_key: str
    fallback: str


def _text(value: Any) -> str:
    return str(value or "").strip()


def build_search_entries(payloads: Mapping[str, Any]) -> List[SearchEntry]:
    """Collect one entry per named thing across the item, skill and world payloads."""
    entries: List[SearchEntry] = []
    seen: set = set()

    def add(kind: str, url: str, section: str, name_key: Any, fallback: Any, ident: Optional[str] = None) -> None:
        key, name = _text(name_key), _text(fallback)
        if not key and not name:
            return
        entry_id = f"{kind}:{ident or key or name}"
        if entry_id in seen:
            return
        seen.add(entry_id)
        entries.append(SearchEntry(entry_id, kind, url, section, key, name or key))

    items = (payloads.get("items") or {}).get("families") or {}
    for entry in items.get("unique") or ():
        add("unique", "items/?q=", "items", entry.get("name_key"), entry.get("fallback_name"))
    for set_entry in (payloads.get("sets") or {}).get("sets") or ():
        add("set", f"sets/#{_text(set_entry.get('anchor'))}", "items",
            set_entry.get("name_key"), set_entry.get("fallback_name"), _text(set_entry.get("anchor")) or None)
        for member in set_entry.get("members") or ():
            add("set_item", f"sets/#{_text(set_entry.get('anchor'))}", "items",
                member.get("name_key"), member.get("fallback_name"))
    for entry in (payloads.get("runewords") or {}).get("runewords") or ():
        add("runeword", "runewords/?q=", "items", entry.get("name_key"), entry.get("fallback_name"))
    for family in (payloads.get("bases") or {}).get("families") or ():
        for member in family.get("members") or ():
            add("base", "bases/?q=", "bases", member.get("name_key"), member.get("fallback_name"))
    for group in (payloads.get("gems") or {}).get("groups") or ():
        for member in group.get("members") or ():
            add("gem", "gems-runes/?q=", "misc", member.get("name_key"), member.get("fallback_name"))
    for group in (payloads.get("misc") or {}).get("groups") or ():
        for member in group.get("members") or ():
            add("misc", "misc/?q=", "misc", member.get("name_key"), member.get("fallback_name"))
    for cls in (payloads.get("skills") or {}).get("classes") or ():
        slug = _text(cls.get("class_slug"))
        if not slug:
            continue
        add("class", f"classes/{slug}/", "skills", cls.get("name_key"), cls.get("fallback_name"), slug)
        for skill in cls.get("skills") or ():
            skill_slug = _text(skill.get("slug"))
            if skill_slug:
                add("skill", f"classes/{slug}/#{skill_slug}", "skills",
                    skill.get("name_key"), skill.get("fallback_name") or skill.get("id"), f"{slug}/{skill_slug}")
    # Many monster rows share a display name (difficulty / variant copies): one entry per name.
    for monster in (payloads.get("bestiary") or {}).get("monsters") or ():
        add("monster", "bestiary/?q=", "bestiary", monster.get("name_key"), monster.get("name_key"))
    for area in (payloads.get("areas") or {}).get("areas") or ():
        add("area", "areas/?q=", "areas", area.get("name_key"), area.get("name_key"))
    return entries


def index_rows(entries: Iterable[SearchEntry]) -> List[List[str]]:
    return [[entry.id, entry.kind, entry.url] for entry in entries]


def localized_names(entries: Iterable[SearchEntry], domain_strings: Mapping[str, Mapping[str, str]]) -> Dict[str, str]:
    names: Dict[str, str] = {}
    for entry in entries:
        pack = domain_strings.get(entry.section) or {}
        # Shown and matched without BK's loot-filter bullets ("•••Ber Rune (30)•••").
        names[entry.id] = clean_recipe_display_text(_text(pack.get(entry.name_key)) or entry.fallback)
    return names

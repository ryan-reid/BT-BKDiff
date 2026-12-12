"""Page models with stable translation bindings (wiki pipeline 4/6).

A page model separates the *stable* facts of a page (identity, route, comparison
state, sort/filter keys, revision identity) from the *localized* text and
attribute values, which are carried as explicit keyed bindings.  The same model
therefore drives every locale, and the publisher can enumerate bindings and
detect duplicate keys or unresolved required fields.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from d2lib.wiki.item_helpers import item_identity

#: A binding key identifies (entity identity, field, occurrence).
BindingKey = Tuple[Any, ...]


def _sortable_segment(value: Any) -> Tuple[int, int, str]:
    """A sort key segment that orders ints numerically and mixed int/str without TypeError."""
    if isinstance(value, int) and not isinstance(value, bool):
        return (0, value, "")
    return (1, 0, str(value))


@dataclass(frozen=True)
class Binding:
    """One localized value bound to a stable key."""

    key: BindingKey
    value: str
    kind: str = "text"  # "text" | "attr"


@dataclass
class PageModel:
    """Stable page facts plus a set of localized bindings."""

    identity: str
    family: str
    route: str
    status: str
    sort_key: str
    filter_keys: Tuple[Any, ...]
    revision_id: str
    bindings: Dict[BindingKey, Binding] = field(default_factory=dict)
    required_bindings: Tuple[BindingKey, ...] = ()
    revision: Dict[str, Any] = field(default_factory=dict)
    comparison_statuses: List[Tuple[str, int, str]] = field(default_factory=list)

    def add_binding(self, key: Iterable[Any], value: Any, kind: str = "text") -> None:
        """Bind a localized value; duplicate keys raise (they are ambiguous)."""
        clean = tuple(key)
        if clean in self.bindings:
            raise ValueError(f"Duplicate binding key {clean!r}")
        self.bindings[clean] = Binding(clean, str(value), kind)

    def collect_bindings(self) -> List[Binding]:
        """All bindings in a stable order, for publisher enumeration."""
        return sorted(
            self.bindings.values(),
            key=lambda b: (tuple(_sortable_segment(part) for part in b.key), b.kind),
        )

    def unresolved(self) -> List[BindingKey]:
        """Required bindings that were never provided."""
        return [key for key in self.required_bindings if key not in self.bindings]

    def stable(self) -> Dict[str, Any]:
        """The locale-neutral model fields (no localized text)."""
        return {
            "identity": self.identity,
            "family": self.family,
            "route": self.route,
            "status": self.status,
            "sort_key": self.sort_key,
            "filter_keys": list(self.filter_keys),
            "revision_id": self.revision_id,
            "revision": {k: (dict(v) if isinstance(v, dict) else v) for k, v in self.revision.items()},
            "comparison_statuses": [list(row) for row in self.comparison_statuses],
        }


def build_item_page_model(
    entry: Dict[str, Any],
    family: str,
    *,
    route: str = "",
    status: str = "",
) -> PageModel:
    """Build a page model from an analyzed item entry.

    Stable facts come from canonical fields; localized labels become bindings.
    """
    identity = str(item_identity(entry, family) or entry.get("id") or entry.get("identity") or "")
    sort_key = str(entry.get("canonical_name") or identity or "").casefold()
    raw_row = entry.get("raw_row") or {}
    revision_id = str(raw_row.get("Name" if family == "runeword" else "index", "")).strip()

    filter_keys: Tuple[Any, ...] = (
        str(entry.get("item_type_code", "")).strip(),
        str(raw_row.get("set", "")).strip() if family == "set" else "",
    )

    model = PageModel(
        identity=identity,
        family=family,
        route=route,
        status=status,
        sort_key=sort_key,
        filter_keys=filter_keys,
        revision_id=revision_id,
        required_bindings=((identity, "title"),),
    )

    # Localized text bindings (canonical values here; per-locale resolution is a
    # separate pass in the publisher).
    model.add_binding((identity, "title"), entry.get("display_name") or entry.get("name") or identity, "text")
    for occurrence, prop in enumerate(entry.get("properties", [])):
        text = str(prop.get("resolved_text", "")).strip()
        if text:
            model.add_binding((identity, "property", occurrence), text, "text")
    return model


def build_item_index_model(page_entry: Dict[str, Any], family: str) -> PageModel:
    """Build a page model from a shaped index entry (the renderer input).

    ``page_entry`` is the dict produced by ``_write_item_pages``: it already
    mixes stable facts with localized labels; this splits them into the model.
    """
    identity = str(page_entry.get("identity") or "")
    history = page_entry.get("history") or {}
    revision_id = str(history.get("id") or "")

    model = PageModel(
        identity=identity,
        family=family,
        route=str(page_entry.get("href") or ""),
        status=str(page_entry.get("status") or ""),
        sort_key=identity.casefold(),
        filter_keys=(
            tuple(p for p in str(page_entry.get("item_group", "")).split("|") if p),
            tuple(p for p in str(page_entry.get("item_type", "")).split("|") if p),
        ),
        revision_id=revision_id,
        required_bindings=((identity, "title"),),
    )

    model.add_binding((identity, "title"), page_entry.get("title") or "", "text")
    model.add_binding((identity, "summary"), page_entry.get("summary") or "", "text")
    model.add_binding((identity, "search"), page_entry.get("search_text") or "", "attr")
    model.add_binding((identity, "drop_level"), page_entry.get("drop_level_label") or "", "text")
    for occurrence, text in enumerate(page_entry.get("properties", []) or []):
        model.add_binding((identity, "property", occurrence), text, "text")

    # Revision payload: stable commit/link facts (dates are presentation).
    model.revision = {
        "coverage": str(history.get("coverage") or ""),
        "first": _event_stable(history.get("first")),
        "last_change": _event_stable(history.get("last_change")),
    }

    # Comparison rows: status is stable; label/old/new are localized bindings.
    for kind in ("stat_rows", "property_rows"):
        for occurrence, row in enumerate(page_entry.get(kind, []) or []):
            model.comparison_statuses.append((kind, occurrence, str(row.get("status") or "")))
            model.add_binding((identity, kind, occurrence, "label"), row.get("label") or "", "text")
            model.add_binding((identity, kind, occurrence, "old"), row.get("old") or "", "text")
            model.add_binding((identity, kind, occurrence, "new"), row.get("new") or "", "text")
    return model


def _event_stable(event: Any) -> Optional[Dict[str, str]]:
    if not event:
        return None
    return {
        "kind": str(event.get("kind") or ""),
        "commit": str(event.get("commit") or ""),
        "short_commit": str(event.get("short_commit") or ""),
        "url": str(event.get("url") or ""),
        "release": str(event.get("release") or ""),
    }

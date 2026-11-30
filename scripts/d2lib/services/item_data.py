"""Single per-repository resolution facade.

``ItemDataService`` owns one :class:`PropertyResolverService`, one
:class:`ItemTypeTaxonomy`, and the shared base-item / canonical lookups, so
analyzers and the wiki builder read from the same backend instead of each
constructing their own resolver/taxonomy (which re-loads the same tables).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from d2lib.repository import D2RepositoryProtocol, resolve_localized_string
from d2lib.services.item_types import ItemTypeTaxonomy
from d2lib.services.resolver import PropertyResolverService, resolve_property_sequence


class ItemDataService:
    """Owns resolver + taxonomy + base-item name lookup for a single repo."""

    def __init__(
        self,
        repo: D2RepositoryProtocol,
        property_groups: Optional[List[Dict[str, str]]] = None,
    ) -> None:
        self.repo = repo
        self.resolver = PropertyResolverService(repo, property_groups)
        self.taxonomy = ItemTypeTaxonomy(repo)
        self._base_item_by_code: Dict[str, str] = self._build_base_item_lookup()
        self._canonical_resolver: Optional[PropertyResolverService] = None

    # -- base item names (single implementation) -------------------------

    def _build_base_item_lookup(self) -> Dict[str, str]:
        lookup: Dict[str, str] = {}
        for table in ("weapons", "armor", "misc"):
            for row in self.repo.get_excel_table(table):
                code = str(row.get("code", "") or "").strip().casefold()
                if not code or code in lookup:
                    continue
                namestr = str(row.get("namestr", "") or "").strip()
                raw_name = str(row.get("name", "") or "").strip()
                localized = (
                    resolve_localized_string(self.repo, namestr)
                    or resolve_localized_string(self.repo, raw_name)
                    or raw_name
                    or namestr
                )
                if localized:
                    lookup[code] = localized
        return lookup

    def base_item_name(self, code: str) -> str:
        return self._base_item_by_code.get(str(code or "").strip().casefold(), "")

    # -- property resolution ---------------------------------------------

    def resolve_property_sequence(self, raw_props: List[Any]) -> List[Dict[str, Any]]:
        return resolve_property_sequence(self.resolver, raw_props)

    def resolve_property(self, code: str, param: str, min_val: str, max_val: str) -> Dict[str, Any]:
        return self.resolver.resolve_property(code, param, min_val, max_val)

    # -- canonical (enUS) resolution -------------------------------------

    def canonical_resolver(self) -> PropertyResolverService:
        """Return a resolver backed by canonical enUS strings, built once."""
        if self._canonical_resolver is None:
            groups = getattr(self.resolver, "property_groups", None)
            groups_list = list(groups.values()) if isinstance(groups, dict) else groups
            self._canonical_resolver = PropertyResolverService(
                _CanonicalRepoView(self.repo), property_groups=groups_list
            )
        return self._canonical_resolver


class _CanonicalRepoView:
    """Lightweight read-only view exposing canonical enUS strings from an existing repo."""

    def __init__(self, repo: Any) -> None:
        self._repo = repo
        self.mpq_path = getattr(repo, "mpq_path", "")
        self.strings = dict(getattr(repo, "canonical_strings", None) or {})
        self.canonical_strings = self.strings

    def get_excel_table(self, table_name: str) -> List[Dict[str, str]]:
        return self._repo.get_excel_table(table_name)

    def get_string(self, key: str) -> str:
        if not key:
            return ""
        getter = getattr(self._repo, "get_canonical_string", None)
        if callable(getter):
            val = getter(key)
            if val:
                return val
        return self._repo.get_string(key)

    def get_canonical_string(self, key: str) -> str:
        return self.get_string(key)

    def load_tsv(self, file_path: str) -> List[Dict[str, str]]:
        loader = getattr(self._repo, "load_tsv", None)
        return loader(file_path) if callable(loader) else []

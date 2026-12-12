"""Locale-neutral item domain analysis (wiki pipeline 2/6).

``ItemDomainService`` joins the phase-1 table snapshots into stable,
locale-neutral item facts: identity, relationships (item → base / set /
runes / item-type), and structured property signatures.  It performs no
string localization, so one- and 13-locale builds compute the same number of
domain-analysis calls.  Localized labels are produced in a separate pass.
"""

from __future__ import annotations

import os
import re
import threading
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple, TypedDict

from d2lib.models import ItemPropertySignature
from d2lib.repository import D2RepositoryProtocol
from d2lib.services.item_types import ItemTypeTaxonomy
from d2lib.services.resolver import (
    PropertyResolverService,
    load_property_groups,
    resolve_property_sequence,
)
from d2lib.services.slots import iter_property_slots
from d2lib.snapshot import get_source_snapshot
from d2lib.utils import slugify
from d2lib.wiki.item_helpers import should_include_item

ITEM_FAMILIES: Tuple[str, ...] = ("unique", "set", "runeword")

_FACET_ELEMENT_RE = re.compile(r"^(?:dmg|pierce|extra)-(ltng|cold|fire|pois|mag)$")

#: Tables whose content drives item domain analysis (used as the cache key).
#: Includes every table PropertyResolverService reads during property resolution.
DOMAIN_TABLES: Tuple[str, ...] = (
    "uniqueitems", "setitems", "runes", "sets", "armor", "weapons", "misc",
    "itemtypes", "gems", "properties", "itemstatcost", "propertygroups", "skills",
    "skilldesc", "charstats", "monstats", "montype", "states",
)


class ItemDomainProperty(TypedDict, total=False):
    """A structured, locale-neutral property signature."""

    kind: str                 # "struct" | "text"
    code: str                 # canonical lowercased property code
    param: str                # canonical lowercased parameter key
    min_val: str
    max_val: str
    resolved_text: str        # canonical (enUS) text; "" for struct kinds
    numeric_values: Tuple[float, ...]


class ItemDomainRecord(TypedDict, total=False):
    """Locale-neutral facts for a single item."""

    family: str
    identity: str             # disambiguated, unique-within-source key
    base_identity: str        # base ``family|slug(id)`` key (before disambiguation)
    source_table: str
    source_order: int
    name_key: str             # string reference for the display name

    base_code: str
    item_type_code: str
    level_req: str
    properties: List[ItemDomainProperty]
    raw_prop_codes: List[str]  # raw source slot codes (for disambiguation)

    # string references for localized labels
    base_name_key: str
    set_name_key: str

    # set items
    set_id: str
    partial_set_bonuses: List[Dict[str, Any]]

    # runewords
    runes: List[str]
    rune_name_keys: List[str]
    itype_codes: List[str]
    required_level: str
    rune_properties: List[Dict[str, Any]]


class ItemDomainService:
    """Analyzes one source snapshot into locale-neutral item records."""

    def __init__(self, repo: D2RepositoryProtocol) -> None:
        self.repo = repo
        self.resolver = PropertyResolverService(repo, load_property_groups(repo), localize=False)
        self.taxonomy = ItemTypeTaxonomy(repo)
        self.armor = {row["code"]: row for row in repo.get_excel_table("armor") if row.get("code")}
        self.weapons = {row["code"]: row for row in repo.get_excel_table("weapons") if row.get("code")}
        self.misc = {row["code"]: row for row in repo.get_excel_table("misc") if row.get("code")}
        self.item_types = {row["Code"]: row for row in repo.get_excel_table("itemtypes") if row.get("Code")}
        self.sets: Dict[str, Dict[str, str]] = {}
        for row in repo.get_excel_table("sets"):
            index_key = str(row.get("index", "")).strip()
            name_key = str(row.get("name", "")).strip()
            if index_key and index_key not in self.sets:
                self.sets[index_key] = row
            if name_key and name_key not in self.sets:
                self.sets[name_key] = row
        self.set_members_by_set: Dict[str, List[Dict[str, str]]] = {}
        for set_item_row in repo.get_excel_table("setitems"):
            s_id = str(set_item_row.get("set", "")).strip()
            if s_id:
                self.set_members_by_set.setdefault(s_id, []).append(set_item_row)
        self.gems = {row["code"]: row for row in repo.get_excel_table("gems") if row.get("code")}
        self._records: Optional[Dict[str, List[ItemDomainRecord]]] = None
        self._lock = threading.Lock()

    # -- public ---------------------------------------------------------

    def analyze(self) -> Dict[str, List[ItemDomainRecord]]:
        """Return the cached item records, computing them on first call."""
        with self._lock:
            if self._records is None:
                self._records = self._compute()
                _bump_analysis_calls()
        return self._records

    # -- helpers ---------------------------------------------------------

    def _base_row(self, code: str) -> Dict[str, str]:
        return self.armor.get(code) or self.weapons.get(code) or self.misc.get(code) or {}

    def _item_type_code(self, code: str) -> str:
        return str(self._base_row(code).get("type", "")).strip().lower()

    def _base_name_key(self, code: str) -> str:
        row = self._base_row(code)
        return str(row.get("namestr", "") or row.get("name", "")).strip()

    def _set_name_key(self, set_id: str) -> str:
        info = self.sets.get(str(set_id or "").strip(), {})
        return str(info.get("name", "") or str(set_id or "").strip()).strip()

    def _identity(self, entry_id: str, family: str, raw_row: Dict[str, str]) -> str:
        if family == "runeword":
            star_name = str(raw_row.get("*Rune Name", "")).strip()
            if star_name:
                return f"runeword|{slugify(star_name)}"
        return f"{family}|{slugify(str(entry_id or '').strip())}"

    @staticmethod
    def _signature(prop: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        signature = ItemPropertySignature.build(prop)
        if not signature.code:
            return None
        return {
            "kind": signature.kind,
            "code": signature.code,
            "param": signature.param,
            "min_val": signature.min_val,
            "max_val": signature.max_val,
            # canonical (enUS) text: captures the value of "text"-kind fallback
            # properties without depending on the localized repo.
            "resolved_text": signature.resolved_text,
            "numeric_values": tuple(signature.numeric_values),
        }

    def _signatures(self, raw_props: List[Tuple[str, str, str, str]]) -> List[ItemDomainProperty]:
        resolved = resolve_property_sequence(self.resolver, raw_props)
        return [sig for sig in (self._signature(prop) for prop in resolved) if sig is not None]

    def _discriminator(self, record: ItemDomainRecord) -> str:
        """Mirror ``duplicate_item_discriminator`` from the raw slot codes."""
        code = str(record.get("base_code", "")).strip().lower()
        prop_codes = [str(p) for p in record.get("raw_prop_codes", []) if p]
        element = ""
        trigger = ""
        for prop_code in prop_codes:
            match = _FACET_ELEMENT_RE.match(prop_code)
            if match and not element:
                element = match.group(1)
            elif prop_code == "death-skill" and not trigger:
                trigger = "die"
            elif prop_code == "levelup-skill" and not trigger:
                trigger = "levelup"
        if element and trigger:
            return f"{code}:{element}-{trigger}" if code else f"{element}-{trigger}"
        if code:
            return code
        return "+".join(sorted(prop_codes))

    def _disambiguate(self, records: List[ItemDomainRecord], family: str) -> None:
        counts = Counter(str(rec.get("identity", "")) for rec in records)
        dup_ids = {key for key, value in counts.items() if value > 1}
        seen: Dict[str, bool] = {}
        for rec in records:
            rec["base_identity"] = rec["identity"]
            base = str(rec["identity"])
            if base not in dup_ids:
                continue
            disc = self._discriminator(rec)
            root = f"{base}|{disc}" if disc else base
            final = root
            suffix = 2
            while final in seen:
                final = f"{root}#{suffix}"
                suffix += 1
            seen[final] = True
            rec["identity"] = final

    # -- family extraction ----------------------------------------------

    def _compute(self) -> Dict[str, List[ItemDomainRecord]]:
        records: Dict[str, List[ItemDomainRecord]] = {family: [] for family in ITEM_FAMILIES}
        for order, row in enumerate(self.repo.get_excel_table("uniqueitems")):
            if row.get("disabled") == "1":
                continue
            record = self._domain_unique(row, order)
            if record is not None:
                records["unique"].append(record)
        for order, row in enumerate(self.repo.get_excel_table("runes")):
            if row.get("complete") != "1":
                continue
            record = self._domain_runeword(row, order)
            if record is not None:
                records["runeword"].append(record)
        for order, row in enumerate(self.repo.get_excel_table("setitems")):
            record = self._domain_set_item(row, order)
            if record is not None:
                records["set"].append(record)
        for family in ITEM_FAMILIES:
            self._disambiguate(records[family], family)
        return records

    def _domain_unique(self, row: Dict[str, str], order: int) -> Optional[ItemDomainRecord]:
        idx = str(row.get("index", "")).strip()
        item_code = str(row.get("code", "")).strip()
        raw_props = list(iter_property_slots(row, "prop{i}", "par{i}", "min{i}", "max{i}", 12))
        properties = self._signatures(raw_props)
        pseudo = {"id": idx, "raw_row": row, "properties": properties, "runes": [], "base_items": []}
        if not should_include_item(pseudo, "unique"):
            return None
        return {
            "family": "unique",
            "identity": self._identity(idx, "unique", row),
            "source_table": "uniqueitems",
            "source_order": order,
            "name_key": idx,
            "base_code": item_code,
            "item_type_code": self._item_type_code(item_code),
            "level_req": str(row.get("lvl req", "")).strip(),
            "properties": properties,
            "base_name_key": self._base_name_key(item_code),
            "raw_prop_codes": [str(code).strip().lower() for code, _, _, _ in raw_props],
        }

    def _domain_runeword(self, row: Dict[str, str], order: int) -> Optional[ItemDomainRecord]:
        rw_key = str(row.get("Name", "")).strip()
        rune_codes = [
            str(row.get(f"Rune{i}", "")).strip()
            for i in range(1, 7)
            if str(row.get(f"Rune{i}", "")).strip() not in ("", "xxx")
        ]
        rune_name_keys = [f"{code}L" for code in rune_codes]
        rune_levels: List[int] = []
        for code in rune_codes:
            try:
                rune_levels.append(int(self.misc.get(code, {}).get("levelreq", "") or 0))
            except ValueError:
                pass
        raw_props = list(iter_property_slots(row, "T1Code{i}", "T1Param{i}", "T1Min{i}", "T1Max{i}", 7))
        properties = self._signatures(raw_props)
        itype_codes = [
            str(row.get(f"itype{i}", "")).strip()
            for i in range(1, 7)
            if str(row.get(f"itype{i}", "")).strip() not in ("", "xxx")
        ]
        rune_properties = self._domain_rune_properties(row, itype_codes)

        pseudo = {
            "id": rw_key,
            "raw_row": row,
            "properties": properties,
            "runes": rune_codes,
            "base_items": itype_codes,
        }
        if not should_include_item(pseudo, "runeword"):
            return None
        return {
            "family": "runeword",
            "identity": self._identity(rw_key, "runeword", row),
            "source_table": "runes",
            "source_order": order,
            "name_key": rw_key,
            "base_code": "",
            "item_type_code": "",
            "level_req": "",
            "properties": properties,
            "base_name_key": "",
            "set_name_key": "",
            "runes": rune_codes,
            "rune_name_keys": rune_name_keys,
            "itype_codes": itype_codes,
            "required_level": str(max(rune_levels)) if rune_levels else "",
            "rune_properties": rune_properties,
        }

    def _domain_runeword_socket_group(self, item_type_code: str) -> str:
        categories = self._runeword_categories(item_type_code)
        if categories & {"r_mel", "r_mis"}:
            return "weapon"
        if "r_off" in categories:
            return "shield"
        if categories & {"r_arm", "r_hel"}:
            return "helm"
        chain = set(self.taxonomy.chain(item_type_code))
        if chain & {
            "weap", "mele", "miss", "swor", "axe", "mace", "club", "hamm",
            "scep", "wand", "staf", "bow", "xbow", "spea", "pole", "knif",
            "jave", "tkni", "taxe", "h2h", "h2h2", "orb", "abow", "aspe", "ajav",
            "amaz", "assn", "sorc",
        }:
            return "weapon"
        if chain & {"shld", "shie", "ashd", "head", "grim", "pala", "necr"}:
            return "shield"
        if chain & {"tors", "helm", "circ", "pelt", "phlm", "armo", "barb", "drui"}:
            return "helm"
        return ""

    def _runeword_categories(self, item_type_code: str, seen: Optional[set[str]] = None) -> set[str]:
        if not item_type_code:
            return set()
        seen = seen or set()
        if item_type_code in seen:
            return set()
        seen.add(item_type_code)
        item_type = self.item_types.get(item_type_code, {})
        categories = {
            category
            for category in [
                str(item_type.get("RunewordCategory1", "")).strip(),
                str(item_type.get("RunewordCategory2", "")).strip(),
            ]
            if category
        }
        for equiv_key in ("Equiv1", "Equiv2"):
            categories.update(self._runeword_categories(str(item_type.get(equiv_key, "")).strip(), seen))
        return categories

    def _domain_rune_properties(
        self,
        row: Dict[str, str],
        itype_codes: List[str],
    ) -> List[Dict[str, Any]]:
        socket_groups: List[str] = []
        for type_code in itype_codes:
            group = self._domain_runeword_socket_group(type_code)
            if group and group not in socket_groups:
                socket_groups.append(group)
        if not socket_groups:
            return []

        results: List[Dict[str, Any]] = []
        for socket_group in socket_groups:
            for i in range(1, 7):
                rune_code = str(row.get(f"Rune{i}", "")).strip()
                if not rune_code or rune_code == "xxx":
                    continue
                gem_row = self.gems.get(rune_code)
                if not gem_row:
                    continue
                raw_rune_props = list(iter_property_slots(
                    gem_row,
                    f"{socket_group}Mod" + "{i}" + "Code",
                    f"{socket_group}Mod" + "{i}" + "Param",
                    f"{socket_group}Mod" + "{i}" + "Min",
                    f"{socket_group}Mod" + "{i}" + "Max",
                    3,
                ))
                properties = self._signatures(raw_rune_props)
                if properties:
                    results.append({
                        "rune_code": rune_code,
                        "socket_group": socket_group,
                        "properties": properties,
                    })
        return results

    def _domain_set_item(self, row: Dict[str, str], order: int) -> Optional[ItemDomainRecord]:
        idx = str(row.get("index", "")).strip()
        raw_props = [
            (row.get(f"prop{i}", ""), row.get(f"par{i}", ""), row.get(f"min{i}", ""), row.get(f"max{i}", ""))
            for i in range(1, 10)
            if row.get(f"prop{i}", "").strip() and row.get(f"prop{i}", "").strip() != "xxx"
        ]
        properties = self._signatures(raw_props)

        set_id = str(row.get("set", "")).strip()
        add_func = str(row.get("add func", "") or "").strip()
        partners = [
            member for member in self.set_members_by_set.get(set_id, [])
            if str(member.get("index", "")).strip() != idx
        ]
        partial_bonuses: List[Dict[str, Any]] = []
        for i in range(1, 6):
            raw_piece_props = [
                (
                    row.get(f"aprop{i}{suffix}", ""),
                    row.get(f"apar{i}{suffix}", ""),
                    row.get(f"amin{i}{suffix}", ""),
                    row.get(f"amax{i}{suffix}", ""),
                )
                for suffix in ("a", "b")
                if row.get(f"aprop{i}{suffix}", "").strip()
                and row.get(f"aprop{i}{suffix}", "").strip() not in ("xxx", "0")
            ]
            piece_properties = self._signatures(raw_piece_props)
            if not piece_properties:
                continue
            if add_func in ("", "0"):
                properties.extend(piece_properties)
            elif add_func == "1":
                bonus: Dict[str, Any] = {"count": 2, "properties": piece_properties}
                if i - 1 < len(partners):
                    partner_idx = str(partners[i - 1].get("index", "")).strip()
                    if partner_idx:
                        bonus["partner_id"] = partner_idx
                partial_bonuses.append(bonus)
            else:
                partial_bonuses.append({"count": i + 1, "properties": piece_properties})

        item_code = str(row.get("item", "")).strip()
        pseudo = {
            "id": idx,
            "raw_row": row,
            "properties": properties,
            "runes": [],
            "base_items": [],
        }
        if not should_include_item(pseudo, "set"):
            return None
        return {
            "family": "set",
            "identity": self._identity(idx, "set", row),
            "source_table": "setitems",
            "source_order": order,
            "name_key": idx,
            "base_code": item_code,
            "item_type_code": self._item_type_code(item_code),
            "level_req": str(row.get("lvl req", "")).strip(),
            "properties": properties,
            "base_name_key": self._base_name_key(item_code),
            "set_id": set_id,
            "set_name_key": self._set_name_key(set_id),
            "partial_set_bonuses": partial_bonuses if partial_bonuses else [],
            "raw_prop_codes": [str(code).strip().lower() for code, _, _, _ in raw_props],
        }


# -- process-wide cache (keyed by source-snapshot content) --------------

_domain_cache: Dict[Tuple[str, ...], ItemDomainService] = {}
_domain_lock = threading.Lock()
_analysis_calls = 0


def _bump_analysis_calls() -> None:
    global _analysis_calls
    _analysis_calls += 1


def domain_analysis_calls() -> int:
    """Number of item domain analyses actually computed in this process."""
    return _analysis_calls


def reset_domain_cache() -> None:
    """Drop cached analyses and reset the call counter (test isolation)."""
    global _analysis_calls
    with _domain_lock:
        _domain_cache.clear()
    _analysis_calls = 0


def _norm_root(path: str) -> str:
    return os.path.abspath(path) if path else ""


def _domain_key(repo: D2RepositoryProtocol) -> Tuple[str, ...]:
    # Include the source roots so distinct (possibly table-less) sources never
    # collide on an all-empty fingerprint key.
    roots = (
        _norm_root(getattr(repo, "mpq_path", "") or ""),
        _norm_root(getattr(repo, "supplemental_path", "") or ""),
    )
    snapshot = get_source_snapshot(
        getattr(repo, "mpq_path", ""),
        getattr(repo, "supplemental_path", ""),
    )
    return roots + tuple(snapshot.fingerprint(table) for table in DOMAIN_TABLES)


def get_item_domain_service(repo: D2RepositoryProtocol) -> ItemDomainService:
    """Return the shared, cached :class:`ItemDomainService` for a source snapshot."""
    if not getattr(repo, "mpq_path", ""):
        return ItemDomainService(repo)
    key = _domain_key(repo)
    with _domain_lock:
        service = _domain_cache.get(key)
        if service is None:
            service = ItemDomainService(repo)
            _domain_cache[key] = service
        return service

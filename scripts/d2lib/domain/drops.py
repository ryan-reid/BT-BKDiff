"""Pure Business layer for drop weight odds and treasure-class source graphs.

Accepts :class:`~d2lib.data.drops.DropsTablesRecord` inputs and emits
locale-neutral JSON-serializable reports. Zero ``repo``, zero ``locale``, and
zero localized prose, UI markup, or search blobs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from d2lib.data.drops import (
    MONSTER_TC_FIELDS,
    SUPERUNIQUE_TC_FIELDS,
    DropBaseItemRecord,
    DropsTablesRecord,
)
from d2lib.utils import slugify

_MONSTER_TC_LABEL_BY_FIELD: Dict[str, str] = dict(MONSTER_TC_FIELDS)
_SUPERUNIQUE_TC_LABEL_BY_FIELD: Dict[str, str] = dict(SUPERUNIQUE_TC_FIELDS)


@dataclass(frozen=True)
class DropWeightCandidate:
    """One weighted candidate within a base item pool."""

    id: str
    name_key: str
    fallback_name: str
    weight: int
    chance: float
    level: str
    level_req: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name_key": self.name_key,
            "fallback_name": self.fallback_name,
            "weight": self.weight,
            "chance": self.chance,
            "level": self.level,
            "level_req": self.level_req,
        }


@dataclass(frozen=True)
class DropWeightGroup:
    """Weighted candidate pool sharing a quality and base item code."""

    id: str
    quality: str
    base_code: str
    base_name_key: str
    candidate_count: int
    total_weight: int
    max_chance: float
    candidates: Tuple[DropWeightCandidate, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "quality": self.quality,
            "base_code": self.base_code,
            "base_name_key": self.base_name_key,
            "candidate_count": self.candidate_count,
            "total_weight": self.total_weight,
            "max_chance": self.max_chance,
            "candidates": [c.to_dict() for c in self.candidates],
        }


@dataclass(frozen=True)
class DropWeightsSummary:
    """Counts of weighted set and unique pools."""

    set_pools: int
    unique_pools: int
    total_pools: int

    def to_dict(self) -> Dict[str, int]:
        return {
            "set_pools": self.set_pools,
            "unique_pools": self.unique_pools,
            "total_pools": self.total_pools,
        }


@dataclass(frozen=True)
class DropWeightsReport:
    """Complete locale-neutral domain output for weighted candidate drop pools."""

    schema_version: int
    summary: DropWeightsSummary
    string_keys: Tuple[str, ...]
    base_item_chains: Tuple[Tuple[str, str, str], ...]
    item_fallbacks: Tuple[Tuple[str, str], ...]
    groups: Tuple[DropWeightGroup, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "summary": self.summary.to_dict(),
            "string_keys": list(self.string_keys),
            "groups": [g.to_dict() for g in self.groups],
        }


@dataclass(frozen=True)
class TreasureClassEntry:
    """Normalized drop entry within one Treasure Class."""

    slot: int
    raw: str
    code: str
    kind: str
    label_key: str
    prob: str
    modifiers: str
    source_kind: str
    # Auto item-group tokens ("bow45" = bows of item level 43-45): item type code and level.
    token_type: str = ""
    token_level: int = 0

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "slot": self.slot,
            "raw": self.raw,
            "code": self.code,
            "kind": self.kind,
            "label_key": self.label_key,
            "prob": self.prob,
            "modifiers": self.modifiers,
            "source_kind": self.source_kind,
        }
        if self.token_type:
            out["token_type"] = self.token_type
            out["token_level"] = self.token_level
        return out


# The game's automatic treasure classes are an item type code plus a level that is a
# multiple of 3; each holds that type's base items with item level (level-3, level].
_ITEM_GROUP_TOKEN_RE = re.compile(r"^([a-z]{3,4})(\d+)$")


def parse_item_group_token(code: str) -> Tuple[str, int]:
    """Split an auto item-group token like ``bow45`` into (``"bow"``, 45); ``("", 0)`` otherwise."""
    match = _ITEM_GROUP_TOKEN_RE.match(code or "")
    if not match or int(match.group(2)) % 3:
        return "", 0
    return match.group(1), int(match.group(2))


@dataclass(frozen=True)
class TreasureClassSourceLink:
    """Reverse reference pointing at a Treasure Class (parent TC, monster, or superunique)."""

    kind: str
    name_key: str
    label: str
    id: str = ""
    field: str = ""
    prob: str = ""
    guaranteed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "kind": self.kind,
            "name_key": self.name_key,
            "label": self.label,
        }
        if self.kind == "parent":
            data["prob"] = self.prob
            data["guaranteed"] = self.guaranteed
        elif self.kind == "monster":
            data["id"] = self.id
            data["field"] = self.field
        elif self.kind == "superunique":
            data["field"] = self.field
        return data


@dataclass(frozen=True)
class TreasureClassSummary:
    """Complete locale-neutral node in the Treasure Class graph."""

    name: str
    group: str
    level: str
    picks: str
    guaranteed_picks: bool
    no_drop: str
    quality_weights: Tuple[Tuple[str, str], ...]
    entries: Tuple[TreasureClassEntry, ...]
    parents: Tuple[TreasureClassSourceLink, ...]
    monster_sources: Tuple[TreasureClassSourceLink, ...]
    superunique_sources: Tuple[TreasureClassSourceLink, ...]
    sources: Tuple[TreasureClassSourceLink, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "group": self.group,
            "level": self.level,
            "picks": self.picks,
            "guaranteed_picks": self.guaranteed_picks,
            "no_drop": self.no_drop,
            "quality_weights": [{"quality": q, "value": v} for q, v in self.quality_weights],
            "entries": [e.to_dict() for e in self.entries],
            "parents": [p.to_dict() for p in self.parents],
            "monster_sources": [m.to_dict() for m in self.monster_sources],
            "superunique_sources": [s.to_dict() for s in self.superunique_sources],
            "sources": [s.to_dict() for s in self.sources],
        }


@dataclass(frozen=True)
class DropSourcesSummary:
    """Aggregate counts across the Treasure Class graph."""

    total_treasure_classes: int
    direct_item_refs: int
    nested_tc_refs: int
    monster_source_refs: int
    superunique_source_refs: int

    def to_dict(self) -> Dict[str, int]:
        return {
            "total_treasure_classes": self.total_treasure_classes,
            "direct_item_refs": self.direct_item_refs,
            "nested_tc_refs": self.nested_tc_refs,
            "monster_source_refs": self.monster_source_refs,
            "superunique_source_refs": self.superunique_source_refs,
        }


@dataclass(frozen=True)
class DropSourcesReport:
    """Complete locale-neutral domain output for Treasure Class drop sources."""

    schema_version: int
    summary: DropSourcesSummary
    string_keys: Tuple[str, ...]
    base_item_chains: Tuple[Tuple[str, str, str], ...]
    rows: Tuple[TreasureClassSummary, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "summary": self.summary.to_dict(),
            "string_keys": list(self.string_keys),
            "rows": [row.to_dict() for row in self.rows],
        }


def analyze_drop_weights(tables: DropsTablesRecord) -> DropWeightsReport:
    """Analyze conditional rarity weighting for base items with >=2 set/unique candidates."""
    base_by_code: Dict[str, DropBaseItemRecord] = {
        rec.code: rec for rec in tables.base_items
    }
    grouped: Dict[Tuple[str, str], List[Any]] = {}
    for item in tables.quality_items:
        if item.disabled or not item.spawnable or not item.base_code or item.rarity <= 0:
            continue
        if item.quality == "unique" and not item.has_props and not (item.level or "").strip():
            continue
        grouped.setdefault((item.quality, item.base_code), []).append(item)

    groups_with_sort: List[Tuple[Tuple[Any, ...], DropWeightGroup]] = []
    string_keys: set[str] = set()
    fallbacks: Dict[str, str] = {}
    chains_by_code: Dict[str, Tuple[str, str, str]] = {}

    for (quality, base_code), raw_candidates in grouped.items():
        if len(raw_candidates) < 2:
            continue
        total_weight = sum(c.rarity for c in raw_candidates)
        if total_weight <= 0:
            continue

        candidates_out: List[DropWeightCandidate] = []
        for item in raw_candidates:
            item_id = item.index or base_code
            name_key = item.index or item.fallback_name
            if name_key:
                string_keys.add(name_key)
                if item.fallback_name:
                    fallbacks.setdefault(name_key, item.fallback_name)
            candidates_out.append(
                DropWeightCandidate(
                    id=item_id,
                    name_key=name_key,
                    fallback_name=item.fallback_name,
                    weight=item.rarity,
                    chance=item.rarity / total_weight * 100,
                    level=item.level,
                    level_req=item.level_req,
                )
            )

        candidates_out.sort(
            key=lambda c: (-c.weight, c.name_key.casefold(), c.id.casefold())
        )
        max_chance = max(c.chance for c in candidates_out)
        base_rec = base_by_code.get(base_code)
        if base_rec is not None:
            chains_by_code[base_code] = (base_rec.code, base_rec.namestr, base_rec.raw_name)
            base_sort_name = base_rec.raw_name or base_rec.namestr or base_code
        else:
            chains_by_code[base_code] = (base_code, "", "")
            base_sort_name = base_code

        group = DropWeightGroup(
            id=f"{quality}-{slugify(base_code)}",
            quality=quality,
            base_code=base_code,
            base_name_key=f"base.{base_code}",
            candidate_count=len(candidates_out),
            total_weight=total_weight,
            max_chance=max_chance,
            candidates=tuple(candidates_out),
        )
        groups_with_sort.append(
            ((base_sort_name.casefold(), quality, -max_chance, base_code), group)
        )

    groups_with_sort.sort(key=lambda pair: pair[0])
    groups = tuple(group for _, group in groups_with_sort)
    set_pools = sum(1 for g in groups if g.quality == "set")
    unique_pools = sum(1 for g in groups if g.quality == "unique")

    return DropWeightsReport(
        schema_version=1,
        summary=DropWeightsSummary(
            set_pools=set_pools,
            unique_pools=unique_pools,
            total_pools=len(groups),
        ),
        string_keys=tuple(sorted(string_keys)),
        base_item_chains=tuple(chains_by_code[k] for k in sorted(chains_by_code)),
        item_fallbacks=tuple(sorted(fallbacks.items())),
        groups=groups,
    )


def _split_tc_entry(raw: str) -> Tuple[str, str]:
    cleaned = raw.strip()
    if len(cleaned) >= 2 and cleaned[0] == '"' and cleaned[-1] == '"':
        cleaned = cleaned[1:-1].strip()
    if "," not in cleaned:
        return cleaned, ""
    code, modifiers = cleaned.split(",", 1)
    return code.strip(), modifiers.strip()


def _is_guaranteed_picks(picks: str) -> bool:
    try:
        return int(str(picks or "").strip()) < 0
    except ValueError:
        return False


def analyze_drop_sources(tables: DropsTablesRecord) -> DropSourcesReport:
    """Build the locale-neutral Treasure Class graph, entry classifications, and sources."""
    tc_names = {tc.name for tc in tables.treasure_classes}
    base_by_code: Dict[str, DropBaseItemRecord] = {
        rec.code: rec for rec in tables.base_items
    }
    item_lookup: Dict[str, Dict[str, str]] = {}
    for rec in tables.base_items:
        item_lookup[rec.code] = {
            "label_key": f"base.{rec.code}",
            "source_kind": rec.source_kind,
            "is_base": "1",
        }
    for item in tables.quality_items:
        if not item.index or item.index in item_lookup:
            continue
        item_lookup[item.index] = {
            "label_key": item.index,
            "source_kind": item.quality,
            "is_base": "",
        }

    string_keys: set[str] = set()
    referenced_base_codes: set[str] = set()
    parent_links: Dict[str, List[TreasureClassSourceLink]] = {}
    monster_links: Dict[str, List[TreasureClassSourceLink]] = {}
    superunique_links: Dict[str, List[TreasureClassSourceLink]] = {}
    tc_entries_by_name: Dict[str, Tuple[TreasureClassEntry, ...]] = {}
    tc_guaranteed_by_name: Dict[str, bool] = {}

    for tc in tables.treasure_classes:
        guaranteed = _is_guaranteed_picks(tc.picks)
        tc_guaranteed_by_name[tc.name] = guaranteed
        parsed_entries: List[TreasureClassEntry] = []
        for raw_entry in tc.entries:
            code, modifiers = _split_tc_entry(raw_entry.raw)
            if code in tc_names:
                kind = "treasure_class"
                label_key = code
                source_kind = "treasure_class"
                parent_links.setdefault(code, []).append(
                    TreasureClassSourceLink(
                        kind="parent",
                        name_key=tc.name,
                        label="parent",
                        prob=raw_entry.prob,
                        guaranteed=guaranteed,
                    )
                )
            elif code in item_lookup:
                meta = item_lookup[code]
                kind = "item"
                label_key = meta["label_key"]
                source_kind = meta["source_kind"]
                if meta["is_base"]:
                    referenced_base_codes.add(code)
                elif label_key:
                    string_keys.add(label_key)
            else:
                kind = "token"
                label_key = code
                source_kind = "token"
            token_type, token_level = parse_item_group_token(code) if kind == "token" else ("", 0)
            parsed_entries.append(
                TreasureClassEntry(
                    slot=raw_entry.slot,
                    raw=raw_entry.raw,
                    code=code,
                    kind=kind,
                    label_key=label_key,
                    prob=raw_entry.prob,
                    modifiers=modifiers,
                    source_kind=source_kind,
                    token_type=token_type,
                    token_level=token_level,
                )
            )
        tc_entries_by_name[tc.name] = tuple(parsed_entries)

    for mon in tables.monsters:
        for field, tc_name in mon.tc_links:
            if tc_name not in tc_names:
                continue
            if mon.name_key:
                string_keys.add(mon.name_key)
            monster_links.setdefault(tc_name, []).append(
                TreasureClassSourceLink(
                    kind="monster",
                    name_key=mon.name_key,
                    label=_MONSTER_TC_LABEL_BY_FIELD.get(field, field),
                    id=mon.monster_id,
                    field=field,
                )
            )

    for su in tables.superuniques:
        for field, tc_name in su.tc_links:
            if tc_name not in tc_names:
                continue
            if su.name_key:
                string_keys.add(su.name_key)
            superunique_links.setdefault(tc_name, []).append(
                TreasureClassSourceLink(
                    kind="superunique",
                    name_key=su.name_key,
                    label=_SUPERUNIQUE_TC_LABEL_BY_FIELD.get(field, field),
                    field=field,
                )
            )

    rows_out: List[TreasureClassSummary] = []
    for tc in sorted(tables.treasure_classes, key=lambda rec: rec.name.lower()):
        parents = tuple(
            sorted(parent_links.get(tc.name, ()), key=lambda p: (p.name_key.lower(), p.prob))
        )
        m_sources = tuple(
            sorted(
                monster_links.get(tc.name, ()),
                key=lambda s: ((s.name_key or s.id).lower(), s.id.lower(), s.field),
            )
        )
        su_sources = tuple(
            sorted(
                superunique_links.get(tc.name, ()),
                key=lambda s: (s.name_key.lower(), s.field),
            )
        )
        rows_out.append(
            TreasureClassSummary(
                name=tc.name,
                group=tc.group,
                level=tc.level,
                picks=tc.picks,
                guaranteed_picks=tc_guaranteed_by_name[tc.name],
                no_drop=tc.no_drop,
                quality_weights=tc.quality_weights,
                entries=tc_entries_by_name[tc.name],
                parents=parents,
                monster_sources=m_sources,
                superunique_sources=su_sources,
                sources=(*parents, *m_sources, *su_sources),
            )
        )

    base_chains = tuple(
        (base_by_code[code].code, base_by_code[code].namestr, base_by_code[code].raw_name)
        for code in sorted(referenced_base_codes)
        if code in base_by_code
    )
    summary = DropSourcesSummary(
        total_treasure_classes=len(rows_out),
        direct_item_refs=sum(1 for r in rows_out for e in r.entries if e.kind == "item"),
        nested_tc_refs=sum(1 for r in rows_out for e in r.entries if e.kind == "treasure_class"),
        monster_source_refs=sum(len(r.monster_sources) for r in rows_out),
        superunique_source_refs=sum(len(r.superunique_sources) for r in rows_out),
    )
    return DropSourcesReport(
        schema_version=1,
        summary=summary,
        string_keys=tuple(sorted(string_keys)),
        base_item_chains=base_chains,
        rows=tuple(rows_out),
    )

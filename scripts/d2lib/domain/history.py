"""Pure, locale-neutral Business rules for Item History & Revision Diffing.

Strict Business boundary: defines canonical entity/field schema rules, deterministic SHA-256
fingerprints, change detection across stats/properties/availability, shared set bonus
collection, and history artifact summarization. Zero ``D2Repository`` calls, zero ``locale``
parameters, zero HTML/UI strings.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Dict, List, Mapping, Optional, Tuple

from d2lib.services.resolver import collapse_raw_properties

SCHEMA_VERSION = 1

VERSION = 12
UPSTREAM = "https://github.com/BaronBeefStick/BKDiablo-Ascenstion"

PRIMARY: Dict[str, Tuple[str, str]] = {
    "uniqueitems": ("unique", "index"),
    "setitems": ("set", "index"),
    "runes": ("runeword", "Name"),
    "weapons": ("base", "code"),
    "armor": ("base", "code"),
    "misc": ("base", "code"),
}

KEYS: Dict[str, str] = {table: key for table, (_, key) in PRIMARY.items()}
KEYS.update(
    itemtypes="Code",
    properties="code",
    propertygroups="code",
    itemstatcost="Stat",
    sets="name",
    gems="code",
    skills="skill",
)
TABLES: Tuple[str, ...] = tuple(KEYS) + ("automagic", "qualityitems")

ACTIVATION = {
    "disabled",
    "enabled",
    "spawnable",
    "complete",
    "rarity",
    "firstLadderSeason",
    "lastLadderSeason",
    "disallowCraftingInLadder",
    "disallowCraftingInNonLadder",
}

COSMETIC = {
    "name",
    "namestr",
    "ItemType",
    "index",
    "Name",
    "skill",
    "code",
    "Code",
    "Stat",
    "version",
    "compactsave",
    "StorePage",
    "UICategory",
    "Transform",
    "InvTrans",
    "invtransform",
    "transform",
    "SkipName",
    "Nameable",
    "spelldesc",
    "spelldescstr",
    "spelldescstr2",
    "spelldesccalc",
    "skilldesc",
    "uiRangeType",
    "ShowLevel",
    "gamble cost",
    "speed",
    "missiletype",
    "hasinv",
    "lvl",
    "type2",
    "minstack",
    "spawnstack",
}

COSMETIC_PREFIX: Tuple[str, ...] = (
    "*",
    "inv",
    "flp",
    "chr",
    "alternate",
    "dropsfx",
    "usesound",
    "dropsound",
    "desc",
    "dgrp",
    "ddam",
    "dpos",
    "dneg",
)

BASE_FIELDS = (
    set(
        (
            "type level levelreq reqstr reqdex mindam maxdam 2handmindam "
            "2handmaxdam minmisdam maxmisdam 2handed 1or2handed minac maxac block gemsockets "
            "durability nodurability magic lvl"
        ).split()
    )
    | {"magic lvl"}
)

TYPE_FIELDS = {
    "Equiv1",
    "Equiv2",
    "Class",
    "StaffMods",
    "MaxSockets1",
    "MaxSockets2",
    "MaxSockets3",
    "MaxSocketsLevelThreshold1",
    "MaxSocketsLevelThreshold2",
    "MaxSocketsLevelThresholdOne",
    "MaxSocketsLevelThresholdTwo",
    "RunewordCategory1",
    "RunewordCategory2",
}

QUALITY = {
    "weap": "weapon",
    "armo": "armor",
    "shld": "shield",
    "shie": "shield",
    "ashd": "shield",
    "scep": "scepter",
    "wand": "wand",
    "staf": "staff",
    "bow": "bow",
    "xbow": "bow",
    "boot": "boots",
    "glov": "gloves",
    "belt": "belt",
}

GEM_APPLY_TYPE = {"0": "weapon", "1": "armor", "2": "shield"}

SKILL_PROPERTY_CODES = frozenset({
    "aura",
    "oskill",
    "skill",
    "att-skill",
    "hit-skill",
    "gethit-skill",
    "kill-skill",
    "death-skill",
    "level-skill",
    "levelup-skill",
})

AVAILABILITY_FIELD_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("enabled", "history.avail.enabled", "Enabled"),
    ("disabled", "history.avail.disabled", "Disabled"),
    ("spawnable", "history.avail.spawnable", "Spawnable"),
    ("complete", "history.avail.runeword_active", "Runeword active"),
    ("rarity", "history.avail.drop_weight", "Drop selection weight"),
    ("firstLadderSeason", "history.avail.first_ladder", "First ladder season"),
    ("lastLadderSeason", "history.avail.last_ladder", "Last ladder season"),
    ("disallowCraftingInLadder", "history.avail.craft_blocked_ladder", "Crafting blocked in ladder"),
    ("disallowCraftingInNonLadder", "history.avail.craft_blocked_non_ladder", "Crafting blocked outside ladder"),
)

_BOOL_AVAIL_FIELDS = frozenset({
    "enabled",
    "disabled",
    "spawnable",
    "complete",
    "disallowCraftingInLadder",
    "disallowCraftingInNonLadder",
})


@dataclass(frozen=True)
class HistorySummaryReport:
    """Locale-neutral summary metrics of the collected item history artifact."""

    source_revision: str
    item_count: int
    items_with_events: int
    event_count: int
    gap_count: int
    family_counts: Tuple[Tuple[str, int], ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "source_revision": self.source_revision,
            "item_count": self.item_count,
            "items_with_events": self.items_with_events,
            "event_count": self.event_count,
            "gap_count": self.gap_count,
            "family_counts": dict(self.family_counts),
        }


def digest(value: Any) -> str:
    """Return a deterministic SHA-256 hex digest over any JSON-serializable structure."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def clean(row: Mapping[str, str], fields: Optional[set[str]] = None) -> Dict[str, str]:
    """Filter source columns, excluding cosmetic/UI-only fields and empty cells."""
    return {
        key: value
        for key, value in sorted(row.items())
        if value
        and (
            key in fields
            if fields is not None
            else key not in COSMETIC and not key.lower().startswith(COSMETIC_PREFIX)
        )
    }


def comparison_has_changes(
    comparison: Optional[Mapping[str, Any]],
    base_comparison: Optional[Mapping[str, Any]] = None,
    availability: Optional[List[Mapping[str, Any]]] = None,
) -> bool:
    """Return True when stats, properties, base stats, or availability differ between revisions."""
    def _rows(rows: List[Mapping[str, Any]]) -> bool:
        return any(row.get("status") not in ("same", "separator") for row in rows)

    if comparison:
        for group in ("stat_rows", "property_rows"):
            if _rows(comparison.get(group, [])):
                return True
    if base_comparison and _rows(base_comparison.get("stat_rows", [])):
        return True
    if availability and _rows(availability):
        return True
    return False


def _avail_cell(row: Mapping[str, Any], field: str, present: bool) -> Tuple[str, str]:
    if not present:
        return ("missing", "")
    raw = str(row.get(field, "") or "").strip()
    if not raw:
        return ("unspecified", "")
    if field in _BOOL_AVAIL_FIELDS:
        if raw == "1":
            return ("bool_yes", "1")
        if raw == "0":
            return ("bool_no", "0")
    return ("raw", raw)


def _diff_status(old_token: Tuple[str, str], new_token: Tuple[str, str]) -> str:
    if old_token == new_token:
        return "same"
    if old_token[0] != "missing" and new_token[0] != "missing":
        return "changed"
    if new_token[0] != "missing":
        return "added"
    return "removed"


def build_availability_diff(
    current: Mapping[str, Any],
    baseline: Mapping[str, Any],
    current_present: bool = True,
    baseline_present: bool = True,
) -> List[Dict[str, Any]]:
    """Compute locale-neutral availability diff specs for two source rows."""
    rows: List[Dict[str, Any]] = [
        {
            "field": "__presence__",
            "i18n_key": "history.avail.source_record",
            "fallback_label": "Source record",
            "old_kind": "present" if baseline_present else "not_present",
            "old_raw": "",
            "new_kind": "present" if current_present else "not_present",
            "new_raw": "",
            "status": "same" if baseline_present == current_present else "changed",
        }
    ]
    for field, i18n_key, fallback_label in AVAILABILITY_FIELD_SPECS:
        if not current.get(field, "") and not baseline.get(field, ""):
            continue
        old_kind, old_raw = _avail_cell(baseline, field, baseline_present)
        new_kind, new_raw = _avail_cell(current, field, current_present)
        rows.append({
            "field": field,
            "i18n_key": i18n_key,
            "fallback_label": fallback_label,
            "old_kind": old_kind,
            "old_raw": old_raw,
            "new_kind": new_kind,
            "new_raw": new_raw,
            "status": _diff_status((old_kind, old_raw), (new_kind, new_raw)),
        })
    return rows


def collect_shared_set_bonus_specs(
    entry: Mapping[str, Any],
    sets: Mapping[str, Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """Extract collapsed, locale-neutral shared set bonus specs for an item revision."""
    row = sets.get((entry.get("raw_row") or {}).get("set"), {})
    if not row:
        return []

    groups: List[Tuple[str, int, List[Tuple[str, str, str, str, str]]]] = [
        (
            "pieces",
            count,
            [
                (
                    f"PCode{count}{suffix}",
                    str(row.get(f"PCode{count}{suffix}", "") or ""),
                    str(row.get(f"PParam{count}{suffix}", "") or ""),
                    str(row.get(f"PMin{count}{suffix}", "") or ""),
                    str(row.get(f"PMax{count}{suffix}", "") or ""),
                )
                for suffix in ("a", "b")
                if row.get(f"PCode{count}{suffix}")
            ],
        )
        for count in range(2, 6)
    ]
    groups.append((
        "full",
        0,
        [
            (
                f"FCode{i}",
                str(row.get(f"FCode{i}", "") or ""),
                str(row.get(f"FParam{i}", "") or ""),
                str(row.get(f"FMin{i}", "") or ""),
                str(row.get(f"FMax{i}", "") or ""),
            )
            for i in range(1, 9)
            if row.get(f"FCode{i}")
        ],
    ))

    specs: List[Dict[str, Any]] = []
    for kind, count, group_items in groups:
        if not group_items:
            continue
        collapsed = collapse_raw_properties(
            [(code, param, minimum, maximum) for _, code, param, minimum, maximum in group_items],
            preserve_slots=True,
        )
        for (slot_key, _, _, _, _), (c, p, mn, mx) in zip(group_items, collapsed):
            if not c:
                continue
            specs.append({
                "kind": kind,
                "count": count,
                "slot_key": slot_key,
                "code": c,
                "param": p,
                "min_val": mn,
                "max_val": mx,
            })
    return specs


def summarize_history_artifact(artifact: Mapping[str, Any]) -> HistorySummaryReport:
    """Summarize tracked item history metadata in a locale-neutral ``HistorySummaryReport``."""
    items = artifact.get("items") or {}
    family_counts: Dict[str, int] = {}
    items_with_events = 0
    event_count = 0
    gap_count = 0

    if isinstance(items, Mapping):
        for identity, record in items.items():
            family = str(identity).split(":", 1)[0] if ":" in str(identity) else "unknown"
            family_counts[family] = family_counts.get(family, 0) + 1
            if isinstance(record, Mapping):
                events = record.get("events") or ()
                gaps = record.get("gaps") or ()
                if events:
                    items_with_events += 1
                event_count += len(events)
                gap_count += len(gaps)

    return HistorySummaryReport(
        source_revision=str(artifact.get("source_revision") or ""),
        item_count=len(items) if isinstance(items, Mapping) else 0,
        items_with_events=items_with_events,
        event_count=event_count,
        gap_count=gap_count,
        family_counts=tuple(sorted(family_counts.items())),
    )

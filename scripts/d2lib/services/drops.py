"""Backwards-compatible service adapter for Treasure Class drop-source analysis."""

from __future__ import annotations

from typing import Any, Dict, List

from d2lib.data.drops import (
    MONSTER_TC_FIELDS,
    SUPERUNIQUE_TC_FIELDS,
    load_drops_tables,
    resolve_drops_strings,
)
from d2lib.domain.drops import analyze_drop_sources
from d2lib.repository import D2RepositoryProtocol, resolve_canonical_string

_SOURCE_KIND_LABELS: Dict[str, str] = {
    "weapon": "Weapon",
    "armor": "Armor",
    "misc": "Misc",
    "unique": "Unique",
    "set": "Set",
    "treasure_class": "Treasure Class",
    "token": "Drop Token",
}


class DropSourceAnalyzerService:
    """Compatibility facade delegating drop-source analysis to Backend + Business layers."""

    def __init__(self, repo: D2RepositoryProtocol):
        self.repo = repo

    def analyze_drop_sources(self) -> Dict[str, Any]:
        tables = load_drops_tables(self.repo)
        report = analyze_drop_sources(tables)
        strings = resolve_drops_strings(
            self.repo,
            report.string_keys,
            base_item_chains=report.base_item_chains,
        )

        rows: List[Dict[str, Any]] = []
        for row in report.rows:
            entries = [
                {
                    "slot": str(entry.slot),
                    "raw": entry.raw,
                    "code": entry.code,
                    "kind": entry.kind,
                    "label": strings.get(entry.label_key, entry.label_key),
                    "prob": entry.prob,
                    "modifiers": entry.modifiers,
                    "source": _SOURCE_KIND_LABELS.get(entry.source_kind, entry.source_kind),
                }
                for entry in row.entries
            ]
            parents = [
                {
                    "name": p.name_key,
                    "prob": p.prob,
                    "kind": "parent",
                    "guaranteed": p.guaranteed,
                }
                for p in row.parents
            ]
            monster_sources = sorted(
                [
                    {
                        "name": strings.get(m.name_key, m.name_key),
                        "canonical_name": resolve_canonical_string(self.repo, m.name_key) or m.name_key or m.id,
                        "id": m.id,
                        "field": m.field,
                        "label": m.label,
                        "kind": "monster",
                    }
                    for m in row.monster_sources
                ],
                key=lambda s: ((s.get("canonical_name") or s.get("id") or s["name"]).lower(), s.get("field", "")),
            )
            superunique_sources = sorted(
                [
                    {
                        "name": strings.get(s.name_key, s.name_key),
                        "canonical_name": resolve_canonical_string(self.repo, s.name_key) or s.name_key,
                        "field": s.field,
                        "label": s.label,
                        "kind": "superunique",
                    }
                    for s in row.superunique_sources
                ],
                key=lambda s: ((s.get("canonical_name") or s["name"]).lower(), s.get("field", "")),
            )
            sources: List[Dict[str, Any]] = []
            for p in parents:
                sources.append(
                    {
                        "name": p["name"],
                        "kind": "parent",
                        "label": (
                            f"Nested parent, count {p['prob']}"
                            if p["guaranteed"]
                            else f"Nested parent, weight {p['prob']}"
                        )
                        if p["prob"]
                        else "Nested parent",
                        "prob": p["prob"],
                        "guaranteed": bool(p["guaranteed"]),
                    }
                )
            for s in monster_sources:
                sources.append({"name": s["name"], "label": s["label"], "kind": "monster"})
            for s in superunique_sources:
                sources.append({"name": s["name"], "label": s["label"], "kind": "superunique"})

            parts = [
                row.name,
                row.group,
                row.level,
                " ".join(entry["label"] for entry in entries),
                " ".join(entry["code"] for entry in entries),
                " ".join(source["name"] for source in sources),
            ]
            rows.append(
                {
                    "name": row.name,
                    "group": row.group,
                    "level": row.level,
                    "picks": row.picks,
                    "guaranteed_picks": row.guaranteed_picks,
                    "no_drop": row.no_drop,
                    "quality_weights": [{"label": q.title(), "value": v} for q, v in row.quality_weights],
                    "entries": entries,
                    "parents": parents,
                    "monster_sources": monster_sources,
                    "superunique_sources": superunique_sources,
                    "sources": sources,
                    "search_text": " ".join(part for part in parts if part).strip(),
                }
            )

        return {"summary": report.summary.to_dict(), "rows": rows}

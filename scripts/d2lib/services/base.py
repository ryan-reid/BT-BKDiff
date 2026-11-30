from __future__ import annotations
import re
from typing import List, Dict, Optional, Any
from d2lib.repository import D2RepositoryProtocol, normalize_d2_value, resolve_localized_string
from d2lib.models import ExcelDiffDTO


def socket_slot_labels(repo: D2RepositoryProtocol) -> Dict[str, str]:
    weapon = (resolve_localized_string(repo, "StrGemX3") or "Weapons").rstrip(":： ").strip()
    armor = (resolve_localized_string(repo, "StrGemX4") or "Armor").rstrip(":： ").strip()
    helm = (resolve_localized_string(repo, "StrGemX1") or "Helms").rstrip(":： ").strip()
    shield = (resolve_localized_string(repo, "StrGemX2") or "Shields").rstrip(":： ").strip()
    return {
        "weapon": weapon,
        "helm": f"{armor}/{helm}",
        "shield": shield,
    }

def _row_changed(row: Dict[str, str], old_row: Optional[Dict[str, str]]) -> bool:
    if not old_row:
        return True
    for key in set(row.keys()) | set(old_row.keys()):
        if normalize_d2_value(row.get(key, "")) != normalize_d2_value(old_row.get(key, "")):
            return True
    return False

def _status_for_row(key: str, row: Dict[str, str], old_rows: Dict[str, Dict[str, str]]) -> str:
    old_row = old_rows.get(key)
    if not old_row:
        return "added"
    return "modified" if _row_changed(row, old_row) else "unchanged"

def _summarize_excel_diff(diff: ExcelDiffDTO, limit: int = 24) -> List[Dict[str, Any]]:
    if limit <= 0:
        return []
    added = [{"name": key, "status": "added", "fields": [], "field_count": 0} for key in diff.get("added_rows", [])]
    removed = [{"name": key, "status": "removed", "fields": [], "field_count": 0} for key in diff.get("removed_rows", [])]
    modified = []
    for key, changes in diff.get("modified_rows", {}).items():
        fields = sorted(changes.keys())
        modified.append({"name": key, "status": "modified", "fields": fields[:8], "field_count": len(fields)})

    buckets = [added, removed, modified]
    if sum(len(bucket) for bucket in buckets) <= limit:
        return added + removed + modified

    quotas = [0, 0, 0]
    remaining = limit
    while remaining > 0:
        active = [i for i, bucket in enumerate(buckets) if quotas[i] < len(bucket)]
        if not active:
            break
        share = max(1, remaining // len(active))
        for idx in active:
            if remaining <= 0:
                break
            take = min(share, len(buckets[idx]) - quotas[idx], remaining)
            quotas[idx] += take
            remaining -= take

    return added[:quotas[0]] + removed[:quotas[1]] + modified[:quotas[2]]

"""Shared Backend string-catalog helpers for 3-layer domain slices.

Resolves raw D2R string-table keys into per-locale lookup maps without
introducing game math, UI prose, or HTML concerns into the Backend layer.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

from d2lib.repository import D2RepositoryProtocol, resolve_localized_string

#: Canonical D2 difficulty mapping: difficulty_id -> (difficulty_key, string_key, english_fallback).
DIFFICULTY_META: Dict[str, Tuple[str, str, str]] = {
    "1": ("normal", "strCreateGameNormalText", "Normal"),
    "2": ("nightmare", "strCreateGameNightmareText", "Nightmare"),
    "3": ("hell", "strCreateGameHellText", "Hell"),
}

DIFFICULTY_NAME_FALLBACKS: Dict[str, str] = {
    name_key: fallback for _, name_key, fallback in DIFFICULTY_META.values()
}

DIFFICULTY_ID_BY_NAME: Dict[str, str] = {
    diff_key: diff_id for diff_id, (diff_key, _, _) in DIFFICULTY_META.items()
}


def safe_excel_table(repo: Any, table_name: str) -> list[Dict[str, str]]:
    """Safely read an Excel table list from a repository-like object."""
    getter = getattr(repo, "get_excel_table", None)
    if not callable(getter):
        return []
    try:
        rows = getter(table_name)
    except Exception:
        return []
    return rows if isinstance(rows, list) else []


def resolve_string_keys(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    fallbacks: Optional[Mapping[str, str]] = None,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve raw string-table keys into ``{key: localized_text}``."""
    repos = [r for r in (repo, *fallback_repos) if r is not None]
    default_fallbacks = dict(fallbacks or {})
    resolved: Dict[str, str] = {}

    for raw_key in sorted({str(k).strip() for k in string_keys if str(k).strip()}):
        winner = ""
        first_seen = ""
        for candidate_repo in repos:
            text = resolve_localized_string(candidate_repo, raw_key)
            if not text:
                continue
            if not first_seen:
                first_seen = text
            if text != raw_key:
                winner = text
                break
        if winner:
            resolved[raw_key] = winner
        elif raw_key in default_fallbacks:
            resolved[raw_key] = default_fallbacks[raw_key]
        else:
            resolved[raw_key] = first_seen or raw_key

    return resolved

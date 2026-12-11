"""Locale-neutral skill/class domain analysis (wiki pipeline 2/6).

``SkillDomainService`` extracts the stable class → skills relationship and
skill string references from the phase-1 snapshots without localizing any
labels, so it can be cached once per source snapshot and reused across locales.
"""

from __future__ import annotations

import os
import threading
from typing import Any, Dict, List, Optional, Tuple

from d2lib.repository import D2RepositoryProtocol
from d2lib.snapshot import get_source_snapshot

#: Tables whose content drives skill domain analysis (used as the cache key).
SKILL_DOMAIN_TABLES: Tuple[str, ...] = ("skills", "skilldesc", "charstats")


class SkillDomainService:
    """Analyzes one source snapshot into locale-neutral skill/class facts."""

    def __init__(self, repo: D2RepositoryProtocol) -> None:
        self.repo = repo
        self._records: Optional[Dict[str, Any]] = None
        self._lock = threading.Lock()

    def analyze(self) -> Dict[str, Any]:
        """Return the cached records, computing them on first call."""
        with self._lock:
            if self._records is None:
                self._records = self._compute()
                _bump_skill_analysis_calls()
        return self._records

    def _compute(self) -> Dict[str, Any]:
        skills_by_class: Dict[str, List[str]] = {}
        skill_keys: List[str] = []
        skill_desc_keys: Dict[str, str] = {}
        skill_charclass: Dict[str, str] = {}
        for row in self.repo.get_excel_table("skills"):
            name = str(row.get("skill", "")).strip()
            if not name or name.casefold() == "expansion":
                continue
            skill_keys.append(name)
            skill_charclass[name.casefold()] = str(row.get("charclass", "")).strip().lower()
            cc = str(row.get("charclass", "")).strip().lower()
            if cc:
                skills_by_class.setdefault(cc, []).append(name)
            desc = str(row.get("skilldesc", "")).strip().lower()
            if desc:
                skill_desc_keys[name.casefold()] = desc

        class_codes: List[str] = []
        class_skill_tab_keys: Dict[str, str] = {}
        for row in self.repo.get_excel_table("charstats"):
            raw_class = str(row.get("class", "")).strip()
            if not raw_class or raw_class.casefold() == "expansion":
                continue
            abbr = raw_class[:3].casefold()
            class_index = len(class_codes)
            class_codes.append(abbr)
            for tab in range(3):
                tab_key = str(row.get(f"StrSkillTab{tab + 1}", "")).strip()
                if tab_key:
                    class_skill_tab_keys[f"{class_index}:{tab}"] = tab_key

        return {
            "skills_by_class": skills_by_class,
            "skill_keys": skill_keys,
            "skill_desc_keys": skill_desc_keys,
            "skill_charclass": skill_charclass,
            "class_codes": class_codes,
            "class_skill_tab_keys": class_skill_tab_keys,
        }


# -- process-wide cache (keyed by source-snapshot content) --------------

_skill_cache: Dict[Tuple[str, ...], SkillDomainService] = {}
_skill_lock = threading.Lock()
_skill_analysis_calls = 0


def _bump_skill_analysis_calls() -> None:
    global _skill_analysis_calls
    _skill_analysis_calls += 1


def skill_domain_analysis_calls() -> int:
    """Number of skill domain analyses actually computed in this process."""
    return _skill_analysis_calls


def reset_skill_domain_cache() -> None:
    """Drop cached skill analyses and reset the counter (test isolation)."""
    global _skill_analysis_calls
    with _skill_lock:
        _skill_cache.clear()
    _skill_analysis_calls = 0


def _norm_root(path: str) -> str:
    return os.path.abspath(path) if path else ""


def _skill_domain_key(repo: D2RepositoryProtocol) -> Tuple[str, ...]:
    roots = (
        _norm_root(getattr(repo, "mpq_path", "") or ""),
        _norm_root(getattr(repo, "supplemental_path", "") or ""),
    )
    snapshot = get_source_snapshot(
        getattr(repo, "mpq_path", ""),
        getattr(repo, "supplemental_path", ""),
    )
    return roots + tuple(snapshot.fingerprint(table) for table in SKILL_DOMAIN_TABLES)


def get_skill_domain_service(repo: D2RepositoryProtocol) -> SkillDomainService:
    """Return the shared, cached :class:`SkillDomainService` for a source snapshot."""
    if not getattr(repo, "mpq_path", ""):
        return SkillDomainService(repo)
    key = _skill_domain_key(repo)
    with _skill_lock:
        service = _skill_cache.get(key)
        if service is None:
            service = SkillDomainService(repo)
            _skill_cache[key] = service
        return service

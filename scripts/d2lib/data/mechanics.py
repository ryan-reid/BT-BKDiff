"""Backend loader for ``experience.txt`` and ``difficultylevels.txt``.

Strict Backend boundary: parses raw TSV rows into immutable, locale-neutral
DTOs and resolves referenced string-table keys. Contains zero comparison/diff
logic and zero HTML/UI formatting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from d2lib.data.strings import (
    DIFFICULTY_ID_BY_NAME,
    DIFFICULTY_META,
    DIFFICULTY_NAME_FALLBACKS,
    resolve_string_keys,
    safe_excel_table,
)
from d2lib.repository import D2RepositoryProtocol


@dataclass(frozen=True)
class ExperienceRowRecord:
    """One parsed row from ``experience.txt``."""

    level: str
    values: Tuple[Tuple[str, str], ...]

    def value_dict(self) -> Dict[str, str]:
        return dict(self.values)


@dataclass(frozen=True)
class DifficultyLevelRecord:
    """One parsed row from ``difficultylevels.txt``."""

    difficulty_id: str
    name_key: str
    raw_name: str
    values: Tuple[Tuple[str, str], ...]

    def value_dict(self) -> Dict[str, str]:
        return dict(self.values)


@dataclass(frozen=True)
class MechanicsTablesRecord:
    """Parsed mechanics source tables for one repository snapshot."""

    experience: Tuple[ExperienceRowRecord, ...]
    difficulty_levels: Tuple[DifficultyLevelRecord, ...]


def _difficulty_identity(raw_name: str) -> Tuple[str, str]:
    clean = str(raw_name or "").strip()
    lower = clean.lower()
    if lower in DIFFICULTY_ID_BY_NAME:
        diff_id = DIFFICULTY_ID_BY_NAME[lower]
        _, name_key, _ = DIFFICULTY_META[diff_id]
        return lower, name_key
    if lower in DIFFICULTY_META:
        diff_key, name_key, _ = DIFFICULTY_META[lower]
        return diff_key, name_key
    return lower, clean


def load_mechanics_tables(repo: Optional[D2RepositoryProtocol]) -> MechanicsTablesRecord:
    """Parse ``experience`` and ``difficultylevels`` into immutable DTOs."""
    if repo is None:
        return MechanicsTablesRecord(experience=(), difficulty_levels=())

    exp_rows: List[ExperienceRowRecord] = []
    for row in safe_excel_table(repo, "experience"):
        level = str(row.get("Level", "")).strip()
        if not level:
            continue
        pairs = tuple(
            (str(col), str(val if val is not None else "").strip())
            for col, val in row.items()
            if col != "Level"
        )
        exp_rows.append(ExperienceRowRecord(level=level, values=pairs))

    diff_rows: List[DifficultyLevelRecord] = []
    for row in safe_excel_table(repo, "difficultylevels"):
        raw_name = str(row.get("Name", "")).strip()
        if not raw_name:
            continue
        diff_id, name_key = _difficulty_identity(raw_name)
        pairs = tuple(
            (str(col), str(val if val is not None else "").strip())
            for col, val in row.items()
            if col != "Name"
        )
        diff_rows.append(
            DifficultyLevelRecord(
                difficulty_id=diff_id,
                name_key=name_key,
                raw_name=raw_name,
                values=pairs,
            )
        )

    return MechanicsTablesRecord(
        experience=tuple(exp_rows),
        difficulty_levels=tuple(diff_rows),
    )


def resolve_mechanics_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve string keys referenced by the mechanics domain JSON."""
    return resolve_string_keys(
        repo,
        string_keys,
        fallbacks=DIFFICULTY_NAME_FALLBACKS,
        fallback_repos=fallback_repos,
    )

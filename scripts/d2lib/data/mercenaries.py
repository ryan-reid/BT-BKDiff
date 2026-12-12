"""Backend loader for ``hireling.txt`` joined with ``monstats``, ``skills``, and ``skilldesc``.

Strict Backend boundary: parses raw TSV rows into immutable, locale-neutral
DTOs and resolves raw string-table keys per locale. Contains zero gameplay math,
zero diffing logic, and zero HTML/UI formatting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from d2lib.repository import D2RepositoryProtocol, resolve_localized_string

HIRELING_STAT_COLUMNS: Tuple[Tuple[str, str], ...] = (
    ("hp", "HP"),
    ("hp_per_lvl", "HP/Lvl"),
    ("defense", "Defense"),
    ("def_per_lvl", "Def/Lvl"),
    ("str", "Str"),
    ("str_per_lvl", "Str/Lvl"),
    ("dex", "Dex"),
    ("dex_per_lvl", "Dex/Lvl"),
    ("ar", "AR"),
    ("ar_per_lvl", "AR/Lvl"),
    ("dmg_min", "Dmg-Min"),
    ("dmg_max", "Dmg-Max"),
    ("dmg_per_lvl", "Dmg/Lvl"),
    ("default_chance", "DefaultChance"),
    ("resist_fire", "ResistFire"),
    ("resist_fire_per_lvl", "ResistFire/Lvl"),
    ("resist_cold", "ResistCold"),
    ("resist_cold_per_lvl", "ResistCold/Lvl"),
    ("resist_lightning", "ResistLightning"),
    ("resist_lightning_per_lvl", "ResistLightning/Lvl"),
    ("resist_poison", "ResistPoison"),
    ("resist_poison_per_lvl", "ResistPoison/Lvl"),
)

_DIFFICULTY_META: Dict[str, Tuple[str, str, str]] = {
    "1": ("normal", "strCreateGameNormalText", "Normal"),
    "2": ("nightmare", "strCreateGameNightmareText", "Nightmare"),
    "3": ("hell", "strCreateGameHellText", "Hell"),
}

_DIFFICULTY_NAME_FALLBACKS: Dict[str, str] = {
    name_key: fallback for _, name_key, fallback in _DIFFICULTY_META.values()
}

_LEGACY_SUBTYPE_DIFFICULTY: Dict[str, str] = {
    "normal": "1",
    "nightmare": "2",
    "hell": "3",
}


@dataclass(frozen=True)
class HirelingSkillRecord:
    """One skill slot (1..6) attached to a hireling breakpoint row."""

    slot: int
    skill_id: str
    name_key: str
    level: Optional[int]
    lvl_per_lvl: Optional[int]
    chance: Optional[int]
    chance_per_lvl: Optional[int]
    mode: str


@dataclass(frozen=True)
class HirelingRecord:
    """Typed, locale-neutral representation of one ``hireling.txt`` row."""

    version: int
    act: int
    class_id: str
    hireling_raw: str
    group_name_key: str
    subtype_raw: str
    hire_desc_key: str
    difficulty_id: str
    difficulty_key: str
    difficulty_name_key: str
    level: int
    stats: Tuple[Tuple[str, Optional[int]], ...]
    skills: Tuple[HirelingSkillRecord, ...]

    def stat_dict(self) -> Dict[str, Optional[int]]:
        """Return stat fields as a plain dict mapping canonical field -> int|None."""
        return dict(self.stats)


def _safe_excel_table(repo: Any, table_name: str) -> List[Dict[str, str]]:
    getter = getattr(repo, "get_excel_table", None)
    if not callable(getter):
        return []
    try:
        rows = getter(table_name)
    except Exception:
        return []
    return rows if isinstance(rows, list) else []


def _optional_int(value: Any) -> Optional[int]:
    clean = str(value if value is not None else "").strip()
    if not clean:
        return None
    try:
        return int(clean)
    except ValueError:
        return None


def _build_monstats_name_keys(repo: Any) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for row in _safe_excel_table(repo, "monstats"):
        idx = str(row.get("*hcIdx", "")).strip()
        namestr = str(row.get("NameStr", "")).strip()
        if idx and namestr and idx not in mapping:
            mapping[idx] = namestr
    return mapping


def _build_skill_name_keys(repo: Any) -> Tuple[Dict[str, str], Dict[str, str]]:
    by_name: Dict[str, str] = {}
    by_id: Dict[str, str] = {}

    skilldesc_map: Dict[str, Dict[str, str]] = {
        str(row.get("skilldesc", "")).strip().lower(): row
        for row in _safe_excel_table(repo, "skilldesc")
        if str(row.get("skilldesc", "")).strip()
    }
    skills_rows = _safe_excel_table(repo, "skills")
    use_row_index = not any(str(r.get("Id", "") or r.get("*Id", "")).strip() for r in skills_rows)

    row_id = 0
    for row in skills_rows:
        skill_name = str(row.get("skill", "")).strip()
        skill_lower = skill_name.lower()
        if use_row_index:
            if not skill_lower or skill_lower == "expansion":
                continue
            s_id = str(row_id)
            row_id += 1
        else:
            s_id = str(row.get("Id", "") or row.get("*Id", "")).strip()

        desc_key = str(row.get("skilldesc", "")).strip().lower()
        desc_row = skilldesc_map.get(desc_key, {})
        str_name = str(desc_row.get("str name", "")).strip()
        resolved_key = str_name or skill_name
        if resolved_key:
            if skill_lower:
                by_name.setdefault(skill_lower, resolved_key)
            if s_id:
                by_id.setdefault(s_id, resolved_key)

    return by_name, by_id


def load_hireling_records(repo: Optional[D2RepositoryProtocol]) -> List[HirelingRecord]:
    """Parse ``hireling.txt`` joined with ``monstats``, ``skills``, and ``skilldesc``."""
    if repo is None:
        return []

    monstats_by_idx = _build_monstats_name_keys(repo)
    skill_keys_by_name, skill_keys_by_id = _build_skill_name_keys(repo)
    records: List[HirelingRecord] = []

    for row in _safe_excel_table(repo, "hireling"):
        level_val = _optional_int(row.get("Level"))
        if level_val is None or level_val < 0:
            continue

        version_val = _optional_int(row.get("Version"))
        version = version_val if version_val is not None else -1

        act_val = _optional_int(row.get("Act"))
        act = act_val if act_val is not None and act_val >= 0 else 99

        class_id = str(row.get("Class", "")).strip()
        hireling_raw = str(row.get("Hireling", "")).strip()
        group_name_key = monstats_by_idx.get(class_id, "") or hireling_raw

        raw_sub = str(row.get("*SubType", "")).strip()
        _, sep, diff_part = raw_sub.rpartition("-")
        diff_raw = str(row.get("Difficulty", "")).strip()
        if not diff_raw and sep:
            diff_raw = _LEGACY_SUBTYPE_DIFFICULTY.get(diff_part.strip().casefold(), "")
        difficulty_id = diff_raw if diff_raw in _DIFFICULTY_META else ""

        if difficulty_id:
            difficulty_key, difficulty_name_key, _ = _DIFFICULTY_META[difficulty_id]
        else:
            fallback_raw = diff_part.strip() or diff_raw
            difficulty_key = fallback_raw.lower()
            difficulty_name_key = fallback_raw

        hire_desc_key = str(row.get("HireDesc", "")).strip()

        stats = tuple(
            (field_name, _optional_int(row.get(col_name)))
            for field_name, col_name in HIRELING_STAT_COLUMNS
        )

        skills: List[HirelingSkillRecord] = []
        for idx in range(1, 7):
            skill_id = str(row.get(f"Skill{idx}", "")).strip()
            if not skill_id:
                continue
            if skill_id.isdigit():
                name_key = skill_keys_by_id.get(skill_id, skill_id)
            else:
                name_key = skill_keys_by_name.get(skill_id.lower(), skill_id)
            skills.append(
                HirelingSkillRecord(
                    slot=idx,
                    skill_id=skill_id,
                    name_key=name_key,
                    level=_optional_int(row.get(f"Level{idx}")),
                    lvl_per_lvl=_optional_int(row.get(f"LvlPerLvl{idx}")),
                    chance=_optional_int(row.get(f"Chance{idx}")),
                    chance_per_lvl=_optional_int(row.get(f"ChancePerLvl{idx}")),
                    mode=str(row.get(f"Mode{idx}", "")).strip(),
                )
            )

        records.append(
            HirelingRecord(
                version=version,
                act=act,
                class_id=class_id,
                hireling_raw=hireling_raw,
                group_name_key=group_name_key,
                subtype_raw=raw_sub,
                hire_desc_key=hire_desc_key,
                difficulty_id=difficulty_id,
                difficulty_key=difficulty_key,
                difficulty_name_key=difficulty_name_key,
                level=level_val,
                stats=stats,
                skills=tuple(skills),
            )
        )

    return records


def resolve_mercenary_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    fallback_repos: Sequence[Optional[D2RepositoryProtocol]] = (),
) -> Dict[str, str]:
    """Resolve raw string-table keys referenced by the mercenary domain JSON."""
    repos = [r for r in (repo, *fallback_repos) if r is not None]
    resolved: Dict[str, str] = {}

    for raw_key in sorted({str(k).strip() for k in string_keys if str(k).strip()}):
        default_fallback = _DIFFICULTY_NAME_FALLBACKS.get(raw_key, raw_key)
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
        elif raw_key in _DIFFICULTY_NAME_FALLBACKS:
            resolved[raw_key] = default_fallback
        else:
            resolved[raw_key] = first_seen or default_fallback

    return resolved

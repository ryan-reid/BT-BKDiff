from __future__ import annotations
from typing import List, Dict, Optional, Any, Tuple
from d2lib.repository import (
    DAMAGE_TYPES,
    D2Repository,
    D2RepositoryProtocol,
    normalize_d2_value,
    resolve_canonical_string,
    resolve_element_name,
    resolve_immunity_label,
    resolve_localized_string,
)
from d2lib.models import MonsterDTO, MonsterActGroupDTO
from d2lib.services.base import _status_for_row

class MonsterAnalyzerService:
    def __init__(self, repo: D2RepositoryProtocol, retail_repo: Optional[D2RepositoryProtocol] = None):
        self.repo = repo
        self.retail_repo = retail_repo
        self.monstats = repo.get_excel_table('monstats')
        self.levels = repo.get_excel_table('levels')
        self.monstats2 = {row['Id']: row for row in repo.get_excel_table('monstats2') if row.get('Id')}
        self.monlvl: Dict[int, Dict[str, str]] = {}
        for row in repo.get_excel_table('monlvl'):
            lvl_raw = str(row.get('Level', '')).strip()
            if lvl_raw.isdigit():
                self.monlvl[int(lvl_raw)] = row
        self._max_monlvl = max(self.monlvl) if self.monlvl else 0
        self.retail_monstats = {
            row.get('Id', '').strip(): row
            for row in retail_repo.get_excel_table('monstats')
        } if retail_repo else {}

    def analyze_monsters(self) -> List[MonsterActGroupDTO]:
        monsters: List[MonsterDTO] = []

        # Map spawn areas preserving canonical sort keys so order is identical across locales
        area_map: Dict[str, List[tuple[str, str, str]]] = {}
        seen_area_keys: Dict[str, set[str]] = {}
        for l_row in self.levels:
            level_key = str(l_row.get('LevelName', '')).strip()
            if not level_key:
                continue
            area_name = resolve_localized_string(self.repo, level_key) or level_key
            canonical_area_name = resolve_canonical_string(self.repo, level_key) or level_key
            prefixes = ["mon", "nmon", "umon"]
            for p in prefixes:
                for i in range(1, 26):
                    m_id = l_row.get(f"{p}{i}", "").strip()
                    if m_id and m_id != "0":
                        seen_set = seen_area_keys.setdefault(m_id, set())
                        if area_name not in seen_set:
                            seen_set.add(area_name)
                            area_map.setdefault(m_id, []).append(
                                (canonical_area_name.casefold(), level_key.casefold(), area_name)
                            )

        immunity_element_labels = {
            damage_type: resolve_element_name(self.repo, damage_type)
            for damage_type, _ in DAMAGE_TYPES
        }
        immunity_full_labels = {
            damage_type: resolve_immunity_label(self.repo, damage_type)
            for damage_type, _ in DAMAGE_TYPES
        }

        for row in self.monstats:
            m_id = row.get('Id', '').strip()
            if not m_id: continue

            # Filter: only include monsters that are actually used/spawnable or bosses
            spawn_area_entries = area_map.get(m_id, [])
            is_boss = str(row.get('boss', '')).strip() == '1'
            if not spawn_area_entries and not is_boss: continue

            name_str = row.get('NameStr', '')
            name = resolve_localized_string(self.repo, name_str) or name_str or m_id
            canonical_name = resolve_canonical_string(self.repo, name_str) or name_str or m_id

            # Simple HP/Level read
            def to_int(v):
                try: return int(v) if v else 0
                except: return 0

            resists_hell = {
                damage_type: to_int(row.get(column))
                for damage_type, column in DAMAGE_TYPES
            }
            immunities = [code for code, value in resists_hell.items() if value >= 100]
            immunity_details = [
                {
                    "code": code,
                    "label": immunity_element_labels[code],
                    "immunity_label": immunity_full_labels[code],
                }
                for code in immunities
            ]
            immunity_labels = [detail["immunity_label"] for detail in immunity_details]

            level_norm = to_int(row.get('Level'))
            level_nm = to_int(row.get('Level(N)'))
            level_hell = to_int(row.get('Level(H)'))

            monsters.append({
                "id": m_id,
                "name": name,
                "canonical_name": canonical_name,
                "level_norm": level_norm,
                "level_nm": level_nm,
                "level_hell": level_hell,
                "hp_norm": self._format_hp(row, ('minHP', 'MinHP'), ('maxHP', 'MaxHP'), level_norm, ('L-HP', 'HP')),
                "hp_nm": self._format_hp(row, ('MinHP(N)',), ('MaxHP(N)',), level_nm, ('L-HP(N)', 'HP(N)')),
                "hp_hell": self._format_hp(row, ('MinHP(H)',), ('MaxHP(H)',), level_hell, ('L-HP(H)', 'HP(H)')),
                "resists_hell": resists_hell,
                "immunities_hell": immunities,
                "immunity_labels_hell": immunity_labels,
                "immunity_details_hell": immunity_details,
                "spawn_areas": [item[2] for item in sorted(spawn_area_entries, key=lambda item: (item[0], item[1]))],
                "is_boss": is_boss,
                "is_unique": False, # Simplified
                "status": _status_for_row(m_id, row, self.retail_monstats) if self.retail_repo else "unchanged",
                "changed_fields": self._changed_fields(row, self.retail_monstats.get(m_id)) if self.retail_repo else [],
            })

        return [{
            "act": "All Monsters",
            "monsters": sorted(monsters, key=lambda x: ((x.get("canonical_name") or x["name"]).casefold(), x["id"].casefold())),
        }]

    @staticmethod
    def _to_int_optional(value: Optional[str]) -> Optional[int]:
        text = str(value if value is not None else "").strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return None

    def _format_hp(
        self,
        row: Dict[str, str],
        min_cols: Tuple[str, ...],
        max_cols: Tuple[str, ...],
        level: int,
        monlvl_cols: Tuple[str, ...],
    ) -> str:
        raw_min = next((row.get(col) for col in min_cols if str(row.get(col, "")).strip() != ""), None)
        raw_max = next((row.get(col) for col in max_cols if str(row.get(col, "")).strip() != ""), None)
        min_val = self._to_int_optional(raw_min)
        max_val = self._to_int_optional(raw_max)
        if min_val is None and max_val is None:
            return "-"
        if min_val is None:
            min_val = max_val
        elif max_val is None:
            max_val = min_val
        assert min_val is not None and max_val is not None

        no_ratio = str(row.get('noRatio', '')).strip() == '1'
        if not no_ratio and self.monlvl and level > 0:
            lvl_row = self.monlvl.get(level) or self.monlvl.get(min(level, self._max_monlvl))
            if lvl_row:
                mult = next(
                    (
                        val
                        for col in monlvl_cols
                        if (val := self._to_int_optional(lvl_row.get(col))) is not None and val > 0
                    ),
                    None,
                )
                if mult is not None and mult > 0:
                    min_val = (min_val * mult) // 100
                    max_val = (max_val * mult) // 100

        return str(min_val) if min_val == max_val else f"{min_val}-{max_val}"

    def _changed_fields(self, row: Dict[str, str], old_row: Optional[Dict[str, str]]) -> List[str]:
        if not old_row:
            return []
        interesting = [
            "Level(H)", "MinHP(H)", "MaxHP(H)", "ResDm(H)", "ResMa(H)", "ResFi(H)",
            "ResLi(H)", "ResCo(H)", "ResPo(H)", "Velocity", "Run", "A1MinD(H)",
            "A1MaxD(H)", "A2MinD(H)", "A2MaxD(H)"
        ]
        return [
            field for field in interesting
            if normalize_d2_value(row.get(field, "")) != normalize_d2_value(old_row.get(field, ""))
        ]

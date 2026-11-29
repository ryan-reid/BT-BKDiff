from __future__ import annotations
from typing import List, Dict, Optional, Any
from d2lib.repository import D2Repository, D2RepositoryProtocol, resolve_difficulty_name
from d2lib.models import MechanicsSummaryDTO
from d2lib.services.comparison import ExcelComparisonService
from d2lib.services.base import _summarize_excel_diff

class MechanicsAnalyzerService:
    def __init__(self, repo: D2RepositoryProtocol, retail_repo: Optional[D2RepositoryProtocol] = None):
        self.repo = repo
        self.retail_repo = retail_repo

    def analyze_mechanics(self) -> MechanicsSummaryDTO:
        exp_changes: List[Dict[str, Any]] = []
        diff_changes: List[Dict[str, Any]] = []

        if self.retail_repo:
            # Compare Experience
            exp_bk = self.repo.get_excel_table('experience')
            exp_rt = self.retail_repo.get_excel_table('experience')
            exp_bk_by_key = {str(r.get('Level', '')).strip().lower(): r for r in exp_bk if r.get('Level')}
            exp_rt_by_key = {str(r.get('Level', '')).strip().lower(): r for r in exp_rt if r.get('Level')}

            exp_diff = ExcelComparisonService.compare_tables(exp_bk, exp_rt, 'Level', 'experience.txt')
            for lvl, row in exp_diff['modified_rows'].items():
                display_lvl = str(exp_bk_by_key.get(lvl, {}).get('Level') or exp_rt_by_key.get(lvl, {}).get('Level') or lvl).strip()
                for col, vals in row.items():
                    exp_changes.append({"level": display_lvl, "property": col, "retail": vals['bt_old'], "bk": vals['bk_new']})
            for lvl in exp_diff['added_rows']:
                src = exp_bk_by_key.get(lvl, {})
                display_lvl = str(src.get('Level') or lvl).strip()
                for col, val in src.items():
                    if col == 'Level' or str(val).strip() == '':
                        continue
                    exp_changes.append({"level": display_lvl, "property": col, "retail": "—", "bk": val})
            for lvl in exp_diff['removed_rows']:
                src = exp_rt_by_key.get(lvl, {})
                display_lvl = str(src.get('Level') or lvl).strip()
                for col, val in src.items():
                    if col == 'Level' or str(val).strip() == '':
                        continue
                    exp_changes.append({"level": display_lvl, "property": col, "retail": val, "bk": "—"})
            exp_changes.sort(key=self._experience_sort_key)

            # Compare Difficulty Levels
            dl_bk = self.repo.get_excel_table('difficultylevels')
            dl_rt = self.retail_repo.get_excel_table('difficultylevels')

            dl_diff = ExcelComparisonService.compare_tables(dl_bk, dl_rt, 'Name', 'difficultylevels.txt')
            for name, row in dl_diff['modified_rows'].items():
                display_difficulty = resolve_difficulty_name(self.repo, name)
                for col, vals in row.items():
                    diff_changes.append({
                        "difficulty": display_difficulty,
                        "difficulty_id": name,
                        "property": col,
                        "retail": vals['bt_old'],
                        "bk": vals['bk_new'],
                    })

        return {
            "experience_changes": exp_changes,
            "difficulty_changes": diff_changes,
            "skill_changes": self._table_summary("skills", "skill"),
            "missile_changes": self._table_summary("missiles", "Missile"),
            "charstat_changes": self._table_summary("charstats", "class"),
            "property_changes": self._table_summary("properties", "code"),
            "itemstat_changes": self._table_summary("itemstatcost", "Stat"),
            "gamble_changes": self._table_summary("gamble", "name"),
        }

    @staticmethod
    def _experience_sort_key(entry: Dict[str, Any]) -> tuple[int, int, str]:
        lvl_text = str(entry.get("level", "")).strip()
        if lvl_text.lower() == "maxlvl":
            return (0, 0, "")
        if lvl_text.isdigit():
            return (1, int(lvl_text), "")
        return (2, 0, lvl_text.lower())

    @staticmethod
    def _filter_table_rows(table_name: str, rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
        if table_name == "charstats":
            return [row for row in rows if str(row.get("class", "")).strip().lower() != "expansion"]
        return rows

    @staticmethod
    def _prepare_gamble_rows(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
        prepared: List[Dict[str, str]] = []
        seen: Dict[str, int] = {}
        for row in rows:
            raw_name = str(row.get("name", "")).strip()
            raw_code = str(row.get("code", "")).strip()
            base = f"{raw_name} ({raw_code})" if raw_name and raw_code else (raw_name or raw_code)
            if not base:
                continue
            base_lower = base.lower()
            seen[base_lower] = seen.get(base_lower, 0) + 1
            unique_key = base if seen[base_lower] == 1 else f"{base} #{seen[base_lower]}"
            copy_row = dict(row)
            copy_row["_gamble_key"] = unique_key
            prepared.append(copy_row)
        return prepared

    def _table_summary(self, table_name: str, key_col: str) -> List[Dict[str, Any]]:
        if not self.retail_repo:
            return []
        bk_rows = self._filter_table_rows(table_name, self.repo.get_excel_table(table_name))
        retail_rows = self._filter_table_rows(table_name, self.retail_repo.get_excel_table(table_name))
        if not bk_rows or not retail_rows:
            return []
        if table_name == "gamble":
            bk_rows = self._prepare_gamble_rows(bk_rows)
            retail_rows = self._prepare_gamble_rows(retail_rows)
            key_col = "_gamble_key"
        diff = ExcelComparisonService.compare_tables(bk_rows, retail_rows, key_col, f"{table_name}.txt")
        return _summarize_excel_diff(diff)

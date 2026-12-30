from __future__ import annotations

import contextlib
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from d2lib.domain.properties import (
    MISSING_PROPERTY_GROUP_FALLBACKS,
    _MISSING_PROPERTY_GROUP_FALLBACKS,
    _parse_int_safe,
    collapse_raw_properties,
)
from d2lib.models import PropertyDTO
from d2lib.repository import (
    D2RepositoryProtocol,
    get_charstats_class_rows,
    get_class_name_maps,
    resolve_localized_string,
)

_NUMBER_RE = re.compile(r"[+-]?\d+(?:\.\d+)?")
_PERCENT_FMT_RE = re.compile(r"%\+[diDI]")
_INT_FMT_RE = re.compile(r"%[diDI]")
_POSITIONAL_FMT_RE = re.compile(r"%(\+?)(\d+)")
_TIME_WRAPPER_KEYS: Dict[str, str] = {
    "0": "ModStre9e",  # Increases During Daytime
    "1": "ModStre9g",  # Increases Near Dusk
    "2": "ModStre9d",  # Increases During Nighttime
    "3": "ModStre9f",  # Increases Near Dawn
}

from d2lib.game_math import (
    FRAMES_PER_SECOND,
    POISON_BITRATE_DIVISOR,
    apply_hitshift,
    calculate_dynamic_charged_skill_range,
    calculate_dynamic_ctc_skill_level_range,
    calculate_poison_damage_total,
    format_poison_duration_seconds,
    round_poison_damage_total,
)

# Backwards-compatible alias kept for any external importers.
POISON_FRAMES_PER_SECOND = FRAMES_PER_SECOND


def resolve_property_sequence(resolver: Any, raw_props: Sequence[Tuple[str, str, str, str]]) -> List[PropertyDTO]:
    """Collapse split property sets and resolve through any resolver (full service or test stub)."""
    method = getattr(resolver, "resolve_property_list", None)
    if callable(method):
        return method(raw_props)
    resolved: List[PropertyDTO] = []
    for code, param, min_val, max_val in collapse_raw_properties(raw_props):
        clean = code.strip()
        if clean and clean.lower() != "xxx" and clean != "0":
            resolved.append(resolver.resolve_property(code, param, min_val, max_val))
    return resolved


def load_property_groups(
    repo: D2RepositoryProtocol,
    fallback_path: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Loads propertygroups.txt from the repository first, falling back to repo-local data."""
    getter = getattr(repo, "get_excel_table", None)
    if callable(getter):
        rows = getter("propertygroups")
        if isinstance(rows, list) and rows:
            return rows
    loader = getattr(repo, "load_tsv", None)
    if callable(loader) and fallback_path:
        if os.path.exists(fallback_path) or not getattr(repo, "mpq_path", ""):
            rows = loader(fallback_path)
            if isinstance(rows, list) and rows:
                return rows
    return []


# Property functions that roll a value between min and max (D2MOO ItemMods.cpp,
# ITEMMODS_PropertyFunc01 and the skill tab / single skill functions): reversed
# bounds are swapped and an empty bound is 0. Funcs 11 and 19 (on-event skills,
# charges) use min and max as chance or charges and level instead.
_MIN_MAX_ROLL_FUNCS = frozenset({"1", "2", "10", "22"})
# Functions whose par names a skill: on-event skills (11), charges (19), single skills (22).
_SKILL_PARAM_FUNCS = frozenset({"11", "19", "22"})
# Functions whose value is stored in their single stat: the rolled value (1, 2) or par (17).
_SAVED_VALUE_FUNCS = frozenset({"1", "2", "17"})


class PropertyResolverService:
    def __init__(self, repo: D2RepositoryProtocol, property_groups: Optional[List[Dict[str, str]]] = None):
        self.repo = repo
        effective_groups = property_groups if property_groups is not None else load_property_groups(repo)
        self.property_groups: Dict[str, Dict[str, str]] = {
            row["code"].strip().lower(): row
            for row in effective_groups
            if row.get("code", "").strip()
        }

        self.properties: Dict[str, Dict[str, str]] = {
            row.get("code", "").strip().lower(): row
            for row in repo.get_excel_table("properties")
            if row.get("code", "").strip()
        }
        self.stats: Dict[str, Dict[str, str]] = {
            row.get("Stat", "").strip().lower(): row
            for row in repo.get_excel_table("itemstatcost")
            if row.get("Stat", "").strip()
        }

        skills_data = repo.get_excel_table("skills")
        self.skills: Dict[str, Dict[str, str]] = {
            row.get("skill", "").strip().lower(): row
            for row in skills_data
            if row.get("skill", "").strip()
        }
        self.skills_by_id: Dict[str, Dict[str, str]] = {}
        use_row_index = bool(skills_data) and (
            (skills_data[0].get("skill") or "").strip().lower() == "attack"
            or str(skills_data[0].get("*Id") or "").strip() == "0"
        )
        if use_row_index:
            row_id = 0
            for row in skills_data:
                s_name = (row.get("skill") or "").strip()
                if not s_name or s_name.lower() == "expansion":
                    continue
                self.skills_by_id[str(row_id)] = row
                row_id += 1
        else:
            for row in skills_data:
                s_id = row.get("*Id") or row.get("Id") or row.get("*ID") or row.get("ID")
                if s_id:
                    self.skills_by_id[str(s_id).strip()] = row

        self.skill_desc: Dict[str, Dict[str, str]] = {
            row.get("skilldesc", "").strip().lower(): row
            for row in repo.get_excel_table("skilldesc")
            if row.get("skilldesc", "").strip()
        }
        class_rows = get_charstats_class_rows(repo)
        self.class_names, self.class_abbr_map = get_class_name_maps(repo)
        self.class_only_qualifiers: Dict[str, str] = {}

        self.skill_to_class: Dict[str, str] = {}
        row_id = 0
        for row in skills_data:
            s_name = row.get("skill", "").strip().lower()
            charclass = row.get("charclass", "").strip().lower()
            if use_row_index:
                if not s_name or s_name == "expansion":
                    continue
                s_id = str(row_id)
                row_id += 1
            else:
                s_id = row.get("*Id") or row.get("Id") or row.get("*ID") or row.get("ID")
            if charclass:
                if s_name:
                    self.skill_to_class[s_name] = charclass
                if s_id:
                    self.skill_to_class[str(s_id).strip()] = charclass

        self.class_skill_templates: Dict[str, str] = {}
        self.skill_tab_templates: Dict[str, str] = {}
        self.skill_tab_classes: Dict[str, str] = {}
        for class_index, row in enumerate(class_rows):
            raw_class = row.get("class", "").strip()
            key = row.get("StrAllSkills", "")
            text = resolve_localized_string(repo, key)
            if key and text:
                self.class_skill_templates[str(class_index)] = text
            class_key = row.get("StrClassOnly", "")
            qualifier = resolve_localized_string(repo, class_key)
            if not qualifier:
                localized_class = resolve_localized_string(repo, raw_class) or raw_class
                qualifier = f"({localized_class})" if localized_class else ""
            if raw_class:
                self.class_only_qualifiers[raw_class[:3].casefold()] = qualifier
            for tab in range(3):
                key = row.get(f"StrSkillTab{tab + 1}", "")
                text = resolve_localized_string(repo, key)
                tab_id = str(class_index * 3 + tab)
                if key and text:
                    self.skill_tab_templates[tab_id] = text
                    self.skill_tab_classes[tab_id] = qualifier

        self.monsters_by_hcidx: Dict[str, str] = {}
        self.monsters_by_id: Dict[str, str] = {}
        for row in repo.get_excel_table("monstats"):
            namestr = str(row.get("NameStr", "")).strip()
            localized = resolve_localized_string(repo, namestr) or namestr
            if not localized:
                continue
            hcidx = str(row.get("*hcIdx", "")).strip()
            mon_id = str(row.get("Id", "")).strip().casefold()
            if hcidx and hcidx not in self.monsters_by_hcidx:
                self.monsters_by_hcidx[hcidx] = localized
            if mon_id and mon_id not in self.monsters_by_id:
                self.monsters_by_id[mon_id] = localized

        self.montypes: Dict[str, str] = {}
        for row in repo.get_excel_table("montype"):
            mtype = str(row.get("type", "")).strip().casefold()
            if not mtype:
                continue
            name_key = str(row.get("strplur") or row.get("strsing") or "").strip()
            localized = resolve_localized_string(repo, name_key) or name_key
            if localized:
                self.montypes[mtype] = localized

        self.states_by_id: Dict[str, str] = {}
        self.states_by_name: Dict[str, Dict[str, str]] = {}
        for row in repo.get_excel_table("states"):
            state_name = str(row.get("state", "")).strip()
            if not state_name:
                continue
            self.states_by_name[state_name.lower()] = row
            state_id = str(row.get("*ID") or row.get("ID") or row.get("Id") or "").strip()
            if state_id:
                self.states_by_id[state_id] = state_name

        # Legacy empty attribute left for backwards compatibility with callers/tests.
        self.manual_overrides: Dict[str, str] = {}

    def _loc(self, key: str) -> str:
        return resolve_localized_string(self.repo, key)

    @staticmethod
    def _format_decimal(value: float) -> str:
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        return text or "0"

    @staticmethod
    def _range_text(min_val: str, max_val: str) -> str:
        if not min_val and not max_val:
            return ""
        if min_val == max_val or not max_val:
            return min_val
        if not min_val:
            return max_val
        try:
            n_min = float(min_val)
            n_max = float(max_val)
        except ValueError:
            n_min = n_max = 0.0
        if n_min < 0 and n_max < 0:
            abs_min = min_val.lstrip("-")
            abs_max = max_val.lstrip("-")
            lo, hi = (abs_min, abs_max) if abs(n_min) <= abs(n_max) else (abs_max, abs_min)
            return f"-({lo}-{hi})"
        if n_min < 0 < n_max:
            # "-50-50" reads as one negative range; the game's roll spans both signs (#211).
            return f"{min_val} to +{max_val}"
        return f"{min_val}-{max_val}"

    @staticmethod
    def _parse_int(raw: str, default: int = 0) -> int:
        try:
            return int(str(raw).strip())
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _parse_numeric_values(*raw_values: str) -> List[float]:
        values: List[float] = []
        for raw in raw_values:
            text = str(raw or "").strip()
            if not text:
                continue
            try:
                values.append(float(text))
            except ValueError:
                values.extend(float(match) for match in _NUMBER_RE.findall(text))
        return values

    @staticmethod
    def _substitute_numeric(fmt_string: str, range_str: str, v_min: int) -> str:
        text = fmt_string
        is_neg = range_str.startswith("-") or v_min < 0
        sign = "" if is_neg else "+"
        if _PERCENT_FMT_RE.search(text):
            replacement = range_str if range_str.startswith(("+", "-")) else f"{sign}{range_str}"
            text = _PERCENT_FMT_RE.sub(lambda _: replacement, text)
        elif _INT_FMT_RE.search(text):
            if range_str.startswith("-") and re.search(r"\+%[diDI]", text):
                text = re.sub(r"\+%[diDI]", lambda _: range_str, text)
            elif "-%d" in text.lower() and range_str.startswith("-"):
                text = re.sub(r"-%[diDI]", lambda _: range_str, text)
            else:
                text = _INT_FMT_RE.sub(lambda _: range_str, text)
        return text.replace("%%", "%")

    @staticmethod
    def _substitute_positional(fmt_string: str, args: Sequence[str]) -> Optional[str]:
        """Substitute D2 positional tokens (`%0`, `%1`, `%+0`, ...) when present."""
        if not _POSITIONAL_FMT_RE.search(fmt_string):
            return None
        text = fmt_string.replace("%%", "%")

        def _repl(match: re.Match[str]) -> str:
            plus_flag, idx_str = match.group(1), match.group(2)
            idx = int(idx_str)
            if idx >= len(args):
                return match.group(0)
            val = str(args[idx])
            if plus_flag and val and not val.startswith(("+", "-")):
                return f"+{val}"
            return val

        return _POSITIONAL_FMT_RE.sub(_repl, text)

    @staticmethod
    def _append_per_level_unit(text: str, value_str: str) -> str:
        """Annotate substituted per-character-level values with `/lvl` while keeping `%`."""
        clean_val = str(value_str or "").strip()
        if not clean_val:
            return text
        pattern = re.compile(rf"([+-]?{re.escape(clean_val)}%?)")
        return pattern.sub(r"\1/lvl", text, count=1)

    @staticmethod
    def label_from_template(template: str, protected_names: Sequence[str] = ()) -> str:
        """Extracts an unvalued localized stat label from a format template or resolved string."""
        text = str(template or "").strip()
        if not text:
            return ""
        replacements: Dict[str, str] = {}
        for index, name in enumerate(protected_names):
            clean = str(name or "").strip()
            if clean and clean in text:
                marker = f"__d2p{index}__"
                text = text.replace(clean, marker)
                replacements[marker] = clean

        placeholder_or_num = (
            r"(?:[+\-]?\s*%\+?[diDI](?:%%|%)?"
            r"|[+\-]?\s*%\+?\d+(?:%%|%)?"
            r"|[+\-]?#(?:\s*-\s*#)?%?"
            r"|-\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)%?(?:/lvl)?"
            r"|[+\-]?\d+(?:\.\d+)?(?:-[+\-]?\d+(?:\.\d+)?)?%?(?:/lvl)?)"
        )
        had_leading_placeholder = bool(
            re.match(rf"^(?:\(?{placeholder_or_num}\)?|Adds\s+{placeholder_or_num})", text, re.IGNORECASE)
        )
        text = re.sub(r"\([^)]*%\+?[diDI][^)]*\)", lambda m: m.group(0) if "/" in m.group(0) else "", text)
        text = re.sub(r"[+\-]?\s*%\+?[diDI](?:%%|%)?", "", text)
        text = re.sub(r"[+\-]?\s*%\+?\d+(?:%%|%)?", "", text)
        text = text.replace("%s", "")
        text = re.sub(r"[+\-]?#(?:\s*-\s*#)?%?", "", text)
        text = re.sub(r"-\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)%?(?:/lvl)?", "", text)
        text = re.sub(r"(?<![A-Za-z0-9_])[+\-]?\d+(?:\.\d+)?(?:-[+\-]?\d+(?:\.\d+)?)?%?(?:/lvl)?", "", text)
        text = text.replace("%%", "%")
        text = re.sub(r"\(\s*[/:\-\s]*\s*\)", "", text)
        text = re.sub(r"\(\s*[/:\-\s]+", "(", text)
        text = re.sub(r"\s+", " ", text).strip(" +-:/·")
        text = text.lstrip("% ").strip()
        if had_leading_placeholder:
            text = re.sub(r"^(?:to|zu)\s+", "", text, flags=re.IGNORECASE)
        else:
            text = re.sub(r"^(?:Adds)\s+", "", text)
        text = re.sub(r"\s+", " ", text).strip(" +-:/·")

        for marker, name in replacements.items():
            text = text.replace(marker, name)
        return text[0].upper() + text[1:] if text else ""

    @staticmethod
    def _make_dto(
        code: str,
        param: str,
        min_val: str,
        max_val: str,
        resolved_text: str,
        *,
        canonical_code: str = "",
        stats: Optional[List[str]] = None,
        label: str = "",
        numeric_values: Optional[List[float]] = None,
        parameter_key: str = "",
        base_text: str = "",
        is_unknown: bool = False,
    ) -> PropertyDTO:
        dto: PropertyDTO = {
            "code": code,
            "param": param,
            "min_val": min_val,
            "max_val": max_val,
            "resolved_text": resolved_text,
            "canonical_code": canonical_code or code.strip().lower(),
            "stats": list(stats or []),
            "label": label,
            "numeric_values": list(numeric_values or []),
            "parameter_key": parameter_key,
            "is_unknown": is_unknown,
        }
        if base_text:
            dto["base_text"] = base_text
        return dto

    def _ctc_chance_text(self, min_val: str) -> str:
        clean = str(min_val or "").strip()
        return "5" if clean in ("", "0") else clean

    def _ctc_level_text(self, param: str, min_val: str, max_val: str) -> str:
        clean_max = str(max_val or "").strip()
        if clean_max == "0":
            skill_row = self._resolve_skill_row(param) or {}
            reqlevel = self._parse_int(skill_row.get("reqlevel", "0"), 0)
            lo, hi = calculate_dynamic_ctc_skill_level_range(reqlevel, reqlevel)
            return str(lo) if lo == hi else f"{lo}-{hi}"
        return clean_max or str(min_val or "").strip() or "1"

    def _item_proc_text(self, skill_name_or_id: str, level_text: str) -> str:
        """D2R's own item text for a skill with ``item proc text`` in skilldesc.txt (Mark of
        the Bear, Mark of the Wolf), which the game shows instead of "N% chance to cast".

        The string's ``%s`` are filled with the skill's first ``item proc descline count``
        desc lines, and the lines are shown bottom to top as the game draws item text:
        "Werebear strikes grant Mark for 180 seconds" then "Mark of the Bear: +25% Attack
        Speed, Physical Damage Received Reduced by 20%" (#211).
        """
        skill = self._resolve_skill_row(skill_name_or_id)
        if not skill:
            return ""
        desc = self.skill_desc.get(str(skill.get("skilldesc", "") or "").strip().lower(), {})
        template = self.repo.get_string(str(desc.get("item proc text", "") or "").strip()) or ""
        if not template:
            return ""
        try:
            count = int(str(desc.get("item proc descline count", "") or "0").strip() or "0")
            level = int(str(level_text or "1").split("-")[0])
        except ValueError:
            return ""
        from d2lib.calc_eval import try_eval_d2_calc

        def value(calc: str) -> Optional[float]:
            expr = re.sub(r"\bpar(\d+)\b", lambda m: str(skill.get(f"Param{m.group(1)}", "") or "0").strip() or "0", calc)
            expr = re.sub(r"\blvl\b", str(level), expr)
            expr = re.sub(r"\blen\b", f"({skill.get('auralencalc', '') or '0'})", expr)
            return try_eval_d2_calc(expr)

        parts: List[str] = []
        for index in range(1, count + 1):
            line, calc = str(desc.get(f"descline{index}", "") or "").strip(), str(desc.get(f"desccalca{index}", "") or "").strip()
            amount = value(calc) if calc else None
            if amount is None:
                return ""
            if line == "12":
                # Descline 12 is a duration in frames.
                parts.append(f"{amount / 25:g} seconds")
                continue
            fmt = self.repo.get_string(str(desc.get(f"desctexta{index}", "") or "").strip()) or ""
            whole = int(amount)
            text = re.sub(r"%\+d", f"{whole:+d}", fmt)
            text = text.replace("%d", str(whole)).replace("%%", "%")
            parts.append(text)
        filled = template
        for part in parts:
            filled = filled.replace("%s", part, 1)
        lines = [line.strip() for line in filled.split("\n") if line.strip()]
        if not lines:
            return ""
        lines.reverse()
        # Join a heading that ends in ":" with the lines after it.
        out: List[str] = []
        for line in lines:
            if out and out[-1].endswith(":"):
                out[-1] = f"{out[-1]} {line}"
            elif out and ":" in out[-1] and not out[-1].endswith(":") and len(out) > 1:
                out[-1] = f"{out[-1]}, {line}"
            else:
                out.append(line)
        return ". ".join(out)

    def _resolve_skill_row(self, skill_name_or_id: str) -> Optional[Dict[str, str]]:
        clean = str(skill_name_or_id).strip()
        if not clean or clean == "0":
            return None
        return self.skills_by_id.get(clean) if clean.isdigit() else self.skills.get(clean.lower())

    def canonical_skill_key(self, param: str) -> str:
        """Return canonical lowercase skill name so shifted numeric skill IDs still match."""
        clean = str(param or "").strip()
        if not clean:
            return ""
        row = self._resolve_skill_row(clean)
        if row:
            skill_name = str(row.get("skill", "")).strip()
            if skill_name:
                return skill_name.lower()
        return clean.lower()

    def resolve_skill_name(self, skill_name_or_id: str) -> str:
        clean = str(skill_name_or_id).strip()
        if not clean or clean == "0":
            return clean
        skill = self._resolve_skill_row(clean)
        if skill:
            desc_key = skill.get("skilldesc", "").strip().lower()
            if desc_key in self.skill_desc:
                str_name_key = self.skill_desc[desc_key].get("str name", "").strip()
                resolved = self.repo.get_string(str_name_key)
                if resolved:
                    return resolved
            return skill.get("skill", "").strip()
        return clean

    def _skill_qualifier(self, skill_name_or_id: str) -> str:
        skill = self._resolve_skill_row(skill_name_or_id)
        if not skill:
            return ""
        cc = skill.get("charclass", "").strip().casefold()
        return self.class_only_qualifiers.get(cc, "")

    @contextlib.contextmanager
    def saved_item_values(self):
        """Within this block, values are limited to their stat's save field (see
        :meth:`saved_value`). Use it for stats the game saves on the item: uniques, sets,
        runewords and magic affixes. A socketed gem or rune's bonus comes from gems.txt
        when the item is loaded, so it is not limited."""
        previous = getattr(self, "_limit_saved_values", False)
        self._limit_saved_values = True
        try:
            yield self
        finally:
            self._limit_saved_values = previous

    def saved_range(self, stat: str) -> Optional[Tuple[int, int]]:
        """The values a stat's save field holds: ``-Save Add`` to ``2**Save Bits - 1 - Save Add``."""
        row = self.stats.get(str(stat or "").strip().lower())
        if not row:
            return None
        try:
            bits = int(str(row.get("Save Bits", "") or "").strip())
            add = int(str(row.get("Save Add", "") or "0").strip() or "0")
        except ValueError:
            return None
        if bits <= 0:
            return None
        return -add, (1 << bits) - 1 - add

    def saved_value(self, stat: str, value: int) -> int:
        """The value an item keeps for ``stat``: the game stores a value outside the save
        field as the largest value the field holds, below or above it (measured: The Grim
        Reaper's -50 life becomes +479, Arcanna's Head 85% mana becomes 63%; #209)."""
        bounds = self.saved_range(stat) if getattr(self, "_limit_saved_values", False) else None
        if bounds is None:
            return value
        low, high = bounds
        return value if low <= value <= high else high

    def _stat_meta(self, prop: Dict[str, str]) -> List[str]:
        return [
            prop.get(f"stat{i}", "").strip()
            for i in range(1, 8)
            if prop.get(f"stat{i}", "").strip()
        ]

    def _format_stat_entry(
        self,
        stat: Dict[str, str],
        min_val: str,
        max_val: str,
        param: str = "",
        *,
        use_dgrp: bool = False,
    ) -> Optional[Tuple[str, str, List[float], str]]:
        prefix = "dgrp" if use_dgrp else "desc"
        str_pos = stat.get(f"{prefix}strpos", "").strip()
        str_neg = stat.get(f"{prefix}strneg", "").strip()
        str_2 = stat.get(f"{prefix}str2", "").strip()
        if not str_pos:
            return None

        v_min = self._parse_int(min_val, 0)
        v_max = self._parse_int(max_val, v_min)
        desc_func = stat.get(f"{prefix}func", "0").strip()
        desc_val = stat.get(f"{prefix}val", "").strip()
        op_base = stat.get("op base", "").strip().lower()
        range_str = self._range_text(min_val, max_val)

        str_key = str_pos if (v_min >= 0 or not str_neg) else str_neg
        fmt_string = self._loc(str_key)
        if not fmt_string:
            return None
        str_2_text = self._loc(str_2) if str_2 else ""

        # 1. Per-character-level stats (op base = level)
        if not use_dgrp and op_base == "level":
            op_param = self._parse_int(stat.get("op param", "0"), 0)
            factor = 2 ** op_param
            p_min = v_min / factor
            p_max = v_max / factor
            p_range = (
                self._format_decimal(p_min)
                if p_min == p_max
                else f"{self._format_decimal(p_min)}-{self._format_decimal(p_max)}"
            )
            num_vals = [p_min] if p_min == p_max else [p_min, p_max]
            text = self._substitute_numeric(fmt_string, p_range, 1 if p_min >= 0 else -1)
            text = self._append_per_level_unit(text, p_range)
            label = self.label_from_template(fmt_string)
            if str_2_text:
                text = f"{text} {str_2_text}".strip()
                label = f"{label} {str_2_text}".strip()
            return text, label, num_vals, ""

        # 2. Time-of-day stats (descfunc 17, 18)
        if desc_func in {"17", "18"}:
            base_text = self._substitute_numeric(fmt_string, range_str, v_min)
            wrapper_key = _TIME_WRAPPER_KEYS.get(str(param).strip(), "ModStre9d")
            wrapper = self._loc(wrapper_key)
            if wrapper and "%s" in wrapper:
                text = wrapper.replace("%s", base_text)
                label_wrapper = wrapper.replace("%s", self.label_from_template(fmt_string))
                return text, label_wrapper, self._parse_numeric_values(min_val, max_val), str(param).strip()
            return (
                f"{base_text} {str_2_text}".strip() if str_2_text else base_text,
                self.label_from_template(fmt_string),
                self._parse_numeric_values(min_val, max_val),
                str(param).strip(),
            )

        # 3. Howl / monster flee percentage (descfunc 5): 128 == 100%, integer truncation in D2
        if desc_func == "5":
            scaled_min = (v_min * 100) // 128
            scaled_max = (v_max * 100) // 128
            scaled_range = str(scaled_min) if scaled_min == scaled_max else f"{scaled_min}-{scaled_max}"
            text = self._substitute_numeric(fmt_string, scaled_range, scaled_min)
            return text, self.label_from_template(fmt_string), [float(scaled_min)] if scaled_min == scaled_max else [float(scaled_min), float(scaled_max)], ""

        # 4. Replenish durability (descfunc 11)
        if desc_func == "11":
            val = self._parse_int(min_val or param, 0)
            if val >= 100:
                per_sec = val // 100
                text = self._substitute_numeric(fmt_string, str(per_sec), per_sec)
                return text, self.label_from_template(fmt_string), [float(per_sec)], ""
            if val > 0:
                seconds = max(1, round(100 / val))
                in_sec_fmt = self._loc("ModStre9u")
                if in_sec_fmt:
                    pos_text = self._substitute_positional(in_sec_fmt, ("1", str(seconds)))
                    if pos_text is not None:
                        return pos_text, self.label_from_template(in_sec_fmt), [1.0, float(seconds)], ""
                    if in_sec_fmt.count("%d") >= 2:
                        if getattr(self.repo, "locale", "") == "jaJP" or "秒ごと" in in_sec_fmt:
                            first, second = str(seconds), "1"
                        else:
                            first, second = "1", str(seconds)
                        text = in_sec_fmt.replace("%d", first, 1).replace("%d", second, 1)
                        return text, self.label_from_template(in_sec_fmt), [1.0, float(seconds)], ""
                text = self._substitute_numeric(fmt_string, str(val), val)
                return text, self.label_from_template(fmt_string), [float(val)], ""

        # 5. Chance to cast on attack/striking/struck/kill/death/level-up (descfunc 15)
        if desc_func == "15":
            if "%" not in fmt_string:
                return fmt_string, self.label_from_template(fmt_string), self._parse_numeric_values(min_val, max_val), ""
            skill_name = self.resolve_skill_name(param)
            chance = self._ctc_chance_text(min_val)
            level = self._ctc_level_text(param, min_val, max_val)
            proc_text = self._item_proc_text(param, level)
            if proc_text:
                return proc_text, self.label_from_template(proc_text, protected_names=[skill_name]), self._parse_numeric_values(chance, level), self.canonical_skill_key(param)
            pos_text = self._substitute_positional(fmt_string, (chance, level, skill_name))
            if pos_text is not None:
                text = pos_text
            else:
                text = fmt_string.replace("%%", "%")
                text = _INT_FMT_RE.sub(lambda _: chance, text, count=1)
                text = _INT_FMT_RE.sub(lambda _: level, text, count=1)
                text = text.replace("%s", skill_name)
            label = self.label_from_template(text, protected_names=[skill_name])
            return text, label, self._parse_numeric_values(chance, level), self.canonical_skill_key(param)

        # 6. Aura when equipped (descfunc 16)
        if desc_func == "16":
            skill_name = self.resolve_skill_name(param)
            pos_text = self._substitute_positional(fmt_string, (range_str, skill_name))
            if pos_text is not None:
                text = pos_text
            else:
                text = self._substitute_numeric(fmt_string, range_str, v_min).replace("%s", skill_name)
            label = self.label_from_template(text, protected_names=[skill_name])
            return text, label, self._parse_numeric_values(min_val, max_val), self.canonical_skill_key(param)

        # 7. Attack Rating / Damage vs Monster Type (descfunc 22)
        if desc_func == "22":
            mon_type = self.montypes.get(str(param).strip().casefold()) or self._loc(str(param).strip()) or str(param).strip()
            base_text = self._substitute_numeric(fmt_string, range_str, v_min)
            text = f"{base_text} {mon_type}".strip()
            label = self.label_from_template(text, protected_names=[mon_type] if mon_type else ())
            return text, label, self._parse_numeric_values(min_val, max_val), str(param).strip()

        # 8. Reanimate as: monster (descfunc 23)
        if desc_func == "23":
            mon_key = str(param).strip()
            mon_name = (
                self.monsters_by_hcidx.get(mon_key)
                or self.monsters_by_id.get(mon_key.casefold())
                or self._loc(mon_key)
                or mon_key
            )
            low_pct, high_pct = sorted((v_min, v_max))
            pct_str = str(low_pct) if low_pct == high_pct else f"{low_pct}-{high_pct}"
            text = fmt_string.replace("%%", "%").replace("%0", pct_str).replace("%1", mon_name)
            label = self.label_from_template(text, protected_names=[mon_name] if mon_name else ())
            nums = [float(low_pct)] if low_pct == high_pct else [float(low_pct), float(high_pct)]
            return text, label, nums, mon_key

        # 9. Charged skill (descfunc 24)
        if desc_func == "24":
            skill_name = self.resolve_skill_name(param)
            charges = min_val or "0"
            level = max_val or min_val or "1"
            try:
                raw_chg = int((min_val or "0").strip() or "0")
                raw_lvl = int((max_val or min_val or "1").strip() or "1")
            except ValueError:
                raw_chg = 0
                raw_lvl = 1
            if raw_chg < 0 or raw_lvl < 0:
                (lvl_lo, lvl_hi), (chg_lo, chg_hi) = calculate_dynamic_charged_skill_range(raw_chg, raw_lvl)
                level = str(lvl_lo) if lvl_lo == lvl_hi else f"{lvl_lo}-{lvl_hi}"
                charges = str(chg_lo) if chg_lo == chg_hi else f"{chg_lo}-{chg_hi}"
            pos_text = self._substitute_positional(fmt_string, (level, skill_name, charges, charges))
            if pos_text is not None:
                text = pos_text
            else:
                text = fmt_string.replace("%%", "%")
                text = _INT_FMT_RE.sub(lambda _: level, text, count=1)
                text = text.replace("%s", skill_name, 1)
                text = _INT_FMT_RE.sub(lambda _: charges, text, count=1)
                text = _INT_FMT_RE.sub(lambda _: charges, text, count=1)
            label = self.label_from_template(text, protected_names=[skill_name])
            return text, label, self._parse_numeric_values(level, charges), self.canonical_skill_key(param)

        # 10. Single class skill + class-only qualifier (descfunc 27)
        if desc_func == "27":
            skill_name = self.resolve_skill_name(param)
            qualifier = self._skill_qualifier(param)
            pos_text = self._substitute_positional(fmt_string, (range_str, skill_name, qualifier))
            if pos_text is not None:
                text = pos_text
            else:
                text = self._substitute_numeric(fmt_string, range_str, v_min)
                text = text.replace("%s", skill_name, 1).replace("%s", qualifier, 1)
            if not qualifier:
                text = re.sub(r"\(\s*\)", "", text)
            else:
                text = re.sub(r"\(\(([^()]*)\)\)", r"(\1)", text)
            text = re.sub(r"\s+", " ", text).strip()
            label = self.label_from_template(text, protected_names=[skill_name, qualifier])
            return text, label, self._parse_numeric_values(min_val, max_val), self.canonical_skill_key(param)

        # 11. Oskill (descfunc 28)
        if desc_func == "28":
            skill_name = self.resolve_skill_name(param)
            pos_text = self._substitute_positional(fmt_string, (range_str, skill_name))
            if pos_text is not None:
                text = pos_text
            else:
                text = self._substitute_numeric(fmt_string, range_str, v_min).replace("%s", skill_name)
            label = self.label_from_template(text, protected_names=[skill_name])
            return text, label, self._parse_numeric_values(min_val, max_val), self.canonical_skill_key(param)

        # 12. Freeze Target / Blinds Target (descfunc 12)
        if desc_func == "12":
            text = fmt_string.replace("%%", "%")
            if min_val != max_val or abs(v_min) > 1:
                signed = range_str if range_str.startswith(("+", "-")) else f"+{range_str}"
                if desc_val == "1":
                    text = f"{signed} {text}"
                elif desc_val == "2":
                    text = f"{text} {signed}"
            if str_2_text:
                text = f"{text} {str_2_text}".strip()
            return text, self.label_from_template(fmt_string), self._parse_numeric_values(min_val, max_val), ""

        # 13. Format strings with placeholders (descfunc 19, 29, or any template with %d/%i)
        if _PERCENT_FMT_RE.search(fmt_string) or _INT_FMT_RE.search(fmt_string):
            sub_range = range_str
            sub_vmin = v_min
            if desc_func == "29" and (v_min < 0 or v_max < 0):
                abs_lo, abs_hi = sorted((abs(v_min), abs(v_max)))
                sub_range = str(abs_lo) if abs_lo == abs_hi else f"{abs_lo}-{abs_hi}"
                sub_vmin = abs_lo
            text = self._substitute_numeric(fmt_string, sub_range, sub_vmin)
            if str_2_text:
                text = f"{text} {str_2_text}".strip()
            label = self.label_from_template(fmt_string)
            if str_2_text:
                label = f"{label} {str_2_text}".strip()
            return text, label, self._parse_numeric_values(min_val, max_val), ""

        # 14. Classic descval formatting without inline %d placeholders (descfunc 1..9, 20, etc.)
        text = fmt_string.replace("%%", "%")
        if desc_val != "0" and range_str:
            is_pct = desc_func in {"2", "4", "7", "8", "20"}
            needs_sign = desc_func in {"1", "4", "6", "7", "8"}
            prefix_sign = "+" if (needs_sign and v_min >= 0 and not range_str.startswith(("+", "-"))) else ""
            suffix_pct = "%" if is_pct else ""
            formatted_val = f"{prefix_sign}{range_str}{suffix_pct}"
            if desc_val == "1":
                text = f"{formatted_val} {text}"
            elif desc_val == "2":
                sep = "" if text.endswith((" ", ":")) else " "
                text = f"{text}{sep}{formatted_val}"
            elif desc_func == "3" and desc_val == "" and text.endswith("x"):
                text = f"{text}{range_str}"
        if str_2_text:
            text = f"{text} {str_2_text}".strip()
        label = self.label_from_template(fmt_string)
        if str_2_text:
            label = f"{label} {str_2_text}".strip()
        return text, label, self._parse_numeric_values(min_val, max_val), ""

    def format_desc(self, stat_code: str, min_val: str, max_val: str, param: str = "") -> Optional[str]:
        stat = self.stats.get(stat_code.lower())
        if not stat:
            return None
        formatted = self._format_stat_entry(stat, min_val, max_val, param, use_dgrp=False)
        return formatted[0] if formatted else None

    def _resolve_tooltip_fallback(
        self,
        code_orig: str,
        code_lower: str,
        prop: Dict[str, str],
        param: str,
        min_val: str,
        max_val: str,
        actual_min: str,
        actual_max: str,
        range_str: str,
    ) -> Optional[PropertyDTO]:
        tooltip = prop.get("*Tooltip", "").strip()
        if not tooltip or tooltip == "0":
            return None
        func, val1 = prop.get("func1", "0").strip(), prop.get("val1", "0").strip()
        res_text = tooltip
        display_range = range_str
        if "-#" in res_text:
            try:
                display_min = str(abs(int(actual_min))) if actual_min else actual_min
                display_max = str(abs(int(actual_max))) if actual_max else actual_max
                display_range = display_min if display_min == display_max else f"{display_min}-{display_max}"
            except ValueError:
                display_range = range_str
        if func == "36":
            res_text = res_text.replace("#", val1)
        elif res_text.count("#") > 1 and "-" in display_range:
            for part in display_range.split("-"):
                res_text = res_text.replace("#", part, 1)
        else:
            res_text = res_text.replace("#", display_range)

        if code_lower == "pierce" and "#" not in tooltip and display_range:
            res_text = f"{display_range}% {res_text}"

        protected: List[str] = []
        param_key = ""
        if "[Class Skill Tab]" in res_text:
            tab_label = f"Tab {param}"
            res_text = res_text.replace("[Class Skill Tab]", tab_label)
            protected.append(tab_label)
            param_key = str(param).strip()
        if "[Class]" in res_text:
            if func == "36":
                cls = "Random Class" if actual_min != actual_max else self.class_names.get(actual_min, f"Class {actual_min}")
            else:
                set1 = prop.get("set1", "").strip()
                cls_id = set1 if set1 and set1 != "0" else param
                cls = self.class_names.get(str(cls_id))
                if not cls:
                    skill_cls_abbr = self.skill_to_class.get(str(param).strip().lower())
                    if skill_cls_abbr:
                        cls = self.class_abbr_map.get(skill_cls_abbr)
                if not cls:
                    cls = "Class"
            res_text = res_text.replace("[Class]", cls)
            protected.append(cls)
        if "[Skill]" in res_text or "%s" in res_text:
            skill_name = self.resolve_skill_name(param)
            res_text = res_text.replace("[Skill]", skill_name).replace("%s", skill_name)
            protected.append(skill_name)
            param_key = self.canonical_skill_key(param)

        label = self.label_from_template(tooltip.replace("[Class Skill Tab]", f"Tab {param}").replace("[Skill]", self.resolve_skill_name(param) if "[Skill]" in tooltip else "").replace("%s", self.resolve_skill_name(param) if "%s" in tooltip else ""), protected_names=protected)
        if "[Skill]" in tooltip or "%s" in tooltip or "[Class Skill Tab]" in tooltip or "[Class]" in tooltip:
            label = self.label_from_template(res_text, protected_names=protected)
        return self._make_dto(
            code_orig,
            param,
            min_val,
            max_val,
            res_text,
            canonical_code=code_lower,
            stats=self._stat_meta(prop) or [code_lower],
            label=label,
            numeric_values=self._parse_numeric_values(actual_min, actual_max, param if func == "14" else ""),
            parameter_key=param_key,
        )

    def _resolve_engine_native(
        self,
        code_orig: str,
        code_lower: str,
        prop: Dict[str, str],
        param: str,
        min_val: str,
        max_val: str,
        actual_min: str,
        actual_max: str,
        range_str: str,
    ) -> Optional[PropertyDTO]:
        func1 = prop.get("func1", "0").strip()
        stats = self._stat_meta(prop)
        num_vals = self._parse_numeric_values(actual_min, actual_max)
        v_min = self._parse_int(actual_min, 0)

        # Skill tabs and class skills (already driven by charstats localization)
        if code_lower == "skilltab":
            tab_key = str(param).strip()
            template = self.skill_tab_templates.get(tab_key)
            if template:
                text = self._substitute_numeric(template, range_str, v_min)
                qualifier = self.skill_tab_classes.get(tab_key, "")
                if qualifier and qualifier not in text:
                    text = f"{text} {qualifier}".strip()
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats or ["item_addskill_tab"],
                    label=self.label_from_template(template),
                    numeric_values=num_vals, parameter_key=tab_key,
                )
        elif code_lower == "war-tab-rand" or (prop.get("stat1") == "item_addskill_tab" and func1 == "10" and len(stats) > 1):
            options = []
            for i in range(1, 8):
                tab_id = str(prop.get(f"val{i}") or "").strip()
                tpl_tab = self.skill_tab_templates.get(tab_id)
                if not tpl_tab:
                    continue
                opt_text = self._substitute_numeric(tpl_tab, range_str, v_min)
                qualifier = self.skill_tab_classes.get(tab_id, "")
                if qualifier and qualifier not in opt_text:
                    opt_text = f"{opt_text} {qualifier}".strip()
                options.append(opt_text)
            if options:
                text = self._format_group_options(options, pick_mode="2")
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats,
                    label=self.label_from_template(text), numeric_values=num_vals,
                )
        elif prop.get("stat1") == "item_addclassskills" and func1 == "21":
            template = self.class_skill_templates.get(prop.get("val1", ""))
            if template:
                text = self._substitute_numeric(template, range_str, v_min)
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats,
                    label=self.label_from_template(template), numeric_values=num_vals,
                    parameter_key=prop.get("val1", "").strip(),
                )
        elif prop.get("stat1") == "item_addclassskills" and func1 == "36":
            val1 = prop.get("val1", "").strip() or "1"
            v1_int = self._parse_int(val1, 1)
            if actual_min == actual_max and actual_min in self.class_skill_templates:
                template = self.class_skill_templates[actual_min]
                text = self._substitute_numeric(template, val1, v1_int)
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats,
                    label=self.label_from_template(template), numeric_values=[float(v1_int)],
                    parameter_key=actual_min,
                )
            rand_tpl = self._loc("chronicleRandomClassSkillLevel")
            if rand_tpl:
                text = self._substitute_numeric(rand_tpl, val1, v1_int)
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats,
                    label=self.label_from_template(rand_tpl), numeric_values=[float(v1_int)],
                )

        # Random skill from a class range (func1 = 12, e.g. Ormus' Robes)
        if func1 == "12" or code_lower == "skill-rand":
            bonus = param.strip() if str(param).strip() else "1"
            b_int = self._parse_int(bonus, 1)
            sk_row = self.skills_by_id.get(actual_min, {})
            c_abbr = sk_row.get("charclass", "").strip().lower()
            cls_name = self.class_abbr_map.get(c_abbr, "")
            qualifier = self.class_only_qualifiers.get(c_abbr, "")
            tpl = self._loc("chronicleItemModifierClassSkillRandom")
            if tpl and cls_name:
                text = self._substitute_numeric(tpl, bonus, b_int)
                text = text.replace("%s", cls_name, 1).replace("%s", qualifier, 1)
                text = re.sub(r"\s+", " ", text).strip()
                label = self.label_from_template(text, protected_names=[cls_name, qualifier])
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats or ["item_singleskill"],
                    label=label, numeric_values=[float(b_int)],
                    parameter_key=f"{actual_min}-{actual_max}",
                )
            if not prop.get("*Tooltip"):
                fallback_cls = cls_name or "Class"
                text = f"+{bonus} to Random {fallback_cls} Skill"
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats or ["item_singleskill"],
                    label=f"Random {fallback_cls} Skill", numeric_values=[float(b_int)],
                    parameter_key=f"{actual_min}-{actual_max}",
                )

        # Cold / Poison duration properties
        if code_lower == "cold-len":
            return self._resolve_cold_length(code_orig, param, min_val, max_val, actual_min, actual_max, stats)
        if code_lower == "pois-len":
            dur_text = self._format_frame_duration(actual_min, actual_max)
            text = f"Poison Duration: {dur_text}"
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=stats or ["poisonlength"],
                label="Poison Duration", numeric_values=self._parse_numeric_values(actual_min, actual_max),
            )

        # Elemental range helpers
        def elemental_range(range_key: str, single_key: str, default_label: str) -> Optional[Tuple[str, str]]:
            if actual_min == actual_max and single_key:
                single_tpl = self._loc(single_key)
                if single_tpl:
                    return self._substitute_numeric(single_tpl, actual_min, v_min), self.label_from_template(single_tpl)
            range_tpl = self._loc(range_key)
            if range_tpl:
                text = range_tpl.replace("%d", actual_min, 1).replace("%d", actual_max, 1) if actual_min != actual_max else (
                    self._loc(single_key) and self._substitute_numeric(self._loc(single_key), actual_min, v_min)
                    or re.sub(r"%d\s*[-–—]\s*%d", lambda _: actual_min, range_tpl)
                )
                return text, self.label_from_template(self._loc(single_key) or range_tpl)
            return None

        if code_lower == "dmg-norm":
            formatted = elemental_range("strModMinDamageRange", "strModMinDamage", "Damage")
            if formatted:
                return self._make_dto(
                    code_orig, param, min_val, max_val, formatted[0],
                    canonical_code=code_lower, stats=stats, label=formatted[1], numeric_values=num_vals,
                )
        if code_lower == "dmg-fire":
            formatted = elemental_range("strModFireDamageRange", "strModFireDamage", "Fire Damage")
            if formatted:
                return self._make_dto(
                    code_orig, param, min_val, max_val, formatted[0],
                    canonical_code=code_lower, stats=stats, label=formatted[1], numeric_values=num_vals,
                )
        if code_lower == "dmg-ltng":
            formatted = elemental_range("strModLightningDamageRange", "strModLightningDamage", "Lightning Damage")
            if formatted:
                return self._make_dto(
                    code_orig, param, min_val, max_val, formatted[0],
                    canonical_code=code_lower, stats=stats, label=formatted[1], numeric_values=num_vals,
                )
        if code_lower == "dmg-mag":
            formatted = elemental_range("strModMagicDamageRange", "strModMagicDamage", "Magic Damage")
            if formatted:
                return self._make_dto(
                    code_orig, param, min_val, max_val, formatted[0],
                    canonical_code=code_lower, stats=stats, label=formatted[1], numeric_values=num_vals,
                )
        if code_lower == "dmg-cold":
            formatted = elemental_range("strModColdDamageRange", "strModColdDamage", "Cold Damage")
            if formatted:
                base_text, label = formatted
            elif not prop.get("*Tooltip"):
                base_text, label = f"Adds {actual_min}-{actual_max} Cold Damage", "Cold Damage"
            else:
                return None
            duration = self.cold_duration(code_lower, param, actual_min, actual_max)
            text = base_text
            if duration:
                len_dto = self._resolve_cold_length("cold-len", "", str(duration[0]), str(duration[1]), str(duration[0]), str(duration[1]), ["coldlength"])
                text += f" · {len_dto['resolved_text']}"
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=stats or ["coldmindam", "coldmaxdam", "coldlength"],
                label=label, numeric_values=num_vals, base_text=base_text,
            )

        if code_lower == "dmg-pois":
            return self.resolve_poison_damage(
                code_orig, param, min_val, max_val, actual_min, actual_max, stats,
            )

        if code_lower == "dmg-elem":
            elem_specs = (
                ("strModFireDamageRange", "strModFireDamage", "Fire Damage"),
                ("strModLightningDamageRange", "strModLightningDamage", "Lightning Damage"),
                ("strModColdDamageRange", "strModColdDamage", "Cold Damage"),
            )
            parts: List[str] = []
            labels: List[str] = []
            for r_key, s_key, default_lbl in elem_specs:
                formatted = elemental_range(r_key, s_key, default_lbl)
                if formatted:
                    parts.append(formatted[0])
                    if formatted[1]:
                        labels.append(formatted[1])
            if parts:
                text = " / ".join(parts)
                duration = self.cold_duration(code_lower, param, actual_min, actual_max)
                if duration:
                    len_dto = self._resolve_cold_length(
                        "cold-len", "", str(duration[0]), str(duration[1]), str(duration[0]), str(duration[1]), ["coldlength"],
                    )
                    text += f" · {len_dto['resolved_text']}"
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats,
                    label=" / ".join(labels) or "Elemental Damage",
                    numeric_values=num_vals,
                )

        if code_lower == "dmg-throw":
            tpl = self._loc("strItemStatThrowDamageRange")
            if tpl and actual_min != actual_max:
                text = tpl.replace("%d", actual_min, 1).replace("%d", actual_max, 1)
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats, label=self.label_from_template(tpl), numeric_values=num_vals,
                )
            single_tpl = self._loc("ItemStats1n")
            if single_tpl:
                text = self._substitute_numeric(single_tpl, range_str, v_min)
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats, label=self.label_from_template(single_tpl), numeric_values=num_vals,
                )

        # Engine-native properties lacking itemstatcost descstrpos
        key_only_specs: Dict[str, Tuple[str, Optional[List[str]]]] = {
            "dmg-min": ("ModStr1g", ["mindamage"]),
            "dmg-max": ("ModStr1f", ["maxdamage"]),
            "dmg%": ("strModEnhancedDamage", ["item_mindamage_percent", "item_maxdamage_percent"]),
            "levelreq": ("ItemStats1p", ["item_levelreq"]),
        }
        if code_lower in key_only_specs:
            str_key, default_stats = key_only_specs[code_lower]
            tpl = self._loc(str_key)
            if tpl:
                text = self._substitute_numeric(tpl, range_str, v_min)
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats or list(default_stats or []),
                    label=self.label_from_template(tpl), numeric_values=num_vals,
                )

        if code_lower == "dur" or prop.get("stat1") == "maxdurability":
            signed_range = range_str if range_str.startswith(("+", "-")) else f"+{range_str}"
            # `ModStr2i` ("Increase Maximum Durability %d%%") is the only durability
            # template in the string tables, so reuse it for the flat range too and
            # strip the "%" uniformly across every locale instead of special-casing enUS.
            tpl = self._loc("ModStr2i")
            if tpl:
                flat_tpl = re.sub(r"(?:\b(?:un|de|del|em)\s+)?(?=\+?%[diDI])", "", tpl, flags=re.IGNORECASE)
                flat_tpl = re.sub(r"\+?%[diDI](?:%%|%)", lambda _: signed_range, flat_tpl)
                text = re.sub(r"\s+", " ", flat_tpl).strip()
                label = self.label_from_template(flat_tpl)
            else:
                text = f"{signed_range} Maximum Durability"
                label = "Maximum Durability"
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=stats or ["maxdurability"],
                label=label, numeric_values=num_vals,
            )

        if code_lower == "state" or prop.get("stat1") == "state":
            # states.txt carries no display-string column, so the state name cannot be
            # localized from game data. Fall back to the source state key (numeric ids
            # are mapped to their code) and a fixed English descriptor; keep the raw
            # `state_key` as `parameter_key` so grouping still uses the source code.
            state_key = str(param).strip()
            if state_key.isdigit():
                state_key = self.states_by_id.get(state_key, state_key)
            if state_key.lower() == "fullsetgeneric":
                base_text = "Full Set Visual Aura"
            elif state_key:
                base_text = f"Grants State: {state_key}"
            else:
                base_text = "Grants State"
            text = f"{base_text} (Disabled)" if (actual_min == "0" and (actual_max in ("", "0"))) else base_text
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=stats or ["state"],
                label=base_text, numeric_values=num_vals, parameter_key=state_key,
            )

        if code_lower == "fade" or prop.get("stat1") == "fade":
            if actual_min == "0" and actual_max in ("", "0"):
                text = "Fade Visual Effect (Disabled)"
            elif range_str and range_str != "1":
                text = f"Fade Visual Effect (Level {range_str})"
            else:
                text = "Fade Visual Effect"
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=stats or ["fade"],
                label="Fade Visual Effect", numeric_values=num_vals,
            )

        if code_lower == "sock" or func1 == "14":
            tpl = self._loc("Socketable")
            if tpl:
                text = self._substitute_numeric(tpl, range_str, v_min)
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats or ["item_numsockets"],
                    label=self.label_from_template(tpl),
                    numeric_values=self._parse_numeric_values(actual_min, actual_max),
                )

        if code_lower == "indestruct" or func1 == "20":
            tpl = self._loc("ModStre9s")
            if tpl:
                return self._make_dto(
                    code_orig, param, min_val, max_val, tpl,
                    canonical_code=code_lower, stats=stats or ["item_indesctructible"],
                    label=self.label_from_template(tpl), numeric_values=num_vals,
                )

        if code_lower == "ethereal" or func1 == "23":
            tpl = self._loc("Strethereal")
            if tpl:
                return self._make_dto(
                    code_orig, param, min_val, max_val, tpl,
                    canonical_code=code_lower, stats=stats or ["ethereal"],
                    label=self.label_from_template(tpl), numeric_values=num_vals,
                )

        if code_lower == "bloody" or prop.get("stat1") == "item_extrablood":
            tpl = self._loc("ModStr5p") or "Extra Blood"
            return self._make_dto(
                code_orig, param, min_val, max_val, tpl,
                canonical_code=code_lower, stats=stats or ["item_extrablood"],
                label=self.label_from_template(tpl), numeric_values=num_vals,
            )

        if code_lower == "abs-pois/lvl":
            tpl = self._loc("ModStre9r")
            s2 = self._loc("ModStre9c")
            if tpl:
                p_min = v_min / 8
                p_max = self._parse_int(actual_max, v_min) / 8
                p_range = self._format_decimal(p_min) if p_min == p_max else f"{self._format_decimal(p_min)}-{self._format_decimal(p_max)}"
                text = self._substitute_numeric(tpl, p_range, 1 if p_min >= 0 else -1)
                text = self._append_per_level_unit(text, p_range)
                label = self.label_from_template(tpl)
                if s2:
                    text = f"{text} {s2}"
                    label = f"{label} {s2}"
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats or ["item_absorb_pois_perlevel"],
                    label=label, numeric_values=[p_min] if p_min == p_max else [p_min, p_max],
                )

        if code_lower == "abs-pois/time":
            tpl = self._loc("ModStre9r")
            if tpl:
                base_text = self._substitute_numeric(tpl, range_str, v_min)
                wrapper = self._loc(_TIME_WRAPPER_KEYS.get(str(param).strip(), "ModStre9d"))
                text = wrapper.replace("%s", base_text) if wrapper and "%s" in wrapper else base_text
                return self._make_dto(
                    code_orig, param, min_val, max_val, text,
                    canonical_code=code_lower, stats=stats or ["item_absorb_pois_bytime"],
                    label=self.label_from_template(tpl), numeric_values=num_vals, parameter_key=str(param).strip(),
                )

        return None

    def resolve_poison_damage(
        self,
        code_orig: str,
        param: str,
        min_val: str,
        max_val: str,
        actual_min: str,
        actual_max: str,
        stats: Optional[List[str]] = None,
    ) -> PropertyDTO:
        """Format poison damage consistently by converting 1/256-per-frame bitrates into total damage."""
        effective_stats = list(stats or ["poisonmindam", "poisonmaxdam", "poisonlength"])
        frames = self._parse_int(param, 0)
        if frames <= 0:
            # func3=17 (ItemModsSetParam): length = param, else a random roll in [min, max].
            # With no explicit param, the game rolls the length from the property's min/max;
            # when min == max that roll is deterministic.
            lo = self._parse_int(actual_min, 0)
            hi = self._parse_int(actual_max or actual_min, lo)
            if lo == hi and lo > 0:
                frames = lo
        if frames > 0:
            br_min = self._parse_int(actual_min, 0)
            br_max = self._parse_int(actual_max or actual_min, br_min)
            tot_min = round_poison_damage_total(br_min, frames)
            tot_max = round_poison_damage_total(br_max, frames)
            min_str = str(tot_min)
            max_str = str(tot_max)
            sec_str = format_poison_duration_seconds(frames)
            total_nums = [float(tot_min)] if tot_min == tot_max else [float(tot_min), float(tot_max)]
            if tot_min == tot_max:
                tpl = self._loc("strModPoisonDamage")
                if tpl:
                    signed = min_str if min_str.startswith(("+", "-")) else f"+{min_str}"
                    text = _PERCENT_FMT_RE.sub(lambda _: signed, tpl, count=1)
                    text = _INT_FMT_RE.sub(lambda _: sec_str, text, count=1)
                    if sec_str == "1":
                        text = re.sub(r"\b1 seconds\b", "1 second", text)
                    label = self.label_from_template(self._loc("strskill8") or "Poison Damage")
                    return self._make_dto(
                        code_orig, param, min_val, max_val, text,
                        canonical_code="dmg-pois", stats=effective_stats,
                        label=label, numeric_values=total_nums,
                    )
                sec_unit = "Second" if sec_str == "1" else "Seconds"
                text = f"Adds {min_str} Poison Damage Over {sec_str} {sec_unit}"
            else:
                tpl = self._loc("strModPoisonDamageRange")
                if tpl:
                    text = (
                        tpl.replace("%d", min_str, 1)
                        .replace("%d", max_str, 1)
                        .replace("%d", sec_str, 1)
                    )
                    if sec_str == "1":
                        text = re.sub(r"\b1 seconds\b", "1 second", text)
                    label = self.label_from_template(self._loc("strskill8") or "Poison Damage")
                    return self._make_dto(
                        code_orig, param, min_val, max_val, text,
                        canonical_code="dmg-pois", stats=effective_stats,
                        label=label, numeric_values=total_nums,
                    )
                sec_unit = "Second" if sec_str == "1" else "Seconds"
                text = f"Adds {min_str}-{max_str} Poison Damage Over {sec_str} {sec_unit}"
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code="dmg-pois", stats=effective_stats,
                label="Poison Damage", numeric_values=total_nums,
            )

        range_str = self._range_text(actual_min, actual_max)
        num_vals = self._parse_numeric_values(actual_min, actual_max)
        tpl = self._loc("strskill8")
        if tpl:
            if actual_min == actual_max:
                text = re.sub(r"%d\s*[-–—]\s*%d", lambda _: actual_min, tpl)
            else:
                text = tpl.replace("%d", actual_min, 1).replace("%d", actual_max, 1)
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code="dmg-pois", stats=effective_stats,
                label=self.label_from_template(tpl), numeric_values=num_vals,
            )
        return self._make_dto(
            code_orig, param, min_val, max_val, f"Adds {range_str} Poison Damage",
            canonical_code="dmg-pois", stats=effective_stats,
            label="Poison Damage", numeric_values=num_vals,
        )

    def _resolve_cold_length(
        self,
        code_orig: str,
        param: str,
        min_val: str,
        max_val: str,
        actual_min: str,
        actual_max: str,
        stats: List[str],
    ) -> PropertyDTO:
        try:
            min_f = int(actual_min)
            max_f = int(actual_max or actual_min)
        except (TypeError, ValueError):
            dur_text = self._format_frame_duration(actual_min, actual_max)
            return self._make_dto(
                code_orig, param, min_val, max_val, f"Cold Duration: {dur_text}",
                canonical_code="cold-len", stats=stats or ["coldlength"], label="Cold Duration",
                numeric_values=self._parse_numeric_values(actual_min, actual_max),
            )
        singular_tpl = self._loc("strskillcoldlengthsingular")
        plural_tpl = self._loc("strskill13")
        if plural_tpl or singular_tpl:
            if min_f == max_f and min_f == 25 and singular_tpl:
                text = self._substitute_numeric(singular_tpl, "1", 1)
                label = self.label_from_template(singular_tpl)
            elif plural_tpl:
                min_s = self._format_decimal(min_f / FRAMES_PER_SECOND)
                max_s = self._format_decimal(max_f / FRAMES_PER_SECOND)
                sec_range = min_s if min_f == max_f else f"{min_s}-{max_s}"
                text = self._substitute_numeric(plural_tpl, sec_range, 1)
                label = self.label_from_template(plural_tpl)
            else:
                text = self._substitute_numeric(singular_tpl, self._format_decimal(min_f / FRAMES_PER_SECOND), 1)
                label = self.label_from_template(singular_tpl)
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code="cold-len", stats=stats or ["coldlength"], label=label,
                numeric_values=[float(min_f)] if min_f == max_f else [float(min_f), float(max_f)],
            )
        dur_text = self._format_frame_duration(actual_min, actual_max)
        return self._make_dto(
            code_orig, param, min_val, max_val, f"Cold Duration: {dur_text}",
            canonical_code="cold-len", stats=stats or ["coldlength"], label="Cold Duration",
            numeric_values=[float(min_f)] if min_f == max_f else [float(min_f), float(max_f)],
        )

    def _format_group_options(self, options: List[str], pick_mode: str, picks_count: str = "1") -> str:
        if len(options) <= 1 or pick_mode == "0":
            return " / ".join(options)
        count_str = picks_count.strip() or "1"
        header_tpl = self._loc("chroniclePropertyGroupListHeader")
        if header_tpl and "%s" in header_tpl:
            header = header_tpl.replace("%s", count_str)
            return f"{header} {' / '.join(options)}"
        return f"{count_str} of the following: {' / '.join(options)}"

    def collapse_raw_properties(
        self,
        raw_props: Sequence[Tuple[str, str, str, str]],
        *,
        preserve_slots: bool = False,
    ) -> List[Tuple[str, str, str, str]]:
        """Combine split poison modifier tuples (`pois-min`, `pois-max`, `pois-len`, `dmg-pois`) into unified `dmg-pois`."""
        return collapse_raw_properties(raw_props, preserve_slots=preserve_slots)

    def resolve_property_list(self, raw_props: Sequence[Tuple[str, str, str, str]]) -> List[PropertyDTO]:
        """Collapse split property sets (such as `pois-min` + `pois-max` + `pois-len`) and resolve every entry."""
        resolved: List[PropertyDTO] = []
        for code, param, min_val, max_val in collapse_raw_properties(raw_props):
            clean = code.strip()
            if clean and clean.lower() != "xxx" and clean != "0":
                resolved.append(self.resolve_property(code, param, min_val, max_val))
        return resolved

    def resolve_property(self, code: str, param: str, min_val: str, max_val: str) -> PropertyDTO:
        code_orig = code
        code_lower = code.strip().lower()

        if not code_lower or code_lower == "xxx" or code_lower.startswith("*"):
            return self._make_dto(code, param, min_val, max_val, "", canonical_code=code_lower)

        # 1. Property Groups (with per-repo data support)
        if code_lower in self.property_groups:
            group = self.property_groups[code_lower]
            pick_mode = group.get("PickMode", "1")
            picks_count = min_val if min_val and min_val == max_val and min_val != "0" else "1"
            options: List[PropertyDTO] = []
            for i in range(1, 9):
                p_code = group.get(f"Prop{i}", "").strip()
                if not p_code or p_code == "xxx":
                    continue
                par_min = group.get(f"ParMin{i}", "").strip()
                par_max = group.get(f"ParMax{i}", "").strip()
                mod_min = group.get(f"ModMin{i}", "")
                mod_max = group.get(f"ModMax{i}", "")
                if par_min and par_max and par_min != par_max:
                    try:
                        p_lo, p_hi = sorted((int(par_min), int(par_max)))
                        if p_hi - p_lo > 100:
                            raise ValueError("property group parameter range too wide")
                        for p_val in range(p_lo, p_hi + 1):
                            options.append(self.resolve_property(p_code, str(p_val), mod_min, mod_max))
                        continue
                    except ValueError:
                        pass
                options.append(self.resolve_property(p_code, par_min, mod_min, mod_max))
            if len(options) == 1:
                child = options[0]
                return self._make_dto(
                    code_orig, param, min_val, max_val, child["resolved_text"],
                    canonical_code=child.get("canonical_code", code_lower),
                    stats=child.get("stats", []),
                    label=child.get("label", ""),
                    numeric_values=child.get("numeric_values", []),
                    parameter_key=child.get("parameter_key", ""),
                )
            text = self._format_group_options([opt["resolved_text"] for opt in options], pick_mode, picks_count=picks_count)
            group_stats = [s for opt in options for s in opt.get("stats", [])]
            group_nums = [n for opt in options for n in opt.get("numeric_values", [])]
            group_label = " / ".join(dict.fromkeys(opt.get("label", "") for opt in options if opt.get("label")))
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=group_stats, label=group_label, numeric_values=group_nums,
            )

        prop = self.properties.get(code_lower)
        if not prop:
            if code_lower in _MISSING_PROPERTY_GROUP_FALLBACKS:
                if self.property_groups:
                    return self._make_dto(code_orig, param, min_val, max_val, "", canonical_code=code_lower)
                fb_text = _MISSING_PROPERTY_GROUP_FALLBACKS[code_lower]
                return self._make_dto(
                    code_orig, param, min_val, max_val, fb_text,
                    canonical_code=code_lower, stats=[code_lower],
                    label=fb_text, numeric_values=self._parse_numeric_values(min_val, max_val),
                )
            return self._make_dto(
                code_orig, param, min_val, max_val, f"Unknown property ({code_orig})",
                canonical_code=code_lower, stats=[code_lower],
                label=f"Unknown property ({code_orig})",
                numeric_values=self._parse_numeric_values(min_val, max_val),
                is_unknown=True,
            )

        func1 = prop.get("func1", "0").strip()
        actual_min, actual_max = min_val, max_val
        if func1 == "17" and param.strip() not in ("", "0"):
            actual_min, actual_max = param, param
        elif func1 == "14" and not actual_min and param:
            actual_min, actual_max = param, param
        stats = self._stat_meta(prop)
        if (
            func1 in _SKILL_PARAM_FUNCS and self.skills and param.strip() and not param.strip().isdigit()
            and self._resolve_skill_row(param) is None
        ):
            # A skill name that skills.txt does not have is saved as skill 0: no line (Darkforge Spawn; #210).
            return self._make_dto(code_orig, param, min_val, max_val, "", canonical_code=code_lower, stats=stats)
        if func1 in _MIN_MAX_ROLL_FUNCS:
            try:
                low, high = int(actual_min.strip() or "0"), int(actual_max.strip() or "0")
            except ValueError:
                low = high = None
            if low is not None:
                if low == high == 0:
                    # The roll is 0, so the item gets nothing (ITEMMODS_AddPropertyToItemStatList
                    # skips a 0 value): Guardian Angel's dmg-ac with only par, Messerschmidt's
                    # Reaver's noheal 0-0 (#210).
                    return self._make_dto(code_orig, param, min_val, max_val, "", canonical_code=code_lower, stats=stats)
                if low > high or not actual_min.strip() or not actual_max.strip():
                    # Yang's mana-kill min 20, no max rolls 0-20; Spellsteel's 100 to 10 rolls 10-100.
                    low, high = sorted((low, high))
                    actual_min, actual_max = min_val, max_val = str(low), str(high)
        if func1 in _SAVED_VALUE_FUNCS and len(stats) == 1:
            try:
                low, high = int(actual_min), int(actual_max)
            except ValueError:
                low = high = None
            if low is not None:
                saved_low, saved_high = sorted((self.saved_value(stats[0], low), self.saved_value(stats[0], high)))
                if (saved_low, saved_high) != tuple(sorted((low, high))):
                    actual_min, actual_max = str(saved_low), str(saved_high)
                    if func1 != "17":
                        min_val, max_val = actual_min, actual_max
                    else:
                        param = actual_min
        range_str = self._range_text(actual_min, actual_max)

        # 2. Engine-native properties & specialized localization keys
        native_dto = self._resolve_engine_native(
            code_orig, code_lower, prop, param, min_val, max_val, actual_min, actual_max, range_str
        )
        if native_dto is not None:
            return native_dto

        # 3. Grouped itemstatcost display (dgrp) when all stats belong to the same display group
        stat_rows = [self.stats[st.lower()] for st in stats if st.lower() in self.stats]
        if len(stat_rows) > 1:
            dgrp_ids = {row.get("dgrp", "").strip() for row in stat_rows}
            if len(dgrp_ids) == 1 and "" not in dgrp_ids:
                first_row = stat_rows[0]
                if first_row.get("dgrpstrpos", "").strip():
                    dgrp_res = self._format_stat_entry(first_row, actual_min, actual_max, param, use_dgrp=True)
                    if dgrp_res:
                        text, label, num_vals, param_key = dgrp_res
                        return self._make_dto(
                            code_orig, param, min_val, max_val, text,
                            canonical_code=code_lower, stats=stats, label=label,
                            numeric_values=num_vals, parameter_key=param_key,
                        )

        # 4. Primary itemstatcost.txt descfunc / descstrpos path across stat1..stat7
        resolved_parts: List[Tuple[str, str, List[float], str]] = []
        seen_texts: set[str] = set()
        for stat_row in stat_rows:
            entry = self._format_stat_entry(stat_row, actual_min, actual_max, param, use_dgrp=False)
            if entry and entry[0] not in seen_texts:
                seen_texts.add(entry[0])
                resolved_parts.append(entry)
        if resolved_parts:
            if len(resolved_parts) == 1:
                text, label, num_vals, param_key = resolved_parts[0]
            else:
                text = " / ".join(part[0] for part in resolved_parts)
                label = " / ".join(dict.fromkeys(part[1] for part in resolved_parts if part[1]))
                num_vals = resolved_parts[0][2]
                param_key = next((part[3] for part in resolved_parts if part[3]), "")
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=stats, label=label,
                numeric_values=num_vals, parameter_key=param_key,
            )

        # 5. Last-resort *Tooltip fallback ONLY when itemstatcost/localization yielded nothing
        tooltip_dto = self._resolve_tooltip_fallback(
            code_orig, code_lower, prop, param, min_val, max_val, actual_min, actual_max, range_str
        )
        if tooltip_dto is not None:
            return tooltip_dto

        # 6. Skill code fallback when skills.txt is missing or itemstatcost wasn't localized
        skill_codes = {
            "oskill", "skill", "att-skill", "hit-skill", "gethit-skill",
            "kill-skill", "death-skill", "levelup-skill", "aura",
        }
        if code_lower in skill_codes:
            skill_name = self.resolve_skill_name(param)
            chance = self._ctc_chance_text(min_val)
            level = self._ctc_level_text(param, min_val, max_val)
            templates = {
                "oskill": f"+{range_str} to {skill_name}",
                "skill": f"+{range_str} to {skill_name}",
                "aura": f"Level {range_str} {skill_name} Aura When Equipped",
                "hit-skill": f"{chance}% Chance to cast Level {level} {skill_name} on striking",
                "att-skill": f"{chance}% Chance to cast Level {level} {skill_name} on attack",
                "gethit-skill": f"{chance}% Chance to cast Level {level} {skill_name} when struck",
                "kill-skill": f"{chance}% Chance to cast Level {level} {skill_name} when you Kill an Enemy",
                "death-skill": f"{chance}% Chance to cast Level {level} {skill_name} when you Die",
                "levelup-skill": f"{chance}% Chance to cast Level {level} {skill_name} when you Level-Up",
            }
            text = templates[code_lower]
            num_vals = (
                self._parse_numeric_values(chance, level)
                if code_lower not in {"oskill", "skill", "aura"}
                else self._parse_numeric_values(min_val, max_val)
            )
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=stats or [code_lower],
                label=self.label_from_template(text, protected_names=[skill_name]),
                numeric_values=num_vals,
                parameter_key=self.canonical_skill_key(param),
            )

        # 7. Final code-name string lookup
        localized_code = self._loc(code_orig) or self._loc(code_orig.capitalize())
        if localized_code:
            text = f"{localized_code}: {range_str}" if range_str else localized_code
            return self._make_dto(
                code_orig, param, min_val, max_val, text,
                canonical_code=code_lower, stats=stats or [code_lower],
                label=localized_code, numeric_values=self._parse_numeric_values(actual_min, actual_max),
            )

        return self._make_dto(
            code_orig, param, min_val, max_val, f"Unknown property ({code_orig})",
            canonical_code=code_lower, stats=stats or [code_lower],
            label=f"Unknown property ({code_orig})",
            numeric_values=self._parse_numeric_values(actual_min, actual_max),
            is_unknown=True,
        )

    def cold_duration(
        self, code: str, param: str, min_val: str, max_val: str,
    ) -> Optional[Tuple[int, int, bool]]:
        """Return the duration bounds and set/add flag for a cold modifier."""
        if code not in {"dmg-cold", "dmg-elem", "cold-len"}:
            return None
        definition = self.properties.get(code, {})
        default_slot = 3 if code == "dmg-cold" else (7 if code == "dmg-elem" else 1)
        slot = next(
            (index for index in range(1, 8) if definition.get(f"stat{index}") == "coldlength"),
            default_slot,
        )
        function = definition.get(f"func{slot}") or ("17" if code in {"dmg-cold", "dmg-elem"} else "1")
        try:
            if function == "17" and int(param or "0"):
                low = high = int(param)
            else:
                low, high = sorted((int(min_val or "0"), int(max_val or min_val or "0")))
        except ValueError:
            return None
        if low == high == 0:
            return None
        # A length beyond the 8-bit coldlength field is kept as 255 frames (#209).
        low, high = sorted((self.saved_value("coldlength", low), self.saved_value("coldlength", high)))
        return low, high, definition.get(f"set{slot}") == "1"

    def _format_frame_duration(self, min_val: str, max_val: str) -> str:
        def parse_frames(raw: str) -> Optional[int]:
            try:
                return int(raw)
            except (TypeError, ValueError):
                return None

        min_frames = parse_frames(min_val)
        max_frames = parse_frames(max_val)
        if min_frames is None and max_frames is None:
            return f"{min_val}-{max_val} frames" if min_val != max_val else f"{min_val} frames"
        if max_frames is None:
            max_frames = min_frames
        if min_frames is None:
            min_frames = max_frames

        def seconds_text(frames: int) -> str:
            seconds = frames / FRAMES_PER_SECOND
            return str(int(seconds)) if seconds.is_integer() else f"{seconds:.2f}".rstrip("0").rstrip(".")

        if min_frames == max_frames:
            unit = "second" if min_frames == 25 else "seconds"
            return f"{seconds_text(min_frames)} {unit} ({min_frames} frames)"
        return f"{seconds_text(min_frames)}-{seconds_text(max_frames)} seconds ({min_frames}-{max_frames} frames)"

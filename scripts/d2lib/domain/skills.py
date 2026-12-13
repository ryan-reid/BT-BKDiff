"""Pure, locale-neutral Business domain rules and comparisons for Skills & Class Trees.

Strict Business boundary: consumes immutable Backend DTOs (``SkillsTablesRecord``),
joins ``skills`` / ``skilldesc`` / ``missiles`` / ``states`` / ``monstats`` graph
snapshots, extracts formulas, synergies, proc triggers, delivery mechanics,
classic scaling previews, and pre-resistance damage previews, and diffs current
vs baseline snapshots. Zero ``D2Repository`` calls, zero locale parameters,
zero pre-baked ``search_text``, and zero HTML/UI strings.
"""

from __future__ import annotations

import ast
from collections import deque
from dataclasses import dataclass
from hashlib import sha1
import json
import operator
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from d2lib.data.skills import SKILL_TABLE_KEYS, SkillClassRecord, SkillsTablesRecord
from d2lib.game_math import parse_param_pair
from d2lib.services.skill_damage import ELEMENTS as DAMAGE_ELEMENTS, skill_damage_preview
from d2lib.services.skill_mechanics import extract_skill_mechanics
from d2lib.services.skill_procs import classify_skill_procs
from d2lib.utils import slugify

SCHEMA_VERSION = 1

_SKILL_CALL_TOKEN_RE = re.compile(r"\bskill\('([^']+)'\.([a-z0-9]+)\)", re.I)
_SKILL_OR_SKLVL_CALL_RE = re.compile(
    r"\b(?:skill|sklvl)\('[^']+'\.[^)]*\)|\b(?:skill|sklvl)\('[^']+'\.\w+", re.I
)
_SKILL_REF_RE = re.compile(r"\b(?:skill|sklvl)\('([^']+)'\.", re.I)
_STAT_REF_RE = re.compile(r"\bstat\('([^']+)'\.", re.I)
_MISSILE_REF_RE = re.compile(r"\bmiss\('([^']+)'\.", re.I)
_FIELD_PUNCT_RE = re.compile(r"[^a-z0-9]")

_BASE_FACT_SPECS: Tuple[Tuple[str, str], ...] = (
    ("reqlevel", "reqlevel"),
    ("maxlvl", "maxlvl"),
    ("mana", "mana"),
    ("lvlmana", "lvlmana"),
    ("EType", "etype"),
)

_SAFE_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_SAFE_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_FORMULA_LABEL_DEFAULTS: Dict[str, str] = {
    "EDmgSymPerCalc": "Elemental damage formula",
    "DmgSymPerCalc": "Physical damage formula",
    "ELenSymPerCalc": "Duration formula",
}


@dataclass(frozen=True)
class SkillsReport:
    """Complete locale-neutral Business report for Skills & Class Trees."""

    classes: Tuple[Dict[str, Any], ...]
    class_records: Tuple[SkillClassRecord, ...]
    string_keys: Tuple[str, ...]
    tooltip_keys: Tuple[str, ...]
    element_codes: Tuple[str, ...]
    synergy_effect_specs: Tuple[Tuple[str, str, str, Tuple[str, ...], bool], ...]
    string_fallbacks: Tuple[Tuple[str, str], ...] = ()

    @property
    def summary(self) -> Dict[str, int]:
        return {
            "class_count": len(self.classes),
            "skill_count": sum(len(cls.get("skills", ())) for cls in self.classes),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "summary": self.summary,
            "classes": list(self.classes),
        }


def _val(row: Optional[Mapping[str, Any]], field: str) -> str:
    if not row:
        return ""
    return str(row.get(field, "") or "").strip()


def _parse_int_safe(raw: Any, default: int = 0) -> int:
    try:
        text = str(raw or "").strip()
        return int(text) if text else default
    except (ValueError, TypeError):
        return default


def _syn_key_for_spec(effect_key: str, kind: str, vals: Tuple[str, ...], all_numeric: bool) -> str:
    payload = json.dumps(
        [effect_key, kind, list(vals), bool(all_numeric)],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return f"syn:{sha1(payload).hexdigest()[:12]}"


def _tables_dict(record: SkillsTablesRecord) -> Dict[str, Dict[str, Dict[str, str]]]:
    return {
        tbl: {pk: dict(cols) for pk, cols in entries}
        for tbl, entries in record.tables
    }


def _aliases_dict(record: SkillsTablesRecord) -> Dict[str, Dict[str, str]]:
    return {tbl: dict(pairs) for tbl, pairs in record.aliases}


def _lookup(
    tables: Mapping[str, Mapping[str, Dict[str, str]]],
    aliases: Mapping[str, Mapping[str, str]],
    table: str,
    key: str,
) -> Tuple[str, Optional[Dict[str, str]]]:
    clean = str(key or "").strip().lower()
    tbl = tables.get(table, {})
    if clean not in tbl:
        clean = aliases.get(table, {}).get(clean, clean)
    return clean, tbl.get(clean)


def _display_name_key(
    skill_row: Optional[Mapping[str, str]],
    tables: Mapping[str, Mapping[str, Dict[str, str]]],
    aliases: Mapping[str, Mapping[str, str]],
    fallback: str = "",
) -> Tuple[str, str]:
    skill_id = _val(skill_row, "skill") or fallback
    desc_key = _val(skill_row, "skilldesc")
    if desc_key:
        _, desc_row = _lookup(tables, aliases, "skilldesc", desc_key)
        name_key = _val(desc_row, "str name")
        if name_key:
            return name_key, skill_id or name_key
    return skill_id, skill_id


def _tooltip_key_for(
    skill_row: Optional[Mapping[str, str]],
    tables: Mapping[str, Mapping[str, Dict[str, str]]],
    aliases: Mapping[str, Mapping[str, str]],
) -> str:
    desc_key = _val(skill_row, "skilldesc")
    if not desc_key:
        return ""
    _, desc_row = _lookup(tables, aliases, "skilldesc", desc_key)
    return _val(desc_row, "str long") or _val(desc_row, "str short")


def _extract_param_numbers(expr: str) -> List[str]:
    cleaned = _SKILL_OR_SKLVL_CALL_RE.sub(" ", str(expr or ""))
    nums: List[str] = []

    def add(num_str: str) -> None:
        if num_str and num_str not in nums:
            nums.append(num_str)

    for match in re.finditer(
        r"\bpar(\d+)\b|\bpa(\d+)\b|\b(?:ln|dm)(\d+)\b|\b(macr|madm|math|accr)\b",
        cleaned,
        re.I,
    ):
        if match.group(1):
            add(match.group(1))
        elif match.group(2):
            add(match.group(2))
        elif match.group(3):
            p1, p2 = parse_param_pair(match.group(3))
            if p1 > 0:
                add(str(p1))
            if p2 > 0:
                add(str(p2))
        elif match.group(4):
            tok = match.group(4).lower()
            pair_map = {"macr": ("1", "2"), "madm": ("3", "4"), "math": ("5", "6"), "accr": ("1", "2")}
            for idx in pair_map[tok]:
                add(idx)
    return nums


def _safe_eval_arith(expr: str) -> Optional[float]:
    try:
        node = ast.parse(expr.strip(), mode="eval")
    except (SyntaxError, RecursionError):
        return None

    def _eval(n: ast.AST) -> float:
        if isinstance(n, ast.Expression):
            return _eval(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _SAFE_BINOPS:
            left = _eval(n.left)
            right = _eval(n.right)
            if isinstance(n.op, ast.Div) and abs(right) < 1e-12:
                raise ZeroDivisionError
            return float(_SAFE_BINOPS[type(n.op)](left, right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _SAFE_UNARYOPS:
            return float(_SAFE_UNARYOPS[type(n.op)](_eval(n.operand)))
        raise ValueError("Unsupported AST node")

    try:
        return _eval(node)
    except (ValueError, ZeroDivisionError, RecursionError):
        return None


def _eval_synergy_calc(
    raw: str,
    skill: Mapping[str, str],
    tables: Mapping[str, Mapping[str, Dict[str, str]]],
    aliases: Mapping[str, Mapping[str, str]],
) -> Optional[float]:
    expr = str(raw or "").strip()
    if not expr:
        return None

    missing_token = False

    def _sub_skill_call(match: re.Match[str]) -> str:
        nonlocal missing_token
        target_name = match.group(1)
        token = match.group(2).lower()
        _, target_row = _lookup(tables, aliases, "skills", target_name)
        if target_row is None and target_name.lower() == _val(skill, "skill").lower():
            target_row = dict(skill)
        if target_row is None:
            missing_token = True
            return match.group(0)
        p_m = re.fullmatch(r"par(\d+)|pa(\d+)", token)
        if p_m:
            idx = p_m.group(1) or p_m.group(2)
            val = _val(target_row, f"Param{idx}")
            if not val:
                missing_token = True
                return match.group(0)
            return val
        if token == "edmn":
            val = _val(target_row, "EMin")
            if not val:
                missing_token = True
                return match.group(0)
            return val
        if token == "edmx":
            val = _val(target_row, "EMax")
            if not val:
                missing_token = True
                return match.group(0)
            return val
        ln_m = re.fullmatch(r"ln(\d+)", token)
        if ln_m:
            p1, _p2 = parse_param_pair(ln_m.group(1))
            val = _val(target_row, f"Param{p1}")
            if not val:
                missing_token = True
                return match.group(0)
            return val
        missing_token = True
        return match.group(0)

    expr = _SKILL_CALL_TOKEN_RE.sub(_sub_skill_call, expr)
    if missing_token:
        return None

    def _sub_local_param(match: re.Match[str]) -> str:
        nonlocal missing_token
        idx = match.group(1) or match.group(2)
        val = _val(skill, f"Param{idx}")
        if not val:
            missing_token = True
            return match.group(0)
        return val

    expr = re.sub(r"\bpar(\d+)\b|\bpa(\d+)\b", _sub_local_param, expr, flags=re.I)
    if missing_token:
        return None
    return _safe_eval_arith(expr)


def _format_synergy_number(num: float) -> str:
    if abs(num - round(num)) < 1e-6:
        return str(int(round(num)))
    return f"{num:.2f}".rstrip("0").rstrip(".")


def _row_diff(old: Optional[Mapping[str, str]], new: Optional[Mapping[str, str]]) -> List[Dict[str, str]]:
    result: List[Dict[str, str]] = []
    for field in dict.fromkeys(list(old or {}) + list(new or {})):
        if field.startswith("*") or field == "None":
            continue
        before, after = _val(old, field), _val(new, field)
        if not before and not after:
            continue
        status = "unchanged" if before == after or {before, after} <= {"", "0"} else "changed"
        result.append({"label": field, "old": before, "new": after, "status": status})
    return result


def _parameter_notes(row: Optional[Mapping[str, str]]) -> Dict[str, str]:
    notes: Dict[str, str] = {}
    if not row:
        return notes
    fields = sorted(
        (
            _FIELD_PUNCT_RE.sub("", key.lower())
            for key in row
            if not key.startswith("*") and key != "None"
        ),
        key=len,
        reverse=True,
    )
    for key, text in row.items():
        if not key.startswith("*"):
            continue
        normalized = _FIELD_PUNCT_RE.sub("", key.lower())
        for field in fields:
            if normalized.startswith(field + "desc"):
                notes.setdefault(field, str(text or ""))
                break
    return notes


def _snapshot_skill(
    root: str,
    tables: Mapping[str, Mapping[str, Dict[str, str]]],
    aliases: Mapping[str, Mapping[str, str]],
) -> Dict[str, Any]:
    """Traverse linked records starting at ``skills:<root>`` purely from DTO tables."""
    records: Dict[str, Dict[str, Any]] = {}
    valid_tables = {t for t, _ in SKILL_TABLE_KEYS}
    queue = deque([("skills", root)])
    while queue:
        table, requested = queue.popleft()
        if table not in valid_tables:
            continue
        key, row = _lookup(tables, aliases, table, requested)
        record_id = f"{table}:{key}"
        if row is None or record_id in records:
            continue
        records[record_id] = {"table": table, "key": key, "row": row}

        def add(target: str, name: str) -> None:
            if str(name).strip():
                queue.append((target, name))

        for col, raw in row.items():
            text = str(raw or "").strip()
            if not text or col.startswith("*"):
                continue
            lower = col.lower()
            if table == "skills":
                if lower == "skilldesc":
                    add("skilldesc", text)
                elif re.fullmatch(r"(?:srv|clt)missile[a-d]?", lower):
                    add("missiles", text)
                elif lower in {"aurastate", "auratargetstate", "passivestate", "state1", "state2", "state3"}:
                    add("states", text)
                elif re.fullmatch(r"(?:aura|passive)stat\d+", lower):
                    add("itemstatcost", text)
                elif lower == "summon":
                    add("monstats", text)
                elif lower in {"pettype", "requirespettype"}:
                    add("pettype", text)
                elif re.fullmatch(r"sumskill\d+", lower):
                    add("skills", text)
                elif re.fullmatch(r"(?:[ie]type[ab]\d+|passiveitype)", lower):
                    add("itemtypes", text)
            elif table == "skilldesc":
                if lower.startswith("descmissile"):
                    add("missiles", text)
            elif table == "missiles":
                if re.fullmatch(r"(?:(?:clt)?(?:hit)?submissile\d+|explosionmissile)", lower):
                    add("missiles", text)
            elif table == "states":
                if lower == "stat":
                    add("itemstatcost", text)
                if lower == "missile":
                    add("missiles", text)
            elif table == "monstats":
                if lower == "monstatsex":
                    add("monstats2", text)
                if lower == "monprop":
                    add("monprop", text)
                if re.fullmatch(r"skill\d+", lower):
                    add("skills", text)
                if re.fullmatch(r"miss(?:a[12]|s[1-4]|c|sq)", lower):
                    add("missiles", text)
            elif table == "monprop":
                if re.fullmatch(r"prop\d+(?:\([nh]\))?", lower):
                    add("properties", text)
            elif table == "properties":
                if re.fullmatch(r"stat\d+", lower):
                    add("itemstatcost", text)
            elif table == "itemtypes":
                if lower in {"equiv1", "equiv2"}:
                    add("itemtypes", text)
            elif table == "itemstatcost":
                if lower in {"op base", "op stat1", "op stat2", "op stat3", "maxstat"}:
                    add("itemstatcost", text)
            for ref in _STAT_REF_RE.findall(text):
                add("itemstatcost", ref)
            for ref in _MISSILE_REF_RE.findall(text):
                add("missiles", ref)
    return records


def _extract_facts(
    records: Mapping[str, Dict[str, Any]],
    root: str,
    tables: Mapping[str, Mapping[str, Dict[str, str]]],
    aliases: Mapping[str, Mapping[str, str]],
) -> Dict[Tuple[str, str], Dict[str, str]]:
    facts: Dict[Tuple[str, str], Dict[str, str]] = {}
    root_row = records.get(f"skills:{root}", {}).get("row", {})
    for field, fact_key in _BASE_FACT_SPECS:
        raw = _val(root_row, field)
        if not raw:
            continue
        facts[("skill", field)] = {
            "fact_key": fact_key,
            "record_key": "",
            "raw_val": raw,
            "val_key": raw.casefold() if field == "EType" else "",
            "is_element": "1" if field == "EType" else "",
            "evidence": f"skills:{root} · {field}",
        }

    srvmissile = _val(root_row, "srvmissile")
    if srvmissile:
        m_key, m_row = _lookup(tables, aliases, "missiles", srvmissile)
        if m_row:
            rng = _val(m_row, "Range")
            if rng:
                facts[("missiles", m_key)] = {
                    "fact_key": "missile_range",
                    "record_key": "",
                    "raw_val": rng,
                    "val_key": "",
                    "is_element": "",
                    "evidence": f"missiles:{m_key} · Range",
                }

    desc_key = _val(root_row, "skilldesc").lower()
    desc_row = records.get(f"skilldesc:{desc_key}", {}).get("row", {}) if desc_key else {}
    skill_page = _val(desc_row, "SkillPage")
    if skill_page:
        facts[("skilldesc", "SkillPage")] = {
            "fact_key": "skill_tree_page",
            "record_key": "",
            "raw_val": skill_page,
            "val_key": "",
            "is_element": "",
            "evidence": f"skilldesc:{desc_key} · SkillPage",
        }

    for rid, record in records.items():
        row = record["row"]
        if record["table"] != "missiles" or _val(row, "pSrvHitFunc") != "7" or _val(row, "pSrvDmgFunc") != "15":
            continue
        target = {
            "0": "All enemy monster types",
            "1": "Undead",
            "2": "Demons",
            "3": "Demons and undead",
        }.get(_val(row, "sHitPar2"))
        if target is not None:
            facts[(rid, "targets")] = {
                "fact_key": "full_damage_targets",
                "record_key": record["key"],
                "raw_val": target,
                "val_key": "",
                "is_element": "",
                "evidence": f"{rid} · pSrvHitFunc=7, pSrvDmgFunc=15, sHitPar2={_val(row, 'sHitPar2')}",
            }
        healing = {"0": "Disabled", "1": "Enabled"}.get(_val(row, "sHitPar1"))
        if healing is not None:
            facts[(rid, "healing")] = {
                "fact_key": "ally_healing",
                "record_key": record["key"],
                "raw_val": healing,
                "val_key": "",
                "is_element": "",
                "evidence": f"{rid} · pSrvHitFunc=7, sHitPar1={_val(row, 'sHitPar1')}",
            }
    return facts


def compare_skills(
    current: SkillsTablesRecord,
    baseline: Optional[SkillsTablesRecord] = None,
    *,
    classic_by_skill: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    calc_analyzer: Any = None,
) -> SkillsReport:
    """Compare current vs baseline skill tables cleanly with zero locale dependency."""
    base_tables_rec = baseline if baseline is not None else SkillsTablesRecord()
    cur_tables = _tables_dict(current)
    cur_aliases = _aliases_dict(current)
    cur_weapons = [dict(row) for row in current.weapons]
    base_tables = _tables_dict(base_tables_rec)
    base_aliases = _aliases_dict(base_tables_rec)

    string_keys: Set[str] = set()
    tooltip_keys: Set[str] = set()
    element_codes: Set[str] = set()
    synergy_specs_map: Dict[str, Tuple[str, str, Tuple[str, ...], bool]] = {}
    fallbacks_map: Dict[str, str] = {}

    def _reg_str(key: str, fallback: str = "") -> None:
        clean = str(key or "").strip()
        if clean:
            string_keys.add(clean)
            fb = str(fallback or "").strip()
            if fb and fb != clean:
                fallbacks_map.setdefault(clean, fb)

    def _reg_tt(key: str) -> str:
        clean = str(key or "").strip()
        if not clean:
            return ""
        tooltip_keys.add(clean)
        return f"tt:{clean}"

    def _reg_syn(effect_key: str, kind: str, vals: Tuple[str, ...], all_numeric: bool) -> str:
        skey = _syn_key_for_spec(effect_key, kind, vals, all_numeric)
        synergy_specs_map.setdefault(skey, (effect_key, kind, vals, all_numeric))
        return skey

    def _synergy_entries(
        records: Mapping[str, Dict[str, Any]],
        root: str,
        tables: Mapping[str, Mapping[str, Dict[str, str]]],
        aliases: Mapping[str, Mapping[str, str]],
        *,
        classic_mode: bool = False,
    ) -> Dict[Tuple[str, str], Tuple[str, str, str]]:
        skill_row = records.get(f"skills:{root}", {}).get("row", {})
        desc_key = _val(skill_row, "skilldesc").lower()
        desc = records.get(f"skilldesc:{desc_key}", {}).get("row", {})
        entries: Dict[Tuple[str, str], Tuple[str, str, str]] = {}
        allowed_kinds = {"76", "77", "79"} if classic_mode else {"18", "76", "77", "79"}
        for block in ("dsc2", "dsc3"):
            in_synergies = False
            for index in range(1, 8):
                effect_key = _val(desc, f"{block}texta{index}")
                if effect_key.lower() == "sksyn":
                    in_synergies = True
                    continue
                kind = _val(desc, f"{block}line{index}")
                if kind == "18":
                    if classic_mode or not in_synergies:
                        continue
                elif kind not in allowed_kinds:
                    continue
                skill_key = effect_key if kind == "18" else _val(desc, f"{block}textb{index}")
                if not skill_key:
                    continue
                inputs = [_val(desc, f"{block}calc{part}{index}") for part in ("a", "b")]
                non_empty_inputs = [raw for raw in inputs if raw]
                eval_nums: List[float] = []
                resolved_strs: List[str] = []
                all_numeric = True
                for raw in non_empty_inputs:
                    num = _eval_synergy_calc(raw, skill_row, tables, aliases)
                    if num is None and classic_mode and calc_analyzer is not None:
                        resolver_fn = getattr(calc_analyzer, "resolve_calc", None)
                        if callable(resolver_fn):
                            try:
                                num = float(resolver_fn(raw, skill_row, 1, 1, desc))
                            except Exception:
                                num = None
                    if num is not None:
                        eval_nums.append(num)
                        resolved_strs.append(_format_synergy_number(num))
                    else:
                        all_numeric = False
                        resolved_strs.append(raw)

                if kind == "79" and all_numeric and len(eval_nums) == 2 and abs(eval_nums[1]) > 1e-12:
                    ratio_str = _format_synergy_number(eval_nums[0] / eval_nums[1])
                    resolved_strs = [ratio_str]

                _, ref_skill_row = _lookup(tables, aliases, "skills", skill_key)
                ref_name_key, ref_fb = _display_name_key(ref_skill_row, tables, aliases, fallback=skill_key)
                _reg_str(ref_name_key, ref_fb)
                syn_key = _reg_syn(effect_key, kind, tuple(resolved_strs), all_numeric)
                map_key = (skill_key.lower(), effect_key.lower() if kind != "18" else "")
                entries[map_key] = (ref_name_key, ref_fb, syn_key)
        return entries

    # Collect class registry preserving cur + baseline order
    class_by_code: Dict[str, SkillClassRecord] = {c.code: c for c in current.classes}
    for cls in base_tables_rec.classes:
        class_by_code.setdefault(cls.code, cls)

    source_files = sorted({p for _, p in (*current.sources, *base_tables_rec.sources) if p})

    cur_skills = cur_tables.get("skills", {})
    base_skills = base_tables.get("skills", {})
    all_skill_keys = dict.fromkeys([*cur_skills.keys(), *base_skills.keys()])

    skills_by_class: Dict[str, List[Dict[str, Any]]] = {cc: [] for cc in class_by_code}

    for key in all_skill_keys:
        c_row = cur_skills.get(key)
        b_row = base_skills.get(key)
        ref_row = c_row if c_row is not None else b_row
        cc = _val(ref_row, "charclass").casefold()
        if not cc:
            continue
        if cc not in class_by_code:
            class_by_code[cc] = SkillClassRecord(code=cc, slug=slugify(cc), name_key=cc, fallback_name=cc.upper())
            skills_by_class[cc] = []

        old_records = _snapshot_skill(key, base_tables, base_aliases)
        new_records = _snapshot_skill(key, cur_tables, cur_aliases)
        root_old = old_records.get(f"skills:{key}")
        root_new = new_records.get(f"skills:{key}")
        skill_id = _val((root_new or root_old or {}).get("row"), "skill") or key
        if root_new is not None:
            name_key, name_fb = _display_name_key(root_new["row"], cur_tables, cur_aliases, fallback=skill_id)
        elif root_old is not None:
            name_key, name_fb = _display_name_key(root_old["row"], base_tables, base_aliases, fallback=skill_id)
        else:
            name_key, name_fb = skill_id, skill_id
        _reg_str(name_key, name_fb)

        # Facts comparison (canonical values + element keys)
        old_facts = _extract_facts(old_records, key, base_tables, base_aliases)
        new_facts = _extract_facts(new_records, key, cur_tables, cur_aliases)
        facts: List[Dict[str, Any]] = []
        for fid in dict.fromkeys([*new_facts.keys(), *old_facts.keys()]):
            fa = old_facts.get(fid, {})
            fb = new_facts.get(fid, {})
            ref_f = fb or fa
            o_raw = fa.get("raw_val", "")
            n_raw = fb.get("raw_val", "")
            is_el = bool(ref_f.get("is_element"))
            o_key = f"elem:{fa['val_key']}" if (is_el and fa.get("val_key")) else ""
            n_key = f"elem:{fb['val_key']}" if (is_el and fb.get("val_key")) else ""
            if is_el:
                if fa.get("val_key"):
                    element_codes.add(fa["val_key"])
                if fb.get("val_key"):
                    element_codes.add(fb["val_key"])
            facts.append({
                "key": ref_f["fact_key"],
                "record_key": ref_f.get("record_key", ""),
                "old": o_raw,
                "new": n_raw,
                "old_key": o_key.replace(":", ".", 1) if o_key else "",
                "new_key": n_key.replace(":", ".", 1) if n_key else "",
                "status": "unchanged" if o_raw == n_raw else "changed",
                "evidence": " | ".join(dict.fromkeys(x["evidence"] for x in (fa, fb) if x)),
            })

        # Record diffs + formula rows
        changed_fields = 0
        any_record_modified = False
        root_diff_rows: List[Dict[str, str]] = []
        root_old_notes: Dict[str, str] = {}
        root_new_notes: Dict[str, str] = {}
        for rid in dict.fromkeys([*new_records.keys(), *old_records.keys()]):
            a_rec = old_records.get(rid)
            b_rec = new_records.get(rid)
            rows = _row_diff(a_rec["row"] if a_rec else None, b_rec["row"] if b_rec else None)
            o_notes = _parameter_notes(a_rec["row"] if a_rec else None)
            n_notes = _parameter_notes(b_rec["row"] if b_rec else None)
            if rid == f"skills:{key}":
                root_old_notes, root_new_notes = o_notes, n_notes
                for row in rows:
                    f_norm = _FIELD_PUNCT_RE.sub("", row["label"].lower()) if (o_notes or n_notes) else ""
                    row["old_note"] = o_notes.get(f_norm, "")
                    row["new_note"] = n_notes.get(f_norm, "")
                root_diff_rows = rows
            r_changed = sum(1 for r in rows if r["status"] == "changed")
            changed_fields += r_changed
            if not a_rec or not b_rec or r_changed > 0:
                any_record_modified = True

        status = (
            "added"
            if root_old is None
            else "removed"
            if root_new is None
            else "modified"
            if any_record_modified
            else "unchanged"
        )

        formula_rows: List[Dict[str, str]] = []
        seen_params: Set[str] = set()
        for row in root_diff_rows:
            if row["label"] in _FORMULA_LABEL_DEFAULTS or re.fullmatch(
                r"(?:(?:prg|passive|aurastat)?calc\d+|sumsk\d+calc)", row["label"]
            ):
                f_row = {
                    "key": row["label"],
                    "label": _FORMULA_LABEL_DEFAULTS.get(row["label"], row["label"]),
                    "old": row["old"],
                    "new": row["new"],
                    "status": row["status"],
                    "old_note": row.get("old_note", ""),
                    "new_note": row.get("new_note", ""),
                }
                if f_row["old_note"] != f_row["new_note"]:
                    f_row["status"] = "changed"
                formula_rows.append(f_row)
                parameters: Dict[str, Dict[str, Tuple[str, str]]] = {}
                for side, root_rec, notes in (("old", root_old, root_old_notes), ("new", root_new, root_new_notes)):
                    src = root_rec["row"] if root_rec else {}
                    for number in _extract_param_numbers(f_row[side]):
                        field = f"Param{number}"
                        raw_p = _val(src, field)
                        if raw_p:
                            parameters.setdefault(f"par{number}", {})[side] = (raw_p, notes.get(f"param{number}", ""))
                for pname, sides in parameters.items():
                    seen_params.add(pname)
                    o_v, o_n = sides.get("old", ("", ""))
                    n_v, n_n = sides.get("new", ("", ""))
                    formula_rows.append({
                        "key": pname,
                        "label": pname,
                        "old": o_v,
                        "new": n_v,
                        "status": "unchanged" if o_v == n_v else "changed",
                        "old_note": o_n,
                        "new_note": n_n,
                    })
        for row in root_diff_rows:
            pm = re.fullmatch(r"Param(\d+)", row["label"])
            if not pm or row["status"] != "changed":
                continue
            pname = f"par{pm.group(1)}"
            if pname in seen_params:
                continue
            seen_params.add(pname)
            f_norm = _FIELD_PUNCT_RE.sub("", row["label"].lower())
            formula_rows.append({
                "key": pname,
                "label": pname,
                "old": row["old"],
                "new": row["new"],
                "status": "unchanged" if row["old"] == row["new"] else "changed",
                "old_note": root_old_notes.get(f_norm, ""),
                "new_note": root_new_notes.get(f_norm, ""),
            })

        # Tooltip comparison
        old_tt_raw = _tooltip_key_for(root_old["row"] if root_old else None, base_tables, base_aliases)
        new_tt_raw = _tooltip_key_for(root_new["row"] if root_new else None, cur_tables, cur_aliases)
        old_tt_key = _reg_tt(old_tt_raw)
        new_tt_key = _reg_tt(new_tt_raw)

        # Synergies comparison (and classic synergies)
        old_syn = _synergy_entries(old_records, key, base_tables, base_aliases)
        new_syn = _synergy_entries(new_records, key, cur_tables, cur_aliases)
        synergy_rows: List[Dict[str, str]] = []
        for syn_id in dict.fromkeys([*new_syn.keys(), *old_syn.keys()]):
            r_name_key, r_fb, _ = new_syn.get(syn_id) or old_syn[syn_id]
            o_syn_key = old_syn.get(syn_id, ("", "", ""))[2]
            n_syn_key = new_syn.get(syn_id, ("", "", ""))[2]
            synergy_rows.append({
                "skill_key": r_name_key,
                "fallback_skill": r_fb,
                "old_syn_key": o_syn_key,
                "new_syn_key": n_syn_key,
                "status": "unchanged" if (o_syn_key and n_syn_key and o_syn_key == n_syn_key) else (
                    "unchanged" if not o_syn_key and not n_syn_key else "changed"
                ),
            })

        cur_classic_syn = _synergy_entries(new_records, key, cur_tables, cur_aliases, classic_mode=True)
        classic_synergies = [
            {"skill_key": r_nk, "fallback_skill": r_fb, "syn_key": s_key}
            for r_nk, r_fb, s_key in cur_classic_syn.values()
        ]

        # Procs
        old_procs = classify_skill_procs(
            root_old["row"] if root_old else None,
            base_tables.get("skills", {}),
            base_tables.get("missiles", {}),
            skill_aliases=base_aliases.get("skills"),
            missile_aliases=base_aliases.get("missiles"),
        )
        new_procs = classify_skill_procs(
            root_new["row"] if root_new else None,
            cur_tables.get("skills", {}),
            cur_tables.get("missiles", {}),
            skill_aliases=cur_aliases.get("skills"),
            missile_aliases=cur_aliases.get("missiles"),
        )
        proc_rows: List[Dict[str, str]] = []
        if old_procs or new_procs:
            for pk in ("melee_splash", "on_striking", "on_attack", "on_kill"):
                o_val = old_procs[pk]["text"] if old_procs else ""
                n_val = new_procs[pk]["text"] if new_procs else ""
                proc_rows.append({
                    "key": pk,
                    "old": o_val,
                    "new": n_val,
                    "status": "unchanged" if o_val == n_val else "changed",
                })
        active_procs = new_procs or old_procs or {}

        def _proc_flag(entry: Any) -> str:
            if not entry:
                return "0"
            if entry["triggers"] is True:
                return "1"
            if entry["triggers"] is None:
                return "unknown"
            return "0"

        proc_flags = {
            pk: _proc_flag(active_procs.get(pk))
            for pk in ("melee_splash", "on_striking", "on_attack", "on_kill")
        }
        classic_proc_rows = [
            {
                "key": pk,
                "value": active_procs[pk]["text"],
                "triggers": active_procs[pk]["triggers"],
            }
            for pk in ("melee_splash", "on_striking", "on_attack", "on_kill")
            if pk in active_procs
        ]
        proc_blocked_notable = any(
            token in str(row.get("value") or "")
            for row in classic_proc_rows
            for token in ("uninterruptable", "SrcDamage=-1", "ResultFlags=32", "HitFlags=128")
        )

        # Display status (matches SkillComparisonService.compare)
        tt_changed = old_tt_raw != new_tt_raw
        any_visible_changed = (
            tt_changed
            or any(
                r["status"] == "changed"
                for seq in (facts, proc_rows, formula_rows, synergy_rows)
                for r in seq
            )
        )
        display_status = status if status in {"added", "removed"} else ("modified" if any_visible_changed else "unchanged")

        # Damage preview (strip/neutralize localized label to pure elem.<code> key)
        raw_damage = {
            "old": skill_damage_preview(root_old["row"] if root_old else None, base_tables.get("skills", {})),
            "new": skill_damage_preview(root_new["row"] if root_new else None, cur_tables.get("skills", {})),
        }
        damage: Optional[Dict[str, Any]] = None
        if any(raw_damage.values()):
            damage = {}
            for side in ("old", "new"):
                sd = raw_damage[side]
                if not sd:
                    damage[side] = None
                    continue
                comps = []
                for comp in sd.get("components", []):
                    el_code = str(comp.get("code") or "").strip().casefold()
                    if el_code:
                        element_codes.add(el_code)
                    comps.append({
                        "code": el_code,
                        "label_key": f"elem.{el_code}" if el_code else "",
                        "fallback_label": DAMAGE_ELEMENTS.get(el_code, el_code.title()),
                        "presets": comp.get("presets", {}),
                    })
                damage[side] = {
                    "cap": sd.get("cap", 20),
                    "components": comps,
                    "omitted": list(sd.get("omitted", [])),
                }

        # SkillPage & reqlevel for compact view
        cur_desc_row = new_records.get(f"skilldesc:{_val(c_row, 'skilldesc').lower()}", {}).get("row", {}) if c_row else {}
        old_desc_row = old_records.get(f"skilldesc:{_val(b_row, 'skilldesc').lower()}", {}).get("row", {}) if b_row else {}
        skill_page = _val(cur_desc_row, "SkillPage") or _val(old_desc_row, "SkillPage")
        if skill_page not in {"1", "2", "3"}:
            skill_page = ""
        req_level = _parse_int_safe(_val(c_row, "reqlevel") or _val(b_row, "reqlevel"), 0)

        # Classic mechanics & scaling (only for current class skills that have skilldesc)
        cur_has_desc = bool(cur_desc_row)
        mechanic_rows = (
            extract_skill_mechanics(
                c_row,
                cur_tables.get("skills", {}),
                cur_tables.get("missiles", {}),
                cur_weapons,
                skill_aliases=cur_aliases.get("skills"),
                missile_aliases=cur_aliases.get("missiles"),
                analyzer=calc_analyzer,
            )
            if (c_row is not None and cur_has_desc)
            else []
        )
        classic_effects = [dict(e) for e in (classic_by_skill or {}).get(skill_id.lower(), [])]
        skill_slug = slugify(skill_id or name_fb)

        skills_by_class[cc].append({
            "id": skill_id,
            "slug": skill_slug,
            "name_key": name_key,
            "fallback_name": name_fb,
            "skill_page": skill_page,
            "req_level": req_level,
            "status": status,
            "display_status": display_status,
            "tooltip_old_key": old_tt_key,
            "tooltip_new_key": new_tt_key,
            "facts": facts,
            "proc_rows": proc_rows,
            "classic_proc_rows": classic_proc_rows,
            "proc_flags": proc_flags,
            "proc_blocked_notable": proc_blocked_notable,
            "formula_rows": formula_rows,
            "synergy_rows": synergy_rows,
            "classic_synergies": classic_synergies,
            "classic_effects": classic_effects,
            "mechanic_rows": mechanic_rows,
            "damage": damage,
            "in_current": c_row is not None and cur_has_desc,
            "work_in_progress": not bool(classic_effects),
        })

    # Assemble per-class compact groups sorted stably by (req_level, slug)
    classes_out: List[Dict[str, Any]] = []
    ordered_class_records: List[SkillClassRecord] = []
    for cc, cls_rec in class_by_code.items():
        cls_skills = skills_by_class.get(cc, [])
        if not cls_skills:
            continue
        ordered_class_records.append(cls_rec)

        buckets: Dict[str, List[str]] = {"1": [], "2": [], "3": [], "": []}
        classic_candidates = [s for s in cls_skills if s["in_current"]]
        classic_candidates.sort(key=lambda s: (s["req_level"], s["slug"]))
        for s in classic_candidates:
            pg = s["skill_page"] if s["skill_page"] in {"1", "2", "3"} else ""
            buckets[pg].append(s["slug"])

        active_pages = ("1", "2", "3") if any(buckets[p] for p in ("1", "2", "3")) else ("",)
        groups: List[Dict[str, Any]] = []
        for pg in active_pages:
            slugs = buckets[pg]
            if not slugs:
                continue
            groups.append({
                "key": pg or "other",
                "tab_key": f"tab.{cc}.{pg}" if pg else "",
                "fallback_title": f"Tree {pg}" if pg else "Other / Retired",
                "skill_slugs": slugs,
            })

        compact_count = sum(len(g["skill_slugs"]) for g in groups) or len(cls_skills)
        classes_out.append({
            "class_id": cc,
            "class_slug": cls_rec.slug or slugify(cc),
            "name_key": f"class.{cc}",
            "fallback_name": cls_rec.fallback_name or cc.upper(),
            "skill_count": compact_count,
            "has_damage": any(bool(s["damage"]) for s in cls_skills),
            "source_files": source_files,
            "groups": groups,
            "skills": cls_skills,
        })

    return SkillsReport(
        classes=tuple(classes_out),
        class_records=tuple(ordered_class_records),
        string_keys=tuple(sorted(string_keys)),
        tooltip_keys=tuple(sorted(tooltip_keys)),
        element_codes=tuple(sorted(element_codes)),
        synergy_effect_specs=tuple(
            (k, *v) for k, v in sorted(synergy_specs_map.items(), key=lambda pair: pair[0])
        ),
        string_fallbacks=tuple(sorted(fallbacks_map.items())),
    )

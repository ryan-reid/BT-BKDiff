"""Evidence-first skill cards. No tooltip arithmetic or guessed game results.

Join each version independently before comparing: a mod can replace a missile,
description, state, or summon rather than editing the original record.
"""
from __future__ import annotations

import ast
import operator
import re
from collections import deque
from typing import Dict, List, Optional

from d2lib.repository import (
    get_class_name_maps,
    get_class_slug_map,
    resolve_element_name,
    resolve_localized_string,
)
from d2lib.game_math import parse_param_pair
from d2lib.services.skill_damage import skill_damage_preview
from d2lib.utils import slugify


TABLE_KEYS = {"skills": "skill", "skilldesc": "skilldesc", "missiles": "Missile",
              "states": "state", "itemstatcost": "Stat", "monstats": "Id",
              "monstats2": "Id", "monprop": "Id", "pettype": "pet type",
              "properties": "code", "itemtypes": "Code"}
SKILL_REF = re.compile(r"\b(?:skill|sklvl)\('([^']+)'\.", re.I)
STAT_REF = re.compile(r"\bstat\('([^']+)'\.", re.I)
MISSILE_REF = re.compile(r"\bmiss\('([^']+)'\.", re.I)
PARAM_REF = re.compile(r"\bpar(\d+)\b", re.I)
PA_PARAM_REF = re.compile(r"\bpa(\d+)\b", re.I)
PAIR_PARAM_REF = re.compile(r"\b(?:ln|dm)(\d+)\b", re.I)
SKILL_CALL_TOKEN_RE = re.compile(r"\bskill\('([^']+)'\.([a-z0-9]+)\)", re.I)
SKILL_OR_SKLVL_CALL_RE = re.compile(r"\b(?:skill|sklvl)\('[^']+'\.[^)]*\)|\b(?:skill|sklvl)\('[^']+'\.\w+", re.I)
TOOLTIP_NUMBER = re.compile(r"%\+?d")
POSITIONAL_NUMBER = re.compile(r"%(\+?)([1-9])")
BASE_FIELDS = (
    ("reqlevel", "Required character level"),
    ("maxlvl", "Maximum hard points"),
    ("reqskill1", "Prerequisite 1"),
    ("reqskill2", "Prerequisite 2"),
    ("reqskill3", "Prerequisite 3"),
    ("mana", "Base mana (source value)"),
    ("lvlmana", "Mana per level (source value)"),
    ("minmana", "Minimum mana"),
    ("manashift", "Mana shift"),
    ("ToHit", "Base attack rating (source value)"),
    ("LevToHit", "Attack rating per level (source value)"),
    ("EType", "Skill damage element"),
    ("MinDam", "Base physical damage minimum (source value)"),
    ("MaxDam", "Base physical damage maximum (source value)"),
    ("MinLevDam1", "Physical min damage/lvl (tier 1)"),
    ("MinLevDam2", "Physical min damage/lvl (tier 2)"),
    ("MinLevDam3", "Physical min damage/lvl (tier 3)"),
    ("MinLevDam4", "Physical min damage/lvl (tier 4)"),
    ("MinLevDam5", "Physical min damage/lvl (tier 5)"),
    ("MaxLevDam1", "Physical max damage/lvl (tier 1)"),
    ("MaxLevDam2", "Physical max damage/lvl (tier 2)"),
    ("MaxLevDam3", "Physical max damage/lvl (tier 3)"),
    ("MaxLevDam4", "Physical max damage/lvl (tier 4)"),
    ("MaxLevDam5", "Physical max damage/lvl (tier 5)"),
    ("EMin", "Base elemental damage minimum (source value)"),
    ("EMax", "Base elemental damage maximum (source value)"),
    ("EMinLev1", "Elemental min damage/lvl (tier 1)"),
    ("EMinLev2", "Elemental min damage/lvl (tier 2)"),
    ("EMinLev3", "Elemental min damage/lvl (tier 3)"),
    ("EMinLev4", "Elemental min damage/lvl (tier 4)"),
    ("EMinLev5", "Elemental min damage/lvl (tier 5)"),
    ("EMaxLev1", "Elemental max damage/lvl (tier 1)"),
    ("EMaxLev2", "Elemental max damage/lvl (tier 2)"),
    ("EMaxLev3", "Elemental max damage/lvl (tier 3)"),
    ("EMaxLev4", "Elemental max damage/lvl (tier 4)"),
    ("EMaxLev5", "Elemental max damage/lvl (tier 5)"),
    ("ELen", "Elemental duration in frames (source value)"),
    ("ELevLen1", "Elemental duration/lvl in frames (tier 1)"),
    ("ELevLen2", "Elemental duration/lvl in frames (tier 2)"),
    ("ELevLen3", "Elemental duration/lvl in frames (tier 3)"),
    ("HitShift", "Damage shift"),
    ("summon", "Summoned creature"),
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


def _extract_param_numbers(expr: str) -> List[str]:
    cleaned = SKILL_OR_SKLVL_CALL_RE.sub(" ", str(expr or ""))
    nums: List[str] = []

    def add(num_str: str) -> None:
        if num_str and num_str not in nums:
            nums.append(num_str)

    for match in re.finditer(r"\bpar(\d+)\b|\bpa(\d+)\b|\b(?:ln|dm)(\d+)\b|\b(macr|madm|math|accr)\b", cleaned, re.I):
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


def _eval_synergy_calc(raw: str, skill: Dict[str, str], source: Optional["SkillSource"]) -> Optional[float]:
    expr = str(raw or "").strip()
    if not expr:
        return None

    missing_token = False

    def _sub_skill_call(match: re.Match) -> str:
        nonlocal missing_token
        target_name = match.group(1)
        token = match.group(2).lower()
        target_row = None
        if source is not None:
            _, target_row = source.lookup("skills", target_name)
        if target_row is None and target_name.lower() == value(skill, "skill").lower():
            target_row = skill
        if target_row is None:
            missing_token = True
            return match.group(0)
        p_m = re.fullmatch(r"par(\d+)|pa(\d+)", token)
        if p_m:
            idx = p_m.group(1) or p_m.group(2)
            val = value(target_row, f"Param{idx}")
            if not val:
                missing_token = True
                return match.group(0)
            return val
        if token == "edmn":
            val = value(target_row, "EMin")
            if not val:
                missing_token = True
                return match.group(0)
            return val
        if token == "edmx":
            val = value(target_row, "EMax")
            if not val:
                missing_token = True
                return match.group(0)
            return val
        ln_m = re.fullmatch(r"ln(\d+)", token)
        if ln_m:
            p1, _p2 = parse_param_pair(ln_m.group(1))
            val = value(target_row, f"Param{p1}")
            if not val:
                missing_token = True
                return match.group(0)
            return val
        missing_token = True
        return match.group(0)

    expr = SKILL_CALL_TOKEN_RE.sub(_sub_skill_call, expr)
    if missing_token:
        return None

    def _sub_local_param(match: re.Match) -> str:
        nonlocal missing_token
        idx = match.group(1) or match.group(2)
        val = value(skill, f"Param{idx}")
        if not val:
            missing_token = True
            return match.group(0)
        return val

    expr = re.sub(r"\bpar(\d+)\b|\bpa(\d+)\b", _sub_local_param, expr, flags=re.I)
    if missing_token:
        return None
    return _safe_eval_arith(expr)


def _format_synergy_number(num: float, include_plus: bool) -> str:
    if abs(num - round(num)) < 1e-6:
        txt = str(int(round(num)))
    else:
        txt = f"{num:.2f}".rstrip("0").rstrip(".")
    if include_plus and not txt.startswith(("+", "-")):
        txt = "+" + txt
    return txt


def comparison_row(label, before, after):
    return {"label": label, "old": before, "new": after,
            "status": "unchanged" if before == after else "changed"}


def skill_description(snapshot, root):
    skill = snapshot["records"].get("skills:" + root, {}).get("row", {})
    desc = snapshot["records"].get("skilldesc:" + value(skill, "skilldesc").lower(), {}).get("row", {})
    return skill, desc


def synergy_entries(snapshot, root, repo, source=None):
    skill, desc = skill_description(snapshot, root)
    entries = {}
    for block in ("dsc2", "dsc3"):
        in_synergies = False
        for index in range(1, 8):
            effect_key = value(desc, f"{block}texta{index}")
            if effect_key.lower() == "sksyn":
                in_synergies = True
                continue
            kind = value(desc, f"{block}line{index}")
            if kind == "18":
                if not in_synergies:
                    continue
            elif kind not in {"76", "77", "79"}:
                continue
            skill_key = effect_key if kind == "18" else value(desc, f"{block}textb{index}")
            if not skill_key:
                continue
            inputs = [value(desc, f"{block}calc{part}{index}") for part in ("a", "b")]
            non_empty_inputs = [raw for raw in inputs if raw]
            eval_nums: List[float] = []
            resolved_strs: List[str] = []
            all_numeric = True
            for raw in non_empty_inputs:
                num = _eval_synergy_calc(raw, skill, source)
                if num is not None:
                    eval_nums.append(num)
                    resolved_strs.append(_format_synergy_number(num, False))
                else:
                    all_numeric = False
                    resolved_strs.append(raw)

            effect = re.sub(r"^(?:%s|%0)\s*[:：]?\s*", "", repo.get_string(effect_key))
            if kind == "79" and all_numeric and len(eval_nums) == 2 and abs(eval_nums[1]) > 1e-12:
                eval_nums = [eval_nums[0] / eval_nums[1]]
                resolved_strs = [_format_synergy_number(eval_nums[0], False)]

            pos_slots = POSITIONAL_NUMBER.findall(effect)
            slots = TOOLTIP_NUMBER.findall(effect)
            if kind == "18":
                effect = "Listed in tooltip"
            elif all_numeric and eval_nums:
                max_pos = max((int(idx) for _plus, idx in pos_slots), default=0)
                if pos_slots and max_pos <= len(eval_nums):
                    effect = POSITIONAL_NUMBER.sub(
                        lambda m: _format_synergy_number(eval_nums[int(m.group(2)) - 1], bool(m.group(1))),
                        effect,
                    ).replace("%%", "%")
                elif slots and len(slots) == len(eval_nums):
                    numbers = iter(eval_nums)
                    effect = TOOLTIP_NUMBER.sub(
                        lambda m: _format_synergy_number(next(numbers), "+" in m.group(0)),
                        effect,
                    ).replace("%%", "%")
                else:
                    effect = f"{effect.replace('%%', '%')} · Source inputs: {', '.join(resolved_strs)}"
            elif resolved_strs:
                effect = f"{effect.replace('%%', '%')} · Source inputs: {', '.join(resolved_strs)}"
            key = (skill_key.lower(), effect_key.lower() if kind != "18" else "")
            entries[key] = (repo.get_string(skill_key), effect)
    return entries


def value(row, field):
    return str((row or {}).get(field, "") or "").strip()


def group_for(table, field):
    f = field.lower()
    if table == "strings" or table == "skilldesc":
        return "Tooltip & presentation"
    if "func" in f:
        return "Engine functions"
    if f.startswith(("shitpar", "chitpar", "dparam")):
        return "Damage & hit behavior"
    if "calc" in f or f.startswith(("param", "cltparam")):
        return "Formulas & parameters"
    if any(s in f for s in ("dam", "hit", "elen", "elev", "emin", "emax")) or f == "etype":
        return "Damage & hit behavior"
    if any(s in f for s in ("mana", "delay", "req", "maxlvl")):
        return "Requirements & costs"
    if any(s in f for s in ("missile", "state", "stat", "summon", "pet", "skill")):
        return "Linked behavior"
    return "Other settings"


def row_diff(old, new):
    result = []
    for field in dict.fromkeys(list(old or {}) + list(new or {})):
        if field.startswith("*") or field == "None":
            continue  # Author comments are annotations, not executable changes.
        before, after = value(old, field), value(new, field)
        if not before and not after:
            continue
        # D2 reads an empty numeric cell as 0, so a "0"↔"" diff is a no-op and
        # must not mark a skill modified (raw display values are preserved).
        status = "unchanged" if before == after or {before, after} <= {"", "0"} else "changed"
        result.append({"label": field, "old": before, "new": after, "status": status})
    return result


_FIELD_PUNCTUATION = re.compile(r"[^a-z0-9]")


def parameter_notes(row):
    notes = {}
    row = row or {}
    # Non-comment columns name the fields that a "<field> desc" or
    # "<field> description" comment annotates. Matching each comment against
    # those known names keeps a field that itself contains "desc" (for example
    # "skilldesc") attached to its full name instead of the leading fragment.
    # Longest first, so "skilldesc desc" resolves to "skilldesc" rather than
    # the shorter "skill" column.
    fields = sorted(
        (_FIELD_PUNCTUATION.sub("", key.lower()) for key in row
         if not key.startswith("*") and key != "None"),
        key=len,
        reverse=True,
    )
    for key, text in row.items():
        if not key.startswith("*"):
            continue
        normalized = _FIELD_PUNCTUATION.sub("", key.lower())
        for field in fields:
            # "desc" also prefixes "description", so one check covers both.
            if normalized.startswith(field + "desc"):
                notes.setdefault(field, str(text or ""))
                break
    return notes


class SkillSource:
    def __init__(self, repo, class_slugs=None):
        self.repo = repo
        _, self.classes = get_class_name_maps(repo)
        self.class_slugs = dict(class_slugs) if class_slugs is not None else get_class_slug_map(repo)
        self.tables = {}
        self.aliases = {}
        self.sources = {}
        for table, key in TABLE_KEYS.items():
            rows = repo.get_excel_table(table)
            self.tables[table] = {value(r, key).lower(): r for r in rows if value(r, key)}
            self.aliases[table] = {value(r, f).lower(): value(r, key).lower()
                                   for r in rows for f in ("*Id", "*ID", "Id", "ID")
                                   if value(r, f) and value(r, key)}
            path = getattr(repo, "excel_sources", {}).get(table, "")
            self.sources[table] = path.replace("\\", "/")

    def lookup(self, table, key):
        key = str(key).strip().lower()
        if key not in self.tables[table]:
            key = self.aliases[table].get(key, key)
        return key, self.tables[table].get(key)

    def display_name(self, skill_row, fallback=""):
        skill_id = value(skill_row, "skill") or fallback
        desc_key = value(skill_row, "skilldesc")
        if desc_key:
            _, desc_row = self.lookup("skilldesc", desc_key)
            name_key = value(desc_row, "str name")
            resolved = resolve_localized_string(self.repo, name_key)
            if resolved:
                return resolved
        return skill_id

    def snapshot(self, root):
        records, edges, references, missing = {}, [], [], []
        queue = deque([("skills", root, "", "root")])
        while queue:
            table, requested, parent, field = queue.popleft()
            key, row = self.lookup(table, requested)
            record_id = table + ":" + key
            if parent:
                edges.append({"from": parent, "field": field, "to": record_id})
            if row is None:
                if parent:
                    missing.append(f"{parent} → {field} → {record_id}")
                continue
            if record_id in records:
                continue
            records[record_id] = {"table": table, "key": key, "row": row,
                                  "source": self.sources[table]}

            def add(target, name, via):
                if str(name).strip():
                    queue.append((target, name, record_id, via))

            def localized(text, via):
                resolved = resolve_localized_string(self.repo, text)
                if resolved:
                    string_id = "strings:" + text.lower()
                    records[string_id] = {"table": "strings", "key": text,
                                          "row": {"text": resolved}, "source": "Resolved localization: " + text}
                    edges.append({"from": record_id, "field": via, "to": string_id})
                else:
                    missing.append(f"{record_id} → {via} → strings:{text}")

            def skill_reference(name, via):
                _, ref = self.lookup("skills", name)
                cc = value(ref, "charclass").casefold()
                ref_skill_id = value(ref, "skill")
                class_slug = self.class_slugs.get(cc) or (slugify(cc) if cc else "")
                references.append({"name": self.display_name(ref, fallback=name) if ref else name, "field": via,
                                   "from": record_id,
                                   "href": f"classes/{class_slug}/#{slugify(ref_skill_id)}" if class_slug and ref_skill_id else ""})

            for f, raw in row.items():
                text = str(raw or "").strip()
                if not text or f.startswith("*"):
                    continue
                lower = f.lower()
                if table == "skills":
                    if lower == "skilldesc": add("skilldesc", text, f)
                    elif re.fullmatch(r"(?:srv|clt)missile[a-d]?", lower): add("missiles", text, f)
                    elif lower in {"aurastate", "auratargetstate", "passivestate", "state1", "state2", "state3"}: add("states", text, f)
                    elif re.fullmatch(r"(?:aura|passive)stat\d+", lower): add("itemstatcost", text, f)
                    elif lower == "summon": add("monstats", text, f)
                    elif lower in {"pettype", "requirespettype"}: add("pettype", text, f)
                    elif re.fullmatch(r"sumskill\d+", lower): add("skills", text, f)
                    elif re.fullmatch(r"reqskill\d+", lower): skill_reference(text, f)
                    elif re.fullmatch(r"(?:[ie]type[ab]\d+|passiveitype)", lower): add("itemtypes", text, f)
                elif table == "skilldesc":
                    if lower.startswith("descmissile"): add("missiles", text, f)
                    if lower.startswith("str ") or "text" in lower:
                        localized(text, f)
                elif table == "missiles":
                    if re.fullmatch(r"(?:(?:clt)?(?:hit)?submissile\d+|explosionmissile)", lower): add("missiles", text, f)
                    # Skill is a damage-source reference, not another emitted missile.
                    if lower == "skill": skill_reference(text, f)
                elif table == "states":
                    if lower == "stat": add("itemstatcost", text, f)
                    if lower == "missile": add("missiles", text, f)
                    if lower == "skill": skill_reference(text, f)
                elif table == "monstats":
                    if lower in {"namestr", "descstr"}: localized(text, f)
                    if lower == "monstatsex": add("monstats2", text, f)
                    if lower == "monprop": add("monprop", text, f)
                    if re.fullmatch(r"skill\d+", lower): add("skills", text, f)
                    if re.fullmatch(r"miss(?:a[12]|s[1-4]|c|sq)", lower): add("missiles", text, f)
                elif table == "monprop":
                    if re.fullmatch(r"prop\d+(?:\([nh]\))?", lower): add("properties", text, f)
                elif table == "properties":
                    if re.fullmatch(r"stat\d+", lower): add("itemstatcost", text, f)
                elif table == "itemtypes":
                    if lower in {"equiv1", "equiv2"}: add("itemtypes", text, f)
                elif table == "itemstatcost":
                    if lower in {"op base", "op stat1", "op stat2", "op stat3", "maxstat"}: add("itemstatcost", text, f)
                    if lower in {"descstrpos", "descstrneg", "descstr2", "dgrpstrpos", "dgrpstrneg", "dgrpstr2"}: localized(text, f)
                for ref in SKILL_REF.findall(text):
                    if ref.lower() != root.lower(): skill_reference(ref, f)
                for ref in STAT_REF.findall(text): add("itemstatcost", ref, f)
                for ref in MISSILE_REF.findall(text): add("missiles", ref, f)
        return {"records": records, "edges": edges, "references": references,
                "missing": list(dict.fromkeys(missing))}


class SkillComparisonService:
    def __init__(self, current_repo, baseline_repo, t=None):
        self.t = t
        _, current_classes = get_class_name_maps(current_repo)
        _, baseline_classes = get_class_name_maps(baseline_repo)
        self.classes = dict(current_classes)
        for cc, label in baseline_classes.items():
            self.classes.setdefault(cc, label)
        self.class_slugs = dict(get_class_slug_map(current_repo))
        for cc, slug in get_class_slug_map(baseline_repo).items():
            self.class_slugs.setdefault(cc, slug)
        self.current = SkillSource(current_repo, class_slugs=self.class_slugs)
        self.baseline = SkillSource(baseline_repo, class_slugs=self.class_slugs)

    def _tr(self, i18n_key: str, fallback: str, **kwargs) -> str:
        if self.t is None:
            return fallback.format(**kwargs) if kwargs else fallback
        return self.t(i18n_key, **kwargs)

    def _facts(self, snapshot, root, source=None):
        facts = {}
        root_row = snapshot["records"].get("skills:" + root, {}).get("row", {})
        for field, label in BASE_FIELDS:
            raw = value(root_row, field)
            if raw:
                if field == "EType":
                    display = resolve_element_name(source.repo if source is not None else None, raw)
                elif field in {"reqskill1", "reqskill2", "reqskill3"} and source is not None:
                    _, ref_row = source.lookup("skills", raw)
                    display = source.display_name(ref_row, fallback=raw) if ref_row else raw
                else:
                    display = raw
                fact = {"label": self._tr("skills.fact." + field.casefold(), label), "value": display, "evidence": f"skills:{root} · {field}"}
                if field == "EType":
                    fact["code"] = raw
                facts[("skill", field)] = fact
        desc_key = value(root_row, "skilldesc").lower()
        desc_row = snapshot["records"].get("skilldesc:" + desc_key, {}).get("row", {}) if desc_key else {}
        skill_page = value(desc_row, "SkillPage")
        if skill_page:
            facts[("skilldesc", "SkillPage")] = {
                "label": self._tr("skills.fact.skill_tree_page", "Skill tree page"),
                "value": skill_page,
                "evidence": f"skilldesc:{desc_key} · SkillPage",
            }
        # These parameter meanings belong to this specific function pair.
        # Never apply them to arbitrary missile hit functions.
        for rid, record in snapshot["records"].items():
            row = record["row"]
            if record["table"] != "missiles" or value(row, "pSrvHitFunc") != "7" or value(row, "pSrvDmgFunc") != "15":
                continue
            target = {"0": "All enemy monster types", "1": "Undead", "2": "Demons", "3": "Demons and undead"}.get(value(row, "sHitPar2"))
            if target is not None:
                facts[(rid, "targets")] = {"label": self._tr("skills.fact.full_damage_targets", "{record} · Full-damage targets", record=record["key"]), "value": target,
                                            "evidence": f"{rid} · pSrvHitFunc=7, pSrvDmgFunc=15, sHitPar2={value(row, 'sHitPar2')}"}
            healing = {"0": "Disabled", "1": "Enabled"}.get(value(row, "sHitPar1"))
            if healing is not None:
                facts[(rid, "healing")] = {"label": self._tr("skills.fact.ally_healing", "{record} · Ally healing", record=record["key"]), "value": healing,
                                            "evidence": f"{rid} · pSrvHitFunc=7, sHitPar1={value(row, 'sHitPar1')}"}
        return facts

    @staticmethod
    def _tooltip_text(snapshot, key):
        _, desc = skill_description(snapshot, key)
        text_key = value(desc, "str long") or value(desc, "str short")
        return snapshot["records"].get("strings:" + text_key.lower(), {}).get("row", {}).get("text", "")

    def compare(self, key):
        old = self.baseline.snapshot(key)
        new = self.current.snapshot(key)
        root_old = old["records"].get("skills:" + key)
        root_new = new["records"].get("skills:" + key)
        source_row = (root_new or root_old or {}).get("row", {})
        skill_id = value(source_row, "skill")
        name = (
            self.current.display_name(root_new["row"], fallback=skill_id)
            if root_new
            else (
                self.baseline.display_name(root_old["row"], fallback=skill_id)
                if root_old
                else skill_id
            )
        )
        facts = []
        before = self._facts(old, key, source=self.baseline)
        after = self._facts(new, key, source=self.current)
        for identity in dict.fromkeys(list(after) + list(before)):
            a, b = before.get(identity, {}), after.get(identity, {})
            fact_entry = {
                "label": (b or a)["label"], "old": a.get("value", ""), "new": b.get("value", ""),
                "status": "unchanged" if a.get("value") == b.get("value") else "changed",
                "evidence": " | ".join(dict.fromkeys(x["evidence"] for x in (a, b) if x)),
            }
            if "code" in (b or a):
                fact_entry["code"] = (b or a)["code"]
            facts.append(fact_entry)
        records = []
        root_notes = ({}, {})
        for rid in dict.fromkeys(list(new["records"]) + list(old["records"])):
            a, b = old["records"].get(rid), new["records"].get(rid)
            r = b or a
            rows = row_diff(a["row"] if a else None, b["row"] if b else None)
            old_notes = parameter_notes(a["row"] if a else None)
            new_notes = parameter_notes(b["row"] if b else None)
            if rid == "skills:" + key:
                root_notes = (old_notes, new_notes)
            for row in rows:
                row["group"] = group_for(r["table"], row["label"])
                # Comments can explain a raw parameter, without turning it into a computed value.
                field = _FIELD_PUNCTUATION.sub("", row["label"].lower()) if old_notes or new_notes else ""
                row["old_note"] = old_notes.get(field, "")
                row["new_note"] = new_notes.get(field, "")
            changed = sum(row["status"] == "changed" for row in rows)
            records.append({"id": rid, "table": r["table"], "key": r["key"], "rows": rows,
                            "changed": changed, "status": "added" if not a else "removed" if not b else "modified" if changed else "unchanged",
                            "old_source": a["source"] if a else "", "new_source": b["source"] if b else ""})
        status = "added" if not root_old else "removed" if not root_new else "modified" if any(r["status"] != "unchanged" for r in records) else "unchanged"
        warnings = []
        for side, snap in (("old", old), ("new", new)):
            if snap["missing"]:
                warnings.append({"side": side, "text": f"{len(snap['missing'])} unresolved source links; inspect linked records for details."})
        refs = []
        seen_refs = set()
        for snap in (new, old):
            for ref in snap["references"]:
                ref_key = (ref["from"], ref["field"], ref["href"] or ref["name"].casefold())
                if ref_key not in seen_refs:
                    seen_refs.add(ref_key)
                    refs.append(ref)
        formula_labels = {"EDmgSymPerCalc": "Elemental damage bonus formula", "DmgSymPerCalc": "Physical damage bonus formula",
                          "ELenSymPerCalc": "Duration bonus formula", "petmax": "Summon limit formula",
                          "aurarangecalc": "Aura range formula", "auralencalc": "Aura duration formula",
                          "ToHitCalc": "Attack rating formula", "localdelay": "Local casting delay",
                          "globaldelay": "Global casting delay"}
        formula_rows = []
        seen_params = set()
        root_record = next((r for r in records if r["id"] == "skills:" + key), None)
        if root_record:
            for row in root_record["rows"]:
                if row["label"] in formula_labels or re.fullmatch(r"(?:(?:prg|passive|aurastat)?calc\d+|sumsk\d+calc)", row["label"]):
                    formula = dict(row, label=formula_labels.get(row["label"], row["label"]))
                    if formula["old_note"] != formula["new_note"]:
                        formula["status"] = "changed"
                    formula_rows.append(formula)
                    parameters = {}
                    for side, root, notes in (("old", root_old, root_notes[0]), ("new", root_new, root_notes[1])):
                        source = root["row"] if root else {}
                        for number in _extract_param_numbers(row[side]):
                            field = "Param" + number
                            raw = value(source, field)
                            if raw:
                                parameters.setdefault("par" + number, {})[side] = (raw, notes.get("param" + number, ""))
                    for parameter_name, sides in parameters.items():
                        seen_params.add(parameter_name)
                        old_value, old_note = sides.get("old", ("", ""))
                        new_value, new_note = sides.get("new", ("", ""))
                        parameter = comparison_row(parameter_name, old_value, new_value)
                        formula_rows.append(dict(parameter, old_note=old_note, new_note=new_note))
            for row in root_record["rows"]:
                pm = re.fullmatch(r"Param(\d+)", row["label"])
                if not pm or row["status"] != "changed":
                    continue
                parameter_name = "par" + pm.group(1)
                if parameter_name in seen_params:
                    continue
                seen_params.add(parameter_name)
                field = _FIELD_PUNCTUATION.sub("", row["label"].lower())
                parameter = comparison_row(parameter_name, row["old"], row["new"])
                formula_rows.append(dict(
                    parameter,
                    old_note=root_notes[0].get(field, ""),
                    new_note=root_notes[1].get(field, ""),
                ))
        old_text, new_text = self._tooltip_text(old, key), self._tooltip_text(new, key)
        tooltip_row = comparison_row(self._tr("skills.fact.tooltip_description", "In-game description"), old_text, new_text)
        before = synergy_entries(old, key, self.baseline.repo, source=self.baseline)
        after = synergy_entries(new, key, self.current.repo, source=self.current)
        synergy_rows = [
            comparison_row((after.get(identity) or before[identity])[0],
                           before.get(identity, ("", ""))[1], after.get(identity, ("", ""))[1])
            for identity in dict.fromkeys([*after, *before])
        ]

        linked_rows = []
        covered_root_fields = {f for f, _ in BASE_FIELDS} | set(formula_labels)
        if root_record:
            for row in root_record["rows"]:
                if row["status"] != "changed":
                    continue
                fld = row["label"]
                if (
                    fld in covered_root_fields
                    or re.fullmatch(r"(?:(?:prg|passive|aurastat)?calc\d+|sumsk\d+calc)|Param\d+", fld)
                ):
                    continue
                linked_rows.append(comparison_row(f"{root_record['id']} · {fld}", row["old"], row["new"]))

        for rec in records:
            if rec is root_record or rec["status"] == "unchanged" or rec["table"] == "strings":
                continue
            if rec["status"] in {"added", "removed"}:
                linked_rows.append(
                    comparison_row(
                        rec["id"],
                        "" if rec["status"] == "added" else "Present",
                        "Present" if rec["status"] == "added" else "",
                    )
                )
                continue
            old_rec_row = (old["records"].get(rec["id"]) or {}).get("row", {})
            new_rec_row = (new["records"].get(rec["id"]) or {}).get("row", {})
            has_healing_missile = (
                rec["table"] == "missiles"
                and (
                    (value(old_rec_row, "pSrvHitFunc") == "7" and value(old_rec_row, "pSrvDmgFunc") == "15")
                    or (value(new_rec_row, "pSrvHitFunc") == "7" and value(new_rec_row, "pSrvDmgFunc") == "15")
                )
            )
            for row in rec["rows"]:
                if row["status"] != "changed":
                    continue
                if rec["table"] == "skilldesc" and row["label"] == "SkillPage":
                    continue
                if has_healing_missile and row["label"] in {"sHitPar1", "sHitPar2"}:
                    continue
                linked_rows.append(comparison_row(f"{rec['id']} · {row['label']}", row["old"], row["new"]))

        visible_rows = [tooltip_row, *facts, *formula_rows, *synergy_rows, *linked_rows]
        display_status = status if status in {"added", "removed"} else (
            "modified" if any(row["status"] == "changed" for row in visible_rows) else "unchanged"
        )
        search_terms = [name]
        if skill_id and skill_id.casefold() != name.casefold():
            search_terms.append(skill_id)
        text = " ".join([*search_terms, *(f"{r['label']} {r['old']} {r['new']}" for r in visible_rows)])
        damage = {
            side: skill_damage_preview(root["row"] if root else None, source.tables["skills"])
            for side, root, source in (("old", root_old, self.baseline), ("new", root_new, self.current))
        }
        for side, source in (("old", self.baseline), ("new", self.current)):
            side_damage = damage.get(side)
            if not side_damage:
                continue
            for component in side_damage["components"]:
                localized = resolve_element_name(source.repo, component.get("code") or "")
                if localized:
                    component["label"] = localized
        return {"id": skill_id, "name": name, "slug": slugify(skill_id or name), "status": status, "facts": facts,
                "damage": damage if any(damage.values()) else None,
                "display_status": display_status, "formula_rows": formula_rows, "tooltip": tooltip_row,
                "synergy_rows": synergy_rows, "linked_rows": linked_rows,
                "records": records, "references": refs, "warnings": warnings,
                "old_edges": old["edges"], "new_edges": new["edges"],
                "old_missing": old["missing"], "new_missing": new["missing"],
                "changed_fields": sum(r["changed"] for r in records), "search_text": text}

    def class_pages(self):
        classes = {cc: [] for cc in self.classes}
        keys = dict.fromkeys(list(self.current.tables["skills"]) + list(self.baseline.tables["skills"]))
        for key in keys:
            row = self.current.tables["skills"].get(key, self.baseline.tables["skills"].get(key))
            cc = value(row, "charclass").casefold()
            if cc:
                classes.setdefault(cc, []).append(self.compare(key))
        return [{"class_id": cc,
                 "class_slug": self.class_slugs.get(cc) or slugify(cc),
                 "class_name": self.classes.get(cc) or self.current.repo.get_string(cc) or cc,
                 "skills": skills,
                 "source_files": list(dict.fromkeys(p for source in (self.current, self.baseline)
                                                     for p in source.sources.values() if p))}
                for cc, skills in classes.items() if skills]

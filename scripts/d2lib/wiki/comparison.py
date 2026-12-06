from __future__ import annotations
from difflib import SequenceMatcher
from itertools import zip_longest
from typing import Any, Dict, List, Optional, Tuple

from d2lib.models import ItemPropertySignature, PropertySignature, property_identity
from d2lib.repository import resolve_localized_string
from d2lib.services.resolver import PropertyResolverService, collapse_raw_properties
from d2lib.services.skill_mechanics import extract_skill_mechanics
from d2lib.services.skill_procs import classify_skill_procs
from d2lib.utils import slugify


def skill_card_context(skill: Dict[str, Any], t=None) -> Dict[str, Any]:
    tooltip = skill["tooltip"]
    base_rows = [tooltip] if tooltip["old"] or tooltip["new"] else []
    base_rows.extend(skill["facts"])
    proc_flags = skill.get("proc_flags") or {}

    return {
        "title": skill["name"],
        "anchor": skill["slug"],
        "summary": t("status." + skill["display_status"]) if t else skill["display_status"].title(),
        "status": skill["display_status"],
        "search_text": skill["search_text"],
        "damage": skill.get("damage"),
        "proc_splash": proc_flags.get("melee_splash"),
        "proc_striking": proc_flags.get("on_striking"),
        "proc_attack": proc_flags.get("on_attack"),
        "proc_kill": proc_flags.get("on_kill"),
        "card_quality": "magic",
        "comparison_sections": [
            {"key": section_key, "title": title, "stat_rows": [
                dict(row, status="same" if row["status"] == "unchanged" else row["status"])
                for row in rows
            ]}
            for section_key, title, rows in (
                ("base_info", "Base skill information", base_rows),
                ("procs", "Proc & hit triggers", skill.get("proc_rows", [])),
                ("formulas", "Formulas", skill["formula_rows"]),
                ("synergies", "Synergies", skill["synergy_rows"]),
                ("linked_changes", "Linked record changes", skill.get("linked_rows", [])),
            )
            if rows
        ],
    }


def _skill_oneliner(text: str, limit: int = 110) -> str:
    for line in str(text or "").splitlines():
        clean = " ".join(line.split())
        if not clean:
            continue
        if len(clean) <= limit:
            return clean
        return clean[: limit - 1].rstrip() + "…"
    return ""


def _table_aliases(rows_by_key: Dict[str, Dict[str, Any]], primary_field: str) -> Dict[str, str]:
    aliases: Dict[str, str] = {}
    for row in rows_by_key.values():
        key = str(row.get(primary_field, "") or "").strip().lower()
        if not key:
            continue
        for field in ("*Id", "*ID", "Id", "ID"):
            alias = str(row.get(field, "") or "").strip().lower()
            if alias and alias not in rows_by_key:
                aliases[alias] = key
    return aliases


def skill_classic_context(
    class_id: str,
    analyzer: Any,
    t=None,
    tree_tabs: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    tree = analyzer.generate_skill_tree(class_id)
    skills_map = getattr(analyzer, "skills", {}) or {}
    missiles_map = getattr(analyzer, "missiles", {}) or {}
    skilldesc_map = getattr(analyzer, "skilldesc", {}) or {}
    repo = getattr(analyzer, "repo", None)
    weapons_table = repo.get_excel_table("weapons") if repo is not None else []
    skill_aliases = _table_aliases(skills_map, "skill")
    missile_aliases = _table_aliases(missiles_map, "Missile")

    proc_specs = (
        ("melee_splash", "skills.fact.proc_melee_splash", "Melee Splash"),
        ("on_striking", "skills.fact.proc_on_striking", "Chance to Cast on Striking"),
        ("on_attack", "skills.fact.proc_on_attack", "Chance to Cast on Attack"),
        ("on_kill", "skills.fact.proc_on_kill", "Chance to Cast on Kill"),
    )

    buckets: Dict[str, List[Dict[str, Any]]] = {"1": [], "2": [], "3": [], "": []}
    for skill in tree.get("skills", []):
        raw_row = skill.get("raw_row") or {}
        desc_key = str(raw_row.get("skilldesc", "") or "").strip().lower()
        desc_row = skilldesc_map.get(desc_key, {}) if desc_key else {}
        pg = str(desc_row.get("SkillPage", "") or "").strip()
        if pg not in {"1", "2", "3"}:
            pg = ""
        raw_req = str(raw_row.get("reqlevel", "") or "").strip()
        try:
            req_level = int(raw_req) if raw_req else 0
        except ValueError:
            req_level = 0

        effects = [
            {
                "effect": eff.get("label", ""),
                "scaling": eff.get("scaling", ""),
                "l1": eff.get("l1", ""),
                "l10": eff.get("l10", ""),
                "l20": eff.get("l20", ""),
                "l20_soft10": eff.get("l30", ""),
                "limit": eff.get("limit", ""),
                "formula": eff.get("formula", ""),
            }
            for eff in skill.get("effects", [])
        ]
        procs = classify_skill_procs(
            raw_row,
            skills_map,
            missiles_map,
            skill_aliases=skill_aliases,
            missile_aliases=missile_aliases,
        ) or {}
        proc_rows = []
        for proc_key, i18n_key, fallback_label in proc_specs:
            entry = procs.get(proc_key)
            if not entry:
                continue
            proc_rows.append({
                "key": proc_key,
                "label": t(i18n_key) if t else fallback_label,
                "value": entry["text"],
                "triggers": entry["triggers"],
            })

        def _flag(proc_key: str) -> str:
            entry = procs.get(proc_key)
            if not entry:
                return "0"
            if entry["triggers"] is True:
                return "1"
            if entry["triggers"] is None:
                return "unknown"
            return "0"

        proc_flags = {
            "melee_splash": _flag("melee_splash"),
            "on_striking": _flag("on_striking"),
            "on_attack": _flag("on_attack"),
            "on_kill": _flag("on_kill"),
        }
        proc_blocked_notable = any(
            token in str(row.get("value") or "")
            for row in proc_rows
            for token in ("uninterruptable", "SrcDamage=-1", "ResultFlags=32", "HitFlags=128")
        )
        desc_str_key = str(desc_row.get("str long", "") or desc_row.get("str short", "") or "").strip()
        description = ""
        if desc_str_key and getattr(analyzer, "repo", None) is not None:
            resolved_desc = (
                resolve_localized_string(analyzer.repo, desc_str_key)
                or analyzer.repo.get_string(desc_str_key)
                or ""
            )
            if resolved_desc and str(resolved_desc).strip().casefold() != desc_str_key.casefold():
                description = str(resolved_desc).strip()
        oneliner = _skill_oneliner(description)
        synergies = list(skill.get("synergies", []))
        mechanic_rows = extract_skill_mechanics(
            raw_row,
            skills_map,
            missiles_map,
            weapons_table,
            skill_aliases=skill_aliases,
            missile_aliases=missile_aliases,
            analyzer=analyzer,
        )
        search_parts = [
            skill["name"],
            str(skill.get("id") or ""),
            description,
            *(eff.get("effect", "") for eff in effects),
            *(f"{row.get('label', '')} {row.get('value', '')}" for row in proc_rows),
            *(f"{row.get('label', '')} {row.get('value', '')}" for row in mechanic_rows),
            *(f"{syn.get('name', '')} {syn.get('effect', '')}" for syn in synergies),
        ]
        search_text = " ".join(part for part in search_parts if part)

        buckets[pg].append({
            "name": skill["name"],
            "slug": skill["slug"],
            "req_level": req_level,
            "description": description,
            "oneliner": oneliner,
            "search_text": search_text,
            "work_in_progress": not bool(effects),
            "effects": effects,
            "synergies": synergies,
            "proc_rows": proc_rows,
            "mechanic_rows": mechanic_rows,
            "proc_flags": proc_flags,
            "proc_blocked_notable": proc_blocked_notable,
        })

    other_title = t("skills.tree_other") if t else "Other / Retired"
    active_pages = ("1", "2", "3") if any(buckets[p] for p in ("1", "2", "3")) else ("",)
    groups: List[Dict[str, Any]] = []
    for pg in active_pages:
        items = buckets[pg]
        if not items:
            continue
        # Locale packs align cards by DOM position, so tied levels need a stable key.
        items.sort(key=lambda skill: (skill["req_level"], skill["slug"]))
        title = (tree_tabs or {}).get(pg) or (f"Tree {pg}" if pg else other_title)
        groups.append({"key": pg or "other", "title": title, "skills": items})

    return {
        "skills": [skill for group in groups for skill in group["skills"]],
        "groups": groups,
    }


def _affix_tier_match(old, new) -> int:
    if (
        "property_signatures" in old
        and "property_signatures" in new
        and "setting_signatures" in old
        and "setting_signatures" in new
    ):
        if (
            old["property_signatures"] == new["property_signatures"]
            and old["setting_signatures"] == new["setting_signatures"]
        ):
            return 100
    elif old["settings"] == new["settings"] and old["properties"] == new["properties"]:
        return 100

    before, after = old["identity"], new["identity"]
    old_types, new_types = set(before["itype"]), set(after["itype"])
    same_types = bool(old_types and old_types == new_types)
    type_overlap = bool(old_types & new_types)
    property_overlap = bool(set(before["properties"]) & set(after["properties"]))
    same = {field for field, value in before.items() if value and value == after[field]}
    if not (
        ("level" in same and (type_overlap or "group" in same))
        or (same_types and ("levelreq" in same or "group" in same or property_overlap))
        or ({"level", "version"} <= same and property_overlap)
    ):
        return 0

    return (
        10 * same_types + 7 * ("level" in same) + 5 * ("version" in same)
        + 4 * ("group" in same) + 3 * type_overlap + 3 * ("levelreq" in same)
        + 2 * property_overlap + len(same & {"class", "etype", "spawnable"})
    )


def affix_card_contexts(entry: Dict[str, Any], t=None) -> List[Dict[str, Any]]:
    def _visible_settings(roll):
        entries = roll.get("setting_entries")
        if entries:
            return [text for key, text in entries if key not in {"group", "version"}]
        return [
            setting for setting in roll.get("settings", ())
            if not setting.startswith(("Group ", "Version "))
        ]

    def _visible_setting_sigs(roll):
        raw = roll.get("setting_signatures")
        if not raw:
            return None
        return [tuple(sig) for sig in raw if sig and sig[0] not in {"group", "version"}]

    def _align_rows(old_values, new_values, old_sigs, new_sigs, match_key_fn):
        old_keys = [match_key_fn(sig) for sig in old_sigs]
        new_keys = [match_key_fn(sig) for sig in new_sigs]
        rows = []
        for _, old_start, old_end, new_start, new_end in SequenceMatcher(None, old_keys, new_keys).get_opcodes():
            for (o_txt, o_sig), (n_txt, n_sig) in zip_longest(
                zip(old_values[old_start:old_end], old_sigs[old_start:old_end]),
                zip(new_values[new_start:new_end], new_sigs[new_start:new_end]),
                fillvalue=("", ()),
            ):
                if o_txt and n_txt:
                    status = "same" if o_sig == n_sig else "changed"
                elif n_txt:
                    status = "added"
                elif o_txt:
                    status = "removed"
                else:
                    status = "same"
                rows.append({"old": o_txt, "new": n_txt, "status": status})
        return rows

    def comparison_rows(old_roll, new_roll, field):
        old_values, new_values = old_roll.get(field, ()), new_roll.get(field, ())
        if field == "settings":
            old_values, new_values = _visible_settings(old_roll), _visible_settings(new_roll)
            old_sigs = _visible_setting_sigs(old_roll) if old_roll else []
            new_sigs = _visible_setting_sigs(new_roll) if new_roll else []
            if (
                (old_roll.get("setting_signatures") is not None or new_roll.get("setting_signatures") is not None)
                and (not old_roll or (old_sigs is not None and len(old_sigs) == len(old_values)))
                and (not new_roll or (new_sigs is not None and len(new_sigs) == len(new_values)))
            ):
                return _align_rows(
                    old_values,
                    new_values,
                    old_sigs or [],
                    new_sigs or [],
                    lambda sig: sig[0] if sig else "",
                )
        elif field == "properties":
            old_raw_sigs = old_roll.get("property_signatures")
            new_raw_sigs = new_roll.get("property_signatures")
            old_sigs = [PropertySignature.from_dict(sig) for sig in old_raw_sigs] if old_raw_sigs is not None else []
            new_sigs = [PropertySignature.from_dict(sig) for sig in new_raw_sigs] if new_raw_sigs is not None else []
            if (
                (old_raw_sigs is not None or new_raw_sigs is not None)
                and (not old_roll or (old_raw_sigs is not None and len(old_sigs) == len(old_values)))
                and (not new_roll or (new_raw_sigs is not None and len(new_sigs) == len(new_values)))
            ):
                return _align_rows(
                    old_values,
                    new_values,
                    old_sigs,
                    new_sigs,
                    lambda sig: sig.identity,
                )

        rows = []
        for _, old_start, old_end, new_start, new_end in SequenceMatcher(None, old_values, new_values).get_opcodes():
            for old, new in zip_longest(old_values[old_start:old_end], new_values[new_start:new_end], fillvalue=""):
                status = "same" if old == new else "changed" if old and new else "added" if new else "removed"
                rows.append({"old": old, "new": new, "status": status})
        return rows

    def item_type_codes(rolls):
        return "|".join(sorted({code for roll in rolls for code in roll.get("item_types", {})}))

    cards = []
    for old_roll, new_roll in _affix_roll_pairs(entry["old"], entry["new"]):
        status = (
            "Added" if not old_roll else "Removed" if not new_roll
            else "Unchanged" if _affix_tier_match(old_roll, new_roll) == 100 else "Changed"
        )
        rolls = (old_roll, new_roll)
        cards.append({
            "title": entry["label"],
            "summary": t("status." + status.lower()) if t else status,
            "status": status.lower(),
            "search_text": " ".join([
                entry["label"], status,
                *(value for roll in rolls for field in ("settings", "properties") for value in roll.get(field, ())),
            ]),
            "card_quality": "magic",
            "item_type": item_type_codes(rolls),
            "affix_spawnable": bool(new_roll.get("spawnable") or old_roll.get("spawnable")),
            "rare_item_types": item_type_codes([new_roll]) if new_roll.get("can_roll_on_rares") else None,
            "stat_rows": comparison_rows(old_roll, new_roll, "settings"),
            "property_rows": comparison_rows(old_roll, new_roll, "properties"),
        })
    return cards


def _affix_roll_pairs(old, new):
    if len(old) <= 1 and len(new) <= 1:
        return [(old[0] if old else {}, new[0] if new else {})]

    # Match exact copies first, then use the strongest shared tier metadata.
    # Source order only breaks ties between otherwise equivalent candidates.
    candidates = sorted(
        (-score, old_index, new_index)
        for old_index, old_roll in enumerate(old)
        for new_index, new_roll in enumerate(new)
        if (score := _affix_tier_match(old_roll, new_roll))
    )
    matches = {}
    used_old = set()
    for _, old_index, new_index in candidates:
        if old_index not in used_old and new_index not in matches:
            matches[new_index] = old[old_index]
            used_old.add(old_index)
    pairs = [(matches.get(index, {}), roll) for index, roll in enumerate(new)]
    pairs.extend((roll, {}) for index, roll in enumerate(old) if index not in used_old)

    return pairs


def item_diff_status(entry: Dict[str, Any], old_entry: Optional[Dict[str, Any]]) -> str:
    if old_entry is None:
        return "added"
    if entries_match(entry, old_entry):
        return "unchanged"
    return "modified"


def _has_structured_prop(prop: Dict[str, Any]) -> bool:
    return any(key in prop for key in ("min_val", "max_val", "numeric_values", "parameter_key"))


def _prop_match_param(prop: Dict[str, Any]) -> str:
    if "parameter_key" in prop:
        return str(prop.get("parameter_key") or "").strip().lower()
    return str(prop.get("param", "")).strip()


def _property_signature(prop: Dict[str, Any]) -> Tuple[Any, ...]:
    return ItemPropertySignature.build(prop)


def _raw_sequence(raw_row: Dict[str, Any], prefix: str, count: int) -> Tuple[bool, List[str]]:
    has_cols = any(f"{prefix}{i}" in raw_row for i in range(1, count + 1))
    values = [
        str(raw_row.get(f"{prefix}{i}", "")).strip().lower()
        for i in range(1, count + 1)
        if str(raw_row.get(f"{prefix}{i}", "")).strip() not in ("", "xxx")
    ]
    return has_cols, values


def _is_runeword_entry(entry: Dict[str, Any]) -> bool:
    raw = entry.get("raw_row") or {}
    return (
        "runes" in entry
        or "base_items" in entry
        or "Rune1" in raw
        or "itype1" in raw
    )


def _entry_property_signatures(
    entry: Dict[str, Any],
) -> Tuple[Tuple[Tuple[Any, ...], ...], Tuple[Tuple[Any, Tuple[Tuple[Any, ...], ...]], ...]]:
    main = tuple(_property_signature(prop) for prop in entry.get("properties", []))
    partial = tuple(
        (
            ("partner", str(group.get("partner_id", "")).strip().lower())
            if group.get("partner_id")
            else int(group.get("count", 0) or 0),
            tuple(_property_signature(prop) for prop in group.get("properties", [])),
        )
        for group in (entry.get("partial_set_properties") or [])
    )
    return main, partial


def _entry_rune_property_signatures(entry: Dict[str, Any]) -> Tuple[Tuple[str, Tuple[Any, ...]], ...]:
    signatures = []
    for rune_entry in entry.get("rune_properties", []) or []:
        socket_group = str(rune_entry.get("socket_group") or "").strip().lower()
        for prop in rune_entry.get("properties", []) or []:
            if not str(prop.get("resolved_text", "")).strip():
                continue
            signatures.append((socket_group, _property_signature(prop)))
    return tuple(sorted(signatures))


def entries_match(entry: Dict[str, Any], old_entry: Dict[str, Any]) -> bool:
    raw_new = entry.get("raw_row") or {}
    raw_old = old_entry.get("raw_row") or {}
    is_runeword = _is_runeword_entry(entry) or _is_runeword_entry(old_entry)
    if is_runeword:
        new_has_runes, new_runes = _raw_sequence(raw_new, "Rune", 6)
        old_has_runes, old_runes = _raw_sequence(raw_old, "Rune", 6)
        if new_has_runes and old_has_runes:
            if new_runes != old_runes:
                return False
        elif entry.get("runes", []) != old_entry.get("runes", []):
            return False

        new_has_types, new_types = _raw_sequence(raw_new, "itype", 6)
        old_has_types, old_types = _raw_sequence(raw_old, "itype", 6)
        if new_has_types and old_has_types:
            if new_types != old_types:
                return False
        elif entry.get("base_items", []) != old_entry.get("base_items", []):
            return False

        new_lvl = str(entry.get("required_level") if "required_level" in entry else entry.get("lvl_req", "")).strip()
        old_lvl = str(old_entry.get("required_level") if "required_level" in old_entry else old_entry.get("lvl_req", "")).strip()
        if new_lvl != old_lvl:
            return False
    else:
        new_code = str(raw_new.get("code") or raw_new.get("item") or "").strip().lower()
        old_code = str(raw_old.get("code") or raw_old.get("item") or "").strip().lower()
        if new_code and old_code:
            if new_code != old_code:
                return False
            new_lvl = str(raw_new.get("lvl req") if "lvl req" in raw_new else entry.get("lvl_req", "")).strip()
            old_lvl = str(raw_old.get("lvl req") if "lvl req" in raw_old else old_entry.get("lvl_req", "")).strip()
            if new_lvl != old_lvl:
                return False
            new_set = str(raw_new.get("set", "")).strip().lower()
            old_set = str(raw_old.get("set", "")).strip().lower()
            if (new_set or old_set) and new_set != old_set:
                return False
        else:
            keys = ["base_item", "item_type", "lvl_req"]
            if any(str(entry.get(key, "")) != str(old_entry.get(key, "")) for key in keys):
                return False

    if _entry_property_signatures(entry) != _entry_property_signatures(old_entry):
        return False
    if is_runeword and _entry_rune_property_signatures(entry) != _entry_rune_property_signatures(old_entry):
        return False
    return True


def property_texts(entry: Dict[str, Any]) -> List[str]:
    return [str(prop.get("resolved_text", "")) for prop in entry.get("properties", [])]


def _partial_suffix(t, key: str, fallback: str, **kwargs: Any) -> str:
    if t is None:
        return fallback
    try:
        return t(key, **kwargs)
    except Exception:
        return fallback


def property_occurrence_map(entry: Dict[str, Any], t=None) -> Dict[Tuple[str, str, int], str]:
    occurrences: Dict[Tuple[str, str], int] = {}
    values: Dict[Tuple[str, str, int], str] = {}

    for prop in entry.get("properties", []):
        code = str(prop.get("code", "")).strip() or "unknown"
        param = _prop_match_param(prop)
        base_key = (code, param)
        occurrences[base_key] = occurrences.get(base_key, 0) + 1
        values[(code, param, occurrences[base_key])] = str(prop.get("resolved_text", "")).strip()

    for partial in entry.get("partial_set_properties", []) or []:
        count = partial.get("count", 0)
        partner_id = str(partial.get("partner_id") or "").strip()
        partner_name = str(partial.get("partner_name") or partner_id).strip()
        for prop in partial.get("properties", []):
            code = str(prop.get("code", "")).strip() or "unknown"
            param = _prop_match_param(prop)
            if partner_id:
                code_key = f"partial-item-{slugify(partner_id)}-{code}"
                suffix_text = _partial_suffix(t, "items.with_partner", f"(With {partner_name})", partner=partner_name)
            else:
                code_key = f"partial-{count}-{code}"
                suffix_text = _partial_suffix(t, "items.with_items", f"(With {count} Items)", count=count)
            base_key = (code_key, param)
            occurrences[base_key] = occurrences.get(base_key, 0) + 1
            resolved = str(prop.get("resolved_text", "")).strip()
            values[(code_key, param, occurrences[base_key])] = f"{resolved} {suffix_text}"

    return values


def _property_signature_occurrence_map(entry: Dict[str, Any]) -> Dict[Tuple[str, str, int], Tuple[Tuple[Any, ...], Tuple[Any, ...]]]:
    occurrences: Dict[Tuple[str, str], int] = {}
    signatures: Dict[Tuple[str, str, int], Tuple[Tuple[Any, ...], Tuple[Any, ...]]] = {}

    for prop in entry.get("properties", []):
        code = str(prop.get("code", "")).strip() or "unknown"
        param = _prop_match_param(prop)
        base_key = (code, param)
        occurrences[base_key] = occurrences.get(base_key, 0) + 1
        signatures[(code, param, occurrences[base_key])] = (("main",), _property_signature(prop))

    for partial in entry.get("partial_set_properties", []) or []:
        count = partial.get("count", 0)
        partner_id = str(partial.get("partner_id") or "").strip()
        for prop in partial.get("properties", []):
            code = str(prop.get("code", "")).strip() or "unknown"
            param = _prop_match_param(prop)
            if partner_id:
                code_key = f"partial-item-{slugify(partner_id)}-{code}"
                scope_key: Tuple[Any, ...] = ("partial-item", partner_id.lower())
            else:
                code_key = f"partial-{count}-{code}"
                scope_key = ("partial", int(count or 0))
            base_key = (code_key, param)
            occurrences[base_key] = occurrences.get(base_key, 0) + 1
            signatures[(code_key, param, occurrences[base_key])] = (scope_key, _property_signature(prop))

    return signatures


def rune_property_occurrence_map(entry: Dict[str, Any]) -> Dict[Tuple[str, str, int], str]:
    occurrences: Dict[Tuple[str, str], int] = {}
    values: Dict[Tuple[str, str, int], str] = {}
    for rune_entry in entry.get("rune_properties", []):
        socket_group = str(rune_entry.get("socket_group") or "").strip().lower()
        slot_label = str(rune_entry.get("slot_label") or "").strip()
        for prop in rune_entry.get("properties", []):
            code = str(prop.get("code", "")).strip() or "unknown"
            param = _prop_match_param(prop)
            text = str(prop.get("resolved_text", "")).strip()
            if not text:
                continue
            code_key = f"{socket_group}:{code}" if socket_group else code
            display_text = f"{slot_label}: {text}" if socket_group and slot_label else text
            base_key = (code_key, param)
            occurrences[base_key] = occurrences.get(base_key, 0) + 1
            values[(code_key, param, occurrences[base_key])] = display_text
    return values


def _rune_property_signature_occurrence_map(entry: Dict[str, Any]) -> Dict[Tuple[str, str, int], Tuple[Any, ...]]:
    occurrences: Dict[Tuple[str, str], int] = {}
    signatures: Dict[Tuple[str, str, int], Tuple[Any, ...]] = {}
    for rune_entry in entry.get("rune_properties", []):
        socket_group = str(rune_entry.get("socket_group") or "").strip().lower()
        for prop in rune_entry.get("properties", []):
            code = str(prop.get("code", "")).strip() or "unknown"
            param = _prop_match_param(prop)
            text = str(prop.get("resolved_text", "")).strip()
            if not text:
                continue
            code_key = f"{socket_group}:{code}" if socket_group else code
            base_key = (code_key, param)
            occurrences[base_key] = occurrences.get(base_key, 0) + 1
            signatures[(code_key, param, occurrences[base_key])] = _property_signature(prop)
    return signatures


def rune_property_comparison_rows(
    entry: Dict[str, Any],
    old_entry: Optional[Dict[str, Any]],
) -> List[Dict[str, str]]:
    old_rune = rune_property_occurrence_map(old_entry or {})
    new_rune = rune_property_occurrence_map(entry)
    old_sigs = _rune_property_signature_occurrence_map(old_entry or {})
    new_sigs = _rune_property_signature_occurrence_map(entry)

    def _row_status(key: Tuple[str, str, int]) -> str:
        old_v = old_rune.get(key, "")
        new_v = new_rune.get(key, "")
        if old_v and new_v:
            old_sig = old_sigs.get(key)
            new_sig = new_sigs.get(key)
            if old_sig is not None and new_sig is not None and old_sig[0] == "struct" and new_sig[0] == "struct":
                return "changed" if old_sig != new_sig else "same"
            return "changed" if old_v != new_v else "same"
        return "added" if new_v else "removed" if old_v else "same"

    keys = list(new_rune.keys()) + [k for k in old_rune if k not in new_rune]
    return [
        {"old": old_rune.get(k, ""), "new": new_rune.get(k, ""), "status": _row_status(k)}
        for k in keys
    ]


def comparison_property_label(
    old_value: str, new_value: str, code: str, occurrence: int
) -> str:
    # Resolved text already contains the stat name (e.g. '+10 to Strength'),
    # so a separate label would be redundant.
    return ""


def comparison_stat_row_entries(
    entry: Dict[str, Any],
    family: str,
    old_entry: Optional[Dict[str, Any]],
) -> List[Dict[str, str]]:
    def get_val(item: Optional[Dict[str, Any]], key: str, subkey: Optional[str] = None) -> str:
        if not item:
            return ""
        if subkey:
            return str(item.get("raw_row", {}).get(subkey, ""))
        return str(item.get(key, ""))

    def row_entry(key: str, label: str, old_val: str, new_val: str, canonical_same: Optional[bool] = None) -> Dict[str, str]:
        if new_val and not old_val:
            status = "added"
        elif old_val and not new_val:
            status = "changed"
        elif canonical_same is not None:
            status = "same" if canonical_same else "changed"
        else:
            status = "same" if old_val == new_val else "changed"
        return {"key": key, "label": label, "old": old_val, "new": new_val, "status": status}

    raw_new = entry.get("raw_row") or {}
    raw_old = (old_entry or {}).get("raw_row") or {}

    if family == "runeword":
        new_has_runes, new_runes = _raw_sequence(raw_new, "Rune", 6)
        old_has_runes, old_runes = _raw_sequence(raw_old, "Rune", 6)
        runes_same = (new_runes == old_runes) if (old_entry and new_has_runes and old_has_runes) else None

        new_has_types, new_types = _raw_sequence(raw_new, "itype", 6)
        old_has_types, old_types = _raw_sequence(raw_old, "itype", 6)
        types_same = (new_types == old_types) if (old_entry and new_has_types and old_has_types) else None

        return [
            row_entry(
                "runes",
                "Runes",
                " + ".join(old_entry.get("runes", [])) if old_entry else "",
                " + ".join(entry.get("runes", [])),
                canonical_same=runes_same,
            ),
            row_entry(
                "base_items",
                "Base Items",
                ", ".join(old_entry.get("base_items", [])) if old_entry else "",
                ", ".join(entry.get("base_items", [])),
                canonical_same=types_same,
            ),
            row_entry(
                "required_level",
                "Required Level",
                get_val(old_entry, "required_level"),
                get_val(entry, "required_level"),
            ),
        ]

    code_col = "code" if family == "unique" else "item"
    new_code = str(raw_new.get(code_col, "") or raw_new.get("code", "") or raw_new.get("item", "")).strip().lower()
    old_code = str(raw_old.get(code_col, "") or raw_old.get("code", "") or raw_old.get("item", "")).strip().lower()
    base_same = (new_code == old_code) if (old_entry and new_code and old_code) else None

    old_base_text = get_val(old_entry, "base_item")
    new_base_text = get_val(entry, "base_item")
    old_type_text = get_val(old_entry, "item_type")
    new_type_text = get_val(entry, "item_type")
    new_type_code = str(entry.get("item_type_code", "")).strip().lower()
    old_type_code = str((old_entry or {}).get("item_type_code", "")).strip().lower()
    if base_same is True:
        type_same = True
    elif old_entry and new_type_code and old_type_code:
        type_same = (new_type_code == old_type_code)
    elif old_entry:
        type_same = (old_type_text == new_type_text)
    else:
        type_same = None

    fields: List[Dict[str, str]] = [
        row_entry("base_item", "Base Item", old_base_text, new_base_text, canonical_same=base_same),
        row_entry("item_type", "Item Type", old_type_text, new_type_text, canonical_same=type_same),
        row_entry("level_req", "Level Requirement", get_val(old_entry, "lvl_req"), get_val(entry, "lvl_req")),
    ]
    if family == "set":
        old_set = get_val(old_entry, "set_name") or get_val(old_entry, "raw_row", "set")
        new_set = get_val(entry, "set_name") or get_val(entry, "raw_row", "set")
        new_set_id = str(raw_new.get("set", "")).strip().lower()
        old_set_id = str(raw_old.get("set", "")).strip().lower()
        set_same = (new_set_id == old_set_id) if (old_entry and new_set_id and old_set_id) else None
        fields.append(row_entry("set", "Set", old_set, new_set, canonical_same=set_same))
    return fields


def comparison_stat_rows(
    entry: Dict[str, Any],
    family: str,
    old_entry: Optional[Dict[str, Any]],
) -> List[Tuple[str, str, str]]:
    return [
        (row["label"], row["old"], row["new"])
        for row in comparison_stat_row_entries(entry, family, old_entry)
    ]


def runeword_compare_rows(
    entry: Dict[str, Any],
    old_entry: Optional[Dict[str, Any]],
    t=None,
) -> List[Dict[str, str]]:
    old_props = property_occurrence_map(old_entry or {}, t=t)
    new_props = property_occurrence_map(entry, t=t)
    old_sigs = _property_signature_occurrence_map(old_entry or {})
    new_sigs = _property_signature_occurrence_map(entry)
    keys = list(new_props.keys()) + [k for k in old_props if k not in new_props]

    def _status(
        old_v: str,
        new_v: str,
        old_sig: Optional[Tuple[Any, ...]] = None,
        new_sig: Optional[Tuple[Any, ...]] = None,
    ) -> str:
        if old_v and new_v:
            if old_sig is not None and new_sig is not None:
                inner_old = old_sig[1] if len(old_sig) == 2 and isinstance(old_sig[1], tuple) else old_sig
                inner_new = new_sig[1] if len(new_sig) == 2 and isinstance(new_sig[1], tuple) else new_sig
                if inner_old and inner_new and inner_old[0] == "struct" and inner_new[0] == "struct":
                    return "changed" if old_sig != new_sig else "same"
            return "changed" if old_v != new_v else "same"
        return "added" if new_v else "removed" if old_v else "same"

    rows: List[Dict[str, str]] = [
        {
            "old": old_props.get(k, ""),
            "new": new_props.get(k, ""),
            "status": _status(old_props.get(k, ""), new_props.get(k, ""), old_sigs.get(k), new_sigs.get(k)),
        }
        for k in keys
    ]

    rune_rows = rune_property_comparison_rows(entry, old_entry)
    if rune_rows:
        rows.append({"old": "", "new": "", "status": "separator"})
        rows.extend(rune_rows)
    return rows


def comparison_summary_context(comparison: Dict[str, Any]) -> Dict[str, Any]:
    summary: Dict[str, Any] = {"added": [], "removed": [], "changed": []}
    for row in comparison.get("rows", []):
        label = str(row.get("label", ""))
        old_value = str(row.get("old", ""))
        new_value = str(row.get("new", ""))
        status = row.get("status", "")
        if status == "added" and new_value:
            summary["added"].append({"label": label, "value": new_value})
        elif status == "removed" and old_value:
            summary["removed"].append({"label": label, "value": old_value})
        elif status == "changed":
            summary["changed"].append({"label": label, "old": old_value, "new": new_value})
    summary["has_changes"] = any(summary[key] for key in ("added", "removed", "changed"))
    return summary


def item_comparison_context(
    entry: Dict[str, Any],
    family: str,
    old_entry: Optional[Dict[str, Any]],
    t=None,
) -> Dict[str, Any]:
    stat_rows = comparison_stat_row_entries(entry, family, old_entry)

    property_rows = []
    old_props = property_occurrence_map(old_entry or {}, t=t)
    new_props = property_occurrence_map(entry, t=t)
    old_sigs = _property_signature_occurrence_map(old_entry or {})
    new_sigs = _property_signature_occurrence_map(entry)
    all_keys = list(new_props.keys()) + [k for k in old_props if k not in new_props]
    for key in all_keys:
        old_val = old_props.get(key, "")
        new_val = new_props.get(key, "")
        if old_val and new_val:
            old_sig = old_sigs.get(key)
            new_sig = new_sigs.get(key)
            if old_sig is not None and new_sig is not None and old_sig[1][0] == "struct" and new_sig[1][0] == "struct":
                status = "changed" if old_sig != new_sig else "same"
            else:
                status = "changed" if old_val != new_val else "same"
        elif new_val:
            status = "added"
        elif old_val:
            status = "removed"
        else:
            status = "same"
        property_rows.append({
            "label": comparison_property_label(old_val, new_val, key[0], key[2]),
            "old": old_val,
            "new": new_val,
            "status": status,
        })

    rune_property_rows = rune_property_comparison_rows(entry, old_entry) if family == "runeword" else []
    diff_candidates = stat_rows + property_rows + rune_property_rows
    has_changes = any(r["status"] != "same" for r in diff_candidates)
    context: Dict[str, Any] = {
        "state": "added" if not old_entry else "modified" if has_changes else "unchanged",
        "stat_rows": stat_rows,
        "property_rows": property_rows,
        "rows": [r for r in diff_candidates if r["status"] != "same"],
    }
    if family == "runeword":
        context["rune_property_rows"] = rune_property_rows
    return context


def base_item_comparison_context(
    item: Dict[str, Any],
    old_item: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    stat_rows: List[Dict[str, Any]] = []

    def range_text(row: Optional[Dict[str, Any]], min_key: str, max_key: str) -> str:
        if not row:
            return ""
        min_v = row.get(min_key)
        max_v = row.get(max_key)
        if min_v is None or max_v is None or (int(min_v) == 0 and int(max_v) == 0):
            return ""
        return f"{min_v}-{max_v}"

    def add_stat(stat_key: str, label: str, old_v: str, new_v: str) -> None:
        if not old_v and not new_v:
            return
        status = "same" if old_v == new_v else "added" if not old_v else "removed" if not new_v else "changed"
        stat_rows.append({"key": stat_key, "label": label, "old": old_v, "new": new_v, "status": status})

    add_stat("defense", "Def", range_text(old_item, "defense_min", "defense_max"), range_text(item, "defense_min", "defense_max"))
    damage_kind = str(item.get("damage_kind") or (old_item or {}).get("damage_kind") or "").strip().lower()
    if not damage_kind:
        is_armor_like = item.get("defense_min") is not None or (old_item is not None and old_item.get("defense_min") is not None)
        type_codes = set(item.get("type_codes") or (old_item or {}).get("type_codes") or ())
        if is_armor_like:
            if type_codes & {"shld", "shie", "ashd"}:
                damage_kind = "smite"
            elif "boot" in type_codes:
                damage_kind = "kick"
    primary_damage_key, primary_damage_label = {
        "smite": ("smite_damage", "Smite Damage"),
        "kick": ("kick_damage", "Kick Damage"),
    }.get(damage_kind, ("one_hand_damage", "One-Hand Damage"))
    has_damage = False
    for stat_key, label, min_key, max_key in [
        (primary_damage_key, primary_damage_label, "damage_min", "damage_max"),
        ("two_hand_damage", "Two-Hand Damage", "two_hand_damage_min", "two_hand_damage_max"),
        ("throw_damage", "Throwing Damage", "throw_damage_min", "throw_damage_max"),
    ]:
        old_damage = range_text(old_item, min_key, max_key)
        new_damage = range_text(item, min_key, max_key)
        if min_key == "damage_min":
            if old_item and old_item.get("two_handed_only"):
                old_damage = ""
            if item.get("two_handed_only"):
                new_damage = ""
        add_stat(stat_key, label, old_damage, new_damage)
        has_damage = has_damage or bool(old_damage or new_damage)

    for stat_key, label, key in [
        ("level", "Base Lvl", "level"),
        ("level_req", "Req Lvl", "level_req"),
        ("str_req", "Str", "str_req"),
        ("dex_req", "Dex", "dex_req"),
        ("max_sockets", "Max Sockets", "sockets"),
    ]:
        add_stat(stat_key, label, str(old_item.get(key, "")) if old_item else "", str(item.get(key, "")))

    old_block = int(old_item.get("block", 0)) if old_item else 0
    new_block = int(item.get("block", 0))
    if old_block or new_block:
        add_stat("block", "Block", str(old_block) if old_item else "", str(new_block))

    if has_damage and item.get("defense_min") is None:
        old_speed = str(old_item.get("speed", "")) if old_item else ""
        add_stat("speed", "WSM", old_speed, str(item.get("speed", "")))

    property_rows: List[Dict[str, Any]] = []

    def add_prop_group(prop_key: str, label: str, old_list: List[str], new_list: List[str]) -> None:
        for i in range(max(len(old_list), len(new_list))):
            o = old_list[i] if i < len(old_list) else ""
            n = new_list[i] if i < len(new_list) else ""
            status = "same" if o == n else "added" if n and not o else "removed" if o and not n else "changed"
            property_rows.append({"key": prop_key, "label": label if i == 0 else "", "old": o, "new": n, "status": status})

    add_prop_group("inherent", "Inherent", old_item.get("inherent_stats", []) if old_item else [], item.get("inherent_stats", []))
    add_prop_group("auto_prefix", "Auto Prefix", old_item.get("auto_prefix_summary", []) if old_item else [], item.get("auto_prefix_summary", []))
    add_prop_group("superior_bonuses", "Superior Bonuses", old_item.get("quality_bonus_summary", []) if old_item else [], item.get("quality_bonus_summary", []))

    has_changes = any(r["status"] != "same" for r in stat_rows + property_rows)
    return {
        "state": "added" if not old_item else "modified" if has_changes else "unchanged",
        "stat_rows": stat_rows,
        "property_rows": property_rows,
    }


def gem_rune_comparison_context(
    item: Dict[str, Any],
    old_item: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    stat_rows = []
    for label, key in [("Level", "level"), ("Level Requirement", "level_req"), ("Cost", "cost")]:
        old_val = str(old_item.get(key, "")) if old_item else ""
        new_val = str(item.get(key, ""))
        status = "added" if new_val and not old_val else "same" if old_val == new_val else "changed"
        stat_rows.append({"key": key, "label": label, "old": old_val, "new": new_val, "status": status})

    has_canonical_slots = "socket_effects_by_slot" in item or (old_item is not None and "socket_effects_by_slot" in old_item)
    socket_rows = []
    if has_canonical_slots:
        old_slots = (old_item or {}).get("socket_effects_by_slot", {})
        new_slots = item.get("socket_effects_by_slot", {})
        slot_labels = item.get("socket_slot_labels") or (old_item or {}).get("socket_slot_labels") or {}
        default_labels = {"weapon": "Weapons", "helm": "Armor/Helms", "shield": "Shields"}
        for slot_key in ("weapon", "helm", "shield"):
            old_eff = "; ".join(old_slots.get(slot_key, []))
            new_eff = "; ".join(new_slots.get(slot_key, []))
            status = "added" if new_eff and not old_eff else "same" if old_eff == new_eff else "changed"
            socket_rows.append({
                "key": slot_key,
                "label": slot_labels.get(slot_key, default_labels[slot_key]),
                "old": old_eff,
                "new": new_eff,
                "status": status,
            })
    else:
        old_effects = old_item.get("socket_effects", {}) if old_item else {}
        new_effects = item.get("socket_effects", {})
        for slot_key, slot in [("weapon", "Weapon"), ("helm", "Armor/Helm"), ("shield", "Shield")]:
            old_eff = "; ".join(old_effects.get(slot, []))
            new_eff = "; ".join(new_effects.get(slot, []))
            status = "added" if new_eff and not old_eff else "same" if old_eff == new_eff else "changed"
            socket_rows.append({"key": slot_key, "label": slot, "old": old_eff, "new": new_eff, "status": status})

    has_changes = any(r["status"] != "same" for r in stat_rows + socket_rows)
    return {
        "state": "added" if not old_item else "modified" if has_changes else "unchanged",
        "stat_rows": stat_rows,
        "property_rows": socket_rows,
    }


def set_bonus_comparison(
    set_name: str,
    bk_row: Dict[str, str],
    rt_row: Dict[str, str],
    resolver_bk: PropertyResolverService,
    resolver_rt: PropertyResolverService,
) -> List[Dict[str, Any]]:
    bonus_rows: List[Dict[str, Any]] = []

    def _resolve_tier(
        resolver: PropertyResolverService,
        row: Dict[str, str],
        slot_defs: List[Tuple[str, str, str, str]],
    ) -> List[Dict[str, Any]]:
        raw = [
            (row.get(ck, "").strip(), row.get(pk, ""), row.get(mnk, ""), row.get(mxk, ""))
            for ck, pk, mnk, mxk in slot_defs
        ]
        props: List[Dict[str, Any]] = []
        for code, param, min_v, max_v in collapse_raw_properties(raw, preserve_slots=False):
            clean_code = str(code or "").strip()
            if not clean_code or clean_code.lower() == "xxx":
                continue
            prop = resolver.resolve_property(clean_code, param, min_v, max_v)
            if str(prop.get("resolved_text", "")).strip():
                props.append(prop)
        return props

    def _tier_match_key(prop: Dict[str, Any]) -> Tuple[str, str]:
        code = str(prop.get("canonical_code") or prop.get("code") or "").strip().lower()
        return property_identity(code, _prop_match_param(prop).lower())

    def _align_props(rt_props: List[Dict[str, Any]], bk_props: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        rt_sigs = [_property_signature(prop) for prop in rt_props]
        bk_sigs = [_property_signature(prop) for prop in bk_props]
        rt_keys = [_tier_match_key(prop) for prop in rt_props]
        bk_keys = [_tier_match_key(prop) for prop in bk_props]
        matched_rt: Dict[int, int] = {}
        used_rt: set[int] = set()

        for b_idx, b_prop in enumerate(bk_props):
            b_sig = bk_sigs[b_idx]
            b_txt = str(b_prop.get("resolved_text", "")).strip()
            for r_idx, r_prop in enumerate(rt_props):
                if r_idx in used_rt:
                    continue
                if rt_sigs[r_idx] == b_sig or (b_txt and b_txt == str(r_prop.get("resolved_text", "")).strip()):
                    matched_rt[b_idx] = r_idx
                    used_rt.add(r_idx)
                    break

        for b_idx in range(len(bk_props)):
            if b_idx in matched_rt:
                continue
            b_key = bk_keys[b_idx]
            if not b_key[0]:
                continue
            for r_idx in range(len(rt_props)):
                if r_idx in used_rt:
                    continue
                if rt_keys[r_idx] == b_key:
                    matched_rt[b_idx] = r_idx
                    used_rt.add(r_idx)
                    break

        aligned: List[Dict[str, Any]] = []
        for b_idx, b_prop in enumerate(bk_props):
            n_val = str(b_prop.get("resolved_text", "")).strip()
            if b_idx in matched_rt:
                r_idx = matched_rt[b_idx]
                r_prop = rt_props[r_idx]
                o_val = str(r_prop.get("resolved_text", "")).strip()
                if _has_structured_prop(r_prop) and _has_structured_prop(b_prop):
                    row_status = "same" if rt_sigs[r_idx] == bk_sigs[b_idx] else "changed"
                else:
                    row_status = "same" if o_val == n_val else "changed"
                aligned.append({"label": "", "old": o_val, "new": n_val, "status": row_status, "is_separator": False})
            elif n_val:
                aligned.append({"label": "", "old": "", "new": n_val, "status": "added", "is_separator": False})

        for r_idx, r_prop in enumerate(rt_props):
            if r_idx not in used_rt:
                o_val = str(r_prop.get("resolved_text", "")).strip()
                if o_val:
                    aligned.append({"label": "", "old": o_val, "new": "", "status": "removed", "is_separator": False})
        return aligned

    for count in range(2, 6):
        slot_defs = [(f"PCode{count}{s}", f"PParam{count}{s}", f"PMin{count}{s}", f"PMax{count}{s}") for s in ("a", "b")]
        aligned_tier = _align_props(_resolve_tier(resolver_rt, rt_row, slot_defs), _resolve_tier(resolver_bk, bk_row, slot_defs))
        if aligned_tier:
            bonus_rows.append({
                "label": f"{count} Pieces",
                "old": "",
                "new": "",
                "status": "same",
                "is_separator": True,
                "bonus_count": count,
            })
            bonus_rows.extend(aligned_tier)

    full_defs = [(f"FCode{i}", f"FParam{i}", f"FMin{i}", f"FMax{i}") for i in range(1, 9)]
    aligned_full = _align_props(_resolve_tier(resolver_rt, rt_row, full_defs), _resolve_tier(resolver_bk, bk_row, full_defs))
    if aligned_full:
        bonus_rows.append({
            "label": "Full Set",
            "old": "",
            "new": "",
            "status": "same",
            "is_separator": True,
            "is_full_set": True,
        })
        bonus_rows.extend(aligned_full)

    return bonus_rows

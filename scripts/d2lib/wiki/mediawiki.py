from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List

from d2lib.wiki.publication import WikiPageDTO, WikiSiteDTO
from d2lib.wiki.routes import WikiRoutes


class MediaWikiRenderer:
    """Renders shared wiki page DTOs as deterministic MediaWiki wikitext."""

    def render_page(self, page: WikiPageDTO, site: WikiSiteDTO) -> str:
        kind = page["kind"]
        payload = page["payload"]
        title = self.page_title(page)
        lines = [f"= {self._text(title)} =", ""]

        render_method = getattr(self, f"_render_{kind}", None)
        if render_method:
            lines.extend(render_method(payload, site))
        else:
            lines.extend(self._render_generic(payload))

        sources = page.get("source_files", [])
        if sources:
            lines.extend(["", "== Sources ==", *[f"* <code>{self._text(source)}</code>" for source in sources]])
        return "\n".join(lines).rstrip() + "\n"

    def page_title(self, page: WikiPageDTO) -> str:
        page_payload = page["payload"].get("page")
        if isinstance(page_payload, dict) and page_payload.get("title"):
            return str(page_payload["title"])
        return str(page["title"]).split("|", 1)[0].strip()

    def output_path_for_page(self, page: WikiPageDTO) -> str:
        route = WikiRoutes.route_from_output_path(page["output_path"]).strip("/") or "home"
        safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", route.replace("/", "__")).strip("_") or "home"
        return f"{safe}.wiki"

    def should_publish_page(self, page: WikiPageDTO) -> bool:
        return page["kind"] != "item"

    def manifest_entry(self, page: WikiPageDTO) -> Dict[str, Any]:
        return {
            "title": self.page_title(page),
            "route": WikiRoutes.route_from_output_path(page["output_path"]),
            "html_path": page["output_path"],
            "mediawiki_path": self.output_path_for_page(page),
            "category": page["category"],
            "sources": page["source_files"],
        }

    def _render_bases_index(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("bases_data"):
            return self._render_bases_from_json(
                payload["bases_data"].get("families", []),
                payload.get("bases_strings") or {},
            )
        lines = []
        for family in payload.get("families", []):
            lines.extend([f"== {self._text(family.get('name'))} ==", self._text(family.get("summary")), ""])
            rows = [
                [
                    item.get("name", ""),
                    item.get("type", ""),
                    item.get("tier", ""),
                    item.get("level_req", ""),
                    item.get("sockets", ""),
                    item.get("speed", "") if item.get("defense_min") is None else "",
                ]
                for item in family.get("members", [])
            ]
            lines.extend(self._table(["Item", "Type", "Tier", "Req Lvl", "Sockets", "WSM"], rows))
            lines.append("")
        return lines

    def _render_bases_from_json(self, families: List[Dict[str, Any]], strings: Dict[str, str]) -> List[str]:
        lines: List[str] = []
        for family in families:
            fam_name = strings.get(family.get("name_key", ""), family.get("fallback_name", family.get("head_code", "")))
            group_label = strings.get(f"group.{family.get('group_key', '')}", str(family.get("group_key", "")).title())
            members = family.get("members", [])
            tier_names = " / ".join(
                strings.get(m.get("name_key", ""), m.get("fallback_name", m.get("code", "")))
                for m in members
            )
            max_sockets = int(family.get("max_sockets") or 0)
            summary = f"{tier_names}. {group_label}; up to {max_sockets} socket{'s' if max_sockets != 1 else ''}."
            lines.extend([f"== {self._text(fam_name)} ==", self._text(summary), ""])
            rows = [
                [
                    strings.get(item.get("name_key", ""), item.get("fallback_name", item.get("code", ""))),
                    strings.get(f"type.{str(item.get('type_code', '')).lower()}", item.get("type_code", "")),
                    strings.get(f"tier.{item.get('tier_key', '')}", str(item.get("tier_key", "")).title()),
                    item.get("level_req", ""),
                    item.get("sockets", ""),
                    item.get("speed", "") if item.get("defense_min") is None else "",
                ]
                for item in members
            ]
            lines.extend(self._table(["Item", "Type", "Tier", "Req Lvl", "Sockets", "WSM"], rows))
            lines.append("")
        return lines

    def _render_misc_index(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("misc_groups_data"):
            return self._render_misc_groups_from_json(
                payload["misc_groups_data"].get("groups", []),
                payload.get("misc_strings") or {},
            )
        return self._render_misc_groups(payload.get("groups", []))

    def _render_gems_runes_index(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("misc_groups_data"):
            return self._render_misc_groups_from_json(
                payload["misc_groups_data"].get("groups", []),
                payload.get("misc_strings") or {},
            )
        return self._render_misc_groups(payload.get("groups", []))

    def _render_misc_groups_from_json(self, groups: List[Dict[str, Any]], strings: Dict[str, str]) -> List[str]:
        lines = []
        for group in groups:
            cat_key = group.get("category_key", "")
            cat_title = strings.get(f"cat.label.{cat_key}", cat_key)
            lines.extend([f"== {self._text(cat_title)} ==", self._text(group.get("summary_fallback")), ""])
            rows = []
            for item in group.get("members", []):
                stack = f"Max {item.get('max_stack')}" if item.get("stackable") else ""
                name = strings.get(item.get("name_key", ""), item.get("fallback_name", item.get("code", "")))
                desc = strings.get(item.get("desc_key", ""), "") if item.get("desc_key") else ""
                rows.append([name, item.get("code", ""), item.get("level", ""), item.get("level_req", ""), stack, desc])
            lines.extend(self._table(["Item", "Code", "Level", "Req Lvl", "Stack", "Description"], rows))
            lines.append("")
        return lines

    def _render_misc_groups(self, groups: List[Dict[str, Any]]) -> List[str]:
        lines = []
        for group in groups:
            lines.extend([f"== {self._text(group.get('category'))} ==", self._text(group.get("summary")), ""])
            rows = []
            for item in group.get("members", []):
                stack = f"Max {item.get('max_stack')}" if item.get("stackable") else ""
                rows.append([item.get("name", ""), item.get("code", ""), item.get("level", ""), item.get("level_req", ""), stack, item.get("description", "")])
            lines.extend(self._table(["Item", "Code", "Level", "Req Lvl", "Stack", "Description"], rows))
            lines.append("")
        return lines

    def _render_recipes_crafting(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        return self._render_recipe_sections(payload.get("page", {}).get("sections", []))

    def _render_affix_functions(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        page = payload["page"]
        lines = [self._text(page["description"]), ""]
        for group in page["sections"]:
            lines.append(f"== {self._text(group['title'])} ==")
            rows = [
                [
                    row["level"] or "—",
                    " · ".join(row["roll_ranges"]),
                    f"{row['name']} · {row['kind']}",
                    " · ".join(part for part in (
                        ", ".join(row["item_types"].values()),
                        "Magic and Rare items" if row["can_roll_on_rares"] else "Magic items only",
                        ", ".join(row["excludes"]),
                    ) if part),
                ]
                for row in group["rows"]
            ]
            lines.extend(self._table(["Affix level", "Roll range", "Affix", "Item types"], rows))
            lines.append("")
        return lines

    def _render_recipes_corruptions(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        page = payload.get("page", {})
        sections = page.get("sections") or [
            {"title": title, "summaries": page.get(key, [])}
            for title, key in (
                ("Shared Corruptions", "combined_summaries"),
                ("Standard of Heroes", "standard_summaries"),
                ("The Divine Standard", "divine_summaries"),
            )
        ]
        lines = []
        for section in sections:
            summaries = section.get("summaries", [])
            if not summaries:
                continue
            lines.extend([f"== {section.get('title', '')} ==", ""])
            rows = []
            for summary in summaries:
                outcomes = "; ".join(
                    " ".join(str(outcome.get(part, "")).strip() for part in ("chance", "label", "detail", "range")).strip()
                    for outcome in summary.get("outcomes", [])
                )
                rows.append([summary.get("title", ""), " + ".join(summary.get("inputs", [])), outcomes])
            lines.extend(self._table(["Recipe", "Inputs", "Outcomes"], rows))
            lines.append("")
        return lines

    def _render_recipes_pierce(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        page = payload.get("page", {})
        lines = []
        rows = [
            [row.get("family", ""), row.get("property", ""), " + ".join(row.get("ingredients", [])), row.get("result", ""), ", ".join(row.get("item_types", []))]
            for row in page.get("families", [])
        ]
        lines.extend(self._table(["Family", "Property", "Ingredients", "Result", "Item Types"], rows))
        return lines

    def _render_recipes_reforge_upgrade(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        return self._render_recipe_sections(payload.get("page", {}).get("sections", []))

    def _render_recipes_materials(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        return self._render_recipe_sections(payload.get("page", {}).get("sections", []))

    def _render_recipes_all(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        page = payload.get("page", {})
        rows = [
            [row.get("system", ""), row.get("category", ""), row.get("recipe", ""), " + ".join(row.get("ingredients", [])), ", ".join(row.get("results", []))]
            for row in page.get("rows", [])
        ]
        return self._table(["System", "Category", "Recipe", "Ingredients", "Results"], rows)

    def _render_recipes_raw(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        page = payload.get("page", {})
        rows = [[row.get("id", ""), row.get("status", ""), row.get("description", ""), " + ".join(row.get("inputs", [])), ", ".join(row.get("outputs", []))] for row in page.get("rows", [])]
        return self._table(["ID", "Status", "Description", "Inputs", "Outputs"], rows)

    def _render_items_index(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("items_data"):
            return self._render_items_index_from_json(
                payload["items_data"],
                payload.get("items_strings") or {},
            )
        family_defs = (("unique", "Uniques"), ("set", "Sets"), ("runeword", "Runewords"))
        item_entries = payload.get("item_entries", {})
        lines = ["== All Items ==", "__TOC__", ""]
        for family, label in family_defs:
            entries = item_entries.get(family, [])
            if entries:
                lines.append(f"* [[#{label}|{label}]] ({len(entries)})")
        lines.append("")

        for family, label in family_defs:
            entries = item_entries.get(family, [])
            if not entries:
                continue
            lines.append(f"=== {label} ===")
            for entry in sorted(entries, key=lambda row: self._text(row.get("title", "")).lower()):
                page = self._entry_page(entry, family)
                lines.append(f"== {self._text(page['title'])} ==")
                lines.extend(self._item_compare_table(page))
                lines.append("")
        return lines

    def _render_items_index_from_json(self, data: Dict[str, Any], strings: Dict[str, str]) -> List[str]:
        family_defs = (("unique", "Uniques"), ("set", "Sets"), ("runeword", "Runewords"))
        families = data.get("families", {})
        lines = ["== All Items ==", "__TOC__", ""]
        for family, label in family_defs:
            entries = families.get(family, [])
            if entries:
                lines.append(f"* [[#{label}|{label}]] ({len(entries)})")
        lines.append("")

        for family, label in family_defs:
            entries = families.get(family, [])
            if not entries:
                continue
            lines.append(f"=== {label} ===")
            resolved_entries = []
            for entry in entries:
                title = strings.get(entry.get("name_key", ""), "") or entry.get("fallback_name", "") or entry.get("identity", "")
                comp = entry.get("comparison", {})
                stat_rows = []
                for row in comp.get("stat_rows", []):
                    key = row.get("key", "")
                    if key == "base_item":
                        stat_rows.append({
                            "key": key,
                            "label": "Base Item",
                            "old": strings.get(row.get("old_key", ""), "") or row.get("old_fallback", ""),
                            "new": strings.get(row.get("new_key", ""), "") or row.get("new_fallback", ""),
                            "status": row.get("status", "same"),
                        })
                    elif key == "item_type":
                        o_tc = row.get("old_type_code", "")
                        n_tc = row.get("new_type_code", "")
                        stat_rows.append({
                            "key": key,
                            "label": "Item Type",
                            "old": (strings.get(f"type.{o_tc.lower()}", "") if o_tc else "") or row.get("old_fallback", ""),
                            "new": (strings.get(f"type.{n_tc.lower()}", "") if n_tc else "") or row.get("new_fallback", ""),
                            "status": row.get("status", "same"),
                        })
                    elif key == "set":
                        stat_rows.append({
                            "key": key,
                            "label": "Set",
                            "old": strings.get(row.get("old_key", ""), "") or row.get("old_fallback", ""),
                            "new": strings.get(row.get("new_key", ""), "") or row.get("new_fallback", ""),
                            "status": row.get("status", "same"),
                        })
                    elif key == "runes":
                        o_runes = [strings.get(f"rune.full.{rc}", "") or rc for rc in (row.get("old_codes") or [])] or (row.get("old_fallbacks") or [])
                        n_runes = [strings.get(f"rune.full.{rc}", "") or rc for rc in (row.get("new_codes") or [])] or (row.get("new_fallbacks") or [])
                        stat_rows.append({"key": key, "label": "Runes", "old": " + ".join(o_runes), "new": " + ".join(n_runes), "status": row.get("status", "same")})
                    elif key == "base_items":
                        o_bases = [strings.get(f"type.{tc.lower()}", "") or tc for tc in (row.get("old_type_codes") or [])] or (row.get("old_fallbacks") or [])
                        n_bases = [strings.get(f"type.{tc.lower()}", "") or tc for tc in (row.get("new_type_codes") or [])] or (row.get("new_fallbacks") or [])
                        stat_rows.append({"key": key, "label": "Base Items", "old": ", ".join(o_bases), "new": ", ".join(n_bases), "status": row.get("status", "same")})
                    else:
                        lbl = "Required Level" if key == "required_level" else "Level Requirement" if key == "level_req" else key
                        stat_rows.append({"key": key, "label": lbl, "old": row.get("old", ""), "new": row.get("new", ""), "status": row.get("status", "same")})

                prop_rows = []
                for row in comp.get("property_rows", []):
                    o_txt = strings.get(row.get("old_fx_key") or "", "") if row.get("old_fx_key") else ""
                    n_txt = strings.get(row.get("new_fx_key") or "", "") if row.get("new_fx_key") else ""
                    prop_rows.append({"old": o_txt, "new": n_txt, "status": row.get("status", "same")})

                props_preview = [strings.get(fk, "") for fk in entry.get("preview_fx_keys", []) if strings.get(fk, "")]
                resolved_entries.append({
                    "title": title,
                    "status": entry.get("status", "unchanged"),
                    "properties": props_preview,
                    "stat_rows": stat_rows,
                    "property_rows": prop_rows,
                })

            for resolved_entry in sorted(resolved_entries, key=lambda row: self._text(row.get("title", "")).lower()):
                page = self._entry_page(resolved_entry, family)
                lines.append(f"== {self._text(page['title'])} ==")
                lines.extend(self._item_compare_table(page))
                lines.append("")
        return lines

    def _entry_page(self, entry: Dict[str, Any], family: str) -> Dict[str, Any]:
        stat_rows = entry.get("stat_rows", [])
        property_rows = entry.get("property_rows", [])
        stats = [
            {"key": row.get("key", ""), "label": row.get("label", ""), "value": row.get("new", "")}
            for row in stat_rows
        ]
        if family == "runeword":
            base_row = next(
                (
                    row
                    for row in stat_rows
                    if (row.get("key") == "base_items") or (not row.get("key") and row.get("label") == "Base Items")
                ),
                {},
            )
            stats.append({"key": "base_item", "label": "Base", "value": base_row.get("new", "")})
        return {
            "title": entry.get("title", ""),
            "stats": stats,
            "properties": [{"text": text} for text in entry.get("properties", [])],
            "comparison": {
                "stat_rows": stat_rows,
                "property_rows": property_rows,
                "state": entry.get("status", ""),
            },
        }

    def _render_recipe_sections(self, sections: List[Dict[str, Any]]) -> List[str]:
        lines = []
        for section in sections:
            lines.extend([f"== {self._text(section.get('title'))} ==", self._text(section.get("summary")), ""])
            rows = []
            for row in section.get("rows", []):
                variants = row.get("variants")
                if variants:
                    for variant in variants:
                        rows.append([
                            row.get("item_type", ""),
                            variant.get("variant", ""),
                            " + ".join(variant.get("ingredients", [])),
                            "; ".join(variant.get("fixed_properties", [])),
                            variant.get("output", ""),
                        ])
                else:
                    rows.append([
                        row.get("description", row.get("recipe", "")),
                        " + ".join(row.get("ingredients", [])),
                        ", ".join(row.get("results", [])),
                        "; ".join(row.get("details", [])),
                    ])
            headers = ["Item Type", "Variant", "Ingredients", "Fixed Properties", "Result"] if rows and len(rows[0]) == 5 else ["Recipe", "Ingredients", "Results", "Details"]
            lines.extend(self._table(headers, rows))
            lines.append("")
        return lines

    def _render_item(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        page = payload.get("page", {})
        lines = [self._text(page.get("summary")), "", *self._item_compare_table(page)]
        rune_properties = page.get("rune_properties", [])
        if rune_properties:
            lines.extend(["", "== Rune Properties =="])
            for rune in rune_properties:
                lines.append(f"=== {self._text(rune.get('rune'))} ===")
                lines.extend(f"* {self._text(prop.get('text'))}" for prop in rune.get("properties", []))
        return lines

    def _render_runewords_index(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("runewords_data"):
            strings = payload.get("items_strings") or {}
            rows = []
            for rw in payload["runewords_data"].get("runewords", []):
                title = strings.get(rw.get("name_key", ""), "") or rw.get("fallback_name", "")
                bases = [strings.get(f"type.{tc.lower()}", "") or tc for tc in (rw.get("base_type_codes") or [])] or (rw.get("base_type_fallbacks") or [])
                runes = [strings.get(f"rune.full.{rc}", "") or rc for rc in (rw.get("rune_codes") or [])] or (rw.get("rune_fallbacks") or [])
                props = [strings.get(fk, "") for fk in (rw.get("preview_fx_keys") or []) if strings.get(fk, "")]
                rows.append([title, ", ".join(bases), " + ".join(runes), "; ".join(props), rw.get("status", "")])
            return self._table(["Runeword", "Bases", "Runes", "Properties", "Status"], rows)
        rows = []
        for runeword in payload.get("runewords", []):
            rows.append([
                runeword.get("title", ""),
                ", ".join(runeword.get("base_items", [])),
                " + ".join(rune.get("name", "") for rune in runeword.get("runes", [])),
                "; ".join(runeword.get("properties", [])),
                runeword.get("status", ""),
            ])
        return self._table(["Runeword", "Bases", "Runes", "Properties", "Status"], rows)

    def _render_sets_index(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("sets_data"):
            strings = payload.get("items_strings") or {}
            lines: List[str] = []
            for set_family in payload["sets_data"].get("sets", []):
                set_name = strings.get(set_family.get("name_key", ""), "") or set_family.get("fallback_name", "") or set_family.get("id", "")
                count = int(set_family.get("member_count") or len(set_family.get("members", [])))
                lines.extend([f"== {self._text(set_name)} ==", self._text(f"A {count}-piece set."), ""])
                member_rows = []
                for m in set_family.get("members", []):
                    m_name = strings.get(m.get("name_key", ""), "") or m.get("fallback_name", "")
                    b_name = strings.get(m.get("base_name_key", ""), "") or m.get("base_fallback", "")
                    t_name = (strings.get(f"type.{str(m.get('item_type_code', '')).lower()}", "") if m.get("item_type_code") else "") or m.get("item_type_fallback", "")
                    member_rows.append([m_name, b_name, t_name, m.get("lvl_req", "")])
                lines.extend(self._table(["Item", "Base", "Type", "Req Lvl"], member_rows))
                bonus_rows = []
                for b in set_family.get("set_bonuses", []):
                    if b.get("is_separator"):
                        lbl = "Full Set" if b.get("is_full_set") else f"{b.get('bonus_count')} Pieces"
                        bonus_rows.append({"cells": [lbl, "", ""], "status": "same"})
                    else:
                        o_txt = strings.get(b.get("old_fx_key") or "", "") if b.get("old_fx_key") else ""
                        n_txt = strings.get(b.get("new_fx_key") or "", "") if b.get("new_fx_key") else ""
                        bonus_rows.append({"cells": ["", o_txt, n_txt], "status": b.get("status", "same")})
                if bonus_rows:
                    lines.extend(["", "=== Set Bonuses ===", *self._table(["Bonus", "Old", "New"], bonus_rows)])
                lines.append("")
            return lines
        lines = []
        for set_family in payload.get("sets", []):
            lines.extend([f"== {self._text(set_family.get('name'))} ==", self._text(set_family.get("summary")), ""])
            member_rows = [[member.get("display_name", ""), member.get("base_item", ""), member.get("item_type", ""), member.get("lvl_req", "")] for member in set_family.get("members", [])]
            lines.extend(self._table(["Item", "Base", "Type", "Req Lvl"], member_rows))
            bonus_rows = [
                {"cells": [bonus.get("label", ""), bonus.get("old", ""), bonus.get("new", "")], "status": bonus.get("status", "")}
                for bonus in set_family.get("set_bonuses", [])
            ]
            if bonus_rows:
                lines.extend(["", "=== Set Bonuses ===", *self._table(["Bonus", "Old", "New"], bonus_rows)])
            lines.append("")
        return lines

    def _set_item_pages(self, site: WikiSiteDTO) -> List[WikiPageDTO]:
        sets_page = next((page for page in site["pages"] if page["kind"] == "sets_index"), None)
        if not sets_page:
            return []
        result: List[WikiPageDTO] = []
        for set_family in sets_page["payload"].get("sets", []):
            for member in set_family.get("members", []):
                title = member.get("display_name", "Unknown")
                properties = [
                    {"text": str(prop.get("resolved_text", ""))}
                    for prop in member.get("properties", [])
                    if str(prop.get("resolved_text", "")).strip()
                ]
                comparison = member.get("comparison", {})
                page_payload = {
                    "title": title,
                    "summary": f"{title} from {set_family.get('name', 'Unknown Set')}.",
                    "stats": [
                        {"key": "base_item", "label": "Base Item", "value": member.get("base_item", "")},
                        {"key": "item_type", "label": "Item Type", "value": member.get("item_type", "")},
                        {"key": "level_req", "label": "Level Requirement", "value": member.get("lvl_req", "")},
                        {"key": "set", "label": "Set", "value": set_family.get("name", "")},
                    ],
                    "properties": properties,
                    "comparison": comparison,
                    "set_bonuses": set_family.get("set_bonuses", []),
                }
                result.append({
                    "kind": "item",
                    "title": str(title),
                    "output_path": "",
                    "template_name": "item.html",
                    "category": "set",
                    "source_files": [],
                    "payload": {"page": page_payload},
                })
        return result

    def _item_compare_table(self, page: Dict[str, Any]) -> List[str]:
        title = self._text(page.get("title", "Unknown"))
        comparison = page.get("comparison", {})
        rows = ['{| class="wikitable" ', '|- valign="top"', '! Retail !! BK']

        old_card, new_card, card_status = self._item_summary_cards(title, page, comparison)
        rows.extend(self._compare_row(old_card, new_card, card_status))

        prop_rows = comparison.get("property_rows", [])
        if prop_rows:
            rows.extend(['|- valign="top"', '|colspan="2"|', '<b>Properties</b><br />'])
            for row in prop_rows:
                rows.extend(self._compare_row(self._line_or_blank(row.get("old", "")), self._line_or_blank(row.get("new", "")), row.get("status", "")))
        else:
            properties = page.get("properties", [])
            if properties:
                prop_block = self._bullet_block(prop.get("text", "") for prop in properties)
                rows.extend(['|- valign="top"', '|colspan="2"|', '<b>Properties</b><br />'])
                rows.extend(self._compare_row("", prop_block, "added" if comparison.get("state") == "added" else "same"))

        set_bonus_rows = page.get("set_bonuses", [])
        if set_bonus_rows:
            rows.extend(['|- valign="top"', '|colspan="2"|', '<b>Set Bonuses</b><br />'])
            for row in set_bonus_rows:
                rows.extend(self._compare_row(self._line_or_blank(row.get("old", "")), self._line_or_blank(row.get("new", "")), row.get("status", "")))

        rows.append("|}")
        return rows

    def _item_summary_cards(self, title: str, page: Dict[str, Any], comparison: Dict[str, Any]) -> tuple[str, str, str]:
        identity = self._identity_compare_row(title, page, comparison)
        stats_old, stats_new, stats_status = self._stats_compare_blocks(page, comparison)
        old_parts = [part for part in (identity["old"], stats_old) if part]
        new_parts = [part for part in (identity["new"], stats_new) if part]
        return "".join(old_parts), "".join(new_parts), self._dominant_status([identity["status"], stats_status])

    def _identity_compare_row(self, title: str, page: Dict[str, Any], comparison: Dict[str, Any]) -> Dict[str, str]:
        base_row = (
            self._comparison_stat_row(comparison, "Base Item", key="base_item")
            or self._comparison_stat_row(comparison, "Base", key="base_items")
        )
        old_base = self._text(base_row.get("old", "") if base_row else "")
        new_base = self._text(
            base_row.get("new", "")
            if base_row
            else self._stat_value(page, "Base Item", key="base_item") or self._stat_value(page, "Base", key="base_items")
        )
        status = self._status_from_values(old_base, new_base, base_row.get("status", "") if base_row else "")
        return {
            "old": f"<b> {title} </b><br />Base Type: {old_base}<br />" if old_base else "",
            "new": f"<b> {title} </b><br />Base Type: {new_base}<br />" if new_base else f"<b> {title} </b><br />",
            "status": status,
        }

    def _stats_compare_blocks(self, page: Dict[str, Any], comparison: Dict[str, Any]) -> tuple[str, str, str]:
        old_lines = ["<b>Stats</b>"]
        new_lines = ["<b>Stats</b>"]
        statuses = []
        for stat in page.get("stats", []):
            key = str(stat.get("key", "")).strip()
            label = str(stat.get("label", "")).strip()
            if (key and key in {"base_item", "base_items", "runes"}) or (
                not key and label in {"Base Item", "Base", "Runes"}
            ):
                continue
            compare_row = self._comparison_stat_row(comparison, label, key=key or None)
            old_value = self._text(compare_row.get("old", "") if compare_row else "")
            new_value = self._text(compare_row.get("new", "") if compare_row else stat.get("value", ""))
            if old_value:
                old_lines.append(f"{label}: {old_value}")
            if new_value:
                new_lines.append(f"{label}: {new_value}")
            statuses.append(self._status_from_values(old_value, new_value, compare_row.get("status", "") if compare_row else ""))
        old_block = "<br />".join(old_lines) + "<br />" if len(old_lines) > 1 else ""
        new_block = "<br />".join(new_lines) + "<br />" if len(new_lines) > 1 else ""
        return old_block, new_block, self._dominant_status(statuses)

    def _comparison_stat_row(self, comparison: Dict[str, Any], label: str, key: str | None = None) -> Dict[str, Any]:
        rows = comparison.get("stat_rows", [])
        if key:
            matched = next((row for row in rows if row.get("key") == key), None)
            if matched is not None:
                return matched
        return next((row for row in rows if row.get("label") == label), {})

    def _stat_value(self, page: Dict[str, Any], label: str, key: str | None = None) -> str:
        stats = page.get("stats", [])
        if key:
            matched = next((stat for stat in stats if stat.get("key") == key), None)
            if matched is not None:
                return self._text(matched.get("value", ""))
        row = next((stat for stat in stats if stat.get("label") == label), {})
        return self._text(row.get("value", ""))

    def _compare_row(self, old: str, new: str, status: str) -> List[str]:
        return [f'|- valign="top"{self._row_attributes(status)}', f"| {old} || {new}"]

    def _line_or_blank(self, value: Any) -> str:
        text = self._text(value)
        return f"* {text}<br />" if text else ""

    def _bullet_block(self, values: Any) -> str:
        return "".join(self._line_or_blank(value) for value in values if self._text(value))

    def _status_from_values(self, old: str, new: str, status: str) -> str:
        if status:
            return status
        if old and new and old != new:
            return "changed"
        if new and not old:
            return "added"
        if old and not new:
            return "removed"
        return "same"

    def _dominant_status(self, statuses: List[str]) -> str:
        normalized = [status for status in statuses if status and status not in {"same", "unchanged"}]
        for candidate in ("changed", "modified", "added", "removed"):
            if candidate in normalized:
                return candidate
        return "same"

    def _render_bestiary_index(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("bestiary_data"):
            data = payload["bestiary_data"]
            strings = payload.get("bestiary_strings") or {}
            lines = ["== All Monsters ==", ""]
            rows = [
                [
                    strings.get(monster.get("name_key", ""), monster.get("name_key", monster.get("id", ""))),
                    monster.get("level_hell", ""),
                    ", ".join(
                        strings.get(f"immunity.label.{code}", code)
                        for code in monster.get("immunities_hell", [])
                    ),
                    monster.get("status", ""),
                ]
                for monster in data.get("monsters", [])
            ]
            lines.extend(self._table(["Monster", "Hell Level", "Hell Immunities", "Status"], rows))
            lines.append("")
            return lines
        lines = []
        for group in payload.get("groups", []):
            lines.extend([f"== {self._text(group.get('act'))} ==", ""])
            rows = [[monster.get("name", ""), monster.get("level_hell", ""), ", ".join(monster.get("immunity_labels_hell") or monster.get("immunities_hell", [])), monster.get("status", "")] for monster in group.get("monsters", [])]
            lines.extend(self._table(["Monster", "Hell Level", "Hell Immunities", "Status"], rows))
            lines.append("")
        return lines

    def _render_drops_index(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("drops_weights_data"):
            groups = payload["drops_weights_data"].get("groups", [])
            strings = payload.get("drops_strings") or {}
            rows = []
            for group in groups:
                candidates = "; ".join(
                    f"{strings.get(candidate.get('name_key', ''), candidate.get('fallback_name', candidate.get('id', '')))} ({candidate.get('chance', 0):.1f}%)"
                    for candidate in group.get("candidates", [])
                )
                base_key = group.get("base_name_key", "")
                rows.append([
                    strings.get(base_key, group.get("base_code", "")),
                    str(group.get("quality", "")).title(),
                    group.get("total_weight", ""),
                    candidates,
                ])
            return self._table(["Base", "Quality", "Total Weight", "Candidates"], rows)
        rows = []
        for group in payload.get("groups", []):
            candidates = "; ".join(f"{candidate.get('name')} ({candidate.get('chance_display')})" for candidate in group.get("candidates", []))
            rows.append([group.get("base_name", ""), group.get("quality_label", ""), group.get("total_weight", ""), candidates])
        return self._table(["Base", "Quality", "Total Weight", "Candidates"], rows)

    def _render_class(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        if payload.get("skills_data"):
            skills_data = payload["skills_data"]
            strings = payload.get("skills_strings") or {}
            class_id = payload.get("class_id", "")
            cls_entry = next(
                (c for c in skills_data.get("classes", []) if c.get("class_id") == class_id),
                {},
            )
            fact_labels = {
                "reqlevel": "Required level",
                "maxlvl": "Maximum hard points",
                "mana": "Mana cost",
                "lvlmana": "Mana per level",
                "etype": "Damage element",
                "missile_range": "Missile range",
                "skill_tree_page": "Skill tree page",
                "full_damage_targets": "Full-damage targets",
                "ally_healing": "Ally healing",
            }
            lines: List[str] = []
            for skill in cls_entry.get("skills", []):
                s_name = strings.get(skill.get("name_key", ""), skill.get("fallback_name", skill.get("id", "")))
                lines.extend([f"== {self._text(s_name)} ==", ""])
                o_tt = strings.get(skill.get("tooltip_old_key", ""), "") if skill.get("tooltip_old_key") else ""
                n_tt = strings.get(skill.get("tooltip_new_key", ""), "") if skill.get("tooltip_new_key") else ""
                base_rows: List[Dict[str, Any]] = []
                if o_tt or n_tt:
                    base_rows.append({"label": "In-game description", "old": o_tt, "new": n_tt})
                for fact in skill.get("facts", []):
                    fk = fact.get("key", "")
                    rec_k = fact.get("record_key", "")
                    lbl = fact_labels.get(fk, fk)
                    if rec_k and fk in ("full_damage_targets", "ally_healing"):
                        lbl = f"{rec_k} · {lbl}"
                    o_v = strings.get(fact.get("old_key", ""), fact.get("old", "")) if fact.get("old_key") else fact.get("old", "")
                    n_v = strings.get(fact.get("new_key", ""), fact.get("new", "")) if fact.get("new_key") else fact.get("new", "")
                    base_rows.append({"label": lbl, "old": o_v, "new": n_v})
                syn_rows = [
                    {
                        "label": strings.get(sr.get("skill_key", ""), sr.get("fallback_skill", "")),
                        "old": strings.get(sr.get("old_syn_key", ""), "") if sr.get("old_syn_key") else "",
                        "new": strings.get(sr.get("new_syn_key", ""), "") if sr.get("new_syn_key") else "",
                    }
                    for sr in skill.get("synergy_rows", [])
                ]
                for title, rows in (
                    ("Base skill information", base_rows),
                    ("Formulas", skill.get("formula_rows", [])),
                    ("Synergies", syn_rows),
                ):
                    if rows:
                        lines.extend([
                            f"=== {title} ===",
                            *self._table(
                                ["Field", _site["old_label"], _site["new_label"]],
                                [[row["label"], row["old"], row["new"]] for row in rows],
                            ),
                        ])
                lines.append("")
            return lines

        page = payload.get("page", {})
        lines = []
        for skill in page.get("skills", []):
            lines.extend([f"== {self._text(skill.get('name'))} ==", ""])
            tooltip = skill.get("tooltip", {})
            base = [tooltip] if tooltip.get("old") or tooltip.get("new") else []
            for title, rows in (
                ("Base skill information", base + skill.get("facts", [])),
                ("Formulas", skill.get("formula_rows", [])),
                ("Synergies", skill.get("synergy_rows", [])),
            ):
                if rows:
                    lines.extend([f"=== {title} ===", *self._table(
                        ["Field", _site["old_label"], _site["new_label"]],
                        [[row["label"], row["old"], row["new"]] for row in rows])])
            lines.append("")
        return lines

    def _render_class_compact(self, payload: Dict[str, Any], _site: WikiSiteDTO) -> List[str]:
        return self._render_class(payload, _site)

    def _render_generic(self, payload: Dict[str, Any]) -> List[str]:
        lines = []
        for key, value in payload.items():
            if isinstance(value, (str, int, float)):
                lines.append(f"* '''{self._text(key)}''': {self._text(value)}")
        return lines or ["''No structured MediaWiki renderer is defined for this page yet.''"]

    def _table(self, headers: List[str], rows: List[Any]) -> List[str]:
        if not rows:
            return ["''No entries.''"]
        lines = ['{| class="wikitable"', "|-"]
        lines.append("! " + " !! ".join(self._cell(header) for header in headers))
        for row in rows:
            status = ""
            cells = row
            if isinstance(row, dict):
                status = str(row.get("status", ""))
                cells = row.get("cells", [])
            lines.extend([f"|-{self._row_attributes(status)}", "| " + " || ".join(self._cell(value) for value in cells)])
        lines.append("|}")
        return lines

    def _row_attributes(self, status: str) -> str:
        normalized = status.strip().lower()
        if normalized in {"same", "unchanged"}:
            return ""
        styles = {
            "added": "color:#2b6f47; font-weight:600;",
            "changed": "color:#8a5a00; font-weight:600;",
            "modified": "color:#8a5a00; font-weight:600;",
            "removed": "color:#7a7168;",
        }
        style = styles.get(normalized)
        if not style:
            return ""
        class_name = "is-changed" if normalized == "modified" else f"is-{normalized}"
        return f' class="wiki-diff-row {class_name}" style="{style}"'

    def _text(self, value: Any) -> str:
        if value is None:
            return ""
        return str(value).replace("\r", " ").replace("\n", " ").strip()

    def _cell(self, value: Any) -> str:
        return self._text(value).replace("|", "{{!}}")


class MediaWikiPublisher:
    def __init__(self, output_dir: str, renderer: MediaWikiRenderer | None = None):
        self.output_dir = output_dir
        self.renderer = renderer or MediaWikiRenderer()

    def publish(self, site: WikiSiteDTO) -> None:
        os.makedirs(self.output_dir, exist_ok=True)
        manifest = []
        generated_paths = set()

        for page in site["pages"]:
            if not self.renderer.should_publish_page(page):
                continue
            relative_path = self.renderer.output_path_for_page(page)
            full_path = os.path.join(self.output_dir, relative_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(self.renderer.render_page(page, site))
            generated_paths.add(relative_path.replace("\\", "/"))
            manifest.append(self.renderer.manifest_entry(page))

        manifest_path = os.path.join(self.output_dir, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        generated_paths.add("manifest.json")

        self._remove_stale_files(generated_paths)

    def _remove_stale_files(self, generated_paths: set[str]) -> None:
        for root, dirs, files in os.walk(self.output_dir, topdown=False):
            for filename in files:
                full_path = os.path.join(root, filename)
                rel_path = os.path.relpath(full_path, self.output_dir).replace("\\", "/")
                if rel_path in generated_paths:
                    continue
                try:
                    os.remove(full_path)
                except OSError:
                    pass
            for dirname in dirs:
                dir_path = os.path.join(root, dirname)
                try:
                    os.rmdir(dir_path)
                except OSError:
                    pass

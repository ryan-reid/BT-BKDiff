"""World domain slice builders and writers (Areas, Bestiary, Mercenaries, Drops, Mechanics)."""

from __future__ import annotations

import json
import os
from typing import Dict

from d2lib.repository import damage_type_options, resolve_act_name
from d2lib.utils import slugify
from d2lib.wiki.routes import WikiRoutes


class _WorldSlicesMixin:
    """WikiContentBuilder slice methods for areas, bestiary, mercenaries, drops, and mechanics."""

    def _analyze_mercenaries_report(self):
        from d2lib.data.mercenaries import load_hireling_records
        from d2lib.domain.mercenaries import compare_mercenaries

        current_records = load_hireling_records(self._repo)
        baseline_records = load_hireling_records(self._retail_repo)
        return compare_mercenaries(current_records, baseline_records)


    def _write_mercenary_pages(
        self,
        report=None,
        *,
        emit_data_files: bool = True,
    ) -> None:
        from d2lib.data.mercenaries import resolve_mercenary_strings

        if report is None:
            report = self._analyze_mercenaries_report()
        payload = report.to_dict()

        merc_strings = resolve_mercenary_strings(
            self._repo,
            report.string_keys,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["mercenaries"] = merc_strings
        merc_strings_json = (
            json.dumps(merc_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            self.writer.write_text("data/mercenaries.json", json.dumps(payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/mercenaries/{self.locale}.json",
                    json.dumps(merc_strings, ensure_ascii=False),
                )

        for group in payload["groups"]:
            for entry in group["types"]:
                init_name = merc_strings.get(entry["name_key"], entry["name_key"])
                init_variant = merc_strings.get(entry["variant_name_key"], entry["variant_name_key"])
                for offer in entry["offers"]:
                    diff_key = offer.get("difficulty_key") or ""
                    if not diff_key:
                        continue
                    diff_name = merc_strings.get(
                        offer.get("difficulty_name_key", ""),
                        offer.get("difficulty_name_key", diff_key),
                    )
                    diff_page_slug = slugify(f"{entry['id']}-{diff_key}")
                    self._write_page(
                        title=f"{init_name} ({init_variant} - {diff_name}) | {self.new_label} Wiki",
                        output_path=WikiRoutes.mercenary_output_path(diff_page_slug),
                        template_name="mercenary.html",
                        category="detail",
                        source_files=[],
                        mercenary_id=entry["id"],
                        difficulty_key=diff_key,
                        mercenary_initial_name=init_name,
                        mercenary_initial_variant=f"{init_variant} - {diff_name}" if diff_name else init_variant,
                        merc_strings_json=merc_strings_json,
                    )

                self._write_page(
                    title=f"{init_name} ({init_variant}) | {self.new_label} Wiki",
                    output_path=WikiRoutes.mercenary_output_path(entry["id"]),
                    template_name="mercenary.html",
                    category="detail",
                    source_files=[],
                    mercenary_id=entry["id"],
                    difficulty_key="",
                    mercenary_initial_name=init_name,
                    mercenary_initial_variant=init_variant,
                    merc_strings_json=merc_strings_json,
                )

        self._write_page(
            title=f"Mercenaries | {self.new_label} Wiki",
            output_path=WikiRoutes.mercenaries_index_output_path(),
            template_name="mercenaries_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", "hireling.txt"),
                os.path.join(self.retail_data_dir, "global", "excel", "hireling.txt"),
            ],
            merc_summary=payload["summary"],
            merc_strings_json=merc_strings_json,
        )


    def _analyze_monsters_report(self):
        from d2lib.data.monsters import load_monsters_tables
        from d2lib.domain.monsters import compare_monsters

        current_tables = load_monsters_tables(self._repo)
        baseline_tables = load_monsters_tables(self._retail_repo)
        return compare_monsters(current_tables, baseline_tables)


    def _write_bestiary_pages(
        self,
        report=None,
        *,
        emit_data_files: bool = True,
    ) -> int:
        from d2lib.data.monsters import resolve_monster_strings

        if report is None:
            report = self._analyze_monsters_report()
        payload = report.to_dict() if emit_data_files else {}

        bestiary_strings = resolve_monster_strings(
            self._repo,
            report.string_keys,
            report.immunity_codes,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["bestiary"] = bestiary_strings
        bestiary_strings_json = (
            json.dumps(bestiary_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            self.writer.write_text("data/bestiary.json", json.dumps(payload, indent=2))
            self._search_payloads["bestiary"] = payload
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/bestiary/{self.locale}.json",
                    json.dumps(bestiary_strings, ensure_ascii=False),
                )

        self._write_page(
            title=f"Bestiary | {self.new_label} Wiki",
            output_path=WikiRoutes.bestiary_index_output_path(),
            template_name="bestiary_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", "monstats.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "levels.txt"),
            ],
            bestiary_strings_json=bestiary_strings_json,
            bestiary_data=payload,
            bestiary_strings=bestiary_strings if emit_data_files else {},
        )
        return report.summary["total"]


    def _analyze_areas_report(self):
        from d2lib.data.areas import AreasTablesRecord, load_areas_tables
        from d2lib.domain.areas import analyze_areas

        if os.path.isdir(self.game_data_dir):
            tables = load_areas_tables(
                self._repo,
                self.game_data_dir,
                layout_data_dir=self.layout_data_dir,
                retail_data_dir=self.retail_data_dir,
            )
        else:
            tables = AreasTablesRecord()

        return analyze_areas(tables)


    def _write_areas_pages(
        self,
        report=None,
        *,
        emit_data_files: bool = True,
    ) -> int:
        from d2lib.data.areas import resolve_area_strings

        if report is None:
            report = self._analyze_areas_report()
        payload = report.to_dict() if emit_data_files else {}

        area_strings = resolve_area_strings(
            self._repo,
            report.string_keys,
            report.act_ids,
            report.immunity_codes,
            area_name_chains=report.area_name_chains(),
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["areas"] = area_strings
        areas_strings_json = (
            json.dumps(area_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            self.writer.write_text("data/areas.json", json.dumps(payload, indent=2))
            self._search_payloads["areas"] = payload
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/areas/{self.locale}.json",
                    json.dumps(area_strings, ensure_ascii=False),
                )

        area_act_options = [
            {
                "id": act_id,
                "label": area_strings.get(f"act.label.{act_id}", resolve_act_name(self._repo, act_id)),
            }
            for act_id in report.act_ids
        ]
        area_immunity_options = damage_type_options(self._repo)
        self._write_page(
            title=f"Areas | {self.new_label} Data Wiki",
            output_path=WikiRoutes.areas_index_output_path(),
            template_name="areas_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", "levels.txt"),
                os.path.join(self.game_data_dir, "data", "global", "excel", "monstats.txt"),
            ],
            area_count=len(report.areas),
            area_act_options=area_act_options,
            area_level_breakpoints=list(report.level_breakpoints),
            area_immunity_options=area_immunity_options,
            areas_strings_json=areas_strings_json,
        )
        return len(report.areas)


    def _analyze_mechanics_report(self):
        from d2lib.data.mechanics import load_mechanics_tables
        from d2lib.domain.mechanics import compare_mechanics

        current_tables = load_mechanics_tables(self._repo)
        baseline_tables = load_mechanics_tables(self._retail_repo)
        return compare_mechanics(current_tables, baseline_tables)


    def _write_mechanics_pages(
        self,
        report=None,
        *,
        emit_data_files: bool = True,
    ) -> None:
        from d2lib.data.mechanics import resolve_mechanics_strings

        if report is None:
            report = self._analyze_mechanics_report()

        mech_strings = resolve_mechanics_strings(
            self._repo,
            report.string_keys,
            fallback_repos=(self._retail_repo,),
        )
        self.site.setdefault("domain_strings", {})["mechanics"] = mech_strings
        mechanics_strings_json = (
            json.dumps(mech_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            payload = report.to_dict()
            self.writer.write_text("data/mechanics.json", json.dumps(payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/mechanics/{self.locale}.json",
                    json.dumps(mech_strings, ensure_ascii=False),
                )

        self._write_page(
            title=f"Mechanics & Progression | {self.new_label} Wiki",
            output_path=WikiRoutes.mechanics_output_path(),
            template_name="mechanics.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", fname)
                for fname in ("experience.txt", "difficultylevels.txt", "skills.txt", "missiles.txt",
                              "charstats.txt", "properties.txt", "itemstatcost.txt", "gamble.txt")
            ],
            mechanics_strings_json=mechanics_strings_json,
        )


    def _analyze_drops_reports(self):
        from d2lib.data.drops import load_drops_tables
        from d2lib.domain.drops import analyze_drop_sources, analyze_drop_weights

        tables = load_drops_tables(self._repo)
        return analyze_drop_weights(tables), analyze_drop_sources(tables)


    def _item_group_type_names(self, sources_report) -> Dict[str, str]:
        """Localized item type names (``itype.<code>``) for auto item-group tokens like ``bow45``."""
        from d2lib.services.item_types import ItemTypeTaxonomy

        codes = {entry.token_type for row in sources_report.rows for entry in row.entries if entry.token_type}
        if not codes:
            return {}
        taxonomy = ItemTypeTaxonomy(self._repo)
        return {
            f"itype.{code}": label
            for code in sorted(codes)
            if code in taxonomy.types and (label := taxonomy.label(code))
        }

    def _write_drops_pages(
        self,
        weights_report=None,
        sources_report=None,
        *,
        emit_data_files: bool = True,
    ) -> int:
        from d2lib.data.drops import resolve_drops_strings

        if weights_report is None or sources_report is None:
            weights_report, sources_report = self._analyze_drops_reports()
        weights_payload = weights_report.to_dict() if emit_data_files else {}
        sources_payload = sources_report.to_dict() if emit_data_files else {}

        merged_keys = set(weights_report.string_keys) | set(sources_report.string_keys)
        merged_chains_by_code = {
            chain[0]: chain
            for chain in (*sources_report.base_item_chains, *weights_report.base_item_chains)
        }
        drops_strings = resolve_drops_strings(
            self._repo,
            merged_keys,
            base_item_chains=tuple(merged_chains_by_code.values()),
            fallbacks=dict(weights_report.item_fallbacks),
            fallback_repos=(self._retail_repo,),
        )
        drops_strings.update(self._item_group_type_names(sources_report))
        self.site.setdefault("domain_strings", {})["drops"] = drops_strings
        drops_strings_json = (
            json.dumps(drops_strings, ensure_ascii=False).replace("</", "<\\/")
            if emit_data_files
            else "{}"
        )

        if emit_data_files:
            self.writer.write_text("data/drop-weights.json", json.dumps(weights_payload, indent=2))
            self.writer.write_text("data/drop-sources.json", json.dumps(sources_payload, indent=2))
            if self.emit_shared_assets:
                self.writer.write_text(
                    f"assets/locales/drops/{self.locale}.json",
                    json.dumps(drops_strings, ensure_ascii=False),
                )

        self._write_page(
            title=f"Drops | {self.new_label} Wiki",
            output_path=WikiRoutes.drops_index_output_path(),
            template_name="drops_index.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", fname)
                for fname in ("uniqueitems.txt", "setitems.txt", "treasureclassex.txt")
            ],
            set_group_count=weights_report.summary.set_pools,
            unique_group_count=weights_report.summary.unique_pools,
            total_group_count=weights_report.summary.total_pools,
            drops_weights_data=weights_payload,
            drops_strings=drops_strings if emit_data_files else {},
            drops_strings_json=drops_strings_json,
        )
        self._write_page(
            title=f"Drop Sources | {self.new_label} Wiki",
            output_path=WikiRoutes.drop_sources_output_path(),
            template_name="drop_sources.html",
            category="index",
            source_files=[
                os.path.join(self.game_data_dir, "data", "global", "excel", fname)
                for fname in (
                    "treasureclassex.txt", "monstats.txt", "superuniques.txt",
                    "weapons.txt", "armor.txt", "misc.txt", "uniqueitems.txt", "setitems.txt",
                )
            ],
            summary=sources_payload.get("summary", {}) if emit_data_files else {},
            drops_sources_data=sources_payload,
            drops_strings=drops_strings if emit_data_files else {},
            drops_strings_json=drops_strings_json,
        )
        return weights_report.summary.total_pools

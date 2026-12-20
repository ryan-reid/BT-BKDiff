from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional, Tuple

from d2lib.repository import D2RepositoryProtocol, resolve_localized_string

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
D2LIB_DIR = os.path.dirname(MODULE_DIR)
REPO_ROOT = os.path.abspath(os.path.join(D2LIB_DIR, "..", ".."))
DEFAULT_LOCALES_DIR = os.path.join(REPO_ROOT, "data", "wiki_locales")

LOCALE_DISPLAY_NAMES: Dict[str, str] = {
    "enUS": "English",
    "deDE": "Deutsch",
    "esES": "Español (EU)",
    "esMX": "Español (LA)",
    "frFR": "Français",
    "itIT": "Italiano",
    "jaJP": "日本語",
    "koKR": "한국어",
    "plPL": "Polski",
    "ptBR": "Português (BR)",
    "ruRU": "Русский",
    "zhCN": "简体中文",
    "zhTW": "繁體中文",
}

ALL_D2R_LOCALES: Tuple[str, ...] = tuple(LOCALE_DISPLAY_NAMES.keys())

# Mapping of wiki UI key -> (D2R string table key, strip trailing ": %d..." suffix).
D2_UI_STRING_KEYS: Dict[str, Tuple[str, bool]] = {
    "stat.str_req": ("ItemStats1e", True),
    "stat.dex_req": ("ItemStats1f", True),
    "stat.defense": ("ItemStats1h", True),
    "stat.one_hand_damage": ("ItemStats1l", True),
    "stat.two_hand_damage": ("ItemStats1m", True),
    "stat.throw_damage": ("ItemStats1n", True),
    "stat.smite_damage": ("ItemStats1o", True),
    "stat.kick_damage": ("ModStre10k", True),
    "stat.required_level": ("ItemStats1p", True),
    "stat.level_req": ("ItemStats1p", True),
    "stat.block": ("ItemStats1r", True),
    "nav.items": ("AdvancedItems", False),
    "nav.runewords": ("Runewords", False),
    "nav.sets": ("Sets", False),
    "nav.skills": ("AdvancedPlayerSkills", False),
    "nav.misc": ("materials", False),
    "nav.mercenaries": ("MiniPanelHireinv", False),
    "quality.unique": ("LootFilterUniqueRarity", False),
    "quality.set": ("LootFilterSetRarity", False),
    "quality.magic": ("LootFilterMagicRarity", False),
    "quality.rare": ("LootFilterRareRarity", False),
    "quality.normal": ("LootFilterNormalQuality", False),
    "common.quality": ("LootFilterQualityTitle", False),
    "common.close": ("strClose", False),
    "common.search": ("LobbySearch", False),
    "common.class": ("strClass", False),
    "common.level": ("strchrlvl", False),
    "common.yes": ("VerifyTransaction1", False),
    "common.no": ("VerifyTransaction2", False),
    "common.all": ("LadderClassFilterAll", False),
    "common.none": ("strNone", False),
    "common.filters": ("GameListFilters", False),
    "stat.runes": ("runes", False),
    "stat.set": ("LootFilterSetRarity", False),
    "drops.sets": ("Sets", False),
    "merc.stat.strength": ("strchrstr", False),
    "merc.stat.dexterity": ("strchrdex", False),
    "merc.stat.defense": ("strchrdef", False),
    "merc.stat.fire": ("StrSklTree25", False),
    "merc.stat.cold": ("StrSklTree23", False),
    "merc.stat.lightning": ("StrSklTree24", False),
    "merc.stat.poison": ("StrSklTree17", False),
}

STAT_ROW_I18N_KEYS: Dict[str, str] = {
    "defense": "stat.defense",
    "one_hand_damage": "stat.one_hand_damage",
    "two_hand_damage": "stat.two_hand_damage",
    "throw_damage": "stat.throw_damage",
    "smite_damage": "stat.smite_damage",
    "kick_damage": "stat.kick_damage",
    "level": "stat.base_level",
    "level_req": "stat.level_req",
    "required_level": "stat.required_level",
    "str_req": "stat.str_req",
    "dex_req": "stat.dex_req",
    "max_sockets": "stat.max_sockets",
    "block": "stat.block",
    "speed": "stat.speed",
    "runes": "stat.runes",
    "base_items": "stat.base_items",
    "base_item": "stat.base_item",
    "item_type": "stat.item_type",
    "set": "stat.set",
    "cost": "stat.cost",
    "inherent": "stat.inherent",
    "auto_prefix": "stat.auto_prefix",
    "superior_bonuses": "stat.superior_bonuses",
}

JS_UI_KEYS: Tuple[str, ...] = (
    "status.modified",
    "status.mod_only",
    "status.added",
    "status.changed",
    "status.removed",
    "status.unchanged",
    "common.no",
    "common.clear",
    "common.base_stats",
    "common.unknown",
    "common.count_of_total",
    "common.entries_word",
    "common.entries_count",
    "common.items_count",
    "stat.base_level",
    "stat.level_req",
    "stat.required_level",
    "stat.cost",
    "stat.runes",
    "stat.base_items",
    "stat.base_item",
    "stat.item_type",
    "stat.set",
    "items.family_heading.unique",
    "items.family_heading.set",
    "items.family_heading.runeword",
    "items.drop_label",
    "items.drop_item_level",
    "items.drop_base_level",
    "items.with_partner",
    "items.with_items",
    "items.unknown_base",
    "items.unknown_runes",
    "items.runeword_socket_prefix",
    "items.runeword_summary",
    "items.item_summary",
    "items.results_count",
    "sets.bonuses",
    "sets.n_pieces",
    "sets.full_set",
    "sets.piece_summary",
    "runewords.properties_from_runes",
    "runewords.count_noun",
    "stat.defense",
    "stat.one_hand_damage",
    "stat.two_hand_damage",
    "stat.throw_damage",
    "stat.smite_damage",
    "stat.kick_damage",
    "stat.str_req",
    "stat.dex_req",
    "stat.max_sockets",
    "stat.block",
    "stat.speed",
    "stat.inherent",
    "stat.auto_prefix",
    "stat.superior_bonuses",
    "common.properties",
    "bases.sockets_exact_singular",
    "bases.sockets_exact_plural",
    "bases.up_to_sockets_singular",
    "bases.up_to_sockets_plural",
    "bases.fastest_speed",
    "bases.category_line",
    "bases.runeword_classes_line",
    "bases.class_only",
    "bases.class_skills",
    "bases.two_handed_tag",
    "bases.affix_level_bonus_title",
    "bases.affix_level_bonus",
    "bases.families_word",
    "gems.socket_effects",
    "misc.th_item",
    "misc.th_details",
    "misc.th_stack",
    "misc.th_description",
    "misc.level_line",
    "misc.required_line",
    "misc.gold_line",
    "misc.max_line",
    "misc.group.crafting.title",
    "misc.group.body.title",
    "misc.group.quest.title",
    "misc.group.other.title",
    "misc.group.runes.summary",
    "misc.group.gems.summary",
    "misc.group.crafting.summary",
    "misc.group.terrt.summary",
    "misc.group.absol.summary",
    "misc.group.uberm.summary",
    "misc.group.keysr.summary",
    "misc.group.scrlt.summary",
    "misc.group.potis.summary",
    "misc.group.charm.summary",
    "misc.group.jewel.summary",
    "misc.group.amule.summary",
    "misc.group.rings.summary",
    "misc.group.body.summary",
    "misc.group.ammo.summary",
    "misc.group.quest.summary",
    "misc.group.other.summary",
    "areas.lvl_short",
    "areas.no_monster_pool",
    "areas.no_monster_pool_data",
    "areas.more_monsters",
    "areas.sparkly_chest",
    "areas.sparkly_chest_title",
    "areas.super_chest",
    "areas.super_chest_title",
    "areas.room_singular",
    "areas.room_plural",
    "areas.unknown_rooms",
    "areas.tiles_count",
    "areas.avg_short",
    "areas.density",
    "areas.elite_packs",
    "areas.special_chest",
    "areas.possible_immunities",
    "areas.monster_pool",
    "areas.no_matches",
    "areas.load_error",
    "merc.act_summary",
    "merc.types_level80",
    "merc.types_word",
    "merc.results_summary",
    "merc.hire_in",
    "merc.not_available",
    "merc.full_comparison",
    "merc.none_available",
    "merc.level_short",
    "merc.detail_results_suffix",
    "merc.section.stats",
    "merc.section.resistances",
    "merc.section.skills",
    "merc.stat.life",
    "merc.stat.defense",
    "merc.stat.ar",
    "merc.stat.strength",
    "merc.stat.dexterity",
    "merc.stat.min_damage",
    "merc.stat.max_damage",
    "merc.stat.basic_attack_weight",
    "merc.stat.fire",
    "merc.stat.cold",
    "merc.stat.lightning",
    "merc.stat.poison",
    "merc.skill_setting.level",
    "merc.skill_setting.chance",
    "merc.skill_setting.chance_per_lvl",
    "merc.skill_setting.lvl_per_lvl",
    "merc.skill_setting.mode",
    "mechanics.level_row",
    "mechanics.no_difficulty_changes",
    "mechanics.no_experience_changes",
    "bestiary.boss",
    "quality.unique",
    "quality.set",
    "quality.rare",
    "quality.magic",
    "drops.candidates_summary",
    "drops.total_weight",
    "drops.th_candidate",
    "drops.th_weight",
    "drops.th_odds",
    "drops.th_levels",
    "drops.lvl_prefix",
    "drops.req_prefix",
    "drop_sources.group_prefix",
    "drop_sources.level_prefix",
    "drop_sources.picks_prefix",
    "drop_sources.nodrop_prefix",
    "drop_sources.weight_inline",
    "drop_sources.count_inline",
    "drop_sources.more_entries",
    "drop_sources.no_entries",
    "drop_sources.more_sources",
    "drop_sources.no_sources",
    "drop_sources.nested_count",
    "drop_sources.nested_weight",
    "drop_sources.nested_parent",
    "search.no_matching_entries",
    "runewords.no_matches",
    "classes.skills_count",
    "skills.visible_count",
    "skills.empty",
    "skills.damage_heading",
    "skills.damage_aria",
    "skills.damage_points_line",
    "skills.damage_unavailable",
    "skills.section.base_info",
    "skills.section.procs",
    "skills.section.mechanics",
    "skills.section.formulas",
    "skills.section.synergies",
    "skills.section.linked_changes",
    "skills.pill.splash",
    "skills.pill.on_strike",
    "skills.pill.on_attack",
    "skills.pill.on_kill",
    "skills.pill.procs_unknown",
    "skills.pill.no_procs",
    "skills.wip_subtitle",
    "skills.tracked_effects",
    "skills.wip_body",
    "skills.table.effect",
    "skills.table.scaling",
    "skills.table.l20_soft10",
    "skills.table.cap",
    "skills.table.formula",
    "skills.fact.tooltip_description",
    "skills.fact.reqlevel",
    "skills.fact.maxlvl",
    "skills.fact.mana",
    "skills.fact.lvlmana",
    "skills.fact.etype",
    "skills.fact.missile_range",
    "skills.fact.skill_tree_page",
    "skills.fact.full_damage_targets",
    "skills.fact.ally_healing",
    "skills.fact.proc_melee_splash",
    "skills.fact.proc_on_striking",
    "skills.fact.proc_on_attack",
    "skills.fact.proc_on_kill",
    "skills.expand_all",
    "skills.collapse_all",
    "skills.tech_formulas",
    "skills.tree_other",
    "common.all",
    "common.reset_filters",
    "common.rows_count",
    "affixes.view_aria",
    "affixes.view_function",
    "affixes.view_cards",
    "affixes.noun_affixes",
    "affixes.noun_automagic",
    "affixes.empty",
    "affixes.prefixes_and_suffixes",
    "affixes.can_roll_rare_items",
    "affixes.th_level",
    "affixes.th_roll_range",
    "affixes.th_affix",
    "affixes.th_item_types",
    "affixes.eligibility_rare",
    "affixes.eligibility_magic",
    "affixes.prefix_label",
    "affixes.suffix_label",
    "affixes.excludes_label",
    "affixes.none_spawnable",
    "affixes.all_item_types",
    "affixes.yellow_label",
    "affixes.means_magic_rare",
    "affixes.blue_label",
    "affixes.means_magic_only",
    "affixes.prefixes",
    "affixes.suffixes",
    "affixes.can_roll_rares_in",
    "references.card_counts",
    "references.open_cta",
    "references.raw_coverage_title",
    "references.raw_coverage_desc",
    "references.tables_count",
    "references.open_coverage_cta",
    "references.th_name",
    "references.th_fields",
    "references.th_resolved_properties",
    "references.more_fields",
    "references.field_rows",
    "references.field_coverage",
    "references.field_status",
    "references.no_fields",
    "references.no_properties",
    "references.group.affixes.title",
    "references.group.affixes.desc",
    "references.group.affixes_cards.title",
    "references.group.affixes_by_function.title",
    "references.group.affixes_by_function.desc",
    "references.group.automagic.title",
    "references.group.automagic.desc",
    "references.group.monster_specials.title",
    "references.group.monster_specials.desc",
    "references.group.economy.title",
    "references.group.economy.desc",
    "references.group.states_shrines.title",
    "references.group.states_shrines.desc",
    "references.group.area_structure.title",
    "references.group.area_structure.desc",
    "references.group.skill_support.title",
    "references.group.skill_support.desc",
    "references.group.raw_coverage.title",
    "references.group.raw_coverage.desc",
    "references.table.magicprefix",
    "references.table.magicsuffix",
    "references.table.coverage",
    "references.table.automagic",
    "references.table.superuniques",
    "references.table.monprop",
    "references.table.monai",
    "references.table.monumod",
    "references.table.monlvl",
    "references.table.monstats2",
    "references.table.hireling",
    "references.table.npc",
    "references.table.gamble",
    "references.table.inventory",
    "references.table.states",
    "references.table.shrines",
    "references.table.overlay",
    "references.table.lvlmaze",
    "references.table.lvlprest",
    "references.table.lvlwarp",
    "references.table.monpreset",
    "references.table.objects",
    "references.table.skills",
    "references.table.skilldesc",
    "references.table.missiles",
    "references.table.monseq",
    "recipes.metric_total",
    "recipes.metric_craft",
    "recipes.metric_corruption",
    "recipes.metric_groups",
    "recipes.all_group_heading",
    "recipes.all_group_desc",
    "recipes.th_system",
    "recipes.th_category",
    "recipes.th_recipe",
    "recipes.th_inputs",
    "recipes.th_outputs",
    "recipes.th_notes",
    "recipes.corruptions_group_desc",
    "recipes.cards_count",
    "recipes.outcomes_count",
    "recipes.th_chance",
    "recipes.th_outcome",
    "recipes.th_roll",
    "recipes.item_types_count",
    "recipes.th_item_type",
    "recipes.th_variant",
    "recipes.th_ingredients",
    "recipes.th_fixed_properties",
    "recipes.th_result",
    "recipes.pierce_matrix_heading",
    "recipes.pierce_matrix_desc",
    "recipes.th_family",
    "recipes.th_eligible_types",
    "recipes.th_eligible_types_short",
    "recipes.raw_group_heading",
    "recipes.raw_group_desc",
    "recipes.th_description",
    "recipes.card.crafting.action",
    "recipes.card.crafting.title",
    "recipes.card.crafting.summary",
    "recipes.card.corruptions.action",
    "recipes.card.corruptions.title",
    "recipes.card.corruptions.summary",
    "recipes.card.pierce.action",
    "recipes.card.pierce.title",
    "recipes.card.pierce.summary",
    "recipes.card.reforge_upgrade.action",
    "recipes.card.reforge_upgrade.title",
    "recipes.card.reforge_upgrade.summary",
    "recipes.card.materials.action",
    "recipes.card.materials.title",
    "recipes.card.materials.summary",
    "recipes.card.all.action",
    "recipes.card.all.title",
    "recipes.card.all.summary",
    "recipes.card.raw.action",
    "recipes.card.raw.title",
    "recipes.card.raw.summary",
    "recipes.filter.crafting",
    "recipes.filter.corruptions",
    "recipes.filter.pierce",
    "recipes.filter.reforge_upgrade",
    "recipes.filter.materials",
    "recipes.filter.jewelry",
    "recipes.reforge.section.upgrades",
    "recipes.reforge.section.sockets",
    "recipes.reforge.section.reforge",
    "recipes.reforge.section.repair",
    "recipes.reforge.section.augments",
    "recipes.materials.section.rune_ladders",
    "recipes.materials.section.materials",
    "recipes.materials.section.quests",
    "recipes.crafting.filter.blood",
    "recipes.crafting.section.ascended-blood.title",
    "recipes.crafting.section.ascended-blood.summary",
    "recipes.crafting.section.classic-blood.title",
    "recipes.crafting.section.classic-blood.summary",
    "recipes.crafting.section.tablet-blood.title",
    "recipes.crafting.section.tablet-blood.summary",
    "recipes.crafting.filter.caster",
    "recipes.crafting.section.ascended-caster.title",
    "recipes.crafting.section.ascended-caster.summary",
    "recipes.crafting.section.classic-caster.title",
    "recipes.crafting.section.classic-caster.summary",
    "recipes.crafting.section.tablet-caster.title",
    "recipes.crafting.section.tablet-caster.summary",
    "recipes.crafting.filter.hit-power",
    "recipes.crafting.section.ascended-hit-power.title",
    "recipes.crafting.section.ascended-hit-power.summary",
    "recipes.crafting.section.classic-hit-power.title",
    "recipes.crafting.section.classic-hit-power.summary",
    "recipes.crafting.section.tablet-hit-power.title",
    "recipes.crafting.section.tablet-hit-power.summary",
    "recipes.crafting.filter.safety",
    "recipes.crafting.section.ascended-safety.title",
    "recipes.crafting.section.ascended-safety.summary",
    "recipes.crafting.section.classic-safety.title",
    "recipes.crafting.section.classic-safety.summary",
    "recipes.crafting.section.tablet-safety.title",
    "recipes.crafting.section.tablet-safety.summary",
    "history.dialog_title",
    "history.loading",
    "history.no_revisions",
    "history.load_error",
    "history.heading",
    "history.unavailable",
    "history.last_changed",
    "history.first_known_title",
    "history.view_revisions",
    "history.summary_count",
    "history.help",
    "history.coverage_gap",
    "history.event.current",
    "history.event.changed",
    "history.event.added",
    "history.event.first_recorded",
    "history.event.activation_changed",
    "history.event.removed",
    "history.event.reappeared",
    "history.event.recorded_after_gap",
    "history.event.source_gap",
)


class _SafeFormatDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + str(key) + "}"


def locale_display_name(locale: str) -> str:
    """Return the native human-readable label for a D2R locale code."""
    clean = str(locale or "").strip() or "enUS"
    return LOCALE_DISPLAY_NAMES.get(clean, clean)


def _strip_stat_label(value: str) -> str:
    clean = str(value or "").strip()
    for sep in (":", "："):
        if sep in clean:
            clean = clean.split(sep, 1)[0].strip()
    return clean


def _load_locale_file(locales_dir: str, locale: str) -> Dict[str, str]:
    path = os.path.join(locales_dir, f"{locale}.json")
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8-sig") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items()}


class WikiTranslator:
    """Resolves localized wiki UI chrome strings with D2R key reuse and enUS fallback."""

    def __init__(
        self,
        locale: str = "enUS",
        repo: Optional[D2RepositoryProtocol] = None,
        locales_dir: Optional[str] = None,
        resolved_strings: Optional[Dict[str, str]] = None,
    ):
        self.locale = str(locale or "enUS").strip() or "enUS"
        self.locales_dir = locales_dir or DEFAULT_LOCALES_DIR
        self.fallback_strings: Dict[str, str] = _load_locale_file(self.locales_dir, "enUS")
        self.strings: Dict[str, str] = dict(self.fallback_strings)

        if resolved_strings is not None:
            for key, value in resolved_strings.items():
                self.strings[str(key)] = str(value)
            return

        if repo is not None:
            for ui_key, (d2_key, strip_suffix) in D2_UI_STRING_KEYS.items():
                # Keep canonical enUS catalog overrides (e.g. compact "Def"/"Req Lvl") intact.
                if self.locale == "enUS" and ui_key in self.fallback_strings:
                    continue
                localized = resolve_localized_string(repo, d2_key)
                if not localized:
                    continue
                if strip_suffix:
                    localized = _strip_stat_label(localized)
                if localized:
                    self.strings[ui_key] = localized

        if self.locale != "enUS":
            locale_overrides = _load_locale_file(self.locales_dir, self.locale)
            self.strings.update(locale_overrides)

    def t(self, key: str, **kwargs: Any) -> str:
        template = self.strings.get(key) or self.fallback_strings.get(key) or key
        if not kwargs:
            return template
        return template.format_map(_SafeFormatDict(kwargs))

    def t_or(self, key: str, fallback: str, **kwargs: Any) -> str:
        en_canonical = self.fallback_strings.get(key)
        if self.locale == "enUS" or (en_canonical is not None and fallback != en_canonical):
            template = fallback
        else:
            template = self.strings.get(key) or en_canonical or fallback
        if not kwargs:
            return template
        return template.format_map(_SafeFormatDict(kwargs))

    def stat_label(self, row: Dict[str, Any]) -> str:
        raw_label = str(row.get("label") or "")
        if not raw_label:
            return ""
        stat_key = str(row.get("key") or "")
        i18n_key = STAT_ROW_I18N_KEYS.get(stat_key)
        if not i18n_key or self.locale == "enUS":
            return raw_label
        return self.t(i18n_key)

    def js_catalog(self, new_label: str = "BKDiablo", old_label: str = "Retail") -> Dict[str, str]:
        catalog: Dict[str, str] = {}
        for key in JS_UI_KEYS:
            value = self.strings.get(key) or self.fallback_strings.get(key) or key
            if key == "status.mod_only" and new_label:
                value = value.format_map(_SafeFormatDict({"new_label": new_label, "old_label": old_label}))
            catalog[key] = value
        return catalog

    def js_json(self, new_label: str = "BKDiablo", old_label: str = "Retail") -> str:
        raw = json.dumps(self.js_catalog(new_label=new_label, old_label=old_label), ensure_ascii=False)
        return raw.replace("</", "<\\/").replace("<!--", "<\\!--")

from __future__ import annotations
import contextlib
from typing import List, Dict, Optional, Any, Sequence, Tuple, Union
from d2lib.data.bases import load_bases_tables, parse_base_item_row
from d2lib.domain.bases import (
    BaseItemAnalysis,
    RawModGroup,
    analyze_base_families,
    analyze_base_item,
)
from d2lib.repository import (
    D2Repository,
    D2RepositoryProtocol,
    get_class_name_maps,
    resolve_canonical_string,
    resolve_localized_string,
)
from d2lib.models import AnalyzedItemDTO, PartialSetBonusDTO, PropertyDTO, RunewordDTO, BaseItemDTO, BaseItemFamilyDTO
from d2lib.services.base import socket_slot_labels
from d2lib.services.resolver import PropertyResolverService, resolve_property_sequence
from d2lib.services.item_types import ItemTypeTaxonomy
from d2lib.services.slots import iter_property_slots, leading_values


class ItemAnalyzerService:
    def __init__(self, repo: D2RepositoryProtocol, resolver: PropertyResolverService):
        self.repo = repo
        self.resolver = resolver
        self.armor = {row['code']: row for row in repo.get_excel_table('armor')}
        self.weapons = {row['code']: row for row in repo.get_excel_table('weapons')}
        self.misc = {row['code']: row for row in repo.get_excel_table('misc')}
        self.item_types = {row['Code']: row for row in repo.get_excel_table('itemtypes')}
        self.taxonomy = ItemTypeTaxonomy(repo)
        self.sets: Dict[str, Dict[str, str]] = {}
        for row in repo.get_excel_table('sets'):
            index_key = str(row.get('index', '')).strip()
            name_key = str(row.get('name', '')).strip()
            if index_key and index_key not in self.sets:
                self.sets[index_key] = row
            if name_key and name_key not in self.sets:
                self.sets[name_key] = row
        self.set_members_by_set: Dict[str, List[Dict[str, str]]] = {}
        for set_item_row in repo.get_excel_table('setitems'):
            s_id = str(set_item_row.get('set', '')).strip()
            if s_id:
                self.set_members_by_set.setdefault(s_id, []).append(set_item_row)
        self.gems = {row['code']: row for row in repo.get_excel_table('gems')}

    def _resolve_runeword_name(self, rw_key: str, comment_name: str) -> str:
        return resolve_localized_string(self.repo, rw_key) or comment_name or rw_key or "Unknown"

    def get_set_display_name(self, set_id: str) -> str:
        clean_id = str(set_id or '').strip()
        if not clean_id:
            return ''
        set_info = self.sets.get(clean_id, {})
        name_key = str(set_info.get('name') or clean_id).strip()
        return resolve_localized_string(self.repo, name_key) or name_key or clean_id

    def get_item_name(self, code: str) -> str:
        item = self.armor.get(code) or self.weapons.get(code) or self.misc.get(code)
        if item: return self.repo.get_string(item.get('namestr', '').strip() or item.get('name', '').strip()) or code
        return code

    def get_item_category(self, code: str) -> str:
        item = self.armor.get(code) or self.weapons.get(code) or self.misc.get(code)
        if not item:
            return "Miscellaneous"
        type_code = item.get('type', '').strip()
        if not type_code or type_code not in self.item_types:
            return "Miscellaneous"
        return self.taxonomy.label(type_code) or "Miscellaneous"

    def get_item_type_code(self, code: str) -> str:
        item = self.armor.get(code) or self.weapons.get(code) or self.misc.get(code)
        if not item:
            return ""
        return item.get('type', '').strip().lower()

    def get_unique_export_groups(self, raw_row: Dict[str, str]) -> Tuple[str, str, str]:
        """Returns (group_code, granular_code, granular_label) using itemtypes.txt codes."""
        item_code = str(raw_row.get('code', '') or '').strip()
        base = self.armor.get(item_code) or self.weapons.get(item_code) or self.misc.get(item_code) or {}
        if not base:
            return "other", "other", "Other"
        ui_code = self.taxonomy.ui_category_code(base)
        group_code = self.taxonomy.group_code(base)
        granular_code = ui_code or base.get('type', '').strip() or "other"
        granular_label = self.taxonomy.category_label(ui_code) if ui_code else self.get_item_category(item_code)
        return group_code, granular_code, granular_label

    def get_runeword_export_group(self, raw_row: Dict[str, str]) -> Tuple[str, str, str]:
        """Returns (bucket_key, base_code, base_label) dynamically from itemtypes.txt RunewordCategory1/Equiv."""
        itype1 = str(raw_row.get('itype1', '') or '').strip()
        if not itype1 or itype1 == 'xxx':
            return "other", "other", "Other"
        return self.taxonomy.runeword_export_bucket(itype1), itype1.lower(), self.taxonomy.label(itype1)

    def _game_properties(self, raw_props: Sequence[Tuple[str, str, str, str]]) -> List[PropertyDTO]:
        """Resolved properties of an item the game makes, without the rows it ignores: an
        unknown property code (Death's Touch's ``attskill``) or a row that gives nothing
        (a skill that does not exist, a 0 value). The game shows no line for them (#210)."""
        limit = getattr(self.resolver, "saved_item_values", None)
        with (limit() if callable(limit) else contextlib.nullcontext()):
            resolved = resolve_property_sequence(self.resolver, raw_props)
        return [prop for prop in resolved if prop.get("resolved_text") and not prop.get("is_unknown")]

    def analyze_unique(self, row: Dict[str, str]) -> AnalyzedItemDTO:
        idx = row.get('index', '').strip()
        item_code = row.get('code', '').strip()
        raw_props = list(iter_property_slots(row, "prop{i}", "par{i}", "min{i}", "max{i}", 12))
        props = self._game_properties(raw_props)
        return {
            "id": idx, "display_name": self.repo.get_string(idx),
            "canonical_name": resolve_canonical_string(self.repo, idx) or idx,
            "base_item": self.get_item_name(item_code),
            "item_type": self.get_item_category(item_code), "item_type_code": self.get_item_type_code(item_code),
            "lvl_req": row.get('lvl req', '0'), "properties": props, "raw_row": row
        }

    def analyze_runeword(self, row: Dict[str, str]) -> RunewordDTO:
        rw_key = str(row.get('Name', '')).strip()
        comment_name = str(row.get('*Rune Name', '')).strip()
        name = self._resolve_runeword_name(rw_key, comment_name)
        canonical_name = resolve_canonical_string(self.repo, rw_key) or comment_name or rw_key or "Unknown"
        runes = []
        rune_levels = []
        for i in range(1, 7):
            r_code = row.get(f'Rune{i}', '').strip()
            if r_code and r_code != 'xxx':
                clean_rune_name = self.repo.get_string(f"{r_code}L")
                runes.append(clean_rune_name or self.get_item_name(r_code))
                try:
                    rune_levels.append(int(self.misc.get(r_code, {}).get("levelreq", "") or 0))
                except ValueError:
                    pass
        raw_props = list(iter_property_slots(row, "T1Code{i}", "T1Param{i}", "T1Min{i}", "T1Max{i}", 7, stop_at_empty=True))
        props = self._game_properties(raw_props)

        base_type_codes: List[str] = []
        base_items: List[str] = []
        # The game reads a runeword's item types up to the first empty column.
        for base_type in leading_values(row, "itype{i}", 6)[0]:
            base_type_codes.append(base_type)
            base_items.append(self._runeword_base_item_label(base_type))
        rune_properties = self._resolve_runeword_rune_properties(row, base_type_codes)

        return {
            "id": rw_key or name,
            "name": name, "canonical_name": canonical_name,
            "runes": runes, "base_items": base_items,
            "required_level": str(max(rune_levels)) if rune_levels else "",
            "properties": props, "rune_properties": rune_properties, "raw_row": row
        }

    def _runeword_base_item_label(self, type_code: str) -> str:
        return self.taxonomy.label(type_code)

    def _socket_slot_labels(self) -> Dict[str, str]:
        return socket_slot_labels(self.repo)

    def _resolve_runeword_rune_properties(
        self,
        row: Dict[str, str],
        item_type_codes: Union[str, Sequence[str]],
    ) -> List[Dict[str, Any]]:
        raw_codes = [item_type_codes] if isinstance(item_type_codes, str) else list(item_type_codes)
        socket_groups: List[str] = []
        for type_code in raw_codes:
            group = self._runeword_socket_group(type_code)
            if group and group not in socket_groups:
                socket_groups.append(group)
        if not socket_groups:
            return []

        multi_slot = len(socket_groups) > 1
        slot_labels = self._socket_slot_labels() if multi_slot else {}
        results: List[Dict[str, Any]] = []
        for socket_group in socket_groups:
            for i in range(1, 7):
                rune_code = row.get(f'Rune{i}', '').strip()
                if not rune_code or rune_code == 'xxx':
                    continue

                gem_row = self.gems.get(rune_code)
                if not gem_row:
                    continue

                raw_rune_props = list(iter_property_slots(
                    gem_row,
                    f"{socket_group}Mod" + "{i}" + "Code",
                    f"{socket_group}Mod" + "{i}" + "Param",
                    f"{socket_group}Mod" + "{i}" + "Min",
                    f"{socket_group}Mod" + "{i}" + "Max",
                    3,
                    stop_at_empty=True,
                ))
                properties = resolve_property_sequence(self.resolver, raw_rune_props)

                if properties:
                    entry: Dict[str, Any] = {
                        "rune": self.repo.get_string(f"{rune_code}L") or self.get_item_name(rune_code),
                        "properties": properties,
                        # Always carry the socket group so comparison keys are stable
                        # across single-slot and multi-slot runewords; only the display
                        # label is gated on multi_slot.
                        "socket_group": socket_group,
                    }
                    if multi_slot:
                        entry["slot_label"] = slot_labels[socket_group]
                    results.append(entry)
        return results

    def _runeword_socket_group(self, item_type_code: str) -> str:
        categories = self._item_type_runeword_categories(item_type_code)
        if categories & {"r_mel", "r_mis"}:
            return "weapon"
        if "r_off" in categories:
            return "shield"
        if categories & {"r_arm", "r_hel"}:
            return "helm"
        chain = set(self.taxonomy.chain(item_type_code))
        if chain & {
            "weap", "mele", "miss", "swor", "axe", "mace", "club", "hamm",
            "scep", "wand", "staf", "bow", "xbow", "spea", "pole", "knif",
            "jave", "tkni", "taxe", "h2h", "h2h2", "orb", "abow", "aspe", "ajav",
            "amaz", "assn", "sorc",
        }:
            return "weapon"
        if chain & {"shld", "shie", "ashd", "head", "grim", "pala", "necr"}:
            return "shield"
        if chain & {"tors", "helm", "circ", "pelt", "phlm", "armo", "barb", "drui"}:
            return "helm"
        return ""

    def _item_type_runeword_categories(self, item_type_code: str, seen: Optional[set[str]] = None) -> set[str]:
        if not item_type_code:
            return set()
        seen = seen or set()
        if item_type_code in seen:
            return set()
        seen.add(item_type_code)

        item_type = self.item_types.get(item_type_code, {})
        categories = {
            category
            for category in [
                item_type.get('RunewordCategory1', '').strip(),
                item_type.get('RunewordCategory2', '').strip(),
            ]
            if category
        }
        for equiv_key in ['Equiv1', 'Equiv2']:
            categories.update(self._item_type_runeword_categories(item_type.get(equiv_key, '').strip(), seen))
        return categories

    def analyze_set_item(self, row: Dict[str, str]) -> AnalyzedItemDTO:
        idx = row.get('index', '').strip()
        raw_props = [
            (row.get(f'prop{i}', ''), row.get(f'par{i}', ''), row.get(f'min{i}', ''), row.get(f'max{i}', ''))
            for i in range(1, 10)
            if row.get(f'prop{i}', '').strip() and row.get(f'prop{i}', '').strip() != 'xxx'
        ]
        props = self._game_properties(raw_props)

        # Partial Set Bonuses (on the item itself) driven by add func:
        # 0 / empty = always active on item; 1 = specific partner items; 2 = equipped piece count.
        set_id = row.get('set', '').strip()
        add_func = str(row.get('add func', '') or '').strip()
        partial_props: List[PartialSetBonusDTO] = []
        partners = [
            member for member in self.set_members_by_set.get(set_id, [])
            if str(member.get('index', '')).strip() != idx
        ]
        for i in range(1, 6):
            raw_piece_props = [
                (
                    row.get(f'aprop{i}{suffix}', ''),
                    row.get(f'apar{i}{suffix}', ''),
                    row.get(f'amin{i}{suffix}', ''),
                    row.get(f'amax{i}{suffix}', ''),
                )
                for suffix in ['a', 'b']
                if row.get(f'aprop{i}{suffix}', '').strip()
                and row.get(f'aprop{i}{suffix}', '').strip() not in ('xxx', '0')
            ]
            piece_properties = self._game_properties(raw_piece_props)
            if not piece_properties:
                continue
            if add_func in ('', '0'):
                props.extend(piece_properties)
            elif add_func == '1':
                bonus: PartialSetBonusDTO = {
                    "count": 2,
                    "properties": piece_properties,
                }
                if i - 1 < len(partners):
                    partner_idx = str(partners[i - 1].get('index', '')).strip()
                    if partner_idx:
                        bonus["partner_id"] = partner_idx
                        bonus["partner_name"] = self.repo.get_string(partner_idx) or partner_idx
                partial_props.append(bonus)
            else:
                partial_props.append({
                    "count": i + 1,
                    "properties": piece_properties,
                })

        set_info = self.sets.get(set_id, {})
        is_expansion = set_info.get('version', '0') != '0'

        item_code = row.get('item', '').strip()
        return {
            "id": idx, "display_name": self.repo.get_string(idx),
            "canonical_name": resolve_canonical_string(self.repo, idx) or idx,
            "base_item": self.get_item_name(item_code),
            "item_type": self.get_item_category(item_code), "item_type_code": self.get_item_type_code(item_code),
            "lvl_req": row.get('lvl req', '0'),
            "properties": props,
            "partial_set_properties": partial_props if partial_props else None,
            "set_name": self.get_set_display_name(set_id),
            "is_expansion": is_expansion,
            "raw_row": row,
        }

class BaseItemAnalyzerService:
    """Compatibility facade delegating base-item parsing and math to Backend/Business."""

    TIER_STRING_KEYS: Dict[str, str] = {
        "normal": "LootFilterNormalQuality",
        "exceptional": "LootFilterExceptionalQuality",
        "elite": "LootFilterEliteQuality",
    }

    def __init__(self, repo: D2RepositoryProtocol, resolver: Optional[PropertyResolverService]):
        self.repo = repo
        self.resolver = resolver
        self._tables = load_bases_tables(repo)
        self._item_types_by_code = {t.code: t for t in self._tables.item_types}
        self._automagic_by_group: Dict[str, List[Any]] = {}
        for rec in self._tables.automagic:
            if rec.group:
                self._automagic_by_group.setdefault(rec.group, []).append(rec)
        self.taxonomy = ItemTypeTaxonomy(repo)
        _, self.class_names = get_class_name_maps(repo)

    def analyze_base_items(self) -> List[BaseItemFamilyDTO]:
        families: List[BaseItemFamilyDTO] = []
        for fam in analyze_base_families(self._tables):
            items_dto = [self._analysis_to_dto(member) for member in fam.members]
            if not items_dto:
                continue
            group = self.taxonomy.group_label(fam.group_key)
            class_tags = self._family_class_tags(items_dto)
            families.append({
                "name": items_dto[0]["name"],
                "group": group,
                "group_key": fam.group_key,
                "summary": self._family_summary(items_dto, group, class_tags, fam.max_sockets),
                "class_tags": class_tags,
                "class_codes": list(fam.class_codes),
                "max_sockets": fam.max_sockets,
                "search_text": self._family_search_text(items_dto, group, class_tags),
                "members": items_dto,
            })

        return sorted(
            families,
            key=lambda x: ((x["members"][0].get("canonical_name") or x["name"]).casefold(), x["members"][0]["code"]),
        )

    def _analyze_item(self, row: Dict[str, str], tier: str) -> BaseItemDTO:
        parsed = parse_base_item_row(row)
        if parsed is None:
            raise ValueError("Base item row is missing 'code'")
        analysis = analyze_base_item(
            parsed,
            tier,
            self._tables,
            item_types_by_code=self._item_types_by_code,
            automagic_by_group=self._automagic_by_group,
        )
        return self._analysis_to_dto(analysis, raw_row=row)

    def _analysis_to_dto(
        self,
        analysis: BaseItemAnalysis,
        *,
        raw_row: Optional[Dict[str, str]] = None,
    ) -> BaseItemDTO:
        name = self.repo.get_string(analysis.name_key) or analysis.name_key or analysis.code
        canonical_name = (
            resolve_canonical_string(self.repo, analysis.name_key)
            or analysis.fallback_name
            or analysis.code
        )
        type_name = self.taxonomy.label(analysis.type_code) if analysis.type_code else ""
        type_categories = self._type_categories_for_item_type_chain(analysis.visible_type_codes)
        loot_row = (
            raw_row
            if raw_row is not None
            else {"type": analysis.type_code, "type2": ""}
        )
        loot_category = self.taxonomy.category(loot_row) if raw_row is not None else (
            self.taxonomy.category_label(analysis.loot_category_key)
            if analysis.loot_category_key != "other"
            else "Other"
        )
        class_restriction = (
            self.class_names.get(analysis.class_restriction_code, analysis.class_restriction_code)
            if analysis.class_restriction_code
            else ""
        )
        staffmod_class = (
            self.class_names.get(analysis.staffmod_class_code, analysis.staffmod_class_code)
            if analysis.staffmod_class_code
            else ""
        )

        inherent_stats = self._resolve_inherent_stats(analysis.inherent_mods)
        auto_prefix_stats = self._resolve_mod_group_list(analysis.auto_prefix_raw_mods)
        auto_prefix_summary = self._resolve_mod_group_list(analysis.auto_prefix_collapsed_mods)
        quality_bonus_stats = self._resolve_mod_group_list(analysis.quality_bonus_raw_mods)
        quality_bonus_summary = self._resolve_mod_group_list(analysis.quality_bonus_collapsed_mods)

        return {
            "code": analysis.code,
            "name": name,
            "canonical_name": canonical_name,
            "icon_key": analysis.icon_key,
            "icon_src": "",
            "type": type_name,
            "loot_category_key": analysis.loot_category_key,
            "loot_category": loot_category,
            "type_codes": list(analysis.type_codes),
            "type_categories": type_categories,
            "level": analysis.level,
            "level_req": analysis.level_req,
            "defense_min": analysis.defense_min,
            "defense_max": analysis.defense_max,
            "damage_min": analysis.damage_min,
            "damage_max": analysis.damage_max,
            "two_hand_damage_min": analysis.two_hand_damage_min,
            "two_hand_damage_max": analysis.two_hand_damage_max,
            "throw_damage_min": analysis.throw_damage_min,
            "throw_damage_max": analysis.throw_damage_max,
            "damage_kind": analysis.damage_kind,
            "two_handed_only": analysis.two_handed_only,
            "str_req": analysis.str_req,
            "dex_req": analysis.dex_req,
            "block": analysis.block,
            "sockets": analysis.sockets,
            "max_sockets_by_ilvl": dict(analysis.max_sockets_by_ilvl),
            "class_restriction_code": analysis.class_restriction_code,
            "class_restriction": class_restriction,
            "staffmod_class_code": analysis.staffmod_class_code,
            "staffmod_class": staffmod_class,
            "magic_level": analysis.magic_level,
            "inherent_stats": inherent_stats,
            "auto_prefix_stats": auto_prefix_stats,
            "auto_prefix_summary": auto_prefix_summary,
            "quality_bonus_stats": quality_bonus_stats,
            "quality_bonus_summary": quality_bonus_summary,
            "speed": analysis.speed,
            "durability": analysis.durability,
            "tier_key": analysis.tier_key,
            "tier": self.tier_label(self.repo, analysis.tier_key),
        }

    def _resolve_mod_group_list(self, mod_groups: Sequence[RawModGroup]) -> List[str]:
        if self.resolver is None or not mod_groups:
            return []
        result: List[str] = []
        seen: set[str] = set()
        for mods in mod_groups:
            parts: List[str] = []
            for code, param, min_v, max_v in mods:
                res = self.resolver.resolve_property(code, param, min_v, max_v)
                stat_text = str(res.get("resolved_text", "") or "").strip()
                if stat_text:
                    parts.append(stat_text)
            combined = " / ".join(parts)
            if combined and combined not in seen:
                result.append(combined)
                seen.add(combined)
        return result

    def _resolve_inherent_stats(self, inherent_mods: Sequence[RawModGroup]) -> List[str]:
        stats: List[str] = []
        for mods in inherent_mods:
            if mods == (("dmg-undead", "", "50", "50"),):
                undead_text = ""
                if self.resolver is not None:
                    res = self.resolver.resolve_property("dmg-undead", "", "50", "50")
                    candidate = str(res.get("resolved_text", "") or "").strip()
                    if candidate and not candidate.startswith("Unknown property"):
                        undead_text = candidate
                if not undead_text:
                    mod_str = resolve_localized_string(self.repo, "ModStr4f")
                    if mod_str:
                        undead_text = mod_str.replace("%+d", "+50").replace("%d", "50").replace("%%", "%")
                stats.append(undead_text or "+50% Damage to Undead")
            else:
                stats.extend(self._resolve_mod_group_list((mods,)))
        return stats

    def _type_categories_for_item_type_chain(self, visible_type_codes: Sequence[str]) -> List[str]:
        categories: List[str] = []
        seen: set[str] = set()
        for code in visible_type_codes:
            label = self.taxonomy.label(code)
            key = label.lower()
            if label and key not in seen:
                categories.append(label)
                seen.add(key)
        return categories

    @staticmethod
    def is_weapon_item(item: BaseItemDTO) -> bool:
        return item.get("defense_min") is None

    @classmethod
    def tier_label(cls, repo: D2RepositoryProtocol, tier_key: str) -> str:
        clean = str(tier_key or "normal").strip().lower()
        str_key = cls.TIER_STRING_KEYS.get(clean)
        if str_key:
            resolved = resolve_localized_string(repo, str_key)
            if resolved:
                return resolved
        return clean.title() if clean else ""

    @classmethod
    def tier_options(cls, families: List[BaseItemFamilyDTO]) -> List[Dict[str, str]]:
        present: Dict[str, str] = {}
        for family in families:
            for item in family["members"]:
                key = str(item.get("tier_key") or item.get("tier") or "").strip().lower()
                if not key:
                    continue
                label = str(item.get("tier") or key).strip()
                if key not in present or label:
                    present[key] = label or key
        order = {key: idx for idx, key in enumerate(cls.TIER_STRING_KEYS)}
        return [
            {"key": key, "label": present[key]}
            for key in sorted(present, key=lambda k: (order.get(k, len(order)), k))
        ]

    @classmethod
    def speed_options(cls, families: List[BaseItemFamilyDTO]) -> List[Dict[str, str]]:
        speeds = sorted(
            {
                int(item["speed"])
                for family in families
                for item in family["members"]
                if cls.is_weapon_item(item)
            }
        )
        return [{"key": str(speed), "label": str(speed)} for speed in speeds]

    @staticmethod
    def _family_class_tags(items: List[BaseItemDTO]) -> List[str]:
        tags = {
            tag
            for item in items
            for tag in (item["class_restriction"], item["staffmod_class"])
            if tag
        }
        return sorted(tags)

    @staticmethod
    def _family_summary(
        items: List[BaseItemDTO],
        group: str,
        class_tags: List[str],
        max_sockets: int,
    ) -> str:
        tiers = " / ".join(item["name"] for item in items)
        details = [group]
        if class_tags:
            details.append(", ".join(class_tags))
        details.append(f"up to {max_sockets} socket{'s' if max_sockets != 1 else ''}")
        fastest = min((item["speed"] for item in items), default=0)
        if fastest < 0:
            details.append(f"fastest speed {fastest}")
        return f"{tiers}. {'; '.join(details)}."

    @staticmethod
    def _family_search_text(items: List[BaseItemDTO], group: str, class_tags: List[str]) -> str:
        parts: List[str] = [group, " ".join(class_tags)]
        for item in items:
            parts.extend(
                [
                    item["name"],
                    item["code"],
                    item["type"],
                    " ".join(item["type_categories"]),
                    item["tier"],
                    item["class_restriction"],
                    item["staffmod_class"],
                    "Two Handed" if item["two_handed_only"] else "",
                    str(item["level"]),
                    str(item["level_req"]),
                    str(item["sockets"]),
                    str(item["speed"]),
                    " ".join(item["inherent_stats"]),
                    " ".join(item["auto_prefix_summary"]),
                    " ".join(item["quality_bonus_summary"]),
                ]
            )
        return " ".join(part for part in parts if part)

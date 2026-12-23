from __future__ import annotations
from typing import List, Dict, TypedDict, Optional, Any, NamedTuple, NotRequired, Tuple


def property_identity(code: str, param: str) -> Tuple[str, str]:
    """Matching key for a property: (code, param), except that poison/cold match by code alone.

    For ``dmg-pois``/``dmg-cold`` the ``param`` is a *duration* (part of the value),
    not an identity attribute, so it must not break before/after row pairing.
    """
    if code in {"dmg-pois", "dmg-cold"}:
        return (code, "")
    return (code, param)


class PropertySignature(NamedTuple):
    """Typed property signature separating identity (code) from value (param/min/max)."""

    code: str
    param: str
    min_val: str
    max_val: str

    @property
    def identity(self) -> Tuple[str, str]:
        """Matching key (which before/after property pairs up)."""
        return property_identity(self.code, self.param)

    @property
    def value(self) -> Tuple[str, str, str]:
        """Value portion (param + min + max), for change detection."""
        return (self.param, self.min_val, self.max_val)

    def as_dict(self) -> Dict[str, str]:
        """Keyed JSON form (no positional arrays)."""
        return {"code": self.code, "param": self.param, "min_val": self.min_val, "max_val": self.max_val}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PropertySignature":
        return cls(
            str(data.get("code", "") or ""),
            str(data.get("param", "") or ""),
            str(data.get("min_val", "") or ""),
            str(data.get("max_val", "") or ""),
        )


class ItemPropertySignature(NamedTuple):
    """Signature for comparing a resolved item property (tagged ``struct`` vs ``text``).

    Built by :meth:`build`; both the item-diff report and the wiki comparison sort and
    compare these, so the fields are ordered to keep ``kind/code/param`` first (the
    detail fields only matter within the same kind).
    """

    kind: str
    code: str
    param: str
    min_val: str
    max_val: str
    resolved_text: str
    numeric_values: Tuple[float, ...]

    @classmethod
    def build(cls, prop: Dict[str, Any]) -> "ItemPropertySignature":
        code = str(prop.get("canonical_code") or prop.get("code") or "").strip().lower()
        param = str(prop.get("parameter_key") or prop.get("param", "") or "").strip().lower()
        structured = any(key in prop for key in ("min_val", "max_val", "numeric_values", "parameter_key"))
        if structured:
            if code.startswith("randclassskill") and not str(prop.get("parameter_key") or "").strip():
                return cls("struct", code, "", "", "", "", tuple(prop.get("numeric_values") or ()))
            return cls(
                "struct", code, param,
                str(prop.get("min_val", "")).strip(), str(prop.get("max_val", "")).strip(), "", (),
            )
        return cls("text", code, param, "", "", str(prop.get("resolved_text", "")).strip(), ())


class _PropertyDTORequired(TypedDict):
    code: str
    param: str
    min_val: str
    max_val: str
    resolved_text: str


class PropertyDTO(_PropertyDTORequired, total=False):
    canonical_code: str
    stats: List[str]
    label: str
    numeric_values: List[float]
    parameter_key: str
    base_text: str
    is_unknown: bool

class _PartialSetBonusDTORequired(TypedDict):
    count: int
    properties: List[PropertyDTO]


class PartialSetBonusDTO(_PartialSetBonusDTORequired, total=False):
    partner_id: str
    partner_name: str

class _AnalyzedItemDTORequired(TypedDict):
    id: str
    display_name: str
    base_item: str
    item_type: str
    lvl_req: str
    properties: List[PropertyDTO]
    partial_set_properties: Optional[List[PartialSetBonusDTO]]
    set_name: Optional[str]
    raw_row: Dict[str, str]


class AnalyzedItemDTO(_AnalyzedItemDTORequired, total=False):
    item_type_code: str
    canonical_name: str


class _RunewordDTORequired(TypedDict):
    id: str
    name: str
    runes: List[str]
    base_items: List[str]
    required_level: str
    properties: List[PropertyDTO]
    rune_properties: List[Dict[str, Any]]
    raw_row: Dict[str, str]


class RunewordDTO(_RunewordDTORequired, total=False):
    canonical_name: str

class ExcelDiffRowDTO(TypedDict):
    bk_new: Any
    bt_old: Any

class ExcelDiffDTO(TypedDict):
    filename: str
    key_used: str
    added_cols: List[str]
    removed_cols: List[str]
    added_rows: List[str]
    removed_rows: List[str]
    modified_rows: Dict[str, Dict[str, ExcelDiffRowDTO]]

class ItemDiffDTO(TypedDict):
    added: Dict[str, AnalyzedItemDTO]
    removed: Dict[str, AnalyzedItemDTO]
    modified: Dict[str, Dict[str, Any]] # Detailed diff structure

class CubeRecipeDTO(TypedDict):
    id: str
    description: str
    enabled: bool
    inputs: List[str]
    outputs: List[str]
    raw_row: Dict[str, str]
    # 0-based cubemain.txt data row (the game's recipe index); None for condensed cards.
    row_index: NotRequired[Optional[int]]
    # True for synthetic rows that merge several cubemain rows into one card.
    condensed: NotRequired[bool]

class CubeRecipeGroupDTO(TypedDict):
    id: str
    name: str
    summary: str
    action: str
    order: int
    corruption_summaries: List[Dict[str, Any]]
    recipes: List[CubeRecipeDTO]

class SkillEffectDTO(TypedDict):
    label: str
    scaling: str
    l1: str
    l10: str
    l20: str
    l30: str
    limit: str

class SkillSynergyDTO(TypedDict):
    name: str
    effect: str

class SkillDTO(TypedDict):
    id: str
    name: str
    effects: List[SkillEffectDTO]
    synergies: List[SkillSynergyDTO]
    raw_row: Dict[str, str]

class SkillTreeDTO(TypedDict):
    class_name: str
    skills: List[SkillDTO]

class _BaseItemDTORequired(TypedDict):
    code: str
    name: str
    icon_key: str
    icon_src: str
    type: str
    type_categories: List[str]
    loot_category: str
    type_codes: List[str]
    level: int
    level_req: int
    defense_min: Optional[int]
    defense_max: Optional[int]
    damage_min: Optional[int]
    damage_max: Optional[int]
    two_hand_damage_min: Optional[int]
    two_hand_damage_max: Optional[int]
    throw_damage_min: Optional[int]
    throw_damage_max: Optional[int]
    two_handed_only: bool
    str_req: int
    dex_req: int
    block: int
    sockets: int
    max_sockets_by_ilvl: Dict[str, int]
    class_restriction: str
    staffmod_class: str
    magic_level: int
    inherent_stats: List[str]
    auto_prefix_stats: List[str]
    auto_prefix_summary: List[str]
    quality_bonus_stats: List[str]
    quality_bonus_summary: List[str]
    speed: int
    durability: int
    tier: str # Localized tier label (Normal, Exceptional, Elite)

class BaseItemDTO(_BaseItemDTORequired, total=False):
    tier_key: str # Canonical tier key: normal, exceptional, elite
    loot_category_key: str
    class_restriction_code: str
    staffmod_class_code: str
    canonical_name: str
    damage_kind: str


class _BaseItemFamilyDTORequired(TypedDict):
    name: str
    group: str
    summary: str
    class_tags: List[str]
    max_sockets: int
    search_text: str
    members: List[BaseItemDTO]


class BaseItemFamilyDTO(_BaseItemFamilyDTORequired, total=False):
    group_key: str
    class_codes: List[str]

class _MonsterDTORequired(TypedDict):
    id: str
    name: str
    level_norm: int
    level_nm: int
    level_hell: int
    hp_norm: str
    hp_nm: str
    hp_hell: str
    resists_hell: Dict[str, int]
    immunities_hell: List[str]
    spawn_areas: List[str]
    is_boss: bool
    is_unique: bool
    status: str
    changed_fields: List[str]


class MonsterDTO(_MonsterDTORequired, total=False):
    immunity_labels_hell: List[str]
    immunity_details_hell: List[Dict[str, str]]
    canonical_name: str

class MonsterActGroupDTO(TypedDict):
    act: str
    monsters: List[MonsterDTO]

class _MiscItemDTORequired(TypedDict):
    code: str
    name: str
    icon_key: str
    icon_src: str
    type: str
    level: int
    level_req: int
    stackable: bool
    max_stack: int
    cost: int
    description: str
    category: str
    status: str
    socket_effects: Dict[str, List[str]]


class MiscItemDTO(_MiscItemDTORequired, total=False):
    category_key: str
    socket_effects_by_slot: Dict[str, List[str]]
    socket_slot_labels: Dict[str, str]
    canonical_name: str


class _MiscGroupDTORequired(TypedDict):
    category: str
    summary: str
    order: int
    source_categories: List[str]
    members: List[MiscItemDTO]


class MiscGroupDTO(_MiscGroupDTORequired, total=False):
    category_key: str
    anchor: str

class SetFamilyDTO(TypedDict):
    id: str
    anchor: str
    name: str
    summary: str
    set_bonuses: List[Dict[str, Any]] # Aligned diff
    members: List[AnalyzedItemDTO]
    status: str # added, modified, unchanged
    search_text: str

class MechanicsDTO(TypedDict):
    difficulty_levels: List[Dict[str, Any]]
    experience_table: List[Dict[str, str]]

class MechanicsSummaryDTO(TypedDict):
    experience_changes: List[Dict[str, Any]]
    difficulty_changes: List[Dict[str, Any]]
    skill_changes: List[Dict[str, Any]]
    missile_changes: List[Dict[str, Any]]
    charstat_changes: List[Dict[str, Any]]
    property_changes: List[Dict[str, Any]]
    itemstat_changes: List[Dict[str, Any]]
    gamble_changes: List[Dict[str, Any]]

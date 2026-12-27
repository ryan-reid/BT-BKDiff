from __future__ import annotations
import re
from typing import List, Dict, Optional, Any, Tuple
from d2lib.repository import (
    D2Repository,
    D2RepositoryProtocol,
    get_class_name_maps,
    resolve_canonical_string,
    resolve_element_name,
    resolve_localized_string,
)
from d2lib.models import SkillTreeDTO, SkillDTO, SkillEffectDTO, SkillSynergyDTO
from d2lib.game_math import FRAMES_PER_SECOND, apply_hitshift, calculate_poison_damage_total, diminishing_return, parse_param_pair
from d2lib.calc_eval import effective_formula, eval_d2_calc as _eval_d2_calc_expr
from d2lib.skill_engine import LEVEL_BRACKETS
from d2lib.utils import slugify, strip_markdown

_MANA_SYMBOLS = frozenset({"usmc", "mps", "manc", "manv"})


_DURATION_DESCLINES = frozenset({"12", "31"})
_RANGE_DESCLINES = frozenset({"34", "41", "75"})
_PER_SECOND_DAMAGE_KEYS = frozenset({
    "strskillfiredamageaveragepersecond",
    "strskillcolddamageaveragepersecond",
    "strskillmagicdamageaveragepersecond",
})
_DURATION_TEXT_KEYS = frozenset({
    "strskill13",
    "strskill20",
    "strskill29",
    "strskill62",
    "strskill63",
    "strskill82",
    "strskillcoldlengthsingular",
    "strskillfreezelengthsingular",
    "strskillpoisonlengthsingular",
    "strskillfiredurationsingular",
    "strskilldurationsingular",
    "strskilldurationsingular2",
    "strskilldurationrange",
    "strskillcastingdelaysingular",
    "strskillcastingdelayplural",
    "strskillblazeduration",
    "strskilleffectlengthsingular",
    "strskilleffectlength",
    "hexenemyduration",
    "shadowmasterymiasmadurationincrease",
})
_DISTANCE_TEXT_KEYS = frozenset({
    "strskill18",
    "strskill56",
    "strskill58",
    "strskillradiussingular",
    "strskillrangesingular",
    "eskillbladesofice2",
    "eskillfistsoffire2",
    "shadowmasteryabyssrangeincrease",
    "shadowmasterymiasmarangeincrease",
})
_POISON_DURATION_KEYS = frozenset({"strskillpoisonlengthsingular", "strskill63"})
_COLD_DURATION_KEYS = frozenset({"strskillcoldlengthsingular", "strskill13"})
_PRINTF_TOKEN_RE = re.compile(r"%\+?d")
_PLACEHOLDER_STRIP_RE = re.compile(r"%\+?d\s*[-~]\s*%\+?d|-%\+?d|%\+?d(?:%%|%)?|%s")


# Per-level damage columns by table (D2MOO SkillsTbls / MissilesTbls loaders). The two tables
# name their elemental columns differently: skills.txt EMinLev1..5, missiles.txt MinELev1..5.
_SKILL_LEVEL_COLUMNS = {"MinDam": "MinLevDam", "MaxDam": "MaxLevDam", "EMin": "EMinLev", "EMax": "EMaxLev"}
_MISSILE_LEVEL_COLUMNS = {"MinDamage": "MinLevDam", "MaxDamage": "MaxLevDam", "EMin": "MinELev", "EMax": "MaxELev"}


def _is_missile_row(row: Dict[str, str]) -> bool:
    return "Missile" in row and "skill" not in row


def _level_damage_root(row: Dict[str, str], base_col: str) -> str:
    """Return the per-level column prefix (without 1..5) for a base damage column of ``row``."""
    table = _MISSILE_LEVEL_COLUMNS if _is_missile_row(row) else _SKILL_LEVEL_COLUMNS
    return table.get(base_col, "")


def _elev_len_brackets(s: Dict[str, str]) -> Tuple[int, int, int]:
    """Return per-level duration bonuses for levels 2-8, 9-16 and 17+.

    The game parses a blank ``ELevLen2``/``ELevLen3`` cell as 0 (D2MOO
    ``SKILLS_GetElementalLength``), so a blank bracket adds nothing rather
    than repeating the previous bracket.
    """
    return tuple(int(str(s.get(f"ELevLen{i}", "") or "").strip() or 0) for i in (1, 2, 3))  # type: ignore[return-value]


def _level_bracket(level: int, thresholds: Tuple[int, ...] = LEVEL_BRACKETS) -> int:
    """Return the 1-based D2 skills.txt level bracket for a character level."""
    for idx, threshold in enumerate(thresholds, start=1):
        if level < threshold:
            return idx
    return len(thresholds) + 1


def _resolve_shared_symbol(s: Dict[str, str], lvl: int, var: str) -> Tuple[Any, bool]:
    """Resolve symbols whose formula is identical across both formula engines.

    Returns ``(value, handled)``.
    """
    ln_m = re.match(r"ln(\d+)", var)
    if ln_m:
        p1, p2 = parse_param_pair(ln_m.group(1))
        return int(s.get(f"Param{p1}", "0") or "0") + (lvl - 1) * int(s.get(f"Param{p2}", "0") or "0"), True
    dm_m = re.match(r"dm(\d+)", var)
    if dm_m:
        p1_idx, p2_idx = parse_param_pair(dm_m.group(1))
        p1 = int(s.get(f"Param{p1_idx}", "0") or "0")
        p2 = int(s.get(f"Param{p2_idx}", "0") or "0")
        return diminishing_return(lvl, p1, p2), True
    if var == "mps":
        # Mana per second: ((Mana + (lvl-1)*LevelMana) * 25 / 2) << ManaShift >> 8. D2MOO's
        # case 22 (1.10) multiplies only Mana by 25; the D2R tooltip scales the whole cost
        # (Inferno 7 at 13 and 8 at 20, Bind Demon 12 at 17 and 13 at 20) (#200).
        val = ((int(s.get("mana", "0") or "0") + int(s.get("lvlmana", "0") or "0") * (lvl - 1)) * 25) // 2
        shift = int(s.get("manashift", "8") or "8")
        return apply_hitshift(float(val), shift - 8), True
    if var == "usmc":
        # Mana cost (D2MOO case 21): (Mana + (lvl-1)*LevelMana) << ManaShift >> 8
        val = max(
            int(s.get("minmana", "0") or "0"),
            int(s.get("mana", "0") or "0") + int(s.get("lvlmana", "0") or "0") * (lvl - 1),
        )
        shift = int(s.get("manashift", "8") or "8")
        return apply_hitshift(float(val), shift - 8), True
    return None, False


_PASSIVE_STAT_VARS = {
    "manc": ("passive_mastery_noconsume",),
    "mapi": ("skill_pierce", "passive_mastery_pierce"),
    "mair": ("passive_mastery_item_req_percent",),
}


# skillcalc math / madm / macr (D2MOO cases 23-25): the passivecalc of these stats.
_MASTERY_PASSIVE_STATS = {
    "math": ("passive_mastery_melee_th", "passive_mastery_throw_th"),
    "madm": ("passive_mastery_melee_dmg", "passive_mastery_throw_dmg"),
    "macr": ("passive_mastery_melee_crit", "passive_mastery_throw_crit"),
}

# Damage symbols -> (column, ">> 8", with mastery). D2MOO cases 17/18 (edmn/edmx), 38/39
# (edns/edxs), 49/50 (enma/exma), 52/53 (enms/exms); pnma..pxms are D2R's physical ones.
_DAMAGE_SYMBOLS = {
    "edmn": ("EMin", True, False), "edmx": ("EMax", True, False),
    "edns": ("EMin", False, False), "edxs": ("EMax", False, False),
    "enma": ("EMin", True, True), "exma": ("EMax", True, True),
    "enms": ("EMin", False, True), "exms": ("EMax", False, True),
    "pnma": ("MinDam", True, False), "pxma": ("MaxDam", True, False),
    "pnms": ("MinDam", False, False), "pxms": ("MaxDam", False, False),
}


def _apply_ratio(value: int, pct: int) -> int:
    """DATATBLS_ApplyRatio(value, pct, 100): integer, truncating toward zero."""
    return int(value * pct / 100)


def _num_atom(value: Any) -> str:
    """:func:`_atom` for computed numbers: whole floats as integers, so the game's integer
    division applies (Fire Ball's 1 + 17/5 is 4, not 4.4)."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return _atom(value)


def _atom(value: Any) -> str:
    """Text for a value substituted into a calc string. In the game an identifier is one
    token, so a negative value must not become a separate "-": eval_d2_calc reads
    "[-4]" as one constant (``max(ln12, 5)`` with ln12 = -4 is 5, not a compile error)."""
    text = str(value).strip()
    if text.startswith("-") and text[1:].replace(".", "", 1).isdigit():
        return f"[{text}]"
    return text


class SkillAnalyzerService:
    def __init__(self, repo: D2RepositoryProtocol, *, self_only: bool = False):
        self.repo = repo
        self.self_only = bool(self_only)
        self.skills = {row.get('skill', '').strip().lower(): row for row in repo.get_excel_table('skills')}
        self.missiles = {row.get('Missile', '').strip().lower(): row for row in repo.get_excel_table('missiles')}
        self.skilldesc = {row.get('skilldesc', '').strip().lower(): row for row in repo.get_excel_table('skilldesc')}
        self.monstats = {row.get('Id', '').strip().lower(): row for row in repo.get_excel_table('monstats') if row.get('Id')}
        self.monlvl = {row.get('Level', '').strip(): row for row in repo.get_excel_table('monlvl') if row.get('Level')}
        self.weapons = repo.get_excel_table('weapons')
        _, self.class_map = get_class_name_maps(repo)

    def get_dam_generic(self, s, lvl, prefix):
        try:
            base = int(s.get(prefix, "0") or "0")
            p_root = _level_damage_root(s, prefix)
            add = sum(int(s.get(f"{p_root}{_level_bracket(i)}", "0") or "0") for i in range(1, lvl)) if p_root else 0
            return base + add
        except: return 0

    def _calc_int(self, calc: str, s, lvl, blvl, *, with_synergies: bool) -> int:
        try:
            return int(float(self.resolve_calc(calc, s, lvl, blvl, with_synergies=with_synergies)))
        except (TypeError, ValueError):
            return 0

    def skill_damage(self, s, lvl, blvl, col: str, *, with_synergies: bool = False, mastery: bool = False) -> int:
        """A skill's damage in 1/256 units, as D2MOO SKILLS_GetMin/MaxElemDamage (EMin/EMax)
        and SKILLS_GetMin/MaxPhysDamage (MinDam/MaxDam), without weapon damage.

        The synergy formula (EDmgSymPerCalc, or DmgSymPerCalc for physical damage) is
        evaluated at the skill's total level and is always applied: in self-only views the
        other skills it names count as 0 unless ``with_synergies``, so a formula that only
        scales with the skill's own level (Magic Arrow) still counts. Elemental minimum
        damage only gets it when it is above 1 or grows with level (min 1 lightning stays 1).
        """
        hit_shift = int(s.get("HitShift", "8") or "8")
        raw = int(self.get_dam_generic(s, lvl, col))
        if col in ("EMin", "EMax"):
            dmg = raw << hit_shift if hit_shift >= 0 else raw >> -hit_shift
            calc = str(s.get("EDmgSymPerCalc", "") or "").strip()
            first_step = str(s.get(f"{_level_damage_root(s, col)}1", "") or "").strip()
            if calc and (col == "EMax" or dmg > 256 or first_step not in ("", "0")):
                dmg += _apply_ratio(dmg, self._calc_int(calc, s, lvl, blvl, with_synergies=with_synergies))
            if mastery:
                dmg = int(dmg * self.get_mastery_mult(s, lvl))
            return dmg
        calc = str(s.get("DmgSymPerCalc", "") or "").strip()
        if calc:
            raw += _apply_ratio(raw, self._calc_int(calc, s, lvl, blvl, with_synergies=with_synergies))
        return raw << hit_shift if hit_shift >= 0 else raw >> -hit_shift

    def skill_elem_length(self, s, lvl, blvl, *, with_synergies: bool = False) -> int:
        """D2MOO SKILLS_GetElementalLength: ELen + level steps, plus ELenSymPerCalc %."""
        length = int(self.get_elen_generic(s, lvl))
        calc = str(s.get("ELenSymPerCalc", "") or "").strip()
        if calc:
            length += _apply_ratio(length, self._calc_int(calc, s, lvl, blvl, with_synergies=with_synergies))
        return length

    def missile_range(self, m, s, lvl, blvl, desc_row=None, depth: int = 0, *, with_synergies: bool = False, desc_symbol: bool = False) -> int:
        """A missile's Range in frames (misscalc "rang"; skilldesc m#rn with ``desc_symbol``).

        For m#rn the game reads the Range formula one level lower than the skill: Fire
        Wall's "7 + (lvl * 2)" is 7 frames (4.6 yards) at level 1 in game, as the older
        Range 7 / LevRange 2 data gives when LevRange counts each level beyond 1. The
        miss('x'.rang) values the game shows (Blaze, the Sigils) use the skill's level."""
        mlvl = max(int(lvl) - 1, 0) if desc_symbol else int(lvl)
        value = int(float(self.resolve_calc(m.get("Range", "0") or "0", s, mlvl, mlvl, desc_row, depth + 1, with_synergies=with_synergies) or 0))
        lev_range = str(m.get("LevRange", "") or "").strip()
        if lev_range.lstrip("-").isdigit():
            value += int(lev_range) * mlvl
        return value

    def summon_base_life(self, s) -> Optional[int]:
        """Normal-difficulty life of the monster a skill summons: the average of monstats
        minHP / maxHP. Skilldesc line 13 shows it raised by calc A % plus calc B (D2R data
        guide; Valkyrie 440 x (1 + calc%) matches the game at every level measured)."""
        mon = self.monstats.get(str(s.get("summon", "") or "").strip().lower())
        if not mon:
            return None
        try:
            low = int(mon.get("minHP", "0") or "0")
            high = int(mon.get("maxHP", "0") or "0") or low
        except ValueError:
            return None
        return (low + high) // 2 if high > 0 else None

    def get_synergy_mult(self, s, blvl, *, with_synergies: bool = False, elemental: bool = True):
        """Synergy multiplier for a skill's damage. Elemental damage uses EDmgSymPerCalc and
        physical damage DmgSymPerCalc (D2MOO SKILLS_GetMinElemDamage / SKILLS_GetMinPhysDamage);
        a skill with both (Magic Arrow, Blood Boil, Colossal Volcano) must not mix them."""
        if self.self_only and not with_synergies:
            return 1.0
        calc = s.get('EDmgSymPerCalc') if elemental else s.get('DmgSymPerCalc')
        if not calc: return 1.0
        try:
            bonus = float(self.resolve_calc(calc, s, blvl, blvl, with_synergies=with_synergies))
            return (100.0 + bonus) / 100.0
        except: return 1.0

    def _mastery_skill_for_etype(self, etype: str) -> Optional[Dict[str, str]]:
        key = str(etype or "").strip().lower()
        mapping = {
            "fire": "fire mastery",
            "ltng": "lightning mastery",
            "cold": "cold mastery",
        }
        skill_name = mapping.get(key, "")
        return (
            (self.skills.get(skill_name) if skill_name else None)
            or self.skills.get(f"passive_{key}_mastery")
        )

    def get_elen_generic(self, s: Dict[str, str], lvl: int) -> int:
        try:
            base = int(s.get("ELen", "0") or "0")
            vals = _elev_len_brackets(s)
            add = sum(vals[_level_bracket(i, (8, 16)) - 1] for i in range(1, int(lvl)))
            return base + add
        except Exception:
            return 0

    def get_mastery_mult(self, s, lvl):
        if self.self_only:
            return 1.0
        etype = s.get('EType', '')
        if not etype: return 1.0
        mastery = self._mastery_skill_for_etype(etype)
        if not mastery: return 1.0
        try:
            bonus = float(self.get_skill_val(mastery, lvl, lvl, 'accr'))
            return (100.0 + bonus) / 100.0
        except: return 1.0

    def missile_elem_damage(self, m, s, lvl, blvl, high: bool, *, synergy: bool, with_synergies: bool = False, mastery: bool = False) -> float:
        """Missile elemental damage in 1/256 units, as D2MOO MISSILE_GetMin/MaxElemDamage.

        (EMin/EMax + the missiles.txt MinELev/MaxELev level steps, plus the missile's
        own EDmgSymPerCalc percentage applied before the shift) << HitShift. The
        synergy formula is the missile's, never the describing skill's, and is
        evaluated in the describing skill ``s``'s context. ``mastery`` adds the
        caster's mastery for the missile's EType (skillcalc m#nm / m#xm).
        """
        dmg = self.get_dam_generic(m, lvl, "EMax" if high else "EMin")
        calc = str(m.get("EDmgSymPerCalc", "") or "").strip()
        if synergy and calc:
            try:
                pct = int(float(self.resolve_calc(calc, s, blvl, blvl, with_synergies=with_synergies)))
            except (TypeError, ValueError):
                pct = 0
            dmg += int(dmg * pct / 100)  # DATATBLS_ApplyRatio: truncates toward zero
        value = apply_hitshift(dmg, int(m.get("HitShift", "8") or "8"))
        if mastery:
            value *= self.get_mastery_mult({"EType": m.get("EType", "")}, lvl)
        return value

    def _missile_symbol(self, m, s, lvl, blvl, m_type: str, *, synergy: bool, with_synergies: bool) -> Optional[float]:
        """Value of a skilldesc missile damage symbol (m#eo/ey, m#en/ex, m#nm/xm) for missile row ``m``.

        eo/ey stay in 1/256 units (D2MOO cases 43-48); en/ex are >> 8 (cases 26-33);
        nm/xm are en/ex plus elemental mastery (skillcalc.txt rows 121-126). None of
        them read the missile's physical MinDamage/MaxDamage columns.
        """
        if m_type not in ("eo", "ey", "en", "ex", "nm", "xm"):
            return None
        high = m_type in ("ey", "ex", "xm")
        value = self.missile_elem_damage(
            m, s, lvl, blvl, high,
            synergy=synergy, with_synergies=with_synergies, mastery=m_type in ("nm", "xm"),
        )
        return value if m_type in ("eo", "ey") else value / 256.0

    def get_skill_val(self, s, lvl, blvl, var, desc_row=None, depth=0, *, with_synergies: bool = False, missile_synergy: Optional[bool] = None):
        if depth > 15: return 0
        try:
            def p(n): return int(s.get(f"Param{n}", "0") or "0")
            shared, handled = _resolve_shared_symbol(s, lvl, var)
            if handled:
                return shared
            if var in _PASSIVE_STAT_VARS:
                target_stats = _PASSIVE_STAT_VARS[var]
                for idx in range(1, 7):
                    if str(s.get(f"passivestat{idx}", "") or "").strip().lower() in target_stats:
                        return self.resolve_calc(
                            s.get(f"passivecalc{idx}", "0"),
                            s,
                            lvl,
                            blvl,
                            desc_row,
                            depth + 1,
                            with_synergies=with_synergies,
                        )
            if var == "len":
                aura_len = str(s.get("auralencalc", "") or "").strip()
                if aura_len:
                    return self.resolve_calc(aura_len, s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
                if str(s.get("ELen", "") or "").strip():
                    return self.get_elen_generic(s, lvl)
                aura_range = str(s.get("aurarangecalc", "") or "").strip()
                if aura_range:
                    return self.resolve_calc(aura_range, s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
                return 0
            if var == "rng":
                aura_range = str(s.get("aurarangecalc", "") or "").strip()
                if aura_range:
                    return self.resolve_calc(aura_range, s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
                return 0
            if var in _MASTERY_PASSIVE_STATS:
                # D2MOO D2Common_11032 (skillcalc math/madm/macr = cases 23/24/25): the passivecalc
                # whose passivestat is the melee or throw mastery stat of that kind.
                for idx in range(1, 7):
                    if str(s.get(f"passivestat{idx}", "") or "").strip().lower() in _MASTERY_PASSIVE_STATS[var]:
                        return self.resolve_calc(s.get(f"passivecalc{idx}", "0"), s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
                return 0
            if var == "edln":
                return self.skill_elem_length(s, lvl, blvl, with_synergies=with_synergies)
            if var == "toht":
                # D2MOO case 20: ToHitCalc replaces ToHit / LevToHit when it is set.
                to_hit_calc = str(s.get("ToHitCalc", "") or "").strip()
                if to_hit_calc:
                    return self.resolve_calc(to_hit_calc, s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
                return int(s.get("ToHit", "0") or "0") + int(s.get("LevToHit", "0") or "0") * (lvl - 1)
            if var in _DAMAGE_SYMBOLS:
                col, shifted, mastery = _DAMAGE_SYMBOLS[var]
                raw = self.skill_damage(s, lvl, blvl, col, with_synergies=with_synergies, mastery=mastery and not self.self_only)
                return raw >> 8 if shifted else raw
            if self.self_only:
                if var == "mael":
                    # Elemental mastery is another skill: excluded in self-only views. The
                    # missile synergy it used to stand in for is now part of m#eo/ey itself.
                    return 0.0
                if desc_row and var.startswith("m") and len(var) == 4:
                    m_name = desc_row.get(f"descmissile{var[1]}")
                    if m_name:
                        m = self.missiles.get(m_name.lower())
                        if m:
                            m_type = var[2:]
                            apply_msyn = with_synergies if missile_synergy is None else missile_synergy
                            value = self._missile_symbol(m, s, lvl, blvl, m_type, synergy=apply_msyn, with_synergies=True)
                            if value is not None:
                                return value
                            if m_type == "rn":
                                return self.missile_range(m, s, lvl, blvl, desc_row, depth, with_synergies=with_synergies, desc_symbol=True)
            if var == "mael": return (self.get_mastery_mult(s, lvl) - 1.0) * 100.0
            if desc_row and var.startswith("m") and len(var)==4:
                m_name = desc_row.get(f"descmissile{var[1]}")
                if m_name:
                    m = self.missiles.get(m_name.lower())
                    if m:
                        m_type = var[2:]
                        value = self._missile_symbol(m, s, lvl, blvl, m_type, synergy=True, with_synergies=with_synergies)
                        if value is not None:
                            return value
                        if m_type == "rn": return self.missile_range(m, s, lvl, blvl, desc_row, depth, with_synergies=with_synergies, desc_symbol=True)
            if var.startswith("clc"):
                clc_idx = "10" if var[3:] == "0" else var[3:]
                return self.resolve_calc(s.get(f"calc{clc_idx}", s.get(f"cltcalc{clc_idx}", "0")), s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
            if var.startswith("pst") or var.startswith("ps"): return self.resolve_calc(s.get(f"passivecalc{var[3:] if var.startswith('pst') else var[2:]}", "0"), s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
            if var.startswith("ast"): return self.resolve_calc(s.get(f"aurastatcalc{var[3:]}", "0"), s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
            if var.startswith("par"): return p(var[3:])
            if var.startswith("pa"): return s.get(f"Param{var[2:]}", "0")
            if var == "accr": return p(1) + (lvl - 1) * p(2)
            return var
        except: return var

    def expand_calc(self, calc, s, lvl, blvl, desc_row=None, depth=0, *, with_synergies: bool = False):
        if not calc or depth > 15: return "0"
        calc = str(calc).replace('"', '').strip()
        calc = re.sub(r"\bIn(\d+)\b", r"ln\1", calc)
        # Unbalanced brackets are left as they are: eval_d2_calc reads them the way
        # the game's compiler does (Leap Attack, Fire Ball).

        def _sklvl_sub(m):
            target_s = self.skills.get(m.group(1).lower(), s)
            lvl_expr = m.group(2).strip()
            prop = m.group(3).strip()
            if lvl_expr in ("lvl", "0"):
                target_lvl = lvl
            elif lvl_expr == "blvl":
                target_lvl = blvl
            else:
                target_lvl = int(float(self.resolve_calc(lvl_expr, s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)))
            target_blvl = blvl if lvl_expr == "blvl" else target_lvl
            if prop == "lvl":
                return _atom(target_lvl)
            return _atom(self.get_skill_val(
                target_s,
                target_lvl,
                target_blvl,
                prop,
                None,
                depth + 1,
                with_synergies=with_synergies,
            ))

        calc = re.sub(r"sklvl\('(.*?)'\.(.*?)\.(.*?)\)", _sklvl_sub, calc)
        def _skill_ref(m):
            target_name = m.group(1)
            prop = m.group(2)
            if self.self_only:
                self_name = str(s.get("skill", "") or "").strip().lower()
                if target_name.strip().lower() != self_name:
                    # skill('X'.id) is X's identifier at the caster's level in X (BBE guide;
                    # #206): 0 points without synergies, X's maximum with them. Params are
                    # constants whatever the level (D2MOO cases 8-15).
                    target_row = self.skills.get(target_name.strip().lower())
                    if re.fullmatch(r"par?\d+", prop.strip().lower()):
                        return _atom(self.get_skill_val(target_row or s, 1, 1, prop.strip().lower(), None, depth + 1))
                    if not with_synergies:
                        return "0"
                    cap_raw = str((target_row or {}).get("maxlvl", "") or "").strip()
                    cap = int(cap_raw) if cap_raw.isdigit() else 20
                    if prop.strip().lower() in {"blvl", "lvl"}:
                        return str(cap)
                    return _atom(self.get_skill_val(target_row or s, cap, cap, prop, None, depth + 1, with_synergies=with_synergies))
            return _atom(self.get_skill_val(self.skills.get(target_name.lower(), s), lvl, blvl, prop, None, depth + 1, with_synergies=with_synergies))

        calc = re.sub(r"skill\('(.*?)'\.(.*?)\)", _skill_ref, calc)

        def missile_sub(m):
            m_row = self.missiles.get(m.group(1).lower(), {})
            prop_raw = m.group(2).strip()
            if prop_raw in ("edns", "edxs"):
                # D2MOO missile calc cases 22/23: MISSILE_GetMin/MaxElemDamage, unshifted,
                # with the missile's own synergy (off in self-only views without synergies).
                return _atom(self.missile_elem_damage(
                    m_row, s, lvl, blvl, prop_raw == "edxs",
                    synergy=with_synergies or not self.self_only,
                    with_synergies=with_synergies,
                ))
            par_m = re.fullmatch(r"par(\d+)", prop_raw)
            if par_m:
                return _atom(m_row.get(f"Param{par_m.group(1)}", "0") or "0")
            if prop_raw == "rang":
                # misscalc "rang" is the Range field, in frames.
                return _atom(self.missile_range(m_row, s, lvl, blvl, desc_row, depth, with_synergies=with_synergies))
            res = self.resolve_calc(m_row.get(prop_raw, "0"), s, lvl, blvl, desc_row, depth + 1, with_synergies=with_synergies)
            return _atom(res)

        calc = re.sub(r"miss\('(.*?)'\.(.*?)\)", missile_sub, calc)
        calc = re.sub(r"stat\('(.*?)'\.(.*?)\)", "0", calc)

        B = r"\b"
        vars_to_res = [r"ln\d+", r"dm\d+", "edln", "mps", "usmc", "toht", "macr", "madm", "math", "pnma", "pxma", "pnms", "pxms", "edmn", "edmx", "enma", "exma", "enms", "exms", "edns", "edxs", "mael", "accr", "clc0", "manc", "mapi", "mair", "len", "rng"]
        for i in range(1, 21):
            vars_to_res.extend([f"clc{i}", f"pst{i}", f"ps{i}", f"ast{i}", f"pa{i}"])
        for i in range(1, 4):
            vars_to_res.extend([f"m{i}nm", f"m{i}xm", f"m{i}eo", f"m{i}ey", f"m{i}en", f"m{i}ex", f"m{i}rn"])
        vars_to_res.sort(key=lambda x: len(x.replace(r"\d+", "0")), reverse=True)

        missile_synergy = with_synergies
        for v in vars_to_res:
            if r"\d" in v:
                for m in set(re.findall(v, calc)):
                    calc = re.sub(B + m + B, _atom(self.get_skill_val(s, lvl, blvl, m, desc_row, depth + 1, with_synergies=with_synergies, missile_synergy=missile_synergy)), calc)
            elif v in calc:
                calc = re.sub(B + v + B, _atom(self.get_skill_val(s, lvl, blvl, v, desc_row, depth + 1, with_synergies=with_synergies, missile_synergy=missile_synergy)), calc)

        for i in range(20, 0, -1):
            if f"par{i}" in calc:
                calc = re.sub(B + "par" + str(i) + B, _atom(s.get(f"Param{i}", "0") or "0"), calc)

        calc = calc.replace("blvl", str(blvl)).replace("lvl", str(lvl))
        return calc

    def resolve_calc(self, calc, s, lvl, blvl, desc_row=None, depth=0, *, with_synergies: bool = False):
        if not calc or depth > 15: return "0"
        calc = self.expand_calc(calc, s, lvl, blvl, desc_row, depth, with_synergies=with_synergies)
        try:
            if re.sub(r"[\d\+\-\*\/,\(\)\[\]\.\s\?::\<\>\=\!ifels]+", "", calc.replace("min","").replace("max","").replace("lvl","").replace("blvl","")):
                return calc
            res = _eval_d2_calc_expr(calc)
            return f"{res:.2f}" if isinstance(res, float) else str(res)
        except: return calc

    @staticmethod
    def _fmt_num(val: float) -> str:
        if abs(val - round(val)) < 1e-6:
            return str(int(round(val)))
        return f"{val:.2f}".rstrip("0").rstrip(".")

    @staticmethod
    def _fmt_linear(base: int, step: int, lvl_var: str = "lvl") -> str:
        if step == 0:
            return str(base)
        if base == 0 and step == 1:
            return f"{lvl_var} - 1"
        if base == 0 and step == -1:
            return f"-({lvl_var} - 1)"
        if base == 0:
            return f"{step}*({lvl_var} - 1)"
        if step == 1:
            return f"{base} + ({lvl_var} - 1)"
        if step == -1:
            return f"{base} - ({lvl_var} - 1)"
        if step > 0:
            return f"{base} + {step}*({lvl_var} - 1)"
        return f"{base} - {abs(step)}*({lvl_var} - 1)"

    @staticmethod
    def _fmt_dim(p1: int, p2: int, lvl_var: str = "lvl") -> str:
        if p1 == 0:
            return f"floor({p2} * floor(110*{lvl_var}/({lvl_var}+6)) / 100)"
        return f"{p1} + floor({p2 - p1} * floor(110*{lvl_var}/({lvl_var}+6)) / 100)"

    def _fmt_elen(self, s: Dict[str, str], lvl_var: str = "lvl") -> str:
        base = int(s.get("ELen", "0") or "0")
        l1, l2, l3 = _elev_len_brackets(s)
        if l1 == l2 == l3:
            return self._fmt_linear(base, l1, lvl_var)
        raw_brackets = [(2, 8, l1), (9, 16, l2), (17, None, l3)]
        grouped: List[List[Any]] = []
        for start, end, val in raw_brackets:
            if grouped and grouped[-1][2] == val:
                grouped[-1][1] = end
            else:
                grouped.append([start, end, val])
        parts = []
        for idx, (start, end, val) in enumerate(grouped):
            rng = f"{start}+" if end is None else f"{start}–{end}"
            sign_val = f"+{val}" if val >= 0 else f"-{abs(val)}"
            unit_lbl = "/lvl " if idx == 0 else " "
            parts.append(f"{sign_val}{unit_lbl}({rng})")
        return f"{base} + [{', '.join(parts)}]"

    def _fmt_damage_brackets(
        self,
        row: Dict[str, str],
        min_col: str,
        max_col: Optional[str],
        *,
        hitshift_delta: int = -8,
        syn_expr: str = "",
    ) -> str:
        shift = int(row.get("HitShift", "8") or "8") + hitshift_delta

        def _vals(col: str) -> Tuple[float, List[float]]:
            b = apply_hitshift(float(row.get(col, "0") or "0"), shift)
            p_root = _level_damage_root(row, col)
            steps = [apply_hitshift(float(row.get(f"{p_root}{k}", "0") or "0"), shift) if p_root else 0.0 for k in range(1, 6)]
            return b, steps

        b_min, s_min = _vals(min_col)
        if max_col:
            b_max, s_max = _vals(max_col)
            base_str = f"{self._fmt_num(b_min)}–{self._fmt_num(b_max)}" if abs(b_min - b_max) > 1e-6 else self._fmt_num(b_min)
            step_pairs = list(zip(s_min, s_max))

            def _fmt_step(pair: Tuple[float, float]) -> str:
                return f"{self._fmt_num(pair[0])}–{self._fmt_num(pair[1])}" if abs(pair[0] - pair[1]) > 1e-6 else self._fmt_num(pair[0])
        else:
            base_str = self._fmt_num(b_min)
            step_pairs = [(v, v) for v in s_min]

            def _fmt_step(pair: Tuple[float, float]) -> str:
                return self._fmt_num(pair[0])

        brackets = [(2, 8), (9, 16), (17, 22), (23, 28), (29, None)]
        if all(abs(a) < 1e-6 and abs(b) < 1e-6 for a, b in step_pairs):
            core = f"base {base_str}"
        else:
            grouped: List[List[Any]] = []
            for (start, end), pair in zip(brackets, step_pairs):
                step_txt = _fmt_step(pair)
                if grouped and grouped[-1][2] == step_txt:
                    grouped[-1][1] = end
                else:
                    grouped.append([start, end, step_txt])
            if len(grouped) == 1:
                core = f"base {base_str}; +{grouped[0][2]}/lvl"
            else:
                parts = []
                for idx, (start, end, step_txt) in enumerate(grouped):
                    rng = f"{start}+" if end is None else f"{start}–{end}"
                    suffix = "/lvl" if idx == 0 else ""
                    parts.append(f"+{step_txt}{suffix} ({rng})")
                core = f"base {base_str}; {', '.join(parts)}"

        if syn_expr:
            return f"({core}) × (1 + ({syn_expr})/100)"
        return core

    @staticmethod
    def _strip_outer_parens(expr: str) -> str:
        text = expr.strip()
        while len(text) >= 2 and text[0] == "(" and text[-1] == ")":
            depth = 0
            wraps_all = True
            for idx, ch in enumerate(text):
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0 and idx < len(text) - 1:
                        wraps_all = False
                        break
            if wraps_all and depth == 0:
                text = text[1:-1].strip()
            else:
                break
        return text

    @staticmethod
    def _wrap_subexpr(expr: str, start: int, end: int, rep: str) -> str:
        if not rep:
            return rep
        if expr.strip() == expr[start:end].strip():
            return rep
        if (rep[0] == "(" and rep[-1] == ")") or (rep[0] == "[" and rep[-1] == "]"):
            return rep
        # Only wrap multi-term replacements when adjacent to tight operators or unary minus.
        depth = 0
        has_top_op = False
        for idx, ch in enumerate(rep):
            if ch in "([":
                depth += 1
            elif ch in ")]" and depth > 0:
                depth -= 1
            elif depth == 0 and ch in "+?;:":
                has_top_op = True
                break
            elif depth == 0 and ch == "-" and idx > 0 and rep[idx - 1] != " ":
                has_top_op = True
                break
            elif depth == 0 and " - " in rep:
                has_top_op = True
                break
        if not has_top_op:
            return rep
        i = start - 1
        while i >= 0 and expr[i].isspace():
            i -= 1
        j = end
        while j < len(expr) and expr[j].isspace():
            j += 1
        left_ch = expr[i] if i >= 0 else ""
        right_ch = expr[j] if j < len(expr) else ""
        if left_ch in "*/-" or right_ch in "*/":
            return f"({rep})"
        return rep

    def _expand_formula_expr(
        self,
        calc: str,
        s: Dict[str, str],
        desc_row: Optional[Dict[str, str]] = None,
        *,
        depth: int = 0,
        lvl_var: str = "lvl",
        raw_rang: bool = False,
        syn_context: Optional[bool] = None,
    ) -> str:
        if not calc or depth > 12:
            return ""
        expr = str(calc).replace('"', "").strip()
        expr = re.sub(r"\bIn(\d+)\b", r"ln\1", expr)
        # Show what the game evaluates when a bracket is never closed (Leap Attack, Fire Ball).
        expr = effective_formula(expr)
        if not expr:
            return ""

        def _p(n: int) -> int:
            return int(s.get(f"Param{n}", "0") or "0")

        def _syn_text(row: Dict[str, str], is_elem: bool) -> str:
            raw = row.get("EDmgSymPerCalc") if is_elem else row.get("DmgSymPerCalc")
            raw_s = str(raw or "").strip()
            if not raw_s or raw_s == "0":
                return ""
            return self._expand_formula_expr(raw_s, row, None, depth=depth + 1, lvl_var="lvl", syn_context=False)

        # mael is elemental mastery, not a synergy, so it no longer suppresses synergy text.
        include_syn = True if syn_context is None else syn_context

        def _sklvl_sub(m: re.Match[str]) -> str:
            target_s = self.skills.get(m.group(1).strip().lower(), s)
            lvl_raw = m.group(2).strip()
            prop = m.group(3).strip()
            if lvl_raw in ("lvl", "0"):
                lvl_txt = lvl_var
            elif lvl_raw == "blvl":
                lvl_txt = "blvl"
            else:
                lvl_txt = self._expand_formula_expr(lvl_raw, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or lvl_raw
            rep = self._expand_formula_expr(prop, target_s, None, depth=depth + 1, lvl_var=lvl_txt, syn_context=False)
            return self._wrap_subexpr(expr, m.start(), m.end(), rep or prop)

        expr = re.sub(r"sklvl\('([^']+)'\.([^.()]+)\.([^()]+)\)", _sklvl_sub, expr)

        self_name = str(s.get("skill", "") or "").strip().lower()

        def _skill_sub(m: re.Match[str]) -> str:
            target_name = m.group(1).strip()
            prop = m.group(2).strip()
            target_s = self.skills.get(target_name.lower(), s)
            if prop.lower() == "blvl":
                return "blvl" if target_name.lower() == self_name else f"blvl('{target_name}')"
            if prop.lower() == "lvl":
                return lvl_var if target_name.lower() == self_name else f"lvl('{target_name}')"
            ref_lvl = lvl_var if target_name.lower() == self_name else f"lvl('{target_name}')"
            rep = self._expand_formula_expr(prop, target_s, None, depth=depth + 1, lvl_var=ref_lvl, syn_context=False)
            return self._wrap_subexpr(expr, m.start(), m.end(), rep or prop)

        expr = re.sub(r"skill\('([^']+)'\.([^()]+)\)", _skill_sub, expr)

        def _miss_sub(m: re.Match[str]) -> str:
            m_row = self.missiles.get(m.group(1).strip().lower(), {})
            prop_raw = m.group(2).strip()
            if prop_raw in ("edns", "edxs"):
                col = "EMin" if prop_raw == "edns" else "EMax"
                syn_txt = _syn_text(m_row, True) if include_syn else ""
                rep = self._fmt_damage_brackets(m_row, col, None, hitshift_delta=0, syn_expr=syn_txt)
                return f"({rep})"
            par_m = re.fullmatch(r"par(\d+)", prop_raw)
            if par_m:
                return str(m_row.get(f"Param{par_m.group(1)}", "0") or "0")
            if prop_raw == "rang":
                rng_expr = str(m_row.get("Range", "0") or "0")
                expanded_rng = self._expand_formula_expr(rng_expr, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or rng_expr
                if raw_rang:
                    return self._wrap_subexpr(expr, m.start(), m.end(), expanded_rng)
                return f"({expanded_rng}) / 25"
            val_expr = str(m_row.get(prop_raw, "0") or "0")
            rep = self._expand_formula_expr(val_expr, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or val_expr
            return self._wrap_subexpr(expr, m.start(), m.end(), rep)

        expr = re.sub(r"miss\('([^']+)'\.([^()]+)\)", _miss_sub, expr)
        expr = re.sub(r"stat\('([^']+)'\.([^()]+)\)", lambda m: f"stat('{m.group(1).strip()}')", expr)

        def _symbol_value(sym: str) -> Optional[str]:
            ln_m = re.fullmatch(r"ln(\d+)", sym)
            if ln_m:
                p1, p2 = parse_param_pair(ln_m.group(1))
                return self._fmt_linear(_p(p1), _p(p2), lvl_var)
            dm_m = re.fullmatch(r"dm(\d+)", sym)
            if dm_m:
                p1, p2 = parse_param_pair(dm_m.group(1))
                return self._fmt_dim(_p(p1), _p(p2), lvl_var)
            if sym == "usmc":
                mana = int(s.get("mana", "0") or "0")
                lvlmana = int(s.get("lvlmana", "0") or "0")
                minmana = int(s.get("minmana", "0") or "0")
                shift = int(s.get("manashift", "8") or "8")
                core = self._fmt_linear(mana, lvlmana, lvl_var)
                if minmana > mana or (lvlmana < 0 and minmana > 0):
                    core = f"max({minmana}, {core})"
                if shift > 8:
                    factor = 2 ** (shift - 8)
                    core = f"({core}) * {factor}" if ("+" in core or "-" in core) else f"{core} * {factor}"
                elif shift < 8:
                    factor = 2 ** (8 - shift)
                    core = f"({core}) / {factor}" if ("+" in core or "-" in core) else f"{core} / {factor}"
                return core
            if sym == "mps":
                mana = int(s.get("mana", "0") or "0")
                lvlmana = int(s.get("lvlmana", "0") or "0")
                shift = int(s.get("manashift", "8") or "8")
                if lvlmana == 0:
                    core = f"(25*{mana}) / 2"
                elif lvlmana > 0:
                    core = f"25*({mana} + {lvlmana}*({lvl_var} - 1)) / 2"
                else:
                    core = f"25*({mana} - {abs(lvlmana)}*({lvl_var} - 1)) / 2"
                if shift > 8:
                    core = f"({core}) * {2 ** (shift - 8)}"
                elif shift < 8:
                    core = f"({core}) / {2 ** (8 - shift)}"
                return core
            if sym == "toht":
                to_hit_calc = str(s.get("ToHitCalc", "") or "").strip()
                if to_hit_calc:
                    return self._expand_formula_expr(to_hit_calc, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
                return self._fmt_linear(int(s.get("ToHit", "0") or "0"), int(s.get("LevToHit", "0") or "0"), lvl_var)
            if sym in _MASTERY_PASSIVE_STATS:
                for idx in range(1, 7):
                    if str(s.get(f"passivestat{idx}", "") or "").strip().lower() in _MASTERY_PASSIVE_STATS[sym]:
                        pcalc = str(s.get(f"passivecalc{idx}", "0") or "0")
                        return self._expand_formula_expr(pcalc, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
                return "0"
            if sym == "accr":
                return self._fmt_linear(_p(1), _p(2), lvl_var)
            if sym == "edln":
                elen = self._fmt_elen(s, lvl_var)
                len_syn = str(s.get("ELenSymPerCalc", "") or "").strip()
                if include_syn and len_syn:
                    syn = self._expand_formula_expr(len_syn, s, None, depth=depth + 1, lvl_var="lvl", syn_context=False)
                    return f"({elen}) × (1 + ({syn})/100)"
                return elen
            if sym == "mael":
                # Elemental mastery %, not a synergy: the missile's own synergy is already in
                # the m#eo / miss() bracket text beside it.
                mastery = self._mastery_skill_for_etype(str(s.get("EType", "") or ""))
                return f"mastery('{mastery.get('skill', '')}')" if mastery else "0"
            if sym in _PASSIVE_STAT_VARS:
                target_stats = _PASSIVE_STAT_VARS[sym]
                for idx in range(1, 7):
                    if str(s.get(f"passivestat{idx}", "") or "").strip().lower() in target_stats:
                        pcalc = str(s.get(f"passivecalc{idx}", "0") or "0")
                        return self._expand_formula_expr(pcalc, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
                return "0"
            if sym == "len":
                aura_len = str(s.get("auralencalc", "") or "").strip()
                if aura_len:
                    return self._expand_formula_expr(aura_len, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
                if str(s.get("ELen", "") or "").strip():
                    return self._fmt_elen(s, lvl_var)
                aura_range = str(s.get("aurarangecalc", "") or "").strip()
                if aura_range:
                    return self._expand_formula_expr(aura_range, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
                return "0"
            if sym == "rng":
                aura_range = str(s.get("aurarangecalc", "") or "").strip()
                if aura_range:
                    return self._expand_formula_expr(aura_range, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
                return "0"
            if sym in ("pnma", "pxma", "edmn", "edmx", "enma", "exma"):
                col = "MinDam" if sym == "pnma" else ("MaxDam" if sym == "pxma" else ("EMin" if sym in ("edmn", "enma") else "EMax"))
                syn_txt = ""
                if include_syn:
                    if sym in ("pnma", "pxma") and s.get("DmgSymPerCalc"):
                        syn_txt = _syn_text(s, False)
                    elif sym in ("enma", "exma"):
                        syn_txt = _syn_text(s, True)
                return self._fmt_damage_brackets(s, col, None, hitshift_delta=-8, syn_expr=syn_txt)
            if sym in ("enms", "exms", "edns", "edxs"):
                col = "EMin" if sym in ("enms", "edns") else "EMax"
                syn_txt = _syn_text(s, True) if (include_syn and sym in ("enms", "exms")) else ""
                return self._fmt_damage_brackets(s, col, None, hitshift_delta=0, syn_expr=syn_txt)
            if desc_row and len(sym) == 4 and sym.startswith("m") and sym[1].isdigit():
                m_name = desc_row.get(f"descmissile{sym[1]}")
                if m_name:
                    m_row = self.missiles.get(m_name.lower())
                    if m_row:
                        m_type = sym[2:]
                        if m_type == "rn":
                            rng_raw = str(m_row.get("Range", "0") or "0")
                            return self._expand_formula_expr(rng_raw, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
                        # Missile symbols are all elemental (nm/xm add mastery, see _missile_symbol).
                        col_map = {"nm": ("EMin", -8), "xm": ("EMax", -8), "eo": ("EMin", 0), "ey": ("EMax", 0), "en": ("EMin", -8), "ex": ("EMax", -8)}
                        if m_type in col_map:
                            col, delta = col_map[m_type]
                            syn_txt = _syn_text(m_row, True) if include_syn else ""
                            return self._fmt_damage_brackets(m_row, col, None, hitshift_delta=delta, syn_expr=syn_txt)
            clc_m = re.fullmatch(r"clc(\d+)", sym)
            if clc_m:
                cidx = "10" if clc_m.group(1) == "0" else clc_m.group(1)
                raw = s.get(f"calc{cidx}", s.get(f"cltcalc{cidx}", "0"))
                return self._expand_formula_expr(raw, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
            pst_m = re.fullmatch(r"pst?(\d+)", sym)
            if pst_m:
                raw = s.get(f"passivecalc{pst_m.group(1)}", "0")
                return self._expand_formula_expr(raw, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
            ast_m = re.fullmatch(r"ast(\d+)", sym)
            if ast_m:
                raw = s.get(f"aurastatcalc{ast_m.group(1)}", "0")
                return self._expand_formula_expr(raw, s, desc_row, depth=depth + 1, lvl_var=lvl_var) or "0"
            par_m = re.fullmatch(r"(?:par|pa)(\d+)", sym)
            if par_m:
                return str(s.get(f"Param{par_m.group(1)}", "0") or "0")
            return None

        token_re = re.compile(
            r"(?<!['.])\b(?:"
            r"ln\d+|dm\d+|usmc|mps|toht|macr|madm|math|accr|edln|mael|"
            r"manc|mapi|mair|len|rng|pnma|pxma|edmn|edmx|enma|exma|enms|exms|edns|edxs|"
            r"m[1-3](?:nm|xm|eo|ey|en|ex|rn)|clc\d+|pst\d+|ps\d+|ast\d+|par\d+|pa\d+"
            r")\b(?!')"
        )

        # Protect single-quoted string literals like blvl('...') while replacing math symbols outside them.
        parts = re.split(r"('[^']*')", expr)
        for p_idx in range(0, len(parts), 2):
            seg = parts[p_idx]
            while True:
                replaced_any = False

                def _tok_sub(m: re.Match[str], _seg: str = seg) -> str:
                    nonlocal replaced_any
                    sym = m.group(0)
                    val = _symbol_value(sym)
                    if val is None:
                        return sym
                    replaced_any = True
                    return self._wrap_subexpr(_seg, m.start(), m.end(), val)

                new_seg = token_re.sub(_tok_sub, seg)
                seg = new_seg
                if not replaced_any:
                    break
            parts[p_idx] = seg

        expr = "".join(parts)
        if lvl_var != "lvl":
            expr = re.sub(r"(?<!['.])\blvl\b(?!['(])", lvl_var, expr)
        expr = re.sub(r"\s{2,}", " ", expr).strip()
        return self._strip_outer_parens(expr)

    def format_effect_formula(
        self,
        c1: str,
        c2: str,
        s: Dict[str, str],
        desc_row: Optional[Dict[str, str]],
        *,
        is_range: bool = False,
        divisor: str = "",
    ) -> str:
        c1_s = str(c1 or "").strip()
        c2_s = str(c2 or "").strip()
        if not c1_s:
            return "—"

        def _syn_text(is_elem: bool, row: Optional[Dict[str, str]] = None) -> str:
            # A missile's damage uses the missile's own synergy formula, not the skill's.
            row = row if row is not None else s
            raw = row.get("EDmgSymPerCalc") if is_elem else row.get("DmgSymPerCalc")
            raw_s = str(raw or "").strip()
            if not raw_s or raw_s == "0":
                return ""
            return self._expand_formula_expr(raw_s, s, desc_row, lvl_var="lvl", syn_context=False)

        if is_range and c2_s:
            dmg_pairs = (
                ("enma", "exma", "EMin", "EMax", -8, lambda: _syn_text(True)),
                ("edmn", "edmx", "EMin", "EMax", -8, lambda: ""),
                ("pnma", "pxma", "MinDam", "MaxDam", -8, lambda: _syn_text(False) if s.get("DmgSymPerCalc") else ""),
                ("enms", "exms", "EMin", "EMax", 0, lambda: _syn_text(True)),
                ("edns", "edxs", "EMin", "EMax", 0, lambda: ""),
            )
            for tmin, tmax, col_min, col_max, delta, syn_fn in dmg_pairs:
                if c1_s == tmin and c2_s == tmax:
                    return self._fmt_damage_brackets(s, col_min, col_max, hitshift_delta=delta, syn_expr=syn_fn())

            if desc_row:
                m_pairs = (
                    ("nm", "xm", "EMin", "EMax", -8),
                    ("eo", "ey", "EMin", "EMax", 0),
                    ("en", "ex", "EMin", "EMax", -8),
                )
                for idx in ("1", "2", "3"):
                    m_name = desc_row.get(f"descmissile{idx}")
                    m_row = self.missiles.get(m_name.lower()) if m_name else None
                    if not m_row:
                        continue
                    for smin, smax, col_min, col_max, delta in m_pairs:
                        tmin, tmax = f"m{idx}{smin}", f"m{idx}{smax}"
                        if c1_s == tmin and c2_s == tmax:
                            return self._fmt_damage_brackets(m_row, col_min, col_max, hitshift_delta=delta, syn_expr=_syn_text(True, m_row))

            # Handle shared outer expressions differing only by a min/max token pair.
            include_inner_syn = True
            miss_m1 = re.search(r"miss\('([^']+)'\.edns\)", c1_s)
            if miss_m1 and re.sub(r"miss\('([^']+)'\.edns\)", r"miss('\1'.edxs)", c1_s) == c2_s:
                m_row = self.missiles.get(miss_m1.group(1).strip().lower(), {})
                combined = f"[{self._fmt_damage_brackets(m_row, 'EMin', 'EMax', hitshift_delta=0, syn_expr=_syn_text(True, m_row))}]"
                tmpl = re.sub(r"miss\('([^']+)'\.edns\)", "__BK_DMG_PAIR__", c1_s)
                expanded = self._expand_formula_expr(tmpl, s, desc_row, syn_context=include_inner_syn)
                return expanded.replace("__BK_DMG_PAIR__", combined)

            sklvl_m1 = re.search(r"sklvl\('([^']+)'\.([^.()]+)\.edmn\)", c1_s)
            if sklvl_m1 and re.sub(r"sklvl\('([^']+)'\.([^.()]+)\.edmn\)", r"sklvl('\1'.\2.edmx)", c1_s) == c2_s:
                t_row = self.skills.get(sklvl_m1.group(1).strip().lower(), s)
                combined = f"[{self._fmt_damage_brackets(t_row, 'EMin', 'EMax', hitshift_delta=-8)}]"
                tmpl = re.sub(r"sklvl\('([^']+)'\.([^.()]+)\.edmn\)", "__BK_DMG_PAIR__", c1_s)
                expanded = self._expand_formula_expr(tmpl, s, desc_row, syn_context=include_inner_syn)
                return expanded.replace("__BK_DMG_PAIR__", combined)

            token_pairs: List[Tuple[str, str, Dict[str, str], str, str, int, str]] = [
                (t_min, t_max, s, c_min, c_max, dlt, syn_fn() if include_inner_syn else "")
                for t_min, t_max, c_min, c_max, dlt, syn_fn in dmg_pairs
            ]
            if desc_row:
                for idx in ("1", "2", "3"):
                    m_name = desc_row.get(f"descmissile{idx}")
                    m_row = self.missiles.get(m_name.lower()) if m_name else None
                    if m_row:
                        for smin, smax, c_min, c_max, dlt in (("nm", "xm", "EMin", "EMax", -8), ("eo", "ey", "EMin", "EMax", 0), ("en", "ex", "EMin", "EMax", -8)):
                            token_pairs.append((f"m{idx}{smin}", f"m{idx}{smax}", m_row, c_min, c_max, dlt, _syn_text(True, m_row) if include_inner_syn else ""))

            for tmin, tmax, row_obj, col_min, col_max, delta, syn_expr in token_pairs:
                pat_min = rf"(?<!\.)\b{re.escape(tmin)}\b"
                if re.search(pat_min, c1_s) and re.sub(pat_min, tmax, c1_s) == c2_s:
                    combined = f"[{self._fmt_damage_brackets(row_obj, col_min, col_max, hitshift_delta=delta, syn_expr=syn_expr)}]"
                    tmpl = re.sub(pat_min, "__BK_DMG_PAIR__", c1_s)
                    expanded = self._expand_formula_expr(tmpl, s, desc_row, syn_context=include_inner_syn)
                    return expanded.replace("__BK_DMG_PAIR__", combined)

            f1 = self._expand_formula_expr(c1_s, s, desc_row) or c1_s
            f2 = self._expand_formula_expr(c2_s, s, desc_row) or c2_s
            return f1 if f1 == f2 else f"Min: {f1} | Max: {f2}"

        raw_rang = bool(divisor == "25" and ".rang)" in c1_s.lower())
        expanded = self._expand_formula_expr(c1_s, s, desc_row, raw_rang=raw_rang) or c1_s
        if divisor:
            depth = 0
            needs_wrap = False
            for idx, ch in enumerate(expanded):
                if ch in "([":
                    depth += 1
                elif ch in ")]" and depth > 0:
                    depth -= 1
                elif depth == 0 and (ch in "+?" or (ch == "-" and idx > 0)):
                    needs_wrap = True
                    break
            if needs_wrap:
                return f"({expanded}) / {divisor}"
            return f"{expanded} / {divisor}"
        return expanded

    def format_generic_label(self, s: str) -> str:
        if not s:
            return ""
        text = str(s).strip()
        colon_idx = text.find(":")
        pct_idx = text.find("%")
        if colon_idx != -1 and (pct_idx == -1 or colon_idx < pct_idx):
            return re.sub(r"\s+", " ", text[:colon_idx]).strip(" :-").strip()
        cleaned = _PLACEHOLDER_STRIP_RE.sub("", text.replace("%%", "%"))
        return re.sub(r"\s+", " ", cleaned).strip(": -").strip()

    def build_effect_label(
        self,
        desc_row: Dict[str, str],
        line_index: int,
        raw_text: str,
        block: str = "desc",
        skill: Optional[Dict[str, str]] = None,
    ) -> str:
        text_col = f"{block}texta{line_index}" if block != "desc" else f"desctexta{line_index}"
        text_key_lower = str(desc_row.get(text_col, "") or "").strip().lower()
        target_skill = skill
        if target_skill is None:
            desc_name = str(desc_row.get("skilldesc", "") or "").strip().lower()
            if desc_name:
                target_skill = next(
                    (row for row in self.skills.values() if str(row.get("skilldesc", "") or "").strip().lower() == desc_name),
                    None,
                )

        if text_key_lower in _POISON_DURATION_KEYS:
            etype = str((target_skill or {}).get("EType", "") or "").strip().lower()
            duration_label = self.format_generic_label(resolve_localized_string(self.repo, "strskill20") or "Duration")
            if etype:
                return f"{resolve_element_name(self.repo, etype)} {duration_label}".strip()
            return duration_label

        if text_key_lower in _COLD_DURATION_KEYS:
            duration_label = self.format_generic_label(resolve_localized_string(self.repo, "strskill20") or "Duration")
            return f"{resolve_element_name(self.repo, 'cold')} {duration_label}".strip()

        return self.format_generic_label(raw_text)

    def get_display_skill_level(self, skill_name: str, scenario_skill_levels: Optional[Dict[str, int]], fallback: int) -> int:
        if not scenario_skill_levels:
            return fallback
        key = re.sub(r"[\s']", "", str(skill_name or "").strip().lower())
        if key in scenario_skill_levels:
            return int(scenario_skill_levels[key])

        skill_row = self.skills.get(str(skill_name or "").strip().lower())
        if skill_row:
            desc_row = self.skilldesc.get(str(skill_row.get("skilldesc", "") or "").strip().lower(), {})
            name_key = str(desc_row.get("str name", "") or "").strip()
            if name_key:
                for candidate in (
                    resolve_localized_string(self.repo, name_key),
                    resolve_canonical_string(self.repo, name_key),
                ):
                    if candidate:
                        alias_key = re.sub(r"[\s']", "", candidate.strip().lower())
                        if alias_key in scenario_skill_levels:
                            return int(scenario_skill_levels[alias_key])
        return fallback

    def get_display_synergy_bonus_mult(self, skill, scenario_skill_levels: Optional[Dict[str, int]], *, elemental: bool = True) -> float:
        # Elemental damage uses EDmgSymPerCalc, physical DmgSymPerCalc (see get_synergy_mult).
        syn_calc = skill.get('EDmgSymPerCalc') if elemental else skill.get('DmgSymPerCalc')
        if not syn_calc or syn_calc == '0':
            return 1.0
        try:
            bonus = float(self.evaluate_display_formula(syn_calc, skill, 1, 1, None, scenario_skill_levels, use_synergy=True))
            return 1.0 + (bonus / 100.0)
        except:
            return 1.0

    def _display_mastery_pct(self, etype: str, scenario_skill_levels: Optional[Dict[str, int]]) -> float:
        """Caster's elemental mastery % for ``etype`` in a display scenario (0 when not learned)."""
        mastery = self._mastery_skill_for_etype(str(etype or '').strip().lower())
        if not mastery:
            return 0.0
        m_lvl = self.get_display_skill_level(mastery.get('skill', ''), scenario_skill_levels, 0)
        if m_lvl <= 0:
            return 0.0
        return float(self.resolve_display_symbol('ln12', mastery, m_lvl, m_lvl, None, scenario_skill_levels, use_synergy=False))

    def get_display_elen_synergy_bonus_mult(self, skill, scenario_skill_levels: Optional[Dict[str, int]]) -> float:
        syn_calc = skill.get('ELenSymPerCalc')
        if not syn_calc or syn_calc == '0':
            return 1.0
        try:
            bonus = float(self.evaluate_display_formula(syn_calc, skill, 1, 1, None, scenario_skill_levels, use_synergy=True))
            return 1.0 + (bonus / 100.0)
        except:
            return 1.0

    def get_display_raw_value(self, row, lvl, col_prefix):
        try:
            val_raw = row.get(col_prefix, '0')
            if not val_raw:
                val_raw = '0'
            base = float(val_raw)
            add = 0.0
            for i in range(1, int(lvl)):
                idx = _level_bracket(i)

                l_val = 0.0
                found_lev = False
                for search_idx in range(idx, 0, -1):
                    possible_cols = [
                        f"Lev{col_prefix}{search_idx}",
                        f"{col_prefix}Lev{search_idx}",
                        f"Lev{col_prefix}",
                        f"{col_prefix}Lev"
                    ]
                    if col_prefix in ['MinDam', 'MinDamage']:
                        possible_cols = [f'MinLevDam{search_idx}', f'LevMinDam{search_idx}']
                    elif col_prefix in ['MaxDam', 'MaxDamage']:
                        possible_cols = [f'MaxLevDam{search_idx}', f'LevMaxDam{search_idx}']
                    elif col_prefix == 'EMin':
                        possible_cols = [f'EMinLev{search_idx}', f'MinELev{search_idx}', f'LevEMin{search_idx}']
                    elif col_prefix == 'EMax':
                        possible_cols = [f'EMaxLev{search_idx}', f'MaxELev{search_idx}', f'LevEMax{search_idx}']
                    elif col_prefix == 'ELen':
                        possible_cols = [f'ELevLen{search_idx}', f'ELenLev{search_idx}', f'LevELen{search_idx}']

                    for c in possible_cols:
                        if c in row and row.get(c, '') != '':
                            l_val = float(row.get(c, '0') or '0')
                            found_lev = True
                            break
                    if found_lev:
                        break
                add += l_val
            return base + add
        except:
            return 0.0

    def resolve_display_symbol(self, var, skill, lvl, blvl, desc_row=None, scenario_skill_levels: Optional[Dict[str, int]] = None, use_synergy=True):
        try:
            s = skill
            if var == 'lvl':
                return float(lvl)
            if var == 'blvl':
                return float(blvl)
            if var.startswith('par'):
                return float(s.get(f"Param{var[3:]}", "0") or '0')
            if var.startswith('pa'):
                return float(s.get(f"Param{var[2:]}", "0") or '0')
            shared, handled = _resolve_shared_symbol(s, lvl, var)
            if handled:
                return float(shared)
            if var in ['manc', 'manv']:
                m = float(s.get('mana', '0') or '0')
                lm = float(s.get('lvlmana', '0') or '0')
                shift = int(s.get('manashift', '8') or '8')
                return max(float(s.get('minmana', '0') or '0'), m + lm * (lvl - 1)) / (2.0 ** (8 - shift))
            if var == 'mael':
                # Elemental mastery only. mael sits beside missile symbols (m1eo*(mael+100)/100)
                # whose own synergy is already applied inside the missile value.
                return self._display_mastery_pct(s.get('EType', ''), scenario_skill_levels)
            if var == 'toht':
                th = float(s.get('ToHit', '0') or '0')
                lth = float(s.get('LevToHit', '0') or '0')
                if th == 0 and lth == 0 and s.get('ToHitCalc'):
                    return float(self.evaluate_display_formula(s.get('ToHitCalc'), s, lvl, blvl, desc_row, scenario_skill_levels))
                return th + lth * (lvl - 1)
            if var == 'thtc':
                return float(self.evaluate_display_formula(s.get('ToHitCalc', '0'), s, lvl, blvl, desc_row, scenario_skill_levels))
            if var in ['enma', 'edmn', 'pnma', 'exma', 'edmx', 'pxma', 'enms', 'exms']:
                prefix = 'EMin' if 'e' in var else ('MinDam' if var == 'pnma' else 'MaxDam')
                if var in ['exma', 'edmx', 'pxma', 'exms']:
                    prefix = 'EMax' if 'e' in var else 'MaxDam'
                val = self.get_display_raw_value(s, lvl, prefix)
                shift = int(s.get('HitShift', '8') or '8')
                if var not in ['enms', 'exms']:
                    # Instant damage is stored << HitShift in 1/256 units; D2MOO case
                    # 17/18 shifts it back >> 8 for display. Per-second symbols
                    # (enms/exms) stay raw; their calc string divides by /256.
                    shift -= 8
                res = apply_hitshift(val, shift)
                elemental = var not in ('pnma', 'pxma')
                # SKILLS_GetMinElemDamage only adds the synergy to a minimum above 1 or one
                # that grows with level (#207).
                min_gate = (
                    var not in ('enma', 'edmn', 'enms')
                    or apply_hitshift(val, int(s.get('HitShift', '8') or '8')) > 256
                    or str(s.get(f"{_level_damage_root(s, 'EMin')}1", "") or "").strip() not in ("", "0")
                )
                if use_synergy and min_gate:
                    res *= self.get_display_synergy_bonus_mult(s, scenario_skill_levels, elemental=elemental)
                if var in ('enma', 'exma', 'enms', 'exms'):
                    # Cases 49/50/52/53 add the caster's elemental mastery (#194).
                    res *= 1.0 + self._display_mastery_pct(s.get('EType', ''), scenario_skill_levels) / 100.0
                return res
            if var in ['edln', 'len']:
                res = self.get_display_raw_value(s, lvl, 'ELen')
                if use_synergy:
                    res *= self.get_display_elen_synergy_bonus_mult(s, scenario_skill_levels)
                return res
            if desc_row and var.startswith('m') and len(var) == 4:
                m_name = desc_row.get(f'descmissile{var[1]}')
                if m_name:
                    m = self.missiles.get(m_name.lower())
                    if m:
                        m_type = var[2:]
                        if m_type == 'rn':
                            return self.get_display_raw_value(m, lvl, 'Range')
                        if m_type not in ('eo', 'ey', 'en', 'ex', 'nm', 'xm'):
                            return 0.0
                        # Same rules as _missile_symbol: elemental columns, the missile's own
                        # EDmgSymPerCalc before HitShift, >> 8 for en/ex/nm/xm, mastery for nm/xm.
                        dmg = self.get_display_raw_value(m, lvl, 'EMax' if m_type in ('ey', 'ex', 'xm') else 'EMin')
                        m_syn = str(m.get('EDmgSymPerCalc', '') or '').strip()
                        if use_synergy and m_syn and m_syn != '0':
                            pct = int(float(self.evaluate_display_formula(m_syn, s, lvl, blvl, desc_row, scenario_skill_levels, use_synergy=True)))
                            dmg += int(dmg * pct / 100)
                        res = apply_hitshift(dmg, int(m.get('HitShift', '8') or '8'))
                        if m_type in ('nm', 'xm'):
                            res *= 1.0 + self._display_mastery_pct(m.get('EType', ''), scenario_skill_levels) / 100.0
                        return res if m_type in ('eo', 'ey') else res / 256.0
            return 0.0
        except:
            return 0.0

    def evaluate_display_formula(self, formula, skill, lvl, blvl, desc_row=None, scenario_skill_levels: Optional[Dict[str, int]] = None, use_synergy=True):
        if not formula or formula == '' or formula == '0':
            return 0.0
        calc = str(formula).replace('"', '').strip()

        calc = re.sub(
            r"sklvl\('(.*?)'\.(.*?)\.(.*?)\)",
            lambda m: _num_atom(
                self.resolve_display_symbol(
                    m.group(2),
                    self.skills.get(m.group(1).lower(), skill),
                    self.get_display_skill_level(m.group(1), scenario_skill_levels, 0 if m.group(3) in ['blvl', 'lvl'] else lvl) if m.group(3) in ['blvl', 'lvl'] else lvl,
                    self.get_display_skill_level(m.group(1), scenario_skill_levels, 0),
                    None,
                    scenario_skill_levels,
                    use_synergy
                )
            ),
            calc
        )
        calc = re.sub(
            r"skill\('(.*?)'\.(.*?)\)",
            lambda m: _num_atom(
                self.resolve_display_symbol(
                    m.group(2),
                    self.skills.get(m.group(1).lower(), skill),
                    lvl,
                    self.get_display_skill_level(m.group(1), scenario_skill_levels, 0),
                    None,
                    scenario_skill_levels,
                    use_synergy
                )
            ),
            calc
        )
        calc = re.sub(
            r"miss\('(.*?)'\.(.*?)\)",
            lambda m: _num_atom(
                self.resolve_display_symbol(
                    'm1' + ('rn' if m.group(2) == 'rang' else m.group(2)),
                    skill,
                    lvl,
                    blvl,
                    {'descmissile1': m.group(1)},
                    scenario_skill_levels,
                    use_synergy
                )
            ),
            calc
        )

        B = r'\b'
        symbols = [r'ln\d+', r'dm\d+', 'mps', 'usmc', 'mael', 'enma', 'exma', 'edmn', 'edmx', r'm\d[a-z]{2}', r'par\d+', r'pa\d+', 'manc', 'manv', 'edln', 'pnma', 'pxma', 'len', 'toht', 'thtc', 'enms', 'exms']
        # mael is mastery only now; the missile synergy lives inside m#eo/ey, so mael must not
        # switch synergy off for the rest of the formula.
        apply_to_this_formula = use_synergy and 'skill(' not in calc.lower()
        for sym_pat in symbols:
            matches = re.findall(sym_pat, calc)
            for match in set(matches):
                calc = re.sub(B + match + B, _num_atom(self.resolve_display_symbol(match, skill, lvl, blvl, desc_row, scenario_skill_levels, apply_to_this_formula)), calc)
        calc = re.sub(B + 'lvl' + B, str(lvl), calc)
        calc = re.sub(B + 'blvl' + B, str(blvl), calc)
        try:
            res = float(_eval_d2_calc_expr(calc))
            return res
        except:
            return 0.0

    def _calculate_summon_life(
        self,
        skill: Dict[str, str],
        desc_row: Dict[str, str],
        pct_bonus: float,
        flat_bonus_calc: str,
        lvl: int,
        blvl: int,
        scenario_skill_levels: Optional[Dict[str, int]] = None,
    ) -> float:
        summon_id = str(skill.get("summon", "") or "").strip().lower()
        mon = self.monstats.get(summon_id) if summon_id else None
        if not mon:
            return pct_bonus
        try:
            min_hp = float(mon.get("minHP", "0") or "0")
        except ValueError:
            min_hp = 0.0
        try:
            max_hp = float(mon.get("maxHP", "0") or "0")
        except ValueError:
            max_hp = 0.0
        if max_hp <= 0 and min_hp > 0:
            max_hp = min_hp
        base_hp = (min_hp + max_hp) / 2.0

        mon_lvl = str(mon.get("Level", "") or "").strip()
        if str(mon.get("noRatio", "") or "").strip() != "1" and mon_lvl in self.monlvl:
            try:
                lvl_mult = float(self.monlvl[mon_lvl].get("HP", "100") or "100") / 100.0
                base_hp *= lvl_mult
            except ValueError:
                pass

        if flat_bonus_calc:
            base_hp += float(self.evaluate_display_formula(flat_bonus_calc, skill, lvl, blvl, desc_row, scenario_skill_levels, use_synergy=True))
        return base_hp * (1.0 + pct_bonus / 100.0)

    def _classify_effect_unit(
        self,
        desc_row: Dict[str, str],
        line_idx: int,
        raw_template: str,
        block: str = "desc",
    ) -> str:
        line_prefix = f"{block}line" if block != "desc" else "descline"
        text_prefix = f"{block}texta" if block != "desc" else "desctexta"
        calc_a_prefix = f"{block}calca" if block != "desc" else "desccalca"
        calc_b_prefix = f"{block}calcb" if block != "desc" else "desccalcb"

        line_id = str(desc_row.get(f"{line_prefix}{line_idx}", "") or "").strip()
        text_key_lower = str(desc_row.get(f"{text_prefix}{line_idx}", "") or "").strip().lower()
        ca_norm = str(desc_row.get(f"{calc_a_prefix}{line_idx}", "") or "").lower().replace(" ", "")
        cb_str = str(desc_row.get(f"{calc_b_prefix}{line_idx}", "") or "").strip()
        try:
            cb_num: Optional[float] = float(cb_str) if cb_str else None
        except ValueError:
            cb_num = None

        if "%%" in raw_template or re.search(r"%\+?d%", raw_template):
            return "%"
        if line_id == "75" and (
            text_key_lower in _PER_SECOND_DAMAGE_KEYS
            or ("*25" in ca_norm and any(tok in ca_norm for tok in ("m1", "miss(", "enms", "exms")))
            or "*12/256" in ca_norm
        ):
            return " dmg/s"
        if (
            line_id in _DURATION_DESCLINES
            or (line_id == "36" and (cb_num in (25.0, 17.5) or text_key_lower in _DURATION_TEXT_KEYS))
            or (line_id in {"74", "75"} and (bool(re.search(r"/25(?!\d)", ca_norm)) or text_key_lower in _DURATION_TEXT_KEYS))
        ):
            return "s"
        if (
            (line_id == "36" and (cb_num == 3.0 or text_key_lower in _DISTANCE_TEXT_KEYS))
            or (line_id == "74" and (".rad" in ca_norm or ca_norm == "rng" or text_key_lower in _DISTANCE_TEXT_KEYS))
        ):
            return "y"
        return ""

    def calculate_display_effect_value(self, skill, desc_row, line_idx, lvl, blvl, block="", scenario_skill_levels: Optional[Dict[str, int]] = None) -> str:
        text_prefix = f"{block}texta" if block else "desctexta"
        line_prefix = f"{block}line" if block else "descline"
        calc_a_prefix = f"{block}calca" if block else "desccalca"
        calc_b_prefix = f"{block}calcb" if block else "desccalcb"

        text_key = str(desc_row.get(text_prefix + str(line_idx), "") or "").strip().lower()
        raw_template = self.repo.get_string(text_key) or ""
        line_id = str(desc_row.get(line_prefix + str(line_idx), "") or "").strip()
        c1, c2 = desc_row.get(calc_a_prefix + str(line_idx), ""), desc_row.get(calc_b_prefix + str(line_idx), "")
        is_range = bool(re.search(r"%\+?d\s*[-~]\s*%\+?d", raw_template)) or (line_id in _RANGE_DESCLINES and bool(c2))

        def get_val(calc, apply_divisor: bool = True):
            if not calc or calc == '':
                return 0.0
            val = self.evaluate_display_formula(calc, skill, lvl, blvl, desc_row, scenario_skill_levels, use_synergy=True)
            calc_str = str(calc).replace(' ', '')
            calc_lower = calc_str.lower()
            if line_id in _RANGE_DESCLINES and 'edln' not in calc_lower and 'len' not in calc_lower:
                etype = str(skill.get('EType', '') or '').strip().lower()
                elen = self.get_display_raw_value(skill, lvl, 'ELen')
                if 'm1' in calc_lower or 'miss(' in calc_lower:
                    m_name = desc_row.get('descmissile1', '')
                    m_row = self.missiles.get(m_name.lower()) if m_name else None
                    if m_row:
                        etype = str(m_row.get('EType', '') or etype).strip().lower()
                        elen = self.get_display_raw_value(m_row, lvl, 'ELen')
                if etype == 'pois' and elen > 0:
                    val = calculate_poison_damage_total(val, elen)
            if line_id == '12':
                val /= FRAMES_PER_SECOND
            elif line_id in {'31', '36'} and apply_divisor and c2:
                try:
                    divisor = float(c2)
                except ValueError:
                    divisor = 0.0
                if divisor > 0 and not (abs(divisor - 256.0) < 1e-9 and any(sym in calc_lower for sym in _MANA_SYMBOLS)):
                    val /= divisor
            if line_id == '13':
                val = self._calculate_summon_life(skill, desc_row, val, str(c2 or ""), lvl, blvl, scenario_skill_levels)
            return val

        if is_range and c2:
            return f"{get_val(c1, apply_divisor=False):.2f}-{get_val(c2, apply_divisor=False):.2f}"
        v_min = get_val(c1)
        return f"{v_min:.2f}"

    def get_skill_display_effects(self, skill_name: str, lvl: int, blvl: int, scenario_skill_levels: Optional[Dict[str, int]] = None) -> List[Dict[str, str]]:
        skill = self.skills[skill_name.lower()]
        desc_row = self.skilldesc[skill.get("skilldesc", "").lower()]
        effects = []
        for block in ["", "dsc2", "dsc3"]:
            text_prefix = f"{block}texta" if block else "desctexta"
            line_prefix = f"{block}line" if block else "descline"
            eff_block = block or "desc"
            for i in range(1, 10):
                if not desc_row.get(f"{line_prefix}{i}") or desc_row.get(f"{line_prefix}{i}") == '0':
                    continue
                text_label = self.repo.get_string(desc_row.get(f"{text_prefix}{i}", "").lower()) or desc_row.get(f"{text_prefix}{i}", "")
                if not text_label:
                    continue
                label = self.build_effect_label(desc_row, i, text_label, eff_block, skill=skill)
                value = self.calculate_display_effect_value(skill, desc_row, i, lvl, blvl, block, scenario_skill_levels)
                unit = self._classify_effect_unit(desc_row, i, text_label, eff_block)
                prefix = "+" if "%+" in text_label and not str(value).startswith("-") else ""
                if re.search(r"%\+?d\s*[-~]\s*%\+?d", text_label) or '-' in value[1:]:
                    formatted_value = f"{value}{unit}"
                else:
                    formatted_value = f"{prefix}{value}{unit}"
                effects.append({"label": label, "value": formatted_value, "block": eff_block})
        return effects

    _SCALING_TOL = 0.015

    @staticmethod
    def _fmt_delta(v: float, *, signed: bool = True) -> str:
        if abs(v) < 0.005:
            return "+0" if signed else "0"
        if abs(v) >= 100:
            return f"{v:+.0f}" if signed else f"{v:.0f}"
        if abs(v) >= 10:
            raw = f"{v:+.1f}" if signed else f"{v:.1f}"
        else:
            raw = f"{v:+.2f}" if signed else f"{v:.2f}"
        return raw.rstrip("0").rstrip(".")

    @classmethod
    def _fmt_band(cls, a: float, b: float) -> str:
        if abs(a - b) <= cls._SCALING_TOL:
            return cls._fmt_delta(a)
        if a >= -0.005 and b >= -0.005:
            return f"{cls._fmt_delta(a)}–{cls._fmt_delta(b, signed=False)}"
        return f"{cls._fmt_delta(a)} to {cls._fmt_delta(b)}"

    def _sample_scaling(self, calc, s, unit, desc_row) -> Optional[Dict[str, Any]]:
        try:
            vals = [float(self.resolve_calc(calc, s, l, bl, desc_row)) for l, bl in [(1, 1), (2, 2), (10, 10), (11, 11), (20, 20), (21, 20), (99, 99)]]
        except Exception:
            return None
        v1, v2, v10, v11, v20, v21, v99 = vals
        d1, d10, ds = v2 - v1, v11 - v10, v21 - v20
        tol = self._SCALING_TOL
        if abs(d1) <= tol and abs(d10) <= tol and abs(v20 - v1) > tol:
            d1 = (v10 - v1) / 9.0
            d10 = (v20 - v10) / 10.0
            if abs(ds) <= tol:
                ds = d10
        if abs(d1) <= tol and abs(d10) <= tol and abs(ds) <= tol:
            kind = "static"
        elif abs(d1 - d10) <= tol:
            kind = "linear"
        elif d1 > d10 + tol:
            kind = "diminishing"
        else:
            kind = "accelerating"
        cap = f"Max: {v99}{unit}" if v99 < (v1 + (99 - 1) * d1) - 0.1 or (abs(v99 - v20) < 0.001 and abs(v20 - v10) > 0.001) else "--"
        if v99 == v1 and v1 == v20 and v1 != 0:
            cap = f"Static: {v1}{unit}"
        return {"v1": v1, "d1": d1, "d10": d10, "ds": ds, "kind": kind, "cap": cap}

    @classmethod
    def _format_single_scaling(cls, m: Dict[str, Any], unit: str, *, include_soft: bool = True) -> str:
        kind = m["kind"]
        d1, d10, ds = m["d1"], m["d10"], m["ds"]
        def fs(v: float) -> str:
            if abs(v) < 0.005:
                return "+0"
            return f"{v:+.2f}".rstrip("0").rstrip(".")
        if kind in {"static", "linear"}:
            sc = f"Linear ({fs(d1)}{unit})"
        elif kind == "diminishing":
            sc = f"Diminishing ({fs(d1)} -> {fs(d10)}{unit})"
        else:
            sc = f"Accelerating ({fs(d1)} -> {fs(d10)}{unit})"
        if include_soft and abs(ds - d10) > cls._SCALING_TOL:
            sc += f" [Soft: {fs(ds)}{unit}]"
        return sc

    def analyze_scaling(self, calc, s, unit, desc_row):
        m = self._sample_scaling(calc, s, unit, desc_row)
        if m is None:
            return "Complex", "--"
        return self._format_single_scaling(m, unit, include_soft=not self.self_only), m["cap"]

    def analyze_range_scaling(self, c1, c2, s, unit, desc_row):
        m1 = self._sample_scaling(c1, s, "", desc_row)
        m2 = self._sample_scaling(c2, s, "", desc_row)
        if m1 is None or m2 is None:
            return "Complex", "--"
        cp1, cp2 = m1["cap"], m2["cap"]
        cap = cp1 if cp1 == cp2 else f"{cp1}/{cp2}"
        k1, k2 = m1["kind"], m2["kind"]
        include_soft = not self.self_only

        if k1 == "static" and k2 == "static":
            return "Static", cap
        if k1 == "static":
            return f"Max: {self._format_single_scaling(m2, unit, include_soft=include_soft)}", cap
        if k2 == "static":
            return f"Min: {self._format_single_scaling(m1, unit, include_soft=include_soft)}", cap

        tol = self._SCALING_TOL
        has_soft = include_soft and (abs(m1["ds"] - m1["d10"]) > tol or abs(m2["ds"] - m2["d10"]) > tol)
        soft_suffix = f" [Soft: {self._fmt_band(m1['ds'], m2['ds'])}{unit}]" if has_soft else ""

        if k1 == k2:
            if k1 == "linear":
                return f"Linear ({self._fmt_band(m1['d1'], m2['d1'])}{unit}){soft_suffix}", cap
            label = k1.title()
            return f"{label} ({self._fmt_band(m1['d1'], m2['d1'])} -> {self._fmt_band(m1['d10'], m2['d10'])}{unit}){soft_suffix}", cap

        return (
            f"Min: {self._format_single_scaling(m1, unit, include_soft=include_soft)} / "
            f"Max: {self._format_single_scaling(m2, unit, include_soft=include_soft)}",
            cap,
        )

    def format_effect_value(self, calc, s, lvl, blvl, desc_row, unit, prefix="", show_formula=False, *, with_synergies: bool = False):
        value = self.resolve_calc(calc, s, lvl, blvl, desc_row, with_synergies=with_synergies)
        if not show_formula:
            return f"{prefix}{value}{unit}"

        expanded = self.expand_calc(calc, s, lvl, blvl, desc_row, with_synergies=with_synergies)
        expanded = re.sub(r"\s+", " ", expanded.replace("[", "").replace("]", "")).strip()
        if expanded == value:
            return f"{prefix}{value}{unit}"
        return f"{expanded} = {prefix}{value}{unit}"

    def _format_synergy_effect(self, dr: Dict[str, str], dsc: str, i: int, s: Dict[str, str]) -> Optional[Dict[str, str]]:
        line_id = str(dr.get(f"{dsc}line{i}", "") or "").strip()
        if line_id not in {"76", "77", "79"}:
            return None
        t_key = str(dr.get(f"{dsc}texta{i}", "") or "").strip()
        template = resolve_localized_string(self.repo, t_key) or t_key
        sid_key = str(dr.get(f"{dsc}textb{i}", "") or "").strip()
        sid_name = resolve_localized_string(self.repo, sid_key) or sid_key
        if not sid_name:
            return None

        ca = str(dr.get(f"{dsc}calca{i}", "") or "").strip()
        cb = str(dr.get(f"{dsc}calcb{i}", "") or "").strip()
        v_a = str(self.resolve_calc(ca, s, 1, 1, dr) or "").strip() if ca else ""
        v_b = str(self.resolve_calc(cb, s, 1, 1, dr) or "").strip() if cb else ""

        def _fmt_num(raw_num: str, include_plus: bool) -> str:
            try:
                num = float(raw_num)
            except ValueError:
                return raw_num
            if abs(num - round(num)) < 1e-6:
                txt = str(int(round(num)))
            else:
                txt = f"{num:.2f}".rstrip("0").rstrip(".")
            if include_plus and not txt.startswith(("+", "-")):
                return f"+{txt}"
            return txt

        if line_id == "79" and v_a and v_b:
            try:
                ratio = float(v_a) / float(v_b)
                values: List[str] = [_fmt_num(str(ratio), False)]
            except (ValueError, ZeroDivisionError):
                values = [v for v in (v_a, v_b) if v]
        else:
            values = [v for v in ((v_a, v_b) if line_id == "77" else (v_a,)) if v]

        clean_tpl = re.sub(r"^%s\s*:?\s*", "", template)
        slots = _PRINTF_TOKEN_RE.findall(clean_tpl)
        if slots and len(values) >= len(slots):
            vals_iter = iter(values)
            effect_text = _PRINTF_TOKEN_RE.sub(
                lambda m: _fmt_num(next(vals_iter), "+" in m.group(0)),
                clean_tpl,
            ).replace("%%", "%")
        else:
            rendered_tpl = clean_tpl.replace("%%", "%")
            clean_vals = [_fmt_num(v, False) for v in values]
            effect_text = f"{rendered_tpl} ({', '.join(clean_vals)})" if rendered_tpl and clean_vals else (rendered_tpl or ", ".join(clean_vals))

        return {"name": sid_name, "effect": effect_text.strip()}

    def _compute_descline_effects(
        self,
        s: Dict[str, str],
        dr: Dict[str, str],
        *,
        canonical_for_math: bool = False,
    ) -> List[Dict[str, Any]]:
        effects: List[Dict[str, Any]] = []
        for i in range(1, 7):
            if not dr.get(f"descline{i}") or dr.get(f"descline{i}") == "0":
                continue
            raw_text_key = dr.get(f"desctexta{i}", "")
            text_key = raw_text_key.lower()
            loc_tl = (
                resolve_localized_string(self.repo, text_key)
                or self.repo.get_string(text_key)
                or raw_text_key
            )
            if canonical_for_math:
                canon_tl = resolve_canonical_string(self.repo, text_key) or raw_text_key
                # If canonical lookup returned raw key when strings exist in repo, fall back cleanly
                if canon_tl == raw_text_key and loc_tl != raw_text_key and not resolve_canonical_string(self.repo, raw_text_key):
                    math_tl = loc_tl
                else:
                    math_tl = canon_tl
            else:
                math_tl = self.repo.get_string(text_key) or raw_text_key

            unit = self._classify_effect_unit(dr, i, math_tl, "desc")
            c1, c2 = dr.get(f"desccalca{i}", ""), dr.get(f"desccalcb{i}", "")
            loc_label = self.build_effect_label(dr, i, loc_tl if canonical_for_math else math_tl, "desc", skill=s)
            canon_label = self.build_effect_label(dr, i, math_tl, "desc", skill=s) if canonical_for_math else loc_label
            line_id = str(dr.get(f"descline{i}", "") or "").strip()
            is_range = bool(re.search(r"%\+?d\s*[-~]\s*%\+?d", math_tl)) and bool(c2)
            if not is_range and line_id in _RANGE_DESCLINES and bool(c1) and bool(c2):
                is_range = True

            pts = [(1, 1, False), (10, 10, False), (20, 20, False), (30, 20, bool(self.self_only))]
            if is_range:
                sc, cap = self.analyze_range_scaling(c1, c2, s, unit, dr)
                show_formula = sc == "Complex"
                v = [self.format_effect_value(c, s, l, bl, dr, "", show_formula=show_formula, with_synergies=ws) for c in [c1, c2] for l, bl, ws in pts]
                formula_str = self.format_effect_formula(c1, c2, s, dr, is_range=True)
                effects.append({
                    "line_idx": i,
                    "raw_text_key": raw_text_key,
                    "label": loc_label,
                    "canonical_label": canon_label,
                    "scaling": sc,
                    "l1": f"{v[0]}-{v[4]}{unit}",
                    "l10": f"{v[1]}-{v[5]}{unit}",
                    "l20": f"{v[2]}-{v[6]}{unit}",
                    "l30": f"{v[3]}-{v[7]}{unit}",
                    "limit": cap,
                    "formula": formula_str,
                })
            else:
                c1_eval = c1
                applied_divisor = ""
                summon_life = self.summon_base_life(s) if line_id == "13" and c1 else None
                if summon_life is not None:
                    # Line 13 is the summon's life: its base life raised by calc A %, plus calc B.
                    c1_eval = f"{summon_life}*(100+({c1}))/100" + (f"+({c2})" if str(c2 or "").strip() else "")
                if self.self_only and line_id in {"12", "31", "36"}:
                    cb_raw = str(c2 or "").strip()
                    if cb_raw:
                        try:
                            cb_num = float(cb_raw)
                        except ValueError:
                            cb_num = 0.0
                        c1_low = str(c1 or "").lower()
                        skip_mana = cb_num == 256.0 and any(tok in c1_low for tok in ("usmc", "mps", "manc", "manv"))
                        # miss('x'.rang) is in frames, like the game's identifier, so a
                        # divisor of 25 turns it into seconds like any other value.
                        if cb_num > 0 and not skip_mana:
                            c1_eval = f"({c1})/({float(cb_raw)})"
                            applied_divisor = cb_raw
                sc, cap = self.analyze_scaling(c1_eval, s, unit, dr)
                raw_values = [self.resolve_calc(c1_eval, s, l, bl, dr, with_synergies=ws) for l, bl, ws in pts]
                pref = "+" if "%+" in math_tl and not str(raw_values[0]).startswith("-") else ""
                show_formula = sc == "Complex"
                v = [self.format_effect_value(c1_eval, s, l, bl, dr, unit, pref, show_formula, with_synergies=ws) for l, bl, ws in pts]
                formula_str = self.format_effect_formula(c1, c2, s, dr, is_range=False, divisor=applied_divisor)
                if summon_life is not None:
                    formula_str = f"{summon_life} × (1 + ({formula_str})/100) (Normal)"
                effects.append({
                    "line_idx": i,
                    "raw_text_key": raw_text_key,
                    "label": loc_label,
                    "canonical_label": canon_label,
                    "scaling": sc,
                    "l1": v[0],
                    "l10": v[1],
                    "l20": v[2],
                    "l30": v[3],
                    "limit": cap,
                    "formula": formula_str,
                })
        return effects

    def extract_classic_effects_and_labels(self) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, str]]:
        """Extract locale-neutral scaling tables + per-locale effect labels for all class skills."""
        by_skill: Dict[str, List[Dict[str, Any]]] = {}
        labels: Dict[str, str] = {}
        label_specs: List[Tuple[str, str, str, str]] = []
        for s in self.skills.values():
            if not s.get("charclass"):
                continue
            dr = self.skilldesc.get(s.get("skilldesc", "").lower())
            if not dr:
                continue
            skill_id = str(s.get("skill", "") or "").strip()
            etype = str(s.get("EType", "") or "").strip()
            s_slug = slugify(skill_id)
            computed = self._compute_descline_effects(s, dr, canonical_for_math=True)
            rows: List[Dict[str, Any]] = []
            for eff in computed:
                eff_key = f"eff:{s_slug}:{eff['line_idx']}"
                labels[eff_key] = eff["label"]
                label_specs.append((eff_key, str(eff.get("raw_text_key") or ""), etype, str(eff["canonical_label"] or "")))
                rows.append({
                    "label_key": eff_key,
                    "fallback_label": eff["canonical_label"],
                    "scaling": eff["scaling"],
                    "l1": eff["l1"],
                    "l10": eff["l10"],
                    "l20": eff["l20"],
                    "l20_soft10": eff["l30"],
                    "limit": eff["limit"],
                    "formula": eff["formula"],
                })
            by_skill[skill_id.lower()] = rows
        self._last_classic_label_specs = tuple(label_specs)
        return by_skill, labels

    def extract_classic_effects_labels_and_specs(
        self,
    ) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, str], Tuple[Tuple[str, str, str, str], ...]]:
        """Extract scaling tables, resolved labels, and reusable label specs in one pass."""
        by_skill, labels = self.extract_classic_effects_and_labels()
        return by_skill, labels, getattr(self, "_last_classic_label_specs", ())

    def generate_skill_tree(self, char_class_abbr: str) -> SkillTreeDTO:
        cc = char_class_abbr.lower()
        cs = [s for s in self.skills.values() if s.get("charclass") == cc]
        class_name = self.class_map.get(cc, cc.upper())
        skills_dto = []
        for s in cs:
            dr = self.skilldesc.get(s.get("skilldesc", "").lower())
            if not dr: continue

            skill_id = s.get("skill", "")
            skill_name_key = dr.get("str name", "").lower()
            skill_name = resolve_localized_string(self.repo, skill_name_key) or resolve_localized_string(self.repo, skill_id) or skill_id

            effects = [
                {
                    "label": eff["label"],
                    "scaling": eff["scaling"],
                    "l1": eff["l1"],
                    "l10": eff["l10"],
                    "l20": eff["l20"],
                    "l30": eff["l30"],
                    "limit": eff["limit"],
                    "formula": eff["formula"],
                }
                for eff in self._compute_descline_effects(s, dr, canonical_for_math=False)
            ]

            synergies = []
            for dsc in ["dsc2", "dsc3"]:
                for i in range(1, 8):
                    syn_entry = self._format_synergy_effect(dr, dsc, i, s)
                    if syn_entry:
                        synergies.append(syn_entry)

            skills_dto.append({
                "id": skill_id,
                "name": skill_name,
                "slug": slugify(skill_id or skill_name),
                "effects": effects,
                "synergies": synergies,
                "raw_row": s
            })

        return {"class_name": class_name, "skills": skills_dto}

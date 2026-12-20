"""Engine-verified item proc and hit trigger classifier for player skills.

Classifies whether each skill triggers:
- ``melee_splash`` (``item_splashonhit``, stat 384 -> ``domeleedamage``)
- ``on_striking`` (``item_skillonhit``, stat 198 -> ``domeleedamage`` / ``domissiledamage``)
- ``on_attack`` (``item_skillonattack``, stat 195 -> ``domeleeattack``; ``domissileattack`` is unused in D2Game)
- ``on_kill`` (``item_skillonkill``, stat 196 -> ``kill``)

Rules are derived directly from D2MOO server combat / missile code and each
data snapshot's ``skills.txt`` and ``missiles.txt`` rows.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

from d2lib.skill_engine import (
    DECOY_WALL_SRVDOFUNCS,
    HITFLAGS_FORCE_SRC_EVENT,
    HITFLAGS_NO_TRIGGERED_EVENTS,
    INITIAL_MELEE_ONLY_SRVDOFUNCS,
    MELEE_SRVDOFUNCS,
    MINION_TRAP_SRVDOFUNCS,
    MISSILE_SRVDOFUNCS,
    NON_KILLING_SRVDOFUNCS,
    RESULTFLAGS_BLOCKS_DMG_EVENT,
    SRVDOFUNC_BLADE_FURY,
    SRVDOFUNC_BLADE_SHIELD,
    SRVDOFUNC_COLD_ARMOR,
    SRVDOFUNC_CORPSE_EXPLOSION,
    SRVDOFUNC_ELDRITCH,
    SRVDOFUNC_FAN,
    SRVDOFUNC_NOVA,
    SRVDOFUNC_STATIC_FIELD,
    SRVDOFUNC_STRAFE,
    SRVDOFUNC_UNINTERRUPTABLE,
    SRVDOFUNC_WEAPON_BUFF,
    THROW_SRVDOFUNCS,
    UNVERIFIED_ROTW_SRVDOFUNCS,
    cell_value as _cell,
    lookup_record as _lookup_record,
    parse_int as _parse_int,
)


def _lookup_missile(
    skill_row: Mapping[str, Any],
    missiles_table: Mapping[str, Mapping[str, Any]],
    missile_aliases: Optional[Mapping[str, str]] = None,
) -> Tuple[str, Optional[Mapping[str, Any]]]:
    for field in ("srvmissile", "srvmissilea"):
        raw = _cell(skill_row, field)
        if not raw:
            continue
        key, row = _lookup_record(missiles_table, raw, aliases=missile_aliases)
        if row is not None:
            return key, row
        return raw.lower(), None
    return "", None


def _effective_missile_src_damage(
    skill_row: Mapping[str, Any],
    missile_row: Mapping[str, Any],
    skills_table: Mapping[str, Mapping[str, Any]],
    skill_aliases: Optional[Mapping[str, str]] = None,
) -> Tuple[int, bool]:
    """Compute effective missile SrcDamage matching D2Common/Units/Missile.cpp."""
    m_src = _parse_int(_cell(missile_row, "SrcDamage"), 0)
    m_skill_name = _cell(missile_row, "Skill")
    m_missile_skill = _cell(missile_row, "MissileSkill") == "1"

    if m_skill_name or m_missile_skill:
        if m_src == -1:
            return 0, True
        ref_row = None
        if m_skill_name:
            _, ref_row = _lookup_record(skills_table, m_skill_name, aliases=skill_aliases)
        if ref_row is None and not m_skill_name:
            ref_row = skill_row
        return _parse_int(_cell(ref_row, "SrcDam"), 0), False

    return m_src, False


def _entry(triggers: Optional[bool], text: str, evidence: str) -> Dict[str, Any]:
    return {"triggers": triggers, "text": text, "evidence": evidence}


def _has_direct_damage(
    skill_row: Mapping[str, Any],
    missiles_table: Mapping[str, Mapping[str, Any]],
    missile_aliases: Optional[Mapping[str, str]] = None,
) -> bool:
    if (
        (_parse_int(_cell(skill_row, "MinDam"), 0) > 0 and _parse_int(_cell(skill_row, "MaxDam"), 0) > 0)
        or (_parse_int(_cell(skill_row, "EMin"), 0) > 0 and _parse_int(_cell(skill_row, "EMax"), 0) > 0)
        or _parse_int(_cell(skill_row, "SrcDam"), 0) > 0
    ):
        return True

    _, missile_row = _lookup_missile(skill_row, missiles_table, missile_aliases=missile_aliases)
    if missile_row is not None and (
        (_parse_int(_cell(missile_row, "MinDamage"), 0) > 0 and _parse_int(_cell(missile_row, "MaxDamage"), 0) > 0)
        or (_parse_int(_cell(missile_row, "EMin"), 0) > 0 and _parse_int(_cell(missile_row, "EMax"), 0) > 0)
        or _parse_int(_cell(missile_row, "SrcDamage"), 0) > 0
    ):
        return True

    return False


def _classify_on_kill(
    skill_row: Mapping[str, Any],
    do: str,
    rf: int,
    blocks_dmg_event: bool,
    missiles_table: Mapping[str, Mapping[str, Any]],
    missile_aliases: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    if do in UNVERIFIED_ROTW_SRVDOFUNCS:
        return _entry(None, f"Unverified (RotW srvdofunc {do})", f"srvdofunc={do}")
    if do == SRVDOFUNC_UNINTERRUPTABLE:
        return _entry(False, "No (uninterruptable)", "srvdofunc=76 (STATE_UNINTERRUPTABLE)")
    if blocks_dmg_event:
        return _entry(False, "No (ResultFlags=32)", f"srvdofunc={do or '0'}, ResultFlags={rf}")
    if do in MINION_TRAP_SRVDOFUNCS:
        return _entry(False, "No (minion/trap)", f"srvdofunc={do} (minion/trap)")
    if do in DECOY_WALL_SRVDOFUNCS:
        return _entry(False, "No", f"srvdofunc={do} (decoy/wall)")
    if _cell(skill_row, "summon") != "" and do not in MELEE_SRVDOFUNCS:
        return _entry(False, "No (minion/trap)", f"summon={_cell(skill_row, 'summon')}")
    if do == SRVDOFUNC_STATIC_FIELD:
        return _entry(False, "No (cannot kill)", "srvdofunc=20 (Static Field)")
    if do in MELEE_SRVDOFUNCS or do in THROW_SRVDOFUNCS or do == SRVDOFUNC_CORPSE_EXPLOSION:
        return _entry(True, "Yes", f"srvdofunc={do} (player kill)")
    if do == SRVDOFUNC_COLD_ARMOR:
        if (
            _cell(skill_row, "EType").lower() == "cold"
            and _parse_int(_cell(skill_row, "EMin"), 0) > 0
            and _parse_int(_cell(skill_row, "EMax"), 0) > 0
        ):
            return _entry(True, "Yes (retaliation)", "srvdofunc=18 (cold armor retaliation)")
        return _entry(False, "No", "srvdofunc=18 (buff)")
    if do in NON_KILLING_SRVDOFUNCS:
        return _entry(False, "No", f"srvdofunc={do}")
    if (
        do == SRVDOFUNC_WEAPON_BUFF
        and _cell(skill_row, "passiveitype") != ""
        and _lookup_missile(skill_row, missiles_table, missile_aliases=missile_aliases)[1] is None
    ):
        return _entry(False, "No (weapon buff)", "srvdofunc=23 (weapon buff)")
    if _has_direct_damage(skill_row, missiles_table, missile_aliases=missile_aliases):
        return _entry(True, "Yes", f"srvdofunc={do or '0'} (direct damage)")
    return _entry(False, "No", f"srvdofunc={do or '0'}")


def _classify_missile_on_striking(
    skill_row: Mapping[str, Any],
    do: str,
    blocks_dmg_event: bool,
    skills_table: Mapping[str, Mapping[str, Any]],
    missile_name: str,
    missile_row: Mapping[str, Any],
    *,
    skill_aliases: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Evaluate UNITEVENT_DOMISSILEDMG for a skill's primary missile row."""
    m_hf = _parse_int(_cell(missile_row, "HitFlags"), 0)
    m_rf = _parse_int(_cell(missile_row, "ResultFlags"), 0)
    m_srv_hit = _parse_int(_cell(missile_row, "pSrvHitFunc"), 0)
    m_srv_dmg = _parse_int(_cell(missile_row, "pSrvDmgFunc"), 0)
    applies_txt_hitflags = bool(m_srv_hit or m_srv_dmg)
    eff_src, explicitly_disabled = _effective_missile_src_damage(
        skill_row, missile_row, skills_table, skill_aliases=skill_aliases
    )
    blocks_dmg = blocks_dmg_event or bool(m_rf & RESULTFLAGS_BLOCKS_DMG_EVENT)
    no_triggered_events = applies_txt_hitflags and bool(m_hf & HITFLAGS_NO_TRIGGERED_EVENTS)
    force_src_event = applies_txt_hitflags and bool(m_hf & HITFLAGS_FORCE_SRC_EVENT)

    if blocks_dmg:
        trig = False
        txt = "No (ResultFlags=32)"
    elif no_triggered_events:
        trig = False
        txt = "No (HitFlags=128)"
    elif eff_src <= 0 and not force_src_event:
        trig = False
        txt = "No (SrcDamage=-1)" if explicitly_disabled else "No"
    else:
        trig = True
        if do == SRVDOFUNC_ELDRITCH:
            txt = "Yes (warp explosion)" if _cell(skill_row, "warp") == "1" else "Yes (missile hit)"
        elif do == SRVDOFUNC_FAN:
            calc3 = _cell(skill_row, "calc3")
            if calc3 in {"", "0"}:
                txt = "Yes (all arrows)" if "arrow" in missile_name else "Yes (all missiles)"
            else:
                txt = f"Yes (center {calc3} arrows only)"
        elif do == SRVDOFUNC_NOVA:
            txt = "Yes (nova missiles)"
        elif do == SRVDOFUNC_BLADE_FURY:
            txt = "Yes (blade missile)"
        elif do == SRVDOFUNC_STRAFE:
            txt = "Yes (each arrow)"
        else:
            txt = "Yes (arrow hit)" if "arrow" in missile_name else "Yes (missile hit)"

    if no_triggered_events or (force_src_event and eff_src <= 0):
        ev = f"srvdofunc={do or '0'}, missile={missile_name}, HitFlags={m_hf}"
    else:
        ev = f"srvdofunc={do or '0'}, missile={missile_name}, effectiveSrcDam={eff_src}"
    return _entry(trig, txt, ev)


def classify_skill_procs(
    skill_row: Optional[Mapping[str, Any]],
    skills_table: Mapping[str, Mapping[str, Any]],
    missiles_table: Mapping[str, Mapping[str, Any]],
    *,
    skill_aliases: Optional[Mapping[str, str]] = None,
    missile_aliases: Optional[Mapping[str, str]] = None,
) -> Optional[Dict[str, Dict[str, Any]]]:
    """Classify Melee Splash, CtC on Striking, and CtC on Attack for a skill row."""
    if not skill_row:
        return None

    do = _cell(skill_row, "srvdofunc")
    rf = _parse_int(_cell(skill_row, "ResultFlags"), 0)
    blocks_dmg_event = bool(rf & RESULTFLAGS_BLOCKS_DMG_EVENT)
    on_kill = _classify_on_kill(
        skill_row, do, rf, blocks_dmg_event, missiles_table, missile_aliases=missile_aliases
    )

    if do in UNVERIFIED_ROTW_SRVDOFUNCS:
        label = f"Unverified (RotW srvdofunc {do})"
        ev = f"srvdofunc={do}"
        return {
            "melee_splash": _entry(None, label, ev),
            "on_striking": _entry(None, label, ev),
            "on_attack": _entry(None, label, ev),
            "on_kill": on_kill,
        }

    if do == SRVDOFUNC_UNINTERRUPTABLE:
        ev = "srvdofunc=76 (STATE_UNINTERRUPTABLE)"
        return {
            "melee_splash": _entry(False, "No (uninterruptable)", ev),
            "on_striking": _entry(False, "No (uninterruptable)", ev),
            "on_attack": _entry(False, "No (uninterruptable)", ev),
            "on_kill": on_kill,
        }

    if do == SRVDOFUNC_BLADE_SHIELD:
        ev_dmg = f"srvdofunc=54, ResultFlags={rf}"
        dmg_triggers = not blocks_dmg_event
        dmg_text = "No (ResultFlags=32)" if blocks_dmg_event else "Yes"
        return {
            "melee_splash": _entry(dmg_triggers, dmg_text, ev_dmg),
            "on_striking": _entry(dmg_triggers, dmg_text, ev_dmg),
            "on_attack": _entry(True, "Yes", "srvdofunc=54"),
            "on_kill": on_kill,
        }

    if do in MELEE_SRVDOFUNCS:
        is_initial_only = do in INITIAL_MELEE_ONLY_SRVDOFUNCS
        yes_label = "Yes (initial melee hit)" if is_initial_only else "Yes"
        dmg_triggers = not blocks_dmg_event
        dmg_text = "No (ResultFlags=32)" if blocks_dmg_event else yes_label
        dmg_ev = f"srvdofunc={do}" + (f", ResultFlags={rf}" if rf else "")
        return {
            "melee_splash": _entry(dmg_triggers, dmg_text, dmg_ev),
            "on_striking": _entry(dmg_triggers, dmg_text, dmg_ev),
            "on_attack": _entry(True, "Yes", f"srvdofunc={do}"),
            "on_kill": on_kill,
        }

    if do == SRVDOFUNC_ELDRITCH:
        missile_name, missile_row = _lookup_missile(
            skill_row, missiles_table, missile_aliases=missile_aliases
        )
        if missile_row is None and not (_cell(skill_row, "srvmissile") or _cell(skill_row, "srvmissilea")):
            is_both = _cell(skill_row, "range").lower() == "both"
            dmg_triggers = not blocks_dmg_event
            ev_dmg = f"srvdofunc=166" + (f", ResultFlags={rf}" if rf else "")
            splash_txt = "No (ResultFlags=32)" if blocks_dmg_event else ("Yes (melee weapon)" if is_both else "Yes")
            strike_txt = "No (ResultFlags=32)" if blocks_dmg_event else ("Yes (melee or ranged)" if is_both else "Yes")
            attack_txt = "Yes (melee weapon)" if is_both else "Yes"
            return {
                "melee_splash": _entry(dmg_triggers, splash_txt, ev_dmg),
                "on_striking": _entry(dmg_triggers, strike_txt, ev_dmg),
                "on_attack": _entry(True, attack_txt, "srvdofunc=166"),
                "on_kill": on_kill,
            }
        splash = _entry(False, "No", f"srvdofunc=166, missile={missile_name or 'none'} (non-melee)")
        on_attack = _entry(False, "No", "domissileattack unused in engine")
        if missile_row is None:
            on_striking = _entry(False, "No", "srvdofunc=166, no missile")
        else:
            on_striking = _classify_missile_on_striking(
                skill_row,
                do,
                blocks_dmg_event,
                skills_table,
                missile_name,
                missile_row,
                skill_aliases=skill_aliases,
            )
        return {
            "melee_splash": splash,
            "on_striking": on_striking,
            "on_attack": on_attack,
            "on_kill": on_kill,
        }

    if do in MISSILE_SRVDOFUNCS:
        splash = _entry(False, "No", f"srvdofunc={do or '0'} (non-melee)")
        on_attack = _entry(False, "No", "domissileattack unused in engine")

        if do in THROW_SRVDOFUNCS:
            trig = not blocks_dmg_event
            txt = "No (ResultFlags=32)" if blocks_dmg_event else "Yes (thrown weapon)"
            on_striking = _entry(trig, txt, f"srvdofunc={do}")
        else:
            missile_name, missile_row = _lookup_missile(
                skill_row, missiles_table, missile_aliases=missile_aliases
            )
            if missile_row is None:
                on_striking = _entry(False, "No", f"srvdofunc={do or '0'}, no missile")
            else:
                on_striking = _classify_missile_on_striking(
                    skill_row,
                    do,
                    blocks_dmg_event,
                    skills_table,
                    missile_name,
                    missile_row,
                    skill_aliases=skill_aliases,
                )

        return {
            "melee_splash": splash,
            "on_striking": on_striking,
            "on_attack": on_attack,
            "on_kill": on_kill,
        }

    ev = f"srvdofunc={do}"
    return {
        "melee_splash": _entry(False, "No", ev),
        "on_striking": _entry(False, "No", ev),
        "on_attack": _entry(False, "No", ev),
        "on_kill": on_kill,
    }

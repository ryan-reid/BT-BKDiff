"""Data-driven hidden damage & delivery mechanic extractor for BKDiablo skills."""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from d2lib.game_math import FRAMES_PER_SECOND
from d2lib.domain.skill_procs import _effective_missile_src_damage
from d2lib.skill_engine import (
    FIXED_POINT_SCALE,
    FROZEN_ORB_DEFAULT_ANGLE_STEP,
    FROZEN_ORB_DIRECTIONS,
    HITFLAGS_LEECH,
    HYDRA_HEADS_PER_CAST,
    JAB_STRIKES,
    MELEE_SRVDOFUNCS,
    PASSTHROUGH_SRVDOFUNCS,
    PERMANENT_DURATION_FRAMES,
    PERMANENT_DURATION_HOURS_DIVISOR,
    PIERCE_MAX_IMPACTS,
    PIERCE_MAX_PIERCES,
    PSRVDOFUNC_NORMAL,
    PSRVDOFUNC_ORB,
    PSRVDOFUNC_POISON_CONTAGION,
    PSRVDOFUNC_POISON_TRAIL,
    PSRVHITFUNC_ALLY_WARCRY,
    PSRVHITFUNC_AREA_BOLTS,
    PSRVHITFUNC_BOULDER,
    PSRVHITFUNC_BOULDER_EMERGE,
    PSRVHITFUNC_CHAIN,
    PSRVHITFUNC_EXPLOSION,
    PSRVHITFUNC_FIRE_PATCH,
    PSRVHITFUNC_FULL_DAMAGE_TARGETS,
    PSRVHITFUNC_IMPACT_DELAY,
    PSRVHITFUNC_LINGERING_CLOUD,
    PSRVHITFUNC_NOVA,
    PSRVHITFUNC_ORB,
    PSRVHITFUNC_POISON_CLOUD,
    PSRVHITFUNC_SPLIT,
    RESULTFLAGS_KNOCKBACK,
    RESULTFLAGS_PULL,
    SRVDOFUNC_ARMAGEDDON,
    SRVDOFUNC_BLADE_FURY,
    SRVDOFUNC_CHARGED_STRIKE,
    SRVDOFUNC_CLEAVE,
    SRVDOFUNC_ELDRITCH,
    SRVDOFUNC_FAN,
    SRVDOFUNC_HYDRA,
    SRVDOFUNC_JAB,
    SRVDOFUNC_LIGHTNING_STRIKE,
    SRVDOFUNC_NOVA,
    SRVDOFUNC_RABIES,
    SRVDOFUNC_REDEMPTION,
    SRVDOFUNC_SMITE,
    THROW_SRVDOFUNCS,
    cell_value as _cell,
    lookup_record as _lookup_record,
    parse_int as _parse_int,
)


AURAFILTER_UNDEAD_ONLY = 0x4000
_CATEGORY_ORDER = {"delivery": 0, "damage": 1, "timing": 2, "effect": 3}
_SYNERGY_REF_RE = re.compile(r"skill\(\s*'([^']+)'\s*\.\s*(blvl|lvl)\s*\)", re.IGNORECASE)
_OWN_LVL_TOKEN_RE = re.compile(r"\b(?:b?lvl|ln\d\d|dm\d\d)\b", re.IGNORECASE)


def _row(category: str, label: str, value: str) -> Dict[str, str]:
    return {"category": category, "label": label, "value": value}


def _fmt_pct(num_over_128: int) -> str:
    pct = num_over_128 * 100.0 / FIXED_POINT_SCALE
    if abs(pct - round(pct)) < 1e-6:
        return f"{int(round(pct))}%"
    return f"{pct:.1f}".rstrip("0").rstrip(".") + "%"


def _fmt_frames(frames: int) -> str:
    return f"{frames}f ({frames / FRAMES_PER_SECOND:.2f}s)"


def _fmt_rate_verb(verb: str, frames: int) -> str:
    hz = FRAMES_PER_SECOND / frames
    hz_str = f"{int(round(hz))}" if abs(hz - round(hz)) < 1e-6 else f"{hz:.2f}".rstrip("0").rstrip(".")
    return f"{verb} every {frames}f ({frames / FRAMES_PER_SECOND:.2f}s, {hz_str}/s)"


def _fmt_yards(subtiles: int) -> str:
    yards = subtiles * 2.0 / 3.0
    if abs(yards - round(yards)) < 1e-6:
        return f"{int(round(yards))}y"
    return f"{yards:.1f}".rstrip("0").rstrip(".") + "y"


def _fmt_scale(v1: Optional[int], v20: Optional[int], v30: Optional[int]) -> Optional[str]:
    if v1 is None or v20 is None:
        return None
    if v30 is not None and v30 != v20:
        return f"{v1} \u2192 {v20} \u2192 {v30} (L1 / L20 / L20+10)"
    if v1 != v20:
        return f"{v1} \u2192 {v20} (L1 / L20)"
    return str(v1)


def _skill_missiles(
    skill_row: Mapping[str, Any],
    missiles_table: Mapping[str, Mapping[str, Any]],
    missile_aliases: Optional[Mapping[str, str]] = None,
) -> List[Tuple[str, Mapping[str, Any]]]:
    found: List[Tuple[str, Mapping[str, Any]]] = []
    seen = set()
    for field in ("srvmissile", "srvmissilea", "srvmissileb", "srvmissilec"):
        raw = _cell(skill_row, field)
        if not raw:
            continue
        key, row = _lookup_record(missiles_table, raw, aliases=missile_aliases)
        if row is not None and key not in seen:
            seen.add(key)
            found.append((key, row))
    return found


def _eval_calc_int(
    analyzer: Any,
    calc: str,
    skill_row: Mapping[str, Any],
    lvl: int,
    blvl: int,
    *,
    with_synergies: bool = False,
) -> Optional[int]:
    if analyzer is None or not calc:
        return None
    try:
        val = float(analyzer.resolve_calc(calc, skill_row, lvl, blvl, with_synergies=with_synergies))
        return int(val)
    except Exception:
        return None


def _fmt_l1_l20_l30(analyzer: Any, calc: str, skill_row: Mapping[str, Any]) -> Optional[str]:
    v1 = _eval_calc_int(analyzer, calc, skill_row, 1, 1, with_synergies=False)
    v20 = _eval_calc_int(analyzer, calc, skill_row, 20, 20, with_synergies=False)
    v30 = _eval_calc_int(analyzer, calc, skill_row, 30, 20, with_synergies=True)
    return _fmt_scale(v1, v20, v30)


def _eval_synergy_breakpoints(
    expr: str,
    skill_row: Mapping[str, Any],
    analyzer: Any,
    max_lvl: int = 20,
) -> Optional[Tuple[str, str, List[Tuple[int, int]]]]:
    """Evaluate a formula driven by a single skill('<Name>'.blvl|lvl) synergy across 0..max_lvl."""
    if analyzer is None or not expr:
        return None
    matches = list(_SYNERGY_REF_RE.finditer(expr))
    if not matches:
        return None
    unique_refs = {(m.group(1).strip(), m.group(2).lower()) for m in matches}
    if len(unique_refs) != 1:
        return None
    stripped = _SYNERGY_REF_RE.sub("0", expr)
    if _OWN_LVL_TOKEN_RE.search(stripped):
        return None

    syn_name, field = next(iter(unique_refs))
    steps: List[Tuple[int, int]] = []
    for s_val in range(0, max_lvl + 1):
        substituted = _SYNERGY_REF_RE.sub(str(s_val), expr)
        val = _eval_calc_int(analyzer, substituted, skill_row, 1, 1, with_synergies=False)
        if val is None:
            return None
        if not steps or val != steps[-1][1]:
            steps.append((s_val, val))
    if len(steps) < 2:
        return None
    return syn_name, field, steps


def _fmt_range_frames(
    raw_range: str,
    skill_row: Mapping[str, Any],
    analyzer: Any,
    *,
    in_parens: bool = False,
) -> str:
    """Format a missile Range cell (static integer or formula) into frame travel text."""
    text = str(raw_range or "").strip()
    if not text:
        return "?f travel"
    if text.isdigit():
        return f"{text}f travel"
    v1 = _eval_calc_int(analyzer, text, skill_row, 1, 1, with_synergies=False)
    v20 = _eval_calc_int(analyzer, text, skill_row, 20, 20, with_synergies=False)
    v30 = _eval_calc_int(analyzer, text, skill_row, 30, 20, with_synergies=True)
    if v1 is not None and v20 is not None:
        if v30 is not None and v30 != v20:
            suffix = "at L1\u2013L20+10" if in_parens else "(L1 / L20 / L20+10)"
            return f"{v1}f \u2192 {v20}f \u2192 {v30}f travel {suffix}"
        if v1 != v20:
            suffix = "at L1\u2013L20" if in_parens else "(L1 / L20)"
            return f"{v1}f \u2192 {v20}f travel {suffix}"
        return f"{v1}f travel"
    return f"{text}f travel"


def _throwing_chain_summary(
    missiles_table: Mapping[str, Mapping[str, Any]],
    weapons_table: Optional[Iterable[Mapping[str, Any]]],
    missile_aliases: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    if not weapons_table:
        return None
    missiles_by_id: Dict[str, str] = {}
    for key, m_row in missiles_table.items():
        mid = _cell(m_row, "*ID") or _cell(m_row, "Id")
        if mid:
            missiles_by_id[mid] = key

    for w_row in weapons_table:
        mtype = _cell(w_row, "missiletype")
        if not mtype or mtype not in missiles_by_id:
            continue
        cur_row = missiles_table.get(missiles_by_id[mtype])
        if not cur_row or _cell(cur_row, "pSrvHitFunc") != PSRVHITFUNC_SPLIT:
            continue
        chain: List[Tuple[Mapping[str, Any], float]] = []
        stage_pct = max(0, _parse_int(_cell(cur_row, "SrcDamage"), FIXED_POINT_SCALE)) * 100.0 / FIXED_POINT_SCALE
        visited = set()
        node = cur_row
        while node is not None and len(chain) < 10:
            mkey = _cell(node, "Missile").lower()
            if mkey in visited:
                break
            visited.add(mkey)
            chain.append((node, stage_pct))
            nxt_name = _cell(node, "HitSubMissile1")
            if not nxt_name:
                break
            _, nxt_row = _lookup_record(missiles_table, nxt_name, aliases=missile_aliases)
            if nxt_row is None:
                break
            nxt_miss_dmg = _parse_int(_cell(nxt_row, "SrcMissDmg"), 0)
            if nxt_miss_dmg > 0:
                stage_pct = stage_pct * (nxt_miss_dmg / FIXED_POINT_SCALE)
            else:
                stage_pct = max(0, _parse_int(_cell(nxt_row, "SrcDamage"), 0)) * 100.0 / FIXED_POINT_SCALE
            node = nxt_row

        if len(chain) >= 2:
            pcts = []
            for _, p in chain:
                if abs(p - round(p)) < 1e-6:
                    pcts.append(f"{int(round(p))}%")
                else:
                    pcts.append(f"{p:.2f}".rstrip("0").rstrip(".") + "%")
            first_pierces = _cell(chain[0][0], "Pierce") == "1"
            first_procs = _parse_int(_cell(chain[0][0], "SrcDamage"), 0) > 0 and all(
                _parse_int(_cell(m, "SrcDamage"), 0) <= 0 for m, _ in chain[1:]
            )
            search_r = _parse_int(_cell(chain[0][0], "sHitPar1"), 0)
            search_part = f", {_fmt_yards(search_r)} search" if search_r > 0 else ""
            if first_pierces:
                proc_part = " & procs On Striking" if first_procs else ""
                return (
                    f"{len(chain)}-hit chain per impact ({' \u2192 '.join(pcts)}{search_part}); "
                    f"1st hit pierces up to {PIERCE_MAX_PIERCES}\u00d7 ({PIERCE_MAX_IMPACTS} impacts, each spawns a chain{proc_part})"
                )
            proc_part = ", 1st hit procs On Striking" if first_procs else ""
            return f"Up to {len(chain)} hits ({' \u2192 '.join(pcts)}{search_part}{proc_part})"
    return None


def _missile_split_chain_mechanics(
    skill_row: Mapping[str, Any],
    primary_missile: Optional[Mapping[str, Any]],
    skills_table: Mapping[str, Mapping[str, Any]],
    missiles_table: Mapping[str, Mapping[str, Any]],
    *,
    skill_aliases: Optional[Mapping[str, str]] = None,
    missile_aliases: Optional[Mapping[str, str]] = None,
    analyzer: Any = None,
) -> List[Dict[str, str]]:
    """Summarize pSrvHitFunc=20 split-missile / pierce-chain behavior (e.g. Lightning Fury)."""
    if primary_missile is None or _cell(primary_missile, "pSrvHitFunc") != PSRVHITFUNC_SPLIT:
        return []
    sub_name = _cell(primary_missile, "HitSubMissile1")
    if not sub_name:
        return []
    _, sub_row = _lookup_record(missiles_table, sub_name, aliases=missile_aliases)
    if sub_row is None or _cell(sub_row, "pSrvHitFunc") == PSRVHITFUNC_NOVA:
        return []

    radius = _parse_int(_cell(primary_missile, "sHitPar1"), 0)
    if radius <= 0:
        aura_range = _cell(skill_row, "aurarangecalc")
        radius = _eval_calc_int(analyzer, aura_range, skill_row, 1, 1) or 0

    pierces = _cell(primary_missile, "Pierce") == "1"
    prim_eff_src, _ = _effective_missile_src_damage(
        skill_row, primary_missile, skills_table, skill_aliases=skill_aliases
    )
    radius_part = f" ({_fmt_yards(radius)} search)" if radius > 0 else ""
    proc_part = " & procs On Striking" if prim_eff_src > 0 else ""

    rows: List[Dict[str, str]] = []
    if pierces:
        rows.append(_row(
            "delivery",
            "Pierce",
            f"Up to {PIERCE_MAX_IMPACTS} impacts ({PIERCE_MAX_PIERCES} pierces via Pierce%); each splits into bolts{radius_part}{proc_part}",
        ))
    else:
        rows.append(_row(
            "delivery",
            "Delivery",
            f"Splits into bolts on impact{radius_part}{proc_part}",
        ))

    pass_through = _cell(sub_row, "CollideKill") != "1"
    nd = _parse_int(_cell(sub_row, "NextDelay"), 0)
    has_nd = _cell(sub_row, "NextHit") == "1" and nd > 0
    re_splits = _cell(sub_row, "pSrvHitFunc") == PSRVHITFUNC_SPLIT
    child_eff_src, child_disabled = _effective_missile_src_damage(
        skill_row, sub_row, skills_table, skill_aliases=skill_aliases
    )

    parts: List[str] = []
    if pass_through:
        if has_nd:
            parts.append(f"Bolts pass through all targets (CollideKill=0, {nd}f NextDelay)")
        else:
            parts.append("Bolts pass through all targets (CollideKill=0, no NextDelay)")
    else:
        parts.append("Bolts stop on first target (CollideKill=1)")
    parts.append("re-split on hit" if re_splits else "do not chain/re-split")
    if child_disabled:
        parts.append("skill dmg only (SrcDamage=-1, no On Striking)")
    elif child_eff_src <= 0:
        parts.append("no On Striking")
    else:
        parts.append("triggers On Striking")
    rows.append(_row("delivery", "Split", ", ".join(parts)))
    return rows


def _chain_lightning_mechanics(
    skill_row: Mapping[str, Any],
    primary_missile: Optional[Mapping[str, Any]],
    do: str,
    analyzer: Any,
) -> List[Dict[str, str]]:
    """Summarize pSrvHitFunc=12 chaining skills (Chain Lightning, Lightning Strike)."""
    if primary_missile is None or _cell(primary_missile, "pSrvHitFunc") != PSRVHITFUNC_CHAIN:
        return []
    chain_r = _parse_int(_cell(primary_missile, "sHitPar1"), 0)
    if chain_r <= 0:
        chain_r = _eval_calc_int(analyzer, _cell(skill_row, "aurarangecalc"), skill_row, 1, 1) or 0
    rehit = "; can re-hit after NextDelay" if _cell(primary_missile, "NextHit") == "1" else ""

    if do == SRVDOFUNC_LIGHTNING_STRIKE:
        first_r = _eval_calc_int(analyzer, _cell(skill_row, "calc1"), skill_row, 1, 1) or 0
        cnt = _fmt_l1_l20_l30(analyzer, _cell(skill_row, "calc2"), skill_row)
        if not cnt:
            return []
        rng_part = f", {_fmt_yards(first_r)} 1st jump, {_fmt_yards(chain_r)} chain" if first_r > 0 and chain_r > 0 else ""
        return [_row("delivery", "Chain", f"Melee hit + {cnt} jumps{rng_part}{rehit}")]

    cnt = _fmt_l1_l20_l30(analyzer, _cell(skill_row, "calc1"), skill_row)
    if not cnt:
        return []
    rng_part = f", {_fmt_yards(chain_r)} jump search" if chain_r > 0 else ""
    return [_row("delivery", "Chain", f"{cnt} hits{rng_part}{rehit}")]


def _foh_split_mechanics(
    skill_row: Mapping[str, Any],
    primary_missile: Optional[Mapping[str, Any]],
    missiles_table: Mapping[str, Mapping[str, Any]],
    missile_aliases: Optional[Mapping[str, str]],
    analyzer: Any,
) -> List[Dict[str, str]]:
    """Summarize pSrvHitFunc=22 area bolt release (Fist of the Heavens)."""
    if primary_missile is None or _cell(primary_missile, "pSrvHitFunc") != PSRVHITFUNC_AREA_BOLTS:
        return []
    sub_name = _cell(primary_missile, "HitSubMissile1")
    if not sub_name:
        return []
    _, sub_row = _lookup_record(missiles_table, sub_name, aliases=missile_aliases)
    if sub_row is None:
        return []

    radius = _parse_int(_cell(primary_missile, "sHitPar1"), 0)
    if radius <= 0:
        radius = _eval_calc_int(analyzer, _cell(skill_row, "aurarangecalc"), skill_row, 1, 1) or 0

    max_par = _parse_int(_cell(primary_missile, "sHitPar2"), 0)
    max_bolts = str(max_par) if max_par > 0 else (_fmt_l1_l20_l30(analyzer, _cell(skill_row, "calc4"), skill_row) or "")
    if not max_bolts or radius <= 0:
        return []

    nd = _parse_int(_cell(sub_row, "NextDelay"), 0)
    nd_note = f", {nd}f NextDelay" if _cell(sub_row, "NextHit") == "1" and nd > 0 else ", no NextDelay"
    if _cell(sub_row, "CollideKill") == "1":
        child_desc = f"stop on first target (CollideKill=1{nd_note})"
    else:
        child_desc = f"pass through all targets (CollideKill=0{nd_note})"
    return [_row("delivery", "Split", f"Up to {max_bolts} bolts in {_fmt_yards(radius)}; {child_desc}")]


def _charged_strike_mechanics(
    skill_row: Mapping[str, Any],
    primary_missile: Optional[Mapping[str, Any]],
    do: str,
    analyzer: Any,
) -> List[Dict[str, str]]:
    """Summarize srvdofunc=11 charged bolt release (Charged Strike)."""
    if do != SRVDOFUNC_CHARGED_STRIKE or primary_missile is None or not _cell(skill_row, "calc1"):
        return []
    cnt = _fmt_l1_l20_l30(analyzer, _cell(skill_row, "calc1"), skill_row)
    if not cnt:
        return []
    nd = _parse_int(_cell(primary_missile, "NextDelay"), 0)
    nd_note = f", {nd}f NextDelay" if _cell(primary_missile, "NextHit") == "1" and nd > 0 else ", no NextDelay"
    stop_txt = "stop on first target (CollideKill=1" if _cell(primary_missile, "CollideKill") == "1" else "pass through all targets (CollideKill=0"
    return [_row("delivery", "Split", f"{cnt} bolts on melee hit; {stop_txt}{nd_note})")]


def _frozen_orb_mechanics(
    primary_missile: Optional[Mapping[str, Any]],
    missiles_table: Mapping[str, Mapping[str, Any]],
    missile_aliases: Optional[Mapping[str, str]],
) -> List[Dict[str, str]]:
    """Summarize pSrvDoFunc=15 + pSrvHitFunc=29 orb delivery (Frozen Orb)."""
    if primary_missile is None or _cell(primary_missile, "pSrvDoFunc") != PSRVDOFUNC_ORB or _cell(primary_missile, "pSrvHitFunc") != PSRVHITFUNC_ORB:
        return []
    step = max(1, _parse_int(_cell(primary_missile, "sHitPar1"), FROZEN_ORB_DEFAULT_ANGLE_STEP))
    burst = FROZEN_ORB_DIRECTIONS // step
    shard_names = [_cell(primary_missile, "SubMissile1"), _cell(primary_missile, "HitSubMissile1")]
    has_nd = _cell(primary_missile, "NextHit") == "1" and _parse_int(_cell(primary_missile, "NextDelay"), 0) > 0
    for sn in shard_names:
        if sn:
            _, srow = _lookup_record(missiles_table, sn, aliases=missile_aliases)
            if srow is not None and _cell(srow, "NextHit") == "1" and _parse_int(_cell(srow, "NextDelay"), 0) > 0:
                has_nd = True
    nd_tail = "" if has_nd else " (no NextDelay)"
    return [_row(
        "delivery",
        "Delivery",
        f"Passes through all targets (CollideKill=0), sprays shards in flight & bursts into {burst} bolts on expiry{nd_tail}",
    )]


def _piercing_and_passthrough_mechanics(
    primary_missile: Optional[Mapping[str, Any]],
    missiles_table: Mapping[str, Mapping[str, Any]],
    do: str,
    existing_labels: set,
    missile_aliases: Optional[Mapping[str, str]],
) -> List[Dict[str, str]]:
    """Data-driven Pierce / Pass-Through classification for player skills."""
    if primary_missile is None or do in MELEE_SRVDOFUNCS:
        return []
    if existing_labels & {"Chain", "Pierce", "Split"} or (
        "Delivery" in existing_labels and _cell(primary_missile, "pSrvDoFunc") == PSRVDOFUNC_ORB
    ):
        return []

    p_do = _cell(primary_missile, "pSrvDoFunc")
    p_hit = _cell(primary_missile, "pSrvHitFunc")
    p_ck = _cell(primary_missile, "CollideKill")
    p_ct = _cell(primary_missile, "CollideType")
    p_pierce = _cell(primary_missile, "Pierce")

    if p_ck == "1" and p_pierce == "1":
        if p_hit in {PSRVHITFUNC_POISON_CLOUD, PSRVHITFUNC_EXPLOSION, PSRVHITFUNC_NOVA, PSRVHITFUNC_FIRE_PATCH}:
            if p_hit == PSRVHITFUNC_EXPLOSION:
                sub_name = _cell(primary_missile, "HitSubMissile1")
                _, sub_row = _lookup_record(missiles_table, sub_name, aliases=missile_aliases) if sub_name else ("", None)
                sub_r = _parse_int(_cell(sub_row, "sHitPar1"), 0) if sub_row is not None else 0
                trig_desc = f"explosion ({_fmt_yards(sub_r)} radius)" if sub_r > 0 else "explosion"
            elif p_hit == PSRVHITFUNC_NOVA:
                trig_desc = "on-hit nova"
            elif p_hit == PSRVHITFUNC_FIRE_PATCH:
                trig_desc = "fire patch"
            else:
                trig_desc = "poison cloud"
            return [_row(
                "delivery",
                "Pierce",
                f"Up to {PIERCE_MAX_IMPACTS} impacts ({PIERCE_MAX_PIERCES} pierces via Pierce%); each re-triggers {trig_desc}",
            )]

        if p_do == PSRVDOFUNC_POISON_TRAIL and _cell(primary_missile, "SubMissile1"):
            val = f"Up to {PIERCE_MAX_IMPACTS} hits ({PIERCE_MAX_PIERCES} pierces via Pierce%); trails poison cloud"
        else:
            val = f"Up to {PIERCE_MAX_IMPACTS} hits ({PIERCE_MAX_PIERCES} pierces via Pierce%)"
        return [_row("delivery", "Pierce", val)]

    if (
        do in PASSTHROUGH_SRVDOFUNCS
        and p_do == PSRVDOFUNC_NORMAL
        and p_ck != "1"
        and p_ct == "3"
        and p_hit not in {PSRVHITFUNC_IMPACT_DELAY, PSRVHITFUNC_BOULDER_EMERGE}
    ):
        has_nd = _cell(primary_missile, "NextHit") == "1" and _parse_int(_cell(primary_missile, "NextDelay"), 0) > 0
        nd_tail = "" if has_nd else ", no NextDelay"
        return [_row("delivery", "Delivery", f"Passes through all targets in path (CollideKill=0{nd_tail})")]

    return []


def _summon_cap_mechanic(skill_row: Mapping[str, Any], analyzer: Any) -> Optional[Dict[str, str]]:
    """Extract summon / trap cap from petmax when the skill actually spawns a pet/summon."""
    if not _cell(skill_row, "pettype") and not _cell(skill_row, "summon"):
        return None
    petmax = _cell(skill_row, "petmax")
    if not petmax:
        return None
    do = _cell(skill_row, "srvdofunc")

    def fmt_const_cap(cap: int) -> str:
        # Hydra (srvdofunc=144) spawns 3 head pets per cast against petmax.
        if do == SRVDOFUNC_HYDRA and cap % HYDRA_HEADS_PER_CAST == 0:
            return f"{cap // HYDRA_HEADS_PER_CAST} Hydras ({cap} heads max)"
        return f"{cap} max"

    syn_bp = _eval_synergy_breakpoints(petmax, skill_row, analyzer)
    if syn_bp is not None:
        syn_name, field, steps = syn_bp
        if max(v for _, v in steps) >= 2:
            vals = " \u2192 ".join(str(v) for _, v in steps)
            thresholds = " / ".join(str(t) for t, _ in steps)
            qual = "hard" if field == "blvl" else "lvl"
            return _row("damage", "Summon Cap", f"{vals} max (at {thresholds} {qual} {syn_name})")
        return None

    if petmax.isdigit():
        cap = int(petmax)
        if cap >= 2:
            return _row("damage", "Summon Cap", fmt_const_cap(cap))
        return None

    v1 = _eval_calc_int(analyzer, petmax, skill_row, 1, 1, with_synergies=False)
    v20 = _eval_calc_int(analyzer, petmax, skill_row, 20, 20, with_synergies=False)
    v30 = _eval_calc_int(analyzer, petmax, skill_row, 30, 20, with_synergies=True)
    if v1 is None or v20 is None:
        return None
    if max(v1, v20, v30 or 0) < 2:
        return None
    if v1 == v20 == (v30 if v30 is not None else v20):
        return _row("damage", "Summon Cap", fmt_const_cap(v1))
    scaled = _fmt_scale(v1, v20, v30)
    return _row("damage", "Summon Cap", f"{scaled} max") if scaled else None


def extract_skill_mechanics(
    skill_row: Optional[Mapping[str, Any]],
    skills_table: Mapping[str, Mapping[str, Any]],
    missiles_table: Mapping[str, Mapping[str, Any]],
    weapons_table: Optional[Iterable[Mapping[str, Any]]] = None,
    *,
    skill_aliases: Optional[Mapping[str, str]] = None,
    missile_aliases: Optional[Mapping[str, str]] = None,
    analyzer: Any = None,
) -> List[Dict[str, str]]:
    """Derive standardized hidden mechanic badges for a skill from BKDiablo excel tables."""
    if not skill_row:
        return []

    rows: List[Dict[str, str]] = []
    skill_name = _cell(skill_row, "skill")
    skill_lower = skill_name.lower()
    do = _cell(skill_row, "srvdofunc")
    missiles = _skill_missiles(skill_row, missiles_table, missile_aliases=missile_aliases)
    primary_name, primary_missile = missiles[0] if missiles else ("", None)
    handled_nd_missiles = set()

    # 1. Throwing weapon bounce chain (e.g. Double Throw)
    if do in THROW_SRVDOFUNCS:
        chain_txt = _throwing_chain_summary(missiles_table, weapons_table, missile_aliases=missile_aliases)
        if chain_txt:
            rows.append(_row("delivery", "Chain", chain_txt))

    # 1b. Split-on-hit / pierce-chain missiles (pSrvHitFunc == 20, e.g. Lightning Fury)
    rows.extend(
        _missile_split_chain_mechanics(
            skill_row,
            primary_missile,
            skills_table,
            missiles_table,
            skill_aliases=skill_aliases,
            missile_aliases=missile_aliases,
            analyzer=analyzer,
        )
    )

    # 1c. Chain-bounce missiles (pSrvHitFunc == 12, e.g. Chain Lightning / Lightning Strike)
    rows.extend(_chain_lightning_mechanics(skill_row, primary_missile, do, analyzer))

    # 1d. Area split bolts on target (pSrvHitFunc == 22, e.g. Fist of the Heavens)
    rows.extend(_foh_split_mechanics(skill_row, primary_missile, missiles_table, missile_aliases, analyzer))

    # 1e. Melee bolt burst (srvdofunc == 11, e.g. Charged Strike)
    rows.extend(_charged_strike_mechanics(skill_row, primary_missile, do, analyzer))

    # 1f. Orb spray + burst delivery (pSrvDoFunc == 15 & pSrvHitFunc == 29, e.g. Frozen Orb)
    rows.extend(_frozen_orb_mechanics(primary_missile, missiles_table, missile_aliases))

    # 2. Weapon damage scaling (SrcDam / Half2HSrc; SrcDam=0 falls back to 128 in SUnitDmg)
    sd = _parse_int(_cell(skill_row, "SrcDam"), FIXED_POINT_SCALE) or FIXED_POINT_SCALE
    half_2h = any(_cell(m, "Half2HSrc") == "1" for _, m in missiles)
    if (0 < sd < FIXED_POINT_SCALE) or half_2h:
        pct_1h = _fmt_pct(sd)
        if half_2h:
            pct_2h_val = (sd * 100.0 / FIXED_POINT_SCALE) / 2.0
            pct_2h = (
                f"{int(round(pct_2h_val))}%"
                if abs(pct_2h_val - round(pct_2h_val)) < 1e-6
                else f"{pct_2h_val:.1f}".rstrip("0").rstrip(".") + "%"
            )
            rows.append(_row("damage", "Weapon Dmg", f"{pct_1h} 1H / {pct_2h} 2H (SrcDam {sd}/{FIXED_POINT_SCALE}, Half2HSrc)"))
        else:
            rows.append(_row("damage", "Weapon Dmg", f"{pct_1h} (SrcDam {sd}/{FIXED_POINT_SCALE})"))

    # 3. On-hit nova submissile spawns (pSrvHitFunc == 5) within up to 2 HitSubMissile1 hops
    if primary_missile is not None:
        cur = primary_missile
        for _ in range(3):
            if cur is None:
                break
            if _cell(cur, "pSrvHitFunc") == PSRVHITFUNC_NOVA and _cell(cur, "HitSubMissile1"):
                n_key, nova = _lookup_record(missiles_table, _cell(cur, "HitSubMissile1"), aliases=missile_aliases)
                if nova is not None:
                    handled_nd_missiles.add(n_key)
                    nova_skill = _cell(nova, "Skill")
                    rng_part = _fmt_range_frames(_cell(nova, "Range"), skill_row, analyzer, in_parens=True)
                    nd = _parse_int(_cell(nova, "NextDelay"), 0)
                    nd_note = f", {nd}f NextDelay" if _cell(nova, "NextHit") == "1" and nd > 0 else ""
                    nova_eff_src, _ = _effective_missile_src_damage(
                        skill_row, nova, skills_table, skill_aliases=skill_aliases
                    )
                    proc_note = ", triggers On Striking" if nova_eff_src > 0 else ""
                    if nova_skill and nova_skill.lower() != skill_lower:
                        rows.append(_row("delivery", "Delivery", f"Triggers {nova_skill} ring ({rng_part}{nd_note}{proc_note})"))
                    else:
                        rows.append(_row("delivery", "Delivery", f"Spawns nova ring on hit ({rng_part}{nd_note}{proc_note})"))
                break
            nxt = _cell(cur, "HitSubMissile1")
            if not nxt:
                break
            _, cur = _lookup_record(missiles_table, nxt, aliases=missile_aliases)

    # 4. Melee-to-nova / special projectile delivery
    if do == SRVDOFUNC_NOVA and _cell(skill_row, "range").lower() == "h2h" and primary_missile is not None:
        rng_part = _fmt_range_frames(_cell(primary_missile, "Range"), skill_row, analyzer, in_parens=True)
        rows.append(_row("delivery", "Delivery", f"Nova ring ({primary_name}, {rng_part})"))

    if do == SRVDOFUNC_RABIES and primary_missile is not None and _cell(primary_missile, "pSrvDoFunc") == PSRVDOFUNC_POISON_CONTAGION and _cell(primary_missile, "SubMissile1"):
        rows.append(_row("delivery", "Delivery", "Spreads poison contagion periodically to nearby enemies"))

    if primary_missile is not None and _cell(primary_missile, "pSrvHitFunc") == PSRVHITFUNC_BOULDER_EMERGE and _cell(primary_missile, "HitSubMissile1"):
        _, boulder_row = _lookup_record(missiles_table, _cell(primary_missile, "HitSubMissile1"), aliases=missile_aliases)
        if boulder_row is not None and _cell(boulder_row, "pSrvHitFunc") == PSRVHITFUNC_BOULDER:
            rows.append(_row("delivery", "Delivery", "Knocks back & rolls through small/medium enemies; explodes on large targets/walls"))

    if primary_missile is not None and _cell(primary_missile, "pSrvHitFunc") == PSRVHITFUNC_LINGERING_CLOUD and _cell(primary_missile, "HitSubMissile1"):
        rows.append(_row("delivery", "Delivery", "Explodes into a lingering cloud on impact"))

    # 5. Summon Splash (scan all sumskill1..sumskill5 dynamically via splash passive stats)
    for idx in range(1, 6):
        sum_skill_name = _cell(skill_row, f"sumskill{idx}")
        if not sum_skill_name:
            continue
        _, splash_skill = _lookup_record(skills_table, sum_skill_name, aliases=skill_aliases)
        if splash_skill is None:
            continue
        is_splash = (
            any(_cell(splash_skill, f"passivestat{p}").lower() == "item_splashonhit" for p in range(1, 6))
            or _cell(splash_skill, "passivestate").lower() == "splashdamage"
        )
        if is_splash:
            splash_mname = _cell(splash_skill, "srvmissilea") or _cell(splash_skill, "srvmissile")
            s_mkey, splash_missile = _lookup_record(missiles_table, splash_mname, aliases=missile_aliases)
            if splash_missile is not None:
                handled_nd_missiles.add(s_mkey)
                m_src = _parse_int(_cell(splash_missile, "SrcDamage"), 0)
                rng_part = _fmt_range_frames(_cell(splash_missile, "Range"), splash_skill, analyzer, in_parens=True)
                nd = _parse_int(_cell(splash_missile, "NextDelay"), 0)
                nd_note = f", {nd}f NextDelay" if nd > 0 else ""
                rows.append(_row("damage", "Summon Splash", f"{_fmt_pct(m_src)} melee splash ({rng_part}{nd_note})"))
            break

    # 5b. Summon / Trap Cap (petmax >= 2)
    cap_row = _summon_cap_mechanic(skill_row, analyzer)
    if cap_row is not None:
        rows.append(cap_row)

    # 6. Multi-projectile fans (srvdofunc=8 with calc1 projectile count)
    if do == SRVDOFUNC_FAN:
        c1 = _cell(skill_row, "calc1")
        if c1:
            v1 = _eval_calc_int(analyzer, c1, skill_row, 1, 1, with_synergies=False)
            v20 = _eval_calc_int(analyzer, c1, skill_row, 20, 20, with_synergies=False)
            v30 = _eval_calc_int(analyzer, c1, skill_row, 30, 20, with_synergies=True)
            if v1 is not None and v20 is not None and (v20 > 1 or (v30 is not None and v30 > 1)):
                scaled = _fmt_scale(v1, v20, v30)
                if scaled:
                    rows.append(_row("delivery", "Projectiles", scaled))

    # 7. Multi-Hit melee (Jab) & Warlock / Eldritch hit rules
    if do == SRVDOFUNC_JAB:
        rows.append(_row("delivery", "Multi-Hit", f"{JAB_STRIKES} rapid strikes per attack"))

    if do == SRVDOFUNC_ELDRITCH and primary_missile is None:
        c5 = _cell(skill_row, "calc5")
        c6 = _cell(skill_row, "calc6")
        a1 = _eval_calc_int(analyzer, c5, skill_row, 1, 1)
        a20 = _eval_calc_int(analyzer, c5, skill_row, 20, 20)
        d1 = _eval_calc_int(analyzer, c6, skill_row, 1, 1)
        d20 = _eval_calc_int(analyzer, c6, skill_row, 20, 20)
        c7_1 = _eval_calc_int(analyzer, _cell(skill_row, "calc7"), skill_row, 1, 1)
        c7_20 = _eval_calc_int(analyzer, _cell(skill_row, "calc7"), skill_row, 20, 20)
        c8_1 = _eval_calc_int(analyzer, _cell(skill_row, "calc8"), skill_row, 1, 1)
        c8_20 = _eval_calc_int(analyzer, _cell(skill_row, "calc8"), skill_row, 20, 20)
        if a1 is not None and a20 is not None and d1 is not None and d20 is not None:
            cb_part = ""
            if c7_1 and c7_20 and c8_1 and c8_20:
                cb_part = f"; CB divisor {c7_1}\u2013{c7_20} (melee) / {c8_1}\u2013{c8_20} (ranged)"
            rows.append(_row("delivery", "Multi-Hit", f"{a1}\u2013{a20} attacks; duplicates deal {d1}%\u2013{d20}% dmg{cb_part}"))
    elif do == SRVDOFUNC_ELDRITCH and primary_missile is not None:
        c5 = _cell(skill_row, "calc5")
        c6 = _cell(skill_row, "calc6")
        if c5 and c6:
            hits_desc: Optional[str] = None
            syn_bp = _eval_synergy_breakpoints(c5, skill_row, analyzer)
            if syn_bp is not None:
                syn_name, field, steps = syn_bp
                if max(v for _, v in steps) > 1:
                    lo, hi = steps[0][1], steps[-1][1]
                    qual = "hard" if field == "blvl" else "lvl"
                    hits_desc = f"{lo} \u2192 {hi} hits (0 \u2192 20 {qual} {syn_name})"
            else:
                h1 = _eval_calc_int(analyzer, c5, skill_row, 1, 1, with_synergies=False)
                h20 = _eval_calc_int(analyzer, c5, skill_row, 20, 20, with_synergies=False)
                h30 = _eval_calc_int(analyzer, c5, skill_row, 30, 20, with_synergies=True)
                if h1 is not None and h20 is not None and max(h1, h20, h30 or 0) > 1:
                    scaled_h = _fmt_scale(h1, h20, h30)
                    if scaled_h:
                        hits_desc = f"{scaled_h} hits"
            if hits_desc:
                dmg_1 = _eval_calc_int(analyzer, c6, skill_row, 1, 1, with_synergies=False)
                dmg_20 = _eval_calc_int(analyzer, c6, skill_row, 20, 20, with_synergies=True)
                if dmg_1 is None and c6.isdigit():
                    dmg_1 = int(c6)
                if dmg_1 is not None and (dmg_1 != 100 or (dmg_20 is not None and dmg_20 != 100)):
                    dmg_txt = f"{dmg_1}%\u2013{dmg_20}%" if dmg_20 is not None and dmg_20 != dmg_1 else f"{dmg_1}%"
                    rows.append(_row("delivery", "Multi-Hit", f"{hits_desc}; hits 2+ deal {dmg_txt} damage"))
                else:
                    rows.append(_row("delivery", "Multi-Hit", hits_desc))

    if do == SRVDOFUNC_CLEAVE and _cell(skill_row, "calc5") and _cell(skill_row, "calc6"):
        c5_1 = _eval_calc_int(analyzer, _cell(skill_row, "calc5"), skill_row, 1, 1)
        c5_20 = _eval_calc_int(analyzer, _cell(skill_row, "calc5"), skill_row, 20, 20)
        c6_val = _eval_calc_int(analyzer, _cell(skill_row, "calc6"), skill_row, 1, 1)
        if c5_1 and c5_20 and c6_val and c6_val > 0:
            deg1 = round(c5_1 * 360.0 / c6_val)
            deg20 = round(c5_20 * 360.0 / c6_val)
            rows.append(_row("delivery", "Delivery", f"Cleave arc {c5_1}/{c6_val} ({deg1}\u00b0) \u2192 {c5_20}/{c6_val} ({deg20}\u00b0) (L1 / L20)"))

    # 8. Data-driven piercing, pierce-chain triggers & pass-through delivery
    rows.extend(
        _piercing_and_passthrough_mechanics(
            primary_missile,
            missiles_table,
            do,
            {r["label"] for r in rows},
            missile_aliases,
        )
    )

    # 9. Effect category flags (Hit Rule, Knockback, Pull, Target Filter, Leech)
    if do == SRVDOFUNC_SMITE:
        rows.append(_row("effect", "Hit Rule", "Always hits & unblockable (shield damage, ignores Defense)"))

    skill_rf = _parse_int(_cell(skill_row, "ResultFlags"), 0)
    primary_rf = _parse_int(_cell(primary_missile, "ResultFlags"), 0) if primary_missile is not None else 0
    if (skill_rf & RESULTFLAGS_KNOCKBACK) or (primary_rf & RESULTFLAGS_KNOCKBACK):
        if _cell(skill_row, "aurastate").lower() == "sanctuary":
            rf_val = skill_rf if (skill_rf & RESULTFLAGS_KNOCKBACK) else primary_rf
            aurafilter = _parse_int(_cell(skill_row, "aurafilter"), 0)
            undead_only = (aurafilter == 0) or bool(aurafilter & AURAFILTER_UNDEAD_ONLY)
            has_bypass_undead = any(
                _cell(skill_row, f"passivestat{i}").lower() == "skill_bypass_undead"
                for i in range(1, 7)
            )
            if undead_only:
                rows.append(_row("effect", "Knockback", f"Knocks back Undead & bypasses Undead physical immunity (ResultFlags={rf_val})"))
            elif has_bypass_undead:
                rows.append(_row("effect", "Knockback", f"Knocks back all monster types & bypasses Undead physical immunity (ResultFlags={rf_val})"))
            else:
                rows.append(_row("effect", "Knockback", f"Knocks back all monster types (ResultFlags={rf_val})"))
        else:
            rows.append(_row("effect", "Knockback", f"Built-in knockback (ResultFlags & {RESULTFLAGS_KNOCKBACK})"))

    if primary_rf & RESULTFLAGS_PULL:
        rows.append(_row("effect", "Pull", f"Pulls enemies toward center (ResultFlags={RESULTFLAGS_PULL})"))

    filter_missiles: List[Mapping[str, Any]] = []
    for _, m_row in missiles:
        filter_missiles.append(m_row)
        sub_name = _cell(m_row, "HitSubMissile1")
        if sub_name:
            _, sub_row = _lookup_record(missiles_table, sub_name, aliases=missile_aliases)
            if sub_row is not None:
                filter_missiles.append(sub_row)
    if any(_cell(m, "pSrvHitFunc") == PSRVHITFUNC_FULL_DAMAGE_TARGETS and _cell(m, "sHitPar2") == "0" for m in filter_missiles):
        rows.append(_row("effect", "Target Filter", "Damages all monster types (not Undead/Demon only)"))

    skill_hf = _parse_int(_cell(skill_row, "HitFlags"), 0)
    if skill_hf & HITFLAGS_LEECH:
        rows.append(_row("effect", "Leech", f"Magic damage feeds Life & Mana Steal (HitFlags={HITFLAGS_LEECH})"))

    # 10. Timing category (Rate, Duration, NextDelay, Cast Delay, Impact Delay)
    if do == SRVDOFUNC_ARMAGEDDON:
        p4 = _parse_int(_cell(skill_row, "Param4"), 0)
        if p4 > 0:
            rows.append(_row("timing", "Rate", _fmt_rate_verb("Ticks" if primary_missile is None else "Spawns", p4)))

    if _cell(skill_row, "periodic") == "1" and (
        _parse_int(_cell(skill_row, "SrcDam"), 0) > 0
        or _parse_int(_cell(skill_row, "EMin"), 0) > 0
        or _parse_int(_cell(skill_row, "MinDam"), 0) > 0
    ):
        perdelay = _cell(skill_row, "perdelay")
        if perdelay:
            r1 = _eval_calc_int(analyzer, perdelay, skill_row, 1, 1, with_synergies=False)
            r20 = _eval_calc_int(analyzer, perdelay, skill_row, 20, 20, with_synergies=False)
            r30 = _eval_calc_int(analyzer, perdelay, skill_row, 30, 20, with_synergies=True)
            if r1 is not None and r20 is not None and r30 is not None:
                c1, c20, c30 = max(5, r1), max(5, r20), max(5, r30)
                if c1 == c20 == c30:
                    rows.append(_row("timing", "Rate", _fmt_rate_verb("Ticks", c1)))
                else:
                    rows.append(_row(
                        "timing",
                        "Rate",
                        f"Strikes every {_fmt_frames(c1)} \u2192 {_fmt_frames(c20)} \u2192 {_fmt_frames(c30)} (L1 / L20 / L20+10)",
                    ))

    if _cell(skill_row, "aura") == "1":
        pd = _parse_int(_cell(skill_row, "perdelay"), 0)
        if pd > 0 and (
            _parse_int(_cell(skill_row, "EMin"), 0) > 0
            or _parse_int(_cell(skill_row, "MinDam"), 0) > 0
            or do == SRVDOFUNC_REDEMPTION
            or any(_cell(skill_row, f"aurastat{i}").lower() in {"hitpoints", "mana"} for i in range(1, 7))
        ):
            rows.append(_row("timing", "Rate", _fmt_rate_verb("Pulses", pd)))

    if do != SRVDOFUNC_ARMAGEDDON:
        for idx in range(1, 13):
            desc = (
                _cell(skill_row, f"*Param{idx} Description")
                or _cell(skill_row, f"*Param{idx}Description")
            ).lower()
            if "missile spawn rate" in desc or "delay between missiles created" in desc:
                val = _parse_int(_cell(skill_row, f"Param{idx}"), 0)
                if val > 0:
                    verb = "Fires" if do == SRVDOFUNC_BLADE_FURY else "Spawns"
                    rows.append(_row("timing", "Rate", _fmt_rate_verb(verb, val)))
                    break

    perm_frames = 0
    auralencalc = _cell(skill_row, "auralencalc")
    if auralencalc:
        alc_val = int(auralencalc) if auralencalc.isdigit() else (_eval_calc_int(analyzer, auralencalc, skill_row, 1, 1, with_synergies=False) or 0)
        if alc_val >= PERMANENT_DURATION_FRAMES:
            perm_frames = alc_val
    if perm_frames == 0:
        for i in range(1, 13):
            raw_p = _cell(skill_row, f"Param{i}")
            if not raw_p.isdigit():
                continue
            pval = int(raw_p)
            if pval >= PERMANENT_DURATION_FRAMES:
                pdesc = (_cell(skill_row, f"*Param{i} Description") or _cell(skill_row, f"*Param{i}Description")).lower()
                if not pdesc or "duration" in pdesc:
                    perm_frames = pval
                    break
    if perm_frames >= PERMANENT_DURATION_FRAMES:
        rows.append(_row("timing", "Duration", f"Permanent ({perm_frames:,}f / ~{perm_frames / PERMANENT_DURATION_HOURS_DIVISOR:.1f}h)"))

    nd_values: List[int] = []
    nd_seen = set()
    nd_candidates: List[Tuple[str, Mapping[str, Any]]] = []
    for mkey, m_row in missiles:
        nd_candidates.append((mkey, m_row))
        sub_name = _cell(m_row, "HitSubMissile1")
        if sub_name:
            s_key, sub_row = _lookup_record(missiles_table, sub_name, aliases=missile_aliases)
            if sub_row is not None:
                nd_candidates.append((s_key, sub_row))
    for mkey, m_row in nd_candidates:
        if mkey in handled_nd_missiles or _cell(m_row, "pSrvHitFunc") == PSRVHITFUNC_ALLY_WARCRY:
            continue
        nd = _parse_int(_cell(m_row, "NextDelay"), 0)
        if _cell(m_row, "NextHit") == "1" and nd > 0 and nd not in nd_seen:
            nd_seen.add(nd)
            nd_values.append(nd)
    if nd_values:
        rows.append(_row("timing", "NextDelay", " / ".join(_fmt_frames(nd) for nd in nd_values)))

    ld = _parse_int(_cell(skill_row, "localdelay"), 0)
    if ld > 0:
        rows.append(_row("timing", "Cast Delay", _fmt_frames(ld)))

    if primary_missile is not None and _cell(primary_missile, "pSrvHitFunc") == PSRVHITFUNC_IMPACT_DELAY:
        rng = _parse_int(_cell(primary_missile, "Range"), 0)
        if rng > 0:
            rows.append(_row("timing", "Impact Delay", _fmt_frames(rng)))

    rows.sort(key=lambda r: _CATEGORY_ORDER.get(r["category"], 99))
    return rows

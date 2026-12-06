"""Data-driven hidden damage & delivery mechanic extractor for BKDiablo skills."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from d2lib.services.skill_procs import _effective_missile_src_damage


_BUILTIN_PIERCE_SKILLS = frozenset({"guided arrow", "teeth", "blessed hammer", "ring of fire"})
_SKIP_FAN_SKILLS = frozenset({"multiple shot"})


def _cell(row: Optional[Mapping[str, Any]], field: str) -> str:
    return str((row or {}).get(field, "") or "").strip()


def _parse_int(raw: Any, default: int = 0) -> int:
    text = str(raw or "").strip()
    if not text:
        return default
    try:
        return int(float(text))
    except ValueError:
        return default


def _fmt_pct(num_over_128: int) -> str:
    pct = num_over_128 * 100.0 / 128.0
    if abs(pct - round(pct)) < 1e-6:
        return f"{int(round(pct))}%"
    return f"{pct:.1f}".rstrip("0").rstrip(".") + "%"


def _fmt_rate(frames: int) -> str:
    frame_lbl = "1 frame" if frames == 1 else f"{frames} frames"
    hz = 25.0 / frames
    hz_str = f"{int(round(hz))}" if abs(hz - round(hz)) < 1e-6 else f"{hz:.2f}".rstrip("0").rstrip(".")
    return f"Every {frame_lbl} ({frames / 25.0:.2f}s, {hz_str}/s)"


def _lookup_record(
    table: Mapping[str, Mapping[str, Any]],
    requested: str,
    aliases: Optional[Mapping[str, str]] = None,
) -> Tuple[str, Optional[Mapping[str, Any]]]:
    key = str(requested or "").strip().lower()
    if not key:
        return "", None
    if key not in table and aliases:
        key = aliases.get(key, key)
    return key, table.get(key)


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
        if not cur_row or _cell(cur_row, "pSrvHitFunc") != "20":
            continue
        chain: List[Tuple[Mapping[str, Any], float]] = []
        stage_pct = max(0, _parse_int(_cell(cur_row, "SrcDamage"), 128)) * 100.0 / 128.0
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
                stage_pct = stage_pct * (nxt_miss_dmg / 128.0)
            else:
                stage_pct = max(0, _parse_int(_cell(nxt_row, "SrcDamage"), 0)) * 100.0 / 128.0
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
            if first_pierces and first_procs:
                extra_note = ", 1st hit pierces & procs On Striking"
            elif first_procs:
                extra_note = ", 1st hit procs On Striking"
            elif first_pierces:
                extra_note = ", 1st hit pierces"
            else:
                extra_note = ""
            return f"Up to {len(chain)} hits ({' \u2192 '.join(pcts)}{extra_note})"
    return None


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
    """Derive concise hidden mechanic badges for a single skill from BKDiablo excel tables."""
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
    if do in {"3", "5", "74"}:
        chain_txt = _throwing_chain_summary(missiles_table, weapons_table, missile_aliases=missile_aliases)
        if chain_txt:
            rows.append({"label": "Bounce Chain", "value": chain_txt})

    # 2. Weapon damage scaling (SrcDam / Half2HSrc)
    sd = _parse_int(_cell(skill_row, "SrcDam"), 128) if _cell(skill_row, "SrcDam") else 128
    half_2h = any(_cell(m, "Half2HSrc") == "1" for _, m in missiles)
    if (0 < sd < 128) or half_2h:
        pct_1h = _fmt_pct(sd)
        if half_2h:
            pct_2h_val = (sd * 100.0 / 128.0) / 2.0
            pct_2h = (
                f"{int(round(pct_2h_val))}%"
                if abs(pct_2h_val - round(pct_2h_val)) < 1e-6
                else f"{pct_2h_val:.1f}".rstrip("0").rstrip(".") + "%"
            )
            rows.append({
                "label": "Weapon Damage",
                "value": f"{pct_1h} 1H / {pct_2h} 2H (SrcDam {sd}/128, Half2HSrc)",
            })
        else:
            rows.append({
                "label": "Weapon Damage",
                "value": f"{pct_1h} (SrcDam {sd}/128)",
            })

    # 3. On-hit nova submissile spawns (pSrvHitFunc == 5) within up to 2 HitSubMissile1 hops
    if primary_missile is not None:
        cur = primary_missile
        for _ in range(3):
            if cur is None:
                break
            if _cell(cur, "pSrvHitFunc") == "5" and _cell(cur, "HitSubMissile1"):
                n_key, nova = _lookup_record(missiles_table, _cell(cur, "HitSubMissile1"), aliases=missile_aliases)
                if nova is not None:
                    handled_nd_missiles.add(n_key)
                    nova_skill = _cell(nova, "Skill")
                    rng = _cell(nova, "Range") or "?"
                    nd = _parse_int(_cell(nova, "NextDelay"), 0)
                    nd_note = f", NextDelay {nd}f" if _cell(nova, "NextHit") == "1" and nd > 0 else ""
                    nova_eff_src, _ = _effective_missile_src_damage(
                        skill_row, nova, skills_table, skill_aliases=skill_aliases
                    )
                    proc_note = ", triggers On Striking" if nova_eff_src > 0 else ""
                    if nova_skill and nova_skill.lower() != skill_lower:
                        rows.append({
                            "label": "On-Hit Nova",
                            "value": f"Triggers {nova_skill} ring (radius {rng}{nd_note}{proc_note})",
                        })
                    else:
                        rows.append({
                            "label": "On-Hit Nova",
                            "value": f"Spawns nova ring on hit (radius {rng}{nd_note}{proc_note})",
                        })
                break
            nxt = _cell(cur, "HitSubMissile1")
            if not nxt:
                break
            _, cur = _lookup_record(missiles_table, nxt, aliases=missile_aliases)

    # 4. Melee-to-nova delivery conversion (srvdofunc=22 with range=h2h)
    if do == "22" and _cell(skill_row, "range").lower() == "h2h" and primary_missile is not None:
        rng = _cell(primary_missile, "Range") or "?"
        rows.append({"label": "Delivery", "value": f"Nova ring ({primary_name}, radius {rng})"})

    # 5. Summon Splash (sumskill1 == "Summon Splash")
    sum_skill_name = _cell(skill_row, "sumskill1")
    if sum_skill_name.lower() == "summon splash":
        _, splash_skill = _lookup_record(skills_table, sum_skill_name, aliases=skill_aliases)
        splash_mname = _cell(splash_skill, "srvmissilea") or _cell(splash_skill, "srvmissile")
        s_mkey, splash_missile = _lookup_record(missiles_table, splash_mname, aliases=missile_aliases)
        if splash_missile is not None:
            handled_nd_missiles.add(s_mkey)
            m_src = _parse_int(_cell(splash_missile, "SrcDamage"), 0)
            rng = _cell(splash_missile, "Range") or "?"
            nd = _parse_int(_cell(splash_missile, "NextDelay"), 0)
            nd_note = f", NextDelay {nd}f" if nd > 0 else ""
            rows.append({
                "label": "Summon Splash",
                "value": f"{_fmt_pct(m_src)} melee splash (radius {rng}{nd_note})",
            })

    # 6. Multi-projectile fans (srvdofunc=8 with calc1 projectile count)
    if do == "8" and skill_lower not in _SKIP_FAN_SKILLS:
        c1 = _cell(skill_row, "calc1")
        if c1:
            v1 = _eval_calc_int(analyzer, c1, skill_row, 1, 1, with_synergies=False)
            v20 = _eval_calc_int(analyzer, c1, skill_row, 20, 20, with_synergies=False)
            v30 = _eval_calc_int(analyzer, c1, skill_row, 30, 20, with_synergies=True)
            if v1 is not None and v20 is not None and (v20 > 1 or (v30 is not None and v30 > 1)):
                if v30 is not None and v30 != v20:
                    rows.append({
                        "label": "Projectiles",
                        "value": f"{v1} (L1) \u2192 {v20} (L20 hard) \u2192 {v30} (L20 +10 soft)",
                    })
                else:
                    rows.append({
                        "label": "Projectiles",
                        "value": f"{v1} (L1) \u2192 {v20} (L20)",
                    })

    # 7. Holy Bolt / Fist of the Heavens target filter (pSrvHitFunc=7, sHitPar2=0)
    filter_missiles: List[Mapping[str, Any]] = []
    for _, m_row in missiles:
        filter_missiles.append(m_row)
        sub_name = _cell(m_row, "HitSubMissile1")
        if sub_name:
            _, sub_row = _lookup_record(missiles_table, sub_name, aliases=missile_aliases)
            if sub_row is not None:
                filter_missiles.append(sub_row)
    if any(_cell(m, "pSrvHitFunc") == "7" and _cell(m, "sHitPar2") == "0" for m in filter_missiles):
        rows.append({"label": "Target Filter", "value": "Damages all monster types (not Undead/Demon only)"})

    # 8. Warlock / Eldritch hidden hit rules
    if do == "166" and primary_missile is None:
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
            rows.append({
                "label": "Duplicate Hits",
                "value": f"{a1}\u2013{a20} attacks; duplicates deal {d1}%\u2013{d20}% dmg{cb_part}",
            })
    elif do == "166" and primary_missile is not None:
        c5 = _cell(skill_row, "calc5")
        c6 = _cell(skill_row, "calc6")
        if c5 and c6.isdigit() and int(c6) != 100 and "mirrored blades" in c5.lower():
            rows.append({
                "label": "Duplicate Hits",
                "value": f"10 + blvl(Mirrored Blades)/4 hits; hits 2+ deal {c6}% damage",
            })

    if do == "164" and _cell(skill_row, "calc5") and _cell(skill_row, "calc6"):
        c5_1 = _eval_calc_int(analyzer, _cell(skill_row, "calc5"), skill_row, 1, 1)
        c5_20 = _eval_calc_int(analyzer, _cell(skill_row, "calc5"), skill_row, 20, 20)
        c6_val = _eval_calc_int(analyzer, _cell(skill_row, "calc6"), skill_row, 1, 1)
        if c5_1 and c5_20 and c6_val and c6_val > 0:
            deg1 = round(c5_1 * 360.0 / c6_val)
            deg20 = round(c5_20 * 360.0 / c6_val)
            rows.append({
                "label": "Cleave Arc",
                "value": f"{c5_1}/{c6_val} ({deg1}\u00b0) at L1 \u2192 {c5_20}/{c6_val} ({deg20}\u00b0) at L20",
            })

    skill_hf = _parse_int(_cell(skill_row, "HitFlags"), 0)
    if skill_hf & 64:
        rows.append({"label": "Elemental Leech", "value": "Magic damage feeds Life & Mana Steal (HitFlags=64)"})

    if primary_missile is not None and (_parse_int(_cell(primary_missile, "ResultFlags"), 0) & 64):
        rows.append({"label": "Pull Effect", "value": "Pulls enemies toward center (ResultFlags=64)"})

    # 9. Meteor impact delay (pSrvHitFunc == 14)
    if primary_missile is not None and _cell(primary_missile, "pSrvHitFunc") == "14":
        rng = _parse_int(_cell(primary_missile, "Range"), 0)
        if rng > 0:
            rows.append({"label": "Impact Delay", "value": f"{rng} frames ({rng / 25.0:.2f}s)"})

    # 10. Built-in piercing spells / guided arrow
    if skill_lower in _BUILTIN_PIERCE_SKILLS and any(_cell(m, "Pierce") == "1" for _, m in missiles):
        rows.append({"label": "Piercing", "value": "Built-in (Pierce=1)"})

    # 11. NextDelay throttling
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
        if mkey in handled_nd_missiles:
            continue
        nd = _parse_int(_cell(m_row, "NextDelay"), 0)
        if _cell(m_row, "NextHit") == "1" and nd > 0 and nd not in nd_seen:
            nd_seen.add(nd)
            nd_values.append(nd)
    if nd_values:
        nd_parts = [f"{nd} frames ({nd / 25.0:.2f}s)" for nd in nd_values]
        rows.append({"label": "NextDelay", "value": " / ".join(nd_parts)})

    # 12. Tick / spawn / pulse rates & cast delay (localdelay)
    if do == "124":
        p4 = _parse_int(_cell(skill_row, "Param4"), 0)
        if p4 > 0:
            lbl = "Tick Rate" if primary_missile is None else "Spawn Rate"
            rows.append({"label": lbl, "value": _fmt_rate(p4)})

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
                    rows.append({"label": "Tick Rate", "value": _fmt_rate(c1)})
                else:
                    rows.append({
                        "label": "Strike Rate",
                        "value": (
                            f"Every {c1}f ({c1 / 25.0:.2f}s) at L1"
                            f" \u2192 {c20}f ({c20 / 25.0:.2f}s) at L20"
                            f" \u2192 {c30}f ({c30 / 25.0:.2f}s) at L30"
                        ),
                    })

    if _cell(skill_row, "aura") == "1":
        pd = _parse_int(_cell(skill_row, "perdelay"), 0)
        if pd > 0 and (
            _parse_int(_cell(skill_row, "EMin"), 0) > 0
            or _parse_int(_cell(skill_row, "MinDam"), 0) > 0
            or skill_lower in {"prayer", "cleansing", "meditation", "redemption", "sanctuary"}
        ):
            rows.append({"label": "Pulse Rate", "value": _fmt_rate(pd)})

    if do != "124":
        for idx in range(1, 13):
            desc = (
                _cell(skill_row, f"*Param{idx} Description")
                or _cell(skill_row, f"*Param{idx}Description")
            ).lower()
            if "missile spawn rate" in desc or "delay between missiles created" in desc:
                val = _parse_int(_cell(skill_row, f"Param{idx}"), 0)
                if val > 0:
                    lbl = "Fire Rate" if skill_lower == "blade fury" else "Spawn Rate"
                    rows.append({"label": lbl, "value": _fmt_rate(val)})
                    break

    ld = _parse_int(_cell(skill_row, "localdelay"), 0)
    if ld > 0:
        rows.append({"label": "Cast Delay", "value": f"{ld} frames ({ld / 25.0:.2f}s)"})

    return rows

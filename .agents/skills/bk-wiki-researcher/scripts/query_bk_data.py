"""Read-only CLI for querying BKDiablo Excel tables and generated wiki data."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_EXCEL = REPO_ROOT / 'mods' / 'BKDiablo' / 'bkdiablo.mpq' / 'data' / 'global' / 'excel'
DEFAULT_WIKI_DATA = REPO_ROOT / 'output' / 'wiki' / 'data'

RUNE_NAMES = {
    f'r{i:02d}': name
    for i, name in enumerate(
        (
            '', 'El', 'Eld', 'Tir', 'Nef', 'Eth', 'Ith', 'Tal', 'Ral', 'Ort', 'Thul',
            'Amn', 'Sol', 'Shael', 'Dol', 'Hel', 'Io', 'Lum', 'Ko', 'Fal', 'Lem',
            'Pul', 'Um', 'Mal', 'Ist', 'Gul', 'Vex', 'Ohm', 'Lo', 'Sur', 'Ber',
            'Jah', 'Cham', 'Zod',
        )
    )
    if i > 0
}


def read_tsv(path: Path) -> list[dict[str, str]]:
    """Read a tab-delimited D2 Excel file preserving literal quotes."""
    if not path.exists():
        return []
    old_limit = csv.field_size_limit()
    try:
        csv.field_size_limit(10 * 1024 * 1024)
        with path.open(encoding='utf-8-sig', errors='replace', newline='') as stream:
            return list(csv.DictReader(stream, delimiter='\t', quoting=csv.QUOTE_NONE))
    finally:
        csv.field_size_limit(old_limit)


def read_json(path: Path):
    """Load a JSON file if it exists, otherwise return None."""
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding='utf-8'))


def item_type_ancestors(excel_dir: Path) -> dict[str, set[str]]:
    """Map each itemtype code to itself plus all Equiv1/Equiv2 ancestors."""
    rows = {r['Code']: r for r in read_tsv(excel_dir / 'itemtypes.txt') if r.get('Code')}

    def walk(code: str, seen: set[str]) -> set[str]:
        if not code or code in seen:
            return set()
        row = rows.get(code, {})
        nxt = seen | {code}
        return {code} | walk(row.get('Equiv1', ''), nxt) | walk(row.get('Equiv2', ''), nxt)

    return {code: walk(code, set()) for code in rows}


def item_type_rows(excel_dir: Path) -> dict[str, dict[str, str]]:
    return {r['Code']: r for r in read_tsv(excel_dir / 'itemtypes.txt') if r.get('Code')}


def warn_if_wiki_stale(wiki_data: Path, repo_root: Path = REPO_ROOT) -> None:
    """Emit a non-blocking stderr warning when default wiki exports lag behind mods/BKDiablo."""
    if wiki_data.resolve() != DEFAULT_WIKI_DATA.resolve():
        return
    history_path = wiki_data / 'item-history.json'
    submod_path = repo_root / 'mods' / 'BKDiablo'
    if not history_path.is_file() or not submod_path.exists():
        return
    res = subprocess.run(
        ['git', '-C', str(submod_path), 'rev-parse', 'HEAD'],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return
    head_sha = res.stdout.strip()
    try:
        meta = json.loads(history_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return
    src_rev = meta.get('source_revision')
    if src_rev and src_rev != head_sha:
        print(
            f'WARNING: wiki data source_revision ({str(src_rev)[:8]}) differs from '
            f'mods/BKDiablo HEAD ({head_sha[:8]}); run bk-mod-sync to rebuild.',
            file=sys.stderr,
        )


def query_skills(excel_dir: Path, charclass: str | None = None, name: str | None = None,
                 tree: int | None = None) -> list[dict]:
    """Query BKDiablo skills.txt and skilldesc.txt."""
    descs = {r['skilldesc']: r for r in read_tsv(excel_dir / 'skilldesc.txt') if r.get('skilldesc')}
    results = []
    name_cf = name.casefold() if name else None
    cls_cf = charclass.casefold() if charclass else None
    row_id = 0
    for row in read_tsv(excel_dir / 'skills.txt'):
        skill_name = (row.get('skill') or '').strip()
        if not skill_name or skill_name.casefold() == 'expansion':
            continue
        sid = row_id
        row_id += 1
        owner = row.get('charclass', '')
        if cls_cf and owner.casefold() != cls_cf:
            continue
        if name_cf and name_cf not in skill_name.casefold():
            continue
        desc = descs.get(row.get('skilldesc', ''), {})
        page_raw = desc.get('SkillPage', '')
        tree_idx = int(page_raw) - 1 if page_raw in ('1', '2', '3') else None
        if tree is not None and tree_idx != tree:
            continue
        params = {f'Param{i}': row.get(f'Param{i}') for i in range(1, 9) if row.get(f'Param{i}')}
        permanent = any(v == '999999' for v in params.values())
        progression = {}
        if row.get('EMin') or row.get('EMax'):
            progression['base'] = f"{row.get('EMin', '')}-{row.get('EMax', '')}"
        for tier in (1, 3, 5):
            lo, hi = row.get(f'EMinLev{tier}', ''), row.get(f'EMaxLev{tier}', '')
            if lo or hi:
                progression[f'lev{tier}'] = f'{lo}-{hi}'
        synergy = row.get('EDmgSymPerCalc') or row.get('DmgSymPerCalc') or ''
        results.append({
            'id': sid,
            'name': skill_name,
            'class': owner,
            'tree': tree_idx,
            'reqlevel': int(row['reqlevel']) if (row.get('reqlevel') or '').isdigit() else 0,
            'etype': row.get('EType', ''),
            'permanent_buff': permanent,
            'damage': progression,
            'synergy': synergy,
            'params': params,
        })
    return results


def _runeword_mods(row: dict[str, str]) -> list[str]:
    mods = []
    for i in range(1, 8):
        code = row.get(f'T1Code{i}', '')
        if not code:
            continue
        param = row.get(f'T1Param{i}', '')
        mn, mx = row.get(f'T1Min{i}', ''), row.get(f'T1Max{i}', '')
        val = f'{mn}-{mx}' if mn != mx else mn
        inner = f'{param}:{val}' if param and val else (param or val)
        mods.append(f'{code}({inner})' if inner else code)
    return mods


def query_runewords(excel_dir: Path, name: str | None = None, base_type: str | None = None,
                    sockets: int | None = None) -> list[dict]:
    """Query complete BKDiablo runewords, including ancestor-type matching."""
    ancestors = item_type_ancestors(excel_dir) if base_type else {}
    target_families = ancestors.get(base_type, {base_type}) if base_type else set()
    name_cf = name.casefold() if name else None
    results = []
    for row in read_tsv(excel_dir / 'runes.txt'):
        if row.get('complete') != '1':
            continue
        rw_name = row.get('*Rune Name', '') or row.get('Name', '')
        if name_cf and name_cf not in rw_name.casefold():
            continue
        runes = [row.get(f'Rune{i}', '') for i in range(1, 7) if row.get(f'Rune{i}')]
        if sockets is not None and len(runes) != sockets:
            continue
        itypes = [row.get(f'itype{i}', '') for i in range(1, 7) if row.get(f'itype{i}')]
        etypes = [row.get(f'etype{i}', '') for i in range(1, 4) if row.get(f'etype{i}')]
        if base_type:
            if not any(it in target_families for it in itypes):
                continue
            if any(et in target_families for et in etypes):
                continue
        results.append({
            'name': rw_name,
            'sockets': len(runes),
            'runes': [RUNE_NAMES.get(r, r) for r in runes],
            'itypes': itypes,
            'etypes': etypes,
            'mods': _runeword_mods(row),
        })
    return results


def _automagic_by_group(excel_dir: Path) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for row in read_tsv(excel_dir / 'automagic.txt'):
        grp = row.get('group', '')
        if not grp:
            continue
        entries = []
        for i in range(1, 4):
            code = row.get(f'mod{i}code', '')
            if code:
                entries.append(f"{code}({row.get(f'mod{i}min','')}-{row.get(f'mod{i}max','')})")
        if entries:
            groups.setdefault(grp, []).append('/'.join(entries))
    return groups


def query_bases(excel_dir: Path, base_type: str | None = None, code: str | None = None,
                elite_only: bool = False, min_sockets: int | None = None) -> list[dict]:
    """Query BKDiablo base weapons and armors with true socket caps and automagic."""
    types = item_type_rows(excel_dir)
    ancestors = item_type_ancestors(excel_dir)
    auto_map = _automagic_by_group(excel_dir)
    results = []
    for kind, fname in (('weapon', 'weapons.txt'), ('armor', 'armor.txt')):
        for row in read_tsv(excel_dir / fname):
            item_code = row.get('code', '')
            if not item_code:
                continue
            if code and item_code.casefold() != code.casefold():
                continue
            t = row.get('type', '')
            if base_type and base_type not in ancestors.get(t, {t}):
                continue
            tier = 'E' if item_code == row.get('ultracode') else ('X' if item_code == row.get('ubercode') else 'N')
            if elite_only and tier != 'E':
                continue
            gs = int(row['gemsockets']) if (row.get('gemsockets') or '').isdigit() else 0
            ms3_raw = types.get(t, {}).get('MaxSockets3', '')
            ms3 = int(ms3_raw) if ms3_raw.isdigit() else 0
            cap = min(gs, ms3) if gs and ms3 else gs
            if min_sockets is not None and cap < min_sockets:
                continue
            ap = row.get('auto prefix', '')
            entry = {
                'code': item_code,
                'name': row.get('name', ''),
                'kind': kind,
                'type': t,
                'tier': tier,
                'cap': cap,
                'speed': int(row['speed']) if (row.get('speed') or '').lstrip('-').isdigit() else 0,
                'reqstr': int(row['reqstr']) if (row.get('reqstr') or '').isdigit() else 0,
                'reqdex': int(row['reqdex']) if (row.get('reqdex') or '').isdigit() else 0,
                'automagic': auto_map.get(ap, []),
            }
            if kind == 'weapon':
                entry['dam_1h'] = f"{row.get('mindam', '')}-{row.get('maxdam', '')}" if row.get('maxdam') else ''
                entry['dam_2h'] = f"{row.get('2handmindam', '')}-{row.get('2handmaxdam', '')}" if row.get('2handmaxdam') else ''
                entry['rangeadder'] = row.get('rangeadder', '')
            else:
                entry['defense'] = f"{row.get('minac', '')}-{row.get('maxac', '')}"
                entry['block'] = row.get('block', '')
            results.append(entry)
    return results


def _row_props(row: dict[str, str], count: int, prefix: str = 'prop', param: str = 'par',
               mn: str = 'min', mx: str = 'max') -> list[str]:
    out = []
    for i in range(1, count + 1):
        code = row.get(f'{prefix}{i}', '')
        if not code:
            continue
        p = row.get(f'{param}{i}', '')
        lo, hi = row.get(f'{mn}{i}', ''), row.get(f'{mx}{i}', '')
        val = f'{lo}-{hi}' if lo != hi else lo
        inner = f'{p}:{val}' if p and val else (p or val)
        out.append(f'{code}({inner})' if inner else code)
    return out


def query_items(excel_dir: Path, wiki_data: Path | None = None, name: str | None = None,
                kind: str = 'all') -> list[dict]:
    """Query unique/set items from Excel tables, enriched with wiki items-index when present."""
    name_cf = name.casefold() if name else None
    wiki_map: dict[tuple[str, str], dict] = {}
    if wiki_data:
        idx = read_json(wiki_data / 'items-index.json')
        if isinstance(idx, list):
            for entry in idx:
                fam = (entry.get('family') or '').casefold()
                title = (entry.get('title') or '').casefold()
                if title:
                    wiki_map[(fam, title)] = entry
    results = []
    if kind in ('all', 'unique'):
        for row in read_tsv(excel_dir / 'uniqueitems.txt'):
            if row.get('disabled') == '1' or not row.get('index'):
                continue
            title = row.get('index', '')
            if name_cf and name_cf not in title.casefold():
                continue
            w = wiki_map.get(('unique', title.casefold()), {})
            results.append({
                'kind': 'unique',
                'name': title,
                'base_code': row.get('code', ''),
                'base_name': row.get('*ItemName', ''),
                'lvl': row.get('lvl', ''),
                'lvl_req': row.get('lvl req', ''),
                'props': w.get('stat_rows') or w.get('properties') or _row_props(row, 12),
            })
    if kind in ('all', 'set'):
        for row in read_tsv(excel_dir / 'setitems.txt'):
            if row.get('disabled') == '1' or not row.get('index'):
                continue
            title = row.get('index', '')
            if name_cf and name_cf not in title.casefold():
                continue
            w = wiki_map.get(('set', title.casefold()), {})
            results.append({
                'kind': 'set',
                'name': title,
                'set': row.get('set', ''),
                'base_code': row.get('item', ''),
                'base_name': row.get('*ItemName', ''),
                'lvl': row.get('lvl', ''),
                'lvl_req': row.get('lvl req', ''),
                'props': w.get('stat_rows') or w.get('properties') or _row_props(row, 9),
            })
    return results


def query_recipes(excel_dir: Path, wiki_data: Path | None = None, query: str | None = None) -> list[dict]:
    """Query BKDiablo cube/crafting recipes from wiki recipes-all.json or cubemain.txt."""
    q_cf = query.casefold() if query else None
    if wiki_data:
        raw = read_json(wiki_data / 'recipes-all.json')
        rows = raw.get('rows', []) if isinstance(raw, dict) else (raw or [])
        if rows:
            results = []
            for row in rows:
                blob = ' '.join([
                    str(row.get('system', '')),
                    str(row.get('category', '')),
                    str(row.get('recipe', '')),
                    ' '.join(str(x) for x in row.get('ingredients', ())),
                    ' '.join(str(x) for x in row.get('results', ())),
                    ' '.join(str(x) for x in row.get('details', ())),
                ])
                if q_cf and q_cf not in blob.casefold():
                    continue
                results.append(row)
            return results
    results = []
    for row in read_tsv(excel_dir / 'cubemain.txt'):
        if row.get('enabled') != '1':
            continue
        desc = row.get('description', '')
        inputs = [row.get(f'input {i}', '') for i in range(1, 8) if row.get(f'input {i}')]
        output = row.get('output', '')
        blob = f"{desc} {' '.join(inputs)} {output}"
        if q_cf and q_cf not in blob.casefold():
            continue
        results.append({
            'system': 'Cube',
            'recipe': desc,
            'ingredients': inputs,
            'results': [output],
            'details': [],
        })
    return results


def _tc_bucket(level: int) -> int:
    """Round base item level up to its D2 Treasure Class multiple of 3."""
    if level <= 0:
        return 3
    return ((level - 1) // 3 + 1) * 3


def _resolve_query_tokens(excel_dir: Path, query: str, matched_base_codes: set[str]) -> set[str]:
    """Resolve base codes or item names into D2 TC drop tokens like weap78, armo87, bow87."""
    tokens: set[str] = set()
    q_cf = query.casefold()
    ancestors = item_type_ancestors(excel_dir)
    types = item_type_rows(excel_dir)

    for fname, tc_prefix in (('weapons.txt', 'weap'), ('armor.txt', 'armo')):
        for row in read_tsv(excel_dir / fname):
            code = (row.get('code') or '').strip()
            name = (row.get('name') or '').strip()
            if not code:
                continue
            if code.casefold() == q_cf or (name and q_cf in name.casefold()) or code.casefold() in matched_base_codes:
                lvl = int(row['level']) if (row.get('level') or '').isdigit() else 0
                if lvl <= 0:
                    continue
                bucket = _tc_bucket(lvl)
                tokens.add(f'{tc_prefix}{bucket}')
                itype = row.get('type', '')
                for anc in ancestors.get(itype, {itype}):
                    if types.get(anc, {}).get('TreasureClass') == '1':
                        tokens.add(f'{anc}{bucket}')
    return tokens


def _collect_ancestor_monsters(tc_name: str, by_name: dict[str, dict], limit: int = 8) -> tuple[list[str], list[str]]:
    """Trace TC parents BFS to find concrete monsters/superuniques that can roll the TC."""
    monsters: list[str] = []
    supers: list[str] = []
    seen_tcs: set[str] = set()
    queue = [tc_name]
    while queue and (len(monsters) < limit or len(supers) < limit):
        cur = queue.pop(0)
        if cur in seen_tcs:
            continue
        seen_tcs.add(cur)
        row = by_name.get(cur)
        if not row:
            continue
        for ms in row.get('monster_sources', ()):
            label = f"{ms.get('name')} ({ms.get('label', '')})" if ms.get('label') else str(ms.get('name'))
            if label not in monsters:
                monsters.append(label)
        for su in row.get('superunique_sources', ()):
            label = f"{su.get('name')} ({su.get('label', '')})" if su.get('label') else str(su.get('name'))
            if label not in supers:
                supers.append(label)
        for p in row.get('parents', ()):
            pname = p.get('name')
            if pname and pname not in seen_tcs:
                queue.append(pname)
    return monsters[:limit], supers[:limit]


def query_drops(excel_dir: Path, wiki_data: Path, query: str, weights_only: bool = False,
                top: int = 15) -> dict:
    """Query drop-weights.json and drop-sources.json for an item, base code, TC, or monster."""
    q_cf = query.casefold()
    weights_raw = read_json(wiki_data / 'drop-weights.json') or []
    matched_weights = []
    matched_base_codes: set[str] = set()

    for entry in weights_raw:
        bc = str(entry.get('base_code', ''))
        bn = str(entry.get('base_name', ''))
        eid = str(entry.get('id', ''))
        cands = entry.get('candidates', ())
        cand_hit = any(q_cf in str(c.get('id', '')).casefold() or q_cf in str(c.get('name', '')).casefold() for c in cands)
        if q_cf == bc.casefold() or q_cf in bn.casefold() or q_cf in eid.casefold() or cand_hit:
            matched_weights.append(entry)
            if bc:
                matched_base_codes.add(bc.casefold())

    # Also resolve unique/set item names to their base codes in case not covered above.
    for it in query_items(excel_dir, wiki_data, name=query):
        bc = it.get('base_code', '')
        if bc:
            matched_base_codes.add(bc.casefold())

    tokens = _resolve_query_tokens(excel_dir, query, matched_base_codes)
    matched_sources = []
    if not weights_only:
        ds_raw = read_json(wiki_data / 'drop-sources.json') or {}
        rows = ds_raw.get('rows', []) if isinstance(ds_raw, dict) else []
        by_name = {r.get('name'): r for r in rows if r.get('name')}
        for row in rows:
            tc_name = str(row.get('name', ''))
            entries = row.get('entries', ())
            m_sources = row.get('monster_sources', ())
            su_sources = row.get('superunique_sources', ())
            name_hit = q_cf in tc_name.casefold()
            entry_hit = any(
                q_cf in str(e.get('code', '')).casefold()
                or q_cf in str(e.get('label', '')).casefold()
                or str(e.get('code', '')).casefold() in tokens
                for e in entries
            )
            monster_hit = any(q_cf in str(m.get('name', '')).casefold() for m in m_sources)
            su_hit = any(q_cf in str(s.get('name', '')).casefold() for s in su_sources)
            if name_hit or entry_hit or monster_hit or su_hit:
                anc_m, anc_su = _collect_ancestor_monsters(tc_name, by_name)
                matched_hits = [
                    f"{e.get('code')}({e.get('prob', '')})"
                    for e in entries
                    if q_cf in str(e.get('code', '')).casefold()
                    or q_cf in str(e.get('label', '')).casefold()
                    or str(e.get('code', '')).casefold() in tokens
                ]
                matched_sources.append({
                    'tc': tc_name,
                    'level': row.get('level', ''),
                    'picks': row.get('picks', ''),
                    'no_drop': row.get('no_drop', ''),
                    'matched_entries': matched_hits[:6],
                    'monster_sources': anc_m,
                    'superunique_sources': anc_su,
                })
        matched_sources.sort(
            key=lambda s: (
                0 if s['superunique_sources'] or s['monster_sources'] else 1,
                -(int(s['level']) if str(s['level']).isdigit() else 0),
                s['tc'],
            )
        )

    return {
        'query': query,
        'tc_tokens': sorted(tokens),
        'weights': matched_weights[:top],
        'sources': matched_sources[:top],
    }


def query_areas(wiki_data: Path, query: str | None = None, act: int | None = None,
                min_alvl: int | None = None, no_immune: str | None = None,
                super_chest: bool = False, top: int = 20) -> list[dict]:
    """Filter and rank BKDiablo zones from areas-index.json."""
    areas = read_json(wiki_data / 'areas-index.json') or []
    q_cf = query.casefold() if query else None
    no_im_cf = no_immune.casefold() if no_immune else None
    results = []
    for row in areas:
        if q_cf:
            blob = f"{row.get('display_name', '')} {row.get('internal_name', '')} {row.get('search_text', '')}"
            if q_cf not in blob.casefold():
                continue
        if act is not None:
            if row.get('act_id') != act - 1 and str(row.get('act', '')).casefold() != f'act {act}':
                continue
        alvl = row.get('area_level') or 0
        if min_alvl is not None and alvl < min_alvl:
            continue
        immunities = [str(im).casefold() for im in row.get('possible_immunities', ())]
        if no_im_cf and no_im_cf in immunities:
            continue
        if super_chest and not row.get('has_super_chest'):
            continue
        results.append({
            'display_name': row.get('display_name', ''),
            'level_id': row.get('level_id'),
            'act': row.get('act', ''),
            'area_level': alvl,
            'monster_density': row.get('monster_density', 0),
            'elite_avg': row.get('elite_avg', 0),
            'possible_immunities': row.get('possible_immunities', []),
            'has_super_chest': bool(row.get('has_super_chest')),
            'super_chest_count': row.get('super_chest_count', 0),
            'farm_score': row.get('farm_score', 0),
        })
    results.sort(key=lambda r: (-(r.get('farm_score') or 0), -(r.get('area_level') or 0), r['display_name']))
    return results[:top]


def query_mercs(wiki_data: Path, query: str | None = None, act: int | None = None,
                diff: str | None = None, changed_only: bool = False) -> list[dict]:
    """Query BKDiablo hireling definitions and changes from mercenaries.json."""
    raw = read_json(wiki_data / 'mercenaries.json') or {}
    rows = raw.get('rows', []) if isinstance(raw, dict) else []
    q_cf = query.casefold() if query else None
    diff_cf = diff.casefold() if diff else None
    results = []
    for row in rows:
        if act is not None and row.get('act') != act:
            continue
        if diff_cf:
            slug = str(row.get('difficulty_slug', '')).casefold()
            dlabel = str(row.get('difficulty', '')).casefold()
            if diff_cf != slug and diff_cf not in dlabel:
                continue
        status = row.get('status', '')
        if changed_only and status == 'unchanged':
            continue
        cur = row.get('current', {}) or {}
        skills = []
        for i in range(1, 7):
            sk = cur.get(f'Skill{i}')
            if sk:
                lvl = cur.get(f'Level{i}', '')
                chance = cur.get(f'Chance{i}', '')
                skills.append(f'{sk}(lv={lvl},ch={chance}%)')
        if q_cf:
            blob = f"{row.get('name','')} {row.get('canonical_group','')} {row.get('variant','')} {cur.get('Hireling','')} {' '.join(skills)}"
            if q_cf not in blob.casefold():
                continue
        results.append({
            'act': row.get('act'),
            'name': row.get('name', ''),
            'variant': row.get('variant', ''),
            'difficulty': row.get('difficulty', ''),
            'difficulty_slug': row.get('difficulty_slug', ''),
            'level': row.get('level', ''),
            'status': status,
            'hp': cur.get('HP', ''),
            'defense': cur.get('Defense', ''),
            'resists': f"{cur.get('ResistFire','')}/{cur.get('ResistCold','')}/{cur.get('ResistLightning','')}/{cur.get('ResistPoison','')}",
            'skills': skills,
            'changed_fields': row.get('changed_fields', []),
        })
    return results


def query_affixes(excel_dir: Path, wiki_data: Path, query: str | None = None,
                  item_type: str | None = None, kind: str | None = None,
                  rare_only: bool = False) -> list[dict]:
    """Query spawnable prefixes/suffixes from references-affixes-by-function.json."""
    raw = read_json(wiki_data / 'references-affixes-by-function.json') or {}
    sections = raw.get('sections', []) if isinstance(raw, dict) else []
    q_cf = query.casefold() if query else None
    kind_cf = kind.casefold() if kind else None
    target_families = (
        item_type_ancestors(excel_dir).get(item_type, {item_type})
        if item_type
        else set()
    )
    results = []
    for sec in sections:
        sec_title = sec.get('title', '')
        for row in sec.get('rows', ()):
            rkind = row.get('kind', '')
            if kind_cf and rkind.casefold() != kind_cf:
                continue
            if rare_only and not row.get('can_roll_on_rares'):
                continue
            itypes = row.get('item_types', {}) or {}
            excludes = row.get('excludes', []) or []
            if target_families:
                if not any(code in target_families for code in itypes):
                    continue
                if any(ex in target_families for ex in excludes):
                    continue
            if q_cf:
                blob = ' '.join([
                    sec_title,
                    str(row.get('name', '')),
                    ' '.join(str(x) for x in row.get('roll_ranges', ())),
                    ' '.join(f'{k} {v}' for k, v in itypes.items()),
                ])
                if q_cf not in blob.casefold():
                    continue
            results.append({
                'section': sec_title,
                'kind': rkind,
                'name': row.get('name', ''),
                'level': row.get('level', ''),
                'roll_ranges': row.get('roll_ranges', []),
                'item_types': itypes,
                'can_roll_on_rares': bool(row.get('can_roll_on_rares')),
            })
    return results


def _short_val(val) -> str:
    s = str(val)
    return s[:57] + '...' if len(s) > 60 else s


def query_history(wiki_data: Path, query: str) -> list[dict]:
    """Query item/runeword/base patch changelog from item-history.json + items-index.json."""
    q_cf = query.casefold()
    hist_raw = read_json(wiki_data / 'item-history.json') or {}
    items_hist = hist_raw.get('items', {}) if isinstance(hist_raw, dict) else {}

    title_by_id: dict[str, str] = {}
    matched_ids: set[str] = set()
    idx = read_json(wiki_data / 'items-index.json') or []
    for entry in idx:
        h = entry.get('history') or {}
        hid = h.get('id')
        title = entry.get('title', '')
        if hid:
            title_by_id[hid] = title
            if q_cf in title.casefold() or q_cf in str(hid).casefold():
                matched_ids.add(hid)

    for key in items_hist:
        if q_cf in key.casefold():
            matched_ids.add(key)

    results = []
    for hid in sorted(matched_ids):
        rec = items_hist.get(hid)
        if not rec:
            continue
        events = []
        for ev in rec.get('events', ()):
            changes = []
            for c in ev.get('changes', ()):
                field = c.get('field') or c.get('source') or 'entry'
                changes.append(f"{field}: {_short_val(c.get('before'))}->{_short_val(c.get('after'))}")
            events.append({
                'date': ev.get('date', ''),
                'short_commit': ev.get('short_commit', ''),
                'kind': ev.get('kind', ''),
                'changes': changes,
            })
        results.append({
            'id': hid,
            'title': title_by_id.get(hid, hid.split(':', 1)[-1]),
            'coverage': rec.get('coverage', ''),
            'events': events,
        })
    return results


def _print_text(subcommand: str, data, limit: int) -> None:
    if subcommand == 'drops':
        print(f"Query: {data['query']} | Resolved TC tokens: {', '.join(data['tc_tokens']) or 'none'}")
        if data['weights']:
            print('-- Drop Weights --')
            for w in data['weights']:
                cands = ', '.join(f"{c.get('name')} ({c.get('chance_display', '')}, lvl={c.get('level', '')})" for c in w.get('candidates', ()))
                print(f"  [{w.get('quality_label','')}] {w.get('base_code','')} {w.get('base_name','')} | {cands}")
        if data['sources']:
            print('-- Drop Sources --')
            for s in data['sources']:
                m = ', '.join(s['monster_sources'][:4]) or '-'
                su = ', '.join(s['superunique_sources'][:4]) or '-'
                hits = ', '.join(s['matched_entries']) or '-'
                print(f"  TC={s['tc']} (lv={s['level']} picks={s['picks']}) | entries=[{hits}] | monsters=[{m}] | bosses=[{su}]")
        if not data['weights'] and not data['sources']:
            print('No matching drop weights or treasure class sources found.')
        return

    items = data if isinstance(data, list) else [data]
    shown = items[:limit]
    if subcommand == 'skills':
        for it in shown:
            perm = ' [PERMANENT]' if it['permanent_buff'] else ''
            dmg = ' '.join(f'{k}:{v}' for k, v in it['damage'].items())
            print(f"[{it['id']:3d}] {it['class']} t{it['tree']} | {it['name']:22s} | req={it['reqlevel']:2d} | {it['etype']:4s}{perm} | {dmg} | syn={it['synergy']}")
    elif subcommand == 'runewords':
        for it in shown:
            print(f"{it['name']:22s} | {it['sockets']}os {'+'.join(it['runes']):28s} | types={','.join(it['itypes'])} | {', '.join(it['mods'])}")
    elif subcommand == 'bases':
        for it in shown:
            stat = f"def={it['defense']} blk={it['block']}" if it['kind'] == 'armor' else f"1h={it['dam_1h']} 2h={it['dam_2h']} spd={it['speed']} rng={it['rangeadder']}"
            auto = f" | auto={it['automagic']}" if it['automagic'] else ''
            print(f"{it['code']:4s} {it['name']:22s} | {it['tier']} {it['type']:4s} | cap={it['cap']} | {stat} | str={it['reqstr']} dex={it['reqdex']}{auto}")
    elif subcommand == 'items':
        for it in shown:
            extra = f" ({it['set']})" if it.get('set') else ''
            props = '; '.join(str(p) for p in it['props'][:8])
            print(f"[{it['kind']:6s}] {it['name']}{extra} | base={it['base_code']} ({it['base_name']}) lvl={it['lvl']} req={it['lvl_req']} | {props}")
    elif subcommand == 'recipes':
        for it in shown:
            ing = ' + '.join(str(x) for x in it.get('ingredients', ()))
            res = ', '.join(str(x) for x in it.get('results', ()))
            det = '; '.join(str(x) for x in it.get('details', ()))
            print(f"[{it.get('system','')}] {it.get('category','')} {it.get('recipe','')} | {ing} -> {res}" + (f' | {det}' if det else ''))
    elif subcommand == 'areas':
        for it in shown:
            imm = ','.join(it['possible_immunities']) or 'none'
            sc = f" chests={it['super_chest_count']}" if it['has_super_chest'] else ''
            print(f"{it['display_name']:28s} | {it['act']:5s} alvl={it['area_level']:3d} | score={it['farm_score']:3} dens={it['monster_density']:4} elites={it['elite_avg']} | imm=[{imm}]{sc}")
    elif subcommand == 'mercs':
        for it in shown:
            chg = f" | changed={','.join(it['changed_fields'])}" if it['changed_fields'] else ''
            print(f"A{it['act']} {it['name']} ({it['variant']}) [{it['difficulty']}/{it['difficulty_slug']}] lv={it['level']} [{it['status']}] | HP={it['hp']} Def={it['defense']} Res={it['resists']} | {', '.join(it['skills'])}{chg}")
    elif subcommand == 'affixes':
        for it in shown:
            rare = 'rare' if it['can_roll_on_rares'] else 'magic-only'
            types = ','.join(sorted(it['item_types'].keys()))
            rolls = '; '.join(it['roll_ranges'])
            print(f"[{it['kind']:6s}] {it['name']:18s} lv={it['level']:3s} ({rare}) | {it['section']} | types=[{types}] | {rolls}")
    elif subcommand == 'history':
        for it in shown:
            print(f"== {it['title']} ({it['id']}, coverage={it['coverage']}) ==")
            for ev in it['events']:
                chg = '; '.join(ev['changes'][:6])
                if len(ev['changes']) > 6:
                    chg += f" (+{len(ev['changes']) - 6} more)"
                print(f"  {ev['date']} {ev['short_commit']} [{ev['kind']}]" + (f" {chg}" if chg else ''))
    if len(items) > limit:
        print(f'... ({len(items) - limit} more truncated; pass --limit {len(items)} to show all)')


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--excel', type=Path, default=DEFAULT_EXCEL)
    parser.add_argument('--wiki-data', type=Path, default=DEFAULT_WIKI_DATA)
    parser.add_argument('--json', action='store_true', dest='as_json')
    parser.add_argument('--limit', type=int, default=40)
    sub = parser.add_subparsers(dest='cmd', required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--json', action='store_true', dest='as_json', default=argparse.SUPPRESS)
    common.add_argument('--limit', type=int, default=argparse.SUPPRESS)

    p_sk = sub.add_parser('skills', parents=[common])
    p_sk.add_argument('--class', dest='charclass')
    p_sk.add_argument('--name')
    p_sk.add_argument('--tree', type=int)

    p_rw = sub.add_parser('runewords', parents=[common])
    p_rw.add_argument('--name')
    p_rw.add_argument('--type', dest='base_type')
    p_rw.add_argument('--sockets', type=int)

    p_bs = sub.add_parser('bases', parents=[common])
    p_bs.add_argument('--type', dest='base_type')
    p_bs.add_argument('--code')
    p_bs.add_argument('--elite-only', action='store_true')
    p_bs.add_argument('--min-sockets', type=int)

    p_it = sub.add_parser('items', parents=[common])
    p_it.add_argument('--name')
    p_it.add_argument('--kind', choices=('all', 'unique', 'set'), default='all')

    p_rc = sub.add_parser('recipes', parents=[common])
    p_rc.add_argument('--query')

    p_dr = sub.add_parser('drops', parents=[common])
    p_dr.add_argument('query')
    p_dr.add_argument('--top', type=int, default=15)
    p_dr.add_argument('--weights-only', action='store_true')

    p_ar = sub.add_parser('areas', parents=[common])
    p_ar.add_argument('query', nargs='?')
    p_ar.add_argument('--act', type=int, choices=(1, 2, 3, 4, 5))
    p_ar.add_argument('--min-alvl', type=int)
    p_ar.add_argument('--no-immune', choices=('fire', 'cold', 'lightning', 'poison', 'physical', 'magic'))
    p_ar.add_argument('--super-chest', action='store_true')
    p_ar.add_argument('--top', type=int, default=20)

    p_mc = sub.add_parser('mercs', parents=[common])
    p_mc.add_argument('query', nargs='?')
    p_mc.add_argument('--act', type=int, choices=(1, 2, 3, 5))
    p_mc.add_argument('--diff', choices=('normal', 'nightmare', 'hell'))
    p_mc.add_argument('--changed-only', action='store_true')

    p_af = sub.add_parser('affixes', parents=[common])
    p_af.add_argument('query', nargs='?')
    p_af.add_argument('--item-type')
    p_af.add_argument('--kind', choices=('prefix', 'suffix'))
    p_af.add_argument('--rare-only', action='store_true')

    p_hi = sub.add_parser('history', parents=[common])
    p_hi.add_argument('query')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    warn_if_wiki_stale(args.wiki_data)
    limit = 15 if (args.cmd == 'history' and '--limit' not in (argv or sys.argv[1:])) else args.limit

    if args.cmd == 'skills':
        data = query_skills(args.excel, args.charclass, args.name, args.tree)
    elif args.cmd == 'runewords':
        data = query_runewords(args.excel, args.name, args.base_type, args.sockets)
    elif args.cmd == 'bases':
        data = query_bases(args.excel, args.base_type, args.code, args.elite_only, args.min_sockets)
    elif args.cmd == 'items':
        data = query_items(args.excel, args.wiki_data, args.name, args.kind)
    elif args.cmd == 'recipes':
        data = query_recipes(args.excel, args.wiki_data, args.query)
    elif args.cmd == 'drops':
        data = query_drops(args.excel, args.wiki_data, args.query, args.weights_only, args.top)
    elif args.cmd == 'areas':
        data = query_areas(args.wiki_data, args.query, args.act, args.min_alvl, args.no_immune, args.super_chest, args.top)
    elif args.cmd == 'mercs':
        data = query_mercs(args.wiki_data, args.query, args.act, args.diff, args.changed_only)
    elif args.cmd == 'affixes':
        data = query_affixes(args.excel, args.wiki_data, args.query, args.item_type, args.kind, args.rare_only)
    else:
        data = query_history(args.wiki_data, args.query)

    if args.as_json:
        out = data[:limit] if (isinstance(data, list) and limit > 0) else data
        print(json.dumps(out, indent=2))
    else:
        _print_text(args.cmd, data, limit)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

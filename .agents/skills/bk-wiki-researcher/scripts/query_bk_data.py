"""Read-only CLI for querying BKDiablo Excel tables and generated wiki data."""

from __future__ import annotations

import argparse
import csv
import json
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


def query_skills(excel_dir: Path, charclass: str | None = None, name: str | None = None,
                 tree: int | None = None) -> list[dict]:
    """Query BKDiablo skills.txt and skilldesc.txt."""
    descs = {r['skilldesc']: r for r in read_tsv(excel_dir / 'skilldesc.txt') if r.get('skilldesc')}
    results = []
    name_cf = name.casefold() if name else None
    cls_cf = charclass.casefold() if charclass else None
    for row in read_tsv(excel_dir / 'skills.txt'):
        sid = row.get('*Id', '')
        if not sid.isdigit():
            continue
        skill_name = row.get('skill', '')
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
            'id': int(sid),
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
            'details': _row_props(row, 5, prefix='mod ', param='mod {} param', mn='mod {} min', mx='mod {} max') if False else [],
        })
    return results


def _print_text(subcommand: str, items: list[dict], limit: int) -> None:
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
    if len(items) > limit:
        print(f'... ({len(items) - limit} more truncated; pass --limit {len(items)} to show all)')


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--excel', type=Path, default=DEFAULT_EXCEL)
    parser.add_argument('--wiki-data', type=Path, default=DEFAULT_WIKI_DATA)
    parser.add_argument('--json', action='store_true', dest='as_json')
    parser.add_argument('--limit', type=int, default=40)
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_sk = sub.add_parser('skills')
    p_sk.add_argument('--class', dest='charclass')
    p_sk.add_argument('--name')
    p_sk.add_argument('--tree', type=int)

    p_rw = sub.add_parser('runewords')
    p_rw.add_argument('--name')
    p_rw.add_argument('--type', dest='base_type')
    p_rw.add_argument('--sockets', type=int)

    p_bs = sub.add_parser('bases')
    p_bs.add_argument('--type', dest='base_type')
    p_bs.add_argument('--code')
    p_bs.add_argument('--elite-only', action='store_true')
    p_bs.add_argument('--min-sockets', type=int)

    p_it = sub.add_parser('items')
    p_it.add_argument('--name')
    p_it.add_argument('--kind', choices=('all', 'unique', 'set'), default='all')

    p_rc = sub.add_parser('recipes')
    p_rc.add_argument('--query')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == 'skills':
        data = query_skills(args.excel, args.charclass, args.name, args.tree)
    elif args.cmd == 'runewords':
        data = query_runewords(args.excel, args.name, args.base_type, args.sockets)
    elif args.cmd == 'bases':
        data = query_bases(args.excel, args.base_type, args.code, args.elite_only, args.min_sockets)
    elif args.cmd == 'items':
        data = query_items(args.excel, args.wiki_data, args.name, args.kind)
    else:
        data = query_recipes(args.excel, args.wiki_data, args.query)

    if args.as_json:
        print(json.dumps(data[:args.limit] if args.limit > 0 else data, indent=2))
    else:
        _print_text(args.cmd, data, args.limit)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

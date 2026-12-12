"""Analyze historical data once per build and project any locale's revisions."""
from collections import defaultdict
import copy
from pathlib import Path
import json
from typing import Any, Dict, List, Optional, Tuple

from jinja2 import Environment

from d2lib.repository import (
    D2Repository,
    resolve_canonical_string,
    resolve_localized_string,
)
from d2lib.services.base import socket_slot_labels
from d2lib.services.item_types import ItemTypeTaxonomy
from d2lib.services.items import ItemAnalyzerService, BaseItemAnalyzerService, _collapse_base_mod_groups
from d2lib.services.misc import MiscAnalyzerService
from d2lib.services.resolver import (
    PropertyResolverService,
    collapse_raw_properties,
    load_property_groups,
    resolve_property_sequence,
)
from d2lib.services.slots import iter_property_slots
from d2lib.utils import slugify
from d2lib.wiki.comparison import (
    item_comparison_context,
    base_item_comparison_context,
    gem_rune_comparison_context,
    runeword_compare_rows,
)
from d2lib.wiki.history import PRIMARY, TABLES, Snapshot, digest, item_history, load_recent_table, disambiguated_table_keys
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.item_helpers import item_title
from d2lib.wiki.locale_slots import LocaleSlotEnvironment, LocaleSlots
from d2lib.wiki.renderers import WikiRenderer, comparison_cell_content

PRESENTATION_TABLES = frozenset(TABLES) | {'skilldesc', 'charstats', 'monstats', 'montype'}
PRESENTATION_FALLBACK_TABLES = ('charstats', 'monstats', 'montype', 'skills', 'skilldesc')


class HistoricalRepository:
    def __init__(self, tables, strings, locale="enUS", canonical_strings=None):
        self.tables = tables
        self.strings = strings
        self.locale = str(locale or "enUS").strip() or "enUS"
        self.canonical_strings = canonical_strings if canonical_strings is not None else {}

    def get_excel_table(self, name):
        return self.tables.get(name, [])

    # Current localization is presentation only; never read current gameplay data.
    get_string = D2Repository.get_string
    get_canonical_string = D2Repository.get_canonical_string


def _format_shared_bonus_text(kind: str, count: int, resolved_text: str, t=None) -> str:
    if kind == 'pieces':
        if t is not None:
            return t('history.shared_set_bonus_pieces', count=count, text=resolved_text)
        return f'Shared set bonus ({count} pieces): {resolved_text}'
    if t is not None:
        return t('history.shared_set_bonus_full', text=resolved_text)
    return f'Shared set bonus (full set): {resolved_text}'


def with_shared_set_bonuses(entry, sets, resolver, t=None):
    """Keep shared bonuses visible when they are the reason for a revision."""
    row = sets.get(entry.get('raw_row', {}).get('set'), {})
    props = list(entry.get('properties', []))
    groups = [
        (
            'pieces',
            count,
            [
                (f'PCode{count}{suffix}', row.get(f'PCode{count}{suffix}', ''), row.get(f'PParam{count}{suffix}', ''), row.get(f'PMin{count}{suffix}', ''), row.get(f'PMax{count}{suffix}', ''))
                for suffix in ('a', 'b')
                if row.get(f'PCode{count}{suffix}')
            ],
        )
        for count in range(2, 6)
    ]
    groups.append((
        'full',
        0,
        [
            (f'FCode{i}', row.get(f'FCode{i}', ''), row.get(f'FParam{i}', ''), row.get(f'FMin{i}', ''), row.get(f'FMax{i}', ''))
            for i in range(1, 9)
            if row.get(f'FCode{i}')
        ],
    ))
    for kind, count, group_items in groups:
        if not group_items:
            continue
        collapsed = collapse_raw_properties(
            [(code, param, minimum, maximum) for _, code, param, minimum, maximum in group_items],
            preserve_slots=True,
        )
        for (slot_key, _, _, _, _), (c, p, mn, mx) in zip(group_items, collapsed):
            if not c:
                continue
            prop = resolver.resolve_property(c, p, mn, mx)
            text = _format_shared_bonus_text(kind, count, prop['resolved_text'], t=t)
            props.append(dict(
                prop,
                code=f'shared-{slot_key}',
                raw_code=c,
                shared_kind=kind,
                shared_count=count,
                resolved_text=text,
            ))
    return dict(entry, properties=props)


def availability_rows(current, baseline, current_present=True, baseline_present=True, t=None):
    rows = []
    def tr(key, fallback):
        return t(key) if t is not None else fallback
    def add(label, old, new):
        rows.append(dict(label=label, old=old, new=new,
                         status='same' if old == new else 'changed' if old and new else 'added' if new else 'removed'))
    add(
        tr('history.avail.source_record', 'Source record'),
        tr('history.avail.present', 'Present') if baseline_present else tr('history.avail.not_present', 'Not present'),
        tr('history.avail.present', 'Present') if current_present else tr('history.avail.not_present', 'Not present'),
    )
    fields = [
        ('enabled', 'history.avail.enabled', 'Enabled'),
        ('disabled', 'history.avail.disabled', 'Disabled'),
        ('spawnable', 'history.avail.spawnable', 'Spawnable'),
        ('complete', 'history.avail.runeword_active', 'Runeword active'),
        ('rarity', 'history.avail.drop_weight', 'Drop selection weight'),
        ('firstLadderSeason', 'history.avail.first_ladder', 'First ladder season'),
        ('lastLadderSeason', 'history.avail.last_ladder', 'Last ladder season'),
        ('disallowCraftingInLadder', 'history.avail.craft_blocked_ladder', 'Crafting blocked in ladder'),
        ('disallowCraftingInNonLadder', 'history.avail.craft_blocked_non_ladder', 'Crafting blocked outside ladder'),
    ]
    yes_label = tr('common.yes', 'Yes')
    no_label = tr('common.no', 'No')
    not_specified_label = tr('history.avail.not_specified', 'Not specified')
    for field, i18n_key, fallback_label in fields:
        if not current.get(field, '') and not baseline.get(field, ''):
            continue
        def value(row, present):
            if not present:
                return '—'
            raw = row.get(field, '')
            if not raw:
                return not_specified_label
            if field in ('enabled', 'disabled', 'spawnable', 'complete', 'disallowCraftingInLadder', 'disallowCraftingInNonLadder'):
                return {'1': yes_label, '0': no_label}.get(raw, raw)
            return raw
        add(tr(i18n_key, fallback_label), value(baseline, baseline_present), value(current, current_present))
    return rows


def compare_entries(entry, old_entry, family, t=None):
    if family == 'misc':
        return gem_rune_comparison_context(entry, old_entry)
    if family == 'base':
        return base_item_comparison_context(entry, old_entry)
    comparison = item_comparison_context(entry, family, old_entry, t=t)
    if family == 'runeword':
        comparison['property_rows'] = runeword_compare_rows(entry, old_entry, t=t)
    return comparison


def comparison_has_changes(comparison, base_comparison=None, availability=None):
    def _rows(rows):
        return any(row.get('status') not in ('same', 'separator') for row in rows)
    if comparison:
        for group in ('stat_rows', 'property_rows'):
            if _rows(comparison.get(group, [])):
                return True
    if base_comparison and _rows(base_comparison.get('stat_rows', [])):
        return True
    if availability and _rows(availability):
        return True
    return False


def analyze_revision(tables, strings, identity, canonical, context=None, property_groups=None, locale="enUS", canonical_strings=None, t=None):
    matches = [(table, row) for table, (family, key) in PRIMARY.items()
               for row_key, row in disambiguated_table_keys(table, tables.get(table, []), key)
               if row.get(key) and row_key and row_key.lower() not in ('expansion', 'null')
               and canonical(f'{family}:{row_key}') == identity]
    def get_services():
        if context is not None:
            return context[1:]
        return _revision_services(tables, strings, property_groups, locale, canonical_strings)

    return _analyze_revision(matches, identity, get_services, t=t)


def _revision_services(tables, strings, property_groups, locale, canonical_strings):
    # Keep the snapshot's table schema checks. History collection already ran
    # the item fingerprint validations and recorded any coverage gaps.
    Snapshot(tables)
    repo = HistoricalRepository(tables, strings, locale=locale, canonical_strings=canonical_strings)
    resolver = PropertyResolverService(repo, property_groups)
    return ItemAnalyzerService(repo, resolver), BaseItemAnalyzerService(repo, resolver), MiscAnalyzerService(repo, resolver)


def _attach_history_loc_keys(entry, table, row, service, misc_service):
    """Attach source localization keys so secondary locales can re-format without git history."""
    if table in ('uniqueitems', 'setitems'):
        code_col = 'code' if table == 'uniqueitems' else 'item'
        base_code = str(row.get(code_col, '')).strip()
        base = service.armor.get(base_code) or service.weapons.get(base_code) or service.misc.get(base_code) or {}
        type_code = str(base.get('type', '')).strip()
        type_row = service.item_types.get(type_code, {})
        entry['_hist_loc'] = {
            'table': table,
            'base_code': base_code,
            'base_key': str(base.get('namestr', '') or base.get('name', '')).strip(),
            'type_code': type_code,
            'type_key': str(type_row.get('ItemType', '')).strip(),
        }
        if table == 'setitems':
            set_id = str(row.get('set', '')).strip()
            set_info = service.sets.get(set_id, {})
            entry['_hist_loc']['set_key'] = str(set_info.get('name') or set_id).strip()
    elif table == 'runes':
        rune_items = []
        name_to_code = {}
        for i in range(1, 7):
            r_code = str(row.get(f'Rune{i}', '')).strip()
            if r_code and r_code != 'xxx':
                m_row = service.misc.get(r_code, {})
                r_key = str(m_row.get('namestr', '') or m_row.get('name', '')).strip()
                rune_items.append((r_code, r_key))
                short_name = service.repo.get_string(f"{r_code}L") or service.get_item_name(r_code)
                if short_name:
                    name_to_code[short_name] = (r_code, r_key)
        base_type_items = []
        for idx in range(1, 7):
            b_code = str(row.get(f'itype{idx}', '')).strip()
            if b_code and b_code != 'xxx':
                t_row = service.item_types.get(b_code, {})
                base_type_items.append((b_code, str(t_row.get('ItemType', '')).strip()))
        rp_codes = [name_to_code.get(rp.get('rune', ''), ('', '')) for rp in (entry.get('rune_properties') or [])]
        entry['_hist_loc'] = {
            'table': 'runes',
            'rune_items': rune_items,
            'base_type_items': base_type_items,
            'rp_codes': rp_codes,
        }
    elif table == 'misc':
        code = str(row.get('code', '')).strip()
        gem_row = misc_service.gems.get(code, {})
        raw_slot_mods = {}
        if gem_row:
            for slot_key, prefix in (('weapon', 'weaponMod'), ('helm', 'helmMod'), ('shield', 'shieldMod')):
                raw_slot_mods[slot_key] = [
                    list(tup)
                    for tup in iter_property_slots(
                        gem_row,
                        f"{prefix}{{i}}Code",
                        f"{prefix}{{i}}Param",
                        f"{prefix}{{i}}Min",
                        f"{prefix}{{i}}Max",
                        3,
                        skip=("0",),
                    )
                ]
        entry['_hist_loc'] = {
            'table': 'misc',
            'name_key': str(row.get('namestr') or row.get('name') or code).strip(),
            'raw_slot_mods': raw_slot_mods,
        }


def _analyze_revision(matches, identity, get_services, t=None):
    def tr(key, fallback, **kwargs):
        return t(key, **kwargs) if t is not None else (fallback.format(**kwargs) if kwargs else fallback)

    if not matches:
        return {
            'status': 'absent',
            'reason_key': 'history.reason.absent',
            'reason_fallback': 'This item is not present in this source revision.',
            'reason': tr('history.reason.absent', 'This item is not present in this source revision.'),
        }
    if len(matches) != 1:
        return {
            'status': 'unavailable',
            'reason_key': 'history.reason.duplicate',
            'reason_fallback': 'This revision contains duplicate item identities.',
            'reason': tr('history.reason.duplicate', 'This revision contains duplicate item identities.'),
        }
    table, row = matches[0]
    try:
        service, base_service, misc_service = get_services()
        if table == 'misc':
            entry = misc_service.analyze_row(row)
            if entry is None:
                return {
                    'status': 'unavailable',
                    'reason_key': 'history.reason.misc_unsurfaced',
                    'reason_fallback': 'This misc item is not surfaced in the comparison.',
                    'reason': tr('history.reason.misc_unsurfaced', 'This misc item is not surfaced in the comparison.'),
                }
        elif identity.startswith('base:'):
            entry = base_service._analyze_item(row, '')
        else:
            method = {'uniqueitems': service.analyze_unique, 'setitems': service.analyze_set_item,
                      'runes': service.analyze_runeword}[table]
            entry = method(row)
            if table == 'setitems':
                entry = with_shared_set_bonuses(entry, service.sets, service.resolver, t=t)
            if table in ('uniqueitems', 'setitems'):
                code = row.get('code' if table == 'uniqueitems' else 'item')
                base = service.weapons.get(code) or service.armor.get(code) or service.misc.get(code)
                if base:
                    entry['history_base'] = base_service._analyze_item(base, '')
        _attach_history_loc_keys(entry, table, row, service, misc_service)
        return {'status': 'available', 'entry': entry, 'source_row': row}
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        return {
            'status': 'unavailable',
            'reason_key': 'history.reason.reconstruct_failed',
            'reason_fallback': 'Stats cannot be reconstructed for this revision: {error}',
            'reason_kwargs': {'error': str(exc)},
            'reason': tr('history.reason.reconstruct_failed', 'Stats cannot be reconstructed for this revision: {error}', error=exc),
        }


def analyze_history_revisions(collector, artifact, repo, targets, new_label):
    """Analyze item revision git history once per build using canonical enUS strings."""
    if not artifact.get('items') or not targets:
        return {'property_groups': [], 'points': {}, 'targets': []}

    property_groups = load_property_groups(repo)
    requests = defaultdict(set)
    revisions = {}
    for identity, (record, _, _) in targets.items():
        by_commit = {}
        for event in record['events'] + record.get('gaps', []):
            sha = event['commit']
            point = by_commit.setdefault(sha, {k: event.get(k) for k in ('commit', 'short_commit', 'date', 'timestamp', 'url', 'release')})
            point.setdefault('kinds', [])
            kind = event.get('kind', 'source_gap')
            if kind not in point['kinds']:
                point['kinds'].append(kind)
        revisions[identity] = by_commit
        for sha in by_commit:
            requests[sha].add(identity)

    order = collector.git('rev-list', '--first-parent', artifact['source_revision']).splitlines()
    source_files = [Path(__file__), Path(__file__).with_name('history.py')]
    source_files += list(Path(__file__).parents[1].joinpath('services').glob('*.py'))
    analyzer_version = digest([p.read_text(encoding='utf-8') for p in sorted(source_files)])
    canonical_strings = getattr(repo, 'canonical_strings', None) or getattr(repo, 'strings', {}) or {}
    property_groups_version = digest(property_groups)
    canon_strings_version = digest([canonical_strings])
    getter = getattr(repo, 'get_excel_table', None)
    fallback_tables = {
        name: rows
        for name in PRESENTATION_FALLBACK_TABLES
        if callable(getter) and (rows := getter(name))
    }
    presentation_fallback_version = digest(fallback_tables)
    canon_translator = WikiTranslator('enUS', repo=repo)

    analyzed_by_sha = {}
    recent_tables = {}
    for sha in order:
        if sha not in requests:
            continue
        identities = sorted(requests[sha])
        cache_key = digest([
            'structural-v1', sha, identities, analyzer_version, canon_strings_version,
            property_groups_version, presentation_fallback_version, collector.config,
        ])
        def build():
            tables = {}
            for line in collector.git('ls-tree', '-r', sha, '--', collector.excel_path).splitlines():
                name = Path(line.split('\t', 1)[1]).stem
                if name in PRESENTATION_TABLES:
                    blob = line.split()[2]
                    tables[name] = load_recent_table(collector, recent_tables, name, blob)
            for fb_name, fb_rows in fallback_tables.items():
                if fb_name not in tables:
                    tables[fb_name] = fb_rows
            services = _revision_services(tables, canonical_strings, property_groups, 'enUS', canonical_strings)
            matches = defaultdict(list)
            for table, (family, key) in PRIMARY.items():
                for row_key, row in disambiguated_table_keys(table, tables.get(table, []), key):
                    if row.get(key) and row_key and row_key.lower() not in ('expansion', 'null'):
                        matches[collector.canonical(f'{family}:{row_key}')].append((table, row))
            return {identity: _analyze_revision(matches[identity], identity, lambda: services, t=canon_translator.t) for identity in identities}
        try:
            analyzed_by_sha[sha] = collector.cached(f'structural-{cache_key}.json', build)
        except (ValueError, UnicodeError) as exc:
            analyzed_by_sha[sha] = {
                identity: {
                    'status': 'unavailable',
                    'reason_key': 'history.reason.reconstruct_failed',
                    'reason_fallback': 'Stats cannot be reconstructed for this revision: {error}',
                    'reason_kwargs': {'error': str(exc)},
                    'reason': str(exc),
                }
                for identity in identities
            }

    points_by_identity = {}
    for identity, (_, family, _) in targets.items():
        chronological = [sha for sha in reversed(order) if sha in revisions[identity]]
        points = []
        prev_available = None
        prev_available_sha = None
        for sha in chronological:
            result = analyzed_by_sha.get(sha, {}).get(identity, {
                'status': 'unavailable',
                'reason_key': 'history.reason.not_analyzed',
                'reason_fallback': 'This revision was not analyzed.',
                'reason': canon_translator.t('history.reason.not_analyzed'),
            })
            comparison = None
            base_comparison = None
            availability = []
            is_first = False
            this_date = revisions[identity][sha].get('date', '')
            prev_date = ''
            prev_entry = None
            prev_source_row = None
            entry = None
            source_row = None
            if result['status'] == 'available':
                entry = result['entry']
                source_row = result.get('source_row', {})
                if prev_available is None:
                    is_first = True
                    comparison = compare_entries(entry, {}, family, t=canon_translator.t)
                else:
                    prev_entry = prev_available['entry']
                    prev_source_row = prev_available.get('source_row', {})
                    prev_date = revisions[identity][prev_available_sha].get('date', '')
                    comparison = compare_entries(entry, prev_entry, family, t=canon_translator.t)
                    if entry.get('history_base') and prev_entry.get('history_base'):
                        base_comparison = base_item_comparison_context(entry['history_base'], prev_entry['history_base'])
                    availability = availability_rows(source_row, prev_source_row, current_present=True, baseline_present=True, t=canon_translator.t)
                    if not comparison_has_changes(comparison, base_comparison, availability):
                        continue
                prev_available = result
                prev_available_sha = sha
            elif result['status'] == 'absent':
                prev_available = None
                prev_available_sha = None

            points.append({
                'meta': dict(revisions[identity][sha]),
                'status': result['status'],
                'reason_key': result.get('reason_key', ''),
                'reason_fallback': result.get('reason_fallback', ''),
                'reason_kwargs': result.get('reason_kwargs') or {},
                'reason': result.get('reason'),
                'is_first': is_first,
                'this_date': this_date,
                'prev_date': prev_date,
                'family': family,
                'entry': entry,
                'prev_entry': prev_entry,
                'source_row': source_row,
                'prev_source_row': prev_source_row,
                'has_base_comp': bool(base_comparison),
            })
        points_by_identity[identity] = points

    return {
        'property_groups': property_groups,
        'points': points_by_identity,
    }


def _re_resolve_prop_list(props, resolver, t):
    if resolver is None:
        return [dict(prop) for prop in props]
    # Re-resolve grouped segments via resolve_property_sequence so split min/max/len
    # modifiers collapse identically to ItemAnalyzerService, while preserving shared-*
    # bonuses and shared_kind entries.
    out: List[Any] = [None] * len(props)
    batch_indices = []
    batch_tuples = []
    for idx, prop in enumerate(props):
        raw_code = str(prop.get('raw_code') or prop.get('code') or '').strip()
        if not raw_code or raw_code.startswith('shared-'):
            out[idx] = dict(prop)
            continue
        param = str(prop.get('param', '') or '')
        min_v = str(prop.get('min_val', '') or '')
        max_v = str(prop.get('max_val', '') or '')
        if prop.get('shared_kind'):
            fresh = resolver.resolve_property(raw_code, param, min_v, max_v)
            out[idx] = dict(
                fresh,
                code=prop['code'],
                raw_code=raw_code,
                shared_kind=prop['shared_kind'],
                shared_count=prop.get('shared_count', 0),
                resolved_text=_format_shared_bonus_text(
                    prop['shared_kind'], int(prop.get('shared_count', 0)), fresh.get('resolved_text', ''), t=t
                ),
            )
            continue
        batch_indices.append(idx)
        batch_tuples.append((raw_code, param, min_v, max_v))
    if batch_tuples:
        resolved = resolve_property_sequence(resolver, batch_tuples)
        if len(resolved) == len(batch_indices):
            for idx, fresh in zip(batch_indices, resolved):
                out[idx] = dict(fresh)
        else:
            final_out: List[Dict[str, Any]] = []
            inserted = False
            batch_set = set(batch_indices)
            for idx, item in enumerate(out):
                if idx in batch_set:
                    if not inserted:
                        final_out.extend(dict(p) for p in resolved)
                        inserted = True
                elif item is not None:
                    final_out.append(item)
            return final_out
    return [item for item in out if item is not None]


def _localize_base_hist_entry(entry, repo, resolver):
    if not entry:
        return entry
    loc = dict(entry)
    type_codes = list(loc.get('type_codes') or ())
    if '_raw_auto_prefix_mod_groups' in loc and resolver is not None:
        loc['auto_prefix_summary'] = _collapse_base_mod_groups(loc['_raw_auto_prefix_mod_groups'], resolver)
    if '_raw_quality_bonus_mod_groups' in loc and resolver is not None:
        loc['quality_bonus_summary'] = _collapse_base_mod_groups(loc['_raw_quality_bonus_mod_groups'], resolver)
    if 'blun' in type_codes and resolver is not None:
        res = resolver.resolve_property('dmg-undead', '', '50', '50')
        candidate = str(res.get('resolved_text', '') or '').strip()
        if candidate and not candidate.startswith('Unknown property'):
            loc['inherent_stats'] = [candidate]
        else:
            mod_str = resolve_localized_string(repo, 'ModStr4f')
            if mod_str:
                loc['inherent_stats'] = [mod_str.replace('%+d', '+50').replace('%d', '50').replace('%%', '%')]
    return loc


def _localize_history_entry(entry, family, repo, resolver, t, memo, taxonomy=None):
    if not entry:
        return entry
    eid = id(entry)
    if eid in memo:
        return memo[eid]

    loc = dict(entry)
    meta = entry.get('_hist_loc') or {}
    table = meta.get('table', '')

    if 'properties' in loc:
        loc['properties'] = _re_resolve_prop_list(loc['properties'], resolver, t)

    if loc.get('partial_set_properties'):
        new_partials = []
        for p_entry in loc['partial_set_properties']:
            pe = dict(p_entry)
            pid = str(pe.get('partner_id') or '').strip()
            if pid and repo is not None:
                loc_partner = resolve_localized_string(repo, pid) or repo.get_string(pid)
                if loc_partner:
                    pe['partner_name'] = loc_partner
            pe['properties'] = _re_resolve_prop_list(pe.get('properties') or [], resolver, t)
            new_partials.append(pe)
        loc['partial_set_properties'] = new_partials

    if table in ('uniqueitems', 'setitems'):
        base_code = meta.get('base_code', '')
        base_key = meta.get('base_key', '')
        if base_key:
            loc['base_item'] = repo.get_string(base_key) or base_code
        type_key = meta.get('type_key', '')
        type_code = meta.get('type_code', '')
        if type_code and taxonomy is not None:
            loc['item_type'] = taxonomy.label(type_code) or resolve_localized_string(repo, type_key) or type_key or type_code
        elif type_key:
            loc['item_type'] = resolve_localized_string(repo, type_key) or type_key or type_code
        if table == 'setitems':
            set_key = meta.get('set_key', '')
            if set_key:
                loc['set_name'] = resolve_localized_string(repo, set_key) or set_key
    elif table == 'runes':
        slot_labels = socket_slot_labels(repo)
        loc['runes'] = [
            repo.get_string(f"{r_code}L") or repo.get_string(r_key) or r_code
            for r_code, r_key in meta.get('rune_items', ())
        ]
        loc['base_items'] = [
            (taxonomy.label(b_code) if taxonomy is not None and b_code else '')
            or resolve_localized_string(repo, t_key)
            or t_key
            or b_code
            for b_code, t_key in meta.get('base_type_items', ())
        ]
        new_rp = []
        rp_codes = meta.get('rp_codes') or []
        for idx, rp in enumerate(loc.get('rune_properties') or []):
            rp_copy = dict(rp)
            rp_copy['properties'] = _re_resolve_prop_list(rp.get('properties', []), resolver, t)
            r_code, r_key = rp_codes[idx] if idx < len(rp_codes) else ('', '')
            if r_code:
                rp_copy['rune'] = repo.get_string(f"{r_code}L") or (repo.get_string(r_key) if r_key else '') or r_code
            if 'slot_label' in rp_copy and rp_copy.get('socket_group') in slot_labels:
                rp_copy['slot_label'] = slot_labels[rp_copy['socket_group']]
            new_rp.append(rp_copy)
        loc['rune_properties'] = new_rp
    elif table == 'misc':
        slot_labels = socket_slot_labels(repo)
        loc['socket_slot_labels'] = slot_labels
        raw_slot_mods = meta.get('raw_slot_mods') or {}
        if raw_slot_mods and resolver is not None:
            effects_by_slot = {}
            effects = {}
            for slot_key, raw_props in raw_slot_mods.items():
                slot_texts = [
                    dto['resolved_text']
                    for dto in resolve_property_sequence(resolver, [tuple(p) for p in raw_props])
                    if dto.get('resolved_text')
                ]
                if slot_texts:
                    effects_by_slot[slot_key] = slot_texts
                    effects[slot_labels[slot_key]] = slot_texts
            loc['socket_effects_by_slot'] = effects_by_slot
            loc['socket_effects'] = effects

    if loc.get('history_base'):
        loc['history_base'] = _localize_base_hist_entry(loc['history_base'], repo, resolver)
    elif family == 'base':
        loc = _localize_base_hist_entry(loc, repo, resolver)

    memo[eid] = loc
    return loc


def _direct_revision_slots(comparison, base_comparison, availability, reason, is_first, this_date, prev_date, new_label, translator):
    slots = []
    t = translator.t
    t_stat = translator.stat_label
    if reason:
        slots.append((['text', 'rev.reason'], f"{reason} {t('history.no_current_substituted', new_label=new_label)}"))
    if comparison:
        if not is_first:
            slots.append((['text', 'rev.prev_date'], t('history.previous_revision', date=prev_date)))
        slots.append((['text', 'rev.this_date'], t('history.at_date', new_label=new_label, date=this_date)))
        for group in ('stat_rows', 'property_rows'):
            rows = comparison.get(group) or []
            if group == 'property_rows' and rows:
                slots.append((['text', 'rev.sep', group], t('common.properties')))
            for idx, row in enumerate(rows):
                if row.get('status') == 'separator':
                    slots.append((['text', 'rev.row', group, idx, 'sep'], t('runewords.properties_from_runes')))
                else:
                    label = t_stat(row)
                    slots.append((['html', 'rev.row', group, idx, 'old'], str(comparison_cell_content(label, row.get('old', ''), row.get('new', ''), 'old', status=row.get('status', '')))))
                    slots.append((['html', 'rev.row', group, idx, 'new'], str(comparison_cell_content(label, row.get('new', ''), row.get('old', ''), 'new', status=row.get('status', '')))))
    if base_comparison:
        slots.append((['text', 'rev.base.sep'], t('common.base_stats_lower')))
        slots.append((['text', 'rev.base.help'], t('history.base_stats_help')))
        for idx, row in enumerate(base_comparison.get('stat_rows') or []):
            label = t_stat(row)
            slots.append((['html', 'rev.base.row', idx, 'old'], str(comparison_cell_content(label, row.get('old', ''), row.get('new', ''), 'old', always_label=True, status=row.get('status', '')))))
            slots.append((['html', 'rev.base.row', idx, 'new'], str(comparison_cell_content(label, row.get('new', ''), row.get('old', ''), 'new', always_label=True, status=row.get('status', '')))))
    if availability:
        slots.append((['text', 'rev.avail.sep'], t('history.availability')))
        slots.append((['text', 'rev.avail.help'], t('history.availability_help')))
        slots.append((['text', 'rev.avail.prev'], t('history.previous_revision', date=prev_date)))
        slots.append((['text', 'rev.avail.this'], t('history.at_date', new_label=new_label, date=this_date)))
        for idx, row in enumerate(availability):
            slots.append((['html', 'rev.avail.row', idx, 'old'], str(comparison_cell_content(row.get('label', ''), row.get('old', ''), row.get('new', ''), 'old', always_label=True, status=row.get('status', '')))))
            slots.append((['html', 'rev.avail.row', idx, 'new'], str(comparison_cell_content(row.get('label', ''), row.get('new', ''), row.get('old', ''), 'new', always_label=True, status=row.get('status', '')))))
    return slots


def project_history_revisions(
    analyzed,
    targets,
    repo,
    old_label,
    new_label="BKDiablo",
    *,
    revision_slots=None,
    translator=None,
    resolver=None,
):
    """Project canonical analyzed revision history onto any locale without re-analyzing git."""
    if not analyzed or not targets:
        return {}

    locale = str(getattr(repo, 'locale', None) or 'enUS').strip() or 'enUS'
    translator = translator or WikiTranslator(locale, repo=repo)
    if resolver is None and analyzed.get('property_groups') is not None:
        resolver = PropertyResolverService(repo, analyzed['property_groups'])
    renderer = WikiRenderer(environment_type=Environment) if revision_slots == 'primary' else (
        None if revision_slots == 'secondary' else WikiRenderer()
    )

    loc_memo: Dict[int, Dict[str, Any]] = {}
    taxonomy = ItemTypeTaxonomy(repo) if repo is not None else None
    points_map = analyzed.get('points', {})
    rendered = {}

    for identity, (_, family, _) in targets.items():
        points = []
        for pt in points_map.get(identity, []):
            reason = None
            if pt.get('reason_key'):
                reason = translator.t(pt['reason_key'], **(pt.get('reason_kwargs') or {}))
            elif pt.get('reason') is not None:
                reason = pt['reason']

            comparison = None
            base_comparison = None
            availability = []
            if pt['status'] == 'available' and pt.get('entry') is not None:
                cur_loc = _localize_history_entry(pt['entry'], family, repo, resolver, translator.t, loc_memo, taxonomy=taxonomy)
                prev_loc = _localize_history_entry(pt['prev_entry'], family, repo, resolver, translator.t, loc_memo, taxonomy=taxonomy) if pt.get('prev_entry') else {}
                comparison = compare_entries(cur_loc, prev_loc, family, t=translator.t)
                if pt.get('has_base_comp') and cur_loc.get('history_base') and prev_loc.get('history_base'):
                    base_comparison = base_item_comparison_context(cur_loc['history_base'], prev_loc['history_base'])
                if not pt['is_first']:
                    availability = availability_rows(
                        pt.get('source_row') or {},
                        pt.get('prev_source_row') or {},
                        current_present=True,
                        baseline_present=True,
                        t=translator.t,
                    )

            point = dict(pt['meta'])
            if revision_slots == 'primary':
                slots = LocaleSlots(primary=True)
                point['html'] = renderer.render(
                    'history_revision.html',
                    comparison=comparison,
                    base_comparison=base_comparison,
                    availability=availability,
                    reason=reason,
                    is_first=pt['is_first'],
                    this_date=pt['this_date'],
                    prev_date=pt['prev_date'],
                    t=translator.t,
                    t_stat=translator.stat_label,
                    new_label=new_label,
                    locale=locale,
                    locale_slot=slots,
                )
                point['slots'] = [[list(k), v] for k, v in slots.values.items()]
            elif revision_slots == 'secondary':
                point['html'] = ''
                point['slots'] = _direct_revision_slots(
                    comparison,
                    base_comparison,
                    availability,
                    reason,
                    pt['is_first'],
                    pt['this_date'],
                    pt['prev_date'],
                    new_label,
                    translator,
                )
            else:
                point['html'] = renderer.render(
                    'history_revision.html',
                    comparison=comparison,
                    base_comparison=base_comparison,
                    availability=availability,
                    reason=reason,
                    is_first=pt['is_first'],
                    this_date=pt['this_date'],
                    prev_date=pt['prev_date'],
                    t=translator.t,
                    t_stat=translator.stat_label,
                    new_label=new_label,
                    locale=locale,
                )
            point['status'] = pt['status']
            points.append(point)
        rendered[identity] = points
    return rendered


def collect_revision_targets(collector, artifact, items, bases, misc_groups):
    """Build target revision descriptors from analyzed items, bases, and misc entries."""
    if not artifact.get('items'):
        return {}
    targets = {}
    aliases = collector.config.get('aliases')
    for family, entries in items.items():
        for entry in entries:
            record = entry['history']
            if record.get('events'):
                targets[record['id']] = (record, family, item_title(entry, family))
    for group in bases:
        for entry in group['members']:
            record = item_history(artifact, 'base', entry, aliases)
            if record.get('events'):
                targets[record['id']] = (record, 'base', entry['name'])
    for group in misc_groups:
        for entry in group['members']:
            record = entry.get('history') or item_history(artifact, 'base', entry, aliases)
            if record.get('events'):
                targets[record['id']] = (record, 'misc', entry['name'])
    return targets


def write_history_comparisons(collector, artifact, repo, items, bases, misc_groups, writer, old_label, new_label="BKDiablo", shared=None, revision_slots=None):
    if not artifact.get('items'):
        return
    targets = collect_revision_targets(collector, artifact, items, bases, misc_groups)
    locale = str(getattr(repo, 'locale', None) or 'enUS').strip() or 'enUS'
    locale_slug = slugify(locale) or 'enus'
    if shared is None:
        analyzed = analyze_history_revisions(collector, artifact, repo, targets, new_label)
    else:
        selection = frozenset((identity, family) for identity, (_, family, _) in targets.items())
        key = (artifact['source_revision'], new_label, selection)
        if key not in shared:
            shared[key] = analyze_history_revisions(collector, artifact, repo, targets, new_label)
        analyzed = shared[key]

    rendered = project_history_revisions(
        analyzed,
        targets,
        repo,
        old_label,
        new_label=new_label,
        revision_slots=revision_slots,
    )
    for identity, (record, family, title) in targets.items():
        path = f'data/item-revisions/{locale_slug}/{digest(identity)[:24]}.json'
        record['revisions_path'] = path
        writer.write_text(path, json.dumps(dict(title=title, family=family, old_label=old_label,
            revisions=rendered[identity]), ensure_ascii=False))

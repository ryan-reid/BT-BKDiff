"""Render historical data through today's analyzers, with no gameplay fallback."""
from collections import defaultdict
from pathlib import Path
import json
import os

from jinja2 import Environment

from d2lib.repository import D2Repository
from d2lib.services.items import ItemAnalyzerService, BaseItemAnalyzerService
from d2lib.services.misc import MiscAnalyzerService
from d2lib.services.resolver import PropertyResolverService, collapse_raw_properties, load_property_groups
from d2lib.utils import slugify
from d2lib.wiki.comparison import item_comparison_context, base_item_comparison_context, gem_rune_comparison_context, runeword_compare_rows
from d2lib.wiki.history import PRIMARY, TABLES, Snapshot, digest, item_history, load_recent_table, disambiguated_table_keys
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.item_helpers import item_title
from d2lib.wiki.locale_slots import LocaleSlotEnvironment, LocaleSlots
from d2lib.wiki.renderers import WikiRenderer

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
            if kind == 'pieces':
                text = (
                    t('history.shared_set_bonus_pieces', count=count, text=prop['resolved_text'])
                    if t is not None
                    else f'Shared set bonus ({count} pieces): {prop["resolved_text"]}'
                )
            else:
                text = (
                    t('history.shared_set_bonus_full', text=prop['resolved_text'])
                    if t is not None
                    else f'Shared set bonus (full set): {prop["resolved_text"]}'
                )
            props.append(dict(prop, code=f'shared-{slot_key}', resolved_text=text))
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


def _analyze_revision(matches, identity, get_services, t=None):
    def tr(key, fallback, **kwargs):
        return t(key, **kwargs) if t is not None else (fallback.format(**kwargs) if kwargs else fallback)

    if not matches:
        return {'status': 'absent', 'reason': tr('history.reason.absent', 'This item is not present in this source revision.')}
    if len(matches) != 1:
        return {'status': 'unavailable', 'reason': tr('history.reason.duplicate', 'This revision contains duplicate item identities.')}
    table, row = matches[0]
    try:
        service, base_service, misc_service = get_services()
        if table == 'misc':
            entry = misc_service.analyze_row(row)
            if entry is None:
                return {'status': 'unavailable', 'reason': tr('history.reason.misc_unsurfaced', 'This misc item is not surfaced in the comparison.')}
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
        return {'status': 'available', 'entry': entry, 'source_row': row}
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        return {'status': 'unavailable', 'reason': tr('history.reason.reconstruct_failed', 'Stats cannot be reconstructed for this revision: {error}', error=exc)}


def write_history_comparisons(collector, artifact, repo, items, bases, misc_groups, writer, old_label, new_label="BKDiablo", shared=None, revision_slots=None):
    if not artifact.get('items'):
        return
    targets = {}
    for family, entries in items.items():
        for entry in entries:
            record = entry['history']
            if record.get('events'):
                targets[record['id']] = (record, family, item_title(entry, family))
    for group in bases:
        for entry in group['members']:
            record = item_history(artifact, 'base', entry, collector.config.get('aliases'))
            if record.get('events'):
                targets[record['id']] = (record, 'base', entry['name'])
    for group in misc_groups:
        for entry in group['members']:
            record = entry.get('history') or item_history(artifact, 'base', entry, collector.config.get('aliases'))
            if record.get('events'):
                targets[record['id']] = (record, 'misc', entry['name'])

    locale = str(getattr(repo, 'locale', None) or 'enUS').strip() or 'enUS'
    locale_slug = slugify(locale) or 'enus'
    if shared is None:
        rendered = _render_revisions(collector, artifact, repo, targets, locale, locale_slug, new_label, revision_slots=revision_slots)
    else:
        # The Retail and BT pages show the same sequence of BK revisions.
        selection = frozenset((identity, family) for identity, (_, family, _) in targets.items())
        key = (id(repo), artifact['source_revision'], new_label, selection, revision_slots)
        if key not in shared:
            shared[key] = _render_revisions(collector, artifact, repo, targets, locale, locale_slug, new_label, revision_slots=revision_slots)
        rendered = shared[key]

    for identity, (record, family, title) in targets.items():
        path = f'data/item-revisions/{locale_slug}/{digest(identity)[:24]}.json'
        record['revisions_path'] = path
        writer.write_text(path, json.dumps(dict(title=title, family=family, old_label=old_label,
            revisions=rendered[identity]), ensure_ascii=False))


def _render_revisions(collector, artifact, repo, targets, locale, locale_slug, new_label, revision_slots=None):
    property_groups = load_property_groups(repo)
    # Coalesce change and coverage gap events that share a commit.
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
        # Commit traversal order, not committer timestamps (which can move backwards).
        revisions[identity] = by_commit
        for sha in by_commit:
            requests[sha].add(identity)

    order = collector.git('rev-list', '--first-parent', artifact['source_revision']).splitlines()
    source_files = [Path(__file__), Path(__file__).with_name('history.py')]
    source_files += list(Path(__file__).parents[1].joinpath('services').glob('*.py'))
    analyzer_version = digest([p.read_text(encoding='utf-8') for p in sorted(source_files)])
    canonical_strings = getattr(repo, 'canonical_strings', None) or {}
    property_groups_version = digest(property_groups)
    strings_version = digest([locale, repo.strings, canonical_strings])
    getter = getattr(repo, 'get_excel_table', None)
    fallback_tables = {
        name: rows
        for name in PRESENTATION_FALLBACK_TABLES
        if callable(getter) and (rows := getter(name))
    }
    presentation_fallback_version = digest(fallback_tables)
    rendered = defaultdict(list)
    if revision_slots == 'primary':
        renderer = WikiRenderer(environment_type=Environment)
    elif revision_slots == 'secondary':
        renderer = WikiRenderer(environment_type=LocaleSlotEnvironment)
    else:
        renderer = WikiRenderer()
    translator = WikiTranslator(locale, repo=repo)
    # Analyze every requested commit first so consecutive revisions can be diffed.
    analyzed_by_sha = {}
    # Adjacent commits generally reference the same table blobs. Retain one
    # decoded version of each table while walking the history.
    recent_tables = {}
    for sha in order:
        if sha not in requests:
            continue
        identities = sorted(requests[sha])
        cache_key = digest([
            sha, identities, analyzer_version, strings_version,
            property_groups_version, presentation_fallback_version, locale, collector.config,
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
            services = _revision_services(tables, repo.strings, property_groups, locale, canonical_strings)
            matches = defaultdict(list)
            for table, (family, key) in PRIMARY.items():
                for row_key, row in disambiguated_table_keys(table, tables.get(table, []), key):
                    if row.get(key) and row_key and row_key.lower() not in ('expansion', 'null'):
                        matches[collector.canonical(f'{family}:{row_key}')].append((table, row))
            return {identity: _analyze_revision(matches[identity], identity, lambda: services, t=translator.t) for identity in identities}
        try:
            analyzed_by_sha[sha] = collector.cached(f'presentation-{locale_slug}-{cache_key}.json', build)
        except (ValueError, UnicodeError) as exc:
            analyzed_by_sha[sha] = {identity: {'status': 'unavailable', 'reason': str(exc)} for identity in identities}

    for identity, (_, family, _) in targets.items():
        # `order` is newest → oldest; walk it backwards to get oldest → newest.
        chronological = [sha for sha in reversed(order) if sha in revisions[identity]]
        points = []
        prev_available = None
        prev_available_sha = None
        for sha in chronological:
            result = analyzed_by_sha.get(sha, {}).get(identity, {'status': 'unavailable', 'reason': translator.t('history.reason.not_analyzed')})
            comparison = None
            base_comparison = None
            availability = []
            is_first = False
            this_date = revisions[identity][sha].get('date', '')
            prev_date = ''
            if result['status'] == 'available':
                entry = result['entry']
                if prev_available is None:
                    is_first = True
                    comparison = compare_entries(entry, {}, family, t=translator.t)
                else:
                    prev_entry = prev_available['entry']
                    prev_date = revisions[identity][prev_available_sha].get('date', '')
                    comparison = compare_entries(entry, prev_entry, family, t=translator.t)
                    if entry.get('history_base') and prev_entry.get('history_base'):
                        base_comparison = base_item_comparison_context(entry['history_base'], prev_entry['history_base'])
                    availability = availability_rows(result['source_row'], prev_available['source_row'], current_present=True, baseline_present=True, t=translator.t)
                    if not comparison_has_changes(comparison, base_comparison, availability):
                        continue
                prev_available = result
                prev_available_sha = sha
            elif result['status'] == 'absent':
                prev_available = None
                prev_available_sha = None
            point = dict(revisions[identity][sha])
            if revision_slots in ('primary', 'secondary'):
                slots = LocaleSlots(primary=(revision_slots == 'primary'))
                rendered_html = renderer.render('history_revision.html', comparison=comparison,
                    base_comparison=base_comparison, availability=availability,
                    reason=result.get('reason'), is_first=is_first, this_date=this_date, prev_date=prev_date,
                    t=translator.t, t_stat=translator.stat_label, new_label=new_label, locale=locale,
                    locale_slot=slots)
                point['html'] = rendered_html if revision_slots == 'primary' else ''
                point['slots'] = [[list(k), v] for k, v in slots.values.items()]
            else:
                point['html'] = renderer.render('history_revision.html', comparison=comparison,
                    base_comparison=base_comparison, availability=availability,
                    reason=result.get('reason'), is_first=is_first, this_date=this_date, prev_date=prev_date,
                    t=translator.t, t_stat=translator.stat_label, new_label=new_label, locale=locale)
            point['status'] = result['status']
            points.append(point)
        rendered[identity] = points  # oldest → newest

    return rendered

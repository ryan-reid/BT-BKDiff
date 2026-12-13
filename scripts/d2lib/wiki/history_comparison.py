"""Render historical data through today's analyzers, with no gameplay fallback."""
from collections import defaultdict
from pathlib import Path
import json
import os

from d2lib.data.history import (
    HistoricalRepository,
    PRESENTATION_FALLBACK_TABLES,
    PRESENTATION_TABLES,
    load_presentation_fallback_tables,
)
from d2lib.domain.history import (
    build_availability_diff,
    collect_shared_set_bonus_specs,
    comparison_has_changes,
    digest,
)
from d2lib.services.items import ItemAnalyzerService, BaseItemAnalyzerService
from d2lib.services.misc import MiscAnalyzerService
from d2lib.services.resolver import PropertyResolverService, load_property_groups
from d2lib.utils import slugify
from d2lib.wiki.comparison import item_comparison_context, base_item_comparison_context, gem_rune_comparison_context, runeword_compare_rows
from d2lib.wiki.history import PRIMARY, TABLES, Snapshot, item_history, load_recent_table, disambiguated_table_keys
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.item_helpers import item_title
from d2lib.wiki.renderers import WikiRenderer


def with_shared_set_bonuses(entry, sets, resolver, t=None):
    """Keep shared bonuses visible when they are the reason for a revision."""
    props = list(entry.get('properties', []))
    for spec in collect_shared_set_bonus_specs(entry, sets):
        prop = resolver.resolve_property(spec['code'], spec['param'], spec['min_val'], spec['max_val'])
        if spec['kind'] == 'pieces':
            text = (
                t('history.shared_set_bonus_pieces', count=spec['count'], text=prop['resolved_text'])
                if t is not None
                else f'Shared set bonus ({spec["count"]} pieces): {prop["resolved_text"]}'
            )
        else:
            text = (
                t('history.shared_set_bonus_full', text=prop['resolved_text'])
                if t is not None
                else f'Shared set bonus (full set): {prop["resolved_text"]}'
            )
        props.append(dict(prop, code=f"shared-{spec['slot_key']}", resolved_text=text))
    return dict(entry, properties=props)


def availability_rows(current, baseline, current_present=True, baseline_present=True, t=None):
    def tr(key, fallback):
        return t(key) if t is not None else fallback

    yes_label = tr('common.yes', 'Yes')
    no_label = tr('common.no', 'No')
    not_specified_label = tr('history.avail.not_specified', 'Not specified')
    present_label = tr('history.avail.present', 'Present')
    not_present_label = tr('history.avail.not_present', 'Not present')

    def _format(kind, raw):
        if kind == 'present':
            return present_label
        if kind == 'not_present':
            return not_present_label
        if kind == 'missing':
            return '—'
        if kind == 'unspecified':
            return not_specified_label
        if kind == 'bool_yes':
            return yes_label
        if kind == 'bool_no':
            return no_label
        return raw

    return [
        {
            'label': tr(row['i18n_key'], row['fallback_label']),
            'old': _format(row['old_kind'], row['old_raw']),
            'new': _format(row['new_kind'], row['new_raw']),
            'status': row['status'],
        }
        for row in build_availability_diff(
            current,
            baseline,
            current_present=current_present,
            baseline_present=baseline_present,
        )
    ]


def compare_entries(entry, old_entry, family, t=None):
    if family == 'misc':
        return gem_rune_comparison_context(entry, old_entry)
    if family == 'base':
        return base_item_comparison_context(entry, old_entry)
    comparison = item_comparison_context(entry, family, old_entry, t=t)
    if family == 'runeword':
        comparison['property_rows'] = runeword_compare_rows(entry, old_entry, t=t)
    return comparison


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


def write_history_comparisons(collector, artifact, repo, items, bases, misc_groups, writer, old_label, new_label="BKDiablo", shared=None):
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
        rendered = _render_revisions(collector, artifact, repo, targets, locale, locale_slug, new_label)
    else:
        # The Retail and BT pages show the same sequence of BK revisions.
        selection = frozenset((identity, family) for identity, (_, family, _) in targets.items())
        key = (id(repo), artifact['source_revision'], new_label, selection)
        if key not in shared:
            shared[key] = _render_revisions(collector, artifact, repo, targets, locale, locale_slug, new_label)
        rendered = shared[key]

    for identity, (record, family, title) in targets.items():
        path = f'data/item-revisions/{locale_slug}/{digest(identity)[:24]}.json'
        record['revisions_path'] = path
        writer.write_text(path, json.dumps(dict(title=title, family=family, old_label=old_label,
            revisions=rendered[identity]), ensure_ascii=False))


def _render_revisions(collector, artifact, repo, targets, locale, locale_slug, new_label):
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
    getter = load_presentation_fallback_tables
    fallback_tables = getter(repo)
    presentation_fallback_version = digest(fallback_tables)
    rendered = defaultdict(list)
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
            point['html'] = renderer.render('history_revision.html', comparison=comparison,
                base_comparison=base_comparison, availability=availability,
                reason=result.get('reason'), is_first=is_first, this_date=this_date, prev_date=prev_date,
                t=translator.t, t_stat=translator.stat_label, new_label=new_label, locale=locale)
            point['status'] = result['status']
            points.append(point)
        rendered[identity] = points  # oldest → newest

    return rendered

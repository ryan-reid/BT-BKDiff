const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const REPO_ROOT = path.resolve(__dirname, '..');
const COMMON_JS = fs.readFileSync(path.join(REPO_ROOT, 'scripts/d2lib/wiki_assets/common.js'), 'utf8');
const HISTORY_JS = fs.readFileSync(path.join(REPO_ROOT, 'scripts/d2lib/wiki_assets/history.js'), 'utf8');

test('history.js renders structured v2 revisions with escaping, availability, base stats, and live locale swaps', async () => {
  const heading = { textContent: '' };
  const select = {
    options: [],
    value: '0',
    disabled: false,
    listeners: {},
    replaceChildren() { this.options = []; },
    append(opt) { this.options.push(opt); },
    addEventListener(event, fn) { this.listeners[event] = fn; },
  };
  const content = { innerHTML: '', textContent: '' };
  const meta = {
    nodes: [],
    replaceChildren() { this.nodes = []; },
    append(...items) { this.nodes.push(...items); },
  };
  const prevBtn = { disabled: false, addEventListener() {} };
  const nextBtn = { disabled: false, addEventListener() {} };
  const dialogSelectors = {
    '#item-revision-select': select,
    '#item-revision-content': content,
    '#item-revision-meta': meta,
    '#item-revision-prev': prevBtn,
    '#item-revision-next': nextBtn,
    '[data-close-revisions]': { addEventListener() {} },
    'h2': heading,
  };
  const dialog = {
    open: false,
    showModal() { this.open = true; },
    close() { this.open = false; },
    querySelector: (sel) => dialogSelectors[sel] || null,
    addEventListener() {},
  };

  let activeLocale = 'enUS';
  const uiCatalog = {
    enUS: {
      'stat.base_item': 'Base Item',
      'common.properties': 'Properties',
      'runewords.properties_from_runes': 'Properties from Runes',
      'common.base_stats_lower': 'Base stats',
      'history.base_stats_help': 'Base help',
      'history.availability': 'Availability',
      'history.availability_help': 'Avail help',
      'history.previous_revision': 'Previous Revision · {date}',
      'history.at_date': '{new_label} At · {date}',
      'history.no_current_substituted': 'No current {new_label} stats have been substituted.',
      'history.reason.absent': 'Not present in revision.',
      'history.avail.source_record': 'Source record',
      'history.avail.enabled': 'Enabled',
      'history.avail.present': 'Present',
      'history.avail.not_present': 'Not present',
      'history.avail.not_specified': 'Not specified',
      'common.yes': 'Yes',
      'common.no': 'No',
      'history.event.changed': 'Updated',
      'history.event.added': 'Added',
    },
    koKR: {
      'stat.base_item': '기본 아이템',
      'common.properties': '속성',
      'runewords.properties_from_runes': '룬 속성',
      'common.base_stats_lower': '기본 능력치',
      'history.base_stats_help': '기본 도움말',
      'history.availability': '사용 가능 여부',
      'history.availability_help': '드롭 도움말',
      'history.previous_revision': '이전 리비전 · {date}',
      'history.at_date': '{new_label} · {date}',
      'history.no_current_substituted': '현재 {new_label} 능력치 미적용.',
      'history.reason.absent': '리비전에 없음.',
      'history.avail.source_record': '원본 레코드',
      'history.avail.enabled': '활성화',
      'history.avail.present': '존재',
      'history.avail.not_present': '없음',
      'history.avail.not_specified': '미지정',
      'common.yes': '예',
      'common.no': '아니오',
      'history.event.changed': '변경됨',
      'history.event.added': '추가됨',
    },
  };
  const fetched = [];
  const docListeners = {};
  const payload = {
    schema_version: 2,
    id: 'unique:Test',
    family: 'unique',
    title_key: 'hist:title',
    title: 'Test <script>bad</script>',
    new_label: 'BKDiablo',
    revisions: [
      {
        commit: 'aaa111',
        short_commit: 'aaa111',
        date: '2026-01-01',
        prev_date: '',
        url: 'https://example.test/aaa111',
        release: 'v1',
        kinds: ['added'],
        status: 'absent',
        is_first: true,
        reason_key: 'history.reason.absent',
        reason_args: {},
        comparison: null,
        base_comparison: null,
        availability: [],
      },
      {
        commit: 'bbb222',
        short_commit: 'bbb222',
        date: '2026-02-01',
        prev_date: '2026-01-01',
        url: 'https://example.test/bbb222',
        release: 'v2',
        kinds: ['changed'],
        status: 'available',
        is_first: false,
        reason_key: null,
        reason_args: {},
        comparison: {
          stat_rows: [
            {
              key: 'base_item',
              label: 'Base Item',
              old_key: 'hist:base',
              old: 'Shako',
              new_key: 'hist:base',
              new: 'Shako',
              status: 'same',
            },
          ],
          property_rows: [
            {
              label: '',
              old_key: 'hist:prop_old',
              old: '+10 to <script>Strength</script>',
              new_key: 'hist:prop_new',
              new: '+20 to Strength',
              status: 'changed',
            },
            { status: 'separator' },
            {
              key: 'weapon',
              label_key: 'hist:slot_w',
              label: 'Weapons',
              old_key: 'hist:rune_p',
              old: '+1 to All Skills',
              new_key: 'hist:rune_p',
              new: '+1 to All Skills',
              status: 'same',
            },
          ],
        },
        base_comparison: {
          stat_rows: [
            { key: 'defense', label: 'Def', old: '98-141', new: '100-150', status: 'changed' },
          ],
        },
        availability: [
          {
            field: '__presence__',
            i18n_key: 'history.avail.source_record',
            fallback_label: 'Source record',
            old_kind: 'not_present',
            old_raw: '',
            new_kind: 'present',
            new_raw: '',
            status: 'changed',
          },
          {
            field: 'enabled',
            i18n_key: 'history.avail.enabled',
            fallback_label: 'Enabled',
            old_kind: 'bool_no',
            old_raw: '0',
            new_kind: 'bool_yes',
            new_raw: '1',
            status: 'changed',
          },
          {
            field: 'rarity',
            i18n_key: 'history.avail.drop_weight',
            fallback_label: 'Drop selection weight',
            old_kind: 'missing',
            old_raw: '',
            new_kind: 'unspecified',
            new_raw: '',
            status: 'changed',
          },
        ],
      },
    ],
  };

  const ctx = {
    document: {
      documentElement: { classList: { add() {} } },
      body: { dataset: { siteRoot: '../', assetRoot: '../', locale: 'enUS' } },
      createElement: () => ({ value: '', textContent: '', href: '', target: '', rel: '' }),
      createTextNode: (t) => ({ textContent: t }),
      querySelector: (sel) => (sel === '#item-revisions-dialog' ? dialog : null),
      addEventListener(ev, fn) { docListeners[ev] = fn; },
    },
    window: {
      WikiI18n: {
        getLocale: () => activeLocale,
        tUi: (key, fallback, vars) => {
          let tpl = (uiCatalog[activeLocale] && uiCatalog[activeLocale][key]) || fallback;
          if (vars) {
            for (const [k, v] of Object.entries(vars)) tpl = tpl.replaceAll(`{${k}}`, String(v));
          }
          return tpl;
        },
      },
    },
    location: { href: 'https://example.test/wiki/items/' },
    URL,
    fetch: async (url) => {
      fetched.push(url);
      if (url.endsWith('assets/locales/history/koKR.json')) {
        return {
          ok: true,
          json: async () => ({
            'hist:title': '테스트 아이템',
            'hist:base': '샤코',
            'hist:prop_old': '힘 +10',
            'hist:prop_new': '힘 +20',
            'hist:slot_w': '무기',
            'hist:rune_p': '모든 기술 +1',
          }),
        };
      }
      if (url.endsWith('assets/locales/history/enUS.json')) {
        return { ok: true, json: async () => ({}) };
      }
      return { ok: true, json: async () => payload };
    },
  };
  vm.createContext(ctx);
  vm.runInContext(COMMON_JS, ctx);
  vm.runInContext(HISTORY_JS, ctx);

  const trigger = { dataset: { revisionsPath: 'assets/item-revisions/abc123.json' } };
  await docListeners.click({
    button: 0,
    target: { closest: (sel) => (sel === '[data-revisions-path]' ? trigger : null) },
    preventDefault() {},
  });

  // Initial enUS render checks
  assert.equal(heading.textContent, 'Test <script>bad</script>');
  assert.equal(fetched[0], 'https://example.test/wiki/assets/item-revisions/abc123.json');
  assert.equal(fetched[1], 'https://example.test/wiki/assets/locales/history/enUS.json');
  assert.doesNotMatch(content.innerHTML, /<script>/);
  assert.match(content.innerHTML, /&lt;<\/mark><mark class="diff-token diff-token-old">script<\/mark><mark class="diff-token diff-token-old">&gt;<\/mark>Strength/);
  assert.match(content.innerHTML, /Properties from Runes/);
  assert.match(content.innerHTML, /Base stats/);
  assert.match(content.innerHTML, /Availability/);
  assert.match(content.innerHTML, /<mark class="diff-token diff-token-old">Not<\/mark> <mark class="diff-token diff-token-old">present<\/mark>/);
  assert.match(content.innerHTML, /Present/);
  assert.match(content.innerHTML, /No<\/mark>/);
  assert.match(content.innerHTML, /Yes<\/mark>/);
  assert.match(content.innerHTML, /—/);
  assert.match(content.innerHTML, /<mark class="diff-token diff-token-new">Not<\/mark> <mark class="diff-token diff-token-new">specified<\/mark>/);

  // Live locale swap to koKR
  activeLocale = 'koKR';
  ctx.document.body.dataset.locale = 'koKR';
  await docListeners['wiki:localechange']();
  assert.equal(heading.textContent, '테스트 아이템');
  assert.equal(select.options[1].textContent, '2026-02-01 · bbb222 · 변경됨');
  assert.match(content.innerHTML, /기본 아이템/);
  assert.match(content.innerHTML, /샤코/);
  assert.match(content.innerHTML, /힘 \+<mark class="diff-token diff-token-new">20<\/mark>/);
  assert.match(content.innerHTML, /룬 속성/);
  assert.match(content.innerHTML, /무기/);
  assert.match(content.innerHTML, /모든 기술 \+1/);
  assert.match(content.innerHTML, /기본 능력치/);
  assert.match(content.innerHTML, /사용 가능 여부/);
  assert.match(content.innerHTML, /<mark class="diff-token diff-token-new">존<\/mark><mark class="diff-token diff-token-new">재<\/mark>/);
  assert.match(content.innerHTML, /<mark class="diff-token diff-token-new">예<\/mark>/);

  // Switch select to absent revision
  select.value = '0';
  select.listeners.change();
  assert.match(content.innerHTML, /리비전에 없음\./);
  assert.match(content.innerHTML, /현재 BKDiablo 능력치 미적용\./);
});

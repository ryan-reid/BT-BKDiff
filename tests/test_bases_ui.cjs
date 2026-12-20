const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const COMMON_JS_CODE = fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/common.js'), 'utf8');
const BASES_JS_PATH = path.join(__dirname, '../scripts/d2lib/wiki_assets/bases.js');
const BASES_JS_CODE = fs.readFileSync(BASES_JS_PATH, 'utf8');

function samplePayload() {
  return {
    schema_version: 1,
    summary: { family_count: 2, member_count: 3 },
    filters: { groups: ['armor', 'weapons'], tier_keys: ['normal', 'elite'], speeds: [20], class_codes: ['bar'], max_sockets: 6 },
    families: [
      {
        id: 'armor:fhl',
        head_code: 'fhl',
        name_key: 'fhl',
        fallback_name: 'Jawbone Cap',
        group_key: 'armor',
        class_codes: ['bar'],
        max_sockets: 3,
        fastest_speed: 0,
        members: [
          {
            code: 'fhl',
            name_key: 'fhl',
            fallback_name: 'Jawbone Cap',
            icon_src: 'assets/icons/fhl.png',
            tier_key: 'normal',
            type_code: 'phlm',
            type_codes: ['phlm', 'helm', 'armo'],
            visible_type_codes: ['phlm', 'helm', 'armo'],
            loot_category_key: 'hlms',
            class_restriction_code: 'bar',
            staffmod_class_code: 'bar',
            level: 33,
            level_req: 25,
            defense_min: 10,
            defense_max: 15,
            str_req: 35,
            dex_req: 0,
            block: 0,
            sockets: 3,
            magic_level: 10,
            speed: 0,
            is_weapon: false,
            two_handed_only: false,
            inherent_fx_keys: [],
            auto_prefix_fx_keys: [],
            quality_bonus_fx_keys: ['fx:suparmor'],
            history: { coverage: 'unavailable', events_count: 0, gaps_count: 0, revisions_file: '' },
            comparison: {
              state: 'unchanged',
              stat_rows: [
                { key: 'defense', old: '10-15', new: '10-15', status: 'same' },
                { key: 'max_sockets', old: '3', new: '3', status: 'same' },
              ],
              property_rows: [
                { key: 'superior_bonuses', show_label: true, old_fx_key: 'fx:suparmor', new_fx_key: 'fx:suparmor', status: 'same' },
              ],
            },
          },
        ],
      },
      {
        id: 'weapons:mac',
        head_code: 'mac',
        name_key: 'mac',
        fallback_name: 'Maul',
        group_key: 'weapons',
        class_codes: [],
        max_sockets: 6,
        fastest_speed: 20,
        members: [
          {
            code: 'mac',
            name_key: 'mac',
            fallback_name: 'Maul',
            icon_src: '',
            tier_key: 'normal',
            type_code: 'hamm',
            type_codes: ['hamm', 'blun', 'mele', 'weap'],
            visible_type_codes: ['hamm', 'blun', 'mele', 'weap'],
            loot_category_key: 'mace',
            class_restriction_code: '',
            staffmod_class_code: '',
            level: 21,
            level_req: 15,
            str_req: 60,
            dex_req: 0,
            block: 0,
            sockets: 6,
            magic_level: 0,
            speed: 20,
            is_weapon: true,
            two_handed_only: true,
            inherent_fx_keys: ['fx:undead'],
            auto_prefix_fx_keys: [],
            quality_bonus_fx_keys: ['fx:supweap'],
            history: {
              coverage: 'complete',
              events_count: 1,
              gaps_count: 0,
              revisions_file: 'mac123.json',
              first: { timestamp: '2026-01-01T00:00:00Z', date: '2026-01-01', short_commit: 'abc1234', url: 'https://example.invalid/abc', release: '1.0' },
              last_change: null,
            },
            comparison: {
              state: 'modified',
              stat_rows: [
                { key: 'two_hand_damage', old: '33-180', new: '65-255', status: 'changed' },
                { key: 'speed', old: '20', new: '20', status: 'same' },
              ],
              property_rows: [
                { key: 'inherent', show_label: true, old_fx_key: 'fx:undead', new_fx_key: 'fx:undead', status: 'same' },
                { key: 'superior_bonuses', show_label: true, old_fx_key: 'fx:supweap', new_fx_key: 'fx:supweap', status: 'same' },
              ],
            },
          },
        ],
      },
    ],
  };
}

function enStrings() {
  return {
    fhl: 'Jawbone Cap',
    mac: 'Maul',
    'group.armor': 'Armor',
    'group.weapons': 'Weapons',
    'tier.normal': 'Normal',
    'tier.elite': 'Elite',
    'class.bar': 'Barbarian',
    'loot.hlms': 'Helms',
    'loot.mace': 'Maces',
    'type.phlm': 'Primal Helm',
    'type.helm': 'Helm',
    'type.armo': 'Armor',
    'type.hamm': 'Hammer',
    'type.blun': 'Blunt',
    'type.mele': 'Melee',
    'type.weap': 'Weapons',
    'fx:undead': '+50% Damage to Undead',
    'fx:suparmor': '+5-15% Enhanced Defense',
    'fx:supweap': '+5-15% Enhanced Damage',
  };
}

function koStrings() {
  return {
    fhl: '죠본 캡',
    mac: '마울',
    'group.armor': '방어구',
    'group.weapons': '무기',
    'tier.normal': '보통',
    'tier.elite': '정예',
    'class.bar': '야만용사',
    'loot.hlms': '투구',
    'loot.mace': '철퇴',
    'type.phlm': '야만용사 투구',
    'type.helm': '투구',
    'type.armo': '방어구',
    'type.hamm': '해머',
    'type.blun': '둔기류',
    'type.mele': '근접',
    'type.weap': '무기',
    'fx:undead': '언데드에게 주는 피해 +50%',
    'fx:suparmor': '방어력 +5-15% 증가',
    'fx:supweap': '피해 +5-15% 증가',
  };
}

function makeSelect(initialValue, options) {
  const listeners = {};
  return {
    value: initialValue,
    options,
    addEventListener(event, handler) {
      listeners[event] = handler;
    },
    trigger(event) {
      if (listeners[event]) listeners[event]();
    },
  };
}

test('bases.js renders diffs, tags, unpacked/packed history paths, and handles filters and locale swaps without refetching', async () => {
  const payload = samplePayload();
  const rootEl = {
    innerHTML: '',
    dataset: {
      basesUrl: '../data/bases.json',
      basesStringsRoot: '../assets/locales/bases/',
      oldLabel: 'Retail',
      newLabel: 'BKDiablo',
    },
  };
  const searchInput = { value: '', addEventListener() {} };
  const mastSearchInput = { value: '' };
  const rollInput = { value: '', addEventListener() {} };
  const twoHanded = { checked: false, addEventListener() {} };
  const resultCount = { textContent: '0' };
  const runewordNotice = { hidden: true };

  const groupSelect = makeSelect('all', [{ value: 'all', textContent: 'All groups' }, { value: 'armor', textContent: 'Armor' }, { value: 'weapons', textContent: 'Weapons' }]);
  const tierSelect = makeSelect('all', [{ value: 'all', textContent: 'All tiers' }, { value: 'normal', textContent: '보통' }, { value: 'elite', textContent: '정예' }]);
  const speedSelect = makeSelect('all', [{ value: 'all', textContent: 'All speeds' }, { value: '20', textContent: '20' }]);
  const socketsSelect = makeSelect('0', [{ value: '0', textContent: 'Any sockets' }, { value: '3', textContent: '3+ sockets' }, { value: '6', textContent: '6 sockets' }]);

  const elements = {
    '#bases-root': rootEl,
    '#bases-search': searchInput,
    '#mast-search-input': mastSearchInput,
    '#base-group-filter': groupSelect,
    '#base-tier-filter': tierSelect,
    '#base-speed-filter': speedSelect,
    '#base-min-sockets-filter': socketsSelect,
    '#base-roll-filter': rollInput,
    '#base-two-handed-filter': twoHanded,
    '#base-result-count': resultCount,
    '#base-runeword-notice': runewordNotice,
    '#bases-strings': { textContent: JSON.stringify(enStrings()) },
  };

  let locale = 'enUS';
  let dataFetchCount = 0;
  let stringsFetchCount = 0;
  const docListeners = {};

  const context = {
    URLSearchParams,
    document: {
      readyState: 'complete',
      body: { dataset: { locale: 'enUS', assetRoot: '../' } },
      querySelector: (selector) => elements[selector] || null,
      addEventListener(event, handler) {
        docListeners[event] = handler;
      },
    },
    window: {
      location: { search: '?types=blun&minSockets=3' },
      WikiI18n: {
        getLocale: () => locale,
        getDefaultLocale: () => 'enUS',
        tUi: (_key, fallback, vars) => {
          let out = String(fallback ?? '');
          if (vars) {
            for (const [k, v] of Object.entries(vars)) out = out.replaceAll(`{${k}}`, String(v));
          }
          return out;
        },
      },
    },
    fetch: async (url) => {
      if (url === '../data/bases.json') {
        dataFetchCount += 1;
        return { ok: true, json: async () => payload };
      }
      if (url === '../assets/locales/bases/koKR.json') {
        stringsFetchCount += 1;
        return { ok: true, json: async () => koStrings() };
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    },
  };

  vm.runInNewContext(`${COMMON_JS_CODE}\n${BASES_JS_CODE}`, context);
  await new Promise((resolve) => setTimeout(resolve, 15));

  assert.equal(dataFetchCount, 1);
  assert.equal(runewordNotice.hidden, false);
  assert.equal(resultCount.textContent, '1');
  assert.match(rootEl.innerHTML, /Maul/);
  assert.doesNotMatch(rootEl.innerHTML, /Jawbone Cap/);
  assert.match(rootEl.innerHTML, /<mark class="diff-token diff-token-old">33-180<\/mark>/);
  assert.match(rootEl.innerHTML, /<mark class="diff-token diff-token-new">65-255<\/mark>/);
  assert.match(rootEl.innerHTML, /\+50% Damage to Undead/);
  assert.match(rootEl.innerHTML, /Two Handed/);
  assert.match(rootEl.innerHTML, /data-revisions-path="data\/item-revisions\/enus\/mac123\.json"/);

  // Switch locale in place: reuses cached data/bases.json without refetching.
  locale = 'koKR';
  await docListeners['wiki:localechange']({ detail: { locale: 'koKR' } });
  assert.equal(dataFetchCount, 1);
  assert.equal(stringsFetchCount, 1);
  assert.match(rootEl.innerHTML, /마울/);
  assert.match(rootEl.innerHTML, /언데드에게 주는 피해 \+50%/);
  assert.match(rootEl.innerHTML, /data-revisions-path="data\/item-revisions\/kokr\/mac123\.json"/);

  // Speed filter rejects non-weapon armor even when clearing URL types in renderBases.
  const visibleSpeed = context.window.WikiBases.renderBases(
    rootEl,
    payload,
    enStrings(),
    { query: '', group: 'all', category: 'all', loot: 'all', cls: 'all', tier: 'all', speed: '20', minSockets: 0, roll: '', twoHandedOnly: false, includedTypes: [], excludedTypes: [] },
    'Retail',
    'BKDiablo'
  );
  assert.equal(visibleSpeed, 1);
  assert.match(rootEl.innerHTML, /Maul/);
  assert.doesNotMatch(rootEl.innerHTML, /Jawbone Cap/);
});

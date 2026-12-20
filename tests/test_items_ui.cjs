const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const COMMON_JS_CODE = fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/common.js'), 'utf8');
const ITEMS_JS_PATH = path.join(__dirname, '../scripts/d2lib/wiki_assets/items.js');
const ITEMS_JS_CODE = fs.readFileSync(ITEMS_JS_PATH, 'utf8');

function enStrings() {
  return {
    "Biggin's Bonnet": "Biggin's Bonnet",
    "Angelic Mantle": "Angelic Mantle",
    "Angelic Halo": "Angelic Halo",
    "Angelic Raiment": "Angelic Raiment",
    "Runeword1": "Steelwind",
    cap: 'Cap',
    rin: 'Ring',
    'group.armor': 'Armor',
    'group.accessories': 'Accessories',
    'group.weapons': 'Weapons',
    'loot.hlms': 'Helms',
    'loot.ring': 'Rings',
    'type.helm': 'Helm',
    'type.ring': 'Ring',
    'type.swor': 'Swords',
    'type.shld': 'Shields',
    'rune.short.r01': 'El',
    'rune.full.r01': 'El Rune',
    'rune.short.r02': 'Eld',
    'rune.full.r02': 'Eld Rune',
    'slot.weapon': 'Weapons:',
    'slot.shield': 'Shields:',
    'fx:ac20': '+20 Defense',
    'fx:ac14': '+14 Defense',
    'fx:hp20': '+20 to Life',
    'fx:ar100': '+100% Bonus to Attack Rating',
    'fx:ar50': '+50% Bonus to Attack Rating',
    'fx:dmg45': '+45% Enhanced Damage',
    'fx:dmg20': '+20% Enhanced Damage',
    'fx:elweap': '+15 Defense',
    'fx:elshld': '+25 Defense',
    'fx:res25': 'All Resistances +25%',
  };
}

function koStrings() {
  return {
    "Biggin's Bonnet": '비긴의 보닛',
    "Angelic Mantle": '천사의 망토',
    "Angelic Halo": '천사의 후광',
    "Angelic Raiment": '천사의 예복',
    "Runeword1": '강철바람',
    cap: '모자',
    rin: '반지',
    'group.armor': '방어구',
    'group.accessories': '장신구',
    'group.weapons': '무기',
    'loot.hlms': '투구',
    'loot.ring': '반지',
    'type.helm': '투구',
    'type.ring': '반지',
    'type.swor': '검',
    'type.shld': '방패',
    'rune.short.r01': '엘',
    'rune.full.r01': '엘 룬',
    'rune.short.r02': '엘드',
    'rune.full.r02': '엘드 룬',
    'slot.weapon': '무기:',
    'slot.shield': '방패:',
    'fx:ac20': '방어력 +20',
    'fx:ac14': '방어력 +14',
    'fx:hp20': '생명력 +20',
    'fx:ar100': '명중률 보너스 +100%',
    'fx:ar50': '명중률 보너스 +50%',
    'fx:dmg45': '피해 증가 +45%',
    'fx:dmg20': '피해 증가 +20%',
    'fx:elweap': '방어력 +15',
    'fx:elshld': '방어력 +25',
    'fx:res25': '모든 저항 +25%',
  };
}

function sampleItemsPayload() {
  return {
    schema_version: 1,
    rune_icons: { r01: 'assets/icons/r01.png', r02: 'assets/icons/r02.png' },
    families: {
      unique: [
        {
          identity: 'unique:biggins-bonnet',
          family: 'unique',
          name_key: "Biggin's Bonnet",
          fallback_name: "Biggin's Bonnet",
          card_quality: 'unique',
          href: 'items/',
          icon_src: '',
          base_code: 'cap',
          base_name_key: 'cap',
          base_fallback: 'Cap',
          item_type_code: 'helm',
          item_type_fallback: 'Helm',
          loot_category_code: 'hlms',
          group_codes: ['armor'],
          category_codes: ['hlms'],
          lvl_req: 3,
          drop_level: 3,
          item_level: 3,
          base_level: 1,
          set_id: '',
          set_anchor: '',
          set_name_key: '',
          set_fallback: '',
          status: 'modified',
          base_stats: [{ key: 'defense', old: '3-5', new: '3-5', status: 'same' }],
          history: {
            coverage: 'complete',
            events_count: 1,
            gaps_count: 0,
            revisions_file: 'u001.json',
            first: { timestamp: '2026-01-01T00:00:00Z', date: '2026-01-01', short_commit: 'abc1234', url: 'https://example.invalid/abc', release: '1.0' },
            last_change: null,
          },
          comparison: {
            state: 'modified',
            stat_rows: [{ key: 'level_req', old: '3', new: '3', status: 'same' }],
            property_rows: [{ old_fx_key: 'fx:ac14', new_fx_key: 'fx:ac20', status: 'changed', partial_kind: '' }],
          },
        },
      ],
      set: [
        {
          identity: 'set:angelic-mantle',
          family: 'set',
          name_key: 'Angelic Mantle',
          fallback_name: 'Angelic Mantle',
          card_quality: 'set',
          href: 'sets/#angelic-raiment',
          icon_src: '',
          base_code: 'cap',
          base_name_key: 'cap',
          base_fallback: 'Cap',
          item_type_code: 'helm',
          item_type_fallback: 'Helm',
          loot_category_code: 'hlms',
          group_codes: ['armor'],
          category_codes: ['hlms'],
          lvl_req: 12,
          drop_level: 17,
          item_level: 17,
          base_level: 1,
          set_id: 'Angelic Raiment',
          set_anchor: 'angelic-raiment-angelic-mantle',
          set_name_key: 'Angelic Raiment',
          set_fallback: 'Angelic Raiment',
          status: 'unchanged',
          base_stats: [],
          history: { coverage: 'unavailable', events_count: 0, gaps_count: 0, revisions_file: '' },
          comparison: {
            state: 'unchanged',
            stat_rows: [{ key: 'level_req', old: '12', new: '12', status: 'same' }],
            property_rows: [
              {
                old_fx_key: 'fx:hp20',
                new_fx_key: 'fx:hp20',
                status: 'same',
                old_partial_kind: 'partner',
                old_partner_key: 'Angelic Halo',
                old_partner_fallback: 'Angelic Halo',
                old_partial_count: 0,
                new_partial_kind: 'partner',
                new_partner_key: 'Angelic Halo',
                new_partner_fallback: 'Angelic Halo',
                new_partial_count: 0,
              },
            ],
          },
        },
      ],
      runeword: [
        {
          identity: 'runeword:steelwind',
          family: 'runeword',
          name_key: 'Runeword1',
          fallback_name: 'Steelwind',
          card_quality: 'runeword',
          href: 'items/',
          icon_src: '',
          rune_codes: ['r01', 'r02'],
          rune_fallbacks: ['El Rune', 'Eld Rune'],
          base_type_codes: ['swor', 'shld'],
          base_type_fallbacks: ['Swords', 'Shields'],
          base_filter_codes: ['swor', 'shld'],
          required_level: '11',
          group_codes: ['weapons', 'armor'],
          category_codes: ['swor', 'shld'],
          drop_level: 0,
          status: 'modified',
          comparison: {
            state: 'modified',
            stat_rows: [
              { key: 'runes', old_codes: ['r01', 'r02'], new_codes: ['r01', 'r02'], status: 'same' },
              { key: 'base_items', old_type_codes: ['swor', 'shld'], new_type_codes: ['swor', 'shld'], status: 'same' },
              { key: 'required_level', old: '11', new: '11', status: 'same' },
            ],
            property_rows: [{ old_fx_key: 'fx:dmg20', new_fx_key: 'fx:dmg45', status: 'changed', partial_kind: '' }],
            rune_property_rows: [
              { old_fx_key: 'fx:elweap', new_fx_key: 'fx:elweap', status: 'same', old_slot_group: 'weapon', new_slot_group: 'weapon' },
              { old_fx_key: 'fx:elweap', new_fx_key: 'fx:elshld', status: 'changed', old_slot_group: 'shield', new_slot_group: 'shield' },
            ],
          },
        },
      ],
    },
  };
}

function sampleSetsPayload() {
  return {
    schema_version: 1,
    sets: [
      {
        id: 'Angelic Raiment',
        anchor: 'angelic-raiment',
        name_key: 'Angelic Raiment',
        fallback_name: 'Angelic Raiment',
        status: 'modified',
        member_count: 2,
        set_bonuses: [
          { is_separator: true, is_full_set: false, bonus_count: 2, old_fx_key: null, new_fx_key: null, status: 'same' },
          { is_separator: false, is_full_set: false, bonus_count: 0, old_fx_key: 'fx:ac14', new_fx_key: 'fx:ac20', status: 'changed' },
          { is_separator: true, is_full_set: true, bonus_count: 0, old_fx_key: null, new_fx_key: null, status: 'same' },
          { is_separator: false, is_full_set: true, bonus_count: 0, old_fx_key: 'fx:res25', new_fx_key: 'fx:res25', status: 'same' },
        ],
        members: [
          sampleItemsPayload().families.set[0],
          {
            identity: 'set:angelic-halo',
            family: 'set',
            name_key: 'Angelic Halo',
            fallback_name: 'Angelic Halo',
            card_quality: 'set',
            base_code: 'rin',
            base_name_key: 'rin',
            base_fallback: 'Ring',
            item_type_code: 'ring',
            item_type_fallback: 'Ring',
            lvl_req: 12,
            drop_level: 17,
            set_id: 'Angelic Raiment',
            set_anchor: 'angelic-raiment-angelic-halo',
            set_name_key: 'Angelic Raiment',
            status: 'modified',
            comparison: {
              state: 'modified',
              stat_rows: [{ key: 'level_req', old: '12', new: '12', status: 'same' }],
              property_rows: [
                {
                  old_fx_key: 'fx:ar50',
                  new_fx_key: 'fx:ar100',
                  status: 'changed',
                  old_partial_kind: 'count',
                  old_partner_key: '',
                  old_partner_fallback: '',
                  old_partial_count: 2,
                  new_partial_kind: 'count',
                  new_partner_key: '',
                  new_partner_fallback: '',
                  new_partial_count: 2,
                },
              ],
            },
          },
        ],
      },
    ],
  };
}

function makeControl(initialValue, extra = {}) {
  const listeners = {};
  return {
    value: initialValue,
    checked: Boolean(extra.checked),
    disabled: false,
    hidden: false,
    dataset: extra.dataset || {},
    options: extra.options || [],
    attrs: {},
    classes: new Set(extra.classes || []),
    classList: {
      toggle(cls, on) {
        if (on) this._set.add(cls);
        else this._set.delete(cls);
      },
      has(cls) {
        return this._set.has(cls);
      },
    },
    setAttribute(k, v) {
      this.attrs[k] = v;
    },
    addEventListener(event, handler) {
      listeners[event] = listeners[event] || [];
      listeners[event].push(handler);
    },
    trigger(event) {
      (listeners[event] || []).forEach((fn) => fn());
    },
    ...extra,
  };
}

function attachClassList(ctrl) {
  ctrl.classList._set = ctrl.classes;
  return ctrl;
}

function createSandbox({ selectors, selectorAll = {}, search = '', payload, enPack, koPack }) {
  let activeLocale = 'enUS';
  const fetchCalls = [];
  const docListeners = {};

  const stringsScript = {
    textContent: JSON.stringify(enPack),
  };

  const sandbox = {
    console,
    URLSearchParams,
    Set,
    window: {
      location: { search },
      WikiI18n: {
        getLocale: () => activeLocale,
        getDefaultLocale: () => 'enUS',
        tUi: (key, fallback, vars) => {
          let text = String(fallback ?? key);
          if (vars) {
            Object.entries(vars).forEach(([k, v]) => {
              text = text.replaceAll(`{${k}}`, String(v ?? ''));
            });
          }
          return text;
        },
      },
    },
    document: {
      readyState: 'complete',
      body: { dataset: { locale: 'enUS', assetRoot: '../' } },
      querySelector: (sel) => {
        if (sel === '#items-strings') return stringsScript;
        return selectors[sel] || null;
      },
      querySelectorAll: (sel) => selectorAll[sel] || [],
      addEventListener: (event, handler) => {
        docListeners[event] = handler;
      },
    },
    fetch: async (url) => {
      fetchCalls.push(url);
      if (url.endsWith('.json') && url.includes('koKR')) {
        return { ok: true, json: async () => koPack };
      }
      if (url.endsWith('.json') && url.includes('enUS')) {
        return { ok: true, json: async () => enPack };
      }
      if (url.startsWith('../data/')) {
        return { ok: true, json: async () => payload };
      }
      return { ok: false, status: 404 };
    },
  };
  sandbox.window.document = sandbox.document;
  vm.runInNewContext(`${COMMON_JS_CODE}\n${ITEMS_JS_CODE}`, sandbox);

  async function dispatchLocaleChange(nextLocale) {
    activeLocale = nextLocale;
    sandbox.document.body.dataset.locale = nextLocale;
    if (docListeners['wiki:localechange']) {
      await docListeners['wiki:localechange']({ detail: { locale: nextLocale } });
    }
  }

  return { sandbox, fetchCalls, dispatchLocaleChange };
}

test('items.js items view filters by quality/group/dropLevel/search and swaps locales without refetching', async () => {
  const rootEl = {
    innerHTML: '',
    dataset: {
      itemsUrl: '../data/items.json',
      itemsStringsRoot: '../assets/locales/items/',
      oldLabel: 'Retail',
      newLabel: 'BKDiablo',
    },
  };
  const searchInput = makeControl('');
  const resultCount = { textContent: '' };
  const uniqueCb = makeControl('', { checked: false, dataset: { filterFamily: 'unique' } });
  const setCb = makeControl('', { checked: false, dataset: { filterFamily: 'set' } });
  const rwCb = makeControl('', { checked: false, dataset: { filterFamily: 'runeword' } });
  const groupSelect = makeControl('all');
  const typeSelect = makeControl('all', { options: [] });
  const dropLevelSelect = makeControl('0');

  const { fetchCalls, dispatchLocaleChange } = createSandbox({
    selectors: {
      '#items-root': rootEl,
      '#items-search': searchInput,
      '#item-result-count': resultCount,
      '#item-group-filter': groupSelect,
      '#item-type-filter': typeSelect,
      '#item-drop-level-filter': dropLevelSelect,
    },
    selectorAll: {
      'input[data-filter-family]': [uniqueCb, setCb, rwCb],
    },
    payload: sampleItemsPayload(),
    enPack: enStrings(),
    koPack: koStrings(),
  });

  await new Promise((r) => setTimeout(r, 15));

  assert.equal(fetchCalls.filter((u) => u === '../data/items.json').length, 1);
  assert.equal(resultCount.textContent, '3');
  assert.match(rootEl.innerHTML, /Biggin&#39;s Bonnet/);
  assert.match(rootEl.innerHTML, /Angelic Mantle/);
  assert.match(rootEl.innerHTML, /Steelwind/);
  assert.match(rootEl.innerHTML, /data-revisions-path="data\/item-revisions\/enus\/u001\.json"/);
  assert.match(rootEl.innerHTML, /<mark class="diff-token diff-token-new">20<\/mark>/);
  assert.match(rootEl.innerHTML, /<strong>Def:<\/strong> 3-5/);

  // Quality checkbox filter
  uniqueCb.checked = true;
  uniqueCb.trigger('change');
  assert.equal(resultCount.textContent, '1');
  assert.match(rootEl.innerHTML, /Biggin&#39;s Bonnet/);
  assert.doesNotMatch(rootEl.innerHTML, /Steelwind/);

  // Drop level filter excludes Biggin's (drop_level=3) when >= 15
  uniqueCb.checked = false;
  uniqueCb.trigger('change');
  dropLevelSelect.value = '15';
  dropLevelSelect.trigger('change');
  assert.equal(resultCount.textContent, '1');
  assert.match(rootEl.innerHTML, /Angelic Mantle/);

  // Reset filters and swap locale in place
  dropLevelSelect.value = '0';
  dropLevelSelect.trigger('change');
  await dispatchLocaleChange('koKR');

  assert.equal(fetchCalls.filter((u) => u === '../data/items.json').length, 1);
  assert.equal(fetchCalls.filter((u) => u.includes('koKR.json')).length, 1);
  assert.match(rootEl.innerHTML, /비긴의 보닛/);
  assert.match(rootEl.innerHTML, /천사의 망토/);
  assert.match(rootEl.innerHTML, /강철바람/);
});

test('items.js sets view renders anchors, partial partner/count suffixes, shared set bonuses, and swaps locales', async () => {
  const rootEl = {
    innerHTML: '',
    dataset: {
      setsUrl: '../data/sets.json',
      itemsStringsRoot: '../assets/locales/items/',
      oldLabel: 'Retail',
      newLabel: 'BKDiablo',
    },
  };
  const searchInput = makeControl('');

  const { fetchCalls, dispatchLocaleChange } = createSandbox({
    selectors: {
      '#sets-root': rootEl,
      '#sets-search': searchInput,
    },
    payload: sampleSetsPayload(),
    enPack: enStrings(),
    koPack: koStrings(),
  });

  await new Promise((r) => setTimeout(r, 15));

  assert.match(rootEl.innerHTML, /id="angelic-raiment"/);
  assert.match(rootEl.innerHTML, /id="angelic-raiment-angelic-mantle"/);
  assert.match(rootEl.innerHTML, /Angelic Raiment/);
  assert.match(rootEl.innerHTML, /\(With Angelic Halo\)/);
  assert.match(rootEl.innerHTML, /\(With 2 Items\)/);
  assert.match(rootEl.innerHTML, /Full Set/);

  searchInput.value = 'nomatchxyz';
  searchInput.trigger('input');
  assert.match(rootEl.innerHTML, /No matching entries/);

  searchInput.value = '';
  searchInput.trigger('input');
  await dispatchLocaleChange('koKR');
  assert.equal(fetchCalls.filter((u) => u === '../data/sets.json').length, 1);
  assert.match(rootEl.innerHTML, /천사의 예복/);
  assert.match(rootEl.innerHTML, /천사의 후광/);
});

test('items.js runewords view handles ?runes= URL init, rune toggle, multi-slot labels, and swaps locales', async () => {
  const rootEl = {
    innerHTML: '',
    dataset: {
      runewordsUrl: '../data/runewords.json',
      itemsStringsRoot: '../assets/locales/items/',
      oldLabel: 'Retail',
      newLabel: 'BKDiablo',
    },
  };
  const searchInput = makeControl('');
  const prefixInput = makeControl('');
  const baseSelect = makeControl('all');
  const resultCount = { textContent: '' };
  const selectedCount = { textContent: '' };
  const clearBtn = makeControl('');
  const emptyMsg = { hidden: true };
  const elBtn = attachClassList(makeControl('', { dataset: { runeCode: 'r01', runeTerms: 'el|el rune' } }));
  const eldBtn = attachClassList(makeControl('', { dataset: { runeCode: 'r02', runeTerms: 'eld|eld rune' } }));

  const payload = {
    schema_version: 1,
    rune_icons: sampleItemsPayload().rune_icons,
    runewords: sampleItemsPayload().families.runeword,
  };

  const { fetchCalls, dispatchLocaleChange } = createSandbox({
    selectors: {
      '#runewords-root': rootEl,
      '#runewords-search': searchInput,
      '#runeword-prefix-filter': prefixInput,
      '#runeword-base-filter': baseSelect,
      '#runeword-result-count': resultCount,
      '#runeword-selected-count': selectedCount,
      '#runeword-clear-runes': clearBtn,
      '#runewords-empty-message': emptyMsg,
    },
    selectorAll: {
      '[data-rune-option]': [elBtn, eldBtn],
    },
    search: '?runes=r01',
    payload,
    enPack: enStrings(),
    koPack: koStrings(),
  });

  await new Promise((r) => setTimeout(r, 15));

  // ?runes=r01 selects El, but Steelwind requires both r01 & r02 so 0 visible until r02 clicked
  assert.equal(selectedCount.textContent, '1');
  assert.equal(resultCount.textContent, '0');
  assert.equal(emptyMsg.hidden, false);

  eldBtn.trigger('click');
  assert.equal(selectedCount.textContent, '2');
  assert.equal(resultCount.textContent, '1');
  assert.equal(emptyMsg.hidden, true);
  assert.match(rootEl.innerHTML, /Steelwind/);
  assert.match(rootEl.innerHTML, /Weapons:/);
  assert.match(rootEl.innerHTML, /Shields:/);

  clearBtn.trigger('click');
  assert.equal(selectedCount.textContent, '0');
  assert.equal(resultCount.textContent, '1');

  await dispatchLocaleChange('koKR');
  assert.equal(fetchCalls.filter((u) => u === '../data/runewords.json').length, 1);
  assert.match(rootEl.innerHTML, /강철바람/);
  assert.match(rootEl.innerHTML, /엘 룬/);
  assert.match(rootEl.innerHTML, /무기:/);
  assert.match(rootEl.innerHTML, /방패:/);
});

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const I18N_JS = fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/i18n.js'), 'utf8');
const SITE_JS = fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/site.js'), 'utf8');
const COMMON_JS = fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/common.js'), 'utf8');
const SKILLS_JS = fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/skills.js'), 'utf8');
const HISTORY_JS = fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/history.js'), 'utf8');

function makeElement(tagName, { attrs = {}, textContent = '', innerHTML = '', dataset = {} } = {}) {
  const attrMap = { ...attrs };
  const classes = new Set((attrMap.class || '').split(/\s+/).filter(Boolean));
  const listeners = {};
  return {
    tagName: tagName.toUpperCase(),
    dataset: { ...dataset },
    listeners,
    textContent,
    innerHTML,
    options: [],
    style: {},
    hidden: false,
    disabled: false,
    children: [],
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(attrMap, name) ? attrMap[name] : null;
    },
    setAttribute(name, value) {
      attrMap[name] = String(value);
      const match = name.match(/^data-(.+)$/);
      if (match) {
        const camel = match[1].replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = String(value);
      }
    },
    removeAttribute(name) {
      delete attrMap[name];
    },
    matches(selector) {
      if (selector === '[data-t]') return Object.prototype.hasOwnProperty.call(attrMap, 'data-t');
      if (selector === '[data-th]') return Object.prototype.hasOwnProperty.call(attrMap, 'data-th');
      if (selector === '[data-ta]') return Object.prototype.hasOwnProperty.call(attrMap, 'data-ta');
      if (selector === '[data-search]') return Object.prototype.hasOwnProperty.call(this.dataset, 'search');
      return false;
    },
    classList: {
      toggle(cls, force) {
        if (force) classes.add(cls);
        else classes.delete(cls);
      },
      contains(cls) {
        return classes.has(cls);
      },
      add(cls) {
        classes.add(cls);
      },
    },
    addEventListener(type, fn) {
      (listeners[type] ||= []).push(fn);
    },
    querySelectorAll() {
      return [];
    },
    querySelector() {
      return null;
    },
    insertAdjacentElement() {},
    closest() {
      return null;
    },
  };
}

function makeMockDocument({ titleEl, headingEl, htmlEl, attrEl, searchEl, optionLinks, i18nEl, bodyDataset = {}, extra = {} }) {
  const docListeners = {};
  const docClasses = new Set();
  const documentElement = {
    lang: 'en',
    classList: {
      add: (cls) => docClasses.add(cls),
      remove: (cls) => docClasses.delete(cls),
      contains: (cls) => docClasses.has(cls),
    },
  };
  const bySelectorAll = {
    '[data-locale-option]': optionLinks,
    '[data-t]': [titleEl, headingEl].filter(Boolean),
    '[data-th]': [htmlEl].filter(Boolean),
    '[data-ta]': [attrEl].filter(Boolean),
    '[data-search]': [searchEl].filter(Boolean),
  };
  const doc = {
    readyState: 'complete',
    title: titleEl ? titleEl.textContent : '',
    documentElement,
    body: { dataset: { locale: 'enUS', assetRoot: '../', siteRoot: '../', newLabel: 'BKDiablo', ...bodyDataset } },
    addEventListener(type, fn) {
      (docListeners[type] ||= []).push(fn);
    },
    dispatchEvent(evt) {
      for (const fn of docListeners[evt.type] || []) {
        fn(evt);
      }
      return true;
    },
    querySelectorAll(sel) {
      return extra.all?.[sel] || bySelectorAll[sel] || [];
    },
    querySelector(sel) {
      if (sel === '#wiki-i18n') return i18nEl;
      if (sel === 'title[data-t]') return titleEl;
      return extra.one?.[sel] || null;
    },
    createElement: (tag) => makeElement(tag),
    createTextNode: (text) => ({ textContent: String(text) }),
  };
  return { doc, docListeners, bySelectorAll };
}

test('WikiI18n switches enUS -> koKR -> enUS without extra enUS fetch and updates DOM/attrs/search', async () => {
  const titleEl = makeElement('title', { attrs: { 'data-t': '0' }, textContent: 'Items | BKDiablo Wiki' });
  const headingEl = makeElement('h1', { attrs: { 'data-t': '1' }, textContent: 'Items' });
  const htmlEl = makeElement('div', { attrs: { 'data-th': '2', class: 'sp-cell' }, innerHTML: 'Defense <span>+10</span>' });
  const attrEl = makeElement('nav', {
    attrs: { 'data-ta': 'aria-label:3,title:4', 'aria-label': 'Primary', title: 'Browse Items' },
  });
  const searchEl = makeElement('article', {
    attrs: { 'data-search': 'harlequin crest shako' },
    dataset: { search: 'harlequin crest shako' },
    textContent: '할리퀸 관모',
  });
  const optEn = makeElement('a', { attrs: { 'data-locale-option': 'enUS', class: 'is-active', 'aria-current': 'true' }, dataset: { localeOption: 'enUS' } });
  const optKo = makeElement('a', { attrs: { 'data-locale-option': 'koKR' }, dataset: { localeOption: 'koKR' } });
  const i18nEl = makeElement('script', { textContent: JSON.stringify({ 'status.modified': 'Modified', 'nav.items': 'Items' }) });

  const { doc, docListeners } = makeMockDocument({
    titleEl, headingEl, htmlEl, attrEl, searchEl,
    optionLinks: [optEn, optKo],
    i18nEl,
  });

  const store = {};
  const fetches = [];
  const locationObj = { href: 'https://example.test/wiki/items/?tier=elite#shako', search: '?tier=elite' };
  const historyObj = {
    replaceState(_s, _t, nextUrl) {
      locationObj.href = String(nextUrl);
      locationObj.search = new URL(locationObj.href).search;
    },
  };
  const context = {
    document: doc,
    window: {},
    location: locationObj,
    history: historyObj,
    localStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => { store[k] = String(v); },
    },
    URL,
    URLSearchParams,
    CustomEvent: function CustomEvent(type, init) {
      this.type = type;
      this.detail = init?.detail;
    },
    fetch: async (url) => {
      fetches.push(url);
      return {
        ok: true,
        json: async () => ({
          locale: 'koKR',
          html_lang: 'ko',
          label: '한국어',
          ui: { 'status.modified': '변경됨', 'nav.items': '아이템' },
          s: { '0': '아이템 | BKDiablo Wiki', '1': '아이템', '2': '방어력 <mark>+10</mark>', '3': '기본', '4': '아이템 찾기' },
        }),
      };
    },
  };
  vm.createContext(context);
  vm.runInContext(I18N_JS, context);

  const localeEvents = [];
  doc.addEventListener('wiki:localechange', (evt) => localeEvents.push(evt.detail.locale));

  const switchedKo = await context.window.WikiI18n.setLocale('koKR');
  assert.equal(switchedKo, true);
  assert.deepEqual(fetches, ['https://example.test/wiki/assets/locales/koKR.json']);
  assert.equal(titleEl.textContent, '아이템 | BKDiablo Wiki');
  assert.equal(doc.title, '아이템 | BKDiablo Wiki');
  assert.equal(headingEl.textContent, '아이템');
  assert.equal(htmlEl.innerHTML, '방어력 <mark>+10</mark>');
  assert.equal(attrEl.getAttribute('aria-label'), '기본');
  assert.equal(attrEl.getAttribute('title'), '아이템 찾기');
  assert.ok(searchEl.dataset.search.includes('harlequin crest shako'));
  assert.ok(searchEl.dataset.search.includes('할리퀸 관모'));
  assert.equal(doc.documentElement.lang, 'ko');
  assert.equal(optKo.classList.contains('is-active'), true);
  assert.equal(optEn.classList.contains('is-active'), false);
  assert.equal(store['wiki.locale'], 'koKR');
  assert.equal(new URL(locationObj.href).searchParams.get('lang'), 'koKR');
  assert.equal(new URL(locationObj.href).searchParams.get('tier'), 'elite');

  // Switching back to default enUS requires zero network fetches and restores everything cleanly
  const switchedEn = await context.window.WikiI18n.setLocale('enUS');
  assert.equal(switchedEn, true);
  assert.equal(fetches.length, 1);
  assert.equal(titleEl.textContent, 'Items | BKDiablo Wiki');
  assert.equal(headingEl.textContent, 'Items');
  assert.equal(htmlEl.innerHTML, 'Defense <span>+10</span>');
  assert.equal(attrEl.getAttribute('aria-label'), 'Primary');
  assert.equal(attrEl.getAttribute('title'), 'Browse Items');
  assert.equal(searchEl.dataset.search, 'harlequin crest shako');
  assert.equal(doc.documentElement.lang, 'en');
  assert.equal(new URL(locationObj.href).searchParams.has('lang'), false);
  assert.deepEqual(localeEvents, ['koKR', 'enUS']);

  // Cached koKR requires no second network fetch either
  await context.window.WikiI18n.setLocale('koKR');
  assert.equal(fetches.length, 1);
});

test('WikiI18n discards slow out-of-order fetch responses using request tokens', async () => {
  const headingEl = makeElement('h1', { attrs: { 'data-t': '1' }, textContent: 'Items' });
  const optEn = makeElement('a', { attrs: { 'data-locale-option': 'enUS' }, dataset: { localeOption: 'enUS' } });
  const optDe = makeElement('a', { attrs: { 'data-locale-option': 'deDE' }, dataset: { localeOption: 'deDE' } });
  const optKo = makeElement('a', { attrs: { 'data-locale-option': 'koKR' }, dataset: { localeOption: 'koKR' } });
  const { doc } = makeMockDocument({
    headingEl,
    optionLinks: [optEn, optDe, optKo],
    i18nEl: makeElement('script', { textContent: '{}' }),
  });

  let releaseDe;
  const deGate = new Promise((resolve) => { releaseDe = resolve; });
  const context = {
    document: doc,
    window: {},
    location: { href: 'https://example.test/wiki/', search: '' },
    URL,
    URLSearchParams,
    fetch: async (url) => {
      if (url.includes('deDE.json')) {
        await deGate;
        return { ok: true, json: async () => ({ locale: 'deDE', html_lang: 'de', ui: {}, s: { '1': 'Gegenstände' } }) };
      }
      return { ok: true, json: async () => ({ locale: 'koKR', html_lang: 'ko', ui: {}, s: { '1': '아이템' } }) };
    },
  };
  vm.createContext(context);
  vm.runInContext(I18N_JS, context);

  const pDe = context.window.WikiI18n.setLocale('deDE');
  const pKo = context.window.WikiI18n.setLocale('koKR');
  assert.equal(await pKo, true);
  assert.equal(headingEl.textContent, '아이템');

  releaseDe();
  assert.equal(await pDe, false);
  assert.equal(headingEl.textContent, '아이템');
  assert.equal(context.window.WikiI18n.getLocale(), 'koKR');
});

test('WikiI18n startup ?lang= integrates with site.js area index, skills.js, and compare-bt history.js', async () => {
  // 1. Area index + site.js integration
  const areaToolbar = makeElement('div', {
    attrs: {
      'data-area-index-url': '../data/areas-index.json',
      'data-immunity-meta': '{}',
      'data-ta': 'data-immunity-meta:10',
    },
    dataset: { areaIndexUrl: '../data/areas-index.json', immunityMeta: '{}' },
  });
  const areaRoot = makeElement('tbody');
  const areaCardRoot = makeElement('div');
  const areaCount = makeElement('span');
  const areaSearch = makeElement('input');
  const optEn = makeElement('a', { attrs: { 'data-locale-option': 'enUS' }, dataset: { localeOption: 'enUS' } });
  const optKo = makeElement('a', { attrs: { 'data-locale-option': 'koKR' }, dataset: { localeOption: 'koKR' } });
  const i18nEl = makeElement('script', {
    textContent: JSON.stringify({ 'areas.lvl_short': 'Lvl', 'areas.no_matches': 'No areas match.' }),
  });

  const extra = {
    all: {
      '[data-area-index-url]': [areaToolbar],
      '[data-avoid-immunity]': [],
      '[data-search]': [],
      '[data-t]': [],
      '[data-th]': [],
      '[data-ta]': [areaToolbar],
    },
    one: {
      '[data-area-index-url]': areaToolbar,
      '#area-index-root': areaRoot,
      '#area-card-root': areaCardRoot,
      '#area-result-count': areaCount,
      '#area-search': areaSearch,
    },
  };
  const { doc } = makeMockDocument({
    optionLinks: [optEn, optKo],
    i18nEl,
    extra,
  });

  const packKo = {
    locale: 'koKR',
    html_lang: 'ko',
    ui: { 'areas.lvl_short': '레벨', 'areas.no_matches': '일치하는 지역이 없습니다.', 'skills.visible_count': '{total}개 중 {visible}개' },
    s: {
      '10': JSON.stringify({ fire: { label: '화염', immunity_label: '화염 면역', chip_class: 'im-fire' } }),
      '20': '혼돈의 성역',
      '21': '4막',
      '22': '화염',
      '23': '화염 면역',
      '24': '망각의 기사',
    },
  };

  const context = {
    document: doc,
    window: {},
    location: { href: 'https://example.test/wiki/areas/?lang=koKR', search: '?lang=koKR' },
    URL,
    URLSearchParams,
    CustomEvent: function CustomEvent(type, init) {
      this.type = type;
      this.detail = init?.detail;
    },
    fetch: async (url) => {
      if (url.includes('koKR.json')) {
        return { ok: true, json: async () => packKo };
      }
      return {
        ok: true,
        json: async () => ([{
          level_id: 108,
          display_name: 'Chaos Sanctuary',
          display_name_tid: 20,
          act: 'Act IV',
          act_tid: 21,
          act_id: 4,
          area_level: 85,
          monster_density: 1200,
          elite_min: 4,
          elite_max: 6,
          elite_avg: 5,
          estimated_area_tiles: 0,
          has_super_chest: false,
          possible_immunities: ['fire'],
          immunity_labels: { fire: 'FI' },
          immunity_labels_tid: { fire: 22 },
          immunity_descriptions: { fire: 'Fire Immune' },
          immunity_descriptions_tid: { fire: 23 },
          monster_pool: [{ id: 'oblivion', name: 'Oblivion Knight', name_tid: 24, immunities: ['fire'] }],
          search_text: 'Chaos Sanctuary Act IV Oblivion Knight',
        }]),
      };
    },
    console,
  };
  vm.createContext(context);
  vm.runInContext(I18N_JS, context);
  vm.runInContext(SITE_JS, context);
  await vm.runInContext('wireAreaIndex()', context);
  await new Promise((resolve) => setTimeout(resolve, 10));

  assert.ok(areaRoot.innerHTML.includes('혼돈의 성역'));
  assert.ok(areaRoot.innerHTML.includes('4막'));
  assert.ok(areaRoot.innerHTML.includes('망각의 기사'));
  assert.ok(areaRoot.innerHTML.includes('레벨 85'));
  // Bilingual search finds Chaos Sanctuary by either English or Korean query while in koKR
  areaSearch.value = 'chaos';
  areaSearch.listeners.input[0]();
  assert.equal(areaCount.textContent, '1');
  areaSearch.value = '성역';
  areaSearch.listeners.input[0]();
  assert.equal(areaCount.textContent, '1');

  // Switch back to enUS restores English display
  await context.window.WikiI18n.setLocale('enUS');
  areaSearch.value = '';
  areaSearch.listeners.input[0]();
  assert.ok(areaRoot.innerHTML.includes('Chaos Sanctuary'));

  // 2. skills.js + history.js from compare-bt (assetRoot = '../../', siteRoot = '../')
  const heading = makeElement('h2');
  const select = makeElement('select');
  select.replaceChildren = () => { select.options = []; };
  select.append = (o) => { select.options.push(o); };
  const revContent = makeElement('div');
  const revSpan = makeElement('span', { attrs: { 'data-t': '31' }, textContent: 'Unique Helmet' });
  revContent.querySelectorAll = (sel) => (sel === '[data-t]' ? [revSpan] : []);
  const meta = makeElement('div');
  meta.replaceChildren = () => {};
  meta.append = () => {};
  const prevBtn = makeElement('button');
  const nextBtn = makeElement('button');
  const closeBtn = makeElement('button');
  const dialog = {
    open: false,
    showModal() { this.open = true; },
    close() { this.open = false; },
    addEventListener() {},
    querySelector: (sel) => ({
      '#item-revision-select': select,
      '#item-revision-content': revContent,
      '#item-revision-meta': meta,
      '#item-revision-prev': prevBtn,
      '#item-revision-next': nextBtn,
      '[data-close-revisions]': closeBtn,
      'h2': heading,
    })[sel] || null,
  };
  const skillResults = makeElement('span');
  const skillEmpty = makeElement('p');
  const skillSection = makeElement('section');
  const skillSearch = makeElement('input');
  skillSearch.value = '';
  const skillStatus = makeElement('select');
  skillStatus.value = 'all';
  skillStatus.options = [{ value: 'all' }];
  const skillReset = makeElement('button');
  const skillCard = makeElement('div', { attrs: { id: 'holy-bolt' }, dataset: { search: 'holy bolt', status: 'modified' } });
  const skillRoot = {
    style: { setProperty() {} },
    querySelector: (sel) => ({
      '#skill-search': skillSearch,
      '#skill-status': skillStatus,
      '#skill-results': skillResults,
      '#skill-empty': skillEmpty,
      '.item-family-section': skillSection,
      '#skill-reset-filters': skillReset,
    })[sel] || null,
    querySelectorAll: (sel) => (sel === '[data-skill-card]' ? [skillCard] : []),
  };
  const fetchedUrls = [];
  const docBt = makeMockDocument({
    optionLinks: [optEn, optKo],
    i18nEl: makeElement('script', { textContent: '{}' }),
    bodyDataset: { siteRoot: '../', assetRoot: '../../' },
    extra: {
      one: {
        '#item-revisions-dialog': dialog,
        '[data-skill-explorer]': skillRoot,
      },
    },
  });
  const ctxBt = {
    document: docBt.doc,
    window: { addEventListener() {} },
    location: { href: 'https://example.test/wiki/compare-bt/items/', search: '', hash: '' },
    history: { replaceState() {} },
    getComputedStyle: () => ({ position: 'static' }),
    URL,
    URLSearchParams,
    CustomEvent: function CustomEvent(type, init) {
      this.type = type;
      this.detail = init?.detail;
    },
    fetch: async (url) => {
      fetchedUrls.push(url);
      if (url.includes('koKR.json')) {
        return {
          ok: true,
          json: async () => ({
            locale: 'koKR',
            html_lang: 'ko',
            ui: { 'skills.visible_count': '{total}개 중 {visible}개', 'history.event.added': '추가됨' },
            s: { '30': '할리퀸 관모', '31': '유니크 투구' },
          }),
        };
      }
      return {
        ok: true,
        json: async () => ({
          title: 'Harlequin Crest',
          title_tid: 30,
          revisions: [{ date: '2026-01-01', short_commit: 'abc1234', kinds: ['added'], html: '<span data-t="31">Unique Helmet</span>', url: '#' }],
        }),
      };
    },
  };
  vm.createContext(ctxBt);
  vm.runInContext(I18N_JS, ctxBt);
  vm.runInContext(COMMON_JS, ctxBt);
  vm.runInContext(SKILLS_JS, ctxBt);
  vm.runInContext(HISTORY_JS, ctxBt);

  const trigger = { dataset: { revisionsPath: 'assets/item-revisions/abc1234.json' } };
  const clickEvt = {
    button: 0,
    target: { closest: (sel) => (sel === '[data-revisions-path]' ? trigger : null) },
    preventDefault() {},
  };
  for (const fn of docBt.docListeners.click || []) {
    await fn(clickEvt);
  }
  assert.equal(fetchedUrls[0], 'https://example.test/wiki/assets/item-revisions/abc1234.json');
  assert.equal(heading.textContent, 'Harlequin Crest');

  await ctxBt.window.WikiI18n.setLocale('koKR');
  assert.equal(fetchedUrls[1], 'https://example.test/wiki/assets/locales/koKR.json');
  assert.equal(skillResults.textContent, '1개 중 1개');
  assert.equal(heading.textContent, '할리퀸 관모');
  assert.equal(select.options[0].textContent, '2026-01-01 · abc1234 · 추가됨');
  assert.equal(revSpan.textContent, '유니크 투구');
});

test('WikiI18n stamps pack version, clears i18n-pending, avoids overwriting stored locale on shared ?lang=, and propagates ?lang= to internal links', async () => {
  // 1. Primary startup clears i18n-pending synchronously with zero fetch
  {
    const { doc } = makeMockDocument({
      optionLinks: [makeElement('a', { attrs: { 'data-locale-option': 'enUS' }, dataset: { localeOption: 'enUS' } })],
      i18nEl: makeElement('script', { textContent: '{}' }),
      bodyDataset: { localeV: 'deadbeef1234' },
    });
    doc.documentElement.classList.add('i18n-pending');
    vm.runInNewContext(I18N_JS, {
      document: doc,
      window: {},
      location: { href: 'https://example.test/wiki/', search: '' },
      URL,
      URLSearchParams,
    });
    assert.equal(doc.documentElement.classList.contains('i18n-pending'), false);
  }

  // 2. Shared ?lang=koKR fetches versioned pack, clears i18n-pending, preserves existing stored locale, and propagates ?lang=
  const headingEl = makeElement('h1', { attrs: { 'data-t': '1' }, textContent: 'Items' });
  const optEn = makeElement('a', { attrs: { 'data-locale-option': 'enUS' }, dataset: { localeOption: 'enUS' } });
  const optKo = makeElement('a', { attrs: { 'data-locale-option': 'koKR' }, dataset: { localeOption: 'koKR' } });
  const { doc, docListeners } = makeMockDocument({
    headingEl,
    optionLinks: [optEn, optKo],
    i18nEl: makeElement('script', { textContent: '{}' }),
    bodyDataset: { localeV: 'abc123def456' },
  });
  doc.documentElement.classList.add('i18n-pending');

  const store = { 'wiki.locale': 'frFR' };
  const fetches = [];
  const locationObj = { href: 'https://example.test/wiki/items/?lang=koKR', search: '?lang=koKR' };
  const historyObj = {
    replaceState(_s, _t, nextUrl) {
      locationObj.href = String(nextUrl);
      locationObj.search = new URL(locationObj.href).search;
    },
  };
  const context = {
    document: doc,
    window: {},
    location: locationObj,
    history: historyObj,
    localStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => { store[k] = String(v); },
    },
    URL,
    URLSearchParams,
    CustomEvent: function CustomEvent(type, init) {
      this.type = type;
      this.detail = init?.detail;
    },
    fetch: async (url) => {
      fetches.push(url);
      return {
        ok: true,
        json: async () => ({ locale: 'koKR', html_lang: 'ko', ui: {}, s: { '1': '아이템' } }),
      };
    },
  };
  vm.createContext(context);
  vm.runInContext(I18N_JS, context);
  await new Promise((resolve) => setTimeout(resolve, 10));

  assert.deepEqual(fetches, ['https://example.test/wiki/assets/locales/koKR.json?v=abc123def456']);
  assert.equal(doc.documentElement.classList.contains('i18n-pending'), false);
  // Shared ?lang=koKR must NOT clobber the visitor's saved frFR preference in localStorage.
  assert.equal(store['wiki.locale'], 'frFR');

  // Internal link click propagates ?lang=koKR while ignoring excluded/external/# links.
  const makeLink = (rawHref, extraAttrs = {}) => {
    const el = makeElement('a', { attrs: { href: rawHref, ...extraAttrs } });
    el.href = new URL(rawHref, locationObj.href).href;
    el.hasAttribute = (name) => Object.prototype.hasOwnProperty.call(extraAttrs, name);
    el.closest = (sel) => (sel === 'a[href]' ? el : null);
    return el;
  };
  const internalLink = makeLink('../recipes/?tier=elite#top');
  const hashLink = makeElement('a', { attrs: { href: '#section' } });
  hashLink.hasAttribute = () => false;
  hashLink.closest = (sel) => (sel === 'a[href]' ? hashLink : null);
  const externalLink = makeLink('https://github.com/ryan-reid/BT-BKDiff', { target: '_blank' });
  const compareLink = makeLink('../compare-bt/items/', { 'data-comparison-link': '' });

  for (const link of [internalLink, hashLink, externalLink, compareLink]) {
    for (const handler of docListeners.click || []) {
      handler({ target: { closest: (sel) => (sel === 'a[href]' ? link : null) } });
    }
  }
  const internalUrl = new URL(internalLink.href);
  assert.equal(internalUrl.searchParams.get('lang'), 'koKR');
  assert.equal(internalUrl.searchParams.get('tier'), 'elite');
  assert.equal(internalUrl.hash, '#top');
  assert.equal(hashLink.getAttribute('href'), '#section');
  assert.equal(new URL(externalLink.href).searchParams.has('lang'), false);
  assert.equal(new URL(compareLink.href).searchParams.has('lang'), false);

  // Explicit switcher click DOES persist to localStorage and strips synced ?lang= when switching back to enUS.
  await context.window.WikiI18n.setLocale('enUS');
  assert.equal(store['wiki.locale'], 'enUS');
  for (const handler of docListeners.click || []) {
    handler({ target: { closest: (sel) => (sel === 'a[href]' ? internalLink : null) } });
  }
  assert.equal(new URL(internalLink.href).searchParams.has('lang'), false);
});

test('wireAreaIndex re-reads immunityMeta after delayed fetch, wireMastSearch keeps ?lang=, and wireRunewordFilters applies localized ?runes=', async () => {
  // 1. Async race in wireAreaIndex: locale pack resolves BEFORE delayed areas-index.json fetch.
  {
    const areaToolbar = makeElement('div', {
      attrs: {
        'data-area-index-url': '../data/areas-index.json',
        'data-immunity-meta': JSON.stringify({ fire: { label: 'Fire', immunity_label: 'Immune to Fire', chip_class: 'im-fire' } }),
        'data-ta': 'data-immunity-meta:10',
      },
      dataset: {
        areaIndexUrl: '../data/areas-index.json',
        immunityMeta: JSON.stringify({ fire: { label: 'Fire', immunity_label: 'Immune to Fire', chip_class: 'im-fire' } }),
      },
    });
    const areaRoot = makeElement('tbody');
    const areaCardRoot = makeElement('div');
    const optEn = makeElement('a', { attrs: { 'data-locale-option': 'enUS' }, dataset: { localeOption: 'enUS' } });
    const optKo = makeElement('a', { attrs: { 'data-locale-option': 'koKR' }, dataset: { localeOption: 'koKR' } });
    const extra = {
      all: {
        '[data-area-index-url]': [areaToolbar],
        '[data-avoid-immunity]': [],
        '[data-search]': [],
        '[data-t]': [],
        '[data-th]': [],
        '[data-ta]': [areaToolbar],
      },
      one: {
        '[data-area-index-url]': areaToolbar,
        '#area-index-root': areaRoot,
        '#area-card-root': areaCardRoot,
      },
    };
    const { doc } = makeMockDocument({
      optionLinks: [optEn, optKo],
      i18nEl: makeElement('script', { textContent: '{}' }),
      extra,
    });
    let releaseAreas;
    const areasGate = new Promise((resolve) => { releaseAreas = resolve; });
    const context = {
      document: doc,
      window: {},
      location: { href: 'https://example.test/wiki/areas/?lang=koKR', search: '?lang=koKR' },
      URL,
      URLSearchParams,
      CustomEvent: function CustomEvent(type, init) {
        this.type = type;
        this.detail = init?.detail;
      },
      fetch: async (url) => {
        if (url.includes('koKR.json')) {
          return {
            ok: true,
            json: async () => ({
              locale: 'koKR',
              html_lang: 'ko',
              ui: {},
              s: { '10': JSON.stringify({ fire: { label: '화염', immunity_label: '화염 면역', chip_class: 'im-fire' } }) },
            }),
          };
        }
        await areasGate;
        // Intentionally omit area.immunity_labels / immunity_descriptions so wireAreaIndex falls back to immunityMeta
        return {
          ok: true,
          json: async () => ([{
            level_id: 1,
            display_name: 'Blood Moor',
            act: 'Act I',
            act_id: 0,
            area_level: 85,
            monster_density: 100,
            elite_min: 1,
            elite_max: 2,
            elite_avg: 1.5,
            estimated_area_tiles: 0,
            has_super_chest: false,
            possible_immunities: ['fire'],
            monster_pool: [],
            search_text: 'Blood Moor',
          }]),
        };
      },
      console,
    };
    vm.createContext(context);
    vm.runInContext(I18N_JS, context);
    vm.runInContext(SITE_JS, context);
    const wirePromise = vm.runInContext('wireAreaIndex()', context);
    await new Promise((resolve) => setTimeout(resolve, 10)); // koKR.json finishes first
    releaseAreas();
    await wirePromise;

    assert.ok(areaRoot.innerHTML.includes('화염'), `Expected Korean immunity label, got: ${areaRoot.innerHTML}`);
    assert.ok(areaRoot.innerHTML.includes('화염 면역'));
  }

  // 2. wireMastSearch preserves ?lang=koKR on Enter navigation to items/
  {
    const mastSearch = makeElement('input');
    mastSearch.value = 'Enigma';
    const { doc } = makeMockDocument({
      optionLinks: [],
      i18nEl: makeElement('script', { textContent: '{}' }),
      bodyDataset: { siteRoot: '' },
      extra: { one: { '#mast-search-input': mastSearch } },
    });
    const loc = { href: 'https://example.test/wiki/?lang=koKR', search: '?lang=koKR' };
    vm.runInNewContext(SITE_JS, {
      document: doc,
      window: { location: loc },
      location: loc,
      URL,
      URLSearchParams,
    });
    mastSearch.listeners.keydown[0]({ key: 'Enter' });
    const navUrl = new URL(loc.href);
    assert.equal(navUrl.pathname, '/wiki/items/');
    assert.equal(navUrl.searchParams.get('q'), 'Enigma');
    assert.equal(navUrl.searchParams.get('lang'), 'koKR');
  }

  // 3. wireRunewordFilters applies localized ?runes= query once wiki:localechange updates data-rune-terms
  {
    const toolbar = makeElement('div');
    const runeBtn = makeElement('button', {
      attrs: { 'data-rune-option': '', 'data-rune-code': 'r01', 'data-rune-terms': 'el rune|el' },
      dataset: { runeCode: 'r01', runeTerms: 'el rune|el' },
    });
    const rwCard = makeElement('div', {
      attrs: { 'data-runeword-card': '', 'data-runeword-title': 'Breath', 'data-rune-codes': 'r01', 'data-search': 'breath el' },
      dataset: { runewordTitle: 'Breath', runeCodes: 'r01', search: 'breath el' },
    });
    const rwCard2 = makeElement('div', {
      attrs: { 'data-runeword-card': '', 'data-runeword-title': 'Enigma', 'data-rune-codes': 'r31', 'data-search': 'enigma jah' },
      dataset: { runewordTitle: 'Enigma', runeCodes: 'r31', search: 'enigma jah' },
    });
    const emptyMsg = makeElement('p');
    const resultCount = makeElement('b');
    const selectedCount = makeElement('b');
    const { doc, docListeners } = makeMockDocument({
      optionLinks: [],
      i18nEl: makeElement('script', { textContent: '{}' }),
      extra: {
        one: {
          '[data-runeword-filters]': toolbar,
          '#runeword-result-count': resultCount,
          '#runeword-selected-count': selectedCount,
        },
        all: {
          '[data-rune-option]': [runeBtn],
          '[data-runeword-card]': [rwCard, rwCard2],
        },
      },
    });
    doc.createElement = () => emptyMsg;
    const loc = { href: 'https://example.test/wiki/runewords/?lang=koKR&runes=%EC%97%98', search: '?lang=koKR&runes=%EC%97%98' };
    vm.runInNewContext(SITE_JS, {
      document: doc,
      window: { location: loc },
      location: loc,
      URL,
      URLSearchParams,
    });
    assert.equal(selectedCount.textContent, '0');
    assert.equal(resultCount.textContent, '2');

    // Simulate i18n updating data-rune-terms and dispatching wiki:localechange
    runeBtn.dataset.runeTerms = '엘 룬|엘|el';
    docListeners['wiki:localechange'][0]();
    assert.equal(runeBtn.classList.contains('is-selected'), true);
    assert.equal(selectedCount.textContent, '1');
    assert.equal(resultCount.textContent, '1');
    assert.equal(rwCard.hidden, false);
    assert.equal(rwCard2.hidden, true);
  }
});

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

test('baseline switch keeps live search, query parameters and anchors', () => {
  const handlers = {};
  const link = {
    href: 'https://example.com/wiki/compare-bt/items/index.html',
    addEventListener: (event, handler) => { handlers[event] = handler; },
  };
  const search = {value: 'original'};
  const location = {search: '?q=original&extra=1', hash: '#first'};
  const document = {
    readyState: 'loading',
    addEventListener() {},
    querySelectorAll: () => [link],
    querySelector: () => search,
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/site.js'), 'utf8'),
    {document, window: {location}, URL});
  search.value = 'Grief & runes';
  location.hash = '#new-anchor';
  handlers.click();
  let target = new URL(link.href);
  assert.equal(target.pathname, '/wiki/compare-bt/items/index.html');
  assert.equal(target.searchParams.get('q'), 'Grief & runes');
  assert.equal(target.searchParams.get('extra'), '1');
  assert.equal(target.hash, '#new-anchor');
  search.value = '';
  handlers.auxclick();
  assert.equal(new URL(link.href).searchParams.has('q'), false);
});

test('locale switcher keeps live search, query parameters and anchors', () => {
  const handlers = {};
  const link = {
    href: 'https://example.com/wiki/koKR/items/index.html',
    addEventListener: (event, handler) => { handlers[event] = handler; },
  };
  const search = {value: 'Runes'};
  const location = {search: '?tier=elite', hash: '#enigma'};
  const document = {
    readyState: 'loading',
    addEventListener() {},
    querySelectorAll: (selector) => (selector.includes('[data-locale-link]') ? [link] : []),
    querySelector: (selector) => (selector.includes('#page-search') ? search : null),
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/site.js'), 'utf8'),
    {document, window: {location}, URL});
  search.value = '수수께끼';
  location.hash = '#runeword-enigma';
  handlers.click();
  const target = new URL(link.href);
  assert.equal(target.pathname, '/wiki/koKR/items/index.html');
  assert.equal(target.searchParams.get('tier'), 'elite');
  assert.equal(target.searchParams.get('q'), '수수께끼');
  assert.equal(target.hash, '#runeword-enigma');
});

test('baseline switch preserves ?lang query parameter across wiki:localechange', () => {
  const linkHandlers = {};
  const docHandlers = {};
  const link = {
    href: 'https://example.com/wiki/compare-bt/items/index.html',
    addEventListener: (event, handler) => { linkHandlers[event] = handler; },
  };
  const search = {value: 'Enigma'};
  const location = {search: '?lang=koKR&tier=elite', hash: '#enigma'};
  const document = {
    readyState: 'loading',
    addEventListener: (event, handler) => { docHandlers[event] = handler; },
    querySelectorAll: (selector) => (selector.includes('[data-comparison-link]') ? [link] : []),
    querySelector: (selector) => (selector.includes('#page-search') ? search : null),
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/site.js'), 'utf8'),
    {document, window: {location}, URL});
  assert.equal(new URL(link.href).searchParams.get('lang'), 'koKR');
  location.search = '?lang=deDE&tier=elite';
  docHandlers['wiki:localechange']();
  const target = new URL(link.href);
  assert.equal(target.searchParams.get('lang'), 'deDE');
  assert.equal(target.searchParams.get('tier'), 'elite');
  assert.equal(target.searchParams.get('q'), 'Enigma');
  assert.equal(target.hash, '#enigma');
});

test('header search ranks exact, prefix, word-start, then substring matches and builds links', () => {
  const location = {search: '?lang=koKR', hash: '', href: 'https://example.com/wiki/items/'};
  const context = {
    document: {readyState: 'loading', addEventListener() {}, querySelectorAll: () => [], querySelector: () => null},
    window: {location},
    URL,
    URLSearchParams,
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/site.js'), 'utf8'), context);
  const entry = (name, url = 'items/?q=') => ({name, norm: name.toLowerCase(), kind: 'unique', url});
  const entries = [entry('Baalbane'), entry("Ars Tor'Baalos"), entry('Baal'), entry("Baal's Eye"), entry('Lord Baal Shard')];
  const ranked = [...context.rankSearchEntries(entries, 'baal', 10)].map((e) => e.name);
  assert.deepEqual(ranked, ['Baal', 'Baalbane', "Baal's Eye", "Ars Tor'Baalos", 'Lord Baal Shard']);
  assert.equal(context.rankSearchEntries(entries, 'baal', 2).length, 2);

  const href = context.searchEntryHref(entry("Baal's Eye", 'misc/?q='), '../');
  assert.equal(new URL(href).pathname, '/wiki/misc/');
  assert.equal(new URL(href).searchParams.get('q'), "Baal's Eye");
  assert.equal(new URL(href).searchParams.get('lang'), 'koKR');
  assert.equal(context.searchEntryHref(entry('Frozen Orb', 'classes/sorceress/#frozen-orb'), '../'),
    'https://example.com/wiki/classes/sorceress/?lang=koKR#frozen-orb');
});

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const COMMON_JS = fs.readFileSync(
  path.join(__dirname, "../scripts/d2lib/wiki_assets/common.js"),
  "utf8"
);

function loadCommon(overrides = {}) {
  const ctx = {
    URL,
    URLSearchParams,
    console,
    ...overrides,
  };
  ctx.globalThis = ctx;
  vm.runInNewContext(COMMON_JS, ctx);
  return ctx.WikiCommon;
}

test("WikiCommon escapeHtml and normalizeText handle entities, diacritics, and spacing", () => {
  const common = loadCommon();
  assert.equal(common.escapeHtml('<a href="x&y">\'z\'</a>'), "&lt;a href=&quot;x&amp;y&quot;&gt;&#39;z&#39;&lt;/a&gt;");
  assert.equal(common.normalizeText("  Été   de\tFeu  "), "ete de feu");
});

test("WikiCommon tUi delegates to WikiI18n and falls back cleanly to #wiki-i18n", () => {
  const inlineDoc = {
    querySelector(sel) {
      return sel === "#wiki-i18n"
        ? { textContent: JSON.stringify({ "skills.tracked_effects": "{count} effets suivis" }) }
        : null;
    },
  };
  const noI18n = loadCommon({ document: inlineDoc, window: {} });
  assert.equal(noI18n.tUi("skills.tracked_effects", "{count} tracked effects", { count: 4 }), "4 effets suivis");
  assert.equal(noI18n.tUi("missing.key", "Hello {name}", { name: "D2" }), "Hello D2");

  const withI18n = loadCommon({
    document: inlineDoc,
    window: {
      WikiI18n: {
        tUi: (k, fb, vars) => `i18n:${k}:${fb}:${vars && vars.count}`,
        getLocale: () => "koKR",
        getDefaultLocale: () => "enUS",
      },
    },
  });
  assert.equal(withI18n.tUi("k", "fb", { count: 2 }), "i18n:k:fb:2");
  assert.equal(withI18n.activeLocaleCode(), "koKR");
  assert.equal(withI18n.defaultLocaleCode(), "enUS");
});

test("WikiCommon resolveString supports fallbackToKey true and false", () => {
  const common = loadCommon();
  const map = { foo: "Bar" };
  assert.equal(common.resolveString(map, "foo"), "Bar");
  assert.equal(common.resolveString(map, "missing"), "missing");
  assert.equal(common.resolveString(map, "missing", "Fallback"), "Fallback");
  assert.equal(common.resolveString(map, "missing", "", false), "");
});

test("WikiCommon highlightComparison supports single-side toggle and statusBadgeLabel", () => {
  const common = loadCommon();
  assert.equal(common.highlightComparison("", "10", "new", "modified"), '<span class="diff-empty">&mdash;</span>');
  assert.equal(common.highlightComparison("+10 Str", "", "new", "added"), '<mark class="diff-token diff-token-new">+10 Str</mark>');
  assert.equal(
    common.highlightComparison("+10 Str", "", "new", "added", { highlightSingleSide: false }),
    "+10 Str"
  );
  assert.equal(
    common.highlightComparison("+10 Str", "+5 Str", "new", "modified"),
    '+<mark class="diff-token diff-token-new">10</mark> Str'
  );
  assert.equal(common.statusBadgeLabel("added", "BKDiablo"), "BKDiablo Only");
  assert.equal(common.statusBadgeLabel("changed", "BKDiablo"), "Changed");
});

test("WikiCommon createStringsLoader caches inline bootstrap and fetched locale packs", async () => {
  let fetches = 0;
  const common = loadCommon({
    document: {
      body: { dataset: { locale: "enUS" } },
      querySelector(sel) {
        return sel === "#items-strings" ? { textContent: JSON.stringify({ key1: "One" }) } : null;
      },
    },
    fetch: async (url) => {
      fetches += 1;
      assert.equal(url, "assets/locales/items/frFR.json");
      return { ok: true, json: async () => ({ key1: "Un" }) };
    },
  });
  const loader = common.createStringsLoader("assets/locales/items/", "#items-strings");
  assert.deepEqual(JSON.parse(JSON.stringify(await loader("enUS"))), { key1: "One" });
  assert.equal(fetches, 0);
  const [a, b] = await Promise.all([loader("frFR"), loader("frFR")]);
  assert.equal(fetches, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(a)), { key1: "Un" });
  assert.deepEqual(JSON.parse(JSON.stringify(b)), { key1: "Un" });
});

test("WikiCommon onSearchInput debounces text/search fields but not selects", () => {
  const timers = [];
  const common = loadCommon({
    setTimeout: (fn, ms) => { timers.push({ fn, ms, live: true }); return timers.length - 1; },
    clearTimeout: (id) => { if (timers[id]) timers[id].live = false; },
  });
  const field = (type) => {
    const el = { type, listeners: [], addEventListener(name, fn) { this.listeners.push([name, fn]); } };
    el.fire = () => el.listeners.forEach(([, fn]) => fn({ type: "input" }));
    return el;
  };
  const runDue = () => timers.filter((t) => t.live).forEach((t) => { t.live = false; t.fn(); });

  let searches = 0;
  const search = field("search");
  common.onSearchInput(search, () => { searches += 1; });
  search.fire(); search.fire(); search.fire();
  assert.equal(searches, 0, "nothing runs while typing");
  runDue();
  assert.equal(searches, 1, "one render after typing pauses");
  assert.equal(timers[0].ms, 150);

  let selects = 0;
  const select = field("select-one");
  common.onSearchInput(select, () => { selects += 1; });
  select.fire();
  assert.equal(selects, 1, "selects stay immediate");

  common.onSearchInput(null, () => {});  // missing elements are ignored
});

test("WikiCommon columnLabels/labelledCell copy header text onto cells for phone cards", () => {
  const common = loadCommon();
  const heads = [{ textContent: " Monster " }, { textContent: 'HP "Hell"' }];
  const table = { querySelectorAll: (sel) => (sel === "thead th" ? heads : []) };
  const tbody = { closest: (sel) => (sel === "table" ? table : null) };
  const labels = common.columnLabels(tbody);
  assert.deepEqual(Array.from(labels), ["Monster", 'HP "Hell"']);
  assert.equal(common.labelledCell(labels, 0, "name-cell"), '<td class="name-cell" data-label="Monster">');
  assert.equal(common.labelledCell(labels, 1), '<td data-label="HP &quot;Hell&quot;">');
  assert.equal(common.labelledCell(labels, 5), "<td>", "no label past the header");
  assert.deepEqual(Array.from(common.columnLabels({})), [], "detached elements give no labels");
});

test("WikiCommon renderInPages builds blocks a page at a time and reveals linked blocks", () => {
  const common = loadCommon();
  const inserted = [];
  const section = { hidden: true };
  const button = { textContent: "", handlers: [], addEventListener(_, fn) { this.handlers.push(fn); } };
  const more = {
    hidden: false,
    querySelector: () => button,
    insertAdjacentHTML: (pos, html) => inserted.push(["root", html]),
  };
  const slot = {
    insertAdjacentHTML: (pos, html) => inserted.push(["slot", html]),
    closest: (sel) => (sel === "[hidden]" && section.hidden ? section : null),
  };
  const root = {
    innerHTML: "",
    querySelector: (sel) => (sel === "[data-wiki-more]" ? more : sel === '[data-slot="a"]' ? slot : null),
  };
  let built = 0;
  const block = (name, slotName) => ({ slot: slotName, render: () => { built += 1; return `<${name}>`; } });
  const blocks = [block("1", "a"), block("2", "a"), block("3"), block("4"), block("5")];

  common.renderInPages(root, "<shell>", blocks, { pageSize: 2, moreLabel: (left) => `more:${left}` });
  assert.match(root.innerHTML, /^<shell><div class="wiki-more"/);
  assert.equal(built, 2, "only the first page is built");
  assert.deepEqual(inserted, [["slot", "<1><2>"]], "consecutive blocks for one slot go in one insert");
  assert.equal(section.hidden, false, "a slot's hidden section is revealed when it gets blocks");
  assert.equal(button.textContent, "more:3");

  button.handlers[0]();
  assert.equal(built, 4);
  assert.deepEqual(inserted[1], ["root", "<3><4>"], "unslotted blocks go before the sentinel");

  button.handlers[0]();
  assert.equal(built, 5);
  assert.equal(more.hidden, true, "sentinel hides when everything is shown");

  built = 0;
  common.renderInPages(root, "", blocks, { pageSize: 2, revealIndex: 4 });
  assert.equal(built, 5, "revealIndex renders through the linked block");
});

test("WikiCommon createStringsLoader fetches the default locale when the page embeds an empty pack", async () => {
  const urls = [];
  const common = loadCommon({
    document: {
      body: { dataset: { locale: "enUS" } },
      querySelector(sel) {
        return sel === "#references-strings" ? { textContent: "{}" } : null;
      },
    },
    fetch: async (url) => {
      urls.push(url);
      return { ok: true, json: async () => ({ "ref:1": "Act 5" }) };
    },
  });
  const loader = common.createStringsLoader("assets/locales/references/", "#references-strings");
  const [a, b] = await Promise.all([loader("enUS"), loader("enUS")]);
  assert.deepEqual(urls, ["assets/locales/references/enUS.json"], "one request, shared by concurrent callers");
  assert.equal(a["ref:1"], "Act 5");
  assert.equal(b, a);
});

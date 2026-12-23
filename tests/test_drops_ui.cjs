const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeControl(attrs = {}) {
  const listeners = {};
  const classes = new Set();
  if (attrs.active) classes.add("is-active");
  return {
    value: attrs.value || "",
    textContent: attrs.textContent || "",
    innerHTML: "",
    dataset: { ...(attrs.dataset || {}) },
    attributes: { ...(attrs.attributes || {}) },
    classList: {
      toggle(name, flag) {
        if (flag) classes.add(name);
        else classes.delete(name);
      },
      contains(name) {
        return classes.has(name);
      },
    },
    setAttribute(name, val) {
      this.attributes[name] = String(val);
    },
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(this.attributes, name)
        ? this.attributes[name]
        : null;
    },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    dispatchEvent(evt) {
      for (const fn of listeners[evt.type] || []) {
        fn(evt);
      }
    },
  };
}

function loadDropsHarness({ mode, domainPayload }) {
  const enStrings = {
    "base.7gm": "Thunder Maul",
    "base.ci3": "Diadem",
    "base.gld": "Gold",
    "Mindrend": "Skull Splitter",
    "Thunder One": "Thunder One",
    "Bright Circlet": "Bright Circlet",
    "Dim Circlet": "Dim Circlet",
    "Diablo": "Diablo",
    "The Countess": "The Countess",
    "itype.bow": "Bow",
  };
  const koStrings = {
    "base.7gm": "천둥 망치",
    "base.ci3": "다이어뎀",
    "base.gld": "골드",
    "Mindrend": "해골 분쇄기",
    "Thunder One": "천둥 일격",
    "Bright Circlet": "빛나는 서클릿",
    "Dim Circlet": "어두운 서클릿",
    "Diablo": "디아블로",
    "The Countess": "백작",
  };

  const btnAll = makeControl({ active: true, dataset: { dropsFilter: "all" } });
  const btnSet = makeControl({ dataset: { dropsFilter: "set" } });
  const btnUnique = makeControl({ dataset: { dropsFilter: "unique" } });
  const searchEl = makeControl();

  const selectors = {
    "#drops-strings": makeControl({ textContent: JSON.stringify(enStrings) }),
  };
  if (mode === "weights") {
    selectors["#drops-weights-root"] = makeControl({
      dataset: {
        dropsUrl: "../data/drop-weights.json",
        dropsStringsRoot: "../assets/locales/drops/",
      },
    });
    selectors["#drops-search"] = searchEl;
  } else {
    selectors["#drop-sources-root"] = makeControl({
      dataset: {
        dropSourcesUrl: "../../data/drop-sources.json",
        dropsStringsRoot: "../../assets/locales/drops/",
      },
    });
    selectors["#drop-sources-tbody"] = makeControl();
    selectors["#drop-sources-search"] = searchEl;
  }

  const docListeners = {};
  const fetchCalls = [];
  let activeLocale = "enUS";

  const context = {
    URLSearchParams,
    console,
    location: { search: "" },
    document: {
      readyState: "complete",
      body: { dataset: { locale: "enUS" } },
      querySelector: (sel) => selectors[sel] || null,
      querySelectorAll: (sel) => (sel === "[data-drops-filter]" && mode === "weights" ? [btnAll, btnSet, btnUnique] : []),
      addEventListener(type, fn) {
        docListeners[type] = docListeners[type] || [];
        docListeners[type].push(fn);
      },
    },
    window: {
      WikiI18n: {
        getLocale: () => activeLocale,
        getDefaultLocale: () => "enUS",
        tUi: (key, fallback, vars) => {
          let txt = String(fallback ?? key);
          if (activeLocale === "koKR") {
            const koUi = {
              "quality.unique": "유니크",
              "quality.set": "세트",
              "drops.candidates_summary": "{quality} 후보:",
              "drops.total_weight": "총 가중치 {weight}.",
              "drop_sources.count_inline": ", 개수 {prob}",
              "drop_sources.weight_inline": ", 가중치 {prob}",
              "drop_sources.nested_count": "상위 풀, 개수 {prob}",
              "drop_sources.nested_weight": "상위 풀, 가중치 {prob}",
              "drop_sources.more_entries": "+{count}개 항목 더",
              "drop_sources.more_sources": "+{count}개 소스 더",
            };
            if (Object.prototype.hasOwnProperty.call(koUi, key)) {
              txt = koUi[key];
            }
          }
          if (vars) {
            for (const [k, v] of Object.entries(vars)) {
              txt = txt.replaceAll(`{${k}}`, String(v));
            }
          }
          return txt;
        },
      },
    },
    fetch: async (url) => {
      fetchCalls.push(url);
      if (url.endsWith("drop-weights.json") || url.endsWith("drop-sources.json")) {
        return { ok: true, json: async () => domainPayload };
      }
      if (url.endsWith("koKR.json")) {
        return { ok: true, json: async () => koStrings };
      }
      return { ok: false, json: async () => ({}) };
    },
  };
  context.window.document = context.document;

  const commonCode = fs.readFileSync(
    path.join(__dirname, "..", "scripts", "d2lib", "wiki_assets", "common.js"),
    "utf8",
  );
  const code = fs.readFileSync(
    path.join(__dirname, "..", "scripts", "d2lib", "wiki_assets", "drops.js"),
    "utf8",
  );
  vm.runInNewContext(`${commonCode}\n${code}`, context);

  return {
    selectors,
    btnAll,
    btnSet,
    btnUnique,
    searchEl,
    fetchCalls,
    async switchLocale(loc) {
      activeLocale = loc;
      context.document.body.dataset.locale = loc;
      for (const fn of docListeners["wiki:localechange"] || []) {
        await fn({ type: "wiki:localechange", detail: { locale: loc } });
      }
      await new Promise((r) => setTimeout(r, 15));
    },
  };
}

test("drops.js renders drop weights from locale-neutral JSON, filters quality & search, and swaps locale in place", async () => {
  const weightsPayload = {
    schema_version: 1,
    summary: { set_pools: 1, unique_pools: 1, total_pools: 2 },
    groups: [
      {
        id: "unique-7gm",
        quality: "unique",
        base_code: "7gm",
        base_name_key: "base.7gm",
        candidate_count: 2,
        total_weight: 4,
        max_chance: 75.0,
        candidates: [
          { id: "Mindrend", name_key: "Mindrend", fallback_name: "Mindrend", weight: 3, chance: 75.0, level: "85", level_req: "70" },
          { id: "Thunder One", name_key: "Thunder One", fallback_name: "Thunder One", weight: 1, chance: 25.0, level: "90", level_req: "80" },
        ],
      },
      {
        id: "set-ci3",
        quality: "set",
        base_code: "ci3",
        base_name_key: "base.ci3",
        candidate_count: 2,
        total_weight: 21,
        max_chance: 95.238,
        candidates: [
          { id: "Bright Circlet", name_key: "Bright Circlet", fallback_name: "Bright Circlet", weight: 20, chance: 95.238, level: "40", level_req: "30" },
          { id: "Dim Circlet", name_key: "Dim Circlet", fallback_name: "Dim Circlet", weight: 1, chance: 4.762, level: "80", level_req: "65" },
        ],
      },
    ],
  };

  const h = loadDropsHarness({ mode: "weights", domainPayload: weightsPayload });
  await new Promise((r) => setTimeout(r, 15));

  const root = h.selectors["#drops-weights-root"];
  assert.match(root.innerHTML, /Thunder Maul/);
  assert.match(root.innerHTML, /Skull Splitter/);
  assert.match(root.innerHTML, /75\.0%/);
  assert.match(root.innerHTML, /Bright Circlet/);
  assert.match(root.innerHTML, /95\.2%/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("drop-weights.json")).length, 1);

  h.btnSet.dispatchEvent({ type: "click" });
  assert.doesNotMatch(root.innerHTML, /Thunder Maul/);
  assert.match(root.innerHTML, /Diadem/);

  h.btnAll.dispatchEvent({ type: "click" });
  await h.switchLocale("koKR");
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("drop-weights.json")).length, 1);
  assert.match(root.innerHTML, /천둥 망치/);
  assert.match(root.innerHTML, /해골 분쇄기/);
  assert.match(root.innerHTML, /다이어뎀/);
  assert.match(root.innerHTML, /유니크/);

  h.searchEl.value = "해골 분쇄기";
  h.searchEl.dispatchEvent({ type: "input" });
  assert.match(root.innerHTML, /해골 분쇄기/);
  assert.doesNotMatch(root.innerHTML, /다이어뎀/);
});

test("drops.js renders drop sources with guaranteed counts, overflow summaries, and in-place locale swaps", async () => {
  const manyEntries = Array.from({ length: 6 }, (_, i) => ({
    slot: i + 1,
    code: i === 0 ? "gld" : `tok_${i}`,
    kind: i === 0 ? "item" : "token",
    label_key: i === 0 ? "base.gld" : `tok_${i}`,
    prob: String(i + 2),
    modifiers: i === 0 ? "mul=1280" : "",
    source_kind: i === 0 ? "misc" : "token",
  }));
  const sourcesPayload = {
    schema_version: 1,
    summary: { total_treasure_classes: 2, direct_item_refs: 1, nested_tc_refs: 1, monster_source_refs: 1, superunique_source_refs: 1 },
    rows: [
      {
        name: "Countess",
        group: "1",
        level: "12",
        picks: "-2",
        guaranteed_picks: true,
        no_drop: "0",
        quality_weights: [{ quality: "unique", value: "800" }],
        entries: manyEntries,
        sources: [
          { kind: "monster", name_key: "Diablo", label: "Hell" },
          { kind: "superunique", name_key: "The Countess", label: "Hell" },
        ],
      },
      {
        name: "Countess Rune",
        group: "",
        level: "",
        picks: "1",
        guaranteed_picks: false,
        no_drop: "",
        quality_weights: [],
        entries: [
          { slot: 1, code: "Mindrend", kind: "item", label_key: "Mindrend", prob: "4", modifiers: "", source_kind: "unique" },
        ],
        sources: [
          { kind: "parent", name_key: "Countess", prob: "2", guaranteed: true },
        ],
      },
    ],
  };

  const h = loadDropsHarness({ mode: "sources", domainPayload: sourcesPayload });
  await new Promise((r) => setTimeout(r, 15));

  const tbody = h.selectors["#drop-sources-tbody"];
  assert.match(tbody.innerHTML, /Countess/);
  assert.match(tbody.innerHTML, /Gold/);
  assert.match(tbody.innerHTML, /, count 2, mul=1280/);
  assert.match(tbody.innerHTML, /\+1 more entries/);
  assert.match(tbody.innerHTML, /Nested parent, count 2/);
  assert.match(tbody.innerHTML, /Diablo/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("drop-sources.json")).length, 1);

  await h.switchLocale("koKR");
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("drop-sources.json")).length, 1);
  assert.match(tbody.innerHTML, /골드/);
  assert.match(tbody.innerHTML, /, 개수 2, mul=1280/);
  assert.match(tbody.innerHTML, /디아블로/);
  assert.match(tbody.innerHTML, /백작/);
  assert.match(tbody.innerHTML, /상위 풀, 개수 2/);
  assert.match(tbody.innerHTML, /\+1개 항목 더/);

  h.searchEl.value = "백작";
  h.searchEl.dispatchEvent({ type: "input" });
  assert.match(tbody.innerHTML, /Countess/);
  assert.doesNotMatch(tbody.innerHTML, /해골 분쇄기/);
});

test("drops.js names item-group tokens (bow45 -> Bow (item level 43-45)) and keeps the code as secondary text", async () => {
  const payload = {
    schema_version: 1,
    summary: {},
    rows: [{
      name: "Act 1 (H) Bow A", group: "3", level: "66", picks: "1", guaranteed_picks: false, no_drop: "", quality_weights: [],
      entries: [
        { slot: 1, code: "bow45", kind: "token", label_key: "bow45", prob: "1", modifiers: "", source_kind: "token", token_type: "bow", token_level: 45 },
        { slot: 2, code: "zzz9", kind: "token", label_key: "zzz9", prob: "1", modifiers: "", source_kind: "token", token_type: "zzz", token_level: 9 },
      ],
      sources: [],
    }],
  };
  const h = loadDropsHarness({ mode: "sources", domainPayload: payload });
  await new Promise((r) => setTimeout(r, 15));
  const html = h.selectors["#drop-sources-tbody"].innerHTML;
  assert.match(html, /<strong>Bow \(item level 43-45\)<\/strong> <small>bow45, weight 1<\/small>/);
  // Unknown item type: falls back to the raw code.
  assert.match(html, /<strong>zzz9<\/strong>/);
});

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeControl(attrs = {}) {
  const listeners = {};
  return {
    value: attrs.value || "",
    textContent: attrs.textContent || "",
    innerHTML: "",
    dataset: { ...(attrs.dataset || {}) },
    attributes: { ...(attrs.attributes || {}) },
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

function loadMiscHarness({ mode, domainPayload, packedLocaleV = "" }) {
  const enStrings = {
    "bct": "Crafting Tablet",
    "gpg": "Perfect Emerald",
    "r01": "El Rune",
    "cat.label.crafting": "Crafting",
    "cat.label.gems": "Gems",
    "cat.label.runes": "Runes",
    "slot.label.weapon": "Weapons",
    "slot.label.helm": "Armor/Helms",
    "slot.label.shield": "Shields",
    "fx:old10": "+10 to Dexterity",
    "fx:new15": "+15 to Dexterity",
    "fx:helm12": "+12 to Dexterity",
    "fx:rune5": "+5 to Dexterity",
  };
  const zhStrings = {
    "bct": "製作石板",
    "gpg": "完美綠寶石",
    "r01": "1號符文 艾爾",
    "cat.label.crafting": "Crafting",
    "cat.label.gems": "寶石",
    "cat.label.runes": "符文",
    "slot.label.weapon": "武器",
    "slot.label.helm": "護甲/頭盔",
    "slot.label.shield": "盾牌",
    "fx:old10": "+10 點敏捷",
    "fx:new15": "+15 點敏捷",
    "fx:helm12": "+12 點敏捷",
    "fx:rune5": "+5 點敏捷",
  };

  const searchEl = makeControl();
  const selectors = {
    "#misc-strings": makeControl({ textContent: JSON.stringify(enStrings) }),
  };
  if (mode === "misc") {
    selectors["#misc-root"] = makeControl({
      dataset: {
        miscUrl: "../data/misc.json",
        miscStringsRoot: "../assets/locales/misc/",
        newLabel: "BKDiablo",
      },
    });
    selectors["#misc-search"] = searchEl;
  } else {
    selectors["#gems-runes-root"] = makeControl({
      dataset: {
        gemsRunesUrl: "../data/gems-runes.json",
        miscStringsRoot: "../assets/locales/misc/",
        oldLabel: "Retail",
        newLabel: "BKDiablo",
      },
    });
    selectors["#gems-runes-search"] = searchEl;
  }

  const docListeners = {};
  const fetchCalls = [];
  let activeLocale = "enUS";

  const bodyDataset = {
    locale: "enUS",
    siteRoot: "../",
    assetRoot: "../",
  };
  if (packedLocaleV) {
    bodyDataset.localeV = packedLocaleV;
  }

  const context = {
    URLSearchParams,
    console,
    location: { search: "" },
    document: {
      readyState: "complete",
      body: { dataset: bodyDataset },
      querySelector: (sel) => selectors[sel] || null,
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
          if (activeLocale === "zhTW") {
            const zhUi = {
              "status.mod_only": "{new_label} 限定",
              "stat.base_level": "基礎等級",
              "gems.socket_effects": "鑲嵌效果",
              "misc.th_item": "物品",
              "misc.group.crafting.title": "製作材料",
              "history.view_revisions": "查看物品修訂紀錄",
            };
            if (Object.prototype.hasOwnProperty.call(zhUi, key)) {
              txt = zhUi[key];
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
      if (url.endsWith("misc.json") || url.endsWith("gems-runes.json")) {
        return { ok: true, json: async () => domainPayload };
      }
      if (url.endsWith("zhTW.json")) {
        return { ok: true, json: async () => zhStrings };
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
    path.join(__dirname, "..", "scripts", "d2lib", "wiki_assets", "misc.js"),
    "utf8",
  );
  vm.runInNewContext(`${commonCode}\n${code}`, context);

  return {
    selectors,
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

test("misc.js renders Materials from locale-neutral JSON, filters live, and swaps locale without re-fetching JSON", async () => {
  const miscPayload = {
    schema_version: 1,
    summary: { groups: 1, items: 1 },
    groups: [
      {
        category_key: "crafting",
        anchor: "crafting",
        order: 30,
        summary_fallback: "Core crafting inputs.",
        source_categories: ["Crafting"],
        members: [
          {
            code: "bct",
            name_key: "bct",
            fallback_name: "Crafting Tablet",
            desc_key: "",
            icon_key: "invbct",
            icon_src: "assets/item-icons/bct.png",
            level: 1,
            level_req: 0,
            stackable: true,
            max_stack: 50,
            cost: 500,
            status: "added",
            socket_slots: [],
          },
        ],
      },
    ],
  };

  const h = loadMiscHarness({ mode: "misc", domainPayload: miscPayload });
  await new Promise((r) => setTimeout(r, 15));

  const root = h.selectors["#misc-root"];
  assert.match(root.innerHTML, /Crafting Tablet/);
  assert.match(root.innerHTML, /<h2 class="group-title">Crafting<\/h2>/);
  assert.match(root.innerHTML, /BKDiablo Only/);
  assert.match(root.innerHTML, /Max: 50/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("misc.json")).length, 1);

  await h.switchLocale("zhTW");
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("misc.json")).length, 1);
  assert.match(root.innerHTML, /製作石板/);
  assert.match(root.innerHTML, /BKDiablo 限定/);

  h.searchEl.value = "不存在";
  h.searchEl.dispatchEvent({ type: "input" });
  assert.match(root.innerHTML, /No matching entries/);
});

test("misc.js renders Gems & Runes comparisons, history trigger paths, and swaps locale in place", async () => {
  const gemsPayload = {
    schema_version: 1,
    summary: { groups: 2, items: 2 },
    groups: [
      {
        category_key: "gems",
        anchor: "gems",
        order: 20,
        summary_fallback: "Socketable gems.",
        source_categories: ["gem"],
        members: [
          {
            code: "gpg",
            name_key: "gpg",
            fallback_name: "Perfect Emerald",
            desc_key: "",
            icon_src: "assets/item-icons/gpg.png",
            status: "modified",
            comparison_state: "modified",
            stat_diffs: [
              { key: "level", old: "15", new: "18", status: "changed" },
            ],
            socket_slots: [
              { slot: "weapon", current_fx_key: "fx:new15", baseline_fx_key: "fx:old10", status: "changed" },
              { slot: "helm", current_fx_key: "fx:helm12", baseline_fx_key: "fx:helm12", status: "same" },
            ],
            history: {
              coverage: "complete",
              events_count: 1,
              gaps_count: 0,
              revisions_file: "abc123.json",
              last_change: { date: "2026-10-01", short_commit: "deadbee", timestamp: "2026-10-01T00:00:00Z", url: "https://example.test/commit" },
            },
          },
        ],
      },
      {
        category_key: "runes",
        anchor: "runes",
        order: 10,
        summary_fallback: "Runes.",
        source_categories: ["rune"],
        members: [
          {
            code: "r01",
            name_key: "r01",
            fallback_name: "El Rune",
            desc_key: "",
            icon_src: "",
            status: "added",
            comparison_state: "added",
            stat_diffs: [],
            socket_slots: [
              { slot: "shield", current_fx_key: "fx:rune5", baseline_fx_key: null, status: "added" },
            ],
            history: { coverage: "unavailable", events_count: 0, gaps_count: 0, revisions_file: "" },
          },
        ],
      },
    ],
  };

  const h = loadMiscHarness({ mode: "gems", domainPayload: gemsPayload, packedLocaleV: "deadbeef1234" });
  await new Promise((r) => setTimeout(r, 15));

  const root = h.selectors["#gems-runes-root"];
  assert.match(root.innerHTML, /Perfect Emerald/);
  assert.match(root.innerHTML, /Base Lvl:/);
  assert.match(root.innerHTML, /<mark class="diff-token diff-token-new">15<\/mark>/);
  assert.match(root.innerHTML, /data-revisions-path="assets\/item-revisions\/abc123\.json"/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("gems-runes.json")).length, 1);

  await h.switchLocale("zhTW");
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("gems-runes.json")).length, 1);
  assert.match(root.innerHTML, /完美綠寶石/);
  assert.match(root.innerHTML, /基礎等級:/);
  assert.match(root.innerHTML, /武器:/);
  assert.match(root.innerHTML, /護甲\/頭盔:/);
  assert.match(root.innerHTML, /\+<mark class="diff-token diff-token-new">15<\/mark> 點敏捷/);
  assert.match(root.innerHTML, /查看物品修訂紀錄/);

  h.searchEl.value = "1號符文";
  h.searchEl.dispatchEvent({ type: "input" });
  assert.match(root.innerHTML, /1號符文 艾爾/);
  assert.doesNotMatch(root.innerHTML, /完美綠寶石/);
});

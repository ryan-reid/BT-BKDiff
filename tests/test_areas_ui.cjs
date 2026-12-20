const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function control(value = "") {
  const listeners = {};
  return {
    value,
    checked: false,
    dataset: {},
    listeners,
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

function loadAreasHarness(domainPayload) {
  const enStrings = {
    "Cold Cave": "Cold Cave",
    "Kurast Bazaar": "Kurast Bazaar",
    "Arreat Summit": "Arreat Summit",
    "Cold Beast": "Cold Beast",
    "Stone Beast": "Stone Beast",
    "SparklyChest": "Sparkly Chest",
    "SuperChest": "Super Chest",
    "act.label.0": "Act 1",
    "act.label.2": "Act 3",
    "act.label.4": "Act 5",
    "immunity.element.cold": "Cold",
    "immunity.label.cold": "Immune to Cold",
    "immunity.element.fire": "Fire",
    "immunity.label.fire": "Immune to Fire",
    "immunity.element.physical": "Physical",
    "immunity.label.physical": "Immune to Physical",
  };
  const deStrings = {
    "Cold Cave": "Kalte Höhle",
    "Kurast Bazaar": "Basar von Kurast",
    "Arreat Summit": "Gipfel des Arreat",
    "Cold Beast": "Kältebestie",
    "Stone Beast": "Steinbestie",
    "SparklyChest": "Glitzernde Truhe",
    "SuperChest": "Supertruhe",
    "act.label.0": "Akt 1",
    "act.label.2": "Akt 3",
    "act.label.4": "Akt 5",
    "immunity.element.cold": "Kälte",
    "immunity.label.cold": "Immun gegen Kälte",
    "immunity.element.fire": "Feuer",
    "immunity.label.fire": "Immun gegen Feuer",
    "immunity.element.physical": "Körperschäden",
    "immunity.label.physical": "Immun gegen Körperschäden",
  };

  const toolbar = control("");
  toolbar.dataset = {
    areasUrl: "../data/areas.json",
    areasStringsRoot: "../assets/locales/areas/",
  };
  const root = { innerHTML: "" };
  const cardRoot = { innerHTML: "" };
  const resultCount = { textContent: "" };
  const search = control("");
  const actSelect = control("all");
  const minLevelSelect = control("0");
  const sortSelect = control("density");
  const avoidFire = control("");
  avoidFire.dataset = { avoidImmunity: "fire" };
  const avoidCold = control("");
  avoidCold.dataset = { avoidImmunity: "cold" };
  const stringsEl = { textContent: JSON.stringify(enStrings) };

  const selectors = {
    "[data-areas-url]": toolbar,
    "#area-index-root": root,
    "#area-card-root": cardRoot,
    "#area-result-count": resultCount,
    "#area-search": search,
    "#area-act-filter": actSelect,
    "#area-min-level-filter": minLevelSelect,
    "#area-sort-filter": sortSelect,
    "#areas-strings": stringsEl,
  };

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
      querySelectorAll: (sel) => (sel === "[data-avoid-immunity]" ? [avoidFire, avoidCold] : []),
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
          if (activeLocale === "deDE") {
            const deUi = {
              "areas.lvl_short": "St.",
              "areas.sparkly_chest": "Glitzernde Truhe",
              "areas.super_chest": "Supertruhe",
              "areas.avg_short": "Ø {avg}",
              "areas.more_monsters": "+{count} weitere",
              "areas.no_matches": "Keine passenden Gebiete.",
            };
            if (Object.prototype.hasOwnProperty.call(deUi, key)) {
              txt = deUi[key];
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
      if (url.endsWith("areas.json")) {
        return { ok: true, json: async () => domainPayload };
      }
      if (url.endsWith("deDE.json")) {
        return { ok: true, json: async () => deStrings };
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
    path.join(__dirname, "..", "scripts", "d2lib", "wiki_assets", "areas.js"),
    "utf8",
  );
  vm.runInNewContext(`${commonCode}\n${code}`, context);

  return {
    root,
    cardRoot,
    resultCount,
    search,
    actSelect,
    minLevelSelect,
    sortSelect,
    avoidFire,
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

test("areas.js renders locale-neutral JSON, filters act_id=0 and immunities, preserves zeros, and swaps locales in place", async () => {
  const tenMonsters = Array.from({ length: 10 }, (_, idx) => ({
    id: `cold_${idx}`,
    name_key: "Cold Beast",
    immunities: ["cold"],
  }));
  const payload = {
    schema_version: 1,
    summary: { total_areas: 3, super_chest_areas: 2, sparkly_chest_areas: 1, top_tier_drop_level: 87, max_area_level: 87 },
    act_ids: [0, 2, 4],
    level_breakpoints: [85, 87],
    immunity_codes: ["cold", "fire", "physical"],
    string_keys: ["Cold Cave", "Kurast Bazaar", "Arreat Summit", "Cold Beast", "Stone Beast"],
    areas: [
      {
        level_id: 10,
        internal_name: "Act 1 - Cold Cave",
        name_key: "Cold Cave",
        level_name_key: "Cold Cave",
        string_name_key: "",
        act_id: 0,
        area_level: 87,
        monster_density: 5000,
        maze_rooms: 4,
        maze_chunk_width: 24,
        maze_chunk_height: 24,
        estimated_area_tiles: 2304,
        maze_source: "lvlmaze",
        elite_min: 10,
        elite_max: 12,
        elite_avg: 11,
        possible_immunities: ["cold", "fire"],
        immunity_counts: { cold: 1, fire: 2 },
        has_super_chest: true,
        super_chest_count: 1,
        super_chest_sources: [{ object_id: 397, object_class: "ConsolationChest", object_name_key: "SparklyChest", chest_kind: "sparkly" }],
        monster_pool: tenMonsters,
      },
      {
        level_id: 80,
        internal_name: "Act 3 - Kurast",
        name_key: "Kurast Bazaar",
        level_name_key: "Kurast Bazaar",
        string_name_key: "",
        act_id: 2,
        area_level: 85,
        monster_density: 1200,
        maze_rooms: 1,
        maze_chunk_width: 200,
        maze_chunk_height: 200,
        estimated_area_tiles: 40000,
        maze_source: "levels",
        elite_min: 2,
        elite_max: 4,
        elite_avg: 3,
        possible_immunities: ["physical"],
        immunity_counts: { physical: 1 },
        has_super_chest: true,
        super_chest_count: 2,
        super_chest_sources: [{ object_id: 580, object_class: "PlaceUniqueChest", object_name_key: "SuperChest", chest_kind: "super" }],
        monster_pool: [{ id: "stonebeast", name_key: "Stone Beast", immunities: ["physical"] }],
      },
      {
        level_id: 120,
        internal_name: "Act 5 - Arreat Summit",
        name_key: "Arreat Summit",
        level_name_key: "Arreat Summit",
        string_name_key: "",
        act_id: 4,
        area_level: 87,
        monster_density: 0,
        maze_rooms: 0,
        maze_chunk_width: 0,
        maze_chunk_height: 0,
        estimated_area_tiles: 0,
        maze_source: "levels",
        elite_min: 0,
        elite_max: 0,
        elite_avg: 0,
        possible_immunities: [],
        immunity_counts: {},
        has_super_chest: false,
        super_chest_count: 0,
        super_chest_sources: [],
        monster_pool: [],
      },
    ],
  };

  const h = loadAreasHarness(payload);
  await new Promise((r) => setTimeout(r, 15));

  assert.equal(h.resultCount.textContent, "3");
  assert.match(h.root.innerHTML, /Cold Cave/);
  assert.match(h.root.innerHTML, /Fire \(2\)/);
  assert.match(h.root.innerHTML, /Immune to Cold/);
  assert.match(h.root.innerHTML, /\+2 more/);
  assert.match(h.root.innerHTML, /Sparkly Chest/);
  assert.match(h.root.innerHTML, /Super Chest/);
  // Explicit 0 values preserved for Arreat Summit
  assert.match(h.root.innerHTML, /<td>0<\/td>/);
  assert.match(h.root.innerHTML, /<td>0-0<br><span class="muted">Avg 0<\/span><\/td>/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("areas.json")).length, 1);

  // Act 1 filter uses integer act_id = 0
  h.actSelect.value = "0";
  h.actSelect.dispatchEvent({ type: "change" });
  assert.equal(h.resultCount.textContent, "1");
  assert.match(h.root.innerHTML, /Cold Cave/);
  assert.doesNotMatch(h.root.innerHTML, /Kurast Bazaar/);

  // Switch locale to deDE without re-fetching data/areas.json
  await h.switchLocale("deDE");
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("areas.json")).length, 1);
  assert.match(h.root.innerHTML, /Kalte Höhle/);
  assert.match(h.root.innerHTML, /Akt 1/);
  assert.match(h.root.innerHTML, /Feuer \(2\)/);
  assert.match(h.root.innerHTML, /Immun gegen Kälte/);
  assert.match(h.root.innerHTML, /Glitzernde Truhe/);
  assert.match(h.root.innerHTML, /\+2 weitere/);

  // Avoid fire hides Cold Cave while showing Kurast Bazaar & Arreat Summit
  h.actSelect.value = "all";
  h.avoidFire.checked = true;
  h.avoidFire.dispatchEvent({ type: "change" });
  assert.equal(h.resultCount.textContent, "2");
  assert.match(h.root.innerHTML, /Basar von Kurast/);
  assert.doesNotMatch(h.root.innerHTML, /Kalte Höhle/);

  // Search works on localized deDE names
  h.search.value = "Steinbestie";
  h.search.dispatchEvent({ type: "input" });
  assert.equal(h.resultCount.textContent, "1");
  assert.match(h.root.innerHTML, /Basar von Kurast/);
});

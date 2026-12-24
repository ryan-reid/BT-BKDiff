const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeEl(attrs = {}) {
  const listeners = {};
  return {
    value: attrs.value || "",
    textContent: attrs.textContent || "",
    innerHTML: "",
    dataset: { ...(attrs.dataset || {}) },
    attributes: { ...attrs },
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

function loadBestiaryHarness(domainPayload) {
  const enStrings = {
    "Cold Beast": "Cold Beast",
    "Stone Beast": "Stone Beast",
    "Cold Cave": "Cold Cave",
    "immunity.label.cold": "Immune to Cold",
    "immunity.element.cold": "Cold",
    "immunity.label.physical": "Immune to Physical",
    "immunity.element.physical": "Physical",
  };
  const koStrings = {
    "Cold Beast": "냉기 야수",
    "Stone Beast": "돌 야수",
    "Cold Cave": "얼음 동굴",
    "immunity.label.cold": "냉기 면역",
    "immunity.element.cold": "냉기",
    "immunity.label.physical": "물리 면역",
    "immunity.element.physical": "물리",
  };

  const elements = {
    "#bestiary-root": makeEl({
      dataset: {
        bestiaryUrl: "../data/bestiary.json",
        bestiaryStringsRoot: "../assets/locales/bestiary/",
        newLabel: "BKDiablo",
      },
    }),
    "#bestiary-tbody": makeEl(),
    "#bestiary-search": makeEl(),
    "#bestiary-strings": makeEl({ textContent: JSON.stringify(enStrings) }),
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
      querySelector(sel) {
        return elements[sel] || null;
      },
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
          let txt = String(fallback || key);
          if (activeLocale === "koKR" && key === "bestiary.boss") txt = "보스";
          if (activeLocale === "koKR" && key === "status.changed") txt = "변경됨";
          if (activeLocale === "koKR" && key === "status.mod_only") txt = "{new_label} 전용";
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
      if (url.endsWith("bestiary.json")) {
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
    path.join(__dirname, "..", "scripts", "d2lib", "wiki_assets", "bestiary.js"),
    "utf8",
  );
  vm.runInNewContext(`${commonCode}\n${code}`, context);
  return {
    elements,
    fetchCalls,
    async switchLocale(loc) {
      activeLocale = loc;
      context.document.body.dataset.locale = loc;
      for (const fn of docListeners["wiki:localechange"] || []) {
        await fn({ type: "wiki:localechange", detail: { locale: loc } });
      }
      await new Promise((r) => setTimeout(r, 10));
    },
  };
}

test("bestiary.js renders rows from locale-neutral JSON, filters live, and swaps locale without re-fetching JSON", async () => {
  const payload = {
    schema_version: 1,
    summary: { total: 2, added: 1, modified: 1, unchanged: 0, bosses: 1 },
    string_keys: ["Cold Beast", "Stone Beast", "Cold Cave"],
    immunity_codes: ["cold", "physical"],
    monsters: [
      {
        id: "coldbeast",
        name_key: "Cold Beast",
        is_boss: true,
        level_norm: 10,
        level_nm: 45,
        level_hell: 75,
        hp_hell: { min: 400, max: 480 },
        resists_hell: { cold: 110 },
        immunities_hell: ["cold"],
        spawn_area_keys: ["Cold Cave"],
        status: "modified",
        changed_fields: ["MinHP(H)"],
      },
      {
        id: "stonebeast",
        name_key: "Stone Beast",
        is_boss: false,
        level_norm: 12,
        level_nm: 48,
        level_nm_max: 48,
        level_hell: 80,
        level_hell_max: 85,
        hp_hell: { min: 900, max: 900 },
        resists_hell: { physical: 100 },
        immunities_hell: ["physical"],
        spawn_area_keys: ["Cold Cave"],
        status: "added",
        changed_fields: [],
      },
    ],
  };

  const h = loadBestiaryHarness(payload);
  await new Promise((r) => setTimeout(r, 15));

  const htmlEn = h.elements["#bestiary-tbody"].innerHTML;
  assert.match(htmlEn, /Cold Beast/);
  assert.match(htmlEn, /400-480/);
  assert.match(htmlEn, />900</);
  assert.match(htmlEn, /10 \/ 45 \/ 75/);
  assert.match(htmlEn, /12 \/ 48 \/ 80-85/);
  assert.match(htmlEn, /Immune to Cold/);
  assert.match(htmlEn, /Boss/);
  assert.match(htmlEn, /BKDiablo Only/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("bestiary.json")).length, 1);

  await h.switchLocale("koKR");
  const htmlKo = h.elements["#bestiary-tbody"].innerHTML;
  assert.match(htmlKo, /냉기 야수/);
  assert.match(htmlKo, /냉기 면역/);
  assert.match(htmlKo, /얼음 동굴/);
  assert.match(htmlKo, /보스/);
  assert.doesNotMatch(htmlKo, /Immune to Cold/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("bestiary.json")).length, 1);

  h.elements["#bestiary-search"].value = "물리";
  h.elements["#bestiary-search"].dispatchEvent({ type: "input" });
  const filteredKo = h.elements["#bestiary-tbody"].innerHTML;
  assert.match(filteredKo, /돌 야수/);
  assert.doesNotMatch(filteredKo, /냉기 야수/);

  h.elements["#bestiary-search"].value = "";
  await h.switchLocale("enUS");
  assert.match(h.elements["#bestiary-tbody"].innerHTML, /Cold Beast/);
});

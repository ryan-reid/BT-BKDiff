const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeElement(tagName, attrs = {}) {
  const listeners = {};
  return {
    tagName: tagName.toUpperCase(),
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

function sampleDomainJson() {
  return {
    schema_version: 1,
    preview_level: 80,
    summary: { total: 2, changed: 1, added: 0, removed: 0, types: 1 },
    string_keys: ["DesertMerc", "Skillname100", "Skillname11", "skillname99", "strCreateGameHellText", "strCreateGameNormalText"],
    groups: [
      {
        act: 2,
        name_key: "DesertMerc",
        types: [
          {
            id: "desertmerc-skillname99",
            act: 2,
            class_id: "338",
            name_key: "DesertMerc",
            variant_key: "skillname99",
            variant_name_key: "skillname99",
            status: "changed",
            offers: [
              {
                difficulty_id: "1",
                difficulty_key: "normal",
                difficulty_name_key: "strCreateGameNormalText",
                available: true,
                skills: [{ id: "Jab", name_key: "Skillname11" }, { id: "Prayer", name_key: "Skillname100" }],
              },
              {
                difficulty_id: "3",
                difficulty_key: "hell",
                difficulty_name_key: "strCreateGameHellText",
                available: true,
                skills: [{ id: "Jab", name_key: "Skillname11" }, { id: "Prayer", name_key: "Skillname100" }],
              },
            ],
            preview: {
              level: 80,
              difficulty_id: "3",
              difficulty_key: "hell",
              difficulty_name_key: "strCreateGameHellText",
              current: {
                level: 80,
                stats: { hp: 1480, defense: 650, ar: 850, str: 155, dex: 125, dmg_min: 53, dmg_max: 60, default_chance: 0, resist_fire: 105, resist_cold: 105, resist_lightning: 105, resist_poison: 105 },
                skills: [{ slot: 1, id: "Jab", name_key: "Skillname11", level: 10, lvl_per_lvl: 0, chance: 50, chance_per_lvl: 0, mode: "A1" }],
              },
              baseline: {
                level: 80,
                stats: { hp: 1430, defense: 650, ar: 850, str: 155, dex: 125, dmg_min: 53, dmg_max: 60, default_chance: 0, resist_fire: 105, resist_cold: 105, resist_lightning: 105, resist_poison: 105 },
                skills: [{ slot: 1, id: "Jab", name_key: "Skillname11", level: 10, lvl_per_lvl: 0, chance: 50, chance_per_lvl: 0, mode: "A1" }],
              },
            },
            breakpoints: [
              {
                level: 75,
                difficulty_id: "1",
                difficulty_key: "normal",
                difficulty_name_key: "strCreateGameNormalText",
                status: "unchanged",
                changed_fields: [],
                current: { level: 75, stats: { hp: 1430 }, skills: [{ slot: 1, id: "Jab", name_key: "Skillname11", level: 10, mode: "A1" }] },
                baseline: { level: 75, stats: { hp: 1430 }, skills: [{ slot: 1, id: "Jab", name_key: "Skillname11", level: 10, mode: "A1" }] },
              },
              {
                level: 75,
                difficulty_id: "3",
                difficulty_key: "hell",
                difficulty_name_key: "strCreateGameHellText",
                status: "changed",
                changed_fields: ["hp"],
                current: { level: 75, stats: { hp: 1480 }, skills: [{ slot: 1, id: "Jab", name_key: "Skillname11", level: 10, mode: "A1" }, { slot: 2, id: "Prayer", name_key: "Skillname100", level: 12, mode: "A1" }] },
                baseline: { level: 75, stats: { hp: 1430 }, skills: [{ slot: 1, id: "Jab", name_key: "Skillname11", level: 10, mode: "A1" }, { slot: 2, id: "Prayer", name_key: "Skillname100", level: 12, mode: "A1" }] },
              },
            ],
          },
        ],
      },
    ],
  };
}

function loadMercHarness(rootAttrs, initialStrings) {
  const domainData = sampleDomainJson();
  const enStrings = initialStrings || {
    DesertMerc: "Desert Mercenary",
    skillname99: "Prayer",
    Skillname11: "Jab",
    Skillname100: "Prayer",
    strCreateGameNormalText: "Normal",
    strCreateGameHellText: "Hell",
  };
  const deStrings = {
    DesertMerc: "Wüstensöldner",
    skillname99: "Gebet",
    Skillname11: "Stoß",
    Skillname100: "Gebet",
    strCreateGameNormalText: "Schmerz",
    strCreateGameHellText: "Wahnsinn",
  };

  const elements = {
    "#mercenary-root": makeElement("div", rootAttrs),
    "#merc-search": makeElement("input"),
    "#mercenary-results": makeElement("span"),
    "#mercenary-breadcrumb": makeElement("span"),
    "#mercenary-eyebrow": makeElement("span"),
    "#mercenary-heading": makeElement("h1"),
    "#merc-strings": makeElement("script", { textContent: JSON.stringify(enStrings) }),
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
      title: "",
      body: { dataset: { locale: "enUS" } },
      querySelector(sel) {
        return elements[sel] || null;
      },
      addEventListener(type, fn) {
        docListeners[type] = docListeners[type] || [];
        docListeners[type].push(fn);
      },
      dispatchEvent(evt) {
        for (const fn of docListeners[evt.type] || []) {
          fn(evt);
        }
      },
    },
    window: {
      WikiI18n: {
        getLocale: () => activeLocale,
        getDefaultLocale: () => "enUS",
        tUi: (key, fallback, vars) => {
          let txt = String(fallback || key);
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
      if (url.endsWith("mercenaries.json")) {
        return { ok: true, json: async () => domainData };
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
    path.join(__dirname, "..", "scripts", "d2lib", "wiki_assets", "mercenaries.js"),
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

test("mercenaries.js renders index from locale-neutral JSON, filters live, and swaps locale in-place", async () => {
  const h = loadMercHarness({
    dataset: {
      mercenaryView: "index",
      mercenariesUrl: "../data/mercenaries.json",
      mercStringsRoot: "../assets/locales/mercenaries/",
      oldLabel: "Retail",
      newLabel: "BKDiablo",
    },
  });
  await new Promise((r) => setTimeout(r, 15));

  const rootHtmlEn = h.elements["#mercenary-root"].innerHTML;
  assert.match(rootHtmlEn, /Desert Mercenary/);
  assert.match(rootHtmlEn, /1480/);
  assert.match(rootHtmlEn, /1430/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("mercenaries.json")).length, 1);

  await h.switchLocale("deDE");
  const rootHtmlDe = h.elements["#mercenary-root"].innerHTML;
  assert.match(rootHtmlDe, /Wüstensöldner/);
  assert.match(rootHtmlDe, /Stoß/);
  assert.match(rootHtmlDe, /Wahnsinn/);
  assert.doesNotMatch(rootHtmlDe, /Desert Mercenary/);
  // Domain JSON must NOT be fetched again on locale change.
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("mercenaries.json")).length, 1);

  h.elements["#merc-search"].value = "unmatched-query";
  h.elements["#merc-search"].dispatchEvent({ type: "input" });
  assert.match(h.elements["#mercenary-root"].innerHTML, /No mercenary data available/);

  h.elements["#merc-search"].value = "";
  await h.switchLocale("enUS");
  assert.match(h.elements["#mercenary-root"].innerHTML, /Desert Mercenary/);
});

test("mercenaries.js renders detail view with canonical anchors and updates header on locale change", async () => {
  const h = loadMercHarness({
    dataset: {
      mercenaryView: "detail",
      mercenaryId: "desertmerc-skillname99",
      difficultyKey: "",
      mercenariesUrl: "../../data/mercenaries.json",
      mercStringsRoot: "../../assets/locales/mercenaries/",
      oldLabel: "Retail",
      newLabel: "BKDiablo",
    },
  });
  await new Promise((r) => setTimeout(r, 15));

  const htmlEn = h.elements["#mercenary-root"].innerHTML;
  assert.match(htmlEn, /id="normal-level-75"/);
  assert.match(htmlEn, /id="hell-level-75"/);
  assert.equal(h.elements["#mercenary-heading"].textContent, "Desert Mercenary");
  assert.equal(h.elements["#mercenary-eyebrow"].textContent, "Prayer");

  await h.switchLocale("deDE");
  const htmlDe = h.elements["#mercenary-root"].innerHTML;
  assert.match(htmlDe, /id="normal-level-75"/);
  assert.match(htmlDe, /id="hell-level-75"/);
  assert.match(htmlDe, /Stoß/);
  assert.match(htmlDe, /Gebet/);
  assert.equal(h.elements["#mercenary-heading"].textContent, "Wüstensöldner");
  assert.equal(h.elements["#mercenary-eyebrow"].textContent, "Gebet");
});

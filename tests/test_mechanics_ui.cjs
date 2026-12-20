const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeEl(textContent = "") {
  return {
    innerHTML: "",
    textContent,
    dataset: {},
    attributes: {},
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(this.attributes, name)
        ? this.attributes[name]
        : null;
    },
  };
}

function loadMechanicsHarness(domainPayload) {
  const enStrings = { strCreateGameHellText: "Hell" };
  const deStrings = { strCreateGameHellText: "Wahnsinn" };

  const root = makeEl();
  root.dataset = {
    mechanicsUrl: "../data/mechanics.json",
    mechanicsStringsRoot: "../assets/locales/mechanics/",
    oldLabel: "Retail",
    newLabel: "BKDiablo",
  };

  const elements = {
    "#mechanics-root": root,
    "#mechanics-difficulty-root": makeEl(),
    "#mechanics-experience-root": makeEl(),
    "#mechanics-strings": makeEl(JSON.stringify(enStrings)),
  };

  const docListeners = {};
  const fetchCalls = [];
  let activeLocale = "enUS";

  const context = {
    console,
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
          if (activeLocale === "deDE" && key === "mechanics.level_row") {
            txt = "Stufe {level}";
          } else if (activeLocale === "deDE" && key === "mechanics.no_difficulty_changes") {
            txt = "Keine Änderungen an den Schwierigkeitsgraden.";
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
      if (url.endsWith("mechanics.json")) {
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
    path.join(__dirname, "..", "scripts", "d2lib", "wiki_assets", "mechanics.js"),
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

test("mechanics.js renders difficulty and experience tables and swaps locale without re-fetching JSON", async () => {
  const payload = {
    schema_version: 1,
    summary: { difficulty_changes: 1, experience_changes: 1 },
    string_keys: ["strCreateGameHellText"],
    difficulty_changes: [
      {
        difficulty_id: "hell",
        difficulty_name_key: "strCreateGameHellText",
        property: "ResistPenalty",
        baseline: "-100",
        current: "-140",
        status: "changed",
      },
    ],
    experience_changes: [
      {
        level: "100",
        property: "Amazon",
        baseline: null,
        current: "3560000000",
        status: "added",
      },
    ],
  };

  const h = loadMechanicsHarness(payload);
  await new Promise((r) => setTimeout(r, 15));

  assert.match(h.elements["#mechanics-difficulty-root"].innerHTML, /Hell/);
  assert.match(h.elements["#mechanics-difficulty-root"].innerHTML, /-140/);
  assert.match(h.elements["#mechanics-experience-root"].innerHTML, /Level 100/);
  assert.match(h.elements["#mechanics-experience-root"].innerHTML, />—</);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("mechanics.json")).length, 1);

  await h.switchLocale("deDE");
  assert.match(h.elements["#mechanics-difficulty-root"].innerHTML, /Wahnsinn/);
  assert.doesNotMatch(h.elements["#mechanics-difficulty-root"].innerHTML, /Hell/);
  assert.match(h.elements["#mechanics-experience-root"].innerHTML, /Stufe 100/);
  assert.equal(h.fetchCalls.filter((u) => u.endsWith("mechanics.json")).length, 1);

  await h.switchLocale("enUS");
  assert.match(h.elements["#mechanics-difficulty-root"].innerHTML, /Hell/);
  assert.match(h.elements["#mechanics-experience-root"].innerHTML, /Level 100/);
});

test("mechanics.js renders localized empty states when no changes exist", async () => {
  const payload = {
    schema_version: 1,
    summary: { difficulty_changes: 0, experience_changes: 0 },
    string_keys: [],
    difficulty_changes: [],
    experience_changes: [],
  };

  const h = loadMechanicsHarness(payload);
  await new Promise((r) => setTimeout(r, 15));
  assert.match(h.elements["#mechanics-difficulty-root"].innerHTML, /No significant difficulty changes/);
  await h.switchLocale("deDE");
  assert.match(h.elements["#mechanics-difficulty-root"].innerHTML, /Keine Änderungen an den Schwierigkeitsgraden/);
});

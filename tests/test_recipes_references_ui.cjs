const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const recipesScript = fs.readFileSync(
  path.join(__dirname, "../scripts/d2lib/wiki_assets/recipes.js"),
  "utf8"
);
const referencesScript = fs.readFileSync(
  path.join(__dirname, "../scripts/d2lib/wiki_assets/references.js"),
  "utf8"
);

function makeElement(tag, id = "") {
  return {
    tagName: tag,
    id,
    innerHTML: "",
    textContent: "",
    value: "all",
    checked: false,
    hidden: false,
    dataset: {},
    options: [],
    handlers: {},
    addEventListener(evt, fn) {
      this.handlers[evt] = this.handlers[evt] || [];
      this.handlers[evt].push(fn);
    },
    dispatchEvent(evt) {
      (this.handlers[evt] || []).forEach((fn) => fn({ target: this }));
    },
    querySelectorAll(selector) {
      if (selector === "[data-recipe-filter]") {
        const matches = [...this.innerHTML.matchAll(/data-recipe-filter="([^"]+)"/g)];
        return matches.map((m) => ({
          dataset: { recipeFilter: m[1] },
          addEventListener() {},
        }));
      }
      if (selector === "input[data-filter-family]") {
        return [];
      }
      return [];
    },
  };
}

function makeHarness(scriptSrc, extraIds = {}) {
  const listeners = {};
  const elements = { ...extraIds };
  const windowObj = {
    location: new URL("https://example.test/"),
    WikiI18n: {
      locale: "enUS",
      stringsByLocale: { enUS: {}, koKR: {} },
      getLocale() {
        return this.locale;
      },
      getDefaultLocale() {
        return "enUS";
      },
      tUi(key, fallback, vars) {
        const table = this.stringsByLocale[this.locale] || {};
        let txt = Object.prototype.hasOwnProperty.call(table, key) ? table[key] : String(fallback ?? key);
        if (vars) {
          Object.keys(vars).forEach((k) => {
            txt = txt.replaceAll(`{${k}}`, String(vars[k] ?? ""));
          });
        }
        return txt;
      },
    },
  };
  const documentObj = {
    readyState: "loading",
    body: { dataset: { locale: "enUS" } },
    querySelector(sel) {
      if (sel.startsWith("#")) return elements[sel.slice(1)] || null;
      return null;
    },
    querySelectorAll() {
      return [];
    },
    addEventListener(evt, fn) {
      listeners[evt] = listeners[evt] || [];
      listeners[evt].push(fn);
    },
  };
  const fetchCalls = [];
  let fetchHandler = async () => ({ ok: false });
  const ctx = {
    window: windowObj,
    document: documentObj,
    URL,
    URLSearchParams,
    console,
    fetch: async (url) => {
      fetchCalls.push(url);
      return fetchHandler(url);
    },
  };
const COMMON_JS = fs.readFileSync(
  path.join(__dirname, "../scripts/d2lib/wiki_assets/common.js"),
  "utf8"
);
vm.runInNewContext(`${COMMON_JS}\n${scriptSrc}`, ctx);
  return {
    window: windowObj,
    document: documentObj,
    elements,
    fetchCalls,
    setFetch(fn) {
      fetchCalls.length = 0;
      fetchHandler = fn;
    },
    triggerLocale(loc) {
      windowObj.WikiI18n.locale = loc;
      return Promise.all(
        (listeners["wiki:localechange"] || []).map((fn) => fn({ detail: { locale: loc } }))
      );
    },
  };
}

test("WikiRecipes renders overview, crafting, corruptions, pierce, and raw views cleanly", () => {
  const h = makeHarness(recipesScript);
  const sample = {
    overview: {
      counts: { raw_enabled_rows: 12, craft_rows: 4, corruption_cards: 2, display_groups: 5 },
      cards: [
        { id: "crafting", title_key: "r:ct", summary_key: "r:cs", action_key: "r:ca", href: "crafting/", count: 4 },
      ],
    },
    crafting: {
      filters: [{ value: "blood", label_key: "r:blood", count: 1 }],
      sections: [
        {
          id: "classic-blood",
          filter_tags: "blood",
          title_key: "r:cbt",
          summary_key: "r:cbs",
          rows: [
            {
              item_type_key: "r:helm",
              variants: [
                {
                  variant_key: "r:std",
                  ingredients_keys: ["r:r07", "r:gpr"],
                  fixed_properties_keys: ["r:ls"],
                  output_key: "r:out",
                },
              ],
            },
          ],
        },
      ],
    },
    corruptions: {
      filters: [],
      sections: [
        {
          id: "standard-corruptions",
          title_key: "r:sc",
          summaries: [
            {
              id: "sum-1",
              title_key: "r:s1",
              inputs_keys: ["r:r07"],
              outcomes: [{ chance_key: "r:50", label_key: "r:mod", detail_key: "r:det", range_key: "r:rng" }],
            },
          ],
        },
      ],
    },
    pierce: {
      filters: [{ value: "cold", label_key: "r:cold", count: 1 }],
      families: [
        {
          id: "cold-1",
          filter_tags: "cold",
          family_key: "r:cold",
          property_key: "r:pierce",
          ingredients_keys: ["r:r07"],
          result_key: "r:pierceRes",
          item_types_keys: ["r:ring"],
        },
      ],
    },
    raw: {
      rows: [
        { row: 1, status: "added", description_key: "r:cbt", inputs_keys: ["r:helm"], outputs_keys: ["r:out"], raw_inputs: ["helm"], raw_outputs: ["usetype"] },
      ],
    },
  };
  const strings = {
    "r:ct": "Crafting",
    "r:cs": "Blood and Caster",
    "r:ca": "Compare crafts",
    "r:blood": "Blood",
    "r:cbt": "Classic Blood",
    "r:cbs": "Classic recipe",
    "r:helm": "Helm",
    "r:std": "standard",
    "r:r07": "Tal Rune",
    "r:gpr": "Perfect Ruby",
    "r:ls": "+5 Life",
    "r:out": "Crafted Helm",
    "r:sc": "Standard of Heroes only",
    "r:s1": "Corrupt Armor",
    "r:50": "50%",
    "r:mod": "2 Sockets",
    "r:det": "Corruption roll",
    "r:rng": "1-50",
    "r:cold": "Cold",
    "r:pierce": "-5% Enemy Cold Res",
    "r:pierceRes": "Add Cold Pierce",
    "r:ring": "Rings",
  };

  // The hub ("overview") now opens on the Crafting tab.
  const overviewHtml = h.window.WikiRecipes.renderRecipesView("overview", sample, strings);
  assert.match(overviewHtml, /recipe-matrix/);

  const craftHtml = h.window.WikiRecipes.renderRecipesView("crafting", sample, strings, { filter: "all", query: "" });
  assert.match(craftHtml, /recipe-matrix/);
  assert.match(craftHtml, /Tal Rune \+ Perfect Ruby/);
  assert.match(craftHtml, /Crafted Helm/);

  const missHtml = h.window.WikiRecipes.renderRecipesView("crafting", sample, strings, { filter: "all", query: "zzznope" });
  assert.match(missHtml, /search-empty/);

  const corrHtml = h.window.WikiRecipes.renderRecipesView("corruptions", sample, strings, { filter: "all", query: "" });
  assert.match(corrHtml, /corruption-summary-card/);
  assert.match(corrHtml, /2 Sockets/);

  const pierceHtml = h.window.WikiRecipes.renderRecipesView("pierce", sample, strings, { filter: "cold", query: "" });
  assert.match(pierceHtml, /-5% Enemy Cold Res/);

  const rawHtml = h.window.WikiRecipes.renderRecipesView("raw", sample, strings, { filter: "all", query: "" }, "BKDiablo");
  assert.match(rawHtml, /<code>helm<\/code>/);
});

test("renderRecipesApp shows tabs with entry counts, cross-tab search hints, runes and gifts", () => {
  const h = makeHarness(recipesScript);
  const data = {
    crafting: {
      filters: [],
      sections: [{ id: "classic-blood", filter_tags: "blood", title_key: "s:cb", rows: [
        { item_type_key: "s:helm", variants: [{ variant_key: "s:std", ingredients_keys: ["s:tal"], fixed_properties_keys: [], output_key: "s:out" }] },
      ] }],
    },
    materials: {
      sections: [
        { id: "holiday-gifts", title_key: "s:gifts", rows: [{ variant_key: "s:g1", description_key: "s:gd", ingredients_keys: ["s:gift"], results_keys: ["s:el"], generated_title: true }] },
        { id: "quests", title_key: "s:q", rows: [{ description_key: "s:qd", ingredients_keys: ["s:organ"], results_keys: ["s:portal"], generated_title: true }] },
      ],
      rune_table: [
        { code: "r02", label_key: "s:eld", made_from: [{ ingredients_keys: ["s:el3"], results_keys: ["s:eld"] }], breaks_into: [{ ingredients_keys: ["s:eld1", "s:gem"], results_keys: ["s:el"] }] },
      ],
    },
  };
  const strings = {
    "s:cb": "Classic Blood", "s:helm": "Helm", "s:std": "standard", "s:tal": "Tal Rune", "s:out": "Crafted Helm",
    "s:gifts": "Holiday Gifts", "s:g1": "Gift #1", "s:gd": "Holiday Gift - Gift #1 -> El Rune", "s:gift": "Holiday Gift", "s:el": "El Rune (1)",
    "s:q": "Quests", "s:qd": "Organ -> Portal", "s:organ": "Organ (Qty: 3)", "s:portal": "Pandemonium Finale Portal",
    "s:eld": "Eld Rune (2)", "s:el3": "El Rune (1) (Qty: 3)", "s:eld1": "Eld Rune (2) (Qty: 1)", "s:gem": "Standard Gem",
  };
  const app = h.window.WikiRecipes.renderRecipesApp;

  const crafting = app(data, strings, { tab: "crafting", filters: {}, query: "" }, { rawHref: "raw/" });
  assert.match(crafting, /data-recipe-tab="runes"/);
  assert.match(crafting, /recipe-tab is-active"[^>]*data-recipe-tab="crafting">Crafting <span class="filter-count">1</);
  assert.match(crafting, /href="raw\/"/);
  assert.match(crafting, /Crafted Helm/);

  // A search with no hits in the active tab points at the tabs that have hits.
  const elsewhere = app(data, strings, { tab: "crafting", filters: {}, query: "portal" }, {});
  assert.match(elsewhere, /recipe-search-elsewhere/);
  assert.match(elsewhere, /data-recipe-tab="quests">Quest, Reward, and Utility <span class="filter-count">1/);
  assert.doesNotMatch(elsewhere, /Crafted Helm/);

  // Generated titles are dropped: the row leads with the result.
  const quests = app(data, strings, { tab: "quests", filters: {}, query: "" }, {});
  assert.match(quests, /<strong>Pandemonium Finale Portal<\/strong>/);
  assert.doesNotMatch(quests, /Organ -&gt; Portal/);

  const runes = app(data, strings, { tab: "runes", filters: {}, query: "" }, {});
  assert.match(runes, /<strong>Eld Rune \(2\)<\/strong>/);
  assert.match(runes, />El Rune \(1\) \(Qty: 3\)</);
  assert.match(runes, /Eld Rune \(2\) \+ Standard Gem → El Rune \(1\)/);

  const gifts = app(data, strings, { tab: "gifts", filters: {}, query: "" }, {});
  assert.match(gifts, /<strong>Gift #1<\/strong>/);

  // On the Raw page the tabs are links back into the hub.
  const links = app(data, strings, { tab: "crafting", filters: {}, query: "" }, { linkTabs: true, hubHref: "../", rawHref: "./", rawActive: true });
  assert.match(links, /<a class="recipe-tab" href="..\/#runes">/);
});

test("initRecipes fetches data/recipes.json once and swaps locales cleanly via wiki:localechange", async () => {
  const root = makeElement("div", "recipes-root");
  root.dataset = {
    recipesUrl: "../data/recipes.json",
    recipesStringsRoot: "../assets/locales/recipes/",
    recipesPage: "pierce",
    newLabel: "BKDiablo",
  };
  const inline = { textContent: JSON.stringify({ "r:fam": "Cold", "r:prop": "-5% Cold Res", "r:ing": "Tal Rune", "r:res": "Pierce", "r:type": "Rings" }) };
  const h = makeHarness(recipesScript, { "recipes-root": root, "recipes-strings": inline });
  h.window.WikiI18n.stringsByLocale.koKR["recipes.th_family"] = "계열";

  const payload = {
    pierce: {
      filters: [{ value: "cold", label_key: "r:fam", count: 1 }],
      families: [
        { id: "c1", filter_tags: "cold", family_key: "r:fam", property_key: "r:prop", ingredients_keys: ["r:ing"], result_key: "r:res", item_types_keys: ["r:type"] },
      ],
    },
  };
  h.setFetch(async (url) => {
    if (url === "../data/recipes.json") {
      return { ok: true, json: async () => payload };
    }
    if (url === "../assets/locales/recipes/koKR.json") {
      return {
        ok: true,
        json: async () => ({
          "r:fam": "냉기",
          "r:prop": "적 냉기 저항 -5%",
          "r:ing": "탈 룬",
          "r:res": "관통 부여",
          "r:type": "반지",
        }),
      };
    }
    return { ok: false };
  });

  await h.window.WikiRecipes.initRecipes();
  assert.match(root.innerHTML, /Tal Rune/);
  assert.equal(h.fetchCalls.filter((u) => u === "../data/recipes.json").length, 1);

  await h.triggerLocale("koKR");
  assert.match(root.innerHTML, /탈 룬/);
  assert.match(root.innerHTML, /계열/);
  assert.equal(h.fetchCalls.filter((u) => u === "../data/recipes.json").length, 1);
});

test("WikiReferences renders index, affix_functions, affix_cards, and raw coverage views", () => {
  const h = makeHarness(referencesScript);
  const sample = {
    index_entries: [
      { slug: "affixes", title_key: "k:af", description_key: "k:afd", href: "references/affixes/", row_count: 5, source_tables: ["magicprefix", "magicsuffix"] },
    ],
    coverage: {
      total_tables: 44,
      mapped_tables: 42,
      rows: [{ table: "cubemain", row_count: 100, coverage_key: "k:cov", status_key: "k:ok" }],
    },
    affixes_by_function: {
      item_types: [{ code: "test", label_key: "k:testType" }],
      sections: [
        {
          anchor: "affix-function-poison",
          title_key: "k:pd",
          rows: [
            {
              level: "15",
              roll_range_keys: ["k:rr"],
              name_key: "k:venom",
              kind: "suffix",
              can_roll_on_rares: true,
              item_type_codes: ["test"],
              item_types: [{ code: "test", label_key: "k:testType" }],
              excludes_keys: ["k:amul"],
            },
          ],
        },
      ],
    },
    affix_cards_pages: {
      affixes: {
        item_types: [{ code: "test", label_key: "k:testType" }],
        sections: [
          {
            table: "magicsuffix",
            title_key: "k:sfx",
            row_count: 2,
            cards: [
              {
                family: "magicsuffix",
                title_key: "k:venom",
                status: "changed",
                item_type: "test",
                affix_spawnable: true,
                rare_item_types: "test",
                stat_rows: [{ old_key: "k:lvl15", new_key: "k:lvl15", status: "same" }],
                property_rows: [{ old_key: "k:op", new_key: "k:np", status: "changed" }],
              },
              {
                family: "magicsuffix",
                title_key: "k:dis",
                status: "unchanged",
                item_type: "test",
                affix_spawnable: false,
                rare_item_types: null,
                stat_rows: [{ old_key: "k:disabled", new_key: "k:disabled", status: "same" }],
                property_rows: [],
              },
            ],
          },
        ],
      },
    },
  };
  const strings = {
    "k:af": "Affixes",
    "k:afd": "Browse prefixes and suffixes.",
    "k:cov": "Cube Recipes",
    "k:ok": "Mapped",
    "k:pd": "Poison Damage",
    "k:rr": "9",
    "k:venom": "of Test Venom",
    "k:dis": "of Disabled",
    "k:testType": "Test type (test)",
    "k:amul": "Amulet (amul)",
    "k:sfx": "Magic Suffixes",
    "k:lvl15": "Affix level 15",
    "k:op": "+4 poison damage",
    "k:np": "+9 poison damage",
    "k:disabled": "Disabled (zero weight)",
  };

  const indexHtml = h.window.WikiReferences.renderReferencesView("index", sample, strings, { query: "" }, { siteRoot: "../" });
  assert.match(indexHtml, /metric-grid/);
  assert.match(indexHtml, /references\/raw-coverage\//);

  const fnHtml = h.window.WikiReferences.renderReferencesView("affix_functions", sample, strings, { query: "", type: "all", affix: "all", rare: false });
  assert.match(fnHtml, /id="affix-function-poison"/);
  assert.match(fnHtml, /class="affix-eligibility-rare"/);
  assert.match(fnHtml, /Excludes · Amulet \(amul\)/);
  assert.match(fnHtml, /Suffix/);

  // Automagic has its own payload, and its rows (no prefix/suffix kind) get no kind subtitle.
  const autoSample = {
    ...sample,
    automagic_by_function: {
      item_types: [],
      sections: [{
        anchor: "automagic-function-poison",
        title_key: "k:pd",
        rows: [{ level: "3", roll_range_keys: ["k:rr"], name_key: "k:venom", kind: "", can_roll_on_rares: false, item_type_codes: [], item_types: [], excludes_keys: [] }],
      }],
    },
  };
  const autoHtml = h.window.WikiReferences.renderReferencesView("affix_functions", autoSample, strings, { query: "", type: "all", affix: "all", rare: false }, { slug: "automagic-by-function" });
  assert.match(autoHtml, /id="automagic-function-poison"/);
  assert.doesNotMatch(autoHtml, /affix-function-poison"/);
  assert.doesNotMatch(autoHtml, /Suffix|Prefix/);

  const cardsDefault = h.window.WikiReferences.renderReferencesView("affix_cards", sample, strings, { query: "", type: "all", rare: false, changes: false, disabled: false }, { slug: "affixes", oldLabel: "Retail", newLabel: "BKDiablo" });
  assert.equal(cardsDefault.visible, 1);
  assert.equal(cardsDefault.total, 2);
  assert.match(cardsDefault.html, /<div class="sp-sub"><span>Retail<\/span><span>BKDiablo<\/span><\/div>/);
  assert.match(cardsDefault.html, /<div class="sp-sep">Properties<\/div>/);

  const cardsWithDisabled = h.window.WikiReferences.renderReferencesView("affix_cards", sample, strings, { query: "", type: "all", rare: false, changes: false, disabled: true }, { slug: "affixes" });
  assert.equal(cardsWithDisabled.visible, 2);

  const covHtml = h.window.WikiReferences.renderReferencesView("table", sample, strings, { query: "" }, { slug: "raw-coverage" });
  assert.match(covHtml, /<code>coverage\.txt<\/code>/);
  assert.match(covHtml, /cubemain/);
});

test("initReferences fetches data/references.json once and re-renders in-place on wiki:localechange", async () => {
  const root = makeElement("div", "references-root");
  root.dataset = {
    referencesUrl: "../data/references.json",
    referencesStringsRoot: "../assets/locales/references/",
    referenceMode: "affix_functions",
    referenceSlug: "affixes-by-function",
    siteRoot: "../",
  };
  const typeSelect = makeElement("select", "affix-item-type-filter");
  const inline = {
    textContent: JSON.stringify({
      "k:pd": "Poison Damage",
      "k:rr": "9",
      "k:venom": "of Test Venom",
      "k:type": "Ring",
    }),
  };
  const h = makeHarness(referencesScript, {
    "references-root": root,
    "references-strings": inline,
    "affix-item-type-filter": typeSelect,
  });

  const payload = {
    affixes_by_function: {
      item_types: [{ code: "ring", label_key: "k:type" }],
      sections: [
        {
          anchor: "affix-function-poison",
          title_key: "k:pd",
          rows: [
            {
              level: "15",
              roll_range_keys: ["k:rr"],
              name_key: "k:venom",
              kind: "suffix",
              can_roll_on_rares: true,
              item_type_codes: ["ring"],
              item_types: [{ code: "ring", label_key: "k:type" }],
              excludes_keys: [],
            },
          ],
        },
      ],
    },
  };
  h.setFetch(async (url) => {
    if (url === "../data/references.json") return { ok: true, json: async () => payload };
    if (url === "../assets/locales/references/koKR.json") {
      return {
        ok: true,
        json: async () => ({
          "k:pd": "독 피해",
          "k:rr": "9",
          "k:venom": "독사의",
          "k:type": "반지",
        }),
      };
    }
    return { ok: false };
  });

  await h.window.WikiReferences.initReferences();
  assert.match(root.innerHTML, /of Test Venom/);
  assert.equal(h.fetchCalls.filter((u) => u === "../data/references.json").length, 1);

  await h.triggerLocale("koKR");
  assert.match(root.innerHTML, /독사의/);
  assert.match(typeSelect.innerHTML, /반지/);
  assert.equal(h.fetchCalls.filter((u) => u === "../data/references.json").length, 1);
});

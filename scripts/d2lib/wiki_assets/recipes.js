/* Client-side Presentation renderer for Cube Recipes: consumes locale-neutral
   data/recipes.json + per-locale assets/locales/recipes/{locale}.json + WikiI18n.
   Supports live search, category filters, and in-place wiki:localechange swaps
   without re-fetching data/recipes.json. */
(() => {
  const onSearchInput = (globalThis.WikiCommon && globalThis.WikiCommon.onSearchInput)
    || ((el, handler) => { if (el) el.addEventListener("input", handler); });
  const {
    escapeHtml,
    normalizeText,
    tUi,
    activeLocaleCode,
    resolveString: resolveCommonString,
    createStringsLoader: createCommonStringsLoader,
  } = globalThis.WikiCommon;

  const resolveString = (stringsMap, key, fallback = "") => resolveCommonString(stringsMap, key, fallback, false);
  const createStringsLoader = (stringsRoot) => createCommonStringsLoader(stringsRoot, "#recipes-strings");

  const PAGE_I18N = {
    all: {
      heading: ["recipes.all_group_heading", "Searchable Recipes"],
      desc: ["recipes.all_group_desc", "Flattened from the player recipe pages. Use Raw Cube Rows only when you need exact cubemain row detail."],
    },
    raw: {
      heading: ["recipes.raw_group_heading", "All Recipes"],
      desc: ["recipes.raw_group_desc", "Disabled rows and internal separator rows are excluded."],
    },
  };

  function resolveList(stringsMap, keys) {
    if (!Array.isArray(keys)) return [];
    return keys.map((k) => resolveString(stringsMap, k, "")).filter(Boolean);
  }

  // ["Eld Rune", "Eld Rune", "Eld Rune"] -> ["3 × Eld Rune"], keeping first-seen order.
  function collapseRepeats(items) {
    const counts = new Map();
    items.forEach((item) => counts.set(item, (counts.get(item) || 0) + 1));
    return [...counts].map(([item, n]) => (n > 1 ? `${n} × ${item}` : item));
  }

  function renderFilterBar(filters, activeFilter, labelResolver, ariaLabel) {
    if (!Array.isArray(filters) || !filters.length) return "";
    const buttons = [
      `<button class="filter-button${activeFilter === "all" ? " is-active" : ""}" type="button" data-recipe-filter="all" aria-pressed="${activeFilter === "all"}">${escapeHtml(tUi("common.all", "All"))}</button>`,
      ...filters.map((f) => {
        const val = String(f.value || "");
        const isActive = activeFilter === val;
        const label = labelResolver(f);
        return `<button class="filter-button${isActive ? " is-active" : ""}" type="button" data-recipe-filter="${escapeHtml(val)}" aria-pressed="${isActive}">${escapeHtml(label)} <span class="filter-count">${Number(f.count || 0)}</span></button>`;
      }),
    ];
    return `<div class="recipe-filter-bar" aria-label="${escapeHtml(ariaLabel)}">${buttons.join("")}</div>`;
  }

  function matchesFilterAndQuery(filterTags, activeFilter, haystack, query) {
    if (activeFilter !== "all") {
      const tags = String(filterTags || "").split("|").map((t) => normalizeText(t)).filter(Boolean);
      if (!tags.includes(normalizeText(activeFilter))) return false;
    }
    if (query && !normalizeText(haystack).includes(query)) return false;
    return true;
  }

  function renderCrafting(data, stringsMap, state) {
    const crafting = data.crafting || {};
    const filterHtml = renderFilterBar(
      crafting.filters || [],
      state.filter,
      (f) => tUi(`recipes.crafting.filter.${f.value}`, resolveString(stringsMap, f.label_key, f.value)),
      tUi("recipes.crafting_filters_aria", "Crafting filters")
    );
    const thItemType = tUi("recipes.th_item_type", "Item type");
    const thVariant = tUi("recipes.th_variant", "Variant");
    const thIngredients = tUi("recipes.th_ingredients", "Ingredients");
    const thFixed = tUi("recipes.th_fixed_properties", "Fixed properties");
    const thResult = tUi("recipes.th_result", "Result");

    const sectionsHtml = (crafting.sections || []).map((sec) => {
      const secId = String(sec.id || "");
      const secTitle = tUi(`recipes.crafting.section.${secId}.title`, resolveString(stringsMap, sec.title_key, secId));
      const secSummary = tUi(`recipes.crafting.section.${secId}.summary`, resolveString(stringsMap, sec.summary_key, ""));
      const rowsOut = [];
      (sec.rows || []).forEach((row) => {
        const itemType = resolveString(stringsMap, row.item_type_key);
        (row.variants || []).forEach((variant) => {
          const vLabel = resolveString(stringsMap, variant.variant_key);
          const ingredients = resolveList(stringsMap, variant.ingredients_keys);
          const fixedProps = resolveList(stringsMap, variant.fixed_properties_keys);
          const output = resolveString(stringsMap, variant.output_key);
          const hay = [secTitle, secSummary, itemType, vLabel, ingredients.join(" "), fixedProps.join(" "), output].join(" ");
          if (!matchesFilterAndQuery(sec.filter_tags, state.filter, hay, state.query)) return;
          rowsOut.push(`
            <tr data-filter-tags="${escapeHtml(sec.filter_tags || "")}">
              <td data-label="${escapeHtml(thItemType)}"><strong>${escapeHtml(itemType)}</strong></td>
              <td data-label="${escapeHtml(thVariant)}">${escapeHtml(vLabel)}</td>
              <td data-label="${escapeHtml(thIngredients)}">${escapeHtml(ingredients.join(" + "))}</td>
              <td data-label="${escapeHtml(thFixed)}">${fixedProps.map((p) => `<div>${escapeHtml(p)}</div>`).join("")}</td>
              <td data-label="${escapeHtml(thResult)}">${escapeHtml(output)}</td>
            </tr>
          `);
        });
      });
      if (!rowsOut.length) return "";
      const countText = tUi("recipes.item_types_count", "{count} item types", { count: (sec.rows || []).length });
      return `
        <section id="${escapeHtml(secId)}" class="recipe-group" data-filter-tags="${escapeHtml(sec.filter_tags || "")}">
          <div class="recipe-group-head">
            <div>
              <h2>${escapeHtml(secTitle)}</h2>
              <p class="recipe-group-desc">${escapeHtml(secSummary)}</p>
            </div>
            <span class="recipe-group-count">${escapeHtml(countText)}</span>
          </div>
          <div class="table-wrap">
            <table class="recipe-table recipe-matrix">
              <thead><tr><th>${escapeHtml(thItemType)}</th><th>${escapeHtml(thVariant)}</th><th>${escapeHtml(thIngredients)}</th><th>${escapeHtml(thFixed)}</th><th>${escapeHtml(thResult)}</th></tr></thead>
              <tbody>${rowsOut.join("")}</tbody>
            </table>
          </div>
        </section>
      `;
    }).filter(Boolean);

    const emptyHtml = !sectionsHtml.length
      ? `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`
      : "";
    return `${filterHtml}<div class="recipe-groups">${sectionsHtml.join("")}</div>${emptyHtml}`;
  }

  function renderCorruptions(data, stringsMap, state) {
    const corr = data.corruptions || {};
    const filterHtml = renderFilterBar(
      corr.filters || [],
      state.filter,
      (f) => tUi(`recipes.filter.${String(f.value || "").replaceAll("-", "_")}`, resolveString(stringsMap, f.label_key, f.value)),
      tUi("recipes.corruptions_filters_aria", "Corruption filters")
    );
    const sections = corr.sections || [
      { id: "either-standard-corruptions", title_key: "", fallback: "Standard of Heroes or The Divine Standard", summaries: corr.combined_summaries || [] },
      { id: "standard-corruptions", title_key: "", fallback: "Standard of Heroes only", summaries: corr.standard_summaries || [] },
      { id: "divine-corruptions", title_key: "", fallback: "The Divine Standard only", summaries: corr.divine_summaries || [] },
    ];
    const thChance = tUi("recipes.th_chance", "Chance");
    const thOutcome = tUi("recipes.th_outcome", "Outcome");
    const thRoll = tUi("recipes.th_roll", "Roll");
    const groupDesc = tUi("recipes.corruptions_group_desc", "Grouped chance tables for this corruption material.");

    const sectionsHtml = sections.map((sec) => {
      const secId = String(sec.id || "");
      const secTitle = resolveString(stringsMap, sec.title_key, sec.fallback || secId);
      const cardsHtml = (sec.summaries || []).map((summary) => {
        const title = resolveString(stringsMap, summary.title_key);
        const inputs = resolveList(stringsMap, summary.inputs_keys);
        const outcomes = summary.outcomes || [];
        const outcomeTexts = outcomes.map((o) => [
          resolveString(stringsMap, o.chance_key, o.chance || ""),
          resolveString(stringsMap, o.label_key),
          resolveString(stringsMap, o.detail_key),
          resolveString(stringsMap, o.range_key),
          resolveString(stringsMap, o.roll_key, o.roll || ""),
        ].filter(Boolean));
        const hay = [secTitle, title, inputs.join(" "), outcomeTexts.flat().join(" ")].join(" ");
        const filterTag = summary.filter_tags || secId;
        if (!matchesFilterAndQuery(filterTag, state.filter, hay, state.query)) return "";
        const outcomesLabel = tUi("recipes.outcomes_count", "{count} outcomes", { count: outcomes.length });
        const rowsHtml = outcomes.map((o, idx) => {
          const [chance, label, detail, rangeText, rollText] = outcomeTexts[idx];
          const detailLine = detail ? `<div class="muted">${escapeHtml(detail)}</div>` : "";
          return `
            <tr>
              <td>${escapeHtml(chance)}</td>
              <td><strong>${escapeHtml(label)}</strong>${detailLine}</td>
              <td>${escapeHtml(rangeText || rollText)}</td>
            </tr>
          `;
        }).join("");
        return `
          <article class="corruption-summary-card" data-filter-tags="${escapeHtml(filterTag)}">
            <div class="corruption-summary-head">
              <div>
                <h3>${escapeHtml(title)}</h3>
                ${inputs.length ? `<div class="muted">${escapeHtml(inputs.join(" + "))}</div>` : ""}
              </div>
              <span>${escapeHtml(outcomesLabel)}</span>
            </div>
            <table class="corruption-summary-table">
              <thead><tr><th>${escapeHtml(thChance)}</th><th>${escapeHtml(thOutcome)}</th><th>${escapeHtml(thRoll)}</th></tr></thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </article>
        `;
      }).filter(Boolean);
      if (!cardsHtml.length) return "";
      const cardsCount = tUi("recipes.cards_count", "{count} cards", { count: cardsHtml.length });
      return `
        <section id="${escapeHtml(secId)}" class="recipe-group" data-filter-tags="${escapeHtml(secId)}">
          <div class="recipe-group-head">
            <div>
              <h2>${escapeHtml(secTitle)}</h2>
              <p class="recipe-group-desc">${escapeHtml(groupDesc)}</p>
            </div>
            <span class="recipe-group-count">${escapeHtml(cardsCount)}</span>
          </div>
          <div class="corruption-summary-grid">${cardsHtml.join("")}</div>
        </section>
      `;
    }).filter(Boolean);

    const emptyHtml = !sectionsHtml.length
      ? `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`
      : "";
    return `${filterHtml}<div class="recipe-groups">${sectionsHtml.join("")}</div>${emptyHtml}`;
  }

  function renderPierce(data, stringsMap, state) {
    const pierce = data.pierce || {};
    const filterHtml = renderFilterBar(
      pierce.filters || [],
      state.filter,
      (f) => tUi(`recipes.filter.${String(f.value || "").replaceAll("-", "_")}`, resolveString(stringsMap, f.label_key, f.value)),
      tUi("recipes.pierce_filters_aria", "Pierce filters")
    );
    const thFamily = tUi("recipes.th_family", "Family");
    const thProp = tUi("recipes.th_fixed_properties", "Property");
    const thIng = tUi("recipes.th_ingredients", "Ingredients");
    const thResult = tUi("recipes.th_result", "Result");
    const thTypes = tUi("recipes.th_eligible_types", "Eligible item types");

    const rowsHtml = (pierce.families || []).map((row) => {
      const family = resolveString(stringsMap, row.family_key);
      const property = resolveString(stringsMap, row.property_key);
      const ingredients = resolveList(stringsMap, row.ingredients_keys);
      const result = resolveString(stringsMap, row.result_key);
      const itemTypes = resolveList(stringsMap, row.item_types_keys);
      const hay = [family, property, ingredients.join(" "), result, itemTypes.join(" ")].join(" ");
      if (!matchesFilterAndQuery(row.filter_tags, state.filter, hay, state.query)) return "";
      return `
        <tr data-filter-tags="${escapeHtml(row.filter_tags || "")}">
          <td data-label="${escapeHtml(thFamily)}"><strong>${escapeHtml(family)}</strong></td>
          <td data-label="${escapeHtml(thProp)}">${escapeHtml(property)}</td>
          <td data-label="${escapeHtml(thIng)}">${escapeHtml(ingredients.join(" + "))}</td>
          <td data-label="${escapeHtml(thResult)}">${escapeHtml(result)}</td>
          <td data-label="${escapeHtml(thTypes)}">${escapeHtml(itemTypes.join(", "))}</td>
        </tr>
      `;
    }).filter(Boolean);

    const heading = tUi("recipes.pierce_matrix_heading", "Pierce Matrix");
    const desc = tUi("recipes.pierce_matrix_desc", "One row per pierce family and ingredient pattern.");
    const countText = tUi("common.rows_count", "{count} rows", { count: rowsHtml.length });
    const body = rowsHtml.length
      ? `
        <div class="recipe-groups">
          <section class="recipe-group">
            <div class="recipe-group-head">
              <div>
                <h2>${escapeHtml(heading)}</h2>
                <p class="recipe-group-desc">${escapeHtml(desc)}</p>
              </div>
              <span class="recipe-group-count">${escapeHtml(countText)}</span>
            </div>
            <div class="table-wrap">
              <table class="recipe-table">
                <thead><tr><th>${escapeHtml(thFamily)}</th><th>${escapeHtml(thProp)}</th><th>${escapeHtml(thIng)}</th><th>${escapeHtml(thResult)}</th><th>${escapeHtml(thTypes)}</th></tr></thead>
                <tbody>${rowsHtml.join("")}</tbody>
              </table>
            </div>
          </section>
        </div>
      `
      : `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
    return `${filterHtml}${body}`;
  }

  function renderSectionedRecipes(pageObj, kind, stringsMap, state) {
    const uiPrefix = kind === "reforge_upgrade" ? "recipes.reforge.section." : "recipes.materials.section.";
    const filtersAria = tUi(
      kind === "reforge_upgrade" ? "recipes.reforge_filters_aria" : "recipes.materials_filters_aria",
      "Recipe filters"
    );
    const filterHtml = renderFilterBar(
      pageObj.filters || [],
      state.filter,
      (f) => tUi(`${uiPrefix}${f.value}`, resolveString(stringsMap, f.label_key, f.value)),
      filtersAria
    );
    const thRecipe = tUi("recipes.th_recipe", "Recipe");
    const thIng = tUi("recipes.th_ingredients", "Ingredients");
    const thResult = tUi("recipes.th_result", "Result");
    const thNotes = tUi("recipes.th_notes", "Notes");

    const sectionsHtml = (pageObj.sections || []).map((sec) => {
      const secId = String(sec.id || "");
      const secTitle = tUi(`${uiPrefix}${secId}`, resolveString(stringsMap, sec.title_key, secId));
      const secSummary = resolveString(stringsMap, sec.summary_key);
      const filterTag = sec.filter_tags || secId;
      const rowsHtml = (sec.rows || []).map((row) => {
        const desc = resolveString(stringsMap, row.description_key || row.recipe_key);
        const ingredients = resolveList(stringsMap, row.ingredients_keys);
        const results = resolveList(stringsMap, row.results_keys);
        const notes = resolveList(stringsMap, row.details_keys || row.notes_keys);
        const hay = [secTitle, desc, ingredients.join(" "), results.join(" "), notes.join(" ")].join(" ");
        if (!matchesFilterAndQuery(filterTag, state.filter, hay, state.query)) return "";
        return `
          <tr data-filter-tags="${escapeHtml(filterTag)}">
            <td data-label="${escapeHtml(thRecipe)}"><strong>${escapeHtml(desc)}</strong></td>
            <td data-label="${escapeHtml(thIng)}">${escapeHtml(ingredients.join(" + "))}</td>
            <td data-label="${escapeHtml(thResult)}">${results.map((r) => `<div>${escapeHtml(r)}</div>`).join("")}</td>
            <td data-label="${escapeHtml(thNotes)}">${notes.map((n) => `<div>${escapeHtml(n)}</div>`).join("")}</td>
          </tr>
        `;
      }).filter(Boolean);
      if (!rowsHtml.length) return "";
      const countText = tUi("common.rows_count", "{count} rows", { count: rowsHtml.length });
      return `
        <section id="${escapeHtml(secId)}" class="recipe-group" data-filter-tags="${escapeHtml(filterTag)}">
          <div class="recipe-group-head">
            <div>
              <h2>${escapeHtml(secTitle)}</h2>
              ${secSummary ? `<p class="recipe-group-desc">${escapeHtml(secSummary)}</p>` : ""}
            </div>
            <span class="recipe-group-count">${escapeHtml(countText)}</span>
          </div>
          <div class="table-wrap">
            <table class="recipe-table">
              <thead><tr><th>${escapeHtml(thRecipe)}</th><th>${escapeHtml(thIng)}</th><th>${escapeHtml(thResult)}</th><th>${escapeHtml(thNotes)}</th></tr></thead>
              <tbody>${rowsHtml.join("")}</tbody>
            </table>
          </div>
        </section>
      `;
    }).filter(Boolean);

    const emptyHtml = !sectionsHtml.length
      ? `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`
      : "";
    return `${filterHtml}<div class="recipe-groups">${sectionsHtml.join("")}</div>${emptyHtml}`;
  }

  function renderAllRecipes(data, stringsMap, state) {
    const allObj = data.all || {};
    const filterHtml = renderFilterBar(
      allObj.filters || [],
      state.filter,
      (f) => tUi(`recipes.filter.${String(f.value || "").replaceAll("-", "_")}`, resolveString(stringsMap, f.label_key, f.value)),
      tUi("recipes.all_filters_aria", "All recipe filters")
    );
    const thSys = tUi("recipes.th_system", "System");
    const thCat = tUi("recipes.th_category", "Category");
    const thRec = tUi("recipes.th_recipe", "Recipe");
    const thIn = tUi("recipes.th_inputs", "Inputs");
    const thOut = tUi("recipes.th_outputs", "Outputs");
    const thNotes = tUi("recipes.th_notes", "Notes");

    const rowsHtml = (allObj.rows || []).map((row) => {
      const system = resolveString(stringsMap, row.system_key);
      const category = resolveString(stringsMap, row.category_key);
      const recipe = resolveString(stringsMap, row.recipe_key);
      const ingredients = resolveList(stringsMap, row.ingredients_keys);
      const results = resolveList(stringsMap, row.results_keys);
      const details = resolveList(stringsMap, row.details_keys || row.notes_keys);
      const hay = [system, category, recipe, ingredients.join(" "), results.join(" "), details.join(" ")].join(" ");
      if (!matchesFilterAndQuery(row.filter_tags, state.filter, hay, state.query)) return "";
      return `
        <tr data-filter-tags="${escapeHtml(row.filter_tags || "")}">
          <td data-label="${escapeHtml(thSys)}">${escapeHtml(system)}</td>
          <td data-label="${escapeHtml(thCat)}">${escapeHtml(category)}</td>
          <td data-label="${escapeHtml(thRec)}"><strong>${escapeHtml(recipe)}</strong></td>
          <td data-label="${escapeHtml(thIn)}">${escapeHtml(ingredients.join(" + "))}</td>
          <td data-label="${escapeHtml(thOut)}">${results.map((r) => `<div>${escapeHtml(r)}</div>`).join("")}</td>
          <td data-label="${escapeHtml(thNotes)}">${details.map((d) => `<div>${escapeHtml(d)}</div>`).join("")}</td>
        </tr>
      `;
    }).filter(Boolean);

    const heading = tUi(...PAGE_I18N.all.heading);
    const desc = tUi(...PAGE_I18N.all.desc);
    const countText = tUi("common.rows_count", "{count} rows", { count: rowsHtml.length });
    const body = rowsHtml.length
      ? `
        <div class="recipe-groups">
          <section class="recipe-group">
            <div class="recipe-group-head">
              <div>
                <h2>${escapeHtml(heading)}</h2>
                <p class="recipe-group-desc">${escapeHtml(desc)}</p>
              </div>
              <span class="recipe-group-count">${escapeHtml(countText)}</span>
            </div>
            <div class="table-wrap">
              <table class="recipe-table">
                <thead><tr><th>${escapeHtml(thSys)}</th><th>${escapeHtml(thCat)}</th><th>${escapeHtml(thRec)}</th><th>${escapeHtml(thIn)}</th><th>${escapeHtml(thOut)}</th><th>${escapeHtml(thNotes)}</th></tr></thead>
                <tbody>${rowsHtml.join("")}</tbody>
              </table>
            </div>
          </section>
        </div>
      `
      : `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
    return `${filterHtml}${body}`;
  }

  function renderRawRecipes(data, stringsMap, state) {
    const rawObj = data.raw || {};
    const thDesc = tUi("recipes.th_description", "Description");
    const thIn = tUi("recipes.th_inputs", "Inputs");
    const thOut = tUi("recipes.th_outputs", "Outputs");
    const rowsHtml = (rawObj.rows || []).map((row) => {
      const desc = resolveString(stringsMap, row.description_key);
      const inputs = resolveList(stringsMap, row.inputs_keys);
      const outputs = resolveList(stringsMap, row.outputs_keys);
      const rawIn = (row.raw_inputs || []).join(" + ");
      const rawOut = (row.raw_outputs || []).join(", ");
      const hay = [String(row.row ?? ""), desc, inputs.join(" "), outputs.join(" "), rawIn, rawOut].join(" ");
      if (state.query && !normalizeText(hay).includes(state.query)) return "";
      return `
        <tr>
          <td data-label="#">${escapeHtml(String(row.row ?? ""))}</td>
          <td data-label="${escapeHtml(thDesc)}"><strong>${escapeHtml(desc)}</strong></td>
          <td data-label="${escapeHtml(thIn)}">${escapeHtml(inputs.join(" + "))}${rawIn ? `<div class="muted"><code>${escapeHtml(rawIn)}</code></div>` : ""}</td>
          <td data-label="${escapeHtml(thOut)}">${outputs.map((o) => `<div>${escapeHtml(o)}</div>`).join("")}${rawOut ? `<div class="muted"><code>${escapeHtml(rawOut)}</code></div>` : ""}</td>
        </tr>
      `;
    }).filter(Boolean);

    const heading = tUi(...PAGE_I18N.raw.heading);
    const desc = tUi(...PAGE_I18N.raw.desc);
    const countText = tUi("common.rows_count", "{count} rows", { count: rowsHtml.length });
    return rowsHtml.length
      ? `
        <div class="recipe-groups">
          <section class="recipe-group">
            <div class="recipe-group-head">
              <div>
                <h2>${escapeHtml(heading)}</h2>
                <p class="recipe-group-desc">${escapeHtml(desc)}</p>
              </div>
              <span class="recipe-group-count">${escapeHtml(countText)}</span>
            </div>
            <div class="table-wrap">
              <table class="recipe-table">
                <thead><tr><th>#</th><th>${escapeHtml(thDesc)}</th><th>${escapeHtml(thIn)}</th><th>${escapeHtml(thOut)}</th></tr></thead>
                <tbody>${rowsHtml.join("")}</tbody>
              </table>
            </div>
          </section>
        </div>
      `
      : `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
  }

  const EMPTY_HTML = () => `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;

  function materialsSection(data, sectionId) {
    return ((data.materials || {}).sections || []).find((sec) => String(sec.id || "") === sectionId) || null;
  }

  function sectionTitle(stringsMap, sec, uiKey) {
    return tUi(uiKey, resolveString(stringsMap, sec && sec.title_key, (sec && sec.id) || ""));
  }

  // One row of a section list: lead with what you get; generated titles only repeat
  // "ingredients -> results", so they are dropped in favour of the results.
  function renderRecipeListRows(sec, stringsMap, state, secTitle, showNotes) {
    const thRecipe = tUi("recipes.th_recipe", "Recipe");
    const thIng = tUi("recipes.th_ingredients", "Ingredients");
    const thNotes = tUi("recipes.th_notes", "Notes");
    const filterTag = sec.filter_tags || sec.id || "";
    return (sec.rows || []).map((row) => {
      const desc = resolveString(stringsMap, row.description_key || row.recipe_key);
      const ingredients = resolveList(stringsMap, row.ingredients_keys);
      const results = resolveList(stringsMap, row.results_keys);
      const notes = resolveList(stringsMap, row.details_keys || row.notes_keys);
      const hay = [secTitle, desc, ingredients.join(" "), results.join(" "), notes.join(" ")].join(" ");
      if (!matchesFilterAndQuery(filterTag, state.filter, hay, state.query)) return "";
      const generated = row.generated_title !== false && results.length > 0;
      const headline = generated ? results.join(", ") : desc;
      const subResults = generated ? "" : results.map((r) => `<div class="recipe-result-line">${escapeHtml(r)}</div>`).join("");
      return `
        <tr data-filter-tags="${escapeHtml(filterTag)}">
          <td data-label="${escapeHtml(thRecipe)}"><strong>${escapeHtml(headline)}</strong>${subResults}</td>
          <td data-label="${escapeHtml(thIng)}">${escapeHtml(ingredients.join(" + "))}</td>
          ${showNotes ? `<td data-label="${escapeHtml(thNotes)}">${notes.map((n) => `<div>${escapeHtml(n)}</div>`).join("")}</td>` : ""}
        </tr>
      `;
    }).filter(Boolean);
  }

  function renderRecipeListSection(sec, stringsMap, state, secTitle, secSummary) {
    const showNotes = (sec.rows || []).some((row) => (row.details_keys || row.notes_keys || []).length);
    const rowsHtml = renderRecipeListRows(sec, stringsMap, state, secTitle, showNotes);
    if (!rowsHtml.length) return { html: "", count: 0 };
    const thRecipe = tUi("recipes.th_recipe", "Recipe");
    const thIng = tUi("recipes.th_ingredients", "Ingredients");
    const thNotes = tUi("recipes.th_notes", "Notes");
    const countText = tUi("common.entries_count", "{count} entries", { count: rowsHtml.length });
    const html = `
      <section id="${escapeHtml(String(sec.id || ""))}" class="recipe-group">
        <div class="recipe-group-head">
          <div>
            <h2>${escapeHtml(secTitle)}</h2>
            ${secSummary ? `<p class="recipe-group-desc">${escapeHtml(secSummary)}</p>` : ""}
          </div>
          <span class="recipe-group-count">${escapeHtml(countText)}</span>
        </div>
        <div class="table-wrap">
          <table class="recipe-table recipe-list-table">
            <thead><tr><th>${escapeHtml(thRecipe)}</th><th>${escapeHtml(thIng)}</th>${showNotes ? `<th>${escapeHtml(thNotes)}</th>` : ""}</tr></thead>
            <tbody>${rowsHtml.join("")}</tbody>
          </table>
        </div>
      </section>
    `;
    return { html, count: rowsHtml.length };
  }

  function renderUpgradesTab(data, stringsMap, state) {
    const page = data.reforge_upgrade || {};
    const filterHtml = renderFilterBar(
      page.filters || [],
      state.filter,
      (f) => tUi(`recipes.reforge.section.${f.value}`, resolveString(stringsMap, f.label_key, f.value)),
      tUi("recipes.reforge_filters_aria", "Reforge and upgrade filters")
    );
    let count = 0;
    const parts = (page.sections || []).map((sec) => {
      const secId = String(sec.id || "");
      const title = sectionTitle(stringsMap, sec, `recipes.reforge.section.${secId}`);
      const out = renderRecipeListSection(sec, stringsMap, state, title, resolveString(stringsMap, sec.summary_key));
      count += out.count;
      return out.html;
    }).filter(Boolean);
    return { html: `${filterHtml}<div class="recipe-groups">${parts.join("")}</div>${parts.length ? "" : EMPTY_HTML()}`, count };
  }

  function renderMaterialsSectionTab(sectionId, uiKey) {
    return (data, stringsMap, state) => {
      const sec = materialsSection(data, sectionId);
      if (!sec) return { html: EMPTY_HTML(), count: 0 };
      const title = sectionTitle(stringsMap, sec, uiKey);
      const out = renderRecipeListSection(sec, stringsMap, { ...state, filter: "all" }, title, "");
      return { html: out.count ? `<div class="recipe-groups">${out.html}</div>` : EMPTY_HTML(), count: out.count };
    };
  }

  function renderGiftsTab(data, stringsMap, state) {
    const sec = materialsSection(data, "holiday-gifts");
    if (!sec) return { html: EMPTY_HTML(), count: 0 };
    const thGift = tUi("recipes.th_gift", "Gift");
    const thContents = tUi("recipes.th_contents", "Contents");
    const rowsHtml = (sec.rows || []).map((row) => {
      const gift = resolveString(stringsMap, row.variant_key) || resolveString(stringsMap, row.description_key);
      const results = resolveList(stringsMap, row.results_keys);
      const hay = [gift, results.join(" ")].join(" ");
      if (state.query && !normalizeText(hay).includes(state.query)) return "";
      return `
        <tr>
          <td data-label="${escapeHtml(thGift)}"><strong>${escapeHtml(gift)}</strong></td>
          <td data-label="${escapeHtml(thContents)}">${escapeHtml(results.join(", "))}</td>
        </tr>
      `;
    }).filter(Boolean);
    if (!rowsHtml.length) return { html: EMPTY_HTML(), count: 0 };
    const title = sectionTitle(stringsMap, sec, "recipes.tab.gifts");
    const countText = tUi("common.entries_count", "{count} entries", { count: rowsHtml.length });
    const html = `
      <div class="recipe-groups">
        <section id="holiday-gifts" class="recipe-group">
          <div class="recipe-group-head"><div><h2>${escapeHtml(title)}</h2></div><span class="recipe-group-count">${escapeHtml(countText)}</span></div>
          <div class="table-wrap">
            <table class="recipe-table recipe-gift-table">
              <thead><tr><th>${escapeHtml(thGift)}</th><th>${escapeHtml(thContents)}</th></tr></thead>
              <tbody>${rowsHtml.join("")}</tbody>
            </table>
          </div>
        </section>
      </div>
    `;
    return { html, count: rowsHtml.length };
  }

  function renderRunesTab(data, stringsMap, state) {
    const table = (data.materials || {}).rune_table || [];
    const thRune = tUi("recipes.th_rune", "Rune");
    const thMade = tUi("recipes.th_made_from", "Made from");
    const thBreaks = tUi("recipes.th_breaks_into", "Breaks down into");
    const stepText = (step, label, withResult) => {
      // "(Qty: 1)" is the default and only adds noise here.
      const ingredients = resolveList(stringsMap, step.ingredients_keys).map((t) => t.replace(/\s*\(Qty: 1\)/, "")).join(" + ");
      const results = collapseRepeats(resolveList(stringsMap, step.results_keys)).join(", ");
      return withResult || (results && results !== label) ? `${ingredients} → ${results}` : ingredients;
    };
    const rowsHtml = table.map((row) => {
      const label = resolveString(stringsMap, row.label_key, row.code || "");
      const made = (row.made_from || []).map((step) => stepText(step, label, false));
      const breaks = (row.breaks_into || []).map((step) => stepText(step, label, true));
      const hay = [label, row.code || "", made.join(" "), breaks.join(" ")].join(" ");
      if (state.query && !normalizeText(hay).includes(state.query)) return "";
      const list = (items) => items.length
        ? items.map((t) => `<div class="recipe-step">${escapeHtml(t)}</div>`).join("")
        : '<span class="text-muted">-</span>';
      return `
        <tr>
          <td data-label="${escapeHtml(thRune)}"><strong>${escapeHtml(label)}</strong></td>
          <td data-label="${escapeHtml(thMade)}">${list(made)}</td>
          <td data-label="${escapeHtml(thBreaks)}">${list(breaks)}</td>
        </tr>
      `;
    }).filter(Boolean);
    if (!rowsHtml.length) {
      // Fall back to the ladder rows when the data has no rune table.
      if (!table.length) return renderMaterialsSectionTab("rune-ladders", "recipes.materials.section.rune_ladders")(data, stringsMap, state);
      return { html: EMPTY_HTML(), count: 0 };
    }
    const title = tUi("recipes.materials.section.rune_ladders", "Rune Ladders");
    const countText = tUi("common.entries_count", "{count} entries", { count: rowsHtml.length });
    const html = `
      <div class="recipe-groups">
        <section id="rune-ladders" class="recipe-group">
          <div class="recipe-group-head"><div><h2>${escapeHtml(title)}</h2></div><span class="recipe-group-count">${escapeHtml(countText)}</span></div>
          <div class="table-wrap">
            <table class="recipe-table recipe-rune-table">
              <thead><tr><th>${escapeHtml(thRune)}</th><th>${escapeHtml(thMade)}</th><th>${escapeHtml(thBreaks)}</th></tr></thead>
              <tbody>${rowsHtml.join("")}</tbody>
            </table>
          </div>
        </section>
      </div>
    `;
    return { html, count: rowsHtml.length };
  }

  // Wrap the existing page renderers (HTML only) with an entry count.
  function counted(render, selector) {
    return (data, stringsMap, state) => {
      const html = render(data, stringsMap, state);
      const count = (html.match(selector) || []).length;
      return { html, count };
    };
  }

  const ROW_RE = /<tr data-filter-tags=/g;
  const CARD_RE = /<article class="corruption-summary-card"/g;

  const TABS = [
    { id: "crafting", label: ["recipes.crafting_heading", "Crafting"], render: counted(renderCrafting, ROW_RE) },
    { id: "corruptions", label: ["recipes.corruptions_heading", "Corruptions"], render: counted(renderCorruptions, CARD_RE) },
    { id: "pierce", label: ["recipes.pierce_heading", "Pierce Crafts"], render: counted(renderPierce, ROW_RE) },
    { id: "upgrades", label: ["recipes.reforge_heading", "Reforge, Socket, and Upgrade"], render: renderUpgradesTab },
    { id: "runes", label: ["recipes.materials.section.rune_ladders", "Rune Ladders"], render: renderRunesTab },
    { id: "materials", label: ["recipes.materials.section.materials", "Materials and Conversions"], render: renderMaterialsSectionTab("materials", "recipes.materials.section.materials") },
    { id: "gifts", label: ["recipes.tab.gifts", "Holiday Gifts"], render: renderGiftsTab },
    { id: "quests", label: ["recipes.materials.section.quests", "Quest, Reward, and Utility"], render: renderMaterialsSectionTab("quests", "recipes.materials.section.quests") },
    { id: "all", label: ["recipes.all_heading", "All Recipes"], render: counted(renderAllRecipes, ROW_RE) },
  ];
  const TAB_IDS = TABS.map((tab) => tab.id);
  // Old per-page kinds (data-recipes-page) map onto tabs.
  const LEGACY_TAB = { overview: "crafting", reforge_upgrade: "upgrades", materials: "runes" };

  function tabFromKind(kind) {
    const clean = String(kind || "").replace(/^#/, "");
    if (TAB_IDS.includes(clean)) return clean;
    return LEGACY_TAB[clean] || "crafting";
  }

  // Renders the tab bar plus the active tab. Every tab is rendered so the bar can
  // show how many entries each one has for the current search.
  function renderRecipesApp(data, stringsMap, state, options = {}) {
    const results = {};
    TABS.forEach((tab) => {
      const tabState = { filter: (state.filters && state.filters[tab.id]) || "all", query: state.query || "" };
      results[tab.id] = tab.render(data, stringsMap, tabState);
    });
    const hubHref = options.hubHref || "";
    const asLinks = Boolean(options.linkTabs);
    const tabsHtml = TABS.map((tab) => {
      const isActive = !asLinks && tab.id === state.tab;
      const label = tUi(...tab.label);
      const count = `<span class="filter-count">${results[tab.id].count}</span>`;
      if (asLinks) {
        return `<a class="recipe-tab" href="${escapeHtml(`${hubHref}#${tab.id}`)}">${escapeHtml(label)} ${count}</a>`;
      }
      const empty = results[tab.id].count === 0 ? " is-empty" : "";
      return `<button class="recipe-tab${isActive ? " is-active" : ""}${empty}" type="button" role="tab" aria-selected="${isActive}" data-recipe-tab="${tab.id}">${escapeHtml(label)} ${count}</button>`;
    }).join("");
    const rawLabel = tUi("recipes.raw_heading", "Raw Cube Rows");
    const rawHtml = options.rawHref
      ? `<a class="recipe-tab recipe-tab-raw${options.rawActive ? " is-active" : ""}" href="${escapeHtml(options.rawHref)}">${escapeHtml(rawLabel)}</a>`
      : "";
    const bar = `<nav class="recipe-tabs" role="tablist" aria-label="${escapeHtml(tUi("recipes.heading", "Cube Recipes"))}">${tabsHtml}${rawHtml}</nav>`;
    if (asLinks) return bar;

    const active = results[state.tab] || { html: "", count: 0 };
    let notice = "";
    if (state.query && active.count === 0) {
      const elsewhere = TABS.filter((tab) => results[tab.id].count > 0);
      if (elsewhere.length) {
        const links = elsewhere.map((tab) => `<button class="filter-button" type="button" data-recipe-tab="${tab.id}">${escapeHtml(tUi(...tab.label))} <span class="filter-count">${results[tab.id].count}</span></button>`).join("");
        notice = `<div class="recipe-search-elsewhere"><p>${escapeHtml(tUi("recipes.search_other_tabs", "No matches in this tab. Matches in other tabs:"))}</p><div class="recipe-filter-bar">${links}</div></div>`;
      }
    }
    const body = notice || active.html;
    return `${bar}<div class="recipe-tab-panel" role="tabpanel">${body}</div>`;
  }

  // Single-view renderer kept for the Raw page and direct callers.
  function renderRecipesView(pageKind, data, stringsMap, state = { filter: "all", query: "" }) {
    if (pageKind === "raw") return renderRawRecipes(data, stringsMap, state);
    const tab = TABS.find((t) => t.id === tabFromKind(pageKind));
    return tab ? tab.render(data, stringsMap, state).html : "";
  }

  function readUrlState() {
    if (typeof window === "undefined" || !window.location) return { query: "", hash: "" };
    const params = new URLSearchParams(window.location.search || "");
    return { query: params.get("q") || "", hash: String(window.location.hash || "").replace(/^#/, "") };
  }

  function writeUrlState(state, isRaw) {
    if (typeof window === "undefined" || !window.history || typeof window.history.replaceState !== "function") return;
    try {
      const url = new URL(window.location.href);
      if (state.rawQuery) url.searchParams.set("q", state.rawQuery);
      else url.searchParams.delete("q");
      url.searchParams.delete("filter");
      if (!isRaw) url.hash = state.tab;
      if (url.href !== window.location.href) window.history.replaceState(null, "", url.href);
    } catch {
      // Ignore URL errors (e.g. file:// previews).
    }
  }

  async function initRecipes() {
    const root = document.querySelector("#recipes-root");
    if (!root) return;
    const dataUrl = root.dataset.recipesUrl;
    if (!dataUrl || typeof fetch !== "function") return;
    const pageKind = root.dataset.recipesPage || "overview";
    const isRaw = pageKind === "raw";
    const hubHref = root.dataset.recipesHub || "";
    const rawHref = root.dataset.recipesRawHref || "";
    const stringsRoot = root.dataset.recipesStringsRoot || "";
    const loadStrings = createStringsLoader(stringsRoot);
    const searchInput = document.querySelector("#recipes-search");
    const tabsHost = document.querySelector("#recipes-tabs");
    const urlState = readUrlState();
    const legacyFilter = typeof window !== "undefined" && window.location
      ? new URLSearchParams(window.location.search || "").get("filter")
      : null;
    const state = {
      tab: tabFromKind(TAB_IDS.includes(urlState.hash) ? urlState.hash : pageKind),
      filters: {},
      rawQuery: urlState.query || (searchInput ? searchInput.value : "") || "",
      query: "",
      filter: "all",
    };
    if (legacyFilter) state.filters[state.tab] = legacyFilter;
    state.query = normalizeText(state.rawQuery);
    if (searchInput && state.rawQuery) searchInput.value = state.rawQuery;

    // Start the strings pack download alongside the data (the loader dedupes the request).
    loadStrings(activeLocaleCode());
    const resp = await fetch(dataUrl);
    if (!resp || !resp.ok) return;
    const data = await resp.json();

    async function renderNow(localeCode) {
      const stringsMap = await loadStrings(localeCode || activeLocaleCode());
      if (isRaw) {
        if (tabsHost) tabsHost.innerHTML = renderRecipesApp(data, stringsMap, state, { linkTabs: true, hubHref, rawHref: "./", rawActive: true });
        root.innerHTML = renderRawRecipes(data, stringsMap, { filter: "all", query: state.query });
        return;
      }
      root.innerHTML = renderRecipesApp(data, stringsMap, state, { hubHref, rawHref });
    }

    function setTab(tabId) {
      if (!TAB_IDS.includes(tabId)) return;
      state.tab = tabId;
      writeUrlState(state, isRaw);
      renderNow(activeLocaleCode());
    }

    if (typeof root.addEventListener === "function") {
      root.addEventListener("click", (event) => {
        const target = event && event.target;
        const el = target && typeof target.closest === "function" ? target.closest("[data-recipe-tab], [data-recipe-filter]") : null;
        if (!el) return;
        if (el.dataset.recipeTab) {
          setTab(el.dataset.recipeTab);
          return;
        }
        state.filters[state.tab] = String(el.dataset.recipeFilter || "all");
        renderNow(activeLocaleCode());
      });
    }
    if (searchInput) {
      onSearchInput(searchInput, () => {
        state.rawQuery = searchInput.value || "";
        state.query = normalizeText(state.rawQuery);
        writeUrlState(state, isRaw);
        renderNow(activeLocaleCode());
      });
    }
    if (typeof window !== "undefined" && typeof window.addEventListener === "function" && !isRaw) {
      window.addEventListener("hashchange", () => {
        const next = readUrlState().hash;
        if (TAB_IDS.includes(next) && next !== state.tab) {
          state.tab = next;
          renderNow(activeLocaleCode());
        }
      });
    }
    if (typeof document.addEventListener === "function") {
      document.addEventListener("wiki:localechange", (event) => {
        const nextLocale = event && event.detail && event.detail.locale;
        return renderNow(nextLocale || activeLocaleCode());
      });
    }
    await renderNow(activeLocaleCode());
  }

  if (typeof window !== "undefined") {
    window.WikiRecipes = {
      renderRecipesView,
      renderRecipesApp,
      initRecipes,
    };
  }
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => { initRecipes().catch(console.error); });
    } else {
      initRecipes().catch(console.error);
    }
  }
})();

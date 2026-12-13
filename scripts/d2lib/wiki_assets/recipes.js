/* Client-side Presentation renderer for Cube Recipes: consumes locale-neutral
   data/recipes.json + per-locale assets/locales/recipes/{locale}.json + WikiI18n.
   Supports live search, category filters, and in-place wiki:localechange swaps
   without re-fetching data/recipes.json. */
(() => {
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

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function normalizeText(value) {
    return String(value ?? "")
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function tUi(key, fallback, vars) {
    if (typeof window !== "undefined" && window.WikiI18n && typeof window.WikiI18n.tUi === "function") {
      return window.WikiI18n.tUi(key, fallback, vars);
    }
    let text = String(fallback ?? key);
    if (vars) {
      Object.keys(vars).forEach((name) => {
        text = text.replaceAll(`{${name}}`, String(vars[name] ?? ""));
      });
    }
    return text;
  }

  function activeLocaleCode() {
    if (typeof window !== "undefined" && window.WikiI18n && typeof window.WikiI18n.getLocale === "function") {
      return window.WikiI18n.getLocale() || "enUS";
    }
    const loc = typeof document !== "undefined" && document.body && document.body.dataset && document.body.dataset.locale;
    return String(loc || "enUS").trim() || "enUS";
  }

  function defaultLocaleCode() {
    if (typeof window !== "undefined" && window.WikiI18n && typeof window.WikiI18n.getDefaultLocale === "function") {
      return window.WikiI18n.getDefaultLocale() || "enUS";
    }
    return activeLocaleCode();
  }

  function resolveString(stringsMap, key, fallback = "") {
    const clean = String(key ?? "").trim();
    if (!clean) return String(fallback ?? "");
    if (stringsMap && Object.prototype.hasOwnProperty.call(stringsMap, clean) && stringsMap[clean] !== undefined && stringsMap[clean] !== "") {
      return String(stringsMap[clean]);
    }
    return String(fallback || "");
  }

  function resolveList(stringsMap, keys) {
    if (!Array.isArray(keys)) return [];
    return keys.map((k) => resolveString(stringsMap, k, "")).filter(Boolean);
  }

  function statusBadgeLabel(statusVal, newLabel) {
    const clean = String(statusVal || "unchanged").toLowerCase();
    if (clean === "added") return tUi("status.mod_only", `${newLabel} Only`, { new_label: newLabel });
    if (clean === "modified") return tUi("status.modified", "Modified");
    if (clean === "removed") return tUi("status.removed", "Removed");
    return tUi("status.unchanged", "Unchanged");
  }

  function createStringsLoader(stringsRoot) {
    const cache = {};
    const defaultLoc = defaultLocaleCode();
    try {
      const inline = typeof document !== "undefined" && typeof document.querySelector === "function"
        ? document.querySelector("#recipes-strings")
        : null;
      if (inline && inline.textContent) {
        const parsed = JSON.parse(inline.textContent);
        if (parsed && typeof parsed === "object") {
          cache[defaultLoc] = parsed;
        }
      }
    } catch {}

    return async (localeCode) => {
      const code = String(localeCode || defaultLoc).trim() || defaultLoc;
      if (cache[code]) return cache[code];
      if (!stringsRoot || typeof fetch !== "function") return cache[defaultLoc] || {};
      try {
        const resp = await fetch(`${stringsRoot}${encodeURIComponent(code)}.json`);
        if (resp && resp.ok) {
          const pack = await resp.json();
          if (pack && typeof pack === "object") {
            cache[code] = pack;
            return pack;
          }
        }
      } catch {}
      return cache[defaultLoc] || {};
    };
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

  function renderOverview(data, stringsMap) {
    const overview = data.overview || {};
    const counts = overview.counts || data.summary || {};
    const total = Number(counts.raw_enabled_rows ?? counts.total_recipes ?? 0);
    const craft = Number(counts.craft_rows ?? counts.craft_recipes ?? 0);
    const corruptions = Number(counts.corruption_cards ?? 0);
    const groups = Number(counts.display_groups ?? counts.group_count ?? 0);

    const cardsHtml = (overview.cards || []).map((card) => {
      const id = String(card.id || "");
      const ck = `recipes.card.${id.replaceAll("-", "_")}`;
      const action = tUi(`${ck}.action`, resolveString(stringsMap, card.action_key));
      const title = tUi(`${ck}.title`, resolveString(stringsMap, card.title_key));
      const summary = tUi(`${ck}.summary`, resolveString(stringsMap, card.summary_key));
      const countText = tUi("common.entries_count", "{count} entries", { count: Number(card.count || 0) });
      return `
        <a class="guide-card" href="${escapeHtml(card.href || "#")}">
          <span class="guide-card-kicker">${escapeHtml(action)}</span>
          <h2>${escapeHtml(title)}</h2>
          <p>${escapeHtml(summary)}</p>
          <span class="guide-card-action">${escapeHtml(countText)}</span>
        </a>
      `;
    }).join("");

    return `
      <div class="stat-grid">
        <div class="stat-cell"><strong>${total}</strong><span>${escapeHtml(tUi("recipes.metric_total", "total recipes"))}</span></div>
        <div class="stat-cell"><strong>${craft}</strong><span>${escapeHtml(tUi("recipes.metric_craft", "craft recipes"))}</span></div>
        <div class="stat-cell"><strong>${corruptions}</strong><span>${escapeHtml(tUi("recipes.metric_corruption", "corruption cards"))}</span></div>
        <div class="stat-cell"><strong>${groups}</strong><span>${escapeHtml(tUi("recipes.metric_groups", "recipe groups"))}</span></div>
      </div>
      <div class="guide-card-grid">${cardsHtml}</div>
    `;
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

  function renderSectionedRecipes(pageObj, kind, stringsMap, state, newLabel) {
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
        const badge = row.status && row.status !== "unchanged"
          ? ` <span class="badge">${escapeHtml(statusBadgeLabel(row.status, newLabel))}</span>`
          : "";
        return `
          <tr data-filter-tags="${escapeHtml(filterTag)}">
            <td data-label="${escapeHtml(thRecipe)}"><strong>${escapeHtml(desc)}</strong>${badge}</td>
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

  function renderRawRecipes(data, stringsMap, state, newLabel) {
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
      const hay = [String(row.row || ""), row.status || "", desc, inputs.join(" "), outputs.join(" "), rawIn, rawOut].join(" ");
      if (state.query && !normalizeText(hay).includes(state.query)) return "";
      const badge = row.status && row.status !== "unchanged"
        ? ` <span class="badge">${escapeHtml(statusBadgeLabel(row.status, newLabel))}</span>`
        : "";
      return `
        <tr>
          <td data-label="#">${escapeHtml(String(row.row ?? ""))}</td>
          <td data-label="${escapeHtml(thDesc)}"><strong>${escapeHtml(desc)}</strong>${badge}</td>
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

  function renderRecipesView(pageKind, data, stringsMap, state = { filter: "all", query: "" }, newLabel = "BKDiablo") {
    if (pageKind === "overview") return renderOverview(data, stringsMap);
    if (pageKind === "crafting") return renderCrafting(data, stringsMap, state);
    if (pageKind === "corruptions") return renderCorruptions(data, stringsMap, state);
    if (pageKind === "pierce") return renderPierce(data, stringsMap, state);
    if (pageKind === "reforge_upgrade" || pageKind === "materials") {
      return renderSectionedRecipes(data[pageKind] || {}, pageKind, stringsMap, state, newLabel);
    }
    if (pageKind === "all") return renderAllRecipes(data, stringsMap, state);
    if (pageKind === "raw") return renderRawRecipes(data, stringsMap, state, newLabel);
    return "";
  }

  async function initRecipes() {
    const root = document.querySelector("#recipes-root");
    if (!root) return;
    const dataUrl = root.dataset.recipesUrl;
    if (!dataUrl || typeof fetch !== "function") return;
    const pageKind = root.dataset.recipesPage || "overview";
    const stringsRoot = root.dataset.recipesStringsRoot || "";
    const newLabel = root.dataset.newLabel || "BKDiablo";
    const loadStrings = createStringsLoader(stringsRoot);
    const searchInput = document.querySelector("#recipes-search");
    const params = typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
    const state = {
      filter: (params && params.get("filter")) || "all",
      query: normalizeText((params && params.get("q")) || (searchInput ? searchInput.value : "")),
    };
    if (searchInput && params && params.get("q")) {
      searchInput.value = params.get("q");
    }

    const resp = await fetch(dataUrl);
    if (!resp || !resp.ok) return;
    const data = await resp.json();

    async function renderNow(localeCode) {
      const stringsMap = await loadStrings(localeCode || activeLocaleCode());
      root.innerHTML = renderRecipesView(pageKind, data, stringsMap, state, newLabel);
      root.querySelectorAll("[data-recipe-filter]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.filter = String(btn.dataset.recipeFilter || "all");
          renderNow(activeLocaleCode());
        });
      });
    }

    if (searchInput) {
      searchInput.addEventListener("input", () => {
        state.query = normalizeText(searchInput.value);
        renderNow(activeLocaleCode());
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

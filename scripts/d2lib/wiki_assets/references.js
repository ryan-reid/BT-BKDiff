/* Client-side Presentation renderer for References, Affixes by Function, Affix
   Comparison Cards, and Raw Coverage: consumes locale-neutral data/references.json
   + per-locale assets/locales/references/{locale}.json + WikiI18n.
   Supports live filtering and in-place wiki:localechange swaps without re-fetching
   data/references.json. */
(() => {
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

  function createStringsLoader(stringsRoot) {
    const cache = {};
    const defaultLoc = defaultLocaleCode();
    try {
      const inline = typeof document !== "undefined" && typeof document.querySelector === "function"
        ? document.querySelector("#references-strings")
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

  function statusBadgeLabel(statusVal, newLabel) {
    const clean = String(statusVal || "unchanged").toLowerCase();
    if (clean === "added") return tUi("status.mod_only", `${newLabel} Only`, { new_label: newLabel });
    if (clean === "modified" || clean === "changed") return tUi(`status.${clean}`, clean === "changed" ? "Changed" : "Modified");
    if (clean === "removed") return tUi("status.removed", "Removed");
    return tUi("status.unchanged", "Unchanged");
  }

  function highlightCellContent(value, other, side, status) {
    const cleanVal = String(value ?? "");
    const cleanOther = String(other ?? "");
    if (!cleanVal) return "";
    if (status === "same" || !cleanOther || status !== "changed") {
      return escapeHtml(cleanVal);
    }
    if (cleanVal !== cleanOther) {
      return `<span class="sp-chg-${side === "old" ? "old" : "new"}">${escapeHtml(cleanVal)}</span>`;
    }
    return escapeHtml(cleanVal);
  }

  function renderComparisonRows(rows, stringsMap) {
    return (rows || []).map((row) => {
      const oldVal = resolveString(stringsMap, row.old_key);
      const newVal = resolveString(stringsMap, row.new_key);
      const st = String(row.status || "same");
      return `
        <div class="sp-row">
          <span class="sp-cell is-${escapeHtml(st)}">${highlightCellContent(oldVal, newVal, "old", st)}</span>
          <span class="sp-cell is-${escapeHtml(st)}">${highlightCellContent(newVal, oldVal, "new", st)}</span>
        </div>
      `;
    }).join("");
  }

  function renderIndexView(data, stringsMap, state, opts = {}) {
    const siteRoot = opts.siteRoot || "../";
    const coverage = data.coverage || {};
    const entries = data.index_entries || [];
    const totalTables = Number(coverage.total_tables ?? (coverage.rows || []).length);
    const mappedTables = Number(coverage.mapped_tables ?? 0);
    const pageCount = entries.length + 1;
    const query = normalizeText(state.query);

    const cards = entries.map((entry) => {
      const slug = String(entry.slug || "");
      const gk = `references.group.${slug.replaceAll("-", "_")}`;
      const title = tUi(`${gk}.title`, resolveString(stringsMap, entry.title_key, slug));
      const desc = tUi(`${gk}.desc`, resolveString(stringsMap, entry.description_key));
      const tables = (entry.source_tables || []).join(" ");
      const hay = [title, desc, slug, tables].join(" ");
      if (query && !normalizeText(hay).includes(query)) return "";
      const counts = tUi("references.card_counts", "{rows} rows · {tables} tables", {
        rows: Number(entry.row_count || 0),
        tables: (entry.source_tables || []).length,
      });
      return `
        <a class="link-card" href="${escapeHtml(siteRoot)}${escapeHtml(entry.href || `references/${slug}/`)}">
          <h3>${escapeHtml(title)}</h3>
          <p>${escapeHtml(desc)}</p>
          <span class="portal-count">${escapeHtml(counts)}</span>
          <span class="link-card-cta">${escapeHtml(tUi("references.open_cta", "Open reference ->"))}</span>
        </a>
      `;
    }).filter(Boolean);

    const rawTitle = tUi("references.raw_coverage_title", "Raw Coverage");
    const rawDesc = tUi("references.raw_coverage_desc", "Audit every raw Excel txt table detected in the mod data and whether it is mapped to a wiki surface.");
    const rawHay = `${rawTitle} ${rawDesc} raw coverage all txt tables`;
    if (!query || normalizeText(rawHay).includes(query)) {
      cards.push(`
        <a class="link-card" href="${escapeHtml(siteRoot)}references/raw-coverage/">
          <h3>${escapeHtml(rawTitle)}</h3>
          <p>${escapeHtml(rawDesc)}</p>
          <span class="portal-count">${escapeHtml(tUi("references.tables_count", "{count} tables", { count: totalTables }))}</span>
          <span class="link-card-cta">${escapeHtml(tUi("references.open_coverage_cta", "Open coverage ->"))}</span>
        </a>
      `);
    }

    const emptyHtml = !cards.length
      ? `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`
      : "";

    return `
      <section class="metric-grid">
        <article class="metric-card"><span>${escapeHtml(tUi("references.metric_pages", "Reference Pages"))}</span><strong>${pageCount}</strong></article>
        <article class="metric-card"><span>${escapeHtml(tUi("references.metric_mapped", "Mapped Tables"))}</span><strong>${mappedTables}</strong></article>
        <article class="metric-card"><span>${escapeHtml(tUi("references.metric_total", "Total Raw Tables"))}</span><strong>${totalTables}</strong></article>
      </section>
      <div class="card-grid two-up">${cards.join("")}</div>
      ${emptyHtml}
    `;
  }

  function renderAffixFunctionsView(data, stringsMap, state) {
    const af = data.affixes_by_function || {};
    const sections = af.sections || [];
    const thLevel = tUi("affixes.th_level", "Affix level");
    const thRange = tUi("affixes.th_roll_range", "Roll range");
    const thAffix = tUi("affixes.th_affix", "Affix");
    const thTypes = tUi("affixes.th_item_types", "Item types");
    const eligRare = tUi("affixes.eligibility_rare", "Magic and Rare items");
    const eligMagic = tUi("affixes.eligibility_magic", "Magic items only");
    const query = normalizeText(state.query);
    const filterType = String(state.type || "all").toLowerCase();
    const filterKind = String(state.affix || "all").toLowerCase();
    const rareOnly = Boolean(state.rare);

    if (!sections.length) {
      return `<p class="muted">${escapeHtml(tUi("affixes.none_spawnable", "No spawnable affixes found."))}</p>`;
    }

    const secHtml = sections.map((group, idx) => {
      const anchor = String(group.anchor || `affix-function-${idx + 1}`);
      const title = resolveString(stringsMap, group.title_key, anchor);
      const titleMatch = !query || normalizeText(title).includes(query);

      const rowsHtml = (group.rows || []).map((row) => {
        const kind = String(row.kind || "").toLowerCase();
        if (filterKind !== "all" && kind !== filterKind) return "";
        if (rareOnly && !row.can_roll_on_rares) return "";
        const typeCodes = (row.item_type_codes || []).map((c) => String(c).toLowerCase());
        if (filterType !== "all" && !typeCodes.includes(filterType)) return "";

        const rollRanges = (row.roll_range_keys || []).map((k) => resolveString(stringsMap, k)).filter(Boolean);
        const name = resolveString(stringsMap, row.name_key);
        const typeLabels = (row.item_types || []).map((t) => resolveString(stringsMap, t.label_key, t.code));
        const excludes = (row.excludes_keys || []).map((k) => resolveString(stringsMap, k)).filter(Boolean);
        const rowHay = [row.level, rollRanges.join(" "), kind, name, typeLabels.join(" "), excludes.join(" ")].join(" ");
        if (query && !titleMatch && !normalizeText(rowHay).includes(query)) return "";

        const kindLabel = tUi(`affixes.${kind}_label`, kind === "prefix" ? "Prefix" : "Suffix");
        const eligLabel = row.can_roll_on_rares ? eligRare : eligMagic;
        const eligClass = row.can_roll_on_rares ? "affix-eligibility-rare" : "affix-eligibility-magic";
        const excludesHtml = excludes.length
          ? `<br><small class="muted">${escapeHtml(tUi("affixes.excludes_label", "Excludes · {items}", { items: excludes.join(", ") }))}</small>`
          : "";

        return `
          <tr data-filter-tags="${escapeHtml(typeCodes.join("|"))}" data-affix-kind="${escapeHtml(kind)}"${row.can_roll_on_rares ? ' data-roll-quality="rare"' : ""}>
            <td>${escapeHtml(row.level || "—")}</td>
            <td>${escapeHtml(rollRanges.join(" · "))}</td>
            <td><strong>${escapeHtml(name)}</strong><br><small class="muted">${escapeHtml(kindLabel)}</small></td>
            <td>
              <span class="${eligClass}" title="${escapeHtml(eligLabel)}">${escapeHtml(typeLabels.join(", ") || "—")}</span>
              <span class="visually-hidden">(${escapeHtml(eligLabel)})</span>
              ${excludesHtml}
            </td>
          </tr>
        `;
      }).filter(Boolean);

      if (!rowsHtml.length) return "";
      return `
        <section class="family-container">
          <div class="family-header-bar"><h2 id="${escapeHtml(anchor)}">${escapeHtml(title)}</h2></div>
          <div class="table-wrap">
            <table class="monster-table" aria-labelledby="${escapeHtml(anchor)}">
              <thead>
                <tr>
                  <th scope="col">${escapeHtml(thLevel)}</th>
                  <th scope="col">${escapeHtml(thRange)}</th>
                  <th scope="col">${escapeHtml(thAffix)}</th>
                  <th scope="col">${escapeHtml(thTypes)}</th>
                </tr>
              </thead>
              <tbody>${rowsHtml.join("")}</tbody>
            </table>
          </div>
        </section>
      `;
    }).filter(Boolean);

    if (!secHtml.length) {
      return `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
    }
    return secHtml.join("");
  }

  function renderAffixCardsView(data, stringsMap, state, opts = {}) {
    const slug = String(opts.slug || "affixes");
    const pageObj = (data.affix_cards_pages || {})[slug] || {};
    const sections = pageObj.sections || [];
    const oldLabel = opts.oldLabel || "Retail";
    const newLabel = opts.newLabel || "BKDiablo";
    const propsLabel = tUi("common.properties", "Properties");
    const query = normalizeText(state.query);
    const activeFamilies = state.families;
    const typeFilter = String(state.type || "all").toLowerCase();
    const rareOnly = Boolean(state.rare);
    const changesOnly = Boolean(state.changes);
    const showDisabled = Boolean(state.disabled);

    let visibleCount = 0;
    let totalCount = 0;
    const sectionsHtml = sections.map((sec) => {
      const table = String(sec.table || "");
      const cards = sec.cards || [];
      totalCount += cards.length;
      if (Array.isArray(activeFamilies) && activeFamilies.length && !activeFamilies.includes(table)) {
        return "";
      }
      const cardsHtml = cards.map((card) => {
        if (!showDisabled && !card.affix_spawnable) return "";
        const st = String(card.status || "unchanged").toLowerCase();
        if (changesOnly && st === "unchanged") return "";
        const typeCodes = String(card.item_type || "").split("|").map((c) => c.toLowerCase()).filter(Boolean);
        if (typeFilter !== "all" && !typeCodes.includes(typeFilter)) return "";
        const rareTypes = String(card.rare_item_types || "").split("|").map((c) => c.toLowerCase()).filter(Boolean);
        if (rareOnly) {
          if (!rareTypes.length) return "";
          if (typeFilter !== "all" && !rareTypes.includes(typeFilter)) return "";
        }

        const title = resolveString(stringsMap, card.title_key);
        const statTexts = (card.stat_rows || []).flatMap((r) => [resolveString(stringsMap, r.old_key), resolveString(stringsMap, r.new_key)]);
        const propTexts = (card.property_rows || []).flatMap((r) => [resolveString(stringsMap, r.old_key), resolveString(stringsMap, r.new_key)]);
        const hay = [title, st, ...statTexts, ...propTexts].join(" ");
        if (query && !normalizeText(hay).includes(query)) return "";

        visibleCount += 1;
        const summaryLabel = statusBadgeLabel(st, newLabel);
        const statsHtml = renderComparisonRows(card.stat_rows, stringsMap);
        const propsHtml = (card.property_rows || []).length
          ? `<div class="sp-sep">${escapeHtml(propsLabel)}</div>${renderComparisonRows(card.property_rows, stringsMap)}`
          : "";
        return `
          <div class="base-item-card item-index-card" style="padding:0;overflow:hidden" data-family="${escapeHtml(card.family || table)}" data-status="${escapeHtml(st)}" data-item-type="${escapeHtml(card.item_type || "")}" data-affix-spawnable="${card.affix_spawnable ? "1" : "0"}"${card.rare_item_types ? ` data-affix-rare-types="${escapeHtml(card.rare_item_types)}"` : ""}>
            <div class="sp-head">
              <div style="min-width:0;flex:1">
                <span class="set-th-name" style="color:var(--q-magic)">${escapeHtml(title)}</span>
                <span class="set-th-meta">${escapeHtml(summaryLabel)}</span>
              </div>
            </div>
            <div class="sp-sub"><span>${escapeHtml(oldLabel)}</span><span>${escapeHtml(newLabel)}</span></div>
            ${statsHtml}
            ${propsHtml}
          </div>
        `;
      }).filter(Boolean);

      if (!cardsHtml.length) return "";
      const secTitle = tUi(`references.table.${table}`, resolveString(stringsMap, sec.title_key, table));
      return `
        <section class="item-family-section" data-section-family="${escapeHtml(table)}" style="display:grid;gap:12px">
          <div class="section-head"><h2>${escapeHtml(secTitle)}</h2></div>
          <div class="family-items-grid">${cardsHtml.join("")}</div>
        </section>
      `;
    }).filter(Boolean);

    return {
      html: sectionsHtml.join(""),
      visible: visibleCount,
      total: totalCount,
    };
  }

  function renderTableView(data, stringsMap, state, opts = {}) {
    const slug = String(opts.slug || "");
    const query = normalizeText(state.query);
    let sections = [];
    if (slug === "raw-coverage") {
      const cov = data.coverage || {};
      const lblRows = tUi("references.field_rows", "Rows");
      const lblCov = tUi("references.field_coverage", "Coverage");
      const lblStatus = tUi("references.field_status", "Status");
      sections = [{
        table: "coverage",
        title: tUi("references.table.coverage", "Raw Tables"),
        row_count: (cov.rows || []).length,
        rows: (cov.rows || []).map((r) => ({
          label: r.table,
          fields: [
            { label: lblRows, value: String(r.row_count ?? 0) },
            { label: lblCov, value: resolveString(stringsMap, r.coverage_key) },
            { label: lblStatus, value: resolveString(stringsMap, r.status_key) },
          ],
          properties: [],
        })),
      }];
    } else {
      const pageObj = (data.table_pages || {})[slug] || {};
      sections = (pageObj.sections || []).map((sec) => ({
        table: sec.table,
        title: tUi(`references.table.${sec.table}`, resolveString(stringsMap, sec.title_key, sec.table)),
        row_count: Number(sec.row_count || (sec.rows || []).length),
        rows: (sec.rows || []).map((r) => ({
          label: resolveString(stringsMap, r.label_key),
          fields: (r.fields || []).map((f) => ({
            label: resolveString(stringsMap, f.label_key),
            value: resolveString(stringsMap, f.value_key),
          })),
          properties: (r.properties || []).map((p) => ({
            code: p.code,
            text: resolveString(stringsMap, p.text_key),
          })),
        })),
      }));
    }

    const thName = tUi("references.th_name", "Name");
    const thFields = tUi("references.th_fields", "Fields");
    const thProps = tUi("references.th_resolved_properties", "Resolved Properties");
    const noFields = tUi("references.no_fields", "No selected fields");
    const noProps = tUi("references.no_properties", "No resolved properties");

    const secHtml = sections.map((sec) => {
      const secMatch = !query || normalizeText(`${sec.title} ${sec.table}`).includes(query);
      const rowsHtml = sec.rows.map((row) => {
        const hay = [
          row.label,
          ...row.fields.flatMap((f) => [f.label, f.value]),
          ...row.properties.flatMap((p) => [p.code, p.text]),
        ].join(" ");
        if (query && !secMatch && !normalizeText(hay).includes(query)) return "";
        const shownFields = row.fields.slice(0, 10);
        const extra = row.fields.length - 10;
        const fieldsHtml = shownFields.length
          ? `<ul class="compact-list">${shownFields.map((f) => `<li><strong>${escapeHtml(f.label)}</strong><small>${escapeHtml(f.value)}</small></li>`).join("")}</ul>${extra > 0 ? `<small class="muted">${escapeHtml(tUi("references.more_fields", "+{count} more fields", { count: extra }))}</small>` : ""}`
          : `<span class="muted">${escapeHtml(noFields)}</span>`;
        const propsHtml = row.properties.length
          ? `<ul class="compact-list">${row.properties.map((p) => `<li><strong>${escapeHtml(p.code)}</strong><small>${escapeHtml(p.text)}</small></li>`).join("")}</ul>`
          : `<span class="muted">${escapeHtml(noProps)}</span>`;
        return `
          <tr>
            <td><strong>${escapeHtml(row.label)}</strong></td>
            <td>${fieldsHtml}</td>
            <td>${propsHtml}</td>
          </tr>
        `;
      }).filter(Boolean);
      if (!rowsHtml.length) return "";
      return `
        <div class="family-container">
          <div class="family-header-bar">
            <div>
              <h2>${escapeHtml(sec.title)}</h2>
              <p class="muted"><code>${escapeHtml(sec.table)}.txt</code> &middot; ${escapeHtml(tUi("common.rows_count", "{count} rows", { count: sec.row_count }))}</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="monster-table">
              <thead><tr><th>${escapeHtml(thName)}</th><th>${escapeHtml(thFields)}</th><th>${escapeHtml(thProps)}</th></tr></thead>
              <tbody>${rowsHtml.join("")}</tbody>
            </table>
          </div>
        </div>
      `;
    }).filter(Boolean);

    if (!secHtml.length) {
      return `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
    }
    return secHtml.join("");
  }

  function renderReferencesView(mode, data, stringsMap, state = {}, opts = {}) {
    if (mode === "index") return renderIndexView(data, stringsMap, state, opts);
    if (mode === "affix_functions") return renderAffixFunctionsView(data, stringsMap, state);
    if (mode === "affix_cards") return renderAffixCardsView(data, stringsMap, state, opts);
    if (mode === "table") return renderTableView(data, stringsMap, state, opts);
    return "";
  }

  function populateTypeSelect(selectEl, items, stringsMap, selectedVal) {
    if (!selectEl) return;
    const allLabel = tUi("affixes.all_item_types", "All Item Types");
    const options = [`<option value="all">${escapeHtml(allLabel)}</option>`];
    (items || []).forEach((it) => {
      options.push(`<option value="${escapeHtml(it.code)}">${escapeHtml(resolveString(stringsMap, it.label_key, it.code))}</option>`);
    });
    selectEl.innerHTML = options.join("");
    if (selectedVal && Array.from(selectEl.options || []).some((o) => o.value === selectedVal)) {
      selectEl.value = selectedVal;
    } else {
      selectEl.value = "all";
    }
  }

  async function initReferences() {
    const root = document.querySelector("#references-root");
    if (!root) return;
    const dataUrl = root.dataset.referencesUrl;
    if (!dataUrl || typeof fetch !== "function") return;
    const mode = root.dataset.referenceMode || "index";
    const slug = root.dataset.referenceSlug || "";
    const siteRoot = root.dataset.siteRoot || "../";
    const stringsRoot = root.dataset.referencesStringsRoot || "";
    const oldLabel = root.dataset.oldLabel || "Retail";
    const newLabel = root.dataset.newLabel || "BKDiablo";
    const loadStrings = createStringsLoader(stringsRoot);

    const searchInput = document.querySelector("#references-search");
    const typeSelect = document.querySelector("#affix-item-type-filter");
    const kindSelect = document.querySelector("#affix-kind-filter");
    const rareCheck = document.querySelector("#affix-rare-filter");
    const changesCheck = document.querySelector("#affix-changes-filter");
    const disabledCheck = document.querySelector("#affix-disabled-filter");
    const familyBlock = document.querySelector("#affix-family-filter-block");
    const resultCountEl = document.querySelector("#item-result-count");
    const emptyEl = document.querySelector("#item-empty-message");
    const resetBtn = document.querySelector("#item-reset-filters");

    const params = typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
    const state = {
      query: (params && params.get("q")) || (searchInput ? searchInput.value : "") || "",
      type: (params && params.get("type")) || "all",
      affix: (params && params.get("affix")) || "all",
      rare: Boolean(params && params.get("rare") === "1"),
      changes: Boolean(params && params.get("changes") === "1"),
      disabled: Boolean(params && params.get("disabled") === "1"),
      families: params && params.has("qualities") ? params.get("qualities").split(",").filter(Boolean) : null,
    };

    if (searchInput && state.query) searchInput.value = state.query;
    if (kindSelect && state.affix) kindSelect.value = state.affix;
    if (rareCheck) rareCheck.checked = state.rare;
    if (changesCheck) changesCheck.checked = state.changes;
    if (disabledCheck) disabledCheck.checked = state.disabled;

    const resp = await fetch(dataUrl);
    if (!resp || !resp.ok) return;
    const data = await resp.json();

    function renderFamilyFilters() {
      if (!familyBlock || mode !== "affix_cards") return;
      const sections = ((data.affix_cards_pages || {})[slug] || {}).sections || [];
      if (sections.length <= 1) {
        familyBlock.hidden = true;
        return;
      }
      familyBlock.hidden = false;
      const selected = state.families || sections.map((s) => s.table);
      familyBlock.innerHTML = `
        <h2 class="filter-heading">${escapeHtml(tUi("affixes.affix_type", "Affix type"))}</h2>
        ${sections.map((sec) => {
          const tbl = String(sec.table || "");
          const label = tbl === "magicprefix" ? tUi("affixes.prefixes", "Prefixes") : tUi("affixes.suffixes", "Suffixes");
          const checked = selected.includes(tbl) ? " checked" : "";
          return `<label class="facet"><input type="checkbox"${checked} data-filter-family="${escapeHtml(tbl)}"> ${escapeHtml(label)} <span class="tally">${Number(sec.row_count || 0)}</span></label>`;
        }).join("")}
      `;
      familyBlock.querySelectorAll("input[data-filter-family]").forEach((cb) => {
        cb.addEventListener("change", () => {
          state.families = Array.from(familyBlock.querySelectorAll("input[data-filter-family]"))
            .filter((c) => c.checked)
            .map((c) => c.dataset.filterFamily);
          renderNow(activeLocaleCode());
        });
      });
    }

    async function renderNow(localeCode) {
      const stringsMap = await loadStrings(localeCode || activeLocaleCode());
      if (mode === "affix_functions") {
        populateTypeSelect(typeSelect, (data.affixes_by_function || {}).item_types || [], stringsMap, state.type);
      } else if (mode === "affix_cards") {
        populateTypeSelect(typeSelect, ((data.affix_cards_pages || {})[slug] || {}).item_types || [], stringsMap, state.type);
        renderFamilyFilters();
      }
      const rendered = renderReferencesView(mode, data, stringsMap, state, {
        slug,
        siteRoot,
        oldLabel,
        newLabel,
      });
      if (mode === "affix_cards" && rendered && typeof rendered === "object") {
        root.innerHTML = rendered.html;
        const noun = tUi(slug === "automagic" ? "affixes.noun_automagic" : "affixes.noun_affixes", slug === "automagic" ? "automagic rolls" : "affix rolls");
        if (resultCountEl) {
          resultCountEl.textContent = tUi("common.count_of_total", "{visible} of {total} {noun}", {
            visible: rendered.visible,
            total: rendered.total,
            noun,
          });
        }
        if (emptyEl) {
          emptyEl.hidden = rendered.visible > 0;
        }
      } else {
        root.innerHTML = String(rendered || "");
      }
    }

    if (searchInput) {
      searchInput.addEventListener("input", () => {
        state.query = searchInput.value;
        renderNow(activeLocaleCode());
      });
    }
    if (typeSelect) {
      typeSelect.addEventListener("change", () => {
        state.type = typeSelect.value;
        renderNow(activeLocaleCode());
      });
    }
    if (kindSelect) {
      kindSelect.addEventListener("change", () => {
        state.affix = kindSelect.value;
        renderNow(activeLocaleCode());
      });
    }
    if (rareCheck) {
      rareCheck.addEventListener("change", () => {
        state.rare = rareCheck.checked;
        renderNow(activeLocaleCode());
      });
    }
    if (changesCheck) {
      changesCheck.addEventListener("change", () => {
        state.changes = changesCheck.checked;
        renderNow(activeLocaleCode());
      });
    }
    if (disabledCheck) {
      disabledCheck.addEventListener("change", () => {
        state.disabled = disabledCheck.checked;
        renderNow(activeLocaleCode());
      });
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        state.query = "";
        state.type = "all";
        state.affix = "all";
        state.rare = false;
        state.changes = false;
        state.disabled = false;
        state.families = null;
        if (searchInput) searchInput.value = "";
        if (typeSelect) typeSelect.value = "all";
        if (kindSelect) kindSelect.value = "all";
        if (rareCheck) rareCheck.checked = false;
        if (changesCheck) changesCheck.checked = false;
        if (disabledCheck) disabledCheck.checked = false;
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
    window.WikiReferences = {
      renderReferencesView,
      initReferences,
    };
  }
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => { initReferences().catch(console.error); });
    } else {
      initReferences().catch(console.error);
    }
  }
})();

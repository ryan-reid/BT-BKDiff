/* Client-side Presentation renderer for Materials & Gems/Runes: consumes
   locale-neutral data/misc.json and data/gems-runes.json + per-locale string
   maps + WikiI18n. */
(() => {
  const DEFAULT_SLOT_LABELS = {
    weapon: "Weapons",
    helm: "Armor/Helms",
    shield: "Shields",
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

  function slugifyLocale(locale) {
    const clean = String(locale || "enUS").toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "");
    return clean || "enus";
  }

  function assetRootPath() {
    if (typeof document === "undefined" || !document.body || !document.body.dataset) return "../";
    return document.body.dataset.assetRoot || document.body.dataset.siteRoot || "../";
  }

  function resolveString(stringsMap, key, fallback = "") {
    const clean = String(key ?? "").trim();
    if (!clean) return String(fallback ?? "");
    if (stringsMap && Object.prototype.hasOwnProperty.call(stringsMap, clean) && stringsMap[clean]) {
      return String(stringsMap[clean]);
    }
    return String(fallback || clean);
  }

  function groupTitle(group, stringsMap) {
    const catKey = String(group.category_key || "");
    const dataLabel = resolveString(stringsMap, `cat.label.${catKey}`, "");
    const uiKey = `misc.group.${catKey}.title`;
    if (activeLocaleCode() === "enUS") {
      return dataLabel || tUi(uiKey, catKey);
    }
    const uiVal = tUi(uiKey, "");
    const isEnglishFallback = !dataLabel
      || dataLabel === "Crafting Materials"
      || dataLabel === "Monster Parts"
      || dataLabel === "Quest Items"
      || dataLabel === "Other Materials";
    if (uiVal && uiVal !== uiKey && isEnglishFallback) {
      return uiVal;
    }
    return dataLabel || catKey;
  }

  function groupSummary(group) {
    const catKey = String(group.category_key || "");
    return tUi(`misc.group.${catKey}.summary`, group.summary_fallback || "");
  }

  function highlightComparison(value, baseline, side, status) {
    const text = String(value ?? "");
    const other = String(baseline ?? "");
    if (!text) return '<span class="diff-empty">—</span>';
    if (status === "same" || text === other) return escapeHtml(text);
    if (status === "added" || !other) {
      return `<mark class="diff-token diff-token-${side === "old" ? "old" : "new"}">${escapeHtml(text)}</mark>`;
    }
    const tokens = text.match(/(\s+|[^\w\s]+|\w+)/g) || [];
    const otherTokens = other.match(/(\s+|[^\w\s]+|\w+)/g) || [];
    const n = tokens.length;
    const m = otherTokens.length;
    if (n * m > 4096) {
      return `<mark class="diff-token diff-token-${side === "old" ? "old" : "new"}">${escapeHtml(text)}</mark>`;
    }
    const dp = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
    for (let i = n - 1; i >= 0; i--) {
      for (let j = m - 1; j >= 0; j--) {
        dp[i][j] = tokens[i] === otherTokens[j]
          ? dp[i + 1][j + 1] + 1
          : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    const parts = [];
    let i = 0;
    let j = 0;
    while (i < n && j < m) {
      if (tokens[i] === otherTokens[j]) {
        parts.push(escapeHtml(tokens[i]));
        i++;
        j++;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        const chunk = escapeHtml(tokens[i]);
        parts.push(chunk.trim() ? `<mark class="diff-token diff-token-${side === "old" ? "old" : "new"}">${chunk}</mark>` : chunk);
        i++;
      } else {
        j++;
      }
    }
    while (i < n) {
      const chunk = escapeHtml(tokens[i]);
      parts.push(chunk.trim() ? `<mark class="diff-token diff-token-${side === "old" ? "old" : "new"}">${chunk}</mark>` : chunk);
      i++;
    }
    return parts.join("");
  }

  function eventLinkHtml(ev) {
    if (!ev) return "";
    const rel = ev.release ? ` · ${escapeHtml(ev.release)}` : "";
    return `<time datetime="${escapeHtml(ev.timestamp)}">${escapeHtml(ev.date)}</time>${rel} · <a href="${escapeHtml(ev.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(ev.short_commit)}</a>`;
  }

  function renderHistoryHtml(item, newLabel) {
    const history = item.history;
    const heading = escapeHtml(tUi("history.heading", "{new_label} history", { new_label: newLabel }));
    if (!history || history.coverage === "unavailable") {
      const unavail = escapeHtml(tUi("history.unavailable", "History unavailable"));
      return `<div class="item-history"><span class="history-heading">${heading}</span> <span class="history-coverage">${unavail}</span></div>`;
    }
    const latest = history.last_change || history.first;
    let latestHtml = "";
    if (latest) {
      const titleAttr = !history.last_change
        ? ` title="${escapeHtml(tUi("history.first_known_title", "No later change recorded; this is the first-known source date."))}"`
        : "";
      const lastLabel = escapeHtml(tUi("history.last_changed", "Last changed:"));
      latestHtml = `<div${titleAttr}><strong>${lastLabel}</strong> ${eventLinkHtml(latest)}</div>`;
    }
    let buttonHtml = "";
    if ((history.events_count || history.gaps_count) && history.revisions_file) {
      const packed = typeof document !== "undefined" && document.body && document.body.dataset && document.body.dataset.localeV;
      const revPath = packed
        ? `assets/item-revisions/${history.revisions_file}`
        : `data/item-revisions/${slugifyLocale(activeLocaleCode())}/${history.revisions_file}`;
      const viewLabel = escapeHtml(tUi("history.view_revisions", "View item revisions"));
      buttonHtml = `<button type="button" class="history-open" data-revisions-path="${escapeHtml(revPath)}">${viewLabel}</button>`;
    }
    return `<div class="item-history"><span class="history-heading">${heading}</span> ${latestHtml}${buttonHtml}</div>`;
  }

  function readInlineStrings() {
    try {
      const el = typeof document !== "undefined" ? document.querySelector("#misc-strings") : null;
      if (el && el.textContent) {
        const parsed = JSON.parse(el.textContent);
        if (parsed && typeof parsed === "object") return parsed;
      }
    } catch {
      // Ignore invalid inline JSON.
    }
    return {};
  }

  function createStringsLoader(stringsRoot) {
    const defaultLocale = defaultLocaleCode();
    const cache = new Map();
    cache.set(defaultLocale, readInlineStrings());
    const inFlight = new Map();

    return async function loadLocaleStrings(locale) {
      const clean = String(locale || defaultLocale).trim() || defaultLocale;
      if (cache.has(clean)) return cache.get(clean);
      if (!stringsRoot || typeof fetch !== "function") return cache.get(defaultLocale) || {};
      if (inFlight.has(clean)) return inFlight.get(clean);
      const url = `${stringsRoot}${encodeURIComponent(clean)}.json`;
      const pending = (async () => {
        try {
          const resp = await fetch(url);
          if (!resp || !resp.ok) return cache.get(defaultLocale) || {};
          const json = await resp.json();
          const map = json && typeof json === "object" ? json : {};
          cache.set(clean, map);
          return map;
        } catch {
          return cache.get(defaultLocale) || {};
        } finally {
          inFlight.delete(clean);
        }
      })();
      inFlight.set(clean, pending);
      return pending;
    };
  }

  function renderMiscMaterials(rootEl, payload, stringsMap, query, newLabel) {
    const groups = Array.isArray(payload && payload.groups) ? payload.groups : [];
    const normQuery = normalizeText(query);
    const assetRoot = assetRootPath();

    const thItem = escapeHtml(tUi("misc.th_item", "Item"));
    const thDetails = escapeHtml(tUi("misc.th_details", "Details"));
    const thStack = escapeHtml(tUi("misc.th_stack", "Stack"));
    const thDescription = escapeHtml(tUi("misc.th_description", "Description"));
    const modOnlyLabel = escapeHtml(tUi("status.mod_only", "{new_label} Only", { new_label: newLabel }));
    const changedLabel = escapeHtml(tUi("status.changed", "Changed"));
    const entriesWord = escapeHtml(tUi("common.entries_word", "entries"));

    const preparedGroups = [];
    for (const group of groups) {
      const title = groupTitle(group, stringsMap);
      const summary = groupSummary(group);
      const groupSearch = [title, summary, ...(group.source_categories || [])].join(" ");
      const groupMatches = !normQuery || normalizeText(groupSearch).includes(normQuery);

      const items = [];
      for (const member of (group.members || [])) {
        const name = member.name_key ? resolveString(stringsMap, member.name_key, member.fallback_name) : member.fallback_name;
        const desc = member.desc_key ? resolveString(stringsMap, member.desc_key, "") : "";
        const slotLines = [];
        for (const s of (member.socket_slots || [])) {
          if (!s.current_fx_key || !stringsMap[s.current_fx_key]) continue;
          const slotLabel = resolveString(stringsMap, `slot.label.${s.slot}`, DEFAULT_SLOT_LABELS[s.slot] || s.slot);
          slotLines.push({ slotLabel, text: stringsMap[s.current_fx_key] });
        }
        const itemSearch = [
          name,
          member.code,
          desc,
          member.status,
          ...slotLines.map((sl) => `${sl.slotLabel} ${sl.text}`),
        ].filter(Boolean).join(" ");
        if (!normQuery || groupMatches || normalizeText(itemSearch).includes(normQuery)) {
          items.push({ member, name, desc, slotLines });
        }
      }
      if (items.length || groupMatches) {
        preparedGroups.push({ group, title, summary, items, totalCount: (group.members || []).length });
      }
    }

    if (!preparedGroups.length) {
      rootEl.innerHTML = `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
      return;
    }

    const cardsHtml = preparedGroups.map(({ group, title, summary, totalCount }) => {
      const countText = escapeHtml(tUi("common.entries_count", "{count} entries", { count: totalCount }));
      return `
        <a class="guide-card" href="#${escapeHtml(group.anchor)}">
          <span class="guide-card-kicker">${countText}</span>
          <h2>${escapeHtml(title)}</h2>
          <p>${escapeHtml(summary)}</p>
        </a>
      `;
    }).join("");

    const sectionsHtml = preparedGroups.map(({ group, title, summary, items, totalCount }) => {
      const itemsCountText = escapeHtml(tUi("common.items_count", "{count} items", { count: totalCount }));
      const rowsHtml = items.map(({ member, name, desc, slotLines }) => {
        const iconHtml = member.icon_src
          ? `<img class="wiki-item-icon misc-item-icon" src="${escapeHtml(assetRoot + member.icon_src)}" alt="${escapeHtml(name)}" width="38" height="50" loading="lazy" decoding="async" />`
          : "";
        let statusHtml = "";
        if (member.status === "added") {
          statusHtml = `<span class="item-card-status is-added">${modOnlyLabel}</span>`;
        } else if (member.status === "modified") {
          statusHtml = `<span class="item-card-status is-modified">${changedLabel}</span>`;
        }
        const detailsHtml = [
          escapeHtml(tUi("misc.level_line", "Level: {level}", { level: member.level ?? 0 })),
          escapeHtml(tUi("misc.required_line", "Required: {level}", { level: member.level_req ?? 0 })),
          escapeHtml(tUi("misc.gold_line", "Gold: {cost}", { cost: member.cost ?? 0 })),
        ].join("<br/>");
        const stackHtml = member.stackable
          ? escapeHtml(tUi("misc.max_line", "Max: {max_stack}", { max_stack: member.max_stack ?? 0 }))
          : '<span class="text-muted">—</span>';
        const slotsHtml = slotLines.length
          ? `<div class="socket-effect-list">${slotLines.map((sl) => `<div><strong>${escapeHtml(sl.slotLabel)}</strong>: ${escapeHtml(sl.text)}</div>`).join("")}</div>`
          : "";
        return `
          <tr>
            <td class="misc-name-cell">${iconHtml}<strong>${escapeHtml(name)}</strong><br/><small class="code-text">${escapeHtml(member.code)}</small>${statusHtml}</td>
            <td>${detailsHtml}</td>
            <td>${stackHtml}</td>
            <td class="misc-desc-cell">${escapeHtml(desc)}${slotsHtml}</td>
          </tr>
        `;
      }).join("");

      return `
        <div id="${escapeHtml(group.anchor)}" class="misc-group-section">
          <div class="group-heading">
            <div>
              <p class="group-kicker">${itemsCountText}</p>
              <h2 class="group-title">${escapeHtml(title)}</h2>
              <p class="group-summary">${escapeHtml(summary)}</p>
            </div>
            <div class="group-counts">
              <strong>${escapeHtml(totalCount)}</strong>
              <span>${entriesWord}</span>
            </div>
          </div>
          <div class="table-wrap">
            <table class="misc-table">
              <thead>
                <tr>
                  <th>${thItem}</th>
                  <th>${thDetails}</th>
                  <th>${thStack}</th>
                  <th>${thDescription}</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
        </div>
      `;
    }).join("");

    rootEl.innerHTML = `<div class="guide-card-grid">${cardsHtml}</div><div class="misc-groups">${sectionsHtml}</div>`;
  }

  function renderGemsRunes(rootEl, payload, stringsMap, query, oldLabel, newLabel) {
    const groups = Array.isArray(payload && payload.groups) ? payload.groups : [];
    const normQuery = normalizeText(query);
    const assetRoot = assetRootPath();

    const entriesWord = escapeHtml(tUi("common.entries_word", "entries"));
    const socketEffectsHeading = escapeHtml(tUi("gems.socket_effects", "Socket Effects"));
    const statLabelMap = {
      level: tUi("stat.base_level", "Base Lvl"),
      level_req: tUi("stat.level_req", "Level Requirement"),
      cost: tUi("stat.cost", "Cost"),
    };

    const preparedGroups = [];
    for (const group of groups) {
      const title = groupTitle(group, stringsMap);
      const summary = groupSummary(group);
      const groupSearch = `${title} ${summary}`;
      const groupMatches = !normQuery || normalizeText(groupSearch).includes(normQuery);

      const cards = [];
      for (const member of (group.members || [])) {
        const name = member.name_key ? resolveString(stringsMap, member.name_key, member.fallback_name) : member.fallback_name;
        const desc = member.desc_key ? resolveString(stringsMap, member.desc_key, "") : "";
        const socketRows = (member.socket_slots || []).map((slotDiff) => {
          const label = resolveString(stringsMap, `slot.label.${slotDiff.slot}`, DEFAULT_SLOT_LABELS[slotDiff.slot] || slotDiff.slot);
          const oldText = slotDiff.baseline_fx_key ? resolveString(stringsMap, slotDiff.baseline_fx_key, "") : "";
          const newText = slotDiff.current_fx_key ? resolveString(stringsMap, slotDiff.current_fx_key, "") : "";
          return { label, oldText, newText, status: slotDiff.status };
        });
        const statRows = (member.stat_diffs || []).map((sd) => ({
          label: statLabelMap[sd.key] || sd.key,
          oldText: sd.old ?? "",
          newText: sd.new ?? "",
          status: sd.status,
        }));
        const cardSearch = [
          name,
          member.code,
          desc,
          member.status,
          ...socketRows.map((r) => `${r.label} ${r.oldText} ${r.newText}`),
          ...statRows.map((r) => `${r.label} ${r.oldText} ${r.newText}`),
        ].filter(Boolean).join(" ");
        if (!normQuery || groupMatches || normalizeText(cardSearch).includes(normQuery)) {
          cards.push({ member, name, desc, statRows, socketRows });
        }
      }
      if (cards.length || groupMatches) {
        preparedGroups.push({ group, title, summary, cards, totalCount: (group.members || []).length });
      }
    }

    if (!preparedGroups.length) {
      rootEl.innerHTML = `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
      return;
    }

    const cardsHtml = preparedGroups.map(({ group, title, summary, totalCount }) => {
      const countText = escapeHtml(tUi("common.entries_count", "{count} entries", { count: totalCount }));
      return `
        <a class="guide-card" href="#${escapeHtml(group.anchor)}">
          <span class="guide-card-kicker">${countText}</span>
          <h2>${escapeHtml(title)}</h2>
          <p>${escapeHtml(summary)}</p>
        </a>
      `;
    }).join("");

    const renderCompRows = (rows) => rows.map((row) => (
      `<div class="sp-row">`
        + `<span class="sp-cell is-${escapeHtml(row.status)}"><strong>${escapeHtml(row.label)}:</strong> ${highlightComparison(row.oldText, row.newText, "old", row.status)}</span>`
        + `<span class="sp-cell is-${escapeHtml(row.status)}"><strong>${escapeHtml(row.label)}:</strong> ${highlightComparison(row.newText, row.oldText, "new", row.status)}</span>`
        + `</div>`
    )).join("");

    const sectionsHtml = preparedGroups.map(({ group, title, summary, cards, totalCount }) => {
      const itemsCountText = escapeHtml(tUi("common.items_count", "{count} items", { count: totalCount }));
      const itemCardsHtml = cards.map(({ member, name, desc, statRows, socketRows }) => {
        const iconHtml = member.icon_src
          ? `<img class="set-th-icon" src="${escapeHtml(assetRoot + member.icon_src)}" alt="${escapeHtml(name)}" width="30" height="40" loading="lazy" decoding="async" />`
          : "";
        const descHtml = desc
          ? `<div class="sp-note"><p class="muted" style="margin: 0;">${escapeHtml(desc)}</p></div>`
          : "";
        return `
          <div class="base-item-card">
            <div class="sp-head">
              ${iconHtml}
              <div style="min-width:0;flex:1">
                <span class="set-th-name">${escapeHtml(name)}</span>
                <span class="set-th-meta">${escapeHtml(member.code)}</span>
              </div>
            </div>
            ${renderHistoryHtml(member, newLabel)}
            <div class="sp-sub"><span>${escapeHtml(oldLabel)}</span><span>${escapeHtml(newLabel)}</span></div>
            ${renderCompRows(statRows)}
            <div class="sp-sep">${socketEffectsHeading}</div>
            ${renderCompRows(socketRows)}
            ${descHtml}
          </div>
        `;
      }).join("");

      return `
        <div id="${escapeHtml(group.anchor)}" class="misc-group-section">
          <div class="group-heading">
            <div>
              <p class="group-kicker">${itemsCountText}</p>
              <h2 class="group-title">${escapeHtml(title)}</h2>
              <p class="group-summary">${escapeHtml(summary)}</p>
            </div>
            <div class="group-counts">
              <strong>${escapeHtml(totalCount)}</strong>
              <span>${entriesWord}</span>
            </div>
          </div>
          <div class="family-items-grid">${itemCardsHtml}</div>
        </div>
      `;
    }).join("");

    rootEl.innerHTML = `<div class="guide-card-grid">${cardsHtml}</div><div class="misc-groups">${sectionsHtml}</div>`;
  }

  async function initPage(kind) {
    const isGems = kind === "gems";
    const rootSelector = isGems ? "#gems-runes-root" : "#misc-root";
    const searchSelector = isGems ? "#gems-runes-search" : "#misc-search";
    const dataAttr = isGems ? "gemsRunesUrl" : "miscUrl";
    const dataAttrKebab = isGems ? "data-gems-runes-url" : "data-misc-url";

    const root = typeof document !== "undefined" ? document.querySelector(rootSelector) : null;
    if (!root) return null;

    const ds = root.dataset || {};
    const dataUrl = ds[dataAttr] || root.getAttribute?.(dataAttrKebab) || "";
    const stringsRoot = ds.miscStringsRoot || root.getAttribute?.("data-misc-strings-root") || "";
    const oldLabel = ds.oldLabel || root.getAttribute?.("data-old-label") || "Retail";
    const newLabel = ds.newLabel || root.getAttribute?.("data-new-label") || "BKDiablo";
    const loadStrings = createStringsLoader(stringsRoot);

    const searchInput = document.querySelector(searchSelector);
    if (searchInput && typeof URLSearchParams === "function" && typeof location !== "undefined") {
      try {
        const q = new URLSearchParams(location.search || "").get("q") || "";
        if (q && !searchInput.value) searchInput.value = q;
      } catch {
        // Ignore invalid query strings.
      }
    }

    let cachedData = null;
    let dataPromise = null;
    let activeStrings = readInlineStrings();
    let renderToken = 0;

    function ensureData() {
      if (cachedData) return Promise.resolve(cachedData);
      if (!dataPromise) {
        dataPromise = fetch(dataUrl, { cache: "no-store" })
          .then((resp) => {
            if (!resp || !resp.ok) throw new Error(`Failed to fetch ${dataUrl}`);
            return resp.json();
          })
          .then((json) => {
            cachedData = json;
            return json;
          });
      }
      return dataPromise;
    }

    function paint() {
      if (!cachedData) return;
      const query = searchInput ? searchInput.value : "";
      if (isGems) {
        renderGemsRunes(root, cachedData, activeStrings, query, oldLabel, newLabel);
      } else {
        renderMiscMaterials(root, cachedData, activeStrings, query, newLabel);
      }
    }

    async function refreshForLocale(locale) {
      const token = ++renderToken;
      const [data, strings] = await Promise.all([ensureData(), loadStrings(locale)]);
      if (token !== renderToken) return;
      cachedData = data;
      activeStrings = strings;
      paint();
    }

    if (searchInput && typeof searchInput.addEventListener === "function") {
      searchInput.addEventListener("input", paint);
      searchInput.addEventListener("search", paint);
    }

    if (typeof document.addEventListener === "function") {
      document.addEventListener("wiki:localechange", (event) => {
        const loc = (event && event.detail && event.detail.locale) || activeLocaleCode();
        refreshForLocale(loc).catch((err) => console.error(err));
      });
    }

    await refreshForLocale(activeLocaleCode());
    return { paint, refreshForLocale };
  }

  async function init() {
    const misc = await initPage("misc");
    const gems = await initPage("gems");
    return { misc, gems };
  }

  const api = { init, renderMiscMaterials, renderGemsRunes, highlightComparison };
  if (typeof window !== "undefined") {
    window.WikiMisc = api;
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => {
        init().catch((err) => console.error(err));
      });
    } else {
      init().catch((err) => console.error(err));
    }
  }
})();

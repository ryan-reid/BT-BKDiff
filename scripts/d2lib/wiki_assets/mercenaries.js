/* Client-side Presentation renderer for Mercenaries: consumes locale-neutral
   data/mercenaries.json + per-locale string maps + WikiI18n UI labels. */
(() => {
  const STAT_SECTIONS = [
    {
      titleKey: "merc.section.stats",
      titleFallback: "Stats",
      alwaysVisible: true,
      fields: [
        ["hp", "merc.stat.life", "Life"],
        ["defense", "merc.stat.defense", "Defense"],
        ["ar", "merc.stat.ar", "Attack Rating"],
        ["str", "merc.stat.strength", "Strength"],
        ["dex", "merc.stat.dexterity", "Dexterity"],
        ["dmg_min", "merc.stat.min_damage", "Min Damage"],
        ["dmg_max", "merc.stat.max_damage", "Max Damage"],
        ["default_chance", "merc.stat.basic_attack_weight", "Basic Attack Weight"],
      ],
    },
    {
      titleKey: "merc.section.resistances",
      titleFallback: "Resistances (before penalties / caps)",
      alwaysVisible: false,
      fields: [
        ["resist_fire", "merc.stat.fire", "Fire"],
        ["resist_cold", "merc.stat.cold", "Cold"],
        ["resist_lightning", "merc.stat.lightning", "Lightning"],
        ["resist_poison", "merc.stat.poison", "Poison"],
      ],
    },
  ];

  const SKILL_SETTINGS = [
    ["level", "merc.skill_setting.level", "Skill Level"],
    ["chance", "merc.skill_setting.chance", "Usage Weight"],
    ["chance_per_lvl", "merc.skill_setting.chance_per_lvl", "Weight Growth (raw / 4)"],
    ["lvl_per_lvl", "merc.skill_setting.lvl_per_lvl", "Skill Growth (raw / 32)"],
    ["mode", "merc.skill_setting.mode", "Animation Mode"],
  ];

  const EMPTY_CELL = '<span class="diff-empty">&mdash;</span>';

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

  function formatStatValue(val) {
    if (val === null || val === undefined || val === "") {
      return "";
    }
    return String(val);
  }

  function tokenizeDiff(text) {
    return String(text || "").match(/\d+(?:[.\-]\d+)*%?|[^\W\d_]+|\s+|./gu) || [];
  }

  function highlightDiff(value, other, side, status) {
    const text = String(value ?? "");
    const baseline = String(other ?? "");
    if (!text) {
      return EMPTY_CELL;
    }
    if (text === baseline || status === "same") {
      return escapeHtml(text);
    }
    const tokens = tokenizeDiff(text);
    const otherTokens = tokenizeDiff(baseline);
    const n = tokens.length;
    const m = otherTokens.length;
    const dp = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
    for (let i = n - 1; i >= 0; i -= 1) {
      for (let j = m - 1; j >= 0; j -= 1) {
        dp[i][j] = tokens[i] === otherTokens[j]
          ? dp[i + 1][j + 1] + 1
          : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    const kind = side === "old" ? "old" : "new";
    const parts = [];
    let i = 0;
    let j = 0;
    while (i < n || j < m) {
      if (i < n && j < m && tokens[i] === otherTokens[j]) {
        parts.push(escapeHtml(tokens[i]));
        i += 1;
        j += 1;
      } else if (j < m && (i === n || dp[i][j + 1] >= dp[i + 1][j])) {
        j += 1;
      } else if (i < n) {
        const chunk = tokens[i];
        if (chunk.trim()) {
          parts.push(`<mark class="diff-token diff-token-${kind}">${escapeHtml(chunk)}</mark>`);
        } else {
          parts.push(escapeHtml(chunk));
        }
        i += 1;
      }
    }
    return parts.join("");
  }

  function diffStatus(oldVal, newVal) {
    if (oldVal === newVal) return "same";
    if (oldVal && newVal) return "changed";
    if (newVal) return "added";
    return "removed";
  }

  function statusLabel(status, newLabel) {
    const clean = String(status || "unchanged");
    const fallbacks = {
      added: "Added",
      changed: "Changed",
      removed: "Removed",
      unchanged: "Unchanged",
      modified: "Modified",
    };
    return tUi(`status.${clean}`, fallbacks[clean] || clean, { new_label: newLabel });
  }

  function resolveMercText(mercStrings, key) {
    const clean = String(key || "").trim();
    if (!clean) return "";
    if (mercStrings && Object.prototype.hasOwnProperty.call(mercStrings, clean)) {
      return String(mercStrings[clean] || clean);
    }
    return clean;
  }

  function skillNameForSide(sideSnapshot, slot, mercStrings) {
    if (!sideSnapshot || !Array.isArray(sideSnapshot.skills)) return "";
    const found = sideSnapshot.skills.find((s) => Number(s.slot) === slot);
    if (!found) return "";
    return resolveMercText(mercStrings, found.name_key || found.id) || String(found.id || "");
  }

  function skillObjForSide(sideSnapshot, slot) {
    if (!sideSnapshot || !Array.isArray(sideSnapshot.skills)) return null;
    return sideSnapshot.skills.find((s) => Number(s.slot) === slot) || null;
  }

  function renderComparison(oldSide, newSide, oldLabel, newLabel, mercStrings, { full = true } = {}) {
    const oldStats = (oldSide && oldSide.stats) || {};
    const newStats = (newSide && newSide.stats) || {};
    const parts = [`<div class="sp-sub"><span>${escapeHtml(oldLabel)}</span><span>${escapeHtml(newLabel)}</span></div>`];

    for (const section of STAT_SECTIONS) {
      if (!full && !section.alwaysVisible) continue;
      parts.push(`<div class="sp-sep">${escapeHtml(tUi(section.titleKey, section.titleFallback))}</div>`);
      for (const [field, labelKey, labelFallback] of section.fields) {
        const oldVal = formatStatValue(oldStats[field]);
        const newVal = formatStatValue(newStats[field]);
        const status = diffStatus(oldVal, newVal);
        const labelHtml = `<strong>${escapeHtml(tUi(labelKey, labelFallback))}:</strong> `;
        parts.push(
          `<div class="sp-row">`
            + `<span class="sp-cell is-${status}">${labelHtml}${highlightDiff(oldVal, newVal, "old", status)}</span>`
            + `<span class="sp-cell is-${status}">${labelHtml}${highlightDiff(newVal, oldVal, "new", status)}</span>`
            + `</div>`,
        );
      }
    }

    parts.push(`<div class="sp-sep">${escapeHtml(tUi("merc.section.skills", "Skills"))}</div>`);
    for (let slot = 1; slot <= 6; slot += 1) {
      const oldName = skillNameForSide(oldSide, slot, mercStrings);
      const newName = skillNameForSide(newSide, slot, mercStrings);
      if (!oldName && !newName) continue;
      const status = diffStatus(oldName, newName);
      parts.push(
        `<div class="sp-row">`
          + `<span class="sp-cell is-${status}">${highlightDiff(oldName, newName, "old", status)}</span>`
          + `<span class="sp-cell is-${status}">${highlightDiff(newName, oldName, "new", status)}</span>`
          + `</div>`,
      );
      const oldSk = oldName ? skillObjForSide(oldSide, slot) : null;
      const newSk = newName ? skillObjForSide(newSide, slot) : null;
      for (const [settingField, labelKey, labelFallback] of SKILL_SETTINGS) {
        const oldSetting = oldSk ? formatStatValue(oldSk[settingField]) : "";
        const newSetting = newSk ? formatStatValue(newSk[settingField]) : "";
        if (!((full || oldSetting !== newSetting) && (oldSetting || newSetting))) continue;
        const settingStatus = diffStatus(oldSetting, newSetting);
        const labelHtml = `<strong>${escapeHtml(tUi(labelKey, labelFallback))}:</strong> `;
        parts.push(
          `<div class="sp-row">`
            + `<span class="sp-cell is-${settingStatus}">${labelHtml}${highlightDiff(oldSetting, newSetting, "old", settingStatus)}</span>`
            + `<span class="sp-cell is-${settingStatus}">${labelHtml}${highlightDiff(newSetting, oldSetting, "new", settingStatus)}</span>`
            + `</div>`,
        );
      }
    }
    return parts.join("");
  }

  function sideSearchTerms(sideSnapshot, mercStrings) {
    if (!sideSnapshot || !Array.isArray(sideSnapshot.skills)) return [];
    const terms = [];
    for (const sk of sideSnapshot.skills) {
      if (sk.id) terms.push(String(sk.id));
      if (sk.name_key) terms.push(resolveMercText(mercStrings, sk.name_key));
    }
    return terms;
  }

  function renderIndexView(root, data, mercStrings, query, { oldLabel, newLabel }) {
    const groups = Array.isArray(data.groups) ? data.groups : [];
    const summary = data.summary || { total: 0, changed: 0, types: 0 };
    const normQuery = normalizeText(query);
    let visibleTypes = 0;

    const groupHtmlParts = [];
    for (const group of groups) {
      const groupName = resolveMercText(mercStrings, group.name_key);
      const cardParts = [];
      for (const entry of group.types || []) {
        const entryName = resolveMercText(mercStrings, entry.name_key);
        const variantName = resolveMercText(mercStrings, entry.variant_name_key);
        const preview = entry.preview || {};
        const previewDiff = resolveMercText(mercStrings, preview.difficulty_name_key);
        const offers = Array.isArray(entry.offers) ? entry.offers : [];
        const searchTokens = [
          groupName,
          entryName,
          entry.name_key,
          variantName,
          entry.variant_key,
          entry.id,
        ];
        for (const offer of offers) {
          searchTokens.push(resolveMercText(mercStrings, offer.difficulty_name_key));
          for (const sk of offer.skills || []) {
            searchTokens.push(String(sk.id || ""), resolveMercText(mercStrings, sk.name_key));
          }
        }
        for (const bp of entry.breakpoints || []) {
          searchTokens.push(...sideSearchTerms(bp.current, mercStrings));
          searchTokens.push(...sideSearchTerms(bp.baseline, mercStrings));
        }
        if (normQuery && !normalizeText(searchTokens.join(" ")).includes(normQuery)) {
          continue;
        }
        visibleTypes += 1;

        const offerRows = offers.map((offer) => {
          const diffName = resolveMercText(mercStrings, offer.difficulty_name_key);
          const skillsText = offer.available && Array.isArray(offer.skills) && offer.skills.length
            ? offer.skills.map((s) => resolveMercText(mercStrings, s.name_key || s.id)).join(", ")
            : tUi("merc.not_available", "Not available");
          return `<div class="sp-row sp-row-single"><span class="sp-cell"><strong>${escapeHtml(diffName)}:</strong> ${escapeHtml(skillsText)}</span></div>`;
        }).join("");

        const levelShort = tUi("merc.level_short", `Level ${preview.level || 80}`, { level: preview.level || 80 });
        const statusCss = entry.status === "changed" ? "modified" : "unchanged";
        const statusText = statusLabel(entry.status, newLabel);
        const fullComp = tUi("merc.full_comparison", "Full comparison");
        const comparisonHtml = renderComparison(
          preview.baseline,
          preview.current,
          oldLabel,
          newLabel,
          mercStrings,
          { full: true },
        );

        cardParts.push(
          `<a class="base-item-card item-index-card mercenary-card" href="${escapeHtml(entry.id)}/">`
            + `<div class="sp-head"><div class="sp-head-text">`
            + `<span class="set-th-name mercenary-name">${escapeHtml(variantName)}</span>`
            + `<span class="set-th-meta">${escapeHtml(previewDiff)} &middot; ${escapeHtml(levelShort)}</span>`
            + `</div></div>`
            + `<div class="sp-sep">${escapeHtml(tUi("merc.hire_in", `Hire in · ${newLabel}`, { new_label: newLabel }))}</div>`
            + offerRows
            + comparisonHtml
            + `<div class="mercenary-card-footer">`
            + `<span class="item-card-status is-${statusCss}">${escapeHtml(statusText)}</span>`
            + `<span>${escapeHtml(fullComp)} &rarr;</span>`
            + `</div></a>`,
        );
      }

      if (!cardParts.length) continue;
      const actPrefix = group.act && Number(group.act) < 99
        ? tUi("merc.act_summary", `Act ${group.act} · `, { act: group.act })
        : "";
      const typesMeta = tUi("merc.types_level80", `${cardParts.length} types · Level 80 stats before equipment bonuses`, {
        count: cardParts.length,
      });
      groupHtmlParts.push(
        `<section class="set-block">`
          + `<div class="set-header">`
          + `<h2 class="set-name mercenary-name">${escapeHtml(groupName)}</h2>`
          + `<p class="set-summary muted">${escapeHtml(actPrefix)}${escapeHtml(typesMeta)}</p>`
          + `</div>`
          + `<div class="family-items-grid">${cardParts.join("")}</div>`
          + `</section>`,
      );
    }

    root.innerHTML = groupHtmlParts.length
      ? groupHtmlParts.join("")
      : `<p class="muted">${escapeHtml(tUi("merc.none_available", "No mercenary data available."))}</p>`;

    const resultsEl = document.querySelector("#mercenary-results");
    if (resultsEl) {
      const typesWord = tUi("merc.types_word", "types");
      const summaryText = tUi(
        "merc.results_summary",
        `${summary.changed} of ${summary.total} configured level rows changed`,
        { changed: summary.changed, total: summary.total },
      );
      resultsEl.innerHTML = `<b>${visibleTypes}</b> ${escapeHtml(typesWord)} &middot; ${escapeHtml(summaryText)}`;
    }
  }

  function findMercenaryType(data, mercId) {
    for (const group of data.groups || []) {
      for (const entry of group.types || []) {
        if (entry.id === mercId) return entry;
      }
    }
    return null;
  }

  function renderDetailView(root, data, mercStrings, query, { mercId, difficultyKey, oldLabel, newLabel }) {
    const entry = findMercenaryType(data, mercId);
    if (!entry) {
      root.innerHTML = `<p class="muted">${escapeHtml(tUi("merc.none_available", "No mercenary data available."))}</p>`;
      return;
    }

    const entryName = resolveMercText(mercStrings, entry.name_key);
    let variantDisplay = resolveMercText(mercStrings, entry.variant_name_key);
    let breakpoints = Array.isArray(entry.breakpoints) ? entry.breakpoints : [];
    if (difficultyKey) {
      breakpoints = breakpoints.filter((bp) => bp.difficulty_key === difficultyKey);
      const diffSample = breakpoints[0] || (entry.offers || []).find((o) => o.difficulty_key === difficultyKey);
      if (diffSample && diffSample.difficulty_name_key) {
        const diffLabel = resolveMercText(mercStrings, diffSample.difficulty_name_key);
        if (diffLabel) {
          variantDisplay = `${variantDisplay} - ${diffLabel}`;
        }
      }
    }

    const breadcrumbEl = document.querySelector("#mercenary-breadcrumb");
    if (breadcrumbEl) breadcrumbEl.textContent = `${entryName} · ${variantDisplay}`;
    const eyebrowEl = document.querySelector("#mercenary-eyebrow");
    if (eyebrowEl) eyebrowEl.textContent = variantDisplay;
    const headingEl = document.querySelector("#mercenary-heading");
    if (headingEl) headingEl.textContent = entryName;
    if (typeof document !== "undefined") {
      document.title = `${entryName} (${variantDisplay}) | ${newLabel}`;
    }

    const normQuery = normalizeText(query);
    let visibleCount = 0;
    const cards = [];
    for (const bp of breakpoints) {
      const diffLabel = resolveMercText(mercStrings, bp.difficulty_name_key);
      const statusText = statusLabel(bp.status, newLabel);
      const searchTokens = [
        diffLabel,
        bp.difficulty_key,
        "level",
        String(bp.level),
        bp.status,
        statusText,
        ...sideSearchTerms(bp.current, mercStrings),
        ...sideSearchTerms(bp.baseline, mercStrings),
      ];
      if (normQuery && !normalizeText(searchTokens.join(" ")).includes(normQuery)) {
        continue;
      }
      visibleCount += 1;

      const levelShort = tUi("merc.level_short", `Level ${bp.level}`, { level: bp.level });
      const cardHeading = diffLabel ? `${diffLabel} · ${levelShort}` : levelShort;
      const anchorId = bp.difficulty_key ? `${bp.difficulty_key}-level-${bp.level}` : `level-${bp.level}`;
      const statusCss = bp.status === "changed" ? "modified" : (bp.status || "unchanged");
      const comparisonHtml = renderComparison(
        bp.baseline,
        bp.current,
        oldLabel,
        newLabel,
        mercStrings,
        { full: true },
      );

      cards.push(
        `<article class="base-item-card mercenary-card" id="${escapeHtml(anchorId)}">`
          + `<div class="sp-head mercenary-level-head">`
          + `<h2 class="set-th-name mercenary-name">${escapeHtml(cardHeading)}</h2>`
          + `<span class="item-card-status is-${escapeHtml(statusCss)}">${escapeHtml(statusText)}</span>`
          + `</div>`
          + comparisonHtml
          + `</article>`,
      );
    }

    root.innerHTML = cards.length
      ? cards.join("")
      : `<p class="muted">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;

    const resultsEl = document.querySelector("#mercenary-results");
    if (resultsEl) {
      const suffix = tUi(
        "merc.detail_results_suffix",
        "configured levels · Values from hireling data, before equipment bonuses",
      );
      resultsEl.innerHTML = `<b>${visibleCount}</b> ${escapeHtml(suffix)}`;
    }
  }

  function readInlineStrings() {
    try {
      const el = typeof document !== "undefined" ? document.querySelector("#merc-strings") : null;
      if (el && el.textContent) {
        const parsed = JSON.parse(el.textContent);
        if (parsed && typeof parsed === "object") return parsed;
      }
    } catch {
      // Ignore invalid inline JSON and fall back to raw keys or remote fetch.
    }
    return {};
  }

  async function init() {
    const root = typeof document !== "undefined" ? document.querySelector("#mercenary-root") : null;
    if (!root) return null;

    const ds = root.dataset || {};
    const view = ds.mercenaryView || root.getAttribute?.("data-mercenary-view") || "index";
    const dataUrl = ds.mercenariesUrl || root.getAttribute?.("data-mercenaries-url") || "";
    const stringsRoot = ds.mercStringsRoot || root.getAttribute?.("data-merc-strings-root") || "";
    const oldLabel = ds.oldLabel || root.getAttribute?.("data-old-label") || "Retail";
    const newLabel = ds.newLabel || root.getAttribute?.("data-new-label") || "BKDiablo";
    const mercId = ds.mercenaryId || root.getAttribute?.("data-mercenary-id") || "";
    const difficultyKey = ds.difficultyKey || root.getAttribute?.("data-difficulty-key") || "";

    const defaultLocale = defaultLocaleCode();
    const stringsCache = new Map();
    stringsCache.set(defaultLocale, readInlineStrings());
    const inFlightStrings = new Map();
    let activeStrings = stringsCache.get(defaultLocale);
    let dataPromise = null;
    let cachedData = null;
    let renderToken = 0;

    async function loadLocaleStrings(locale) {
      const clean = String(locale || defaultLocale).trim() || defaultLocale;
      if (stringsCache.has(clean)) {
        return stringsCache.get(clean);
      }
      if (!stringsRoot || typeof fetch !== "function") {
        return stringsCache.get(defaultLocale) || {};
      }
      if (inFlightStrings.has(clean)) {
        return inFlightStrings.get(clean);
      }
      const url = `${stringsRoot}${encodeURIComponent(clean)}.json`;
      const pending = (async () => {
        try {
          const resp = await fetch(url);
          if (!resp || !resp.ok) {
            return stringsCache.get(defaultLocale) || {};
          }
          const json = await resp.json();
          const map = json && typeof json === "object" ? json : {};
          stringsCache.set(clean, map);
          return map;
        } catch {
          return stringsCache.get(defaultLocale) || {};
        } finally {
          inFlightStrings.delete(clean);
        }
      })();
      inFlightStrings.set(clean, pending);
      return pending;
    }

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

    const searchInput = document.querySelector("#merc-search");
    if (searchInput && typeof URLSearchParams === "function" && typeof location !== "undefined") {
      try {
        const q = new URLSearchParams(location.search || "").get("q") || "";
        if (q && !searchInput.value) searchInput.value = q;
      } catch {
        // Ignore query parsing issues in non-browser environments.
      }
    }

    function paint() {
      if (!cachedData) return;
      const query = searchInput ? searchInput.value : "";
      if (view === "detail") {
        renderDetailView(root, cachedData, activeStrings, query, {
          mercId,
          difficultyKey,
          oldLabel,
          newLabel,
        });
      } else {
        renderIndexView(root, cachedData, activeStrings, query, {
          oldLabel,
          newLabel,
        });
      }
    }

    async function refreshForLocale(locale) {
      const token = ++renderToken;
      const [data, strings] = await Promise.all([ensureData(), loadLocaleStrings(locale)]);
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

  const api = {
    init,
    renderComparison,
    highlightDiff,
  };

  if (typeof window !== "undefined") {
    window.WikiMercenaries = api;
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

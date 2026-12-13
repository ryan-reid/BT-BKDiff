/* Client-side Presentation renderer for Drops (weighted pools & drop sources):
   consumes locale-neutral data/drop-weights.json and data/drop-sources.json +
   per-locale string maps + WikiI18n. */
(() => {
  const SOURCE_KIND_LABELS = {
    weapon: "Weapon",
    armor: "Armor",
    misc: "Misc",
    unique: "Unique",
    set: "Set",
    treasure_class: "Treasure Class",
    token: "Drop Token",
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
    if (stringsMap && Object.prototype.hasOwnProperty.call(stringsMap, clean) && stringsMap[clean]) {
      return String(stringsMap[clean]);
    }
    return String(fallback || clean);
  }

  function readInlineStrings() {
    try {
      const el = typeof document !== "undefined" ? document.querySelector("#drops-strings") : null;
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
      if (cache.has(clean)) {
        return cache.get(clean);
      }
      if (!stringsRoot || typeof fetch !== "function") {
        return cache.get(defaultLocale) || {};
      }
      if (inFlight.has(clean)) {
        return inFlight.get(clean);
      }
      const url = `${stringsRoot}${encodeURIComponent(clean)}.json`;
      const pending = (async () => {
        try {
          const resp = await fetch(url);
          if (!resp || !resp.ok) {
            return cache.get(defaultLocale) || {};
          }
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

  function renderWeights(rootEl, payload, stringsMap, query, qualityFilter) {
    const groups = Array.isArray(payload && payload.groups) ? payload.groups : [];
    const normQuery = normalizeText(query);
    const activeQuality = String(qualityFilter || "all").toLowerCase();

    const thCandidate = escapeHtml(tUi("drops.th_candidate", "Candidate"));
    const thWeight = escapeHtml(tUi("drops.th_weight", "Weight"));
    const thOdds = escapeHtml(tUi("drops.th_odds", "Conditional Odds"));
    const thLevels = escapeHtml(tUi("drops.th_levels", "Levels"));

    const preparedGroups = [];
    for (const group of groups) {
      if (activeQuality !== "all" && String(group.quality || "").toLowerCase() !== activeQuality) {
        continue;
      }
      const baseName = resolveString(stringsMap, group.base_name_key, group.base_code);
      const qualityText = tUi(`quality.${group.quality}`, String(group.quality || "").toUpperCase());
      const candidates = (group.candidates || []).map((cand) => {
        const displayName = resolveString(
          stringsMap,
          cand.name_key,
          cand.fallback_name || cand.id || "",
        );
        const searchTerms = [group.quality, group.base_code, baseName, displayName, cand.id].filter(Boolean).join(" ");
        return { cand, displayName, searchTerms };
      });
      const groupSearch = [
        group.quality,
        group.base_code,
        baseName,
        ...candidates.map((c) => c.searchTerms),
      ].join(" ");
      const groupMatches = !normQuery || normalizeText(groupSearch).includes(normQuery);
      if (!groupMatches) {
        continue;
      }
      const visibleCandidates = normQuery
        ? candidates.filter((c) => (
            normalizeText([group.quality, group.base_code, baseName].join(" ")).includes(normQuery)
            || normalizeText(c.searchTerms).includes(normQuery)
          ))
        : candidates;
      preparedGroups.push({
        group,
        baseName,
        qualityText,
        candidates: visibleCandidates.length ? visibleCandidates : candidates,
      });
    }

    if (!preparedGroups.length) {
      rootEl.innerHTML = `<p class="search-empty">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
      return;
    }

    rootEl.innerHTML = preparedGroups.map(({ group, baseName, qualityText, candidates }) => {
      const summaryLine = escapeHtml(tUi("drops.candidates_summary", "{quality} candidates for", { quality: qualityText }));
      const totalWeightLine = escapeHtml(tUi("drops.total_weight", "Total rarity weight {weight}.", { weight: group.total_weight ?? 0 }));
      const badgeClass = group.quality === "set" ? "added" : "modified";
      const rowsHtml = candidates.map(({ cand, displayName }) => {
        const chanceDisplay = `${Number(cand.chance || 0).toFixed(1)}%`;
        const lvlHtml = cand.level ? escapeHtml(tUi("drops.lvl_prefix", "Lvl {level}", { level: cand.level })) : "";
        const reqHtml = cand.level_req
          ? `<br/><small>${escapeHtml(tUi("drops.req_prefix", "Req {level}", { level: cand.level_req }))}</small>`
          : "";
        return (
          `<tr>`
            + `<td><strong>${escapeHtml(displayName)}</strong></td>`
            + `<td>${escapeHtml(cand.weight ?? 0)}</td>`
            + `<td>${escapeHtml(chanceDisplay)}</td>`
            + `<td>${lvlHtml}${reqHtml}</td>`
            + `</tr>`
        );
      }).join("");

      return `
        <div class="family-container" id="${escapeHtml(group.id)}">
          <div class="family-header-bar">
            <div>
              <h2>${escapeHtml(baseName)}</h2>
              <p class="muted">${summaryLine} <code>${escapeHtml(group.base_code)}</code>. ${totalWeightLine}</p>
            </div>
            <span class="item-card-status is-${badgeClass}">${escapeHtml(qualityText)}</span>
          </div>
          <div class="table-wrap">
            <table class="monster-table">
              <thead>
                <tr>
                  <th>${thCandidate}</th>
                  <th>${thWeight}</th>
                  <th>${thOdds}</th>
                  <th>${thLevels}</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
        </div>
      `;
    }).join("");
  }

  function renderSources(tbodyEl, payload, stringsMap, query) {
    const rows = Array.isArray(payload && payload.rows) ? payload.rows : [];
    const normQuery = normalizeText(query);

    const prepared = [];
    for (const row of rows) {
      const entries = (row.entries || []).map((entry) => {
        const label = resolveString(stringsMap, entry.label_key, entry.code || entry.label_key);
        const sourceLabel = entry.source_kind === "unique" || entry.source_kind === "set"
          ? tUi(`quality.${entry.source_kind}`, SOURCE_KIND_LABELS[entry.source_kind] || entry.source_kind)
          : (SOURCE_KIND_LABELS[entry.source_kind] || entry.source_kind || entry.kind);
        return { entry, label, sourceLabel };
      });
      const sources = (row.sources || []).map((source) => {
        const name = source.kind === "parent"
          ? source.name_key
          : resolveString(stringsMap, source.name_key, source.id || source.name_key);
        let labelText = source.label || "";
        if (source.kind === "parent") {
          if (source.prob) {
            labelText = source.guaranteed
              ? tUi("drop_sources.nested_count", "Nested parent, count {prob}", { prob: source.prob })
              : tUi("drop_sources.nested_weight", "Nested parent, weight {prob}", { prob: source.prob });
          } else {
            labelText = tUi("drop_sources.nested_parent", "Nested parent");
          }
        }
        return { source, name, labelText };
      });
      const searchText = [
        row.name,
        row.group,
        row.level,
        ...entries.map((e) => `${e.label} ${e.entry.code}`),
        ...sources.map((s) => `${s.name} ${s.labelText}`),
      ].filter(Boolean).join(" ");
      if (!normQuery || normalizeText(searchText).includes(normQuery)) {
        prepared.push({ row, entries, sources });
      }
    }

    if (!prepared.length) {
      tbodyEl.innerHTML = `<tr><td colspan="4" class="muted">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</td></tr>`;
      return;
    }

    tbodyEl.innerHTML = prepared.map(({ row, entries, sources }) => {
      const metaParts = [];
      if (row.group) metaParts.push(escapeHtml(tUi("drop_sources.group_prefix", "Group {group}", { group: row.group })));
      if (row.level) metaParts.push(escapeHtml(tUi("drop_sources.level_prefix", "Level {level}", { level: row.level })));
      const metaHtml = metaParts.length ? `<br><small>${metaParts.join(" &middot; ")}</small>` : "";

      const ruleChips = [];
      if (row.picks) {
        ruleChips.push(`<span class="chip">${escapeHtml(tUi("drop_sources.picks_prefix", "Picks {picks}", { picks: row.picks }))}</span>`);
      }
      if (row.no_drop) {
        ruleChips.push(`<span class="chip">${escapeHtml(tUi("drop_sources.nodrop_prefix", "NoDrop {no_drop}", { no_drop: row.no_drop }))}</span>`);
      }
      (row.quality_weights || []).forEach((w) => {
        const q = String(w.quality || w.label || "").toLowerCase();
        const qLabel = tUi(`quality.${q}`, q ? q[0].toUpperCase() + q.slice(1) : "");
        ruleChips.push(`<span class="chip">${escapeHtml(qLabel)} ${escapeHtml(w.value)}</span>`);
      });

      let entriesHtml;
      if (entries.length) {
        const visible = entries.slice(0, 5).map(({ entry, label, sourceLabel }) => {
          const probSuffix = entry.prob
            ? (row.guaranteed_picks
              ? tUi("drop_sources.count_inline", ", count {prob}", { prob: entry.prob })
              : tUi("drop_sources.weight_inline", ", weight {prob}", { prob: entry.prob }))
            : "";
          const modSuffix = entry.modifiers ? `, ${entry.modifiers}` : "";
          return `<li><strong>${escapeHtml(label)}</strong> <small>${escapeHtml(sourceLabel)}${escapeHtml(probSuffix)}${escapeHtml(modSuffix)}</small></li>`;
        }).join("");
        const more = entries.length > 5
          ? `<small class="muted">${escapeHtml(tUi("drop_sources.more_entries", "+{count} more entries", { count: entries.length - 5 }))}</small>`
          : "";
        entriesHtml = `<ul class="compact-list">${visible}</ul>${more}`;
      } else {
        entriesHtml = `<span class="muted">${escapeHtml(tUi("drop_sources.no_entries", "No item entries"))}</span>`;
      }

      let sourcesHtml;
      if (sources.length) {
        const visible = sources.slice(0, 5).map(({ name, labelText }) => (
          `<li><strong>${escapeHtml(name)}</strong> <small>${escapeHtml(labelText)}</small></li>`
        )).join("");
        const more = sources.length > 5
          ? `<small class="muted">${escapeHtml(tUi("drop_sources.more_sources", "+{count} more sources", { count: sources.length - 5 }))}</small>`
          : "";
        sourcesHtml = `<ul class="compact-list">${visible}</ul>${more}`;
      } else {
        sourcesHtml = `<span class="muted">${escapeHtml(tUi("drop_sources.no_sources", "No direct monster or parent source found"))}</span>`;
      }

      return (
        `<tr>`
          + `<td><strong>${escapeHtml(row.name)}</strong>${metaHtml}</td>`
          + `<td>${ruleChips.join("")}</td>`
          + `<td>${entriesHtml}</td>`
          + `<td>${sourcesHtml}</td>`
          + `</tr>`
      );
    }).join("");
  }

  async function initWeights() {
    const root = typeof document !== "undefined" ? document.querySelector("#drops-weights-root") : null;
    if (!root) return null;

    const ds = root.dataset || {};
    const dataUrl = ds.dropsUrl || root.getAttribute?.("data-drops-url") || "";
    const stringsRoot = ds.dropsStringsRoot || root.getAttribute?.("data-drops-strings-root") || "";
    const loadStrings = createStringsLoader(stringsRoot);

    const searchInput = document.querySelector("#drops-search");
    const filterButtons = Array.from(document.querySelectorAll("[data-drops-filter]"));
    if (searchInput && typeof URLSearchParams === "function" && typeof location !== "undefined") {
      try {
        const q = new URLSearchParams(location.search || "").get("q") || "";
        if (q && !searchInput.value) searchInput.value = q;
      } catch {
        // Ignore invalid query strings.
      }
    }

    let activeFilter = "all";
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
      renderWeights(root, cachedData, activeStrings, searchInput ? searchInput.value : "", activeFilter);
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

    filterButtons.forEach((btn) => {
      if (typeof btn.addEventListener !== "function") return;
      btn.addEventListener("click", () => {
        activeFilter = btn.dataset?.dropsFilter || btn.getAttribute?.("data-drops-filter") || "all";
        filterButtons.forEach((candidate) => {
          const isMatch = candidate === btn;
          if (candidate.classList && typeof candidate.classList.toggle === "function") {
            candidate.classList.toggle("is-active", isMatch);
          }
          if (typeof candidate.setAttribute === "function") {
            candidate.setAttribute("aria-pressed", isMatch ? "true" : "false");
          }
        });
        paint();
      });
    });

    if (typeof document.addEventListener === "function") {
      document.addEventListener("wiki:localechange", (event) => {
        const loc = (event && event.detail && event.detail.locale) || activeLocaleCode();
        refreshForLocale(loc).catch((err) => console.error(err));
      });
    }

    await refreshForLocale(activeLocaleCode());
    return { paint, refreshForLocale };
  }

  async function initSources() {
    const root = typeof document !== "undefined" ? document.querySelector("#drop-sources-root") : null;
    const tbody = typeof document !== "undefined" ? document.querySelector("#drop-sources-tbody") : null;
    if (!root || !tbody) return null;

    const ds = root.dataset || {};
    const dataUrl = ds.dropSourcesUrl || root.getAttribute?.("data-drop-sources-url") || "";
    const stringsRoot = ds.dropsStringsRoot || root.getAttribute?.("data-drops-strings-root") || "";
    const loadStrings = createStringsLoader(stringsRoot);

    const searchInput = document.querySelector("#drop-sources-search");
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
      renderSources(tbody, cachedData, activeStrings, searchInput ? searchInput.value : "");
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
    const weights = await initWeights();
    const sources = await initSources();
    return { weights, sources };
  }

  const api = { init, initWeights, initSources, renderWeights, renderSources };
  if (typeof window !== "undefined") {
    window.WikiDrops = api;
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

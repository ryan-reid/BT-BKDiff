/* Client-side Presentation renderer for Bestiary / Monsters: consumes
   locale-neutral data/bestiary.json + per-locale string maps + WikiI18n. */
(() => {
  const onSearchInput = (globalThis.WikiCommon && globalThis.WikiCommon.onSearchInput)
    || ((el, handler) => { if (el) el.addEventListener("input", handler); });
  const {
    escapeHtml,
    normalizeText,
    tUi,
    activeLocaleCode,
    defaultLocaleCode,
    resolveString,
    columnLabels,
    labelledCell,
  } = globalThis.WikiCommon;

  function formatHpRange(hp) {
    if (!hp || typeof hp !== "object") {
      return "-";
    }
    const lo = hp.min;
    const hi = hp.max;
    if (lo === null || lo === undefined) return "-";
    if (hi === null || hi === undefined || lo === hi) return String(lo);
    return `${lo}-${hi}`;
  }

  function renderTable(data, bestiaryStrings, query, newLabel) {
    const tbody = document.querySelector("#bestiary-tbody");
    if (!tbody) return;

    const rawMonsters = Array.isArray(data.monsters) ? data.monsters : [];
    const normQuery = normalizeText(query);
    const bossLabel = tUi("bestiary.boss", "Boss");
    const modOnlyLabel = tUi("status.mod_only", `${newLabel} Only`, { new_label: newLabel });
    const changedLabel = tUi("status.changed", "Changed");

    const prepared = rawMonsters.map((monster) => {
      const displayName = resolveString(bestiaryStrings, monster.name_key, monster.id);
      const immCodes = Array.isArray(monster.immunities_hell) ? monster.immunities_hell : [];
      const immChips = immCodes.map((code) => ({
        code,
        label: resolveString(bestiaryStrings, `immunity.label.${code}`, code),
        element: resolveString(bestiaryStrings, `immunity.element.${code}`, code),
      }));
      const areaKeys = Array.isArray(monster.spawn_area_keys) ? monster.spawn_area_keys : [];
      const areaNames = areaKeys
        .map((key) => resolveString(bestiaryStrings, key, key))
        .sort((a, b) => a.localeCompare(b));
      const searchText = [
        displayName,
        monster.id,
        monster.name_key,
        ...immCodes,
        ...immChips.map((c) => `${c.label} ${c.element}`),
        ...areaNames,
        ...areaKeys,
      ].join(" ");
      return { monster, displayName, immChips, areaNames, searchText };
    });

    prepared.sort((left, right) => {
      const cmp = left.displayName.localeCompare(right.displayName);
      if (cmp !== 0) return cmp;
      return String(left.monster.id || "").localeCompare(String(right.monster.id || ""));
    });

    const filtered = normQuery
      ? prepared.filter((item) => normalizeText(item.searchText).includes(normQuery))
      : prepared;

    if (!filtered.length) {
      const emptyMsg = tUi("search.no_matching_entries", "No matching entries.");
      tbody.innerHTML = `<tr><td colspan="6" class="text-muted">${escapeHtml(emptyMsg)}</td></tr>`;
      return;
    }

    const labels = columnLabels(tbody);
    const td = (i, cls) => labelledCell(labels, i, cls);
    tbody.innerHTML = filtered.map(({ monster, displayName, immChips, areaNames }) => {
      const bossBadge = monster.is_boss
        ? ` <span class="badge badge-elite">${escapeHtml(bossLabel)}</span>`
        : "";
      const levelSpan = (lo, hi) => {
        const min = lo ?? 0;
        return hi != null && hi !== min ? `${min}-${hi}` : `${min}`;
      };
      const levels = `${levelSpan(monster.level_norm)} / ${levelSpan(monster.level_nm, monster.level_nm_max)} / ${levelSpan(monster.level_hell, monster.level_hell_max)}`;
      const hpHell = formatHpRange(monster.hp_hell);
      const immunityHtml = immChips.length
        ? immChips.map(
            (c) => `<span class="immunity-chip im-${escapeHtml(c.code)}" title="${escapeHtml(c.label)}">${escapeHtml(c.label)}</span>`,
          ).join("")
        : '<span class="text-muted">-</span>';
      const spawnHtml = escapeHtml(areaNames.join(", "));
      let statusHtml = '<span class="text-muted">-</span>';
      if (monster.status === "added") {
        statusHtml = `<span class="item-card-status is-added">${escapeHtml(modOnlyLabel)}</span>`;
      } else if (monster.status === "modified") {
        statusHtml = `<span class="item-card-status is-modified">${escapeHtml(changedLabel)}</span>`;
      }
      const changedFields = Array.isArray(monster.changed_fields) && monster.changed_fields.length
        ? `<br/><small>${escapeHtml(monster.changed_fields.join(", "))}</small>`
        : "";

      return (
        `<tr>`
          + `${td(0, "monster-name-cell")}<strong>${escapeHtml(displayName)}</strong>${bossBadge}</td>`
          + `${td(1)}${escapeHtml(levels)}</td>`
          + `${td(2)}${escapeHtml(hpHell)}</td>`
          + `${td(3)}<div class="immunity-list">${immunityHtml}</div></td>`
          + `${td(4, "spawn-areas-cell")}<small>${spawnHtml}</small></td>`
          + `${td(5)}${statusHtml}${changedFields}</td>`
          + `</tr>`
      );
    }).join("");
  }

  function readInlineStrings() {
    try {
      const el = typeof document !== "undefined" ? document.querySelector("#bestiary-strings") : null;
      if (el && el.textContent) {
        const parsed = JSON.parse(el.textContent);
        if (parsed && typeof parsed === "object") return parsed;
      }
    } catch {
      // Ignore invalid inline JSON.
    }
    return {};
  }

  async function init() {
    const root = typeof document !== "undefined" ? document.querySelector("#bestiary-root") : null;
    if (!root) return null;

    const ds = root.dataset || {};
    const dataUrl = ds.bestiaryUrl || root.getAttribute?.("data-bestiary-url") || "";
    const stringsRoot = ds.bestiaryStringsRoot || root.getAttribute?.("data-bestiary-strings-root") || "";
    const newLabel = ds.newLabel || root.getAttribute?.("data-new-label") || "BKDiablo";

    const defaultLocale = defaultLocaleCode();
    const stringsCache = new Map();
    stringsCache.set(defaultLocale, readInlineStrings());
    const inFlightStrings = new Map();
    let activeStrings = stringsCache.get(defaultLocale);
    let cachedData = null;
    let dataPromise = null;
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
        dataPromise = fetch(dataUrl, { cache: "no-cache" })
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

    const searchInput = document.querySelector("#bestiary-search");
    if (searchInput && typeof URLSearchParams === "function" && typeof location !== "undefined") {
      try {
        const q = new URLSearchParams(location.search || "").get("q") || "";
        if (q && !searchInput.value) searchInput.value = q;
      } catch {
        // Ignore invalid query strings.
      }
    }

    function paint() {
      if (!cachedData) return;
      renderTable(cachedData, activeStrings, searchInput ? searchInput.value : "", newLabel);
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
      onSearchInput(searchInput, paint);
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

  const api = { init, renderTable, formatHpRange };
  if (typeof window !== "undefined") {
    window.WikiBestiary = api;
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

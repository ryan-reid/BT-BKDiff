/* Client-side Presentation renderer for Mechanics & Progression: consumes
   locale-neutral data/mechanics.json + per-locale string maps + WikiI18n. */
(() => {
  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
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

  function resolveString(stringsMap, key) {
    const clean = String(key || "").trim();
    if (!clean) return "";
    if (stringsMap && Object.prototype.hasOwnProperty.call(stringsMap, clean)) {
      return String(stringsMap[clean] || clean);
    }
    return clean;
  }

  function formatCellValue(value) {
    if (value === null || value === undefined || value === "") {
      return "—";
    }
    return String(value);
  }

  function renderTables(data, mechStrings) {
    const diffRoot = document.querySelector("#mechanics-difficulty-root");
    if (diffRoot) {
      const diffChanges = Array.isArray(data.difficulty_changes) ? data.difficulty_changes : [];
      if (!diffChanges.length) {
        const emptyMsg = tUi("mechanics.no_difficulty_changes", "No significant difficulty changes found.");
        diffRoot.innerHTML = `<tr><td colspan="4" class="text-center text-muted">${escapeHtml(emptyMsg)}</td></tr>`;
      } else {
        diffRoot.innerHTML = diffChanges.map((change) => {
          const diffLabel = resolveString(mechStrings, change.difficulty_name_key || change.difficulty_id);
          return (
            `<tr>`
              + `<td><strong>${escapeHtml(diffLabel)}</strong></td>`
              + `<td>${escapeHtml(change.property)}</td>`
              + `<td><span class="comparison-value is-old">${escapeHtml(formatCellValue(change.baseline))}</span></td>`
              + `<td><span class="comparison-value is-new">${escapeHtml(formatCellValue(change.current))}</span></td>`
              + `</tr>`
          );
        }).join("");
      }
    }

    const expRoot = document.querySelector("#mechanics-experience-root");
    if (expRoot) {
      const expChanges = Array.isArray(data.experience_changes) ? data.experience_changes : [];
      if (!expChanges.length) {
        const emptyMsg = tUi("mechanics.no_experience_changes", "No significant experience changes found.");
        expRoot.innerHTML = `<tr><td colspan="4" class="text-center text-muted">${escapeHtml(emptyMsg)}</td></tr>`;
      } else {
        expRoot.innerHTML = expChanges.map((change) => {
          const levelLabel = tUi("mechanics.level_row", `Level ${change.level}`, { level: change.level });
          return (
            `<tr>`
              + `<td><strong>${escapeHtml(levelLabel)}</strong></td>`
              + `<td>${escapeHtml(change.property)}</td>`
              + `<td><span class="comparison-value is-old">${escapeHtml(formatCellValue(change.baseline))}</span></td>`
              + `<td><span class="comparison-value is-new">${escapeHtml(formatCellValue(change.current))}</span></td>`
              + `</tr>`
          );
        }).join("");
      }
    }
  }

  function readInlineStrings() {
    try {
      const el = typeof document !== "undefined" ? document.querySelector("#mechanics-strings") : null;
      if (el && el.textContent) {
        const parsed = JSON.parse(el.textContent);
        if (parsed && typeof parsed === "object") return parsed;
      }
    } catch {
      // Ignore malformed inline JSON.
    }
    return {};
  }

  async function init() {
    const root = typeof document !== "undefined" ? document.querySelector("#mechanics-root") : null;
    if (!root) return null;

    const ds = root.dataset || {};
    const dataUrl = ds.mechanicsUrl || root.getAttribute?.("data-mechanics-url") || "";
    const stringsRoot = ds.mechanicsStringsRoot || root.getAttribute?.("data-mechanics-strings-root") || "";

    const defaultLocale = defaultLocaleCode();
    const stringsCache = new Map();
    stringsCache.set(defaultLocale, readInlineStrings());
    const inFlightStrings = new Map();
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

    async function refreshForLocale(locale) {
      const token = ++renderToken;
      const [data, strings] = await Promise.all([ensureData(), loadLocaleStrings(locale)]);
      if (token !== renderToken) return;
      cachedData = data;
      renderTables(data, strings);
    }

    if (typeof document.addEventListener === "function") {
      document.addEventListener("wiki:localechange", (event) => {
        const loc = (event && event.detail && event.detail.locale) || activeLocaleCode();
        refreshForLocale(loc).catch((err) => console.error(err));
      });
    }

    await refreshForLocale(activeLocaleCode());
    return { refreshForLocale };
  }

  const api = { init, renderTables };
  if (typeof window !== "undefined") {
    window.WikiMechanics = api;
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

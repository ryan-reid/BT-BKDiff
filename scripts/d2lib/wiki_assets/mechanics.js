/* Client-side Presentation renderer for Mechanics & Progression: consumes
   locale-neutral data/mechanics.json + per-locale string maps + WikiI18n. */
(() => {
  const {
    escapeHtml,
    tUi,
    activeLocaleCode,
    createStringsLoader,
    resolveString,
  } = globalThis.WikiCommon;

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

  async function init() {
    const root = typeof document !== "undefined" ? document.querySelector("#mechanics-root") : null;
    if (!root) return null;

    const ds = root.dataset || {};
    const dataUrl = ds.mechanicsUrl || root.getAttribute?.("data-mechanics-url") || "";
    const stringsRoot = ds.mechanicsStringsRoot || root.getAttribute?.("data-mechanics-strings-root") || "";

    const loadLocaleStrings = createStringsLoader(stringsRoot, "#mechanics-strings");
    let cachedData = null;
    let dataPromise = null;
    let renderToken = 0;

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

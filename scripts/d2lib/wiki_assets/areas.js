/* Client-side Presentation renderer for Areas Farming Guide: consumes
   locale-neutral data/areas.json + per-locale string maps + WikiI18n. */
(() => {
  const IMMUNITY_CLASS = {
    fire: "im-fire",
    cold: "im-cold",
    lightning: "im-lightning",
    poison: "im-poison",
    physical: "im-physical",
    magic: "im-magic",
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

  function areaChestKinds(area) {
    const kinds = new Set();
    (area.super_chest_sources || []).forEach((source) => {
      const kind = source.chest_kind
        || (source.object_id === 397 || String(source.object_class || "").toLowerCase() === "consolationchest" ? "sparkly" : "super");
      kinds.add(kind);
    });
    if (kinds.size === 0 && area.has_super_chest) {
      kinds.add("super");
    }
    return Array.from(kinds);
  }

  function areaImmunities(area) {
    const found = new Set(area.possible_immunities || []);
    (area.monster_pool || []).forEach((monster) => {
      (monster.immunities || []).forEach((code) => found.add(code));
    });
    return Array.from(found).sort();
  }

  function prepareArea(area, stringsMap) {
    const displayName = resolveString(
      stringsMap,
      area.name_key,
      area.level_name_key || area.string_name_key || area.internal_name || "Unknown Area",
    );
    const hasActId = area.act_id !== null && area.act_id !== undefined && Number(area.act_id) >= 0;
    const actFallback = hasActId ? `Act ${Number(area.act_id) + 1}` : tUi("common.unknown", "Unknown");
    const actLabel = hasActId
      ? resolveString(stringsMap, `act.label.${area.act_id}`, actFallback)
      : actFallback;

    const immunities = areaImmunities(area);
    const immunityLabels = {};
    const immunityDescriptions = {};
    immunities.forEach((code) => {
      immunityLabels[code] = resolveString(stringsMap, `immunity.element.${code}`, code);
      immunityDescriptions[code] = resolveString(stringsMap, `immunity.label.${code}`, immunityLabels[code]);
    });

    const monsters = (area.monster_pool || []).map((monster) => ({
      id: String(monster.id || ""),
      name: resolveString(stringsMap, monster.name_key, monster.id || ""),
      immunities: Array.isArray(monster.immunities) ? monster.immunities : [],
    }));

    const chestSources = (area.super_chest_sources || []).map((source) => ({
      chestKind: source.chest_kind || "super",
      objectClass: String(source.object_class || ""),
      objectName: resolveString(stringsMap, source.object_name_key, source.object_class || ""),
      description: String(source.description || ""),
      file: String(source.file || ""),
    }));

    const monsterText = monsters
      .map((m) => `${m.id} ${m.name} ${m.immunities.join(" ")}`)
      .join(" ");
    const immunityText = [
      ...immunities,
      ...Object.values(immunityLabels),
      ...Object.values(immunityDescriptions),
    ].join(" ");
    const chestText = chestSources
      .map((s) => `${s.chestKind === "sparkly" ? "sparkly chest" : "super chest"} ${s.objectName} ${s.objectClass} ${s.description} ${s.file}`)
      .join(" ");
    const mazeText = `rooms ${area.maze_rooms ?? 0} chunk ${area.maze_chunk_width ?? 0}x${area.maze_chunk_height ?? 0} tiles ${area.estimated_area_tiles ?? 0}`;

    const searchText = [
      displayName,
      actLabel,
      area.internal_name,
      area.string_name_key,
      area.level_name_key,
      monsterText,
      immunityText,
      chestText,
      mazeText,
    ]
      .filter(Boolean)
      .join(" ");

    return {
      area,
      displayName,
      actLabel,
      immunities,
      immunityLabels,
      immunityDescriptions,
      monsters,
      chestKinds: areaChestKinds(area),
      searchText,
    };
  }

  function areaBadgeMarkup(area) {
    return `<span class="area-badge area-badge-level">${escapeHtml(tUi("areas.lvl_short", "Lvl"))} ${escapeHtml(area.area_level ?? 0)}</span>`;
  }

  function areaImmunityMarkup(item) {
    if (!item.immunities.length) {
      return '<span class="muted">—</span>';
    }
    const counts = item.area.immunity_counts || {};
    return item.immunities
      .map((code) => {
        const count = counts[code] ? ` (${counts[code]})` : "";
        const cls = IMMUNITY_CLASS[String(code).toLowerCase()] || "";
        const shortLabel = item.immunityLabels[code] || code;
        const fullLabel = item.immunityDescriptions[code] || shortLabel;
        return `<span class="immunity-chip ${cls}" title="${escapeHtml(fullLabel)}">${escapeHtml(shortLabel)}${escapeHtml(count)}</span>`;
      })
      .join("");
  }

  function areaMonsterPoolMarkup(item) {
    const monsters = item.monsters;
    if (!monsters.length) {
      return `<span class="muted">${escapeHtml(tUi("areas.no_monster_pool", "No monster pool"))}</span>`;
    }
    const formatImmunities = (codes) =>
      codes.map((code) => item.immunityDescriptions[code] || item.immunityLabels[code] || code).join(", ");
    const preview = monsters
      .slice(0, 8)
      .map((monster) => {
        const immunities = monster.immunities.length ? `: ${formatImmunities(monster.immunities)}` : "";
        return `${escapeHtml(monster.name || monster.id)}${escapeHtml(immunities)}`;
      })
      .join("<br>");
    const hiddenMonsters = monsters.slice(8);
    if (!hiddenMonsters.length) {
      return preview;
    }
    return `
      ${preview}
      <details class="area-monster-more">
        <summary>${escapeHtml(tUi("areas.more_monsters", "+{count} more", { count: hiddenMonsters.length }))}</summary>
        ${hiddenMonsters.map((monster) => {
          const immunities = monster.immunities.length ? `: ${formatImmunities(monster.immunities)}` : "";
          return `<span>${escapeHtml(monster.name || monster.id)}${escapeHtml(immunities)}</span>`;
        }).join("")}
      </details>
    `;
  }

  function areaMonsterListMarkup(item) {
    const monsters = item.monsters;
    if (!monsters.length) {
      return `<p class="muted">${escapeHtml(tUi("areas.no_monster_pool_data", "No monster pool data."))}</p>`;
    }
    return `
      <ul class="area-monster-list">
        ${monsters.map((monster) => {
          const immunities = monster.immunities.length
            ? `<span>${escapeHtml(monster.immunities.map((code) => item.immunityDescriptions[code] || item.immunityLabels[code] || code).join(", "))}</span>`
            : "";
          return `<li><strong>${escapeHtml(monster.name || monster.id)}</strong>${immunities}</li>`;
        }).join("")}
      </ul>
    `;
  }

  function areaSuperChestMarkup(item) {
    if (!item.area.has_super_chest) {
      return `<span class="muted">${escapeHtml(tUi("common.no", "No"))}</span>`;
    }
    const sparklyLabel = escapeHtml(tUi("areas.sparkly_chest", "Sparkly Chest"));
    const sparklyTitle = escapeHtml(tUi("areas.sparkly_chest_title", "Sparkly golden chest — can roll Unique, Set, Rare, or Magic drops"));
    const superLabel = escapeHtml(tUi("areas.super_chest", "Super Chest"));
    const superTitle = escapeHtml(tUi("areas.super_chest_title", "Super chest — multi-drop Magic/Rare burst (5% Rare / 95% Magic)"));
    return item.chestKinds
      .map((kind) => (
        kind === "sparkly"
          ? `<span class="area-badge area-badge-sparkly" title="${sparklyTitle}">${sparklyLabel}</span>`
          : `<span class="area-badge area-badge-super" title="${superTitle}">${superLabel}</span>`
      ))
      .join(" ");
  }

  function areaMazeMarkup(area) {
    if (!area.estimated_area_tiles) {
      return `<span class="muted">${escapeHtml(tUi("common.unknown", "Unknown"))}</span>`;
    }
    const chunk = area.maze_chunk_width && area.maze_chunk_height
      ? `${area.maze_chunk_width}x${area.maze_chunk_height}`
      : tUi("common.unknown", "Unknown");
    const rooms = area.maze_rooms
      ? (area.maze_rooms === 1
        ? tUi("areas.room_singular", "{count} room", { count: area.maze_rooms })
        : tUi("areas.room_plural", "{count} rooms", { count: area.maze_rooms }))
      : tUi("areas.unknown_rooms", "Unknown rooms");
    const source = area.maze_source === "lvlmaze" ? "LvlMaze" : "Levels";
    const tilesLabel = tUi("areas.tiles_count", "{tiles} tiles", { tiles: area.estimated_area_tiles });
    return `
      <strong>${escapeHtml(chunk)}</strong><br>
      <span class="muted">${escapeHtml(rooms)}</span><br>
      <span class="muted">${escapeHtml(tilesLabel)} &middot; ${escapeHtml(source)}</span>
    `;
  }

  function areaRowMarkup(item) {
    const area = item.area;
    const avgLabel = escapeHtml(tUi("areas.avg_short", "Avg {avg}", { avg: area.elite_avg ?? 0 }));
    return `
      <tr>
        <th>
          <span class="area-name">${escapeHtml(item.displayName)}</span>
          <span class="area-meta">${escapeHtml(item.actLabel)}</span>
          <span class="area-badge-row">${areaBadgeMarkup(area)}</span>
        </th>
        <td>${escapeHtml(area.monster_density ?? 0)}</td>
        <td>${areaMazeMarkup(area)}</td>
        <td>${escapeHtml(area.elite_min ?? 0)}-${escapeHtml(area.elite_max ?? 0)}<br><span class="muted">${avgLabel}</span></td>
        <td>${areaSuperChestMarkup(item)}</td>
        <td><span class="immunity-list">${areaImmunityMarkup(item)}</span></td>
        <td>${areaMonsterPoolMarkup(item)}</td>
      </tr>
    `;
  }

  function areaCardMarkup(item) {
    const area = item.area;
    const avgLabel = escapeHtml(tUi("areas.avg_short", "Avg {avg}", { avg: area.elite_avg ?? 0 }));
    return `
      <article class="area-card" data-search="${escapeHtml(item.searchText)}">
        <div class="area-card-head">
          <div>
            <h3>${escapeHtml(item.displayName)}</h3>
            <span>${escapeHtml(item.actLabel)}</span>
          </div>
          <span class="area-level-pill">${escapeHtml(tUi("areas.lvl_short", "Lvl"))} ${escapeHtml(area.area_level ?? 0)}</span>
        </div>
        <dl class="area-card-stats">
          <div><dt>${escapeHtml(tUi("areas.density", "Density"))}</dt><dd>${escapeHtml(area.monster_density ?? 0)}</dd></div>
          <div><dt>${escapeHtml(tUi("areas.elite_packs", "Elite Packs"))}</dt><dd>${escapeHtml(area.elite_min ?? 0)}-${escapeHtml(area.elite_max ?? 0)} <span>${avgLabel}</span></dd></div>
          <div><dt>${escapeHtml(tUi("areas.special_chest", "Special Chest"))}</dt><dd>${areaSuperChestMarkup(item)}</dd></div>
        </dl>
        <div class="area-card-section">
          <span class="area-card-label">${escapeHtml(tUi("areas.possible_immunities", "Possible Immunities"))}</span>
          <div class="immunity-list">${areaImmunityMarkup(item)}</div>
        </div>
        <details class="area-card-details">
          <summary>${escapeHtml(tUi("areas.monster_pool", "Monster Pool"))}</summary>
          ${areaMonsterListMarkup(item)}
        </details>
      </article>
    `;
  }

  function readInlineStrings() {
    try {
      const el = typeof document !== "undefined" ? document.querySelector("#areas-strings") : null;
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
    const toolbar = typeof document !== "undefined" ? document.querySelector("[data-areas-url]") : null;
    const root = typeof document !== "undefined" ? document.querySelector("#area-index-root") : null;
    const cardRoot = typeof document !== "undefined" ? document.querySelector("#area-card-root") : null;
    if (!toolbar || !root || !cardRoot) return null;

    const ds = toolbar.dataset || {};
    const dataUrl = ds.areasUrl || toolbar.getAttribute?.("data-areas-url") || "";
    const stringsRoot = ds.areasStringsRoot || toolbar.getAttribute?.("data-areas-strings-root") || "";

    const searchInput = document.querySelector("#area-search");
    const actSelect = document.querySelector("#area-act-filter");
    const minLevelSelect = document.querySelector("#area-min-level-filter");
    const sortSelect = document.querySelector("#area-sort-filter");
    const avoidCheckboxes = Array.from(document.querySelectorAll("[data-avoid-immunity]"));
    const resultCount = document.querySelector("#area-result-count");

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

    function sortedItems(items) {
      const sortMode = sortSelect ? sortSelect.value : "density";
      const sorters = {
        density: (area) => Number(area.monster_density ?? 0),
        level: (area) => Number(area.area_level ?? 0),
        elite: (area) => Number(area.elite_avg ?? 0),
      };
      const metric = sorters[sortMode] || sorters.density;
      return items.slice().sort((left, right) => {
        const delta = metric(right.area) - metric(left.area);
        if (delta !== 0) return delta;
        return left.displayName.localeCompare(right.displayName);
      });
    }

    function paint() {
      if (!cachedData) return;
      const areas = Array.isArray(cachedData.areas) ? cachedData.areas : [];
      const prepared = areas.map((area) => prepareArea(area, activeStrings));

      const query = normalizeText(searchInput ? searchInput.value : "");
      const act = actSelect ? actSelect.value : "all";
      const minLevel = Number(minLevelSelect ? minLevelSelect.value : 0);
      const avoidImmunities = avoidCheckboxes
        .filter((checkbox) => checkbox.checked)
        .map((checkbox) => checkbox.dataset.avoidImmunity);

      const filtered = prepared.filter((item) => {
        const searchOk = !query || normalizeText(item.searchText).includes(query);
        const hasActId = item.area.act_id !== null && item.area.act_id !== undefined;
        const actOk = act === "all"
          || (hasActId && String(item.area.act_id) === String(act))
          || String(item.actLabel || "") === String(act);
        const levelOk = Number(item.area.area_level ?? 0) >= minLevel;
        const immunityOk = avoidImmunities.every((code) => !item.immunities.includes(code));
        return searchOk && actOk && levelOk && immunityOk;
      });

      const sorted = sortedItems(filtered);
      const noMatches = escapeHtml(tUi("areas.no_matches", "No areas match the current filters."));
      root.innerHTML = sorted.map((item) => areaRowMarkup(item)).join("")
        || `<tr><td colspan="7" class="muted">${noMatches}</td></tr>`;
      cardRoot.innerHTML = sorted.map((item) => areaCardMarkup(item)).join("")
        || `<p class="muted">${noMatches}</p>`;
      if (resultCount) {
        resultCount.textContent = String(filtered.length);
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

    [searchInput, actSelect, minLevelSelect, sortSelect, ...avoidCheckboxes]
      .filter(Boolean)
      .forEach((control) => {
        if (typeof control.addEventListener === "function") {
          control.addEventListener("input", paint);
        }
      });
    [actSelect, minLevelSelect, sortSelect, ...avoidCheckboxes]
      .filter(Boolean)
      .forEach((control) => {
        if (typeof control.addEventListener === "function") {
          control.addEventListener("change", paint);
        }
      });

    if (typeof document.addEventListener === "function") {
      document.addEventListener("wiki:localechange", (event) => {
        const loc = (event && event.detail && event.detail.locale) || activeLocaleCode();
        refreshForLocale(loc).catch((err) => console.error(err));
      });
    }

    try {
      await refreshForLocale(activeLocaleCode());
    } catch (error) {
      console.error(error);
      const msg = escapeHtml(tUi("areas.load_error", "Failed to load area farming data."));
      root.innerHTML = `<tr><td colspan="7" class="muted">${msg}</td></tr>`;
      cardRoot.innerHTML = `<p class="muted">${msg}</p>`;
    }
    return { paint, refreshForLocale };
  }

  const api = { init, prepareArea, areaRowMarkup, areaCardMarkup };
  if (typeof window !== "undefined") {
    window.WikiAreas = api;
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

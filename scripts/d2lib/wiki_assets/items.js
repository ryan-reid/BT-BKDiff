/* Client-side Presentation renderer for Items, Sets, and Runewords: consumes
   locale-neutral data/items.json, data/sets.json, and data/runewords.json +
   assets/locales/items/{locale}.json + WikiI18n. */
(() => {
  const STAT_LABELS = {
    defense: ["stat.defense", "Def"],
    one_hand_damage: ["stat.one_hand_damage", "One-Hand Damage"],
    two_hand_damage: ["stat.two_hand_damage", "Two-Hand Damage"],
    throw_damage: ["stat.throw_damage", "Throw Damage"],
    smite_damage: ["stat.smite_damage", "Smite Damage"],
    kick_damage: ["stat.kick_damage", "Kick Damage"],
    max_sockets: ["stat.max_sockets", "Max Sockets"],
    runes: ["stat.runes", "Runes"],
    base_items: ["stat.base_items", "Base Items"],
    base_item: ["stat.base_item", "Base Item"],
    item_type: ["stat.item_type", "Item Type"],
    required_level: ["stat.required_level", "Required Level"],
    level_req: ["stat.level_req", "Level Requirement"],
    set: ["stat.set", "Set"],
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

  function statLabel(statKey) {
    const spec = STAT_LABELS[String(statKey || "")];
    if (!spec) return String(statKey || "");
    return tUi(spec[0], spec[1]);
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

  function tokenizeComparison(text) {
    return text.match(/\d+(?:[.\-]\d+)*%?|\p{L}+|\s+|./gu) || [];
  }

  function highlightComparison(value, baseline, side, status) {
    const text = String(value ?? "");
    const other = String(baseline ?? "");
    if (!text) return '<span class="diff-empty">&mdash;</span>';
    if (status === "same" || text === other) return escapeHtml(text);
    const kind = side === "old" ? "old" : "new";
    if (!other) {
      return `<mark class="diff-token diff-token-${kind}">${escapeHtml(text)}</mark>`;
    }
    const tokens = tokenizeComparison(text);
    const otherTokens = tokenizeComparison(other);
    const n = tokens.length;
    const m = otherTokens.length;
    if (n * m > 4096) {
      return `<mark class="diff-token diff-token-${kind}">${escapeHtml(text)}</mark>`;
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
        parts.push(chunk.trim() ? `<mark class="diff-token diff-token-${kind}">${chunk}</mark>` : chunk);
        i++;
      } else {
        j++;
      }
    }
    while (i < n) {
      const chunk = escapeHtml(tokens[i]);
      parts.push(chunk.trim() ? `<mark class="diff-token diff-token-${kind}">${chunk}</mark>` : chunk);
      i++;
    }
    return parts.join("");
  }

  function comparisonCellContent(label, value, other, side, status, alwaysLabel) {
    const highlighted = highlightComparison(value, other, side, status);
    if (label || alwaysLabel) {
      return `<strong>${escapeHtml(label)}:</strong> ${highlighted}`;
    }
    return highlighted;
  }

  function eventLinkHtml(ev) {
    if (!ev) return "";
    const rel = ev.release ? ` &middot; ${escapeHtml(ev.release)}` : "";
    return `<time datetime="${escapeHtml(ev.timestamp)}">${escapeHtml(ev.date)}</time>${rel} &middot; <a href="${escapeHtml(ev.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(ev.short_commit)}</a>`;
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
      const el = typeof document !== "undefined" ? document.querySelector("#items-strings") : null;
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

  function resolveStatPair(row, stringsMap) {
    const key = String(row.key || "");
    if (key === "base_item" || key === "set") {
      const oldVal = row.old_key
        ? resolveString(stringsMap, row.old_key, row.old_fallback || "")
        : String(row.old_fallback || "");
      const newVal = row.new_key
        ? resolveString(stringsMap, row.new_key, row.new_fallback || "")
        : String(row.new_fallback || "");
      return [oldVal, newVal];
    }
    if (key === "item_type") {
      const oldVal = row.old_type_code
        ? resolveString(stringsMap, `type.${String(row.old_type_code).toLowerCase()}`, row.old_fallback || "")
        : String(row.old_fallback || "");
      const newVal = row.new_type_code
        ? resolveString(stringsMap, `type.${String(row.new_type_code).toLowerCase()}`, row.new_fallback || "")
        : String(row.new_fallback || "");
      return [oldVal, newVal];
    }
    if (key === "runes") {
      const oldRunes = (row.old_codes && row.old_codes.length)
        ? row.old_codes.map((rc) => resolveString(stringsMap, `rune.full.${rc}`, rc))
        : (row.old_fallbacks || []);
      const newRunes = (row.new_codes && row.new_codes.length)
        ? row.new_codes.map((rc) => resolveString(stringsMap, `rune.full.${rc}`, rc))
        : (row.new_fallbacks || []);
      return [oldRunes.join(" + "), newRunes.join(" + ")];
    }
    if (key === "base_items") {
      const oldBases = (row.old_type_codes && row.old_type_codes.length)
        ? row.old_type_codes.map((tc) => resolveString(stringsMap, `type.${String(tc).toLowerCase()}`, tc))
        : (row.old_fallbacks || []);
      const newBases = (row.new_type_codes && row.new_type_codes.length)
        ? row.new_type_codes.map((tc) => resolveString(stringsMap, `type.${String(tc).toLowerCase()}`, tc))
        : (row.new_fallbacks || []);
      return [oldBases.join(", "), newBases.join(", ")];
    }
    return [String(row.old ?? ""), String(row.new ?? "")];
  }

  function resolvePropText(fxKey, partialKind, partnerKey, partnerFallback, partialCount, stringsMap) {
    if (!fxKey) return "";
    const text = resolveString(stringsMap, fxKey, "");
    if (!text) return "";
    if (partialKind === "partner") {
      const partnerName = resolveString(stringsMap, partnerKey, partnerFallback || partnerKey || "");
      const suffix = tUi("items.with_partner", "(With {partner})", { partner: partnerName });
      return `${text} ${suffix}`;
    }
    if (partialKind === "count" && partialCount) {
      const suffix = tUi("items.with_items", "(With {count} Items)", { count: partialCount });
      return `${text} ${suffix}`;
    }
    return text;
  }

  function resolveRunePropText(fxKey, slotGroup, slotFallback, stringsMap) {
    if (!fxKey) return "";
    const text = resolveString(stringsMap, fxKey, "");
    if (!text) return "";
    if (!slotGroup) return text;
    const slotLabel = resolveString(stringsMap, `slot.${slotGroup}`, slotFallback || slotGroup);
    return slotLabel ? `${slotLabel}: ${text}` : text;
  }

  function renderComparisonRowsHtml(statRows, stringsMap, alwaysLabel) {
    return (statRows || []).map((row) => {
      const lbl = alwaysLabel ? statLabel(row.key) : "";
      const [oldVal, newVal] = resolveStatPair(row, stringsMap);
      const oldCell = comparisonCellContent(lbl, oldVal, newVal, "old", row.status, false);
      const newCell = comparisonCellContent(lbl, newVal, oldVal, "new", row.status, false);
      return `<div class="sp-row"><span class="sp-cell is-${escapeHtml(row.status)}">${oldCell}</span><span class="sp-cell is-${escapeHtml(row.status)}">${newCell}</span></div>`;
    }).join("");
  }

  function renderPropertyRowsHtml(propRows, stringsMap, isRuneProps) {
    if (!propRows || !propRows.length) return "";
    return propRows.map((row) => {
      let oldVal = "";
      let newVal = "";
      if (isRuneProps) {
        oldVal = resolveRunePropText(row.old_fx_key, row.old_slot_group, row.old_slot_fallback, stringsMap);
        newVal = resolveRunePropText(row.new_fx_key, row.new_slot_group, row.new_slot_fallback, stringsMap);
      } else {
        oldVal = resolvePropText(
          row.old_fx_key,
          row.old_partial_kind,
          row.old_partner_key,
          row.old_partner_fallback,
          row.old_partial_count,
          stringsMap
        );
        newVal = resolvePropText(
          row.new_fx_key,
          row.new_partial_kind,
          row.new_partner_key,
          row.new_partner_fallback,
          row.new_partial_count,
          stringsMap
        );
      }
      const oldCell = highlightComparison(oldVal, newVal, "old", row.status);
      const newCell = highlightComparison(newVal, oldVal, "new", row.status);
      return `<div class="sp-row"><span class="sp-cell is-${escapeHtml(row.status)}">${oldCell}</span><span class="sp-cell is-${escapeHtml(row.status)}">${newCell}</span></div>`;
    }).join("");
  }

  function renderBaseStatsHtml(baseStats) {
    if (!baseStats || !baseStats.length) return "";
    const header = `<div class="sp-sep">${escapeHtml(tUi("common.base_stats", "Base Stats"))}</div>`;
    const rowsHtml = baseStats.map((row) => {
      const lbl = statLabel(row.key);
      const oldVal = String(row.old ?? "");
      const newVal = String(row.new ?? "");
      const oldCell = comparisonCellContent(lbl, oldVal, newVal, "old", row.status, false);
      const newCell = comparisonCellContent(lbl, newVal, oldVal, "new", row.status, false);
      return `<div class="sp-row"><span class="sp-cell is-${escapeHtml(row.status)}">${oldCell}</span><span class="sp-cell is-${escapeHtml(row.status)}">${newCell}</span></div>`;
    }).join("");
    return `${header}${rowsHtml}`;
  }

  function itemSummaryText(entry, stringsMap) {
    if (entry.family === "runeword") {
      const baseItemsList = (entry.base_type_codes && entry.base_type_codes.length)
        ? entry.base_type_codes.map((tc) => resolveString(stringsMap, `type.${String(tc).toLowerCase()}`, tc))
        : (entry.base_type_fallbacks || []);
      const baseItems = baseItemsList.join(", ") || tUi("items.unknown_base", "Unknown base");
      const runeNamesList = (entry.rune_codes && entry.rune_codes.length)
        ? entry.rune_codes.map((rc) => resolveString(stringsMap, `rune.full.${rc}`, rc))
        : (entry.rune_fallbacks || []);
      const runes = runeNamesList.join(" + ") || tUi("items.unknown_runes", "unknown runes");
      const socketCount = runeNamesList.length;
      const socketText = socketCount
        ? tUi("items.runeword_socket_prefix", "{count}-socket ", { count: socketCount })
        : "";
      return tUi("items.runeword_summary", "{runes} in {socket_text}{base_items}.", {
        runes,
        socket_text: socketText,
        base_items: baseItems,
      });
    }
    const itemType = entry.item_type_code
      ? resolveString(stringsMap, `type.${String(entry.item_type_code).toLowerCase()}`, entry.item_type_fallback || "Item")
      : (entry.item_type_fallback || "Item");
    const baseItem = entry.base_name_key
      ? resolveString(stringsMap, entry.base_name_key, entry.base_fallback || "Unknown base")
      : (entry.base_fallback || "Unknown base");
    return tUi("items.item_summary", "{item_type} based on {base_item}. Level requirement {level}.", {
      item_type: itemType,
      base_item: baseItem,
      level: entry.lvl_req || "0",
    });
  }

  function itemDropLabelText(entry) {
    const dropLevel = Number(entry.drop_level || 0);
    if (dropLevel <= 0) return "";
    const parts = [];
    if (entry.item_level) {
      parts.push(tUi("items.drop_item_level", "item {level}", { level: entry.item_level }));
    }
    if (entry.base_level) {
      parts.push(tUi("items.drop_base_level", "base {level}", { level: entry.base_level }));
    }
    const detail = parts.length ? ` (${parts.join(", ")})` : "";
    return `${dropLevel}+${detail}`;
  }

  function buildItemSearchText(entry, stringsMap, summary) {
    if (entry.family === "runeword") {
      const title = resolveString(stringsMap, entry.name_key, entry.fallback_name || "");
      const runes = (entry.rune_codes && entry.rune_codes.length)
        ? entry.rune_codes.map((rc) => resolveString(stringsMap, `rune.full.${rc}`, rc))
        : (entry.rune_fallbacks || []);
      const bases = (entry.base_type_codes && entry.base_type_codes.length)
        ? entry.base_type_codes.map((tc) => resolveString(stringsMap, `type.${String(tc).toLowerCase()}`, tc))
        : (entry.base_type_fallbacks || []);
      const props = (entry.comparison?.property_rows || [])
        .map((r) => (r.new_fx_key ? resolveString(stringsMap, r.new_fx_key, "") : ""))
        .filter(Boolean);
      return [title, ...runes, ...(entry.rune_codes || []), ...bases, ...props, summary].join(" ");
    }
    const title = resolveString(stringsMap, entry.name_key, entry.fallback_name || "");
    const baseItem = entry.base_name_key
      ? resolveString(stringsMap, entry.base_name_key, entry.base_fallback || "")
      : (entry.base_fallback || "");
    const itemType = entry.item_type_code
      ? resolveString(stringsMap, `type.${String(entry.item_type_code).toLowerCase()}`, entry.item_type_fallback || "")
      : (entry.item_type_fallback || "");
    const setName = entry.set_name_key
      ? resolveString(stringsMap, entry.set_name_key, entry.set_fallback || "")
      : (entry.set_fallback || "");
    const props = (entry.comparison?.property_rows || [])
      .map((r) => (r.new_fx_key ? resolveString(stringsMap, r.new_fx_key, "") : ""))
      .filter(Boolean);
    return [
      title,
      baseItem,
      itemType,
      setName,
      entry.set_id || "",
      String(entry.drop_level || ""),
      itemDropLabelText(entry),
      ...props,
    ].join(" ");
  }

  // ── Items Index Renderer ──────────────────────────────────────────────────

  function renderItemsIndex(rootEl, payload, stringsMap, filters, oldLabel, newLabel) {
    const familiesData = (payload && payload.families) || {};
    const runeIcons = (payload && payload.rune_icons) || {};
    const assetRoot = assetRootPath();
    const normQuery = normalizeText(filters.query);
    const activeGroup = normalizeText(filters.group || "all");
    const activeType = normalizeText(filters.type || "all");
    const activeDropLevel = Number(filters.dropLevel || 0);
    const activeFamilies = filters.families;

    const familyOrder = [
      ["unique", "items.family_heading.unique", "Unique Items"],
      ["set", "items.family_heading.set", "Set Items"],
      ["runeword", "items.family_heading.runeword", "Runeword Items"],
    ];

    let totalVisible = 0;
    const sectionBlocks = [];

    for (const [family, headingKey, headingFallback] of familyOrder) {
      if (activeFamilies.size > 0 && !activeFamilies.has(family)) continue;
      const entries = Array.isArray(familiesData[family]) ? familiesData[family] : [];
      if (!entries.length) continue;

      const visibleCards = [];
      for (const entry of entries) {
        const entryGroups = (entry.group_codes || []).map(normalizeText);
        const entryTypes = (entry.category_codes || []).map(normalizeText);
        const groupOk = activeGroup === "all" || entryGroups.includes(activeGroup);
        const typeOk = activeType === "all" || entryTypes.includes(activeType);
        const dropLevelOk = !activeDropLevel || Number(entry.drop_level || 0) >= activeDropLevel;
        if (!groupOk || !typeOk || !dropLevelOk) continue;

        const summary = itemSummaryText(entry, stringsMap);
        const searchText = buildItemSearchText(entry, stringsMap, summary);
        if (normQuery && !normalizeText(searchText).includes(normQuery)) continue;

        const title = resolveString(stringsMap, entry.name_key, entry.fallback_name || "");
        const dropLabel = itemDropLabelText(entry);
        const iconHtml = entry.icon_src
          ? `<img class="set-th-icon" src="${escapeHtml(assetRoot + entry.icon_src)}" alt="${escapeHtml(title)}" width="30" height="40" loading="lazy" decoding="async">`
          : "";

        let runesHtml = "";
        if (family === "runeword") {
          const rCodes = entry.rune_codes && entry.rune_codes.length ? entry.rune_codes : [];
          const rFallbacks = entry.rune_fallbacks || [];
          const chips = (rCodes.length ? rCodes : rFallbacks).map((item, idx) => {
            const code = rCodes.length ? item : "";
            const rName = code
              ? resolveString(stringsMap, `rune.full.${code}`, rFallbacks[idx] || code)
              : item;
            const rIcon = code ? (runeIcons[code] || "") : "";
            const imgHtml = rIcon
              ? `<img class="wiki-item-icon rune-chip-icon" src="${escapeHtml(assetRoot + rIcon)}" alt="${escapeHtml(rName)}" width="30" height="30" loading="lazy" decoding="async">`
              : "";
            return `<span class="rune-chip" style="min-width:44px" title="${escapeHtml(rName)}">${imgHtml}<span>${escapeHtml(rName || code)}</span></span>`;
          }).join("");
          if (chips) {
            runesHtml = `<div class="rune-sequence" style="margin-top:6px;justify-content:flex-start;flex-wrap:wrap;gap:4px">${chips}</div>`;
          }
        }

        const dropHtml = dropLabel
          ? `<span class="item-drop-level">${escapeHtml(tUi("items.drop_label", "Drop {label}", { label: dropLabel }))}</span>`
          : "";

        const comp = entry.comparison || {};
        const statsHtml = renderComparisonRowsHtml(comp.stat_rows, stringsMap, true);
        const baseStatsHtml = renderBaseStatsHtml(entry.base_stats);
        const propRows = comp.property_rows || [];
        const propsSectionHtml = propRows.length
          ? `<div class="sp-sep">${escapeHtml(tUi("common.properties", "Properties"))}</div>${renderPropertyRowsHtml(propRows, stringsMap, false)}`
          : "";

        visibleCards.push(
          `<div class="base-item-card item-index-card" style="padding:0;overflow:hidden" data-family="${escapeHtml(family)}" data-status="${escapeHtml(entry.status || "unchanged")}">`
          + `<div class="sp-head">${iconHtml}<div style="min-width:0;flex:1">`
          + `<span class="set-th-name" style="color:var(--q-${escapeHtml(entry.card_quality || family)})">${escapeHtml(title)}</span>`
          + `<span class="set-th-meta">${escapeHtml(summary)}</span>`
          + runesHtml
          + dropHtml
          + `</div></div>`
          + renderHistoryHtml(entry, newLabel)
          + `<div class="sp-sub"><span>${escapeHtml(oldLabel)}</span><span>${escapeHtml(newLabel)}</span></div>`
          + statsHtml
          + baseStatsHtml
          + propsSectionHtml
          + `</div>`
        );
      }

      if (!visibleCards.length) continue;
      totalVisible += visibleCards.length;
      const heading = escapeHtml(tUi(headingKey, headingFallback));
      sectionBlocks.push(
        `<section class="item-family-section" data-section-family="${escapeHtml(family)}" style="display:grid;gap:12px">`
        + `<div class="section-head"><h2>${heading}</h2></div>`
        + `<div class="family-items-grid">${visibleCards.join("")}</div>`
        + `</section>`
      );
    }

    if (!sectionBlocks.length) {
      rootEl.innerHTML = `<p class="muted">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
    } else {
      rootEl.innerHTML = sectionBlocks.join("");
    }
    return totalVisible;
  }

  // ── Sets Index Renderer ───────────────────────────────────────────────────

  function renderSetsIndex(rootEl, payload, stringsMap, query, oldLabel, newLabel) {
    const sets = Array.isArray(payload && payload.sets) ? payload.sets : [];
    const assetRoot = assetRootPath();
    const normQuery = normalizeText(query);

    const setBlocks = [];
    for (const setFam of sets) {
      const setName = resolveString(stringsMap, setFam.name_key, setFam.fallback_name || setFam.id || "");
      const members = Array.isArray(setFam.members) ? setFam.members : [];
      const memberNames = members.map((m) => resolveString(stringsMap, m.name_key, m.fallback_name || ""));
      const setSearchText = [
        setName,
        setFam.id || "",
        ...memberNames,
        ...members.map((m) => buildItemSearchText(m, stringsMap, "")),
      ].join(" ");
      if (normQuery && !normalizeText(setSearchText).includes(normQuery)) continue;

      const summary = tUi("sets.piece_summary", "A {count}-piece set.", {
        count: Number(setFam.member_count || members.length),
      });

      const cardsHtml = members.map((m) => {
        const mTitle = resolveString(stringsMap, m.name_key, m.fallback_name || "");
        const mSummary = itemSummaryText(m, stringsMap);
        const dropLabel = itemDropLabelText(m);
        const iconHtml = m.icon_src
          ? `<img class="set-th-icon" src="${escapeHtml(assetRoot + m.icon_src)}" alt="${escapeHtml(mTitle)}" width="30" height="40" loading="lazy" decoding="async" />`
          : "";
        const dropHtml = dropLabel
          ? `<span class="item-drop-level">${escapeHtml(tUi("items.drop_label", "Drop {label}", { label: dropLabel }))}</span>`
          : "";
        const comp = m.comparison || {};
        const statsHtml = renderComparisonRowsHtml(comp.stat_rows, stringsMap, true);
        const baseStatsHtml = renderBaseStatsHtml(m.base_stats);
        const propRows = comp.property_rows || [];
        const propsSectionHtml = propRows.length
          ? `<div class="sp-sep">${escapeHtml(tUi("common.properties", "Properties"))}</div>${renderPropertyRowsHtml(propRows, stringsMap, false)}`
          : "";

        return (
          `<div id="${escapeHtml(m.set_anchor || "")}" class="base-item-card item-index-card">`
          + `<div class="sp-head">${iconHtml}<div style="min-width:0;flex:1">`
          + `<span class="set-th-name">${escapeHtml(mTitle)}</span>`
          + `<span class="set-th-meta">${escapeHtml(mSummary)}</span>`
          + dropHtml
          + `</div></div>`
          + renderHistoryHtml(m, newLabel)
          + `<div class="sp-sub"><span>${escapeHtml(oldLabel)}</span><span>${escapeHtml(newLabel)}</span></div>`
          + statsHtml
          + baseStatsHtml
          + propsSectionHtml
          + `</div>`
        );
      }).join("");

      const bonuses = Array.isArray(setFam.set_bonuses) ? setFam.set_bonuses : [];
      let bonusesHtml = "";
      if (bonuses.length) {
        const bonusRows = bonuses.map((b) => {
          if (b.is_separator) {
            const sepText = b.is_full_set
              ? tUi("sets.full_set", "Full Set")
              : tUi("sets.n_pieces", "{count} Pieces", { count: b.bonus_count });
            return `<tr class="set-sep-row"><td colspan="2">${escapeHtml(sepText)}</td></tr>`;
          }
          const oVal = b.old_fx_key ? resolveString(stringsMap, b.old_fx_key, "") : "";
          const nVal = b.new_fx_key ? resolveString(stringsMap, b.new_fx_key, "") : "";
          return (
            `<tr>`
            + `<td class="set-cell is-${escapeHtml(b.status)}">${highlightComparison(oVal, nVal, "old", b.status)}</td>`
            + `<td class="set-cell is-${escapeHtml(b.status)}">${highlightComparison(nVal, oVal, "new", b.status)}</td>`
            + `</tr>`
          );
        }).join("");
        bonusesHtml = (
          `<div class="set-bonuses">`
          + `<span class="set-bonuses-label">${escapeHtml(tUi("sets.bonuses", "Set Bonuses"))}</span>`
          + `<div class="table-wrap"><table class="set-bonus-table">`
          + `<thead><tr><th>${escapeHtml(oldLabel)}</th><th>${escapeHtml(newLabel)}</th></tr></thead>`
          + `<tbody>${bonusRows}</tbody>`
          + `</table></div></div>`
        );
      }

      setBlocks.push(
        `<div id="${escapeHtml(setFam.anchor || "")}" class="set-block" data-status="${escapeHtml(setFam.status || "unchanged")}">`
        + `<div class="set-header">`
        + `<h2 class="set-name">${escapeHtml(setName)}</h2>`
        + `<p class="set-summary muted">${escapeHtml(summary)}</p>`
        + `</div>`
        + `<div class="family-items-grid">${cardsHtml}</div>`
        + bonusesHtml
        + `</div>`
      );
    }

    if (!setBlocks.length) {
      rootEl.innerHTML = `<p class="muted">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
    } else {
      rootEl.innerHTML = setBlocks.join("");
    }
    return setBlocks.length;
  }

  // ── Runewords Index Renderer ──────────────────────────────────────────────

  function renderRunewordsIndex(rootEl, payload, stringsMap, filters, oldLabel, newLabel) {
    const runewords = Array.isArray(payload && payload.runewords) ? payload.runewords : [];
    const runeIcons = (payload && payload.rune_icons) || {};
    const assetRoot = assetRootPath();
    const normQuery = normalizeText(filters.query);
    const normPrefix = normalizeText(filters.prefix);
    const activeBase = normalizeText(filters.base || "all");
    const selectedRunes = filters.selectedRunes || new Set();
    const hasSelectedRunes = selectedRunes.size > 0;

    const cards = [];
    for (const rw of runewords) {
      const title = resolveString(stringsMap, rw.name_key, rw.fallback_name || "");
      const prefixOk = !normPrefix || normalizeText(title).startsWith(normPrefix);
      if (!prefixOk) continue;

      const baseFilterCodes = (rw.base_filter_codes || []).map(normalizeText);
      const baseOk = activeBase === "all" || baseFilterCodes.includes(activeBase);
      if (!baseOk) continue;

      const rwRuneCodes = (rw.rune_codes || []).map(normalizeText);
      const runeOk = !hasSelectedRunes || rwRuneCodes.every((rc) => selectedRunes.has(rc));
      if (!runeOk) continue;

      const searchText = buildItemSearchText(rw, stringsMap, "");
      if (normQuery && !normalizeText(searchText).includes(normQuery)) continue;

      const baseList = (rw.base_type_codes && rw.base_type_codes.length)
        ? rw.base_type_codes.map((tc) => resolveString(stringsMap, `type.${String(tc).toLowerCase()}`, tc))
        : (rw.base_type_fallbacks || []);

      const rCodes = rw.rune_codes && rw.rune_codes.length ? rw.rune_codes : [];
      const rFallbacks = rw.rune_fallbacks || [];
      const chipsHtml = (rCodes.length ? rCodes : rFallbacks).map((item, idx) => {
        const code = rCodes.length ? item : "";
        const rName = code
          ? resolveString(stringsMap, `rune.full.${code}`, rFallbacks[idx] || code)
          : item;
        const rIcon = code ? (runeIcons[code] || "") : "";
        const imgHtml = rIcon
          ? `<img class="wiki-item-icon rune-chip-icon" src="${escapeHtml(assetRoot + rIcon)}" alt="${escapeHtml(rName)}" width="30" height="30" loading="lazy" decoding="async" />`
          : "";
        return `<span class="rune-chip" style="min-width:44px" title="${escapeHtml(rName)}">${imgHtml}<span>${escapeHtml(rName)}</span></span>`;
      }).join("");
      const runeSeqHtml = chipsHtml
        ? `<div class="rune-sequence" style="margin-top:6px;justify-content:flex-start;flex-wrap:wrap;gap:4px">${chipsHtml}</div>`
        : "";

      const comp = rw.comparison || {};
      const statsHtml = renderComparisonRowsHtml(comp.stat_rows, stringsMap, true);
      const propRows = comp.property_rows || [];
      const propsHtml = propRows.length
        ? `<div class="sp-sep">${escapeHtml(tUi("common.properties", "Properties"))}</div>${renderPropertyRowsHtml(propRows, stringsMap, false)}`
        : "";
      const runePropRows = comp.rune_property_rows || [];
      const runePropsHtml = runePropRows.length
        ? `<div class="sp-sep">${escapeHtml(tUi("runewords.properties_from_runes", "Properties from Runes"))}</div>${renderPropertyRowsHtml(runePropRows, stringsMap, true)}`
        : "";

      cards.push(
        `<div class="base-item-card" style="padding:0;overflow:hidden;display:block;text-decoration:none;color:inherit" data-runeword-card data-status="${escapeHtml(rw.status || "unchanged")}">`
        + `<div class="sp-head"><div style="min-width:0;flex:1">`
        + `<span class="set-th-name" style="color:var(--q-runeword)">${escapeHtml(title)}</span>`
        + `<span class="set-th-meta">${escapeHtml(baseList.join(", "))}</span>`
        + runeSeqHtml
        + `</div></div>`
        + renderHistoryHtml(rw, newLabel)
        + `<div class="sp-sub"><span>${escapeHtml(oldLabel)}</span><span>${escapeHtml(newLabel)}</span></div>`
        + statsHtml
        + propsHtml
        + runePropsHtml
        + `</div>`
      );
    }

    rootEl.innerHTML = cards.join("");
    return cards.length;
  }

  // ── Initialization ────────────────────────────────────────────────────────

  async function initItems() {
    if (typeof document === "undefined") return;
    const itemsRoot = document.querySelector("#items-root");
    const setsRoot = document.querySelector("#sets-root");
    const rwRoot = document.querySelector("#runewords-root");
    const activeRoot = itemsRoot || setsRoot || rwRoot;
    if (!activeRoot) return;

    const oldLabel = (activeRoot.dataset && activeRoot.dataset.oldLabel) || "Retail";
    const newLabel = (activeRoot.dataset && activeRoot.dataset.newLabel) || "BKDiablo";
    const stringsRoot = (activeRoot.dataset && activeRoot.dataset.itemsStringsRoot) || "";
    const dataUrl = itemsRoot
      ? (itemsRoot.dataset && itemsRoot.dataset.itemsUrl)
      : setsRoot
        ? (setsRoot.dataset && setsRoot.dataset.setsUrl)
        : (rwRoot.dataset && rwRoot.dataset.runewordsUrl);
    if (!dataUrl || typeof fetch !== "function") return;

    const loadLocaleStrings = createStringsLoader(stringsRoot);
    let payload = null;
    try {
      const resp = await fetch(dataUrl);
      if (!resp || !resp.ok) throw new Error(`HTTP ${resp ? resp.status : "error"}`);
      payload = await resp.json();
    } catch {
      return;
    }

    let currentStrings = await loadLocaleStrings(activeLocaleCode());
    let renderToken = 0;

    const params = typeof window !== "undefined"
      ? new URLSearchParams(window.location.search || "")
      : new URLSearchParams();
    const initialQuery = params.get("q") || "";

    function syncInitialSearch(input) {
      if (!input || !initialQuery) return;
      input.value = initialQuery;
      const mast = document.querySelector("#mast-search-input");
      if (mast) mast.value = initialQuery;
    }

    let applyRender = () => {};

    if (itemsRoot) {
      const searchInput = document.querySelector("#items-search");
      const familyCheckboxes = Array.from(document.querySelectorAll("input[data-filter-family]"));
      const groupSelect = document.querySelector("#item-group-filter");
      const typeSelect = document.querySelector("#item-type-filter");
      const dropLevelSelect = document.querySelector("#item-drop-level-filter");
      const resultCount = document.querySelector("#item-result-count");
      syncInitialSearch(searchInput);

      const getActiveFamilies = () => {
        const checked = familyCheckboxes.filter((cb) => cb.checked).map((cb) => cb.dataset.filterFamily);
        return checked.length === 0 || checked.length === familyCheckboxes.length
          ? new Set()
          : new Set(checked);
      };

      applyRender = () => {
        const visible = renderItemsIndex(
          itemsRoot,
          payload,
          currentStrings,
          {
            query: searchInput ? searchInput.value : "",
            group: groupSelect ? groupSelect.value : "all",
            type: typeSelect ? typeSelect.value : "all",
            dropLevel: Number(dropLevelSelect ? dropLevelSelect.value : 0),
            families: getActiveFamilies(),
          },
          oldLabel,
          newLabel
        );
        if (resultCount) resultCount.textContent = String(visible);
      };

      if (searchInput) searchInput.addEventListener("input", applyRender);
      familyCheckboxes.forEach((cb) => cb.addEventListener("change", applyRender));
      if (groupSelect) {
        groupSelect.addEventListener("change", () => {
          const activeGroup = groupSelect.value || "all";
          if (typeSelect && activeGroup !== "all") {
            const currentType = typeSelect.value;
            const allowed = Array.from(typeSelect.options || []).some((option) => {
              const optgroupKey = option.parentElement?.dataset?.groupCode || option.parentElement?.label;
              return option.value === currentType
                && option.parentElement
                && option.parentElement.tagName === "OPTGROUP"
                && normalizeText(optgroupKey) === normalizeText(activeGroup);
            });
            if (!allowed && currentType !== "all") {
              typeSelect.value = "all";
            }
          }
          applyRender();
        });
      }
      if (typeSelect) typeSelect.addEventListener("change", applyRender);
      if (dropLevelSelect) dropLevelSelect.addEventListener("change", applyRender);
    } else if (setsRoot) {
      const searchInput = document.querySelector("#sets-search");
      syncInitialSearch(searchInput);
      applyRender = () => {
        renderSetsIndex(setsRoot, payload, currentStrings, searchInput ? searchInput.value : "", oldLabel, newLabel);
      };
      if (searchInput) searchInput.addEventListener("input", applyRender);
    } else if (rwRoot) {
      const searchInput = document.querySelector("#runewords-search");
      const prefixInput = document.querySelector("#runeword-prefix-filter");
      const baseSelect = document.querySelector("#runeword-base-filter");
      const runeButtons = Array.from(document.querySelectorAll("[data-rune-option]"));
      const resultCount = document.querySelector("#runeword-result-count");
      const selectedCount = document.querySelector("#runeword-selected-count");
      const clearRunesButton = document.querySelector("#runeword-clear-runes");
      const emptyMessage = document.querySelector("#runewords-empty-message");
      syncInitialSearch(searchInput);

      const selectedRuneCodes = new Set();
      const rawRunesParam = (params.get("runes") || "").split(",").map(normalizeText).filter(Boolean);
      const unmatchedInitialRunes = new Set(rawRunesParam);

      function setRuneSelected(button, selected) {
        const code = normalizeText(button.dataset.runeCode || "");
        if (!code) return;
        if (selected) selectedRuneCodes.add(code);
        else selectedRuneCodes.delete(code);
        button.classList.toggle("is-selected", selected);
        button.setAttribute("aria-pressed", selected ? "true" : "false");
      }

      function applyInitialRuneQueries() {
        if (!unmatchedInitialRunes.size) return;
        Array.from(unmatchedInitialRunes).forEach((query) => {
          const button = runeButtons.find((candidate) => {
            const code = normalizeText(candidate.dataset.runeCode || "");
            const shortName = code ? normalizeText(resolveString(currentStrings, `rune.short.${code}`, "")) : "";
            const fullName = code ? normalizeText(resolveString(currentStrings, `rune.full.${code}`, "")) : "";
            const terms = normalizeText(candidate.dataset.runeTerms || "").split("|").filter(Boolean);
            return code === query || shortName === query || fullName === query || terms.includes(query);
          });
          if (button) {
            setRuneSelected(button, true);
            unmatchedInitialRunes.delete(query);
          }
        });
      }

      applyInitialRuneQueries();

      applyRender = () => {
        applyInitialRuneQueries();
        const query = searchInput ? searchInput.value : "";
        const prefix = prefixInput ? prefixInput.value : "";
        const activeBase = baseSelect ? baseSelect.value : "all";
        const visible = renderRunewordsIndex(
          rwRoot,
          payload,
          currentStrings,
          { query, prefix, base: activeBase, selectedRunes: selectedRuneCodes },
          oldLabel,
          newLabel
        );
        if (resultCount) resultCount.textContent = String(visible);
        if (selectedCount) selectedCount.textContent = String(selectedRuneCodes.size);
        if (clearRunesButton) clearRunesButton.disabled = selectedRuneCodes.size === 0;
        if (emptyMessage) {
          emptyMessage.hidden = visible > 0 || (!normalizeText(query) && !normalizeText(prefix) && activeBase === "all" && selectedRuneCodes.size === 0);
        }
      };

      [searchInput, prefixInput, baseSelect].filter(Boolean).forEach((ctrl) => {
        ctrl.addEventListener("input", applyRender);
        ctrl.addEventListener("change", applyRender);
      });
      runeButtons.forEach((button) => {
        button.addEventListener("click", () => {
          const code = normalizeText(button.dataset.runeCode || "");
          setRuneSelected(button, !selectedRuneCodes.has(code));
          applyRender();
        });
      });
      if (clearRunesButton) {
        clearRunesButton.addEventListener("click", () => {
          runeButtons.forEach((button) => setRuneSelected(button, false));
          applyRender();
        });
      }
    }

    applyRender();

    if (typeof document.addEventListener === "function") {
      document.addEventListener("wiki:localechange", async (event) => {
        const nextLocale = (event && event.detail && event.detail.locale) || activeLocaleCode();
        const myToken = ++renderToken;
        const nextStrings = await loadLocaleStrings(nextLocale);
        if (myToken !== renderToken) return;
        currentStrings = nextStrings;
        applyRender();
      });
    }
  }

  if (typeof window !== "undefined") {
    window.WikiItems = {
      initItems,
      renderItemsIndex,
      renderSetsIndex,
      renderRunewordsIndex,
      highlightComparison,
      renderHistoryHtml,
    };
  }

  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", initItems);
    } else {
      initItems();
    }
  }
})();

/* Client-side Presentation renderer for Base Items: consumes locale-neutral
   data/bases.json + per-locale string maps + WikiI18n. */
(() => {
  const STAT_LABELS = {
    defense: ["stat.defense", "Def"],
    one_hand_damage: ["stat.one_hand_damage", "One-Hand Damage"],
    two_hand_damage: ["stat.two_hand_damage", "Two-Hand Damage"],
    throw_damage: ["stat.throw_damage", "Throw Damage"],
    smite_damage: ["stat.smite_damage", "Smite Damage"],
    kick_damage: ["stat.kick_damage", "Kick Damage"],
    level: ["stat.base_level", "Base Lvl"],
    level_req: ["stat.level_req", "Level Requirement"],
    str_req: ["stat.str_req", "Str"],
    dex_req: ["stat.dex_req", "Dex"],
    max_sockets: ["stat.max_sockets", "Max Sockets"],
    block: ["stat.block", "Block"],
    speed: ["stat.speed", "WSM"],
    inherent: ["stat.inherent", "Inherent"],
    auto_prefix: ["stat.auto_prefix", "Auto Prefix"],
    superior_bonuses: ["stat.superior_bonuses", "Superior Bonuses"],
  };

  const DEFAULT_AFFIX_TITLE =
    "Used when determining which random prefixes and suffixes this base can roll. "
    + "Does not grant skill levels, spell damage, or Magic Find, and does not improve runeword stats.";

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

  function socketsLabel(count) {
    if (!count) return "";
    if (count === 1) {
      return tUi("bases.sockets_exact_singular", "{count} socket", { count });
    }
    return tUi("bases.sockets_exact_plural", "{count} sockets", { count });
  }

  function readInlineStrings() {
    try {
      const el = typeof document !== "undefined" ? document.querySelector("#bases-strings") : null;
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

  function memberRollTexts(member, stringsMap) {
    const keys = [
      ...(member.inherent_fx_keys || []),
      ...(member.auto_prefix_fx_keys || []),
      ...(member.quality_bonus_fx_keys || []),
    ];
    return keys
      .map((fxKey) => resolveString(stringsMap, fxKey, ""))
      .filter(Boolean);
  }

  function visibleTypeLabels(member, stringsMap) {
    const labels = [];
    const seen = new Set();
    for (const code of (member.visible_type_codes || [])) {
      const label = resolveString(stringsMap, `type.${String(code).toLowerCase()}`, code);
      const lower = label.toLowerCase();
      if (label && !seen.has(lower)) {
        seen.add(lower);
        labels.push(label);
      }
    }
    return labels;
  }

  function renderMemberCard(member, stringsMap, assetRoot, oldLabel, newLabel) {
    const name = resolveString(stringsMap, member.name_key, member.fallback_name || member.code);
    const tierKey = String(member.tier_key || "normal").toLowerCase();
    const tierLabel = resolveString(stringsMap, `tier.${tierKey}`, tierKey);
    const typeLabel = member.type_code
      ? resolveString(stringsMap, `type.${String(member.type_code).toLowerCase()}`, member.type_code)
      : "";
    const sockText = socketsLabel(member.sockets);
    const typeLine = typeLabel + (sockText ? ` - ${sockText}` : "");
    const lootLabel = resolveString(
      stringsMap,
      `loot.${member.loot_category_key || "other"}`,
      member.loot_category_key || "Other"
    );
    const typeCategories = visibleTypeLabels(member, stringsMap);
    const categoryLine = tUi("bases.category_line", "Category: {category}", { category: lootLabel });
    const runewordLine = tUi("bases.runeword_classes_line", "Runeword classes: {classes}", {
      classes: typeCategories.join(", "),
    });

    const tagsHtml = [
      `<span class="badge badge-${escapeHtml(tierKey)}">${escapeHtml(tierLabel)}</span>`,
    ];
    if (member.class_restriction_code) {
      const clsLabel = resolveString(stringsMap, `class.${member.class_restriction_code}`, member.class_restriction_code);
      tagsHtml.push(`<span class="base-tag">${escapeHtml(tUi("bases.class_only", "{cls} only", { cls: clsLabel }))}</span>`);
    }
    if (member.two_handed_only) {
      tagsHtml.push(`<span class="base-tag">${escapeHtml(tUi("bases.two_handed_tag", "Two Handed"))}</span>`);
    }
    if (member.staffmod_class_code) {
      const clsLabel = resolveString(stringsMap, `class.${member.staffmod_class_code}`, member.staffmod_class_code);
      tagsHtml.push(`<span class="base-tag">${escapeHtml(tUi("bases.class_skills", "{cls} skills", { cls: clsLabel }))}</span>`);
    }
    if (member.magic_level) {
      const bonusTitle = tUi("bases.affix_level_bonus_title", DEFAULT_AFFIX_TITLE);
      const bonusText = tUi("bases.affix_level_bonus", "Affix level bonus: +{level}", { level: member.magic_level });
      tagsHtml.push(`<span class="base-tag" title="${escapeHtml(bonusTitle)}">${escapeHtml(bonusText)}</span>`);
    }

    const iconHtml = member.icon_src
      ? `<img class="set-th-icon" src="${escapeHtml(assetRoot + member.icon_src)}" alt="${escapeHtml(name)}" width="30" height="40" loading="lazy" decoding="async" />`
      : "";

    const comp = member.comparison || { stat_rows: [], property_rows: [] };
    const statRowsHtml = (comp.stat_rows || []).map((row) => {
      const lbl = statLabel(row.key);
      const oldCell = comparisonCellContent(lbl, row.old ?? "", row.new ?? "", "old", row.status, true);
      const newCell = comparisonCellContent(lbl, row.new ?? "", row.old ?? "", "new", row.status, true);
      return `<div class="sp-row"><span class="sp-cell is-${escapeHtml(row.status)}">${oldCell}</span><span class="sp-cell is-${escapeHtml(row.status)}">${newCell}</span></div>`;
    }).join("");

    const propRows = comp.property_rows || [];
    let propSectionHtml = "";
    if (propRows.length) {
      const sepTitle = escapeHtml(tUi("common.properties", "Properties"));
      const propHtml = propRows.map((row) => {
        const lbl = row.show_label ? statLabel(row.key) : "";
        const oldVal = row.old_fx_key ? resolveString(stringsMap, row.old_fx_key, "") : "";
        const newVal = row.new_fx_key ? resolveString(stringsMap, row.new_fx_key, "") : "";
        const oldCell = comparisonCellContent(lbl, oldVal, newVal, "old", row.status, false);
        const newCell = comparisonCellContent(lbl, newVal, oldVal, "new", row.status, false);
        return `<div class="sp-row"><span class="sp-cell is-${escapeHtml(row.status)}">${oldCell}</span><span class="sp-cell is-${escapeHtml(row.status)}">${newCell}</span></div>`;
      }).join("");
      propSectionHtml = `<div class="sp-sep">${sepTitle}</div>${propHtml}`;
    }

    return (
      `<div class="base-item-card tier-${escapeHtml(tierKey)}">`
      + `<div class="sp-head">${iconHtml}<div style="min-width:0;flex:1">`
      + `<span class="set-th-name">${escapeHtml(name)}</span>`
      + `<span class="set-th-meta">${escapeHtml(typeLine)}</span>`
      + `<p class="set-th-meta">${escapeHtml(categoryLine)}<br>${escapeHtml(runewordLine)}</p>`
      + `<div class="base-tag-list">${tagsHtml.join("")}</div>`
      + `</div></div>`
      + renderHistoryHtml(member, newLabel)
      + `<div class="sp-sub"><span>${escapeHtml(oldLabel)}</span><span>${escapeHtml(newLabel)}</span></div>`
      + statRowsHtml
      + propSectionHtml
      + `</div>`
    );
  }

  function buildFamilySummary(family, memberNames, groupLabel, classTags) {
    const tiers = memberNames.join(" / ");
    const details = [groupLabel];
    if (classTags.length) {
      details.push(classTags.join(", "));
    }
    const maxS = Number(family.max_sockets || 0);
    details.push(`up to ${maxS} socket${maxS === 1 ? "" : "s"}`);
    const fastest = Number(family.fastest_speed || 0);
    if (fastest < 0) {
      details.push(`fastest speed ${fastest}`);
    }
    return `${tiers}. ${details.join("; ")}.`;
  }

  function renderBases(rootEl, payload, stringsMap, filters, oldLabel, newLabel) {
    const families = Array.isArray(payload && payload.families) ? payload.families : [];
    const assetRoot = assetRootPath();
    const normQuery = normalizeText(filters.query);
    const activeGroup = filters.group || "all";
    const normActiveGroup = normalizeText(activeGroup);
    const activeCategory = filters.category || "all";
    const normActiveCategory = normalizeText(activeCategory);
    const activeLoot = filters.loot || "all";
    const normActiveLoot = normalizeText(activeLoot);
    const activeClass = filters.cls || "all";
    const normActiveClass = normalizeText(activeClass);
    const activeTier = filters.tier || "all";
    const normActiveTier = normalizeText(activeTier);
    const activeSpeed = filters.speed || "all";
    const normActiveSpeed = normalizeText(activeSpeed);
    const minSockets = Number(filters.minSockets || 0);
    const normRollQuery = normalizeText(filters.roll);
    const twoHandedOnly = Boolean(filters.twoHandedOnly);
    const includedTypes = filters.includedTypes || [];
    const excludedTypes = filters.excludedTypes || [];

    const familyHtmlBlocks = [];
    for (const family of families) {
      const members = Array.isArray(family.members) ? family.members : [];
      const groupKey = String(family.group_key || "");
      const groupLabel = resolveString(stringsMap, `group.${groupKey}`, groupKey);
      const classCodes = Array.isArray(family.class_codes) ? family.class_codes : [];
      const classTags = classCodes
        .map((c) => resolveString(stringsMap, `class.${c}`, c))
        .sort((a, b) => a.localeCompare(b));

      const groupOk = activeGroup === "all"
        || normalizeText(groupKey) === normActiveGroup
        || normalizeText(groupLabel) === normActiveGroup;
      if (!groupOk) continue;

      const classOk = activeClass === "all"
        || classCodes.some((c) => normalizeText(c) === normActiveClass)
        || classTags.some((tag) => normalizeText(tag) === normActiveClass);
      if (!classOk) continue;

      const memberNames = members.map((m) => resolveString(stringsMap, m.name_key, m.fallback_name || m.code));
      const familySearchText = [groupLabel, ...classTags, ...memberNames].join(" ");
      const familySearchOk = !normQuery || normalizeText(familySearchText).includes(normQuery);

      const visibleMembers = [];
      for (const member of members) {
        const codes = Array.isArray(member.type_codes) ? member.type_codes : [];
        const rulesOk = (!includedTypes.length || includedTypes.some((code) => codes.includes(code)))
          && !excludedTypes.some((code) => codes.includes(code));
        if (!rulesOk) continue;

        const lootKey = String(member.loot_category_key || "other");
        const lootLabel = resolveString(stringsMap, `loot.${lootKey}`, lootKey);
        const lootOk = activeLoot === "all"
          || normalizeText(lootKey) === normActiveLoot
          || normalizeText(lootLabel) === normActiveLoot;
        if (!lootOk) continue;

        const typeLabels = visibleTypeLabels(member, stringsMap);
        const categoryOk = activeCategory === "all"
          || codes.some((c) => normalizeText(c) === normActiveCategory)
          || typeLabels.some((lbl) => normalizeText(lbl) === normActiveCategory);
        if (!categoryOk) continue;

        const tierKey = String(member.tier_key || "normal");
        const tierLabel = resolveString(stringsMap, `tier.${tierKey}`, tierKey);
        const tierOk = activeTier === "all"
          || normalizeText(tierKey) === normActiveTier
          || normalizeText(tierLabel) === normActiveTier;
        if (!tierOk) continue;

        const speedStr = member.is_weapon ? String(member.speed ?? "") : "";
        const speedOk = activeSpeed === "all" || normalizeText(speedStr) === normActiveSpeed;
        if (!speedOk) continue;

        if (minSockets && Number(member.sockets || 0) < minSockets) continue;
        if (twoHandedOnly && !member.two_handed_only) continue;

        const rollTexts = memberRollTexts(member, stringsMap);
        const rollSearch = rollTexts.join(" ");
        if (normRollQuery && !normalizeText(rollSearch).includes(normRollQuery)) continue;

        const mName = resolveString(stringsMap, member.name_key, member.fallback_name || member.code);
        const mType = member.type_code
          ? resolveString(stringsMap, `type.${String(member.type_code).toLowerCase()}`, member.type_code)
          : "";
        const mClassRes = member.class_restriction_code
          ? resolveString(stringsMap, `class.${member.class_restriction_code}`, member.class_restriction_code)
          : "";
        const mStaffmod = member.staffmod_class_code
          ? resolveString(stringsMap, `class.${member.staffmod_class_code}`, member.staffmod_class_code)
          : "";
        const memberSearch = [
          mName,
          member.code,
          mType,
          ...typeLabels,
          tierLabel,
          tierKey,
          mClassRes,
          mStaffmod,
          member.two_handed_only ? tUi("bases.two_handed_tag", "Two Handed") : "",
          String(member.level ?? ""),
          String(member.level_req ?? ""),
          String(member.sockets ?? ""),
          String(member.speed ?? ""),
          rollSearch,
        ].join(" ");
        const searchOk = !normQuery || familySearchOk || normalizeText(memberSearch).includes(normQuery);
        if (!searchOk) continue;

        visibleMembers.push(member);
      }

      if (!visibleMembers.length) continue;

      const familyName = resolveString(stringsMap, family.name_key, family.fallback_name || family.head_code);
      const summary = buildFamilySummary(family, memberNames, groupLabel, classTags);
      const cardsHtml = visibleMembers
        .map((m) => renderMemberCard(m, stringsMap, assetRoot, oldLabel, newLabel))
        .join("");

      familyHtmlBlocks.push(
        `<div class="family-container">`
        + `<div class="family-header-bar">`
        + `<h2>${escapeHtml(familyName)}</h2>`
        + `<p class="muted">${escapeHtml(summary)}</p>`
        + `</div>`
        + `<div class="family-items-grid">${cardsHtml}</div>`
        + `</div>`
      );
    }

    if (!familyHtmlBlocks.length) {
      rootEl.innerHTML = `<p class="muted">${escapeHtml(tUi("search.no_matching_entries", "No matching entries."))}</p>`;
    } else {
      rootEl.innerHTML = familyHtmlBlocks.join("");
    }
    return familyHtmlBlocks.length;
  }

  function queryValue(params, names) {
    for (const name of names) {
      const value = params.get(name);
      if (value) return value;
    }
    return "";
  }

  function setSelectValue(select, value) {
    if (!select || !value) return;
    const normalizedValue = normalizeText(value);
    const option = Array.from(select.options || []).find((candidate) => (
      normalizeText(candidate.value) === normalizedValue
      || normalizeText(candidate.textContent || "") === normalizedValue
    ));
    if (option) {
      select.value = option.value;
    }
  }

  async function initBases() {
    if (typeof document === "undefined") return;
    const rootEl = document.querySelector("#bases-root");
    if (!rootEl) return;

    const searchInput = document.querySelector("#bases-search");
    const groupSelect = document.querySelector("#base-group-filter");
    const categorySelect = document.querySelector("#base-category-filter");
    const lootSelect = document.querySelector("#base-loot-filter");
    const classSelect = document.querySelector("#base-class-filter");
    const tierSelect = document.querySelector("#base-tier-filter");
    const speedSelect = document.querySelector("#base-speed-filter");
    const minSocketsSelect = document.querySelector("#base-min-sockets-filter");
    const rollInput = document.querySelector("#base-roll-filter");
    const twoHandedCheckbox = document.querySelector("#base-two-handed-filter");
    const resultCount = document.querySelector("#base-result-count");
    const runewordNotice = document.querySelector("#base-runeword-notice");

    const params = typeof window !== "undefined"
      ? new URLSearchParams(window.location.search || "")
      : new URLSearchParams();
    const includedTypes = (params.get("types") || "").split("|").filter(Boolean);
    const excludedTypes = (params.get("exclude") || "").split("|").filter(Boolean);
    if (runewordNotice) {
      runewordNotice.hidden = !includedTypes.length;
    }

    setSelectValue(groupSelect, queryValue(params, ["group", "baseGroup"]));
    setSelectValue(lootSelect, queryValue(params, ["loot", "lootCategory"]));
    setSelectValue(categorySelect, queryValue(params, ["category", "baseCategory"]));
    setSelectValue(classSelect, queryValue(params, ["class", "baseClass"]));
    setSelectValue(tierSelect, queryValue(params, ["tier"]));
    setSelectValue(speedSelect, queryValue(params, ["speed"]));
    setSelectValue(minSocketsSelect, queryValue(params, ["minSockets", "sockets"]));
    if (searchInput) {
      searchInput.value = queryValue(params, ["q", "search"]);
      const mastSearch = document.querySelector("#mast-search-input");
      if (mastSearch && searchInput.value) {
        mastSearch.value = searchInput.value;
      }
    }
    if (rollInput) {
      rollInput.value = queryValue(params, ["roll"]);
    }
    if (twoHandedCheckbox) {
      twoHandedCheckbox.checked = queryValue(params, ["twoHanded"]) === "1";
    }

    const oldLabel = (rootEl.dataset && rootEl.dataset.oldLabel) || "Retail";
    const newLabel = (rootEl.dataset && rootEl.dataset.newLabel) || "BKDiablo";
    const dataUrl = (rootEl.dataset && rootEl.dataset.basesUrl) || "";
    const stringsRoot = (rootEl.dataset && rootEl.dataset.basesStringsRoot) || "";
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

    function currentFilters() {
      return {
        query: searchInput ? searchInput.value : "",
        group: groupSelect ? groupSelect.value : "all",
        category: categorySelect ? categorySelect.value : "all",
        loot: lootSelect ? lootSelect.value : "all",
        cls: classSelect ? classSelect.value : "all",
        tier: tierSelect ? tierSelect.value : "all",
        speed: speedSelect ? speedSelect.value : "all",
        minSockets: Number(minSocketsSelect ? minSocketsSelect.value : 0),
        roll: rollInput ? rollInput.value : "",
        twoHandedOnly: Boolean(twoHandedCheckbox && twoHandedCheckbox.checked),
        includedTypes,
        excludedTypes,
      };
    }

    function applyRender() {
      const visible = renderBases(rootEl, payload, currentStrings, currentFilters(), oldLabel, newLabel);
      if (resultCount) {
        resultCount.textContent = String(visible);
      }
    }

    applyRender();

    [searchInput, groupSelect, categorySelect, lootSelect, classSelect, tierSelect, speedSelect, minSocketsSelect, rollInput, twoHandedCheckbox]
      .filter(Boolean)
      .forEach((control) => {
        control.addEventListener("input", applyRender);
        control.addEventListener("change", applyRender);
      });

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
    window.WikiBases = {
      initBases,
      renderBases,
      renderHistoryHtml,
      highlightComparison,
    };
  }

  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", initBases);
    } else {
      initBases();
    }
  }
})();

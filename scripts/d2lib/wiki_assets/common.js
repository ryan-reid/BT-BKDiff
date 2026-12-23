/* Shared client-side Presentation utilities for all wiki domain renderers. */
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

  function readInlineJson(selector) {
    try {
      const el = typeof document !== "undefined" && typeof document.querySelector === "function"
        ? document.querySelector(selector)
        : null;
      if (el && el.textContent) {
        const parsed = JSON.parse(el.textContent);
        if (parsed && typeof parsed === "object") {
          return parsed;
        }
      }
    } catch {
      // Ignore invalid inline bootstrap JSON.
    }
    return {};
  }

  function tUi(key, fallback, vars) {
    if (typeof window !== "undefined" && window.WikiI18n && typeof window.WikiI18n.tUi === "function") {
      return window.WikiI18n.tUi(key, fallback, vars);
    }
    const inlineCatalog = readInlineJson("#wiki-i18n");
    let text = Object.prototype.hasOwnProperty.call(inlineCatalog, key) && inlineCatalog[key]
      ? String(inlineCatalog[key])
      : String(fallback ?? key);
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

  function siteRootPath(defaultRoot = "../") {
    if (typeof document === "undefined" || !document.body || !document.body.dataset) return defaultRoot;
    return document.body.dataset.siteRoot || defaultRoot;
  }

  function assetRootPath(defaultRoot = "../") {
    if (typeof document === "undefined" || !document.body || !document.body.dataset) return defaultRoot;
    return document.body.dataset.assetRoot || document.body.dataset.siteRoot || defaultRoot;
  }

  function resolveString(stringsMap, key, fallback = "", fallbackToKey = true) {
    const clean = String(key ?? "").trim();
    if (!clean) return String(fallback ?? "");
    if (stringsMap && Object.prototype.hasOwnProperty.call(stringsMap, clean) && stringsMap[clean] !== undefined && stringsMap[clean] !== "") {
      return String(stringsMap[clean]);
    }
    if (fallback) return String(fallback);
    return fallbackToKey ? clean : "";
  }

  function createStringsLoader(stringsRoot, inlineSelector) {
    const defaultLocale = defaultLocaleCode();
    const cache = {};
    if (inlineSelector) {
      // Pages that load their pack from assets/locales/... embed "{}"; only a real
      // inline pack counts, otherwise the default locale is fetched like any other.
      const inline = readInlineJson(inlineSelector);
      if (inline && Object.keys(inline).length) cache[defaultLocale] = inline;
    }
    const inFlight = new Map();

    return async function loadLocaleStrings(localeCode) {
      const code = String(localeCode || defaultLocale).trim() || defaultLocale;
      if (cache[code]) {
        return cache[code];
      }
      if (!stringsRoot || typeof fetch !== "function") {
        return cache[defaultLocale] || {};
      }
      if (inFlight.has(code)) {
        return inFlight.get(code);
      }
      const pending = (async () => {
        try {
          const resp = await fetch(`${stringsRoot}${encodeURIComponent(code)}.json`);
          if (resp && resp.ok) {
            const pack = await resp.json();
            if (pack && typeof pack === "object") {
              cache[code] = pack;
              return pack;
            }
          }
        } catch {
          // Fall back to canonical/default inline strings.
        } finally {
          inFlight.delete(code);
        }
        return cache[defaultLocale] || {};
      })();
      inFlight.set(code, pending);
      return pending;
    };
  }

  function statusBadgeLabel(statusVal, newLabel) {
    const clean = String(statusVal || "unchanged").toLowerCase();
    if (clean === "added") return tUi("status.mod_only", `${newLabel} Only`, { new_label: newLabel });
    if (clean === "modified") return tUi("status.modified", "Modified");
    if (clean === "changed") return tUi("status.changed", "Changed");
    if (clean === "removed") return tUi("status.removed", "Removed");
    return tUi("status.unchanged", "Unchanged");
  }

  function tokenizeComparison(text) {
    return String(text || "").match(/\d+(?:[.\-]\d+)*%?|[^\W\d_]+|\s+|./gu) || [];
  }

  function highlightComparison(value, baseline, side, status, opts = {}) {
    const text = String(value ?? "");
    const other = String(baseline ?? "");
    const emptyHtml = opts.emptyHtml || '<span class="diff-empty">&mdash;</span>';
    const highlightSingleSide = opts.highlightSingleSide !== false;
    if (!text) return emptyHtml;
    if (status === "same" || status === "unchanged" || text === other) return escapeHtml(text);
    if (!highlightSingleSide && (status === "added" || status === "removed" || !other)) {
      return escapeHtml(text);
    }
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

  function comparisonCellContent(label, value, other, side, status, alwaysLabel, opts = {}) {
    const highlighted = highlightComparison(value, other, side, status, opts);
    if (label || alwaysLabel) {
      return `<strong>${escapeHtml(label)}:</strong> ${highlighted}`;
    }
    return highlighted;
  }

  // Text and search fields re-render once typing pauses instead of on every key;
  // selects, checkboxes and sliders stay immediate.
  function debounce(fn, wait = 150) {
    let timer = null;
    return function debounced(...args) {
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(() => {
        timer = null;
        fn.apply(this, args);
      }, wait);
    };
  }

  function onSearchInput(el, handler, wait = 150) {
    if (!el || typeof el.addEventListener !== "function") return;
    const type = String(el.type || "").toLowerCase();
    el.addEventListener("input", type === "search" || type === "text" ? debounce(handler, wait) : handler);
  }

  // Header text per column, copied onto cells so phones can show tables as labelled cards.
  function columnLabels(el) {
    const table = el && typeof el.closest === "function" ? el.closest("table") : null;
    if (!table || typeof table.querySelectorAll !== "function") return [];
    return Array.from(table.querySelectorAll("thead th"), (th) => String(th.textContent || "").trim());
  }

  // Opening <td> carrying its column label (see columnLabels).
  function labelledCell(labels, index, className = "") {
    const cls = className ? ` class="${escapeHtml(className)}"` : "";
    const label = labels && labels[index] ? ` data-label="${escapeHtml(labels[index])}"` : "";
    return `<td${cls}${label}>`;
  }

  // Progressive rendering for long lists (Items, Sets, Bases, Drop Sources): only the
  // first page of blocks is built and inserted; the rest follow as a sentinel nears the
  // viewport (or its button is pressed), so a 900-card page doesn't create 70k nodes up front.
  //   rootEl:   container; its contents are replaced.
  //   shellHtml: static markup inserted first (e.g. section wrappers with data-slot grids).
  //   blocks:   [{ render: () => html, slot?: "name" }] in display order. A block with a slot
  //             goes into the element [data-slot="name"]; its closest [hidden] ancestor is
  //             revealed when it first receives a block. Blocks without a slot go before
  //             the sentinel.
  //   options:  { pageSize, moreLabel(left) -> text, rowColspan (sentinel as a table row),
  //               revealIndex (render at least through this block) }
  // Returns the number of blocks.
  function renderInPages(rootEl, shellHtml, blocks, options = {}) {
    const pageSize = Math.max(1, Number(options.pageSize) || 40);
    if (rootEl._wikiPagesObserver) {
      rootEl._wikiPagesObserver.disconnect();
      rootEl._wikiPagesObserver = null;
    }
    const colspan = Number(options.rowColspan) || 0;
    const sentinel = colspan
      ? `<tr class="wiki-more" data-wiki-more hidden><td colspan="${colspan}"><button type="button" class="wiki-more-btn"></button></td></tr>`
      : `<div class="wiki-more" data-wiki-more hidden><button type="button" class="wiki-more-btn"></button></div>`;
    rootEl.innerHTML = String(shellHtml || "") + sentinel;
    const more = rootEl.querySelector("[data-wiki-more]");
    const button = more.querySelector("button");
    const slots = new Map();
    let next = 0;

    function slotEl(name) {
      if (!slots.has(name)) slots.set(name, rootEl.querySelector(`[data-slot="${name}"]`));
      return slots.get(name);
    }

    function appendPage() {
      const end = Math.min(blocks.length, next + pageSize);
      let i = next;
      while (i < end) {
        const slot = blocks[i].slot || "";
        let html = "";
        while (i < end && (blocks[i].slot || "") === slot) {
          html += blocks[i].render();
          i += 1;
        }
        const target = slot ? slotEl(slot) : null;
        if (target) {
          target.insertAdjacentHTML("beforeend", html);
          const hiddenAncestor = target.closest("[hidden]");
          if (hiddenAncestor && hiddenAncestor !== more) hiddenAncestor.hidden = false;
        } else {
          more.insertAdjacentHTML("beforebegin", html);
        }
      }
      next = end;
      const left = blocks.length - next;
      more.hidden = left <= 0;
      button.textContent = options.moreLabel ? options.moreLabel(left) : `Show more (${left})`;
      return left;
    }

    function nearViewport() {
      if (more.hidden || typeof window === "undefined") return false;
      const rect = more.getBoundingClientRect();
      return rect.top < (window.innerHeight || 0) + 1200;
    }

    button.addEventListener("click", () => {
      appendPage();
    });
    appendPage();
    // Render far enough to include a block the URL points at (e.g. #anchor).
    const reveal = Number.isInteger(options.revealIndex) ? options.revealIndex : -1;
    while (reveal >= next && next < blocks.length) appendPage();
    if (typeof IntersectionObserver === "function" && blocks.length > next) {
      // A re-render replaces the sentinel and observer; a fill queued by the old one must stop.
      const live = () => rootEl._wikiPagesObserver === observer && more.isConnected !== false;
      const observer = new IntersectionObserver((entries) => {
        if (!live() || !entries.some((entry) => entry.isIntersecting)) return;
        // Keep filling while the sentinel stays close (short pages, tall screens).
        const fill = () => {
          if (live() && appendPage() > 0 && nearViewport()) requestAnimationFrame(fill);
        };
        fill();
      }, { rootMargin: "0px 0px 1200px 0px" });
      observer.observe(more);
      rootEl._wikiPagesObserver = observer;
    }
    return blocks.length;
  }

  // True where renderInPages can run (a real DOM); unit-test fakes take the full-render path.
  function canRenderInPages(rootEl) {
    return Boolean(rootEl)
      && typeof rootEl.querySelector === "function"
      && typeof rootEl.insertAdjacentHTML === "function"
      && typeof document !== "undefined"
      && typeof document.createElement === "function";
  }

  const api = {
    renderInPages,
    canRenderInPages,
    columnLabels,
    labelledCell,
    debounce,
    onSearchInput,
    escapeHtml,
    normalizeText,
    readInlineJson,
    tUi,
    activeLocaleCode,
    defaultLocaleCode,
    slugifyLocale,
    siteRootPath,
    assetRootPath,
    resolveString,
    createStringsLoader,
    statusBadgeLabel,
    tokenizeComparison,
    highlightComparison,
    comparisonCellContent,
  };

  if (typeof globalThis !== "undefined") {
    globalThis.WikiCommon = api;
  }
  if (typeof window !== "undefined") {
    window.WikiCommon = api;
  }
})();

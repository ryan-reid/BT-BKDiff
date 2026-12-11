/* Client-side i18n runtime loading static locale packs produced at build time. */
(() => {
  const STORAGE_KEY = "wiki.locale";
  const bodyDataset = (typeof document !== "undefined" && document.body && document.body.dataset) || {};
  const defaultLocale = String(bodyDataset.locale || "enUS").trim() || "enUS";
  const defaultHtmlLang = (typeof document !== "undefined" && document.documentElement && document.documentElement.lang) || "en";
  const assetRoot = bodyDataset.assetRoot !== undefined
    ? bodyDataset.assetRoot
    : (bodyDataset.siteRoot !== undefined ? bodyDataset.siteRoot : "./");
  const packVersion = String(bodyDataset.localeV || "").trim();
  const expectedSchema = Number(bodyDataset.localeSchema || 1) || 1;

  const defaultUi = (() => {
    try {
      const el = typeof document !== "undefined" && typeof document.querySelector === "function"
        ? document.querySelector("#wiki-i18n")
        : null;
      if (el && el.textContent) {
        const parsed = JSON.parse(el.textContent);
        return parsed && typeof parsed === "object" ? parsed : {};
      }
    } catch {
      // Ignore invalid bootstrap JSON and rely on hardcoded fallbacks.
    }
    return {};
  })();

  const optionNodes = typeof document !== "undefined" && typeof document.querySelectorAll === "function"
    ? Array.from(document.querySelectorAll("[data-locale-option]"))
    : [];

  const localeMap = new Map();
  localeMap.set(defaultLocale.toLowerCase(), defaultLocale);
  for (const node of optionNodes) {
    const code = String((node.dataset && node.dataset.localeOption) || node.getAttribute?.("data-locale-option") || "").trim();
    if (code) {
      localeMap.set(code.toLowerCase(), code);
    }
  }

  const origText = new WeakMap();
  const origHtml = new WeakMap();
  const origAttrs = new WeakMap();
  const packCache = new Map();
  const inFlightPacks = new Map();

  let activeLocale = defaultLocale;
  let activePack = null;
  let requestToken = 0;

  function resolveLocaleCode(requested) {
    const clean = String(requested || "").trim();
    if (!clean) return "";
    return localeMap.get(clean.toLowerCase()) || "";
  }

  function packCacheKey(locale) {
    return `${expectedSchema}:${packVersion}:${locale}`;
  }

  function isCompatiblePack(data, expectedLocale) {
    if (!data || typeof data !== "object" || !data.s || typeof data.s !== "object" || Array.isArray(data.s)) {
      return false;
    }
    if (data.locale !== undefined && String(data.locale).toLowerCase() !== String(expectedLocale).toLowerCase()) {
      return false;
    }
    if (data.schema !== undefined && Number(data.schema) !== expectedSchema) {
      return false;
    }
    if (packVersion && data.version !== undefined && String(data.version) !== packVersion) {
      return false;
    }
    return true;
  }

  function tUi(key, fallback, vars) {
    const activeUi = activePack && activePack.ui;
    let template = activeUi && Object.prototype.hasOwnProperty.call(activeUi, key) && typeof activeUi[key] === "string" && activeUi[key]
      ? activeUi[key]
      : (Object.prototype.hasOwnProperty.call(defaultUi, key) && typeof defaultUi[key] === "string" && defaultUi[key]
        ? defaultUi[key]
        : String(fallback));
    if (vars) {
      Object.keys(vars).forEach((name) => {
        template = template.replaceAll(`{${name}}`, String(vars[name] ?? ""));
      });
    }
    return template;
  }

  function str(tid, fallback) {
    if (tid === undefined || tid === null || tid === "") {
      return fallback;
    }
    if (activeLocale === defaultLocale || !activePack || !activePack.s) {
      return fallback;
    }
    const key = String(tid);
    return Object.prototype.hasOwnProperty.call(activePack.s, key) && typeof activePack.s[key] === "string"
      ? activePack.s[key]
      : fallback;
  }

  function collectElements(root, selector) {
    if (!root || typeof root.querySelectorAll !== "function") {
      return [];
    }
    const found = Array.from(root.querySelectorAll(selector));
    if (typeof root.matches === "function" && root.matches(selector)) {
      found.unshift(root);
    }
    return found;
  }

  function hasOwnSearchAttr(node) {
    if (!node) return false;
    if (node.dataset && node.dataset.search !== undefined) return true;
    return typeof node.hasAttribute === "function" && node.hasAttribute("data-search");
  }

  function visibleOwnSearchText(rootEl) {
    if (!rootEl || !rootEl.childNodes || typeof rootEl.childNodes.length !== "number" || rootEl.childNodes.length === 0) {
      return (rootEl && rootEl.textContent ? String(rootEl.textContent) : "").replace(/\s+/g, " ").trim();
    }
    const parts = [];
    function walk(node) {
      if (!node) return;
      if (node.nodeType === 3) {
        const chunk = (node.nodeValue !== undefined && node.nodeValue !== null ? node.nodeValue : node.textContent) || "";
        if (chunk.trim()) parts.push(chunk);
        return;
      }
      if (node.nodeType !== undefined && node.nodeType !== 1) {
        return;
      }
      const tag = String(node.tagName || "").toLowerCase();
      if (tag === "noscript" || tag === "script" || tag === "style" || tag === "thead") {
        return;
      }
      if (node !== rootEl && hasOwnSearchAttr(node)) {
        return;
      }
      const children = node.childNodes;
      if (children && typeof children.length === "number") {
        for (let i = 0; i < children.length; i += 1) {
          walk(children[i]);
        }
      }
    }
    walk(rootEl);
    return parts.join(" ").replace(/\s+/g, " ").trim();
  }

  function applyTo(root = document) {
    const scope = root || document;
    if (!scope) return;

    for (const el of collectElements(scope, "[data-t]")) {
      if (!origText.has(el)) {
        origText.set(el, el.textContent || "");
      }
      const tid = el.getAttribute("data-t");
      const nextText = str(tid, origText.get(el));
      if (el.textContent !== nextText) {
        el.textContent = nextText;
      }
      if (String(el.tagName || "").toLowerCase() === "title" && typeof document !== "undefined") {
        document.title = nextText;
      }
    }

    for (const el of collectElements(scope, "[data-th]")) {
      if (!origHtml.has(el)) {
        origHtml.set(el, el.innerHTML || "");
      }
      const tid = el.getAttribute("data-th");
      const nextHtml = str(tid, origHtml.get(el));
      if (el.innerHTML !== nextHtml) {
        el.innerHTML = nextHtml;
      }
    }

    for (const el of collectElements(scope, "[data-ta]")) {
      let attrOrig = origAttrs.get(el);
      if (!attrOrig) {
        attrOrig = {};
        origAttrs.set(el, attrOrig);
      }
      const spec = el.getAttribute("data-ta") || "";
      for (const entry of spec.split(",")) {
        const sep = entry.indexOf(":");
        if (sep <= 0) continue;
        const attrName = entry.slice(0, sep).trim();
        const tid = entry.slice(sep + 1);
        if (!attrName || /^on/i.test(attrName)) continue;
        if (!Object.prototype.hasOwnProperty.call(attrOrig, attrName)) {
          attrOrig[attrName] = el.getAttribute(attrName) ?? "";
        }
        el.setAttribute(attrName, str(tid, attrOrig[attrName]));
      }
    }

    // Keep [data-search] bilingual in secondary locales while restoring exact base search in primary.
    for (const el of collectElements(scope, "[data-search]")) {
      if (!el.dataset) continue;
      if (el.dataset.searchBase === undefined) {
        el.dataset.searchBase = el.dataset.search || "";
      }
      const base = el.dataset.searchBase;
      if (activeLocale === defaultLocale) {
        el.dataset.search = base;
      } else {
        const visible = visibleOwnSearchText(el);
        el.dataset.search = visible ? `${base} ${visible}` : base;
      }
    }
  }

  function clearPending() {
    if (
      typeof document !== "undefined"
      && document.documentElement
      && document.documentElement.classList
      && typeof document.documentElement.classList.remove === "function"
    ) {
      document.documentElement.classList.remove("i18n-pending");
    }
  }

  function optionHtmlLang(locale) {
    for (const node of optionNodes) {
      const code = (node.dataset && node.dataset.localeOption) || node.getAttribute?.("data-locale-option") || "";
      if (code === locale) {
        return node.getAttribute?.("lang") || node.getAttribute?.("hreflang") || "";
      }
    }
    return "";
  }

  function updateSwitcherUi(locale) {
    if (typeof document !== "undefined") {
      if (document.documentElement) {
        document.documentElement.lang = (activePack && activePack.html_lang) || optionHtmlLang(locale) || defaultHtmlLang;
      }
      if (document.body && document.body.dataset) {
        document.body.dataset.locale = locale;
      }
    }
    for (const node of optionNodes) {
      const code = (node.dataset && node.dataset.localeOption) || node.getAttribute?.("data-locale-option") || "";
      const isActive = code === locale;
      if (node.classList && typeof node.classList.toggle === "function") {
        node.classList.toggle("is-active", isActive);
      }
      if (isActive) {
        node.setAttribute?.("aria-current", "true");
      } else {
        node.removeAttribute?.("aria-current");
      }
    }
  }

  function emitLocaleChange(locale, pack) {
    if (typeof document === "undefined" || typeof document.dispatchEvent !== "function") {
      return;
    }
    let event;
    if (typeof CustomEvent === "function") {
      event = new CustomEvent("wiki:localechange", { detail: { locale, pack } });
    } else if (typeof document.createEvent === "function") {
      event = document.createEvent("CustomEvent");
      event.initCustomEvent("wiki:localechange", false, false, { locale, pack });
    } else {
      event = { type: "wiki:localechange", detail: { locale, pack } };
    }
    document.dispatchEvent(event);
  }

  async function loadPack(locale) {
    if (locale === defaultLocale) {
      return null;
    }
    const key = packCacheKey(locale);
    if (packCache.has(key)) {
      return packCache.get(key);
    }
    if (packVersion && typeof sessionStorage !== "undefined") {
      try {
        const stored = sessionStorage.getItem(`wiki.pack:${key}`);
        if (stored) {
          const parsed = JSON.parse(stored);
          if (isCompatiblePack(parsed, locale)) {
            packCache.set(key, parsed);
            return parsed;
          }
          sessionStorage.removeItem?.(`wiki.pack:${key}`);
        }
      } catch {
        // Ignore storage restrictions or malformed cached entries.
      }
    }
    if (inFlightPacks.has(key)) {
      return inFlightPacks.get(key);
    }
    const baseHref = typeof location !== "undefined" ? location.href : "https://example.invalid/";
    const versionSuffix = packVersion ? `?v=${encodeURIComponent(packVersion)}` : "";
    const packUrl = new URL(`${assetRoot}assets/locales/${encodeURIComponent(locale)}.json${versionSuffix}`, baseHref).href;
    const pending = (async () => {
      const response = await fetch(packUrl);
      if (!response || !response.ok) {
        throw new Error(`Failed to load locale pack: ${locale}`);
      }
      const data = await response.json();
      if (!isCompatiblePack(data, locale)) {
        throw new Error(`Incompatible locale pack for ${locale}`);
      }
      packCache.set(key, data);
      if (packVersion && typeof sessionStorage !== "undefined") {
        try {
          sessionStorage.setItem(`wiki.pack:${key}`, JSON.stringify(data));
        } catch {
          // Ignore storage quota or sandbox restrictions.
        }
      }
      return data;
    })();
    inFlightPacks.set(key, pending);
    try {
      return await pending;
    } finally {
      inFlightPacks.delete(key);
    }
  }

  async function setLocale(requestedLocale, { persist = true, updateUrl = true } = {}) {
    const target = resolveLocaleCode(requestedLocale);
    if (!target) {
      return false;
    }
    const token = ++requestToken;
    let pack = null;
    if (target !== defaultLocale) {
      try {
        pack = await loadPack(target);
      } catch (err) {
        if (typeof console !== "undefined" && typeof console.error === "function") {
          console.error(err);
        }
        clearPending();
        return false;
      }
      if (token !== requestToken) {
        return false;
      }
    }

    activeLocale = target;
    activePack = pack;
    applyTo(typeof document !== "undefined" ? document : null);
    updateSwitcherUi(target);
    clearPending();

    if (persist && typeof localStorage !== "undefined") {
      try {
        localStorage.setItem(STORAGE_KEY, target);
      } catch {
        // Ignore storage quota or sandbox restrictions.
      }
    }

    if (
      updateUrl
      && typeof history !== "undefined"
      && typeof history.replaceState === "function"
      && typeof URL !== "undefined"
      && typeof location !== "undefined"
    ) {
      try {
        const url = new URL(location.href);
        if (target === defaultLocale) {
          url.searchParams.delete("lang");
        } else {
          url.searchParams.set("lang", target);
        }
        if (url.href !== location.href) {
          history.replaceState(null, "", url.href);
        }
      } catch {
        // Ignore invalid location URLs in non-standard environments.
      }
    }

    emitLocaleChange(target, activePack);
    return true;
  }

  for (const node of optionNodes) {
    node.addEventListener?.("click", (event) => {
      if (event && (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)) {
        return;
      }
      event?.preventDefault?.();
      const target = (node.dataset && node.dataset.localeOption) || node.getAttribute?.("data-locale-option") || "";
      if (target) {
        Promise.resolve(setLocale(target)).catch((err) => console.error(err));
      }
    });
  }

  function syncLinkLang(event) {
    const link = event && event.target && typeof event.target.closest === "function"
      ? event.target.closest("a[href]")
      : null;
    if (!link) return;
    if (
      link.hasAttribute?.("data-locale-option")
      || link.hasAttribute?.("data-comparison-link")
      || link.hasAttribute?.("data-affix-view-link")
    ) {
      return;
    }
    const rawHref = (link.getAttribute && link.getAttribute("href")) || "";
    if (!rawHref || rawHref.startsWith("#") || /^(mailto|javascript|tel|data):/i.test(rawHref)) {
      return;
    }
    const linkTarget = (link.getAttribute && link.getAttribute("target")) || link.target || "";
    if (linkTarget && linkTarget !== "_self") {
      return;
    }
    if (typeof location === "undefined" || typeof URL === "undefined") {
      return;
    }
    try {
      const currentUrl = new URL(location.href);
      const targetUrl = new URL(link.href || rawHref, currentUrl.href);
      if (targetUrl.origin !== currentUrl.origin) {
        return;
      }
      const curLang = currentUrl.searchParams.get("lang");
      if (curLang && activeLocale !== defaultLocale) {
        if (!targetUrl.searchParams.has("lang") || (link.dataset && link.dataset.i18nLangSynced === "1")) {
          targetUrl.searchParams.set("lang", activeLocale);
          link.href = targetUrl.href;
          if (link.dataset) {
            link.dataset.i18nLangSynced = "1";
          }
        }
      } else if (link.dataset && link.dataset.i18nLangSynced === "1") {
        targetUrl.searchParams.delete("lang");
        link.href = targetUrl.href;
        delete link.dataset.i18nLangSynced;
      }
    } catch {
      // Ignore malformed hrefs.
    }
  }

  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("click", syncLinkLang);
    document.addEventListener("auxclick", syncLinkLang);
  }

  const api = {
    getLocale: () => activeLocale,
    getDefaultLocale: () => defaultLocale,
    getPackVersion: () => packVersion,
    getPackSchema: () => expectedSchema,
    tUi,
    str,
    applyTo,
    setLocale,
  };

  if (typeof window !== "undefined") {
    window.WikiI18n = api;
  }

  if (optionNodes.length > 0 && typeof location !== "undefined") {
    let queryLang = "";
    try {
      queryLang = new URLSearchParams(location.search || "").get("lang") || "";
    } catch {
      queryLang = "";
    }
    let storedLang = "";
    if (!queryLang && typeof localStorage !== "undefined") {
      try {
        storedLang = localStorage.getItem(STORAGE_KEY) || "";
      } catch {
        storedLang = "";
      }
    }
    const initial = resolveLocaleCode(queryLang || storedLang);
    if (initial && initial !== defaultLocale) {
      Promise.resolve(
        setLocale(initial, { persist: false, updateUrl: false })
      )
        .catch((err) => console.error(err))
        .finally(clearPending);
    } else {
      clearPending();
    }
  } else {
    clearPending();
  }
})();

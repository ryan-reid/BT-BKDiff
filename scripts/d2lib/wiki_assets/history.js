(() => {
  const common = (typeof window !== 'undefined' && window.WikiCommon)
    ? window.WikiCommon
    : (typeof globalThis !== 'undefined' && globalThis.WikiCommon ? globalThis.WikiCommon : null);

  function escapeHtml(value) {
    if (common && typeof common.escapeHtml === 'function') {
      return common.escapeHtml(value);
    }
    return String(value ?? '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#39;');
  }

  function resolveString(stringsMap, key, fallback = '') {
    if (common && typeof common.resolveString === 'function') {
      return common.resolveString(stringsMap, key, fallback, false) || String(fallback ?? '');
    }
    const clean = String(key ?? '').trim();
    if (clean && stringsMap && Object.prototype.hasOwnProperty.call(stringsMap, clean) && stringsMap[clean]) {
      return String(stringsMap[clean]);
    }
    return String(fallback ?? '');
  }

  function activeLocaleCode() {
    if (common && typeof common.activeLocaleCode === 'function') {
      return common.activeLocaleCode();
    }
    if (typeof window !== 'undefined' && window.WikiI18n && typeof window.WikiI18n.getLocale === 'function') {
      return window.WikiI18n.getLocale() || 'enUS';
    }
    const loc = typeof document !== 'undefined' && document.body && document.body.dataset && document.body.dataset.locale;
    return String(loc || 'enUS').trim() || 'enUS';
  }

  function assetRootPath() {
    if (common && typeof common.assetRootPath === 'function') {
      return common.assetRootPath('./');
    }
    if (typeof document === 'undefined' || !document.body || !document.body.dataset) return './';
    return document.body.dataset.assetRoot ?? document.body.dataset.siteRoot ?? './';
  }

  function tokenizeComparison(text) {
    return String(text || '').match(/\d+(?:[.\-]\d+)*%?|[^\W\d_]+|\s+|./gu) || [];
  }

  function highlightComparison(value, baseline, side, status) {
    if (common && typeof common.highlightComparison === 'function') {
      return common.highlightComparison(value, baseline, side, status);
    }
    const text = String(value ?? '');
    const other = String(baseline ?? '');
    if (!text) return '<span class="diff-empty">&mdash;</span>';
    if (status === 'same' || status === 'unchanged' || text === other) return escapeHtml(text);
    const kind = side === 'old' ? 'old' : 'new';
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
    return parts.join('');
  }

  const i18n = (() => {
    try {
      const el = typeof document !== 'undefined' && typeof document.querySelector === 'function'
        ? document.querySelector('#wiki-i18n')
        : null;
      if (el && el.textContent) {
        const parsed = JSON.parse(el.textContent);
        return parsed && typeof parsed === 'object' ? parsed : {};
      }
    } catch {}
    return {};
  })();

  function formatTemplate(template, vars) {
    let text = String(template ?? '');
    if (vars && typeof vars === 'object') {
      Object.keys(vars).forEach((name) => {
        text = text.replaceAll(`{${name}}`, String(vars[name] ?? ''));
      });
    }
    return text;
  }

  function tUi(key, fallback, vars) {
    if (typeof window !== 'undefined' && window.WikiI18n && typeof window.WikiI18n.tUi === 'function') {
      return window.WikiI18n.tUi(key, fallback, vars);
    }
    const base = Object.prototype.hasOwnProperty.call(i18n, key) && i18n[key]
      ? String(i18n[key])
      : String(fallback);
    return formatTemplate(base, vars);
  }

  const STAT_KEY_TO_UI = {
    defense: 'stat.defense',
    one_hand_damage: 'stat.one_hand_damage',
    two_hand_damage: 'stat.two_hand_damage',
    throw_damage: 'stat.throw_damage',
    smite_damage: 'stat.smite_damage',
    kick_damage: 'stat.kick_damage',
    level: 'stat.base_level',
    level_req: 'stat.level_req',
    required_level: 'stat.required_level',
    str_req: 'stat.str_req',
    dex_req: 'stat.dex_req',
    max_sockets: 'stat.max_sockets',
    block: 'stat.block',
    speed: 'stat.speed',
    runes: 'stat.runes',
    base_items: 'stat.base_items',
    base_item: 'stat.base_item',
    item_type: 'stat.item_type',
    set: 'stat.set',
    cost: 'stat.cost',
    inherent: 'stat.inherent',
    auto_prefix: 'stat.auto_prefix',
    superior_bonuses: 'stat.superior_bonuses',
  };

  const REASON_FALLBACKS = {
    'history.reason.absent': 'This item is not present in this source revision.',
    'history.reason.duplicate': 'This revision contains duplicate item identities.',
    'history.reason.misc_unsurfaced': 'This misc item is not surfaced in the comparison.',
    'history.reason.reconstruct_failed': 'Stats cannot be reconstructed for this revision: {error}',
    'history.reason.not_analyzed': 'Not analyzed.',
  };

  const eventFallbacks = {
    current: 'Current build',
    changed: 'Updated',
    added: 'Added',
    first_recorded: 'First recorded',
    activation_changed: 'Availability changed',
    removed: 'Removed',
    reappeared: 'Reappeared',
    recorded_after_gap: 'Source data available',
    source_gap: 'Source data missing',
  };

  function eventLabel(kind) {
    return tUi(`history.event.${kind}`, eventFallbacks[kind] || kind.replaceAll('_', ' '));
  }

  function resolveRowLabel(row, historyStrings) {
    if (!row || !row.label) return '';
    if (row.label_key) {
      return resolveString(historyStrings, row.label_key, row.label);
    }
    const uiKey = row.key ? STAT_KEY_TO_UI[row.key] : '';
    if (uiKey) {
      return tUi(uiKey, row.label);
    }
    return String(row.label);
  }

  function formatAvailabilityCell(kind, raw) {
    if (kind === 'present') return tUi('history.avail.present', 'Present');
    if (kind === 'not_present') return tUi('history.avail.not_present', 'Not present');
    if (kind === 'missing') return '—';
    if (kind === 'unspecified') return tUi('history.avail.not_specified', 'Not specified');
    if (kind === 'bool_yes') return tUi('common.yes', 'Yes');
    if (kind === 'bool_no') return tUi('common.no', 'No');
    return String(raw ?? '');
  }

  function renderComparisonRowHtml(oldText, newText, label, status) {
    const cls = escapeHtml(status || 'same');
    const prefix = label ? `<strong>${escapeHtml(label)}:</strong> ` : '';
    const oldHtml = highlightComparison(oldText, newText, 'old', status || 'same');
    const newHtml = highlightComparison(newText, oldText, 'new', status || 'same');
    return `<div class="sp-row"><span class="sp-cell is-${cls}">${prefix}${oldHtml}</span><span class="sp-cell is-${cls}">${prefix}${newHtml}</span></div>`;
  }

  function renderStructuredRevisionHtml(revision, historyStrings, newLabel) {
    const parts = [];
    if (revision.reason_key) {
      const reasonFallback = REASON_FALLBACKS[revision.reason_key] || revision.reason_key;
      const reasonText = tUi(revision.reason_key, reasonFallback, revision.reason_args || {});
      const noSub = tUi('history.no_current_substituted', 'No current {new_label} stats have been substituted.', { new_label: newLabel });
      parts.push(`<p class="history-revision-notice">${escapeHtml(reasonText)} ${escapeHtml(noSub)}</p>`);
    } else if (revision.reason) {
      const noSub = tUi('history.no_current_substituted', 'No current {new_label} stats have been substituted.', { new_label: newLabel });
      parts.push(`<p class="history-revision-notice">${escapeHtml(revision.reason)} ${escapeHtml(noSub)}</p>`);
    }

    const thisDate = revision.date || '';
    const prevDate = revision.prev_date || '';
    const prevLabel = tUi('history.previous_revision', 'Previous Revision · {date}', { date: prevDate });
    const atLabel = tUi('history.at_date', '{new_label} At · {date}', { new_label: newLabel, date: thisDate });

    if (revision.comparison) {
      parts.push(`<div class="sp-sub"><span>${revision.is_first ? '' : escapeHtml(prevLabel)}</span><span>${escapeHtml(atLabel)}</span></div>`);
      ['stat_rows', 'property_rows'].forEach((group) => {
        const rows = Array.isArray(revision.comparison[group]) ? revision.comparison[group] : [];
        if (group === 'property_rows' && rows.length) {
          parts.push(`<div class="sp-sep">${escapeHtml(tUi('common.properties', 'Properties'))}</div>`);
        }
        rows.forEach((row) => {
          if (row.status === 'separator') {
            parts.push(`<div class="sp-sep">${escapeHtml(tUi('runewords.properties_from_runes', 'Properties from Runes'))}</div>`);
            return;
          }
          const label = resolveRowLabel(row, historyStrings);
          const oldText = row.old_key ? resolveString(historyStrings, row.old_key, row.old || '') : String(row.old ?? '');
          const newText = row.new_key ? resolveString(historyStrings, row.new_key, row.new || '') : String(row.new ?? '');
          parts.push(renderComparisonRowHtml(oldText, newText, label, row.status));
        });
      });
    }

    if (revision.base_comparison && Array.isArray(revision.base_comparison.stat_rows)) {
      parts.push(`<div class="sp-sep">${escapeHtml(tUi('common.base_stats_lower', 'Base stats'))}</div>`);
      parts.push(`<p class="history-help">${escapeHtml(tUi('history.base_stats_help', "Underlying base values, before this item's bonuses. Max sockets is the base capacity, not guaranteed sockets on the unique or set item."))}</p>`);
      revision.base_comparison.stat_rows.forEach((row) => {
        const label = resolveRowLabel(row, historyStrings);
        const oldText = row.old_key ? resolveString(historyStrings, row.old_key, row.old || '') : String(row.old ?? '');
        const newText = row.new_key ? resolveString(historyStrings, row.new_key, row.new || '') : String(row.new ?? '');
        parts.push(renderComparisonRowHtml(oldText, newText, label, row.status));
      });
    }

    if (Array.isArray(revision.availability) && revision.availability.length) {
      parts.push(`<div class="sp-sep">${escapeHtml(tUi('history.availability', 'Availability'))}</div>`);
      parts.push(`<p class="history-help">${escapeHtml(tUi('history.availability_help', 'Source settings do not guarantee an in-game drop. Drop selection weight is relative, not a drop percentage.'))}</p>`);
      parts.push(`<div class="sp-sub"><span>${escapeHtml(prevLabel)}</span><span>${escapeHtml(atLabel)}</span></div>`);
      revision.availability.forEach((row) => {
        const label = tUi(row.i18n_key, row.fallback_label || row.field || '');
        const oldText = formatAvailabilityCell(row.old_kind, row.old_raw);
        const newText = formatAvailabilityCell(row.new_kind, row.new_raw);
        parts.push(renderComparisonRowHtml(oldText, newText, label, row.status));
      });
    }

    return parts.join('');
  }

  if (typeof window !== 'undefined') {
    window.WikiHistory = { eventLabel, renderStructuredRevisionHtml };
  }

  const dialog = document.querySelector('#item-revisions-dialog');
  if (!dialog || typeof dialog.showModal !== 'function') return;
  document.documentElement.classList.add('has-item-revisions');
  const select = dialog.querySelector('#item-revision-select');
  const content = dialog.querySelector('#item-revision-content');
  const meta = dialog.querySelector('#item-revision-meta');
  const prevBtn = dialog.querySelector('#item-revision-prev');
  const nextBtn = dialog.querySelector('#item-revision-next');
  const cache = new Map();
  const stringsCache = new Map();
  const stringsInFlight = new Map();
  let active = null;
  let activeStrings = {};
  let request = 0;

  async function loadHistoryStrings(localeCode) {
    const code = String(localeCode || activeLocaleCode()).trim() || 'enUS';
    if (stringsCache.has(code)) {
      return stringsCache.get(code);
    }
    if (typeof fetch !== 'function') {
      return {};
    }
    if (stringsInFlight.has(code)) {
      return stringsInFlight.get(code);
    }
    const pending = (async () => {
      try {
        const url = new URL(`${assetRootPath()}assets/locales/history/${encodeURIComponent(code)}.json`, location.href).href;
        const response = await fetch(url);
        if (response && response.ok) {
          const parsed = await response.json();
          if (parsed && typeof parsed === 'object') {
            stringsCache.set(code, parsed);
            return parsed;
          }
        }
      } catch {
        // Fall back to canonical enUS strings embedded in the revision JSON.
      } finally {
        stringsInFlight.delete(code);
      }
      return {};
    })();
    stringsInFlight.set(code, pending);
    return pending;
  }

  function updateNav() {
    const count = active?.revisions.length || 0;
    const index = Number(select.value);
    prevBtn.disabled = index <= 0;
    nextBtn.disabled = index >= count - 1;
  }

  function renderRevision() {
    const revision = active?.revisions[Number(select.value)];
    if (!revision) return;
    if (typeof revision.html === 'string' && revision.html.length > 0) {
      // Legacy pre-rendered HTML revision payload.
      content.innerHTML = revision.html;
      if (typeof window !== 'undefined' && window.WikiI18n && typeof window.WikiI18n.applyTo === 'function') {
        window.WikiI18n.applyTo(content);
      }
    } else {
      const newLabel = active?.new_label || 'BKDiablo';
      content.innerHTML = renderStructuredRevisionHtml(revision, activeStrings, newLabel);
    }
    meta.replaceChildren();
    const link = document.createElement('a');
    link.href = revision.url;
    link.textContent = revision.short_commit;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    meta.append(document.createTextNode(`${revision.date}${revision.release ? ' · ' + revision.release : ''} · `), link);
    updateNav();
  }

  function renderDialogMetaAndOptions() {
    if (!active) return;
    let translatedTitle = active.title;
    if (active.title_key) {
      translatedTitle = resolveString(activeStrings, active.title_key, active.title);
    } else if (typeof window !== 'undefined' && window.WikiI18n && typeof window.WikiI18n.str === 'function' && active.title_tid != null) {
      translatedTitle = window.WikiI18n.str(active.title_tid, active.title);
    }
    dialog.querySelector('h2').textContent = translatedTitle;
    select.replaceChildren();
    active.revisions.forEach((revision, index) => {
      const option = document.createElement('option');
      option.value = index;
      option.textContent = `${revision.date} · ${revision.short_commit} · ${revision.kinds.map((kind) => eventLabel(kind)).join(', ')}`;
      select.append(option);
    });
    select.disabled = !active.revisions.length;
  }

  select.addEventListener('change', renderRevision);
  prevBtn.addEventListener('click', () => {
    if (Number(select.value) > 0) { select.value = String(Number(select.value) - 1); renderRevision(); }
  });
  nextBtn.addEventListener('click', () => {
    if (Number(select.value) < (active?.revisions.length || 1) - 1) { select.value = String(Number(select.value) + 1); renderRevision(); }
  });
  dialog.querySelector('[data-close-revisions]').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { request++; active = null; });
  dialog.addEventListener('click', (event) => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  });
  document.addEventListener('click', async (event) => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const explicit = event.target.closest('[data-revisions-path]');
    const card = event.target.closest('[data-revision-card], .item-index-card, .base-item-card, .set-piece');
    const control = event.target.closest('a, button, input, select, summary, label');
    if (!explicit && (!card || (control && !control.classList.contains('set-th-name')))) return;
    if (!explicit && window.getSelection()?.toString()) return;
    const trigger = explicit || card.querySelector('[data-revisions-path]');
    if (!trigger) return;
    event.preventDefault();
    const token = ++request;
    active = null;
    select.replaceChildren();
    select.disabled = true;
    meta.replaceChildren();
    dialog.querySelector('h2').textContent = tUi('history.dialog_title', 'Item revisions');
    content.textContent = tUi('history.loading', 'Loading revisions…');
    if (!dialog.open) dialog.showModal();
    try {
      const revPath = trigger.dataset.revisionsPath || '';
      const baseRoot = revPath.startsWith('assets/')
        ? (document.body.dataset.assetRoot ?? document.body.dataset.siteRoot ?? './')
        : (document.body.dataset.siteRoot || './');
      const url = new URL(baseRoot + revPath, location.href).href;
      let data = cache.get(url);
      if (!data) {
        const response = await fetch(url);
        if (!response.ok) throw new Error('Revision request failed');
        data = await response.json();
        cache.set(url, data);
      }
      const isV2 = Number(data?.schema_version) >= 2;
      const loadedStrings = isV2 ? await loadHistoryStrings(activeLocaleCode()) : {};
      if (token !== request) return;
      active = data;
      activeStrings = loadedStrings;
      renderDialogMetaAndOptions();
      if (data.revisions.length) { select.value = String(data.revisions.length - 1); renderRevision(); }
      else content.textContent = tUi('history.no_revisions', 'No source revisions are available for this item.');
    } catch {
      if (token === request) content.textContent = tUi('history.load_error', 'Unable to load revisions. Close this popup and try again.');
    }
  });
  if (typeof document.addEventListener === 'function') {
    document.addEventListener('wiki:localechange', async () => {
      if (!dialog.open || !active) return;
      const token = ++request;
      const savedIndex = select.value;
      const savedActive = active;
      const loadedStrings = Number(savedActive?.schema_version) >= 2
        ? await loadHistoryStrings(activeLocaleCode())
        : activeStrings;
      if (token !== request || !dialog.open || active !== savedActive) return;
      activeStrings = loadedStrings;
      renderDialogMetaAndOptions();
      if (active.revisions.length) {
        select.value = savedIndex || String(active.revisions.length - 1);
        renderRevision();
      } else {
        content.textContent = tUi('history.no_revisions', 'No source revisions are available for this item.');
      }
    });
  }
})();

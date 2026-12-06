/* Progressive enhancement: source comparisons remain readable without JS. */
(() => {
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
  function tUi(key, fallback, vars) {
    if (typeof window !== 'undefined' && window.WikiI18n && typeof window.WikiI18n.tUi === 'function') {
      return window.WikiI18n.tUi(key, fallback, vars);
    }
    let template = Object.prototype.hasOwnProperty.call(i18n, key) && i18n[key]
      ? String(i18n[key])
      : String(fallback);
    if (vars) {
      Object.keys(vars).forEach(name => {
        template = template.replaceAll(`{${name}}`, String(vars[name] ?? ''));
      });
    }
    return template;
  }

  const root = document.querySelector('[data-skill-explorer]');
  if (!root) {
    const openClassicTarget = id => {
      if (!id) return;
      const el = document.getElementById(id);
      for (let node = el; node; node = node.parentElement) {
        if (node.tagName === 'DETAILS') node.open = true;
      }
    };
    document.querySelectorAll('[data-jump-target]').forEach(link => {
      link.addEventListener('click', () => openClassicTarget(link.dataset.jumpTarget));
    });
    window.addEventListener('hashchange', () => openClassicTarget(decodeURIComponent(location.hash.slice(1))));
    if (location.hash) openClassicTarget(decodeURIComponent(location.hash.slice(1)));
    return;
  }
  const search = root.querySelector('#skill-search');
  const status = root.querySelector('#skill-status');
  const procSplash = root.querySelector('#skill-proc-splash');
  const procStriking = root.querySelector('#skill-proc-striking');
  const procAttack = root.querySelector('#skill-proc-attack');
  const procKill = root.querySelector('#skill-proc-kill');
  const cards = [...root.querySelectorAll('[data-skill-card]')];
  const cardById = new Map(cards.filter(card => card.id).map(card => [card.id, card]));
  const jumpLinks = [...root.querySelectorAll('[data-jump-target]')];
  const skillGroups = [...root.querySelectorAll('.item-family-section, [data-skill-group]')];
  const toggleAllBtn = root.querySelector('#skill-toggle-all');
  const jumpPanel = root.querySelector('.jump-panel');
  const jumpCountEl = root.querySelector('#skill-jump-count');
  const inlineBar = root.querySelector('.skill-inline-bar');
  const header = document.querySelector('.masthead');
  const isMobile = () => typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia('(max-width: 640px)').matches;
  function headerOffset() {
    const sticky = header && ['sticky', 'fixed'].includes(getComputedStyle(header).position);
    const mastHeight = sticky ? header.getBoundingClientRect().height : 0;
    const barSticky = inlineBar && ['sticky', 'fixed'].includes(getComputedStyle(inlineBar).position);
    const barHeight = barSticky ? inlineBar.getBoundingClientRect().height + 16 : 0;
    root.style.setProperty('--skill-bar-top', `${mastHeight + 8}px`);
    root.style.setProperty('--skill-scroll-offset', `${mastHeight + barHeight + 16}px`);
  }
  headerOffset();
  if (jumpPanel && isMobile()) jumpPanel.open = false;
  if (isMobile()) {
    const activeClassLink = document.querySelector('.class-switcher a.is-active');
    if (typeof activeClassLink?.scrollIntoView === 'function') {
      activeClassLink.scrollIntoView({ block: 'nearest', inline: 'center' });
    }
  }
  if (typeof ResizeObserver === 'function') {
    const ro = new ResizeObserver(headerOffset);
    if (header) ro.observe(header);
    if (inlineBar) ro.observe(inlineBar);
  }
  const params = new URLSearchParams(location.search);
  if (search) search.value = params.get('q') || '';
  const selected = params.get('status');
  if (status && [...status.options].some(option => option.value === selected)) status.value = selected;
  if (procSplash) procSplash.checked = params.get('splash') === '1';
  if (procStriking) procStriking.checked = params.get('striking') === '1';
  if (procAttack) procAttack.checked = params.get('attack') === '1';
  if (procKill) procKill.checked = params.get('kill') === '1';

  const damageControls = root.querySelector('[data-damage-controls]');
  const damagePoints = root.querySelector('#skill-damage-points');
  const maxSynergies = root.querySelector('#skill-max-synergies');
  const damageRows = [...root.querySelectorAll('[data-skill-damage]')].map(row => ({
    row,
    data: JSON.parse(row.dataset.skillDamage),
  }));
  if (damageControls) {
    damageControls.hidden = false;
    const savedPoints = params.get('points');
    if (/^[1-9]\d?$/.test(savedPoints || '')) damagePoints.value = savedPoints;
    maxSynergies.checked = params.get('synergies') !== 'none';
  }

  function updateDamage() {
    if (!damageControls) return;
    const points = damagePoints.valueAsNumber;
    const preset = maxSynergies.checked ? 'max' : 'none';
    for (const {row, data} of damageRows) {
      for (const output of row.querySelectorAll('[data-damage-side]')) {
        const skill = data[output.dataset.damageSide];
        if (!skill) {
          output.textContent = '—';
          continue;
        }
        const level = Number.isFinite(points) ? Math.min(skill.cap, Math.max(1, Math.trunc(points))) : skill.cap;
        const lines = [tUi('skills.damage_points_line', '{level} hard points', {level})];
        for (const component of skill.components) {
          const [min, max] = component.presets[preset][level - 1];
          lines.push(`${component.label} ${min}–${max}`);
        }
        if (skill.omitted.length) {
          lines.push(tUi('skills.damage_unavailable', 'Unavailable here: {list}', {list: skill.omitted.join(', ')}));
        }
        output.textContent = lines.join('\n');
      }
      row.hidden = false;
    }
  }

  function apply() {
    const mastSearch = document.querySelector('#mast-search-input');
    if (mastSearch) mastSearch.value = search.value;
    const terms = (search ? search.value : '').toLowerCase().trim().split(/\s+/).filter(Boolean);
    const statusVal = status ? status.value : 'all';
    let visible = 0;
    for (const card of cards) {
      const haystack = card.dataset.search.toLowerCase();
      card.hidden = !terms.every(term => haystack.includes(term)) ||
        (statusVal !== 'all' && statusVal !== card.dataset.status) ||
        (procSplash?.checked && card.dataset.procSplash !== '1') ||
        (procStriking?.checked && card.dataset.procStriking !== '1') ||
        (procAttack?.checked && card.dataset.procAttack !== '1') ||
        (procKill?.checked && card.dataset.procKill !== '1');
      if (!card.hidden) visible++;
    }
    for (const link of jumpLinks) {
      const targetCard = cardById.get(link.dataset.jumpTarget);
      if (targetCard) link.hidden = targetCard.hidden;
    }
    for (const group of skillGroups) {
      const groupCards = [...group.querySelectorAll('[data-skill-card]')];
      const visibleInGroup = groupCards.filter(c => !c.hidden).length;
      group.hidden = groupCards.length > 0 && visibleInGroup === 0;
      const countBadge = group.querySelector('.skill-tree-count');
      if (countBadge) countBadge.textContent = String(visibleInGroup);
    }
    updateToggleAllLabel();
    if (jumpCountEl) jumpCountEl.textContent = String(visible);
    const resultsEl = root.querySelector('#skill-results');
    if (resultsEl) {
      resultsEl.textContent = tUi('skills.visible_count', '{visible} of {total} skills', {
        visible,
        total: cards.length,
      });
    }
    const emptyEl = root.querySelector('#skill-empty');
    if (emptyEl) emptyEl.hidden = visible !== 0;
    const url = new URL(location.href);
    for (const [name, val, fallback] of [
      ['q', search ? search.value.trim() : '', ''],
      ['status', statusVal, 'all'],
      ['splash', procSplash?.checked ? '1' : '', ''],
      ['striking', procStriking?.checked ? '1' : '', ''],
      ['attack', procAttack?.checked ? '1' : '', ''],
      ['kill', procKill?.checked ? '1' : '', ''],
    ]) {
      if (val === fallback) url.searchParams.delete(name);
      else url.searchParams.set(name, val);
    }
    if (damageControls) {
      if (damagePoints.value && damagePoints.validity.valid) url.searchParams.set('points', damagePoints.value);
      else url.searchParams.delete('points');
      if (maxSynergies.checked) url.searchParams.delete('synergies');
      else url.searchParams.set('synergies', 'none');
    }
    if (url.href !== location.href) history.replaceState(null, '', url);
  }
  function updateToggleAllLabel() {
    if (!toggleAllBtn) return;
    const visibleDetails = cards.filter(c => !c.hidden && c.tagName === 'DETAILS');
    const allOpen = visibleDetails.length > 0 && visibleDetails.every(c => c.open);
    toggleAllBtn.textContent = allOpen
      ? (toggleAllBtn.dataset.collapseLabel || 'Collapse all')
      : (toggleAllBtn.dataset.expandLabel || 'Expand all');
  }
  if (toggleAllBtn) {
    toggleAllBtn.addEventListener('click', () => {
      const visibleDetails = cards.filter(c => !c.hidden && c.tagName === 'DETAILS');
      const allOpen = visibleDetails.length > 0 && visibleDetails.every(c => c.open);
      for (const card of visibleDetails) card.open = !allOpen;
      updateToggleAllLabel();
    });
  }
  function openAncestorDetails(el) {
    for (let node = el; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
  }
  for (const link of jumpLinks) {
    link.addEventListener('click', () => {
      const targetCard = cardById.get(link.dataset.jumpTarget);
      if (targetCard) {
        openAncestorDetails(targetCard);
        updateToggleAllLabel();
      }
      if (jumpPanel && isMobile()) jumpPanel.open = false;
    });
  }
  search?.addEventListener('input', apply);
  status?.addEventListener('change', apply);
  procSplash?.addEventListener('change', apply);
  procStriking?.addEventListener('change', apply);
  procAttack?.addEventListener('change', apply);
  procKill?.addEventListener('change', apply);
  if (damageControls) {
    damageControls.addEventListener('input', () => {
      updateDamage();
      apply();
    });
    damageControls.addEventListener('change', () => {
      updateDamage();
      apply();
    });
  }
  root.querySelector('#skill-reset-filters')?.addEventListener('click', () => {
    if (search) search.value = '';
    if (status) status.value = 'all';
    if (procSplash) procSplash.checked = false;
    if (procStriking) procStriking.checked = false;
    if (procAttack) procAttack.checked = false;
    if (procKill) procKill.checked = false;
    if (damageControls) {
      damagePoints.value = '';
      maxSynergies.checked = true;
      updateDamage();
    }
    apply();
  });
  function revealHash() {
    const id = decodeURIComponent(location.hash.slice(1));
    const target = cards.find(card => card.id === id);
    if (!target) return;
    if (target.hidden) {
      if (search) search.value = '';
      if (status) status.value = 'all';
      if (procSplash) procSplash.checked = false;
      if (procStriking) procStriking.checked = false;
      if (procAttack) procAttack.checked = false;
      if (procKill) procKill.checked = false;
      apply();
    }
    openAncestorDetails(target);
    updateToggleAllLabel();
    target.scrollIntoView({block: 'start'});
  }
  window.addEventListener('hashchange', revealHash);
  if (typeof document.addEventListener === 'function') {
    document.addEventListener('wiki:localechange', apply);
  }
  updateDamage();
  apply();
  if (location.hash) revealHash();
})();

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const COMMON_JS_CODE = fs.readFileSync(path.join(__dirname, '../scripts/d2lib/wiki_assets/common.js'), 'utf8');
const SKILLS_JS_PATH = path.join(__dirname, '../scripts/d2lib/wiki_assets/skills.js');
const SKILLS_JS_CODE = fs.readFileSync(SKILLS_JS_PATH, 'utf8');

function enStrings() {
  return {
    'class.pal': 'Paladin',
    'tab.pal.3': 'Combat Skills',
    Skillname102: 'Holy Bolt',
    'tt:SkillLD102': 'Fires a bolt of holy energy.',
    'elem.mag': 'Magic',
    'eff:hb:1': 'Magic Damage',
    'syn:hb1': '+50% Magic Damage per Level',
    'syn:hb0': '+25% Magic Damage per Level',
    Skillname112: 'Blessed Hammer',
  };
}

function koStrings() {
  return {
    'class.pal': '성기사',
    'tab.pal.3': '전투 기술',
    Skillname102: '신성한 빛줄기',
    'tt:SkillLD102': '신성한 빛줄기를 발사합니다.',
    'elem.mag': '마법',
    'eff:hb:1': '마법 피해',
    'syn:hb1': '레벨당 마법 피해 +50%',
    'syn:hb0': '레벨당 마법 피해 +25%',
    Skillname112: '축복받은 망치',
  };
}

function samplePayload() {
  return {
    schema_version: 1,
    summary: { class_count: 1, skill_count: 1 },
    classes: [
      {
        class_id: 'pal',
        class_slug: 'paladin',
        name_key: 'class.pal',
        fallback_name: 'Paladin',
        skill_count: 1,
        has_damage: true,
        groups: [
          { key: '3', tab_key: 'tab.pal.3', fallback_title: 'Tree 3', skill_slugs: ['holy-bolt'] },
        ],
        skills: [
          {
            id: 'Holy Bolt',
            slug: 'holy-bolt',
            name_key: 'Skillname102',
            fallback_name: 'Holy Bolt',
            skill_page: '3',
            req_level: 6,
            status: 'modified',
            display_status: 'modified',
            tooltip_old_key: 'tt:SkillLD102',
            tooltip_new_key: 'tt:SkillLD102',
            facts: [
              { key: 'mana', record_key: '', old: '4', new: '2', old_key: '', new_key: '', status: 'changed' },
              { key: 'etype', record_key: '', old: 'mag', new: 'mag', old_key: 'elem.mag', new_key: 'elem.mag', status: 'same' },
            ],
            proc_rows: [
              { key: 'melee_splash', old: 'No (missile)', new: 'No (missile)', status: 'unchanged' },
            ],
            classic_proc_rows: [
              { key: 'melee_splash', value: 'No (missile)', triggers: false },
            ],
            proc_flags: { melee_splash: '0', on_striking: '0', on_attack: '0', on_kill: '0' },
            proc_blocked_notable: false,
            formula_rows: [
              { key: 'par1', label: 'par1', old: '25', new: '50', status: 'changed', old_note: 'Old syn', new_note: 'New syn' },
            ],
            synergy_rows: [
              { skill_key: 'Skillname112', fallback_skill: 'Blessed Hammer', old_syn_key: 'syn:hb0', new_syn_key: 'syn:hb1', status: 'changed' },
            ],
            classic_synergies: [
              { skill_key: 'Skillname112', fallback_skill: 'Blessed Hammer', syn_key: 'syn:hb1' },
            ],
            classic_effects: [
              {
                label_key: 'eff:hb:1',
                fallback_label: 'Magic Damage',
                scaling: 'Linear (+5)',
                l1: '16-24',
                l10: '52-69',
                l20: '100-125',
                l20_soft10: '150-180',
                limit: '--',
                formula: 'EMin..EMax',
              },
            ],
            mechanic_rows: [
              { category: 'delivery', label: 'Pierce', value: 'Pierce enabled' },
            ],
            damage: {
              old: {
                cap: 20,
                components: [{ code: 'mag', label_key: 'elem.mag', fallback_label: 'Magic', presets: { max: Array(20).fill([10, 20]), none: Array(20).fill([5, 10]) } }],
                omitted: [],
              },
              new: {
                cap: 20,
                components: [{ code: 'mag', label_key: 'elem.mag', fallback_label: 'Magic', presets: { max: Array(20).fill([30, 60]), none: Array(20).fill([16, 24]) } }],
                omitted: [],
              },
            },
            in_current: true,
            work_in_progress: false,
          },
        ],
      },
    ],
  };
}

function makeControl(value = '', extra = {}) {
  const listeners = {};
  return {
    value,
    valueAsNumber: value ? Number(value) : NaN,
    checked: Boolean(extra.checked),
    hidden: false,
    dataset: extra.dataset || {},
    options: extra.options || [],
    addEventListener(ev, fn) {
      listeners[ev] = listeners[ev] || [];
      listeners[ev].push(fn);
    },
    trigger(ev) {
      (listeners[ev] || []).forEach((fn) => fn());
    },
    ...extra,
  };
}

function createSandbox({ selectors, selectorAll = {}, search = '', payload, enPack, koPack }) {
  let activeLocale = 'enUS';
  const fetchCalls = [];
  const docListeners = {};

  const stringsScript = { textContent: JSON.stringify(enPack) };

  const sandbox = {
    console,
    URLSearchParams,
    Set,
    Map,
    Number,
    Array,
    window: {
      location: { search, href: 'https://example.test/classes/paladin/', hash: '' },
      addEventListener() {},
      WikiI18n: {
        getLocale: () => activeLocale,
        getDefaultLocale: () => 'enUS',
        tUi: (key, fallback, vars) => {
          let text = String(fallback ?? key);
          if (vars) {
            Object.entries(vars).forEach(([k, v]) => {
              text = text.replaceAll(`{${k}}`, String(v ?? ''));
            });
          }
          return text;
        },
      },
    },
    document: {
      readyState: 'complete',
      body: { dataset: { locale: 'enUS', siteRoot: '../../', assetRoot: '../../' } },
      querySelector: (sel) => {
        if (sel === '#skills-strings') return stringsScript;
        return selectors[sel] || null;
      },
      querySelectorAll: (sel) => selectorAll[sel] || [],
      addEventListener: (ev, fn) => {
        docListeners[ev] = fn;
      },
    },
    fetch: async (url) => {
      fetchCalls.push(url);
      if (url.endsWith('.json') && url.includes('koKR')) return { ok: true, json: async () => koPack };
      if (url.endsWith('.json') && url.includes('enUS')) return { ok: true, json: async () => enPack };
      if (url.endsWith('data/skills.json')) return { ok: true, json: async () => payload };
      return { ok: false, status: 404 };
    },
  };
  sandbox.window.document = sandbox.document;
  vm.runInNewContext(`${COMMON_JS_CODE}\n${SKILLS_JS_CODE}`, sandbox);

  async function dispatchLocaleChange(nextLocale) {
    activeLocale = nextLocale;
    sandbox.document.body.dataset.locale = nextLocale;
    if (docListeners['wiki:localechange']) {
      await docListeners['wiki:localechange']({ detail: { locale: nextLocale } });
    }
  }

  return { sandbox, fetchCalls, dispatchLocaleChange };
}

test('skills.js classes portal renders localized class names and swaps locales without refetching', async () => {
  const rootEl = {
    innerHTML: '',
    dataset: {
      skillsUrl: '../data/skills.json',
      skillsStringsRoot: '../assets/locales/skills/',
    },
  };
  const search = makeControl('');

  const { fetchCalls, dispatchLocaleChange } = createSandbox({
    selectors: { '#classes-root[data-skills-url]': rootEl, '#classes-search': search },
    payload: samplePayload(),
    enPack: enStrings(),
    koPack: koStrings(),
  });

  await new Promise((r) => setTimeout(r, 15));

  assert.equal(fetchCalls.filter((u) => u.endsWith('data/skills.json')).length, 1);
  assert.match(rootEl.innerHTML, /Paladin/);
  assert.match(rootEl.innerHTML, /1 skills/);

  await dispatchLocaleChange('koKR');
  assert.equal(fetchCalls.filter((u) => u.endsWith('data/skills.json')).length, 1);
  assert.match(rootEl.innerHTML, /성기사/);
});

test('skills.js compact view renders trees, scaling tables, mechanics, synergies, and swaps locales', async () => {
  const rootEl = {
    innerHTML: '',
    dataset: {
      skillsUrl: '../../data/skills.json',
      skillsStringsRoot: '../../assets/locales/skills/',
      classId: 'pal',
      skillView: 'compact',
      oldLabel: 'Retail',
      newLabel: 'BKDiablo',
    },
    querySelectorAll: () => [],
  };
  const search = makeControl('');
  const resultsEl = { textContent: '' };

  const { fetchCalls, dispatchLocaleChange } = createSandbox({
    selectors: {
      '#skills-root[data-skills-url]': rootEl,
      '#skill-search': search,
      '#skill-results': resultsEl,
    },
    payload: samplePayload(),
    enPack: enStrings(),
    koPack: koStrings(),
  });

  await new Promise((r) => setTimeout(r, 15));

  assert.equal(resultsEl.textContent, '1 of 1 skills');
  assert.match(rootEl.innerHTML, /Combat Skills/);
  assert.match(rootEl.innerHTML, /Holy Bolt/);
  assert.match(rootEl.innerHTML, /Magic Damage/);
  assert.match(rootEl.innerHTML, /Blessed Hammer/);

  await dispatchLocaleChange('koKR');
  assert.equal(fetchCalls.filter((u) => u.endsWith('data/skills.json')).length, 1);
  assert.match(rootEl.innerHTML, /전투 기술/);
  assert.match(rootEl.innerHTML, /신성한 빛줄기/);
  assert.match(rootEl.innerHTML, /마법 피해/);
  assert.match(rootEl.innerHTML, /축복받은 망치/);
});

test('skills.js cards view renders diffs, damage preview controls, status filter, and swaps locales', async () => {
  const rootEl = {
    innerHTML: '',
    dataset: {
      skillsUrl: '../../../data/skills.json',
      skillsStringsRoot: '../../../assets/locales/skills/',
      classId: 'pal',
      skillView: 'cards',
      oldLabel: 'Retail',
      newLabel: 'BKDiablo',
    },
    querySelectorAll: () => [],
  };
  const statusSelect = makeControl('all');
  const damageControls = makeControl('');
  const damagePoints = makeControl('', { valueAsNumber: NaN });
  const maxSynergies = makeControl('', { checked: true });
  const resultsEl = { textContent: '' };

  const { fetchCalls, dispatchLocaleChange } = createSandbox({
    selectors: {
      '#skills-root[data-skills-url]': rootEl,
      '#skill-status': statusSelect,
      '#skill-results': resultsEl,
      '[data-damage-controls]': damageControls,
      '#skill-damage-points': damagePoints,
      '#skill-max-synergies': maxSynergies,
    },
    payload: samplePayload(),
    enPack: enStrings(),
    koPack: koStrings(),
  });

  await new Promise((r) => setTimeout(r, 15));

  assert.equal(damageControls.hidden, false);
  assert.match(rootEl.innerHTML, /20 hard points/);
  assert.match(rootEl.innerHTML, /Magic 30–60/);

  // Toggle max synergies off and pick 5 hard points
  damagePoints.value = '5';
  damagePoints.valueAsNumber = 5;
  maxSynergies.checked = false;
  damageControls.trigger('input');
  assert.match(rootEl.innerHTML, /5 hard points/);
  assert.match(rootEl.innerHTML, /Magic 16–24/);

  await dispatchLocaleChange('koKR');
  assert.equal(fetchCalls.filter((u) => u.endsWith('data/skills.json')).length, 1);
  assert.match(rootEl.innerHTML, /신성한 빛줄기/);
  assert.match(rootEl.innerHTML, /마법 16–24/);
  assert.match(rootEl.innerHTML, /축복받은 망치/);
});

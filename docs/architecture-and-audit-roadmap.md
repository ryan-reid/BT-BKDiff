# Architecture & Data Audit Roadmap

> **Prerequisite:** Finalize and merge PR `#149` (`fix/retail-tsv-parsing-audit`) so all workstreams build on the audited Retail TSV baseline.
>
> **Companion Plans:** See [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) for layer contracts and [`docs/retail-data-audit-plan.md`](retail-data-audit-plan.md) for the domain-by-domain Retail data audit checklist.

This roadmap sequences the remaining engineering work to bring `BT-BKDiff` to strict 3-layer purity, true 1-pass multi-locale execution, swappable frontend cleanliness, and D2MOO / published-source (`diablo2.io`, Amazon Basin) parity across all 11 wiki domains.

## Execution Status

| Workstream | Scope | PR / Branch |
|---|---|---|
| **Workstream 1** | True 1-pass multi-locale pipeline (`D2Repository.with_locale`, `build_canonical` / `build_locale_overlay`) | `#150` (`arch/one-pass-multilocale-pipeline`) |
| **Workstream 2A & 2C** | Pure `domain/`, shared `WikiCommon` (`common.js`), remaining JS i18n keys | `#151` (`arch/purify-domain-and-js-common`) |
| **Workstream 3** | D2MOO rolled stats, shield `BlockFactor`, `dmg-elem` parity, rune summing, `test_retail_item_parity.py` | `#152` (`feat/d2moo-item-math-and-parity`) |
| **Workstream 2B** | Modular `wiki/slices/` mixins, drain `builders.py` allowlist, retire dead `services/skill_*` shims, tightened AST checks | `#153` (`arch/modularize-wiki-and-drain-allowlist`) |
| **Workstream 4** | Phases 1–6 Retail audit fixes (`func 19` charged scaling, `Darkfear` drop exclusion, `jaJP` skill tabs, 47/47 raw coverage) | `#154` (`fix/retail-domain-audit-phases-1-6`) |
| **Workstream 5** | Steady-state `ARCHITECTURE.md`, audit completion docs, full Node `.cjs` CI gate | `#155` (`docs/architecture-steady-state-and-ci-gates`) |

---

## Workstream 1 — Wire True 1-Pass Multi-Locale Execution

**Goal:** Run Backend TSV loading and Business domain analysis **exactly once** per baseline (`Retail` / `BKDiablo` / `BTDiablo`), then emit all 13 locale packs by resolving strings only — removing the repeated `WikiGenerator.build_site()` runs per locale.

### Key Changes
1. **Zero-I/O locale switching in `scripts/d2lib/repository.py`:**
   - Parse string JSON directories once and expose `D2Repository.with_locale(locale)` sharing parsed Excel row caches and canonical `enUS` strings while repopulating only `strings`, `exact_strings`, and `fallback_to_en_keys` for the target locale.
2. **Split `WikiContentBuilder` in `scripts/d2lib/wiki/generator.py` into two phases:**
   - `build_canonical()` — loads TSVs once (`load_*`), runs all 11 Business analyzers (`compare_*` / `analyze_*` / `build_*`) once, writes all locale-neutral `data/*.json` + icons/assets + HTML shells once, and returns a lightweight `_CanonicalWikiAnalysis` bundle holding domain reports and referenced string-key metadata.
   - `build_locale_overlay(canonical)` — swaps only string catalogs via `repo.with_locale(locale)` and `WikiTranslator(locale)`, invokes the 13 `resolve_*_strings(...)` functions in `scripts/d2lib/data/*.py`, emits lightweight page slot contexts for `LocaleSlotEnvironment`, and populates `site["domain_strings"]` / `site["ui_strings"]`.
   - Ensure `recipes` and `references` register into `site["domain_strings"]` cleanly (and guard shared `assets/locales/...` emission on `emit_shared_assets`) so multi-locale builds preserve all 11 domain string packs.
3. **Rewire `scripts/cli/generate_wiki.py`:**
   - Replace per-locale full `WikiGenerator.build_site()` calls in `_render_secondary_locale` with `build_canonical()` once and `build_locale_overlay(canonical)` for each secondary locale.
   - Execute secondary locale overlays cleanly (sequentially or with `ThreadPoolExecutor`) without process-spawning / re-reading TSVs.

### Verification
- `D2Repository.with_locale()` test proving byte-identical string tables vs fresh loads while sharing Excel caches.
- 1-pass call-counter test wrapping all domain analyzers to prove each executes **1×** (or **2×** with `--compare-bt`) during a multi-locale build (`enUS`, `koKR`, `frFR`).
- Multi-locale Retail benchmark confirming sub-second secondary locale passes and valid JSON output across all 11 `assets/locales/<domain>/{locale}.json` packs.

---

## Workstream 2 — Close Layer Leaks, Drain Allowlists & Delete Legacy `services/`

**Goal:** Achieve strict 3-layer purity (`data/` → `domain/` → `wiki/` + `wiki_assets/`), eliminate the dual-architecture maintenance burden, and make the frontend cleanly swappable.

### 2A. Purify Business (`scripts/d2lib/domain/`)
- Move pure D2 business helpers out of `services/` into `domain/`:
  - `collapse_raw_properties` and `_MISSING_PROPERTY_GROUP_FALLBACKS` (imported by `domain/items.py`, `domain/bases.py`, `domain/history.py`) → `scripts/d2lib/domain/properties.py` (or `game_math.py`).
  - `services/skill_damage.py`, `services/skill_mechanics.py`, `services/skill_procs.py` (imported by `domain/skills.py`) → `scripts/d2lib/domain/`.
- Tighten `tests/test_architecture_boundaries.py` to forbid `d2lib.services` imports inside `scripts/d2lib/domain/`.

### 2B. Drain `WIKI_RAW_ROW_ALLOWLIST` & Break Up `wiki/generator.py`
- Migrate `wiki/history_comparison.py` and `wiki/history.py` off `ItemAnalyzerService` / `BaseItemAnalyzerService` / `MiscAnalyzerService` / `wiki.comparison` onto `data/` + `domain/` DTOs.
- Migrate `ItemIconExporter` off `raw_row` onto typed `ItemRecord`/`BaseRecord` fields (`code`, `invfile`, `unique_invfile`, `set_invfile`) and extract to `wiki/icons.py`.
- Replace remaining legacy service calls in `wiki/generator.py` (`CubeAnalyzerService`, `ReferenceAnalyzerService`, `SkillAnalyzerService`, `RecipePresentationBuilder`, `ItemDataService`, `ItemTypeTaxonomy`, `wiki.comparison.affix_card_contexts`) and `wiki/affix_functions.py` with `data/` + `domain/` APIs.
- Split the monolithic `wiki/generator.py` into focused modules (`wiki/orchestrator.py`, `wiki/page_emitter.py`, `wiki/asset_emitter.py`).
- Port or retire standalone CLI scripts in `scripts/cli/` still importing legacy `services/` / `wiki.item_helpers`, then delete dead legacy modules (`wiki/builders.py`, `wiki/comparison.py`, `wiki/item_helpers.py`, and dead analyzers in `scripts/d2lib/services/`).

### 2C. Frontend JS Hygiene (`scripts/d2lib/wiki_assets/`)
- Extract duplicated `escapeHtml`, `normalizeText`, `tUi`, `activeLocaleCode`, `resolveString`, `createStringsLoader`, and `highlightComparison` into a shared `scripts/d2lib/wiki_assets/common.js`.
- Move hardcoded English UI labels in `wiki_assets/skills.js` and `wiki_assets/bases.js` into `JS_UI_KEYS` / `data/wiki_locales/*.json`.
- Retire DOM-diffing `wiki/locale_packs.py` wherever pages are purely JSON + string-pack driven.

### Verification
- `WIKI_RAW_ROW_ALLOWLIST == frozenset()` and `WIKI_EXCEL_TABLE_ALLOWLIST == frozenset()` in `tests/test_architecture_boundaries.py`.
- Zero `domain -> services` imports and zero `wiki -> services` imports (AST-enforced).

---

## Workstream 3 — Close Remaining D2MOO & `diablo2.io` Item Accuracy Gaps

**Goal:** Bring the 5 audited item domains (Uniques, Sets, Runewords, Bases, Gems/Runes) from accurate raw property text to full D2MOO / `diablo2.io` stat-card parity with automated golden tests.

### 3A. D2MOO Rolled Item Stat Formulas (`game_math.py` + `domain/items.py` + `data/bases.py`)
1. **Final Rolled Defense:** Implement D2MOO `ITEMS_RollArmorDefense` (`maxac + 1` whenever `% Enhanced Defense` is present, Ethereal `int(base * 1.5)` before `%ED`, flat `+Defense`, plus `/lvl` scaling note) → emit `rolled_defense: {min, max}`.
2. **Final Rolled Weapon Damage:** Apply Ethereal `1.5×`, `%ED`, and flat `+min`/`+max` across 1H / 2H / Throw while keeping Grief-style flat `+Damage` distinct → emit `rolled_damage`.
3. **Final Rolled Requirements:** Apply `ease` (`req%`, truncated per D2MOO) and Ethereal `-10` Str / `-10` Dex → emit `rolled_req_str` / `rolled_req_dex`.
4. **Shield `BlockFactor`:** Load `charstats.txt -> BlockFactor` in `data/bases.py` and emit class-adjusted block percentages alongside raw `armor.txt` `block`.

### 3B. Property Resolution & Runeword Totals
1. **Fix `dmg-elem` vs `dmg-cold` parity:** Align `func7=17` (`coldlength`) handling between `dmg-elem` (`Famine`, `Harmony`) and `dmg-cold` per D2MOO `PROPERTIES_AssignProperty`.
2. **Summed Runeword + Rune Totals:** Combine duplicate socketed rune effects (e.g. `Phoenix` `Vex+Vex+Lo+Jah`) and emit combined runeword+rune totals alongside individual rune breakdowns in `data/runewords.json`.
3. **Resolve open `#148` D2MOO display-group divergences (table-driven):**
   - Use `itemstatcost.txt -> dgrp` / `dgrpfunc` / `dgrpstrpos` to fold equal `str`/`dex`/`vit`/`enr` (`Harlequin Crest`) and split `*-min`/`*-max` pairs (`SoJ`, `Eye of Etlich`, gems, `Bladebone`, `Hellclap`).
   - Respect `itemstatcost.txt -> descpriority == 0` / empty `descfunc` so internal-only modifiers (`bloody`, `dur`, `state=monsterset`) do not emit bogus affix lines.
   - Surface arrow skill levels (`magicarrow`, `explosivearrow`) and `rep-quant` / `rep-dur` intervals (`100 / par` seconds).

### 3C. Golden D2MOO / `diablo2.io` Parity Test Suite (`tests/test_retail_item_parity.py`)
- Lock ~25–30 canonical Retail edge-case items (`Harlequin Crest`, `Arkaine's Valor`, `Grief`, `Phoenix`, `Lightsabre`, `Boneslayer Blade`, `Snowclash`, `Tomb Reaver`, `Blade of Ali Baba`, `Heaven's Light`, `Rattlecage`, `Aldur's Rhythm`, `Trang-Oul's Avatar`, `Herald of Zakarum`, `Famine`, `Kuko Shakaku`, `Cold Rupture`, `1x2` vs `1x3` Sorceress Orbs, Shrunken Head automagic poison, `Stone of Jordan`).

---

## Workstream 4 — Audit Remaining 6 Wiki Domains

Execute [`docs/retail-data-audit-plan.md`](retail-data-audit-plan.md) Phases 1–6 (each phase = audit script + filed findings + targeted fixes + regression tests):

1. **Phase 1 — Skills (`skills.txt`, `skilldesc.txt`, `missiles.txt`):** `HitShift` (`>> 8`), piecewise L1/L10/L20/L28+ scaling, synergy `calc` formulas, `len` frames → seconds, summon stats, D2R 2.4+ / Warlock skills.
2. **Phase 2 — Affixes & Automagic (`magicprefix`, `magicsuffix`, `automagic`, `rareprefix`, `raresuffix`):** `spawnable`, `rare`, `itype`/`etype` taxonomy filtering, `group` exclusivity, `alvl` vs `rlvl`, `affix_functions`.
3. **Phase 3 — Cube Recipes (`cubemain.txt`):** `enabled == 1`, `version`, `ladder`, `numinputs`, input/output qualifiers, `ilvl`/`plvl` formulas.
4. **Phase 4 — Areas, Bestiary & Drops (`levels.txt`, `monstats.txt`, `superuniques.txt`, `treasureclassex.txt`, `itemratio.txt`):** Normal/NM/Hell `mlvl` (`MonLvlEx`), `NoDrop` scaling, TC recursion & upgrade chains, immunities/resists, Terror Zones.
5. **Phase 5 — Mercenaries & Misc (`hireling.txt`, `misc.txt`, `charstats.txt`):** Normal/NM/Hell hireling stat & skill curves, charms, potions, quest/token items.
6. **Phase 6 — All 13 Locales & Live Browser Verification:** Full 13-locale 1-pass build, missing key audit, leaked English check, D2R gender/plural tags (`[ms]`/`[fs]`/`[pl]`), and live DOM verification.

---

## Workstream 5 — Final Documentation & Permanent CI Guardrails

- Update [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) to reflect the completed 1-pass, zero-allowlist steady state.
- Ensure CI gates on:
  - `tests/test_architecture_boundaries.py` (0 allowlists, no `domain -> services`, no `wiki -> services`)
  - 1-pass multi-locale execution call-counter test
  - `tests/test_retail_item_parity.py` + domain audit regression tests
  - Full Python `unittest` suite + Node `.cjs` JS renderer suite

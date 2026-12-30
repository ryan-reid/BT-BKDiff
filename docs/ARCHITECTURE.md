# Architecture Gold Path

This document defines the target architecture for `BT-BKDiff` and the contract that all new vertical slices and refactors must follow.

## Core Goal

Enforce a strict three-layer separation — **Backend**, **Business**, and **Presentation** — grounded in **SOLID**, **KISS**, and **SRP**:

1. **Single-pass domain analysis:** Game analysis and diffing run **once** against locale-neutral records, never repeated per language.
2. **Swappable frontend:** Presentation receives complete, versioned JSON (`data/<domain>.json`) + locale string maps (`assets/locales/<domain>/{locale}.json`). Changing UI markup, switching frameworks, or changing how locales swap requires **zero changes** to Backend or Business.
3. **Single source of truth:** Each D2 rule, formula, or join lives in one place with shallow, single-purpose functions and typed DTOs.

---

## Layer Boundaries & Contracts

```text
[1. Backend: scripts/d2lib/data/ + d2lib/repository.py]
    TSVs + binary D2 assets --> Frozen typed DTOs (load_<domain>_*)
    String catalogs          --> resolve_<domain>_strings (via resolve_string_keys)
        |
        v  (locale-neutral dataclasses)
[2. Business: scripts/d2lib/domain/]
    Pure D2 math, progression formulas, and baseline comparisons
    Emits versioned, locale-neutral JSON (schema_version, string_keys, facts)
        |
        v  (Hard JSON contract: data/<domain>.json + assets/locales/<domain>/{locale}.json)
[3. Presentation: scripts/d2lib/wiki/, wiki_templates/, wiki_assets/]
    Thin locale_slot HTML shells + client-side JS renderers (or CLI/MediaWiki exporters)
    Formats numbers, diff highlights, localized text, search/filters, and locale swaps
```

### Layer 1: Backend (`scripts/d2lib/data/`)
- **Owns:** Reading TSV tables, joining related source rows (e.g. `hireling` + `monstats` + `skills` + `skilldesc`), coercing primitives into immutable `@dataclass(frozen=True)` DTOs, and resolving raw D2R string-table keys (`resolve_string_keys`).
- **Forbidden:**
  - Gameplay calculations, growth formulas, balance heuristics, or diff/comparison status logic.
  - HTML escaping/markup, CSS classes, URL slugs/routes, or UI copy.
  - Importing `d2lib.domain`, `d2lib.services`, `d2lib.wiki`, `jinja2`, `markupsafe`, or `html`.

### Layer 2: Business (`scripts/d2lib/domain/`)
- **Owns:** Pure D2 engine mechanics (damage, poison duration/bitrates, breakpoint scaling, eligibility rules, entity comparisons) over Backend DTOs.
- **Emits:** Versioned, locale-neutral JSON-serializable reports containing IDs, numbers, canonical enums, status flags, `string_keys`, and `None` for absent values (never UI display glyphs like `"—"`).
- **Forbidden:**
  - Accepting a `locale` parameter or importing `D2Repository`.
  - Calling `get_excel_table`, `resolve_localized_string`, or `get_string`.
  - Emitting HTML markup, URLs/routes, UI search strings (`search_text`), or pre-baked localized prose.
  - Importing `d2lib.services`, `d2lib.wiki`, `jinja2`, `markupsafe`, or `html`.

### Layer 3: Presentation (`scripts/d2lib/wiki/`, `wiki_templates/`, `wiki_assets/`)
- **Owns:**
  - Orchestrating Backend loaders + Business analyzers once per baseline build (`data/<domain>.json`), exporting referenced per-locale string packs (`assets/locales/<domain>/{locale}.json` via `site["domain_strings"]`), and registering static UI keys in `JS_UI_KEYS`.
  - Thin Jinja HTML shells wrapped in `locale_slot` (`DIRECT_LOCALE_TEMPLATES`) + vanilla JS modules (`scripts/d2lib/wiki_assets/<domain>.js`) that fetch domain JSON once and re-render in place when `wiki:localechange` fires.
- **Forbidden in new/migrated modules:**
  - Reading raw TSVs via `get_excel_table(...)` or inspecting `raw_row` dicts.
  - Implementing D2 math, progression scaling, or baseline diffing in Python presentation code (`generator.py`) or JavaScript.

---

## Domain Slice Contract Checklist

Every migrated domain slice follows the same plug-and-play pattern:

1. **Backend:** `scripts/d2lib/data/<domain>.py` with `load_*` -> `@dataclass(frozen=True)` and `resolve_<domain>_strings(...)` delegating to `d2lib.data.strings.resolve_string_keys`.
2. **Business:** `scripts/d2lib/domain/<domain>.py` with `compare_*` -> frozen report dataclass implementing `.to_dict()` (including `"schema_version"`, `"string_keys"`, summary, and structured domain records).
3. **Python Presentation Wiring:**
   - Thin `_write_<domain>_pages` method in `WikiContentBuilder` writing `data/<domain>.json`, populating `self.site.setdefault("domain_strings", {})["<domain>"]`, and emitting `assets/locales/<domain>/{locale}.json` when `emit_shared_assets` is true.
   - `scripts/cli/generate_wiki.py` automatically merges `domain_strings` across baselines (Retail + BT) and writes per-locale JSON files cleanly for single- and multi-locale builds.
   - Static UI chrome keys added to `JS_UI_KEYS` in `d2lib/wiki/i18n.py`; thin template added to `DIRECT_LOCALE_TEMPLATES` in `d2lib/wiki/locale_slots.py`.
4. **Web Presentation:**
   - Thin HTML shell in `scripts/d2lib/wiki_templates/<domain>.html` using unique `locale_slot` keys for static chrome, inline `#<domain>-strings` bootstrap JSON, and `<script src=".../assets/<domain>.js" defer>`.
   - Zero-bundler JS renderer in `scripts/d2lib/wiki_assets/<domain>.js` fetching `data/<domain>.json` once, switching locales on `wiki:localechange`, and keeping filters/anchors intact.

---

## Code Review & PR Checklist (SOLID / KISS / SRP)

Before approving or merging any PR, reviewers and agents must verify:

- [ ] **Layer Purity:** Does any code in `d2lib/data/` contain formulas or diffs? Does any code in `d2lib/domain/` accept `locale` or format strings/HTML? Does any new code in `d2lib/wiki/` read `get_excel_table` or `raw_row`?
- [ ] **Automated Boundary Ratchet:** Does `python -m unittest tests/test_architecture_boundaries.py` pass without growing `WIKI_EXCEL_TABLE_ALLOWLIST` or `WIKI_RAW_ROW_ALLOWLIST`?
- [ ] **1-Pass Locale Parity:** Does `python -m unittest tests/test_multilocale_wiki_build.py` confirm every domain analyzer executes **1x** per baseline across multi-locale builds?
- [ ] **Locale-Neutrality Test:** Does the slice's unit test prove `compare_*()` output is byte-identical across different repository locales (e.g., `enUS` vs `deDE`)?
- [ ] **Single-Responsibility Sizing:** Are functions and modules focused and easy to read (no God classes, no duplicated formatting helpers across backend/business/JS)?
- [ ] **Ratchet Shrinkage:** When migrating a legacy slice out of `d2lib/services/` or `WikiContentBuilder`, were legacy helpers removed and allowlists tightened where possible?

---

## Steady-State Pipeline & Guardrails

### 1-Pass Multi-Locale Pipeline
- **`scripts/d2lib/repository.py` (`D2Repository.with_locale(locale)`):** Caches parsed TSV Excel tables and raw string catalogs once per repository instance, spawning lightweight locale views without re-reading TSVs or binary assets.
- **`scripts/d2lib/wiki/generator.py` (`WikiContentBuilder`):**
  - `build_canonical()` loads Backend DTOs once, runs all 11 Business analyzers once (`_CanonicalWikiAnalysis`), writes locale-neutral `data/*.json` + HTML shells + icons once, and returns referenced metadata.
  - `build_locale_overlay(canonical)` resolves strings via `resolve_<domain>_strings(...)` and emits `assets/locales/<domain>/{locale}.json` in parallel or sequentially via `scripts/cli/generate_wiki.py`.

### Modular Presentation Architecture
- **Server Orchestration (`scripts/d2lib/wiki/`):** Domain slice builders/writers live in focused mixins under `scripts/d2lib/wiki/slices/` (`catalogs.py`, `world.py`, `skills_and_refs.py`), orchestrated by `WikiContentBuilder` (`generator.py`). `ItemIconExporter` (`builders.py`) operates strictly on typed fields with zero `raw_row` access.
- **Browser Rendering (`scripts/d2lib/wiki_assets/`):** Shared formatting, i18n lookup (`tUi`, `resolveString`), comparison highlighting, and cached locale pack loading live in `scripts/d2lib/wiki_assets/common.js` (`WikiCommon`), loaded via `base.html` across all domain JS renderers.

### Permanent CI & Regression Gates (`.github/workflows/tests.yml`)
These run weekly and by hand in GitHub Actions, not on each pull request: run them locally before merging.
- **Boundary Enforcement (`tests/test_architecture_boundaries.py`):** AST checks across `data/`, `domain/`, `wiki/` (including `wiki/slices/` via `rglob("*.py")`), and `services/` enforce zero `data -> domain/services/wiki`, zero `domain -> services/wiki/D2Repository/locale`, `WIKI_EXCEL_TABLE_ALLOWLIST == frozenset()`, and forbid active `generator.py`, `history.py`, and `slices/*.py` modules from importing legacy `wiki.comparison` or `wiki.item_helpers`.
- **1-Pass Call-Counter & I18n Gates (`tests/test_multilocale_wiki_build.py`, `tests/test_wiki_ui_i18n.py`):** Guarantee single-pass analyzer execution and full 13-locale UI/domain pack coverage.
- **D2MOO & Retail Parity Suites (`tests/test_retail_item_parity.py`, `tests/test_retail_domain_audit.py`):** Lock rolled armor/weapon/requirement/block math, elemental/all-stats folding, dynamic CTC & charged-skill ranges, runeword rune totals, drop-weight filtering, 47/47 raw table coverage, and multi-locale skill tab cleanup.
- **Frontend JS Suite (`node --test tests/test_*.cjs`):** Executes all 64 Node VM renderer, filter, i18n, and `WikiCommon` tests in CI.

---

## Migration Status (Vertical Slices)

Legacy code in `scripts/d2lib/services/` and `WikiContentBuilder` is being replaced slice-by-slice. Do not build new features onto the legacy monolithic paths; migrate the touched slice instead or follow the Gold Path above.

| Slice | Status | Backend (`data/`) | Business (`domain/`) | Presentation (`wiki_assets/` / template) |
|---|---|---|---|---|
| **Mercenaries** | Migrated | `d2lib/data/mercenaries.py` | `d2lib/domain/mercenaries.py` | `mercenaries.js`, `mercenaries_index.html`, `mercenary.html` |
| **Mechanics** | Migrated | `d2lib/data/mechanics.py` | `d2lib/domain/mechanics.py` | `mechanics.js`, `mechanics.html` |
| **Monsters** | Migrated | `d2lib/data/monsters.py` | `d2lib/domain/monsters.py` | `bestiary.js`, `bestiary_index.html` |
| **Areas** | Migrated | `d2lib/data/areas.py` | `d2lib/domain/areas.py` | `areas.js`, `areas_index.html` |
| **Drops** | Migrated | `d2lib/data/drops.py` | `d2lib/domain/drops.py` | `drops.js`, `drops_index.html`, `drop_sources.html` |
| **Misc & Gems/Runes** | Migrated | `d2lib/data/misc.py` | `d2lib/domain/misc.py` | `misc.js`, `misc_index.html`, `gems_runes_index.html` |
| **Bases** | Migrated | `d2lib/data/bases.py` | `d2lib/domain/bases.py` | `bases.js`, `bases_index.html` |
| **Items** (Uniques/Sets/Runewords) | Migrated | `d2lib/data/items.py` | `d2lib/domain/items.py` | `items.js`, `items_index.html`, `sets_index.html`, `runewords_index.html` |
| **Skills** | Migrated | `d2lib/data/skills.py` | `d2lib/domain/skills.py` | `skills.js`, `classes_index.html`, `class.html`, `class_compact.html` |
| **Recipes & References** | Migrated | `d2lib/data/recipes.py`, `d2lib/data/references.py` | `d2lib/domain/recipes.py`, `d2lib/domain/references.py` | `recipes.js`, `references.js`, `recipes_*.html`, `references_index.html`, `reference_table.html`, `affix_functions.html` |
| **History & Catalog** | Migrated | `d2lib/data/history.py`, `d2lib/data/catalog.py` | `d2lib/domain/history.py`, `d2lib/domain/catalog.py` | `history.js`, `home.html`, `patch_notes.html`, `reports_index.html` |

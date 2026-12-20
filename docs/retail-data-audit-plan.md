# Retail Data Audit & Verification Plan

This document tracks the systematic verification of generated Retail static wiki data against raw Retail TSVs (`data/retail/global/excel/*.txt`), Diablo II engine mechanics (PhrozenKeep / D2MOO 1.10f / D2R DataGuide), and `https://diablo2.io/database/`.

Any future agent picking up a phase should follow the `AGENTS.md` data conventions: derive values strictly from source tables and localization, audit engine formulas against D2MOO / DataGuide before changing math, avoid hardcoded overrides, and add regression tests covering new records, missing localization, and similarly named properties.

---

## Baseline Setup

Generate a clean Retail-only snapshot from the repository root (`BT-BKDiff` worktree):

```powershell
$env:PYTHONPATH = "scripts"
python -m cli.generate_wiki --game-data data/retail --retail-data data/retail --out build/retail-wiki --old-label Retail --new-label Retail
```

Verify test suites before and after any fixes:

```powershell
$env:PYTHONPATH = "scripts"
python -m unittest discover -s tests -q
node --test tests/*.cjs
```

All audits compare:
- Raw TSVs: `data/retail/global/excel/*.txt`
- Generated JSON DTOs: `build/retail-wiki/data/*.json`
- Generated English strings: `build/retail-wiki/assets/locales/*/enUS.json`

---

## Completed Domains (PR #149 / Issue #148)

- [x] **Unique Items (`items.json` — 421 uniques):** Fixed dynamic CTC `max=0` scaling, `sock` clamping to base `gemsockets`, `max(unique.lvl_req, base.levelreq)`, `howl` integer truncation, `spawnable=0`/empty-row filtering, and dangling `propertygroups` handling (`roguesbow-affix1`, `*-affix5`).
- [x] **Sets & Set Items (`sets.json`, `items.json` — 35 sets, 140 set items):** Fixed `Aldur's Rhythm` socket capping and `max(setitem.lvl_req, base.levelreq)` across 6 elite set items.
- [x] **Runewords (`runewords.json`, `items.json` — 99 runewords):** Stripped no-op `ethereal` (`func 23`) from `Famine`. Verified all `lvl_req`, rune counts, base types, `/lvl` calcs, and `rune_property_rows`.
- [x] **Base Items (`bases.json` — 514 items across 176 families):** Enforced `invwidth * invheight` socket cap (fixing all 12 `1x2` Sorceress Orbs) and collapsed Necromancer Shrunken Head `automagic.txt` poison triples (`group 305`) via `collapse_raw_properties`.
- [x] **Gems & Runes (`gems-runes.json` — 33 runes, 35 gems/skulls):** Fixed rune ordering (`r01`–`r33` numerically so `r03 Tir` precedes `r04 Nef`); verified all 204 socket slot lines.
- [x] **Retail Infrastructure:** Added `global/excel` lookup fallback in [`WikiContentBuilder._available_excel_tables`](../scripts/d2lib/wiki/generator.py) and CWD-relative CLI path resolution in [`scripts/cli/generate_wiki.py`](../scripts/cli/generate_wiki.py).
- [x] **Optional UX Follow-Ups in Issue #148 (Resolved / Audited):**
  - `Trang-Oul's Avatar` full-set bonus displays `Grants State: monsterset` (audited: intentional internal state display).
  - [x] Shield base `block` emits per-class `block_by_class` using `charstats.txt -> BlockFactor` capped at 75% (PR #152 / `tests/test_retail_item_parity.py`).
  - [x] Split fixed `*-min`/`*-max` lines (`fire-min/max`, `ltng-min/max`, `cold-min/max+len`) and equal `str`/`dex`/`vit`/`enr` (`Harlequin Crest`, `The Grandfather`) fold via `collapse_raw_properties`, while variable split rolls (`Mindrend`, `The Eye of Etlich`) stay uncollapsed (PR #152).
  - Zero-`descpriority` stats (`bloody` -> `Extra Bloody`, `dur` -> `Increase Maximum Durability +X`) and hidden internal arrow/replenish intervals kept explicit for wiki clarity.

---

## Remaining Audit Phases

### Phase 1 — Skills Audit (`skills.json` — 8 classes, 240 skills)
- [x] **Status:** Completed — PR #154 (`tests/test_retail_domain_audit.py`: verified 8 classes, 240 skills including Warlock, zero unresolved tokens `ln12`/`dm12`/`par*`/`NaN`)
- **Source TSVs:** `skills.txt`, `skilldesc.txt`, `missiles.txt`, `states.txt`
- **Code:**
  - [`scripts/d2lib/domain/skills.py`](../scripts/d2lib/domain/skills.py)
  - [`scripts/d2lib/services/skill_damage.py`](../scripts/d2lib/services/skill_damage.py)
  - [`scripts/d2lib/services/skill_mechanics.py`](../scripts/d2lib/services/skill_mechanics.py)
  - [`scripts/d2lib/services/skill_procs.py`](../scripts/d2lib/services/skill_procs.py)
  - [`scripts/d2lib/game_math.py`](../scripts/d2lib/game_math.py)
- **Checks:**
  1. **Completeness & structure:** Verify all 8 classes x 30 skills = 240 skills (3 trees x 10 skills each), including the 30 new D2R Warlock skills, with zero missing names, icons, prerequisites, or required levels.
  2. **Calc evaluation:** Scan every `calc1`–`calc4`, `aurastatcalc`, `passivestatcalc`, and `desccalc` expression across all 240 skills at levels `1`, `20`, and `30` for unresolved tokens, `0` / `NaN` / negative outputs, or broken cross-table lookups.
  3. **Damage scaling & `HitShift`:** Cross-check level 1 and level 20 values against `diablo2.io` / Amazon Basin across all archetypes:
     - Direct elemental: *Fire Ball*, *Blizzard*, *Lightning*, *Blessed Hammer*, *Bone Spear*
     - DoT / per-second / poison: *Blaze*, *Firewall*, *Inferno*, *Arctic Blast*, *Poison Nova*, *Plague Javelin*, *Rabies*, *Venom* (`HitShift`, bitrate `/256`, tick rate conversions)
     - Physical / weapon ED%: *Zeal*, *Whirlwind*, *Fury*, *Strafe*, *Tiger Strike*, *Dragon Talon*
     - Diminishing-return passives: *Critical Strike*, *Dodge* / *Avoid* / *Evade*, *Pierce*, *Natural Resistance*, *Iron Skin*, *Weapon Block*, *Claw Mastery*
     - Summons & Auras: *Raise Skeleton*, *Valkyrie*, *Grizzly*, *Fanaticism*, *Conviction*, *Concentration*
     - New Warlock skills: *Apocalypse*, *Ring of Fire*, *Flame Wave*, *Miasma Chain*, *Abyss*, *Blood Boil*, *Demonic Mastery*, *Bind Demon*, *Mirrored Blades*
  4. **Synergies & mana cost:** Verify mana cost math (`(mana + lvlmana * (slvl - 1)) * 2^manashift / 256`), synergy percentages, and `EDmgSymPerCalc` / `ELenSymPerCalc` descriptions.
- **Exit Criteria:** 0 unresolved calcs/tokens across all 240 skills; sampled skills match D2MOO and `diablo2.io` at levels 1 and 20.

---

### Phase 2 — Affixes & Automagic Audit (`references-affixes.json`, `references-affixes-by-function.json`, `references-automagic.json`)
- [x] **Status:** Completed — PR #154 (implemented `calculate_dynamic_charged_skill_range` for D2MOO `func 19`, resolving all 212 negative charged-skill affixes to positive level/charge ranges; verified 0 `level 0` CTC procs and 0 `Unknown property` lines across `magicprefix.txt` and `magicsuffix.txt`)
- **Source TSVs:** `magicprefix.txt` (722 rows), `magicsuffix.txt` (786 rows), `automagic.txt` (44 rows), `properties.txt`, `itemstatcost.txt`
- **Code:**
  - [`scripts/d2lib/domain/references.py`](../scripts/d2lib/domain/references.py)
  - [`scripts/d2lib/services/references.py`](../scripts/d2lib/services/references.py)
  - [`scripts/d2lib/services/resolver.py`](../scripts/d2lib/services/resolver.py)
  - [`scripts/d2lib/wiki/affix_functions.py`](../scripts/d2lib/wiki/affix_functions.py)
- **Checks:**
  1. **Charged-skill affixes:** In `magicprefix.txt` and `magicsuffix.txt`, charged affixes use negative `min`/`max` values for level-scaled charges and skill levels (e.g., *Teleport*, *Lower Resist*, *Life Tap*). Audit every `charged` affix against D2MOO `func 19` rules to confirm no negative charges or negative skill levels render.
  2. **CTC affixes:** Check all `hit-skill`, `gethit-skill`, and `att-skill` affixes for `max=0` or `min=0` handling.
  3. **Poison & cold affixes:** Verify every `pois-min`/`pois-max`/`pois-len`, `dmg-pois`, and `dmg-cold` affix converts bitrates and frame durations cleanly, including `automagic.txt` group `305` (Shrunken Heads) inside `references-automagic.json`.
  4. **Special properties:** Audit `howl`, `rep-dur`, `rep-quant`, `/lvl`, `/time` (`ac/time`, etc.), `skilltab`, `sock`, and negative-value affixes.
  5. **Eligibility & metadata:** Verify `spawnable`, `rare`, `level` (`alvl`), `levelreq` (`rlvl`), `maxlevel`, `group`, `itype1..7`, and `etype1..5` match raw TSVs, and confirm `references-affixes-by-function.json` does not mis-group distinct properties or mis-sort ranges.
- **Exit Criteria:** 0 negative charges/levels, 0 raw poison bitrates, 0 `level 0` procs, and accurate `itype`/`etype`/level metadata across all 1,452 affix cards and 44 automagic cards.

---

### Phase 3 — Cube Recipes Audit (`recipes.json`, `recipes-all.json`, `recipes-crafting.json`, `recipes-raw.json`)
- [x] **Status:** Completed — PR #154 (verified 157 enabled `cubemain.txt` rows, 36 crafting recipes, 6 pierce/sunder recipes, zero `Unknown` or `Missing Affix` lines)
- **Source TSVs:** `cubemain.txt` (227 rows, 157 enabled), `itemtypes.txt`, `misc.txt`, `uniqueitems.txt`, `propertygroups.txt`
- **Code:**
  - [`scripts/d2lib/domain/recipes.py`](../scripts/d2lib/domain/recipes.py)
  - [`scripts/d2lib/services/recipes.py`](../scripts/d2lib/services/recipes.py)
- **Checks:**
  1. **Row accounting:** Reconcile 227 raw `cubemain.txt` rows -> 157 enabled source rows -> `all_rows` (153) vs `raw_rows` (157) to verify whether the 4 excluded rows in `all_rows` are intentional.
  2. **Input/output qualifiers:** Verify every `input 1..7` and `output`/`output b`/`output c` accurately parses item codes, item types, quantities (`qty=`), qualities (`low`, `nor`, `hiq`, `mag`, `rar`, `set`, `uni`, `crf`, `tmp`), `upg`, `usetype`, `eth`, `noe`, `uns`, `rem`, `reg`, `sock=`, `pre=`, `suf=`, and `mod 1..5`.
  3. **Crafting recipes (36 rows):** Cross-check all *Blood*, *Caster*, *Hit Power*, and *Safety* crafting fixed modifiers, required runes/gems, and base item types against `diablo2.io`.
  4. **Pierce / Renewed Sunder recipes (6 rows):** Verify inputs, outputs (*Renewed* Sunder Charms), and `propertygroups` expansion render cleanly with zero `Unknown` or `Missing Affix` lines.
  5. **Level formulas:** Spot-check `ilvl` / `plvl` / `lvl` preservation rules (e.g., crafting `int(0.5 * clvl) + int(0.5 * ilvl)`, charm/rare rerolls, normal->exceptional->elite upgrades).
- **Exit Criteria:** Every enabled recipe's inputs, outputs, qualifiers, and fixed modifiers match `cubemain.txt` and `diablo2.io`.

---

### Phase 4 — Areas, Bestiary & Drops Audit (`areas.json`, `bestiary.json`, `drop-sources.json`, `drop-weights.json`)
- [x] **Status:** Completed — PR #154 (verified 127 areas, 389 monsters, excluded blank-`spawnable` / empty-prop placeholder `Darkfear` from `drop-weights.json`, mapped `objpreset` and `propertygroups` to reach **47/47** Retail raw table coverage)
- **Source TSVs:** `levels.txt`, `monstats.txt`, `monstats2.txt`, `monlvl.txt`, `superuniques.txt`, `treasureclassex.txt`, `objects.txt`, `objpreset.txt`, `lvlprest.txt`, `lvlmaze.txt`
- **Code:**
  - [`scripts/d2lib/domain/areas.py`](../scripts/d2lib/domain/areas.py)
  - [`scripts/d2lib/domain/monsters.py`](../scripts/d2lib/domain/monsters.py)
  - [`scripts/d2lib/domain/drops.py`](../scripts/d2lib/domain/drops.py)
- **Checks:**
  1. **Areas (`areas.json` — 127 areas):** Cross-check Normal/Nightmare/Hell area levels (`MonLvlEx`), monster packs/density, super chests (11) & sparkly chests (5), and Hell immunities for iconic farming zones (*The Pit*, *Ancient Tunnels*, *Chaos Sanctuary*, *Worldstone Keep*, *Travincal*, *Lower Kurast*, *Moo Moo Farm*, *Stony Tomb*, *Arachnid Lair*).
  2. **Bestiary (`bestiary.json` — 389 monsters, 28 bosses):** Verify `monlvl.txt` scaling for Hell HP, XP, AC, TH, and resistances (`>= 100%` immune flag) on bosses (*Andariel*, *Mephisto*, *Diablo*, *Baal*, *Uber Mephisto*, *Uber Diablo*, *Lilith*) and iconic monsters (*Burning Soul*, *Oblivion Knight*, *Stygian Doll*, *Hell Bovine*).
  3. **Drop Sources & Drop Weights (`drop-sources.json` — 1,358 TCs; `drop-weights.json` — 29 pools):** Verify `treasureclassex.txt` `NoDrop`, positive vs negative `Picks` (guaranteed picks), boss quest TCs (*Andarielq*, *Mephistoq*, etc.), TC upgrade chains (`Act 5 (H) Good`, `weap87`, `armo87`), and unique/set `rarity` pool weights — confirm excluded `spawnable=0` uniques (*Azurewrath [crs]*, *Constricting Ring*) and empty rows (*Darkfear*) do not pollute drop weight pools.
  4. **Raw coverage mapping (`references-raw-coverage.json`):** Confirm whether the 2 unmapped Retail tables (`objpreset`, `propertygroups` out of 47 total) should be mapped to *Area Structure* and *Properties / Items*.
- **Exit Criteria:** Sampled area levels, boss HP/resistances, TC chains, and drop weight pools match `diablo2.io` / D2MOO math; zero unspawnable uniques in drop pools.

---

### Phase 5 — Mercenaries & Misc Items Audit (`mercenaries.json`, `misc.json`)
- [x] **Status:** Completed — PR #154 (verified 13 merc types / 69 `hireling.txt` rows and 15 misc material groups / 93 items)
- **Source TSVs:** `hireling.txt`, `misc.txt`, `skills.txt`, `itemtypes.txt`
- **Code:**
  - [`scripts/d2lib/domain/mercenaries.py`](../scripts/d2lib/domain/mercenaries.py)
  - [`scripts/d2lib/domain/misc.py`](../scripts/d2lib/domain/misc.py)
- **Checks:**
  1. **Mercenaries (`mercenaries.json` — 69 rows across 13 types):** Verify Act 1 (Fire/Cold), Act 2 (Combat/Defense/Offense x Normal/Nightmare), Act 3 (Fire/Cold/Lightning), and Act 5 (Barbarian / Frenzy) stat growth per level (`HP/Lvl`, `Def/Lvl`, `Str/Lvl`, `Dex/Lvl`, `Res/Lvl`), skill levels (`LvlPerLvl` / `Mode`), aura names, and any D2R Warlock-patch additions against `diablo2.io`.
  2. **Misc Items (`misc.json` — 93 items across 15 groups):** Verify `spawnable=0` / non-quest filtering, potion HP/Mana values, `maxstack`, vendor costs, charm/quiver/key/essence/organ classifications, and any new Warlock consumables.
- **Exit Criteria:** All 13 merc types' skills and stat progression match `hireling.txt`; all 93 misc items have accurate metadata and grouping.

---

### Phase 6 — Multi-Locale Parity & Live UI Smoke Test
- [x] **Status:** Completed — PR #154 (fixed `jaJP` parenthesized `（%+d）` skill tree tab placeholder stripping in `d2lib/data/skills.py`; audited all 13 D2R locale packs across all 11 domains with 0 missing keys, 0 leaked placeholders, and 64/64 Node UI/renderer tests passing)
- **Build Command:**
  ```powershell
  $env:PYTHONPATH = "scripts"
  python -m cli.generate_wiki --game-data data/retail --retail-data data/retail --out build/retail-wiki-all --old-label Retail --new-label Retail --locales all --locale-workers 4
  ```
- **Checks:**
  1. **All 13 D2R locale packs:** Automated scan across every `assets/locales/*/*.json` and packed locale bundle for missing keys, unreplaced format specifiers (`%d`, `%+d`, `%s`, `%0`, `%1`, `{...}`), empty strings where `enUS` is non-empty, or malformed positional substitutions (especially dynamic CTC ranges like `12-20` in `jaJP`, `koKR`, `zhCN`, `zhTW`, `deDE`, `frFR`, `esES`).
  2. **Live browser smoke test:** Serve `build/retail-wiki-all` locally (`python -m http.server --directory build/retail-wiki-all 8080`) and verify navigation, search, filters, mobile/desktop layout, and in-place `?lang=` locale switching across every section with zero console/runtime errors.
- **Exit Criteria:** 0 broken placeholders or missing keys across all 13 locales; clean browser console (0 JS errors) across all pages.

---

## Workflow Notes

- Tackle **1–2 phases per session**, filing any new confirmed bugs in issue #148 (or a follow-up tracking issue) and landing fixes on stacked PRs.
- Always run Python + Node test suites (`python -m unittest discover -s tests -q` and `node --test tests/*.cjs`) plus a clean Retail rebuild verification script after edits.

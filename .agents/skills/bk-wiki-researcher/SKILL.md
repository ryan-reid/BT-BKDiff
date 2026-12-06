---
name: bk-wiki-researcher
description: >-
  Query BKDiablo skills, synergies, runewords, base item caps/automagic,
  uniques, sets, cube recipes, drop sources/weights, farming areas,
  mercenaries, affix pools, and patch history directly from BT-BKDiff's live
  mod Excel tables and generated wiki exports.
---

# BKDiablo Wiki & Mod Data Researcher

Use the read-only query CLI at [scripts/query_bk_data.py](./scripts/query_bk_data.py)
whenever you need verified BKDiablo numbers. Never guess from retail Diablo II
or D2R memory—BKDiablo changes socket caps, runeword properties, skill
scaling/synergies, automagic, mercenaries, and unique/set stats.

When using the default `--wiki-data`, `query_bk_data.py` automatically emits a
non-blocking `WARNING` to stderr if `item-history.json` (`source_revision`)
lags behind `mods/BKDiablo` HEAD—if so, run `bk-mod-sync` before trusting stale
generated JSON exports.

## Quick Commands

Run from any directory (defaults automatically resolve `BT-BKDiff`'s `mods/BKDiablo` Excel tables and `output/wiki/data`):

- **Skills & Synergies (`[PERMANENT]` marks 999999-frame buffs):**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py skills --class ama --tree 0
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py skills --class sor --name "Thunder Storm"
  ```
- **Runewords (matches direct types and `Equiv1`/`Equiv2` parents):**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py runewords --type miss
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py runewords --name "Last Wish"
  ```
- **Base Items (true `min(gemsockets, MaxSockets3)` cap + automagic):**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py bases --type abow --min-sockets 4
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py bases --type shie --elite-only
  ```
- **Uniques & Sets:**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py items --name Windforce --kind unique
  ```
- **Cube & Crafting Recipes:**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py recipes --query "Socketed"
  ```
- **Drop Weights & Treasure-Class Sources:**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py drops amc --top 5
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py drops Windforce --top 5
  ```
- **Farming Areas (ranked by `farm_score` and `area_level`):**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py areas --min-alvl 85 --no-immune physical --top 10
  ```
- **Mercenaries (skills, stats, and BKDiablo changes):**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py mercs --changed-only --diff hell
  ```
- **Spawnable Affixes (with `itemtypes.txt` ancestor/exclude filtering):**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py affixes "Skill Levels" --limit 10
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py affixes --item-type orbe --kind prefix --rare-only --limit 15
  ```
- **Item / Base Patch History:**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py history 6ws --limit 10
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py history Obsession --limit 10
  ```

Append `--json` to any subcommand for structured output, or `--limit N` to expand output.

## Rules

1. Cite exact skill IDs, socket caps, rune lists, and stat ranges returned by the script.
2. Check both `skills` progression and `EDmgSymPerCalc` / `Param` fields before calling a skill buffed or weak.
3. For raw column definitions or D2MOO engine formulas, also invoke `d2-data-specialist`.
4. If stale wiki data is warned on stderr, use `bk-mod-sync` (`sync_bk_data.py status` / `update --rebuild-wiki`).

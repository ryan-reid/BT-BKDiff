---
name: bk-wiki-researcher
description: >-
  Query BKDiablo skills, synergies, runewords, base item caps/automagic,
  uniques, sets, and cube recipes directly from BT-BKDiff's live mod Excel
  tables and generated wiki exports. Use before recommending builds, bases, or
  mod mechanics.
---

# BKDiablo Wiki & Mod Data Researcher

Use the read-only query CLI at [scripts/query_bk_data.py](./scripts/query_bk_data.py)
whenever you need verified BKDiablo numbers. Never guess from retail Diablo II
or D2R memory—BKDiablo changes socket caps, runeword properties, skill
scaling/synergies, automagic, and unique/set stats.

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
- **Uniques & Sets (merges live Excel with localized wiki stat rows when present):**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py items --name Windforce --kind unique
  ```
- **Cube & Crafting Recipes:**
  ```powershell
  python E:\Games\GeminiDiff\BT-BKDiff\.agents\skills\bk-wiki-researcher\scripts\query_bk_data.py recipes --query "Socketed"
  ```

Append `--json` to any subcommand for structured output, or `--limit N` to expand output.

## Rules

1. Cite exact skill IDs, socket caps, rune lists, and stat ranges returned by the script.
2. Check both `skills` progression and `EDmgSymPerCalc` / `Param` fields before calling a skill buffed or weak.
3. For raw column definitions or D2MOO engine formulas, also invoke `d2-data-specialist`.

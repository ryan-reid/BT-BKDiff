# Data & Calculation Reference Sources

The local hand-written `Diablo_II_Data_File_Guide/` has been removed. Data and calculations are audited against two authoritative PhrozenKeep sources, both cloned under `workspace_tools/` at the workspace root:

## D2R-RotW-DataGuide — data file reference

- Repo: <https://github.com/ThePhrozenKeep/D2R-RotW-DataGuide>
- Local clone: `workspace_tools/D2R-RotW-DataGuide`
- Per-table column/field docs: `workspace_tools/D2R-RotW-DataGuide/files/<table>.html` (`armor.html`, `cubemain.html`, `itemstatcost.html`, `itemtypes.html`, `skills.html`, `levels.html`, `monstats.html`, `treasureclassex.html`, …)

Use the DataGuide when interpreting `.txt` column meanings, field types, or file relationships — for analyzers, diff reports, and mod-vs-retail comparisons.

## D2MOO — game logic / calculation reference

- Repo: <https://github.com/ThePhrozenKeep/D2MOO>
- Local clone: `workspace_tools/d2moo`
- Decompiled source: `workspace_tools/d2moo/source/D2Common` and `workspace_tools/d2moo/source/D2Game`

Use D2MOO to audit every calculation or formula — poison bitrate/duration, `HitShift`/`ValShift`, skill `lnXX`/`dmXX`/`parN` evaluation, diminishing returns, `descfunc` display rules, item/skill/stat math — before assuming or hardcoding behavior.

## Version note

D2MOO targets Diablo II **1.10f**; core formulas carry forward to D2R. Confirm D2R-specific data behavior (newer columns, changed defaults) against the DataGuide where the two diverge.

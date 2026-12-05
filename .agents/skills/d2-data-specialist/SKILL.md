---
name: d2-data-specialist
description: >-
  Technical reference for Diablo II data files (.txt/.excel). Use when explaining column
  meanings, file relationships, or property mechanics in Diablo II mods (BKDiablo, BTDiablo, retail).
version: 1.1.0
---

# Diablo II Data Specialist

## Capability
Acts as a technical guide for Diablo II mod data. It provides detailed explanations of spreadsheet columns and how different data files (e.g., `skills.txt`, `itemstatcost.txt`, `properties.txt`) interact.

## Triggers
- Explaining what a specific column in a `.txt` file does.
- Investigating how a particular game mechanic (like damage calculation or aura filtering) is represented in the data.
- Mapping technical Excel codes to human-readable descriptions.

## Instructions
1. **Reference the DataGuide**: Column meanings, field types, and file relationships come from the **D2R-RotW-DataGuide** (`https://github.com/ThePhrozenKeep/D2R-RotW-DataGuide`; local clone `E:/Games/GeminiDiff/workspace_tools/D2R-RotW-DataGuide`). Per-table docs are `files/<table>.html` (e.g. `files/skills.html`, `files/itemstatcost.html`, `files/properties.html`).
2. **Modular Search**: When asked about a specific file (e.g., `skills.txt`), read the corresponding HTML page (e.g., `E:/Games/GeminiDiff/workspace_tools/D2R-RotW-DataGuide/files/skills.html`).
3. **Cross-Reference**:
   - Use `files/itemstatcost.html` to understand stat indices, `ValShift`/`SaveBits`, and bit-shifts.
   - Use `files/properties.html` to see how item properties map to stats.
   - Use `files/skills.html` for server/client functions and calc tokens.
4. **Property Mapping**: For mapping Excel properties to descriptions, refer to `data/propertygroups.txt`.
5. **Calculation Audit (D2MOO)**: For any Diablo II-specific engine or UI logic—calculation formulas, breakpoints, bit-shifts, or string/display mappings—audit against **D2MOO** (`https://github.com/ThePhrozenKeep/D2MOO`; local clone `E:/Games/GeminiDiff/workspace_tools/d2moo`, decompiled source in `source/D2Common` and `source/D2Game`) rather than guessing or hardcoding assumptions. D2MOO targets 1.10f; confirm D2R-specific behavior against the DataGuide where they diverge.

## Resources
- `E:/Games/GeminiDiff/workspace_tools/D2R-RotW-DataGuide/files/`: Per-table HTML docs (main entry point for all file guides).
- `E:/Games/GeminiDiff/workspace_tools/d2moo/source/D2Common` and `source/D2Game`: Decompiled game logic for auditing calculations.
- `propertygroups.txt`: BK property-group codes used by the d2sitems engine; retail `data/retail/global/excel/propertygroups.txt` lives in the BT-BKDiff workspace.

## Examples
User: "What does the 'ELen' column in skills.txt mean?"
Action: Read `E:/Games/GeminiDiff/workspace_tools/D2R-RotW-DataGuide/files/skills.html` and explain that it represents the duration of elemental damage in frames (25 frames = 1 second).

User: "How do I add a new item property?"
Action: Reference `E:/Games/GeminiDiff/workspace_tools/D2R-RotW-DataGuide/files/properties.html` to explain the link between `properties.txt` and `itemstatcost.txt`.

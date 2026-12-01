# BT-BKDiff — Agent Instructions

Shared guidance for all coding agents (Claude Code, Gemini CLI, Codex, Copilot, Cursor, …). This file is the single source of truth. The workspace-root `CLAUDE.md` / `GEMINI.md` / `CODEX.md` are one-line pointers to it.

## Repository location

The project (and its git repository) lives in this directory (`BT-BKDiff/`). The workspace root above it holds this repo, sibling branch checkouts (`BT-BKDiff-*`), and `workspace_tools/` (reference clones + cache). Run all commands from here unless noted otherwise.

## What this is

A Python toolchain that compares Diablo II: Resurrected mod data (BKDiablo = target/new, BTDiablo = base/old, retail = baseline) and generates structured JSON/HTML diff reports plus a static, browser-ready wiki. There is no game code — only data extraction, diffing, and site generation over D2R `.txt` "Excel" tables, `.json` string tables, and binary `.dc6`/`.sprite`/`.ds1` assets. The only third-party dependency is Jinja2 (`requirements.txt`); everything else is the Python 3.13 standard library.

## Commands

```bash
python -m pip install -r requirements.txt          # deps (Jinja2 only)
python scripts/generate_reports.py                 # full rebuild of exports, diff reports, and the wiki
python -m unittest discover -s tests               # whole test suite
```

Individual pipeline stages run as `python -m cli.<name>` from `scripts/` (see import-path rule). `scripts/generate_reports.py` orchestrates the stages as subprocesses with `cwd=scripts/`.

## Critical conventions

- **Import-path rule.** Modules under `cli/`, `devtools/`, and `d2lib/` import siblings as `from d2lib… import …` (no path bootstrapping). Code works only when `scripts/` is on `sys.path`: run CLIs as `python -m cli.<name>` from `scripts/`; `generate_reports.py` and every test insert `scripts/` explicitly.
- **Generated outputs are git-ignored and disposable.** `exports/` and `output/` are products of `generate_reports.py`. Never hand-edit or review them — regenerate.
- **Mod data is git submodules.** `mods/BKDiablo` and `mods/BTDiablo` are pinned to branches in `.gitmodules`; the hooks in `.githooks/` keep them synced. Game tables live under `mods/<mod>/<mod>.mpq/data/global/excel/`.
- **Retail data is external and supplemental.** Retail baseline files belong in `data/retail/`. `scripts/d2lib/wiki.py` hardcodes a D2R install-path fallback for HD icons/palettes/DS1 layouts; missing assets degrade silently by design.

## Architecture

Data flows one way: **mod/retail data → D2Repository → analyzers (DTOs) → exporters → wiki.**

- `d2lib/repository.py` — `D2Repository`: loads TSV tables + localized strings, enforces file precedence (mod > `data/base/` > `data/retail/`), tolerates BOMs/bad encodings.
- `d2lib/models.py` — `TypedDict` DTOs (the service↔exporter contract).
- `d2lib/services/` — analyzers by domain (`items`, `skills`, `monsters`, `recipes`, `mechanics`, `misc`), `resolver.py` (property → stat text), `comparison.py` (diffs).
- `d2lib/wiki/` — static site generator (`generator`, `routes`, `builders`, `renderers`).
- `d2lib/exporters.py` — JSON / Markdown / HTML formatters (canonical = JSON + HTML; Markdown is legacy).
- `d2lib/utils.py` — `slugify`, `strip_markdown`, `normalize_d2_text`.
- `scripts/cli/` — entrypoints; `scripts/devtools/` — inspection helpers (not in the pipeline).

## Data & calculation reference sources

Audit against two authoritative PhrozenKeep sources (cloned under `workspace_tools/` at the workspace root):

- **D2R-RotW-DataGuide** (`https://github.com/ThePhrozenKeep/D2R-RotW-DataGuide`; clone `workspace_tools/D2R-RotW-DataGuide`, per-table docs in `files/<table>.html`) — source of truth for `.txt` column meanings, field types, and file relationships.
- **D2MOO** (`https://github.com/ThePhrozenKeep/D2MOO`; clone `workspace_tools/d2moo`, decompiled source in `source/D2Common` and `source/D2Game`) — source of truth for auditing calculations/formulas (poison bitrate, `HitShift`/`ValShift`, skill `lnXX`/`dmXX`, diminishing returns, `descfunc`). D2MOO targets 1.10f; confirm D2R-specific behavior against the DataGuide where they diverge.

## Data-handling rules

- **Retail fallback:** use `data/retail/` only for files missing from the mod path (supplemental). If a file exists in the mod path, use it exclusively — never merge retail rows/keys into it.
- **Data acquisition:** if a required file is missing from both the mod and `data/retail/`, you may copy it from the official D2R install into `data/retail/`.
- **Property mapping:** resolve mod property codes via `data/propertygroups.txt`.

## Game data & UI labels

- Derive gameplay values and user-facing names from the source data and its enUS localization, following the game's file relationships.
- Do not hardcode affix names, class/skill-tab names, item-type labels, roll ranges, socket counts, or rename tables.
- A UI-only naming override is allowed only for a verified internal↔display mismatch; document it.
- Keep source identifiers for grouping/matching; use localized labels to distinguish similar effects; preserve fallbacks when a translation is missing.
- Read modifier min/max/param per the property definition; preserve add/replace behavior.
- Cover data-resolution changes with regression tests (new records, missing localization, similarly-named properties).

## Coding standards

- **Strict typing** in function signatures.
- **D2-safe I/O:** handle UTF-8 BOMs; use `quoting=csv.QUOTE_NONE`, `delimiter='\t'`, and `csv.field_size_limit(1000000)` for D2 `.txt` files.
- **Pathing** via `os.path.join`; **execution** via `sys.executable` in subprocesses; **resilience** via try/except with errors logged to `sys.stderr`.

## Report & output discipline

- Reports in `output/` and `exports/` are generated artifacts — never hand-edit them. If a report is wrong, fix the script or source data and regenerate.
- `scripts/generate_reports.py` is the canonical automation entrypoint; wire any new deliverable-producing script into it.

## Test data discipline

- Calculation/parsing tests must not depend on volatile live mod data. Freeze the relevant rows/files into `tests/fixtures/` snapshots and point tests at them.

## Branching & PRs

- Branch prefixes: `refactor/`, `feat/`, `bug/`, `chore/`, `docs/`.
- Rebase on `main` before a PR; one change type per PR.

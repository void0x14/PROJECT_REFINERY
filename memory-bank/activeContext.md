# THE REFINERY - Active Context

## Current Focus
Hexagonal Architecture Refactoring complete. The monolithic script `the_refinery.py` was eliminated in favor of clean Domain interfaces, Application Services, and external infrastructure adapters inside `src/`.
Public-facing cleanup and version reset to **v0.1.0**.

## Current Position
- The codebase uses Hexagonal Architecture via Ports & Adapters.
- The monolithic script has been archived.
- Public presentation is being normalized to an early-semver baseline
- Repository history is intentionally preserved rather than rewritten

## Usage
```bash
python -m src.entrypoints.cli --path "D:\Videos"
python -m src.entrypoints.cli --path "D:\Videos" --no-dry-run
```

## Output Folders
- `__TRASH_BIN__/` - Visual matches kept for review
- `__QUARANTINE__/` - Broken files
- `Organized/` - Resolution-based output

## Notes
- Local `memory-bank` files had been deleted from the working tree even though they still existed in git history
- They were restored to keep current documentation aligned with the repo state
- Local agent scaffolding now exists under `.agent/`
- `/brainstorm` workflow and `.agent/skills/brainstorm/` were added for structured ideation and requirement clarification
- `/modulalizer` workflow and `modulalizer` skill were added locally (`.agent/`) and globally (`~/.codex/`) for codebase context mapping and phased maintainability planning.
- Local skill scaffolding now separates diagnosis from planning:
  - `/diagnose-codebase` inspects architecture, coupling, and stable seams
  - `/modulalizer` uses lightweight diagnosis plus option comparison to produce phased modularization plans
- Codex skill discovery currently expects repo-local skills under `.agents/skills`; a repo-root `.agents -> .agent` symlink was added so the existing local scaffolding remains usable without moving files.

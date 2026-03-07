# THE REFINERY - Active Context

## Current Focus
Public-facing cleanup and version reset to **v0.1.0**.

## Current Position
- The codebase still contains later hardening work and operational improvements
- Public presentation is being normalized to an early-semver baseline
- Repository history is intentionally preserved rather than rewritten

## Usage
```bash
python the_refinery.py --path "D:\Videos"
python the_refinery.py --path "D:\Videos" --no-dry-run
```

## Output Folders
- `__TRASH_BIN__/` - Visual matches kept for review
- `__QUARANTINE__/` - Broken files
- `Organized/` - Resolution-based output

## Notes
- Local `memory-bank` files had been deleted from the working tree even though they still existed in git history
- They were restored to keep current documentation aligned with the repo state

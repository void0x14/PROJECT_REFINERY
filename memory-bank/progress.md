# THE REFINERY - Progress

## Current Status
Public-facing baseline normalized to **v0.1.0**.

## What Works
- Exact duplicate detection with SHA-256
- Visual duplicate analysis with pHash
- Quality-based organization
- Dry-run and live modes
- SQLite-backed resumable workflow

## What Changed Recently
- Version labels were reset to `0.1.0` in current working tree text
- `memory-bank` files were restored locally to match tracked repo content
- Existing git history was preserved

## Known Issues
- Historical commits still contain noisy artifacts from earlier workflow mistakes
- Local logs are ignored but may still exist on disk outside git tracking

## Next Steps
- Decide whether public release notes should explicitly explain the preserved messy history
- If needed, tighten README wording so the public repo matches the new baseline positioning

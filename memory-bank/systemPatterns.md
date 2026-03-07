# THE REFINERY - System Patterns

## Architecture Overview

```
RefineryDB
  - Tracks files and processing state in SQLite

VideoAnalyzer
  - Computes SHA-256
  - Extracts metadata with FFmpeg
  - Builds pHash signatures from sampled frames

OrganizationManager
  - Moves duplicates to review areas
  - Organizes surviving files by quality

RefineryEngine
  - Orchestrates phases
  - Updates the terminal UI
  - Coordinates progress and logging
```

## Processing Pipeline
1. Index files into SQLite
2. Hash files and remove exact duplicates
3. Extract metadata and perceptual hashes
4. Compare near-duration groups for visual duplicates
5. Organize the final set by quality

## Key Patterns
1. **Resume-able operations** through status flags
2. **Graceful degradation** for broken files and task failures
3. **Safety-first organization** for non-exact matches
4. **Quality comparison** based on resolution, bitrate, and size
5. **Iterative matching** to avoid loading the full candidate set into memory

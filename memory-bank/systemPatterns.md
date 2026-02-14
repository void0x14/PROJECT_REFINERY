# THE REFINERY - System Patterns

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                     THE REFINERY                            │
├─────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌────────────────┐  ┌──────────────────┐ │
│  │ RefineryDB  │  │ VideoAnalyzer  │  │OrganizationMgr   │ │
│  │             │  │                │  │                  │ │
│  │ - files     │  │ - sha256()     │  │ - move_to_trash()│ │
│  │ - status    │  │ - metadata()   │  │ - organize()     │ │
│  │ - queries   │  │ - phash()      │  │ - cleanup()      │ │
│  └─────────────┘  └────────────────┘  └──────────────────┘ │
├─────────────────────────────────────────────────────────────┤
│                     RefineryEngine                          │
│  - Phase orchestration                                      │
│  - Progress tracking                                        │
│  - Parallel execution                                       │
└─────────────────────────────────────────────────────────────┘
```

## Class Responsibilities

### RefineryDB
- Database schema creation
- File CRUD operations
- Status management (NEW → HASHED → METADATA_EXTRACTED → PROCESSED → DELETED)
- Duplicate queries

### VideoAnalyzer
- SHA-256 calculation (chunked for large files)
- FFmpeg metadata extraction
- Thumbnail extraction at 15%, 50%, 85% duration
- Perceptual hash computation
- Combined signature generation

### OrganizationManager
- Move files to trash bin
- Organize by resolution category
- Clean filename selection logic

### RefineryEngine
- Phase orchestration (1→5)
- Progress bar management
- Statistics tracking
- Parallel task execution

## Processing Pipeline

```
Phase 1: Indexing          Phase 2: SHA-256          Phase 3: Visual Analysis
┌──────────────────┐      ┌──────────────────┐      ┌──────────────────────────┐
│ Walk directory   │ ───► │ Hash all files   │ ───► │ Extract metadata         │
│ Insert NEW files │      │ Find SHA dupes   │      │ Extract thumbnails       │
│                  │      │ Delete dupes     │      │ Compute pHash            │
└──────────────────┘      └──────────────────┘      └──────────────────────────┘
                                                              │
                    Phase 5: Organize         Phase 4: Fuzzy Match
                    ┌─────────────────┐      ┌──────────────────────────┐
                    │ Sort by quality │ ◄─── │ Compare similar duration │
                    │ Move to folders │      │ Compare pHash (hamming)  │
                    │                 │      │ Move loser to trash      │
                    └─────────────────┘      └──────────────────────────┘
```

## Status State Machine
```
NEW ─► HASHED ─► METADATA_EXTRACTED ─► PROCESSED
                        │
                        └─► DELETED (if duplicate)
```

## Key Patterns
1. **Resume-able operations** - Status flags prevent re-processing
2. **Graceful degradation** - Corrupt files logged, not crash
3. **Safe deletion** - Trash bin for visual dupes
4. **Quality comparison** - Resolution > Bitrate > Size

## v4.1 Robustness Patterns
1. **Resource cleanup** - `finally` block ensures DB close on all exit paths
2. **Signal safety** - `threading.Event()` prevents double-handling
3. **Per-task exception handling** - Individual failures don't crash phases
4. **Centralized configuration** - All magic numbers in `RefineryConfig`
5. **SQLite busy handling** - `busy_timeout` pragma for concurrent access

## v4.1.1 False Positive Prevention
1. **Max Distance Check** - If ANY frame's pHash distance > `threshold * 2`, reject match
2. **Detailed Logging** - Log individual distances: `[2, 5, 20]` with average
3. **Early Rejection** - Fail fast on outlier frame before wasting CPU on average calculation


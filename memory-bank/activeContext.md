# THE REFINERY - Active Context

## Current Focus
v4.1.0 - Runnability Hardening Release.

## v4.1 Key Improvements
- **Resource Cleanup:** `finally` block ensures `db.close()` always called
- **Signal Safety:** Race condition fix with `threading.Event()`
- **Exception Resilience:** Per-future exception handling in Phase 2/3
- **Configuration:** All magic numbers centralized in `RefineryConfig`
- **SQLite Robustness:** `busy_timeout` pragma to handle locked DB

## New Config Fields (v4.1)
| Field | Default | Description |
|-------|---------|-------------|
| SHA256_CHUNK_SIZE | 65536 | Bytes per chunk |
| INDEX_BATCH_SIZE | 1000 | Files per batch insert |
| SQLITE_CACHE_SIZE | -64000 | Cache size (KB) |
| SQLITE_BUSY_TIMEOUT | 5000 | Lock wait (ms) |
| NO_MATCH_DISTANCE | 999.0 | Sentinel value |

## Usage
```bash
# Dry-run (safe, default)
python the_refinery.py --path "D:\Videos"

# LIVE mode
python the_refinery.py --path "D:\Videos" --no-dry-run
```

## Output
- `__TRASH_BIN__/` - Duplicates
- `__QUARANTINE__/` - Broken
- `Organized/` - By resolution

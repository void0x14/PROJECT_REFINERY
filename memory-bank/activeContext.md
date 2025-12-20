# THE REFINERY - Active Context

## Current Focus
v4.0.0 - Final Industrial-Grade Tool.

## v4.0 Key Features
- **Memory-Efficient Phase 4:** Iterative duration grouping
  - Query distinct durations
  - Fetch per-range (±tolerance)
  - Process small subsets
  - `gc.collect()` after each group
- **Database Indexes:** `idx_status_duration` compound index
- **Fixed 3-Point pHash:** 15%, 50%, 85% (NO adaptive)
- **All v3.0 security features retained**

## Usage
```bash
# Dry-run (safe, default)
python the_refinery.py --path "D:\Videos"

# LIVE mode
python the_refinery.py --path "D:\Videos" --no-dry-run
```

## Configuration
| Field | Default | Description |
|-------|---------|-------------|
| PHASH_THRESHOLD | 10 | Avg distance |
| DURATION_TOLERANCE | 1.0 | Seconds |
| THUMBNAIL_POINTS | 3 | Fixed points |
| DRY_RUN | True | Safety mode |

## Output
- `__TRASH_BIN__/` - Duplicates
- `__QUARANTINE__/` - Broken
- `Organized/` - By resolution

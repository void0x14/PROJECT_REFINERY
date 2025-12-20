# THE REFINERY - Active Context

## Current Focus
v2.1.0 - Ultimate Video Deduplication Tool.

## v2.1 Key Features
- **Bitrate Fallback:** `(size_bytes * 8) / duration` when FFprobe returns None
- **Filename Display:** Current file shown in progress bar
- **WAL Mode:** SQLite concurrency fix
- **Batch Commit:** Every 50 updates
- **Strict pHash:** Index-to-index, AVG < 10
- **Dry-Run Default:** `--no-dry-run` for live mode

## Usage
```bash
.\venv\Scripts\activate

# Dry-run (safe)
python the_refinery.py --path "D:\Videos"

# LIVE mode
python the_refinery.py --path "D:\Videos" --no-dry-run
```

## Configuration (RefineryConfig)
| Field | Default | Description |
|-------|---------|-------------|
| PHASH_THRESHOLD | 10 | Average distance for match |
| DURATION_TOLERANCE | 1.0 | Seconds |
| BATCH_SIZE | 50 | Commits |
| DRY_RUN | True | Safety mode |
| MAX_WORKERS | auto | CPU count |

## Output
- `__TRASH_BIN__/` - Duplicates
- `__QUARANTINE__/` - Broken files
- `Organized/` - By resolution

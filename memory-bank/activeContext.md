# THE REFINERY - Active Context

## Current Focus
v2.0.0 - Bulletproof Architecture Complete.

## Key v2.0 Features
- **WAL Mode:** `PRAGMA journal_mode=WAL` for better concurrency
- **Batch Commit:** Every 50 updates (configurable)
- **Strict pHash:** Index-to-index comparison, AVERAGE distance < 10
- **Dry-Run Default:** `--no-dry-run` required to enable real operations
- **Dynamic Workers:** `os.cpu_count()` or 4
- **PROCESSING_ERROR Status:** For partial failures

## Usage
```bash
.\venv\Scripts\activate

# Dry-run mode (safe, default)
python the_refinery.py --path "D:\Videos"

# LIVE mode (actually deletes/moves files)
python the_refinery.py --path "D:\Videos" --no-dry-run

# With logging
python the_refinery.py --path "D:\Videos" --log refinery.log
```

## Configuration (RefineryConfig)
| Parameter | Default | Description |
|-----------|---------|-------------|
| phash_threshold | 10 | Average Hamming distance for match |
| duration_tolerance | 1.0 | Seconds tolerance for fuzzy match |
| batch_size | 50 | Commit every N updates |
| dry_run | True | Safety mode (no file ops) |
| max_workers | auto | CPU count or 4 |

## Output
- `__TRASH_BIN__/` - Visual duplicates
- `__QUARANTINE__/` - Corrupt files
- `Organized/` - By resolution

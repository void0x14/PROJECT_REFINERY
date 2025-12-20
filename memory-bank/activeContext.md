# THE REFINERY - Active Context

## Current Focus
v3.0.0 - Industrial Grade Video Deduplication.

## v3.0 Security Features
- **Thread Lock:** `threading.Lock()` protects DB writes
- **Context Managers:** All resources properly closed
- **Specific Exceptions:** No bare `except:` blocks
- **RichHandler:** Proper logging (no print)
- **Config Validation:** `__post_init__` checks thresholds
- **Disk Space Check:** Pre-flight validation

## Usage
```bash
# Dry-run (safe, default)
python the_refinery.py --path "D:\Videos"

# LIVE mode
python the_refinery.py --path "D:\Videos" --no-dry-run
```

## Configuration (RefineryConfig)
| Field | Default | Validation |
|-------|---------|------------|
| PHASH_THRESHOLD | 10 | > 0 |
| BATCH_SIZE | 50 | > 0 |
| DRY_RUN | True | - |
| MIN_DISK_SPACE | 1GB | - |

## Output
- `__TRASH_BIN__/` - Duplicates
- `__QUARANTINE__/` - Broken
- `Organized/` - By resolution

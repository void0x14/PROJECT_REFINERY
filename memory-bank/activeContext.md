# THE REFINERY - Active Context

## Current Focus
v1.2.0 complete with architecture optimizations.

## Recent Changes
- **v1.2.0**: Architecture optimization
  - RefineryConfig dataclass
  - Pre-flight dependency checks
  - Phase 0 DB/disk sync
  - Batch DB operations
  - Coarse size filter
  - Structured logging

## Usage
```bash
.\venv\Scripts\activate
python the_refinery.py --path "D:\Videos"
python the_refinery.py --path "D:\Videos" --log refinery.log
```

## Tunable Parameters (RefineryConfig)
| Parameter | Default | Description |
|-----------|---------|-------------|
| phash_threshold | 5 | Hamming distance for visual match |
| duration_tolerance | 1.0 | Seconds tolerance |
| max_workers | 4 | Thread pool size |
| ffmpeg_timeout | 30 | Seconds before timeout |
| db_batch_size | 50 | Batch commit size |
| size_tolerance_ratio | 0.3 | Skip pHash if size diff > 30% |

## Output Folders
- `__TRASH_BIN__/` - Visual duplicates
- `__QUARANTINE__/` - Corrupt files
- `Organized/` - Sorted by resolution

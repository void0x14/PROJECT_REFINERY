# THE REFINERY - Active Context

## Current Focus
v1.3.0 complete. Endüstriyel seviye iyileştirmeler tamamlandı.

## Recent Changes
- **2024-12-20 v1.0.0**: Initial implementation
- **2024-12-20 v1.1.0**: User feedback fixes (smart filename, quarantine, timeout)
- **2024-12-20 v1.2.0**: Architectural improvements (config, precheck, coarse filter)
- **2024-12-20 v1.3.0**: Production-grade enhancements
  - `--dry-run` CLI parameter with safety banner
  - Batch DB updates in Phase 3 (db_batch_size=50)
  - `PROCESSING_ERROR` status for partial failures
  - Path normalization with `os.path.normpath`
  - Full dry-run integration in OrganizationManager

## Usage
```bash
cd c:\Users\uzgunpalyaco\Documents\PROJECT_REFINERY
.\venv\Scripts\activate

# Normal mode
python the_refinery.py --path "D:\YourVideoFolder"

# Dry-run (simulation) mode
python the_refinery.py --path "D:\YourVideoFolder" --dry-run

# With logging
python the_refinery.py --path "D:\YourVideoFolder" --log refinery.log
```

## Tunable Parameters (RefineryConfig)
- `phash_threshold = 5` - Hamming distance threshold
- `duration_tolerance = 1.0` - Seconds tolerance
- `max_workers = 4` - Parallel threads
- `ffmpeg_timeout = 30` - Seconds before FFmpeg times out
- `db_batch_size = 50` - Batch commit size
- `size_tolerance_ratio = 0.3` - 30% size difference for coarse filter
- `dry_run = False` - Simulation mode (no file ops)

## Output Folders
- `__TRASH_BIN__/` - Visual duplicates (safe review)
- `__QUARANTINE__/` - Corrupt/broken files
- `Organized/HD_1080p+/`, `HD_720p/`, `SD_480p/`, `Low_Quality/`

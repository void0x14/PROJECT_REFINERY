# THE REFINERY - Active Context

## Current Focus
v1.1.0 complete with all user feedback fixes.

## Recent Changes
- **2024-12-20 v1.0.0**: Initial implementation
- **2024-12-20 v1.1.0**: User feedback fixes
  - Smart filename scoring (descriptive names > short cryptic names)
  - Quarantine folder (`__QUARANTINE__`) for corrupt/broken files
  - FFmpeg timeout (30s) to prevent infinite hangs
  - Broken files stat added to dashboard

## Usage
```bash
cd c:\Users\uzgunpalyaco\Documents\PROJECT_REFINERY
.\venv\Scripts\activate
python the_refinery.py --path "D:\YourVideoFolder"
```

## Tunable Parameters (in code)
- `PHASH_THRESHOLD = 5` - Hamming distance threshold
- `DURATION_TOLERANCE = 1.0` - Seconds tolerance
- `MAX_WORKERS = 4` - Parallel threads
- `FFMPEG_TIMEOUT = 30` - Seconds before FFmpeg times out

## Output Folders
- `__TRASH_BIN__/` - Visual duplicates (safe review)
- `__QUARANTINE__/` - Corrupt/broken files
- `Organized/HD_1080p+/`, `HD_720p/`, `SD_480p/`, `Low_Quality/`

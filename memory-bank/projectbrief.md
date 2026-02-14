# THE REFINERY - Project Brief

## Project Overview
**THE REFINERY** is an Advanced Video Deduplication & Organization System designed to process large video collections (~1070 files, 63GB), identify duplicates (exact and visual), and organize them by quality.

## Core Requirements

### Problem Statement
- User has ~1070 video files totaling 63GB
- Many files are exact duplicates with different filenames
- Some are re-encoded versions (same content, different quality/resolution)
- Need automated solution to clean and organize this data

### Goals
1. **Deduplicate** - Find and remove both exact duplicates (SHA-256) and visual duplicates (pHash)
2. **Organize** - Sort remaining files by resolution/quality
3. **Safe** - Use "trash bin" approach for visual duplicates (no hard delete)
4. **Resume-able** - Database-backed state tracking for crash recovery
5. **Professional UI** - Live dashboard showing progress and stats

## Tech Stack
- **Python 3.11+**
- **sqlite3** - State persistence and resume capability
- **ffmpeg-python** - Video metadata extraction
- **Pillow & imagehash** - Perceptual hashing
- **rich** - Professional live dashboard

## Output
Single-file Python script: `the_refinery.py`

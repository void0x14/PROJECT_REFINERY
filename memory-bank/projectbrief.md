# THE REFINERY - Project Brief

## Project Overview
**THE REFINERY** is a video deduplication and organization system for large collections. The current public-facing baseline is **v0.1.0**.

## Core Requirements

### Problem Statement
- User has ~1070 video files totaling 63GB
- Many files are exact duplicates with different filenames
- Some are re-encoded versions of the same content
- Need an automated way to clean and organize the dataset

### Goals
1. **Deduplicate** - Detect exact duplicates with SHA-256 and visual duplicates with pHash
2. **Organize** - Sort surviving files by quality and resolution
3. **Safe** - Use reversible handling for risky matches
4. **Resume-able** - Keep state in SQLite for interrupted runs
5. **Usable** - Provide a clear terminal dashboard and logs

## Tech Stack
- **Python 3.11+**
- **sqlite3**
- **ffmpeg-python**
- **Pillow** and **imagehash**
- **rich**

## Output
Single-file Python script: `the_refinery.py`

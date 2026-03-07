# THE REFINERY - Tech Context

## Technologies

### Core
- **Python 3.11+**
- **sqlite3**

### Video Processing
- **ffmpeg-python**
- **ffprobe**

### Image Processing
- **Pillow**
- **imagehash**

### UI
- **rich**

## Dependencies
```txt
ffmpeg-python>=0.2.0
Pillow>=10.0.0
imagehash>=4.3.0
rich>=13.0.0
```

## System Requirements
- FFmpeg available on `PATH`
- Enough temp space for thumbnail extraction

## Development Setup
```bash
cd PROJECT_REFINERY
python -m venv venv
pip install ffmpeg-python Pillow imagehash rich
```

## Key Technical Decisions
1. **Single-file architecture** for easy distribution
2. **SQLite state tracking** for resumable processing
3. **ThreadPoolExecutor** for I/O-heavy phases
4. **Three-point pHash sampling** for visual comparison

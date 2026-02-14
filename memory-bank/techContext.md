# THE REFINERY - Tech Context

## Technologies

### Core
- **Python 3.11+** - Modern Python features, type hints
- **sqlite3** - Built-in, no external DB dependency

### Video Processing
- **ffmpeg-python** - Python wrapper for FFmpeg CLI
  - Extract metadata: duration, resolution, bitrate
  - Extract thumbnails at specific timestamps
- **ffprobe** - Metadata extraction via ffmpeg

### Image Processing
- **Pillow (PIL)** - Image manipulation
- **imagehash** - Perceptual hashing algorithms
  - `phash()` - Perceptual hash (DCT-based)
  - Hamming distance for similarity

### UI
- **rich** - Terminal UI library
  - `Live` - Real-time display updates
  - `Progress` - Progress bars
  - `Table` - Statistics display
  - `Panel` - Section organization

## Dependencies
```txt
ffmpeg-python>=0.2.0
Pillow>=10.0.0
imagehash>=4.3.0
rich>=13.0.0
```

## System Requirements
- FFmpeg must be installed and available in PATH
- Sufficient temp space for thumbnail extraction

## Development Setup
```bash
cd PROJECT_REFINERY
python -m venv venv
venv\Scripts\activate
pip install ffmpeg-python Pillow imagehash rich
```

## Key Technical Decisions
1. **Single-file architecture** - Easy distribution, no package structure
2. **SQLite for state** - Resume-able, queryable, no external DB
3. **ThreadPoolExecutor** - Parallel I/O-bound operations (hashing, ffmpeg)
4. **Perceptual hashing** - 3-thumbnail approach for robust video comparison

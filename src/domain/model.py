from enum import Enum
from dataclasses import dataclass
from typing import Optional, Tuple, Set

# Allowed video extensions (Domain knowledge of what constitutes a video)
VIDEO_EXTENSIONS: Set[str] = {'.mp4', '.mkv', '.avi', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.mpeg', '.mpg', '.3gp'}


class FileStatus(Enum):
    """Represents the processing status of a video file."""
    NEW = "NEW"
    HASHED = "HASHED"
    METADATA_EXTRACTED = "METADATA_EXTRACTED"
    PROCESSED = "PROCESSED"
    DELETED = "DELETED"
    BROKEN = "BROKEN"
    MISSING = "MISSING"
    PROCESSING_ERROR = "PROCESSING_ERROR"


class ConfigValidationError(Exception):
    """Raised when configuration validation fails."""
    pass


@dataclass
class RefineryConfig:
    """
    Centralized configuration for The Refinery.
    This is a pure data class. Dynamic values (like os.cpu_count()) 
    should be injected by the configuration adapter/loader.
    """
    # Resolution thresholds
    RES_1080P: int = 1080
    RES_720P: int = 720
    RES_480P: int = 480
    
    # pHash threshold (AVERAGE Hamming distance)
    PHASH_THRESHOLD: int = 10
    
    # Duration tolerance (seconds)
    DURATION_TOLERANCE: float = 1.0
    
    # FIXED 3-point thumbnail system
    THUMBNAIL_POINTS: Tuple[float, ...] = (0.15, 0.50, 0.85)
    
    # Workers (0 = auto; adapter should populate this)
    MAX_WORKERS: int = 4
    
    # FFmpeg timeout
    FFMPEG_TIMEOUT: int = 30
    
    # Batch size
    BATCH_SIZE: int = 50
    
    # Size tolerance
    SIZE_TOLERANCE_RATIO: float = 0.3
    
    # Minimum free disk space (1GB)
    MIN_DISK_SPACE: int = 1024 * 1024 * 1024
    
    # SHA-256 chunk size for reading large files
    SHA256_CHUNK_SIZE: int = 65536
    
    # Batch size for file indexing
    INDEX_BATCH_SIZE: int = 1000
    
    # SQLite cache size (negative = KB)
    SQLITE_CACHE_SIZE: int = -64000
    
    # SQLite busy timeout (ms)
    SQLITE_BUSY_TIMEOUT: int = 5000
    
    # Sentinel value for no pHash match
    NO_MATCH_DISTANCE: float = 999.0
    
    # Logging
    LOG_LEVEL: int = 20 # logging.INFO
    LOG_FILE: Optional[str] = None
    
    # Safety - DRY RUN DEFAULT ON
    DRY_RUN: bool = True
    
    def validate(self):
        """Pure domain logic validation without side effects."""
        if self.PHASH_THRESHOLD <= 0:
            raise ConfigValidationError("PHASH_THRESHOLD must be > 0")
        if self.DURATION_TOLERANCE < 0:
            raise ConfigValidationError("DURATION_TOLERANCE must be >= 0")
        if self.BATCH_SIZE <= 0:
            raise ConfigValidationError("BATCH_SIZE must be > 0")
        if self.FFMPEG_TIMEOUT <= 0:
            raise ConfigValidationError("FFMPEG_TIMEOUT must be > 0")
        if not (0 < self.SIZE_TOLERANCE_RATIO <= 1):
            raise ConfigValidationError("SIZE_TOLERANCE_RATIO must be between 0 and 1")
        if len(self.THUMBNAIL_POINTS) != 3:
            raise ConfigValidationError("THUMBNAIL_POINTS must have exactly 3 points")


@dataclass
class VideoFile:
    """Represents a video file and its metadata throughout the pipeline."""
    id: int
    path: str
    filename: str
    extension: str
    size_bytes: int
    sha256: Optional[str] = None
    duration: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    bitrate: Optional[int] = None
    phash: Optional[str] = None
    status: str = FileStatus.NEW.value

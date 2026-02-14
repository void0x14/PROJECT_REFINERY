#!/usr/bin/env python3
"""
THE REFINERY v4.1 - False Positive Hardened Video Deduplication Tool
=====================================================================
A robust, memory-efficient Python script for large-scale video deduplication.

Features:
- Phase 0: Pre-check (DB/Disk sync + Disk space validation)
- Phase 1: Database & Indexing (Thread-safe batch commits)
- Phase 2: Exact Duplicate Removal (SHA-256)
- Phase 3: Visual & Metadata Analysis (FFmpeg + pHash)
- Phase 4: Fuzzy Matching (Memory-efficient iterative duration grouping)
- Phase 5: Organization (Quality-based folder structure)

v4.1 Key Features:
- STRICT pHash comparison: Max distance check prevents false positives
- Memory-efficient Phase 4 (iterative duration grouping, not full RAM load)
- Database indexes for query optimization
- Thread-safe batch commits
- Fixed 3-point pHash (15%, 50%, 85%) - NO adaptive
- Enhanced logging for match decisions

Author: void0x14
Version: 4.1.0
"""

import os
import sys
import re
import json
import hashlib
import sqlite3
import shutil
import argparse
import logging
import subprocess
import threading
import signal
import gc
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, List, Tuple, Dict, Any, Set, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from enum import Enum
from io import BytesIO

# Third-party imports
try:
    from PIL import Image
    import imagehash
except ImportError:
    sys.exit("Error: Pillow or imagehash not installed. Run: pip install Pillow imagehash")

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TaskProgressColumn, TimeElapsedColumn
    from rich.text import Text
    from rich.logging import RichHandler
except ImportError:
    sys.exit("Error: rich not installed. Run: pip install rich")


# =============================================================================
# CONFIGURATION WITH VALIDATION
# =============================================================================

VIDEO_EXTENSIONS: Set[str] = {'.mp4', '.mkv', '.avi', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.mpeg', '.mpg', '.3gp'}


class FileStatus(Enum):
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
    """Centralized configuration with validation."""
    # Resolution thresholds
    RES_1080P: int = 1080
    RES_720P: int = 720
    RES_480P: int = 480
    
    # pHash threshold (AVERAGE Hamming distance)
    PHASH_THRESHOLD: int = 10
    
    # Duration tolerance (seconds)
    DURATION_TOLERANCE: float = 1.0
    
    # FIXED 3-point thumbnail system (NO adaptive)
    THUMBNAIL_POINTS: Tuple[float, ...] = (0.15, 0.50, 0.85)
    
    # Workers (0 = auto)
    MAX_WORKERS: int = 0
    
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
    LOG_LEVEL: int = logging.INFO
    LOG_FILE: Optional[str] = None
    
    # Safety - DRY RUN DEFAULT ON
    DRY_RUN: bool = True
    
    def __post_init__(self):
        """Validate configuration."""
        if self.MAX_WORKERS <= 0:
            self.MAX_WORKERS = os.cpu_count() or 4
        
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


# =============================================================================
# LOGGING
# =============================================================================


def setup_logging(config: RefineryConfig, console: Console) -> logging.Logger:
    """Configure logging with RichHandler."""
    logger = logging.getLogger('refinery')
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    
    rich_handler = RichHandler(
        console=console, show_time=False, show_path=False,
        rich_tracebacks=True, level=logging.WARNING
    )
    rich_handler.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(rich_handler)
    
    if config.LOG_FILE:
        try:
            from logging.handlers import RotatingFileHandler
            file_handler = RotatingFileHandler(
                config.LOG_FILE, maxBytes=10*1024*1024, backupCount=3
            )
            file_handler.setLevel(logging.DEBUG)
            file_handler.setFormatter(logging.Formatter(
                '%(asctime)s | %(levelname)s | %(message)s'
            ))
            logger.addHandler(file_handler)
        except (IOError, OSError) as e:
            logger.warning(f"Could not create log file: {e}")
    
    return logger


# =============================================================================
# UTILITIES
# =============================================================================

def check_dependencies(logger: logging.Logger) -> Tuple[bool, List[str]]:
    """Check FFmpeg/FFprobe availability."""
    errors = []
    for tool in ['ffmpeg', 'ffprobe']:
        try:
            result = subprocess.run(
                [tool, '-version'], capture_output=True, timeout=5,
                encoding='utf-8', errors='ignore',
                env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            if result.returncode != 0:
                errors.append(f"{tool} returned error")
        except FileNotFoundError:
            errors.append(f"{tool} not found in PATH")
        except subprocess.TimeoutExpired:
            errors.append(f"{tool} check timed out")
        except subprocess.SubprocessError as e:
            errors.append(f"{tool} check failed: {e}")
    return (len(errors) == 0, errors)


def check_disk_space(path: Path, min_bytes: int, logger: logging.Logger) -> Tuple[bool, int]:
    """Check disk space."""
    try:
        stat = shutil.disk_usage(path)
        return (stat.free >= min_bytes, stat.free)
    except OSError as e:
        logger.error(f"Disk check failed: {e}")
        return (False, 0)


# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class VideoFile:
    """Represents a video file."""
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


# =============================================================================
# THREAD-SAFE DATABASE WITH OPTIMIZED INDEXES
# =============================================================================

class RefineryDB:
    """Thread-safe SQLite with WAL mode, indexes, and batch commits."""
    
    def __init__(self, db_path: str, batch_size: int, logger: logging.Logger):
        self.db_path = db_path
        self.batch_size = batch_size
        self.logger = logger
        self._lock = threading.Lock()
        self._pending_updates = 0
        
        try:
            self.conn = sqlite3.connect(db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self._setup_pragmas()
            self._create_schema()
        except sqlite3.Error as e:
            self.logger.error(f"DB init failed: {e}", exc_info=True)
            raise
    
    def _setup_pragmas(self, config: 'RefineryConfig' = None):
        """Enable WAL mode and optimizations."""
        try:
            cursor = self.conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute(f"PRAGMA cache_size={config.SQLITE_CACHE_SIZE if config else -64000};")
            cursor.execute(f"PRAGMA busy_timeout={config.SQLITE_BUSY_TIMEOUT if config else 5000};")
            cursor.execute("PRAGMA temp_store=MEMORY;")
            cursor.execute("PRAGMA auto_vacuum=INCREMENTAL;")
            self.conn.commit()
        except sqlite3.Error as e:
            self.logger.warning(f"PRAGMA setup warning: {e}")
    
    def _create_schema(self):
        """Create schema with optimized indexes."""
        try:
            cursor = self.conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT UNIQUE NOT NULL,
                    filename TEXT NOT NULL,
                    extension TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    sha256 TEXT,
                    duration REAL,
                    width INTEGER,
                    height INTEGER,
                    bitrate INTEGER,
                    phash TEXT,
                    status TEXT NOT NULL DEFAULT 'NEW'
                )
            ''')
            # Optimized indexes for query patterns
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_status ON files(status)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sha256 ON files(sha256)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_duration ON files(duration)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_status_duration ON files(status, duration)')
            self.conn.commit()
        except sqlite3.Error as e:
            self.logger.error(f"Schema creation failed: {e}", exc_info=True)
            raise
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - ensures cleanup."""
        self.close()
        return False
    
    def insert_file(self, path: str) -> Optional[int]:
        """Thread-safe insert with batch commit."""
        # Validate outside lock to minimize lock contention
        try:
            p = Path(path)
            if not p.exists():
                return None
            file_data = (str(path), p.name, p.suffix.lower(), p.stat().st_size, FileStatus.NEW.value)
        except OSError:
            return None
        
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    INSERT OR IGNORE INTO files (path, filename, extension, size_bytes, status)
                    VALUES (?, ?, ?, ?, ?)
                ''', file_data)
                self._pending_updates += 1
                self._maybe_commit()
                return cursor.lastrowid if cursor.rowcount > 0 else None
            except sqlite3.Error as e:
                self.logger.debug(f"Insert failed: {e}")
                return None
    
    def insert_files_batch(self, paths: List[str]) -> int:
        """Thread-safe batch insert using executemany (~1000x faster)."""
        valid_data = []
        for path in paths:
            try:
                p = Path(path)
                if p.exists():
                    valid_data.append((
                        str(p), p.name, p.suffix.lower(), 
                        p.stat().st_size, FileStatus.NEW.value
                    ))
            except OSError:
                continue
        
        if not valid_data:
            return 0
            
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.executemany('''
                    INSERT OR IGNORE INTO files (path, filename, extension, size_bytes, status)
                    VALUES (?, ?, ?, ?, ?)
                ''', valid_data)
                count = cursor.rowcount
                self.conn.commit()
                return count
            except sqlite3.Error as e:
                self.logger.error(f"Batch insert failed: {e}")
                return 0
    
    def update_file(self, file_id: int, **kwargs):
        """Thread-safe update with batch commit."""
        if not kwargs:
            return
        with self._lock:
            try:
                set_clause = ', '.join(f'{k} = ?' for k in kwargs.keys())
                values = list(kwargs.values()) + [file_id]
                cursor = self.conn.cursor()
                cursor.execute(f'UPDATE files SET {set_clause} WHERE id = ?', values)
                self._pending_updates += 1
                self._maybe_commit()
            except sqlite3.Error as e:
                self.logger.debug(f"Update failed: {e}")
    
    def _maybe_commit(self):
        """Batch commit within lock."""
        if self._pending_updates >= self.batch_size:
            try:
                self.conn.commit()
                self._pending_updates = 0
            except sqlite3.Error as e:
                self.logger.warning(f"Batch commit failed: {e}")
    
    def force_commit(self):
        """Force commit."""
        with self._lock:
            try:
                self.conn.commit()
                self._pending_updates = 0
            except sqlite3.Error as e:
                self.logger.warning(f"Force commit failed: {e}")
    
    def get_files_by_status(self, status: FileStatus) -> List[VideoFile]:
        """Get files by status."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('SELECT * FROM files WHERE status = ?', (status.value,))
                return [VideoFile(**dict(row)) for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Query failed: {e}")
                return []
    
    def get_active_file_paths(self) -> List[Tuple[int, str]]:
        """Get active file paths."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    SELECT id, path FROM files 
                    WHERE status NOT IN (?, ?, ?)
                ''', (FileStatus.DELETED.value, FileStatus.BROKEN.value, FileStatus.MISSING.value))
                return [(row['id'], row['path']) for row in cursor.fetchall()]
            except sqlite3.Error:
                return []
    
    def find_duplicate_hashes(self) -> Dict[str, List[VideoFile]]:
        """Find SHA-256 duplicates."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    SELECT sha256 FROM files 
                    WHERE sha256 IS NOT NULL AND status != ?
                    GROUP BY sha256 HAVING COUNT(*) > 1
                ''', (FileStatus.DELETED.value,))
                
                duplicates = {}
                for row in cursor.fetchall():
                    sha = row['sha256']
                    cursor.execute('SELECT * FROM files WHERE sha256 = ? AND status != ?', 
                                  (sha, FileStatus.DELETED.value))
                    duplicates[sha] = [VideoFile(**dict(r)) for r in cursor.fetchall()]
                return duplicates
            except sqlite3.Error as e:
                self.logger.error(f"Duplicate search failed: {e}")
                return {}
    
    # =========================================================================
    # MEMORY-EFFICIENT FUZZY MATCHING QUERIES
    # =========================================================================
    
    def get_distinct_durations(self) -> List[float]:
        """Get distinct rounded durations for iterative grouping."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    SELECT DISTINCT ROUND(duration, 0) as rounded_duration
                    FROM files 
                    WHERE status = ? AND duration IS NOT NULL AND phash IS NOT NULL
                    ORDER BY rounded_duration
                ''', (FileStatus.METADATA_EXTRACTED.value,))
                return [row['rounded_duration'] for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Distinct duration query failed: {e}")
                return []
    
    def get_files_by_duration_range(self, min_dur: float, max_dur: float) -> List[VideoFile]:
        """Get files within a duration range for memory-efficient matching."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    SELECT * FROM files 
                    WHERE status = ? 
                      AND duration IS NOT NULL 
                      AND phash IS NOT NULL
                      AND duration >= ? AND duration <= ?
                    ORDER BY duration, size_bytes DESC
                ''', (FileStatus.METADATA_EXTRACTED.value, min_dur, max_dur))
                return [VideoFile(**dict(row)) for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Duration range query failed: {e}")
                return []
                
    def get_files_by_duration_range_multi_status(self, min_dur: float, max_dur: float, 
                                               statuses: List[str]) -> List[VideoFile]:
        """Get files with MULTIPLE statuses (New OR Old) for correct dedup."""
        if not statuses:
            return []
        
        placeholders = ','.join('?' * len(statuses))
        query = f'''
            SELECT * FROM files 
            WHERE status IN ({placeholders})
              AND duration IS NOT NULL 
              AND phash IS NOT NULL
              AND duration >= ? AND duration <= ?
            ORDER BY duration, size_bytes DESC
        '''
        params = list(statuses) + [min_dur, max_dur]
        
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute(query, params)
                return [VideoFile(**dict(row)) for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Multi-status duration query failed: {e}")
                return []
    
    def count_fuzzy_candidates(self) -> int:
        """Count files ready for fuzzy matching."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    SELECT COUNT(*) as cnt FROM files 
                    WHERE status = ? AND duration IS NOT NULL AND phash IS NOT NULL
                ''', (FileStatus.METADATA_EXTRACTED.value,))
                return cursor.fetchone()['cnt']
            except sqlite3.Error:
                return 0
    
    def mark_missing(self, file_ids: List[int]):
        """Mark files as MISSING."""
        if not file_ids:
            return
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.executemany(
                    'UPDATE files SET status = ? WHERE id = ?',
                    [(FileStatus.MISSING.value, fid) for fid in file_ids]
                )
                self.conn.commit()
            except sqlite3.Error as e:
                self.logger.error(f"Mark missing failed: {e}")
    
    def close(self):
        """Close connection."""
        self.force_commit()
        try:
            self.conn.close()
        except sqlite3.Error:
            pass


# =============================================================================
# VIDEO ANALYZER (Fixed 3-Point pHash)
# =============================================================================

class VideoAnalyzer:
    """Video analysis with fixed 3-point pHash."""
    
    @staticmethod
    def compute_sha256(path: str, chunk_size: int = 65536) -> Optional[str]:
        """Compute SHA-256."""
        try:
            sha256_hash = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    sha256_hash.update(chunk)
            return sha256_hash.hexdigest()
        except (FileNotFoundError, IOError):
            return None
    
    @staticmethod
    def extract_metadata(path: str, size_bytes: int = 0, timeout: int = 30) -> Dict[str, Any]:
        """Extract metadata with bitrate fallback."""
        try:
            cmd = ['ffprobe', '-v', 'quiet', '-print_format', 'json', 
                   '-show_format', '-show_streams', path]
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout,
                encoding='utf-8', errors='ignore',
                env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            
            if result.returncode != 0:
                return {'_broken': True}
            
            probe = json.loads(result.stdout)
            video_stream = next(
                (s for s in probe.get('streams', []) if s.get('codec_type') == 'video'), None
            )
            
            if not video_stream:
                return {'_broken': True}
            
            duration = float(probe.get('format', {}).get('duration', 0))
            width = int(video_stream.get('width', 0))
            height = int(video_stream.get('height', 0))
            bitrate = int(probe.get('format', {}).get('bit_rate', 0) or 0)
            
            if duration <= 0 and width <= 0 and height <= 0:
                return {'_broken': True}
            
            # BITRATE FALLBACK
            if (bitrate is None or bitrate == 0) and duration > 0 and size_bytes > 0:
                bitrate = int((size_bytes * 8) / duration)
            
            return {'duration': duration, 'width': width, 'height': height, 'bitrate': bitrate or 0}
        except subprocess.TimeoutExpired:
            return {'_broken': True, '_timeout': True}
        except (subprocess.SubprocessError, json.JSONDecodeError, ValueError, KeyError):
            return {'_broken': True}
    
    @staticmethod
    def extract_thumbnail_fast(path: str, timestamp: float, timeout: int = 30) -> Optional[Image.Image]:
        """Extract thumbnail with fast seek (-ss before -i)."""
        try:
            cmd = ['ffmpeg', '-ss', str(timestamp), '-i', path,
                   '-vframes', '1', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-']
            result = subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            if result.returncode != 0 or not result.stdout:
                return None
            return Image.open(BytesIO(result.stdout))
        except (subprocess.TimeoutExpired, subprocess.SubprocessError, IOError):
            return None
    
    @staticmethod
    def compute_phash(image: Image.Image) -> Optional[str]:
        """Compute pHash."""
        try:
            return str(imagehash.phash(image))
        except (ValueError, IOError):
            return None
    
    @classmethod
    def get_phash_signature(cls, path: str, duration: float, 
                            points: Tuple[float, ...] = (0.15, 0.50, 0.85)) -> Optional[str]:
        """
        Generate FIXED 3-point pHash signature.
        NO adaptive points - this breaks vector comparison.
        """
        if duration <= 0:
            return None
        
        hashes: List[Optional[str]] = []
        
        for point in points:
            timestamp = duration * point
            img = None
            try:
                img = cls.extract_thumbnail_fast(path, timestamp)
                if img is not None:
                    h = cls.compute_phash(img)
                    hashes.append(h)
                else:
                    hashes.append(None)
            finally:
                if img is not None:
                    try:
                        img.close()
                    except Exception:
                        pass
        
        valid_count = sum(1 for h in hashes if h is not None)
        if valid_count < 2:
            return None
        
        return '|'.join(h if h else 'NONE' for h in hashes)
    
    @staticmethod
    def hamming_distance_strict(sig1: str, sig2: str, threshold: int = 10) -> Tuple[float, List[int]]:
        """
        Calculate Hamming distance with STRICT validation.
        
        v4.1 IMPROVEMENT: Now returns (avg_distance, individual_distances).
        Caller can check if ANY single distance exceeds threshold*2 to reject false positives.
        
        Returns:
            Tuple[float, List[int]]: (average_distance, list_of_individual_distances)
                                      Returns (999.0, []) on failure.
        """
        if not sig1 or not sig2:
            return 999.0, []
        
        hashes1 = sig1.split('|')
        hashes2 = sig2.split('|')
        
        if len(hashes1) != len(hashes2):
            return 999.0, []
        
        distances: List[int] = []
        for h1, h2 in zip(hashes1, hashes2):
            if h1 == 'NONE' or h2 == 'NONE':
                continue
            try:
                hash1 = imagehash.hex_to_hash(h1)
                hash2 = imagehash.hex_to_hash(h2)
                dist = hash1 - hash2
                distances.append(dist)
                
                # v4.1: EARLY REJECTION - If ANY single frame is too different, reject immediately
                if dist > threshold * 2:
                    return 999.0, distances
            except (ValueError, TypeError):
                continue
        
        if not distances:
            return 999.0, []
        
        avg = sum(distances) / len(distances)
        return avg, distances


# =============================================================================
# ORGANIZATION MANAGER
# =============================================================================

class OrganizationManager:
    """File operations with dry-run support."""
    
    def __init__(self, base_dir: str, config: RefineryConfig, logger: logging.Logger):
        self.base_dir = Path(base_dir)
        self.trash_dir = self.base_dir / '__TRASH_BIN__'
        self.quarantine_dir = self.base_dir / '__QUARANTINE__'
        self.organized_dir = self.base_dir / 'Organized'
        self.config = config
        self.logger = logger
    
    @staticmethod
    def select_best_filename(files: List[VideoFile]) -> VideoFile:
        """Select best filename."""
        def score(f: VideoFile) -> float:
            name = Path(f.filename).stem
            lower = name.lower()
            s = 0.0
            if re.search(r'20[1-2][0-9]', name): s += 20
            if re.search(r'\d{4}[-_]?\d{2}[-_]?\d{2}', name): s += 10
            if re.search(r'(1080p?|720p?|480p?|4k|2k|hd)', lower): s += 15
            words = [w for w in re.split(r'[_\-\s\.]+', name) if len(w) > 2 and not w.isdigit()]
            s += len(words) * 2
            s += min(len(name) * 0.1, 10)
            if re.search(r'\(\d+\)', lower): s -= 30
            if 'copy' in lower or 'kopya' in lower: s -= 30
            if re.search(r'_\d+$', name): s -= 15
            if len(name) < 8: s -= 20
            if len(name) <= 3: s -= 30
            return s
        return max(files, key=score)
    
    def delete_file(self, path: str) -> bool:
        """Delete file."""
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] DELETE: {path}")
            return True
        try:
            os.remove(path)
            return True
        except (FileNotFoundError, OSError):
            return False
    
    def move_to_trash(self, path: str) -> bool:
        """Move to trash."""
        src = Path(path)
        if not src.exists():
            return False
        
        dst = self.trash_dir / src.name
        counter = 1
        while dst.exists():
            dst = self.trash_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] TRASH: {path}")
            return True
        
        try:
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except OSError:
            return False
    
    def move_to_quarantine(self, path: str) -> bool:
        """Move to quarantine."""
        src = Path(path)
        if not src.exists():
            return False
        
        dst = self.quarantine_dir / src.name
        counter = 1
        while dst.exists():
            dst = self.quarantine_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] QUARANTINE: {path}")
            return True
        
        try:
            self.quarantine_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except OSError:
            return False
    
    def get_resolution_category(self, height: int) -> str:
        """Categorize by resolution."""
        if height >= self.config.RES_1080P: return 'HD_1080p+'
        elif height >= self.config.RES_720P: return 'HD_720p'
        elif height >= self.config.RES_480P: return 'SD_480p'
        else: return 'Low_Quality'
    
    def organize_file(self, path: str, height: int) -> bool:
        """Organize file."""
        src = Path(path)
        if not src.exists():
            return False
        
        category = self.get_resolution_category(height)
        target_dir = self.organized_dir / category
        dst = target_dir / src.name
        
        counter = 1
        while dst.exists():
            dst = target_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] ORGANIZE: {path} -> {dst}")
            return True
        
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except OSError:
            return False


# =============================================================================
# REFINERY ENGINE (Memory-Efficient Phase 4)
# =============================================================================

class RefineryEngine:
    """Main engine with memory-efficient Phase 4."""
    
    def __init__(self, source_dir: str, db_path: str, config: RefineryConfig, console: Console):
        self.source_dir = Path(source_dir)
        self.config = config
        self.console = console
        self.logger = setup_logging(config, console)
        self.db = RefineryDB(db_path, config.BATCH_SIZE, self.logger)
        self.organizer = OrganizationManager(source_dir, config, self.logger)
        
        self.stats = {
            'missing_files': 0, 'files_indexed': 0, 'exact_duplicates': 0,
            'visual_duplicates': 0, 'broken_files': 0, 'processing_errors': 0,
            'space_reclaimed': 0, 'files_organized': 0
        }
    
    def _is_video_file(self, path: Path) -> bool:
        return path.suffix.lower() in VIDEO_EXTENSIONS
    
    def _truncate(self, name: str, max_len: int = 35) -> str:
        return name if len(name) <= max_len else name[:max_len-3] + "..."
    
    # -------------------------------------------------------------------------
    # PHASE 0: Pre-check
    # -------------------------------------------------------------------------
    def phase0_precheck(self, progress: Progress) -> bool:
        """Pre-flight: disk space + DB sync."""
        task = progress.add_task("[dim]Phase 0: Pre-check...", total=None)
        
        ok, free_bytes = check_disk_space(self.source_dir, self.config.MIN_DISK_SPACE, self.logger)
        if not ok:
            progress.update(task, description="[red]Phase 0: Insufficient disk space ✗")
            return False
        
        active_files = self.db.get_active_file_paths()
        if active_files:
            progress.update(task, total=len(active_files), completed=0)
            missing_ids = []
            for file_id, file_path in active_files:
                if not Path(file_path).exists():
                    missing_ids.append(file_id)
                progress.advance(task)
            if missing_ids:
                self.db.mark_missing(missing_ids)
                self.stats['missing_files'] = len(missing_ids)
        
        msg = f" ({self.stats['missing_files']} missing)" if self.stats['missing_files'] > 0 else ""
        progress.update(task, completed=100, total=100, 
                       description=f"[green]Phase 0: Pre-check complete{msg} ✓")
        return True
    
    # -------------------------------------------------------------------------
    # PHASE 1: Indexing
    # -------------------------------------------------------------------------
    def phase1_indexing(self, progress: Progress) -> None:
        """Index video files."""
        task = progress.add_task("[cyan]Phase 1: Scanning...", total=None)
        
        # Batch Implementation
        file_buffer = []
        BATCH_SIZE = 1000
        count = 0
        
        for root, _, files in os.walk(self.source_dir):
            if '__TRASH_BIN__' in root or '__QUARANTINE__' in root or 'Organized' in root:
                continue
            for filename in files:
                filepath = Path(root) / filename
                if self._is_video_file(filepath):
                    file_buffer.append(str(filepath))
                    if len(file_buffer) >= BATCH_SIZE:
                        progress.update(task, description=f"[cyan]Phase 1: Indexed batch of {BATCH_SIZE}...")
                        inserted = self.db.insert_files_batch(file_buffer)
                        count += inserted
                        file_buffer = []
        
        if file_buffer:
             inserted = self.db.insert_files_batch(file_buffer)
             count += inserted
        
        self.db.force_commit()
        self.stats['files_indexed'] = count
        
        # Empty directory warning
        if count == 0:
            self.logger.warning("No video files found in source directory!")
        
        progress.update(task, completed=100, total=100, 
                       description=f"[green]Phase 1: Indexed {count} new files ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 2: Exact Duplicates
    # -------------------------------------------------------------------------
    def phase2_exact_duplicates(self, progress: Progress) -> None:
        """SHA-256 dedup."""
        new_files = self.db.get_files_by_status(FileStatus.NEW)
        if not new_files:
            progress.add_task("[green]Phase 2: No new files ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[yellow]Phase 2: Hashing...", total=len(new_files))
        
        def hash_file(f: VideoFile) -> Tuple[int, Optional[str], str]:
            return f.id, VideoAnalyzer.compute_sha256(f.path), f.filename
        
        with ThreadPoolExecutor(max_workers=self.config.MAX_WORKERS) as executor:
            futures = {executor.submit(hash_file, f): f for f in new_files}
            for future in as_completed(futures):
                try:
                    file_id, sha256, filename = future.result()
                    progress.update(task, description=f"[yellow]Phase 2: {self._truncate(filename)}")
                    
                    if sha256:
                        self.db.update_file(file_id, sha256=sha256, status=FileStatus.HASHED.value)
                    else:
                        f = futures[future]
                        self.organizer.move_to_quarantine(f.path)
                        self.db.update_file(file_id, status=FileStatus.BROKEN.value)
                        self.stats['broken_files'] += 1
                except Exception as e:
                    f = futures[future]
                    self.logger.warning(f"Phase 2 error for {f.filename}: {e}")
                    self.db.update_file(f.id, status=FileStatus.BROKEN.value)
                    self.stats['broken_files'] += 1
                progress.advance(task)
        
        self.db.force_commit()
        
        # Find duplicates
        progress.update(task, description="[yellow]Phase 2: Finding duplicates...")
        duplicates = self.db.find_duplicate_hashes()
        
        for sha256, files in duplicates.items():
            keeper = self.organizer.select_best_filename(files)
            for f in files:
                if f.id != keeper.id:
                    if self.organizer.delete_file(f.path):
                        self.db.update_file(f.id, status=FileStatus.DELETED.value)
                        self.stats['exact_duplicates'] += 1
                        self.stats['space_reclaimed'] += f.size_bytes
        
        self.db.force_commit()
        progress.update(task, description=f"[green]Phase 2: Removed {self.stats['exact_duplicates']} duplicates ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 3: Visual Analysis
    # -------------------------------------------------------------------------
    def phase3_visual_analysis(self, progress: Progress) -> None:
        """Metadata + pHash extraction."""
        hashed_files = self.db.get_files_by_status(FileStatus.HASHED)
        if not hashed_files:
            progress.add_task("[green]Phase 3: No files to analyze ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[magenta]Phase 3: Analyzing...", total=len(hashed_files))
        
        def analyze_file(f: VideoFile) -> Tuple[int, Dict[str, Any], str, str]:
            result = {'status': FileStatus.METADATA_EXTRACTED.value}
            meta = VideoAnalyzer.extract_metadata(f.path, f.size_bytes, self.config.FFMPEG_TIMEOUT)
            
            if meta.get('_broken'):
                return f.id, {'status': FileStatus.BROKEN.value, '_broken': True}, f.path, f.filename
            
            result.update(meta)
            
            if meta.get('duration', 0) > 0:
                phash_sig = VideoAnalyzer.get_phash_signature(
                    f.path, meta['duration'], self.config.THUMBNAIL_POINTS
                )
                if phash_sig:
                    result['phash'] = phash_sig
                else:
                    result['status'] = FileStatus.PROCESSING_ERROR.value
                    result['_processing_error'] = True
            
            return f.id, result, f.path, f.filename
        
        with ThreadPoolExecutor(max_workers=self.config.MAX_WORKERS) as executor:
            futures = {executor.submit(analyze_file, f): f for f in hashed_files}
            for future in as_completed(futures):
                try:
                    file_id, result, file_path, filename = future.result()
                    progress.update(task, description=f"[magenta]Phase 3: {self._truncate(filename)}")
                    
                    if result.get('_broken'):
                        self.organizer.move_to_quarantine(file_path)
                        self.stats['broken_files'] += 1
                        del result['_broken']
                        self.db.update_file(file_id, status=FileStatus.BROKEN.value)
                    elif result.get('_processing_error'):
                        self.stats['processing_errors'] += 1
                        del result['_processing_error']
                        self.db.update_file(file_id, **result)
                    else:
                        self.db.update_file(file_id, **result)
                except Exception as e:
                    self.logger.warning(f"Phase 3 error for file: {e}")
                    self.stats['processing_errors'] += 1
                progress.advance(task)
        
        self.db.force_commit()
        progress.update(task, description=f"[green]Phase 3: Analyzed {len(hashed_files)} files ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 4: MEMORY-EFFICIENT Fuzzy Matching
    # -------------------------------------------------------------------------
    def phase4_fuzzy_matching(self, progress: Progress) -> None:
        """
        Memory-efficient fuzzy matching using iterative duration grouping.
        
        Strategy:
        1. Query distinct rounded durations
        2. For each duration, fetch ONLY files in that range (±tolerance)
        3. Process small subset
        4. Clear memory, move to next
        
        CRITICAL UPDATE v4.1: Now compares New vs Old files too.
        """
        # We need to perform fuzzy matching if there are ANY 'METADATA_EXTRACTED' files.
        # But we must compare them against ALL ('METADATA_EXTRACTED' + 'PROCESSED') files.
        
        new_candidates = self.db.count_fuzzy_candidates()
        if new_candidates == 0:
            progress.add_task("[green]Phase 4: No new files to compare ✓", total=1, completed=1)
            return
        
        # Get distinct durations FROM NEW FILES ONLY
        # Why? Because if a bucket has only PROCESSED files, they are already clean.
        # We only need to check buckets that have at least one new intruder.
        distinct_durations = self.db.get_distinct_durations() # This queries METADATA_EXTRACTED
        
        if not distinct_durations:
            progress.add_task("[green]Phase 4: No durations found ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[blue]Phase 4: Fuzzy matching...", total=len(distinct_durations))
        
        visual_dupes = 0
        space_freed = 0
        processed_ids: Set[int] = set()
        tolerance = self.config.DURATION_TOLERANCE
        
        for duration in distinct_durations:
            # Fetch ALL files (New + Processed) in this range
            min_dur = duration - tolerance
            max_dur = duration + tolerance
            
            # v4.1 FIX: Include PROCESSED files in the mix!
            group = self.db.get_files_by_duration_range_multi_status(
                min_dur, max_dur, 
                [FileStatus.METADATA_EXTRACTED.value, FileStatus.PROCESSED.value]
            )
            
            # Filter out deleted/trash (handled by query status filter)
            
            progress.update(task, description=f"[blue]Phase 4: Duration ~{int(duration)}s ({len(group)} files)")
            
            if len(group) < 2:
                progress.advance(task)
                continue
            
            # Process this small group
            for i, file1 in enumerate(group):
                if file1.id in processed_ids:
                    continue
                
                for file2 in group[i+1:]:
                    if file2.id in processed_ids:
                        continue
                    
                    # Duration check (already filtered but verify)
                    d1, d2 = file1.duration or 0, file2.duration or 0
                    if abs(d1 - d2) > tolerance:
                        continue
                    
                    # Size filter
                    s1, s2 = file1.size_bytes, file2.size_bytes
                    if s1 > 0 and s2 > 0:
                        if abs(s1 - s2) / max(s1, s2) > self.config.SIZE_TOLERANCE_RATIO:
                            continue
                    
                    # pHash comparison - v4.1: Now returns (avg, individual_distances)
                    avg_dist, individual_dists = VideoAnalyzer.hamming_distance_strict(
                        file1.phash, file2.phash, self.config.PHASH_THRESHOLD
                    )
                    
                    if avg_dist < self.config.PHASH_THRESHOLD:
                        # Optimization: If both are PROCESSED, ignore (already checked in past runs)
                        if file1.status == FileStatus.PROCESSED.value and file2.status == FileStatus.PROCESSED.value:
                            continue
                        
                        # v4.1: ENHANCED LOGGING - Show exact distances for transparency
                        self.logger.info(
                            f"Match: {file1.filename} & {file2.filename} | "
                            f"Dists: {individual_dists} | Avg: {avg_dist:.2f}"
                        )

                        winner, loser = self._compare_quality(file1, file2)
                        
                        if self.organizer.move_to_trash(loser.path):
                            self.db.update_file(loser.id, status=FileStatus.DELETED.value)
                            processed_ids.add(loser.id)
                            visual_dupes += 1
                            space_freed += loser.size_bytes
            
            # Clear group from memory
            del group
            
            progress.advance(task)
        
        self.db.force_commit()
        self.stats['visual_duplicates'] = visual_dupes
        self.stats['space_reclaimed'] += space_freed
        
        progress.update(task, description=f"[green]Phase 4: Found {visual_dupes} visual duplicates ✓")
    
    def _compare_quality(self, f1: VideoFile, f2: VideoFile) -> Tuple[VideoFile, VideoFile]:
        """Compare: Resolution > Bitrate > Size."""
        res1 = (f1.width or 0) * (f1.height or 0)
        res2 = (f2.width or 0) * (f2.height or 0)
        if res1 != res2:
            return (f1, f2) if res1 > res2 else (f2, f1)
        if (f1.bitrate or 0) != (f2.bitrate or 0):
            return (f1, f2) if (f1.bitrate or 0) > (f2.bitrate or 0) else (f2, f1)
        return (f1, f2) if f1.size_bytes > f2.size_bytes else (f2, f1)
    
    # -------------------------------------------------------------------------
    # PHASE 5: Organization
    # -------------------------------------------------------------------------
    def phase5_organization(self, progress: Progress) -> None:
        """Organize files."""
        files = self.db.get_files_by_status(FileStatus.METADATA_EXTRACTED)
        if not files:
            progress.add_task("[green]Phase 5: No files to organize ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[cyan]Phase 5: Organizing...", total=len(files))
        
        for f in files:
            progress.update(task, description=f"[cyan]Phase 5: {self._truncate(f.filename)}")
            if self.organizer.organize_file(f.path, f.height or 0):
                self.db.update_file(f.id, status=FileStatus.PROCESSED.value)
                self.stats['files_organized'] += 1
            progress.advance(task)
        
        self.db.force_commit()
        progress.update(task, description=f"[green]Phase 5: Organized {self.stats['files_organized']} files ✓")
    
    # -------------------------------------------------------------------------
    # UTILITIES
    # -------------------------------------------------------------------------
    def _format_bytes(self, b: int) -> str:
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if b < 1024: return f"{b:.2f} {unit}"
            b /= 1024
        return f"{b:.2f} PB"
    
    def _create_stats_panel(self) -> Panel:
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="green")
        table.add_row("📁 Files Indexed", str(self.stats['files_indexed']))
        table.add_row("👻 Missing Files", str(self.stats['missing_files']))
        table.add_row("🔍 Exact Duplicates", str(self.stats['exact_duplicates']))
        table.add_row("🎬 Visual Duplicates", str(self.stats['visual_duplicates']))
        table.add_row("⚠️ Broken Files", str(self.stats['broken_files']))
        table.add_row("❌ Processing Errors", str(self.stats['processing_errors']))
        table.add_row("💾 Space Reclaimed", self._format_bytes(self.stats['space_reclaimed']))
        table.add_row("📂 Files Organized", str(self.stats['files_organized']))
        return Panel(table, title="[bold yellow]📊 Statistics", border_style="yellow")
    
    # -------------------------------------------------------------------------
    # RUN
    # -------------------------------------------------------------------------
    def run(self) -> int:
        """Execute all phases."""
        mode = "[bold red]🔴 LIVE MODE[/]" if not self.config.DRY_RUN else "[bold yellow]🔒 DRY-RUN MODE[/]"
        self.console.print(Panel.fit(
            f"[bold cyan]THE REFINERY v4.1[/]\n[dim]False Positive Hardened[/]\n{mode}",
            border_style="cyan"
        ))
        self.console.print()
        
        if self.config.DRY_RUN:
            self.console.print("[yellow]⚠️ Dry-run: No files modified. Use --no-dry-run for live mode.[/]\n")
        
        with Progress(
            SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
            BarColumn(), TaskProgressColumn(), TimeElapsedColumn(),
            console=self.console, expand=True
        ) as progress:
            if not self.phase0_precheck(progress):
                return 1
            self.phase1_indexing(progress)
            self.phase2_exact_duplicates(progress)
            self.phase3_visual_analysis(progress)
            self.phase4_fuzzy_matching(progress)
            self.phase5_organization(progress)
        
        self.console.print()
        self.console.print(self._create_stats_panel())
        
        total = self.stats['exact_duplicates'] + self.stats['visual_duplicates']
        summary = Text()
        summary.append("\n✅ Refinement Complete!\n", style="bold green")
        summary.append(f"   • {total} duplicates ", style="dim")
        summary.append("would be " if self.config.DRY_RUN else "", style="dim")
        summary.append("eliminated\n", style="dim")
        summary.append(f"   • {self._format_bytes(self.stats['space_reclaimed'])} ", style="dim")
        summary.append("would be " if self.config.DRY_RUN else "", style="dim")
        summary.append("reclaimed\n", style="dim")
        
        if self.config.DRY_RUN:
            summary.append("\n[yellow]💡 Run with --no-dry-run to apply changes.[/]\n", style="yellow")
        
        self.console.print(Panel(summary, border_style="green"))
        self.db.close()
        return 0


# =============================================================================
# CLI
# =============================================================================

def main() -> int:
    console = Console()
    
    parser = argparse.ArgumentParser(
        description='THE REFINERY v4.1 - False Positive Hardened Video Deduplication',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  python the_refinery.py --path /videos                    # Dry-run (safe)
  python the_refinery.py --path /videos --no-dry-run       # LIVE mode
  python the_refinery.py --path /videos --log refinery.log
        '''
    )
    
    parser.add_argument('--path', '-p', type=str, required=True, help='Video directory')
    parser.add_argument('--db', '-d', type=str, default=None, help='Database path')
    parser.add_argument('--log', '-l', type=str, default=None, help='Log file')
    parser.add_argument('--no-dry-run', action='store_true', default=False, help='LIVE mode')
    parser.add_argument('--threshold', type=int, default=10, help='pHash threshold')
    
    args = parser.parse_args()
    
    try:
        config = RefineryConfig(
            LOG_FILE=args.log, DRY_RUN=not args.no_dry_run, PHASH_THRESHOLD=args.threshold
        )
    except ConfigValidationError as e:
        console.print(f"[red]Config error: {e}[/]")
        return 1
    
    logger = setup_logging(config, console)
    
    console.print("[dim]Checking dependencies...[/]")
    deps_ok, dep_errors = check_dependencies(logger)
    if not deps_ok:
        console.print("[red]Dependency check failed:[/]")
        for err in dep_errors:
            console.print(f"  [red]• {err}[/]")
        return 1
    console.print("[green]✓ Dependencies OK[/]\n")
    
    source_dir = Path(args.path).resolve()
    if not source_dir.exists() or not source_dir.is_dir():
        console.print(f"[red]Error: Invalid path: {source_dir}[/]")
        return 1
    
    db_path = args.db or str(source_dir / 'refinery.db')
    
    engine = None
    shutdown_flag = threading.Event()
    
    def signal_handler(sig, frame):
        """Handle interrupt signal gracefully."""
        if shutdown_flag.is_set():
            return  # Prevent double-handling
        shutdown_flag.set()
        console.print("\n[bold red]Interrupted! Closing database safely...[/]")
        if engine and hasattr(engine, 'db'):
            try:
                engine.db.close()
            except Exception:
                pass
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    if sys.platform != 'win32':
        signal.signal(signal.SIGTERM, signal_handler)
    
    try:
        engine = RefineryEngine(str(source_dir), db_path, config, console)
        return engine.run()
    except KeyboardInterrupt:
        console.print("\n\n[yellow]Cancelled. Progress saved.[/]")
        return 0
    except Exception as e:
        logger.error(f"Fatal: {e}", exc_info=True)
        console.print(f"[red]Error: {e}[/]")
        return 1
    finally:
        if engine and hasattr(engine, 'db') and not shutdown_flag.is_set():
            try:
                engine.db.close()
            except Exception:
                pass


if __name__ == '__main__':
    sys.exit(main())

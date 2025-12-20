#!/usr/bin/env python3
"""
THE REFINERY v3.0 - Industrial Grade Video Deduplication System
================================================================
A robust, thread-safe Python script for large-scale video deduplication.

Features:
- Phase 0: Pre-check (DB/Disk sync + Disk space validation)
- Phase 1: Database & Indexing (Thread-safe batch commits)
- Phase 2: Exact Duplicate Removal (SHA-256)
- Phase 3: Visual & Metadata Analysis (FFmpeg + pHash)
- Phase 4: Fuzzy Matching (Duration groups + Strict pHash)
- Phase 5: Organization (Quality-based folder structure)

v3.0 Security Features:
- Thread-safe database with Lock protection
- Context managers for all resources (no leaks)
- Specific exception handling (no bare except)
- RichHandler logging (no print statements)
- Config validation in __post_init__
- Disk space pre-flight check

Author: Generated for PROJECT_REFINERY
Version: 3.0.0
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
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, List, Tuple, Dict, Any, Set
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
    """
    Centralized configuration with validation.
    All thresholds validated in __post_init__.
    """
    # Resolution thresholds
    RES_1080P: int = 1080
    RES_720P: int = 720
    RES_480P: int = 480
    
    # pHash threshold (AVERAGE Hamming distance)
    PHASH_THRESHOLD: int = 10
    
    # Duration tolerance (seconds)
    DURATION_TOLERANCE: float = 1.0
    
    # Thumbnail points
    THUMBNAIL_POINTS: Tuple[float, ...] = (0.15, 0.50, 0.85)
    
    # Workers (0 = auto)
    MAX_WORKERS: int = 0
    
    # FFmpeg timeout
    FFMPEG_TIMEOUT: int = 30
    
    # Batch size
    BATCH_SIZE: int = 50
    
    # Size tolerance
    SIZE_TOLERANCE_RATIO: float = 0.3
    
    # Minimum free disk space (bytes) - 1GB default
    MIN_DISK_SPACE: int = 1024 * 1024 * 1024
    
    # Logging
    LOG_LEVEL: int = logging.INFO
    LOG_FILE: Optional[str] = None
    
    # Safety
    DRY_RUN: bool = True
    
    def __post_init__(self):
        """Validate configuration values."""
        # Auto-detect workers
        if self.MAX_WORKERS <= 0:
            self.MAX_WORKERS = os.cpu_count() or 4
        
        # Validate thresholds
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
        if len(self.THUMBNAIL_POINTS) < 1:
            raise ConfigValidationError("THUMBNAIL_POINTS must have at least 1 point")
        for point in self.THUMBNAIL_POINTS:
            if not (0 < point < 1):
                raise ConfigValidationError("THUMBNAIL_POINTS values must be between 0 and 1")


# =============================================================================
# LOGGING WITH RICHHANDLER (NO PRINT STATEMENTS)
# =============================================================================

def setup_logging(config: RefineryConfig, console: Console) -> logging.Logger:
    """Configure logging with RichHandler."""
    logger = logging.getLogger('refinery')
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    
    # Rich console handler
    rich_handler = RichHandler(
        console=console,
        show_time=False,
        show_path=False,
        rich_tracebacks=True,
        level=logging.WARNING
    )
    rich_handler.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(rich_handler)
    
    # File handler (detailed)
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
# DEPENDENCY CHECK
# =============================================================================

def check_dependencies(logger: logging.Logger) -> Tuple[bool, List[str]]:
    """Check if FFmpeg and FFprobe are available."""
    errors = []
    
    for tool in ['ffmpeg', 'ffprobe']:
        try:
            result = subprocess.run(
                [tool, '-version'],
                capture_output=True,
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            if result.returncode != 0:
                errors.append(f"{tool} found but returned error")
        except FileNotFoundError:
            errors.append(f"{tool} not found in PATH")
        except subprocess.TimeoutExpired:
            errors.append(f"{tool} check timed out")
        except subprocess.SubprocessError as e:
            errors.append(f"{tool} check failed: {e}")
    
    return (len(errors) == 0, errors)


def check_disk_space(path: Path, min_bytes: int, logger: logging.Logger) -> Tuple[bool, int]:
    """Check if sufficient disk space is available."""
    try:
        stat = shutil.disk_usage(path)
        free_bytes = stat.free
        return (free_bytes >= min_bytes, free_bytes)
    except OSError as e:
        logger.error(f"Could not check disk space: {e}", exc_info=True)
        return (False, 0)


# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class VideoFile:
    """Represents a video file in the database."""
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
# THREAD-SAFE DATABASE (Lock Protected)
# =============================================================================

class RefineryDB:
    """Thread-safe SQLite database with Lock protection and batch commits."""
    
    def __init__(self, db_path: str, batch_size: int, logger: logging.Logger):
        self.db_path = db_path
        self.batch_size = batch_size
        self.logger = logger
        
        # Thread safety
        self._lock = threading.Lock()
        self._pending_updates = 0
        
        # Connection
        try:
            self.conn = sqlite3.connect(db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self._setup_wal_mode()
            self._create_schema()
        except sqlite3.Error as e:
            self.logger.error(f"Database initialization failed: {e}", exc_info=True)
            raise
    
    def _setup_wal_mode(self):
        """Enable WAL mode for concurrency."""
        try:
            cursor = self.conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            self.conn.commit()
        except sqlite3.Error as e:
            self.logger.warning(f"Could not enable WAL mode: {e}")
    
    def _create_schema(self):
        """Create database schema."""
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
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_status ON files(status)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sha256 ON files(sha256)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_duration ON files(duration)')
            self.conn.commit()
        except sqlite3.Error as e:
            self.logger.error(f"Schema creation failed: {e}", exc_info=True)
            raise
    
    def insert_file(self, path: str) -> Optional[int]:
        """Thread-safe file insertion with batch commit."""
        with self._lock:
            try:
                p = Path(path)
                if not p.exists():
                    return None
                
                cursor = self.conn.cursor()
                cursor.execute('''
                    INSERT OR IGNORE INTO files (path, filename, extension, size_bytes, status)
                    VALUES (?, ?, ?, ?, ?)
                ''', (str(path), p.name, p.suffix.lower(), p.stat().st_size, FileStatus.NEW.value))
                
                self._pending_updates += 1
                self._maybe_commit()
                
                return cursor.lastrowid if cursor.rowcount > 0 else None
            except (sqlite3.Error, OSError) as e:
                self.logger.debug(f"Insert failed for {path}: {e}")
                return None
    
    def update_file(self, file_id: int, **kwargs):
        """Thread-safe file update with batch commit."""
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
                self.logger.debug(f"Update failed for file {file_id}: {e}")
    
    def _maybe_commit(self):
        """Commit if batch size reached. Called within lock."""
        if self._pending_updates >= self.batch_size:
            try:
                self.conn.commit()
                self._pending_updates = 0
            except sqlite3.Error as e:
                self.logger.warning(f"Batch commit failed: {e}")
    
    def force_commit(self):
        """Force commit all pending updates."""
        with self._lock:
            try:
                self.conn.commit()
                self._pending_updates = 0
            except sqlite3.Error as e:
                self.logger.warning(f"Force commit failed: {e}")
    
    def get_files_by_status(self, status: FileStatus) -> List[VideoFile]:
        """Get files by status (thread-safe read)."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('SELECT * FROM files WHERE status = ?', (status.value,))
                return [VideoFile(**dict(row)) for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Query failed: {e}", exc_info=True)
                return []
    
    def get_active_file_paths(self) -> List[Tuple[int, str]]:
        """Get active file paths (thread-safe read)."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    SELECT id, path FROM files 
                    WHERE status NOT IN (?, ?, ?)
                ''', (FileStatus.DELETED.value, FileStatus.BROKEN.value, FileStatus.MISSING.value))
                return [(row['id'], row['path']) for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Query failed: {e}", exc_info=True)
                return []
    
    def find_duplicate_hashes(self) -> Dict[str, List[VideoFile]]:
        """Find duplicate SHA-256 hashes."""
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
                self.logger.error(f"Duplicate search failed: {e}", exc_info=True)
                return {}
    
    def find_files_for_fuzzy_match(self) -> List[VideoFile]:
        """Get files ready for fuzzy matching."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    SELECT * FROM files 
                    WHERE status = ? AND duration IS NOT NULL AND phash IS NOT NULL
                ''', (FileStatus.METADATA_EXTRACTED.value,))
                return [VideoFile(**dict(row)) for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Query failed: {e}", exc_info=True)
                return []
    
    def mark_missing(self, file_ids: List[int]):
        """Mark files as MISSING (batch)."""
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
                self.logger.error(f"Mark missing failed: {e}", exc_info=True)
    
    def close(self):
        """Close database connection safely."""
        self.force_commit()
        try:
            self.conn.close()
        except sqlite3.Error as e:
            self.logger.warning(f"Connection close error: {e}")


# =============================================================================
# VIDEO ANALYZER (Resource-Safe)
# =============================================================================

class VideoAnalyzer:
    """Video analysis with proper resource management."""
    
    @staticmethod
    def compute_sha256(path: str, chunk_size: int = 65536) -> Optional[str]:
        """Compute SHA-256 with proper file handling."""
        try:
            sha256_hash = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    sha256_hash.update(chunk)
            return sha256_hash.hexdigest()
        except FileNotFoundError:
            return None
        except IOError:
            return None
    
    @staticmethod
    def extract_metadata(path: str, size_bytes: int = 0, timeout: int = 30) -> Dict[str, Any]:
        """Extract metadata with bitrate fallback calculation."""
        try:
            cmd = ['ffprobe', '-v', 'quiet', '-print_format', 'json', 
                   '-show_format', '-show_streams', path]
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            
            if result.returncode != 0:
                return {'_broken': True}
            
            probe = json.loads(result.stdout)
            video_stream = next(
                (s for s in probe.get('streams', []) if s.get('codec_type') == 'video'), 
                None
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
            
            return {
                'duration': duration,
                'width': width,
                'height': height,
                'bitrate': bitrate or 0
            }
        except subprocess.TimeoutExpired:
            return {'_broken': True, '_timeout': True}
        except subprocess.SubprocessError:
            return {'_broken': True}
        except (json.JSONDecodeError, ValueError, KeyError):
            return {'_broken': True}
    
    @staticmethod
    def extract_thumbnail_fast(path: str, timestamp: float, timeout: int = 30) -> Optional[Image.Image]:
        """Extract thumbnail with fast seek (-ss before -i)."""
        try:
            cmd = [
                'ffmpeg',
                '-ss', str(timestamp),
                '-i', path,
                '-vframes', '1',
                '-f', 'image2pipe',
                '-vcodec', 'mjpeg',
                '-'
            ]
            result = subprocess.run(
                cmd, capture_output=True, timeout=timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            
            if result.returncode != 0 or not result.stdout:
                return None
            
            return Image.open(BytesIO(result.stdout))
        except subprocess.TimeoutExpired:
            return None
        except subprocess.SubprocessError:
            return None
        except IOError:
            return None
    
    @staticmethod
    def compute_phash(image: Image.Image) -> Optional[str]:
        """Compute perceptual hash."""
        try:
            return str(imagehash.phash(image))
        except (ValueError, IOError):
            return None
    
    @classmethod
    def get_phash_signature(cls, path: str, duration: float, 
                            points: Tuple[float, ...] = (0.15, 0.50, 0.85)) -> Optional[str]:
        """Generate pHash signature with STRICT resource management."""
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
                # STRICT: Always close image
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
    def hamming_distance_strict(sig1: str, sig2: str) -> float:
        """Calculate AVERAGE Hamming distance with strict index comparison."""
        if not sig1 or not sig2:
            return 999.0
        
        hashes1 = sig1.split('|')
        hashes2 = sig2.split('|')
        
        if len(hashes1) != len(hashes2):
            return 999.0
        
        distances: List[int] = []
        for h1, h2 in zip(hashes1, hashes2):
            if h1 == 'NONE' or h2 == 'NONE':
                continue
            try:
                hash1 = imagehash.hex_to_hash(h1)
                hash2 = imagehash.hex_to_hash(h2)
                distances.append(hash1 - hash2)
            except (ValueError, TypeError):
                continue
        
        if not distances:
            return 999.0
        
        return sum(distances) / len(distances)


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
        """Select best filename using scoring."""
        def score(f: VideoFile) -> float:
            name = Path(f.filename).stem
            lower = name.lower()
            s = 0.0
            
            if re.search(r'20[1-2][0-9]', name): s += 20
            if re.search(r'\d{4}[-_]?\d{2}[-_]?\d{2}', name): s += 10
            if re.search(r'(1080p?|720p?|480p?|4k|2k|hd|fullhd|uhd)', lower): s += 15
            words = [w for w in re.split(r'[_\-\s\.]+', name) if len(w) > 2 and not w.isdigit()]
            s += len(words) * 2
            s += min(len(name) * 0.1, 10)
            
            if re.search(r'\(\d+\)', lower): s -= 30
            if 'copy' in lower or 'kopya' in lower: s -= 30
            if re.search(r'_\d+$', name): s -= 15
            if len(name) < 8: s -= 20
            digit_ratio = sum(c.isdigit() for c in name) / max(len(name), 1)
            if digit_ratio > 0.7: s -= 25
            if len(name) <= 3: s -= 30
            
            return s
        
        return max(files, key=score)
    
    def delete_file(self, path: str) -> bool:
        """Delete file (or log in dry-run)."""
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] Would DELETE: {path}")
            return True
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return True  # Already deleted
        except OSError as e:
            self.logger.warning(f"Delete failed: {path} - {e}")
            return False
    
    def move_to_trash(self, path: str) -> bool:
        """Move to trash (or log in dry-run)."""
        src = Path(path)
        if not src.exists():
            return False
        
        dst = self.trash_dir / src.name
        counter = 1
        while dst.exists():
            dst = self.trash_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] Would TRASH: {path} -> {dst}")
            return True
        
        try:
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except OSError as e:
            self.logger.warning(f"Move to trash failed: {e}")
            return False
    
    def move_to_quarantine(self, path: str) -> bool:
        """Move to quarantine (or log in dry-run)."""
        src = Path(path)
        if not src.exists():
            return False
        
        dst = self.quarantine_dir / src.name
        counter = 1
        while dst.exists():
            dst = self.quarantine_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] Would QUARANTINE: {path} -> {dst}")
            return True
        
        try:
            self.quarantine_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except OSError as e:
            self.logger.warning(f"Move to quarantine failed: {e}")
            return False
    
    def get_resolution_category(self, height: int) -> str:
        """Categorize by resolution."""
        if height >= self.config.RES_1080P:
            return 'HD_1080p+'
        elif height >= self.config.RES_720P:
            return 'HD_720p'
        elif height >= self.config.RES_480P:
            return 'SD_480p'
        else:
            return 'Low_Quality'
    
    def organize_file(self, path: str, height: int) -> bool:
        """Organize file (or log in dry-run)."""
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
            self.logger.info(f"[DRY-RUN] Would ORGANIZE: {path} -> {dst}")
            return True
        
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except OSError as e:
            self.logger.warning(f"Organize failed: {e}")
            return False


# =============================================================================
# REFINERY ENGINE
# =============================================================================

class RefineryEngine:
    """Main orchestration engine for THE REFINERY v3.0."""
    
    def __init__(self, source_dir: str, db_path: str, config: RefineryConfig, console: Console):
        self.source_dir = Path(source_dir)
        self.config = config
        self.console = console
        self.logger = setup_logging(config, console)
        self.db = RefineryDB(db_path, config.BATCH_SIZE, self.logger)
        self.organizer = OrganizationManager(source_dir, config, self.logger)
        
        self.stats = {
            'missing_files': 0,
            'files_indexed': 0,
            'exact_duplicates': 0,
            'visual_duplicates': 0,
            'broken_files': 0,
            'processing_errors': 0,
            'space_reclaimed': 0,
            'files_organized': 0
        }
    
    def _is_video_file(self, path: Path) -> bool:
        return path.suffix.lower() in VIDEO_EXTENSIONS
    
    def _truncate(self, name: str, max_len: int = 30) -> str:
        if len(name) <= max_len:
            return name
        return name[:max_len-3] + "..."
    
    # -------------------------------------------------------------------------
    # PHASE 0: Pre-check (Disk space + DB sync)
    # -------------------------------------------------------------------------
    def phase0_precheck(self, progress: Progress) -> bool:
        """Pre-flight checks: disk space and DB sync."""
        task = progress.add_task("[dim]Phase 0: Pre-check...", total=None)
        
        # Disk space check
        ok, free_bytes = check_disk_space(self.source_dir, self.config.MIN_DISK_SPACE, self.logger)
        if not ok:
            progress.update(task, description=f"[red]Phase 0: Insufficient disk space ✗")
            self.logger.error(f"Only {free_bytes / (1024**3):.2f}GB free, need {self.config.MIN_DISK_SPACE / (1024**3):.2f}GB")
            return False
        
        # DB sync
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
        
        count = 0
        for root, _, files in os.walk(self.source_dir):
            if '__TRASH_BIN__' in root or '__QUARANTINE__' in root or 'Organized' in root:
                continue
            
            for filename in files:
                filepath = Path(root) / filename
                if self._is_video_file(filepath) and filepath.exists():
                    progress.update(task, description=f"[cyan]Phase 1: {self._truncate(filename)}")
                    if self.db.insert_file(str(filepath)):
                        count += 1
        
        self.db.force_commit()
        self.stats['files_indexed'] = count
        progress.update(task, completed=100, total=100, 
                       description=f"[green]Phase 1: Indexed {count} new files ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 2: Exact Duplicates
    # -------------------------------------------------------------------------
    def phase2_exact_duplicates(self, progress: Progress) -> None:
        """Remove exact duplicates via SHA-256."""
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
                file_id, sha256, filename = future.result()
                progress.update(task, description=f"[yellow]Phase 2: {self._truncate(filename)}")
                
                if sha256:
                    self.db.update_file(file_id, sha256=sha256, status=FileStatus.HASHED.value)
                else:
                    f = futures[future]
                    self.organizer.move_to_quarantine(f.path)
                    self.db.update_file(file_id, status=FileStatus.BROKEN.value)
                    self.stats['broken_files'] += 1
                progress.advance(task)
        
        self.db.force_commit()
        
        # Find duplicates
        progress.update(task, description="[yellow]Phase 2: Finding duplicates...")
        duplicates = self.db.find_duplicate_hashes()
        
        deleted_count = 0
        space_freed = 0
        
        for sha256, files in duplicates.items():
            keeper = self.organizer.select_best_filename(files)
            for f in files:
                if f.id != keeper.id:
                    if self.organizer.delete_file(f.path):
                        self.db.update_file(f.id, status=FileStatus.DELETED.value)
                        deleted_count += 1
                        space_freed += f.size_bytes
        
        self.db.force_commit()
        self.stats['exact_duplicates'] = deleted_count
        self.stats['space_reclaimed'] += space_freed
        
        progress.update(task, description=f"[green]Phase 2: Removed {deleted_count} exact duplicates ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 3: Visual Analysis
    # -------------------------------------------------------------------------
    def phase3_visual_analysis(self, progress: Progress) -> None:
        """Extract metadata and pHash."""
        hashed_files = self.db.get_files_by_status(FileStatus.HASHED)
        if not hashed_files:
            progress.add_task("[green]Phase 3: No files to analyze ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[magenta]Phase 3: Analyzing...", total=len(hashed_files))
        
        def analyze_file(f: VideoFile) -> Tuple[int, Dict[str, Any], str, str]:
            result = {'status': FileStatus.METADATA_EXTRACTED.value}
            
            meta = VideoAnalyzer.extract_metadata(
                f.path, size_bytes=f.size_bytes, timeout=self.config.FFMPEG_TIMEOUT
            )
            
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
                    self.logger.debug(f"Phase 3 error: {e}")
                progress.advance(task)
        
        self.db.force_commit()
        
        parts = [f"Analyzed {len(hashed_files)} files"]
        if self.stats['broken_files'] > 0:
            parts.append(f"{self.stats['broken_files']} broken")
        if self.stats['processing_errors'] > 0:
            parts.append(f"{self.stats['processing_errors']} errors")
        progress.update(task, description=f"[green]Phase 3: {', '.join(parts)} ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 4: Fuzzy Matching (with early exit)
    # -------------------------------------------------------------------------
    def phase4_fuzzy_matching(self, progress: Progress) -> None:
        """Find visual duplicates with duration grouping and early exit."""
        files = self.db.find_files_for_fuzzy_match()
        if len(files) < 2:
            progress.add_task("[green]Phase 4: No files to compare ✓", total=1, completed=1)
            return
        
        # Group by duration (rounded)
        duration_groups: Dict[int, List[VideoFile]] = {}
        for f in files:
            if f.duration:
                key = int(f.duration)
                if key not in duration_groups:
                    duration_groups[key] = []
                duration_groups[key].append(f)
        
        total = sum(len(g) * (len(g) - 1) // 2 for g in duration_groups.values() if len(g) > 1)
        
        if total == 0:
            progress.add_task("[green]Phase 4: No similar durations ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[blue]Phase 4: Fuzzy matching...", total=total)
        
        visual_dupes = 0
        space_freed = 0
        processed_ids: Set[int] = set()
        
        for duration_key, group in duration_groups.items():
            if len(group) < 2:
                continue
            
            # Sort by duration for early exit optimization
            group.sort(key=lambda x: x.duration or 0)
            
            for i, file1 in enumerate(group):
                if file1.id in processed_ids:
                    continue
                
                for file2 in group[i+1:]:
                    if file2.id in processed_ids:
                        continue
                    
                    progress.advance(task)
                    
                    # EARLY EXIT: If duration diff > tolerance, skip rest
                    d1 = file1.duration or 0
                    d2 = file2.duration or 0
                    if abs(d1 - d2) > self.config.DURATION_TOLERANCE:
                        continue
                    
                    # Coarse size filter
                    size1, size2 = file1.size_bytes, file2.size_bytes
                    if size1 > 0 and size2 > 0:
                        if abs(size1 - size2) / max(size1, size2) > self.config.SIZE_TOLERANCE_RATIO:
                            continue
                    
                    # Strict pHash
                    avg_dist = VideoAnalyzer.hamming_distance_strict(file1.phash, file2.phash)
                    
                    if avg_dist < self.config.PHASH_THRESHOLD:
                        winner, loser = self._compare_quality(file1, file2)
                        progress.update(task, description=f"[blue]Phase 4: {self._truncate(loser.filename)}")
                        
                        if self.organizer.move_to_trash(loser.path):
                            self.db.update_file(loser.id, status=FileStatus.DELETED.value)
                            processed_ids.add(loser.id)
                            visual_dupes += 1
                            space_freed += loser.size_bytes
        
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
        """Organize files by resolution."""
        files = self.db.get_files_by_status(FileStatus.METADATA_EXTRACTED)
        if not files:
            progress.add_task("[green]Phase 5: No files to organize ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[cyan]Phase 5: Organizing...", total=len(files))
        
        organized = 0
        for f in files:
            progress.update(task, description=f"[cyan]Phase 5: {self._truncate(f.filename)}")
            
            if self.organizer.organize_file(f.path, f.height or 0):
                self.db.update_file(f.id, status=FileStatus.PROCESSED.value)
                organized += 1
            progress.advance(task)
        
        self.db.force_commit()
        self.stats['files_organized'] = organized
        progress.update(task, description=f"[green]Phase 5: Organized {organized} files ✓")
    
    # -------------------------------------------------------------------------
    # UTILITIES
    # -------------------------------------------------------------------------
    def _format_bytes(self, bytes_val: int) -> str:
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if bytes_val < 1024:
                return f"{bytes_val:.2f} {unit}"
            bytes_val /= 1024
        return f"{bytes_val:.2f} PB"
    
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
        """Execute all phases. Returns exit code."""
        mode = "[bold red]🔴 LIVE MODE[/]" if not self.config.DRY_RUN else "[bold yellow]🔒 DRY-RUN MODE[/]"
        self.console.print(Panel.fit(
            f"[bold cyan]THE REFINERY v3.0[/]\n[dim]Industrial Grade Deduplication[/]\n{mode}",
            border_style="cyan"
        ))
        self.console.print()
        
        if self.config.DRY_RUN:
            self.console.print("[yellow]⚠️ Dry-run: No files modified. Use --no-dry-run for live mode.[/]\n")
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
            console=self.console,
            expand=True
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
        
        # Summary
        total_dupes = self.stats['exact_duplicates'] + self.stats['visual_duplicates']
        summary = Text()
        summary.append("\n✅ Refinement Complete!\n", style="bold green")
        summary.append(f"   • {total_dupes} duplicates ", style="dim")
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
    """Main entry point."""
    console = Console()
    
    parser = argparse.ArgumentParser(
        description='THE REFINERY v3.0 - Industrial Grade Video Deduplication',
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
    parser.add_argument('--threshold', type=int, default=10, help='pHash threshold (default: 10)')
    
    args = parser.parse_args()
    
    # Config with validation
    try:
        config = RefineryConfig(
            LOG_FILE=args.log,
            DRY_RUN=not args.no_dry_run,
            PHASH_THRESHOLD=args.threshold
        )
    except ConfigValidationError as e:
        console.print(f"[red]Configuration error: {e}[/]")
        return 1
    
    logger = setup_logging(config, console)
    
    # Dependency check
    console.print("[dim]Checking dependencies...[/]")
    deps_ok, dep_errors = check_dependencies(logger)
    if not deps_ok:
        console.print("[red]Dependency check failed:[/]")
        for err in dep_errors:
            console.print(f"  [red]• {err}[/]")
        return 1
    console.print("[green]✓ Dependencies OK[/]\n")
    
    # Validate path
    source_dir = Path(args.path).resolve()
    if not source_dir.exists() or not source_dir.is_dir():
        console.print(f"[red]Error: Invalid path: {source_dir}[/]")
        return 1
    
    db_path = args.db or str(source_dir / 'refinery.db')
    
    # Run
    try:
        engine = RefineryEngine(str(source_dir), db_path, config, console)
        return engine.run()
    except KeyboardInterrupt:
        console.print("\n\n[yellow]Operation cancelled. Progress saved.[/]")
        return 0
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        console.print(f"[red]Error: {e}[/]")
        return 1


if __name__ == '__main__':
    sys.exit(main())

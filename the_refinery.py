#!/usr/bin/env python3
"""
THE REFINERY v2.1 - Ultimate Video Deduplication & Organization Tool
=====================================================================
A robust, scalable Python script to analyze, clean, and organize large video collections.

Features:
- Phase 0: Pre-check (DB/Disk sync)
- Phase 1: Database & Indexing (SQLite WAL mode, batch commits)
- Phase 2: Exact Duplicate Removal (SHA-256)
- Phase 3: Visual & Metadata Analysis (FFmpeg + pHash)
- Phase 4: Fuzzy Matching (Duration + Strict pHash comparison)
- Phase 5: Organization (Quality-based folder structure)

v2.1 Improvements:
- Bitrate fallback calculation when FFprobe returns None
- Current filename display in progress bar
- All v2.0 bulletproof features retained

Author: Generated for PROJECT_REFINERY
Version: 2.1.0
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
from dataclasses import dataclass
from typing import Optional, List, Tuple, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from enum import Enum
from io import BytesIO
from logging.handlers import RotatingFileHandler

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
except ImportError:
    sys.exit("Error: rich not installed. Run: pip install rich")


# =============================================================================
# CONFIGURATION (All thresholds centralized - NO magic numbers in logic)
# =============================================================================

VIDEO_EXTENSIONS = {'.mp4', '.mkv', '.avi', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.mpeg', '.mpg', '.3gp'}


class FileStatus(Enum):
    NEW = "NEW"
    HASHED = "HASHED"
    METADATA_EXTRACTED = "METADATA_EXTRACTED"
    PROCESSED = "PROCESSED"
    DELETED = "DELETED"
    BROKEN = "BROKEN"
    MISSING = "MISSING"
    PROCESSING_ERROR = "PROCESSING_ERROR"


@dataclass
class RefineryConfig:
    """
    Centralized configuration for THE REFINERY v2.1.
    All thresholds and magic numbers are defined here.
    """
    # Resolution thresholds for categorization
    RES_1080P: int = 1080
    RES_720P: int = 720
    RES_480P: int = 480
    
    # pHash comparison threshold (AVERAGE Hamming distance)
    PHASH_THRESHOLD: int = 10
    
    # Duration tolerance for fuzzy matching (seconds)
    DURATION_TOLERANCE: float = 1.0
    
    # Thumbnail extraction points (percentage of duration)
    THUMBNAIL_POINTS: Tuple[float, ...] = (0.15, 0.50, 0.85)
    
    # Worker threads (0 = auto-detect via os.cpu_count())
    MAX_WORKERS: int = 0
    
    # FFmpeg timeout in seconds
    FFMPEG_TIMEOUT: int = 30
    
    # Batch commit size for SQLite
    BATCH_SIZE: int = 50
    
    # Size tolerance ratio for coarse matching
    SIZE_TOLERANCE_RATIO: float = 0.3
    
    # Logging
    LOG_LEVEL: int = logging.INFO
    LOG_FILE: Optional[str] = None
    
    # SAFETY FIRST: Dry-run mode (DEFAULT ON)
    DRY_RUN: bool = True
    
    def __post_init__(self):
        if self.MAX_WORKERS <= 0:
            self.MAX_WORKERS = os.cpu_count() or 4


# Global default config
DEFAULT_CONFIG = RefineryConfig()


# =============================================================================
# LOGGING
# =============================================================================

def setup_logging(config: RefineryConfig) -> logging.Logger:
    """Configure structured logging."""
    logger = logging.getLogger('refinery')
    logger.setLevel(config.LOG_LEVEL)
    logger.handlers.clear()
    
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)
    console_handler.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    logger.addHandler(console_handler)
    
    if config.LOG_FILE:
        file_handler = RotatingFileHandler(
            config.LOG_FILE, maxBytes=10*1024*1024, backupCount=3
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(
            '%(asctime)s | %(levelname)s | %(message)s'
        ))
        logger.addHandler(file_handler)
    
    return logger


# =============================================================================
# DEPENDENCY CHECK
# =============================================================================

def check_dependencies() -> Tuple[bool, List[str]]:
    """Check if FFmpeg and FFprobe are available."""
    errors = []
    
    for tool in ['ffmpeg', 'ffprobe']:
        try:
            result = subprocess.run(
                [tool, '-version'],
                capture_output=True, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            if result.returncode != 0:
                errors.append(f"{tool} found but returned error")
        except FileNotFoundError:
            errors.append(f"{tool} not found in PATH")
        except subprocess.TimeoutExpired:
            errors.append(f"{tool} check timed out")
        except Exception as e:
            errors.append(f"{tool} check failed: {e}")
    
    return (len(errors) == 0, errors)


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
# DATABASE CLASS (WAL MODE + BATCH COMMIT)
# =============================================================================

class RefineryDB:
    """SQLite database manager with WAL mode and batch commit strategy."""
    
    def __init__(self, db_path: str, batch_size: int = 50):
        self.db_path = db_path
        self.batch_size = batch_size
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._pending_updates = 0
        self._setup_wal_mode()
        self._create_schema()
    
    def _setup_wal_mode(self):
        """Enable WAL mode for better concurrency."""
        cursor = self.conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        self.conn.commit()
    
    def _create_schema(self):
        """Create the database schema."""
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
    
    def insert_file(self, path: str) -> Optional[int]:
        """Insert a new file. Uses batch commit strategy."""
        with self._lock:
            try:
                p = Path(path)
                cursor = self.conn.cursor()
                cursor.execute('''
                    INSERT OR IGNORE INTO files (path, filename, extension, size_bytes, status)
                    VALUES (?, ?, ?, ?, ?)
                ''', (str(path), p.name, p.suffix.lower(), p.stat().st_size, FileStatus.NEW.value))
                
                self._pending_updates += 1
                self._maybe_commit()
                
                return cursor.lastrowid if cursor.rowcount > 0 else None
            except Exception:
                return None
    
    def update_file(self, file_id: int, **kwargs):
        """Update file fields. Uses batch commit strategy."""
        if not kwargs:
            return
        with self._lock:
            set_clause = ', '.join(f'{k} = ?' for k in kwargs.keys())
            values = list(kwargs.values()) + [file_id]
            cursor = self.conn.cursor()
            cursor.execute(f'UPDATE files SET {set_clause} WHERE id = ?', values)
            
            self._pending_updates += 1
            self._maybe_commit()
    
    def _maybe_commit(self):
        """Commit if we've reached the batch size threshold."""
        if self._pending_updates >= self.batch_size:
            self.conn.commit()
            self._pending_updates = 0
    
    def force_commit(self):
        """Force a commit (call at end of phases)."""
        with self._lock:
            self.conn.commit()
            self._pending_updates = 0
    
    def get_files_by_status(self, status: FileStatus) -> List[VideoFile]:
        """Get all files with a specific status."""
        with self._lock:
            cursor = self.conn.cursor()
            cursor.execute('SELECT * FROM files WHERE status = ?', (status.value,))
            return [VideoFile(**dict(row)) for row in cursor.fetchall()]
    
    def get_active_file_paths(self) -> List[Tuple[int, str]]:
        """Get (id, path) for all active files."""
        with self._lock:
            cursor = self.conn.cursor()
            cursor.execute('''
                SELECT id, path FROM files 
                WHERE status NOT IN (?, ?, ?)
            ''', (FileStatus.DELETED.value, FileStatus.BROKEN.value, FileStatus.MISSING.value))
            return [(row['id'], row['path']) for row in cursor.fetchall()]
    
    def find_duplicate_hashes(self) -> Dict[str, List[VideoFile]]:
        """Find files with duplicate SHA-256 hashes."""
        with self._lock:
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
    
    def find_files_for_fuzzy_match(self) -> List[VideoFile]:
        """Get files ready for fuzzy matching."""
        with self._lock:
            cursor = self.conn.cursor()
            cursor.execute('''
                SELECT * FROM files 
                WHERE status = ? AND duration IS NOT NULL AND phash IS NOT NULL
            ''', (FileStatus.METADATA_EXTRACTED.value,))
            return [VideoFile(**dict(row)) for row in cursor.fetchall()]
    
    def mark_missing(self, file_ids: List[int]):
        """Mark files as MISSING (batch)."""
        if not file_ids:
            return
        with self._lock:
            cursor = self.conn.cursor()
            cursor.executemany(
                'UPDATE files SET status = ? WHERE id = ?',
                [(FileStatus.MISSING.value, fid) for fid in file_ids]
            )
            self.conn.commit()
    
    def close(self):
        """Close the database connection."""
        self.force_commit()
        self.conn.close()


# =============================================================================
# VIDEO ANALYZER (FAST SEEK + STRICT PHASH + BITRATE FALLBACK)
# =============================================================================

class VideoAnalyzer:
    """Handles video analysis with fast seek, strict pHash, and bitrate fallback."""
    
    @staticmethod
    def compute_sha256(path: str, chunk_size: int = 65536) -> Optional[str]:
        """Compute SHA-256 hash of a file."""
        try:
            sha256_hash = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    sha256_hash.update(chunk)
            return sha256_hash.hexdigest()
        except Exception:
            return None
    
    @staticmethod
    def extract_metadata(path: str, size_bytes: int = 0, timeout: int = 30) -> Dict[str, Any]:
        """
        Extract video metadata using ffprobe with timeout.
        
        CRITICAL: If bitrate is None or 0, calculate it manually:
        bitrate = (size_bytes * 8) / duration
        """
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
            
            # BITRATE FALLBACK: Calculate if missing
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
        except Exception:
            return {'_broken': True}
    
    @staticmethod
    def extract_thumbnail_fast(path: str, timestamp: float, timeout: int = 30) -> Optional[Image.Image]:
        """
        Extract thumbnail using FAST SEEK method.
        -ss BEFORE -i = Input seeking (fast, seeks to keyframe)
        """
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
        except Exception:
            return None
    
    @staticmethod
    def compute_phash(image: Image.Image) -> Optional[str]:
        """Compute perceptual hash of an image."""
        try:
            return str(imagehash.phash(image))
        except Exception:
            return None
    
    @classmethod
    def get_phash_signature(cls, path: str, duration: float, 
                            points: Tuple[float, ...] = (0.15, 0.50, 0.85)) -> Optional[str]:
        """Generate pHash signature from 3 thumbnails with proper resource management."""
        if duration <= 0:
            return None
        
        hashes = []
        for point in points:
            timestamp = duration * point
            img = None
            try:
                img = cls.extract_thumbnail_fast(path, timestamp)
                if img:
                    h = cls.compute_phash(img)
                    if h:
                        hashes.append(h)
                    else:
                        hashes.append(None)
                else:
                    hashes.append(None)
            finally:
                if img:
                    img.close()
        
        valid_count = sum(1 for h in hashes if h is not None)
        if valid_count < 2:
            return None
        
        return '|'.join(h if h else 'NONE' for h in hashes)
    
    @staticmethod
    def hamming_distance_strict(sig1: str, sig2: str) -> float:
        """
        Calculate AVERAGE Hamming distance using STRICT index comparison.
        Compare: Thumb1 vs Thumb1, Thumb2 vs Thumb2, Thumb3 vs Thumb3
        """
        if not sig1 or not sig2:
            return 999.0
        
        hashes1 = sig1.split('|')
        hashes2 = sig2.split('|')
        
        if len(hashes1) != len(hashes2):
            return 999.0
        
        distances = []
        for h1, h2 in zip(hashes1, hashes2):
            if h1 == 'NONE' or h2 == 'NONE':
                continue
            try:
                hash1 = imagehash.hex_to_hash(h1)
                hash2 = imagehash.hex_to_hash(h2)
                distances.append(hash1 - hash2)
            except Exception:
                continue
        
        if not distances:
            return 999.0
        
        return sum(distances) / len(distances)


# =============================================================================
# ORGANIZATION MANAGER (DRY-RUN AWARE)
# =============================================================================

class OrganizationManager:
    """Manages file operations with dry-run support."""
    
    def __init__(self, base_dir: str, config: RefineryConfig, logger: logging.Logger = None):
        self.base_dir = Path(base_dir)
        self.trash_dir = self.base_dir / '__TRASH_BIN__'
        self.quarantine_dir = self.base_dir / '__QUARANTINE__'
        self.organized_dir = self.base_dir / 'Organized'
        self.config = config
        self.logger = logger or logging.getLogger('refinery')
    
    @staticmethod
    def select_best_filename(files: List[VideoFile]) -> VideoFile:
        """Select best filename using scoring algorithm."""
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
        """Delete a file (or log in dry-run mode)."""
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] Would DELETE: {path}")
            return True
        try:
            os.remove(path)
            return True
        except Exception:
            return False
    
    def move_to_trash(self, path: str) -> bool:
        """Move file to trash (or log in dry-run mode)."""
        src = Path(path)
        dst = self.trash_dir / src.name
        
        counter = 1
        while dst.exists():
            dst = self.trash_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] Would MOVE to trash: {path} -> {dst}")
            return True
        
        try:
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except Exception:
            return False
    
    def move_to_quarantine(self, path: str) -> bool:
        """Move corrupt file to quarantine (or log in dry-run mode)."""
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
        except Exception:
            return False
    
    def get_resolution_category(self, height: int) -> str:
        """Categorize by resolution using config thresholds."""
        if height >= self.config.RES_1080P:
            return 'HD_1080p+'
        elif height >= self.config.RES_720P:
            return 'HD_720p'
        elif height >= self.config.RES_480P:
            return 'SD_480p'
        else:
            return 'Low_Quality'
    
    def organize_file(self, path: str, height: int) -> bool:
        """Organize file by resolution (or log in dry-run mode)."""
        category = self.get_resolution_category(height)
        target_dir = self.organized_dir / category
        
        src = Path(path)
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
        except Exception:
            return False


# =============================================================================
# REFINERY ENGINE (Enhanced UX with filename display)
# =============================================================================

class RefineryEngine:
    """Main orchestration engine for THE REFINERY v2.1."""
    
    def __init__(self, source_dir: str, db_path: str, config: RefineryConfig = None):
        self.source_dir = Path(source_dir)
        self.config = config or DEFAULT_CONFIG
        self.db = RefineryDB(db_path, batch_size=self.config.BATCH_SIZE)
        self.logger = setup_logging(self.config)
        self.organizer = OrganizationManager(source_dir, self.config, self.logger)
        self.console = Console()
        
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
    
    def _truncate_filename(self, name: str, max_len: int = 30) -> str:
        """Truncate filename for display."""
        if len(name) <= max_len:
            return name
        return name[:max_len-3] + "..."
    
    # -------------------------------------------------------------------------
    # PHASE 0: Pre-check
    # -------------------------------------------------------------------------
    def phase0_precheck(self, progress: Progress) -> None:
        """Sync database with disk."""
        task = progress.add_task("[dim]Phase 0: Pre-check...", total=None)
        
        active_files = self.db.get_active_file_paths()
        if not active_files:
            progress.update(task, completed=100, total=100, 
                          description="[green]Phase 0: No files to verify ✓")
            return
        
        progress.update(task, total=len(active_files), completed=0)
        
        missing_ids = []
        for file_id, file_path in active_files:
            if not Path(file_path).exists():
                missing_ids.append(file_id)
            progress.advance(task)
        
        if missing_ids:
            self.db.mark_missing(missing_ids)
            self.stats['missing_files'] = len(missing_ids)
        
        msg = f" ({len(missing_ids)} missing)" if missing_ids else ""
        progress.update(task, description=f"[green]Phase 0: Pre-check complete{msg} ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 1: Indexing (with filename display)
    # -------------------------------------------------------------------------
    def phase1_indexing(self, progress: Progress) -> None:
        """Walk directory and index new files."""
        task = progress.add_task("[cyan]Phase 1: Scanning...", total=None)
        
        count = 0
        for root, _, files in os.walk(self.source_dir):
            if '__TRASH_BIN__' in root or '__QUARANTINE__' in root or 'Organized' in root:
                continue
            
            for filename in files:
                filepath = Path(root) / filename
                if self._is_video_file(filepath) and filepath.exists():
                    # Update progress with current filename
                    progress.update(task, 
                        description=f"[cyan]Phase 1: {self._truncate_filename(filename)}")
                    
                    if self.db.insert_file(str(filepath)):
                        count += 1
        
        self.db.force_commit()
        self.stats['files_indexed'] = count
        progress.update(task, completed=100, total=100, 
                       description=f"[green]Phase 1: Indexed {count} new files ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 2: Exact Duplicates (with filename display)
    # -------------------------------------------------------------------------
    def phase2_exact_duplicates(self, progress: Progress) -> None:
        """Find and remove exact duplicates via SHA-256."""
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
                
                # Update with current filename
                progress.update(task, 
                    description=f"[yellow]Phase 2: {self._truncate_filename(filename)}")
                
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
    # PHASE 3: Visual Analysis (with filename display + bitrate fallback)
    # -------------------------------------------------------------------------
    def phase3_visual_analysis(self, progress: Progress) -> None:
        """Extract metadata and compute pHash signatures."""
        hashed_files = self.db.get_files_by_status(FileStatus.HASHED)
        if not hashed_files:
            progress.add_task("[green]Phase 3: No files to analyze ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[magenta]Phase 3: Analyzing...", total=len(hashed_files))
        
        def analyze_file(f: VideoFile) -> Tuple[int, Dict[str, Any], str, str]:
            result = {'status': FileStatus.METADATA_EXTRACTED.value}
            
            # Pass size_bytes for bitrate fallback calculation
            meta = VideoAnalyzer.extract_metadata(
                f.path, 
                size_bytes=f.size_bytes,
                timeout=self.config.FFMPEG_TIMEOUT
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
                    
                    # Update with current filename
                    progress.update(task, 
                        description=f"[magenta]Phase 3: {self._truncate_filename(filename)}")
                    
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
        
        msg_parts = [f"Analyzed {len(hashed_files)} files"]
        if self.stats['broken_files'] > 0:
            msg_parts.append(f"{self.stats['broken_files']} broken")
        if self.stats['processing_errors'] > 0:
            msg_parts.append(f"{self.stats['processing_errors']} errors")
        progress.update(task, description=f"[green]Phase 3: {', '.join(msg_parts)} ✓")
    
    # -------------------------------------------------------------------------
    # PHASE 4: Fuzzy Matching
    # -------------------------------------------------------------------------
    def phase4_fuzzy_matching(self, progress: Progress) -> None:
        """Find visual duplicates using strict pHash comparison."""
        files = self.db.find_files_for_fuzzy_match()
        if len(files) < 2:
            progress.add_task("[green]Phase 4: No files to compare ✓", total=1, completed=1)
            return
        
        # Group by similar duration
        duration_groups: Dict[int, List[VideoFile]] = {}
        for f in files:
            if f.duration:
                key = int(f.duration)
                if key not in duration_groups:
                    duration_groups[key] = []
                duration_groups[key].append(f)
        
        total_comparisons = sum(
            len(g) * (len(g) - 1) // 2 
            for g in duration_groups.values() if len(g) > 1
        )
        
        if total_comparisons == 0:
            progress.add_task("[green]Phase 4: No similar durations ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[blue]Phase 4: Fuzzy matching...", total=total_comparisons)
        
        visual_dupes = 0
        space_freed = 0
        processed_ids = set()
        
        for duration_key, group in duration_groups.items():
            if len(group) < 2:
                continue
            
            for i, file1 in enumerate(group):
                if file1.id in processed_ids:
                    continue
                
                for file2 in group[i+1:]:
                    if file2.id in processed_ids:
                        continue
                    
                    progress.advance(task)
                    
                    # Duration tolerance
                    if abs((file1.duration or 0) - (file2.duration or 0)) > self.config.DURATION_TOLERANCE:
                        continue
                    
                    # Coarse size filter
                    size1, size2 = file1.size_bytes, file2.size_bytes
                    if size1 > 0 and size2 > 0:
                        size_ratio = abs(size1 - size2) / max(size1, size2)
                        if size_ratio > self.config.SIZE_TOLERANCE_RATIO:
                            continue
                    
                    # STRICT pHash comparison
                    avg_distance = VideoAnalyzer.hamming_distance_strict(file1.phash, file2.phash)
                    
                    if avg_distance < self.config.PHASH_THRESHOLD:
                        winner, loser = self._compare_quality(file1, file2)
                        
                        # Update with loser filename
                        progress.update(task, 
                            description=f"[blue]Phase 4: Match! {self._truncate_filename(loser.filename)}")
                        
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
        """Compare quality: Resolution > Bitrate > Size. Returns (winner, loser)."""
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
        """Organize surviving files by resolution."""
        files = self.db.get_files_by_status(FileStatus.METADATA_EXTRACTED)
        if not files:
            progress.add_task("[green]Phase 5: No files to organize ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[cyan]Phase 5: Organizing...", total=len(files))
        
        organized = 0
        for f in files:
            # Update with current filename
            progress.update(task, 
                description=f"[cyan]Phase 5: {self._truncate_filename(f.filename)}")
            
            height = f.height or 0
            if self.organizer.organize_file(f.path, height):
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
    def run(self) -> None:
        """Execute all refinery phases."""
        mode_text = "[bold red]🔴 LIVE MODE[/]" if not self.config.DRY_RUN else "[bold yellow]🔒 DRY-RUN MODE[/]"
        self.console.print(Panel.fit(
            f"[bold cyan]THE REFINERY v2.1[/]\n[dim]Ultimate Video Deduplication[/]\n{mode_text}",
            border_style="cyan"
        ))
        self.console.print()
        
        if self.config.DRY_RUN:
            self.console.print("[yellow]⚠️ Dry-run mode: No files will be modified. Use --no-dry-run to enable real operations.[/]\n")
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
            console=self.console,
            expand=True
        ) as progress:
            self.phase0_precheck(progress)
            self.phase1_indexing(progress)
            self.phase2_exact_duplicates(progress)
            self.phase3_visual_analysis(progress)
            self.phase4_fuzzy_matching(progress)
            self.phase5_organization(progress)
        
        self.console.print()
        self.console.print(self._create_stats_panel())
        
        self.console.print()
        summary = Text()
        summary.append("\n✅ Refinement Complete!\n", style="bold green")
        summary.append(f"   • {self.stats['exact_duplicates'] + self.stats['visual_duplicates']} duplicates ", style="dim")
        summary.append("would be " if self.config.DRY_RUN else "", style="dim")
        summary.append("eliminated\n", style="dim")
        summary.append(f"   • {self._format_bytes(self.stats['space_reclaimed'])} ", style="dim")
        summary.append("would be " if self.config.DRY_RUN else "", style="dim")
        summary.append("reclaimed\n", style="dim")
        summary.append(f"   • {self.stats['files_organized']} files ", style="dim")
        summary.append("would be " if self.config.DRY_RUN else "", style="dim")
        summary.append("organized\n", style="dim")
        
        if self.config.DRY_RUN:
            summary.append("\n[yellow]💡 Run with --no-dry-run to apply changes.[/]\n", style="yellow")
        
        self.console.print(Panel(summary, border_style="green"))
        
        self.db.close()


# =============================================================================
# CLI
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description='THE REFINERY v2.1 - Ultimate Video Deduplication',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  python the_refinery.py --path /videos                    # Dry-run (safe)
  python the_refinery.py --path /videos --no-dry-run       # LIVE mode
  python the_refinery.py --path /videos --log refinery.log
        '''
    )
    
    parser.add_argument('--path', '-p', type=str, required=True,
                        help='Path to video directory')
    parser.add_argument('--db', '-d', type=str, default=None,
                        help='Path to SQLite database')
    parser.add_argument('--log', '-l', type=str, default=None,
                        help='Path to log file')
    parser.add_argument('--no-dry-run', action='store_true', default=False,
                        help='LIVE MODE: Actually delete/move files (default: dry-run)')
    parser.add_argument('--threshold', type=int, default=10,
                        help='pHash average distance threshold (default: 10)')
    
    args = parser.parse_args()
    
    # Dependency check
    console = Console()
    console.print("[dim]Checking dependencies...[/]")
    deps_ok, dep_errors = check_dependencies()
    if not deps_ok:
        console.print("[red]Dependency check failed:[/]")
        for err in dep_errors:
            console.print(f"  [red]• {err}[/]")
        sys.exit(1)
    console.print("[green]✓ Dependencies OK[/]\n")
    
    # Validate path
    source_dir = Path(args.path).resolve()
    if not source_dir.exists() or not source_dir.is_dir():
        print(f"Error: Invalid path: {source_dir}")
        sys.exit(1)
    
    # Config
    db_path = args.db or str(source_dir / 'refinery.db')
    config = RefineryConfig(
        LOG_FILE=args.log,
        DRY_RUN=not args.no_dry_run,
        PHASH_THRESHOLD=args.threshold
    )
    
    # Run
    try:
        engine = RefineryEngine(str(source_dir), db_path, config)
        engine.run()
    except KeyboardInterrupt:
        print("\n\nOperation cancelled. Progress saved to database.")
        sys.exit(0)
    except Exception as e:
        print(f"\nError: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()

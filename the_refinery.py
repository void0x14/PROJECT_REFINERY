#!/usr/bin/env python3
"""
THE REFINERY - Advanced Video Deduplication & Organization System
=================================================================
A robust Python script to analyze, clean, and organize large video collections.

Features:
- Phase 0: Pre-check (DB/Disk sync)
- Phase 1: Database & Indexing (SQLite-backed, resume-able)
- Phase 2: Exact Duplicate Removal (SHA-256)
- Phase 3: Visual & Metadata Analysis (FFmpeg + pHash)
- Phase 4: Fuzzy Matching (Duration + Visual similarity)
- Phase 5: Organization (Quality-based folder structure)

Author: Generated for PROJECT_REFINERY
Version: 1.3.0
"""

import os
import sys
import re
import json
import hashlib
import sqlite3
import shutil
import tempfile
import argparse
import logging
import subprocess
import signal
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, List, Tuple, Dict, Any, Set
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError
from enum import Enum
from io import BytesIO
from logging.handlers import RotatingFileHandler

# Third-party imports
try:
    import ffmpeg
except ImportError:
    sys.exit("Error: ffmpeg-python not installed. Run: pip install ffmpeg-python")

try:
    from PIL import Image
    import imagehash
except ImportError:
    sys.exit("Error: Pillow or imagehash not installed. Run: pip install Pillow imagehash")

try:
    from rich.console import Console
    from rich.live import Live
    from rich.table import Table
    from rich.panel import Panel
    from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TaskProgressColumn, TimeElapsedColumn
    from rich.layout import Layout
    from rich.text import Text
except ImportError:
    sys.exit("Error: rich not installed. Run: pip install rich")


# =============================================================================
# CONFIGURATION
# =============================================================================

VIDEO_EXTENSIONS = {'.mp4', '.mkv', '.avi', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.mpeg', '.mpg', '.3gp'}

class FileStatus(Enum):
    NEW = "NEW"
    HASHED = "HASHED"
    METADATA_EXTRACTED = "METADATA_EXTRACTED"
    PROCESSED = "PROCESSED"
    DELETED = "DELETED"
    BROKEN = "BROKEN"  # Corrupt or unreadable files
    MISSING = "MISSING"  # File no longer exists on disk
    PROCESSING_ERROR = "PROCESSING_ERROR"  # Metadata OK but thumbnail/pHash failed


@dataclass
class RefineryConfig:
    """Centralized configuration for THE REFINERY."""
    # Resolution thresholds
    res_1080p: int = 1080
    res_720p: int = 720
    res_480p: int = 480
    
    # pHash comparison threshold (Hamming distance)
    phash_threshold: int = 5
    
    # Duration tolerance for fuzzy matching (seconds)
    duration_tolerance: float = 1.0
    
    # Thumbnail extraction points (percentage of duration)
    thumbnail_points: Tuple[float, ...] = (0.15, 0.50, 0.85)
    
    # Worker threads for parallel processing
    max_workers: int = 4
    
    # FFmpeg timeout in seconds (prevents hanging on corrupt files)
    ffmpeg_timeout: int = 30
    
    # Batch size for database commits
    db_batch_size: int = 50
    
    # Size tolerance ratio for coarse matching (e.g., 0.2 = 20% difference allowed)
    size_tolerance_ratio: float = 0.3
    
    # Logging level
    log_level: int = logging.INFO
    
    # Log file path (None = no file logging)
    log_file: Optional[str] = None
    
    # Dry-run mode (no file modifications)
    dry_run: bool = False


# Global default config (can be overridden)
DEFAULT_CONFIG = RefineryConfig()


# =============================================================================
# LOGGING SETUP
# =============================================================================

def setup_logging(config: RefineryConfig, console: 'Console') -> logging.Logger:
    """Configure structured logging with optional file output."""
    logger = logging.getLogger('refinery')
    logger.setLevel(config.log_level)
    logger.handlers.clear()
    
    # Console handler (minimal - rich handles main output)
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)  # Only warnings+ to console
    console_handler.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    logger.addHandler(console_handler)
    
    # File handler (detailed logs)
    if config.log_file:
        file_handler = RotatingFileHandler(
            config.log_file, maxBytes=10*1024*1024, backupCount=3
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
    """
    Check if required external dependencies (ffmpeg, ffprobe) are available.
    Returns (success, list_of_errors).
    """
    errors = []
    
    # Check ffmpeg
    try:
        result = subprocess.run(
            ['ffmpeg', '-version'],
            capture_output=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        )
        if result.returncode != 0:
            errors.append("ffmpeg found but returned error")
    except FileNotFoundError:
        errors.append("ffmpeg not found in PATH. Install FFmpeg and ensure it's in your system PATH.")
    except subprocess.TimeoutExpired:
        errors.append("ffmpeg check timed out")
    except Exception as e:
        errors.append(f"ffmpeg check failed: {e}")
    
    # Check ffprobe
    try:
        result = subprocess.run(
            ['ffprobe', '-version'],
            capture_output=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        )
        if result.returncode != 0:
            errors.append("ffprobe found but returned error")
    except FileNotFoundError:
        errors.append("ffprobe not found in PATH. Install FFmpeg and ensure it's in your system PATH.")
    except subprocess.TimeoutExpired:
        errors.append("ffprobe check timed out")
    except Exception as e:
        errors.append(f"ffprobe check failed: {e}")
    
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
# DATABASE CLASS
# =============================================================================

class RefineryDB:
    """SQLite database manager for THE REFINERY."""
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._create_schema()
    
    def _create_schema(self):
        """Create the database schema if it doesn't exist."""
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
        """Insert a new file into the database. Returns the file ID or None if exists."""
        try:
            # Normalize path for consistent storage
            normalized_path = os.path.normpath(path)
            p = Path(normalized_path)
            cursor = self.conn.cursor()
            cursor.execute('''
                INSERT OR IGNORE INTO files (path, filename, extension, size_bytes, status)
                VALUES (?, ?, ?, ?, ?)
            ''', (normalized_path, p.name, p.suffix.lower(), p.stat().st_size, FileStatus.NEW.value))
            self.conn.commit()
            return cursor.lastrowid if cursor.rowcount > 0 else None
        except Exception:
            return None
    
    def get_files_by_status(self, status: FileStatus) -> List[VideoFile]:
        """Get all files with a specific status."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT * FROM files WHERE status = ?', (status.value,))
        return [VideoFile(**dict(row)) for row in cursor.fetchall()]
    
    def get_all_active_files(self) -> List[VideoFile]:
        """Get all files that are not deleted."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT * FROM files WHERE status != ?', (FileStatus.DELETED.value,))
        return [VideoFile(**dict(row)) for row in cursor.fetchall()]
    
    def update_file(self, file_id: int, **kwargs):
        """Update file fields."""
        if not kwargs:
            return
        set_clause = ', '.join(f'{k} = ?' for k in kwargs.keys())
        values = list(kwargs.values()) + [file_id]
        cursor = self.conn.cursor()
        cursor.execute(f'UPDATE files SET {set_clause} WHERE id = ?', values)
        self.conn.commit()
    
    def find_duplicate_hashes(self) -> Dict[str, List[VideoFile]]:
        """Find files with duplicate SHA-256 hashes."""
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
        """Get files ready for fuzzy matching (have metadata but not processed)."""
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT * FROM files 
            WHERE status = ? AND duration IS NOT NULL AND phash IS NOT NULL
        ''', (FileStatus.METADATA_EXTRACTED.value,))
        return [VideoFile(**dict(row)) for row in cursor.fetchall()]
    
    def get_file_count(self, status: Optional[FileStatus] = None) -> int:
        """Get count of files, optionally filtered by status."""
        cursor = self.conn.cursor()
        if status:
            cursor.execute('SELECT COUNT(*) FROM files WHERE status = ?', (status.value,))
        else:
            cursor.execute('SELECT COUNT(*) FROM files WHERE status != ?', (FileStatus.DELETED.value,))
        return cursor.fetchone()[0]
    
    def get_total_size(self, status: Optional[FileStatus] = None) -> int:
        """Get total size of files in bytes."""
        cursor = self.conn.cursor()
        if status:
            cursor.execute('SELECT COALESCE(SUM(size_bytes), 0) FROM files WHERE status = ?', (status.value,))
        else:
            cursor.execute('SELECT COALESCE(SUM(size_bytes), 0) FROM files WHERE status != ?', (FileStatus.DELETED.value,))
        return cursor.fetchone()[0]
    
    def get_all_tracked_paths(self) -> Set[str]:
        """Get all paths currently tracked in the database."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT path FROM files')
        return {row['path'] for row in cursor.fetchall()}
    
    def get_active_file_paths(self) -> List[Tuple[int, str]]:
        """Get (id, path) for all active (non-deleted, non-broken) files."""
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT id, path FROM files 
            WHERE status NOT IN (?, ?, ?)
        ''', (FileStatus.DELETED.value, FileStatus.BROKEN.value, FileStatus.MISSING.value))
        return [(row['id'], row['path']) for row in cursor.fetchall()]
    
    def batch_update_status(self, file_ids: List[int], status: FileStatus):
        """Update status for multiple files at once."""
        if not file_ids:
            return
        cursor = self.conn.cursor()
        cursor.executemany(
            'UPDATE files SET status = ? WHERE id = ?',
            [(status.value, fid) for fid in file_ids]
        )
        self.conn.commit()
    
    def batch_update_files(self, updates: List[Tuple[int, Dict[str, Any]]]):
        """
        Batch update multiple files with different values.
        updates: List of (file_id, {field: value, ...})
        """
        if not updates:
            return
        cursor = self.conn.cursor()
        for file_id, fields in updates:
            if fields:
                set_clause = ', '.join(f'{k} = ?' for k in fields.keys())
                values = list(fields.values()) + [file_id]
                cursor.execute(f'UPDATE files SET {set_clause} WHERE id = ?', values)
        self.conn.commit()
    
    def mark_missing_files(self, file_ids: List[int]) -> int:
        """Mark files as MISSING. Returns count of files marked."""
        if not file_ids:
            return 0
        cursor = self.conn.cursor()
        cursor.executemany(
            'UPDATE files SET status = ? WHERE id = ?',
            [(FileStatus.MISSING.value, fid) for fid in file_ids]
        )
        self.conn.commit()
        return len(file_ids)
    
    def close(self):
        """Close the database connection."""
        self.conn.close()


# =============================================================================
# VIDEO ANALYZER CLASS
# =============================================================================

class VideoAnalyzer:
    """Handles video file analysis: hashing, metadata extraction, and pHash computation."""
    
    @staticmethod
    def compute_sha256(path: str, chunk_size: int = 65536) -> Optional[str]:
        """Compute SHA-256 hash of a file using chunked reading."""
        try:
            sha256_hash = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    sha256_hash.update(chunk)
            return sha256_hash.hexdigest()
        except Exception:
            return None
    
    @staticmethod
    def extract_metadata(path: str, timeout: int = None) -> Dict[str, Any]:
        """Extract video metadata using ffprobe with timeout protection."""
        if timeout is None:
            timeout = DEFAULT_CONFIG.ffmpeg_timeout
        try:
            # Use subprocess with timeout to prevent hanging on corrupt files
            cmd = ['ffprobe', '-v', 'quiet', '-print_format', 'json', '-show_format', '-show_streams', path]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            
            if result.returncode != 0:
                return {'_broken': True}
            
            import json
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
            
            # Check for zero/invalid values indicating corrupt file
            if duration <= 0 and width <= 0 and height <= 0:
                return {'_broken': True}
            
            return {
                'duration': duration,
                'width': width,
                'height': height,
                'bitrate': bitrate
            }
        except subprocess.TimeoutExpired:
            return {'_broken': True, '_timeout': True}
        except Exception:
            return {'_broken': True}
    
    @staticmethod
    def extract_thumbnail(path: str, timestamp: float, timeout: int = None) -> Optional[Image.Image]:
        """Extract a single thumbnail at the specified timestamp with timeout protection."""
        if timeout is None:
            timeout = DEFAULT_CONFIG.ffmpeg_timeout
        try:
            # Build ffmpeg command with timeout
            cmd = [
                'ffmpeg', '-ss', str(timestamp), '-i', path,
                '-vframes', '1', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'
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
    def get_combined_signature(cls, path: str, duration: float) -> Optional[str]:
        """Generate combined pHash signature from multiple thumbnails."""
        if duration <= 0:
            return None
        
        hashes = []
        for point in THUMBNAIL_POINTS:
            timestamp = duration * point
            img = cls.extract_thumbnail(path, timestamp)
            if img:
                h = cls.compute_phash(img)
                if h:
                    hashes.append(h)
                img.close()
        
        if not hashes:
            return None
        
        # Combine hashes into a single signature (concatenated)
        return '|'.join(hashes)
    
    @staticmethod
    def hamming_distance(sig1: str, sig2: str) -> int:
        """Calculate minimum Hamming distance between two combined signatures."""
        if not sig1 or not sig2:
            return 999
        
        hashes1 = sig1.split('|')
        hashes2 = sig2.split('|')
        
        min_distance = 999
        for h1 in hashes1:
            for h2 in hashes2:
                try:
                    hash1 = imagehash.hex_to_hash(h1)
                    hash2 = imagehash.hex_to_hash(h2)
                    distance = hash1 - hash2
                    min_distance = min(min_distance, distance)
                except Exception:
                    continue
        
        return min_distance


# =============================================================================
# ORGANIZATION MANAGER CLASS
# =============================================================================

class OrganizationManager:
    """Manages file organization, deletion, and categorization."""
    
    def __init__(self, base_dir: str, dry_run: bool = False, logger: logging.Logger = None):
        self.base_dir = Path(base_dir)
        self.trash_dir = self.base_dir / '__TRASH_BIN__'
        self.quarantine_dir = self.base_dir / '__QUARANTINE__'
        self.organized_dir = self.base_dir / 'Organized'
        self.dry_run = dry_run
        self.logger = logger or logging.getLogger('refinery')
    
    @staticmethod
    def select_best_filename(files: List[VideoFile]) -> VideoFile:
        """
        Select the file with the best (most descriptive) filename.
        
        Scoring Algorithm:
        - BONUS: Contains dates (2024, 2025, etc.) = +20
        - BONUS: Contains resolution hints (1080p, 4k, hd) = +15
        - BONUS: More words/segments in name = +2 per word
        - BONUS: Longer meaningful name = +0.1 per char (max +10)
        - PENALTY: Generic duplicate patterns (1), copy = -30
        - PENALTY: Very short names (<8 chars) = -20
        - PENALTY: Only digits/random chars = -25
        
        Higher score = better filename to keep.
        """
        def filename_score(f: VideoFile) -> float:
            name = Path(f.filename).stem  # Remove extension
            lower_name = name.lower()
            score = 0.0
            
            # BONUS: Contains year (descriptive context)
            if re.search(r'20[1-2][0-9]', name):
                score += 20
            
            # BONUS: Contains date patterns (YYYY-MM-DD, YYYYMMDD)
            if re.search(r'\d{4}[-_]?\d{2}[-_]?\d{2}', name):
                score += 10
            
            # BONUS: Contains resolution hints
            if re.search(r'(1080p?|720p?|480p?|4k|2k|hd|fullhd|uhd)', lower_name):
                score += 15
            
            # BONUS: Word count (more descriptive = better)
            words = re.split(r'[_\-\s\.]+', name)
            meaningful_words = [w for w in words if len(w) > 2 and not w.isdigit()]
            score += len(meaningful_words) * 2
            
            # BONUS: Length bonus for meaningful names (capped)
            score += min(len(name) * 0.1, 10)
            
            # PENALTY: Generic duplicate patterns
            if re.search(r'\(\d+\)', lower_name):  # (1), (2), etc
                score -= 30
            if 'copy' in lower_name or 'kopya' in lower_name:
                score -= 30
            if re.search(r'_\d+$', name):  # Ends with _1, _2
                score -= 15
            
            # PENALTY: Very short cryptic names
            if len(name) < 8:
                score -= 20
            
            # PENALTY: Mostly random/meaningless (high digit ratio)
            digit_ratio = sum(c.isdigit() for c in name) / max(len(name), 1)
            if digit_ratio > 0.7:
                score -= 25
            
            # PENALTY: Single letter/number names like "v1", "a", "1"
            if len(name) <= 3:
                score -= 30
            
            return score
        
        return max(files, key=filename_score)
    
    def delete_file(self, path: str) -> bool:
        """Permanently delete a file. In dry-run mode, only logs the action."""
        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would DELETE: {path}")
            return True
        try:
            os.remove(path)
            return True
        except Exception:
            return False
    
    def move_to_trash(self, path: str) -> bool:
        """Move a file to the trash bin directory. In dry-run mode, only logs the action."""
        src = Path(path)
        dst = self.trash_dir / src.name
        
        # Calculate actual destination for logging
        counter = 1
        while dst.exists():
            dst = self.trash_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would MOVE to trash: {path} -> {dst}")
            return True
        
        try:
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except Exception:
            return False
    
    def move_to_quarantine(self, path: str) -> bool:
        """Move a corrupt/broken file to the quarantine directory. In dry-run mode, only logs the action."""
        src = Path(path)
        if not src.exists():
            return False
        
        dst = self.quarantine_dir / src.name
        
        # Calculate actual destination for logging
        counter = 1
        while dst.exists():
            dst = self.quarantine_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would QUARANTINE: {path} -> {dst}")
            return True
        
        try:
            self.quarantine_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except Exception:
            return False
    
    @staticmethod
    def get_resolution_category(height: int) -> str:
        """Categorize video by resolution."""
        if height >= RES_1080P:
            return 'HD_1080p+'
        elif height >= RES_720P:
            return 'HD_720p'
        elif height >= RES_480P:
            return 'SD_480p'
        else:
            return 'Low_Quality'
    
    def organize_file(self, path: str, height: int) -> bool:
        """Move file to the appropriate resolution folder. In dry-run mode, only logs the action."""
        category = self.get_resolution_category(height)
        target_dir = self.organized_dir / category
        
        src = Path(path)
        dst = target_dir / src.name
        
        # Calculate actual destination for logging
        counter = 1
        while dst.exists():
            dst = target_dir / f"{src.stem}_{counter}{src.suffix}"
            counter += 1
        
        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would ORGANIZE: {path} -> {dst}")
            return True
        
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return True
        except Exception:
            return False


# =============================================================================
# REFINERY ENGINE CLASS
# =============================================================================

class RefineryEngine:
    """Main orchestration engine for THE REFINERY."""
    
    def __init__(self, source_dir: str, db_path: str, config: RefineryConfig = None):
        self.source_dir = Path(source_dir)
        self.config = config or DEFAULT_CONFIG
        self.db = RefineryDB(db_path)
        self.console = Console()
        self.logger = setup_logging(self.config, self.console)
        self.organizer = OrganizationManager(
            source_dir, 
            dry_run=self.config.dry_run, 
            logger=self.logger
        )
        
        # Statistics
        self.stats = {
            'missing_files': 0,
            'files_indexed': 0,
            'exact_duplicates': 0,
            'visual_duplicates': 0,
            'broken_files': 0,
            'space_reclaimed': 0,
            'files_organized': 0
        }
    
    def _is_video_file(self, path: Path) -> bool:
        """Check if a file is a video based on extension."""
        return path.suffix.lower() in VIDEO_EXTENSIONS
    
    def phase0_precheck(self, progress: Progress) -> None:
        """
        Phase 0: Sync database with disk state.
        Mark files in DB that no longer exist on disk as MISSING.
        """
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
                self.logger.info(f"File no longer exists: {file_path}")
            progress.advance(task)
        
        if missing_ids:
            self.db.mark_missing_files(missing_ids)
            self.stats['missing_files'] = len(missing_ids)
            self.logger.warning(f"Marked {len(missing_ids)} missing files")
        
        msg = f" ({len(missing_ids)} missing)" if missing_ids else ""
        progress.update(task, description=f"[green]Phase 0: Pre-check complete{msg} ✓")
    
    def _is_video_file(self, path: Path) -> bool:
        """Check if a file is a video based on extension."""
        return path.suffix.lower() in VIDEO_EXTENSIONS
    
    def phase1_indexing(self, progress: Progress) -> None:
        """Phase 1: Walk directory and index new files."""
        task = progress.add_task("[cyan]Phase 1: Indexing files...", total=None)
        
        count = 0
        for root, _, files in os.walk(self.source_dir):
            # Skip our created directories
            if '__TRASH_BIN__' in root or '__QUARANTINE__' in root or 'Organized' in root:
                continue
            
            for filename in files:
                filepath = Path(root) / filename
                if self._is_video_file(filepath) and filepath.exists():
                    result = self.db.insert_file(str(filepath))
                    if result:
                        count += 1
                        progress.update(task, description=f"[cyan]Phase 1: Indexed {count} files...")
        
        self.stats['files_indexed'] = count
        progress.update(task, completed=100, total=100, description=f"[green]Phase 1: Indexed {count} new files ✓")
    
    def phase2_exact_duplicates(self, progress: Progress) -> None:
        """Phase 2: Calculate SHA-256 and remove exact duplicates."""
        new_files = self.db.get_files_by_status(FileStatus.NEW)
        if not new_files:
            task = progress.add_task("[green]Phase 2: No new files to hash ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[yellow]Phase 2: Computing SHA-256...", total=len(new_files))
        
        # Parallel hash computation
        def hash_file(f: VideoFile) -> Tuple[int, Optional[str]]:
            sha = VideoAnalyzer.compute_sha256(f.path)
            return f.id, sha
        
        with ThreadPoolExecutor(max_workers=self.config.max_workers) as executor:
            futures = {executor.submit(hash_file, f): f for f in new_files}
            for future in as_completed(futures):
                file_id, sha256 = future.result()
                if sha256:
                    self.db.update_file(file_id, sha256=sha256, status=FileStatus.HASHED.value)
                else:
                    # Can't hash file - likely corrupt or 0 byte, quarantine it
                    f = futures[future]
                    if self.organizer.move_to_quarantine(f.path):
                        self.db.update_file(file_id, status=FileStatus.BROKEN.value)
                        self.stats['broken_files'] += 1
                    else:
                        self.db.update_file(file_id, status=FileStatus.BROKEN.value)
                progress.advance(task)
        
        # Find and remove duplicates
        progress.update(task, description="[yellow]Phase 2: Finding duplicates...")
        duplicates = self.db.find_duplicate_hashes()
        
        deleted_count = 0
        space_freed = 0
        
        for sha256, files in duplicates.items():
            # Keep the best one, delete the rest
            keeper = self.organizer.select_best_filename(files)
            for f in files:
                if f.id != keeper.id:
                    if self.organizer.delete_file(f.path):
                        self.db.update_file(f.id, status=FileStatus.DELETED.value)
                        deleted_count += 1
                        space_freed += f.size_bytes
        
        self.stats['exact_duplicates'] = deleted_count
        self.stats['space_reclaimed'] += space_freed
        
        progress.update(task, description=f"[green]Phase 2: Removed {deleted_count} exact duplicates ✓")
    
    def phase3_visual_analysis(self, progress: Progress) -> None:
        """Phase 3: Extract metadata and compute pHash signatures."""
        hashed_files = self.db.get_files_by_status(FileStatus.HASHED)
        if not hashed_files:
            task = progress.add_task("[green]Phase 3: No files to analyze ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[magenta]Phase 3: Visual analysis...", total=len(hashed_files))
        
        def analyze_file(f: VideoFile) -> Tuple[int, Dict[str, Any], str]:
            """Returns (file_id, result_dict, original_path)"""
            result = {'status': FileStatus.METADATA_EXTRACTED.value}
            
            # Extract metadata
            meta = VideoAnalyzer.extract_metadata(f.path)
            
            # Check if file is broken
            if meta.get('_broken'):
                return f.id, {'status': FileStatus.BROKEN.value, '_broken': True}, f.path
            
            result.update(meta)
            
            # Compute pHash signature if we have duration
            if meta.get('duration', 0) > 0:
                phash_sig = VideoAnalyzer.get_combined_signature(f.path, meta['duration'])
                if phash_sig:
                    result['phash'] = phash_sig
                else:
                    # Metadata OK but pHash failed - mark as PROCESSING_ERROR
                    result['status'] = FileStatus.PROCESSING_ERROR.value
                    result['_processing_error'] = True
            
            return f.id, result, f.path
        
        # Batch update tracking
        pending_updates: List[Tuple[int, Dict[str, Any]]] = []
        batch_size = self.config.db_batch_size
        processing_errors = 0
        
        with ThreadPoolExecutor(max_workers=self.config.max_workers) as executor:
            futures = {executor.submit(analyze_file, f): f for f in hashed_files}
            for future in as_completed(futures):
                try:
                    file_id, result, file_path = future.result()
                    
                    # Handle broken files - quarantine them
                    if result.get('_broken'):
                        if self.organizer.move_to_quarantine(file_path):
                            self.stats['broken_files'] += 1
                        del result['_broken']
                        pending_updates.append((file_id, {'status': FileStatus.BROKEN.value}))
                    elif result.get('_processing_error'):
                        del result['_processing_error']
                        processing_errors += 1
                        pending_updates.append((file_id, result))
                    else:
                        pending_updates.append((file_id, result))
                    
                    # Batch commit when reaching batch_size
                    if len(pending_updates) >= batch_size:
                        self.db.batch_update_files(pending_updates)
                        pending_updates.clear()
                        
                except Exception as e:
                    self.logger.debug(f"Phase 3 error: {e}")
                progress.advance(task)
        
        # Commit remaining updates
        if pending_updates:
            self.db.batch_update_files(pending_updates)
        
        # Build summary message
        msg_parts = [f"Analyzed {len(hashed_files)} files"]
        if self.stats['broken_files'] > 0:
            msg_parts.append(f"{self.stats['broken_files']} quarantined")
        if processing_errors > 0:
            msg_parts.append(f"{processing_errors} partial errors")
        progress.update(task, description=f"[green]Phase 3: {', '.join(msg_parts)} ✓")
    
    def phase4_fuzzy_matching(self, progress: Progress) -> None:
        """Phase 4: Find visual duplicates using duration + pHash."""
        files = self.db.find_files_for_fuzzy_match()
        if len(files) < 2:
            task = progress.add_task("[green]Phase 4: No files to compare ✓", total=1, completed=1)
            return
        
        # Create groups by similar duration
        duration_groups: Dict[int, List[VideoFile]] = {}
        for f in files:
            if f.duration:
                # Round duration to nearest second
                key = int(f.duration)
                if key not in duration_groups:
                    duration_groups[key] = []
                duration_groups[key].append(f)
        
        total_comparisons = sum(
            len(g) * (len(g) - 1) // 2 
            for g in duration_groups.values() 
            if len(g) > 1
        )
        
        if total_comparisons == 0:
            task = progress.add_task("[green]Phase 4: No similar durations ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[blue]Phase 4: Fuzzy matching...", total=total_comparisons)
        
        visual_dupes = 0
        space_freed = 0
        processed_ids = set()
        
        # Use config values
        duration_tolerance = self.config.duration_tolerance
        phash_threshold = self.config.phash_threshold
        size_tolerance = self.config.size_tolerance_ratio
        
        for duration_key, group in duration_groups.items():
            if len(group) < 2:
                continue
            
            # Check all pairs within this duration group
            for i, file1 in enumerate(group):
                if file1.id in processed_ids:
                    continue
                
                for file2 in group[i+1:]:
                    if file2.id in processed_ids:
                        continue
                    
                    progress.advance(task)
                    
                    # Check duration tolerance
                    if abs((file1.duration or 0) - (file2.duration or 0)) > duration_tolerance:
                        continue
                    
                    # COARSE FILTER: Check file size similarity before expensive pHash
                    size1, size2 = file1.size_bytes, file2.size_bytes
                    if size1 > 0 and size2 > 0:
                        size_ratio = abs(size1 - size2) / max(size1, size2)
                        if size_ratio > size_tolerance:
                            # Files too different in size, skip pHash comparison
                            self.logger.debug(f"Skipping pHash: size diff {size_ratio:.2%}")
                            continue
                    
                    # Compare pHash (expensive operation)
                    distance = VideoAnalyzer.hamming_distance(file1.phash, file2.phash)
                    
                    if distance < phash_threshold:
                        # Visual duplicate found! Determine winner
                        winner, loser = self._compare_quality(file1, file2)
                        
                        if self.organizer.move_to_trash(loser.path):
                            self.db.update_file(loser.id, status=FileStatus.DELETED.value)
                            processed_ids.add(loser.id)
                            visual_dupes += 1
                            space_freed += loser.size_bytes
        
        self.stats['visual_duplicates'] = visual_dupes
        self.stats['space_reclaimed'] += space_freed
        
        progress.update(task, description=f"[green]Phase 4: Found {visual_dupes} visual duplicates ✓")
    
    def _compare_quality(self, f1: VideoFile, f2: VideoFile) -> Tuple[VideoFile, VideoFile]:
        """Compare two files and return (winner, loser) based on quality."""
        # Compare resolution (higher wins)
        res1 = (f1.width or 0) * (f1.height or 0)
        res2 = (f2.width or 0) * (f2.height or 0)
        
        if res1 != res2:
            return (f1, f2) if res1 > res2 else (f2, f1)
        
        # Compare bitrate (higher wins)
        if (f1.bitrate or 0) != (f2.bitrate or 0):
            return (f1, f2) if (f1.bitrate or 0) > (f2.bitrate or 0) else (f2, f1)
        
        # Compare file size (higher wins - more data usually means better quality)
        return (f1, f2) if f1.size_bytes > f2.size_bytes else (f2, f1)
    
    def phase5_organization(self, progress: Progress) -> None:
        """Phase 5: Organize surviving files by resolution."""
        files = self.db.get_files_by_status(FileStatus.METADATA_EXTRACTED)
        if not files:
            task = progress.add_task("[green]Phase 5: No files to organize ✓", total=1, completed=1)
            return
        
        task = progress.add_task("[cyan]Phase 5: Organizing files...", total=len(files))
        
        organized = 0
        for f in files:
            height = f.height or 0
            if self.organizer.organize_file(f.path, height):
                self.db.update_file(f.id, status=FileStatus.PROCESSED.value)
                organized += 1
            progress.advance(task)
        
        self.stats['files_organized'] = organized
        progress.update(task, description=f"[green]Phase 5: Organized {organized} files ✓")
    
    def _format_bytes(self, bytes_val: int) -> str:
        """Format bytes to human-readable string."""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if bytes_val < 1024:
                return f"{bytes_val:.2f} {unit}"
            bytes_val /= 1024
        return f"{bytes_val:.2f} PB"
    
    def _create_stats_panel(self) -> Panel:
        """Create a statistics panel for the dashboard."""
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="green")
        
        table.add_row("📁 Files Indexed", str(self.stats['files_indexed']))
        table.add_row("👻 Missing Files", str(self.stats['missing_files']))
        table.add_row("🔍 Exact Duplicates Killed", str(self.stats['exact_duplicates']))
        table.add_row("🎬 Visual Duplicates Found", str(self.stats['visual_duplicates']))
        table.add_row("⚠️ Broken/Corrupt Files", str(self.stats['broken_files']))
        table.add_row("💾 Space Reclaimed", self._format_bytes(self.stats['space_reclaimed']))
        table.add_row("📂 Files Organized", str(self.stats['files_organized']))
        
        return Panel(table, title="[bold yellow]📊 Statistics", border_style="yellow")
    
    def run(self) -> None:
        """Execute all refinery phases."""
        self.console.print(Panel.fit(
            "[bold cyan]THE REFINERY[/]\n[dim]Advanced Video Deduplication & Organization System[/]",
            border_style="cyan"
        ))
        self.console.print()
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
            console=self.console,
            expand=True
        ) as progress:
            
            # Execute phases
            self.phase0_precheck(progress)
            self.phase1_indexing(progress)
            self.phase2_exact_duplicates(progress)
            self.phase3_visual_analysis(progress)
            self.phase4_fuzzy_matching(progress)
            self.phase5_organization(progress)
        
        # Final statistics
        self.console.print()
        self.console.print(self._create_stats_panel())
        
        # Summary
        self.console.print()
        summary = Text()
        summary.append("\n✅ Refinement Complete!\n", style="bold green")
        summary.append(f"   • {self.stats['exact_duplicates'] + self.stats['visual_duplicates']} duplicates eliminated\n", style="dim")
        summary.append(f"   • {self._format_bytes(self.stats['space_reclaimed'])} reclaimed\n", style="dim")
        summary.append(f"   • {self.stats['files_organized']} files organized\n", style="dim")
        
        if self.stats['visual_duplicates'] > 0:
            summary.append(f"\n⚠️ Visual duplicates moved to: {self.organizer.trash_dir}\n", style="yellow")
            summary.append("   Review and delete manually when confident.\n", style="dim")
        
        self.console.print(Panel(summary, border_style="green"))
        
        self.db.close()


# =============================================================================
# CLI ENTRY POINT
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description='THE REFINERY - Advanced Video Deduplication & Organization System',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  python the_refinery.py --path /videos
  python the_refinery.py --path /videos --db /custom/path/refinery.db
  python the_refinery.py --path /videos --log refinery.log
  python the_refinery.py --path /videos --dry-run
        '''
    )
    
    parser.add_argument(
        '--path', '-p',
        type=str,
        required=True,
        help='Path to the directory containing video files'
    )
    
    parser.add_argument(
        '--db', '-d',
        type=str,
        default=None,
        help='Path to the SQLite database file (default: <path>/refinery.db)'
    )
    
    parser.add_argument(
        '--log', '-l',
        type=str,
        default=None,
        help='Path to log file for detailed logging (optional)'
    )
    
    parser.add_argument(
        '--dry-run',
        action='store_true',
        default=False,
        help='Simulation mode: analyze and report without actually deleting/moving files'
    )
    
    args = parser.parse_args()
    
    # Pre-flight check: Verify dependencies
    console = Console()
    console.print("[dim]Checking dependencies...[/]")
    deps_ok, dep_errors = check_dependencies()
    if not deps_ok:
        console.print("[red]Dependency check failed:[/]")
        for err in dep_errors:
            console.print(f"  [red]• {err}[/]")
        sys.exit(1)
    console.print("[green]✓ Dependencies OK[/]\n")
    
    # Validate source path
    source_dir = Path(args.path).resolve()
    if not source_dir.exists():
        print(f"Error: Path does not exist: {source_dir}")
        sys.exit(1)
    
    if not source_dir.is_dir():
        print(f"Error: Path is not a directory: {source_dir}")
        sys.exit(1)
    
    # Set database path
    db_path = args.db if args.db else str(source_dir / 'refinery.db')
    
    # Create config with optional log file and dry-run mode
    config = RefineryConfig(log_file=args.log, dry_run=args.dry_run)
    
    # Dry-run banner
    if config.dry_run:
        console.print(Panel.fit(
            "[bold yellow]🔒 DRY-RUN MODE[/]\n[dim]No files will be deleted, moved, or modified.[/]",
            border_style="yellow"
        ))
        console.print()
    
    # Run the refinery
    try:
        engine = RefineryEngine(str(source_dir), db_path, config)
        engine.run()
    except KeyboardInterrupt:
        print("\n\nOperation cancelled by user. Progress saved to database.")
        sys.exit(0)
    except Exception as e:
        print(f"\nError: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()

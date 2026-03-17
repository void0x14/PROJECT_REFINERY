import sqlite3
import threading
import logging
from pathlib import Path
from typing import List, Tuple, Dict, Any, Optional

from src.domain.model import VideoFile, FileStatus
from src.domain.ports import VideoRepository


class SqliteVideoRepository(VideoRepository):
    """
    SQLite implementation of the VideoRepository Port.
    Handles data persistence with thread-safety and optimized batch commits.
    """
    
    def __init__(self, db_path: str, batch_size: int, cache_size: int, busy_timeout: int, logger: logging.Logger):
        self.db_path = db_path
        self.batch_size = batch_size
        self.logger = logger
        self._lock = threading.Lock()
        self._pending_updates = 0
        
        try:
            self.conn = sqlite3.connect(db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self._setup_pragmas(cache_size, busy_timeout)
            self._create_schema()
        except sqlite3.Error as e:
            self.logger.error(f"DB init failed: {e}", exc_info=True)
            raise
    
    def _setup_pragmas(self, cache_size: int, busy_timeout: int):
        try:
            cursor = self.conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute(f"PRAGMA cache_size={cache_size};")
            cursor.execute(f"PRAGMA busy_timeout={busy_timeout};")
            cursor.execute("PRAGMA temp_store=MEMORY;")
            cursor.execute("PRAGMA auto_vacuum=INCREMENTAL;")
            self.conn.commit()
        except sqlite3.Error as e:
            self.logger.warning(f"PRAGMA setup warning: {e}")
            
    def _create_schema(self):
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
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_status_duration ON files(status, duration)')
            self.conn.commit()
        except sqlite3.Error as e:
            self.logger.error(f"Schema creation failed: {e}", exc_info=True)
            raise

    def _maybe_commit(self):
        """Batch commit within lock."""
        if self._pending_updates >= self.batch_size:
            try:
                self.conn.commit()
                self._pending_updates = 0
            except sqlite3.Error as e:
                self.logger.warning(f"Batch commit failed: {e}")

    def add(self, path: str) -> Optional[int]:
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

    def add_batch(self, paths: List[str]) -> int:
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

    def update(self, file_id: int, **kwargs):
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

    def commit(self):
        with self._lock:
            try:
                self.conn.commit()
                self._pending_updates = 0
            except sqlite3.Error as e:
                self.logger.warning(f"Force commit failed: {e}")

    def list_by_status(self, status: FileStatus) -> List[VideoFile]:
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('SELECT * FROM files WHERE status = ?', (status.value,))
                return [VideoFile(**dict(row)) for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Query failed: {e}")
                return []

    def get_active_files(self) -> List[Tuple[int, str]]:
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

    def mark_as_missing(self, file_ids: List[int]):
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

    def find_exact_duplicates(self) -> Dict[str, List[VideoFile]]:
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

    def get_distinct_durations(self) -> List[float]:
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

    def get_fuzzy_match_candidates(self, duration: float, tolerance: float) -> List[VideoFile]:
        min_dur = duration - tolerance
        max_dur = duration + tolerance
        
        query = '''
            SELECT * FROM files 
            WHERE status IN (?, ?)
              AND duration IS NOT NULL 
              AND phash IS NOT NULL
              AND duration >= ? AND duration <= ?
            ORDER BY duration, size_bytes DESC
        '''
        params = [FileStatus.METADATA_EXTRACTED.value, FileStatus.PROCESSED.value, min_dur, max_dur]
        
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute(query, params)
                return [VideoFile(**dict(row)) for row in cursor.fetchall()]
            except sqlite3.Error as e:
                self.logger.error(f"Multi-status duration query failed: {e}")
                return []

    def has_new_fuzzy_candidates(self) -> bool:
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute('''
                    SELECT COUNT(*) as cnt FROM files 
                    WHERE status = ? AND duration IS NOT NULL AND phash IS NOT NULL
                ''', (FileStatus.METADATA_EXTRACTED.value,))
                row = cursor.fetchone()
                return (row['cnt'] if row else 0) > 0
            except sqlite3.Error:
                return False

    def close(self):
        self.commit()
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

import abc
from typing import Optional, List, Tuple, Dict, Any

from src.domain.model import VideoFile, FileStatus


class RepositoryPort(abc.ABC):
    """
    Interface for data persistence (e.g., SQLite, PostgreSQL).
    Defines methods to index, update, and search video metadata safely.
    """
    
    @abc.abstractmethod
    def insert_file(self, path: str) -> Optional[int]:
        """Insert a single file and return its ID."""
        pass

    @abc.abstractmethod
    def insert_files_batch(self, paths: List[str]) -> int:
        """Insert multiple files efficiently. Returns number of inserted rows."""
        pass

    @abc.abstractmethod
    def update_file(self, file_id: int, **kwargs):
        """Update fields for a specific file."""
        pass

    @abc.abstractmethod
    def force_commit(self):
        """Force a commit (e.g. flush batch updates)."""
        pass

    @abc.abstractmethod
    def get_files_by_status(self, status: FileStatus) -> List[VideoFile]:
        """Fetch all files matching a specific status."""
        pass

    @abc.abstractmethod
    def get_active_file_paths(self) -> List[Tuple[int, str]]:
        """Return a list of (id, path) for files that aren't deleted/broken/missing."""
        pass

    @abc.abstractmethod
    def find_duplicate_hashes(self) -> Dict[str, List[VideoFile]]:
        """Return a map of SHA-256 strings to Lists of duplicate VideoFiles."""
        pass

    @abc.abstractmethod
    def get_distinct_durations(self) -> List[float]:
        """Return a distinct list of rounded durations for iterative comparison."""
        pass

    @abc.abstractmethod
    def get_files_by_duration_range(self, min_dur: float, max_dur: float) -> List[VideoFile]:
        """Fetch processed files within a duration range."""
        pass

    @abc.abstractmethod
    def get_files_by_duration_range_multi_status(self, min_dur: float, max_dur: float, statuses: List[str]) -> List[VideoFile]:
        """Fetch files matching multiple statuses within a duration range."""
        pass

    @abc.abstractmethod
    def count_fuzzy_candidates(self) -> int:
        """Count how many files are ready for fuzzy matching (METADATA_EXTRACTED)."""
        pass

    @abc.abstractmethod
    def mark_missing(self, file_ids: List[int]):
        """Mark a list of IDs as missing from disk."""
        pass

    @abc.abstractmethod
    def close(self):
        """Safely close the connection and commit remaining batches."""
        pass


class AnalyzerPort(abc.ABC):
    """
    Interface for media analysis tools (e.g., FFmpeg, hashlib, ImageHash).
    Defines methods to extract metadata, hashes, and perceptual hashes.
    """
    
    @abc.abstractmethod
    def compute_sha256(self, path: str, chunk_size: int = 65536) -> Optional[str]:
        """Compute the SHA-256 hash of a file."""
        pass

    @abc.abstractmethod
    def extract_metadata(self, path: str, size_bytes: int = 0, timeout: int = 30) -> Dict[str, Any]:
        """Extract duration, resolution, and bitrate."""
        pass

    @abc.abstractmethod
    def get_phash_signature(self, path: str, duration: float, points: Tuple[float, ...] = (0.15, 0.50, 0.85)) -> Optional[str]:
        """Generate a fixed 3-point pHash signature."""
        pass

    @abc.abstractmethod
    def hamming_distance_strict(self, sig1: str, sig2: str, threshold: int = 10) -> Tuple[float, List[int]]:
        """Calculate the average Hamming distance between two signatures."""
        pass


class FileManagerPort(abc.ABC):
    """
    Interface for disk-level operations (e.g., File system, Shutil).
    Defines methods to delete, trash, quarantine, and organize files.
    """
    
    @abc.abstractmethod
    def select_best_filename(self, files: List[VideoFile]) -> VideoFile:
        """Score filenames and select the most human-readable one."""
        pass

    @abc.abstractmethod
    def delete_file(self, path: str) -> bool:
        """Permanently delete a file. (Dry run supported via config internally or externally)."""
        pass

    @abc.abstractmethod
    def move_to_trash(self, path: str) -> bool:
        """Move an exact duplicate to the trash safely."""
        pass

    @abc.abstractmethod
    def move_to_quarantine(self, path: str) -> bool:
        """Move a fuzzy duplicate to quarantine for review."""
        pass

    @abc.abstractmethod
    def get_resolution_category(self, height: int) -> str:
        """Categorize resolution (e.g., HD_1080p+, SD_480p)."""
        pass

    @abc.abstractmethod
    def organize_file(self, path: str, height: int) -> bool:
        """Organize a surviving file into a quality-based folder."""
        pass

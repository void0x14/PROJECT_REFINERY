import abc
from typing import Any, Dict, List, Optional, Tuple

from src.domain.model import FileStatus, VideoFile


class VideoRepository(abc.ABC):
    """
    Primary Port for data persistence.
    Abstracts away database specifics (like SQLite).
    """

    @abc.abstractmethod
    def add(self, path: str) -> Optional[int]:
        pass

    @abc.abstractmethod
    def add_batch(self, paths: List[str]) -> int:
        pass

    @abc.abstractmethod
    def update(self, file_id: int, **kwargs):
        pass

    @abc.abstractmethod
    def commit(self):
        """Commit pending changes."""
        pass

    @abc.abstractmethod
    def list_by_status(self, status: FileStatus) -> List[VideoFile]:
        pass

    @abc.abstractmethod
    def get_active_files(self) -> List[Tuple[int, str]]:
        pass

    @abc.abstractmethod
    def mark_as_missing(self, file_ids: List[int]):
        pass

    @abc.abstractmethod
    def find_exact_duplicates(self) -> Dict[str, List[VideoFile]]:
        """Finds duplicates based on exactly matching SHA-256."""
        pass

    @abc.abstractmethod
    def get_distinct_durations(self) -> List[float]:
        pass

    @abc.abstractmethod
    def get_fuzzy_match_candidates(self, duration: float, tolerance: float) -> List[VideoFile]:
        """Gets files within duration ± tolerance containing new candidates."""
        pass

    @abc.abstractmethod
    def has_new_fuzzy_candidates(self) -> bool:
        """Checks if there are any METADATA_EXTRACTED files needing matching."""
        pass


class VideoAnalyzerPort(abc.ABC):
    """
    Port for computing cryptographic hashes and extracting media metadata.
    Abstracts away FFmpeg, ffmpeg-python, hashlib, ImageHash, etc.
    """

    @abc.abstractmethod
    def generate_sha256(self, path: str) -> Optional[str]:
        pass

    @abc.abstractmethod
    def extract_metadata(self, path: str, size_bytes: int = 0) -> Dict[str, Any]:
        """Should return dictionary with: duration, width, height, bitrate, and flags like _broken."""
        pass

    @abc.abstractmethod
    def generate_phash(self, path: str, duration: float, points: Tuple[float, ...]) -> Optional[str]:
        pass

    @abc.abstractmethod
    def calculate_distance(self, phash1: str, phash2: str) -> Tuple[float, List[int]]:
        """Returns (average distance, [individual distances...])."""
        pass


class FileSystemPort(abc.ABC):
    """
    Port for filesystem operations and inspections.
    Abstracts away os, shutil, pathlib, disk space checks.
    """

    @abc.abstractmethod
    def check_disk_space(self, path: str, min_required: int) -> Tuple[bool, int]:
        """Returns True if there is enough space, plus free bytes."""
        pass

    @abc.abstractmethod
    def path_exists(self, path: str) -> bool:
        """Returns True when the path currently exists on disk."""
        pass

    @abc.abstractmethod
    def list_video_files(self, directory: str, extensions: set[str]) -> List[str]:
        """Walks directory, ignores trash/quarantine, returns valid paths."""
        pass

    @abc.abstractmethod
    def delete_file(self, path: str) -> bool:
        pass

    @abc.abstractmethod
    def move_to_trash(self, path: str) -> bool:
        pass

    @abc.abstractmethod
    def move_to_quarantine(self, path: str) -> bool:
        pass

    @abc.abstractmethod
    def organize_file(self, path: str, height: int) -> bool:
        pass

    @abc.abstractmethod
    def select_best_filename(self, files: List[VideoFile]) -> VideoFile:
        """A heuristic to choose the best readable filename."""
        pass

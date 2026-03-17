import os
import re
import shutil
import logging
from pathlib import Path
from typing import List, Tuple

from src.domain.model import RefineryConfig, VideoFile
from src.domain.ports import FileSystemPort


class NativeFileManager(FileSystemPort):
    """
    Concrete implementation of FileSystemPort using native Python OS libraries (os, shutil, pathlib).
    Implements dry-run safety internally relying on RefineryConfig.
    """

    def __init__(self, base_dir: str, config: RefineryConfig, logger: logging.Logger):
        self.base_dir = Path(base_dir)
        self.trash_dir = self.base_dir / "__TRASH_BIN__"
        self.quarantine_dir = self.base_dir / "__QUARANTINE__"
        self.organized_dir = self.base_dir / "Organized"
        self.config = config
        self.logger = logger

    def check_disk_space(self, path: str, min_required: int) -> Tuple[bool, int]:
        """Check if sufficient disk space is available."""
        try:
            free_bytes = shutil.disk_usage(path).free
            if min_required > 0 and free_bytes < min_required:
                self.logger.error(
                    f"Warning: Only {free_bytes // (1024**2)}MB free. "
                    f"Requires {min_required // (1024**2)}MB. "
                    "Aborting to protect system stability."
                )
                return False, free_bytes
            return True, free_bytes
        except OSError:
            return False, 0

    def path_exists(self, path: str) -> bool:
        return Path(path).exists()

    def list_video_files(self, directory: str, extensions: set[str]) -> List[str]:
        """Walks directory, ignores trash/quarantine/organized spaces."""
        valid_paths = []
        for root, _, files in os.walk(directory):
            if "__TRASH_BIN__" in root or "__QUARANTINE__" in root or "Organized" in root:
                continue
            for filename in files:
                filepath = Path(root) / filename
                if filepath.suffix.lower() in extensions:
                    valid_paths.append(str(filepath))
        return valid_paths

    def select_best_filename(self, files: List[VideoFile]) -> VideoFile:
        """Score filenames and select the most human-readable one."""

        def score(video: VideoFile) -> float:
            name = Path(video.filename).stem
            lower = name.lower()
            score_value = 0.0
            if re.search(r"20[1-2][0-9]", name):
                score_value += 20
            if re.search(r"\d{4}[-_]?\d{2}[-_]?\d{2}", name):
                score_value += 10
            if re.search(r"(1080p?|720p?|480p?|4k|2k|hd)", lower):
                score_value += 15
            words = [word for word in re.split(r"[_\-\s\.]+", name) if len(word) > 2 and not word.isdigit()]
            score_value += len(words) * 2
            score_value += min(len(name) * 0.1, 10)
            if re.search(r"\(\d+\)", lower):
                score_value -= 30
            if "copy" in lower or "kopya" in lower:
                score_value -= 30
            if re.search(r"_\d+$", name):
                score_value -= 15
            if len(name) < 8:
                score_value -= 20
            if len(name) <= 3:
                score_value -= 30
            return score_value

        return max(files, key=score)

    def delete_file(self, path: str) -> bool:
        """Permanently delete file."""
        if self.config.DRY_RUN:
            self.logger.info(f"[DRY-RUN] DELETE: {path}")
            return True
        try:
            os.remove(path)
            return True
        except (FileNotFoundError, OSError):
            return False

    def move_to_trash(self, path: str) -> bool:
        """Move to internal trash bin."""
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
        """Move broken/unanalysable files to quarantine."""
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

    def _get_resolution_category(self, height: int) -> str:
        if height >= self.config.RES_1080P:
            return "HD_1080p+"
        if height >= self.config.RES_720P:
            return "HD_720p"
        if height >= self.config.RES_480P:
            return "SD_480p"
        return "Low_Quality"

    def organize_file(self, path: str, height: int) -> bool:
        """Organize processed file into sorted subdirectories."""
        src = Path(path)
        if not src.exists():
            return False

        category = self._get_resolution_category(height)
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

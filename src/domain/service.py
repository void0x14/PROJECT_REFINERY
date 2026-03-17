import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, Generator, List, Set, Tuple

from src.domain.model import FileStatus, RefineryConfig, VideoFile
from src.domain.ports import FileSystemPort, VideoAnalyzerPort, VideoRepository


class RefineryService:
    """
    Application Service (Use Case) that orchestrates the Refinery pipeline.
    It relies entirely on Ports (Interfaces) and Domain Objects.
    It communicates progress via yielded dictionary events to remain
    decoupled from any presentation (UI/CLI) framework.
    """

    def __init__(
        self,
        config: RefineryConfig,
        repository: VideoRepository,
        analyzer: VideoAnalyzerPort,
        file_system: FileSystemPort,
        logger: logging.Logger,
    ):
        self.config = config
        self.repository = repository
        self.analyzer = analyzer
        self.fs = file_system
        self.logger = logger

        self.stats = {
            "missing_files": 0,
            "files_indexed": 0,
            "exact_duplicates": 0,
            "visual_duplicates": 0,
            "broken_files": 0,
            "processing_errors": 0,
            "space_reclaimed": 0,
            "files_organized": 0,
        }

    def run_pipeline(self, source_dir: str) -> Generator[Dict[str, Any], None, bool]:
        """
        Runs the full deduplication pipeline.
        Yields events for the UI. Returns True if successful, False if aborted.
        """
        if not self._phase0_precheck(source_dir):
            yield self._yield_event("0", "abort", "Phase 0 pre-check failed")
            return False

        yield from self._phase1_indexing(source_dir)
        yield from self._phase2_exact_duplicates()
        yield from self._phase3_visual_analysis()
        yield from self._phase4_fuzzy_matching()
        yield from self._phase5_organization()

        return True

    def _yield_event(self, phase: str, status: str, message: str, **kwargs) -> Dict[str, Any]:
        """Helper to structure presentation-agnostic events."""
        event = {"phase": phase, "status": status, "message": message}
        event.update(kwargs)
        return event

    def _worker_count(self) -> int:
        return max(1, self.config.MAX_WORKERS or 1)

    def _phase0_precheck(self, source_dir: str) -> bool:
        """Phase 0: Disk space & database sync."""
        ok, free_bytes = self.fs.check_disk_space(source_dir, self.config.MIN_DISK_SPACE)
        if not ok:
            self.logger.error(
                "Phase 0 pre-check failed: insufficient disk space or inaccessible path "
                f"for {source_dir} (free={free_bytes})."
            )
            return False

        active_files = self.repository.get_active_files()
        missing_ids = [file_id for file_id, file_path in active_files if not self.fs.path_exists(file_path)]
        if missing_ids:
            self.repository.mark_as_missing(missing_ids)
            self.stats["missing_files"] = len(missing_ids)
            self.logger.warning("Marked %s externally removed files as MISSING.", len(missing_ids))

        return True

    def _phase1_indexing(self, source_dir: str) -> Generator[Dict[str, Any], None, None]:
        """Index video files using batches."""
        yield self._yield_event("1", "start", "Scanning...")

        from src.domain.model import VIDEO_EXTENSIONS

        valid_paths = self.fs.list_video_files(source_dir, VIDEO_EXTENSIONS)

        count = 0
        batch = []

        for path in valid_paths:
            batch.append(path)
            if len(batch) >= self.config.INDEX_BATCH_SIZE:
                inserted = self.repository.add_batch(batch)
                count += inserted
                batch.clear()
                yield self._yield_event("1", "progress", f"Indexed {count} files...", count=count)

        if batch:
            inserted = self.repository.add_batch(batch)
            count += inserted

        self.repository.commit()
        self.stats["files_indexed"] = count

        if count == 0:
            self.logger.warning("No video files found in source directory!")

        yield self._yield_event("1", "done", f"Indexed {count} new files")

    def _phase2_exact_duplicates(self) -> Generator[Dict[str, Any], None, None]:
        """SHA-256 hash duplicate removal."""
        new_files = self.repository.list_by_status(FileStatus.NEW)
        if not new_files:
            yield self._yield_event("2", "done", "No new files to hash")
            return

        yield self._yield_event("2", "start", "Hashing...", total=len(new_files))

        def hash_file(video: VideoFile) -> Tuple[int, str | None, str, str]:
            return video.id, self.analyzer.generate_sha256(video.path), video.path, video.filename

        completed = 0
        with ThreadPoolExecutor(max_workers=self._worker_count()) as executor:
            futures = {executor.submit(hash_file, video): video for video in new_files}
            for future in as_completed(futures):
                video = futures[future]
                try:
                    file_id, sha256, file_path, filename = future.result()
                    if sha256:
                        self.repository.update(file_id, sha256=sha256, status=FileStatus.HASHED.value)
                    else:
                        self.fs.move_to_quarantine(file_path)
                        self.repository.update(file_id, status=FileStatus.BROKEN.value)
                        self.stats["broken_files"] += 1
                except Exception as exc:
                    self.logger.warning("Phase 2 error for %s: %s", video.filename, exc)
                    self.fs.move_to_quarantine(video.path)
                    self.repository.update(video.id, status=FileStatus.BROKEN.value)
                    filename = video.filename
                    self.stats["broken_files"] += 1

                completed += 1
                yield self._yield_event(
                    "2",
                    "progress",
                    f"Hashed {filename}",
                    completed=completed,
                    total=len(new_files),
                )

        self.repository.commit()

        duplicates = self.repository.find_exact_duplicates()
        for _, files in duplicates.items():
            keeper = self.fs.select_best_filename(files)
            for video in files:
                if video.id != keeper.id and self.fs.delete_file(video.path):
                    self.repository.update(video.id, status=FileStatus.DELETED.value)
                    self.stats["exact_duplicates"] += 1
                    self.stats["space_reclaimed"] += video.size_bytes

        self.repository.commit()
        yield self._yield_event("2", "done", f"Removed {self.stats['exact_duplicates']} exact duplicates")

    def _phase3_visual_analysis(self) -> Generator[Dict[str, Any], None, None]:
        """Extract metadata and pHash."""
        hashed_files = self.repository.list_by_status(FileStatus.HASHED)
        if not hashed_files:
            yield self._yield_event("3", "done", "No files to analyze")
            return

        yield self._yield_event("3", "start", "Analyzing...", total=len(hashed_files))

        def analyze_file(video: VideoFile) -> Tuple[int, Dict[str, Any], str, str]:
            result: Dict[str, Any] = {"status": FileStatus.METADATA_EXTRACTED.value}
            meta = self.analyzer.extract_metadata(video.path, video.size_bytes)

            if meta.get("_broken"):
                return video.id, {"status": FileStatus.BROKEN.value, "_broken": True}, video.path, video.filename

            result.update(meta)
            if meta.get("duration", 0) > 0:
                phash_sig = self.analyzer.generate_phash(
                    video.path,
                    meta["duration"],
                    self.config.THUMBNAIL_POINTS,
                )
                if phash_sig:
                    result["phash"] = phash_sig
                else:
                    result["status"] = FileStatus.PROCESSING_ERROR.value
                    result["_processing_error"] = True

            return video.id, result, video.path, video.filename

        completed = 0
        with ThreadPoolExecutor(max_workers=self._worker_count()) as executor:
            futures = {executor.submit(analyze_file, video): video for video in hashed_files}
            for future in as_completed(futures):
                video = futures[future]
                try:
                    file_id, result, file_path, filename = future.result()
                    if result.get("_broken"):
                        self.fs.move_to_quarantine(file_path)
                        self.stats["broken_files"] += 1
                        self.repository.update(file_id, status=FileStatus.BROKEN.value)
                    else:
                        processing_error = bool(result.pop("_processing_error", False))
                        if processing_error:
                            self.stats["processing_errors"] += 1
                        self.repository.update(file_id, **result)
                except Exception as exc:
                    self.logger.warning("Phase 3 error for %s: %s", video.filename, exc)
                    self.repository.update(video.id, status=FileStatus.PROCESSING_ERROR.value)
                    filename = video.filename
                    self.stats["processing_errors"] += 1

                completed += 1
                yield self._yield_event(
                    "3",
                    "progress",
                    f"Analyzed {filename}",
                    completed=completed,
                    total=len(hashed_files),
                )

        self.repository.commit()
        yield self._yield_event("3", "done", f"Analyzed {len(hashed_files)} files")

    def _phase4_fuzzy_matching(self) -> Generator[Dict[str, Any], None, None]:
        """Visual match algorithm via rolling thresholds."""
        if not self.repository.has_new_fuzzy_candidates():
            yield self._yield_event("4", "done", "No new files to compare")
            return

        distinct_durations = self.repository.get_distinct_durations()
        if not distinct_durations:
            yield self._yield_event("4", "done", "No durations found")
            return

        yield self._yield_event("4", "start", "Fuzzy matching...", total=len(distinct_durations))

        visual_dupes = 0
        processed_ids: Set[int] = set()

        completed = 0
        for duration in distinct_durations:
            group = self.repository.get_fuzzy_match_candidates(duration, self.config.DURATION_TOLERANCE)

            if len(group) >= 2:
                for index, file1 in enumerate(group):
                    if file1.id in processed_ids:
                        continue

                    for file2 in group[index + 1 :]:
                        if file2.id in processed_ids:
                            continue

                        if abs((file1.duration or 0) - (file2.duration or 0)) > self.config.DURATION_TOLERANCE:
                            continue

                        if not self._is_size_match(file1, file2):
                            continue

                        avg_dist, distances = self.analyzer.calculate_distance(file1.phash, file2.phash)
                        if not self._is_safe_visual_match(avg_dist, distances):
                            continue

                        if (
                            file1.status == FileStatus.PROCESSED.value
                            and file2.status == FileStatus.PROCESSED.value
                        ):
                            continue

                        winner, loser = self._compare_quality(file1, file2)
                        if self.fs.move_to_trash(loser.path):
                            self.repository.update(loser.id, status=FileStatus.DELETED.value)
                            processed_ids.add(loser.id)
                            visual_dupes += 1
                            self.stats["space_reclaimed"] += loser.size_bytes

            completed += 1
            yield self._yield_event(
                "4",
                "progress",
                f"Duration ~{int(duration)}s",
                completed=completed,
                total=len(distinct_durations),
            )

        self.repository.commit()
        self.stats["visual_duplicates"] += visual_dupes
        yield self._yield_event("4", "done", f"Found {visual_dupes} visual duplicates")

    def _is_size_match(self, file1: VideoFile, file2: VideoFile) -> bool:
        if file1.size_bytes <= 0 or file2.size_bytes <= 0:
            return True
        size_gap_ratio = abs(file1.size_bytes - file2.size_bytes) / max(file1.size_bytes, file2.size_bytes)
        return size_gap_ratio <= self.config.SIZE_TOLERANCE_RATIO

    def _is_safe_visual_match(self, avg_dist: float, distances: List[int]) -> bool:
        if not distances:
            return False
        if avg_dist >= self.config.PHASH_THRESHOLD:
            return False
        return max(distances) < (self.config.PHASH_THRESHOLD * 2)

    def _compare_quality(self, f1: VideoFile, f2: VideoFile) -> Tuple[VideoFile, VideoFile]:
        """Compare: Resolution > Bitrate > Size."""
        res1 = (f1.width or 0) * (f1.height or 0)
        res2 = (f2.width or 0) * (f2.height or 0)
        if res1 != res2:
            return (f1, f2) if res1 > res2 else (f2, f1)
        if (f1.bitrate or 0) != (f2.bitrate or 0):
            return (f1, f2) if (f1.bitrate or 0) > (f2.bitrate or 0) else (f2, f1)
        return (f1, f2) if f1.size_bytes > f2.size_bytes else (f2, f1)

    def _phase5_organization(self) -> Generator[Dict[str, Any], None, None]:
        """Move processed files into Organized/ directories."""
        files = self.repository.list_by_status(FileStatus.METADATA_EXTRACTED)
        if not files:
            yield self._yield_event("5", "done", "No files to organize")
            return

        yield self._yield_event("5", "start", "Organizing...", total=len(files))

        completed = 0
        for video in files:
            if self.fs.organize_file(video.path, video.height or 0):
                self.repository.update(video.id, status=FileStatus.PROCESSED.value)
                self.stats["files_organized"] += 1

            completed += 1
            yield self._yield_event(
                "5",
                "progress",
                f"Organized {video.filename}",
                completed=completed,
                total=len(files),
            )

        self.repository.commit()
        yield self._yield_event("5", "done", f"Organized {self.stats['files_organized']} files")

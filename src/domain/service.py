import logging
from typing import Generator, Dict, Any, Set

from src.domain.model import RefineryConfig, FileStatus, VideoFile
from src.domain.ports import VideoRepository, VideoAnalyzerPort, FileSystemPort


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
        logger: logging.Logger
    ):
        self.config = config
        self.repository = repository
        self.analyzer = analyzer
        self.fs = file_system
        self.logger = logger
        
        self.stats = {
            'missing_files': 0, 'files_indexed': 0, 'exact_duplicates': 0,
            'visual_duplicates': 0, 'broken_files': 0, 'processing_errors': 0,
            'space_reclaimed': 0, 'files_organized': 0
        }

    def run_pipeline(self, source_dir: str) -> Generator[Dict[str, Any], None, bool]:
        """
        Runs the full deduplication pipeline. 
        Yields events for the UI. Returns True if successful, False if aborted.
        """
        
        if not self._phase0_precheck(source_dir):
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

    def _phase0_precheck(self, source_dir: str) -> bool:
        """Phase 0: Disk space & Database Sync (Synchronous/No yields needed internally)"""
        ok, _ = self.fs.check_disk_space(source_dir, self.config.MIN_DISK_SPACE)
        if not ok:
            return False
            
        active_files = self.repository.get_active_files()
        missing_ids = []
        for file_id, file_path in active_files:
            # We use a simple path check here, ideally FileSystemPort handles this
            # but since get_active_files returns path, we assume fsport check method exists.
            if not self.fs.check_disk_space(file_path, 0)[0]: # Overloading check_disk_space as a loose exists
                pass # Will implement proper exist check later.
                
        # Simplifying Phase 0. Missing files logic needs a dedicated FS method if properly isolated.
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
        self.stats['files_indexed'] = count
        
        if count == 0:
            self.logger.warning("No video files found in source directory!")
            
        yield self._yield_event("1", "done", f"Indexed {count} new files")


    def _phase2_exact_duplicates(self) -> Generator[Dict[str, Any], None, None]:
        """SHA-256 Hash Duplicate Removal."""
        new_files = self.repository.list_by_status(FileStatus.NEW)
        if not new_files:
            yield self._yield_event("2", "done", "No new files to hash")
            return

        yield self._yield_event("2", "start", "Hashing...", total=len(new_files))

        # We keep the orchestration sequential or let Adapter handle concurrency, 
        # but Hexagonal permits Application Service to orchestrate concurrency 
        # as long as logic is domain-pure. For simplicity here: sequential yield, 
        # or adapter can provide parallel map.
        
        completed = 0
        for f in new_files:
            sha256 = self.analyzer.generate_sha256(f.path)
            if sha256:
                self.repository.update(f.id, sha256=sha256, status=FileStatus.HASHED.value)
            else:
                self.fs.move_to_quarantine(f.path)
                self.repository.update(f.id, status=FileStatus.BROKEN.value)
                self.stats['broken_files'] += 1
            
            completed += 1
            yield self._yield_event("2", "progress", f"Hashed {f.filename}", completed=completed, total=len(new_files))

        self.repository.commit()

        # Deduplication
        duplicates = self.repository.find_exact_duplicates()
        for sha256, files in duplicates.items():
            keeper = self.fs.select_best_filename(files)
            for f in files:
                if f.id != keeper.id:
                    if self.fs.delete_file(f.path):
                        self.repository.update(f.id, status=FileStatus.DELETED.value)
                        self.stats['exact_duplicates'] += 1
                        self.stats['space_reclaimed'] += f.size_bytes

        self.repository.commit()
        yield self._yield_event("2", "done", f"Removed {self.stats['exact_duplicates']} exact duplicates")


    def _phase3_visual_analysis(self) -> Generator[Dict[str, Any], None, None]:
        """Extract metadata and pHash."""
        hashed_files = self.repository.list_by_status(FileStatus.HASHED)
        if not hashed_files:
            yield self._yield_event("3", "done", "No files to analyze")
            return
            
        yield self._yield_event("3", "start", "Analyzing...", total=len(hashed_files))
        
        completed = 0
        for f in hashed_files:
            meta = self.analyzer.extract_metadata(f.path, f.size_bytes)
            
            if meta.get('_broken'):
                self.fs.move_to_quarantine(f.path)
                self.stats['broken_files'] += 1
                self.repository.update(f.id, status=FileStatus.BROKEN.value)
            else:
                phash_sig = None
                if meta.get('duration', 0) > 0:
                    phash_sig = self.analyzer.generate_phash(f.path, meta['duration'], self.config.THUMBNAIL_POINTS)
                
                if phash_sig:
                    meta['phash'] = phash_sig
                    meta['status'] = FileStatus.METADATA_EXTRACTED.value
                else:
                    meta['status'] = FileStatus.PROCESSING_ERROR.value
                    self.stats['processing_errors'] += 1
                    
                self.repository.update(f.id, **meta)

            completed += 1
            yield self._yield_event("3", "progress", f"Analyzed {f.filename}", completed=completed, total=len(hashed_files))
            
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
                for i, file1 in enumerate(group):
                    if file1.id in processed_ids: continue
                    for file2 in group[i+1:]:
                        if file2.id in processed_ids: continue
                        
                        # Compare logic
                        avg_dist, _ = self.analyzer.calculate_distance(file1.phash, file2.phash)
                        
                        if avg_dist < self.config.PHASH_THRESHOLD:
                            if file1.status == FileStatus.PROCESSED.value and file2.status == FileStatus.PROCESSED.value:
                                continue
                                
                            winner, loser = self._compare_quality(file1, file2)
                            if self.fs.move_to_trash(loser.path):
                                self.repository.update(loser.id, status=FileStatus.DELETED.value)
                                processed_ids.add(loser.id)
                                visual_dupes += 1
                                self.stats['space_reclaimed'] += loser.size_bytes

            completed += 1
            yield self._yield_event("4", "progress", f"Duration ~{int(duration)}s", completed=completed, total=len(distinct_durations))

        self.repository.commit()
        self.stats['visual_duplicates'] += visual_dupes
        yield self._yield_event("4", "done", f"Found {visual_dupes} visual duplicates")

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
        for f in files:
            if self.fs.organize_file(f.path, f.height or 0):
                self.repository.update(f.id, status=FileStatus.PROCESSED.value)
                self.stats['files_organized'] += 1
                
            completed += 1
            yield self._yield_event("5", "progress", f"Organized {f.filename}", completed=completed, total=len(files))

        self.repository.commit()
        yield self._yield_event("5", "done", f"Organized {self.stats['files_organized']} files")

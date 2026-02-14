# THE REFINERY - Product Context

## Why This Project Exists
Managing large video collections is tedious. Duplicates waste storage, and manual deduplication is impractical for 1000+ files. THE REFINERY automates this with intelligent multi-phase analysis.

## Problems It Solves

### 1. Exact Duplicates
Files with identical content but different names (e.g., `video.mp4` vs `video (1).mp4`).
**Solution:** SHA-256 hashing to detect byte-for-byte matches.

### 2. Visual Duplicates
Same video re-encoded at different quality/resolution (different SHA-256 but same visual content).
**Solution:** Perceptual hashing (pHash) on video thumbnails.

### 3. Quality Selection
When duplicates found, automatically keep the highest quality version.
**Solution:** Compare resolution → bitrate → file size.

### 4. Organization Chaos
Mixed resolutions scattered across folders.
**Solution:** Automatic sorting into quality-based folders.

## How It Should Work

### User Flow
1. User runs `python the_refinery.py --path /videos`
2. Dashboard shows live progress across all phases
3. Exact duplicates auto-deleted (keeping best filename)
4. Visual duplicates moved to `__TRASH_BIN__` (safe review)
5. Remaining files organized by resolution
6. Summary shows: space reclaimed, duplicates killed

### Safety First
- Exact duplicates: Safe to delete (identical content)
- Visual duplicates: Moved to trash bin (user can verify)
- Database tracks all operations for potential rollback

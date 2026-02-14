# THE REFINERY v4.1

> **Industrial-Grade Video Deduplication & Organization Engine**  
> *False Positive Hardened. Memory Efficient. Safety First.*

**THE REFINERY** is not just another duplicate finder. It is a robust, architectural solution designed for curating massive video collections with surgical precision. Built for archivists who cannot afford to lose a single unique frame.

---

## 🛡️ Core Philosophy

1.  **Safety Above All:** Defaults to `DRY-RUN` mode. Destructive actions are reversible (Trash Bin/Quarantine).
2.  **Zero False Positives:** v4.1 introduces a strict **Multi-Point pHash Validation** protocol. If *any* single frame (start, middle, end) deviates significantly, the match is rejected. Averages are not enough.
3.  **Industrial Scale:** Engineered with SQLite (WAL mode), thread-safe batch commits, and memory-efficient iterative grouping. Capable of processing terabytes of data without exhausting RAM.
4.  **Quality Preservation:** Automatically retains the highest quality version based on a weighted analysis of Resolution, Bitrate, and File Size.

## 🚀 Key Features

*   **Phase 0: System Pre-flight** - Validates disk space, dependencies, and database integrity before touching a single file.
*   **Phase 1: High-Speed Indexing** - Rapidly catalogs files with thread-safe batch database insertions.
*   **Phase 2: Exact Deduplication** - Identifies bit-perfect copies using SHA-256 validation.
*   **Phase 3: Visual Intelligence** - Extracts metadata and generates perceptual hashes (pHash) using a fixed 3-point temporal signature.
*   **Phase 4: Fuzzy Matching (Hardened)** - Detects visual duplicates (re-encodes, resizes) using a memory-efficient "Iterative Duration Grouping" algorithm.
*   **Phase 5: Automated Curation** - Sorts unique files into a clean `Organized/` structure by resolution (e.g., `HD_1080p+`, `SD_480p`).

## 📦 Installation

Requires **Python 3.8+** and **FFmpeg**.

1.  **Install Python Dependencies:**
    ```bash
    pip install rich pillow imagehash
    ```

2.  **Ensure FFmpeg is in your PATH.**
    *   *Windows:* [Download FFmpeg](https://ffmpeg.org/download.html) and add `bin` to System PATH.
    *   *Linux:* `sudo apt install ffmpeg`

## ⚡ Usage

**THE REFINERY** is designed for the command line.

### 1. Dry Run (Recommended First Step)
Simulates the entire process without moving or deleting a single file.
```bash
python the_refinery.py --path "C:\My_Video_Collection"
```

### 2. Live Mode (Execute)
Applies changes.
- **Exact Duplicates:** Deleted (one copy kept).
- **Visual Duplicates:** Moved to `__TRASH_BIN__` (Safe for review).
- **Broken Files:** Moved to `__QUARANTINE__`.
- **Unique Files:** Moved to `Organized/`.

```bash
python the_refinery.py --path "C:\My_Video_Collection" --no-dry-run
```

### 3. Custom Logging
Keep a permanent record of all operations.
```bash
python the_refinery.py --path "C:\Videos" --log refinery.log
```

## 🧠 Technical Architecture

*   **Database:** SQLite 3 with Write-Ahead Logging (WAL) enabled for high concurrency.
*   **Concurrency:** `ThreadPoolExecutor` for parallel hashing and metadata extraction.
*   **Memory Management:** Process-based garbage collection and batch commits to minimize footprint.
*   **Validation:** 
    *   *Strict Hamming:* `Max(Dist_A, Dist_B, Dist_C) < Threshold * 2`
    *   *Constraint:* `Avg(Dist) < Threshold`

## ⚠️ Disclaimer
While **THE REFINERY** is built with extreme safety checks (Trash Bin, Dry Run), always ensure you have a backup of critical data before running large-scale automated organization tools.

---
*Generated for PROJECT_REFINERY*

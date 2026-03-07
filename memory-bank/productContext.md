# THE REFINERY - Product Context

## Why This Project Exists
Large video collections become hard to manage when exact copies, re-encodes, and mixed-quality files accumulate. THE REFINERY exists to automate cleanup without turning the process into a data-loss risk.

## Problems It Solves

### 1. Exact Duplicates
Files with identical bytes but different names.
**Solution:** SHA-256 hashing.

### 2. Visual Duplicates
Same content stored as different encodes or resolutions.
**Solution:** Perceptual hashing from sampled frames.

### 3. Quality Selection
When duplicates exist, keep the best version.
**Solution:** Compare resolution, bitrate, and file size.

### 4. Organization Chaos
Collections are scattered across folders with no consistent structure.
**Solution:** Move surviving files into quality-based folders.

## How It Should Work
1. User runs `python the_refinery.py --path /videos`
2. Tool indexes files and analyzes metadata
3. Exact duplicates are removed safely
4. Visual duplicates are isolated for review
5. Remaining files are organized by quality
6. Summary reports duplicates and recovered space

## Safety First
- Exact duplicates can be removed directly
- Visual duplicates should prefer reversible handling
- Database state should make reruns and recovery practical

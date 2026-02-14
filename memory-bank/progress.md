# THE REFINERY - Progress

## Current Status: ✅ Complete (v4.1.1)

## Version History

### v4.1.1 (Current) - False Positive Hardening
- ✅ `hamming_distance_strict` artık hem ortalama hem de maksimum mesafeyi kontrol ediyor
- ✅ Tek bir karenin `threshold * 2`'yi aşması durumunda eşleşme reddediliyor
- ✅ Phase 4'te eşleşme loglama eklendi: `Match: FileA & FileB | Dists: [2, 5, 20] | Avg: 9.0`
- ✅ Fonksiyon artık `Tuple[float, List[int]]` döndürüyor

### v4.1.0 - Runnability Hardening
- ✅ `finally` block in `main()` for guaranteed `db.close()`
- ✅ Signal handler race condition fix
- ✅ Magic numbers moved to `RefineryConfig`
- ✅ SQLite `busy_timeout` pragma added

### v4.0.0 - Final Industrial
- ✅ Memory-efficient Phase 4 (iterative duration grouping)
- ✅ Fixed 3-point pHash (NO adaptive)

### v3.0.0 - Thread-Safe Release
- ✅ Thread Lock, context managers, RichHandler

## What's Left
- [ ] User testing with large directory

## Session Log
### 2024-12-21
- v4.1.0 → v4.1.1 False Positive Hardening complete
- pHash: Average-only → Average + Max Distance check

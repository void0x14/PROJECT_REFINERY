# THE REFINERY - Active Context

## Current Focus
v4.1.1 - False Positive Hardening Release.

## v4.1.1 Key Improvements
- **Strict pHash:** Maksimum mesafe kontrolü eklendi (threshold * 2 aşılırsa eşleşme reddedilir)
- **Enhanced Logging:** Eşleşme kararları artık loglara kaydediliyor
- **Transparent Decisions:** Bireysel kare mesafeleri kullanıcıya gösteriliyor

## pHash Comparison Logic (v4.1.1)
```python
# Eski (v4.1.0): Sadece ortalama kontrolü
if average_distance < threshold:
    match = True

# Yeni (v4.1.1): Ortalama + Maksimum kontrolü
if ANY_single_distance > threshold * 2:
    match = False  # EARLY REJECTION
elif average_distance < threshold:
    match = True
```

## Usage
```bash
# Dry-run (safe, default)
python the_refinery.py --path "D:\Videos"

# LIVE mode
python the_refinery.py --path "D:\Videos" --no-dry-run
```

## Output Folders
- `__TRASH_BIN__/` - Görsel eşleşmeler (geri alınabilir)
- `__QUARANTINE__/` - Bozuk dosyalar
- `Organized/` - Çözünürlüğe göre sıralı

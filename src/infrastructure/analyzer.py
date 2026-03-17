import os
import sys
import json
import hashlib
import subprocess
from io import BytesIO
from typing import Dict, Any, Optional, Tuple, List

from PIL import Image
import imagehash

from src.domain.ports import VideoAnalyzerPort


class SystemVideoAnalyzer(VideoAnalyzerPort):
    """
    Concrete implementation of VideoAnalyzerPort using system tools.
    Relies on: hashlib, subprocess (ffprobe, ffmpeg), PIL, imagehash.
    """
    
    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        
    def generate_sha256(self, path: str) -> Optional[str]:
        """Compute SHA-256."""
        try:
            sha256_hash = hashlib.sha256()
            # 64KB chunks to optimize memory vs speed reading
            chunk_size = 65536 
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    sha256_hash.update(chunk)
            return sha256_hash.hexdigest()
        except (FileNotFoundError, IOError):
            return None

    def extract_metadata(self, path: str, size_bytes: int = 0) -> Dict[str, Any]:
        """Extract metadata with bitrate fallback using ffprobe."""
        try:
            cmd = ['ffprobe', '-v', 'quiet', '-print_format', 'json', 
                   '-show_format', '-show_streams', path]
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout,
                encoding='utf-8', errors='ignore',
                env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            
            if result.returncode != 0:
                return {'_broken': True}
            
            probe = json.loads(result.stdout)
            video_stream = next(
                (s for s in probe.get('streams', []) if s.get('codec_type') == 'video'), None
            )
            
            if not video_stream:
                return {'_broken': True}
            
            duration = float(probe.get('format', {}).get('duration', 0))
            width = int(video_stream.get('width', 0))
            height = int(video_stream.get('height', 0))
            bitrate = int(probe.get('format', {}).get('bit_rate', 0) or 0)
            
            if duration <= 0 and width <= 0 and height <= 0:
                return {'_broken': True}
            
            # BITRATE FALLBACK
            if (bitrate is None or bitrate == 0) and duration > 0 and size_bytes > 0:
                bitrate = int((size_bytes * 8) / duration)
            
            return {'duration': duration, 'width': width, 'height': height, 'bitrate': bitrate or 0}
            
        except subprocess.TimeoutExpired:
            return {'_broken': True, '_timeout': True}
        except (subprocess.SubprocessError, json.JSONDecodeError, ValueError, KeyError):
            return {'_broken': True}

    def _extract_thumbnail_fast(self, path: str, timestamp: float) -> Optional[Image.Image]:
        """Extract thumbnail with fast seek (-ss before -i) internally used by phash generation."""
        try:
            cmd = ['ffmpeg', '-ss', str(timestamp), '-i', path,
                   '-vframes', '1', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-']
            result = subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=self.timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            if result.returncode != 0 or not result.stdout:
                return None
            return Image.open(BytesIO(result.stdout))
        except (subprocess.TimeoutExpired, subprocess.SubprocessError, IOError):
            return None

    def _compute_phash_val(self, image: Image.Image) -> Optional[str]:
        """Compute pHash from PIL image internally."""
        try:
            return str(imagehash.phash(image))
        except (ValueError, IOError):
            return None

    def generate_phash(self, path: str, duration: float, points: Tuple[float, ...]) -> Optional[str]:
        """Generate FIXED N-point pHash signature."""
        if duration <= 0:
            return None
        
        hashes: List[Optional[str]] = []
        
        for point in points:
            timestamp = duration * point
            img = None
            try:
                img = self._extract_thumbnail_fast(path, timestamp)
                if img is not None:
                    h = self._compute_phash_val(img)
                    hashes.append(h)
                else:
                    hashes.append(None)
            finally:
                if img is not None:
                    try:
                        img.close()
                    except Exception:
                        pass
        
        valid_count = sum(1 for h in hashes if h is not None)
        if valid_count < 2:
            return None
        
        return '|'.join(h if h else 'NONE' for h in hashes)

    def calculate_distance(self, phash1: str, phash2: str) -> Tuple[float, List[int]]:
        """Calculate Hamming distance with STRICT validation matching the old logic."""
        if not phash1 or not phash2:
            return 999.0, []
        
        hashes1 = phash1.split('|')
        hashes2 = phash2.split('|')
        
        if len(hashes1) != len(hashes2):
            return 999.0, []
        
        distances: List[int] = []
        for h1, h2 in zip(hashes1, hashes2):
            if h1 == 'NONE' or h2 == 'NONE':
                continue
            try:
                hash1 = imagehash.hex_to_hash(h1)
                hash2 = imagehash.hex_to_hash(h2)
                dist = hash1 - hash2
                distances.append(dist)
                
                # Implicit thresholding: The old logic checked > threshold * 2 here. 
                # But threshold was passed in. To maintain domain purity, 
                # analyzer just calculates distances. 
                # The domain/usecase evaluates against threshold.
                # However, old logic did an early return. I'll provide distances, Domain will early-reject.
                
            except (ValueError, TypeError):
                continue
        
        if not distances:
            return 999.0, []
        
        avg = sum(distances) / len(distances)
        return avg, distances

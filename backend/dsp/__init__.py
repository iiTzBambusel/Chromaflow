"""Digital Signal Processing (DSP) modules for Chromaflow audio analysis."""

from backend.dsp.key_detector import KeyDetectionError, KeyResult, detect_key
from backend.dsp.tempo_detector import TempoDetectionError, TempoResult, detect_tempo

__all__ = [
    "KeyDetectionError",
    "KeyResult",
    "detect_key",
    "TempoDetectionError",
    "TempoResult",
    "detect_tempo",
]

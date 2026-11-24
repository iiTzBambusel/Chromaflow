"""Digital Signal Processing (DSP) modules for Chromaflow audio analysis."""

from backend.dsp.analyzer import (
    AnalysisResult,
    AnalysisStatus,
    AudioAnalysisError,
    analyze_audio_samples,
    analyze_audio_samples_with_scores,
)
from backend.dsp.key_detector import KEY_LABELS, KeyDetectionError, KeyResult, detect_key
from backend.dsp.smoother import StreamSmoother
from backend.dsp.tempo_detector import TempoDetectionError, TempoResult, detect_tempo

__all__ = [
    "AnalysisResult",
    "AnalysisStatus",
    "AudioAnalysisError",
    "analyze_audio_samples",
    "analyze_audio_samples_with_scores",
    "KEY_LABELS",
    "KeyDetectionError",
    "KeyResult",
    "detect_key",
    "StreamSmoother",
    "TempoDetectionError",
    "TempoResult",
    "detect_tempo",
]

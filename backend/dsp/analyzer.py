"""Unified DSP analysis facade combining musical key and tempo detection."""

from dataclasses import dataclass
from typing import Literal, Optional

import numpy as np

from backend.dsp.key_detector import (
    KeyDetectionError,
    ProfileName,
    detect_key,
)
from backend.dsp.tempo_detector import (
    MIN_DURATION_SEC as TEMPO_MIN_DURATION_SEC,
    TempoDetectionError,
    detect_tempo,
)

AnalysisStatus = Literal["ok", "buffering", "silent"]
MIN_RMS_THRESHOLD = 1e-6


class AudioAnalysisError(ValueError):
    """Raised when unified audio analysis cannot process the provided samples."""


@dataclass(frozen=True)
class AnalysisResult:
    """Combined result of musical key and tempo analysis."""

    status: AnalysisStatus
    bpm: Optional[float]
    key: Optional[str]
    confidence: float
    key_confidence: float
    bpm_confidence: float
    duration: float
    sample_rate: int


def analyze_audio_samples_with_scores(
    samples: np.ndarray,
    sample_rate: int = 44100,
    key_profile: ProfileName = "temperley",
) -> tuple[AnalysisResult, tuple[float, ...]]:
    """Runs combined key and tempo analysis and also returns raw 24-key correlation scores."""
    if key_profile not in ("temperley", "krumhansl"):
        raise AudioAnalysisError(
            f"Unsupported key profile '{key_profile}'. Use 'temperley' or 'krumhansl'."
        )
    if not isinstance(samples, np.ndarray):
        raise AudioAnalysisError("Audio samples must be provided as a NumPy ndarray.")
    if samples.ndim != 1:
        raise AudioAnalysisError(
            f"Audio samples must be a 1D mono array, got {samples.ndim}D."
        )
    if samples.size == 0:
        raise AudioAnalysisError("Audio samples array is empty.")
    if sample_rate <= 0:
        raise AudioAnalysisError(f"Sample rate must be positive, got {sample_rate}.")

    samples_f32 = samples.astype(np.float32, copy=False)
    if not np.all(np.isfinite(samples_f32)):
        raise AudioAnalysisError("Audio samples contain NaN or infinite values.")

    raw_duration_sec = samples_f32.size / float(sample_rate)
    duration = round(raw_duration_sec, 3)

    rms = float(np.sqrt(np.mean(samples_f32 * samples_f32)))
    if rms < MIN_RMS_THRESHOLD:
        return (
            AnalysisResult(
                status="silent",
                bpm=None,
                key=None,
                confidence=0.0,
                key_confidence=0.0,
                bpm_confidence=0.0,
                duration=duration,
                sample_rate=sample_rate,
            ),
            (),
        )

    key_label: Optional[str] = None
    key_conf = 0.0
    key_scores: tuple[float, ...] = ()
    try:
        key_res = detect_key(samples_f32, sample_rate=sample_rate, profile=key_profile)
        key_label = key_res.key
        key_conf = key_res.confidence
        key_scores = key_res.scores
    except KeyDetectionError:
        key_label = None
        key_conf = 0.0
        key_scores = ()

    bpm_val: Optional[float] = None
    bpm_conf = 0.0
    status_val: AnalysisStatus = "buffering"

    if raw_duration_sec >= TEMPO_MIN_DURATION_SEC:
        try:
            tempo_res = detect_tempo(samples_f32, sample_rate=sample_rate)
            bpm_val = tempo_res.bpm
            bpm_conf = tempo_res.confidence
            status_val = "ok"
        except TempoDetectionError:
            bpm_val = None
            bpm_conf = 0.0
            status_val = "buffering"

    combined_conf = round(0.5 * (key_conf + bpm_conf), 4)

    return (
        AnalysisResult(
            status=status_val,
            bpm=bpm_val,
            key=key_label,
            confidence=combined_conf,
            key_confidence=key_conf,
            bpm_confidence=bpm_conf,
            duration=duration,
            sample_rate=sample_rate,
        ),
        key_scores,
    )


def analyze_audio_samples(
    samples: np.ndarray,
    sample_rate: int = 44100,
    key_profile: ProfileName = "temperley",
) -> AnalysisResult:
    """Runs combined key and tempo analysis on a 1D mono audio array.

    Handles short windows (< 2.0s) gracefully by returning ``status="buffering"``
    with ``bpm=None`` while still providing key detection, and returns
    ``status="silent"`` when signal RMS energy falls below the silence threshold.

    Args:
        samples: 1D mono Float32 NumPy array of audio samples.
        sample_rate: Sampling rate in Hz.
        key_profile: Tonal key profile set ('temperley' or 'krumhansl').

    Returns:
        AnalysisResult containing unified status, BPM, key, confidences, and metadata.

    Raises:
        AudioAnalysisError: If input array, sample rate, or profile is invalid.
    """
    result, _ = analyze_audio_samples_with_scores(
        samples,
        sample_rate=sample_rate,
        key_profile=key_profile,
    )
    return result

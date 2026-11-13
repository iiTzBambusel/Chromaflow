"""Musical key detection using STFT chromagrams and tonal key profiles."""

from dataclasses import dataclass
from typing import Literal
import librosa
import numpy as np


class KeyDetectionError(ValueError):
    """Raised when musical key detection cannot be performed on the input signal."""


@dataclass(frozen=True)
class KeyResult:
    """Result of musical key analysis."""

    key: str
    tonic: str
    mode: str
    confidence: float
    chroma: tuple[float, ...]


ProfileName = Literal["temperley", "krumhansl"]

PITCH_CLASSES: tuple[str, ...] = (
    "C",
    "C#",
    "D",
    "D#",
    "E",
    "F",
    "F#",
    "G",
    "G#",
    "A",
    "A#",
    "B",
)

# Temperley (1999) CBMS key profiles (balanced tonic/third/fifth weights for chords & polyphonic audio)
TEMPERLEY_MAJOR = np.array(
    [5.0, 2.0, 3.5, 2.0, 4.5, 4.0, 2.0, 4.5, 2.0, 3.5, 1.5, 4.0],
    dtype=np.float32,
)
TEMPERLEY_MINOR = np.array(
    [5.0, 2.0, 3.5, 4.5, 2.0, 4.0, 2.0, 4.5, 3.5, 2.0, 1.5, 4.0],
    dtype=np.float32,
)

# Krumhansl & Kessler (1982) / Krumhansl-Schmuckler probe-tone profiles
KRUMHANSL_MAJOR = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
    dtype=np.float32,
)
KRUMHANSL_MINOR = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
    dtype=np.float32,
)

MIN_RMS_THRESHOLD = 1e-6


def _center_and_l2_normalize(vector: np.ndarray) -> np.ndarray:
    """Centers a vector around zero mean and normalizes it to unit L2 length."""
    centered = vector - np.mean(vector)
    norm = float(np.linalg.norm(centered))
    if norm < 1e-8:
        raise KeyDetectionError("Chroma distribution is too flat to determine a musical key.")
    return (centered / norm).astype(np.float32)


def _build_profile_matrix(
    major_profile: np.ndarray,
    minor_profile: np.ndarray,
) -> tuple[np.ndarray, tuple[tuple[str, str], ...]]:
    """Precomputes a centered, L2-normalized (24, 12) profile matrix for all 24 keys."""
    rows: list[np.ndarray] = []
    labels: list[tuple[str, str]] = []

    for mode_name, base_profile in (("Major", major_profile), ("Minor", minor_profile)):
        for shift, tonic in enumerate(PITCH_CLASSES):
            rotated = np.roll(base_profile, shift)
            rows.append(_center_and_l2_normalize(rotated))
            labels.append((tonic, mode_name))

    return np.vstack(rows), tuple(labels)


_PROFILE_MATRICES: dict[str, tuple[np.ndarray, tuple[tuple[str, str], ...]]] = {
    "temperley": _build_profile_matrix(TEMPERLEY_MAJOR, TEMPERLEY_MINOR),
    "krumhansl": _build_profile_matrix(KRUMHANSL_MAJOR, KRUMHANSL_MINOR),
}


def _validate_audio_input(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    """Validates 1D mono Float32 samples and ensures non-silent audio."""
    if not isinstance(samples, np.ndarray):
        raise KeyDetectionError("Audio samples must be provided as a NumPy ndarray.")
    if samples.ndim != 1:
        raise KeyDetectionError(f"Audio samples must be a 1D mono array, got {samples.ndim}D.")
    if samples.size == 0:
        raise KeyDetectionError("Audio samples array is empty.")
    if sample_rate <= 0:
        raise KeyDetectionError(f"Sample rate must be positive, got {sample_rate}.")

    samples_f32 = samples.astype(np.float32, copy=False)
    if not np.all(np.isfinite(samples_f32)):
        raise KeyDetectionError("Audio samples contain NaN or infinite values.")

    rms = float(np.sqrt(np.mean(samples_f32 * samples_f32)))
    if rms < MIN_RMS_THRESHOLD:
        raise KeyDetectionError("Audio signal is silent or below energy threshold.")

    return samples_f32


def detect_key(
    samples: np.ndarray,
    sample_rate: int = 44100,
    n_fft: int = 8192,
    hop_length: int = 2048,
    profile: ProfileName = "temperley",
) -> KeyResult:
    """Detects the musical key (tonic, mode, and confidence) of a 1D mono audio signal.

    Uses STFT-based chroma extraction (with flat octave weighting) and vectorized
    centered cosine similarity (Pearson correlation) against all 24 rotated key profiles.

    Args:
        samples: 1D mono Float32 NumPy array of audio samples.
        sample_rate: Sampling rate in Hz.
        n_fft: FFT window size for STFT chromagram extraction.
        hop_length: Number of samples between successive STFT frames.
        profile: Tonal key profile set ('temperley' or 'krumhansl').

    Returns:
        KeyResult with detected key string (e.g. 'C Major', 'A Minor'), tonic,
        mode, confidence in [0.0, 1.0], and normalized 12-bin chroma distribution.

    Raises:
        KeyDetectionError: If input is invalid, silent, profile is unknown, or chroma is degenerate.
    """
    if profile not in _PROFILE_MATRICES:
        raise KeyDetectionError(f"Unsupported key profile '{profile}'. Use 'temperley' or 'krumhansl'.")

    samples_f32 = _validate_audio_input(samples, sample_rate)

    effective_n_fft = min(n_fft, samples_f32.size)
    effective_hop = max(1, min(hop_length, effective_n_fft // 4))

    # octwidth=None disables Librosa's high-octave bell bias so lower chord roots keep full weight
    chromagram = librosa.feature.chroma_stft(
        y=samples_f32,
        sr=sample_rate,
        n_fft=effective_n_fft,
        hop_length=effective_hop,
        octwidth=None,
    )

    mean_chroma = np.mean(chromagram, axis=1).astype(np.float32)
    chroma_sum = float(np.sum(mean_chroma))
    if chroma_sum <= 0.0:
        raise KeyDetectionError("Computed chromagram contains no spectral energy.")

    normalized_chroma_vec = _center_and_l2_normalize(mean_chroma)
    profile_matrix, labels = _PROFILE_MATRICES[profile]

    # Single matrix-vector product computes Pearson correlation for all 24 keys
    correlations = profile_matrix @ normalized_chroma_vec
    best_index = int(np.argmax(correlations))
    best_score = float(correlations[best_index])

    tonic, mode = labels[best_index]
    confidence = round(max(0.0, min(1.0, best_score)), 4)
    chroma_distribution = tuple(round(float(val / chroma_sum), 4) for val in mean_chroma)

    return KeyResult(
        key=f"{tonic} {mode}",
        tonic=tonic,
        mode=mode,
        confidence=confidence,
        chroma=chroma_distribution,
    )

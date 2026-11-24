"""Musical key detection using HPSS, Constant-Q / STFT chromagrams, and tonal key profiles."""

from dataclasses import dataclass
import math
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
    scores: tuple[float, ...] = ()


ProfileName = Literal["temperley", "krumhansl"]
ChromaMethod = Literal["cqt", "stft"]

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
CQT_FMIN_HZ = float(librosa.note_to_hz("C2"))
CQT_N_OCTAVES = 6
CQT_BINS_PER_OCTAVE = 36
CQT_MIN_SAMPLES = 33075
CQT_MIN_DURATION_SEC = 1.6
HPSS_MIN_DURATION_SEC = 0.75
HPSS_MARGIN = 2.0
HPSS_MIN_ENERGY_RATIO = 0.05
CHROMA_LOG_GAMMA = 5.0
CHROMA_CONTRAST_SCALE = 0.08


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

KEY_LABELS: tuple[str, ...] = tuple(
    f"{tonic} {mode}" for tonic, mode in _PROFILE_MATRICES["temperley"][1]
)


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


def _resolve_cqt_hop_length(sample_rate: int, num_samples: int) -> int:
    """Selects a CQT hop length compatible with the octave downsampling pyramid."""
    pyramid_step = 2 ** (CQT_N_OCTAVES - 1)  # 32 samples for 6 octaves
    if sample_rate <= 24000:
        base_hop = 512
    elif sample_rate <= 48000:
        base_hop = 1024
    else:
        base_hop = 2048

    max_hop = max(pyramid_step, (num_samples // 8 // pyramid_step) * pyramid_step)
    return min(base_hop, max_hop)


def _extract_harmonic_signal(samples_f32: np.ndarray, sample_rate: int) -> np.ndarray:
    """Separates harmonic content from percussive drums when enough context is available."""
    duration_sec = samples_f32.size / float(sample_rate)
    if duration_sec < HPSS_MIN_DURATION_SEC:
        return samples_f32

    harmonic = librosa.effects.harmonic(samples_f32, margin=HPSS_MARGIN).astype(
        np.float32, copy=False
    )
    orig_rms = float(np.sqrt(np.mean(samples_f32 * samples_f32)))
    harm_rms = float(np.sqrt(np.mean(harmonic * harmonic)))
    if harm_rms < max(MIN_RMS_THRESHOLD, HPSS_MIN_ENERGY_RATIO * orig_rms):
        return samples_f32
    return harmonic


def _calibrate_key_confidence(
    correlations: np.ndarray,
    mean_chroma: np.ndarray,
) -> float:
    """Maps raw profile correlations, runner-up margin, and tonal contrast to [0.0, 1.0]."""
    sorted_corrs = np.sort(correlations)[::-1]
    best = float(sorted_corrs[0])
    second = float(sorted_corrs[1]) if sorted_corrs.size > 1 else 0.0

    if best <= 0.0:
        return 0.0

    mean_energy = float(np.mean(mean_chroma))
    chroma_cv = float(np.std(mean_chroma)) / max(1e-8, mean_energy)
    contrast_factor = (chroma_cv * chroma_cv) / (
        chroma_cv * chroma_cv + CHROMA_CONTRAST_SCALE * CHROMA_CONTRAST_SCALE
    )

    if best <= 0.10:
        return round(best * 0.5 * contrast_factor, 4)

    fit_score = 1.0 - math.exp(-(best - 0.10) / 0.32)
    margin = max(0.0, best - second)
    margin_factor = 0.72 + 0.28 * (1.0 - math.exp(-margin / 0.12))
    return round(max(0.0, min(1.0, fit_score * margin_factor * contrast_factor)), 4)


def detect_key(
    samples: np.ndarray,
    sample_rate: int = 44100,
    n_fft: int = 8192,
    hop_length: int = 2048,
    profile: ProfileName = "temperley",
    method: ChromaMethod = "cqt",
    use_hpss: bool = True,
) -> KeyResult:
    """Detects the musical key (tonic, mode, and confidence) of a 1D mono audio signal.

    Uses optional harmonic-percussive source separation (HPSS), logarithmic Constant-Q
    chromagram extraction (with STFT fallback for ultra-short clips), and vectorized
    centered cosine similarity (Pearson correlation) against all 24 rotated key profiles.

    Args:
        samples: 1D mono Float32 NumPy array of audio samples.
        sample_rate: Sampling rate in Hz.
        n_fft: FFT window size for STFT fallback chromagram extraction.
        hop_length: Number of samples between successive STFT fallback frames.
        profile: Tonal key profile set ('temperley' or 'krumhansl').
        method: Chromagram extraction backend ('cqt' or 'stft').
        use_hpss: Whether to suppress percussive transients via HPSS on >= 0.75s clips.

    Returns:
        KeyResult with detected key string (e.g. 'C Major', 'A Minor'), tonic,
        mode, calibrated confidence in [0.0, 1.0], normalized 12-bin chroma distribution,
        and raw 24-key correlation scores.

    Raises:
        KeyDetectionError: If input is invalid, silent, profile/method is unknown,
            or chroma is degenerate.
    """
    if profile not in _PROFILE_MATRICES:
        raise KeyDetectionError(
            f"Unsupported key profile '{profile}'. Use 'temperley' or 'krumhansl'."
        )
    if method not in ("cqt", "stft"):
        raise KeyDetectionError(
            f"Unsupported chroma method '{method}'. Use 'cqt' or 'stft'."
        )

    samples_f32 = _validate_audio_input(samples, sample_rate)
    analysis_samples = (
        _extract_harmonic_signal(samples_f32, sample_rate)
        if use_hpss
        else samples_f32
    )

    duration_sec = analysis_samples.size / float(sample_rate)
    if (
        method == "cqt"
        and analysis_samples.size >= CQT_MIN_SAMPLES
        and duration_sec >= CQT_MIN_DURATION_SEC
        and sample_rate >= 16000
    ):
        cqt_hop = _resolve_cqt_hop_length(sample_rate, analysis_samples.size)
        chromagram = librosa.feature.chroma_cqt(
            y=analysis_samples,
            sr=sample_rate,
            hop_length=cqt_hop,
            fmin=CQT_FMIN_HZ,
            n_octaves=CQT_N_OCTAVES,
            bins_per_octave=CQT_BINS_PER_OCTAVE,
            norm=None,
        )
        peak_chroma = float(np.max(chromagram))
        if peak_chroma <= 0.0:
            raise KeyDetectionError("Computed chromagram contains no spectral energy.")
        compressed = np.log1p(CHROMA_LOG_GAMMA * (chromagram / peak_chroma))
        mean_chroma = np.mean(compressed, axis=1).astype(np.float32)
        raw_mean_chroma = np.mean(chromagram, axis=1).astype(np.float32)
    else:
        effective_n_fft = min(n_fft, analysis_samples.size)
        effective_hop = max(1, min(hop_length, effective_n_fft // 4))

        # octwidth=None disables Librosa's high-octave bell bias so lower chord roots keep full weight
        chromagram = librosa.feature.chroma_stft(
            y=analysis_samples,
            sr=sample_rate,
            n_fft=effective_n_fft,
            hop_length=effective_hop,
            octwidth=None,
        )
        mean_chroma = np.mean(chromagram, axis=1).astype(np.float32)
        raw_mean_chroma = mean_chroma

    chroma_sum = float(np.sum(mean_chroma))
    if chroma_sum <= 0.0:
        raise KeyDetectionError("Computed chromagram contains no spectral energy.")

    normalized_chroma_vec = _center_and_l2_normalize(mean_chroma)
    profile_matrix, labels = _PROFILE_MATRICES[profile]

    # Single matrix-vector product computes Pearson correlation for all 24 keys
    correlations = profile_matrix @ normalized_chroma_vec
    best_index = int(np.argmax(correlations))

    tonic, mode = labels[best_index]
    confidence = _calibrate_key_confidence(correlations, raw_mean_chroma)
    chroma_distribution = tuple(round(float(val / chroma_sum), 4) for val in mean_chroma)
    scores = tuple(round(float(val), 4) for val in correlations)

    return KeyResult(
        key=f"{tonic} {mode}",
        tonic=tonic,
        mode=mode,
        confidence=confidence,
        chroma=chroma_distribution,
        scores=scores,
    )

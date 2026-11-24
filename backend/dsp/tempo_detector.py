"""Musical tempo (BPM) detection using SuperFlux onset envelopes and autocorrelation."""

from dataclasses import dataclass
import math
from typing import Optional
import librosa
import numpy as np


class TempoDetectionError(ValueError):
    """Raised when musical tempo detection cannot be performed on the input signal."""


@dataclass(frozen=True)
class TempoResult:
    """Result of musical tempo (BPM) analysis."""

    bpm: float
    confidence: float
    beat_interval_sec: float
    onset_strength_std: float


MIN_RMS_THRESHOLD = 1e-6
MIN_DURATION_SEC = 2.0
MAX_TEMPO_WINDOW_SEC = 6.0
DEFAULT_HOP_LENGTH = 512
DEFAULT_MIN_BPM = 60.0
DEFAULT_MAX_BPM = 200.0
DEFAULT_PRIOR_BPM = 120.0
DEFAULT_PRIOR_STD = 0.75
SUPERFLUX_MAX_SIZE = 3
TRANSIENT_CONFIDENCE_SCALE = 0.35


def _validate_audio_input(
    samples: np.ndarray,
    sample_rate: int,
    min_duration_sec: float = MIN_DURATION_SEC,
) -> np.ndarray:
    """Validates 1D mono Float32 samples, minimum duration, and non-silent audio."""
    if not isinstance(samples, np.ndarray):
        raise TempoDetectionError("Audio samples must be provided as a NumPy ndarray.")
    if samples.ndim != 1:
        raise TempoDetectionError(f"Audio samples must be a 1D mono array, got {samples.ndim}D.")
    if samples.size == 0:
        raise TempoDetectionError("Audio samples array is empty.")
    if sample_rate <= 0:
        raise TempoDetectionError(f"Sample rate must be positive, got {sample_rate}.")

    duration_sec = samples.size / float(sample_rate)
    if duration_sec < min_duration_sec:
        raise TempoDetectionError(
            f"Audio duration is too short ({duration_sec:.2f}s). Minimum is {min_duration_sec:.1f}s."
        )

    samples_f32 = samples.astype(np.float32, copy=False)
    if not np.all(np.isfinite(samples_f32)):
        raise TempoDetectionError("Audio samples contain NaN or infinite values.")

    rms = float(np.sqrt(np.mean(samples_f32 * samples_f32)))
    if rms < MIN_RMS_THRESHOLD:
        raise TempoDetectionError("Audio signal is silent or below energy threshold.")

    return samples_f32


def _compute_tempo_prior(
    bpms: np.ndarray,
    prior_bpm: float,
    prior_std: float,
) -> np.ndarray:
    """Computes a log-normal tempo preference curve centered at prior_bpm."""
    log_distance = np.log2(bpms / float(prior_bpm))
    return np.exp(-0.5 * (log_distance / float(prior_std)) ** 2)


def _parabolic_peak_offset(values: np.ndarray, peak_index: int) -> float:
    """Estimates sub-frame peak offset in [-0.5, 0.5] via 3-point parabolic interpolation."""
    if peak_index <= 0 or peak_index >= len(values) - 1:
        return 0.0

    y0 = float(values[peak_index - 1])
    y1 = float(values[peak_index])
    y2 = float(values[peak_index + 1])

    denom = y0 - 2.0 * y1 + y2
    if denom >= -1e-12:
        return 0.0

    delta = 0.5 * (y0 - y2) / denom
    return max(-0.5, min(0.5, delta))


def _resolve_hop_length(sample_rate: int, hop_length: Optional[int]) -> int:
    """Selects ~11.6 ms onset frame spacing across sample rates unless explicitly overridden."""
    if hop_length is not None:
        if hop_length <= 0:
            raise TempoDetectionError(f"Hop length must be positive, got {hop_length}.")
        return hop_length
    if sample_rate <= 24000:
        return 256
    if sample_rate <= 48000:
        return DEFAULT_HOP_LENGTH
    return 1024


def _calibrate_tempo_confidence(
    ac_corr: np.ndarray,
    min_lag: int,
    max_lag: int,
    best_lag: int,
    onset_std: float,
) -> float:
    """Combines autocorrelation peak strength, background SNR, and transient energy."""
    raw_corr = max(0.0, float(ac_corr[best_lag]))
    transient_factor = (onset_std ** 2) / (onset_std ** 2 + TRANSIENT_CONFIDENCE_SCALE ** 2)

    candidate_lags = np.arange(min_lag, max_lag + 1)
    half_lag = int(round(best_lag / 2.0))
    bg_mask = (
        (np.abs(candidate_lags - best_lag) > 2)
        & (np.abs(candidate_lags - 2 * best_lag) > 2)
        & (np.abs(candidate_lags - half_lag) > 2)
    )
    bg_lags = candidate_lags[bg_mask]
    bg_vals = ac_corr[bg_lags] if bg_lags.size >= 3 else ac_corr[candidate_lags]
    bg_rms = max(0.02, float(np.sqrt(np.mean(bg_vals * bg_vals))))
    snr = raw_corr / bg_rms

    corr_score = 1.0 - math.exp(-raw_corr / 0.22)
    prominence_factor = 1.0 / (1.0 + math.exp(-(snr - 2.8) / 0.9))
    return max(0.0, min(1.0, corr_score * (0.35 + 0.65 * prominence_factor) * transient_factor))


def detect_tempo(
    samples: np.ndarray,
    sample_rate: int = 44100,
    hop_length: Optional[int] = None,
    min_bpm: float = DEFAULT_MIN_BPM,
    max_bpm: float = DEFAULT_MAX_BPM,
    prior_bpm: float = DEFAULT_PRIOR_BPM,
    prior_std: float = DEFAULT_PRIOR_STD,
) -> TempoResult:
    """Detects musical tempo (BPM) and rhythmic confidence from a 1D mono signal.

    Computes a SuperFlux onset-strength envelope (max_size=3 to suppress vibrato and
    beating on sustained chords), runs centered autocorrelation, weights candidate lags
    with a log-normal tempo prior, refines the dominant lag via parabolic interpolation,
    and calibrates confidence from peak prominence and transient strength.

    Args:
        samples: 1D mono Float32 NumPy array of audio samples (at least 2.0s).
        sample_rate: Sampling rate in Hz.
        hop_length: Samples between onset frames (None = adaptive ~11.6 ms resolution).
        min_bpm: Minimum candidate tempo in BPM.
        max_bpm: Maximum candidate tempo in BPM.
        prior_bpm: Center BPM of the log-normal octave preference prior.
        prior_std: Standard deviation (in octaves) of the log-normal prior.

    Returns:
        TempoResult with estimated BPM, calibrated confidence in [0.0, 1.0],
        beat interval in seconds, and onset envelope standard deviation.

    Raises:
        TempoDetectionError: If parameters or audio input are invalid, too short, or silent.
    """
    if hop_length is not None and hop_length <= 0:
        raise TempoDetectionError(f"Hop length must be positive, got {hop_length}.")
    if min_bpm <= 0 or max_bpm <= min_bpm:
        raise TempoDetectionError(
            f"Invalid BPM range [{min_bpm}, {max_bpm}]. Expected 0 < min_bpm < max_bpm."
        )
    if prior_bpm <= 0 or prior_std <= 0:
        raise TempoDetectionError(
            f"Tempo prior parameters must be positive, got prior_bpm={prior_bpm}, prior_std={prior_std}."
        )

    samples_f32 = _validate_audio_input(samples, sample_rate)
    max_tempo_samples = int(round(MAX_TEMPO_WINDOW_SEC * sample_rate))
    tempo_samples = (
        samples_f32[-max_tempo_samples:]
        if samples_f32.size > max_tempo_samples
        else samples_f32
    )
    effective_hop = _resolve_hop_length(sample_rate, hop_length)

    onset_env = librosa.onset.onset_strength(
        y=tempo_samples,
        sr=sample_rate,
        hop_length=effective_hop,
        max_size=SUPERFLUX_MAX_SIZE,
    )
    onset_std = float(np.std(onset_env))

    onset_centered = onset_env - float(np.mean(onset_env))
    ac_centered = librosa.autocorrelate(onset_centered)

    if ac_centered.size == 0 or float(ac_centered[0]) <= 1e-12:
        fallback_bpm = float(prior_bpm)
        return TempoResult(
            bpm=round(fallback_bpm, 2),
            confidence=0.0,
            beat_interval_sec=round(60.0 / fallback_bpm, 4),
            onset_strength_std=round(onset_std, 4),
        )

    ac_corr = ac_centered / float(ac_centered[0])

    frame_rate = float(sample_rate) / float(effective_hop)
    min_lag = max(1, int(np.floor(60.0 * frame_rate / float(max_bpm))))
    max_lag = min(len(ac_corr) - 2, int(np.ceil(60.0 * frame_rate / float(min_bpm))))
    if min_lag >= max_lag:
        raise TempoDetectionError(
            "Audio signal does not contain enough onset frames for the requested BPM range."
        )

    lags = np.arange(min_lag, max_lag + 1, dtype=np.float64)
    candidate_bpms = (60.0 * frame_rate) / lags
    prior_weights = _compute_tempo_prior(candidate_bpms, prior_bpm=prior_bpm, prior_std=prior_std)
    positive_corr = np.maximum(0.0, ac_corr[min_lag : max_lag + 1])
    scores = positive_corr * prior_weights

    best_rel_index = int(np.argmax(scores))
    best_lag = min_lag + best_rel_index

    offset = _parabolic_peak_offset(ac_corr, best_lag)
    refined_lag = float(best_lag) + offset
    estimated_bpm = (60.0 * frame_rate) / refined_lag

    confidence = _calibrate_tempo_confidence(
        ac_corr=ac_corr,
        min_lag=min_lag,
        max_lag=max_lag,
        best_lag=best_lag,
        onset_std=onset_std,
    )

    return TempoResult(
        bpm=round(estimated_bpm, 2),
        confidence=round(confidence, 4),
        beat_interval_sec=round(60.0 / estimated_bpm, 4),
        onset_strength_std=round(onset_std, 4),
    )

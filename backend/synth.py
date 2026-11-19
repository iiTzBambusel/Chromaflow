"""Audio synthesis utilities for deterministic signal generation and testing."""

import io
import wave
from typing import Sequence
import numpy as np


def generate_sine_wave(
    frequency_hz: float,
    duration_sec: float,
    sample_rate: int = 44100,
    amplitude: float = 0.8,
) -> np.ndarray:
    """Generates a pure sine wave signal as a Float32 NumPy array.

    Args:
        frequency_hz: Pitch frequency in Hertz (e.g. 440.0 for Concert Pitch A).
        duration_sec: Duration in seconds.
        sample_rate: Sampling frequency in Hz (default: 44100).
        amplitude: Peak amplitude in range [0.0, 1.0].

    Returns:
        1D NumPy array with dtype=np.float32 and values in [-1.0, 1.0].
    """
    total_samples = int(duration_sec * sample_rate)
    t = np.linspace(0, duration_sec, total_samples, endpoint=False, dtype=np.float32)
    signal = amplitude * np.sin(2.0 * np.pi * frequency_hz * t, dtype=np.float32)
    return signal.astype(np.float32)


def generate_chord(
    frequencies_hz: Sequence[float],
    duration_sec: float,
    sample_rate: int = 44100,
    amplitude: float = 0.8,
) -> np.ndarray:
    """Generates a multi-tone chord by summing multiple sine waves.

    Args:
        frequencies_hz: List of frequencies in Hertz (e.g. [261.63, 329.63, 392.00] for C-Major).
        duration_sec: Duration in seconds.
        sample_rate: Sampling frequency in Hz.
        amplitude: Peak amplitude in range [0.0, 1.0].

    Returns:
        1D NumPy array with dtype=np.float32.
    """
    if not frequencies_hz:
        raise ValueError("At least one frequency must be provided.")

    total_samples = int(duration_sec * sample_rate)
    t = np.linspace(0, duration_sec, total_samples, endpoint=False, dtype=np.float32)

    signal = np.zeros(total_samples, dtype=np.float32)
    for freq in frequencies_hz:
        signal += np.sin(2.0 * np.pi * freq * t, dtype=np.float32)

    # Normalize by number of voices to avoid clipping, then scale by amplitude
    signal = (signal / len(frequencies_hz)) * amplitude
    return signal.astype(np.float32)


def generate_click_track(
    bpm: float,
    duration_sec: float,
    sample_rate: int = 44100,
    click_freq_hz: float = 1000.0,
    click_duration_sec: float = 0.025,
    amplitude: float = 0.8,
) -> np.ndarray:
    """Generates a deterministic percussive metronome click track at an exact BPM.

    Args:
        bpm: Tempo in beats per minute (must be positive).
        duration_sec: Total signal duration in seconds (must be positive).
        sample_rate: Sampling frequency in Hz (default: 44100).
        click_freq_hz: Carrier frequency of each click burst in Hz.
        click_duration_sec: Length of each decaying click impulse in seconds.
        amplitude: Peak amplitude in range [0.0, 1.0].

    Returns:
        1D NumPy array with dtype=np.float32 and values clipped to [-1.0, 1.0].
    """
    if bpm <= 0:
        raise ValueError(f"BPM must be positive, got {bpm}.")
    if duration_sec <= 0:
        raise ValueError(f"Duration must be positive, got {duration_sec}.")
    if sample_rate <= 0:
        raise ValueError(f"Sample rate must be positive, got {sample_rate}.")
    if click_freq_hz <= 0:
        raise ValueError(f"Click frequency must be positive, got {click_freq_hz}.")
    if click_duration_sec <= 0:
        raise ValueError(f"Click duration must be positive, got {click_duration_sec}.")
    if not (0.0 <= amplitude <= 1.0):
        raise ValueError(f"Amplitude must be in [0.0, 1.0], got {amplitude}.")

    total_samples = int(duration_sec * sample_rate)
    signal = np.zeros(total_samples, dtype=np.float32)

    click_len = max(1, int(click_duration_sec * sample_rate))
    t_click = np.arange(click_len, dtype=np.float32) / float(sample_rate)
    decay_tau = click_duration_sec / 4.0
    click = np.sin(2.0 * np.pi * click_freq_hz * t_click, dtype=np.float32) * np.exp(
        -t_click / decay_tau, dtype=np.float32
    )

    peak = float(np.max(np.abs(click)))
    if peak > 0.0:
        click = (click / peak) * amplitude
    else:
        click[0] = amplitude

    beat_interval_sec = 60.0 / float(bpm)
    beat_idx = 0
    while True:
        beat_time = beat_idx * beat_interval_sec
        if beat_time >= duration_sec:
            break
        start_idx = int(round(beat_time * sample_rate))
        if start_idx >= total_samples:
            break
        end_idx = min(start_idx + click_len, total_samples)
        signal[start_idx:end_idx] += click[: end_idx - start_idx]
        beat_idx += 1

    return np.clip(signal, -1.0, 1.0).astype(np.float32)


def to_wav_bytes(
    audio: np.ndarray,
    sample_rate: int = 44100,
    num_channels: int = 1,
) -> bytes:
    """Encodes a Float32 audio array into standard 16-bit PCM WAV bytes in-memory.

    Args:
        audio: 1D (Mono) or 2D (Stereo, shape [N, 2]) Float32 NumPy array [-1.0, 1.0].
        sample_rate: Sampling frequency in Hz.
        num_channels: Number of channels (1 for Mono, 2 for Stereo).

    Returns:
        In-memory bytes of the complete WAV file (RIFF header + PCM data).
    """
    # Clip values to [-1.0, 1.0] to prevent integer overflow
    clipped = np.clip(audio, -1.0, 1.0)
    # Convert float [-1.0, 1.0] to 16-bit signed integer [-32767, 32767]
    int16_samples = (clipped * 32767.0).astype(np.int16)

    # Handle multi-channel alignment
    if num_channels == 2 and int16_samples.ndim == 1:
        # Duplicate mono signal to stereo channels (L, R) interleaved
        stereo_samples = np.column_stack((int16_samples, int16_samples))
        raw_pcm = stereo_samples.tobytes()
    else:
        raw_pcm = int16_samples.tobytes()

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(num_channels)
        wav_file.setsampwidth(2)  # 2 bytes = 16 bit
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(raw_pcm)

    return buffer.getvalue()

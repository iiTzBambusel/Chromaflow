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

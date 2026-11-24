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


def generate_chord_progression(
    chords_hz: Sequence[Sequence[float]],
    chord_duration_sec: float,
    sample_rate: int = 44100,
    amplitude: float = 0.6,
    detune_cents: float = 0.0,
    add_overtones: bool = True,
    add_bass: bool = True,
) -> np.ndarray:
    """Generates a deterministic polyphonic chord progression with optional bass, overtones, and detune."""
    if not chords_hz:
        raise ValueError("chords_hz must contain at least one chord.")
    if chord_duration_sec <= 0:
        raise ValueError(f"chord_duration_sec must be positive, got {chord_duration_sec}.")
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}.")
    if not (0.0 <= amplitude <= 1.0):
        raise ValueError(f"amplitude must be in [0.0, 1.0], got {amplitude}.")

    detune_ratio = 2.0 ** (float(detune_cents) / 1200.0)
    seg_samples = max(1, int(round(chord_duration_sec * sample_rate)))
    t_seg = np.arange(seg_samples, dtype=np.float32) / float(sample_rate)

    fade_samples = min(int(0.015 * sample_rate), seg_samples // 4)
    envelope = np.ones(seg_samples, dtype=np.float32)
    if fade_samples > 0:
        fade_in = np.linspace(0.0, 1.0, fade_samples, endpoint=False, dtype=np.float32)
        fade_out = np.linspace(1.0, 0.0, fade_samples, endpoint=False, dtype=np.float32)
        envelope[:fade_samples] = fade_in
        envelope[-fade_samples:] = fade_out

    segments: list[np.ndarray] = []
    for chord_freqs in chords_hz:
        if not chord_freqs:
            raise ValueError("Each chord must contain at least one frequency.")
        seg = np.zeros(seg_samples, dtype=np.float32)
        for freq in chord_freqs:
            f0 = float(freq) * detune_ratio
            seg += np.sin(2.0 * np.pi * f0 * t_seg, dtype=np.float32)
            if add_overtones:
                seg += 0.35 * np.sin(2.0 * np.pi * (2.0 * f0) * t_seg, dtype=np.float32)
                seg += 0.18 * np.sin(2.0 * np.pi * (3.0 * f0) * t_seg, dtype=np.float32)
        if add_bass:
            bass_freq = 0.5 * float(chord_freqs[0]) * detune_ratio
            seg += 0.65 * np.sin(2.0 * np.pi * bass_freq * t_seg, dtype=np.float32)

        seg *= envelope
        peak = float(np.max(np.abs(seg)))
        if peak > 0.0:
            seg = (seg / peak) * amplitude
        segments.append(seg.astype(np.float32))

    return np.concatenate(segments).astype(np.float32)


def generate_drum_pattern(
    bpm: float,
    duration_sec: float,
    sample_rate: int = 44100,
    amplitude: float = 0.5,
    seed: int = 42,
) -> np.ndarray:
    """Generates a deterministic kick, snare, and 8th-note hi-hat drum loop at an exact BPM."""
    if bpm <= 0:
        raise ValueError(f"BPM must be positive, got {bpm}.")
    if duration_sec <= 0:
        raise ValueError(f"duration_sec must be positive, got {duration_sec}.")
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}.")
    if not (0.0 <= amplitude <= 1.0):
        raise ValueError(f"amplitude must be in [0.0, 1.0], got {amplitude}.")

    total_samples = max(1, int(round(duration_sec * sample_rate)))
    signal = np.zeros(total_samples, dtype=np.float32)
    rng = np.random.default_rng(seed)

    # Kick: pitch-swept sine (140 Hz -> 48 Hz) + crisp beater click over 180 ms
    kick_len = max(1, min(total_samples, int(0.18 * sample_rate)))
    t_kick = np.arange(kick_len, dtype=np.float32) / float(sample_rate)
    kick_phase = 2.0 * np.pi * (48.0 * t_kick + (92.0 / 28.0) * (1.0 - np.exp(-28.0 * t_kick)))
    kick_body = np.sin(kick_phase, dtype=np.float32) * np.exp(-t_kick / 0.055, dtype=np.float32)
    kick_beater = 0.55 * np.sin(2.0 * np.pi * 800.0 * t_kick, dtype=np.float32) * np.exp(
        -t_kick / 0.005, dtype=np.float32
    )
    kick = (kick_body + kick_beater).astype(np.float32)

    # Snare: 200 Hz body + damped noise burst over 140 ms
    snare_len = max(1, min(total_samples, int(0.14 * sample_rate)))
    t_snare = np.arange(snare_len, dtype=np.float32) / float(sample_rate)
    snare_noise = rng.normal(0.0, 1.0, snare_len).astype(np.float32)
    snare = (
        0.45 * np.sin(2.0 * np.pi * 200.0 * t_snare, dtype=np.float32) * np.exp(-t_snare / 0.03)
        + 0.7 * snare_noise * np.exp(-t_snare / 0.04)
    ).astype(np.float32)

    # Closed hi-hat: high-passed noise burst over 45 ms
    hat_len = max(2, min(total_samples, int(0.045 * sample_rate)))
    t_hat = np.arange(hat_len, dtype=np.float32) / float(sample_rate)
    raw_hat = rng.normal(0.0, 1.0, hat_len).astype(np.float32)
    hp_hat = np.empty(hat_len, dtype=np.float32)
    hp_hat[0] = raw_hat[0]
    hp_hat[1:] = raw_hat[1:] - 0.85 * raw_hat[:-1]
    hihat = (0.38 * hp_hat * np.exp(-t_hat / 0.012, dtype=np.float32)).astype(np.float32)

    beat_interval_sec = 60.0 / float(bpm)
    beat_idx = 0
    while True:
        beat_time = beat_idx * beat_interval_sec
        if beat_time >= duration_sec:
            break
        start = int(round(beat_time * sample_rate))
        if start < total_samples:
            end_k = min(start + kick_len, total_samples)
            signal[start:end_k] += kick[: end_k - start]
            if beat_idx % 4 in (1, 3):
                end_s = min(start + snare_len, total_samples)
                signal[start:end_s] += snare[: end_s - start]
        beat_idx += 1

    eighth_interval_sec = 0.5 * beat_interval_sec
    eighth_idx = 0
    while True:
        hat_time = eighth_idx * eighth_interval_sec
        if hat_time >= duration_sec:
            break
        start = int(round(hat_time * sample_rate))
        if start < total_samples:
            end_h = min(start + hat_len, total_samples)
            signal[start:end_h] += hihat[: end_h - start]
        eighth_idx += 1

    peak = float(np.max(np.abs(signal)))
    if peak > 0.0:
        signal = (signal / peak) * amplitude
    return np.clip(signal, -1.0, 1.0).astype(np.float32)


def generate_realistic_mix(
    chords_hz: Sequence[Sequence[float]],
    bpm: float,
    duration_sec: float,
    sample_rate: int = 44100,
    chord_duration_sec: float = 2.0,
    detune_cents: float = 0.0,
    seed: int = 42,
) -> np.ndarray:
    """Generates a deterministic harmonic progression + drum pattern mix."""
    total_samples = max(1, int(round(duration_sec * sample_rate)))
    progression = generate_chord_progression(
        chords_hz=chords_hz,
        chord_duration_sec=chord_duration_sec,
        sample_rate=sample_rate,
        amplitude=0.55,
        detune_cents=detune_cents,
    )
    if progression.size < total_samples:
        repeats = int(np.ceil(total_samples / float(progression.size)))
        progression = np.tile(progression, repeats)
    harmonic_layer = progression[:total_samples]

    drums = generate_drum_pattern(
        bpm=bpm,
        duration_sec=duration_sec,
        sample_rate=sample_rate,
        amplitude=0.45,
        seed=seed,
    )[:total_samples]

    return np.clip(harmonic_layer + drums, -1.0, 1.0).astype(np.float32)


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

"""Audio ingestion, parsing, and validation utilities."""

from dataclasses import dataclass
import io
import wave
import numpy as np


class AudioValidationError(ValueError):
    """Raised when an audio payload fails validation checks."""
    pass


@dataclass
class AudioData:
    """Parsed and normalized audio representation."""
    samples: np.ndarray  # 1D Float32 array, Mono, normalized [-1.0, 1.0]
    sample_rate: int
    duration_sec: float
    channels: int
    num_samples: int


MIN_DURATION_SEC = 0.2
MAX_DURATION_SEC = 120.0
ALLOWED_SAMPLE_RATES = {16000, 22050, 32000, 44100, 48000, 96000}


def parse_wav_bytes(
    wav_bytes: bytes,
    validate_range: bool = True,
) -> AudioData:
    """Parses in-memory WAV audio bytes, downmixes to Mono, and normalizes to Float32 [-1.0, 1.0].

    Args:
        wav_bytes: Binary contents of a standard WAV/RIFF file.
        validate_range: Whether to enforce duration and sample rate constraints.

    Returns:
        AudioData object containing normalized 1D mono samples and metadata.

    Raises:
        AudioValidationError: If format, duration, or sample rate is invalid.
    """
    if not wav_bytes:
        raise AudioValidationError("Audio payload is empty.")

    try:
        buffer = io.BytesIO(wav_bytes)
        with wave.open(buffer, "rb") as wf:
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            sample_rate = wf.getframerate()
            num_frames = wf.getnframes()
            raw_frames = wf.readframes(num_frames)
    except wave.Error as e:
        raise AudioValidationError(f"Invalid or corrupted WAV data: {e}") from e

    if channels not in (1, 2):
        raise AudioValidationError(f"Unsupported channel count: {channels}. Only Mono (1) and Stereo (2) are supported.")

    duration_sec = num_frames / float(sample_rate) if sample_rate > 0 else 0.0

    if validate_range:
        if sample_rate not in ALLOWED_SAMPLE_RATES:
            allowed_str = ", ".join(str(r) for r in sorted(ALLOWED_SAMPLE_RATES))
            raise AudioValidationError(
                f"Unsupported sample rate: {sample_rate} Hz. Supported rates: {allowed_str}"
            )
        if duration_sec < MIN_DURATION_SEC:
            raise AudioValidationError(
                f"Audio duration too short ({duration_sec:.2f}s). Minimum is {MIN_DURATION_SEC}s."
            )
        if duration_sec > MAX_DURATION_SEC:
            raise AudioValidationError(
                f"Audio duration too long ({duration_sec:.2f}s). Maximum is {MAX_DURATION_SEC}s."
            )

    # Convert raw bytes to Float32 based on sample width
    if sample_width == 2:  # 16-bit signed PCM
        raw_samples = np.frombuffer(raw_frames, dtype=np.int16)
        samples_float = raw_samples.astype(np.float32) / 32768.0
    elif sample_width == 1:  # 8-bit unsigned PCM
        raw_samples = np.frombuffer(raw_frames, dtype=np.uint8)
        samples_float = (raw_samples.astype(np.float32) - 128.0) / 128.0
    elif sample_width == 4:  # 32-bit signed int
        raw_samples = np.frombuffer(raw_frames, dtype=np.int32)
        samples_float = raw_samples.astype(np.float32) / 2147483648.0
    else:
        raise AudioValidationError(f"Unsupported sample width: {sample_width * 8}-bit.")

    # Downmix to mono if stereo
    if channels == 2:
        # Reshape to [frames, 2] and average both channels
        reshaped = samples_float.reshape(-1, 2)
        mono_samples = reshaped.mean(axis=1)
    else:
        mono_samples = samples_float

    return AudioData(
        samples=mono_samples,
        sample_rate=sample_rate,
        duration_sec=round(duration_sec, 3),
        channels=channels,
        num_samples=len(mono_samples),
    )

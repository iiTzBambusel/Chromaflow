"""Automated tests for musical key detection in backend/dsp/key_detector.py."""

import numpy as np
import pytest

from backend.audio import parse_wav_bytes
from backend.dsp import KeyDetectionError, KeyResult, detect_key
from backend.synth import generate_chord, to_wav_bytes


class TestMajorKeyDetection:
    """Tests detection of major chords and scales."""

    @pytest.mark.parametrize(
        "expected_key, expected_tonic, frequencies",
        [
            ("C Major", "C", [261.63, 329.63, 392.00]),     # C4, E4, G4
            ("G Major", "G", [196.00, 246.94, 293.66]),     # G3, B3, D4
            ("F Major", "F", [174.61, 220.00, 261.63]),     # F3, A3, C4
            ("F# Major", "F#", [185.00, 233.08, 277.18]),   # F#3, A#3, C#4
        ],
    )
    def test_detects_major_triads(self, expected_key, expected_tonic, frequencies):
        samples = generate_chord(frequencies_hz=frequencies, duration_sec=2.0, sample_rate=44100)
        result = detect_key(samples, sample_rate=44100)

        assert isinstance(result, KeyResult)
        assert result.key == expected_key
        assert result.tonic == expected_tonic
        assert result.mode == "Major"
        assert 0.3 <= result.confidence <= 1.0
        assert len(result.chroma) == 12
        assert pytest.approx(sum(result.chroma), abs=0.02) == 1.0


class TestMinorKeyDetection:
    """Tests detection of minor chords."""

    @pytest.mark.parametrize(
        "expected_key, expected_tonic, frequencies",
        [
            ("A Minor", "A", [220.00, 261.63, 329.63]),     # A3, C4, E4
            ("D Minor", "D", [293.66, 349.23, 440.00]),     # D4, F4, A4
            ("E Minor", "E", [164.81, 196.00, 246.94]),     # E3, G3, B3
        ],
    )
    def test_detects_minor_triads(self, expected_key, expected_tonic, frequencies):
        samples = generate_chord(frequencies_hz=frequencies, duration_sec=2.0, sample_rate=44100)
        result = detect_key(samples, sample_rate=44100)

        assert result.key == expected_key
        assert result.tonic == expected_tonic
        assert result.mode == "Minor"
        assert 0.3 <= result.confidence <= 1.0


class TestAudioIntegrationAndEdgeCases:
    """Tests WAV ingestion roundtrips and invalid/silent signal handling."""

    def test_wav_stereo_roundtrip_c_major(self):
        chord = generate_chord([261.63, 329.63, 392.00], duration_sec=1.5, sample_rate=44100)
        wav_bytes = to_wav_bytes(chord, sample_rate=44100, num_channels=2)
        audio_data = parse_wav_bytes(wav_bytes)

        result = detect_key(audio_data.samples, sample_rate=audio_data.sample_rate)
        assert result.key == "C Major"
        assert result.confidence > 0.4

    def test_short_chunk_at_lower_sample_rate(self):
        # 0.2s at 16000 Hz = 3200 samples (< default n_fft=4096)
        chord = generate_chord([220.00, 261.63, 329.63], duration_sec=0.2, sample_rate=16000)
        result = detect_key(chord, sample_rate=16000)
        assert result.key == "A Minor"

    def test_rejects_empty_array(self):
        with pytest.raises(KeyDetectionError, match="empty"):
            detect_key(np.array([], dtype=np.float32), sample_rate=44100)

    def test_rejects_silent_signal(self):
        silence = np.zeros(44100, dtype=np.float32)
        with pytest.raises(KeyDetectionError, match="silent"):
            detect_key(silence, sample_rate=44100)

    def test_rejects_non_1d_array(self):
        stereo = np.ones((1000, 2), dtype=np.float32)
        with pytest.raises(KeyDetectionError, match="1D mono"):
            detect_key(stereo, sample_rate=44100)

    def test_rejects_invalid_sample_rate(self):
        chord = generate_chord([261.63, 329.63, 392.00], duration_sec=1.0, sample_rate=44100)
        with pytest.raises(KeyDetectionError, match="Sample rate must be positive"):
            detect_key(chord, sample_rate=0)

    def test_rejects_nan_values(self):
        samples = np.array([0.1, np.nan, 0.2], dtype=np.float32)
        with pytest.raises(KeyDetectionError, match="NaN or infinite"):
            detect_key(samples, sample_rate=44100)

    def test_krumhansl_profile_option_and_invalid_profile(self):
        chord = generate_chord([261.63, 329.63, 392.00], duration_sec=2.0, sample_rate=44100)
        result = detect_key(chord, sample_rate=44100, profile="krumhansl")
        assert result.key == "C Major"

        with pytest.raises(KeyDetectionError, match="Unsupported key profile"):
            detect_key(chord, sample_rate=44100, profile="invalid_profile")  # type: ignore[arg-type]

"""Automated tests for musical tempo (BPM) detection in backend/dsp/tempo_detector.py."""

import numpy as np
import pytest

from backend.audio import parse_wav_bytes
from backend.dsp import TempoDetectionError, TempoResult, detect_tempo
from backend.synth import (
    generate_chord,
    generate_click_track,
    generate_sine_wave,
    to_wav_bytes,
)


class TestClickTrackTempoDetection:
    """Tests tempo detection across common BPM ranges and window lengths."""

    @pytest.mark.parametrize(
        "expected_bpm, duration_sec",
        [
            (120.0, 5.0),
            (120.0, 8.0),
            (140.0, 5.0),
            (140.0, 8.0),
            (80.0, 8.0),
            (90.0, 8.0),
            (100.0, 8.0),
            (128.0, 8.0),
            (160.0, 8.0),
            (174.0, 8.0),
        ],
    )
    def test_detects_click_track_bpm(self, expected_bpm: float, duration_sec: float):
        samples = generate_click_track(
            bpm=expected_bpm,
            duration_sec=duration_sec,
            sample_rate=44100,
        )
        result = detect_tempo(samples, sample_rate=44100)

        assert isinstance(result, TempoResult)
        assert abs(result.bpm - expected_bpm) <= 1.0
        assert 0.5 <= result.confidence <= 1.0
        assert result.beat_interval_sec == pytest.approx(60.0 / result.bpm, abs=0.001)
        assert result.onset_strength_std > 1.0


class TestRealisticMixAndSampleRates:
    """Tests mixtures, quiet inputs, WAV roundtrips, and varying sample rates."""

    def test_detects_tempo_with_sustained_chord_background(self):
        chord = generate_chord(
            frequencies_hz=[261.63, 329.63, 392.00],
            duration_sec=6.0,
            sample_rate=44100,
            amplitude=0.7,
        )
        clicks = generate_click_track(
            bpm=128.0,
            duration_sec=6.0,
            sample_rate=44100,
            amplitude=0.2,
        )
        mixed = np.clip(chord + clicks, -1.0, 1.0).astype(np.float32)

        result = detect_tempo(mixed, sample_rate=44100)
        assert abs(result.bpm - 128.0) <= 1.0
        assert result.confidence >= 0.5

    def test_detects_quiet_click_track(self):
        quiet_clicks = generate_click_track(
            bpm=120.0,
            duration_sec=6.0,
            sample_rate=44100,
            amplitude=0.02,
        )
        result = detect_tempo(quiet_clicks, sample_rate=44100)
        assert abs(result.bpm - 120.0) <= 1.0
        assert result.confidence >= 0.5

    def test_wav_stereo_roundtrip_140_bpm(self):
        clicks = generate_click_track(bpm=140.0, duration_sec=6.0, sample_rate=44100)
        wav_bytes = to_wav_bytes(clicks, sample_rate=44100, num_channels=2)
        audio_data = parse_wav_bytes(wav_bytes)

        result = detect_tempo(audio_data.samples, sample_rate=audio_data.sample_rate)
        assert abs(result.bpm - 140.0) <= 1.0
        assert result.confidence >= 0.5

    @pytest.mark.parametrize("sample_rate", [16000, 22050, 44100, 48000])
    @pytest.mark.parametrize("expected_bpm", [120.0, 140.0])
    def test_sample_rate_invariance(self, sample_rate: int, expected_bpm: float):
        clicks = generate_click_track(
            bpm=expected_bpm,
            duration_sec=6.0,
            sample_rate=sample_rate,
        )
        result = detect_tempo(clicks, sample_rate=sample_rate)
        assert abs(result.bpm - expected_bpm) <= 1.5
        assert result.confidence >= 0.5


class TestNonRhythmicSignalsAndEdgeCases:
    """Tests low confidence on steady/noisy signals and validation error handling."""

    def test_pure_sine_wave_has_very_low_confidence(self):
        sine = generate_sine_wave(frequency_hz=440.0, duration_sec=6.0, sample_rate=44100)
        result = detect_tempo(sine, sample_rate=44100)
        assert result.confidence < 0.15

    def test_sustained_chord_has_very_low_confidence(self):
        chord = generate_chord(
            frequencies_hz=[261.63, 329.63, 392.00],
            duration_sec=6.0,
            sample_rate=44100,
        )
        result = detect_tempo(chord, sample_rate=44100)
        assert result.confidence < 0.15

    def test_white_noise_has_very_low_confidence(self):
        rng = np.random.default_rng(42)
        noise = rng.normal(0.0, 0.2, 6 * 44100).astype(np.float32)
        result = detect_tempo(noise, sample_rate=44100)
        assert result.confidence < 0.15

    def test_dc_offset_signal_returns_zero_confidence(self):
        dc_signal = np.full(4 * 44100, 0.5, dtype=np.float32)
        result = detect_tempo(dc_signal, sample_rate=44100)
        assert result.confidence == 0.0

    def test_rejects_empty_array(self):
        with pytest.raises(TempoDetectionError, match="empty"):
            detect_tempo(np.array([], dtype=np.float32), sample_rate=44100)

    def test_rejects_non_1d_array(self):
        stereo = np.ones((44100 * 3, 2), dtype=np.float32)
        with pytest.raises(TempoDetectionError, match="1D mono"):
            detect_tempo(stereo, sample_rate=44100)

    def test_rejects_invalid_sample_rate(self):
        clicks = generate_click_track(bpm=120.0, duration_sec=3.0, sample_rate=44100)
        with pytest.raises(TempoDetectionError, match="Sample rate must be positive"):
            detect_tempo(clicks, sample_rate=0)

    def test_rejects_nan_values(self):
        samples = np.full(44100 * 3, 0.2, dtype=np.float32)
        samples[1000] = np.nan
        with pytest.raises(TempoDetectionError, match="NaN or infinite"):
            detect_tempo(samples, sample_rate=44100)

    def test_rejects_silent_signal(self):
        silence = np.zeros(44100 * 3, dtype=np.float32)
        with pytest.raises(TempoDetectionError, match="silent"):
            detect_tempo(silence, sample_rate=44100)

    def test_rejects_too_short_signal(self):
        short_clicks = generate_click_track(bpm=120.0, duration_sec=1.0, sample_rate=44100)
        with pytest.raises(TempoDetectionError, match="too short"):
            detect_tempo(short_clicks, sample_rate=44100)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"min_bpm": 140.0, "max_bpm": 120.0},
            {"hop_length": 0},
            {"prior_bpm": 0.0},
            {"prior_std": -1.0},
        ],
    )
    def test_rejects_invalid_parameters(self, kwargs: dict):
        clicks = generate_click_track(bpm=120.0, duration_sec=3.0, sample_rate=44100)
        with pytest.raises(TempoDetectionError):
            detect_tempo(clicks, sample_rate=44100, **kwargs)

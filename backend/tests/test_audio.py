"""Automated tests for audio synthesis, ingestion, and /api/analyze endpoint."""

import pytest
import numpy as np
from fastapi.testclient import TestClient

from backend.audio import (
    AudioValidationError,
    parse_wav_bytes,
)
from backend.main import app
from backend.synth import generate_chord, generate_sine_wave, to_wav_bytes

client = TestClient(app)


class TestAudioSynthesis:
    """Tests for synthetic wave generation in backend/synth.py."""

    def test_sine_wave_shape_and_bounds(self):
        duration = 1.0
        sr = 44100
        samples = generate_sine_wave(frequency_hz=440.0, duration_sec=duration, sample_rate=sr, amplitude=0.8)

        assert isinstance(samples, np.ndarray)
        assert samples.dtype == np.float32
        assert len(samples) == int(duration * sr)
        assert np.max(samples) <= 0.81
        assert np.min(samples) >= -0.81

    def test_chord_generation(self):
        duration = 0.5
        sr = 44100
        # C-Major: C4 (261.63 Hz), E4 (329.63 Hz), G4 (392.00 Hz)
        c_major = [261.63, 329.63, 392.00]
        chord = generate_chord(frequencies_hz=c_major, duration_sec=duration, sample_rate=sr)

        assert len(chord) == int(duration * sr)
        assert np.max(chord) <= 1.0
        assert np.min(chord) >= -1.0

    def test_to_wav_bytes_mono_and_stereo(self):
        audio = generate_sine_wave(440.0, duration_sec=0.5, sample_rate=44100)
        
        # Mono WAV
        wav_mono = to_wav_bytes(audio, sample_rate=44100, num_channels=1)
        assert wav_mono.startswith(b"RIFF")
        assert b"WAVE" in wav_mono[:12]

        # Stereo WAV
        wav_stereo = to_wav_bytes(audio, sample_rate=44100, num_channels=2)
        assert wav_stereo.startswith(b"RIFF")
        assert len(wav_stereo) > len(wav_mono)


class TestAudioParsing:
    """Tests for WAV parsing and validation in backend/audio.py."""

    def test_parse_valid_mono_wav(self):
        audio = generate_sine_wave(440.0, duration_sec=1.0, sample_rate=44100)
        wav_bytes = to_wav_bytes(audio, sample_rate=44100, num_channels=1)

        data = parse_wav_bytes(wav_bytes)
        assert data.sample_rate == 44100
        assert data.channels == 1
        assert data.duration_sec == 1.0
        assert data.num_samples == 44100
        assert data.samples.ndim == 1

    def test_parse_and_downmix_stereo_wav(self):
        audio = generate_sine_wave(440.0, duration_sec=1.0, sample_rate=44100)
        wav_bytes = to_wav_bytes(audio, sample_rate=44100, num_channels=2)

        data = parse_wav_bytes(wav_bytes)
        assert data.sample_rate == 44100
        assert data.channels == 2
        # Downmixed output must be 1D Mono
        assert data.samples.ndim == 1
        assert data.num_samples == 44100

    def test_reject_empty_payload(self):
        with pytest.raises(AudioValidationError, match="payload is empty"):
            parse_wav_bytes(b"")

    def test_reject_corrupt_data(self):
        with pytest.raises(AudioValidationError, match="Invalid or corrupted"):
            parse_wav_bytes(b"THIS_IS_NOT_A_VALID_WAV_FILE")

    def test_reject_audio_too_short(self):
        # 0.05 seconds is below MIN_DURATION_SEC (0.2s)
        audio = generate_sine_wave(440.0, duration_sec=0.05, sample_rate=44100)
        wav_bytes = to_wav_bytes(audio, sample_rate=44100, num_channels=1)

        with pytest.raises(AudioValidationError, match="too short"):
            parse_wav_bytes(wav_bytes)

    def test_reject_unsupported_sample_rate(self):
        # 11025 Hz is not in ALLOWED_SAMPLE_RATES
        audio = generate_sine_wave(440.0, duration_sec=0.5, sample_rate=11025)
        wav_bytes = to_wav_bytes(audio, sample_rate=11025, num_channels=1)

        with pytest.raises(AudioValidationError, match="Unsupported sample rate"):
            parse_wav_bytes(wav_bytes)


class TestAnalyzeEndpoint:
    """Tests for POST /api/analyze endpoint."""

    def test_analyze_multipart_upload_success(self):
        audio = generate_sine_wave(440.0, duration_sec=1.5, sample_rate=44100)
        wav_bytes = to_wav_bytes(audio, sample_rate=44100)

        response = client.post(
            "/api/analyze",
            files={"file": ("test.wav", wav_bytes, "audio/wav")},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["sample_rate"] == 44100
        assert data["duration_sec"] == 1.5
        assert data["num_samples"] == 66150

    def test_analyze_raw_binary_body_success(self):
        audio = generate_sine_wave(440.0, duration_sec=0.8, sample_rate=44100)
        wav_bytes = to_wav_bytes(audio, sample_rate=44100)

        response = client.post(
            "/api/analyze",
            content=wav_bytes,
            headers={"Content-Type": "audio/wav"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["sample_rate"] == 44100
        assert data["duration_sec"] == 0.8

    def test_analyze_empty_request_returns_400(self):
        response = client.post("/api/analyze", content=b"")
        assert response.status_code == 400
        assert "No audio data received" in response.json()["detail"]

    def test_analyze_corrupted_audio_returns_400(self):
        response = client.post(
            "/api/analyze",
            content=b"CORRUPTED_BYTES",
            headers={"Content-Type": "audio/wav"},
        )
        assert response.status_code == 400
        assert "Invalid or corrupted WAV" in response.json()["detail"]

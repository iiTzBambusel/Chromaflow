"""End-to-end integration tests for unified analysis and ring-buffered streaming API."""

from fastapi.testclient import TestClient
import numpy as np
import pytest

from backend.dsp import AudioAnalysisError, analyze_audio_samples
from backend.main import app, buffer_manager
from backend.synth import generate_chord, generate_click_track, to_wav_bytes

client = TestClient(app)

A_MINOR_FREQS = [220.00, 261.63, 329.63]
C_MAJOR_FREQS = [261.63, 329.63, 392.00]


@pytest.fixture(autouse=True)
def _reset_session_buffers():
    """Ensures an isolated, clean buffer_manager state around every test."""
    buffer_manager.clear_all()
    yield
    buffer_manager.clear_all()


def _make_track(
    frequencies: list[float],
    bpm: float,
    duration_sec: float,
    sample_rate: int = 44100,
) -> np.ndarray:
    """Generates a polyphonic chord mixed with a percussive click track."""
    chord = generate_chord(
        frequencies_hz=frequencies,
        duration_sec=duration_sec,
        sample_rate=sample_rate,
        amplitude=0.6,
    )
    clicks = generate_click_track(
        bpm=bpm,
        duration_sec=duration_sec,
        sample_rate=sample_rate,
        amplitude=0.35,
    )
    return np.clip(chord + clicks, -1.0, 1.0).astype(np.float32)


class TestUnifiedAnalyzerUnit:
    """Unit tests for the combined DSP facade in backend/dsp/analyzer.py."""

    def test_analyze_full_window_ok(self):
        samples = _make_track(A_MINOR_FREQS, bpm=128.0, duration_sec=5.0)
        result = analyze_audio_samples(samples, sample_rate=44100)

        assert result.status == "ok"
        assert result.key == "A Minor"
        assert result.bpm is not None
        assert abs(result.bpm - 128.0) <= 1.5
        assert result.key_confidence >= 0.5
        assert result.bpm_confidence >= 0.5
        assert result.confidence == pytest.approx(
            0.5 * (result.key_confidence + result.bpm_confidence), abs=1e-4
        )
        assert result.duration == 5.0
        assert result.sample_rate == 44100

    def test_analyze_short_window_returns_buffering_with_key(self):
        chord = generate_chord(A_MINOR_FREQS, duration_sec=1.0, sample_rate=44100)
        result = analyze_audio_samples(chord, sample_rate=44100)

        assert result.status == "buffering"
        assert result.bpm is None
        assert result.bpm_confidence == 0.0
        assert result.key == "A Minor"
        assert result.key_confidence > 0.5
        assert result.duration == 1.0

    def test_analyze_silence_returns_silent(self):
        silence = np.zeros(44100 * 3, dtype=np.float32)
        result = analyze_audio_samples(silence, sample_rate=44100)

        assert result.status == "silent"
        assert result.bpm is None
        assert result.key is None
        assert result.confidence == 0.0
        assert result.key_confidence == 0.0
        assert result.bpm_confidence == 0.0
        assert result.duration == 3.0

    def test_analyze_rejects_invalid_inputs(self):
        with pytest.raises(AudioAnalysisError, match="empty"):
            analyze_audio_samples(np.empty(0, dtype=np.float32), sample_rate=44100)
        with pytest.raises(AudioAnalysisError, match="1D mono"):
            analyze_audio_samples(np.ones((100, 2), dtype=np.float32), sample_rate=44100)
        with pytest.raises(AudioAnalysisError, match="NumPy ndarray"):
            analyze_audio_samples([0.1, 0.2], sample_rate=44100)  # type: ignore[arg-type]
        with pytest.raises(AudioAnalysisError, match="Sample rate must be positive"):
            analyze_audio_samples(np.ones(100, dtype=np.float32), sample_rate=0)
        with pytest.raises(AudioAnalysisError, match="NaN or infinite"):
            analyze_audio_samples(np.array([0.1, np.nan], dtype=np.float32), sample_rate=44100)
        with pytest.raises(AudioAnalysisError, match="Unsupported key profile"):
            analyze_audio_samples(
                np.ones(100, dtype=np.float32),
                sample_rate=44100,
                key_profile="unknown",  # type: ignore[arg-type]
            )


class TestAnalyzeEndpointIntegration:
    """Full HTTP integration tests for POST /api/analyze and DELETE /api/sessions/{id}."""

    def test_stateless_multipart_returns_full_contract(self):
        samples = _make_track(A_MINOR_FREQS, bpm=128.0, duration_sec=5.0)
        wav_bytes = to_wav_bytes(samples, sample_rate=44100, num_channels=1)

        response = client.post(
            "/api/analyze",
            files={"file": ("clip.wav", wav_bytes, "audio/wav")},
        )
        assert response.status_code == 200
        data = response.json()

        assert set(data.keys()) == {
            "status",
            "bpm",
            "key",
            "confidence",
            "duration",
            "key_confidence",
            "bpm_confidence",
            "sample_rate",
            "session_id",
            "regime_epoch",
        }
        assert data["status"] == "ok"
        assert data["key"] == "A Minor"
        assert abs(data["bpm"] - 128.0) <= 1.5
        assert data["confidence"] >= 0.5
        assert data["duration"] == 5.0
        assert data["sample_rate"] == 44100
        assert data["session_id"] is None

    def test_stateless_raw_stereo_wav_downmix_c_major_140bpm(self):
        samples = _make_track(C_MAJOR_FREQS, bpm=140.0, duration_sec=5.0)
        wav_bytes = to_wav_bytes(samples, sample_rate=44100, num_channels=2)

        response = client.post(
            "/api/analyze",
            content=wav_bytes,
            headers={"Content-Type": "audio/wav"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["key"] == "C Major"
        assert abs(data["bpm"] - 140.0) <= 1.5
        assert data["duration"] == 5.0

    @pytest.mark.parametrize("sample_rate", [22050, 48000])
    def test_stateless_sample_rate_invariance(self, sample_rate: int):
        samples = _make_track(
            A_MINOR_FREQS, bpm=128.0, duration_sec=5.0, sample_rate=sample_rate
        )
        wav_bytes = to_wav_bytes(samples, sample_rate=sample_rate)

        response = client.post(
            "/api/analyze",
            content=wav_bytes,
            headers={"Content-Type": "audio/wav"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["key"] == "A Minor"
        assert abs(data["bpm"] - 128.0) <= 1.5
        assert data["sample_rate"] == sample_rate

    def test_streaming_session_accumulates_from_buffering_to_ok(self):
        sr = 44100
        full_track = _make_track(A_MINOR_FREQS, bpm=128.0, duration_sec=5.0, sample_rate=sr)

        responses = []
        for idx in range(5):
            chunk = full_track[idx * sr : (idx + 1) * sr]
            wav_chunk = to_wav_bytes(chunk, sample_rate=sr)
            resp = client.post(
                "/api/analyze",
                params={"session_id": "tab-1"},
                content=wav_chunk,
                headers={"Content-Type": "audio/wav"},
            )
            assert resp.status_code == 200
            responses.append(resp.json())

        assert responses[0]["status"] == "buffering"
        assert responses[0]["bpm"] is None
        assert responses[0]["duration"] == 1.0
        assert responses[0]["session_id"] == "tab-1"

        assert responses[1]["status"] == "ok"
        assert responses[1]["bpm"] is not None
        assert responses[1]["duration"] == 2.0

        final = responses[-1]
        assert final["status"] == "ok"
        assert final["key"] == "A Minor"
        assert abs(final["bpm"] - 128.0) <= 1.5
        assert final["duration"] == 5.0

    def test_sliding_window_overwrites_old_track_after_10s(self):
        sr = 44100
        first_track = _make_track(A_MINOR_FREQS, bpm=128.0, duration_sec=5.0, sample_rate=sr)
        resp_first = client.post(
            "/api/analyze",
            params={"session_id": "tab-1"},
            content=to_wav_bytes(first_track, sample_rate=sr),
            headers={"Content-Type": "audio/wav"},
        )
        assert resp_first.status_code == 200
        assert resp_first.json()["key"] == "A Minor"
        assert resp_first.json()["duration"] == 5.0

        # Stream 10s of a new track in 5x 2.0s chunks so the 10s ring buffer completely turns over
        second_track = _make_track(C_MAJOR_FREQS, bpm=140.0, duration_sec=10.0, sample_rate=sr)
        chunk_samples = 2 * sr
        last_data = None
        for idx in range(5):
            chunk = second_track[idx * chunk_samples : (idx + 1) * chunk_samples]
            resp = client.post(
                "/api/analyze",
                params={"session_id": "tab-1"},
                content=to_wav_bytes(chunk, sample_rate=sr),
                headers={"Content-Type": "audio/wav"},
            )
            assert resp.status_code == 200
            last_data = resp.json()

        assert last_data is not None
        assert last_data["status"] == "ok"
        assert last_data["duration"] == 10.0
        assert last_data["key"] == "C Major"
        assert abs(last_data["bpm"] - 140.0) <= 1.5

    def test_session_reset_query_param_and_delete_endpoint(self):
        sr = 44100
        five_sec = _make_track(A_MINOR_FREQS, bpm=128.0, duration_sec=5.0, sample_rate=sr)
        client.post(
            "/api/analyze",
            params={"session_id": "tab-1"},
            content=to_wav_bytes(five_sec, sample_rate=sr),
            headers={"Content-Type": "audio/wav"},
        )

        # Reset via query param with a 1.0s chunk
        one_sec = _make_track(C_MAJOR_FREQS, bpm=140.0, duration_sec=1.0, sample_rate=sr)
        reset_resp = client.post(
            "/api/analyze",
            params={"session_id": "tab-1", "reset": "true"},
            content=to_wav_bytes(one_sec, sample_rate=sr),
            headers={"Content-Type": "audio/wav"},
        )
        assert reset_resp.status_code == 200
        reset_data = reset_resp.json()
        assert reset_data["duration"] == 1.0
        assert reset_data["status"] == "buffering"

        # Delete active session -> 200, repeating -> 404
        del_resp = client.delete("/api/sessions/tab-1")
        assert del_resp.status_code == 200
        assert del_resp.json() == {"status": "cleared", "session_id": "tab-1"}

        del_again = client.delete("/api/sessions/tab-1")
        assert del_again.status_code == 404

        del_invalid = client.delete("/api/sessions/bad id")
        assert del_invalid.status_code == 400

    def test_silent_wav_returns_200_silent_status(self):
        sr = 44100
        silence = np.zeros(3 * sr, dtype=np.float32)
        wav_bytes = to_wav_bytes(silence, sample_rate=sr)

        response = client.post(
            "/api/analyze",
            content=wav_bytes,
            headers={"Content-Type": "audio/wav"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "silent"
        assert data["bpm"] is None
        assert data["key"] is None
        assert data["confidence"] == 0.0
        assert data["duration"] == 3.0

    def test_client_validation_errors_return_400(self):
        # Unsupported sample rate (11025 Hz)
        bad_sr = to_wav_bytes(np.ones(11025, dtype=np.float32) * 0.2, sample_rate=11025)
        r_sr = client.post(
            "/api/analyze",
            content=bad_sr,
            headers={"Content-Type": "audio/wav"},
        )
        assert r_sr.status_code == 400

        # Too short (< 0.2s)
        too_short = to_wav_bytes(
            np.ones(int(0.05 * 44100), dtype=np.float32) * 0.2, sample_rate=44100
        )
        r_short = client.post(
            "/api/analyze",
            content=too_short,
            headers={"Content-Type": "audio/wav"},
        )
        assert r_short.status_code == 400

        # Invalid session_id (empty or disallowed characters)
        valid_wav = to_wav_bytes(
            np.ones(44100, dtype=np.float32) * 0.2, sample_rate=44100
        )
        for bad_id in ("", "bad id", "bad/id"):
            r_sid = client.post(
                "/api/analyze",
                params={"session_id": bad_id},
                content=valid_wav,
                headers={"Content-Type": "audio/wav"},
            )
            assert r_sid.status_code == 400

    def test_openapi_schema_exposes_analyze_response_contract(self):
        resp = client.get("/openapi.json")
        assert resp.status_code == 200
        schemas = resp.json()["components"]["schemas"]
        assert "AnalyzeResponse" in schemas
        props = schemas["AnalyzeResponse"]["properties"]
        for field in (
            "status",
            "bpm",
            "key",
            "confidence",
            "duration",
            "key_confidence",
            "bpm_confidence",
            "sample_rate",
            "session_id",
            "regime_epoch",
        ):
            assert field in props

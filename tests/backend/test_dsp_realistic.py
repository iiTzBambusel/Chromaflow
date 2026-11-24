"""Realistic music DSP, confidence calibration, and streaming tolerance tests."""

import time

from fastapi.testclient import TestClient
import numpy as np
import pytest

from backend.dsp import analyze_audio_samples, detect_key, detect_tempo
from backend.main import app, buffer_manager
from backend.synth import (
    generate_chord_progression,
    generate_click_track,
    generate_realistic_mix,
    generate_sine_wave,
    to_wav_bytes,
)

client = TestClient(app)

# Unambiguous progressions ending/resolving on their tonic
A_MINOR_PROG = [
    [220.00, 261.63, 329.63],  # Am
    [293.66, 349.23, 440.00],  # Dm
    [164.81, 207.65, 246.94],  # E (dominant V with G# leading tone)
    [220.00, 261.63, 329.63],  # Am
]
C_MAJOR_PROG = [
    [261.63, 329.63, 392.00],  # C
    [174.61, 220.00, 261.63],  # F
    [196.00, 246.94, 293.66],  # G
    [261.63, 329.63, 392.00],  # C
]
D_MINOR_PROG = [
    [293.66, 349.23, 440.00],  # Dm
    [196.00, 233.08, 293.66],  # Gm
    [220.00, 261.63, 329.63],  # Am
    [293.66, 349.23, 440.00],  # Dm
]
G_MAJOR_PROG = [
    [196.00, 246.94, 293.66],  # G
    [261.63, 329.63, 392.00],  # C
    [293.66, 369.99, 440.00],  # D
    [196.00, 246.94, 293.66],  # G
]


@pytest.fixture(autouse=True)
def _reset_session_buffers():
    buffer_manager.clear_all()
    yield
    buffer_manager.clear_all()


class TestRealisticDspAccuracy:
    """Verifies HPSS + chroma_cqt, detuning tolerance, and adaptive tempo hop sizing."""

    @pytest.mark.parametrize(
        "expected_key, progression",
        [
            ("A Minor", A_MINOR_PROG),
            ("C Major", C_MAJOR_PROG),
            ("D Minor", D_MINOR_PROG),
            ("G Major", G_MAJOR_PROG),
        ],
    )
    def test_detect_key_realistic_mix_with_drums(self, expected_key: str, progression):
        samples = generate_realistic_mix(
            chords_hz=progression,
            bpm=128.0,
            duration_sec=8.0,
            sample_rate=22050,
            chord_duration_sec=2.0,
        )
        res = detect_key(samples, sample_rate=22050)
        assert res.key == expected_key
        assert res.confidence >= 0.65
        assert len(res.scores) == 24

    @pytest.mark.parametrize(
        "expected_key, progression, detune_cents",
        [
            ("A Minor", A_MINOR_PROG, 25.0),
            ("G Major", G_MAJOR_PROG, -25.0),
        ],
    )
    def test_detect_key_tolerates_detuned_audio(
        self, expected_key: str, progression, detune_cents: float
    ):
        samples = generate_realistic_mix(
            chords_hz=progression,
            bpm=124.0,
            duration_sec=8.0,
            sample_rate=22050,
            detune_cents=detune_cents,
        )
        res = detect_key(samples, sample_rate=22050)
        assert res.key == expected_key
        assert res.confidence >= 0.60

    @pytest.mark.parametrize("sample_rate", [22050, 44100])
    @pytest.mark.parametrize("expected_bpm", [90.0, 124.0, 128.0, 140.0])
    def test_detect_tempo_realistic_mix_various_bpms(
        self, sample_rate: int, expected_bpm: float
    ):
        samples = generate_realistic_mix(
            chords_hz=A_MINOR_PROG,
            bpm=expected_bpm,
            duration_sec=8.0,
            sample_rate=sample_rate,
        )
        res = detect_tempo(samples, sample_rate=sample_rate)
        assert abs(res.bpm - expected_bpm) <= 2.0
        assert res.confidence >= 0.60

    @pytest.mark.parametrize("sample_rate", [22050, 44100])
    def test_detect_tempo_fast_174_bpm_without_subharmonic_drop(self, sample_rate: int):
        clicks = generate_click_track(
            bpm=174.0,
            duration_sec=8.0,
            sample_rate=sample_rate,
            amplitude=0.7,
        )
        res = detect_tempo(clicks, sample_rate=sample_rate)
        assert abs(res.bpm - 174.0) <= 2.0
        assert res.confidence >= 0.60

    def test_confidence_calibration_realistic_vs_non_musical_inputs(self):
        mix = generate_realistic_mix(
            chords_hz=A_MINOR_PROG,
            bpm=128.0,
            duration_sec=8.0,
            sample_rate=22050,
        )
        mix_res = analyze_audio_samples(mix, sample_rate=22050)
        assert mix_res.status == "ok"
        assert mix_res.key_confidence >= 0.65
        assert mix_res.bpm_confidence >= 0.65
        assert mix_res.confidence >= 0.65

        rng = np.random.default_rng(123)
        white_noise = rng.normal(0.0, 0.2, 6 * 22050).astype(np.float32)
        noise_res = analyze_audio_samples(white_noise, sample_rate=22050)
        assert noise_res.bpm_confidence < 0.15
        assert noise_res.key_confidence < 0.45

        pure_sine = generate_sine_wave(440.0, duration_sec=6.0, sample_rate=22050)
        sine_res = analyze_audio_samples(pure_sine, sample_rate=22050)
        assert sine_res.bpm_confidence < 0.15


class TestStreamingToleranceAndPerformance:
    """Verifies session-smoothed API resilience and sub-dispatch-interval DSP latency."""

    def test_streaming_api_smooths_glitches_and_resets_cleanly(self):
        sr = 22050
        mix = generate_realistic_mix(
            chords_hz=A_MINOR_PROG,
            bpm=128.0,
            duration_sec=8.0,
            sample_rate=sr,
        )
        # Seed session with two clean chunks (3s + 2s)
        for chunk in (mix[: 3 * sr], mix[3 * sr : 5 * sr]):
            resp = client.post(
                "/api/analyze",
                params={"session_id": "live-stream-1"},
                content=to_wav_bytes(chunk, sample_rate=sr),
                headers={"Content-Type": "audio/wav"},
            )
            assert resp.status_code == 200

        # Inject a 1.5s noisy chord-change glitch chunk (different key, no steady drums)
        glitch = generate_chord_progression(
            [[311.13, 392.00, 466.16]],
            chord_duration_sec=1.5,
            sample_rate=sr,
            amplitude=0.7,
        )
        glitch_resp = client.post(
            "/api/analyze",
            params={"session_id": "live-stream-1"},
            content=to_wav_bytes(glitch, sample_rate=sr),
            headers={"Content-Type": "audio/wav"},
        )
        assert glitch_resp.status_code == 200
        body = glitch_resp.json()
        assert body["status"] == "ok"
        assert body["key"] == "A Minor"
        assert body["bpm"] is not None
        assert abs(body["bpm"] - 128.0) <= 2.5

        # Resetting via query parameter starts a fresh smoother & buffer
        new_mix = generate_realistic_mix(
            chords_hz=G_MAJOR_PROG,
            bpm=140.0,
            duration_sec=5.0,
            sample_rate=sr,
        )
        reset_resp = client.post(
            "/api/analyze",
            params={"session_id": "live-stream-1", "reset": "true"},
            content=to_wav_bytes(new_mix, sample_rate=sr),
            headers={"Content-Type": "audio/wav"},
        )
        assert reset_resp.status_code == 200
        reset_body = reset_resp.json()
        assert reset_body["key"] == "G Major"
        assert abs(reset_body["bpm"] - 140.0) <= 2.0

        del_resp = client.delete("/api/sessions/live-stream-1")
        assert del_resp.status_code == 200

    def test_fast_song_switch_within_eight_seconds(self):
        sr = 22050
        track1 = generate_realistic_mix(
            chords_hz=A_MINOR_PROG,
            bpm=90.0,
            duration_sec=6.0,
            sample_rate=sr,
        )
        track2 = generate_realistic_mix(
            chords_hz=G_MAJOR_PROG,
            bpm=140.0,
            duration_sec=7.5,
            sample_rate=sr,
            chord_duration_sec=1.5,
        )

        chunk_len = int(1.5 * sr)
        for offset in range(0, track1.size, chunk_len):
            resp = client.post(
                "/api/analyze",
                params={"session_id": "song-switch-1"},
                content=to_wav_bytes(track1[offset : offset + chunk_len], sample_rate=sr),
                headers={"Content-Type": "audio/wav"},
            )
            assert resp.status_code == 200

        # Stream 5 x 1.5s chunks (7.5s total) of track 2 without any manual reset
        last_body = None
        for offset in range(0, track2.size, chunk_len):
            resp = client.post(
                "/api/analyze",
                params={"session_id": "song-switch-1"},
                content=to_wav_bytes(track2[offset : offset + chunk_len], sample_rate=sr),
                headers={"Content-Type": "audio/wav"},
            )
            assert resp.status_code == 200
            last_body = resp.json()

        assert last_body is not None
        assert last_body["key"] == "G Major"
        assert last_body["bpm"] is not None
        assert abs(last_body["bpm"] - 140.0) <= 2.5

    def test_silent_chunk_flushes_stale_session_for_instant_track_restart(self):
        sr = 22050
        track1 = generate_realistic_mix(
            chords_hz=A_MINOR_PROG,
            bpm=90.0,
            duration_sec=4.0,
            sample_rate=sr,
        )
        r1 = client.post(
            "/api/analyze",
            params={"session_id": "pause-flush-1"},
            content=to_wav_bytes(track1, sample_rate=sr),
            headers={"Content-Type": "audio/wav"},
        )
        assert r1.status_code == 200
        assert r1.json()["key"] == "A Minor"

        # 1.0s pause silence flushes stale 10s ring buffer and smoother immediately
        silence = np.zeros(sr, dtype=np.float32)
        r_silent = client.post(
            "/api/analyze",
            params={"session_id": "pause-flush-1"},
            content=to_wav_bytes(silence, sample_rate=sr),
            headers={"Content-Type": "audio/wav"},
        )
        assert r_silent.status_code == 200
        assert r_silent.json()["status"] == "silent"

        # Restarting with a new track (with 0.4s leading load silence) locks immediately
        # without stale pause zeros dragging down duration or confidence
        t2_chords = generate_chord_progression(
            chords_hz=G_MAJOR_PROG,
            chord_duration_sec=0.75,
            sample_rate=sr,
            amplitude=0.55,
        )
        t2_clicks = generate_click_track(
            bpm=170.0,
            duration_sec=3.0,
            sample_rate=sr,
            amplitude=0.45,
        )
        leading_silence = np.zeros(int(0.4 * sr), dtype=np.float32)
        track2_body = np.clip(t2_chords[: t2_clicks.size] + t2_clicks, -1.0, 1.0).astype(
            np.float32
        )
        track2 = np.concatenate((leading_silence, track2_body))
        r2 = client.post(
            "/api/analyze",
            params={"session_id": "pause-flush-1"},
            content=to_wav_bytes(track2, sample_rate=sr),
            headers={"Content-Type": "audio/wav"},
        )
        assert r2.status_code == 200
        body2 = r2.json()
        assert body2["status"] == "ok"
        assert body2["key"] == "G Major"
        assert abs(body2["bpm"] - 170.0) <= 2.5
        assert body2["duration"] == pytest.approx(3.0, abs=0.05)
        assert body2["key_confidence"] >= 0.65
        assert body2["bpm_confidence"] >= 0.65
        assert body2["confidence"] >= 0.65

    def test_10s_22050hz_analysis_within_performance_budget(self):
        samples = generate_realistic_mix(
            chords_hz=A_MINOR_PROG,
            bpm=128.0,
            duration_sec=10.0,
            sample_rate=22050,
        )
        # Warm up Librosa FFT/CQT filter caches before timing steady-state latency
        analyze_audio_samples(samples[: 4 * 22050], sample_rate=22050)

        t0 = time.perf_counter()
        result = analyze_audio_samples(samples, sample_rate=22050)
        elapsed_sec = time.perf_counter() - t0

        assert result.status == "ok"
        assert result.key == "A Minor"
        assert elapsed_sec < 1.5, f"10s DSP analysis took {elapsed_sec:.3f}s (>= 1.5s budget)"

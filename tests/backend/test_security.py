"""Security regression tests for CORS, cross-origin guards, upload limits, and WAV hardening."""

import asyncio
import io
import struct
import wave

from fastapi.testclient import TestClient
import httpx
import numpy as np
import pytest

from backend import main as main_module
from backend.audio import AudioValidationError, MAX_DURATION_SEC, parse_wav_bytes
from backend.synth import generate_chord, generate_click_track, to_wav_bytes

client = TestClient(main_module.app)

VALID_EXT_ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
LOCALHOST_ORIGIN = "http://localhost:8000"


@pytest.fixture(autouse=True)
def _reset_sessions():
    """Ensures isolated session buffers around every security test."""
    main_module.buffer_manager.clear_all()
    yield
    main_module.buffer_manager.clear_all()


def _build_raw_wav(
    channels: int,
    sample_width: int,
    sample_rate: int,
    declared_frames: int,
    payload: bytes,
) -> bytes:
    """Constructs a synthetic RIFF/WAV byte stream with arbitrary header values."""
    block_align = channels * sample_width
    byte_rate = sample_rate * block_align
    data_size = declared_frames * block_align
    fmt_chunk = struct.pack(
        "<HHIIHH",
        1,  # PCM format
        channels,
        sample_rate,
        byte_rate,
        block_align,
        sample_width * 8,
    )
    body = b"WAVEfmt " + struct.pack("<I", len(fmt_chunk)) + fmt_chunk
    body += b"data" + struct.pack("<I", data_size) + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _valid_short_wav() -> bytes:
    samples = generate_chord([261.63, 329.63, 392.00], duration_sec=0.5, sample_rate=44100)
    return to_wav_bytes(samples, sample_rate=44100)


class TestCorsAndCrossOriginProtection:
    """Verifies strict CORS allowlist and active blocking of untrusted mutating Origins."""

    @pytest.mark.parametrize("origin", [VALID_EXT_ORIGIN, LOCALHOST_ORIGIN])
    def test_allows_extension_and_localhost_origins_without_credentials(self, origin: str):
        get_resp = client.get("/health", headers={"Origin": origin})
        assert get_resp.status_code == 200
        assert get_resp.headers.get("access-control-allow-origin") == origin
        assert get_resp.headers.get("access-control-allow-credentials") is None

        opt_resp = client.options(
            "/api/analyze",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert opt_resp.status_code == 200
        assert opt_resp.headers.get("access-control-allow-origin") == origin
        assert opt_resp.headers.get("access-control-allow-credentials") is None

        post_resp = client.post(
            "/api/analyze",
            content=_valid_short_wav(),
            headers={"Origin": origin, "Content-Type": "audio/wav"},
        )
        assert post_resp.status_code == 200
        assert post_resp.headers.get("access-control-allow-origin") == origin

    @pytest.mark.parametrize(
        "bad_origin",
        [
            "https://evil.example",
            "http://evil.example:8000",
            "chrome-extension://short-id",
            "chrome-extension://zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz",
            "null",
        ],
    )
    def test_blocks_untrusted_origins_and_prevents_cross_origin_csrf(self, bad_origin: str):
        # Seed an active session from a trusted extension origin
        seed = client.post(
            "/api/analyze",
            params={"session_id": "tab-1"},
            content=_valid_short_wav(),
            headers={"Origin": VALID_EXT_ORIGIN, "Content-Type": "audio/wav"},
        )
        assert seed.status_code == 200
        assert main_module.buffer_manager.active_session_count == 1

        # GET returns no Access-Control-Allow-Origin header
        get_resp = client.get("/health", headers={"Origin": bad_origin})
        assert get_resp.status_code == 200
        assert get_resp.headers.get("access-control-allow-origin") is None

        # Preflight OPTIONS is rejected with 400
        opt_resp = client.options(
            "/api/analyze",
            headers={
                "Origin": bad_origin,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert opt_resp.status_code == 400
        assert opt_resp.headers.get("access-control-allow-origin") is None

        # Direct mutating POST (simple request without preflight) and DELETE get 403
        post_resp = client.post(
            "/api/analyze",
            params={"session_id": "tab-1"},
            content=_valid_short_wav(),
            headers={"Origin": bad_origin, "Content-Type": "audio/wav"},
        )
        assert post_resp.status_code == 403
        assert post_resp.json()["detail"] == "Origin not allowed."

        del_resp = client.delete(
            "/api/sessions/tab-1",
            headers={"Origin": bad_origin},
        )
        assert del_resp.status_code == 403
        assert del_resp.json()["detail"] == "Origin not allowed."

        # Verify the active session was untouched by the blocked requests
        assert main_module.buffer_manager.active_session_count == 1
        cleanup = client.delete("/api/sessions/tab-1", headers={"Origin": VALID_EXT_ORIGIN})
        assert cleanup.status_code == 200


class TestUploadSizeLimits:
    """Verifies streaming and Content-Length enforcement returning HTTP 413 / 400."""

    def test_rejects_payload_above_real_10mib_threshold(self):
        oversized = b"\x00" * (
            main_module.MAX_UPLOAD_BYTES + main_module.MULTIPART_OVERHEAD_BYTES + 1024
        )
        resp = client.post(
            "/api/analyze",
            content=oversized,
            headers={"Origin": VALID_EXT_ORIGIN, "Content-Type": "audio/wav"},
        )
        assert resp.status_code == 413
        assert resp.headers.get("access-control-allow-origin") == VALID_EXT_ORIGIN
        assert "too large" in resp.json()["detail"].lower()

    def test_rejects_raw_and_multipart_exceeding_streaming_limit(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(main_module, "MAX_UPLOAD_BYTES", 1024)

        raw_resp = client.post(
            "/api/analyze",
            content=b"\x00" * 2048,
            headers={"Content-Type": "audio/wav"},
        )
        assert raw_resp.status_code == 413

        mp_resp = client.post(
            "/api/analyze",
            files={"file": ("big.wav", b"\x00" * 2048, "audio/wav")},
        )
        assert mp_resp.status_code == 413

    @pytest.mark.parametrize("bad_length", ["abc", "-10"])
    def test_rejects_invalid_content_length_header(self, bad_length: str):
        resp = client.post(
            "/api/analyze",
            content=b"1234",
            headers={"Content-Length": bad_length, "Content-Type": "audio/wav"},
        )
        assert resp.status_code == 400
        assert "Content-Length" in resp.json()["detail"]


class TestWavParserHardening:
    """Verifies malformed, truncated, oversized, or unsupported WAVs fail safely (400)."""

    def test_rejects_header_declaring_frames_with_empty_data(self):
        wav = _build_raw_wav(
            channels=2,
            sample_width=2,
            sample_rate=44100,
            declared_frames=44100 * 5,
            payload=b"",
        )
        with pytest.raises(AudioValidationError, match="no sample data"):
            parse_wav_bytes(wav)

        resp = client.post(
            "/api/analyze", content=wav, headers={"Content-Type": "audio/wav"}
        )
        assert resp.status_code == 400

    def test_rejects_truncated_mono_wav_with_odd_byte_length(self):
        # 16-bit mono needs multiples of 2 bytes; 44100 frames declared, odd byte count provided
        wav = _build_raw_wav(
            channels=1,
            sample_width=2,
            sample_rate=44100,
            declared_frames=44100,
            payload=b"\x01\x02" * 22050 + b"\x03",
        )
        with pytest.raises(AudioValidationError, match="misaligned"):
            parse_wav_bytes(wav)

        resp = client.post(
            "/api/analyze", content=wav, headers={"Content-Type": "audio/wav"}
        )
        assert resp.status_code == 400

    def test_rejects_truncated_stereo_wav_mid_frame(self):
        # 16-bit stereo frame is 4 bytes; odd number of samples (e.g. 5 bytes or 2 bytes) fails
        wav = _build_raw_wav(
            channels=2,
            sample_width=2,
            sample_rate=44100,
            declared_frames=22050,
            payload=b"\x01\x02" * 22051,  # 44102 bytes -> not divisible by 4
        )
        with pytest.raises(AudioValidationError, match="misaligned"):
            parse_wav_bytes(wav)

        resp = client.post(
            "/api/analyze", content=wav, headers={"Content-Type": "audio/wav"}
        )
        assert resp.status_code == 400

    def test_rejects_duration_over_max_before_reading_frames(self):
        over_limit_frames = int((MAX_DURATION_SEC + 1.0) * 44100)
        wav = _build_raw_wav(
            channels=1,
            sample_width=2,
            sample_rate=44100,
            declared_frames=over_limit_frames,
            payload=b"",
        )
        with pytest.raises(AudioValidationError, match="too long"):
            parse_wav_bytes(wav)

        resp = client.post(
            "/api/analyze", content=wav, headers={"Content-Type": "audio/wav"}
        )
        assert resp.status_code == 400

    def test_rejects_unsupported_24bit_sample_width(self):
        wav = _build_raw_wav(
            channels=1,
            sample_width=3,
            sample_rate=44100,
            declared_frames=44100,
            payload=b"\x00" * (44100 * 3),
        )
        with pytest.raises(AudioValidationError, match="Unsupported sample width"):
            parse_wav_bytes(wav)

        resp = client.post(
            "/api/analyze", content=wav, headers={"Content-Type": "audio/wav"}
        )
        assert resp.status_code == 400

    def test_rejects_eof_truncated_riff_header(self):
        truncated = b"RIFF\x24\x00\x00\x00WAVEfmt "
        with pytest.raises(AudioValidationError, match="Invalid or corrupted"):
            parse_wav_bytes(truncated)

        resp = client.post(
            "/api/analyze", content=truncated, headers={"Content-Type": "audio/wav"}
        )
        assert resp.status_code == 400

    def test_rejects_aligned_but_truncated_frame_count(self):
        # Header promises 44100 frames (1.0s), payload stops cleanly after 22050 frames
        wav = _build_raw_wav(
            channels=1,
            sample_width=2,
            sample_rate=44100,
            declared_frames=44100,
            payload=b"\x01\x02" * 22050,
        )
        with pytest.raises(AudioValidationError, match="truncated"):
            parse_wav_bytes(wav)

        resp = client.post(
            "/api/analyze", content=wav, headers={"Content-Type": "audio/wav"}
        )
        assert resp.status_code == 400


class TestSecurityHeadersAndConcurrency:
    """Verifies HTTP security headers across status codes and concurrent requests."""

    def test_security_headers_present_on_200_400_403_413(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        r200 = client.get("/health")
        r400 = client.post("/api/analyze", content=b"not-wav")
        r403 = client.post(
            "/api/analyze",
            content=_valid_short_wav(),
            headers={"Origin": "https://evil.example"},
        )
        monkeypatch.setattr(main_module, "MAX_UPLOAD_BYTES", 64)
        r413 = client.post("/api/analyze", content=_valid_short_wav())

        for resp, expected_code in ((r200, 200), (r400, 400), (r403, 403), (r413, 413)):
            assert resp.status_code == expected_code
            assert resp.headers.get("x-content-type-options") == "nosniff"
            assert resp.headers.get("cache-control") == "no-store"
            assert resp.headers.get("referrer-policy") == "no-referrer"
            assert resp.headers.get("x-frame-options") == "DENY"

    def test_concurrent_analyses_succeed_under_semaphore(self):
        sr = 44100
        chord = generate_chord([220.0, 261.63, 329.63], duration_sec=3.0, sample_rate=sr, amplitude=0.6)
        clicks = generate_click_track(bpm=128.0, duration_sec=3.0, sample_rate=sr, amplitude=0.35)
        wav_bytes = to_wav_bytes(np.clip(chord + clicks, -1.0, 1.0).astype(np.float32), sample_rate=sr)

        async def _run_batch():
            transport = httpx.ASGITransport(app=main_module.app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as ac:
                tasks = [
                    ac.post(
                        "/api/analyze",
                        content=wav_bytes,
                        headers={
                            "Origin": VALID_EXT_ORIGIN,
                            "Content-Type": "audio/wav",
                        },
                    )
                    for _ in range(6)
                ]
                return await asyncio.gather(*tasks)

        responses = asyncio.run(_run_batch())
        assert len(responses) == 6
        for resp in responses:
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "ok"
            assert data["key"] == "A Minor"
            assert abs(data["bpm"] - 128.0) <= 1.5


class TestExtensionPinningDocsToggleAndPathTraversal:
    """Verifies extension ID pinning, docs toggle, and LFI/path traversal protections."""

    def test_extension_id_pinning_fail_closed_and_restricts_origins(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        pinned_id = "afbcojemegfjjggipgkhnffknadbmmgf"
        other_id = "abcdefghijklmnopabcdefghijklmnop"
        pinned_origin = f"chrome-extension://{pinned_id}"
        other_origin = f"chrome-extension://{other_id}"

        monkeypatch.setenv("CHROMAFLOW_ALLOWED_EXTENSION_IDS", pinned_id)
        pinned_app = main_module.create_app()
        pinned_client = TestClient(pinned_app)

        ok_resp = pinned_client.post(
            "/api/analyze",
            content=_valid_short_wav(),
            headers={"Origin": pinned_origin, "Content-Type": "audio/wav"},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.headers.get("access-control-allow-origin") == pinned_origin

        blocked_get = pinned_client.get("/health", headers={"Origin": other_origin})
        assert blocked_get.status_code == 200
        assert blocked_get.headers.get("access-control-allow-origin") is None

        blocked_post = pinned_client.post(
            "/api/analyze",
            content=_valid_short_wav(),
            headers={"Origin": other_origin, "Content-Type": "audio/wav"},
        )
        assert blocked_post.status_code == 403
        assert blocked_post.json()["detail"] == "Origin not allowed."

        for bad_ids in ("not-valid", "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz", f"{pinned_id},bad"):
            monkeypatch.setenv("CHROMAFLOW_ALLOWED_EXTENSION_IDS", bad_ids)
            with pytest.raises(ValueError, match="Invalid Chromium extension ID"):
                main_module.create_app()

    def test_docs_disabled_when_reload_false_unless_explicitly_enabled(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.delenv("CHROMAFLOW_ENABLE_DOCS", raising=False)
        monkeypatch.setenv("CHROMAFLOW_RELOAD", "false")
        prod_client = TestClient(main_module.create_app())

        for path in ("/docs", "/redoc", "/openapi.json"):
            resp = prod_client.get(path)
            assert resp.status_code == 404

        monkeypatch.setenv("CHROMAFLOW_ENABLE_DOCS", "true")
        explicit_client = TestClient(main_module.create_app())
        assert explicit_client.get("/openapi.json").status_code == 200

    @pytest.mark.parametrize(
        "traversal_path",
        [
            "/api/cover/../../etc/passwd",
            "/api/cover/..%2f..%2fetc%2fpasswd",
            "/api/cover/%2e%2e%2fREADME.md",
            "/api/cover/..%5c..%5cwindows%5cwin.ini",
        ],
    )
    def test_cover_endpoint_rejects_path_traversal_and_lfi(self, traversal_path: str):
        resp = client.get(traversal_path)
        assert resp.status_code in (400, 404)
        body_lower = resp.text.lower()
        assert "root:" not in body_lower
        assert "chromaflow" not in body_lower or resp.status_code in (400, 404)

    @pytest.mark.parametrize("bad_session", ["../../etc/passwd", "../README.md", "a/b/c"])
    def test_session_endpoints_reject_path_traversal(self, bad_session: str):
        post_resp = client.post(
            "/api/analyze",
            params={"session_id": bad_session},
            content=_valid_short_wav(),
            headers={"Origin": VALID_EXT_ORIGIN, "Content-Type": "audio/wav"},
        )
        assert post_resp.status_code == 400

        del_resp = client.delete(
            f"/api/sessions/{bad_session}",
            headers={"Origin": VALID_EXT_ORIGIN},
        )
        assert del_resp.status_code in (400, 404)

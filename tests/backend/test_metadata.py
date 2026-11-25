"""Offline unit and integration tests for track recognition, title parsing, and cover proxy."""

import asyncio
import json

from fastapi.testclient import TestClient
import httpx
import numpy as np
import pytest

from backend import main as main_module
from backend.metadata import (
    CoverProxyCache,
    CoverProxyError,
    ItunesCatalogProvider,
    ShazamProvider,
    TrackMatch,
    TrackRecognitionService,
    detect_image_mime,
    parse_tab_title,
    validate_cover_url,
)
from backend.synth import generate_chord, to_wav_bytes

client = TestClient(main_module.app)

VALID_EXT_ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
SAMPLE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
SAMPLE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
SAMPLE_WEBP = b"RIFF\x10\x00\x00\x00WEBP" + b"\x00" * 32


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture(autouse=True)
def _reset_backend_state():
    main_module.buffer_manager.clear_all()
    main_module.track_service.clear_all()
    main_module.cover_proxy_cache.clear()
    yield
    main_module.buffer_manager.clear_all()
    main_module.track_service.clear_all()
    main_module.cover_proxy_cache.clear()


class TestTitleParser:
    """Verifies platform-suffix stripping, noise cleanup, and generic-tab filtering."""

    def test_parses_youtube_and_soundcloud_titles(self):
        yt = parse_tab_title("(2) ▶ Peggy Gou - (It Goes Like) Nanana (Official Video) - YouTube")
        assert yt.artist == "Peggy Gou"
        assert yt.title == "(It Goes Like) Nanana"
        assert yt.query == "Peggy Gou (It Goes Like) Nanana"

        sc = parse_tab_title("Midnight City by M83 | SoundCloud")
        assert sc.title == "Midnight City"
        assert sc.artist == "M83"
        assert sc.query == "M83 Midnight City"

        sp = parse_tab_title("Daft Punk – Around the World [4K] • Spotify")
        assert sp.artist == "Daft Punk"
        assert sp.title == "Around the World"

    def test_rejects_generic_browser_titles(self):
        for generic in ("", "New Tab", "YouTube", "SoundCloud", "Spotify", "ab"):
            parsed = parse_tab_title(generic)
            assert parsed.query is None


class TestProviders:
    """Verifies ShazamProvider and ItunesCatalogProvider with offline mocks."""

    def test_shazam_provider_extracts_fields_and_handles_errors(self):
        async def _run():
            async def _fake_ok(_wav: bytes) -> dict:
                return {
                    "track": {
                        "title": "One More Time",
                        "subtitle": "Daft Punk",
                        "genres": {"primary": "Electronic"},
                        "images": {
                            "coverarthq": "https://is1-ssl.mzstatic.com/image/thumb/300x300bb.jpg"
                        },
                    }
                }

            samples = generate_chord([220.0, 261.63, 329.63], duration_sec=5.0, sample_rate=22050)
            ok_provider = ShazamProvider(recognize_fn=_fake_ok)
            match = await ok_provider.recognize(samples, 22050)
            assert match == TrackMatch(
                title="One More Time",
                artist="Daft Punk",
                genre="Electronic",
                cover_url="https://is1-ssl.mzstatic.com/image/thumb/300x300bb.jpg",
                source="fingerprint",
            )

            async def _fake_empty(_wav: bytes) -> dict:
                return {"matches": []}

            assert await ShazamProvider(recognize_fn=_fake_empty).recognize(samples, 22050) is None

            async def _fake_boom(_wav: bytes) -> dict:
                raise RuntimeError("network error")

            assert await ShazamProvider(recognize_fn=_fake_boom).recognize(samples, 22050) is None

            async def _fake_hq(_wav: bytes) -> dict:
                return {
                    "track": {
                        "title": "High Res Song",
                        "subtitle": "Artist",
                        "images": {
                            "coverart": "https://is1-ssl.mzstatic.com/image/thumb/1400x1400cc.jpg",
                            "coverarthq": "https://is1-ssl.mzstatic.com/image/thumb/3000x3000cc.jpg",
                        },
                    }
                }

            hq_match = await ShazamProvider(recognize_fn=_fake_hq).recognize(samples, 22050)
            assert hq_match is not None
            assert hq_match.cover_url == "https://is1-ssl.mzstatic.com/image/thumb/400x400cc.jpg"

        asyncio.run(_run())

    def test_itunes_provider_lookup_false_positive_guard_and_enrichment(self):
        async def _run():
            def _handler(request: httpx.Request) -> httpx.Response:
                term = (request.url.params.get("term") or "").lower()
                if "peggy gou" in term:
                    return httpx.Response(
                        200,
                        json={
                            "results": [
                                {
                                    "trackName": "(It Goes Like) Nanana",
                                    "artistName": "Peggy Gou",
                                    "primaryGenreName": "House",
                                    "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
                                }
                            ]
                        },
                    )
                # Unrelated result returned for vlog query -> must be rejected by false-positive guard
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "trackName": "Random Love Song",
                                "artistName": "Someone Else",
                                "primaryGenreName": "Pop",
                                "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
                            }
                        ]
                    },
                )

            provider = ItunesCatalogProvider(transport=httpx.MockTransport(_handler))

            hit = await provider.lookup_by_tab_title(
                "Peggy Gou - (It Goes Like) Nanana (Official Audio) - YouTube"
            )
            assert hit is not None
            assert hit.title == "(It Goes Like) Nanana"
            assert hit.artist == "Peggy Gou"
            assert hit.genre == "House"
            assert hit.cover_url == "https://is1-ssl.mzstatic.com/image/thumb/300x300bb.jpg"
            assert hit.source == "tab_title"

            # Non-music YouTube vlog title must NOT match an unrelated song
            vlog_hit = await provider.lookup_by_tab_title("Mein Wochenend-Vlog #12 - YouTube")
            assert vlog_hit is None

            # Multi-artist / feat. YouTube title still matches cleanly
            feat_hit = await provider.lookup_by_tab_title(
                "Peggy Gou (feat. Lenny Kravitz) - (It Goes Like) Nanana - YouTube"
            )
            assert feat_hit is not None
            assert feat_hit.title == "(It Goes Like) Nanana"

            # Enrich partial Shazam match missing genre & cover
            enriched = await provider.enrich_match(
                TrackMatch(title="(It Goes Like) Nanana", artist="Peggy Gou", source="fingerprint")
            )
            assert enriched.genre == "House"
            assert enriched.cover_url == "https://is1-ssl.mzstatic.com/image/thumb/300x300bb.jpg"
            assert enriched.source == "fingerprint"

        asyncio.run(_run())


class TestCoverProxySecurity:
    """Verifies SSRF protections, allowlist, magic bytes, and size limits on CoverProxyCache."""

    def test_validate_cover_url_allowlist_and_ssrf_blocks(self):
        assert (
            validate_cover_url("https://is1-ssl.mzstatic.com/image/thumb/cover.jpg")
            == "https://is1-ssl.mzstatic.com/image/thumb/cover.jpg"
        )
        assert (
            validate_cover_url("https://cdn.shazam.com/cover.png")
            == "https://cdn.shazam.com/cover.png"
        )
        assert (
            validate_cover_url("https://cdn-images.shazam.com/art.jpg")
            == "https://cdn-images.shazam.com/art.jpg"
        )

        for unsafe in (
            "http://is1-ssl.mzstatic.com/cover.jpg",
            "https://evil.example/cover.jpg",
            "https://127.0.0.1/cover.jpg",
            "https://169.254.169.254/latest/meta-data/",
            "https://user:pass@cdn.shazam.com/cover.jpg",
            "https://cdn.shazam.com:8443/cover.jpg",
            "https://mzstatic.com/cover.jpg",
            "https://shazam.com/art.jpg",
        ):
            assert validate_cover_url(unsafe) is None

    def test_detect_image_mime_magic_bytes(self):
        assert detect_image_mime(SAMPLE_JPEG) == "image/jpeg"
        assert detect_image_mime(SAMPLE_PNG) == "image/png"
        assert detect_image_mime(SAMPLE_WEBP) == "image/webp"
        assert detect_image_mime(b"<svg></svg>") is None
        assert detect_image_mime(b"<html>bad</html>") is None

    def test_cover_proxy_fetch_caching_and_guards(self):
        async def _run():
            calls = 0

            def _handler(request: httpx.Request) -> httpx.Response:
                nonlocal calls
                calls += 1
                if "bad-mime" in str(request.url):
                    return httpx.Response(200, content=b"<svg>xss</svg>", headers={"Content-Type": "image/svg+xml"})
                if "too-big" in str(request.url):
                    return httpx.Response(200, content=b"\xff\xd8\xff" + b"\x00" * 1024, headers={"Content-Type": "image/jpeg"})
                if "evil-redirect" in str(request.url):
                    return httpx.Response(302, headers={"Location": "https://evil.example/a.jpg"})
                return httpx.Response(200, content=SAMPLE_JPEG, headers={"Content-Type": "image/jpeg"})

            cache = CoverProxyCache(max_bytes=256, transport=httpx.MockTransport(_handler))
            cid = cache.register_url("https://is1-ssl.mzstatic.com/ok.jpg")
            assert cid is not None and len(cid) == 24

            data1, mime1 = await cache.fetch_cover(cid)
            data2, mime2 = await cache.fetch_cover(cid)
            assert data1 == SAMPLE_JPEG and mime1 == "image/jpeg"
            assert data2 == SAMPLE_JPEG and mime2 == "image/jpeg"
            assert calls == 1  # Served from LRU cache on second fetch

            with pytest.raises(CoverProxyError) as bad_id:
                await cache.fetch_cover("../etc/passwd")
            assert bad_id.value.status_code == 400

            with pytest.raises(CoverProxyError) as missing_id:
                await cache.fetch_cover("0" * 24)
            assert missing_id.value.status_code == 404

            for bad_url in (
                "https://is1-ssl.mzstatic.com/bad-mime.svg",
                "https://is1-ssl.mzstatic.com/too-big.jpg",
                "https://is1-ssl.mzstatic.com/evil-redirect",
            ):
                bad_cid = cache.register_url(bad_url)
                assert bad_cid is not None
                with pytest.raises(CoverProxyError) as err:
                    await cache.fetch_cover(bad_cid)
                assert err.value.status_code == 502

        asyncio.run(_run())


class TestTrackRecognitionService:
    """Verifies quiet-intro upgrade state machine, 3-attempt cap, and regime invalidation."""

    def test_provisional_tab_title_upgrades_to_fingerprint_after_quiet_intro(self):
        async def _run():
            clock = _FakeClock()
            shazam_calls = 0

            async def _shazam_fn(_wav: bytes) -> dict:
                nonlocal shazam_calls
                shazam_calls += 1
                if shazam_calls == 1:
                    return {"matches": []}  # Quiet intro
                return {
                    "track": {
                        "title": "Nanana",
                        "subtitle": "Peggy Gou",
                        "genres": {"primary": "House"},
                        "images": {"coverarthq": "https://cdn.shazam.com/nanana.jpg"},
                    }
                }

            def _itunes_handler(_req: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "trackName": "Nanana",
                                "artistName": "Peggy Gou",
                                "primaryGenreName": "Dance",
                                "artworkUrl100": "https://is1-ssl.mzstatic.com/100x100bb.jpg",
                            }
                        ]
                    },
                )

            svc = TrackRecognitionService(
                shazam_provider=ShazamProvider(recognize_fn=_shazam_fn),
                catalog_provider=ItunesCatalogProvider(transport=httpx.MockTransport(_itunes_handler)),
                clock=clock,
            )
            samples = generate_chord([220.0, 261.63, 329.63], duration_sec=5.0, sample_rate=22050)

            # Attempt 1: Shazam misses quiet intro -> provisional tab_title match
            res1 = await svc.identify(
                session_id="s1",
                samples=samples,
                sample_rate=22050,
                duration_sec=5.0,
                regime_epoch=0,
                tab_title="Peggy Gou - Nanana - YouTube",
            )
            assert res1.status == "matched"
            assert res1.source == "tab_title"
            assert res1.is_provisional is True
            assert res1.can_upgrade is True
            assert res1.scan_attempts == 1
            assert res1.max_scan_attempts == 3
            assert res1.next_retry_sec == 18

            # Within cooldown -> returns cooldown without burning attempt 2
            clock.advance(5.0)
            res_cd = await svc.identify(
                session_id="s1",
                samples=samples,
                sample_rate=22050,
                duration_sec=5.0,
                regime_epoch=0,
                tab_title="Peggy Gou - Nanana - YouTube",
            )
            assert res_cd.status == "cooldown"
            assert res_cd.scan_attempts == 1
            assert shazam_calls == 1

            # After 18s cooldown: Shazam hits -> upgrades seamlessly to locked fingerprint
            clock.advance(14.0)
            res2 = await svc.identify(
                session_id="s1",
                samples=samples,
                sample_rate=22050,
                duration_sec=5.0,
                regime_epoch=0,
                tab_title="Peggy Gou - Nanana - YouTube",
            )
            assert res2.status == "matched"
            assert res2.source == "fingerprint"
            assert res2.is_provisional is False
            assert res2.can_upgrade is False
            assert res2.genre == "House"
            assert res2.cover_url is not None and res2.cover_url.startswith("/api/cover/")

            # Regime switch within 15s debounce window does NOT wipe lock or spam Shazam
            clock.advance(5.0)
            res_debounced = await svc.identify(
                session_id="s1",
                samples=samples,
                sample_rate=22050,
                duration_sec=5.0,
                regime_epoch=1,
                tab_title="Peggy Gou - Nanana - YouTube",
            )
            assert res_debounced.cached is True
            assert res_debounced.status == "matched"
            assert shazam_calls == 2

            # After >= 15s debounce window, a new regime switch triggers a fresh scan
            clock.advance(11.0)
            res3 = await svc.identify(
                session_id="s1",
                samples=samples,
                sample_rate=22050,
                duration_sec=5.0,
                regime_epoch=2,
                tab_title="Peggy Gou - Nanana - YouTube",
            )
            assert res3.cached is False
            assert shazam_calls == 3

        asyncio.run(_run())

    def test_stops_automatic_attempts_after_three_misses_until_force_rescan(self):
        async def _run():
            clock = _FakeClock()
            shazam_calls = 0

            async def _shazam_miss(_wav: bytes) -> dict:
                nonlocal shazam_calls
                shazam_calls += 1
                return {"matches": []}

            def _itunes_empty(_req: httpx.Request) -> httpx.Response:
                return httpx.Response(200, json={"results": []})

            svc = TrackRecognitionService(
                shazam_provider=ShazamProvider(recognize_fn=_shazam_miss),
                catalog_provider=ItunesCatalogProvider(transport=httpx.MockTransport(_itunes_empty)),
                clock=clock,
            )
            samples = generate_chord([220.0, 261.63, 329.63], duration_sec=5.0, sample_rate=22050)

            for expected_attempt in (1, 2, 3):
                res = await svc.identify(
                    session_id="s2",
                    samples=samples,
                    sample_rate=22050,
                    duration_sec=5.0,
                    regime_epoch=0,
                    tab_title="Mein Wochenend-Vlog #12 - YouTube",
                )
                assert res.status == "unmatched"
                assert res.scan_attempts == expected_attempt
                assert res.can_upgrade is (expected_attempt < 3)
                clock.advance(13.0)

            # 4th automatic call does NOT hit Shazam again
            res_capped = await svc.identify(
                session_id="s2",
                samples=samples,
                sample_rate=22050,
                duration_sec=5.0,
                regime_epoch=0,
                tab_title="Mein Wochenend-Vlog #12 - YouTube",
            )
            assert res_capped.cached is True
            assert res_capped.can_upgrade is False
            assert shazam_calls == 3

            # Manual force=True resets attempts and scans again
            res_force = await svc.identify(
                session_id="s2",
                samples=samples,
                sample_rate=22050,
                duration_sec=5.0,
                regime_epoch=0,
                tab_title="Mein Wochenend-Vlog #12 - YouTube",
                force=True,
            )
            assert res_force.cached is False
            assert res_force.scan_attempts == 1
            assert shazam_calls == 4

        asyncio.run(_run())

    def test_near_silence_is_skipped_while_quiet_music_runs_shazam(self):
        async def _run():
            shazam_calls = 0

            async def _shazam_ok(_wav: bytes) -> dict:
                nonlocal shazam_calls
                shazam_calls += 1
                return {
                    "track": {
                        "title": "Quiet Intro Song",
                        "subtitle": "Artist",
                    }
                }

            svc = TrackRecognitionService(
                shazam_provider=ShazamProvider(recognize_fn=_shazam_ok),
            )
            sr = 22050
            t = np.linspace(0.0, 5.0, sr * 5, endpoint=False, dtype=np.float32)

            # ~0.0018 RMS (-55 dBFS): below MIN_IDENTIFY_RMS (0.004) -> must stay buffering
            near_silent = (0.0025 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
            res_silent = await svc.identify(
                session_id="s-quiet",
                samples=near_silent,
                sample_rate=sr,
                duration_sec=5.0,
                regime_epoch=0,
            )
            assert res_silent.status == "buffering"
            assert shazam_calls == 0

            # ~0.0085 RMS (-41 dBFS): quiet audible music -> proceeds to Shazam
            quiet_music = (0.012 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
            res_music = await svc.identify(
                session_id="s-quiet",
                samples=quiet_music,
                sample_rate=sr,
                duration_sec=5.0,
                regime_epoch=0,
            )
            assert res_music.status == "matched"
            assert res_music.title == "Quiet Intro Song"
            assert shazam_calls == 1

        asyncio.run(_run())

    def test_rejected_shazam_cover_host_falls_back_to_itunes_cover(self):
        async def _run():
            async def _shazam_bad_cover(_wav: bytes) -> dict:
                return {
                    "track": {
                        "title": "Nanana",
                        "subtitle": "Peggy Gou",
                        "genres": {"primary": "House"},
                        "images": {"coverart": "https://untrusted.example/art.jpg"},
                    }
                }

            def _itunes_handler(_req: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "trackName": "Nanana",
                                "artistName": "Peggy Gou",
                                "primaryGenreName": "House",
                                "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
                            }
                        ]
                    },
                )

            svc = TrackRecognitionService(
                shazam_provider=ShazamProvider(recognize_fn=_shazam_bad_cover),
                catalog_provider=ItunesCatalogProvider(
                    transport=httpx.MockTransport(_itunes_handler)
                ),
            )
            samples = generate_chord([220.0, 261.63, 329.63], duration_sec=5.0, sample_rate=22050)
            res = await svc.identify(
                session_id="s-cover-fallback",
                samples=samples,
                sample_rate=22050,
                duration_sec=5.0,
                regime_epoch=0,
            )
            assert res.status == "matched"
            assert res.cover_url is not None and res.cover_url.startswith("/api/cover/")

        asyncio.run(_run())


class TestIdentifyAndCoverEndpoints:
    """FastAPI HTTP integration and security tests for /api/identify and /api/cover/{cover_id}."""

    def test_identify_and_cover_proxy_end_to_end(self, monkeypatch: pytest.MonkeyPatch):
        async def _fake_shazam(_wav: bytes) -> dict:
            return {
                "track": {
                    "title": "Breathe",
                    "subtitle": "The Prodigy",
                    "genres": {"primary": "Electronic"},
                    "images": {"coverarthq": "https://cdn.shazam.com/breathe.png"},
                }
            }

        def _fake_cover_transport(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=SAMPLE_PNG, headers={"Content-Type": "image/png"})

        test_cache = CoverProxyCache(transport=httpx.MockTransport(_fake_cover_transport))
        test_svc = TrackRecognitionService(
            shazam_provider=ShazamProvider(recognize_fn=_fake_shazam),
            cover_cache=test_cache,
        )
        monkeypatch.setattr(main_module, "cover_proxy_cache", test_cache)
        monkeypatch.setattr(main_module, "track_service", test_svc)

        # Seed 5s ring buffer via /api/analyze
        samples = generate_chord([220.0, 261.63, 329.63], duration_sec=5.0, sample_rate=22050)
        wav_bytes = to_wav_bytes(samples, sample_rate=22050)
        analyze_resp = client.post(
            "/api/analyze",
            params={"session_id": "tab-41"},
            content=wav_bytes,
            headers={"Origin": VALID_EXT_ORIGIN, "Content-Type": "audio/wav"},
        )
        assert analyze_resp.status_code == 200
        assert analyze_resp.json()["regime_epoch"] == 0

        # Identify track via /api/identify
        id_resp = client.post(
            "/api/identify",
            json={"session_id": "tab-41", "tab_title": "The Prodigy - Breathe - YouTube"},
            headers={"Origin": VALID_EXT_ORIGIN},
        )
        assert id_resp.status_code == 200
        assert id_resp.headers.get("x-content-type-options") == "nosniff"
        assert id_resp.headers.get("cache-control") == "no-store"
        body = id_resp.json()
        assert body["status"] == "matched"
        assert body["title"] == "Breathe"
        assert body["artist"] == "The Prodigy"
        assert body["genre"] == "Electronic"
        assert body["cover_url"].startswith("/api/cover/")

        # Fetch cover from local proxy
        cover_resp = client.get(body["cover_url"], headers={"Origin": VALID_EXT_ORIGIN})
        assert cover_resp.status_code == 200
        assert cover_resp.headers.get("content-type") == "image/png"
        assert cover_resp.content == SAMPLE_PNG

        # Cross-origin guard blocks untrusted POST /api/identify
        evil_resp = client.post(
            "/api/identify",
            json={"session_id": "tab-41"},
            headers={"Origin": "https://evil.example"},
        )
        assert evil_resp.status_code == 403

        # Delete session cleans up both buffer and track state
        del_resp = client.delete("/api/sessions/tab-41", headers={"Origin": VALID_EXT_ORIGIN})
        assert del_resp.status_code == 200

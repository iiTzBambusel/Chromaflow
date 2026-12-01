"""Unit, SQLite-import, security, and FastAPI integration tests for Etappe 4.2 matching."""

import os
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.matching import (
    ALLOWED_PLATFORM_HOSTS,
    CAMELOT_BY_KEY,
    KEY_BY_CAMELOT,
    SEED_CATALOG_PATH,
    TrackCatalogRepository,
    TrackMatchingEngine,
    build_platform_links,
    get_compatible_camelots,
    get_core_camelot_list,
    key_to_camelot,
    normalize_key_name,
    pitch_mode_to_key,
    score_bpm_closeness,
    score_genre_similarity,
    validate_platform_url,
)
from scripts.import_tracks_db import build_sqlite_from_csv

REPO_ROOT = Path(__file__).resolve().parents[2]
VALID_EXT_ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
EVIL_ORIGIN = "https://evil.example"


class TestCamelotMapping:
    def test_all_24_keys_mapped_bijectively(self) -> None:
        assert len(CAMELOT_BY_KEY) == 24
        assert len(KEY_BY_CAMELOT) == 24
        for key_name, code in CAMELOT_BY_KEY.items():
            assert KEY_BY_CAMELOT[code] == key_name
            info = key_to_camelot(key_name)
            assert info is not None
            assert info.code == code
            assert info.key == key_name

    def test_enharmonic_and_camelot_code_normalization(self) -> None:
        assert normalize_key_name("Ab Minor") == "G# Minor"
        assert normalize_key_name("Bb Major") == "A# Major"
        assert normalize_key_name("Db Minor") == "C# Minor"
        assert normalize_key_name("8A") == "A Minor"
        assert normalize_key_name("12b") == "E Major"
        assert normalize_key_name("not-a-key") is None

    def test_pitch_mode_conversion_covers_all_24_combinations(self) -> None:
        seen_keys = set()
        for pc in range(12):
            for mode in (0, 1):
                key_name = pitch_mode_to_key(pc, mode)
                assert key_name is not None
                assert key_to_camelot(key_name) is not None
                seen_keys.add(key_name)
        assert len(seen_keys) == 24
        assert pitch_mode_to_key(-1, 1) is None
        assert pitch_mode_to_key(12, 0) is None
        assert pitch_mode_to_key(0, 2) is None

    def test_compatible_camelot_neighbors_wrap_at_1_and_12(self) -> None:
        assert get_core_camelot_list("A Minor") == ["7A", "8A", "9A", "8B"]
        assert get_core_camelot_list("G# Minor") == ["12A", "1A", "2A", "1B"]
        assert get_core_camelot_list("E Major") == ["11B", "12B", "1B", "12A"]

        compat = get_compatible_camelots("A Minor", include_energy_boost=True)
        assert compat == {
            "7A": "-1",
            "8A": "same",
            "9A": "+1",
            "8B": "parallel",
            "10A": "energy_boost",
        }


class TestPlatformLinksSecurity:
    def test_builds_valid_search_and_direct_spotify_links(self) -> None:
        search_links = build_platform_links("Midnight City", "M83")
        assert search_links["spotify"] == "https://open.spotify.com/search/M83%20Midnight%20City"
        assert search_links["youtube"].startswith("https://www.youtube.com/results?search_query=")
        assert search_links["soundcloud"].startswith("https://soundcloud.com/search/sounds?q=")

        direct_links = build_platform_links(
            "Midnight City",
            "M83",
            spotify_track_id="1eyzqe2QqGZUmfcPZtrIyt",
        )
        assert direct_links["spotify"] == "https://open.spotify.com/track/1eyzqe2QqGZUmfcPZtrIyt"

        # Invalid spotify_track_id must fall back safely to search URL
        fallback_links = build_platform_links(
            "Midnight City",
            "M83",
            spotify_track_id="../evil/path",
        )
        assert fallback_links["spotify"].startswith("https://open.spotify.com/search/")

    @pytest.mark.parametrize(
        "unsafe_url",
        [
            "javascript:alert(1)",
            "http://open.spotify.com/track/1eyzqe2QqGZUmfcPZtrIyt",
            "https://evil.example/search?q=test",
            "https://open.spotify.com.evil.example/track/123",
            "https://user:pass@open.spotify.com/search/test",
            "https://open.spotify.com:8443/search/test",
            "data:text/html,<script>alert(1)</script>",
            "",
        ],
    )
    def test_validate_platform_url_rejects_unsafe_inputs(self, unsafe_url: str) -> None:
        assert validate_platform_url(unsafe_url) is None

    def test_allowed_platform_hosts_exact(self) -> None:
        assert ALLOWED_PLATFORM_HOSTS == frozenset(
            {"open.spotify.com", "www.youtube.com", "soundcloud.com"}
        )


class TestScoringAndSeedCatalog:
    def test_seed_catalog_covers_all_24_camelot_codes(self) -> None:
        repo = TrackCatalogRepository(db_path=None, seed_path=SEED_CATALOG_PATH)
        source, count = repo.catalog_info()
        assert source == "seed"
        assert count >= 72

        all_tracks, _, _ = repo.query_candidates(limit=500)
        covered_camelots = {track.camelot for track in all_tracks}
        assert covered_camelots == set(KEY_BY_CAMELOT.keys())

    def test_bpm_and_genre_scoring_behavior(self) -> None:
        exact = score_bpm_closeness(128.0, 128.0)
        near = score_bpm_closeness(128.0, 130.0)
        extended = score_bpm_closeness(128.0, 134.0)
        halftime = score_bpm_closeness(174.0, 87.0)
        too_far = score_bpm_closeness(128.0, 160.0)

        assert exact is not None and near is not None and extended is not None
        assert halftime is not None
        assert too_far is None
        assert exact[0] > near[0] > extended[0] > 0.2
        assert halftime[0] > 0.5

        assert score_genre_similarity("Tech House", "Tech House") == 1.0
        assert score_genre_similarity("Tech House", "Deep House") > score_genre_similarity(
            "Tech House", "Classical"
        )
        assert score_genre_similarity(None, "House") == 0.5

    def test_engine_ranking_self_exclusion_and_artist_diversity(self) -> None:
        repo = TrackCatalogRepository(db_path=None, seed_path=SEED_CATALOG_PATH)
        engine = TrackMatchingEngine(repository=repo)

        res = engine.find_matches(
            bpm=126.0,
            key="A Minor",
            genre="Tech House",
            exclude_title="Drugs From Amsterdam",
            exclude_artist="Mau P",
            limit=8,
        )
        assert res.status == "ok"
        assert res.catalog_source == "seed"
        assert res.query_camelot == "8A"
        assert res.compatible_camelots == ["7A", "8A", "9A", "8B"]
        assert len(res.matches) >= 5

        # Self-match must be excluded
        assert all(m.track.title != "Drugs From Amsterdam" for m in res.matches)

        # Every returned match must be harmonically compatible and artist-unique
        seen_artists = set()
        for item in res.matches:
            assert item.camelot_relation in {"same", "-1", "+1", "parallel", "energy_boost"}
            artist_key = item.track.artist.lower()
            assert artist_key not in seen_artists
            seen_artists.add(artist_key)
            for platform, url in item.links.items():
                assert validate_platform_url(url) == url, f"Invalid {platform} URL: {url}"

        # Scores must be descending
        scores = [m.score for m in res.matches]
        assert scores == sorted(scores, reverse=True)


class TestSqliteImportAndShuffle:
    def test_csv_to_sqlite_import_readonly_query_and_shuffle_variation(
        self, tmp_path: Path
    ) -> None:
        csv_path = tmp_path / "mini_tracks.csv"
        rows = [
            "track_id,artists,track_name,popularity,tempo,key,mode,track_genre",
            # 12 compatible tracks around 8A / 7A / 9A / 8B @ 126-130 BPM
            "1111111111111111111111,Artist Alpha,Groove One,88,128.0,9,0,tech-house",
            "2222222222222222222222,Artist Beta,Groove Two,86,127.5,9,0,tech-house",
            "3333333333333333333333,Artist Gamma,Groove Three,84,129.0,4,0,house",
            "4444444444444444444444,Artist Delta,Groove Four,82,126.5,2,0,deep-house",
            "5555555555555555555555,Artist Epsilon,Groove Five,80,128.5,0,1,house",
            "6666666666666666666666,Artist Zeta,Groove Six,78,129.5,9,0,minimal-techno",
            "7777777777777777777777,Artist Eta,Groove Seven,76,127.0,4,0,tech-house",
            "8888888888888888888888,Artist Theta,Groove Eight,74,128.2,2,0,house",
            "9999999999999999999999,Artist Iota,Groove Nine,72,126.8,9,0,deep-house",
            "aaaaaaaaaaaaaaaaaaaaaa,Artist Kappa,Groove Ten,70,130.0,0,1,electronic",
            # Duplicate of Artist Alpha with lower popularity -> must be deduplicated
            "bbbbbbbbbbbbbbbbbbbbbb,Artist Alpha,Groove One,20,128.0,9,0,tech-house",
            # Invalid tempo row -> must be skipped
            "cccccccccccccccccccccc,Artist Invalid,Broken Tempo,90,0.0,9,0,house",
            # Incompatible key (F# Major = 2B) -> must not appear for 8A query
            "dddddddddddddddddddddd,Artist Far,Wrong Key Track,95,128.0,6,1,tech-house",
        ]
        csv_path.write_text("\n".join(rows), encoding="utf-8")

        db_path = tmp_path / "tracks.db"
        rows_read, written = build_sqlite_from_csv(csv_path, db_path)
        assert rows_read == 13
        assert written == 11  # 1 duplicate + 1 invalid tempo removed

        repo = TrackCatalogRepository(db_path=db_path, seed_path=SEED_CATALOG_PATH)
        source, count = repo.catalog_info()
        assert source == "sqlite"
        assert count == 11

        engine = TrackMatchingEngine(repository=repo)
        first = engine.find_matches(
            bpm=128.0,
            key="A Minor",
            genre="Tech House",
            limit=5,
            variation_seed=0,
        )
        assert first.status == "ok"
        assert first.catalog_source == "sqlite"
        assert first.catalog_size == 11
        assert len(first.matches) == 5
        assert all(m.track.title != "Wrong Key Track" for m in first.matches)
        # Direct Spotify track URL built from valid 22-char spotify_track_id
        assert first.matches[0].links["spotify"].startswith("https://open.spotify.com/track/")

        first_ids = [m.track.track_id for m in first.matches]
        shuffled = engine.find_matches(
            bpm=128.0,
            key="A Minor",
            genre="Tech House",
            exclude_ids=first_ids,
            limit=5,
            variation_seed=1,
        )
        assert shuffled.status == "ok"
        assert len(shuffled.matches) == 5
        shuffled_ids = [m.track.track_id for m in shuffled.matches]
        assert set(shuffled_ids).isdisjoint(set(first_ids))

    def test_import_script_runs_standalone_from_tmp_without_pythonpath(
        self, tmp_path: Path
    ) -> None:
        csv_path = tmp_path / "standalone.csv"
        csv_path.write_text(
            "track_id,artists,track_name,popularity,tempo,key,mode,track_genre\n"
            "1111111111111111111111,Test Artist,Test Song,75,128.0,9,0,house\n",
            encoding="utf-8",
        )
        db_path = tmp_path / "standalone.db"
        clean_env = os.environ.copy()
        clean_env.pop("PYTHONPATH", None)
        proc = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "scripts" / "import_tracks_db.py"),
                "--csv",
                str(csv_path),
                "--output",
                str(db_path),
            ],
            cwd="/tmp",
            env=clean_env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert proc.returncode == 0, f"Standalone importer failed: {proc.stderr}\n{proc.stdout}"
        assert db_path.is_file()
        assert "Imported 1 unique tracks" in proc.stdout


class TestMatchesEndpointIntegration:
    def test_post_matches_returns_valid_contract_and_security_headers(self) -> None:
        client = TestClient(app)
        resp = client.post(
            "/api/matches",
            json={
                "bpm": 128.0,
                "key": "A Minor",
                "genre": "Tech House",
                "limit": 6,
            },
            headers={"Origin": VALID_EXT_ORIGIN},
        )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == VALID_EXT_ORIGIN
        assert resp.headers.get("x-content-type-options") == "nosniff"
        assert resp.headers.get("cache-control") == "no-store"

        body = resp.json()
        assert body["status"] == "ok"
        assert body["query_key"] == "A Minor"
        assert body["query_camelot"] == "8A"
        assert body["compatible_camelots"] == ["7A", "8A", "9A", "8B"]
        assert body["catalog_source"] in {"sqlite", "seed"}
        assert body["catalog_size"] >= 72
        assert 1 <= len(body["matches"]) <= 6

        for track in body["matches"]:
            assert validate_platform_url(track["links"]["spotify"]) == track["links"]["spotify"]
            assert validate_platform_url(track["links"]["youtube"]) == track["links"]["youtube"]
            assert validate_platform_url(track["links"]["soundcloud"]) == track["links"]["soundcloud"]

    def test_post_matches_insufficient_input_returns_200_gracefully(self) -> None:
        client = TestClient(app)
        resp = client.post(
            "/api/matches",
            json={},
            headers={"Origin": VALID_EXT_ORIGIN},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "insufficient_input"
        assert body["matches"] == []

    def test_post_matches_blocks_untrusted_cross_origin_with_403(self) -> None:
        client = TestClient(app)
        resp = client.post(
            "/api/matches",
            json={"bpm": 128.0, "key": "A Minor"},
            headers={"Origin": EVIL_ORIGIN},
        )
        assert resp.status_code == 403


class TestCatalogTrackAnchor:
    def test_find_track_matches_with_edition_suffix_and_rejects_wrong_artist(
        self, tmp_path: Path
    ) -> None:
        csv_path = tmp_path / "anchor_tracks.csv"
        csv_path.write_text(
            "\n".join(
                [
                    "track_id,artists,track_name,popularity,tempo,key,mode,track_genre",
                    "1111111111111111111111,M83,Midnight City - Radio Edit,88,105.0,1,1,synth-pop",
                    "2222222222222222222222,Wrong Artist,Midnight City,95,120.0,0,1,pop",
                    "3333333333333333333333,Daft Punk,Around the World,82,121.0,7,0,french-house",
                    "4444444444444444444444,Empire of the Sun,Walking On A Dream,83,104.5,1,1,synth-pop",
                    "5555555555555555555555,Passion Pit,Take a Walk,80,104.0,1,1,indie-pop",
                ]
            ),
            encoding="utf-8",
        )
        db_path = tmp_path / "anchor.db"
        build_sqlite_from_csv(csv_path, db_path)
        repo = TrackCatalogRepository(db_path=db_path, seed_path=SEED_CATALOG_PATH)

        # Matches despite "(Radio Edit)" / "- Radio Edit" difference, and refuses Wrong Artist
        found = repo.find_track("Midnight City", "M83")
        assert found is not None
        assert found.track_id == "1111111111111111111111"
        assert found.bpm == pytest.approx(105.0)
        assert found.key == "C# Major"

        assert repo.find_track("Midnight City", "Unknown Band") is None

        # Engine uses catalog track's stable BPM/Key/Genre instead of noisy live DSP
        engine = TrackMatchingEngine(repository=repo)
        res = engine.find_matches(
            bpm=138.0,
            key="G Minor",
            genre=None,
            exclude_title="Midnight City",
            exclude_artist="M83",
            limit=5,
        )
        assert res.anchor_source == "catalog_track"
        assert res.anchor_track_id == "1111111111111111111111"
        assert res.query_bpm == pytest.approx(105.0)
        assert res.query_key == "C# Major"
        assert res.query_camelot == "3B"
        assert all(m.track.track_id != "1111111111111111111111" for m in res.matches)
        assert any(m.track.title == "Walking On A Dream" for m in res.matches)

    def test_engine_anchors_from_seed_even_without_live_bpm_and_falls_back_when_unknown(
        self,
    ) -> None:
        repo = TrackCatalogRepository(db_path=None, seed_path=SEED_CATALOG_PATH)
        engine = TrackMatchingEngine(repository=repo)

        # "Levels" by "Avicii" is in seed_catalog.json (126 BPM, B Major / 1B)
        anchored = engine.find_matches(
            bpm=None,
            key=None,
            exclude_title="Levels",
            exclude_artist="Avicii",
            limit=5,
        )
        assert anchored.status == "ok"
        assert anchored.anchor_source == "catalog_track"
        assert anchored.query_bpm == pytest.approx(126.0)
        assert anchored.query_key == "B Major"
        assert anchored.query_camelot == "1B"

        fallback = engine.find_matches(
            bpm=128.0,
            key="A Minor",
            exclude_title="Completely Nonexistent Track XYZ",
            exclude_artist="Nobody XYZ",
            limit=5,
        )
        assert fallback.anchor_source == "live_analysis"
        assert fallback.anchor_track_id is None
        assert fallback.query_bpm == pytest.approx(128.0)
        assert fallback.query_key == "A Minor"

    def test_seed_catalog_shuffle_changes_order_when_pool_equals_limit(self) -> None:
        repo = TrackCatalogRepository(db_path=None, seed_path=SEED_CATALOG_PATH)
        engine = TrackMatchingEngine(repo)

        first = engine.find_matches(
            bpm=138.0,
            key="G Minor",
            genre="Dance",
            exclude_title="Levels",
            exclude_artist="Avicii",
            limit=8,
            variation_seed=0,
        )
        ids0 = [m.track.track_id for m in first.matches]
        assert len(ids0) == 8

        shuffled = engine.find_matches(
            bpm=138.0,
            key="G Minor",
            genre="Dance",
            exclude_title="Levels",
            exclude_artist="Avicii",
            exclude_ids=ids0,
            limit=8,
            variation_seed=1,
        )
        ids1 = [m.track.track_id for m in shuffled.matches]
        assert len(ids1) == 8
        assert ids1 != ids0

        shuffled_repeat = engine.find_matches(
            bpm=138.0,
            key="G Minor",
            genre="Dance",
            exclude_title="Levels",
            exclude_artist="Avicii",
            exclude_ids=ids0,
            limit=8,
            variation_seed=1,
        )
        assert [m.track.track_id for m in shuffled_repeat.matches] == ids1

"""Harmonic track matching engine, Camelot mapping, catalog repository, and platform links."""

from backend.matching.camelot import (
    CAMELOT_BY_KEY,
    KEY_BY_CAMELOT,
    CamelotInfo,
    CamelotRelation,
    get_compatible_camelots,
    get_core_camelot_list,
    key_to_camelot,
    normalize_key_name,
    pitch_mode_to_key,
)
from backend.matching.catalog import (
    DEFAULT_SQLITE_PATH,
    SEED_CATALOG_PATH,
    CatalogSource,
    CatalogTrack,
    TrackCatalogRepository,
    normalize_lookup_artist,
    normalize_lookup_title,
)
from backend.matching.engine import (
    AnchorSource,
    MatchEngineResult,
    ScoredTrackMatch,
    TrackMatchingEngine,
    score_bpm_closeness,
    score_genre_similarity,
)
from backend.matching.links import (
    ALLOWED_PLATFORM_HOSTS,
    SPOTIFY_TRACK_ID_RE,
    build_platform_links,
    validate_platform_url,
)

__all__ = [
    "ALLOWED_PLATFORM_HOSTS",
    "AnchorSource",
    "CAMELOT_BY_KEY",
    "DEFAULT_SQLITE_PATH",
    "KEY_BY_CAMELOT",
    "SEED_CATALOG_PATH",
    "SPOTIFY_TRACK_ID_RE",
    "CamelotInfo",
    "CamelotRelation",
    "CatalogSource",
    "CatalogTrack",
    "MatchEngineResult",
    "ScoredTrackMatch",
    "TrackCatalogRepository",
    "TrackMatchingEngine",
    "build_platform_links",
    "get_compatible_camelots",
    "get_core_camelot_list",
    "key_to_camelot",
    "normalize_key_name",
    "normalize_lookup_artist",
    "normalize_lookup_title",
    "pitch_mode_to_key",
    "score_bpm_closeness",
    "score_genre_similarity",
    "validate_platform_url",
]

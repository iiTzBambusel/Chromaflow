"""Harmonic track matching engine with multi-factor scoring, diversity, and shuffle."""

from dataclasses import dataclass
import random
import re
from typing import Literal, Optional, Sequence
import unicodedata

from backend.matching.camelot import (
    CamelotRelation,
    get_compatible_camelots,
    get_core_camelot_list,
    key_to_camelot,
)
from backend.matching.catalog import CatalogSource, CatalogTrack, TrackCatalogRepository
from backend.matching.links import build_platform_links

CAMELOT_RELATION_SCORES: dict[CamelotRelation, float] = {
    "same": 1.00,
    "-1": 0.88,
    "+1": 0.88,
    "parallel": 0.82,
    "energy_boost": 0.55,
    "any": 0.50,
}

# Genre taxonomy mapping Spotify/Shazam/iTunes labels into related musical families
_GENRE_FAMILY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "house",
        (
            "tech-house",
            "tech house",
            "deep-house",
            "deep house",
            "progressive-house",
            "progressive house",
            "chicago-house",
            "electro-house",
            "electro house",
            "french house",
            "afro house",
            "tropical house",
            "house",
            "club",
        ),
    ),
    (
        "techno",
        (
            "minimal-techno",
            "detroit-techno",
            "melodic techno",
            "hard techno",
            "techno",
            "industrial",
            "acid",
        ),
    ),
    (
        "dnb",
        (
            "drum-and-bass",
            "drum & bass",
            "drum and bass",
            "dnb",
            "breakbeat",
            "jungle",
            "dubstep",
            "garage",
        ),
    ),
    (
        "trance",
        (
            "trance",
            "psytrance",
            "eurodance",
            "hardstyle",
            "happy-hardcore",
        ),
    ),
    (
        "electronic",
        (
            "electronic",
            "electronica",
            "edm",
            "dance",
            "electro",
            "synth-pop",
            "synthpop",
            "idm",
            "chill",
            "ambient",
            "trip-hop",
            "dub",
        ),
    ),
    (
        "pop",
        (
            "pop",
            "k-pop",
            "j-pop",
            "indie-pop",
            "power-pop",
            "dance-pop",
            "electropop",
            "mandopop",
            "cantopop",
        ),
    ),
    (
        "hiphop",
        (
            "hip-hop",
            "hip hop",
            "rap",
            "trap",
            "r-n-b",
            "r&b",
            "rnb",
            "urban",
            "reggaeton",
        ),
    ),
    (
        "funk_disco",
        (
            "disco",
            "funk",
            "soul",
            "groove",
            "motown",
            "nu-disco",
        ),
    ),
    (
        "rock",
        (
            "rock",
            "indie",
            "alt-rock",
            "alternative",
            "punk",
            "grunge",
            "britpop",
            "garage",
            "psych-rock",
        ),
    ),
    (
        "metal",
        (
            "metal",
            "heavy-metal",
            "death-metal",
            "black-metal",
            "metalcore",
            "hardcore",
        ),
    ),
    (
        "latin",
        (
            "latin",
            "salsa",
            "samba",
            "latino",
            "brazil",
            "mpb",
            "pagode",
            "sertanejo",
        ),
    ),
    (
        "jazz_blues",
        (
            "jazz",
            "blues",
            "bossanova",
            "bossa nova",
            "swing",
        ),
    ),
    (
        "acoustic_folk",
        (
            "acoustic",
            "folk",
            "singer-songwriter",
            "country",
            "bluegrass",
        ),
    ),
    (
        "classical",
        (
            "classical",
            "opera",
            "piano",
            "soundtrack",
        ),
    ),
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_PRIMARY_ARTIST_SPLIT_RE = re.compile(r"\s*(?:;|,|&|\bfeat\.?\b|\bft\.?\b|\bx\b)\s*", re.IGNORECASE)


def _normalize_text(value: Optional[str]) -> str:
    if not isinstance(value, str):
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM_RE.sub(" ", ascii_only.lower()).strip()


def _primary_artist_key(artist: str) -> str:
    head = _PRIMARY_ARTIST_SPLIT_RE.split(artist, maxsplit=1)[0]
    normalized = _normalize_text(head)
    return normalized or _normalize_text(artist)


def _normalize_genre(raw_genre: Optional[str]) -> str:
    if not isinstance(raw_genre, str):
        return ""
    return raw_genre.strip().lower().replace("_", "-")


def _genre_family(raw_genre: Optional[str]) -> Optional[str]:
    norm = _normalize_genre(raw_genre)
    if not norm:
        return None
    for family, keywords in _GENRE_FAMILY_KEYWORDS:
        if any(kw in norm for kw in keywords):
            return family
    return norm


def score_genre_similarity(
    query_genre: Optional[str],
    candidate_genre: Optional[str],
) -> float:
    """Computes genre similarity in [0.15, 1.0], returning neutral 0.5 when query genre is absent."""
    q_norm = _normalize_genre(query_genre)
    if not q_norm:
        return 0.50
    c_norm = _normalize_genre(candidate_genre)
    if not c_norm:
        return 0.35

    q_clean = _normalize_text(q_norm)
    c_clean = _normalize_text(c_norm)
    if q_clean == c_clean:
        return 1.00

    q_family = _genre_family(q_norm)
    c_family = _genre_family(c_norm)
    if q_family and c_family and q_family == c_family:
        return 0.72

    # Bridge club electronic subfamilies gently (house <-> techno <-> electronic <-> trance)
    club_families = {"house", "techno", "electronic", "trance", "dnb"}
    if q_family in club_families and c_family in club_families:
        return 0.45

    return 0.15


def score_bpm_closeness(
    query_bpm: float,
    candidate_bpm: float,
    *,
    bpm_tolerance: float = 0.03,
) -> Optional[tuple[float, float]]:
    """Returns (bpm_score, signed_delta) or None if candidate BPM is outside allowed corridors."""
    if query_bpm <= 0.0 or candidate_bpm <= 0.0:
        return None

    extended_tolerance = max(0.06, bpm_tolerance * 2.0)

    direct_delta = candidate_bpm - query_bpm
    direct_ratio = abs(direct_delta) / query_bpm
    if direct_ratio <= bpm_tolerance:
        # 1.00 at exact tempo, 0.72 at tolerance boundary
        score = 1.00 - (direct_ratio / max(bpm_tolerance, 1e-6)) * 0.28
        return round(score, 4), round(direct_delta, 2)

    if direct_ratio <= extended_tolerance:
        span = max(extended_tolerance - bpm_tolerance, 1e-6)
        progress = (direct_ratio - bpm_tolerance) / span
        score = 0.68 - progress * 0.43
        return round(score, 4), round(direct_delta, 2)

    # Half-time / double-time compatibility (e.g. 174 BPM DnB <-> 87 BPM)
    for multiplier in (0.5, 2.0):
        scaled_bpm = candidate_bpm * multiplier
        scaled_delta = scaled_bpm - query_bpm
        scaled_ratio = abs(scaled_delta) / query_bpm
        if scaled_ratio <= bpm_tolerance:
            base = 1.00 - (scaled_ratio / max(bpm_tolerance, 1e-6)) * 0.25
            return round(0.65 * base, 4), round(scaled_delta, 2)

    return None


def _is_same_track(
    track: CatalogTrack,
    *,
    exclude_title_norm: str,
    exclude_artist_norm: str,
) -> bool:
    if not exclude_title_norm:
        return False
    cand_title = _normalize_text(track.title)
    if not cand_title:
        return False

    title_matches = (
        cand_title == exclude_title_norm
        or (len(exclude_title_norm) >= 5 and exclude_title_norm in cand_title)
        or (len(cand_title) >= 5 and cand_title in exclude_title_norm)
    )
    if not title_matches:
        return False

    if not exclude_artist_norm:
        return cand_title == exclude_title_norm

    cand_artist = _normalize_text(track.artist)
    cand_primary = _primary_artist_key(track.artist)
    return (
        exclude_artist_norm in cand_artist
        or cand_primary in exclude_artist_norm
        or exclude_artist_norm == cand_primary
    )


@dataclass(frozen=True)
class ScoredTrackMatch:
    """Scored candidate track ready for API serialization."""

    track: CatalogTrack
    score: float
    camelot_relation: CamelotRelation
    bpm_delta: float
    links: dict[str, str]


AnchorSource = Literal["catalog_track", "live_analysis"]


@dataclass(frozen=True)
class MatchEngineResult:
    """Complete result returned by TrackMatchingEngine.find_matches."""

    status: str
    anchor_source: AnchorSource
    anchor_track_id: Optional[str]
    anchor_genre: Optional[str]
    query_bpm: Optional[float]
    query_key: Optional[str]
    query_camelot: Optional[str]
    compatible_camelots: list[str]
    bpm_min: Optional[float]
    bpm_max: Optional[float]
    catalog_source: CatalogSource
    catalog_size: int
    total_candidates: int
    matches: list[ScoredTrackMatch]


class TrackMatchingEngine:
    """Computes harmonically compatible, diverse track matches from the catalog."""

    def __init__(self, repository: Optional[TrackCatalogRepository] = None) -> None:
        self._repo = repository or TrackCatalogRepository()

    def catalog_info(self) -> tuple[CatalogSource, int]:
        """Returns active catalog source and size."""
        return self._repo.catalog_info()

    def _build_bpm_windows(
        self,
        query_bpm: float,
        bpm_tolerance: float,
    ) -> list[tuple[float, float]]:
        extended = max(0.06, bpm_tolerance * 2.0)
        windows: list[tuple[float, float]] = [
            (query_bpm * (1.0 - extended), query_bpm * (1.0 + extended)),
        ]
        # Half-time and double-time windows within musical DJ tempo limits
        half_center = query_bpm * 0.5
        if half_center >= 55.0:
            windows.append(
                (half_center * (1.0 - bpm_tolerance), half_center * (1.0 + bpm_tolerance))
            )
        double_center = query_bpm * 2.0
        if double_center <= 210.0:
            windows.append(
                (
                    double_center * (1.0 - bpm_tolerance),
                    double_center * (1.0 + bpm_tolerance),
                )
            )
        return windows

    def _select_diverse_matches(
        self,
        ranked_pool: list[ScoredTrackMatch],
        *,
        limit: int,
        variation_seed: int,
        exclude_ids: set[str],
    ) -> list[ScoredTrackMatch]:
        if not ranked_pool:
            return []

        if variation_seed <= 0 and not exclude_ids:
            selected: list[ScoredTrackMatch] = []
            seen_artists: set[str] = set()
            for item in ranked_pool:
                artist_key = _primary_artist_key(item.track.artist)
                if artist_key in seen_artists:
                    continue
                seen_artists.add(artist_key)
                selected.append(item)
                if len(selected) >= limit:
                    break
            return selected

        # First deduplicate artists across the quality pool (keep each artist's top track)
        unique_artist_pool: list[ScoredTrackMatch] = []
        seen_artists_all: set[str] = set()
        for item in ranked_pool:
            artist_key = _primary_artist_key(item.track.artist)
            if artist_key in seen_artists_all:
                continue
            seen_artists_all.add(artist_key)
            unique_artist_pool.append(item)

        fresh_pool = [
            item for item in unique_artist_pool if item.track.track_id not in exclude_ids
        ]
        fallback_pool = [
            item for item in unique_artist_pool if item.track.track_id in exclude_ids
        ]

        # Focus shuffle on the high-quality slice (top 120 unique artists) so relevance stays high
        quality_fresh = fresh_pool[:120]
        rng = random.Random(variation_seed)

        def _weighted_sample_without_replacement(
            items: list[ScoredTrackMatch],
            count: int,
        ) -> list[ScoredTrackMatch]:
            if count <= 0 or not items:
                return []
            if len(items) <= count:
                shuffled = list(items)
                rng.shuffle(shuffled)
                return shuffled

            # Efraimidis-Spirakis weighted random key: score^3 emphasizes strong harmonic matches
            keyed = [
                (rng.random() ** (1.0 / max(item.score**3, 0.05)), item)
                for item in items
            ]
            keyed.sort(key=lambda pair: pair[0], reverse=True)
            chosen = [item for _, item in keyed[:count]]
            chosen.sort(key=lambda m: (-m.score, -m.track.popularity, m.track.track_id))
            return chosen

        chosen = _weighted_sample_without_replacement(quality_fresh, limit)
        if len(chosen) < limit and fallback_pool:
            remaining = limit - len(chosen)
            chosen.extend(_weighted_sample_without_replacement(fallback_pool[:60], remaining))

        chosen = chosen[:limit]
        chosen.sort(key=lambda m: (-m.score, -m.track.popularity, m.track.track_id))

        # When no unseen candidates remain (e.g. offline seed catalog with <= limit matches),
        # keep a deterministic shuffled order instead of collapsing back to the initial sort.
        if variation_seed > 0 and len(chosen) >= 2 and not quality_fresh:
            sorted_ids = [m.track.track_id for m in chosen]
            rng.shuffle(chosen)
            if [m.track.track_id for m in chosen] == sorted_ids:
                chosen = chosen[1:] + chosen[:1]

        return chosen

    def find_matches(
        self,
        *,
        bpm: Optional[float] = None,
        key: Optional[str] = None,
        genre: Optional[str] = None,
        exclude_title: Optional[str] = None,
        exclude_artist: Optional[str] = None,
        exclude_ids: Sequence[str] = (),
        bpm_tolerance: float = 0.03,
        limit: int = 8,
        variation_seed: int = 0,
    ) -> MatchEngineResult:
        """Finds harmonically and rhythmically compatible tracks with artist diversity.

        When exclude_title + exclude_artist match a known track in the catalog, its stable
        reference BPM, key, and genre are used as the matching anchor instead of noisy live DSP.
        """
        safe_limit = max(1, min(20, int(limit)))
        safe_tolerance = max(0.01, min(0.10, float(bpm_tolerance)))

        anchor_track = self._repo.find_track(exclude_title, exclude_artist)
        anchor_source: AnchorSource = "live_analysis"
        anchor_track_id: Optional[str] = None
        effective_bpm: Optional[float] = (
            float(bpm) if isinstance(bpm, (int, float)) and bpm > 0 else None
        )
        effective_key: Optional[str] = key
        effective_genre: Optional[str] = (
            genre.strip() if isinstance(genre, str) and genre.strip() else None
        )

        if anchor_track is not None:
            anchor_source = "catalog_track"
            anchor_track_id = anchor_track.track_id
            effective_bpm = anchor_track.bpm
            effective_key = anchor_track.key
            effective_genre = anchor_track.genre or effective_genre

        valid_bpm = effective_bpm
        camelot_info = key_to_camelot(effective_key)

        catalog_source, catalog_size = self._repo.catalog_info()
        compatible_core = get_core_camelot_list(camelot_info.key) if camelot_info else []
        bpm_min = round(valid_bpm * (1.0 - safe_tolerance), 1) if valid_bpm else None
        bpm_max = round(valid_bpm * (1.0 + safe_tolerance), 1) if valid_bpm else None

        if valid_bpm is None and camelot_info is None:
            return MatchEngineResult(
                status="insufficient_input",
                anchor_source=anchor_source,
                anchor_track_id=anchor_track_id,
                anchor_genre=effective_genre,
                query_bpm=None,
                query_key=None,
                query_camelot=None,
                compatible_camelots=[],
                bpm_min=None,
                bpm_max=None,
                catalog_source=catalog_source,
                catalog_size=catalog_size,
                total_candidates=0,
                matches=[],
            )

        compatible_map = (
            get_compatible_camelots(camelot_info.key, include_energy_boost=True)
            if camelot_info
            else {}
        )
        bpm_windows = (
            self._build_bpm_windows(valid_bpm, safe_tolerance) if valid_bpm else []
        )

        candidates, catalog_source, catalog_size = self._repo.query_candidates(
            camelots=list(compatible_map.keys()) if compatible_map else None,
            bpm_windows=bpm_windows,
            limit=1200,
        )

        exclude_title_norm = _normalize_text(exclude_title)
        exclude_artist_norm = _normalize_text(exclude_artist)
        exclude_id_set = {
            str(tid).strip() for tid in exclude_ids if isinstance(tid, str) and tid.strip()
        }

        scored: list[ScoredTrackMatch] = []
        seen_track_signatures: set[tuple[str, str]] = set()

        for track in candidates:
            if anchor_track_id is not None and track.track_id == anchor_track_id:
                continue
            if _is_same_track(
                track,
                exclude_title_norm=exclude_title_norm,
                exclude_artist_norm=exclude_artist_norm,
            ):
                continue

            sig = (_normalize_text(track.title), _primary_artist_key(track.artist))
            if sig in seen_track_signatures:
                continue

            relation: CamelotRelation = "any"
            camelot_score = 0.50
            if camelot_info is not None:
                rel = compatible_map.get(track.camelot)
                if rel is None:
                    continue
                relation = rel
                camelot_score = CAMELOT_RELATION_SCORES[relation]

            bpm_score = 0.50
            bpm_delta = 0.0
            if valid_bpm is not None:
                bpm_eval = score_bpm_closeness(
                    valid_bpm,
                    track.bpm,
                    bpm_tolerance=safe_tolerance,
                )
                if bpm_eval is None:
                    continue
                bpm_score, bpm_delta = bpm_eval

            genre_score = score_genre_similarity(effective_genre, track.genre)
            popularity_score = max(0.0, min(1.0, track.popularity / 100.0))

            if camelot_info is not None and valid_bpm is not None:
                total = (
                    0.45 * camelot_score
                    + 0.30 * bpm_score
                    + 0.15 * genre_score
                    + 0.10 * popularity_score
                )
            elif camelot_info is not None:
                total = (
                    0.65 * camelot_score
                    + 0.20 * genre_score
                    + 0.15 * popularity_score
                )
            else:
                total = (
                    0.60 * bpm_score
                    + 0.25 * genre_score
                    + 0.15 * popularity_score
                )

            seen_track_signatures.add(sig)
            links = build_platform_links(
                title=track.title,
                artist=track.artist,
                spotify_track_id=track.spotify_track_id,
            )
            scored.append(
                ScoredTrackMatch(
                    track=track,
                    score=round(max(0.0, min(1.0, total)), 4),
                    camelot_relation=relation,
                    bpm_delta=bpm_delta,
                    links=links,
                )
            )

        # Prefer primary harmonic relations before energy_boost when enough core matches exist
        core_matches = [m for m in scored if m.camelot_relation != "energy_boost"]
        pool = core_matches if len(core_matches) >= safe_limit else scored

        # When a genre is known and enough genre-compatible candidates exist, keep unrelated genres out
        if _normalize_genre(effective_genre):
            genre_aligned = [
                m for m in pool if score_genre_similarity(effective_genre, m.track.genre) >= 0.45
            ]
            if len(genre_aligned) >= safe_limit:
                pool = genre_aligned

        pool.sort(key=lambda m: (-m.score, -m.track.popularity, m.track.track_id))

        selected = self._select_diverse_matches(
            pool,
            limit=safe_limit,
            variation_seed=max(0, int(variation_seed)),
            exclude_ids=exclude_id_set,
        )

        return MatchEngineResult(
            status="ok" if selected else "empty",
            anchor_source=anchor_source,
            anchor_track_id=anchor_track_id,
            anchor_genre=effective_genre,
            query_bpm=round(valid_bpm, 2) if valid_bpm is not None else None,
            query_key=camelot_info.key if camelot_info is not None else None,
            query_camelot=camelot_info.code if camelot_info is not None else None,
            compatible_camelots=compatible_core,
            bpm_min=bpm_min,
            bpm_max=bpm_max,
            catalog_source=catalog_source,
            catalog_size=catalog_size,
            total_candidates=len(pool),
            matches=selected,
        )

"""Pydantic v2 response schemas defining the Chromaflow HTTP JSON contract."""

from typing import Literal, Optional

from pydantic import BaseModel, Field

from backend.dsp.analyzer import AnalysisStatus


class HealthResponse(BaseModel):
    """Response payload for GET /health."""

    status: Literal["ok"] = Field(default="ok", description="Service health state.")
    service: str = Field(
        default="chromaflow-backend",
        description="Identifier of the running backend service.",
    )


class AnalyzeResponse(BaseModel):
    """Unified JSON response contract for POST /api/analyze."""

    status: AnalysisStatus = Field(
        ...,
        description="Analysis state: 'ok', 'buffering' (< 2.0s audio), or 'silent'.",
    )
    bpm: Optional[float] = Field(
        default=None,
        description="Detected tempo in Beats Per Minute, or null while buffering/silent.",
    )
    key: Optional[str] = Field(
        default=None,
        description="Detected musical key (e.g. 'A Minor'), or null when silent.",
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Combined mean confidence of key and BPM detection in [0.0, 1.0].",
    )
    duration: float = Field(
        ...,
        ge=0.0,
        description="Analyzed window duration in seconds (clip or ring buffer length).",
    )
    key_confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence score of musical key detection in [0.0, 1.0].",
    )
    bpm_confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence score of tempo detection in [0.0, 1.0].",
    )
    sample_rate: int = Field(
        ...,
        gt=0,
        description="Sample rate of the analyzed audio in Hz.",
    )
    session_id: Optional[str] = Field(
        default=None,
        description="Active streaming session ID, or null for stateless requests.",
    )
    regime_epoch: int = Field(
        default=0,
        ge=0,
        description="Monotonic counter incremented when StreamSmoother detects a track/regime switch.",
    )


TrackIdentifyStatus = Literal["matched", "unmatched", "buffering", "cooldown"]
TrackSource = Literal["fingerprint", "tab_title"]


class IdentifyRequest(BaseModel):
    """Request payload for POST /api/identify."""

    session_id: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Active streaming session ID whose ring buffer should be identified.",
    )
    tab_title: Optional[str] = Field(
        default=None,
        max_length=512,
        description="Optional browser tab title used for fallback/enrichment.",
    )
    force: bool = Field(
        default=False,
        description="When true, bypasses normal cooldown/lock for a manual re-scan.",
    )


class IdentifyResponse(BaseModel):
    """Response payload for POST /api/identify."""

    status: TrackIdentifyStatus = Field(
        ...,
        description="Recognition status: 'matched', 'unmatched', 'buffering', or 'cooldown'.",
    )
    source: Optional[TrackSource] = Field(
        default=None,
        description="Metadata origin ('fingerprint' or 'tab_title'), or null when unmatched.",
    )
    title: Optional[str] = Field(default=None, description="Recognized track title.")
    artist: Optional[str] = Field(default=None, description="Recognized track artist.")
    genre: Optional[str] = Field(default=None, description="Primary musical genre.")
    cover_url: Optional[str] = Field(
        default=None,
        description="Local backend cover proxy path (e.g. '/api/cover/<24-hex>').",
    )
    is_provisional: bool = Field(
        default=False,
        description="True when result is a preliminary tab-title match pending fingerprint upgrade.",
    )
    can_upgrade: bool = Field(
        default=False,
        description="True when further automatic fingerprint attempts remain.",
    )
    scan_attempts: int = Field(
        default=0,
        ge=0,
        description="Number of identification attempts used in the current track context.",
    )
    max_scan_attempts: int = Field(
        default=3,
        ge=1,
        description="Maximum automatic identification attempts per track context.",
    )
    next_retry_sec: Optional[int] = Field(
        default=None,
        ge=0,
        description="Suggested wait time in seconds before the next automatic attempt.",
    )
    cached: bool = Field(
        default=False,
        description="True when returned from the session recognition cache.",
    )
    session_id: str = Field(
        ...,
        description="Streaming session ID associated with this recognition result.",
    )


class SessionResetResponse(BaseModel):
    """Response payload for DELETE /api/sessions/{session_id}."""

    status: Literal["cleared"] = Field(
        default="cleared",
        description="Confirmation that the session ring buffer was deleted.",
    )
    session_id: str = Field(
        ...,
        description="Identifier of the cleared streaming session.",
    )


MatchResponseStatus = Literal["ok", "empty", "insufficient_input"]
MatchCamelotRelation = Literal["same", "-1", "+1", "parallel", "energy_boost", "any"]
CatalogSourceType = Literal["sqlite", "seed"]
MatchAnchorSource = Literal["catalog_track", "live_analysis"]


class PlatformLinks(BaseModel):
    """Allowlist-validated HTTPS links to external music platforms."""

    spotify: str = Field(..., description="Validated https://open.spotify.com/... URL.")
    youtube: str = Field(..., description="Validated https://www.youtube.com/... URL.")
    soundcloud: str = Field(..., description="Validated https://soundcloud.com/... URL.")


class MatchedTrack(BaseModel):
    """A single harmonically and rhythmically matched track recommendation."""

    id: str = Field(..., description="Stable catalog track identifier.")
    title: str = Field(..., description="Track title.")
    artist: str = Field(..., description="Track artist name(s).")
    bpm: float = Field(..., gt=0.0, description="Track tempo in BPM.")
    key: str = Field(..., description="Canonical musical key (e.g. 'A Minor').")
    camelot: str = Field(..., description="Camelot Wheel code (e.g. '8A').")
    genre: str = Field(..., description="Primary musical genre.")
    popularity: int = Field(default=50, ge=0, le=100, description="Normalized popularity score.")
    score: float = Field(..., ge=0.0, le=1.0, description="Combined match score in [0.0, 1.0].")
    camelot_relation: MatchCamelotRelation = Field(
        ...,
        description="Harmonic relation to the query key ('same', '-1', '+1', 'parallel', 'energy_boost', 'any').",
    )
    bpm_delta: float = Field(
        ...,
        description="Signed BPM difference relative to the query BPM (accounts for half/double-time).",
    )
    cover_url: Optional[str] = Field(
        default=None,
        description="Optional local backend cover proxy path (/api/cover/<24-hex>).",
    )
    links: PlatformLinks = Field(..., description="Validated Spotify, YouTube, and SoundCloud links.")


class MatchRequest(BaseModel):
    """Request payload for POST /api/matches."""

    bpm: Optional[float] = Field(
        default=None,
        gt=0.0,
        le=300.0,
        description="Detected BPM of the currently playing track.",
    )
    key: Optional[str] = Field(
        default=None,
        max_length=32,
        description="Detected musical key (e.g. 'A Minor') or Camelot code (e.g. '8A').",
    )
    genre: Optional[str] = Field(
        default=None,
        max_length=64,
        description="Optional recognized primary genre for ranking boost.",
    )
    exclude_title: Optional[str] = Field(
        default=None,
        max_length=256,
        description="Optional title of the currently playing track to exclude from results.",
    )
    exclude_artist: Optional[str] = Field(
        default=None,
        max_length=256,
        description="Optional artist of the currently playing track to exclude from results.",
    )
    exclude_ids: list[str] = Field(
        default_factory=list,
        max_length=64,
        description="Optional catalog track IDs to skip when shuffling for fresh suggestions.",
    )
    bpm_tolerance: float = Field(
        default=0.03,
        ge=0.01,
        le=0.10,
        description="Primary BPM tolerance ratio (default 0.03 = ±3%).",
    )
    limit: int = Field(
        default=8,
        ge=1,
        le=20,
        description="Maximum number of matching tracks to return.",
    )
    variation_seed: int = Field(
        default=0,
        ge=0,
        le=2_147_483_647,
        description="0 for deterministic top ranking; positive integer for weighted shuffle variation.",
    )


class MatchResponse(BaseModel):
    """Response payload for POST /api/matches."""

    status: MatchResponseStatus = Field(
        ...,
        description="Match status: 'ok', 'empty', or 'insufficient_input'.",
    )
    anchor_source: MatchAnchorSource = Field(
        default="live_analysis",
        description="Whether matching BPM/Key/Genre came from a catalog track ('catalog_track') or live DSP ('live_analysis').",
    )
    anchor_track_id: Optional[str] = Field(
        default=None,
        description="Catalog track ID when the recognized song was found in the database.",
    )
    anchor_genre: Optional[str] = Field(
        default=None,
        description="Effective genre used as matching anchor (from catalog track or recognition).",
    )
    query_bpm: Optional[float] = Field(default=None, description="Effective anchor BPM used for matching.")
    query_key: Optional[str] = Field(default=None, description="Effective canonical anchor key used for matching.")
    query_camelot: Optional[str] = Field(default=None, description="Effective anchor Camelot code.")
    compatible_camelots: list[str] = Field(
        default_factory=list,
        description="Primary harmonically compatible Camelot codes (-1, same, +1, parallel).",
    )
    bpm_min: Optional[float] = Field(default=None, description="Lower bound of primary BPM corridor.")
    bpm_max: Optional[float] = Field(default=None, description="Upper bound of primary BPM corridor.")
    catalog_source: CatalogSourceType = Field(
        ...,
        description="Active track database source: 'sqlite' (data/tracks.db) or 'seed'.",
    )
    catalog_size: int = Field(..., ge=0, description="Total number of tracks in active catalog.")
    total_candidates: int = Field(
        default=0,
        ge=0,
        description="Number of compatible candidate tracks available for shuffling.",
    )
    matches: list[MatchedTrack] = Field(
        default_factory=list,
        description="Ranked, artist-diverse list of matching tracks.",
    )

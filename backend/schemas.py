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

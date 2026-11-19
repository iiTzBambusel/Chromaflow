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

import asyncio
import os
import sys
from pathlib import Path
from typing import Optional

# Ensure project root is on sys.path before importing `backend.*` when run directly
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware

from backend.audio import AudioValidationError, parse_wav_bytes
from backend.buffer import (
    AudioBufferManager,
    SessionValidationError,
    validate_session_id,
)
from backend.dsp import AudioAnalysisError, analyze_audio_samples
from backend.schemas import AnalyzeResponse, HealthResponse, SessionResetResponse

app = FastAPI(
    title="Chromaflow Audio Engine",
    description="Backend audio analysis service for Chromaflow browser extension",
    version="0.1.0",
)

# Enable CORS for communication with Chromium extensions
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

buffer_manager = AudioBufferManager()


def _run_analysis_pipeline(
    raw_bytes: bytes,
    session_id: Optional[str],
    reset: bool,
) -> AnalyzeResponse:
    """Executes WAV parsing, optional ring buffering, and unified DSP analysis."""
    if session_id is not None:
        validate_session_id(session_id)

    audio_data = parse_wav_bytes(raw_bytes)

    if session_id is not None:
        samples, sample_rate, _ = buffer_manager.append_and_snapshot(
            session_id=session_id,
            samples=audio_data.samples,
            sample_rate=audio_data.sample_rate,
            reset=reset,
        )
    else:
        samples = audio_data.samples
        sample_rate = audio_data.sample_rate

    result = analyze_audio_samples(samples, sample_rate=sample_rate)

    return AnalyzeResponse(
        status=result.status,
        bpm=result.bpm,
        key=result.key,
        confidence=result.confidence,
        duration=result.duration,
        key_confidence=result.key_confidence,
        bpm_confidence=result.bpm_confidence,
        sample_rate=result.sample_rate,
        session_id=session_id,
    )


@app.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Health check endpoint to verify backend availability."""
    return HealthResponse()


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze_audio(
    request: Request,
    file: Optional[UploadFile] = File(None),
    session_id: Optional[str] = Query(
        default=None,
        description="Optional streaming session ID to accumulate chunks in a 10s ring buffer.",
    ),
    reset: bool = Query(
        default=False,
        description="When true with session_id, resets the session buffer before appending.",
    ),
) -> AnalyzeResponse:
    """Analyzes uploaded or raw WAV audio chunks for BPM and musical key."""
    if file is not None:
        raw_bytes = await file.read()
    else:
        raw_bytes = await request.body()

    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No audio data received. Send a WAV file as multipart form-data or raw bytes.",
        )

    try:
        return await asyncio.to_thread(
            _run_analysis_pipeline,
            raw_bytes,
            session_id,
            reset,
        )
    except (AudioValidationError, SessionValidationError, AudioAnalysisError) as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e


@app.delete("/api/sessions/{session_id}", response_model=SessionResetResponse)
async def clear_session(session_id: str) -> SessionResetResponse:
    """Clears and removes an active streaming session buffer."""
    try:
        cleared = buffer_manager.clear_session(session_id)
    except SessionValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e

    if not cleared:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session '{session_id}' not found.",
        )

    return SessionResetResponse(session_id=session_id)


if __name__ == "__main__":
    import uvicorn

    # Propagate project root to Uvicorn's reloader subprocess
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    if PROJECT_ROOT not in existing_pythonpath.split(os.pathsep):
        os.environ["PYTHONPATH"] = (
            f"{PROJECT_ROOT}{os.pathsep}{existing_pythonpath}"
            if existing_pythonpath
            else PROJECT_ROOT
        )

    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)

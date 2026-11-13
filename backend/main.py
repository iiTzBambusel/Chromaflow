import os
import sys
from pathlib import Path
from typing import Optional

# Ensure project root is on sys.path before importing `backend.*` when run directly
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware

from backend.audio import AudioValidationError, parse_wav_bytes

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


@app.get("/health")
async def health_check() -> dict:
    """Health check endpoint to verify backend availability."""
    return {"status": "ok", "service": "chromaflow-backend"}


@app.post("/api/analyze")
async def analyze_audio(
    request: Request,
    file: Optional[UploadFile] = File(None),
) -> dict:
    """Receives and validates audio chunks (multipart upload or binary body)."""
    raw_bytes: bytes = b""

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
        audio_data = parse_wav_bytes(raw_bytes)
    except AudioValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e

    return {
        "status": "success",
        "sample_rate": audio_data.sample_rate,
        "channels": audio_data.channels,
        "duration_sec": audio_data.duration_sec,
        "num_samples": audio_data.num_samples,
    }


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

import asyncio
import logging
import os
import re
import sys
import weakref
from pathlib import Path
from typing import Optional, Sequence

# Ensure project root is on sys.path before importing `backend.*` when run directly
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.audio import AudioValidationError, parse_wav_bytes
from backend.buffer import (
    AudioBufferManager,
    SessionValidationError,
    validate_session_id,
)
from backend.dsp import AudioAnalysisError, analyze_audio_samples_with_scores
from backend.matching import TrackMatchingEngine
from backend.metadata import CoverProxyCache, CoverProxyError, TrackRecognitionService
from backend.schemas import (
    AnalyzeResponse,
    HealthResponse,
    IdentifyRequest,
    IdentifyResponse,
    MatchedTrack,
    MatchRequest,
    MatchResponse,
    PlatformLinks,
    SessionResetResponse,
)

APP_VERSION = "1.0.0-rc.1"

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MiB hard cap per audio chunk
MULTIPART_OVERHEAD_BYTES = 64 * 1024  # 64 KiB allowance for multipart headers/boundaries
READ_CHUNK_SIZE = 64 * 1024
MAX_CONCURRENT_ANALYSES = 4
MAX_CONCURRENT_IDENTIFIES = 4

ALLOWED_ORIGINS = ("http://localhost:8000", "http://127.0.0.1:8000")
ALLOWED_ORIGIN_REGEX = r"^chrome-extension://[a-p]{32}$"
_ALLOWED_ORIGIN_PATTERN = re.compile(ALLOWED_ORIGIN_REGEX)
_EXTENSION_ID_RE = re.compile(r"^[a-p]{32}$")
_FALSE_ENV_VALUES = frozenset({"0", "false", "no", "off"})
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

buffer_manager = AudioBufferManager()
cover_proxy_cache = CoverProxyCache()
track_service = TrackRecognitionService(cover_cache=cover_proxy_cache)
matching_engine = TrackMatchingEngine()

_metadata_logger = logging.getLogger("chromaflow.metadata")
if not _metadata_logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(levelname)s:     %(message)s"))
    _metadata_logger.addHandler(_handler)
_metadata_logger.setLevel(logging.INFO)
_metadata_logger.propagate = False
_analysis_semaphores: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, asyncio.Semaphore
] = weakref.WeakKeyDictionary()
_identify_semaphores: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, asyncio.Semaphore
] = weakref.WeakKeyDictionary()


def parse_allowed_extension_ids(raw: Optional[str]) -> tuple[str, ...]:
    """Parses comma-separated Chromium extension IDs with fail-closed validation."""
    if not raw or not raw.strip():
        return ()

    parsed: list[str] = []
    for part in raw.split(","):
        ext_id = part.strip()
        if not ext_id:
            continue
        if not _EXTENSION_ID_RE.fullmatch(ext_id):
            raise ValueError(
                f"Invalid Chromium extension ID {ext_id!r} in CHROMAFLOW_ALLOWED_EXTENSION_IDS. "
                "Expected 32 lowercase characters in range 'a'-'p'."
            )
        if ext_id not in parsed:
            parsed.append(ext_id)
    return tuple(parsed)


def resolve_docs_enabled(enable_docs: Optional[bool] = None) -> bool:
    """Determines whether /docs, /redoc, and /openapi.json should be exposed."""
    if enable_docs is not None:
        return bool(enable_docs)

    raw_docs = os.environ.get("CHROMAFLOW_ENABLE_DOCS")
    if raw_docs is not None and raw_docs.strip():
        return raw_docs.strip().lower() not in _FALSE_ENV_VALUES

    raw_reload = os.environ.get("CHROMAFLOW_RELOAD", "true")
    return raw_reload.strip().lower() not in _FALSE_ENV_VALUES


def _is_allowed_origin(origin: str) -> bool:
    """Checks whether an HTTP Origin belongs to the local server or a Chromium extension."""
    return origin in ALLOWED_ORIGINS or bool(_ALLOWED_ORIGIN_PATTERN.fullmatch(origin))


def _apply_security_headers(response: Response) -> Response:
    """Adds baseline HTTP hardening headers to API responses."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def _get_analysis_semaphore() -> asyncio.Semaphore:
    """Returns a concurrency-limiting semaphore bound to the active event loop."""
    loop = asyncio.get_running_loop()
    sem = _analysis_semaphores.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(MAX_CONCURRENT_ANALYSES)
        _analysis_semaphores[loop] = sem
    return sem


def _get_identify_semaphore() -> asyncio.Semaphore:
    """Returns a concurrency-limiting semaphore for track identification requests."""
    loop = asyncio.get_running_loop()
    sem = _identify_semaphores.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(MAX_CONCURRENT_IDENTIFIES)
        _identify_semaphores[loop] = sem
    return sem


async def _read_limited_upload(
    file: Optional[UploadFile],
    request: Request,
    max_bytes: Optional[int] = None,
) -> bytes:
    """Reads an uploaded file or raw body incrementally while enforcing a byte limit."""
    limit = MAX_UPLOAD_BYTES if max_bytes is None else max_bytes
    buf = bytearray()

    if file is not None:
        while True:
            chunk = await file.read(READ_CHUNK_SIZE)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > limit:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Audio payload too large. Maximum allowed size is {limit} bytes.",
                )
    else:
        async for chunk in request.stream():
            buf.extend(chunk)
            if len(buf) > limit:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Audio payload too large. Maximum allowed size is {limit} bytes.",
                )

    return bytes(buf)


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

    result, key_scores = analyze_audio_samples_with_scores(
        samples, sample_rate=sample_rate
    )
    regime_epoch = 0
    if session_id is not None:
        result = buffer_manager.smooth_session_result(
            session_id=session_id,
            result=result,
            key_scores=key_scores,
        )
        regime_epoch = buffer_manager.get_session_regime_epoch(session_id)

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
        regime_epoch=regime_epoch,
    )


def create_app(
    allowed_extension_ids: Optional[Sequence[str]] = None,
    enable_docs: Optional[bool] = None,
) -> FastAPI:
    """Builds and configures a hardened Chromaflow FastAPI application instance."""
    if allowed_extension_ids is None:
        pinned_ids = parse_allowed_extension_ids(
            os.environ.get("CHROMAFLOW_ALLOWED_EXTENSION_IDS")
        )
    else:
        pinned_ids = parse_allowed_extension_ids(",".join(allowed_extension_ids))

    if pinned_ids:
        allowed_origins = [
            *ALLOWED_ORIGINS,
            *(f"chrome-extension://{ext_id}" for ext_id in pinned_ids),
        ]
        origin_regex: Optional[str] = None
    else:
        allowed_origins = list(ALLOWED_ORIGINS)
        origin_regex = ALLOWED_ORIGIN_REGEX

    def is_origin_permitted(origin: str) -> bool:
        if origin in allowed_origins:
            return True
        if origin_regex is not None:
            return bool(_ALLOWED_ORIGIN_PATTERN.fullmatch(origin))
        return False

    docs_enabled = resolve_docs_enabled(enable_docs)
    application = FastAPI(
        title="Chromaflow Audio Engine",
        description="Backend audio analysis service for Chromaflow browser extension",
        version=APP_VERSION,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )

    # Register security_middleware before CORSMiddleware so CORS runs as the outer layer
    @application.middleware("http")
    async def security_middleware(request: Request, call_next) -> Response:
        """Enforces cross-origin mutation blocking, upload bounds, and security headers."""
        origin = request.headers.get("origin")
        if (
            request.method in MUTATING_METHODS
            and origin is not None
            and not is_origin_permitted(origin)
        ):
            return _apply_security_headers(
                JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "Origin not allowed."},
                )
            )

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                parsed_length = int(content_length)
            except ValueError:
                return _apply_security_headers(
                    JSONResponse(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        content={"detail": "Invalid Content-Length header."},
                    )
                )
            if parsed_length < 0:
                return _apply_security_headers(
                    JSONResponse(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        content={"detail": "Invalid Content-Length header."},
                    )
                )
            if parsed_length > MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD_BYTES:
                return _apply_security_headers(
                    JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={
                            "detail": (
                                f"Request payload too large. Maximum allowed size is "
                                f"{MAX_UPLOAD_BYTES} bytes."
                            )
                        },
                    )
                )

        response = await call_next(request)
        return _apply_security_headers(response)

    # Restrict CORS to local docs and Chromium extensions without credentials
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_origin_regex=origin_regex,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @application.get("/health", response_model=HealthResponse)
    async def health_check() -> HealthResponse:
        """Health check endpoint to verify backend availability."""
        return HealthResponse()

    @application.post("/api/analyze", response_model=AnalyzeResponse)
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
        raw_bytes = await _read_limited_upload(file, request)

        if not raw_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No audio data received. Send a WAV file as multipart form-data or raw bytes.",
            )

        try:
            async with _get_analysis_semaphore():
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

    @application.post("/api/identify", response_model=IdentifyResponse)
    async def identify_track(payload: IdentifyRequest) -> IdentifyResponse:
        """Identifies the currently playing track from a session's ring buffer and tab title."""
        try:
            validate_session_id(payload.session_id)
            snapshot = buffer_manager.get_session_snapshot(payload.session_id)
        except SessionValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e),
            ) from e

        if snapshot is None:
            samples = None
            sample_rate = 0
            duration_sec = 0.0
            regime_epoch = 0
        else:
            samples, sample_rate, duration_sec, regime_epoch = snapshot

        async with _get_identify_semaphore():
            return await track_service.identify(
                session_id=payload.session_id,
                samples=samples,
                sample_rate=sample_rate,
                duration_sec=duration_sec,
                regime_epoch=regime_epoch,
                tab_title=payload.tab_title,
                force=payload.force,
            )

    @application.post("/api/matches", response_model=MatchResponse)
    async def find_matching_tracks(payload: MatchRequest) -> MatchResponse:
        """Recommends harmonically and rhythmically compatible tracks with platform links."""
        result = await asyncio.to_thread(
            matching_engine.find_matches,
            bpm=payload.bpm,
            key=payload.key,
            genre=payload.genre,
            exclude_title=payload.exclude_title,
            exclude_artist=payload.exclude_artist,
            exclude_ids=payload.exclude_ids,
            bpm_tolerance=payload.bpm_tolerance,
            limit=payload.limit,
            variation_seed=payload.variation_seed,
        )
        return MatchResponse(
            status=result.status,  # type: ignore[arg-type]
            anchor_source=result.anchor_source,
            anchor_track_id=result.anchor_track_id,
            anchor_genre=result.anchor_genre,
            query_bpm=result.query_bpm,
            query_key=result.query_key,
            query_camelot=result.query_camelot,
            compatible_camelots=result.compatible_camelots,
            bpm_min=result.bpm_min,
            bpm_max=result.bpm_max,
            catalog_source=result.catalog_source,
            catalog_size=result.catalog_size,
            total_candidates=result.total_candidates,
            matches=[
                MatchedTrack(
                    id=item.track.track_id,
                    title=item.track.title,
                    artist=item.track.artist,
                    bpm=round(item.track.bpm, 1),
                    key=item.track.key,
                    camelot=item.track.camelot,
                    genre=item.track.genre,
                    popularity=item.track.popularity,
                    score=item.score,
                    camelot_relation=item.camelot_relation,
                    bpm_delta=item.bpm_delta,
                    cover_url=item.track.cover_url,
                    links=PlatformLinks(**item.links),
                )
                for item in result.matches
            ],
        )

    @application.get("/api/cover/{cover_id}")
    async def get_cover_thumbnail(cover_id: str) -> Response:
        """Serves a validated, locally cached album artwork image by opaque cover_id."""
        try:
            image_bytes, mime_type = await cover_proxy_cache.fetch_cover(cover_id)
        except CoverProxyError as e:
            _metadata_logger.warning(
                "[cover] fetch failed cover_id=%s status=%d: %s",
                cover_id,
                e.status_code,
                e,
            )
            raise HTTPException(status_code=e.status_code, detail=str(e)) from e

        return Response(content=image_bytes, media_type=mime_type)

    @application.delete("/api/sessions/{session_id}", response_model=SessionResetResponse)
    async def clear_session(session_id: str) -> SessionResetResponse:
        """Clears and removes an active streaming session buffer."""
        try:
            cleared = buffer_manager.clear_session(session_id)
            track_cleared = track_service.clear_session(session_id)
        except SessionValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e),
            ) from e

        if not cleared and not track_cleared:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session '{session_id}' not found.",
            )

        return SessionResetResponse(session_id=session_id)

    return application


app = create_app()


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

    reload_enabled = os.environ.get("CHROMAFLOW_RELOAD", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=reload_enabled)

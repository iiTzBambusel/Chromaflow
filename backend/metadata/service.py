"""Hybrid track recognition service with 3-attempt upgrade state machine."""

from dataclasses import dataclass
import logging
import math
import time
from typing import Callable, Optional

import numpy as np

from backend.buffer import validate_session_id
from backend.metadata.cover_proxy import CoverProxyCache
from backend.metadata.providers import (
    ItunesCatalogProvider,
    ShazamProvider,
    TrackMatch,
)
from backend.schemas import IdentifyResponse

logger = logging.getLogger("chromaflow.metadata")

MIN_IDENTIFY_DURATION_SEC = 4.5
MIN_IDENTIFY_RMS = 0.004  # ~ -48 dBFS: blocks near-silence false positives
SILENT_RMS_THRESHOLD = MIN_IDENTIFY_RMS
MAX_SCAN_ATTEMPTS = 3
UNMATCHED_COOLDOWN_SEC = 12.0
PROVISIONAL_COOLDOWN_SEC = 18.0
FINGERPRINT_LOCK_SEC = 45.0
REGIME_RECHECK_DEBOUNCE_SEC = 10.0
FORCE_MIN_INTERVAL_SEC = 3.0
DEFAULT_SESSION_TTL_SEC = 300.0
DEFAULT_MAX_SESSIONS = 32


@dataclass
class _SessionTrackState:
    last_accessed: float
    last_regime_epoch: int = 0
    last_tab_title: Optional[str] = None
    tab_title_lookup_done_for: Optional[str] = None
    match: Optional[TrackMatch] = None
    cover_id: Optional[str] = None
    scan_attempts: int = 0
    last_attempt_at: float = 0.0
    next_allowed_at: float = 0.0


def _normalize_tab_title(raw_title: Optional[str]) -> Optional[str]:
    if not isinstance(raw_title, str):
        return None
    cleaned = " ".join(raw_title.split()).strip()
    return cleaned if cleaned else None


class TrackRecognitionService:
    """Orchestrates fingerprint recognition, tab-title fallback, cooldowns, and upgrades."""

    def __init__(
        self,
        shazam_provider: Optional[ShazamProvider] = None,
        catalog_provider: Optional[ItunesCatalogProvider] = None,
        cover_cache: Optional[CoverProxyCache] = None,
        clock: Callable[[], float] = time.monotonic,
        session_ttl_sec: float = DEFAULT_SESSION_TTL_SEC,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
    ) -> None:
        self._shazam = shazam_provider or ShazamProvider()
        self._catalog = catalog_provider or ItunesCatalogProvider()
        self.cover_cache = cover_cache or CoverProxyCache(clock=clock)
        self._clock = clock
        self.session_ttl_sec = float(session_ttl_sec)
        self.max_sessions = max(1, max_sessions)
        self._sessions: dict[str, _SessionTrackState] = {}

    def _evict_expired(self, now: float) -> None:
        expired = [
            sid
            for sid, state in self._sessions.items()
            if (now - state.last_accessed) > self.session_ttl_sec
        ]
        for sid in expired:
            del self._sessions[sid]

    def _get_or_create_state(self, session_id: str, now: float) -> _SessionTrackState:
        self._evict_expired(now)
        state = self._sessions.get(session_id)
        if state is None:
            if len(self._sessions) >= self.max_sessions:
                oldest_sid = min(
                    self._sessions,
                    key=lambda sid: self._sessions[sid].last_accessed,
                )
                del self._sessions[oldest_sid]
            state = _SessionTrackState(last_accessed=now)
            self._sessions[session_id] = state
        else:
            state.last_accessed = now
        return state

    def _cover_url_for(self, cover_id: Optional[str]) -> Optional[str]:
        return f"/api/cover/{cover_id}" if cover_id else None

    def _register_cover(self, url: Optional[str]) -> Optional[str]:
        cover_id = self.cover_cache.register_url(url)
        if isinstance(url, str) and url.strip() and cover_id is None:
            logger.warning("[cover] rejected artwork url=%r", url)
        return cover_id

    def _build_response(
        self,
        *,
        status: str,
        session_id: str,
        state: _SessionTrackState,
        cached: bool,
        next_retry_sec: Optional[int],
    ) -> IdentifyResponse:
        match = state.match
        is_provisional = bool(match is not None and match.source == "tab_title")
        can_upgrade = (
            (match is None or is_provisional)
            and state.scan_attempts < MAX_SCAN_ATTEMPTS
        )
        return IdentifyResponse(
            status=status,  # type: ignore[arg-type]
            source=match.source if match is not None else None,
            title=match.title if match is not None else None,
            artist=match.artist if match is not None else None,
            genre=match.genre if match is not None else None,
            cover_url=self._cover_url_for(state.cover_id) if match is not None else None,
            is_provisional=is_provisional,
            can_upgrade=can_upgrade,
            scan_attempts=state.scan_attempts,
            max_scan_attempts=MAX_SCAN_ATTEMPTS,
            next_retry_sec=next_retry_sec,
            cached=cached,
            session_id=session_id,
        )

    async def identify(
        self,
        *,
        session_id: str,
        samples: Optional[np.ndarray],
        sample_rate: int,
        duration_sec: float,
        regime_epoch: int,
        tab_title: Optional[str] = None,
        force: bool = False,
    ) -> IdentifyResponse:
        """Identifies the active track for a streaming session using hybrid recognition."""
        validated_id = validate_session_id(session_id)
        now = self._clock()
        state = self._get_or_create_state(validated_id, now)

        normalized_title = _normalize_tab_title(tab_title)
        title_changed = (
            normalized_title is not None
            and state.last_tab_title is not None
            and normalized_title != state.last_tab_title
        )
        regime_changed = regime_epoch > state.last_regime_epoch

        if title_changed:
            state.match = None
            state.cover_id = None
            state.scan_attempts = 0
            state.next_allowed_at = 0.0
            state.tab_title_lookup_done_for = None
        elif regime_changed:
            since_attempt = now - state.last_attempt_at
            if state.last_attempt_at == 0.0 or since_attempt >= REGIME_RECHECK_DEBOUNCE_SEC:
                state.scan_attempts = 0
                state.next_allowed_at = 0.0
                state.tab_title_lookup_done_for = None

        state.last_regime_epoch = max(state.last_regime_epoch, regime_epoch)
        if normalized_title is not None:
            state.last_tab_title = normalized_title

        has_audio = (
            samples is not None
            and samples.size > 0
            and sample_rate > 0
            and duration_sec >= MIN_IDENTIFY_DURATION_SEC
        )
        rms = 0.0
        is_silent = True
        if has_audio and samples is not None:
            rms = float(np.sqrt(np.mean(samples * samples)))
            is_silent = rms < SILENT_RMS_THRESHOLD

        def _finish(resp: IdentifyResponse) -> IdentifyResponse:
            logger.info(
                "[identify] session=%s dur=%.1fs rms=%.4f epoch=%d tab_title=%r force=%s -> status=%s source=%s attempts=%d/%d cover=%s title=%r artist=%r",
                validated_id,
                duration_sec,
                rms,
                regime_epoch,
                normalized_title,
                force,
                resp.status,
                resp.source,
                resp.scan_attempts,
                resp.max_scan_attempts,
                resp.cover_url is not None,
                resp.title,
                resp.artist,
            )
            return resp

        if not has_audio or is_silent:
            return _finish(
                self._build_response(
                    status="buffering",
                    session_id=validated_id,
                    state=state,
                    cached=False,
                    next_retry_sec=None,
                )
            )

        if force:
            since_last = now - state.last_attempt_at
            if state.last_attempt_at > 0.0 and since_last < FORCE_MIN_INTERVAL_SEC:
                remaining = max(1, int(math.ceil(FORCE_MIN_INTERVAL_SEC - since_last)))
                return _finish(
                    self._build_response(
                        status="cooldown",
                        session_id=validated_id,
                        state=state,
                        cached=True,
                        next_retry_sec=remaining,
                    )
                )
            state.scan_attempts = 0
            state.tab_title_lookup_done_for = None
        else:
            if (
                state.match is not None
                and state.match.source == "fingerprint"
                and now < state.next_allowed_at
            ):
                remaining = max(1, int(math.ceil(state.next_allowed_at - now)))
                return _finish(
                    self._build_response(
                        status="matched",
                        session_id=validated_id,
                        state=state,
                        cached=True,
                        next_retry_sec=remaining,
                    )
                )

            if (
                (state.match is None or state.match.source == "tab_title")
                and state.scan_attempts >= MAX_SCAN_ATTEMPTS
            ):
                return _finish(
                    self._build_response(
                        status="matched" if state.match is not None else "unmatched",
                        session_id=validated_id,
                        state=state,
                        cached=True,
                        next_retry_sec=None,
                    )
                )

            if now < state.next_allowed_at:
                remaining = max(1, int(math.ceil(state.next_allowed_at - now)))
                return _finish(
                    self._build_response(
                        status="cooldown",
                        session_id=validated_id,
                        state=state,
                        cached=True,
                        next_retry_sec=remaining,
                    )
                )

        # Execute recognition cascade
        state.last_attempt_at = now
        state.scan_attempts = min(MAX_SCAN_ATTEMPTS, state.scan_attempts + 1)

        assert samples is not None
        fp_match = await self._shazam.recognize(samples, sample_rate)
        if fp_match is not None:
            if not fp_match.genre or not fp_match.cover_url:
                fp_match = await self._catalog.enrich_match(fp_match)
            cover_id = self._register_cover(fp_match.cover_url)
            if cover_id is None:
                enriched = await self._catalog.enrich_match(
                    TrackMatch(
                        title=fp_match.title,
                        artist=fp_match.artist,
                        genre=fp_match.genre,
                        cover_url=None,
                        source="fingerprint",
                    )
                )
                if enriched.cover_url or (enriched.genre and not fp_match.genre):
                    fp_match = enriched
                cover_id = self._register_cover(fp_match.cover_url)
            state.match = fp_match
            state.cover_id = cover_id
            state.next_allowed_at = now + FINGERPRINT_LOCK_SEC
            return _finish(
                self._build_response(
                    status="matched",
                    session_id=validated_id,
                    state=state,
                    cached=False,
                    next_retry_sec=int(FINGERPRINT_LOCK_SEC),
                )
            )

        effective_title = normalized_title or state.last_tab_title
        if effective_title and state.tab_title_lookup_done_for != effective_title:
            state.tab_title_lookup_done_for = effective_title
            tab_match = await self._catalog.lookup_by_tab_title(effective_title)
            if tab_match is not None:
                state.match = tab_match
                state.cover_id = self._register_cover(tab_match.cover_url)

        if state.match is not None and state.match.source == "tab_title":
            can_retry = state.scan_attempts < MAX_SCAN_ATTEMPTS
            state.next_allowed_at = (
                now + PROVISIONAL_COOLDOWN_SEC if can_retry else now
            )
            return _finish(
                self._build_response(
                    status="matched",
                    session_id=validated_id,
                    state=state,
                    cached=False,
                    next_retry_sec=int(PROVISIONAL_COOLDOWN_SEC) if can_retry else None,
                )
            )

        can_retry = state.scan_attempts < MAX_SCAN_ATTEMPTS
        state.next_allowed_at = now + UNMATCHED_COOLDOWN_SEC if can_retry else now
        return _finish(
            self._build_response(
                status="unmatched",
                session_id=validated_id,
                state=state,
                cached=False,
                next_retry_sec=int(UNMATCHED_COOLDOWN_SEC) if can_retry else None,
            )
        )

    def clear_session(self, session_id: str) -> bool:
        """Removes recognition state for session_id, returning True if it existed."""
        validated_id = validate_session_id(session_id)
        return self._sessions.pop(validated_id, None) is not None

    def clear_all(self) -> None:
        """Removes all recognition session states."""
        self._sessions.clear()

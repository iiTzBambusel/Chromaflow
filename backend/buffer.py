"""Thread-safe sliding-window ring buffer and session management for streaming audio."""

from dataclasses import dataclass, field
import re
import threading
import time
from typing import Callable, Optional

import numpy as np

from backend.dsp import AnalysisResult, StreamSmoother

SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
DEFAULT_WINDOW_DURATION_SEC = 10.0
DEFAULT_SESSION_TTL_SEC = 300.0
DEFAULT_MAX_SESSIONS = 32
SILENT_BOUNDARY_MIN_SEC = 0.9
SILENT_BOUNDARY_RMS = 1e-4
LEADING_SILENCE_TRIM_MIN_SEC = 0.1


class SessionValidationError(ValueError):
    """Raised when a streaming session identifier violates format constraints."""


def validate_session_id(session_id: str) -> str:
    """Validates a streaming session identifier and returns it unchanged.

    Args:
        session_id: Client-provided session identifier (e.g. tab or stream ID).

    Returns:
        The validated session_id string.

    Raises:
        SessionValidationError: If session_id is not a string or does not match
            1-64 characters from [A-Za-z0-9._:-].
    """
    if not isinstance(session_id, str) or not SESSION_ID_PATTERN.fullmatch(session_id):
        raise SessionValidationError(
            "Invalid session_id. Use 1-64 characters from [A-Za-z0-9._:-]."
        )
    return session_id


class AudioRingBuffer:
    """Fixed-capacity circular buffer holding the most recent mono Float32 samples."""

    def __init__(
        self,
        sample_rate: int,
        max_duration_sec: float = DEFAULT_WINDOW_DURATION_SEC,
    ) -> None:
        if sample_rate <= 0:
            raise ValueError(f"Sample rate must be positive, got {sample_rate}.")
        if max_duration_sec <= 0:
            raise ValueError(f"Max duration must be positive, got {max_duration_sec}.")

        self.sample_rate = sample_rate
        self.max_duration_sec = float(max_duration_sec)
        self.capacity = max(1, int(round(self.max_duration_sec * sample_rate)))
        self._buffer = np.zeros(self.capacity, dtype=np.float32)
        self._write_pos = 0
        self._size = 0

    @property
    def size(self) -> int:
        """Number of valid samples currently stored in the ring buffer."""
        return self._size

    @property
    def is_full(self) -> bool:
        """Whether the ring buffer has reached its full capacity."""
        return self._size == self.capacity

    @property
    def duration_sec(self) -> float:
        """Duration of valid buffered audio in seconds (rounded to milliseconds)."""
        return round(self._size / float(self.sample_rate), 3)

    def append(self, samples: np.ndarray) -> None:
        """Appends 1D mono audio samples, overwriting oldest data when full."""
        if not isinstance(samples, np.ndarray) or samples.ndim != 1:
            raise ValueError("Audio samples must be a 1D NumPy ndarray.")

        chunk = np.asarray(samples, dtype=np.float32)
        n = chunk.size
        if n == 0:
            return

        if n >= self.capacity:
            self._buffer[:] = chunk[-self.capacity :]
            self._write_pos = 0
            self._size = self.capacity
            return

        first_part = min(n, self.capacity - self._write_pos)
        self._buffer[self._write_pos : self._write_pos + first_part] = chunk[:first_part]
        remaining = n - first_part
        if remaining > 0:
            self._buffer[:remaining] = chunk[first_part:]

        self._write_pos = (self._write_pos + n) % self.capacity
        self._size = min(self.capacity, self._size + n)

    def get_samples(self) -> np.ndarray:
        """Returns a chronological 1D Float32 copy of all currently buffered samples."""
        if self._size == 0:
            return np.empty(0, dtype=np.float32)
        if self._size < self.capacity:
            return self._buffer[: self._size].copy()
        if self._write_pos == 0:
            return self._buffer.copy()
        return np.concatenate(
            (self._buffer[self._write_pos :], self._buffer[: self._write_pos])
        )

    def clear(self) -> None:
        """Resets all buffered audio and pointers back to an empty state."""
        self._buffer.fill(0.0)
        self._write_pos = 0
        self._size = 0


@dataclass
class _SessionEntry:
    """Internal container tracking a session's ring buffer, smoother, and last access timestamp."""

    buffer: AudioRingBuffer
    last_accessed: float
    smoother: StreamSmoother = field(default_factory=StreamSmoother)


class AudioBufferManager:
    """Thread-safe manager maintaining per-session sliding-window audio buffers."""

    def __init__(
        self,
        default_max_duration_sec: float = DEFAULT_WINDOW_DURATION_SEC,
        session_ttl_sec: float = DEFAULT_SESSION_TTL_SEC,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if default_max_duration_sec <= 0:
            raise ValueError(
                f"Default max duration must be positive, got {default_max_duration_sec}."
            )
        if session_ttl_sec <= 0:
            raise ValueError(f"Session TTL must be positive, got {session_ttl_sec}.")
        if max_sessions < 1:
            raise ValueError(f"max_sessions must be at least 1, got {max_sessions}.")

        self.default_max_duration_sec = float(default_max_duration_sec)
        self.session_ttl_sec = float(session_ttl_sec)
        self.max_sessions = max_sessions
        self._clock = clock
        self._sessions: dict[str, _SessionEntry] = {}
        self._lock = threading.Lock()

    def _evict_expired_locked(self, now: float) -> None:
        """Removes sessions whose inactivity exceeds session_ttl_sec (caller holds lock)."""
        expired_ids = [
            sid
            for sid, entry in self._sessions.items()
            if (now - entry.last_accessed) > self.session_ttl_sec
        ]
        for sid in expired_ids:
            del self._sessions[sid]

    def append_and_snapshot(
        self,
        session_id: str,
        samples: np.ndarray,
        sample_rate: int,
        reset: bool = False,
    ) -> tuple[np.ndarray, int, float]:
        """Appends a chunk to the session's ring buffer and returns an immutable snapshot.

        Automatically resets the session buffer if reset=True or if the incoming
        sample_rate differs from the session's existing buffer. Evicts expired
        sessions and, when at capacity, evicts the least-recently-used session.

        Returns:
            Tuple of (snapshot_samples, sample_rate, buffered_duration_sec).
        """
        validated_id = validate_session_id(session_id)
        if sample_rate <= 0:
            raise ValueError(f"Sample rate must be positive, got {sample_rate}.")
        if not isinstance(samples, np.ndarray) or samples.ndim != 1:
            raise ValueError("Audio samples must be a 1D NumPy ndarray.")

        with self._lock:
            now = self._clock()
            self._evict_expired_locked(now)

            entry = self._sessions.get(validated_id)
            if entry is None or reset or entry.buffer.sample_rate != sample_rate:
                if entry is None and len(self._sessions) >= self.max_sessions:
                    oldest_id = min(
                        self._sessions,
                        key=lambda sid: self._sessions[sid].last_accessed,
                    )
                    del self._sessions[oldest_id]

                entry = _SessionEntry(
                    buffer=AudioRingBuffer(
                        sample_rate=sample_rate,
                        max_duration_sec=self.default_max_duration_sec,
                    ),
                    last_accessed=now,
                )
                self._sessions[validated_id] = entry

            chunk_f32 = np.asarray(samples, dtype=np.float32)
            if chunk_f32.size > 0:
                chunk_rms = float(np.sqrt(np.mean(chunk_f32 * chunk_f32)))
                if chunk_rms < SILENT_BOUNDARY_RMS:
                    min_silent_samples = int(round(SILENT_BOUNDARY_MIN_SEC * sample_rate))
                    if entry.buffer.size == 0 or chunk_f32.size >= min_silent_samples:
                        entry.buffer.clear()
                        entry.smoother.reset()
                        entry.last_accessed = now
                        return (
                            chunk_f32.copy(),
                            sample_rate,
                            round(chunk_f32.size / float(sample_rate), 3),
                        )

                if entry.buffer.size == 0:
                    active = np.flatnonzero(np.abs(chunk_f32) >= SILENT_BOUNDARY_RMS)
                    min_trim_samples = int(round(LEADING_SILENCE_TRIM_MIN_SEC * sample_rate))
                    if active.size > 0 and int(active[0]) >= min_trim_samples:
                        chunk_f32 = chunk_f32[int(active[0]) :]

            entry.buffer.append(chunk_f32)
            entry.last_accessed = now
            return entry.buffer.get_samples(), sample_rate, entry.buffer.duration_sec

    def smooth_session_result(
        self,
        session_id: str,
        result: AnalysisResult,
        key_scores: tuple[float, ...] | None = None,
    ) -> AnalysisResult:
        """Applies per-session temporal smoothing and hysteresis under the manager lock."""
        validated_id = validate_session_id(session_id)
        with self._lock:
            entry = self._sessions.get(validated_id)
            if entry is None:
                return result
            return entry.smoother.update(result, key_scores=key_scores)

    def get_session_snapshot(
        self,
        session_id: str,
    ) -> Optional[tuple[np.ndarray, int, float, int]]:
        """Returns (samples, sample_rate, duration_sec, regime_epoch) without mutating the buffer."""
        validated_id = validate_session_id(session_id)
        with self._lock:
            self._evict_expired_locked(self._clock())
            entry = self._sessions.get(validated_id)
            if entry is None:
                return None
            return (
                entry.buffer.get_samples(),
                entry.buffer.sample_rate,
                entry.buffer.duration_sec,
                entry.smoother.regime_epoch,
            )

    def get_session_regime_epoch(self, session_id: str) -> int:
        """Returns the current regime_epoch for session_id, or 0 if not found."""
        validated_id = validate_session_id(session_id)
        with self._lock:
            entry = self._sessions.get(validated_id)
            if entry is None:
                return 0
            return entry.smoother.regime_epoch

    def clear_session(self, session_id: str) -> bool:
        """Deletes a single session buffer if present, returning True if it existed."""
        validated_id = validate_session_id(session_id)
        with self._lock:
            self._evict_expired_locked(self._clock())
            return self._sessions.pop(validated_id, None) is not None

    def clear_all(self) -> None:
        """Removes all active session buffers."""
        with self._lock:
            self._sessions.clear()

    @property
    def active_session_count(self) -> int:
        """Returns the number of currently non-expired sessions."""
        with self._lock:
            self._evict_expired_locked(self._clock())
            return len(self._sessions)

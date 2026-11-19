"""Unit tests for AudioRingBuffer and AudioBufferManager in backend/buffer.py."""

import numpy as np
import pytest

from backend.buffer import (
    AudioBufferManager,
    AudioRingBuffer,
    SessionValidationError,
    validate_session_id,
)


class _FakeClock:
    """Deterministic monotonic clock helper for TTL and LRU tests."""

    def __init__(self, initial: float = 1000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestAudioRingBuffer:
    """Tests circular NumPy buffer behavior, wrap-around, and validation."""

    def test_empty_buffer_state(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=1.0)
        assert buf.capacity == 10
        assert buf.size == 0
        assert not buf.is_full
        assert buf.duration_sec == 0.0

        snap = buf.get_samples()
        assert snap.dtype == np.float32
        assert snap.size == 0

    def test_sequential_append_under_capacity(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=1.0)
        buf.append(np.array([1.0, 2.0, 3.0], dtype=np.float32))
        buf.append(np.array([4.0, 5.0], dtype=np.float32))

        assert buf.size == 5
        assert not buf.is_full
        assert buf.duration_sec == 0.5
        np.testing.assert_array_equal(
            buf.get_samples(),
            np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float32),
        )

    def test_exact_capacity_wrap_aligns_write_pos_to_zero(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=1.0)
        data = np.arange(10, dtype=np.float32)
        buf.append(data)

        assert buf.size == 10
        assert buf.is_full
        assert buf._write_pos == 0
        assert buf.duration_sec == 1.0
        np.testing.assert_array_equal(buf.get_samples(), data)

    def test_multiple_wrap_arounds_preserve_chronological_order(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=0.5)  # capacity = 5
        buf.append(np.array([0.0, 1.0, 2.0], dtype=np.float32))
        buf.append(np.array([3.0, 4.0, 5.0, 6.0], dtype=np.float32))
        buf.append(np.array([7.0, 8.0, 9.0, 10.0], dtype=np.float32))

        assert buf.size == 5
        assert buf.is_full
        assert buf.duration_sec == 0.5
        np.testing.assert_array_equal(
            buf.get_samples(),
            np.array([6.0, 7.0, 8.0, 9.0, 10.0], dtype=np.float32),
        )

    def test_oversized_chunk_keeps_most_recent_capacity_samples(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=0.5)  # capacity = 5
        buf.append(np.array([99.0, 98.0], dtype=np.float32))
        oversized = np.arange(12, dtype=np.float32)
        buf.append(oversized)

        assert buf.size == 5
        assert buf.is_full
        assert buf._write_pos == 0
        np.testing.assert_array_equal(
            buf.get_samples(),
            np.array([7.0, 8.0, 9.0, 10.0, 11.0], dtype=np.float32),
        )

    def test_empty_chunk_append_is_noop(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=1.0)
        buf.append(np.array([1.0, 2.0], dtype=np.float32))
        buf.append(np.empty(0, dtype=np.float32))

        assert buf.size == 2
        np.testing.assert_array_equal(
            buf.get_samples(), np.array([1.0, 2.0], dtype=np.float32)
        )

    def test_clear_resets_buffer_to_empty(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=0.5)
        buf.append(np.arange(5, dtype=np.float32))
        buf.clear()

        assert buf.size == 0
        assert not buf.is_full
        assert buf._write_pos == 0
        assert buf.duration_sec == 0.0
        assert buf.get_samples().size == 0

    def test_get_samples_returns_defensive_copy(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=0.5)
        buf.append(np.array([1.0, 2.0, 3.0], dtype=np.float32))

        snap = buf.get_samples()
        snap[0] = 999.0

        np.testing.assert_array_equal(
            buf.get_samples(), np.array([1.0, 2.0, 3.0], dtype=np.float32)
        )

    @pytest.mark.parametrize(
        "sample_rate, max_duration_sec",
        [(0, 1.0), (-44100, 1.0), (44100, 0.0), (44100, -2.0)],
    )
    def test_rejects_invalid_constructor_args(
        self, sample_rate: int, max_duration_sec: float
    ):
        with pytest.raises(ValueError):
            AudioRingBuffer(sample_rate=sample_rate, max_duration_sec=max_duration_sec)

    def test_rejects_non_1d_or_non_ndarray_append(self):
        buf = AudioRingBuffer(sample_rate=10, max_duration_sec=1.0)
        with pytest.raises(ValueError, match="1D NumPy ndarray"):
            buf.append([1.0, 2.0])  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="1D NumPy ndarray"):
            buf.append(np.ones((2, 2), dtype=np.float32))


class TestAudioBufferManager:
    """Tests session isolation, resets, TTL expiration, LRU eviction, and ID validation."""

    def test_session_isolation_across_ids(self):
        clock = _FakeClock()
        manager = AudioBufferManager(default_max_duration_sec=2.0, clock=clock)

        s1, sr1, d1 = manager.append_and_snapshot(
            "tab-1", np.ones(100, dtype=np.float32), sample_rate=100
        )
        s2, sr2, d2 = manager.append_and_snapshot(
            "tab-2", np.full(50, 2.0, dtype=np.float32), sample_rate=100
        )

        assert manager.active_session_count == 2
        assert sr1 == 100 and sr2 == 100
        assert d1 == 1.0 and d2 == 0.5
        assert np.all(s1 == 1.0)
        assert np.all(s2 == 2.0)

    def test_sample_rate_change_resets_session_buffer(self):
        manager = AudioBufferManager(default_max_duration_sec=2.0)
        manager.append_and_snapshot(
            "tab-1", np.ones(100, dtype=np.float32), sample_rate=100
        )
        snap, sr, dur = manager.append_and_snapshot(
            "tab-1", np.full(50, 3.0, dtype=np.float32), sample_rate=200
        )

        assert sr == 200
        assert dur == 0.25
        assert snap.size == 50
        assert np.all(snap == 3.0)

    def test_explicit_reset_clears_previous_samples(self):
        manager = AudioBufferManager(default_max_duration_sec=5.0)
        manager.append_and_snapshot(
            "tab-1", np.ones(200, dtype=np.float32), sample_rate=100
        )
        snap, _, dur = manager.append_and_snapshot(
            "tab-1", np.full(50, 5.0, dtype=np.float32), sample_rate=100, reset=True
        )

        assert dur == 0.5
        assert snap.size == 50
        assert np.all(snap == 5.0)

    def test_clear_session_and_clear_all(self):
        manager = AudioBufferManager()
        assert manager.clear_session("missing") is False

        manager.append_and_snapshot("tab-1", np.ones(10, dtype=np.float32), 100)
        manager.append_and_snapshot("tab-2", np.ones(10, dtype=np.float32), 100)
        assert manager.active_session_count == 2

        assert manager.clear_session("tab-1") is True
        assert manager.clear_session("tab-1") is False
        assert manager.active_session_count == 1

        manager.clear_all()
        assert manager.active_session_count == 0

    def test_ttl_expiration_evicts_inactive_sessions(self):
        clock = _FakeClock(initial=100.0)
        manager = AudioBufferManager(session_ttl_sec=60.0, clock=clock)

        manager.append_and_snapshot("tab-old", np.ones(10, dtype=np.float32), 100)
        clock.advance(40.0)
        manager.append_and_snapshot("tab-fresh", np.ones(10, dtype=np.float32), 100)
        assert manager.active_session_count == 2

        clock.advance(25.0)  # tab-old inactive 65s (> 60s), tab-fresh inactive 25s
        assert manager.active_session_count == 1
        assert manager.clear_session("tab-old") is False
        assert manager.clear_session("tab-fresh") is True

    def test_max_sessions_evicts_least_recently_used(self):
        clock = _FakeClock(initial=0.0)
        manager = AudioBufferManager(max_sessions=2, clock=clock)

        manager.append_and_snapshot("tab-a", np.ones(10, dtype=np.float32), 100)
        clock.advance(1.0)
        manager.append_and_snapshot("tab-b", np.ones(10, dtype=np.float32), 100)
        clock.advance(1.0)
        # Touch tab-a so tab-b becomes the least-recently-used session
        manager.append_and_snapshot("tab-a", np.ones(10, dtype=np.float32), 100)
        clock.advance(1.0)
        manager.append_and_snapshot("tab-c", np.ones(10, dtype=np.float32), 100)

        assert manager.active_session_count == 2
        assert manager.clear_session("tab-b") is False
        assert manager.clear_session("tab-a") is True
        assert manager.clear_session("tab-c") is True

    @pytest.mark.parametrize(
        "bad_id",
        ["", "   ", "a" * 65, "bad/id", "bad id", "tab?1", "tab\n1"],
    )
    def test_rejects_invalid_session_ids(self, bad_id: str):
        manager = AudioBufferManager()
        with pytest.raises(SessionValidationError):
            validate_session_id(bad_id)
        with pytest.raises(SessionValidationError):
            manager.append_and_snapshot(bad_id, np.ones(10, dtype=np.float32), 100)
        with pytest.raises(SessionValidationError):
            manager.clear_session(bad_id)

    def test_accepts_valid_session_id_characters(self):
        assert validate_session_id("tab-1_youtube:stream.01") == "tab-1_youtube:stream.01"

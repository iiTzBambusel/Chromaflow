"""Unit tests for temporal smoothing and hysteresis in backend/dsp/smoother.py."""

from typing import Optional

from backend.dsp import AnalysisResult, KEY_LABELS, StreamSmoother

_KEY_TO_IDX = {label: idx for idx, label in enumerate(KEY_LABELS)}


def _make_scores(
    winner: str,
    winner_score: float = 0.80,
    runner_up: Optional[str] = None,
    runner_up_score: float = 0.65,
    base: float = 0.10,
) -> tuple[float, ...]:
    vec = [base] * len(KEY_LABELS)
    vec[_KEY_TO_IDX[winner]] = winner_score
    if runner_up is not None:
        vec[_KEY_TO_IDX[runner_up]] = runner_up_score
    return tuple(vec)


def _make_result(
    *,
    status: str = "ok",
    bpm: Optional[float] = 128.0,
    key: Optional[str] = "A Minor",
    key_confidence: float = 0.80,
    bpm_confidence: float = 0.82,
    duration: float = 5.0,
    sample_rate: int = 22050,
) -> AnalysisResult:
    combined = round(0.5 * (key_confidence + bpm_confidence), 4)
    return AnalysisResult(
        status=status,  # type: ignore[arg-type]
        bpm=bpm,
        key=key,
        confidence=combined,
        key_confidence=key_confidence,
        bpm_confidence=bpm_confidence,
        duration=duration,
        sample_rate=sample_rate,
    )


class TestKeySmoothingAndHysteresis:
    """Verifies key glitch suppression, relative-key stability, and clean track switches."""

    def test_suppresses_single_key_glitch(self):
        smoother = StreamSmoother()
        s_am = _make_scores("A Minor", 0.85, "C Major", 0.55)
        s_dm = _make_scores("D Minor", 0.82, "A Minor", 0.25)

        r1 = smoother.update(_make_result(key="A Minor"), key_scores=s_am)
        r2 = smoother.update(_make_result(key="A Minor"), key_scores=s_am)
        r_glitch = smoother.update(_make_result(key="D Minor"), key_scores=s_dm)
        r_recover = smoother.update(_make_result(key="A Minor"), key_scores=s_am)

        assert r1.key == "A Minor"
        assert r2.key == "A Minor"
        assert r_glitch.key == "A Minor"
        assert r_recover.key == "A Minor"

    def test_relative_key_boundary_hysteresis_prevents_flip_flop(self):
        smoother = StreamSmoother()
        s_am = _make_scores("A Minor", 0.72, "C Major", 0.68)
        smoother.update(_make_result(key="A Minor"), key_scores=s_am)
        smoother.update(_make_result(key="A Minor"), key_scores=s_am)

        # C Major edges ahead by only 0.02 (< key_switch_margin=0.05) -> stays locked on A Minor
        s_cm_close = _make_scores("C Major", 0.71, "A Minor", 0.69)
        for _ in range(4):
            res = smoother.update(_make_result(key="C Major"), key_scores=s_cm_close)
            assert res.key == "A Minor"

    def test_switches_key_after_consistent_track_change(self):
        smoother = StreamSmoother()
        s_am = _make_scores("A Minor", 0.85, "C Major", 0.50)
        smoother.update(_make_result(key="A Minor"), key_scores=s_am)
        smoother.update(_make_result(key="A Minor"), key_scores=s_am)

        s_dm = _make_scores("D Minor", 0.84, "A Minor", 0.20)
        during_first = smoother.update(_make_result(key="D Minor"), key_scores=s_dm)
        after_second = smoother.update(_make_result(key="D Minor"), key_scores=s_dm)

        assert during_first.key == "A Minor"
        assert after_second.key == "D Minor"


class TestBpmSmoothingAndOctaveLock:
    """Verifies half-/double-time rejection, intentional octave transitions, and song changes."""

    def test_rejects_transient_half_and_double_time_flips_then_accepts_confirmed_shift(self):
        smoother = StreamSmoother()
        for val in (128.0, 128.2, 127.9):
            res = smoother.update(_make_result(bpm=val))
            assert 127.5 <= res.bpm <= 128.5

        # Single and double half-time / double-time glitches fold back to ~128 BPM
        flip_half_1 = smoother.update(_make_result(bpm=64.1))
        flip_half_2 = smoother.update(_make_result(bpm=63.9))
        assert 127.0 <= flip_half_1.bpm <= 129.0
        assert 127.0 <= flip_half_2.bpm <= 129.0

        # Return to 128 resets octave streak; test double-time rejection too
        back = smoother.update(_make_result(bpm=128.1))
        flip_double = smoother.update(_make_result(bpm=256.2))
        assert 127.0 <= back.bpm <= 129.0
        assert 127.0 <= flip_double.bpm <= 129.0

        # 4 consecutive half-time frames confirm an intentional octave shift
        smoother.update(_make_result(bpm=128.0))
        c1 = smoother.update(_make_result(bpm=64.0))
        c2 = smoother.update(_make_result(bpm=64.1))
        c3 = smoother.update(_make_result(bpm=64.0))
        c4 = smoother.update(_make_result(bpm=64.0))
        assert c1.bpm >= 120.0
        assert c2.bpm >= 120.0
        assert c3.bpm >= 120.0
        assert c4.bpm == 64.0

    def test_rejects_two_thirds_and_three_halves_metrical_drops(self):
        smoother = StreamSmoother()
        for val in (121.0, 121.2, 120.9):
            smoother.update(_make_result(bpm=val))

        # 121 -> 81 BPM (2/3x subharmonic) folds back to ~121 BPM
        drop_2_3 = smoother.update(_make_result(bpm=81.0))
        assert 120.0 <= drop_2_3.bpm <= 122.0

        # 170 BPM track: transient drops to 86 (1/2x) or 115 (2/3x) fold back to ~170 BPM
        smoother.reset()
        for val in (170.0, 170.1, 169.9):
            smoother.update(_make_result(bpm=val))
        assert 168.5 <= smoother.update(_make_result(bpm=86.0)).bpm <= 171.5
        assert 168.5 <= smoother.update(_make_result(bpm=115.0)).bpm <= 171.5

        # 81 BPM track: transient jump to 121.5 (3/2x) folds back to ~81 BPM
        smoother.reset()
        for val in (81.0, 81.1, 80.9):
            smoother.update(_make_result(bpm=val))
        assert 80.0 <= smoother.update(_make_result(bpm=121.5)).bpm <= 82.0

    def test_coordinated_key_switch_bypasses_double_time_trap(self):
        smoother = StreamSmoother()
        s_am = _make_scores("A Minor", 0.85, "C Major", 0.45)
        for _ in range(3):
            smoother.update(_make_result(bpm=90.0, key="A Minor"), key_scores=s_am)

        # Song switch to 170 BPM (near 2x of 90) + G Major:
        # On 2nd consistent frame, key switch triggers immediate BPM regime switch to 170 BPM
        # and resets confidence EMAs so depressed transition confidence does not linger
        s_gm = _make_scores("G Major", 0.88, "E Minor", 0.40)
        f1 = smoother.update(
            _make_result(
                bpm=170.0,
                key="G Major",
                key_confidence=0.25,
                bpm_confidence=0.22,
            ),
            key_scores=s_gm,
        )
        f2 = smoother.update(
            _make_result(
                bpm=170.0,
                key="G Major",
                key_confidence=0.86,
                bpm_confidence=0.88,
            ),
            key_scores=s_gm,
        )
        assert f1.key == "A Minor"
        assert f2.key == "G Major"
        assert f2.bpm == 170.0
        assert f2.key_confidence == 0.86
        assert f2.bpm_confidence == 0.88

    def test_ignores_single_wild_outlier_and_tracks_real_song_change(self):
        smoother = StreamSmoother()
        for val in (128.0, 128.1, 127.9):
            smoother.update(_make_result(bpm=val))

        outlier = smoother.update(_make_result(bpm=153.0))
        assert outlier.bpm == 128.0

        # Real song change to 140 BPM: confirmed on 2nd consistent frame
        step1 = smoother.update(_make_result(bpm=140.0))
        step2 = smoother.update(_make_result(bpm=140.2))
        assert step1.bpm == 128.0
        assert step2.bpm == 140.1


class TestLifecycleAndConfidenceHolds:
    """Verifies low-confidence holds, buffering frames, silent resets, and manual reset."""

    def test_low_confidence_breakdown_holds_locked_key_and_bpm(self):
        smoother = StreamSmoother()
        s_am = _make_scores("A Minor", 0.85, "C Major", 0.45)
        smoother.update(_make_result(bpm=128.0, key="A Minor"), key_scores=s_am)

        s_noisy = _make_scores("F# Major", 0.25, "A Minor", 0.22)
        held = smoother.update(
            _make_result(
                bpm=96.0,
                key="F# Major",
                key_confidence=0.08,
                bpm_confidence=0.05,
            ),
            key_scores=s_noisy,
        )
        assert held.key == "A Minor"
        assert held.bpm == 128.0

    def test_buffering_and_silent_reset_behavior(self):
        smoother = StreamSmoother()
        s_am = _make_scores("A Minor", 0.85, "C Major", 0.45)
        buf_res = smoother.update(
            _make_result(status="buffering", bpm=None, key="A Minor", bpm_confidence=0.0),
            key_scores=s_am,
        )
        assert buf_res.status == "buffering"
        assert buf_res.bpm is None
        assert buf_res.key == "A Minor"

        smoother.update(_make_result(bpm=128.0, key="A Minor"), key_scores=s_am)
        silent_res = smoother.update(
            _make_result(
                status="silent",
                bpm=None,
                key=None,
                key_confidence=0.0,
                bpm_confidence=0.0,
            )
        )
        assert silent_res.status == "silent"

        # After silence reset, a brand-new track locks immediately on the first frame
        s_gm = _make_scores("G Major", 0.88, "E Minor", 0.50)
        new_track = smoother.update(
            _make_result(bpm=140.0, key="G Major"),
            key_scores=s_gm,
        )
        assert new_track.key == "G Major"
        assert new_track.bpm == 140.0

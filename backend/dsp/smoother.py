"""Temporal smoothing and hysteresis for live streaming BPM and musical key estimates."""

from collections import deque
from statistics import median
from typing import Optional

import numpy as np

from backend.dsp.analyzer import AnalysisResult
from backend.dsp.key_detector import KEY_LABELS

_KEY_TO_INDEX: dict[str, int] = {label: idx for idx, label in enumerate(KEY_LABELS)}


class StreamSmoother:
    """Stateful per-session smoother reducing live BPM/key jitter and octave flips."""

    def __init__(
        self,
        bpm_window_size: int = 5,
        bpm_ema_alpha: float = 0.4,
        bpm_octave_tolerance: float = 0.06,
        bpm_octave_confirm_count: int = 4,
        bpm_regime_tolerance: float = 0.04,
        bpm_regime_confirm_count: int = 2,
        bpm_display_deadband: float = 0.35,
        min_bpm_confidence: float = 0.15,
        key_ema_alpha: float = 0.45,
        key_switch_confirm_count: int = 2,
        key_switch_margin: float = 0.05,
        key_strong_override_margin: float = 0.18,
        min_key_confidence: float = 0.20,
        confidence_ema_alpha: float = 0.5,
    ) -> None:
        if bpm_window_size < 1:
            raise ValueError(f"bpm_window_size must be >= 1, got {bpm_window_size}.")
        self.bpm_window_size = bpm_window_size
        self.bpm_ema_alpha = bpm_ema_alpha
        self.bpm_octave_tolerance = bpm_octave_tolerance
        self.bpm_octave_confirm_count = bpm_octave_confirm_count
        self.bpm_regime_tolerance = bpm_regime_tolerance
        self.bpm_regime_confirm_count = bpm_regime_confirm_count
        self.bpm_display_deadband = bpm_display_deadband
        self.min_bpm_confidence = min_bpm_confidence

        self.key_ema_alpha = key_ema_alpha
        self.key_switch_confirm_count = key_switch_confirm_count
        self.key_switch_margin = key_switch_margin
        self.key_strong_override_margin = key_strong_override_margin
        self.min_key_confidence = min_key_confidence
        self.confidence_ema_alpha = confidence_ema_alpha

        self._bpm_history: deque[float] = deque(maxlen=self.bpm_window_size)
        self._locked_bpm: Optional[float] = None
        self._bpm_ema: Optional[float] = None
        self._bpm_conf_ema: Optional[float] = None
        self._octave_candidate_ratio: Optional[float] = None
        self._octave_candidate_count: int = 0
        self._regime_candidates: list[float] = []

        self._key_score_ema: Optional[np.ndarray] = None
        self._locked_key: Optional[str] = None
        self._key_challenger: Optional[str] = None
        self._key_challenger_count: int = 0
        self._key_conf_ema: Optional[float] = None
        self._regime_epoch: int = 0

    @property
    def regime_epoch(self) -> int:
        """Monotonic counter incremented whenever a track/regime switch or silence reset occurs."""
        return self._regime_epoch

    def reset(self) -> None:
        """Clears all accumulated BPM, key, octave, and confidence smoothing state."""
        had_active_lock = self._locked_key is not None or self._locked_bpm is not None
        self._bpm_history.clear()
        self._locked_bpm = None
        self._bpm_ema = None
        self._bpm_conf_ema = None
        self._octave_candidate_ratio = None
        self._octave_candidate_count = 0
        self._regime_candidates.clear()

        self._key_score_ema = None
        self._locked_key = None
        self._key_challenger = None
        self._key_challenger_count = 0
        self._key_conf_ema = None
        if had_active_lock:
            self._regime_epoch += 1

    def _update_conf_ema(self, prev: Optional[float], current: float) -> float:
        if prev is None:
            return current
        return self.confidence_ema_alpha * current + (1.0 - self.confidence_ema_alpha) * prev

    def _smooth_key(
        self,
        raw_key: Optional[str],
        raw_key_conf: float,
        key_scores: Optional[tuple[float, ...]],
    ) -> tuple[Optional[str], float, bool]:
        if raw_key is None:
            return self._locked_key, round(self._key_conf_ema or 0.0, 4), False

        self._key_conf_ema = self._update_conf_ema(self._key_conf_ema, raw_key_conf)
        smoothed_conf = round(max(0.0, min(1.0, self._key_conf_ema)), 4)

        has_score_vec = key_scores is not None and len(key_scores) == len(KEY_LABELS)
        score_vec: Optional[np.ndarray] = None
        if has_score_vec:
            score_vec = np.asarray(key_scores, dtype=np.float64)
            if self._key_score_ema is None:
                self._key_score_ema = score_vec.copy()
            else:
                self._key_score_ema = (
                    self.key_ema_alpha * score_vec
                    + (1.0 - self.key_ema_alpha) * self._key_score_ema
                )

        if self._locked_key is None:
            if raw_key_conf >= self.min_key_confidence:
                self._locked_key = raw_key
                self._key_challenger = None
                self._key_challenger_count = 0
                return self._locked_key, smoothed_conf, False
            return raw_key, smoothed_conf, False

        if raw_key_conf < self.min_key_confidence:
            self._key_challenger = None
            self._key_challenger_count = 0
            return self._locked_key, smoothed_conf, False

        if score_vec is not None and self._key_score_ema is not None:
            locked_idx = _KEY_TO_INDEX.get(self._locked_key)
            raw_best_idx = int(np.argmax(score_vec))
            raw_best_key = KEY_LABELS[raw_best_idx]
            ema_best_idx = int(np.argmax(self._key_score_ema))
            ema_best_key = KEY_LABELS[ema_best_idx]

            if locked_idx is None or raw_best_key == self._locked_key:
                self._key_challenger = None
                self._key_challenger_count = 0
                return self._locked_key, smoothed_conf, False

            if raw_best_key == self._key_challenger:
                self._key_challenger_count += 1
            else:
                self._key_challenger = raw_best_key
                self._key_challenger_count = 1

            raw_margin = float(score_vec[raw_best_idx] - score_vec[locked_idx])
            ema_margin = float(
                self._key_score_ema[ema_best_idx] - self._key_score_ema[locked_idx]
            )
            ema_agrees = (
                ema_best_key == raw_best_key and ema_margin >= self.key_switch_margin
            )
            strong_override = raw_margin >= self.key_strong_override_margin

            switched = False
            if (
                self._key_challenger_count >= self.key_switch_confirm_count
                and (ema_agrees or strong_override)
            ):
                self._locked_key = raw_best_key
                self._key_score_ema = score_vec.copy()
                self._key_conf_ema = raw_key_conf
                smoothed_conf = round(max(0.0, min(1.0, raw_key_conf)), 4)
                self._key_challenger = None
                self._key_challenger_count = 0
                switched = True

            return self._locked_key, smoothed_conf, switched

        # Fallback path when no 24-key score vector is supplied
        if raw_key == self._locked_key:
            self._key_challenger = None
            self._key_challenger_count = 0
            return self._locked_key, smoothed_conf, False

        if raw_key == self._key_challenger:
            self._key_challenger_count += 1
        else:
            self._key_challenger = raw_key
            self._key_challenger_count = 1

        switched = False
        if self._key_challenger_count >= self.key_switch_confirm_count:
            self._locked_key = raw_key
            self._key_conf_ema = raw_key_conf
            smoothed_conf = round(max(0.0, min(1.0, raw_key_conf)), 4)
            self._key_challenger = None
            self._key_challenger_count = 0
            switched = True

        return self._locked_key, smoothed_conf, switched

    def _smooth_bpm(
        self,
        raw_bpm: Optional[float],
        raw_bpm_conf: float,
        key_switched: bool = False,
    ) -> tuple[Optional[float], float, bool]:
        if raw_bpm is None or raw_bpm <= 0.0:
            return self._locked_bpm, round(self._bpm_conf_ema or 0.0, 4), False

        self._bpm_conf_ema = self._update_conf_ema(self._bpm_conf_ema, raw_bpm_conf)
        smoothed_conf = round(max(0.0, min(1.0, self._bpm_conf_ema)), 4)

        if self._locked_bpm is None:
            if raw_bpm_conf >= self.min_bpm_confidence:
                self._bpm_history.append(raw_bpm)
                self._bpm_ema = raw_bpm
                self._locked_bpm = round(raw_bpm, 2)
                return self._locked_bpm, smoothed_conf, False
            return round(raw_bpm, 2), smoothed_conf, False

        if raw_bpm_conf < self.min_bpm_confidence:
            self._octave_candidate_ratio = None
            self._octave_candidate_count = 0
            self._regime_candidates.clear()
            return self._locked_bpm, smoothed_conf, False

        rel_diff = abs(raw_bpm - self._locked_bpm) / self._locked_bpm
        if key_switched and rel_diff > self.bpm_regime_tolerance:
            self._bpm_history.clear()
            self._bpm_history.append(raw_bpm)
            self._bpm_ema = raw_bpm
            self._locked_bpm = round(raw_bpm, 2)
            self._bpm_conf_ema = raw_bpm_conf
            self._octave_candidate_ratio = None
            self._octave_candidate_count = 0
            self._regime_candidates.clear()
            return self._locked_bpm, round(max(0.0, min(1.0, raw_bpm_conf)), 4), True

        metrical_ratios = (
            (0.5, 2.0),
            (2.0, 0.5),
            (2.0 / 3.0, 1.5),
            (1.5, 2.0 / 3.0),
        )
        octave_ratio: Optional[float] = None
        effective_bpm = raw_bpm
        for ratio, fold_mult in metrical_ratios:
            target = ratio * self._locked_bpm
            if abs(raw_bpm - target) / target <= self.bpm_octave_tolerance:
                octave_ratio = ratio
                effective_bpm = raw_bpm * fold_mult
                break

        if octave_ratio is not None:
            self._regime_candidates.clear()
            if self._octave_candidate_ratio == octave_ratio:
                self._octave_candidate_count += 1
            else:
                self._octave_candidate_ratio = octave_ratio
                self._octave_candidate_count = 1

            if self._octave_candidate_count >= self.bpm_octave_confirm_count:
                self._bpm_history.clear()
                self._bpm_history.append(raw_bpm)
                self._bpm_ema = raw_bpm
                self._locked_bpm = round(raw_bpm, 2)
                self._bpm_conf_ema = raw_bpm_conf
                self._octave_candidate_ratio = None
                self._octave_candidate_count = 0
                return self._locked_bpm, round(max(0.0, min(1.0, raw_bpm_conf)), 4), True
        else:
            self._octave_candidate_ratio = None
            self._octave_candidate_count = 0

            if rel_diff > self.bpm_regime_tolerance:
                self._regime_candidates.append(raw_bpm)
                if len(self._regime_candidates) >= self.bpm_regime_confirm_count:
                    recent = self._regime_candidates[-self.bpm_regime_confirm_count :]
                    mean_cand = sum(recent) / len(recent)
                    if all(abs(v - mean_cand) / mean_cand <= 0.03 for v in recent):
                        self._bpm_history.clear()
                        for v in recent:
                            self._bpm_history.append(v)
                        self._bpm_ema = mean_cand
                        self._locked_bpm = round(mean_cand, 2)
                        self._bpm_conf_ema = raw_bpm_conf
                        self._regime_candidates.clear()
                        return self._locked_bpm, round(max(0.0, min(1.0, raw_bpm_conf)), 4), True
                return self._locked_bpm, smoothed_conf, False

            self._regime_candidates.clear()

        self._bpm_history.append(effective_bpm)
        med_bpm = float(median(self._bpm_history))
        if self._bpm_ema is None:
            self._bpm_ema = med_bpm
        else:
            self._bpm_ema = (
                self.bpm_ema_alpha * med_bpm
                + (1.0 - self.bpm_ema_alpha) * self._bpm_ema
            )

        if abs(self._bpm_ema - self._locked_bpm) >= self.bpm_display_deadband:
            self._locked_bpm = round(self._bpm_ema, 2)

        return self._locked_bpm, smoothed_conf, False

    def update(
        self,
        result: AnalysisResult,
        key_scores: Optional[tuple[float, ...]] = None,
    ) -> AnalysisResult:
        """Applies temporal smoothing and hysteresis to the latest chunk analysis."""
        if result.status == "silent":
            self.reset()
            return result

        smoothed_key, smoothed_key_conf, key_switched = self._smooth_key(
            result.key,
            result.key_confidence,
            key_scores,
        )

        if result.status == "buffering" or result.bpm is None:
            if key_switched:
                self._regime_epoch += 1
            combined_conf = round(0.5 * smoothed_key_conf, 4)
            return AnalysisResult(
                status=result.status,
                bpm=None,
                key=smoothed_key,
                confidence=combined_conf,
                key_confidence=smoothed_key_conf,
                bpm_confidence=0.0,
                duration=result.duration,
                sample_rate=result.sample_rate,
            )

        smoothed_bpm, smoothed_bpm_conf, bpm_switched = self._smooth_bpm(
            result.bpm,
            result.bpm_confidence,
            key_switched=key_switched,
        )
        if key_switched or bpm_switched:
            self._regime_epoch += 1
        combined_conf = round(0.5 * (smoothed_key_conf + smoothed_bpm_conf), 4)

        return AnalysisResult(
            status=result.status,
            bpm=smoothed_bpm,
            key=smoothed_key,
            confidence=combined_conf,
            key_confidence=smoothed_key_conf,
            bpm_confidence=smoothed_bpm_conf,
            duration=result.duration,
            sample_rate=result.sample_rate,
        )

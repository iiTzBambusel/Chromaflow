/**
 * Pure dBFS & 24-segment Studio VU-Meter mapping utilities.
 * Zero DOM dependencies so E2E and unit callers can verify thresholds directly.
 */

import { VU_MAX_DB, VU_MIN_DB, VU_SEGMENT_COUNT } from "./config.js";

export const VU_ZONES = Object.freeze({
  LOW: "low",
  MID: "mid",
  PEAK: "peak",
});

const RMS_SILENCE_FLOOR = 1e-6;

/**
 * Return the color zone (`low`, `mid`, `peak`) for segment index `0..totalSegments-1`.
 * For 24 segments mapped across typical browser RMS headroom [-54, -6] dBFS (2 dB per LED):
 * - 0..13 (-54..-28 dB): low (--neon-cyan)
 * - 14..19 (-26..-16 dB): mid (--neon-magenta)
 * - 20..23 (-14..-6 dB): peak (--cyber-yellow, aligned with streaming loudness)
 */
export function getSegmentZone(index, totalSegments = VU_SEGMENT_COUNT) {
  if (totalSegments === 24) {
    if (index >= 20) {
      return VU_ZONES.PEAK;
    }
    if (index >= 14) {
      return VU_ZONES.MID;
    }
    return VU_ZONES.LOW;
  }
  const safeTotal = Math.max(1, totalSegments);
  const ratio = index / safeTotal;
  if (ratio >= 20 / 24) {
    return VU_ZONES.PEAK;
  }
  if (ratio >= 14 / 24) {
    return VU_ZONES.MID;
  }
  return VU_ZONES.LOW;
}

/**
 * Convert linear RMS `[0, 1+]` to clamped physical dBFS `[minDb, 0]`.
 */
export function rmsToDb(rms, minDb = VU_MIN_DB) {
  if (
    typeof rms !== "number" ||
    !Number.isFinite(rms) ||
    rms <= RMS_SILENCE_FLOOR
  ) {
    return minDb;
  }
  const rawDb = 20 * Math.log10(rms);
  if (!Number.isFinite(rawDb)) {
    return minDb;
  }
  return Math.max(minDb, Math.min(0, rawDb));
}

/**
 * Map a physical dBFS value across `[minDb, maxDb]` onto `0..segmentCount` lit LED segments.
 */
export function dbToLitSegments(
  db,
  {
    minDb = VU_MIN_DB,
    maxDb = VU_MAX_DB,
    segmentCount = VU_SEGMENT_COUNT,
    rms = null,
  } = {}
) {
  if (typeof rms === "number" && (!Number.isFinite(rms) || rms <= RMS_SILENCE_FLOOR)) {
    return 0;
  }
  if (typeof db !== "number" || !Number.isFinite(db) || db <= minDb) {
    return 0;
  }
  const span = maxDb > minDb ? maxDb - minDb : 48;
  const clampedDb = Math.max(minDb, Math.min(maxDb, db));
  const scaled = Math.max(
    0,
    Math.min(segmentCount, ((clampedDb - minDb) * segmentCount) / span)
  );
  if (scaled <= 0) {
    return 0;
  }
  return Math.min(segmentCount, Math.max(1, Math.ceil(scaled)));
}

/**
 * Format dBFS readout (`"-12 dB"` or `"-∞ dB"` when inactive/silent).
 */
export function formatDbReadout(
  db,
  { active = true, rms = null, minDb = VU_MIN_DB } = {}
) {
  if (!active) {
    return "-∞ dB";
  }
  if (typeof rms === "number" && (!Number.isFinite(rms) || rms <= RMS_SILENCE_FLOOR)) {
    return "-∞ dB";
  }
  if (typeof db !== "number" || !Number.isFinite(db) || db <= minDb) {
    return "-∞ dB";
  }
  const rounded = Math.round(db);
  return rounded >= 0 ? "0 dB" : `${rounded} dB`;
}

/**
 * Stateful peak-hold tracker with configurable hold ticks and linear decay.
 */
export function createPeakHoldState({
  holdTicks = 12,
  decayPerTick = 1,
  segmentCount = VU_SEGMENT_COUNT,
} = {}) {
  let heldIndex = -1;
  let remainingHold = 0;

  return {
    update(litCount) {
      const safeLit =
        typeof litCount === "number" && Number.isFinite(litCount)
          ? Math.max(0, Math.min(segmentCount, Math.trunc(litCount)))
          : 0;
      const topIndex = safeLit - 1;

      if (topIndex >= heldIndex && topIndex >= 0) {
        heldIndex = topIndex;
        remainingHold = holdTicks;
      } else if (heldIndex >= 0) {
        if (remainingHold > 0) {
          remainingHold -= 1;
        } else {
          heldIndex = Math.max(topIndex, heldIndex - decayPerTick);
        }
      }
      return heldIndex;
    },
    reset() {
      heldIndex = -1;
      remainingHold = 0;
    },
    get peakIndex() {
      return heldIndex;
    },
  };
}

/**
 * Smooth and throttle the numeric dB text readout (~5 Hz) so digits stay readable
 * while the 24-segment LED meter continues animating smoothly at 20 Hz.
 */
export function createDbDisplaySmoother({
  intervalMs = 200,
  alpha = 0.35,
  minDb = VU_MIN_DB,
} = {}) {
  let smoothedDb = null;
  let lastEmitTime = -Infinity;
  let displayedText = "-∞ dB";

  function reset() {
    smoothedDb = null;
    lastEmitTime = -Infinity;
    displayedText = "-∞ dB";
  }

  function update(db, { active = true, rms = null, nowMs = Date.now() } = {}) {
    if (
      !active ||
      (typeof rms === "number" &&
        (!Number.isFinite(rms) || rms <= RMS_SILENCE_FLOOR)) ||
      typeof db !== "number" ||
      !Number.isFinite(db) ||
      db <= minDb
    ) {
      reset();
      return "-∞ dB";
    }

    if (smoothedDb === null) {
      smoothedDb = db;
      lastEmitTime = nowMs;
      displayedText = formatDbReadout(smoothedDb, { active: true, rms, minDb });
      return displayedText;
    }

    smoothedDb = alpha * db + (1 - alpha) * smoothedDb;
    if (nowMs - lastEmitTime >= intervalMs) {
      lastEmitTime = nowMs;
      displayedText = formatDbReadout(smoothedDb, { active: true, rms, minDb });
    }
    return displayedText;
  }

  return {
    update,
    reset,
    get text() {
      return displayedText;
    },
  };
}
